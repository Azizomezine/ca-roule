"""Offline tests: no model download, no API key, no data files.

Synthetic stations around Chatelet: three about to run empty, two with spare bikes.
"""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from videplein import agent, approval, backtest, planner, risk, simulate, tracing
from videplein.forecast import BatchForecast
from videplein.store import Grid, Store

ORIGIN = pd.Timestamp("2026-11-20 08:00", tz="Europe/Paris")


def risk_table() -> pd.DataFrame:
    rows = [
        # id, name, lat, lon, bikes, docks, q50, min_q10, p_empty
        (1, "Receiver A", 48.8600, 2.3470, 1, 20, 0.0, 0.0, 0.9),
        (2, "Receiver B", 48.8610, 2.3480, 2, 18, 0.5, 0.0, 0.7),
        (3, "Receiver C", 48.8590, 2.3460, 1, 25, 0.2, 0.0, 0.6),
        (10, "Donor X", 48.8620, 2.3500, 20, 5, 18.0, 15.0, 0.0),
        (11, "Donor Y", 48.8580, 2.3440, 12, 10, 11.0, 9.0, 0.01),
    ]
    df = pd.DataFrame(rows, columns=["station_id", "name", "lat", "lon", "bikes_now", "docks_now",
                                     "q50_60", "min_q10_2h", "p_empty_60"])
    return df.assign(capacity=df.bikes_now + df.docks_now, q10_60=0.0, q90_60=df.q50_60 + 2,
                     p_full_60=0.0, minutes_to_empty=np.where(df.p_empty_60 > 0.5, 30.0, np.nan))


@pytest.fixture(scope="module")
def store():
    s = Store(None)
    yield s
    s.close()


def test_candidates_respect_donor_spare_and_radius():
    cands = planner.candidates(risk_table())
    assert cands, "expected candidate moves"
    assert {c["to_id"] for c in cands} == {1, 2, 3}
    assert {c["from_id"] for c in cands} <= {10, 11}
    for c in cands:
        assert 1 <= c["max_bikes"] <= c["from_spare"]
        assert c["distance_m"] <= 1500


def test_full_donor_beyond_nearest_becomes_a_relief_candidate_but_greedy_ignores_it():
    extra = pd.DataFrame([(12, "Full Z", 48.8650, 2.3520, 24, 1, 24.0, 20.0, 0.0)],
                         columns=["station_id", "name", "lat", "lon", "bikes_now", "docks_now",
                                  "q50_60", "min_q10_2h", "p_empty_60"])
    extra = extra.assign(capacity=25, q10_60=20.0, q90_60=25.0, p_full_60=0.8, minutes_to_empty=np.nan)
    rt = pd.concat([risk_table(), extra], ignore_index=True)
    cands = planner.candidates(rt, per_receiver=2)
    relief = [c for c in cands if c["kind"] == "relieves_full"]
    assert relief and all(c["from_id"] == 12 and c["from_p_full_60"] == 0.8 for c in relief)
    picked = {c["move_id"] for c in cands if c["from_id"] == 12}
    assert not picked & {m["move_id"] for m in planner.greedy(cands)}


def test_validator_accepts_greedy_plan_and_rejects_bad_answers():
    cands = planner.candidates(risk_table())
    plan = planner.greedy(cands)
    ok, reason = agent.validate(json.dumps({"moves": plan, "rationale": "r", "confidence": "high"}), cands)
    assert reason is None and ok["bikes_total"] == sum(m["bikes"] for m in plan)

    first = cands[0]
    bad = {
        "not json": "moves: m01",
        "unknown move": json.dumps({"moves": [{"move_id": "m99", "bikes": 1}], "confidence": "low"}),
        "too many bikes": json.dumps({"moves": [{"move_id": first["move_id"], "bikes": first["max_bikes"] + 1}],
                                      "confidence": "low"}),
        "bool bikes": json.dumps({"moves": [{"move_id": first["move_id"], "bikes": True}], "confidence": "low"}),
        "bad confidence": json.dumps({"moves": [{"move_id": first["move_id"], "bikes": 1}], "confidence": "sure"}),
        "empty": json.dumps({"moves": [], "confidence": "low"}),
    }
    for name, raw in bad.items():
        assert agent.validate(raw, cands)[0] is None, name

    same_receiver = [c for c in cands if c["to_id"] == first["to_id"]]
    assert len(same_receiver) > 1
    twice = [{"move_id": c["move_id"], "bikes": 1} for c in same_receiver[:2]]
    assert "twice" in agent.validate(json.dumps({"moves": twice, "confidence": "low"}), cands)[1]


def test_validator_blocks_overdrawing_a_donor():
    cands = planner.candidates(risk_table())
    by_donor: dict[int, list[dict]] = {}
    for c in cands:
        by_donor.setdefault(c["from_id"], []).append(c)
    donor_moves = max(by_donor.values(), key=len)
    picked, seen = [], set()
    for c in donor_moves:
        if c["to_id"] not in seen:
            seen.add(c["to_id"])
            picked.append({"move_id": c["move_id"], "bikes": c["max_bikes"]})
    spare = donor_moves[0]["from_spare"]
    assert sum(m["bikes"] for m in picked) > spare
    assert "spare" in agent.validate(json.dumps({"moves": picked, "confidence": "low"}), cands)[1]


def test_agent_refuses_untraced_run(store):
    snap = agent.Snapshot.from_risk(ORIGIN, risk_table())
    with pytest.raises(tracing.UntracedRunError):
        agent.propose(store, tracing.Tracer(None), ORIGIN, snap=snap, llm=agent.stub_llm, llm_name="stub")


def test_agent_proposes_and_logs_but_never_executes(store):
    snap = agent.Snapshot.from_risk(ORIGIN, risk_table())
    res = agent.propose(store, tracing.Tracer(None), ORIGIN, snap=snap, llm=agent.stub_llm,
                        llm_name="stub", allow_untraced=True)
    assert res["status"] == "proposed" and res["moves"]
    assert store.status(res["id"]) == "proposed"
    assert store.proposal(res["id"])["llm_model"] == "stub"


def test_agent_logs_invalid_model_answer(store):
    snap = agent.Snapshot.from_risk(ORIGIN, risk_table())
    liar = lambda _m: (json.dumps({"moves": [{"move_id": "m77", "bikes": 3}], "confidence": "high"}), {})  # noqa: E731
    res = agent.propose(store, tracing.Tracer(None), ORIGIN, snap=snap, llm=liar, llm_name="liar",
                        allow_untraced=True)
    assert res["status"] == "invalid" and "unknown move" in res["reason"]
    assert store.status(res["id"]) == "invalid"


def test_approval_gate(store):
    snap = agent.Snapshot.from_risk(ORIGIN, risk_table())
    run = lambda: agent.propose(store, tracing.Tracer(None), ORIGIN, snap=snap, llm=agent.stub_llm,  # noqa: E731
                                llm_name="stub", allow_untraced=True)["id"]
    a = run()
    with pytest.raises(approval.ApprovalError):
        approval.execute(store, a)  # not approved yet
    with pytest.raises(approval.ApprovalError):
        approval.decide(store, a, "  ", approval.confirmation_phrase(a))  # no name
    assert approval.decide(store, a, "Moiz", approval.confirmation_phrase(a)) == "approved"
    with pytest.raises(approval.ApprovalError):
        approval.decide(store, a, "Moiz", approval.confirmation_phrase(a))  # already decided
    msg = approval.execute(store, a)
    assert msg.startswith("DRY RUN") and store.status(a) == "executed_dry_run"
    with pytest.raises(approval.ApprovalError):
        approval.execute(store, a)  # twice

    b = run()
    assert approval.decide(store, b, "Moiz", "yes please") == "rejected"
    with pytest.raises(approval.ApprovalError):
        approval.execute(store, b)


def test_replay_shifts_receivers_up_and_donors_down():
    index = pd.date_range(ORIGIN.tz_convert("UTC"), periods=8, freq="15min")
    bikes = np.array([[1, 0, 0, 0, 0, 0, 0, 0],  # receiver: empty for 7 slots
                      [6, 6, 6, 6, 6, 6, 6, 6]], dtype=float)  # donor
    grid = Grid(np.array([1, 10]), index, bikes, 20 - bikes)
    moves = [{"to_id": 1, "from_id": 10, "bikes": 4}]
    sim = simulate.replay(grid, ORIGIN, moves, cap=np.array([20.0, 20.0]))
    assert sim["empty_min_without"] == 7 * 15
    assert sim["empty_min_with"] == 0
    assert sim["donors_emptied_min"] == 0
    assert sim["after"][1, 1] == 2 and sim["after"][1, 0] == 6  # arrives after the first slot

    full = np.array([[5] * 8, [20] * 8], dtype=float)  # donor full: no free dock all along
    g2 = Grid(np.array([1, 10]), index, full, np.array([[15] * 8, [0] * 8], dtype=float))
    s2 = simulate.replay(g2, ORIGIN, moves, cap=np.array([20.0, 20.0]))
    assert s2["full_min_without"] == 8 * 15 and s2["full_min_with"] == 15  # freed after the first slot

    big = simulate.replay(grid, ORIGIN, [{"to_id": 1, "from_id": 10, "bikes": 6}], cap=np.array([20.0, 20.0]))
    assert big["donors_emptied_min"] == 7 * 15  # draining the donor is counted, not hidden


def test_grid_until_sees_only_the_past():
    index = pd.date_range("2026-11-20 06:00", periods=12, freq="15min", tz="UTC")
    g = Grid(np.array([1]), index, np.arange(12, dtype=float)[None], np.zeros((1, 12)))
    origin = pd.Timestamp("2026-11-20 08:00", tz="UTC")
    assert g.until(origin).index.max() < origin
    assert g.window(origin, 2)[0].tolist() == [[8.0, 9.0]]


def test_prob_below_reads_the_quantile_curve():
    levels = np.round(np.linspace(0.01, 0.99, 21), 4)
    q = np.linspace(-1, 9, 21)[None, None, :].repeat(2, axis=1)  # one station, two steps
    p = risk.prob_below(BatchForecast(levels, q), 0.5)
    assert p.shape == (1, 2) and 0 < p[0, 0] < 0.5
    assert risk.prob_below(BatchForecast(levels, q + 100), 0.5)[0, 0] == 0.0


def test_top_k_hits_ignores_ineligible_stations():
    score = np.array([0.9, 0.8, 0.1, 0.7])
    eligible = np.array([False, True, True, True])
    label = np.array([True, True, False, False])
    assert backtest.top_k_hits(score, eligible, label, 1) == 1
    assert backtest.top_k_hits(score, eligible, label, 2) == 1
