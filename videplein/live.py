"""Live forecast: today's Velib' readings on top of the stored history.

Sources, tried in order:
1. Velib's own GBFS feed (`station_status.json`). Behind Cloudflare; on 2026-12-05 it
   answered HTTP 403 to every client we tried, with or without a browser User-Agent.
2. Paris open data, dataset `velib-disponibilite-en-temps-reel` (ODbL, per its
   catalog metadata), which republishes the same feed. It answered 200 with 1,525 stations.
   It is not real time: each record carries `duedate`, the station's last report, and
   on 2026-12-05 the newest one was about 40 minutes older than the request.

The history (data/velib/snapshots, one parquet file per Paris day) ends with the last
published day. Between its last slot and the live reading there is a gap of several
hours. Those slots stay NaN: Timestral masks NaN context values as unobserved
(`TimestralForecaster._as_context`) instead of reading them as zero bikes, and
`forecast.last_value` forward-fills only to report the current count.

    from videplein import live
    rt = live.forecast_now()          # ~1 min: chDB load of 15 days + Timestral on CPU
    rt.attrs["live"]                  # source, as-of time, gap length, station counts
"""

from __future__ import annotations

import tempfile
from collections.abc import Callable
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

from . import config as C
from . import forecast as F
from . import risk
from .store import Store, _utc

GBFS_STATUS = "https://velib-metropole-opendata.smovengo.cloud/opendata/Velib_Metropole/station_status.json"
PARIS_EXPORT = ("https://opendata.paris.fr/api/explore/v2.1/catalog/datasets/"
                "velib-disponibilite-en-temps-reel/exports/json")
SOURCES = (("velib_gbfs", GBFS_STATUS), ("paris_opendata", PARIS_EXPORT))
USER_AGENT = "vide-plein/0.1 (hackathon demo)"
STALE_MIN = 60  # a station whose last report is this much older than the feed is stale

READING_COLUMNS = ["station_id", "ts", "bikes", "docks", "reported"]


class FeedUnavailable(RuntimeError):
    """No source returned usable data. `attempts` lists (source, outcome) per try."""

    def __init__(self, attempts: list[tuple[str, str]]):
        self.attempts = attempts
        super().__init__("; ".join(f"{s}: {o}" for s, o in attempts))


def _get(url: str) -> tuple[int, object]:
    r = httpx.get(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                  timeout=30, follow_redirects=True)
    return r.status_code, (r.json() if r.status_code == 200 else None)


def fetch(get: Callable[[str], tuple[int, object]] = _get) -> tuple[str, object]:
    """First source that answers 200 with JSON: (source name, payload)."""
    attempts = []
    for name, url in SOURCES:
        try:
            status, payload = get(url)
        except (httpx.HTTPError, ValueError) as e:
            attempts.append((name, f"{type(e).__name__}: {e}"))
            continue
        if status == 200 and payload:
            return name, payload
        attempts.append((name, f"HTTP {status}"))
    raise FeedUnavailable(attempts)


def parse_paris(records: list[dict], stations: pd.DataFrame) -> pd.DataFrame:
    """Paris open data records -> one reading per station in our station_id space.

    `stationcode` matches `station_code` in stations.csv (1,525 of 1,525 on 2026-12-05).
    Same filter as `Store.load`: installed, renting and returning."""
    d = pd.DataFrame(records)
    ok = (d.is_installed == "OUI") & (d.is_renting == "OUI") & (d.is_returning == "OUI")
    d = d[ok]
    code_to_id = pd.Series(stations.station_id.to_numpy(), index=stations.station_code.astype(str))
    d = d.assign(station_id=d.stationcode.astype(str).map(code_to_id)).dropna(subset=["station_id"])
    return pd.DataFrame({
        "station_id": d.station_id.astype("int64"),
        "bikes": d.numbikesavailable.astype(int),
        "docks": d.numdocksavailable.astype(int),
        "reported": pd.to_datetime(d.duedate, utc=True),
    })


def parse_gbfs(payload: dict) -> pd.DataFrame:
    """GBFS station_status -> readings. GBFS station_id is already our station_id."""
    d = pd.DataFrame(payload["data"]["stations"])
    ok = (d.is_installed == 1) & (d.is_renting == 1) & (d.is_returning == 1)
    d = d[ok]
    return pd.DataFrame({
        "station_id": d.station_id.astype("int64"),
        "bikes": d.num_bikes_available.astype(int),
        "docks": d.num_docks_available.astype(int),
        "reported": pd.to_datetime(d.last_reported, unit="s", utc=True),
    })


def readings(source: str, payload, stations: pd.DataFrame) -> pd.DataFrame:
    """Parsed readings, all stamped at the feed's as-of time (its newest report).

    The historical table keys a reading by when it was scraped. The open data copy is
    republished in batches, so the newest `reported` time is the honest scrape time."""
    d = parse_gbfs(payload) if source == "velib_gbfs" else parse_paris(payload, stations)
    as_of = d.reported.max()
    return d.assign(ts=as_of)[READING_COLUMNS].reset_index(drop=True)


def history_store(now: pd.Timestamp, snapshots: Path = C.SNAPSHOTS,
                  stations_csv: Path = C.STATIONS_CSV, days: int = C.CONTEXT_DAYS + 1) -> Store:
    """In-memory ClickHouse loaded with the last `days` daily files before `now`.

    Reuses `Store.load` unchanged by pointing it at a folder of symlinks to just those
    files, so the 15-minute resample is the same SQL the backtest used."""
    files = sorted(snapshots.glob("*.parquet"))
    first = (now.tz_convert(C.TZ) - pd.Timedelta(days=days)).strftime("%Y-%m-%d")
    pick = [f for f in files if f.stem >= first]
    if not pick:
        raise FileNotFoundError(f"no snapshot files from {first} in {snapshots}")
    store = Store(None)
    with tempfile.TemporaryDirectory() as tmp:
        for f in pick:
            (Path(tmp) / f.name).symlink_to(f.resolve())
        store.load(Path(tmp), stations_csv)
    return store


def last_slot(store: Store) -> pd.Timestamp:
    return _utc(store.df("SELECT max(ts) AS t FROM vp.status_15m").t[0])


def append_readings(store: Store, live: pd.DataFrame) -> pd.Timestamp:
    """Insert live readings into vp.status_15m; returns the 15-minute slot they land in.

    Rows at or before the history's last slot are refused: live data must extend the
    tape, never overwrite it."""
    slot = live.ts.iloc[0].floor(C.STEP)
    last = last_slot(store)
    if slot <= last:
        raise ValueError(f"live slot {slot} is not after the history's last slot {last}")
    df = pd.DataFrame({  # noqa: F841 - read by chDB through the Python() table function
        "station_id": live.station_id.astype("uint32"),
        "ts": slot.tz_convert("UTC").tz_localize(None),
        "bikes": live.bikes.astype("int16"),
        "docks": live.docks.astype("int16"),
    })
    store.session.query("INSERT INTO vp.status_15m SELECT * FROM Python(df)")
    return slot


def forecast_now(fetcher: Callable[[], tuple[str, object]] = fetch,
                 forecaster: Callable[[np.ndarray], F.BatchForecast] = F.timestral,
                 snapshots: Path = C.SNAPSHOTS, stations_csv: Path = C.STATIONS_CSV) -> pd.DataFrame:
    """Risk table for the next two hours from now, one row per station with a live reading.

    Columns match results/replay.parquet without the outcome columns (`went_empty_60`,
    `eligible`, `actual_min_60`). `origin` is the slot after the live reading, the same
    convention as the backtest (a forecast at 07:00 sees slots up to 06:45).
    `df.attrs["live"]` holds the provenance shown in the dashboard."""
    source, payload = fetcher()
    stations_all = pd.read_csv(stations_csv)
    live = readings(source, payload, stations_all)
    as_of = live.ts.iloc[0]
    store = history_store(as_of, snapshots, stations_csv)
    try:
        history_end = last_slot(store)
        slot = append_readings(store, live)
        grid, stations = store.matrix(), store.stations()
    finally:
        store.close()

    origin = slot + C.STEP
    ctx = grid.bikes[:, -C.CONTEXT:]
    rt = risk.table(grid, forecaster(ctx), stations)
    has_live = ~np.isnan(grid.bikes[:, -1])
    rt = rt[has_live].reset_index(drop=True).assign(origin=origin.tz_convert(C.TZ))
    rt.attrs["live"] = {
        "source": source,
        "as_of": str(as_of.tz_convert(C.TZ)),
        "origin": str(origin.tz_convert(C.TZ)),
        "history_end": str(history_end.tz_convert(C.TZ)),
        "gap_slots": int((slot - history_end) / C.STEP) - 1,
        "feed_stations": len(live),
        "forecast_stations": len(rt),
        "stale_stations": int((live.reported < as_of - pd.Timedelta(minutes=STALE_MIN)).sum()),
    }
    return rt
