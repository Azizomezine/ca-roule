# Experiments: what we did and what we found

For teammates and their coding agents. Every number below comes from a file in `results/` or a script named next to it. Branch `build` is the source of truth.

## 1. Data the model uses

- Vélib' station status from Hugging Face `angelosaadeh/velib` (Etalab 2.0): about 95 MB of parquet snapshots plus `stations.csv`, 39 days. Downloaded by `uv run python -m videplein fetch` into `data/velib/`.
- Resampled to 15-minute steps (last reading per slot) by `videplein/store.py`. 1,285 stations have usable history.
- Model: Timestral-123M (`mistralai/Timestral-123M`, revision pinned in `videplein/config.py`), zero-shot, no training or fine-tuning, laptop CPU. Context 14 days, horizon 2 hours in 15-minute steps, quantiles q10 to q90. Code: `videplein/forecast.py`.
- Calendar covariates exist in `forecast.timestral(context_index=...)` but are off: 13x slower (64 stations: 1.8 s vs 24.7 s) and the 14-day context already carries the daily cycle. Their effect on accuracy was not measured.

## 2. Holdout (test set)

- `HOLDOUT_START` 28 Nov 2026 00:00 to `HOLDOUT_END` 5 Dec 2026 00:00 Paris time, end exclusive (`videplein/config.py`). After Timestral's release.
- 28 forecast moments: 07:00, 09:00, 12:00, 17:00 each day; 35,980 station-moment rows.
- Each forecast sees only data strictly before its moment (`Grid.until`, SQL `ts < origin`).
- Metrics and the pass line were written in `PROTOCOL.md` before the first full run.
- Calibration is fitted on the week before the holdout and scored on the holdout (`videplein/calibrate.py`).

## 3. Forecast results (`results/backtest.json`, `results/calibration.json`)

| | Timestral-123M | bikes stay the same | same time last week | random |
|---|---|---|---|---|
| Error at 60 min (bikes) | **1.77** | 2.27 | 5.76 | |
| Error at 120 min (bikes) | **2.44** | 3.64 | 5.62 | |
| Top 30 flagged that really emptied within 1 h (840 flags) | **446 (53%)** | 336 (40%) | 205 (24%) | 58 (7%) |

- Pass line passed: 60-minute error is 0.78 of the persistence error (95% CI 0.73 to 0.85).
- The q10 to q90 range held the real count 78% of the time (nominal 80%).
- Raw risk understates emptying (3.7% predicted vs 5.8% observed). An isotonic fit cuts calibration error from 0.021 to 0.002.

Reproduce: `uv run python -m videplein backtest` (about 17 to 20 min on CPU), `uv run python -m videplein.calibrate`.

## 4. Planning results (`videplein/evaluate.py`, `videplein/simulate.py`)

The what-if replay shifts each station's recorded curve by the delivered bikes. It does not model riders who would have taken the extra bikes, so it is optimistic.

- Greedy rule (`planner.greedy`, 6 stops per moment): zero-bike minutes at the touched stations went from 7,305 to 660; the moves emptied donor stations for 105 minutes.
- Mistral Large 4 agents, first version (before 14:10): worse than greedy. +85.2 zero-bike minutes per moment overall, +47.6 on the 23 moments with a plan; 2 better, 6 tied, 20 worse, 5 errors.
- After the reliability change (commit `759a3ff`): every station above 50% risk gets a stop up to 6, retries on transient API errors, drafter and critic see the greedy plan, each run records `vs_greedy`. One smoke moment (Mon 30 Nov 09:00) matched greedy's 6 stops and moved 28 bikes vs 25.
- Full 28-moment rerun after that change (`results/agent_eval.json`, 15:07): all 28 moments got a valid plan (0 errors; 3 drafts rejected, all 3 fixed by the retry; 87 calls). Against greedy the agents left 27.3 more zero-bike station-minutes per moment (95% CI 7.0 to 53.0; better on 2, worse on 10, tied on 16), down from +85.2 before the fix, and 18.2 fewer no-free-dock minutes (95% CI 5.9 to 33.2; better on 8, never worse). Both emptied donors for 105 minutes. Totals: zero-bike station-minutes none 243,180, greedy 236,535, agents 237,300; no-dock minutes none 125,850, greedy 125,730, agents 125,220; moves greedy 168 (655 bikes), agents 152 (614 bikes).
- Cost per agent run: about $0.02 to $0.03, 50 to 65 s, 16k to 24k tokens, at Large 4 list price ($0.70 per M input, $2.10 per M output; `config.LLM_PRICES_PER_M`).

Reproduce: `uv run python -m videplein evaluate` (calls Mistral; about 30 min; needs `MISTRAL_API_KEY` and Langfuse keys).

## 5. Extra datasets we checked (none is in the model)

Each was checked after the fact on the same 28 holdout moments as a signal check, not by retraining. So none has improved the score yet; this ranks what to try next.

| Source | What we found | Verdict |
|---|---|---|
| IDF electricity demand (RTE eco2mix), 90 min lag | r = +0.71 with the share of newly at-risk stations; +0.29 after controlling for date, time of day and network state | strongest candidate, test first |
| Weather (Open-Meteo, ECMWF IFS) | rain and temperature track emptying and error, but the signs flip after controlling for Sunday and time of day | test as a covariate |
| Bike counters (Paris open data, delayed) | prior-hour count AUC 0.60 to 0.64 vs 0.94 to 0.95 for Timestral's own risk | lagged input only |
| Public and school holidays | none in the holdout week, effect not measurable | add as a known-future flag (cheap) |
| Daylight | indistinguishable from commute hours at these 4 clock times | skip for now |
| Road traffic loops | AUC about 0.51; occupancy effect gone after matching | skip |
| Events (QFAP, OpenAgenda) | dock-runout gap +0.05 points after controls | skip |
| Air quality (CAMS model, Les Halles NO2 station) | NO2 and AQI correlations fall to about 0 after controls | skip |
| Multimodal traffic cameras | not tested in depth | skip |

Temporal alignment of late-published sources is valid as long as each value is joined only after it was published (lagged join).

## 6. ClickHouse (embedded chDB at `.chdb`, database `vp`, schema in `videplein/store.py`)

| Table | Contents |
|---|---|
| `vp.stations` | station_id, name, lat, lon, capacity |
| `vp.status_15m` | station_id, ts, bikes, docks; 4,699,769 rows |
| `vp.forecast_steps` | every quantile per station and step, with run id and model; 287,840 rows from 28 stored forecasts |
| `vp.risk_60` | P(empty), P(full) per station and moment, plus the real outcome |
| `vp.runs` | backtest and evaluation summaries |
| `vp.action_log` | every proposal, approval, rejection and dry run |
| views `vp.empty_by_hour`, `vp.empty_minutes_daily` | aggregates for the dashboard |

The history cut is SQL; Timestral runs in Python on the query result. The Plan tab ("SQL and forecast call") and the trace show the exact SQL. chDB allows one process per data folder: copy `.chdb` elsewhere to run the evaluation while the dashboard is open.

## 7. Agents and Langfuse spans (`videplein/agent.py`, `videplein/tracing.py`)

```
velib-rebalance (one trace per run)
├─ forecast-agent                        code
│   ├─ clickhouse.status_15m             the SQL
│   ├─ timestral.forecast                model, revision, horizon, quantiles
│   ├─ risk.table
│   └─ planner.candidates                every legal move with its max size
├─ orchestrator → orchestrator.plan      Large 4: how many stops, a brief
├─ drafter → llm.chat [→ llm.chat.retry] Large 4 picks move ids only
│   └─ validate-proposal                 code guardrail, one retry with the reason
├─ critic → critic.review                Large 4, may send back one revision
│   [→ llm.chat.revise → validate-revision]
└─ planner.assign_trucks                 code: 2 trucks x 3 stops, leave-by times
```

- Every LLM call records tokens and cost. Reasoning effort per role: orchestrator low, drafter medium, critic low (`config.REASONING_EFFORT`).
- Evaluation runs go into the Langfuse dataset `videplein-heldout-origins`, one item per holdout moment.
- Nothing executes without a human typing `approve <id>`, and execution is a dry run (`videplein/approval.py`).
