# Credits

## Code adapted (MIT)

| From | What we took | Where it lives here |
|---|---|---|
| [guillaumevele/ahead-of-time-demo](https://github.com/guillaumevele/ahead-of-time-demo), Copyright (c) Guillaume Velé, MIT (`LICENSE.upstream`) | chDB store and action log, Langfuse tracer, agent structure, human approval gate, CLI shape, pre-registered protocol habit | `videplein/store.py`, `tracing.py`, `agent.py`, `approval.py`, `__main__.py`, `PROTOCOL.md` |
| [qudotcom/timestral-vs-rte](https://github.com/qudotcom/timestral-vs-rte), MIT | strict cutoff rule: a forecast only sees slots before its origin | `Grid.until` in `videplein/store.py`, `backtest.py` |
| [AngadKumar16/reverie-hacks](https://github.com/AngadKumar16/reverie-hacks) (FlightRisk), MIT | fixed alert budget scoring (top N per period vs baselines and random) | `backtest.top_k_hits`, `summarize` |

Removed from upstream: the agent-proof receipt step (needs Node) and the bike-counter data.

## Ideas only, no code copied

| Project | Idea |
|---|---|
| Nerve (shrikantwagh/nerve-iot-telemetry) | the model chooses from a validated plan, code computes every number (`planner.py`, `agent.validate`) |
| GreenWave (rohanjain1648/GreenWave) | with and without the agent on one recorded input tape (`simulate.py`) |
| BrowserDelta | paired with/without report per case (dashboard what-if panel) |
| CloseWatch | replay scrubber: forecast at decision time, outcome revealed after (dashboard "Reveal" toggle) |
| StrataLearn | outcome scores attached to the trace (`Tracer.score`) |

## Data and models

- Velib' Metropole station status: [angelosaadeh/velib](https://huggingface.co/datasets/angelosaadeh/velib) on Hugging Face, Licence Ouverte etalab-2.0.
- Timestral-123M, Mistral AI, via the `timestral` package (revision pinned in `videplein/config.py`).
- Mistral Large 4 through the Mistral API.
