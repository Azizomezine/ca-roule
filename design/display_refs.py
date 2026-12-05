"""Reference strings the wireframe must DISPLAY, recomputed from the results files only.

    uv run python design/display_refs.py      # prints JSON {tab: [strings]}

It never reads design/data.js, so check_screens.sh compares what the browser renders with
an independent source: a wrong number in data.js (or in the page code) fails the check.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd

RES = Path(__file__).resolve().parent.parent / "results"
MON = pd.Timestamp("2026-11-30 07:00:00+01:00")


def sg(v: float) -> str:
    return f"+{v}" if v > 0 else f"{v}"


def refs() -> dict[str, list[str]]:
    bt = json.loads((RES / "backtest.json").read_text())
    aej = json.loads((RES / "agent_eval.json").read_text())
    al = bt["alert_budget"]["methods"]
    n = len(bt["per_origin"]) * 30
    boot = bt["added_after_protocol"]["bootstrap"]
    rc = boot["mae60_ratio_timestral_over_persistence"]["ci95"]
    dc = boot["precision_at_30_timestral_minus_persistence"]["ci95"]
    ev = [f"{al['timestral']['hits']} of {n:,} Timestral alerts hit"]
    ev += [f"{al[m]['hits']} · {round(al[m]['precision'] * 100)}%" for m in ("timestral", "persistence", "seasonal_week", "random")]
    ev.append(f"error ratio {bt['mae60_ratio_vs_persistence']} (CI {rc[0]:.3f} to {rc[1]:.3f})")
    ev.append(f"95% CI {dc[0] * 100:.1f} to {dc[1] * 100:.1f}")
    lg = aej["paired"]["llm_minus_greedy"]
    zb, nd = lg["zero_bike_min"], lg["no_dock_min"]
    ev.append(f"{sg(zb['mean_per_origin'])} station-minutes per moment (95% CI {zb['ci95'][0]:.1f} to {zb['ci95'][1]:.1f})")
    ev.append(f"{nd['mean_per_origin']} (95% CI {nd['ci95'][0]:.1f} to {nd['ci95'][1]:.1f})")
    for k in ("zero_bike_min", "no_dock_min"):
        r = lg[k]
        ev.append(f"{sg(r['mean_per_origin'])} ({sg(r['ci95'][0])} to {sg(r['ci95'][1])})")
    ev.append(f"{aej['per_arm']['llm']['status']['invalid']} of 28 plans stayed invalid after one retry")

    rp = pd.read_parquet(RES / "replay.parquet")
    m = rp[rp.origin == MON]
    el = m[m.eligible].sort_values(["p_empty_60", "station_id"], ascending=[False, True]).head(30)
    rep = [f"{int(el.went_empty_60.sum())} of 30 flagged stations ran out of bikes by 08:00",
           f"{int((m.eligible & m.went_empty_60).sum())} ran out in the scored cohort"]

    ae = pd.read_parquet(RES / "agent_eval.parquet")
    a = {r.arm: r for r in ae[ae.origin == MON].itertuples()}
    llm = a["llm"]
    plan = [f"{int(llm.touched_zero_bike_min_without):,} to {int(llm.touched_zero_bike_min_with):,}",
            f"{int(a['none'].zero_bike_min):,} no action · {int(llm.zero_bike_min):,} this plan"]
    ev.append(f"{int(a['none'].zero_bike_min):,} no action · {int(a['greedy'].zero_bike_min):,} greedy · {int(llm.zero_bike_min):,} gpt-4.1")
    return {"eval": ev, "replay": rep, "plan": plan}


if __name__ == "__main__":
    print(json.dumps(refs(), ensure_ascii=False))
