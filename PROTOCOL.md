# Backtest protocol (written before the first full backtest run)

Frozen 2026-12-05 ~04:30 CET, before `python -m videplein backtest` was first run.
Shape borrowed from guillaumevele/ahead-of-time-demo PREREG.md (MIT) and the
pre-registration habit of CloseWatch (idea only).

## Data
- Velib' Metropole station status, about one reading per minute, 2026-10-27 to 2026-12-04,
  from https://huggingface.co/datasets/angelosaadeh/velib (etalab-2.0). Resampled to 15 minutes
  (last reading in each slot). Stations with readings in under 80% of slots are dropped.
- Every row postdates Timestral's public release (2026-10-15): no checkpoint has seen it.

## Held-out week
2026-11-28 00:00 to 2026-12-05 00:00, Paris time. Nothing in the code was tuned on it.
Disclosure: one held-out origin (2026-12-01 08:00) was run once as a pipeline smoke test
before this file was written. No parameter was changed after it.

## Origins
Every day of the held-out week at 07:00, 09:00, 12:00 and 17:00 Paris time: 28 origins.
Each forecast sees only slots strictly before its origin (`Grid.until`), last 14 days.

## Forecasters
- Timestral-123M, revision 5a147287, zero-shot, CPU, no covariates. Median for point error.
- Persistence: the last reading carried forward.
- Seasonal naive: the same slot one week earlier.

## Metrics, fixed in advance
1. MAE in bikes per horizon (15 to 120 minutes), all stations, slots with a reading.
2. Coverage of the q10 to q90 interval (nominal 80%).
3. Decision metric (the one that matters): among stations with at least one bike at the
   origin, which run empty (0 bikes) within the next 60 minutes. Each method flags its top
   30 per origin (FlightRisk's fixed alert budget, MIT): Timestral by P(empty within 60 min),
   persistence by fewest bikes now, seasonal naive by fewest bikes in the same hour last week,
   and a seeded random pick. Report hits, precision and recall over all origins.
4. What-if replay of the greedy plan (6 moves) at each origin: minutes with zero bikes at the
   touched stations, without and with the moves, and minutes the donors are emptied.

## Pass line
Timestral is "useful here" if its top-30 precision beats persistence's, and its 60-minute
MAE is at most 0.9 x persistence's. Both are reported whatever the result.

## Added after the run (2026-12-05, about 06:30 CET)

Nothing above this heading changed, and none of what follows changes the pass line.
`protocol_sha256` in results/backtest.json hashes the file up to this heading, so it still
reads 8cf5c644. The backtest was rerun once (run 20261205T045046Z-663b8c) with the
history read from ClickHouse (`ts < origin` in the SQL, checked equal to `Grid.until` at
every origin). It reproduced every pre-registered number: hits 446, 336, 205 and 58,
MAE@60 ratio 0.783, coverage 0.782, pass line passed. results/replay.parquet came out
byte-identical.

New numbers, in results/backtest.json under `added_after_protocol` and `inputs_sha256`:
- Weighted quantile loss over the 21 Timestral quantile levels, all stations, 15 to 120
  minutes: Timestral 0.0918, persistence 0.1785, seasonal naive 0.4318 (baselines as point
  forecasts at every level).
- Coverage of q10 to q90 by horizon, 15 to 120 minutes: 0.779, 0.777, 0.780, 0.778,
  0.782, 0.787, 0.786, 0.787.
- Paired bootstrap over the 28 origins (10,000 resamples, seed 20261205, percentile 95%
  interval): top-30 precision of Timestral minus persistence 0.131 [0.080, 0.182]; MAE@60
  ratio Timestral over persistence 0.783 [0.727, 0.846].
- SHA-256 of the 40 input files (stations.csv and 39 snapshot parquets), combined digest
  4f0ec793.

Calibration of P(empty within 60 min), results/calibration.json, `python -m
videplein.calibrate`: fitted on 28 origins from 2026-11-21 to 2026-11-28 (same four times
a day, 33,922 eligible rows), scored on the held-out week's eligible rows (33,934, 5.8%
went empty). Raw P(empty) is too low on average (mean 0.037).

| | Brier | log loss | ECE (10 bins) | mean P |
|---|---|---|---|---|
| raw | 0.0406 | 0.1390 | 0.0212 | 0.037 |
| isotonic | 0.0386 | 0.1249 | 0.0020 | 0.057 |
| Platt | 0.0389 | 0.1284 | 0.0091 | 0.057 |
