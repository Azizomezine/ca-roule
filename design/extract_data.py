"""Build design/data.js: the real numbers the wireframe shows.

    HF_HUB_OFFLINE=1 PYTHONPATH=. uv run python design/extract_data.py [--live path/to/live_now.parquet]

Sources: results/backtest.json, results/replay.parquet, the snapshot parquet files
(through chDB, the same 15-minute resample as the app), one Timestral run at the
replay moment (~40 s on CPU), planner.greedy + simulate.replay for the plan screen,
and optionally a saved `live.forecast_now()` table for the Live screen.

Everything labelled `illustrative` in the output is a wireframe stand-in for data
another agent has not built yet (truck routes, LLM rationale, three-arm evaluation).
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

from videplein import config as C
from videplein import forecast as F
from videplein import live, planner, risk, simulate

ORIGIN = pd.Timestamp("2026-11-30 07:00", tz=C.TZ)
OUT = Path(__file__).parent / "data.js"
TRUCK_KMH = 12  # illustrative urban van speed for "leave by" times, until A2's routes land


def r(x, n=2):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), n)


def replay_moment() -> dict:
    store = live.history_store(ORIGIN + pd.Timedelta(days=1))
    grid, stations = store.matrix(), store.stations()
    store.close()
    hist = grid.until(ORIGIN)
    fc = F.timestral(hist.bikes[:, -C.CONTEXT:])
    rt = risk.table(hist, fc, stations)
    actual, docks = grid.window(ORIGIN, C.HORIZON)
    now = rt.bikes_now.to_numpy()
    nxt = actual[:, : C.ALERT_STEPS]
    eligible = (now > 0) & ~np.isnan(nxt).all(axis=1)
    label = (np.nan_to_num(nxt, nan=1.0) == 0).any(axis=1) & eligible
    full = (np.nan_to_num(docks[:, : C.ALERT_STEPS], nan=1.0) == 0).any(axis=1)
    idx = np.flatnonzero(eligible)
    top = idx[np.lexsort((idx, -rt.p_empty_60.to_numpy()[idx]))][: C.ALERT_BUDGET]
    flagged = np.zeros(len(rt), bool)
    flagged[top] = True
    # first 15-minute slot at zero bikes / zero docks, 1..8, else 0
    def first_zero(m):
        z = np.nan_to_num(m, nan=1.0) == 0
        return np.where(z.any(axis=1), z.argmax(axis=1) + 1, 0)
    fz_b, fz_d = first_zero(actual), first_zero(docks)

    q10, q50, q90 = fc.quantile(0.1), fc.median, fc.quantile(0.9)
    points = [{
        "id": int(rt.station_id[i]), "n": rt.name[i], "la": r(rt.lat[i], 5), "lo": r(rt.lon[i], 5),
        "b": r(now[i], 0), "cap": r(rt.capacity[i], 0), "pe": r(rt.p_empty_60[i]), "pf": r(rt.p_full_60[i]),
        "f": bool(flagged[i]), "ze": int(fz_b[i]), "zf": int(fz_d[i]),
    } for i in range(len(rt))]

    p_full = rt.p_full_60.to_numpy()
    plein_top = np.argsort(-p_full)[:8]
    band_rows = sorted(set(top.tolist()) | set(plein_top.tolist()))
    bands = {int(rt.station_id[i]): {
        "past": [r(v, 1) for v in hist.bikes[i, -8:]],
        "q10": [r(v, 2) for v in q10[i]], "q50": [r(v, 2) for v in q50[i]], "q90": [r(v, 2) for v in q90[i]],
        "actual": [r(v, 0) for v in actual[i]], "cap": r(rt.capacity[i], 0),
    } for i in band_rows}

    cands = planner.candidates(rt)
    plan = planner.greedy(cands)
    by_id = {c["move_id"]: c for c in cands}
    moves = [{**by_id[p["move_id"]], "bikes": p["bikes"]} for p in plan]
    sim = simulate.replay(grid, ORIGIN, moves, risk.capacity(hist, stations))
    row = {sid: i for i, sid in enumerate(grid.station_ids)}
    curves = {int(m["to_id"]): {"without": [r(v, 0) for v in sim["actual"][row[m["to_id"]]]],
                                "with": [r(v, 0) for v in sim["after"][row[m["to_id"]]]]} for m in moves}
    pos = rt.set_index("station_id")[["lat", "lon", "minutes_to_empty", "p_empty_60"]]
    for m in moves:
        for end, sid in (("from", m["from_id"]), ("to", m["to_id"])):
            m[f"{end}_lat"], m[f"{end}_lon"] = r(pos.lat[sid], 5), r(pos.lon[sid], 5)

    return {
        "origin": str(ORIGIN), "stations": len(rt), "eligible": int(eligible.sum()),
        "positives": int(label.sum()), "hits": int(label[top].sum()),
        "empty_now": int((now == 0).sum()), "likely_empty": int((rt.p_empty_60 > 0.5).sum()),
        "likely_full": int((p_full > 0.5).sum()), "went_full_60": int(full.sum()),
        "points": points, "bands": bands, "candidates": len(cands),
        "moves": moves, "curves": curves,
        "sim": {k: sim[k] for k in ("empty_min_without", "empty_min_with", "donors_emptied_min",
                                    "full_min_without", "full_min_with")},
        "trucks": truck_routes(moves, ORIGIN),
    }


def truck_routes(moves: list[dict], origin: pd.Timestamp) -> list[dict]:
    """Illustrative split: west half / east half by receiver longitude, stops in risk order.
    "Leave by" = when the receiver is forecast to hit zero, minus driving time. A2 replaces this."""
    ms = sorted(moves, key=lambda m: m["to_lon"])
    half = (len(ms) + 1) // 2
    out = []
    for t, group in enumerate((ms[:half], ms[half:]), start=1):
        stops = []
        for m in sorted(group, key=lambda m: (m["to_minutes_to_empty"] or 999, -m["to_p_empty_60"])):
            drive = m["distance_m"] / 1000 / TRUCK_KMH * 60
            due = m["to_minutes_to_empty"] or 60
            leave = origin + pd.Timedelta(minutes=max(0, due - drive - 5))
            stops.append({"move_id": m["move_id"], "from": m["from_name"], "to": m["to_name"],
                          "bikes": m["bikes"], "distance_m": m["distance_m"],
                          "leave_by": leave.strftime("%H:%M"), "due_min": due})
        out.append({"truck": t, "stops": stops, "illustrative": True})
    return out


def evaluation() -> dict:
    bt = json.loads((C.RESULTS / "backtest.json").read_text())
    rp = pd.read_parquet(C.RESULTS / "replay.parquet")
    el = rp[rp.eligible]
    bins = np.array([0, .05, .1, .2, .3, .4, .5, .6, .7, .8, .9, 1.0001])
    el = el.assign(bin=pd.cut(el.p_empty_60, bins, right=False))
    calib = el.groupby("bin", observed=True).agg(pred=("p_empty_60", "mean"), obs=("went_empty_60", "mean"),
                                                 n=("went_empty_60", "size")).reset_index(drop=True)
    per = bt["per_origin"]
    rng = np.random.default_rng(20261205)
    methods = ("timestral", "persistence", "seasonal_week", "random")
    hits = {m: np.array([p["hits"][m] for p in per]) for m in methods}
    mae60 = {m: np.array([p["mae_by_h"][m][3] for p in per]) for m in ("timestral", "persistence")}
    boots = rng.integers(0, len(per), size=(4000, len(per)))
    ci = {m: [r(np.percentile(hits[m][boots].sum(1) / (30 * len(per)), q), 3) for q in (2.5, 97.5)] for m in methods}
    ratio = mae60["timestral"][boots].mean(1) / mae60["persistence"][boots].mean(1)
    diff = (hits["timestral"][boots].sum(1) - hits["persistence"][boots].sum(1)) / (30 * len(per))
    return {
        "backtest": {k: v for k, v in bt.items() if k != "per_origin"},
        "per_origin": [{"origin": p["origin"], "hits": p["hits"], "positives": p["positives"],
                        "eligible": p["eligible"], "empty_without": p["empty_min_without"],
                        "empty_with": p["empty_min_with"], "donors": p["donors_emptied_min"],
                        "moves": p["plan_moves"], "bikes": p["plan_bikes"]} for p in per],
        "calibration": [{"pred": r(a, 3), "obs": r(b, 3), "n": int(n)} for a, b, n in calib.itertuples(index=False)],
        "precision_ci95": ci,
        "precision_diff_vs_persistence_ci95": [r(np.percentile(diff, q), 3) for q in (2.5, 97.5)],
        "mae60_ratio_ci95": [r(np.percentile(ratio, q), 3) for q in (2.5, 97.5)],
        "bootstrap": {"unit": "forecast moment", "n": len(per), "resamples": 4000, "seed": 20261205},
    }


def live_block(path: Path | None) -> dict | None:
    if path is None or not path.exists():
        return None
    lv = pd.read_parquet(path)
    meta = json.loads(path.with_name("live_meta.json").read_text())
    return {"meta": meta, "points": [{
        "id": int(s.station_id), "n": s.name, "la": r(s.lat, 5), "lo": r(s.lon, 5), "b": r(s.bikes_now, 0),
        "d": r(s.docks_now, 0), "cap": r(s.capacity, 0), "pe": r(s.p_empty_60), "pf": r(s.p_full_60),
        "q10": r(s.q10_60, 1), "q50": r(s.q50_60, 1), "q90": r(s.q90_60, 1),
        "mte": None if np.isnan(s.minutes_to_empty) else int(s.minutes_to_empty)} for s in lv.itertuples()]}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--live", type=Path)
    a = ap.parse_args()
    data = {"replay": replay_moment(), "evaluation": evaluation(), "live": live_block(a.live)}
    OUT.write_text("window.VP = " + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n")
    print(f"wrote {OUT} ({OUT.stat().st_size / 1024:.0f} KB)")
    rp = data["replay"]
    print({k: rp[k] for k in ("stations", "eligible", "positives", "hits", "empty_now", "likely_empty",
                               "likely_full", "went_full_60", "candidates")}, rp["sim"])
    print(json.dumps(rp["trucks"], indent=1))
    ev = data["evaluation"]
    print(ev["precision_ci95"], ev["precision_diff_vs_persistence_ci95"], ev["mae60_ratio_ci95"])
    print(ev["calibration"])
