"""Prescription step: Mistral Large 4 reads the risk table and picks truck moves.

The agent can only *propose*. It chooses among moves the planner already proved
possible; a deterministic validator re-checks the answer; the proposal is written to
the ClickHouse action log as `proposed` and stops there (see approval.py).

Structure from guillaumevele/ahead-of-time-demo (MIT), aot/agent.py. The single retry
with the validator's reason is the idea of Nerve's validated query plan
(shrikantwagh/nerve-iot-telemetry, backend/api/nerve/ai/query_POST.xs:497-634, violations
returned to the caller as text), rebuilt here; no code copied.
"""

from __future__ import annotations

import functools
import json
import os
import time
import uuid
from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd

from . import config as C
from . import forecast as F
from . import planner, risk
from .store import Grid, Store, history_sql
from .tracing import Tracer, require

BUDGET = C.TRUCKS * C.STOPS_PER_TRUCK

SYSTEM = (
    "You are the dispatcher's assistant for Velib' Metropole bike-share in Paris. A forecast "
    "says which stations will probably run out of bikes in the next hour. You receive a list "
    "of candidate truck moves (from a station with spare bikes to a station at risk). Every "
    "number in the list was computed by code; do not invent stations or numbers. Choose at "
    f"most {BUDGET} moves ({C.TRUCKS} trucks, {C.STOPS_PER_TRUCK} stops each). Prefer the "
    "stations most likely to run empty soonest, short distances, and never serve the same "
    "receiving station twice. A donor with a high from_p_full_60 is about to have no free dock: "
    "taking bikes from it fixes two problems with one stop (kind \"relieves_full\"), so prefer "
    "it when the extra distance is small. You also get a baseline draft from the greedy rule (riskiest "
    "receiver first, nearest donor). Keep the baseline unless you can name a concrete reason for each change: "
    "a riskier station, a shorter move, or a donor about to fill up. Give that reason in the rationale. "
    "Serving fewer at-risk stations or moving fewer bikes than the baseline without a reason makes the plan "
    "worse. Each move also gives the receiver's forecast range in 60 "
    "minutes (to_q10_60 to to_q90_60) and the bikes needed to keep it stocked at the median "
    "(bikes_for_median) and if it drains fast (bikes_for_q10); say in the rationale which case the plan "
    "covers. You cannot execute anything: a human dispatcher reviews your "
    'plan. Answer with one JSON object: {"moves": [{"move_id": "m01", "bikes": 5}, ...], '
    '"rationale": "<three sentences at most, mention the uncertainty>", "confidence": '
    '"low" | "medium" | "high"}. "bikes" must be between 1 and that move\'s max_bikes.'
)

LLM = Callable[[list[dict]], tuple[str, dict]]

CANDS_MARKER = "Candidate moves (JSON):\n"
BASELINE_MARKER = "Baseline draft from the greedy rule (JSON):\n"
COMPARISON_MARKER = "Plan against the baseline, computed by code (JSON):\n"

RETRY = ("The validator rejected your previous answer: {reason}. Nothing was dispatched. "
         "Answer again with one corrected JSON object in the same format, choosing only "
         "move ids from the candidate list above and respecting every rule.")


ORCHESTRATOR = (
    "ROLE: orchestrator. You lead a small team that keeps Velib' stations in Paris from running "
    "empty. A forecast agent has already run Timestral on every station and listed the legal truck "
    f"moves. You do not pick moves. You decide how many of the {BUDGET} available truck stops to use "
    "this hour and write a short brief for the drafter, who picks the moves, and the critic, who "
    "checks them. Use fewer stops when few stations are at real risk. Answer with one JSON object: "
    '{"max_moves": <integer 1 to ' + str(BUDGET) + '>, "brief": "<two sentences: what matters most '
    'this hour and what the critic should watch for>"}.'
)

CRITIC = (
    "ROLE: critic. You check a drafted Velib' truck plan against the forecast before a human sees "
    "it. Every number was computed by code. Flag only concrete problems, naming the move id: a "
    "receiver whose to_p_empty_60 is low (below 0.3) while a riskier receiver is left out, a donor "
    "that would be left nearly empty (from_bikes_now minus bikes below 3), a distance above 2,000 m "
    "when a nearer donor exists, or a rationale that does not mention the uncertainty. You also get the "
    "greedy baseline plan and a comparison computed by code. Answer \"revise\" when the plan serves fewer "
    "at-risk stations or moves fewer bikes than the baseline and the rationale gives no concrete reason "
    "(a riskier station, a shorter move, a donor about to fill up). You cannot "
    'approve or execute anything. Answer with one JSON object: {"verdict": "pass" | "revise", '
    '"concerns": ["<move id>: <problem>", ...]}. Use "pass" with an empty list when nothing is wrong.'
)

REVISE = ("The critic reviewed your validated plan and asked for a revision: {concerns}. Nothing was "
          "dispatched. Answer again with one JSON object in the same format, fixing these points and "
          "respecting every rule.")


def stub_orchestrator(messages: list[dict]) -> tuple[str, dict]:
    """Offline orchestrator: use every stop."""
    return json.dumps({"max_moves": BUDGET, "brief": "Offline plan: use every stop, riskiest stations "
                       "first."}), {"input": 0, "output": 0}


def stub_critic(messages: list[dict]) -> tuple[str, dict]:
    """Offline critic: passes the validated plan unchanged."""
    return json.dumps({"verdict": "pass", "concerns": []}), {"input": 0, "output": 0}


def read_brief(raw: str) -> dict:
    """The orchestrator's answer, clamped. An unreadable answer falls back to the full budget."""
    try:
        d = json.loads(raw)
        n = d.get("max_moves")
        if not isinstance(n, int) or isinstance(n, bool):
            raise ValueError("max_moves is not an integer")
        return {"max_moves": max(1, min(BUDGET, n)), "brief": str(d.get("brief", ""))[:400], "fallback": False}
    except (ValueError, AttributeError, json.JSONDecodeError) as e:
        return {"max_moves": BUDGET, "brief": f"Orchestrator answer unreadable ({e}); full budget used.",
                "fallback": True}


def read_review(raw: str) -> dict:
    try:
        d = json.loads(raw)
        verdict = d.get("verdict")
        concerns = [str(c)[:200] for c in d.get("concerns", []) if c][:6]
        if verdict not in ("pass", "revise"):
            raise ValueError(f"verdict {verdict!r}")
        return {"verdict": verdict if concerns or verdict == "pass" else "pass", "concerns": concerns}
    except (ValueError, AttributeError, TypeError, json.JSONDecodeError) as e:
        return {"verdict": "unreadable", "concerns": [f"critic answer unreadable ({e})"]}


def floor_moves(risk_df: pd.DataFrame) -> int:
    """Stops the plan may not go below: receivers with p_empty_60 above C.FLOOR_P_EMPTY, up to the budget."""
    return min(BUDGET, int((planner.receivers(risk_df).p_empty_60 > C.FLOOR_P_EMPTY).sum()))


def apply_floor(plan: dict, floor: int) -> dict:
    """max_moves = max(orchestrator's value, floor); records when the floor raised it."""
    if plan["max_moves"] >= floor:
        return plan | {"floor": floor, "floor_raised_from": None}
    return plan | {"max_moves": floor, "floor": floor, "floor_raised_from": plan["max_moves"]}


def plan_stats(moves: list[dict], cands: list[dict]) -> dict:
    """Receivers served, at-risk receivers served (p_empty_60 above C.FLOOR_P_EMPTY) and bikes moved."""
    by_id = {c["move_id"]: c for c in cands}
    full = [by_id[m["move_id"]] | {"bikes": m["bikes"]} for m in moves if m["move_id"] in by_id]
    return {"moves": len(full), "receivers": len({m["to_id"] for m in full}),
            "at_risk_receivers": len({m["to_id"] for m in full if m["to_p_empty_60"] > C.FLOOR_P_EMPTY}),
            "bikes": int(sum(m["bikes"] for m in full))}


def vs_greedy(moves: list[dict], baseline: list[dict], cands: list[dict]) -> dict:
    """Plan against the greedy baseline, computed by code for the critic, the trace and the dashboard."""
    p, b = plan_stats(moves, cands), plan_stats(baseline, cands)
    return {"plan": p, "baseline": b,
            "fewer_at_risk_receivers": p["at_risk_receivers"] < b["at_risk_receivers"],
            "fewer_receivers": p["receivers"] < b["receivers"], "fewer_bikes": p["bikes"] < b["bikes"],
            "same_moves": sorted((m["move_id"], m["bikes"]) for m in moves)
                          == sorted((m["move_id"], m["bikes"]) for m in baseline)}


def critic_view(proposal: dict) -> dict:
    keep = ("move_id", "bikes", "kind", "from_name", "from_bikes_now", "from_spare", "from_p_full_60",
            "to_name", "to_bikes_now", "to_p_empty_60", "to_minutes_to_empty", "distance_m")
    return {"moves": [{k: m[k] for k in keep if k in m} for m in proposal["moves"]],
            "rationale": proposal["rationale"], "confidence": proposal["confidence"]}


def cost_usd(usage: dict, model: str | None) -> float | None:
    """Cost of one call: environment prices if set, else the published price table, else None."""
    pin, pout = os.environ.get("LLM_PRICE_IN_PER_M"), os.environ.get("LLM_PRICE_OUT_PER_M")
    if not (pin and pout):
        if model not in C.LLM_PRICES_PER_M:
            return None
        pin, pout = C.LLM_PRICES_PER_M[model]
    return usage.get("input", 0) * float(pin) / 1e6 + usage.get("output", 0) * float(pout) / 1e6


def prompt_view(cands: list[dict]) -> list[dict]:
    """What the model sees of each candidate: everything except the routing coordinates."""
    return [{k: v for k, v in c.items() if k not in planner.COORD_KEYS} for c in cands]


def is_transient(err: BaseException) -> bool:
    """HTTP 429 or 5xx, a timeout, or a dropped connection, from the Mistral SDK (mistralai 3.x on httpx2)
    or from httpx. Anything else (400, 401, a bad answer) is not worth a second try."""
    status = getattr(err, "status_code", None)  # mistralai.client.errors.MistralError (SDKError and friends)
    if status is None:
        status = getattr(getattr(err, "response", None), "status_code", None)  # httpx.HTTPStatusError
    if isinstance(status, int):
        return status == 429 or 500 <= status < 600
    transport: tuple[type[BaseException], ...] = (TimeoutError, ConnectionError)
    try:
        import httpx
        transport += (httpx.TransportError,)  # timeouts, connect and read errors
    except ImportError:
        pass
    try:
        import httpx2
        transport += (httpx2.TransportError,)
    except ImportError:
        pass
    try:
        from mistralai.client.errors import NoResponseError
        transport += (NoResponseError,)
    except ImportError:
        pass
    return isinstance(err, transport)


def with_retries(fn: Callable[[], object], delays: tuple[float, ...] = C.LLM_TRANSIENT_DELAYS_S,
                 sleep: Callable[[float], None] | None = None):
    """Run fn; on a transient failure wait and try again (len(delays) + 1 tries in all). Others raise at once."""
    for wait in (*delays, None):
        try:
            return fn()
        except Exception as e:
            if wait is None or not is_transient(e):
                raise
            (sleep or time.sleep)(wait)
    raise AssertionError("unreachable")


def mistral_llm(messages: list[dict], effort: str | None = None) -> tuple[str, dict]:
    from mistralai.client import Mistral

    client = Mistral(api_key=os.environ["MISTRAL_API_KEY"])
    extra = {"reasoning_effort": effort} if effort else {}
    r = with_retries(lambda: client.chat.complete(model=C.LLM_MODEL, messages=messages, temperature=0, top_p=1,
                                                  response_format={"type": "json_object"}, **extra))
    usage = {"input": r.usage.prompt_tokens, "output": r.usage.completion_tokens}
    content = r.choices[0].message.content
    if not isinstance(content, str):
        content = "".join(getattr(c, "text", "") for c in content if getattr(c, "type", "") == "text")
    return content, usage


def openai_llm(messages: list[dict]) -> tuple[str, dict]:
    """Stand-in for testing before Mistral credits arrive. Same contract as mistral_llm."""
    import httpx

    def post() -> dict:
        r = httpx.post("https://api.openai.com/v1/chat/completions", timeout=120,
                       headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"},
                       json={"model": C.OPENAI_MODEL, "messages": messages, "temperature": 0,
                             "response_format": {"type": "json_object"}})
        r.raise_for_status()
        return r.json()

    body = with_retries(post)
    return body["choices"][0]["message"]["content"], {"input": body["usage"]["prompt_tokens"],
                                                      "output": body["usage"]["completion_tokens"]}


def stub_llm(messages: list[dict]) -> tuple[str, dict]:
    """Offline stand-in: answers with the greedy plan. Used by tests and when no key is set."""
    user = next(m["content"] for m in messages if m["role"] == "user" and CANDS_MARKER in m["content"])
    cands = json.loads(user.split(CANDS_MARKER, 1)[1])
    plan = planner.greedy(cands)
    return json.dumps({"moves": plan, "rationale": "Greedy baseline (no language model): highest "
                       "risk first, nearest donor.", "confidence": "medium"}), {"input": 0, "output": 0}


def default_llm(role: str = "drafter") -> tuple[LLM, str]:
    """Mistral if its key is set; OpenAI as a labelled stand-in; else the offline greedy stub.
    For Mistral, `role` picks the reasoning effort (config.REASONING_EFFORT)."""
    if os.environ.get("MISTRAL_API_KEY"):
        return functools.partial(mistral_llm, effort=C.REASONING_EFFORT.get(role)), C.LLM_MODEL
    if os.environ.get("OPENAI_API_KEY"):
        return openai_llm, f"openai:{C.OPENAI_MODEL}"
    return stub_llm, "stub-greedy"


def validate(raw: str, cands: list[dict], budget: int = BUDGET) -> tuple[dict | None, str | None]:
    """Guardrail. Returns (proposal, None) or (None, reason)."""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as e:
        return None, f"not JSON: {e}"
    if not isinstance(data, dict) or not isinstance(data.get("moves"), list):
        return None, "expected an object with a 'moves' list"
    by_id = {c["move_id"]: c for c in cands}
    moves, served, drawn = [], set(), {}
    for m in data["moves"]:
        c = by_id.get(m.get("move_id")) if isinstance(m, dict) else None
        if c is None:
            return None, f"unknown move {m!r}"
        b = m.get("bikes")
        if not isinstance(b, int) or isinstance(b, bool) or not 1 <= b <= c["max_bikes"]:
            return None, f"{c['move_id']}: bikes must be an integer from 1 to {c['max_bikes']}"
        if c["to_id"] in served:
            return None, f"{c['to_name']} is served twice"
        drawn[c["from_id"]] = drawn.get(c["from_id"], 0) + b
        if drawn[c["from_id"]] > c["from_spare"]:
            return None, f"{c['from_name']} would give more than its {c['from_spare']} spare bikes"
        served.add(c["to_id"])
        moves.append({**c, "bikes": b})
    if not moves:
        return None, "no moves proposed"
    if len(moves) > budget:
        return None, f"{len(moves)} moves exceed the budget of {budget}"
    if data.get("confidence") not in ("low", "medium", "high"):
        return None, "confidence must be low, medium or high"
    return {
        "action": "rebalance_velib",
        "moves": moves,
        "bikes_total": int(sum(m["bikes"] for m in moves)),
        "rationale": str(data.get("rationale", ""))[:800],
        "confidence": data["confidence"],
    }, None


@dataclass
class Snapshot:
    """Everything the agent saw at one origin."""

    origin: pd.Timestamp
    history: Grid | None  # None when rebuilt from results/replay.parquet
    fc: F.BatchForecast | None
    risk: pd.DataFrame
    candidates: list[dict]
    sql: list[dict] | None = None  # [{"label", "sql"}]: the queries that produced `risk`
    forecast_params: dict | None = None

    @classmethod
    def from_risk(cls, origin: pd.Timestamp, risk_df: pd.DataFrame, sql: list[dict] | None = None) -> "Snapshot":
        """Rebuild from a saved risk table (the dashboard replays the backtest's forecasts).
        `sql` is what produced it, usually `Store.replay_sql`; it reaches the trace and the result."""
        return cls(origin, None, None, risk_df, planner.candidates(risk_df), sql)


def snapshot(grid: Grid, stations: pd.DataFrame, origin: pd.Timestamp) -> Snapshot:
    hist = grid.until(origin)
    ctx = hist.bikes[:, -C.CONTEXT:]
    fc = F.timestral(ctx)
    r = risk.table(hist, fc, stations)
    return Snapshot(origin, hist, fc, r, planner.candidates(r))


def propose(store: Store, tracer: Tracer, origin: pd.Timestamp, grid: Grid | None = None,
            llm: LLM | None = None, llm_name: str | None = None, allow_untraced: bool = False,
            snap: Snapshot | None = None, context: dict | None = None,
            orchestrator_llm: LLM | None = None, critic_llm: LLM | None = None) -> dict:
    """One multi-agent run at `origin`. Returns {"id", "status", "attempts", ...}. Never executes anything.

    Roles, each its own Langfuse span: the forecast agent (ClickHouse history, Timestral, risk,
    legal moves; code, no language model), the orchestrator (sets how many stops to use and
    briefs the others), the drafter (picks moves; validator-checked, one retry with the exact
    rejection), and the critic (checks the validated plan against the forecast; may send it back
    once). A human approves after that (approval.py).

    When `llm` is passed explicitly (tests, evaluation), the orchestrator and critic default to
    offline stubs unless their own callables are passed. With no `llm`, every role uses
    `default_llm()`. `context` is added to the trace input."""
    require(tracer, allow_untraced)
    if llm is None:
        llm, llm_name = default_llm("drafter")
        if llm is not stub_llm:
            orchestrator_llm = orchestrator_llm or default_llm("orchestrator")[0]
            critic_llm = critic_llm or default_llm("critic")[0]
    orchestrator_llm, critic_llm = orchestrator_llm or stub_orchestrator, critic_llm or stub_critic
    action_id = uuid.uuid4().hex[:8]
    tokens = {"input": 0, "output": 0}
    costs: list[float | None] = []
    reasons: list[str] = []
    attempt = 0

    def call(role: str, name: str, fn: LLM, messages: list[dict], **meta) -> str:
        with tracer.observe("generation", name, model=llm_name, input=messages, metadata={"role": role, **meta}) as gen:
            try:
                raw, usage = fn(messages)
            except Exception as e:  # tell the dashboard which call failed and why the earlier one was refused
                e.attempt, e.rejected_reasons, e.action_id = max(attempt, 1), list(reasons), action_id
                e.stage, e.trace_id = role, tracer.trace_id()
                raise
            usage = {"input": int(usage.get("input", 0)), "output": int(usage.get("output", 0))}
            c = cost_usd(usage, llm_name)
            costs.append(c)
            tokens["input"] += usage["input"]
            tokens["output"] += usage["output"]
            gen.update(output=raw, usage_details=usage, **({"cost_details": {"total": c}} if c is not None else {}))
        return raw

    with tracer.observe("agent", "velib-rebalance", input={"action_id": action_id, "origin": str(origin),
                                                                     **(context or {})}) as root:
        if C.PUBLIC_TRACES:
            tracer.make_public()
        with tracer.observe("agent", "forecast-agent") as fa:
            sql = list(snap.sql or []) if snap is not None else []
            if snap is None:
                with tracer.observe("tool", "clickhouse.status_15m") as obs:
                    if grid is None:
                        grid = store.matrix()
                        sql.append({"label": "Station x slot matrix (Store.matrix)", "sql": store.last_matrix_sql})
                    stations = store.stations()
                    obs.update(output={"stations": int(len(grid.station_ids)), "slots": int(len(grid.index))})
                if len(grid.index):
                    sql.append({"label": "History cut at the origin (the rows Store.history reads, ts < origin)",
                                "sql": history_sql(origin, grid.station_ids, grid.index[0])})
            params = snap.forecast_params if snap is not None else None
            forecast_input = {
                "model": params["model"] if params else C.MODEL_ID,
                "horizon_min": params["horizon_min"] if params else C.HORIZON * 15,
                "context_days": C.CONTEXT_DAYS,
                "cached": snap is not None,
            }
            with tracer.observe("tool", "timestral.forecast", input=forecast_input) as obs:
                snap = snap or snapshot(grid, stations, origin)
                obs.update(output={"stations_forecast": int(len(snap.risk))})
            with tracer.observe("tool", "risk.table") as obs:
                top = planner.receivers(snap.risk)
                top_view = top[["name", "bikes_now", "p_empty_60", "minutes_to_empty"]].round(2)
                obs.update(output=top_view.to_dict("records"))
            with tracer.observe("tool", "planner.candidates") as obs:
                cands = snap.candidates
                obs.update(output={"candidates": len(cands)})
            forecast_params = params or F.call_params(len(snap.risk), None if snap.fc is None else snap.fc.levels)
            provenance = {"sql": sql, "timestral": forecast_params, "scale": store.scale()}
            fa.update(input={"origin": str(origin), "sql": sql},
                      output={"stations_forecast": int(len(snap.risk)), "candidates": len(cands),
                              "timestral": provenance["timestral"], "scale": provenance["scale"]})

        when = f"Time: {origin.tz_convert(C.TZ):%A %d %B %H:%M} (Paris).\n"
        if params and params.get("decision_horizon_min") == 180:
            when += (
                "This replay plans a three-hour block from hourly Timestral-28M forecasts. "
                "Legacy *_60 fields describe this block, not a one-hour forecast. Their probability "
                "is the highest hourly probability against the low-stock or low-dock threshold, "
                "not the probability of any event over the block. The quantiles and deadlines "
                "describe the first alerted hour. Use the provided legal moves.\n"
            )
        with tracer.observe("agent", "orchestrator") as orch:
            r = snap.risk
            summary = {"stations": int(len(r)),
                       "p_empty_60_above_0.5": int((r.p_empty_60 > 0.5).sum()),
                       "p_full_60_above_0.5": int((r.p_full_60 > 0.5).sum()) if "p_full_60" in r else None,
                       "legal_moves": len(cands),
                       "riskiest_receivers": top_view.head(10).replace({np.nan: None}).to_dict("records")}
            raw = call("orchestrator", "orchestrator.plan", orchestrator_llm,
                       [{"role": "system", "content": ORCHESTRATOR},
                        {"role": "user", "content": when + "Forecast agent summary (JSON):\n" + json.dumps(summary)}])
            plan = apply_floor(read_brief(raw), floor_moves(r))
            orch.update(output=plan)

        baseline = planner.greedy(cands, plan["max_moves"])
        baseline_view = {"moves": baseline, "summary": plan_stats(baseline, cands)}
        with tracer.observe("agent", "drafter") as dr:
            messages = [
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": when + f"Orchestrator brief: {plan['brief']} Use at most "
                                            f"{plan['max_moves']} moves.\n"
                                            f"{BASELINE_MARKER}{json.dumps(baseline_view)}\n"
                                            "Keep this baseline unless you can name a concrete reason for each "
                                            "change (a riskier station, a shorter move, a donor about to fill up).\n"
                                            f"{CANDS_MARKER}{json.dumps(prompt_view(cands))}"},
            ]
            proposal, raw = None, ""
            for attempt in range(1, C.LLM_MAX_ATTEMPTS + 1):
                if attempt > 1:  # one more call, with the model's own answer and the exact rejection
                    messages = messages + [{"role": "assistant", "content": raw},
                                           {"role": "user", "content": RETRY.format(reason=reasons[-1])}]
                raw = call("drafter", "llm.chat" if attempt == 1 else "llm.chat.retry", llm, messages, attempt=attempt)
                with tracer.observe("guardrail", "validate-proposal", input=raw, metadata={"attempt": attempt}) as obs:
                    proposal, reason = validate(raw, cands, plan["max_moves"])
                    obs.update(output=proposal or {"rejected": reason})
                if proposal is not None:
                    break
                reasons.append(reason)
            dr.update(output=proposal or {"rejected": reasons})

        review = None
        if proposal is not None:
            with tracer.observe("agent", "critic") as cr:
                raw_review = call("critic", "critic.review", critic_llm,
                                  [{"role": "system", "content": CRITIC},
                                   {"role": "user", "content": when + "Drafted plan (JSON):\n"
                                                               + json.dumps(critic_view(proposal)) + "\n"
                                                               + BASELINE_MARKER + json.dumps(baseline_view) + "\n"
                                                               + COMPARISON_MARKER
                                                               + json.dumps(vs_greedy(proposal["moves"], baseline, cands))}])
                review = read_review(raw_review) | {"revised": False}
                if review["verdict"] == "revise":
                    revised_raw = call("drafter", "llm.chat.revise", llm,
                                       messages + [{"role": "assistant", "content": raw},
                                                   {"role": "user", "content": REVISE.format(
                                                       concerns="; ".join(review["concerns"]))}])
                    with tracer.observe("guardrail", "validate-revision", input=revised_raw) as obs:
                        revised, why = validate(revised_raw, cands, plan["max_moves"])
                        obs.update(output=revised or {"rejected": why})
                    if revised is not None:
                        proposal, review["revised"] = revised, True
                    else:
                        review["revision_rejected"] = why
                cr.update(output=review)

        known = [c for c in costs if c is not None]
        run_cost = round(sum(known), 6) if known and len(known) == len(costs) else None
        forecast_model = provenance["timestral"]["model"]
        agents = {"forecast_agent": {"model": forecast_model, "candidates": len(cands), **provenance},
                  "orchestrator": plan, "critic": review}
        versus = vs_greedy(proposal["moves"] if proposal else [], baseline, cands)
        trace_id = tracer.trace_id()
        if proposal is None:
            store.log_event(action_id, "invalid", "guardrail", {"reason": reasons[-1], "reasons": reasons,
                                                                "attempts": attempt, "raw": raw[:600],
                                                                "agents": agents, "tokens": tokens, "vs_greedy": versus,
                                                                "cost_usd": run_cost, "trace_id": trace_id})
            result = {"id": action_id, "status": "invalid", "reason": reasons[-1], "reasons": reasons,
                      "attempts": attempt, "llm_model": llm_name, "agents": agents, "tokens": tokens,
                      "vs_greedy": versus,
                      "cost_usd": run_cost, "trace_id": trace_id, "trace_url": tracer.trace_url(trace_id)}
        else:
            with tracer.observe("tool", "planner.assign_trucks") as obs:
                trucks = planner.assign_trucks(proposal["moves"], origin)
                obs.update(output=trucks)
            proposal |= {"origin": str(origin), "llm_model": llm_name, "forecast_model": forecast_model,
                         "attempts": attempt, "rejected_reasons": reasons, "trucks": trucks,
                         "agents": agents, "tokens": tokens, "cost_usd": run_cost, "vs_greedy": versus,
                         "truck_assumptions": planner.truck_assumptions(),
                         "trace_id": trace_id, "trace_url": tracer.trace_url(trace_id)}
            store.log_event(action_id, "proposed", f"agent:{llm_name}", proposal)
            result = {"id": action_id, "status": "proposed", **proposal}
        root.update(output={k: v for k, v in result.items() if k not in ("moves", "trucks")})
    tracer.flush()
    return result | {"traced": tracer.enabled}


def moves_frame(moves: list[dict], risk_df: pd.DataFrame) -> pd.DataFrame:
    """Moves with coordinates, for maps and tables."""
    pos = risk_df.set_index("station_id")[["lat", "lon"]]
    df = pd.DataFrame(moves)
    if df.empty:
        return df
    df["from_lat"], df["from_lon"] = pos.lat.reindex(df.from_id).to_numpy(), pos.lon.reindex(df.from_id).to_numpy()
    df["to_lat"], df["to_lon"] = pos.lat.reindex(df.to_id).to_numpy(), pos.lon.reindex(df.to_id).to_numpy()
    return df.replace({np.nan: None})
