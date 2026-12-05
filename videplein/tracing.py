"""Langfuse tracing. An agent run without a tracer is refused unless explicitly allowed.

From guillaumevele/ahead-of-time-demo (MIT), aot/tracing.py, plus trace links and scores.
"""

from __future__ import annotations

import os
from contextlib import contextmanager


class UntracedRunError(RuntimeError):
    pass


class _NullObservation:
    def update(self, **_):
        pass


class Tracer:
    """Thin wrapper so the agent code is identical with and without Langfuse."""

    def __init__(self, client=None):
        self.client = client

    @property
    def enabled(self) -> bool:
        return self.client is not None

    @contextmanager
    def observe(self, as_type: str, name: str, **kwargs):
        if not self.client:
            yield _NullObservation()
            return
        with self.client.start_as_current_observation(as_type=as_type, name=name, **kwargs) as obs:
            yield obs

    def make_public(self) -> None:
        """Anyone with the trace link can open it without a Langfuse login (judges, teammates)."""
        if self.client:
            self.client.set_current_trace_as_public()

    def trace_id(self) -> str | None:
        return self.client.get_current_trace_id() if self.client else None

    def trace_url(self, trace_id: str | None) -> str | None:
        if not (self.client and trace_id):
            return None
        try:
            return self.client.get_trace_url(trace_id=trace_id)
        except Exception:  # a missing link must never break an agent run
            return None

    def score(self, trace_id: str | None, name: str, value: float | str, comment: str | None = None) -> None:
        """Attach an outcome to a finished trace: the human decision, or the simulated result."""
        if self.client and trace_id:
            data_type = "CATEGORICAL" if isinstance(value, str) else "NUMERIC"
            self.client.create_score(trace_id=trace_id, name=name, value=value,
                                     data_type=data_type, comment=comment)

    def flush(self) -> None:
        if self.client:
            self.client.flush()


def from_env() -> Tracer:
    """Real Langfuse client if LANGFUSE_PUBLIC_KEY and LANGFUSE_SECRET_KEY are set, else disabled."""
    if os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"):
        from langfuse import Langfuse

        return Tracer(Langfuse())
    return Tracer(None)


def require(tracer: Tracer, allow_untraced: bool) -> None:
    if not tracer.enabled and not allow_untraced:
        raise UntracedRunError(
            "Langfuse is not configured (LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY). "
            "Agent runs must be traced; pass --allow-untraced to run anyway."
        )
