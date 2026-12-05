import numpy as np
import pandas as pd
import pytest

from videplein import daily
from videplein.store import Store

STATION = 21_678_641_363


@pytest.fixture
def hourly():
    store = Store(init_schema=False)
    daily.init(store)
    issued = pd.Timestamp("2025-01-02 04:00", tz="Europe/Paris")
    hours = pd.date_range(end=issued, periods=daily.CONTEXT, freq="h").delete([20, 21, 40, 41, 42])
    rows = pd.DataFrame({
        "station_id": STATION, "hour_ts": hours, "observed_at": hours - pd.Timedelta(minutes=1),
        "bikes": 8, "docks": 12,
    })
    daily.write_hours(store, rows)
    daily.write_hours(store, rows.tail(1).assign(
        bikes=9, docks=11, observed_at=lambda df: df.hour_ts - pd.Timedelta(seconds=10),
    ))
    yield store, issued
    store.close()


def test_context_keeps_long_gaps_and_uses_latest_snapshot(hourly):
    store, issued = hourly
    ids, capacity, context = daily.context_at(store, issued, require_current=True)
    assert ids.tolist() == [STATION]
    assert capacity.tolist() == [20]
    assert context[0, 20:22].tolist() == [8, 8]
    assert np.isnan(context[0, 40:43]).all()
    assert context[0, -1] == 9


def test_quantile_ties_and_block_alerts(hourly, monkeypatch):
    from types import SimpleNamespace

    import torch
    from timestral import TimestralForecaster

    class Model:
        def forecast(self, context, horizon):
            quantiles = torch.full((len(context), 1, horizon, len(daily.LEVELS)), 10.0)
            quantiles[:, :, 1, :] = 2.0
            quantiles[:, :, 4, :] = 22.0
            return SimpleNamespace(quantiles=quantiles, quantile_levels=daily.LEVELS / 100)

    monkeypatch.setattr(TimestralForecaster, "from_pretrained", lambda *args, **kwargs: Model())
    store, _ = hourly
    for _ in range(2):
        assert daily.forecast(store, at="2025-01-02 04:00")["rows"] == 24
    rows = store.df("""
        SELECT horizon, bikes_q95, p_empty, p_full, actual
        FROM vp.velib_forecasts FINAL ORDER BY horizon
    """)
    assert len(rows) == 24 and rows.actual.isna().all()
    assert rows.p_empty[1] == 1
    assert rows.p_full[4] == 1 and rows.bikes_q95[4] == 20
    blocks = store.df("SELECT empty_alert, full_alert FROM vp.velib_forecast_blocks ORDER BY block")
    assert blocks.empty_alert.tolist() == [True] + [False] * 7
    assert blocks.full_alert.tolist() == [False, True] + [False] * 6
