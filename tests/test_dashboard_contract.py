"""Offline tests for the code changes the dashboard spec requires (design/SPEC.md, D3 and D4).

No key, no model: scripted fake LLMs and Tracer(None).
"""

from __future__ import annotations

import json

import httpx
import numpy as np
import pandas as pd
import pytest
from test_data_layer import replay_frame
from test_pipeline import ORIGIN, risk_table

from videplein import agent, approval, tracing
from videplein.store import Store


@pytest.fixture()
def store():
    s = Store(None)
    yield s
    s.close()


def propose(store, llm):
    snap = agent.Snapshot.from_risk(ORIGIN, risk_table())
    return agent.propose(store, tracing.Tracer(None), ORIGIN, snap=snap, llm=llm, llm_name="fake",
                         allow_untraced=True)


def greedy(_messages):
    return agent.stub_llm(_messages)


def test_reject_logs_rejected_even_when_the_reason_is_the_phrase(store):
    a = propose(store, greedy)["id"]
    assert approval.reject(store, a, "Moiz", approval.confirmation_phrase(a)) == "rejected"
    ev = store.events(a)
    assert list(ev.event) == ["proposed", "rejected"]
    assert ev.actor.iloc[-1] == "human:Moiz"
    assert json.loads(ev.payload.iloc[-1]) == {"reason": approval.confirmation_phrase(a)}
    with pytest.raises(approval.ApprovalError):
        approval.execute(store, a)
    with pytest.raises(approval.ApprovalError):
        approval.reject(store, a, "Moiz", "again")  # already decided


def test_reject_needs_a_name_and_a_reason(store):
    a = propose(store, greedy)["id"]
    with pytest.raises(approval.ApprovalError):
        approval.reject(store, a, " ", "too far")
    with pytest.raises(approval.ApprovalError):
        approval.reject(store, a, "Moiz", "  ")
    assert store.status(a) == "proposed"


def test_run_id_pins_origins_risk_and_band(store):
    o1 = pd.Timestamp("2026-11-28 07:00", tz="Europe/Paris")
    o2 = pd.Timestamp("2026-11-28 09:00", tz="Europe/Paris")
    frozen, later = "20261205T045046Z-663b8c", "20261206T000000Z-ffffff"
    store.write_risk(frozen, "holdout", replay_frame(o1).assign(p_empty_60=0.5))
    store.write_risk(later, "holdout", pd.concat([replay_frame(o1).assign(p_empty_60=0.25), replay_frame(o2)]))
    assert store.origins("holdout") == [o1, o2]
    assert store.origins("holdout", run_id=frozen) == [o1]
    assert (store.risk_at(o1).p_empty_60 == 0.25).all()  # latest by default, unchanged
    assert (store.risk_at(o1, run_id=frozen).p_empty_60 == 0.5).all()
    assert store.risk_at(o2, run_id=frozen).empty

    target = pd.date_range(o1.tz_convert("UTC"), periods=8, freq="15min")
    steps = lambda q: pd.DataFrame({"origin": o1, "station_id": 9, "step": np.arange(1, 9),  # noqa: E731
                                    "target_ts": target, "q10": q, "q50": q, "q90": q, "actual": 1.0})
    store.write_steps(frozen, steps(1.0))
    store.write_steps(later, steps(2.0))
    assert (store.band(o1, [9]).q50 == 2.0).all()
    assert (store.band(o1, [9], run_id=frozen).q50 == 1.0).all()


def test_run_id_is_quoted(store):
    assert store.origins("holdout", run_id="x' OR '1'='1") == []


class Failing:
    """First call answers with an invalid plan, second raises: the retry times out."""

    def __init__(self, first_exc=None):
        self.calls, self.first_exc = 0, first_exc

    def __call__(self, messages):
        self.calls += 1
        if self.first_exc is not None:
            raise self.first_exc
        if self.calls == 1:
            return json.dumps({"moves": [{"move_id": "m999", "bikes": 1}], "confidence": "low"}), {}
        raise httpx.ReadTimeout("timed out")


def test_failure_on_attempt_one_names_the_stage(store):
    req = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
    err = httpx.HTTPStatusError("429", request=req, response=httpx.Response(429, request=req))
    with pytest.raises(httpx.HTTPStatusError) as got:
        propose(store, Failing(err))
    assert got.value.attempt == 1 and got.value.rejected_reasons == []
    assert store.status(got.value.action_id) is None  # nothing logged for a failed call


def test_timeout_on_the_retry_keeps_attempt_one_reason(store):
    with pytest.raises(httpx.TimeoutException) as got:
        propose(store, Failing())
    assert got.value.attempt == 2
    assert len(got.value.rejected_reasons) == 1 and "unknown move" in got.value.rejected_reasons[0]

