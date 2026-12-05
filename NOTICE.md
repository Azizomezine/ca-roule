# Credits

Source repositories were read, never run. Per-wave detail with file and line references: `docs/credits-A1.md` (data and evaluation), `docs/credits-A2.md` (agent layer), `docs/credits-A3.md` (live feed and design).

## Code adapted (MIT)

| From | What we took | Where it lives here |
|---|---|---|
| [guillaumevele/ahead-of-time-demo](https://github.com/guillaumevele/ahead-of-time-demo), Copyright (c) Guillaume Velé, MIT (`LICENSE.upstream`) | chDB store and action log, Langfuse tracer, agent structure, human approval gate, CLI shape, pre-registered protocol habit; pinball and quantile loss (`aot/metrics.py:18-36`), bootstrap CI (`aot/backtest.py:45-53`), input hashes (`aot/backtest.py:141`) | `videplein/store.py`, `tracing.py`, `agent.py`, `approval.py`, `__main__.py`, `metrics.py`, `PROTOCOL.md` |
| [qudotcom/timestral-vs-rte](https://github.com/qudotcom/timestral-vs-rte), MIT | strict cutoff, now inside the SQL (`tvr/backtest.py:30-39`); run id on every stored row (`:44-53,95`) | `Store.history`, `Grid.until`, `backtest.py` |
| [AngadKumar16/reverie-hacks](https://github.com/AngadKumar16/reverie-hacks) (FlightRisk), MIT | fixed alert budget scoring (top N vs baselines and random); calibrator fitted on one period and scored on the next (`src/evaluate.py:354-375,501-562`) | `backtest.top_k_hits`, `summarize`, `videplein/calibrate.py` |

Removed from upstream: the agent-proof receipt step (needs Node) and the bike-counter data.

## Ideas rebuilt in our own code

| Project | Idea | Where it lives here |
|---|---|---|
| Nerve (shrikantwagh/nerve-iot-telemetry) | the model chooses from a validated plan; violations go back to the model as text | `planner.candidates`, `agent.validate`, one retry with the reason in `agent.propose` |
| Grid Green (datahacks-2026/grid-green) | best window over a forecast curve | "leave by" time per truck in `planner.assign_trucks` |
| GreenWave (rohanjain1648/GreenWave) | arms replayed on one recorded input tape | `simulate.replay`, three arms in `evaluate.py` |
| BrowserDelta (jaykbpark/browser-use-compaction-co) | paired per-case report with an inspector | `evaluate.summarize`, `results/agent_eval.parquet` |
| SubStrata (shivanshb828/daytona-hack) | one evaluation record per item with prediction, actual and score | Langfuse dataset and experiment runs in `evaluate.log_langfuse` |
| Rokko (JasonLKelly/awshackjuly2025) | typed ClickHouse event tables with hourly and daily rollup views | `vp.risk_60`, `vp.forecast_steps`, `vp.runs`, `vp.empty_by_hour`, `vp.empty_minutes_daily` |
| Nuclear derating (NateDeMoro/Team_10_HackArizona) | horizon-level backtest rows feeding a band chart | `vp.forecast_steps`, `results/forecast_steps.parquet` |
| CloseWatch (lili1501/Gator-Quant-hacks) | replay scrubber: forecast first, outcome revealed after | Replay screen |

## Data, models and fonts

- Velib' Metropole station history: [angelosaadeh/velib](https://huggingface.co/datasets/angelosaadeh/velib) on Hugging Face, Licence Ouverte etalab-2.0.
- Velib' live status: opendata.paris.fr dataset `velib-disponibilite-en-temps-reel`, ODbL. Arrondissement outlines: opendata.paris.fr dataset `arrondissements`, ODbL.
- Timestral-123M, Mistral AI, via the `timestral` package (revision pinned in `videplein/config.py`).
- Mistral Large 4 through the Mistral API.
- Archivo font, Google Fonts, SIL Open Font License.
