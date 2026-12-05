"""ClickHouse storage through chDB (the embedded ClickHouse engine).

Tables:
- `stations`: id, name, lat, lon, capacity.
- `status_15m`: bikes and free docks per station on a 15-minute grid. Built from the
  per-minute snapshots by taking the last reading in each slot (argMax on the source
  timestamp). A slot with no reading is absent here and becomes NaN in `matrix()`.
- `action_log`: append-only event log. The status of an action is its latest event.

Adapted from guillaumevele/ahead-of-time-demo (MIT), aot/store.py.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from chdb import session

from . import config as C

EVENTS = ("proposed", "invalid", "approved", "rejected", "executed_dry_run")


def _utc(x) -> pd.Timestamp:
    t = pd.Timestamp(x)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def _sql_path(p: Path) -> str:
    return str(p.resolve()).replace("'", "\\'")


@dataclass
class Grid:
    """Station x time matrix of bikes (NaN = no reading)."""

    station_ids: np.ndarray  # (S,)
    index: pd.DatetimeIndex  # (T,) UTC, 15-minute steps
    bikes: np.ndarray  # (S, T) float
    docks: np.ndarray  # (S, T) float

    def until(self, origin: pd.Timestamp) -> "Grid":
        """Everything strictly before `origin`: the only data a forecast made at `origin` may see."""
        n = int(self.index.searchsorted(origin.tz_convert("UTC")))
        return Grid(self.station_ids, self.index[:n], self.bikes[:, :n], self.docks[:, :n])

    def window(self, origin: pd.Timestamp, steps: int) -> tuple[np.ndarray, np.ndarray]:
        """Actual bikes and docks for `steps` slots starting at `origin` (shape (S, steps))."""
        i = int(self.index.searchsorted(origin.tz_convert("UTC")))
        return self.bikes[:, i : i + steps], self.docks[:, i : i + steps]


class Store:
    def __init__(self, path: str | Path | None = None):
        """`path=None` gives a throwaway in-memory session (tests, backtest)."""
        self.session = session.Session(str(path)) if path else session.Session()
        q = self.session.query
        q("CREATE DATABASE IF NOT EXISTS vp")
        q(
            "CREATE TABLE IF NOT EXISTS vp.stations (station_id UInt32, name String, lat Float64, lon Float64, "
            "capacity UInt16) ENGINE = MergeTree ORDER BY station_id"
        )
        q(
            "CREATE TABLE IF NOT EXISTS vp.status_15m (station_id UInt32, ts DateTime('UTC'), "
            "bikes Int16, docks Int16) ENGINE = MergeTree ORDER BY (station_id, ts)"
        )
        q(
            "CREATE TABLE IF NOT EXISTS vp.action_log (id String, event LowCardinality(String), "
            "ts DateTime64(6, 'UTC'), actor String, payload String) ENGINE = MergeTree ORDER BY (id, ts)"
        )

    def close(self) -> None:
        self.session.close()

    def df(self, sql: str) -> pd.DataFrame:
        return self.session.query(sql, "DataFrame")

    # --- loading -------------------------------------------------------------

    def load(self, snapshots: Path = C.SNAPSHOTS, stations_csv: Path = C.STATIONS_CSV) -> dict:
        """Idempotent: rebuilds both tables from the files. Returns row counts."""
        q = self.session.query
        q("TRUNCATE TABLE vp.stations")
        q("TRUNCATE TABLE vp.status_15m")
        q(
            f"INSERT INTO vp.stations SELECT station_id, name, lat, lon, capacity_official "
            f"FROM file('{_sql_path(stations_csv)}', CSVWithNames)"
        )
        q(
            f"""
            INSERT INTO vp.status_15m
            SELECT station_id, toStartOfFifteenMinutes(toDateTime(src_ts, 'UTC')) AS ts,
                   argMax(bikes, src_ts), argMax(docks, src_ts)
            FROM file('{_sql_path(snapshots)}/*.parquet', Parquet)
            WHERE is_installed = 1 AND is_renting = 1 AND is_returning = 1
              AND station_id IN (SELECT station_id FROM vp.stations)
            GROUP BY station_id, ts
            """
        )
        n = self.df("SELECT (SELECT count() FROM vp.stations) AS s, (SELECT count() FROM vp.status_15m) AS r")
        return {"stations": int(n.s[0]), "slots": int(n.r[0])}

    def stations(self) -> pd.DataFrame:
        return self.df("SELECT station_id, name, lat, lon, capacity FROM vp.stations ORDER BY station_id")

    def matrix(self, min_coverage: float = 0.8) -> Grid:
        """Station x 15-minute matrix over the whole loaded range.

        Stations with readings in fewer than `min_coverage` of the slots are dropped
        (closed for works, new, or broken sensors)."""
        rng = self.df("SELECT min(ts) AS a, max(ts) AS b FROM vp.status_15m")
        index = pd.date_range(_utc(rng.a[0]), _utc(rng.b[0]), freq=C.STEP)
        d = self.df(
            f"""
            SELECT station_id, ts, bikes, docks FROM vp.status_15m
            WHERE station_id IN (
                SELECT station_id FROM vp.status_15m GROUP BY station_id
                HAVING count() >= {min_coverage} * {len(index)})
            """
        )
        d["ts"] = pd.to_datetime(d.ts, utc=True)
        ids = np.sort(d.station_id.unique())
        row = pd.Series(np.arange(len(ids)), index=ids)
        col = pd.Series(np.arange(len(index)), index=index)
        r, c = row[d.station_id].to_numpy(), col[d.ts].to_numpy()
        bikes = np.full((len(ids), len(index)), np.nan)
        docks = np.full((len(ids), len(index)), np.nan)
        bikes[r, c] = d.bikes.to_numpy()
        docks[r, c] = d.docks.to_numpy()
        return Grid(ids, index, bikes, docks)

    # --- action log (unchanged design from the upstream demo) ----------------

    def log_event(self, action_id: str, event: str, actor: str, payload: dict) -> None:
        if event not in EVENTS:
            raise ValueError(f"unknown event {event!r}")
        df = pd.DataFrame(  # noqa: F841 - read by chDB through the Python() table function
            [{"id": action_id, "event": event, "ts": datetime.now(timezone.utc), "actor": actor,
              "payload": json.dumps(payload, sort_keys=True, default=str)}]
        )
        self.session.query("INSERT INTO vp.action_log SELECT * FROM Python(df)")

    def events(self, action_id: str | None = None) -> pd.DataFrame:
        df = self.df("SELECT id, event, ts, actor, payload FROM vp.action_log ORDER BY ts")
        return df[df.id == action_id] if action_id else df

    def status(self, action_id: str) -> str | None:
        ev = self.events(action_id)
        return None if ev.empty else str(ev.event.iloc[-1])

    def proposal(self, action_id: str) -> dict | None:
        ev = self.events(action_id)
        ev = ev[ev.event == "proposed"]
        return None if ev.empty else json.loads(ev.payload.iloc[0])
