"""Three-arm paired evaluation on the held-out week: no moves, greedy, LLM agent.

    uv run python -m videplein evaluate        # 28 origins, at most C.LLM_CALLS_PER_ORIGIN (5) LLM calls each

For each of the 28 held-out origins in results/replay.parquet, the three arms plan from
the same saved forecast (agent.Snapshot.from_risk) and are replayed on the same recorded
tape (simulate.replay on Store.matrix), so the only difference between arms is the plan:

- `none`: no moves;
- `greedy`: planner.greedy, the pre-registered baseline;
- `llm`: agent.propose with agent.default_llm(), through the validator and its one retry.
  An answer still invalid after the retry (or an API error) counts as `none` for that case,
  and the case is reported with its status, never dropped.

Outcomes are network-wide (every station on the grid), so arms that touch different
stations share one denominator. Paired differences per origin get a bootstrap 95% CI
over origins.

Ideas rebuilt, no code copied: GreenWave's two controllers stepping on one shared input
tape (rohanjain1648/GreenWave, apps/api/manager.py:36-84,129-168); BrowserDelta's paired
report with per-case rows for an inspector (jaykbpark/browser-use-compaction-co,
backend/browserdelta/eval/runner.py:34-152); SubStrata's per-item eval record with
prediction, outcome and arm (shivanshb828/daytona-hack, classifier.py:337-418), here as a
Langfuse dataset plus one experiment run per arm.

Writes results/agent_eval.json (summary) and results/agent_eval.parquet (one row per
origin and arm).
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone

import numpy as np
import pandas as pd

from . import agent, planner, risk, simulate
from . import config as C
from .store import Grid, Store
from .tracing import Tracer

ARMS = ("none", "greedy", "llm")
METRICS = ("zero_bike_min", "no_dock_min", "donor_emptied_min")
PAIRS = (("llm", "greedy"), ("greedy", "none"), ("llm", "none"))
LABEL_COLS = ("origin", "went_empty_60", "eligible", "actual_min_60")


class CountingLLM:
    """Wraps an LLM callable and counts real calls, so the budget is measured, not inferred."""

    def __init__(self, llm: agent.LLM):
        self.llm, self.calls = llm, 0

    def __call__(self, messages):
        self.calls += 1
        return self.llm(messages)

    def wrap(self, fn: agent.LLM) -> agent.LLM:
        """Count another role's calls on the same budget."""
        def call(messages):
            self.calls += 1
            return fn(messages)
        return call


def risk_frames(path=C.RESULTS / "replay.parquet") -> dict[pd.Timestamp, pd.DataFrame]:
    """The saved risk table per origin, without the outcome columns the planner must not see."""
    df = pd.read_parquet(path)
    return {pd.Timestamp(o): g.drop(columns=list(LABEL_COLS)).reset_index(drop=True)
            for o, g in df.groupby("origin", sort=True)}


def _short(moves: list[dict]) -> list[dict]:
    keep = ("move_id", "bikes", "from_id", "from_name", "to_id", "to_name", "distance_m", "kind")
    return [{k: m.get(k) for k in keep} for m in moves]


def plan_arm(arm: str, snap: agent.Snapshot, llm: CountingLLM | None, llm_name: str | None,
             tracer: Tracer, allow_untraced: bool, log_store: Store, roles: dict | None = None) -> dict:
    """Moves for one arm at one origin, plus the agent's status for the LLM arm."""
    cands = snap.candidates
    if arm == "none":
        return {"moves": [], "status": "none", "attempts": 0, "llm_calls": 0}
    if arm == "greedy":
        by_id = {c["move_id"]: c for c in cands}
        moves = [{**by_id[p["move_id"]], "bikes": p["bikes"]} for p in planner.greedy(cands)]
        return {"moves": moves, "status": "greedy", "attempts": 0, "llm_calls": 0,
                "trucks": planner.assign_trucks(moves, snap.origin) if moves else []}
    if not cands:
        return {"moves": [], "status": "no_candidates", "attempts": 0, "llm_calls": 0}
    before = llm.calls
    try:
        role_fns = {f"{r}_llm": llm.wrap(fn) for r, fn in (roles or {}).items()}
        res = agent.propose(log_store, tracer, snap.origin, snap=snap, llm=llm, llm_name=llm_name,
                            allow_untraced=allow_untraced, context={"eval": "three-arm", "arm": "llm"},
                            **role_fns)
    except Exception as err:  # an API failure is a reported case outcome, not a crash of the whole eval
        stage = getattr(err, "stage", None)  # set by agent.propose on the call that failed
        reason = (f"{stage}: " if stage else "") + f"{type(err).__name__}: {err}"
        return {"moves": [], "status": "error", "reason": reason[:300],
                "attempts": llm.calls - before, "llm_calls": llm.calls - before}
    out = {"status": res["status"], "attempts": res["attempts"], "llm_calls": llm.calls - before,
           "trace_id": res.get("trace_id"), "trace_url": res.get("trace_url"), "action_id": res["id"],
           "tokens_in": (res.get("tokens") or {}).get("input"), "tokens_out": (res.get("tokens") or {}).get("output"),
           "cost_usd": res.get("cost_usd")}
    if res["status"] == "proposed":
        return out | {"moves": res["moves"], "rationale": res.get("rationale"), "confidence": res.get("confidence"),
                      "trucks": res.get("trucks", []), "rejected_reasons": res.get("rejected_reasons", [])}
    return out | {"moves": [], "reason": res.get("reason"), "rejected_reasons": res.get("reasons", [])}


def run_cases(grid: Grid, stations: pd.DataFrame, frames: dict[pd.Timestamp, pd.DataFrame],
              llm: agent.LLM | None, llm_name: str | None, tracer: Tracer, allow_untraced: bool = False,
              arms: tuple[str, ...] = ARMS, log=print, roles: dict | None = None) -> pd.DataFrame:
    """One row per origin and arm. `llm` may be None when the llm arm is not requested."""
    counted = CountingLLM(llm) if llm is not None else None
    log_store = Store(None)  # eval runs never touch the dispatcher's action log
    rows, t0 = [], time.time()
    try:
        for i, (origin, frame) in enumerate(frames.items()):
            snap = agent.Snapshot.from_risk(origin, frame)
            cap = risk.capacity(grid.until(origin), stations)
            for arm in arms:
                p = plan_arm(arm, snap, counted, llm_name, tracer, allow_untraced, log_store, roles)
                sim = simulate.replay(grid, origin, p["moves"], cap)
                rows.append({
                    "origin": origin, "arm": arm, "status": p["status"],
                    "counts_as_none": arm == "llm" and p["status"] != "proposed",
                    "attempts": p["attempts"], "llm_calls": p["llm_calls"],
                    "tokens_in": p.get("tokens_in"), "tokens_out": p.get("tokens_out"), "cost_usd": p.get("cost_usd"),
                    "candidates": len(snap.candidates),
                    "moves": len(p["moves"]), "bikes": int(sum(m["bikes"] for m in p["moves"])),
                    "zero_bike_min": sim["empty_min_all_with"], "no_dock_min": sim["full_min_all_with"],
                    "donor_emptied_min": sim["donors_emptied_min"],
                    "zero_bike_min_no_moves": sim["empty_min_all_without"],
                    "no_dock_min_no_moves": sim["full_min_all_without"],
                    "touched_zero_bike_min_without": sim["empty_min_without"],
                    "touched_zero_bike_min_with": sim["empty_min_with"],
                    "reason": p.get("reason"),
                    "rejected_reasons": json.dumps(p.get("rejected_reasons", [])),
                    "rationale": p.get("rationale"), "confidence": p.get("confidence"),
                    "llm_model": llm_name if arm == "llm" else None,
                    "trace_id": p.get("trace_id"), "trace_url": p.get("trace_url"),
                    "moves_json": json.dumps(_short(p["moves"])),
                    "trucks_json": json.dumps(p.get("trucks", [])),
                })
            got = {r["arm"]: r for r in rows[-len(arms):]}
            log(f"[{i + 1:2d}/{len(frames)}] {origin:%a %d %H:%M}  " + "  ".join(
                f"{a}: {got[a]['zero_bike_min']} zero-bike min, {got[a]['moves']} moves"
                + (f" ({got[a]['status']}, {got[a]['attempts']} call(s))" if a == "llm" else "")
                + (f" [{(got[a]['reason'] or '')[:160]}]" if a == "llm" and got[a]["status"] == "error" else "")
                for a in arms) + f"  ({time.time() - t0:.0f}s)")
    finally:
        log_store.close()
    df = pd.DataFrame(rows)
    if counted is not None:
        assert counted.calls == int(df.llm_calls.sum()), "every LLM call must be attributed to a case"
        assert counted.calls <= C.LLM_CALLS_PER_ORIGIN * len(frames), "LLM budget exceeded"
    return df


def bootstrap_ci(d: np.ndarray, n: int = C.EVAL_BOOTSTRAP, seed: int = C.EVAL_SEED) -> tuple[float, float, float]:
    """Mean of the paired differences and its percentile 95% CI, resampling origins."""
    d = np.asarray(d, dtype=float)
    rng = np.random.default_rng(seed)
    means = d[rng.integers(0, len(d), size=(n, len(d)))].mean(axis=1)
    return float(d.mean()), float(np.percentile(means, 2.5)), float(np.percentile(means, 97.5))


def summarize(df: pd.DataFrame) -> dict:
    arms = [a for a in ARMS if a in set(df.arm)]
    per_arm = {}
    for a in arms:
        g = df[df.arm == a]
        per_arm[a] = {"cases": len(g), "moves": int(g.moves.sum()), "bikes": int(g.bikes.sum()),
                      **{m: int(g[m].sum()) for m in METRICS}}
        if a == "llm":
            per_arm[a] |= {
                "llm_calls": int(g.llm_calls.sum()),
                "retries": int((g.attempts > 1).sum()),
                "fixed_by_retry": int(((g.attempts > 1) & (g.status == "proposed")).sum()),
                "status": {k: int(v) for k, v in g.status.value_counts().items()},
                "counted_as_none": int(g.counts_as_none.sum()),
                "invalid_cases": [{"origin": str(r.origin), "status": r.status, "reason": r.reason}
                                  for r in g[g.counts_as_none].itertuples()],
            }
    wide = {m: df.pivot(index="origin", columns="arm", values=m) for m in METRICS}
    paired = {}
    for a, b in PAIRS:
        if a not in arms or b not in arms:
            continue
        key = f"{a}_minus_{b}"
        paired[key] = {}
        for m in METRICS:
            d = (wide[m][a] - wide[m][b]).to_numpy()
            mean, lo, hi = bootstrap_ci(d)
            paired[key][m] = {"mean_per_origin": round(mean, 1), "ci95": [round(lo, 1), round(hi, 1)],
                              "total": int(d.sum()), "a_lower": int((d < 0).sum()), "a_higher": int((d > 0).sum()),
                              "tied": int((d == 0).sum())}
    return {
        "origins": int(df.origin.nunique()),
        "arms": arms,
        "metric_units": "station-minutes over all stations on the grid, 2 h after each origin (15-min slots)",
        "lower_is_better": list(METRICS),
        "per_arm": per_arm,
        "paired": paired,
        "bootstrap": {"resamples": C.EVAL_BOOTSTRAP, "seed": C.EVAL_SEED, "unit": "origin", "ci": "percentile 95%"},
        "replay_caveat": ("A delivery shifts the station's recorded curve (capped at capacity), a pickup lowers "
                          "the donor's (floored at 0). Riders who would have taken the extra bikes are not "
                          "modelled, so this counts slots with zero bikes, not lost trips."),
        "llm_invalid_rule": "an LLM plan still invalid after the one retry, or an API error, counts as no moves",
    }


def table(summary: dict) -> str:
    """Plain-text report: per-arm totals, then paired differences with CIs."""
    lines = [f"{'arm':8s} {'moves':>6s} {'bikes':>6s} {'zero-bike min':>14s} {'no-dock min':>12s} {'donor emptied':>14s}"]
    for a, s in summary["per_arm"].items():
        lines.append(f"{a:8s} {s['moves']:6d} {s['bikes']:6d} {s['zero_bike_min']:14d} {s['no_dock_min']:12d} "
                     f"{s['donor_emptied_min']:14d}")
    lines.append("")
    lines.append("paired, per origin (a - b; negative = a better)  mean [95% CI]  total  a lower/higher/tied")
    for key, ms in summary["paired"].items():
        for m, v in ms.items():
            lines.append(f"{key:16s} {m:18s} {v['mean_per_origin']:8.1f} [{v['ci95'][0]:.1f}, {v['ci95'][1]:.1f}]"
                         f"  {v['total']:7d}  {v['a_lower']}/{v['a_higher']}/{v['tied']}")
    if "llm" in summary["per_arm"]:
        s = summary["per_arm"]["llm"]
        lines.append("")
        lines.append(f"llm: {s['llm_calls']} calls, {s['retries']} cases retried, {s['fixed_by_retry']} fixed by "
                     f"the retry, {s['counted_as_none']} counted as no moves; status {s['status']}")
    return "\n".join(lines)


# --- Langfuse: one dataset item per origin, one experiment run per arm ---------------------

def _item_id(origin: pd.Timestamp) -> str:
    return f"vp-heldout-{origin.tz_convert(C.TZ):%Y%m%d-%H%M}"


def scores_for(row: dict, none_row: dict) -> list[dict]:
    """Outcome scores for one case (lower minutes are better; *_saved_vs_none higher is better)."""
    out = [{"name": m, "value": float(row[m])} for m in METRICS]
    out += [{"name": "zero_bike_min_saved_vs_none", "value": float(none_row["zero_bike_min"] - row["zero_bike_min"])},
            {"name": "no_dock_min_saved_vs_none", "value": float(none_row["no_dock_min"] - row["no_dock_min"])},
            {"name": "moves", "value": float(row["moves"])}]
    if row["arm"] == "llm":
        out += [{"name": "valid_plan", "value": float(row["status"] == "proposed"),
                 "comment": row.get("reason")},
                {"name": "validator_attempts", "value": float(row["attempts"])}]
    return out


def log_langfuse(client, df: pd.DataFrame, run_label: str, log=print) -> dict:
    """Upsert the dataset (one item per origin) and record one experiment run per arm.

    The task returns the case's recorded plan (no new LLM calls); evaluators attach the
    replay outcomes as scores. The LLM arm's own agent trace also gets the outcome scores."""
    from langfuse import Evaluation

    try:
        client.get_dataset(C.EVAL_DATASET)
    except Exception:  # not found: create it
        client.create_dataset(name=C.EVAL_DATASET, description=(
            "Vide/Plein held-out week: 28 forecast moments (28 Nov to 4 Dec 2026, 07:00/09:00/12:00/17:00 Paris). "
            "Input: what the planner saw. Expected output: the no-move outcome on the recorded tape."),
            metadata={"source": "results/replay.parquet", "forecast_model": C.MODEL_ID})
    rows = {(r["origin"], r["arm"]): r for r in df.to_dict("records")}
    origins = sorted(df.origin.unique())
    for o in origins:
        none = rows[(o, "none")]
        client.create_dataset_item(
            dataset_name=C.EVAL_DATASET, id=_item_id(pd.Timestamp(o)),
            input={"origin": str(o), "candidates": int(none["candidates"])},
            expected_output={"zero_bike_min_no_moves": int(none["zero_bike_min_no_moves"]),
                             "no_dock_min_no_moves": int(none["no_dock_min_no_moves"])},
            metadata={"origin": str(o)})
    items = client.get_dataset(C.EVAL_DATASET).items
    items = [it for it in items if it.id in {_item_id(pd.Timestamp(o)) for o in origins}]
    by_item = {_item_id(pd.Timestamp(o)): o for o in origins}
    results = {}
    for arm in sorted(set(df.arm), key=ARMS.index):
        def task(*, item, arm=arm, **_):
            r = rows[(by_item[item.id], arm)]
            return {"arm": arm, "status": r["status"], "attempts": int(r["attempts"]),
                    "moves": json.loads(r["moves_json"]), "bikes": int(r["bikes"]),
                    "agent_trace_id": r.get("trace_id"), "reason": r.get("reason")}

        def evaluator(*, input, output, arm=arm, **_):
            o = pd.Timestamp(input["origin"])
            o = next(x for x in origins if pd.Timestamp(x) == o)
            return [Evaluation(**s) for s in scores_for(rows[(o, arm)], rows[(o, "none")])]

        res = client.run_experiment(
            name="vide-plein three-arm eval", run_name=f"{run_label} {arm}",
            description=f"arm={arm}: plan replayed on the recorded tape, outcomes over all stations",
            data=items, task=task, evaluators=[evaluator], max_concurrency=4,
            metadata={"arm": arm, "run": run_label})
        results[arm] = {"items": len(res.item_results), "experiment_id": res.experiment_id,
                        "url": res.experiment_url}
        log(f"langfuse: {arm} run '{run_label} {arm}' with {len(res.item_results)} items")
    for r in rows.values():  # outcome back onto the real agent trace too
        if r["arm"] == "llm" and r.get("trace_id"):
            for s in scores_for(r, rows[(r["origin"], "none")]):
                client.create_score(trace_id=r["trace_id"], name=f"eval_{s['name']}", value=s["value"])
    client.flush()
    return {"dataset": C.EVAL_DATASET, "run_label": run_label, "runs": results}


def readback(since: datetime, until: datetime | None = None) -> dict:
    """Count what Langfuse Cloud really stored since `since`, from the public read API
    (v3 scores, v2 observations; the older /traces/{id} and /scores reads are gone)."""
    import httpx

    host = os.environ.get("LANGFUSE_HOST", os.environ.get("LANGFUSE_BASE_URL", "https://cloud.langfuse.com"))
    auth = (os.environ["LANGFUSE_PUBLIC_KEY"], os.environ["LANGFUSE_SECRET_KEY"])
    until = until or datetime.now(timezone.utc)
    iso = lambda t: t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")  # noqa: E731

    def pages(path: str, params: dict) -> list[dict]:
        out, cursor = [], None
        with httpx.Client(base_url=host, auth=auth, timeout=60) as h:
            for _ in range(200):
                r = h.get(path, params=params | ({"cursor": cursor} if cursor else {}))
                r.raise_for_status()
                body = r.json()
                out += body.get("data", [])
                cursor = (body.get("meta") or {}).get("cursor")
                if not cursor:
                    break
        return out

    scores = pages("/api/public/v3/scores", {"fromTimestamp": iso(since), "toTimestamp": iso(until), "limit": 100})
    obs = pages("/api/public/v2/observations", {"fields": "core,basic,usage", "fromStartTime": iso(since),
                                                "toStartTime": iso(until), "limit": 1000})
    with httpx.Client(base_url=host, auth=auth, timeout=60) as h:
        r = h.get("/api/public/dataset-items", params={"datasetName": C.EVAL_DATASET, "limit": 1})
        dataset_items = (r.json().get("meta") or {}).get("totalItems") if r.status_code == 200 else f"HTTP {r.status_code}"
    by_name: dict[str, int] = {}
    for s in scores:
        by_name[s["name"]] = by_name.get(s["name"], 0) + 1
    obs_by_name: dict[str, int] = {}
    for o in obs:
        obs_by_name[o.get("name") or "?"] = obs_by_name.get(o.get("name") or "?", 0) + 1
    return {"since": iso(since), "until": iso(until), "dataset": C.EVAL_DATASET, "dataset_items": dataset_items,
            "scores": len(scores), "scores_by_name": by_name,
            "observations": len(obs), "observations_by_name": obs_by_name,
            "generations": sum(1 for o in obs if o.get("type") == "GENERATION")}


def run(arms: tuple[str, ...] = ARMS, allow_untraced: bool = False, langfuse: bool = True,
        limit: int | None = None, log=print) -> dict:
    from . import tracing

    store = Store.configured()
    try:
        if store.df("SELECT count() AS n FROM vp.status_15m").n[0] == 0:
            store.load()
        grid, stations = store.matrix(), store.stations()
    finally:
        store.close()
    frames = risk_frames()
    if limit:
        frames = dict(list(frames.items())[:limit])
    tracer = tracing.from_env()
    llm, llm_name = agent.default_llm() if "llm" in arms else (None, None)
    started = datetime.now(timezone.utc)
    log(f"{len(frames)} origins, arms {arms}, llm {llm_name}, traced {tracer.enabled}")
    # Same four roles as the dashboard: the orchestrator and critic use the same model as the drafter.
    roles = ({"orchestrator": agent.default_llm("orchestrator")[0], "critic": agent.default_llm("critic")[0]}
             if llm is not None and llm is not agent.stub_llm else None)
    df = run_cases(grid, stations, frames, llm, llm_name, tracer, allow_untraced, arms, log, roles)
    summary = summarize(df) | {"llm_model": llm_name, "forecast_model": C.MODEL_ID,
                               "stations_on_grid": int(len(grid.station_ids)),
                               "started_utc": started.isoformat(timespec="seconds")}
    if langfuse and tracer.enabled:
        label = f"{'smoke' if limit else 'eval'} {started:%Y-%m-%d %H:%M}Z"
        summary["langfuse"] = log_langfuse(tracer.client, df, label, log)
    C.RESULTS.mkdir(exist_ok=True)
    if limit is None:
        (C.RESULTS / "agent_eval.json").write_text(json.dumps(summary, indent=2, default=str))
        df.to_parquet(C.RESULTS / "agent_eval.parquet", index=False)
    log(table(summary))
    return summary
