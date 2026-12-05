"""Forecasters: Timestral (open weights, local CPU) for every station at once, plus baselines.

Timestral loading and pinning from guillaumevele/ahead-of-time-demo (MIT), aot/forecast.py.
Batching and calendar covariates from qudotcom/timestral-vs-rte (MIT), tvr/models.py.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np
import pandas as pd

from . import config as C


@dataclass
class BatchForecast:
    levels: np.ndarray  # (Q,)
    quantiles: np.ndarray  # (S, H, Q)

    def quantile(self, level: float) -> np.ndarray:
        idx = int(np.argmin(np.abs(self.levels - level)))
        if abs(self.levels[idx] - level) > 1e-6:
            raise ValueError(f"quantile level {level} not produced by the model")
        return self.quantiles[:, :, idx]

    @property
    def median(self) -> np.ndarray:  # (S, H)
        return self.quantile(0.5)


def calendar(ts: pd.DatetimeIndex) -> np.ndarray:
    """Known-future calendar features (5, len(ts)) in Paris local time."""
    local = ts.tz_convert(C.TZ)
    hour = local.hour.to_numpy() + local.minute.to_numpy() / 60
    dow = local.dayofweek.to_numpy()
    return np.stack([
        np.sin(2 * np.pi * hour / 24), np.cos(2 * np.pi * hour / 24),
        np.sin(2 * np.pi * dow / 7), np.cos(2 * np.pi * dow / 7),
        (dow >= 5).astype(float),
    ]).astype(np.float32)


@lru_cache(maxsize=1)
def _model():
    import torch
    from timestral import TimestralForecaster

    torch.manual_seed(0)
    return TimestralForecaster.from_pretrained(C.MODEL_ID, device="cpu", revision=C.MODEL_REVISION)


def timestral(context: np.ndarray, horizon: int = C.HORIZON, chunk: int = 256,
              context_index: pd.DatetimeIndex | None = None) -> BatchForecast:
    """Zero-shot forecast of every row of `context` (S, T); NaN marks a missing slot.

    Pass `context_index` to add calendar covariates. Measured 2026-12-05 on a 4-core
    M-series CPU: they make inference about 13x slower (64 stations: 1.8 s plain,
    24.7 s with covariates), so the default is off; 14 days of context already carry
    the daily cycle. Plain: ~0.03 s per station, ~40 s for all of Paris.
    """
    model = _model()
    cal = None
    if context_index is not None:
        full = context_index.append(pd.date_range(context_index[-1] + C.STEP, periods=horizon, freq=C.STEP))
        cal = calendar(full)
    out, levels = [], None
    for s in range(0, len(context), chunk):
        x = context[s : s + chunk].astype(np.float32)
        kw = {} if cal is None else {"known_covariates": np.broadcast_to(cal, (len(x), *cal.shape)).copy()}
        fc = model.forecast(x, prediction_length=horizon, **kw)
        out.append(fc.quantiles.detach().cpu().numpy()[:, 0].astype(float))  # (B, 1, H, Q) -> (B, H, Q)
        levels = np.round(np.asarray(fc.quantile_levels, dtype=float), 2)
    return BatchForecast(levels=levels, quantiles=np.concatenate(out))


def last_value(context: np.ndarray) -> np.ndarray:
    """Last observed value per row (NaN if the row is all missing)."""
    df = pd.DataFrame(context.T).ffill()
    return df.iloc[-1].to_numpy(dtype=float)


def persistence(context: np.ndarray, horizon: int = C.HORIZON) -> np.ndarray:
    """'Nothing changes': every future slot equals the last reading. (S, H)"""
    return np.repeat(last_value(context)[:, None], horizon, axis=1)


def seasonal_naive(context: np.ndarray, horizon: int, season: int) -> np.ndarray:
    """Same slot one season ago, looking further back while it is missing. (S, H)"""
    n = context.shape[1]
    out = np.full((len(context), horizon), np.nan)
    for k in range(horizon):
        i = n + k - season
        while i >= n:
            i -= season
        col = np.full(len(context), np.nan)
        j = i
        while j >= 0 and np.isnan(col).any():
            fill = np.isnan(col)
            col[fill] = context[fill, j]
            j -= season
        out[:, k] = col
    return out


def call_params(n_series: int, levels: np.ndarray | None = None) -> dict:
    """The arguments of the `timestral()` call that made a forecast, for traces and the dashboard.
    `levels` are the quantile levels the model returned; without them (a replay of stored
    forecasts) the stored ones are listed: q10, q50 and q90 per step in vp.forecast_steps."""
    return {"model": C.MODEL_ID, "revision": C.MODEL_REVISION,
            "context_steps": C.CONTEXT, "context_days": C.CONTEXT_DAYS,
            "horizon_steps": C.HORIZON, "horizon_min": C.HORIZON * 15,
            "quantiles": [float(x) for x in levels] if levels is not None else [0.1, 0.5, 0.9],
            "quantiles_source": "model output" if levels is not None else "stored in vp.forecast_steps",
            "series": int(n_series), "covariates": False}
