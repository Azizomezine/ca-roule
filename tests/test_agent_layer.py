"""Offline tests for the agent layer: guardrail retry, truck routes, evaluation.

No API key, no model, no data files: scripted fake LLMs and Tracer(None).
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest
from test_pipeline import ORIGIN, risk_table

from videplein import agent, approval, planner, simulate, tracing
from videplein import config as C
from videplein.store import Grid, Store


@pytest.fixture(scope="module")
def store():
    s = Store(None)
    yield s
    s.close()


class Scripted:
    """Fake LLM that answers from a script and records every message list it was sent."""

    def __init__(self, *answers: str):
        self.answers, self.calls = list(answers), []

    def __call__(self, messages):
        self.calls.append(messages)
        return self.answers[len(self.calls) - 1], {"input": 1, "output": 1}


def served_twice(cands):
    first = cands[0]
    same = [c for c in cands if c["to_id"] == first["to_id"]][:2]
    return json.dumps({"moves": [{"move_id": c["move_id"], "bikes": 1} for c in same], "confidence": "low",
                       "rationale": "two to the same receiver"})


def greedy_answer(cands):
    return json.dumps({"moves": planner.greedy(cands), "rationale": "fixed", "confidence": "medium"})


def run(store, llm):
    snap = agent.Snapshot.from_risk(ORIGIN, risk_table())
    return snap, agent.propose(store, tracing.Tracer(None), ORIGIN, snap=snap, llm=llm, llm_name="fake",
                               allow_untraced=True)


def test_right_first_time_makes_one_call(store):
    cands = planner.candidates(risk_table())
    llm = Scripted(greedy_answer(cands))
    _, res = run(store, llm)
    assert res["status"] == "proposed" and res["attempts"] == 1 and len(llm.calls) == 1
    assert res["rejected_reasons"] == []


def test_wrong_once_then_right_retries_with_the_exact_reason(store):
    cands = planner.candidates(risk_table())
    bad = served_twice(cands)
    reason = agent.validate(bad, cands)[1]
    assert "served twice" in reason
    llm = Scripted(bad, greedy_answer(cands))
    _, res = run(store, llm)
    assert res["status"] == "proposed" and res["attempts"] == 2 and len(llm.calls) == 2
    assert res["rejected_reasons"] == [reason]
    retry = llm.calls[1]
    assert retry[:2] == llm.calls[0]  # same system prompt and candidate list
    assert retry[2] == {"role": "assistant", "content": bad}
    assert retry[3]["role"] == "user" and reason in retry[3]["content"]
    assert store.status(res["id"]) == "proposed"
    assert store.proposal(res["id"])["attempts"] == 2


def test_wrong_twice_is_logged_invalid_after_two_calls(store):
    cands = planner.candidates(risk_table())
    unknown = json.dumps({"moves": [{"move_id": "m77", "bikes": 3}], "confidence": "high"})
    llm = Scripted(served_twice(cands), unknown, greedy_answer(cands))  # third answer must never be asked for
    _, res = run(store, llm)
    assert res["status"] == "invalid" and res["attempts"] == 2 and len(llm.calls) == 2
    assert "served twice" in res["reasons"][0] and "unknown move" in res["reason"]
    assert store.status(res["id"]) == "invalid"
    payload = json.loads(store.events(res["id"]).payload.iloc[-1])
    assert payload["attempts"] == 2 and len(payload["reasons"]) == 2


def test_model_never_sees_routing_coordinates():
    llm = Scripted(greedy_answer(planner.candidates(risk_table())))
    run(Store(None), llm)
    shown = json.loads(llm.calls[0][1]["content"].split(agent.CANDS_MARKER, 1)[1])
    assert shown and not set(planner.COORD_KEYS) & set(shown[0])


# --- trucks -----------------------------------------------------------------------------

def move(mid, to_id, lat_to, lon_to, deadline, bikes=3, lat_from=48.86, lon_from=2.35):
    return {"move_id": mid, "from_id": 100 + to_id, "from_name": f"D{to_id}", "to_id": to_id,
            "to_name": f"R{to_id}", "bikes": bikes, "distance_m": 0, "to_minutes_to_empty": deadline,
            "from_lat": lat_from, "from_lon": lon_from, "to_lat": lat_to, "to_lon": lon_to}


def test_trucks_cover_every_move_once_within_stop_limit():
    cands = planner.candidates(risk_table())
    plan = planner.greedy(cands)
    by_id = {c["move_id"]: c for c in cands}
    moves = [{**by_id[p["move_id"]], "bikes": p["bikes"]} for p in plan]
    trucks = planner.assign_trucks(moves, ORIGIN)
    drops = [s["move_id"] for t in trucks for s in t["stops"] if s["action"] == "drop"]
    assert sorted(drops) == sorted(m["move_id"] for m in moves)
    assert all(len(t["stops"]) <= 2 * C.STOPS_PER_TRUCK for t in trucks)
    for t in trucks:
        assert [s["action"] for s in t["stops"]] == ["pickup", "drop"] * (len(t["stops"]) // 2)
        assert [s["seq"] for s in t["stops"]] == list(range(1, len(t["stops"]) + 1))
        assert t["road_km"] >= 0 and pd.Timestamp(t["leave_by"]) >= ORIGIN


def test_most_urgent_receiver_is_dropped_first():
    # Six moves, same donor spot; receiver 1 empties in 15 min, the rest have slack.
    moves = [move(f"m{i}", i, 48.86 + 0.002 * i, 2.35, 15 if i == 6 else 120) for i in range(1, 7)]
    trucks = planner.assign_trucks(moves, ORIGIN)
    assert len(trucks) == 2 and all(len(t["stops"]) == 6 for t in trucks)
    urgent = next(t for t in trucks if any(s.get("station_id") == 6 for s in t["stops"]))
    assert urgent["stops"][1]["station_id"] == 6  # first drop of its truck


def test_leave_by_and_lateness():
    far = move("m1", 1, 48.88, 2.35, 15)  # ~2.2 km straight line, ~2.9 km by road
    [t] = planner.assign_trucks([far], ORIGIN)
    road_m = float(planner.haversine_m(48.86, 2.35, 48.88, 2.35)) * C.ROAD_FACTOR
    arrive = 2 * C.STOP_MINUTES + road_m / (C.TRUCK_SPEED_KMH * 1000 / 60)
    assert t["road_km"] == round(road_m / 1000, 2)
    assert t["late_min"] == round(arrive - 15) and t["leave_by_min"] == 0
    [t2] = planner.assign_trucks([move("m1", 1, 48.88, 2.35, 120)], ORIGIN)
    assert t2["late_min"] == 0 and t2["leave_by_min"] == round(120 - arrive)


def test_too_many_moves_for_the_fleet_is_refused():
    with pytest.raises(ValueError):
        planner.assign_trucks([move(f"m{i}", i, 48.86, 2.35, 60) for i in range(7)], ORIGIN)


def test_proposal_carries_trucks_and_dry_run_prints_them(store):
    cands = planner.candidates(risk_table())
    _, res = run(store, Scripted(greedy_answer(cands)))
    assert res["trucks"] and res["truck_assumptions"]["road_factor"] == C.ROAD_FACTOR
    assert sum(t["bikes"] for t in res["trucks"]) == res["bikes_total"]
    approval.decide(store, res["id"], "Moiz", approval.confirmation_phrase(res["id"]))
    msg = approval.execute(store, res["id"])
    assert "truck 1: leave by" in msg and "pickup" in msg and "drop" in msg


def test_dry_run_still_reads_old_proposals_without_trucks():
    lines = approval.dispatch_lines({"moves": [{"bikes": 2, "from_name": "A", "to_name": "B", "distance_m": 300}]})
    assert lines == ["  truck stop: 2 bikes A -> B (300 m)"]


# --- replay -----------------------------------------------------------------------------

def test_replay_reports_network_wide_minutes():
    index = pd.date_range(ORIGIN.tz_convert("UTC"), periods=8, freq="15min")
    bikes = np.array([[1, 0, 0, 0, 0, 0, 0, 0],  # receiver
                      [6, 6, 6, 6, 6, 6, 6, 6],  # donor
                      [0, 0, 0, 0, 0, 0, 0, 0]], dtype=float)  # untouched, empty all along
    grid = Grid(np.array([1, 10, 20]), index, bikes, 20 - bikes)
    none = simulate.replay(grid, ORIGIN, [], cap=np.full(3, 20.0))
    assert none["empty_min_all_without"] == none["empty_min_all_with"] == 15 * 15
    sim = simulate.replay(grid, ORIGIN, [{"to_id": 1, "from_id": 10, "bikes": 4}], cap=np.full(3, 20.0))
    assert sim["empty_min_all_with"] == 8 * 15  # only the untouched station stays empty
    assert sim["empty_min_with"] == 0  # touched-only metric unchanged


# --- three-arm evaluation ----------------------------------------------------------------

def eval_world():
    """Risk table from test_pipeline on a grid: receivers hit zero after the origin, donors full of bikes."""
    rt = risk_table()
    ids = rt.station_id.to_numpy()
    index = pd.date_range(ORIGIN.tz_convert("UTC") - pd.Timedelta(hours=24), periods=96 + 8, freq="15min")
    bikes = np.repeat(rt.bikes_now.to_numpy(dtype=float)[:, None], len(index), axis=1)
    receivers = rt.p_empty_60.to_numpy() > 0.5
    bikes[receivers, 96 + 1:] = 0  # receivers empty from the second slot after the origin
    docks = rt.capacity.to_numpy(dtype=float)[:, None] - bikes
    stations = rt[["station_id", "name", "lat", "lon", "capacity"]]
    return Grid(ids, index, bikes, docks), stations, {ORIGIN: rt}


def test_eval_invalid_llm_counts_as_none_and_is_reported():
    from videplein import evaluate

    grid, stations, frames = eval_world()
    cands = planner.candidates(frames[ORIGIN])
    liar = Scripted(served_twice(cands), served_twice(cands))
    df = evaluate.run_cases(grid, stations, frames, liar, "liar", tracing.Tracer(None), allow_untraced=True,
                            log=lambda *_: None)
    by = df.set_index("arm")
    assert list(df.arm) == ["none", "greedy", "llm"] and len(liar.calls) == 2
    assert by.loc["llm", "status"] == "invalid" and by.loc["llm", "counts_as_none"]
    assert by.loc["llm", "attempts"] == 2 and by.loc["llm", "llm_calls"] == 2
    assert by.loc["llm", "zero_bike_min"] == by.loc["none", "zero_bike_min"]
    assert by.loc["greedy", "zero_bike_min"] < by.loc["none", "zero_bike_min"]
    s = evaluate.summarize(df)
    assert s["per_arm"]["llm"]["counted_as_none"] == 1 and s["per_arm"]["llm"]["invalid_cases"]
    assert s["paired"]["llm_minus_none"]["zero_bike_min"]["total"] == 0
    assert s["paired"]["greedy_minus_none"]["zero_bike_min"]["total"] < 0


def test_eval_retry_success_matches_greedy_when_the_model_answers_greedy():
    from videplein import evaluate

    grid, stations, frames = eval_world()
    cands = planner.candidates(frames[ORIGIN])
    llm = Scripted(served_twice(cands), greedy_answer(cands))
    df = evaluate.run_cases(grid, stations, frames, llm, "fake", tracing.Tracer(None), allow_untraced=True,
                            log=lambda *_: None).set_index("arm")
    assert df.loc["llm", "status"] == "proposed" and df.loc["llm", "attempts"] == 2
    assert df.loc["llm", "zero_bike_min"] == df.loc["greedy", "zero_bike_min"]
    assert json.loads(df.loc["llm", "trucks_json"])


def test_bootstrap_ci_brackets_the_mean_and_is_seeded():
    from videplein import evaluate

    d = np.array([-90.0, -135, -60, 0, -30])
    mean, lo, hi = evaluate.bootstrap_ci(d)
    assert lo <= mean <= hi and mean == d.mean()
    assert evaluate.bootstrap_ci(d) == (mean, lo, hi)
    assert evaluate.bootstrap_ci(np.zeros(4)) == (0.0, 0.0, 0.0)


class FakeLangfuse:
    """Records dataset, experiment and score calls the way evaluate.log_langfuse makes them."""

    def __init__(self):
        self.items, self.runs, self.scores = {}, [], []

    def get_dataset(self, name):
        if not self.items:
            raise LookupError(name)
        items = [type("Item", (), {"id": k, "input": v["input"]}) for k, v in self.items.items()]
        return type("Dataset", (), {"items": items})

    def create_dataset(self, **kw):
        pass

    def create_dataset_item(self, **kw):
        self.items[kw["id"]] = kw

    def run_experiment(self, *, data, task, evaluators, run_name, **_):
        results = []
        for item in data:
            out = task(item=item)
            evals = [e for ev in evaluators for e in ev(input=item.input, output=out)]
            results.append((item.id, out, evals))
        self.runs.append((run_name, results))
        return type("Res", (), {"item_results": results, "experiment_id": run_name, "experiment_url": None})

    def create_score(self, **kw):
        self.scores.append(kw)

    def flush(self):
        pass


def test_langfuse_log_has_one_item_per_origin_and_one_run_per_arm():
    from videplein import evaluate

    grid, stations, frames = eval_world()
    cands = planner.candidates(frames[ORIGIN])
    df = evaluate.run_cases(grid, stations, frames, Scripted(greedy_answer(cands)), "fake", tracing.Tracer(None),
                            allow_untraced=True, log=lambda *_: None)
    df.loc[df.arm == "llm", "trace_id"] = "t" * 32
    fake = FakeLangfuse()
    out = evaluate.log_langfuse(fake, df, "test", log=lambda *_: None)
    assert len(fake.items) == 1 and [r[0] for r in fake.runs] == ["test none", "test greedy", "test llm"]
    assert set(out["runs"]) == {"none", "greedy", "llm"}
    llm_evals = {e.name: e.value for e in fake.runs[2][1][0][2]}
    assert llm_evals["valid_plan"] == 1.0 and llm_evals["validator_attempts"] == 1.0
    assert llm_evals["zero_bike_min_saved_vs_none"] > 0
    assert {s["name"] for s in fake.scores} >= {"eval_zero_bike_min", "eval_valid_plan"}
    assert all(s["trace_id"] == "t" * 32 for s in fake.scores)


def test_forecast_agent_reports_its_sql_timestral_call_and_scale(store):
    sql = [{"label": "Risk table read now (Store.risk_at)", "sql": "SELECT 1"}]
    snap = agent.Snapshot.from_risk(ORIGIN, risk_table(), sql=sql)
    res = agent.propose(store, tracing.Tracer(None), ORIGIN, snap=snap, llm=Scripted(greedy_answer(snap.candidates)),
                        llm_name="fake", allow_untraced=True)
    fa = res["agents"]["forecast_agent"]
    assert fa["sql"] == sql
    assert fa["timestral"] == {"model": C.MODEL_ID, "revision": C.MODEL_REVISION, "context_steps": C.CONTEXT,
                               "context_days": C.CONTEXT_DAYS, "horizon_steps": C.HORIZON, "horizon_min": 120,
                               "quantiles": [0.1, 0.5, 0.9], "quantiles_source": "stored in vp.forecast_steps",
                               "series": len(risk_table()), "covariates": False}
    assert set(fa["scale"]) == {"status_15m_rows", "stations_reporting", "stations", "forecast_step_rows",
                                "risk_rows", "stored_forecast_origins"}
    assert json.loads(store.events(res["id"]).payload.iloc[0])["agents"]["forecast_agent"]["sql"] == sql


def test_forecast_agent_without_sql_still_reports_the_call(store):
    res = run(store, Scripted(greedy_answer(agent.Snapshot.from_risk(ORIGIN, risk_table()).candidates)))[1]
    assert res["agents"]["forecast_agent"]["sql"] == []
    assert res["agents"]["forecast_agent"]["timestral"]["series"] == len(risk_table())
