"""ClickHouse storage through chDB locally or ClickHouse Connect remotely.

Tables:
- `stations`: id, name, lat, lon, capacity.
- `status_15m`: bikes and free docks per station on a 15-minute grid. Built from the
  per-minute snapshots by taking the last reading in each slot (argMax on the source
  timestamp). A slot with no reading is absent here and becomes NaN in `matrix()`.
- `action_log`: append-only event log. The status of an action is its latest event.
- `runs`: one row per backtest or calibration run (run id, model, protocol hash, summary JSON).
- `risk_60`: one row per (run, origin, station): the risk table the forecast produced at that
  origin and what really happened in the next hour. Same columns as results/replay.parquet.
- `forecast_steps`: one row per (run, origin, station, step 1..8): the q10/q50/q90 band and the
  actual count (NULL when the station did not report), for an uncertainty band chart.
- Views `empty_by_hour` and `empty_minutes_daily`: rollups of `status_15m` for the dashboard.

Adapted from guillaumevele/ahead-of-time-demo (MIT), aot/store.py. Run, forecast and rollup
tables follow the schema style of Rokko (JasonLKelly/awshackjuly2025,
ad-simulator/setup-clickhouse.sql: UTC event time and series id in the sort key, hourly and
daily rollup views) and the horizon-level backtest rows of NateDeMoro/Team_10_HackArizona
(ml/pipeline/backtest.py:182-247). The cutoff-in-SQL read (`history`) follows
qudotcom/timestral-vs-rte (MIT), tvr/backtest.py:30-39.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import pandas as pd
from chdb import session

from . import config as C

EVENTS = ("proposed", "invalid", "approved", "rejected", "executed_dry_run")

# Columns of results/replay.parquet, in order; `risk_at` returns exactly these.
RISK_COLUMNS = ("station_id", "name", "lat", "lon", "capacity", "bikes_now", "docks_now", "q10_60", "q50_60",
                "q90_60", "min_q10_2h", "p_empty_60", "p_full_60", "minutes_to_empty", "origin",
                "went_empty_60", "eligible", "actual_min_60")
_RISK_FLOATS = ("lat", "lon", "capacity", "bikes_now", "docks_now", "q10_60", "q50_60", "q90_60", "min_q10_2h",
                "p_empty_60", "p_full_60", "minutes_to_empty", "actual_min_60")
BAND_COLUMNS = ("station_id", "target_ts", "q10", "q50", "q90", "actual")


def _utc(x) -> pd.Timestamp:
    t = pd.Timestamp(x)
    return t.tz_localize("UTC") if t.tzinfo is None else t.tz_convert("UTC")


def _sql_path(p: Path) -> str:
    return str(p.resolve()).replace("'", "\\'")


def _sql_ts(t) -> str:
    """A ClickHouse DateTime literal for `t`. Slots are whole seconds, so for any slot time
    `ts < _sql_ts(t)` holds exactly when `ts < t` (seconds are rounded up)."""
    sec = -(-_utc(t).value // 1_000_000_000)
    return f"toDateTime({sec}, 'UTC')"


def _epoch_ms(col: pd.Series) -> pd.Series:
    return (pd.to_datetime(col, utc=True).astype("datetime64[ms, UTC]").astype("int64")).astype("int64")


def _q(text: str) -> str:
    """A string literal body for SQL: run ids are ours, but never trust a quote."""
    return str(text).replace("\\", "\\\\").replace("'", "\\'")


def _ids_sql(ids) -> str:
    return ", ".join(str(int(i)) for i in ids)


def _local(col: pd.Series) -> pd.Series:
    """UTC timestamps from ClickHouse to Paris time, microsecond unit (the dtype of replay.parquet)."""
    return pd.to_datetime(col, utc=True).dt.tz_convert(C.TZ).astype(f"datetime64[us, {C.TZ}]")


def _pivot(d: pd.DataFrame, ids: np.ndarray, index: pd.DatetimeIndex) -> Grid:
    """Long (station_id, ts, bikes, docks) rows to a station x slot Grid; absent slots are NaN."""
    ts = pd.to_datetime(d.ts, utc=True)
    row = pd.Series(np.arange(len(ids)), index=ids)
    col = pd.Series(np.arange(len(index)), index=index)
    r, c = row[d.station_id].to_numpy(), col[ts].to_numpy()
    bikes = np.full((len(ids), len(index)), np.nan)
    docks = np.full((len(ids), len(index)), np.nan)
    bikes[r, c] = d.bikes.to_numpy()
    docks[r, c] = d.docks.to_numpy()
    return Grid(ids, index, bikes, docks)


def history_sql(origin, station_ids, start) -> str:
    """The query `Store.history` runs: slots from `start` up to, not including, `origin`."""
    return (
        f"""
            SELECT station_id, ts, bikes, docks FROM vp.status_15m
            WHERE ts < {_sql_ts(origin)} AND ts >= {_sql_ts(start)} AND station_id IN ({_ids_sql(station_ids)})
            """
    )


def risk_at_sql(origin, run_id: str | None = None) -> str:
    """The query `Store.risk_at` runs."""
    o = _sql_ts(origin)
    cols = ", ".join(c for c in RISK_COLUMNS)
    run = f"'{_q(run_id)}'" if run_id else f"(SELECT max(run_id) FROM vp.risk_60 WHERE origin = {o})"
    return (
        f"""
            SELECT {cols} FROM vp.risk_60
            WHERE origin = {o} AND run_id = {run}
            ORDER BY station_id
            """
    )


def matrix_sql(min_coverage: float, slots: int) -> str:
    """The query `Store.matrix` runs for the station x slot matrix."""
    return (
        f"""
            SELECT station_id, ts, bikes, docks FROM vp.status_15m
            WHERE station_id IN (
                SELECT station_id FROM vp.status_15m GROUP BY station_id
                HAVING count() >= {min_coverage} * {slots})
            """
    )


SCALE_SQL = ("SELECT (SELECT count() FROM vp.status_15m) AS status_15m_rows, "
             "(SELECT uniqExact(station_id) FROM vp.status_15m) AS stations_reporting, "
             "(SELECT count() FROM vp.stations) AS stations, "
             "(SELECT count() FROM vp.forecast_steps) AS forecast_step_rows, "
             "(SELECT count() FROM vp.risk_60) AS risk_rows, "
             "(SELECT uniqExact(run_id, origin) FROM vp.risk_60) AS stored_forecast_origins")


@dataclass
class Grid:
    """Station x time matrix of bikes (NaN = no reading)."""

    station_ids: np.ndarray  # (S,)
    index: pd.DatetimeIndex  # (T,) UTC, 15-minute steps
    bikes: np.ndarray  # (S, T) float
    docks: np.ndarray  # (S, T) float

    def until(self, origin: pd.Timestamp) -> Grid:
        """Everything strictly before `origin`: the only data a forecast made at `origin` may see."""
        n = int(self.index.searchsorted(origin.tz_convert("UTC")))
        return Grid(self.station_ids, self.index[:n], self.bikes[:, :n], self.docks[:, :n])

    def window(self, origin: pd.Timestamp, steps: int) -> tuple[np.ndarray, np.ndarray]:
        """Actual bikes and docks for `steps` slots starting at `origin` (shape (S, steps))."""
        i = int(self.index.searchsorted(origin.tz_convert("UTC")))
        return self.bikes[:, i : i + steps], self.docks[:, i : i + steps]


class Store:
    def __init__(self, path: str | Path | None = None, *, client=None, init_schema: bool = True):
        """Use a remote client if supplied, a local path, or a throwaway chDB session."""
        self.client = client
        self.session = None if client is not None else (session.Session(str(path)) if path else session.Session())
        if init_schema:
            try:
                self._init_schema()
            except Exception:
                self.close()
                raise

    @classmethod
    def configured(cls, *, init_schema: bool = True) -> Store:
        host = os.getenv("CLICKHOUSE_HOST", "").strip()
        if not host:
            return cls(C.DB_PATH, init_schema=init_schema)
        user = os.getenv("CLICKHOUSE_USER", "").strip()
        password = os.getenv("CLICKHOUSE_PASSWORD", "")
        if not user or not password:
            raise ValueError("Set CLICKHOUSE_USER and CLICKHOUSE_PASSWORD to connect to ClickHouse Cloud.")
        from clickhouse_connect import get_client

        client = get_client(host=host, port=int(os.getenv("CLICKHOUSE_PORT", "8443")), secure=True,
                            username=user, password=password, autogenerate_session_id=False)
        return cls(client=client, init_schema=init_schema)

    def _init_schema(self) -> None:
        q = self.session.query if self.client is None else self.client.command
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
        # Floats are Nullable: chDB reads a pandas NaN as NULL, and NULL into a plain Float64 becomes 0.
        q(
            "CREATE TABLE IF NOT EXISTS vp.runs (run_id String, kind LowCardinality(String), "
            "created_at DateTime('UTC'), model String, model_revision String, protocol_sha256 String, "
            "summary String) ENGINE = MergeTree ORDER BY (kind, run_id)"
        )
        floats = ", ".join(f"{c} Nullable(Float64)" for c in _RISK_FLOATS)
        q(
            "CREATE TABLE IF NOT EXISTS vp.risk_60 (run_id String, model LowCardinality(String), "
            "split LowCardinality(String), origin DateTime('UTC'), station_id UInt32, name String, "
            f"{floats}, went_empty_60 Bool, eligible Bool) ENGINE = MergeTree ORDER BY (origin, station_id, run_id)"
        )
        q(
            "CREATE TABLE IF NOT EXISTS vp.forecast_steps (run_id String, model LowCardinality(String), "
            "origin DateTime('UTC'), station_id UInt32, step UInt8, target_ts DateTime('UTC'), "
            "q10 Nullable(Float64), q50 Nullable(Float64), q90 Nullable(Float64), actual Nullable(Float64)) "
            "ENGINE = MergeTree ORDER BY (origin, station_id, step, run_id)"
        )
        # Rollups for the dashboard, computed by ClickHouse from the 15-minute table.
        q(
            "CREATE VIEW IF NOT EXISTS vp.empty_by_hour AS "
            "SELECT toStartOfHour(ts) AS hour, uniqExactIf(station_id, bikes = 0) AS stations_empty, "
            "uniqExactIf(station_id, docks = 0) AS stations_full, uniqExact(station_id) AS stations_reporting, "
            "countIf(bikes = 0) / uniqExact(ts) AS mean_empty_per_slot "
            "FROM vp.status_15m GROUP BY hour"
        )
        q(
            "CREATE VIEW IF NOT EXISTS vp.empty_minutes_daily AS "
            f"SELECT toDate(ts, '{C.TZ}') AS day, station_id, 15 * countIf(bikes = 0) AS empty_min, "
            "15 * countIf(docks = 0) AS full_min, count() AS slots "
            "FROM vp.status_15m GROUP BY day, station_id"
        )

    def close(self) -> None:
        connection = self.session if self.client is None else self.client
        connection.close()

    def df(self, sql: str) -> pd.DataFrame:
        if self.client is not None:
            return self.client.query_df(sql)
        return self.session.query(sql, "DataFrame")

    def _insert_frame(self, table: str, df: pd.DataFrame, local_sql: str, *, dates=()) -> None:
        if df.empty:
            return
        if self.client is None:
            self.session.query(local_sql)
            return
        for source, target, unit in dates:
            df[source] = pd.to_datetime(df[source], unit=unit, utc=True)
            if source != target:
                df = df.rename(columns={source: target})
        self.client.insert_df(table, df, column_names=list(df.columns))

    # --- loading -------------------------------------------------------------

    def load(self, snapshots: Path = C.SNAPSHOTS, stations_csv: Path = C.STATIONS_CSV) -> dict:
        """Load station history from local files, then import the committed replay."""
        if self.client is not None:
            return self._load_remote(snapshots, stations_csv)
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
        return {"stations": int(n.s[0]), "slots": int(n.r[0]), **self.import_results()}

    def _load_remote(self, snapshots: Path, stations_csv: Path) -> dict:
        # Keep the existing local SQL resampling. Server-side file() cannot see the caller's files.
        existing = self.df("SELECT (SELECT count() FROM vp.stations) AS stations, "
                           "(SELECT count() FROM vp.status_15m) AS slots").iloc[0]
        if existing.stations or existing.slots:
            raise RuntimeError("Cloud history tables already contain data. Use the existing history or an empty "
                               "service for an initial load. Import saved forecasts separately if needed.")
        with TemporaryDirectory(prefix="videplein-upload-") as directory:
            staging = Store(Path(directory) / "staging")
            try:
                counts = staging.load(snapshots, stations_csv)
                stations = staging.stations()
                if not stations.empty:
                    self.client.insert_df("vp.stations", stations, column_names=list(stations.columns))
                for day in staging.df("SELECT DISTINCT toDate(ts, 'UTC') AS day FROM vp.status_15m ORDER BY day").day:
                    start = pd.Timestamp(day, tz="UTC")
                    end = start + pd.Timedelta(days=1)
                    frame = staging.df(
                        "SELECT station_id, ts, bikes, docks FROM vp.status_15m "
                        f"WHERE ts >= {_sql_ts(start)} AND ts < {_sql_ts(end)}"
                    )
                    frame["ts"] = pd.to_datetime(frame.ts, utc=True)
                    self.client.insert_df("vp.status_15m", frame, column_names=list(frame.columns))
            finally:
                staging.close()
        return {"stations": counts["stations"], "slots": counts["slots"], **self.import_results()}

    def import_results(self, results: Path = C.RESULTS) -> dict:
        """Load committed backtest results into vp.risk_60 / vp.forecast_steps if they are not
        there yet, so a fresh checkout gets the dashboard tables without the 17-minute run."""
        meta = results / "backtest.json"
        if not meta.exists():
            return {}
        summary = json.loads(meta.read_text())
        run_id = summary.get("run_id", "00000000T000000Z-imported")  # sorts before any real run
        present = self.df(f"""
            SELECT
                (SELECT count() FROM vp.risk_60 WHERE run_id = '{run_id}') AS risks,
                (SELECT count() FROM vp.forecast_steps WHERE run_id = '{run_id}') AS steps,
                (SELECT count() FROM vp.runs WHERE run_id = '{run_id}') AS runs
        """).iloc[0]
        out = {}
        if not present.risks and (results / "replay.parquet").exists():
            out["risk_rows"] = self.write_risk(run_id, "holdout", pd.read_parquet(results / "replay.parquet"),
                                               summary.get("model", C.MODEL_ID))
        if not present.steps and (results / "forecast_steps.parquet").exists():
            out["step_rows"] = self.write_steps(run_id, pd.read_parquet(results / "forecast_steps.parquet"),
                                                summary.get("model", C.MODEL_ID))
        if not present.runs:
            self.write_run(run_id, "backtest", summary)
        return out

    def stations(self) -> pd.DataFrame:
        return self.df("SELECT station_id, name, lat, lon, capacity FROM vp.stations ORDER BY station_id")

    def matrix(self, min_coverage: float = 0.8) -> Grid:
        """Station x 15-minute matrix over the whole loaded range.

        Stations with readings in fewer than `min_coverage` of the slots are dropped
        (closed for works, new, or broken sensors)."""
        rng = self.df("SELECT min(ts) AS a, max(ts) AS b FROM vp.status_15m")
        index = pd.date_range(_utc(rng.a[0]), _utc(rng.b[0]), freq=C.STEP)
        self.last_matrix_sql = matrix_sql(min_coverage, len(index))
        d = self.df(self.last_matrix_sql)
        return _pivot(d, np.sort(d.station_id.unique()), index)

    def history(self, origin: pd.Timestamp, station_ids: np.ndarray, start: pd.Timestamp) -> Grid:
        """What a forecast made at `origin` may see, read with the cutoff inside the SQL.

        Same result as `matrix().until(origin)` when `station_ids` and `start` come from that
        matrix: the slots from `start` up to, not including, `origin`."""
        start, origin = _utc(start), _utc(origin)
        index = pd.date_range(start, origin, freq=C.STEP, inclusive="left")
        ids = np.asarray(station_ids)
        if len(index) == 0 or len(ids) == 0:
            return Grid(ids, index, np.full((len(ids), len(index)), np.nan), np.full((len(ids), len(index)), np.nan))
        d = self.df(history_sql(origin, ids, start))
        return _pivot(d, ids, index)

    # --- backtest outputs ----------------------------------------------------

    def write_run(self, run_id: str, kind: str, summary: dict) -> None:
        df = pd.DataFrame([{  # noqa: F841 - read by chDB through the Python() table function
            "run_id": run_id, "kind": kind, "created_at": int(datetime.now(timezone.utc).timestamp()),
            "model": str(summary.get("model", "")), "model_revision": str(summary.get("model_revision", "")),
            "protocol_sha256": str(summary.get("protocol_sha256", "")),
            "summary": json.dumps(summary, sort_keys=True, default=str)}])
        self._insert_frame("vp.runs", df,
            "INSERT INTO vp.runs SELECT run_id, kind, toDateTime(created_at, 'UTC'), model, model_revision, "
            "protocol_sha256, summary FROM Python(df)", dates=(("created_at", "created_at", "s"),))

    def write_risk(self, run_id: str, split: str, rows: pd.DataFrame, model: str = C.MODEL_ID) -> int:
        """Append risk-table rows (the columns of replay.parquet) for one run. Returns rows written."""
        df = pd.DataFrame({
            "run_id": run_id, "model": model, "split": split,
            "origin_ms": _epoch_ms(rows.origin).to_numpy(),
            "station_id": rows.station_id.to_numpy(dtype=np.int64),
            "name": rows.name.astype(str).to_numpy(),
            **{c: rows[c].to_numpy(dtype=float) for c in _RISK_FLOATS},
            "went_empty_60": rows.went_empty_60.to_numpy(dtype=bool),
            "eligible": rows.eligible.to_numpy(dtype=bool),
        })
        cols = ", ".join(_RISK_FLOATS)
        self._insert_frame("vp.risk_60", df,
            f"INSERT INTO vp.risk_60 (run_id, model, split, origin, station_id, name, {cols}, went_empty_60, eligible) "
            f"SELECT run_id, model, split, toDateTime(intDiv(origin_ms, 1000), 'UTC'), station_id, name, {cols}, "
            "went_empty_60, eligible FROM Python(df)", dates=(("origin_ms", "origin", "ms"),))
        return len(df)

    def write_steps(self, run_id: str, steps: pd.DataFrame, model: str = C.MODEL_ID) -> int:
        """Append forecast steps (origin, station_id, step, target_ts, q10, q50, q90, actual)."""
        df = pd.DataFrame({
            "run_id": run_id, "model": model,
            "origin_ms": _epoch_ms(steps.origin).to_numpy(),
            "station_id": steps.station_id.to_numpy(dtype=np.int64),
            "step": steps.step.to_numpy(dtype=np.int64),
            "target_ms": _epoch_ms(steps.target_ts).to_numpy(),
            **{c: steps[c].to_numpy(dtype=float) for c in ("q10", "q50", "q90", "actual")},
        })
        self._insert_frame("vp.forecast_steps", df,
            "INSERT INTO vp.forecast_steps SELECT run_id, model, toDateTime(intDiv(origin_ms, 1000), 'UTC'), "
            "station_id, step, toDateTime(intDiv(target_ms, 1000), 'UTC'), q10, q50, q90, actual FROM Python(df)",
            dates=(("origin_ms", "origin", "ms"), ("target_ms", "target_ts", "ms")))
        return len(df)

    # --- dashboard readers ---------------------------------------------------

    def origins(self, split: str = "holdout", run_id: str | None = None) -> list[pd.Timestamp]:
        """Forecast origins with a stored risk table, oldest first, in Paris time. With
        `run_id`, only that run's origins (the dashboard pins the frozen backtest run)."""
        run = f" AND run_id = '{_q(run_id)}'" if run_id else ""
        d = self.df(f"SELECT DISTINCT origin FROM vp.risk_60 WHERE split = '{split}'{run} ORDER BY origin")
        return [pd.Timestamp(t) for t in _local(d.origin)] if len(d) else []

    def risk_at(self, origin: pd.Timestamp, run_id: str | None = None) -> pd.DataFrame:
        """The risk table at `origin` from `run_id`, or from the latest run that has it when
        `run_id` is None: the columns of results/replay.parquet, one row per station, ordered by station id."""
        d = self.df(risk_at_sql(origin, run_id))
        d["origin"] = _local(d.origin)
        for c in _RISK_FLOATS:
            d[c] = d[c].astype(float)
        return d[list(RISK_COLUMNS)].reset_index(drop=True)

    def scale(self) -> dict:
        """Row counts that show the size of what ClickHouse holds; one count() query."""
        d = self.df(SCALE_SQL)
        return {k: int(d[k][0]) for k in d.columns}

    def replay_sql(self, origin: pd.Timestamp, run_id: str | None, station_ids) -> list[dict]:
        """The SQL behind a replayed plan, as the code executes it: the `risk_at` read of the stored
        risk table, and the backtest's `history` read that fed Timestral at `origin`. The backtest
        called `history(origin, matrix().station_ids, matrix().index[0])`; the stations are the
        stored risk table's and the start is the first slot in vp.status_15m."""
        first = self.df("SELECT min(ts) AS a FROM vp.status_15m").a[0]
        out = [{"label": "Risk table read now (Store.risk_at)", "sql": risk_at_sql(origin, run_id)}]
        if not pd.isna(first) and len(np.atleast_1d(station_ids)):
            out.append({"label": "History the backtest forecast from (Store.history, ts < origin)",
                        "sql": history_sql(origin, np.atleast_1d(station_ids), _utc(first))})
        return out

    def band(self, origin: pd.Timestamp, station_ids, run_id: str | None = None) -> pd.DataFrame:
        """Forecast band at `origin` for the given stations, from `run_id` (latest run when None):
        station_id, target_ts (Paris time), q10, q50, q90 and actual (NaN where the station did not report)."""
        ids = list(np.atleast_1d(station_ids))
        if not ids:
            return pd.DataFrame(columns=list(BAND_COLUMNS))
        o = _sql_ts(origin)
        run = f"'{_q(run_id)}'" if run_id else f"(SELECT max(run_id) FROM vp.forecast_steps WHERE origin = {o})"
        d = self.df(
            f"""
            SELECT station_id, target_ts, q10, q50, q90, actual FROM vp.forecast_steps
            WHERE origin = {o} AND station_id IN ({_ids_sql(ids)})
              AND run_id = {run}
            ORDER BY station_id, step
            """
        )
        if d.empty:
            return pd.DataFrame(columns=list(BAND_COLUMNS))
        d["target_ts"] = _local(d.target_ts)
        for c in ("q10", "q50", "q90", "actual"):
            d[c] = d[c].astype(float)
        return d[list(BAND_COLUMNS)].reset_index(drop=True)

    def empty_by_hour(self, start: pd.Timestamp | None = None, end: pd.Timestamp | None = None) -> pd.DataFrame:
        """Hourly rollup (view vp.empty_by_hour): stations that hit 0 bikes (or 0 docks) at least
        once in the hour, stations reporting, and the mean number of empty stations per 15-minute
        slot. `hour` is in Paris time; `end` is exclusive. All stations, before the coverage filter."""
        where = [f"hour >= {_sql_ts(start)}" if start is not None else "1",
                 f"hour < {_sql_ts(end)}" if end is not None else "1"]
        d = self.df(f"SELECT * FROM vp.empty_by_hour WHERE {' AND '.join(where)} ORDER BY hour")
        d["hour"] = _local(d.hour)
        return d

    def empty_minutes_daily(self, station_ids=None) -> pd.DataFrame:
        """Per station and Paris calendar day (view vp.empty_minutes_daily): minutes at 0 bikes,
        minutes at 0 free docks, and slots with a reading."""
        where = f"WHERE station_id IN ({_ids_sql(np.atleast_1d(station_ids))})" if station_ids is not None else ""
        return self.df(f"SELECT * FROM vp.empty_minutes_daily {where} ORDER BY day, station_id")

    # --- action log (unchanged design from the upstream demo) ----------------

    def log_event(self, action_id: str, event: str, actor: str, payload: dict) -> None:
        if event not in EVENTS:
            raise ValueError(f"unknown event {event!r}")
        df = pd.DataFrame(  # noqa: F841 - read by chDB through the Python() table function
            [{"id": action_id, "event": event, "ts": datetime.now(timezone.utc), "actor": actor,
              "payload": json.dumps(payload, sort_keys=True, default=str)}]
        )
        self._insert_frame("vp.action_log", df, "INSERT INTO vp.action_log SELECT * FROM Python(df)")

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
