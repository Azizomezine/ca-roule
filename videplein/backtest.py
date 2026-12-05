"""Backtest on the held-out week. Protocol: PROTOCOL.md (written before the first run).

    uv run python -m videplein backtest      # ~20 min on a laptop CPU

Writes results/backtest.json (summary) and results/replay.parquet (one row per
origin and station: what the model said, what really happened), which the dashboard
replays. Alert-budget scoring follows FlightRisk (AngadKumar16/reverie-hacks, MIT,
src/impact.py); the cutoff rule follows qudotcom/timestral-vs-rte (MIT): a forecast
only sees slots strictly before its origin.

ClickHouse is the system of record: each origin's history is read from vp.status_15m with
`ts < origin` in the query (`Store.history`, after tvr/backtest.py:30-39) and checked equal
to `Grid.until(origin)` before forecasting; the risk table and the 8-step forecast band go to
vp.risk_60 and vp.forecast_steps under one run id (tvr/backtest.py:44-53, 95), and the
summary to vp.runs. Metrics listed in the PROTOCOL.md appendix (WQL, coverage by horizon,
paired bootstrap intervals, input hashes) are added under `added_after_protocol` and change
none of the pre-registered numbers.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import time
import uuid

import numpy as np
import pandas as pd

from . import config as C
from . import forecast as F
from . import metrics as M
from . import planner, risk, simulate
from .store import Grid, Store

TIMES = ("07:00", "09:00", "12:00", "17:00")
WEEK = 7 * 24 * C.STEPS_PER_HOUR
RANDOM_SEED = 20261205
APPENDIX = "\n## Added after the run"


def protocol_sha256(text: str) -> str:
    """Hash of the frozen protocol: PROTOCOL.md up to the dated appendix, if there is one."""
    return hashlib.sha256(text.split(APPENDIX, 1)[0].encode()).hexdigest()


def new_run_id(tag: str = "") -> str:
    """Sortable by time, after qudotcom/timestral-vs-rte (MIT), tvr/backtest.py:44."""
    return dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ-") + tag + uuid.uuid4().hex[:6]


def same_grid(a: Grid, b: Grid) -> bool:
    return (np.array_equal(a.station_ids, b.station_ids) and a.index.equals(b.index)
            and np.array_equal(a.bikes, b.bikes, equal_nan=True) and np.array_equal(a.docks, b.docks, equal_nan=True))


def checked_history(store: Store, grid: Grid, origin: pd.Timestamp) -> Grid:
    """History for `origin` read from ClickHouse with the cutoff in SQL; refuses to continue
    if it differs in any cell from the in-memory `grid.until(origin)`."""
    hist = store.history(origin, grid.station_ids, grid.index[0])
    if not same_grid(hist, grid.until(origin)):
        raise RuntimeError(f"SQL history differs from Grid.until at {origin}")
    return hist


def origins() -> list[pd.Timestamp]:
    days = pd.date_range(C.HOLDOUT_START, C.HOLDOUT_END - pd.Timedelta(days=1), freq="D")
    return [pd.Timestamp(f"{d:%Y-%m-%d} {t}", tz=C.TZ) for d in days for t in TIMES]


def top_k_hits(score: np.ndarray, eligible: np.ndarray, label: np.ndarray, k: int) -> int:
    """Hits among the k highest scores, eligible stations only. Ties broken by index."""
    idx = np.flatnonzero(eligible)
    order = idx[np.lexsort((idx, -score[idx]))][:k]
    return int(label[order].sum())


def run_origin(grid: Grid, stations: pd.DataFrame, origin: pd.Timestamp, rng: np.random.Generator,
               hist: Grid | None = None) -> dict:
    """`hist` is what the forecast may see; by default `grid.until(origin)`."""
    hist = grid.until(origin) if hist is None else hist
    ctx = hist.bikes[:, -C.CONTEXT:]
    fc = F.timestral(ctx)
    rt = risk.table(hist, fc, stations)
    actual, _ = grid.window(origin, C.HORIZON)
    preds = {"timestral": fc.median, "persistence": F.persistence(ctx),
             "seasonal_week": F.seasonal_naive(hist.bikes, C.HORIZON, WEEK)}
    abs_err = {n: np.abs(actual - p) for n, p in preds.items()}

    now = rt.bikes_now.to_numpy()
    nxt = actual[:, : C.ALERT_STEPS]
    seen = ~np.isnan(nxt).all(axis=1)
    eligible = (now > 0) & seen
    label = (np.nan_to_num(nxt, nan=1.0) == 0).any(axis=1) & eligible
    week_ago = grid.window(origin - pd.Timedelta(days=7), C.ALERT_STEPS)[0]
    scores = {
        "timestral": rt.p_empty_60.to_numpy(),
        "persistence": -now,
        "seasonal_week": -np.nan_to_num(np.nanmin(np.where(np.isnan(week_ago), np.inf, week_ago), axis=1), posinf=99),
        "random": rng.random(len(now)),
    }
    hits = {n: top_k_hits(s, eligible, label, C.ALERT_BUDGET) for n, s in scores.items()}

    cands = planner.candidates(rt)
    plan = planner.greedy(cands)
    by_id = {c["move_id"]: c for c in cands}
    moves = [{**by_id[p["move_id"]], "bikes": p["bikes"]} for p in plan]
    sim = simulate.replay(grid, origin, moves, risk.capacity(hist, stations))

    q10, q90 = fc.quantile(0.1), fc.quantile(0.9)
    ok = ~np.isnan(actual)
    rows = rt.assign(origin=origin, went_empty_60=label, eligible=eligible,
                     actual_min_60=np.nanmin(np.where(np.isnan(nxt), np.inf, nxt), axis=1))
    rows["actual_min_60"] = rows.actual_min_60.replace(np.inf, np.nan)

    # Added after the protocol: horizon-level rows for the band chart, WQL pieces, coverage by step.
    s_n, h_n = fc.median.shape
    q50 = fc.median
    target = pd.date_range(origin, periods=h_n, freq=C.STEP)
    steps = pd.DataFrame({
        "origin": origin, "station_id": np.repeat(grid.station_ids, h_n), "step": np.tile(np.arange(1, h_n + 1), s_n),
        "target_ts": target[np.tile(np.arange(h_n), s_n)], "q10": q10.ravel(), "q50": q50.ravel(), "q90": q90.ravel(),
        "actual": np.pad(actual, ((0, 0), (0, h_n - actual.shape[1])), constant_values=np.nan).ravel(),
    })
    y = steps.actual.to_numpy()
    wql_parts = {"timestral": M.pinball_sums(y, fc.quantiles.reshape(s_n * h_n, -1), fc.levels)}
    for n in ("persistence", "seasonal_week"):
        point = preds[n].ravel()[:, None].repeat(len(fc.levels), axis=1)
        wql_parts[n] = M.pinball_sums(y, point, fc.levels)
    return {
        "origin": str(origin),
        "mae_by_h": {n: np.nanmean(e, axis=0).tolist() for n, e in abs_err.items()},
        "covered": int(((actual >= q10) & (actual <= q90))[ok].sum()),
        "scored": int(ok.sum()),
        "positives": int(label.sum()),
        "eligible": int(eligible.sum()),
        "hits": hits,
        "plan_moves": len(moves),
        "plan_bikes": int(sum(m["bikes"] for m in moves)),
        "empty_min_without": sim["empty_min_without"],
        "empty_min_with": sim["empty_min_with"],
        "donors_emptied_min": sim["donors_emptied_min"],
        "_rows": rows,
        "_steps": steps,
        "_wql": wql_parts,
        "_levels": fc.levels.tolist(),
        "_covered_by_h": ((actual >= q10) & (actual <= q90) & ok).sum(axis=0).tolist(),
        "_scored_by_h": ok.sum(axis=0).tolist(),
    }


def summarize(per: list[dict]) -> dict:
    names = ("timestral", "persistence", "seasonal_week")
    mae = {n: np.mean([p["mae_by_h"][n] for p in per], axis=0).round(3).tolist() for n in names}
    k = C.ALERT_BUDGET * len(per)
    pos = sum(p["positives"] for p in per)
    alert = {n: {"hits": sum(p["hits"][n] for p in per)} for n in (*names, "random")}
    for a in alert.values():
        a["precision"] = round(a["hits"] / k, 3)
        a["recall"] = round(a["hits"] / max(pos, 1), 3)
    h60 = C.ALERT_STEPS - 1
    ratio = mae["timestral"][h60] / mae["persistence"][h60]
    passed = alert["timestral"]["precision"] > alert["persistence"]["precision"] and ratio <= 0.9
    return {
        "origins": len(per),
        "mae_by_horizon_min": {"minutes": [15 * (i + 1) for i in range(C.HORIZON)], **mae},
        "mae60_ratio_vs_persistence": round(ratio, 3),
        "coverage_q10_q90": round(sum(p["covered"] for p in per) / sum(p["scored"] for p in per), 3),
        "alert_budget": {"k_per_origin": C.ALERT_BUDGET, "positives": pos, "methods": alert},
        "what_if_greedy_plan": {
            "moves": sum(p["plan_moves"] for p in per),
            "bikes": sum(p["plan_bikes"] for p in per),
            "empty_min_without": sum(p["empty_min_without"] for p in per),
            "empty_min_with": sum(p["empty_min_with"] for p in per),
            "donors_emptied_min": sum(p["donors_emptied_min"] for p in per),
        },
        "pass_line": {"rule": "top-30 precision > persistence AND MAE@60 <= 0.9 x persistence", "passed": bool(passed)},
    }


def added_after_protocol(per: list[dict]) -> dict:
    """Statistics listed in the PROTOCOL.md appendix. None of them changes the pass line."""
    names = ("timestral", "persistence", "seasonal_week")
    h60 = C.ALERT_STEPS - 1
    hits = {n: np.array([p["hits"][n] for p in per]) for n in (*names, "random")}
    mae60 = {n: np.array([p["mae_by_h"][n][h60] for p in per]) for n in names}
    covered = np.sum([p["_covered_by_h"] for p in per], axis=0)
    scored = np.sum([p["_scored_by_h"] for p in per], axis=0)
    return {
        "wql": {n: round(M.wql_from_sums([p["_wql"][n] for p in per]), 4) for n in names},
        "wql_levels": per[0]["_levels"],
        "coverage_q10_q90_by_horizon": (covered / np.maximum(scored, 1)).round(3).tolist(),
        "bootstrap": {
            "method": "paired over origins, percentile 95% interval",
            "precision_at_30_timestral_minus_persistence": M.precision_diff_ci(
                hits["timestral"], hits["persistence"], C.ALERT_BUDGET),
            "mae60_ratio_timestral_over_persistence": M.ratio_ci(mae60["timestral"], mae60["persistence"]),
        },
    }


def run(log=print) -> dict:
    store = Store.configured()
    if store.df("SELECT count() AS n FROM vp.status_15m").n[0] == 0:
        store.load()
    grid, stations = store.matrix(), store.stations()
    run_id = new_run_id()
    rng = np.random.default_rng(RANDOM_SEED)
    per, t0 = [], time.time()
    for i, o in enumerate(origins()):
        per.append(run_origin(grid, stations, o, rng, hist=checked_history(store, grid, o)))
        p = per[-1]
        log(f"[{i + 1:2d}/28] {o:%a %d %H:%M}  hits@30 T={p['hits']['timestral']:2d} "
            f"P={p['hits']['persistence']:2d} W={p['hits']['seasonal_week']:2d} R={p['hits']['random']:2d}  "
            f"positives={p['positives']:3d}  empty-min {p['empty_min_without']}->{p['empty_min_with']}  "
            f"({time.time() - t0:.0f}s)")
    out = {
        "protocol_sha256": protocol_sha256((C.ROOT / "PROTOCOL.md").read_text()),
        "model": C.MODEL_ID, "model_revision": C.MODEL_REVISION,
        "stations": int(len(grid.station_ids)),
        "holdout": [str(C.HOLDOUT_START), str(C.HOLDOUT_END)],
        "seconds": round(time.time() - t0),
        **summarize(per),
        "run_id": run_id,
        "inputs_sha256": M.input_hashes(C.DATA),
        "added_after_protocol": added_after_protocol(per),
        "per_origin": [{k: v for k, v in p.items() if not k.startswith("_")} for p in per],
    }
    rows = pd.concat([p["_rows"] for p in per])
    steps = pd.concat([p["_steps"] for p in per], ignore_index=True)
    store.write_risk(run_id, "holdout", rows)
    store.write_steps(run_id, steps)
    store.write_run(run_id, "backtest", {k: v for k, v in out.items() if k != "per_origin"})
    store.close()
    C.RESULTS.mkdir(exist_ok=True)
    (C.RESULTS / "backtest.json").write_text(json.dumps(out, indent=2))
    rows.to_parquet(C.RESULTS / "replay.parquet", index=False)
    steps.to_parquet(C.RESULTS / "forecast_steps.parquet", index=False)
    return out
