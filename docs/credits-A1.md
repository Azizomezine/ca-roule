# Credits for the data and evaluation layer (agent A1)

To be merged into NOTICE.md by its owner. Source repos were read, not run.

| Our code | Taken from | What |
|---|---|---|
| `videplein/metrics.py`: `pinball`, `wql`, `coverage` | guillaumevele/ahead-of-time-demo (MIT), `aot/metrics.py:18-36` | copied |
| `videplein/metrics.py`: `precision_diff_ci`, `ratio_ci` | guillaumevele/ahead-of-time-demo (MIT), `aot/backtest.py:45-53` (`relative_mae_ci`) | adapted: paired bootstrap over origins instead of windows, precision difference added |
| `videplein/metrics.py`: `input_hashes`; `backtest.json` key `inputs_sha256` | guillaumevele/ahead-of-time-demo (MIT), `aot/backtest.py:141` | idea: SHA-256 of every input file in the results |
| `videplein/store.py`: `Store.history`, `videplein/backtest.py`: `checked_history` | qudotcom/timestral-vs-rte (MIT), `tvr/backtest.py:30-39` (`context_for`) | adapted: forecast context read with `ts < origin` inside the SQL |
| `videplein/backtest.py`: `new_run_id`, run id on every stored row | qudotcom/timestral-vs-rte (MIT), `tvr/backtest.py:44-53,95` | adapted |
| `vp.risk_60`, `vp.forecast_steps`, `vp.runs` schema; views `vp.empty_by_hour`, `vp.empty_minutes_daily` | Rokko, JasonLKelly/awshackjuly2025 (no licence), `ad-simulator/setup-clickhouse.sql:5-21,54-77` | rebuilt from the idea: UTC event time and series id in the sort key, hourly and daily rollup views. No code copied |
| `vp.forecast_steps`, `results/forecast_steps.parquet` (one row per origin, station, step) | NateDeMoro/Team_10_HackArizona (no licence), `ml/pipeline/backtest.py:182-247` | rebuilt from the idea: horizon-level backtest rows feeding a band chart and replay |
| `videplein/calibrate.py` | FlightRisk, AngadKumar16/reverie-hacks (MIT), `src/evaluate.py:354-375,501-562` | adapted: calibrator fitted on one period and scored on the next, Brier and mean prediction against the actual rate. Isotonic regression (pool adjacent violators) and Platt scaling rewritten in numpy |
