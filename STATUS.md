# Vide/Plein: codebase status (Sat 5 Dec, 10:55)

Vide/Plein forecasts which of Paris's ~1,500 Velib' stations will run out of bikes (Vide) or free docks (Plein) in the next hour, proposes truck moves with an LLM, and makes a human approve before anything happens. Execution is a dry run.

Branch `build`, 2,829 lines of Python, 50 offline tests passing, backtest reproduced exactly. Not pushed anywhere yet.

## Run it

```bash
uv sync
uv run python -m videplein fetch      # Velib' history from Hugging Face
uv run python -m videplein load       # into ClickHouse (chDB), plus saved results
uv run streamlit run app.py           # dashboard on http://localhost:8501
HF_HUB_OFFLINE=1 uv run pytest -q     # 50 tests, no network
```

Keys go in `.env` (never committed): `MISTRAL_API_KEY` (not yet received; `OPENAI_API_KEY` is used as a labelled stand-in), `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST`.

## What works

| Piece | Code | Evidence |
|---|---|---|
| Station history in ClickHouse, forecasts and outcomes stored with run ids | `videplein/store.py` | `load` imports 35,980 risk rows and 287,840 forecast rows |
| Timestral-123M forecast, risk of empty or full within the hour | `forecast.py`, `risk.py` | runs on CPU, ~40 s for all stations |
| Backtest on the held-out week (28 Nov to 4 Dec, 28 moments, 30 alerts each) | `backtest.py`, `metrics.py` | Timestral 446 hits, persistence 336, same time last week 205, random 58. Error at 60 min 0.783 of persistence (95% CI 0.727 to 0.846). Pre-registered pass line met |
| Calibration (fit on the week before, scored on the held-out week) | `calibrate.py` | raw scores understate risk (3.7% predicted vs 5.8% observed); isotonic fit cuts calibration error from 0.0212 to 0.0020 |
| Legal truck moves and two-truck routes with "leave by" times | `planner.py` | deterministic; the LLM only picks from these |
| LLM agent with validator and one retry carrying the rejection reason | `agent.py` | every run traced in Langfuse |
| Human approval gate and dry run | `approval.py` | type `approve <id>`; nothing executes without it |
| What-if replay on the recorded week | `simulate.py` | Mon 30 Nov 07:00 plan: 450 to 15 no-bike minutes at the 12 stations touched |
| LLM vs greedy vs no action, all 28 moments, Langfuse experiment | `evaluate.py` | see the honest result below |
| Live mode from today's feed | `live.py` | Paris open data copy, 1,525 stations, about 40 min behind; the official Velib' feed returns HTTP 403 |
| Dashboard | `app.py` | runs end to end: forecast map, reveal, agent proposal, approval, what-if, backtest, action log |

Latest agent result (Mistral Large 4, 15:07): Large 4 run at 15:07 after the reliability fix: all 28 moments got a valid plan (0 errors; 3 drafts rejected, all 3 fixed by the retry; 87 calls). Against greedy the agents left 27.3 more zero-bike station-minutes per moment (95% CI 7.0 to 53.0; better on 2, worse on 10, tied on 16), down from +85.2 before the fix, and 18.2 fewer no-free-dock minutes (95% CI 5.9 to 33.2; better on 8, never worse). Both emptied donors for 105 minutes.

Earlier agent result (gpt-4.1 standing in for Mistral): against the plain greedy rule, the LLM left stations empty 47 more station-minutes per moment (95% CI 13 to 86) and had 21 fewer no-free-dock minutes (95% CI 8 to 35). 4 of 28 plans were still invalid after the retry and counted as no moves; the retry fixed 6 of 10 rejected first answers.

## Remaining

| # | Item | Status | Owner |
|---|---|---|---|
| 1 | Redesigned dashboard (Replay, Plan and approve, Evaluation, Live, Action log) to match `design/wireframe.html` | being built on branch `b1-dashboard`, target 12:10 | agent |
| 2 | Code changes the redesign needs: `approval.reject`, run id on `Store.origins/risk_at/band`, attempt number on failures | in the same build | agent |
| 3 | Review of the built dashboard and side-by-side check with the wireframe | after 1 | agent |
| 4 | Real Mistral Large 4 run (and rerun the eval with it) | blocked: needs the Mistral key | Moiz |
| 5 | README update, then push to a GitHub repo | needs a yes to push | Moiz |
| 6 | Demo video | not started | Moiz |
| 7 | Lint cleanup (21 ruff style warnings) | low priority | agent |

## Where things are

- `design/wireframe.html`: clickable design of the new dashboard; `design/SPEC.md`: how each screen maps to code.
- `results/`: backtest, calibration and agent eval outputs (committed, so a fresh checkout needs no 17-minute rerun).
- `PROTOCOL.md`: pass line frozen before the backtest. `NOTICE.md`: credits for code and ideas reused from other projects.
