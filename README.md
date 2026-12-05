# Vide/Plein

Every morning about 600 of Paris's 1,500 Velib' stations hit zero bikes, and around 400 stay empty for over an hour (measured on 1 to 3 December 2026 in the data below). Vide/Plein forecasts every station two hours ahead with **Timestral-123M**, asks **Mistral Large 4** to pick truck moves from stations with spare bikes, and stops there: a human dispatcher approves before anything moves. Data lives in **ClickHouse** (embedded, chDB); every agent run is traced in **Langfuse**.

```
ClickHouse (chDB)          Timestral-123M            code                 Mistral Large 4        human
15-min status per   -->   q10..q90 bikes, 2 h  -->  P(empty in 60 min)  -->  picks moves from  -->  types "approve <id>"
station, 4.7 M rows       per station, CPU         + every legal move       the legal list          -> dry-run dispatch
                                                     (donor, radius, cap)    + validator re-checks   -> what-if replay
```

## Run it

```bash
uv sync
uv run python -m videplein fetch       # ~95 MB from Hugging Face into data/velib
uv run python -m videplein load        # builds vp.stations and vp.status_15m
uv run python -m videplein backtest    # held-out week, 28 forecast moments, ~20 min on a laptop CPU
uv run python -m videplein evaluate    # LLM vs greedy vs no action on the 28 moments (calls the LLM)
uv run python -m videplein.calibrate   # calibrate P(empty) on the week before, score on the held-out week
uv run streamlit run app.py            # the dashboard
uv run pytest                          # offline tests: no model, no key, no data
```

`load` also imports the committed results in `results/`, so the dashboard works without rerunning the backtest. Current state, results and the remaining work: [STATUS.md](STATUS.md). The redesigned dashboard is specified in `design/` (open `design/wireframe.html`).

Optional keys, read from the environment: `MISTRAL_API_KEY`; `OPENAI_API_KEY` as a test stand-in when no Mistral key is set (model `OPENAI_MODEL`, default `gpt-4.1`, labelled as a stand-in everywhere); with neither, the agent falls back to a greedy plan, labelled as such; `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST`. The CLI refuses an untraced agent run unless you pass `--allow-untraced`.

Agent from the terminal:

```bash
uv run python -m videplein propose --at "2026-12-04 08:00"   # writes a proposal, executes nothing
uv run python -m videplein review <id>                       # interactive terminal only
uv run python -m videplein execute <id>                      # dry run, refused unless a human approved
uv run python -m videplein log
```

## The dashboard

![Forecast map with what really happened revealed](docs/forecast-map.png)

1. **Forecast map**: pick a moment in the held-out week. Red stations will probably run empty within the hour, blue ones fill up, orange rings mark the 30 flagged for the dispatcher. "Reveal what happened next" blacks out the stations that really hit zero.
2. **Agent and approval**: the agent proposes moves (arcs on the map, rationale, Langfuse trace link). The dispatcher types `approve <id>` or rejects. Then the same recorded two hours replay with and without the moves.
3. **Backtest**: forecast error by horizon against two baselines, precision of the top 30 flagged against three baselines, the pass line fixed before the run.
![Agent plan, human approval, dry run and what-if replay](docs/agent-approval.png)

4. **Action log**: every proposal, decision and dry run, from ClickHouse.

## Results on the held-out week

28 Nov to 5 Dec 2026, 28 forecast moments (07:00, 09:00, 12:00, 17:00 each day), 1,285 stations, Timestral-123M zero-shot on a laptop CPU (17 min for the whole run). From `results/backtest.json`:

| | Timestral-123M | bikes stay the same | same time last week | random |
|---|---|---|---|---|
| Error at 60 min (bikes) | **1.77** | 2.27 | 5.76 | |
| Error at 120 min (bikes) | **2.44** | 3.64 | 5.62 | |
| Top 30 flagged that really emptied within the hour (840 flags) | **446 (53%)** | 336 (40%) | 205 (24%) | 58 (7%) |

- The q10 to q90 interval held the real count 78% of the time (nominal 80%).
- Pass line fixed in advance (precision above "stay the same" and 60-minute error at most 0.9 of it): **passed**, with a ratio of 0.78.
- What-if, greedy plan (6 stops per moment, 168 moves, 655 bikes): minutes with zero bikes at the touched stations went from 7,305 to 660, and the moves emptied donors for 105 minutes. This is the optimistic replay described below, not a field result.

## How it stays honest

- The model never computes a number. `planner.candidates` lists every legal move with its maximum size; the model picks move ids; `agent.validate` rejects unknown moves, oversize moves, a receiver served twice, an overdrawn donor or more than 6 stops. A rejected answer is logged as `invalid`.
- Nothing executes without a named human typing the exact phrase, and execution is a dry run.
- Each forecast sees only data strictly before its moment (`Grid.until`). The held-out week (28 Nov to 5 Dec 2026) postdates Timestral's release, and the metrics and pass line were written in `PROTOCOL.md` before the first full run.
- The what-if replay is an approximation, stated in the UI: a delivery shifts the station's recorded curve, it does not model riders who would have taken the extra bikes. Donor minutes emptied by the plan are counted, not hidden.

## Built during the event

The organizers allow code written before hacking started (10:30, 5 Dec 2026) if teams say what is new. Before 10:30: the data loader, Timestral batch forecast, risk table, planner, single-call agent with validator, approval gate, what-if replay, backtest, calibration, three-arm evaluation (with a gpt-4.1 stand-in) and the dashboard design. From the git history since 10:30:

| Time | Change |
|---|---|
| 10:56 to 11:17 | Dashboard rebuilt to the design: replay, plan and approve, evaluation, live, action log; reject with a reason; run id pinning |
| 13:23 | Multi-agent run on Mistral Large 4: forecast agent, orchestrator, drafter, critic, each its own Langfuse span, shown in the Plan tab |
| 13:30 | Cost per run (Large 4 list price), reasoning effort per role, evaluation runs all four roles |
| 13:40 | Agent traces are public links |
| 13:54 | Forecast range next to each truck move: median and q10 to q90, bikes needed in each case |
| 14:10 | Reliability: retries on transient API errors, every station above 50% risk gets a stop, drafter and critic see the greedy plan, each run records how it compares with greedy |
| 14:13 | The ClickHouse SQL and the Timestral call behind each plan, shown in the Plan tab and on the forecast-agent span in Langfuse |

Demo script in the organizers' order: [docs/PITCH.md](docs/PITCH.md).

## Layout

| File | Job |
|---|---|
| `videplein/store.py` | ClickHouse tables, 15-minute resample, station x time matrix, action log |
| `videplein/forecast.py` | Timestral batch forecast, persistence and seasonal baselines |
| `videplein/risk.py` | P(empty) and P(full) from the quantile curve, risk table |
| `videplein/planner.py` | legal moves and the greedy baseline plan |
| `videplein/agent.py` | Mistral call, validator, traced agent run |
| `videplein/approval.py` | human gate and dry-run execute |
| `videplein/simulate.py` | with/without replay on the recorded tape |
| `videplein/backtest.py` | held-out week evaluation |
| `app.py` | Streamlit dashboard |

Built on [guillaumevele/ahead-of-time-demo](https://github.com/guillaumevele/ahead-of-time-demo) (MIT) with parts from other MIT projects; see `NOTICE.md`.
