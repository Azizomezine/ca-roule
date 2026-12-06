# Ça Roule

![Ça Roule, Ahead of Time Paris 2026. A proposed truck route links a station with spare bikes to one at risk of running empty.](docs/readme-hero.svg)

**A dispatch dashboard for Paris’s Vélib’ bike-share network.** See which stations might run out of bikes in the next hour and where a truck could pick up spares. A dispatcher reviews each proposal before a dry run.

<p>
  <a href="https://mistral.ai"><img src="https://cdn.simpleicons.org/mistralai" height="28" alt="Mistral AI"></a>&nbsp;&nbsp;
  <a href="https://clickhouse.com"><img src="https://cdn.simpleicons.org/clickhouse" height="28" alt="ClickHouse"></a>&nbsp;&nbsp;
  <a href="https://langfuse.com"><img src="https://langfuse.com/langfuse_icon.svg" height="28" alt="Langfuse"></a>&nbsp;&nbsp;
  <a href="https://huggingface.co"><img src="https://cdn.simpleicons.org/huggingface" height="28" alt="Hugging Face"></a>&nbsp;&nbsp;
  <a href="https://streamlit.io"><img src="https://cdn.simpleicons.org/streamlit" height="28" alt="Streamlit"></a>&nbsp;&nbsp;
  <a href="https://www.python.org"><img src="https://cdn.simpleicons.org/python" height="28" alt="Python"></a>
</p>

[Run it locally](#run-it-locally) · [See the backtest](#what-the-backtest-found)

![Replay of 30 November in Paris. At 07:00, 30 stations are flagged. By 07:30, 8 have emptied. By 08:00, 22 have emptied.](docs/readme-replay.gif)

*Monday, 30 November, 07:00 in Paris. Ça Roule flagged 30 stations. By 08:00, 22 of them had run out of bikes. Picking the 30 stations with the fewest bikes at 07:00 would have caught 12.* [View the final frame](docs/readme-replay.png).

## Built for Ahead of Time

![Ahead of Time, a hackathon by Mistral and ClickHouse](docs/aheadoftime.avif)

Ça Roule was built at **Ahead of Time**, a one-day hackathon by Mistral and ClickHouse held on Saturday 5 December 2026 at Albert School in Paris (09:00 to 19:30). The theme was *forecast, then prescribe*: most data is history, but agents that actually do things need to know what happens next.

The rules shaped the design:

- Build on Timestral, Mistral Large 4, ClickHouse and Langfuse. Everything else is open.
- Timestral does the forecasting. The agents decide what to do with it.
- Every agent run is traced in Langfuse.
- Show one backtest on data the model never saw.
- Nothing touches the real world without a human saying yes.

Here, those rules map to the pipeline: Timestral forecasts station levels, the agent proposes truck moves, Langfuse traces each run, the backtest uses a held-out week, and a dispatcher must type `approve <id>` before a (dry-run) execution.

## What the dispatcher sees

On 1 to 3 December 2026, about 600 of Paris’s 1,500 Vélib’ stations hit zero bikes each morning. Around 400 stayed empty for more than an hour. With two trucks and three stops per truck in the demo, the question is which stations to reach first.

| In the dashboard | What you can see or do |
| --- | --- |
| **Replay last week** | Pick a forecast time, see where bikes or free docks could run out, then reveal what happened over the next two hours. |
| **Plan and approve** | Inspect the proposed moves, the forecast range at each stop, the ClickHouse SQL and the Timestral call. Approve with `approve <id>` or reject with a reason. |
| **Evaluation** | Compare forecasts with simple baselines and compare simulated outcomes for greedy, model-planned and no-action runs. |
| **Live now / Action log** | Check current station conditions or look up a proposal, decision or dry run. |

**Reading the map.** The maps use a dark "radar" style. Red dots are stations likely to run out of bikes (*vide*), cyan dots with rings are stations likely to run out of free docks (*plein*), and grey dots are calm. The stations flagged for the dispatcher get red radar rings, a gold core and a rank label (#1 to #5); a core that turns white means the station really hit zero. In a plan, each truck move is an arc from a green donor to a red receiver; truck 1's stops are solid gold dots, truck 2's are gold rings. An A–J × 1–8 atlas grid (squares of about 2.8 × 3.1 km) covers the whole Vélib' network so a dispatcher can say "go to D4". The map opens on central Paris and the camera stays within the network.

## Run it locally

Install uv and use Python 3.11 or newer. Run these commands from the repository root.

```bash
uv sync --locked
uv run python -m videplein fetch
uv run python -m videplein load
uv run streamlit run app.py
```

Open the Local URL printed by Streamlit and choose **Replay last week**. The download is about 95 MB. `load` imports the recorded station data and the committed forecast results, so replay needs no API key or new backtest.

### Daily forecast storage

By default everything runs on embedded chDB in `.chdb`. To use the shared ClickHouse Cloud service instead, set these in `.env` (values from the service's Connect panel) and check the connection:

```bash
CLICKHOUSE_HOST=<service>.clickhouse.cloud   # leave empty for local chDB
CLICKHOUSE_PORT=8443
CLICKHOUSE_USER=...
CLICKHOUSE_PASSWORD=...
```

```bash
uv run python -m videplein check-clickhouse   # prints the server version, creates nothing
```

`load` against the cloud resamples locally, then uploads day by day; it refuses to run if the cloud history tables already hold data.

These commands create the hourly schema, bootstrap it from downloaded snapshots and replay a historical 04:00 Paris origin.

```bash
uv run python -m videplein daily-init
uv run python -m videplein daily-import
uv run python -m videplein daily-forecast --at "2026-12-04 04:00"
```

In production, schedule `daily-capture` hourly before the hour ends and `daily-forecast` daily at 04:00 in `Europe/Paris`. The output is in `vp.velib_forecasts` and the three-hour alerts are in `vp.velib_forecast_blocks`. These commands are separate from the dashboard's 15-minute replay.

Open **28M daily replay** to review the three-hour alerts and request a plan. The default flow requires a named dispatcher to type the exact approval phrase before showing a dry-run receipt. For a judge walkthrough, start the app with `VP_JUDGE_DEMO=1 uv run streamlit run app.py` and use **Run automatic judge demo**. This mode simulates approval in an isolated action log and labels the simulated decision in Langfuse.

<details>
<summary>Run the agent, CLI and evaluation</summary>

Set `MISTRAL_API_KEY` for Large 4. With only `OPENAI_API_KEY`, the app labels the run as an OpenAI stand-in (`gpt-4.1` by default, configurable via `OPENAI_MODEL`). With neither, it labels the plan as greedy. Configure `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` and `LANGFUSE_HOST` (or `LANGFUSE_BASE_URL`) for traces. CLI agent runs require tracing unless you pass `--allow-untraced`.

```bash
uv run python -m videplein propose --at "2026-12-04 08:00"
uv run python -m videplein review <id>
uv run python -m videplein execute <id>
uv run python -m videplein log
```

Replace `<id>` with the proposal ID. Review requires an interactive terminal. Execute records a dry run after approval.

```bash
uv run python -m videplein backtest
uv run python -m videplein.calibrate
uv run python -m videplein evaluate
uv run pytest
```

The backtest takes about 20 minutes on a laptop CPU. Evaluation runs all three planning arms by default and can call the configured model. Tests run offline without keys or station data.

</details>

## What the backtest found

**53% of the flagged stations ran out of bikes within an hour, versus 40% for “bikes stay the same.”** The test covered 1,285 stations over 28 forecast runs, from 28 November through 4 December 2026. Timestral ran zero-shot on a laptop CPU in 17 minutes. The test only scores running out of bikes. Running out of free docks is shown in the dashboard but wasn't scored.

| Held-out result | Timestral-123M | Bikes stay the same | Same time last week | Random |
| --- | ---: | ---: | ---: | ---: |
| 60-minute mean absolute error (bikes) | **1.77** | 2.27 | 5.76 | |
| 120-minute mean absolute error (bikes) | **2.44** | 3.64 | 5.62 | |
| Flags that really emptied within an hour, out of 840 | **446 (53%)** | 336 (40%) | 205 (24%) | 58 (7%) |

The q10 to q90 interval contained the observed count 78% of the time (nominal 80%). Timestral passed both thresholds set in advance. Top-30 precision beat “bikes stay the same,” and the 60-minute error was 0.78× the baseline, below the 0.90× threshold. [Backtest data](results/backtest.json) · [Protocol](PROTOCOL.md)

**The Large 4 agents nearly match greedy on empty stations and beat it on full docks.** Across the 28 replays, greedy left 236,535 network-wide station-minutes without bikes, the Large 4 agents 237,300 and no action 243,180. No-free-dock minutes: agents 125,220, greedy 125,730. Large 4 run at 15:07 after the reliability fix: all 28 moments got a valid plan (0 errors; 3 drafts rejected, all 3 fixed by the retry; 87 calls). Against greedy the agents left 27.3 more zero-bike station-minutes per moment (95% CI 7.0 to 53.0; better on 2, worse on 10, tied on 16), down from +85.2 before the fix, and 18.2 fewer no-free-dock minutes (95% CI 5.9 to 33.2; better on 8, never worse). Both emptied donors for 105 minutes. The replay shifts recorded bike counts and counts donor stations it empties. It doesn't simulate riders changing their trips and gives deliveries an optimistic start. [Planning evaluation](results/agent_eval.json)

## How a plan gets approved

![Station history in ClickHouse flows through a Timestral forecast and a Large 4 proposal. A dispatcher approves the dry run.](docs/readme-workflow.svg)

1. **Forecast.** [ClickHouse via chDB](videplein/store.py) stores the 15-minute history. [Timestral](videplein/forecast.py) reads only observations before the forecast time and produces q10 through q90 bike counts. [Risk code](videplein/risk.py) estimates the chance each station empties within an hour.
2. **Propose.** [The planner](videplein/planner.py) enumerates legal moves and bike limits. The Large 4 orchestrator, drafter and critic work from those candidates. [The validator](videplein/agent.py) rejects unknown moves, oversize loads, duplicate receivers, overdrawn donors and plans over six stops.
3. **Approve and replay.** [A named dispatcher](videplein/approval.py) types the exact confirmation phrase. The dry run is logged in ClickHouse. [The replay](videplein/simulate.py) compares the same two hours with and without the approved moves. With tracing configured, Langfuse records the agent calls and validator checks.

**Daily workflow:** one Timestral-28M run at 04:00 Europe/Paris, a 24-hour forecast, and alerts grouped into three-hour blocks. [The daily pipeline](#daily-pipeline-timestral-28m) stores them in ClickHouse. The 28M daily replay plans against historical blocks and observed stocks at block start. Full description: [docs/WORKFLOW.md](docs/WORKFLOW.md).

### Architecture

![Animated architecture: Hugging Face to ClickHouse to Timestral to risk and planner to Mistral Large 4, then validator, dispatcher approval, dry run and dashboard; agent runs traced in Langfuse](docs/architecture.gif)

[Still image](docs/architecture.png) · [Interactive version](docs/architecture.html) (open in a browser: pan, zoom, guided views, links to source) · [Archify spec](docs/architecture.archify.json) · [Full experiment notes](docs/EXPERIMENTS.md)

#### Data and model

- **Data:** Vélib' station status from Hugging Face [`angelosaadeh/velib`](https://huggingface.co/datasets/angelosaadeh/velib) (Etalab 2.0), about 95 MB of parquet snapshots plus `stations.csv`, 39 days. `fetch` downloads it into `data/velib/`; `store.py` resamples it to 15-minute steps (last reading per slot). 1,285 stations have usable history.
- **Model:** [Timestral-123M](https://huggingface.co/mistralai/Timestral-123M) (revision pinned in `videplein/config.py`), zero-shot, no training or fine-tuning, laptop CPU. 14-day context, 2-hour horizon in 15-minute steps, quantiles q10 to q90.
- **No covariates:** calendar covariates exist (`forecast.timestral(context_index=...)`) but are off. They are 13× slower (64 stations: 1.8 s vs 24.7 s), and the 14-day context already carries the daily cycle. Their effect on accuracy was not measured.
- **Holdout:** 28 Nov to 5 Dec 2026 (Paris time, end exclusive), after Timestral's release. 28 forecast moments (07:00, 09:00, 12:00 and 17:00 each day), 35,980 station-moment rows. Each forecast sees only data strictly before its moment (`Grid.until`, SQL `ts < origin`).
- **Calibration:** raw risk understates emptying (3.7% predicted vs 5.8% observed). An isotonic fit on the week before the holdout cuts calibration error from 0.021 to 0.002 (`videplein/calibrate.py`, `results/calibration.json`).

#### ClickHouse

Embedded chDB in `.chdb` by default, or ClickHouse Cloud through `clickhouse-connect` when `CLICKHOUSE_HOST` is set (`Store.configured()`). Database `vp`, schema in [`videplein/store.py`](videplein/store.py) and [`videplein/daily.py`](videplein/daily.py). The history cut is SQL; Timestral runs in Python on the query result, and the Plan tab and the Langfuse trace show the exact SQL.

| Table | Contents |
| --- | --- |
| `vp.stations` | `station_id`, name, lat, lon, capacity |
| `vp.status_15m` | `station_id`, `ts`, bikes, docks: 4,699,769 rows |
| `vp.forecast_steps` | every quantile per station and step, with run id and model: 287,840 rows from 28 stored forecasts |
| `vp.risk_60` | P(empty) and P(full) per station and moment, plus the real outcome |
| `vp.runs` | backtest and evaluation summaries |
| `vp.action_log` | every proposal, approval, rejection and dry run |
| `vp.velib_hourly` | daily pipeline: last bikes and docks snapshot per station and hour (`ReplacingMergeTree`) |
| `vp.velib_forecasts` | daily pipeline: one row per `(issued_at, station, horizon)`, `bikes_q05` to `bikes_q95`, `p_empty`, `p_full`, alerts, `actual` (`NULL` when issued) |
| `vp.velib_forecast_blocks` | view: the 24 hours grouped into eight 3-hour blocks; a block alerts if any of its hours does |
| `vp.empty_by_hour`, `vp.empty_minutes_daily` | views aggregated for the dashboard |

chDB allows one process per data folder: copy `.chdb` elsewhere to run the evaluation while the dashboard is open (or point both at ClickHouse Cloud).

#### Daily pipeline (Timestral-28M)

[`videplein/daily.py`](videplein/daily.py), separate from the dashboard's 15-minute, 2-hour replay:

1. **Capture** (`daily-capture`, hourly): reads the official Vélib' GBFS `station_status.json`, keeps `is_installed = 1`, and stamps each snapshot with the end of its hour, so the value for `hh:00` is the last one seen in `[hh-1:00, hh:00)`. `daily-import` bootstraps the same table from the downloaded Hugging Face snapshots.
2. **Context** (at 04:00): 336 hours (two weeks) per station ending at 04:00. Stations need at least 90% hourly coverage; gaps of up to 2 hours are forward-filled, longer gaps stay missing. Capacity is the median of bikes plus docks.
3. **Forecast:** `mistralai/Timestral-28M` zero-shot on CPU, 24 hours ahead (05:00 to 04:00), in batches of 256 stations. Quantiles are sorted and clipped to capacity.
4. **Alerts** (alpha 0.2): empty if q20 ≤ `max(2, 0.1 × capacity)`, full if q80 ≥ `min(capacity − 2, 0.9 × capacity)`. `p_empty` and `p_full` interpolate the quantile curve.
5. **Store:** `vp.velib_forecasts` and the `vp.velib_forecast_blocks` view. `--at` replays a past 04:00 origin (flagged `is_replay`); a live run refuses to start if no station has data for the latest hour.

Backtest of this setup (16 unseen days, 3-hour blocks, vs "same hour yesterday"): 86% of stations that ran empty were flagged (vs 63%), 78% of full ones (vs 54%), F1 0.74 vs 0.63 empty and 0.67 vs 0.54 full, error 3.5 bikes (34% lower). These numbers come from the team's separate backtest, not from `results/` in this repo.

#### Agents and Langfuse spans

One Langfuse trace per run ([`videplein/agent.py`](videplein/agent.py), [`videplein/tracing.py`](videplein/tracing.py)):

```
velib-rebalance
├─ forecast-agent                          code
│   ├─ clickhouse.status_15m               the SQL
│   ├─ timestral.forecast                  model, revision, horizon, quantiles
│   ├─ risk.table
│   └─ planner.candidates                  every legal move + max size
├─ orchestrator → orchestrator.plan        Large 4: how many stops, a brief
├─ drafter → llm.chat [→ llm.chat.retry]   Large 4 picks move ids only
│   └─ validate-proposal                   code guardrail, 1 retry with the reason
├─ critic → critic.review                  Large 4, may send back 1 revision
│   [→ llm.chat.revise → validate-revision]
└─ planner.assign_trucks                   code: 2 trucks × 3 stops, leave-by time
```

- Every LLM call records tokens and cost. Reasoning effort: orchestrator low, drafter medium, critic low (`config.REASONING_EFFORT`).
- One agent run costs about $0.02 to $0.03 and takes 50 to 65 s (16k to 24k tokens at the Large 4 list price of $0.70/M input and $2.10/M output, `config.LLM_PRICES_PER_M`).
- Evaluation runs go into the Langfuse dataset `videplein-heldout-origins`, one item per holdout moment.
- Nothing executes without a human typing `approve <id>`, and execution is a dry run ([`videplein/approval.py`](videplein/approval.py)).

<details>
<summary>Extra datasets we checked (none is in the model yet)</summary>

Each source was checked after the fact on the same 28 holdout moments as a signal check, not by retraining. None has improved the score yet; the list ranks what to try next. A late-published source can still be used if each value is joined only after it was published.

| Source | Finding | Next step |
| --- | --- | --- |
| Île-de-France electricity demand (RTE eco2mix), 90-min lag | r = +0.71 with the share of newly at-risk stations; +0.29 after controlling for date, time of day and network state | Strongest candidate, test first |
| Weather (Open-Meteo, ECMWF IFS) | Rain and temperature track emptying and error, but signs flip after controlling for Sunday and time of day | Test as a covariate |
| Bike counters (Paris open data, delayed) | Prior-hour count AUC 0.60 to 0.64, vs 0.94 to 0.95 for Timestral's own risk | Lagged input only |
| Public and school holidays | None in the holdout week, effect not measurable | Add as a known-future flag (cheap) |
| Daylight | Indistinguishable from commute hours at the 4 clock times | Skip for now |
| Road traffic loops | AUC about 0.51; occupancy effect gone after matching | Skip |
| Events (QFAP, OpenAgenda) | Dock-runout gap +0.05 points after controls | Skip |
| Air quality (CAMS, Les Halles NO2 station) | NO2 and AQI correlations fall to about 0 after controls | Skip |
| Multimodal traffic cameras | Not tested in depth | Skip |

</details>
