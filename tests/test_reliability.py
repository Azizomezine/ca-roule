"""Offline tests for the reliability changes: eval call budget, saved error reasons, transient
API retries, and the greedy baseline the orchestrator, drafter and critic are held to.

No key, no network: scripted fake LLMs, fake SDK clients and Tracer(None).
"""

from __future__ import annotations

import json

import httpx
import httpx2
import pytest
from mistralai.client.errors import NoResponseError, SDKError
from test_agent_layer import Scripted, eval_world, greedy_answer, served_twice
from test_pipeline import ORIGIN, risk_table

from videplein import agent, evaluate, planner, tracing
from videplein import config as C
from videplein.store import Store


@pytest.fixture()
def store():
    s = Store(None)
    yield s
    s.close()


def orch(n: int) -> str:
    return json.dumps({"max_moves": n, "brief": "test brief"})


def review(verdict: str, *concerns: str) -> str:
    return json.dumps({"verdict": verdict, "concerns": list(concerns)})


def one_move(cands) -> str:
    c = cands[0]
    return json.dumps({"moves": [{"move_id": c["move_id"], "bikes": 1}], "rationale": "one", "confidence": "low"})


def run(store, llm, orchestrator=None, critic=None):
    snap = agent.Snapshot.from_risk(ORIGIN, risk_table())
    return agent.propose(store, tracing.Tracer(None), ORIGIN, snap=snap, llm=llm, llm_name="fake",
                         allow_untraced=True, orchestrator_llm=orchestrator, critic_llm=critic)


# --- 1. eval budget ---------------------------------------------------------------------

def test_eval_budget_allows_every_role_call():
    grid, stations, frames = eval_world()
    cands = planner.candidates(frames[ORIGIN])
    drafter = Scripted(served_twice(cands), greedy_answer(cands), greedy_answer(cands))
    roles = {"orchestrator": Scripted(orch(6)), "critic": Scripted(review("revise", "m01: check"))}
    df = evaluate.run_cases(grid, stations, frames, drafter, "fake", tracing.Tracer(None), allow_untraced=True,
                            log=lambda *_: None, roles=roles).set_index("arm")
    assert C.LLM_CALLS_PER_ORIGIN == 1 + C.LLM_MAX_ATTEMPTS + 1 + 1 == 5
    assert df.loc["llm", "llm_calls"] == C.LLM_CALLS_PER_ORIGIN  # orchestrator, 2 drafts, critic, revision
    assert df.loc["llm", "status"] == "proposed"


# --- 2. error reason ----------------------------------------------------------------------

def test_eval_error_keeps_reason_in_row_and_log():
    grid, stations, frames = eval_world()

    def broken(_messages):
        raise ValueError("boom " + "x" * 500)

    lines = []
    df = evaluate.run_cases(grid, stations, frames, broken, "fake", tracing.Tracer(None), allow_untraced=True,
                            log=lines.append).set_index("arm")
    assert df.loc["llm", "status"] == "error"
    reason = df.loc["llm", "reason"]
    assert reason.startswith("drafter: ValueError: boom") and len(reason) <= 300
    assert "ValueError: boom" in lines[-1]


# --- 3. transient retries -----------------------------------------------------------------

def sdk_error(status: int) -> SDKError:
    return SDKError("API error occurred", httpx2.Response(status, request=httpx2.Request("POST", "https://x")))


def httpx_status(status: int) -> httpx.HTTPStatusError:
    req = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
    return httpx.HTTPStatusError(str(status), request=req, response=httpx.Response(status, request=req))


@pytest.mark.parametrize("err,transient", [
    (sdk_error(429), True), (sdk_error(500), True), (sdk_error(503), True),
    (sdk_error(400), False), (sdk_error(401), False), (sdk_error(422), False),
    (httpx2.ReadTimeout("slow"), True), (httpx2.ConnectError("down"), True), (NoResponseError(), True),
    (httpx_status(429), True), (httpx_status(502), True), (httpx_status(404), False),
    (httpx.ReadTimeout("slow"), True), (httpx.ConnectError("down"), True),
    (ValueError("bad json"), False), (KeyError("choices"), False),
])
def test_is_transient(err, transient):
    assert agent.is_transient(err) is transient


class Flaky:
    def __init__(self, *outcomes):
        self.outcomes, self.calls = list(outcomes), 0

    def __call__(self):
        out = self.outcomes[self.calls]
        self.calls += 1
        if isinstance(out, BaseException):
            raise out
        return out


def test_with_retries_backs_off_then_succeeds():
    waits = []
    fn = Flaky(sdk_error(429), httpx2.ReadTimeout("slow"), "ok")
    assert agent.with_retries(fn, sleep=waits.append) == "ok"
    assert fn.calls == 3 and waits == list(C.LLM_TRANSIENT_DELAYS_S) == [1.0, 3.0]


def test_with_retries_gives_up_after_three_tries():
    waits = []
    fn = Flaky(sdk_error(503), sdk_error(503), sdk_error(503), "never")
    with pytest.raises(SDKError):
        agent.with_retries(fn, sleep=waits.append)
    assert fn.calls == 3 and waits == [1.0, 3.0]


def test_with_retries_raises_other_errors_at_once():
    waits = []
    fn = Flaky(sdk_error(401), "never")
    with pytest.raises(SDKError):
        agent.with_retries(fn, sleep=waits.append)
    assert fn.calls == 1 and waits == []


def test_mistral_llm_retries_inside_one_call(monkeypatch):
    import mistralai.client

    class Msg:
        content = '{"ok": true}'

    class Resp:
        choices = [type("Choice", (), {"message": Msg()})]
        usage = type("Usage", (), {"prompt_tokens": 7, "completion_tokens": 3})

    outcomes = Flaky(sdk_error(429), Resp())

    class FakeMistral:
        def __init__(self, api_key):
            self.chat = type("Chat", (), {"complete": staticmethod(lambda **kw: outcomes())})

    waits = []
    monkeypatch.setenv("MISTRAL_API_KEY", "test")
    monkeypatch.setattr(mistralai.client, "Mistral", FakeMistral)
    monkeypatch.setattr(agent.time, "sleep", waits.append)
    assert agent.mistral_llm([{"role": "user", "content": "hi"}]) == ('{"ok": true}', {"input": 7, "output": 3})
    assert outcomes.calls == 2 and waits == [1.0]


def test_openai_llm_retries_5xx_and_raises_4xx(monkeypatch):
    req = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")
    ok = httpx.Response(200, request=req, json={"choices": [{"message": {"content": "{}"}}],
                                                "usage": {"prompt_tokens": 1, "completion_tokens": 2}})
    replies = iter([httpx.Response(502, request=req), ok, httpx.Response(400, request=req)])
    waits = []
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.setattr(httpx, "post", lambda *a, **k: next(replies))
    monkeypatch.setattr(agent.time, "sleep", waits.append)
    assert agent.openai_llm([]) == ("{}", {"input": 1, "output": 2}) and waits == [1.0]
    with pytest.raises(httpx.HTTPStatusError):
        agent.openai_llm([])
    assert waits == [1.0]


# --- 4. held to the greedy baseline -------------------------------------------------------

def test_floor_raises_a_timid_orchestrator(store):
    cands = planner.candidates(risk_table())
    drafter = Scripted(greedy_answer(cands))
    res = run(store, drafter, orchestrator=Scripted(orch(1)))
    plan = res["agents"]["orchestrator"]
    assert agent.floor_moves(risk_table()) == 3  # three receivers above p_empty_60 0.5
    assert plan["max_moves"] == 3 and plan["floor"] == 3 and plan["floor_raised_from"] == 1
    assert "Use at most 3 moves" in drafter.calls[0][1]["content"]
    assert res["status"] == "proposed"


def test_floor_leaves_a_larger_choice_alone(store):
    cands = planner.candidates(risk_table())
    res = run(store, Scripted(greedy_answer(cands)), orchestrator=Scripted(orch(5)))
    plan = res["agents"]["orchestrator"]
    assert plan["max_moves"] == 5 and plan["floor_raised_from"] is None


def test_drafter_sees_the_greedy_baseline_before_the_candidates(store):
    cands = planner.candidates(risk_table())
    drafter = Scripted(greedy_answer(cands))
    run(store, drafter)
    user = drafter.calls[0][1]["content"]
    assert user.index(agent.BASELINE_MARKER) < user.index(agent.CANDS_MARKER)
    shown = json.loads(user.split(agent.BASELINE_MARKER, 1)[1].split("\n", 1)[0])
    assert shown["moves"] == planner.greedy(cands)
    assert "concrete reason" in user and "baseline" in agent.SYSTEM


def test_critic_sees_baseline_and_comparison_and_can_force_a_revision(store):
    cands = planner.candidates(risk_table())
    drafter = Scripted(one_move(cands), greedy_answer(cands))
    critic = Scripted(review("revise", "m01: serves fewer at-risk stations than the baseline"))
    res = run(store, drafter, critic=critic)
    user = critic.calls[0][1]["content"]
    assert agent.BASELINE_MARKER in user and agent.COMPARISON_MARKER in user
    cmp = json.loads(user.split(agent.COMPARISON_MARKER, 1)[1])
    assert cmp["fewer_at_risk_receivers"] and cmp["fewer_bikes"] and cmp["plan"]["moves"] == 1
    assert '"revise"' in agent.CRITIC and "fewer bikes" in agent.CRITIC
    assert len(drafter.calls) == 2 and res["agents"]["critic"]["revised"]
    assert res["vs_greedy"]["same_moves"] and not res["vs_greedy"]["fewer_bikes"]


def test_result_reports_plan_vs_greedy(store):
    cands = planner.candidates(risk_table())
    res = run(store, Scripted(one_move(cands)))
    v = res["vs_greedy"]
    base = planner.greedy(cands)
    assert v["baseline"]["moves"] == len(base) and v["baseline"]["bikes"] == sum(m["bikes"] for m in base)
    assert v["plan"] == {"moves": 1, "receivers": 1, "at_risk_receivers": 1, "bikes": 1}
    assert v["fewer_receivers"] and v["fewer_bikes"] and not v["same_moves"]
    assert store.proposal(res["id"])["vs_greedy"] == v


def test_invalid_run_still_reports_the_baseline(store):
    cands = planner.candidates(risk_table())
    res = run(store, Scripted(served_twice(cands), served_twice(cands)))
    assert res["status"] == "invalid" and res["vs_greedy"]["plan"]["moves"] == 0
    assert res["vs_greedy"]["baseline"]["moves"] == len(planner.greedy(cands))
