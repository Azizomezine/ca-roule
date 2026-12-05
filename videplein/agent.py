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

import json
import os
import uuid
from dataclasses import dataclass
from typing import Callable

import numpy as np
import pandas as pd

from . import config as C
from . import forecast as F
from . import planner, risk
from .store import Grid, Store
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
    "it when the extra distance is small. You cannot execute anything: a human dispatcher reviews your "
    'plan. Answer with one JSON object: {"moves": [{"move_id": "m01", "bikes": 5}, ...], '
    '"rationale": "<three sentences at most, mention the uncertainty>", "confidence": '
    '"low" | "medium" | "high"}. "bikes" must be between 1 and that move\'s max_bikes.'
)

LLM = Callable[[list[dict]], tuple[str, dict]]

CANDS_MARKER = "Candidate moves (JSON):\n"

RETRY = ("The validator rejected your previous answer: {reason}. Nothing was dispatched. "
         "Answer again with one corrected JSON object in the same format, choosing only "
         "move ids from the candidate list above and respecting every rule.")


def prompt_view(cands: list[dict]) -> list[dict]:
    """What the model sees of each candidate: everything except the routing coordinates."""
    return [{k: v for k, v in c.items() if k not in planner.COORD_KEYS} for c in cands]


def mistral_llm(messages: list[dict]) -> tuple[str, dict]:
    from mistralai.client import Mistral

    client = Mistral(api_key=os.environ["MISTRAL_API_KEY"])
    r = client.chat.complete(model=C.LLM_MODEL, messages=messages, temperature=0, top_p=1,
                             response_format={"type": "json_object"})
    usage = {"input": r.usage.prompt_tokens, "output": r.usage.completion_tokens}
    content = r.choices[0].message.content
    if not isinstance(content, str):
        content = "".join(getattr(c, "text", "") for c in content if getattr(c, "type", "") == "text")
    return content, usage


def openai_llm(messages: list[dict]) -> tuple[str, dict]:
    """Stand-in for testing before Mistral credits arrive. Same contract as mistral_llm."""
    import httpx

    r = httpx.post("https://api.openai.com/v1/chat/completions", timeout=120,
                   headers={"Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}"},
                   json={"model": C.OPENAI_MODEL, "messages": messages, "temperature": 0,
                         "response_format": {"type": "json_object"}})
    r.raise_for_status()
    body = r.json()
    return body["choices"][0]["message"]["content"], {"input": body["usage"]["prompt_tokens"],
                                                      "output": body["usage"]["completion_tokens"]}


def stub_llm(messages: list[dict]) -> tuple[str, dict]:
    """Offline stand-in: answers with the greedy plan. Used by tests and when no key is set."""
    user = next(m["content"] for m in messages if m["role"] == "user" and CANDS_MARKER in m["content"])
    cands = json.loads(user.split(CANDS_MARKER, 1)[1])
    plan = planner.greedy(cands)
    return json.dumps({"moves": plan, "rationale": "Greedy baseline (no language model): highest "
                       "risk first, nearest donor.", "confidence": "medium"}), {"input": 0, "output": 0}


def default_llm() -> tuple[LLM, str]:
    """Mistral if its key is set; OpenAI as a labelled stand-in; else the offline greedy stub."""
    if os.environ.get("MISTRAL_API_KEY"):
        return mistral_llm, C.LLM_MODEL
    if os.environ.get("OPENAI_API_KEY"):
        return openai_llm, f"openai:{C.OPENAI_MODEL}"
    return stub_llm, "stub-greedy"


def validate(raw: str, cands: list[dict]) -> tuple[dict | None, str | None]:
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
    if len(moves) > BUDGET:
        return None, f"{len(moves)} moves exceed the budget of {BUDGET}"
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

    @classmethod
    def from_risk(cls, origin: pd.Timestamp, risk_df: pd.DataFrame) -> "Snapshot":
        """Rebuild from a saved risk table (the dashboard replays the backtest's forecasts)."""
        return cls(origin, None, None, risk_df, planner.candidates(risk_df))


def snapshot(grid: Grid, stations: pd.DataFrame, origin: pd.Timestamp) -> Snapshot:
    hist = grid.until(origin)
    ctx = hist.bikes[:, -C.CONTEXT:]
    fc = F.timestral(ctx)
    r = risk.table(hist, fc, stations)
    return Snapshot(origin, hist, fc, r, planner.candidates(r))


def propose(store: Store, tracer: Tracer, origin: pd.Timestamp, grid: Grid | None = None,
            llm: LLM | None = None, llm_name: str | None = None, allow_untraced: bool = False,
            snap: Snapshot | None = None, context: dict | None = None) -> dict:
    """One agent run at `origin`. Returns {"id", "status", "attempts", ...}. Never executes anything.

    If the validator rejects the model's answer, the model gets one more call with its own
    answer and the exact rejection appended (C.LLM_MAX_ATTEMPTS calls at most). The run is
    logged `invalid` only if that retry fails too. `context` is added to the trace input
    (the evaluation tags its runs with it)."""
    require(tracer, allow_untraced)
    if llm is None:
        llm, llm_name = default_llm()
    action_id = uuid.uuid4().hex[:8]
    with tracer.observe("agent", "velib-rebalance", input={"action_id": action_id, "origin": str(origin),
                                                                     **(context or {})}) as root:
        if snap is None:
            with tracer.observe("tool", "clickhouse.status_15m") as obs:
                grid = grid if grid is not None else store.matrix()
                stations = store.stations()
                obs.update(output={"stations": int(len(grid.station_ids)), "slots": int(len(grid.index))})
        with tracer.observe("tool", "timestral.forecast", input={"model": C.MODEL_ID, "horizon_min": C.HORIZON * 15,
                                                                  "context_days": C.CONTEXT_DAYS,
                                                                  "cached": snap is not None}) as obs:
            snap = snap or snapshot(grid, stations, origin)
            obs.update(output={"stations_forecast": int(len(snap.risk))})
        with tracer.observe("tool", "risk.table") as obs:
            top = planner.receivers(snap.risk)
            obs.update(output=top[["name", "bikes_now", "p_empty_60", "minutes_to_empty"]].round(2).to_dict("records"))
        with tracer.observe("tool", "planner.candidates") as obs:
            cands = snap.candidates
            obs.update(output={"candidates": len(cands)})
        messages = [
            {"role": "system", "content": SYSTEM},
            {"role": "user", "content": f"Time: {origin.tz_convert(C.TZ):%A %d %B %H:%M} (Paris).\n"
                                        f"{CANDS_MARKER}{json.dumps(prompt_view(cands))}"},
        ]
        proposal, reasons, raw = None, [], ""
        for attempt in range(1, C.LLM_MAX_ATTEMPTS + 1):
            if attempt > 1:  # one more call, with the model's own answer and the exact rejection
                messages = messages + [{"role": "assistant", "content": raw},
                                       {"role": "user", "content": RETRY.format(reason=reasons[-1])}]
            name = "llm.chat" if attempt == 1 else "llm.chat.retry"
            with tracer.observe("generation", name, model=llm_name, input=messages,
                                metadata={"attempt": attempt}) as gen:
                try:
                    raw, usage = llm(messages)
                except Exception as e:  # tell the dashboard which call failed and why the earlier one was refused
                    e.attempt, e.rejected_reasons, e.action_id = attempt, list(reasons), action_id
                    e.trace_id = tracer.trace_id()
                    raise
                gen.update(output=raw, usage_details=usage)
            with tracer.observe("guardrail", "validate-proposal", input=raw, metadata={"attempt": attempt}) as obs:
                proposal, reason = validate(raw, cands)
                obs.update(output=proposal or {"rejected": reason})
            if proposal is not None:
                break
            reasons.append(reason)
        trace_id = tracer.trace_id()
        if proposal is None:
            store.log_event(action_id, "invalid", "guardrail", {"reason": reasons[-1], "reasons": reasons,
                                                                "attempts": attempt, "raw": raw[:600],
                                                                "trace_id": trace_id})
            result = {"id": action_id, "status": "invalid", "reason": reasons[-1], "reasons": reasons,
                      "attempts": attempt, "llm_model": llm_name, "trace_id": trace_id,
                      "trace_url": tracer.trace_url(trace_id)}
        else:
            with tracer.observe("tool", "planner.assign_trucks") as obs:
                trucks = planner.assign_trucks(proposal["moves"], origin)
                obs.update(output=trucks)
            proposal |= {"origin": str(origin), "llm_model": llm_name, "forecast_model": C.MODEL_ID,
                         "attempts": attempt, "rejected_reasons": reasons, "trucks": trucks,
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
