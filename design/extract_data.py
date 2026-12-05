"""Build design/data.js: the real numbers the wireframe shows, from committed results only.

    uv run python design/extract_data.py          # write data.js, then run the checks
    uv run python design/extract_data.py --check  # data check only, against the existing data.js
A data-check row with no reference value fails; every row needs a source.

No model runs here. Sources (all committed by agents A1 and A2):
  results/replay.parquet         one risk row per station and origin (what Store.risk_at returns)
  results/forecast_steps.parquet q10/q50/q90 and actual per 15-min step (what Store.band returns)
  results/backtest.json          headline backtest, A1 bootstrap CIs
  results/calibration.json       raw vs isotonic reliability bins, fit 21-28 Nov, test 28 Nov-5 Dec
  results/agent_eval.parquet     84 rows, 28 origins x none/greedy/llm, real gpt-4.1 answers
  results/agent_eval.json        per-arm totals and paired CIs
The Live block is the A3 snapshot of 5 Dec 05:04 (live.forecast_now), kept from the previous data.js.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "results"
OUT = Path(__file__).parent / "data.js"
K = 30  # alert budget per origin
MON = "2026-11-30 07:00:00+01:00"


def r(x, n=2):
    if x is None:
        return None
    x = float(x)
    return None if np.isnan(x) else round(x, n)


def load_js(path: Path) -> dict:
    s = path.read_text()
    return json.loads(s[len("window.VP = "):].rstrip().rstrip(";"))


def flagged_ids(g: pd.DataFrame) -> np.ndarray:
    """Top 30 eligible stations by p_empty_60, ties by station id (the backtest's rule)."""
    el = g[g.eligible].sort_values(["p_empty_60", "station_id"], ascending=[False, True])
    return el.station_id.to_numpy()[:K]


def replay_block(rp: pd.DataFrame, fs: pd.DataFrame) -> dict:
    st = rp.drop_duplicates("station_id").sort_values("station_id")
    sid = st.station_id.to_numpy()
    pos = {int(s): i for i, s in enumerate(sid)}
    stations = [{"id": int(s.station_id), "n": s.name, "la": r(s.lat, 5), "lo": r(s.lon, 5)} for s in st.itertuples()]
    fs = fs.sort_values(["origin", "station_id", "step"])
    origins = []
    for o, g in rp.groupby("origin", sort=True):
        g = g.set_index("station_id").reindex(sid)
        top = flagged_ids(g.reset_index())
        f = fs[fs.origin == o]
        act = f.pivot(index="station_id", columns="step", values="actual").reindex(sid)
        zero = (act.to_numpy() == 0)
        ze = np.where(zero.any(axis=1), zero.argmax(axis=1) + 1, 0)  # first step (1..8) at 0 bikes
        band = f[f.station_id.isin(top)].groupby("station_id")
        bands = {int(k): {"q10": [r(v, 1) for v in d.q10], "q50": [r(v, 1) for v in d.q50],
                          "q90": [r(v, 1) for v in d.q90], "actual": [r(v, 0) for v in d.actual]} for k, d in band}
        el = g.eligible.to_numpy()
        went = g.went_empty_60.fillna(False).to_numpy() & el
        origins.append({
            "origin": str(o),
            "pe": [int(round(v * 100)) for v in g.p_empty_60.fillna(0)],   # percent, station order
            "pf": [int(round(v * 100)) for v in g.p_full_60.fillna(0)],
            "flagged": [{"id": int(s), "b": r(g.bikes_now[s], 0), "cap": r(g.capacity[s], 0),
                         "pe": r(g.p_empty_60[s], 3), "ze": int(ze[pos[s]]), "hit": bool(went[pos[s]])} for s in top],
            "went": [[int(pos_i), int(ze[pos_i])] for pos_i in np.flatnonzero(went)],
            "hits": int(went[[pos[s] for s in top]].sum()), "positives": int(went.sum()), "eligible": int(el.sum()),
            "bands": bands,
        })
    return {"stations": stations, "origins": origins}


def agent_block(ae: pd.DataFrame, rp: pd.DataFrame) -> dict:
    pos = rp.drop_duplicates("station_id").set_index("station_id")[["lat", "lon"]]
    out = {}
    for o, g in ae.groupby("origin", sort=True):
        arms = {}
        for row in g.itertuples():
            moves = json.loads(row.moves_json)
            for m in moves:
                for end in ("from", "to"):
                    m[f"{end}_lat"], m[f"{end}_lon"] = r(pos.lat[m[f"{end}_id"]], 5), r(pos.lon[m[f"{end}_id"]], 5)
            arms[row.arm] = {
                "status": row.status, "attempts": int(row.attempts), "candidates": int(row.candidates),
                "moves": moves, "trucks": json.loads(row.trucks_json), "bikes": int(row.bikes),
                "zero_bike_min": int(row.zero_bike_min), "no_dock_min": int(row.no_dock_min),
                "donor_min": int(row.donor_emptied_min),
                "touched_without": int(row.touched_zero_bike_min_without),
                "touched_with": int(row.touched_zero_bike_min_with),
                "reason": None if pd.isna(row.reason) else row.reason,
                "rejected": json.loads(row.rejected_reasons) if isinstance(row.rejected_reasons, str) else [],
                "rationale": None if pd.isna(row.rationale) else row.rationale,
                "confidence": None if pd.isna(row.confidence) else row.confidence,
                "model": None if pd.isna(row.llm_model) else row.llm_model,
                "trace_url": None if pd.isna(row.trace_url) else row.trace_url,
                "counts_as_none": bool(row.counts_as_none),
            }
        out[str(o)] = arms
    return out


def evaluation_block(bt: dict, cal: dict, aej: dict) -> dict:
    al = bt["alert_budget"]["methods"]
    per = bt["per_origin"]
    rng = np.random.default_rng(20261205)
    boots = rng.integers(0, len(per), size=(10000, len(per)))
    ci = {}
    for m in al:  # per-method interval for the whiskers (A1 publishes only the paired difference)
        h = np.array([p["hits"][m] for p in per])
        ci[m] = [r(np.percentile(h[boots].sum(1) / (K * len(per)), q), 3) for q in (2.5, 97.5)]
    boot = bt["added_after_protocol"]["bootstrap"]
    keep = ("lo", "hi", "n", "mean_pred", "observed")
    return {
        "backtest": {k: v for k, v in bt.items() if k not in ("per_origin", "inputs_sha256")},
        "per_origin_hits": [{"origin": p["origin"], "hits": p["hits"], "positives": p["positives"]} for p in per],
        "method_ci95": ci,
        "diff_ci95": boot["precision_at_30_timestral_minus_persistence"]["ci95"],
        "ratio_ci95": boot["mae60_ratio_timestral_over_persistence"]["ci95"],
        "calibration": {
            "fit_period": cal["fit_period"], "test_period": cal["test_period"], "rows": cal["test"]["rows"],
            "raw": {"ece": cal["test"]["raw"].get("ece"), "bins": [{k: b[k] for k in keep} for b in cal["test"]["raw"]["bins"]]},
            "isotonic": {"ece": cal["test"]["isotonic"]["ece"], "bins": [{k: b[k] for k in keep} for b in cal["test"]["isotonic"]["bins"]]},
        },
        "agent": {k: aej[k] for k in ("per_arm", "paired", "replay_caveat", "llm_invalid_rule", "llm_model", "metric_units")},
    }


def build() -> dict:
    rp = pd.read_parquet(RES / "replay.parquet")
    fs = pd.read_parquet(RES / "forecast_steps.parquet")
    ae = pd.read_parquet(RES / "agent_eval.parquet")
    bt = json.loads((RES / "backtest.json").read_text())
    cal = json.loads((RES / "calibration.json").read_text())
    aej = json.loads((RES / "agent_eval.json").read_text())
    old = load_js(OUT) if OUT.exists() else {}
    return {"replay": replay_block(rp, fs), "agent": agent_block(ae, rp),
            "evaluation": evaluation_block(bt, cal, aej), "live": old.get("live")}


# ---------------------------------------------------------------- checks
def checks(VP: dict) -> list[tuple[str, object, object]]:
    """Every number the wireframe prints, recomputed from the results files. (label, shown, source)."""
    bt = json.loads((RES / "backtest.json").read_text())
    aej = json.loads((RES / "agent_eval.json").read_text())
    cal = json.loads((RES / "calibration.json").read_text())
    ae = pd.read_parquet(RES / "agent_eval.parquet")
    R, A, LV = VP["replay"], VP["agent"], VP["live"]
    out = []
    # replay: our top 30 per origin reproduces backtest.json hits for every origin
    for o, p in zip(R["origins"], bt["per_origin"]):
        out.append((f"replay hits {o['origin'][:16]} (backtest per_origin)", o["hits"], p["hits"]["timestral"]))
        out.append((f"replay positives {o['origin'][:16]}", o["positives"], p["positives"]))
    mon = next(o for o in R["origins"] if o["origin"] == MON)
    out.append(("Mon 07:00 hits by 07:30 (ze<=2)", sum(1 for f in mon["flagged"] if f["hit"] and f["ze"] <= 2), 8))
    out.append(("Mon 07:00 hits by 08:00", sum(1 for f in mon["flagged"] if f["hit"]), 22))
    pm = next(p for p in bt["per_origin"] if p["origin"].startswith("2026-11-30 07:00"))
    out.append(("Mon 07:00 fewest bikes", pm["hits"]["persistence"], 12))
    out.append(("Mon 07:00 random", pm["hits"]["random"], 1))
    al = bt["alert_budget"]["methods"]
    out.append(("Timestral hits of 840", sum(o["hits"] for o in R["origins"]), al["timestral"]["hits"]))
    for m, v in (("timestral", 446), ("persistence", 336), ("seasonal_week", 205), ("random", 58)):
        out.append((f"{m} hits", al[m]["hits"], v))
    out.append(("MAE@60 Timestral", bt["mae_by_horizon_min"]["timestral"][3], 1.774))
    out.append(("MAE@60 persistence", bt["mae_by_horizon_min"]["persistence"][3], 2.265))
    out.append(("MAE@60 ratio", bt["mae60_ratio_vs_persistence"], 0.783))
    out.append(("coverage q10-q90", bt["coverage_q10_q90"], 0.782))
    raw = cal["test"]["raw"]["bins"]
    b25 = next(b for b in raw if b["lo"] == 0.2)
    out.append(("calib raw 0.2-0.3 bin mean_pred %", round(b25["mean_pred"] * 100), 25))
    out.append(("calib raw 0.2-0.3 bin observed %", round(b25["observed"] * 100), 38))
    out.append(("calib isotonic ECE", round(cal["test"]["isotonic"]["ece"], 4), 0.002))
    # agent arms, network-wide
    pa = aej["per_arm"]
    for arm in ("none", "greedy", "llm"):
        out.append((f"{arm} zero_bike_min = sum parquet", pa[arm]["zero_bike_min"], int(ae[ae.arm == arm].zero_bike_min.sum())))
    pr = aej["paired"]["llm_minus_greedy"]
    out.append(("llm-greedy zero-bike mean, CI", [pr["zero_bike_min"]["mean_per_origin"]] + pr["zero_bike_min"]["ci95"], [47.1, 12.9, 85.7]))
    out.append(("llm-greedy no-dock mean, CI", [pr["no_dock_min"]["mean_per_origin"]] + pr["no_dock_min"]["ci95"], [-20.9, -35.4, -8.0]))
    out.append(("llm invalid after retry", pa["llm"]["status"]["invalid"], 4))
    out.append(("retries / fixed", [pa["llm"]["retries"], pa["llm"]["fixed_by_retry"]], [10, 6]))
    m = A[MON]["llm"]
    out.append(("Mon 07:00 llm moves/bikes", [len(m["moves"]), m["bikes"]], [6, 24]))
    out.append(("Mon 07:00 llm touched receivers min", [m["touched_without"], m["touched_with"]], [450, 15]))
    nn = A[MON]["none"]
    out.append(("Mon 07:00 network zero-bike none -> llm", [nn["zero_bike_min"], m["zero_bike_min"]], [int(ae[(ae.arm == "none") & (ae.origin == pd.Timestamp(MON))].zero_bike_min.iloc[0]), 8610]))
    # live
    pts = LV["points"]
    newv = sum(1 for p in pts if p["b"] > 0 and p["pe"] >= .5)
    newp = sum(1 for p in pts if p["d"] > 0 and p["pf"] >= .5)
    out.append(("live new Vide flags >=50%", newv, 0))
    out.append(("live new Plein flags >=50%", newp, 0))
    out.append(("live already empty", sum(1 for p in pts if p["b"] == 0), 26))
    out.append(("live no free dock", sum(1 for p in pts if p["d"] == 0), 45))
    out.append(("live full (no dock, bikes >= capacity)", sum(1 for p in pts if p["d"] == 0 and p["b"] >= p["cap"]), 29))
    out.append(("live no dock but bikes<cap (dock fault?)", sum(1 for p in pts if p["d"] == 0 and p["b"] < p["cap"]), 16))
    # round 3: what-if comparator, touched-station counts, calibration means, cohort filter, alert glyph
    out.append(("Mon 07:00 network zero-bike greedy", A[MON]["greedy"]["zero_bike_min"], 8520))
    out.append(("Mon 07:00 donor-emptied min (inside the with-plan total)", m["donor_min"], 15))
    for o, n in ((MON, 12), ("2026-11-28 12:00:00+01:00", 11), ("2026-11-30 12:00:00+01:00", 11)):
        mv = A[o]["llm"]["moves"]
        out.append((f"llm touched stations {o[:16]}", len({x["from_id"] for x in mv} | {x["to_id"] for x in mv}), n))
    out.append(("Tue 1 Dec 07:00 retried plan bikes", A["2026-12-01 07:00:00+01:00"]["llm"]["bikes"], 27))
    out.append(("fewest llm candidates (no-moves fixture note)", min(A[o]["llm"]["candidates"] for o in A), 33))
    rb = [b for b in VP["evaluation"]["calibration"]["raw"]["bins"] if b["n"]]
    nb = sum(b["n"] for b in rb)
    out.append(("calib raw mean score % (title)", round(sum(b["n"] * b["mean_pred"] for b in rb) / nb * 100, 1), round(cal["test"]["raw"]["mean_pred"] * 100, 1)))
    out.append(("calib observed run-out % (title)", round(sum(b["n"] * b["observed"] for b in rb) / nb * 100, 1), round(cal["test"]["positive_rate"] * 100, 1)))
    rp = pd.read_parquet(RES / "replay.parquet", columns=["eligible", "bikes_now"])
    out.append(("eligible filter: bike-positive rows excluded", int(((~rp.eligible) & (rp.bikes_now > 0)).sum()), 100))
    out.append(("Mon 07:00 top-30 alerts below 50%", sum(1 for f in mon["flagged"] if f["pe"] < 0.5), 26))
    return out


def run_checks(VP: dict) -> bool:
    ok, n_ok, n_all = True, 0, 0
    for label, shown, src in checks(VP):
        good = src is not None and (shown == src or (isinstance(shown, float) and abs(shown - src) < 1e-3))
        ok &= good
        n_all += 1; n_ok += good
        print(f"{'ok ' if good else 'BAD'} {label}: {shown}" + (" (no reference: fails)" if src is None else f" (source {src})"))
    print(f"data check: {n_ok} of {n_all} passed")
    return ok


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if not a.check:
        data = build()
        OUT.write_text("window.VP = " + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n")
        print(f"wrote {OUT} ({OUT.stat().st_size / 1024:.0f} KB)")
    raise SystemExit(0 if run_checks(load_js(OUT)) else 1)
