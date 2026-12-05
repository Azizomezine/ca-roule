"""Human approval gate.

A proposed plan moves forward only when a named dispatcher types the exact phrase
for that action id. `execute` then refuses unless the latest event is a human
approval, and even then it is a dry run: nothing in this repository talks to a truck.

From guillaumevele/ahead-of-time-demo (MIT), aot/approval.py, without the
agent-proof receipt step. This is a process guard, not a security boundary: anyone
with write access to the database can append events.
"""

from __future__ import annotations

import pandas as pd

from . import config as C
from .store import Store


class ApprovalError(PermissionError):
    pass


def confirmation_phrase(action_id: str) -> str:
    return f"approve {action_id}"


def decide(store: Store, action_id: str, operator: str, typed: str) -> str:
    """Record the dispatcher's decision. Returns 'approved' or 'rejected'."""
    if not operator.strip():
        raise ApprovalError("a dispatcher name is required")
    status = store.status(action_id)
    if status != "proposed":
        raise ApprovalError(f"action {action_id} is {status or 'unknown'}, not awaiting a decision")
    event = "approved" if typed.strip() == confirmation_phrase(action_id) else "rejected"
    store.log_event(action_id, event, f"human:{operator.strip()}", {"typed": typed.strip()[:80]})
    return event


def reject(store: Store, action_id: str, operator: str, reason: str) -> str:
    """Record a human rejection with its reason. Never parses the reason as a phrase, so a
    reason that happens to read "approve {id}" still logs `rejected`."""
    if not operator.strip():
        raise ApprovalError("a dispatcher name is required")
    if not reason.strip():
        raise ApprovalError("a reason is required to reject")
    status = store.status(action_id)
    if status != "proposed":
        raise ApprovalError(f"action {action_id} is {status or 'unknown'}, not awaiting a decision")
    store.log_event(action_id, "rejected", f"human:{operator.strip()}", {"reason": reason.strip()[:300]})
    return "rejected"


def execute(store: Store, action_id: str) -> str:
    ev = store.events(action_id)
    if ev.empty or ev.event.iloc[-1] != "approved" or not str(ev.actor.iloc[-1]).startswith("human:"):
        status = None if ev.empty else ev.event.iloc[-1]
        raise ApprovalError(f"action {action_id} is {status or 'unknown'}: refused, human approval is required")
    p = store.proposal(action_id)
    message = "DRY RUN - would dispatch:\n" + "\n".join(dispatch_lines(p)) + "\nNothing was sent."
    store.log_event(action_id, "executed_dry_run", "system", {"message": message})
    return message


def dispatch_lines(p: dict) -> list[str]:
    """Per-truck route when the proposal has one (planner.assign_trucks), else one line per move."""
    if not p.get("trucks"):
        return [f"  truck stop: {m['bikes']} bikes {m['from_name']} -> {m['to_name']} ({m['distance_m']} m)"
                for m in p["moves"]]
    lines = []
    for t in p["trucks"]:
        leave = pd.Timestamp(t["leave_by"]).tz_convert(C.TZ)
        late = f", {t['late_min']} min late even leaving now" if t["late_min"] else ""
        lines.append(f"  truck {t['truck']}: leave by {leave:%H:%M} ({t['road_km']} km by road, "
                     f"about {t['drive_and_handling_min']} min with handling{late})")
        for s in t["stops"]:
            due = f", forecast empty in {s['deadline_min']} min" if s["action"] == "drop" else ""
            lines.append(f"    {s['seq']}. {s['action']} {s['bikes']} bikes at {s['name']} "
                         f"(t+{s['eta_min']} min{due})")
    return lines
