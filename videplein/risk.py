"""From quantile forecasts to "will this station run empty (or full) in the next hour?"."""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import config as C
from .forecast import BatchForecast, last_value
from .store import Grid


def prob_below(fc: BatchForecast, threshold: np.ndarray | float) -> np.ndarray:
    """P(y < threshold) per station and step, read off the forecast's quantile curve.

    Linear interpolation between quantile levels; below the lowest quantile the
    probability is taken as 0, above the highest as 1. Shape (S, H)."""
    q = np.maximum.accumulate(fc.quantiles, axis=2)  # enforce a monotone curve
    s, h, _ = q.shape
    thr = np.broadcast_to(np.asarray(threshold, dtype=float), (s,))
    out = np.empty((s, h))
    for i in range(s):
        for k in range(h):
            out[i, k] = np.interp(thr[i], q[i, k], fc.levels, left=0.0, right=1.0)
    return out


def capacity(grid: Grid, stations: pd.DataFrame) -> np.ndarray:
    """Usable docks per station: the largest bikes + free docks seen in the last 24 h,
    falling back to the official capacity."""
    tot = grid.bikes[:, -96:] + grid.docks[:, -96:]
    obs = np.nanmax(np.where(np.isnan(tot), -1, tot), axis=1)
    official = stations.set_index("station_id").capacity.reindex(grid.station_ids).to_numpy(dtype=float)
    return np.where(obs > 0, obs, official)


def table(grid: Grid, fc: BatchForecast, stations: pd.DataFrame) -> pd.DataFrame:
    """One row per station: what it has now, what it will have in 60 min, and its risks.

    `grid` must be the history up to the forecast origin (`Grid.until`)."""
    cap = capacity(grid, stations)
    p_empty = prob_below(fc, 0.5)  # fewer than one bike
    p_full = 1.0 - prob_below(fc, cap - 0.5)  # no free dock
    a = C.ALERT_STEPS
    st = stations.set_index("station_id").reindex(grid.station_ids)
    df = pd.DataFrame({
        "station_id": grid.station_ids,
        "name": st.name.to_numpy(),
        "lat": st.lat.to_numpy(),
        "lon": st.lon.to_numpy(),
        "capacity": cap,
        "bikes_now": last_value(grid.bikes),
        "docks_now": last_value(grid.docks),
        "q10_60": fc.quantile(0.1)[:, a - 1],
        "q50_60": fc.median[:, a - 1],
        "q90_60": fc.quantile(0.9)[:, a - 1],
        "min_q10_2h": fc.quantile(0.1).min(axis=1),
        "p_empty_60": p_empty[:, :a].max(axis=1),
        "p_full_60": p_full[:, :a].max(axis=1),
    })
    first = np.where(p_empty > 0.5, np.arange(1, fc.quantiles.shape[1] + 1)[None, :], 99).min(axis=1)
    df["minutes_to_empty"] = np.where(first < 99, first * 15, np.nan)
    return df
