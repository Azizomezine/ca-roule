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
