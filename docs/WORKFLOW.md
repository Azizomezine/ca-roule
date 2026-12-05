# Production workflow: from the 04:00 forecast to an approved truck move

This is the end-to-end workflow for running Ça Roule every day. It combines the production forecast spec (Timestral-28M, one run a day at 04:00, 24 h horizon, 3 h blocks) with the planning and approval loop already in this repository (Mistral Large 4 agents, validator, human approval, dry run, Langfuse, ClickHouse action log).

Status labels used below:
- **Spec**: decided for production, from the forecast backtest (`velib_backtest.py`, `RESULTS.md`).
- **In repo**: implemented on `build` today.
- **To adapt**: exists in the repo but must change to fit the production forecast.

```mermaid
flowchart LR
    A[Vélib GBFS feed<br/>is_installed = 1] -->|hourly snapshot| B[(ClickHouse<br/>hourly bikes per station)]
    B -->|336 h context, 04:00| C[Timestral-28M<br/>zero-shot, CPU, 24 h]
    C -->|quantiles, clipped to capacity| D[Decision rule<br/>alpha = 0.2, 3 h blocks]
    D --> E[(ClickHouse<br/>velib_forecasts)]
    E -->|alerted stations per block| F[Planner<br/>legal truck moves]
    F --> G[Mistral Large 4<br/>orchestrator, drafter, critic]
    G --> H[agent.validate]
    H --> I[Dispatcher<br/>approve &lt;id&gt;]
    I --> J[Dry run + action log]
    G -.->|spans| K[Langfuse]
    E --> L[Streamlit dashboard]
    J --> L
```

## 1. Ingest (Spec)

- Source: the Vélib GBFS feed, same format as the Hugging Face dataset `angelosaadeh/velib`. Keep only docks with `is_installed = 1`.
- Hourly value per station: the last bikes snapshot seen in `[hh-1:00, hh:00)`, timestamped `hh:00` Paris time.
- Stations kept: those with at least 90% hourly coverage (1,515 today).
- Capacity per station: median of `bikes + docks`.
- Stored in ClickHouse (chDB embedded, or a server in production).

The repo today resamples to 15 minutes in `vp.status_15m` (`videplein/store.py`), and the live feed in `videplein/live.py` uses the Paris open-data copy because the official feed returned 403. Production needs an hourly view and a reliable feed (**To adapt**).

## 2. Daily forecast at 04:00 Europe/Paris (Spec)

- Model: `mistralai/Timestral-28M`, zero-shot (no fine-tuning), on CPU. About 5 s for all 1,515 stations on a laptop.
- No covariates: weather and holidays added nothing and cost about 30× more compute. Timestral-209M added nothing either and was 5× slower.
- Context: a fixed 336 h (two weeks) per station, ending at 04:00 inclusive. Gaps of 2 h or less are forward-filled; longer gaps stay `NaN` (Timestral handles them).
- Horizon: 24 h, covering 05:00 to 04:00 the next day.

```python
from timestral import TimestralForecaster

fc = TimestralForecaster.from_pretrained("mistralai/Timestral-28M", device="cpu")
q = fc.forecast(ctx, 24).quantiles[:, 0]   # ctx: (n_stations, 336) -> (n_stations, 24, n_quantiles)
```

Post-processing: sort the quantiles (no crossing), then clip each to the station's capacity, `min(q, capacity)`.

The repo's demo uses Timestral-123M with a 2 h horizon in 15-minute steps (`videplein/forecast.py`). Production switches to the 28M model and this daily schedule (**To adapt**).

## 3. Decision rule and 3 h blocks (Spec)

Alpha is 0.2, chosen on the validation set.

| Alert | Threshold | Fires when |
|---|---|---|
| Empty | `max(2, 0.1 × capacity)` | `q20 ≤ empty threshold` |
| Full | `min(capacity − 2, 0.9 × capacity)` | `q80 ≥ full threshold` |

Hours are then grouped into 3 h blocks for the rebalancing plan (05–08, 08–11, 11–14, …). A block alerts if any of its three hours alerts. This is the granularity the performance figures below were measured at.

## 4. Store the forecast (Spec)

ClickHouse table `vp.velib_forecasts` (DDL: `FORECAST_DDL` in `videplein/daily.py`), one row per `(issued_at, station, horizon)`:

- `bikes_q05` … `bikes_q95`
- `p_empty`, `p_full`
- `actual`: `NULL` when the forecast is issued

Filling `actual` once the hour has passed would let the dashboard track live accuracy against the backtest (**proposed**).

## 5. Plan the truck moves (In repo, To adapt)

For each 3 h block, the alerted stations go into the existing planning loop:

1. **Candidate moves** (`videplein/planner.py`): transfers from stations with spare bikes to stations flagged for low bike stock, bounded by the donor, radius, capacity and truck size. Donors with a low-dock alert can help on both sides. The 28M daily replay reads the historical three-hour alerts from `vp.velib_forecasts` and the stock at the start of the block. The original 15-minute replay still reads `vp.risk_60`.
2. **Mistral Large 4 team** (`videplein/agent.py`): the orchestrator writes a brief from the forecast summary, the drafter picks move ids and bike counts from the legal list, and the critic checks the draft against the forecast and the greedy plan. The model never computes a number itself.
3. **Validator** (`agent.validate`): rejects unknown moves, oversize moves, a receiver served twice, an overdrawn donor or more than 6 stops. A rejected plan gets one retry with the reason; if it still fails, it is logged as `invalid` and the greedy plan is shown instead.

## 6. Human approval and dry run (In repo)

- A named dispatcher types `approve <id>` or rejects with a reason (`videplein/approval.py`).
- Nothing executes without approval, and execution is a dry run. Sending real orders to trucks is out of scope.
- Every proposal, decision and dry run is appended to the ClickHouse action log (`vp.action_log`).
- For a judge walkthrough, `VP_JUDGE_DEMO=1` enables a one-click simulated approval and dry run in a separate action log. The trace marks the simulated decision.

## 7. Observe (In repo)

- **Langfuse:** every agent run is a trace. Each role is its own span with the model, the reasoning effort, the cost, and the ClickHouse SQL and Timestral call behind the plan.
- **Streamlit dashboard** (`app.py`): forecast map, plan and approval, evaluation, live view and action log.
- **Replay** (`videplein/simulate.py`): the recorded hours replayed with and without the approved moves. This is optimistic: it shifts the recorded curve and does not model riders reacting to the extra bikes.

## A day in production

| Time (Paris) | Step |
|---|---|
| Every hour | Ingest the GBFS snapshot into ClickHouse |
| 04:00 | Build the 336 h context and run Timestral-28M (about 5 s) |
| 04:00 + a few seconds | Apply the decision rule, write `velib_forecasts` |
| Before each block (05–08, 08–11, …) | Planner, Mistral agents and validator produce a plan; the dispatcher approves or rejects |
| After each block | Dry run and action log are visible in the dashboard; `actual` can be filled in |

## Expected performance (backtest, 16 unseen test days, 3 h blocks)

| | Timestral-28M at 04:00 | "Same hour yesterday" |
|---|---|---|
| Stations that will run empty, flagged | **86%** | 63% |
| Stations that will be full, flagged | **78%** | 54% |
| F1, empty | **0.74** | 0.63 |
| F1, full | **0.67** | 0.54 |
| Mean absolute error (bikes) | **3.5** (34% lower) | baseline |

Precision is equal or better than the baseline. The gain holds at 1 h granularity too (+0.12 F1). Details: `RESULTS.md`.

These figures come from a different setup than the 2 h, 15-minute backtest in [`EXPERIMENTS.md`](EXPERIMENTS.md) and `results/backtest.json` (Timestral-123M, 1.77 bikes error at 60 minutes). The two sets of numbers should not be compared directly.

## Status

Built since this page was first written:
- Stages 1 to 4 are in [`videplein/daily.py`](../videplein/daily.py): `daily-capture` (hourly GBFS ingest into `vp.velib_hourly`), `daily-import` (bootstrap from the downloaded snapshots), `daily-forecast` (04:00 Timestral-28M run into `vp.velib_forecasts`) and the `vp.velib_forecast_blocks` view. They run on local chDB or ClickHouse Cloud (`CLICKHOUSE_HOST`).

Not built yet:
- The schedule itself: `daily-capture` hourly and `daily-forecast` at 04:00 must be set up in cron or another scheduler.
- Nothing fills `actual` in `vp.velib_forecasts` yet.
- Operational planning from future three-hour blocks. The dashboard currently plans and evaluates these blocks in historical replay.
- `velib_backtest.py` and `RESULTS.md`, the source of the expected-performance numbers above, live outside `build`.
- The Mistral agents do not beat greedy overall yet: in the 28-moment Large 4 evaluation (`results/agent_eval.json`), all 28 plans were valid, but they left 27.3 more zero-bike station-minutes per moment than greedy (95% CI 7.0 to 53.0) while saving 18.2 no-free-dock minutes (95% CI 5.9 to 33.2).
