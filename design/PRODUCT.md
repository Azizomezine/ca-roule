# Product

<!-- impeccable:product-schema 1 -->

Location note: this file lives in `design/` because agent A3 owns only that folder.
Facts marked (inferred) come from README.md and the A3 brief, not from an interview.

## Platform

web

## Stack

Streamlit (`app.py`), pydeck maps, plotly charts, custom CSS through `st.markdown`.
The wireframe in this folder is static HTML that must stay buildable in that stack.

## Users

1. Hackathon judges at "Ahead of Time: Mistral x ClickHouse", Paris, 2026-12-05, watching a
   live demo on a projector (confirmed by the owner as the audience that wins conflicts).
   They have about 10 seconds per screen and look for: Timestral forecasting, Mistral
   Large 4, ClickHouse, Langfuse traceability, a backtest on unseen data, and a human
   approval before any real-world action.
2. A Velib' dispatcher (inferred) who decides where two trucks go in the next hour.

## Product Purpose

Vide/Plein forecasts which of Paris's ~1,500 Velib' stations will run out of bikes
(Vide) or out of free docks (Plein) within the next hour, proposes truck moves, and
lets a human approve them. Success: fewer minutes with an empty or full station, with
every claim checked on a held-out week.

## Positioning

The LLM never computes a number. Code lists every legal move; Mistral Large 4 picks
from that list and explains; a validator re-checks; a named human approves; execution
is a dry run; a replay of the recorded tape shows the effect, labelled as an
approximation.

## Operating Context

- Forecast: Timestral-123M, zero-shot, CPU, 14-day context, 8 steps of 15 minutes.
- Data: ClickHouse (chDB) table of 15-minute station status, 4.7 M rows.
- Live: Paris open data republication of the Velib' feed (`videplein/live.py`); the
  official GBFS feed answers HTTP 403. The open data copy runs ~40 minutes behind.
- Held-out week: 28 Nov to 5 Dec 2026, 28 forecast moments, 1,285 stations.
- Budget: 2 trucks x 3 stops, 20 bikes per truck, donors within 1,500 m.

## Capabilities and Constraints

- When no Mistral key is set, an OpenAI model is a labelled stand-in; with neither, a
  greedy plan is labelled as such. The UI must say which one ran.
- Langfuse tracing can be off; the UI must say so.
- The what-if replay shifts recorded curves; it does not model riders. Always labelled.
- Built in wave A: truck routes with stop order and leave-by times (`planner.assign_trucks`),
  one validator retry in `agent.propose`, the three-arm evaluation (`videplein/evaluate.py`),
  `Store.origins()`, `Store.risk_at()`, `Store.band()`. No Mistral key exists yet: every LLM
  answer on hand is OpenAI gpt-4.1 standing in for Mistral Large 4.

## Evidence on Hand

- `results/backtest.json`: MAE by horizon, top-30 precision vs three baselines,
  q10-q90 coverage 78%, pass line passed, greedy what-if 7,305 to 660 empty minutes.
- `results/replay.parquet`: 35,980 rows, one per station and origin, forecast and outcome.
- Live run 2026-12-05 05:04 Paris: 1,290 stations forecast.
- `results/agent_eval.json` / `.parquet`: 28 origins x none / greedy / LLM (real gpt-4.1).
  The LLM arm left stations empty 47.1 more station-minutes per origin than greedy
  (95% CI 12.9 to 85.7) and had 20.9 fewer no-dock minutes (CI 8.0 to 35.4); 4 of 28 LLM
  plans were invalid after one retry.
- `results/calibration.json`: raw forecast under-confident (said 25%, 38% ran out);
  isotonic fit on the week before cuts calibration error from 0.0212 to 0.0020.

## Product Principles

1. Forecast first, outcome after: never show the answer before the prediction.
2. Every number on screen is traceable to a file, a table or a trace.
3. Approximations and stand-ins are named where they appear, not in a footnote page.
4. Vide and Plein are both first-class; neither hides behind the other.
5. A human decision is the only path to an action.

## Accessibility & Inclusion

Projector in a lit room: high contrast, large type, colour never alone (Vide and Plein
also differ by shape and label).
