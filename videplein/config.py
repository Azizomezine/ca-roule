"""Every tunable number in one place."""

from __future__ import annotations

import os
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    """KEY=VALUE lines from .env (gitignored). Variables already set in the shell win."""
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip() and not key.lstrip().startswith("#"):
            os.environ.setdefault(key.strip(), value.strip().strip("'\""))


_load_dotenv(ROOT / ".env")
DATASET = "angelosaadeh/velib"  # Hugging Face, etalab-2.0
DATA = ROOT / "data" / "velib"
SNAPSHOTS = DATA / "snapshots"
STATIONS_CSV = DATA / "stations.csv"
DB_PATH = ROOT / ".chdb"
RESULTS = ROOT / "results"

TZ = "Europe/Paris"
STEP = pd.Timedelta(minutes=15)
STEPS_PER_HOUR = 4
HORIZON = 8  # 2 hours of 15-minute steps
CONTEXT_DAYS = 14
CONTEXT = CONTEXT_DAYS * 24 * STEPS_PER_HOUR
ALERT_STEPS = 4  # "empty within the next 60 minutes"

# Held-out week: never used while building or tuning. All data postdates Timestral's
# public release (2026-10-15), so no checkpoint has seen any of it either.
HOLDOUT_START = pd.Timestamp("2026-11-28 00:00", tz=TZ)
HOLDOUT_END = pd.Timestamp("2026-12-05 00:00", tz=TZ)  # exclusive

# Operations
ALERT_BUDGET = 30  # stations a dispatcher can look at per decision
TRUCKS = 2
STOPS_PER_TRUCK = 3  # moves per truck per run
TRUCK_CAPACITY = 20  # bikes
DONOR_RADIUS_M = 1500
TARGET_BIKES = 5  # fill an at-risk station up to this many bikes
DONOR_KEEP = 4  # a donor keeps at least this many bikes after the move

MODEL_ID = os.environ.get("TIMESTRAL_MODEL", "mistralai/Timestral-123M")
MODEL_REVISION = os.environ.get("TIMESTRAL_REVISION", "5a147287addda85f6acd8da3fb8858fe9af7e8f7")
LLM_MODEL = os.environ.get("MISTRAL_MODEL", "mistral-large-4-0")
OPENAI_MODEL = os.environ.get("OPENAI_MODEL", "gpt-4.1")  # test stand-in only, see agent.openai_llm

# Large 4 thinks before it answers; the API default is "high" (docs.mistral.ai, Reasoning page,
# read 5 Dec 2026). The orchestrator and critic do short checks, the drafter picks the moves.
REASONING_EFFORT = {role: os.environ.get(f"MISTRAL_EFFORT_{role.upper()}", default)
                    for role, default in (("orchestrator", "low"), ("drafter", "medium"), ("critic", "low"))}

# Agent traces are public links so judges can open them without a Langfuse account.
PUBLIC_TRACES = os.environ.get("VP_PUBLIC_TRACES", "1") == "1"
JUDGE_DEMO = os.environ.get("VP_JUDGE_DEMO", "0") == "1"

# USD per million tokens (input, output). Mistral Large 4 from docs.mistral.ai/models/mistral-large-4-0,
# read 5 Dec 2026. LLM_PRICE_IN_PER_M / LLM_PRICE_OUT_PER_M override for any model.
LLM_PRICES_PER_M = {"mistral-large-4": (0.70, 2.10), "mistral-large-4-0": (0.70, 2.10)}

# Agent guardrail retry (Nerve idea: the validator's reason goes back to the model once).
LLM_MAX_ATTEMPTS = 2  # drafter: first answer + one retry
# Most model calls one agent run can make: orchestrator, drafter with its retry, critic, one revision.
LLM_CALLS_PER_ORIGIN = 1 + LLM_MAX_ATTEMPTS + 1 + 1
# Transient API failures (HTTP 429, 5xx, timeouts, dropped connections) are retried inside one
# call: 3 tries in all, waiting these many seconds before the second and the third.
LLM_TRANSIENT_DELAYS_S = (1.0, 3.0)
# Orchestrator floor: never plan fewer stops than stations above this p_empty_60 (up to the budget).
FLOOR_P_EMPTY = 0.5

# Truck routing after validation. Assumptions, not measurements: the route, its road
# distance and the "leave by" time are estimates for the dispatcher to sanity-check.
ROAD_FACTOR = 1.3  # road distance / straight-line (haversine) distance in central Paris
TRUCK_SPEED_KMH = 15.0  # average van speed in Paris traffic, handling excluded
STOP_MINUTES = 5  # load or unload at one station

# Three-arm paired evaluation (videplein/evaluate.py)
EVAL_BOOTSTRAP = 10_000
EVAL_SEED = 20261205
EVAL_DATASET = "videplein-heldout-origins"  # Langfuse dataset, one item per held-out origin
