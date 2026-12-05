"""Live feed tests: no network, no model.

tests/fixtures/paris_opendata_sample.json holds four real records from the Paris open
data export, fetched 2026-12-05 04:44 UTC: three open stations and one not renting.
The history is synthetic: 15 daily parquet files with one reading per 15 minutes.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from videplein import live
from videplein.forecast import BatchForecast
from videplein.store import Store

FIXTURE = Path(__file__).parent / "fixtures" / "paris_opendata_sample.json"
# stationcode -> our station_id; 9999 exists in history but is absent from the feed
STATIONS = [(101, 40001, "Hôpital Mondor"), (102, 32304, "Charcot - Benfleet"),
            (103, 14111, "Cassini - Denfert-Rochereau"), (104, 7005, "Raspail - Bac"),
            (105, 9999, "Not in feed")]
REPLAY_COLUMNS = ["station_id", "name", "lat", "lon", "capacity", "bikes_now", "docks_now", "q10_60",
                  "q50_60", "q90_60", "min_q10_2h", "p_empty_60", "p_full_60", "minutes_to_empty", "origin"]
LEVELS = np.round(np.arange(0.1, 1.0, 0.1), 2)


def records() -> list[dict]:
    return json.loads(FIXTURE.read_text())


@pytest.fixture
def files(tmp_path: Path) -> tuple[Path, Path]:
    csv = tmp_path / "stations.csv"
    pd.DataFrame({
        "station_id": [s[0] for s in STATIONS], "station_code": [s[1] for s in STATIONS],
        "name": [s[2] for s in STATIONS], "lat": 48.85, "lon": 2.35, "capacity_official": 30,
    }).to_csv(csv, index=False)
    snaps = tmp_path / "snapshots"
    snaps.mkdir()
    # Paris days 2026-11-20 .. 2026-12-04, each file from 23:00 UTC the day before
    for day in pd.date_range("2026-11-20", "2026-12-04", freq="D"):
        ts = pd.date_range(day - pd.Timedelta(hours=1), periods=96, freq="15min", tz="UTC")
        rows = [(int(t.timestamp()) + 30, sid, 10, 20) for t in ts for sid, *_ in STATIONS]
        df = pd.DataFrame(rows, columns=["src_ts", "station_id", "bikes", "docks"])
        df = df.assign(bikes=df.bikes.astype("int16"), docks=df.docks.astype("int16"),
                       is_installed=np.int8(1), is_renting=np.int8(1), is_returning=np.int8(1))
        df.to_parquet(snaps / f"{day:%Y-%m-%d}.parquet", index=False)
    return snaps, csv


def stub_forecaster(seen: dict):
    def run(ctx: np.ndarray) -> BatchForecast:
        seen["ctx"] = ctx
        last = pd.DataFrame(ctx.T).ffill().iloc[-1].to_numpy()
        q = np.repeat(last[:, None, None], 8, axis=1) + (LEVELS - 0.5)[None, None, :] * 4
        return BatchForecast(levels=LEVELS, quantiles=np.maximum(q, 0))
    return run


def test_parse_paris_maps_station_codes_and_drops_closed_stations(files):
    _, csv = files
    d = live.readings("paris_opendata", records(), pd.read_csv(csv))
    assert sorted(d.station_id) == [101, 102, 103]  # 7005 is not renting
    assert d.set_index("station_id").loc[103, "bikes"] == 3
    assert d.ts.nunique() == 1 and d.ts.iloc[0] == pd.Timestamp("2026-12-05 04:04:23", tz="UTC")


def test_fetch_falls_back_to_paris_open_data_and_reports_every_failure():
    def get(url):
        return (403, None) if "smovengo" in url else (200, records())
    assert live.fetch(get)[0] == "paris_opendata"

    with pytest.raises(live.FeedUnavailable) as e:
        live.fetch(lambda url: (403, None))
    assert [s for s, _ in e.value.attempts] == ["velib_gbfs", "paris_opendata"]
    assert all(o == "HTTP 403" for _, o in e.value.attempts)


def test_forecast_now_keeps_the_gap_as_nan_and_ends_on_the_live_reading(files):
    snaps, csv = files
    seen: dict = {}
    rt = live.forecast_now(fetcher=lambda: ("paris_opendata", records()),
                           forecaster=stub_forecaster(seen), snapshots=snaps, stations_csv=csv)
    ctx = seen["ctx"]
    meta = rt.attrs["live"]
    # history ends 22:45 UTC on 4 Dec, live slot is 04:00 UTC on 5 Dec: 20 empty slots
    assert meta["gap_slots"] == 20
    assert np.isnan(ctx[:, -21:-1]).all()
    assert not np.isnan(ctx[:, -22]).any()
    assert ctx.shape[1] == 14 * 96
    assert list(rt.columns) == REPLAY_COLUMNS
    assert sorted(rt.station_id) == [101, 102, 103]  # 104 closed, 105 absent from the feed
    assert rt.set_index("station_id").loc[103, "bikes_now"] == 3  # live, not the stored 10
    assert (rt.origin == pd.Timestamp("2026-12-05 05:15", tz="Europe/Paris")).all()
    assert meta["source"] == "paris_opendata" and meta["forecast_stations"] == 3


def test_live_readings_never_overwrite_history(files):
    snaps, csv = files
    store = live.history_store(pd.Timestamp("2026-12-05 04:00", tz="UTC"), snaps, csv)
    try:
        old = pd.DataFrame({"station_id": [101], "bikes": [1], "docks": [29],
                            "ts": [pd.Timestamp("2026-12-04 12:00", tz="UTC")],
                            "reported": [pd.Timestamp("2026-12-04 12:00", tz="UTC")]})
        with pytest.raises(ValueError, match="not after"):
            live.append_readings(store, old)
    finally:
        store.close()


def test_history_store_loads_only_the_context_window(files):
    snaps, csv = files
    store: Store = live.history_store(pd.Timestamp("2026-12-05 04:00", tz="UTC"), snaps, csv, days=3)
    try:
        first = store.df("SELECT min(ts) AS t FROM vp.status_15m").t[0]
        assert pd.Timestamp(first).tz_localize(None) >= pd.Timestamp("2026-12-01 23:00")
    finally:
        store.close()
