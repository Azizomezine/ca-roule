"""Hourly GBFS history and the daily 24-hour Timestral forecast."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from . import config as C, live
from .store import Store, _sql_path, _sql_ts

MODEL = "mistralai/Timestral-28M"
CONTEXT = 336
HORIZON = 24
ALPHA = 0.2
LEVELS = np.arange(5, 100, 5)

FORECAST_DDL = f"""
CREATE TABLE IF NOT EXISTS vp.velib_forecasts (
    issued_at DateTime('UTC'), station_id UInt64, horizon UInt8,
    target_ts DateTime('UTC'), model LowCardinality(String), is_replay Bool,
    capacity Float32, {", ".join(f"bikes_q{level:02d} Float32" for level in LEVELS)},
    p_empty Float32, p_full Float32, empty_alert Bool, full_alert Bool,
    actual Nullable(Float32) DEFAULT NULL, stored_at DateTime64(6, 'UTC') DEFAULT now64(6)
) ENGINE = ReplacingMergeTree(stored_at)
ORDER BY (issued_at, station_id, horizon)
"""

BLOCKS_DDL = """
CREATE VIEW IF NOT EXISTS vp.velib_forecast_blocks AS
SELECT issued_at, station_id, model, is_replay,
       intDiv(horizon - 1, 3) + 1 AS block,
       min(target_ts) AS block_start, max(target_ts) + INTERVAL 1 HOUR AS block_end,
       max(empty_alert) AS empty_alert, max(full_alert) AS full_alert
FROM vp.velib_forecasts FINAL
GROUP BY issued_at, station_id, model, is_replay, block
"""


def init(store: Store) -> None:
    command = store.session.query if store.client is None else store.client.command
    command("CREATE DATABASE IF NOT EXISTS vp")
    command("""
        CREATE TABLE IF NOT EXISTS vp.velib_hourly (
            station_id UInt64, hour_ts DateTime('UTC'), observed_at DateTime('UTC'),
            bikes UInt16, docks UInt16
        ) ENGINE = ReplacingMergeTree(observed_at) ORDER BY (station_id, hour_ts)
    """)
    command("""
        CREATE TABLE IF NOT EXISTS vp.velib_stations (
            station_id UInt64, name String, lat Float64, lon Float64
        ) ENGINE = ReplacingMergeTree ORDER BY station_id
    """)
    command(FORECAST_DDL)
    command(BLOCKS_DDL)


def import_stations(store: Store, path: Path = C.STATIONS_CSV) -> int:
    columns = ["station_id", "name", "lat", "lon"]
    rows = pd.read_csv(path, usecols=columns)[columns].dropna().drop_duplicates("station_id")
    store._insert_frame("vp.velib_stations", rows,
                        "INSERT INTO vp.velib_stations SELECT station_id, name, lat, lon FROM Python(rows)")
    return len(rows)


def write_hours(store: Store, rows: pd.DataFrame) -> int:
    rows = rows.copy()
    for column in ("hour_ts", "observed_at"):
        rows[column] = pd.to_datetime(rows[column], utc=True).astype("datetime64[s, UTC]").astype("int64")
    store._insert_frame(
        "vp.velib_hourly", rows,
        "INSERT INTO vp.velib_hourly SELECT station_id, toDateTime(hour_ts, 'UTC'), "
        "toDateTime(observed_at, 'UTC'), bikes, docks FROM Python(rows)",
        dates=(("hour_ts", "hour_ts", "s"), ("observed_at", "observed_at", "s")),
    )
    return len(rows)


def import_archive(store: Store, snapshots: Path = C.SNAPSHOTS) -> int:
    """Bootstrap from raw observations, using their capture time and installed flag."""
    reader = Store(init_schema=False)
    try:
        rows = reader.df(f"""
            SELECT station_id, toStartOfHour(toDateTime(src_ts, 'UTC')) + INTERVAL 1 HOUR AS hour_ts,
                   toDateTime(max(src_ts), 'UTC') AS observed_at,
                   tupleElement(argMax(tuple(raw.bikes, raw.docks), src_ts), 1) AS bikes,
                   tupleElement(argMax(tuple(raw.bikes, raw.docks), src_ts), 2) AS docks
            FROM file('{_sql_path(snapshots)}/*.parquet', Parquet) AS raw
            WHERE raw.is_installed = 1 AND raw.bikes >= 0 AND raw.docks >= 0
            GROUP BY station_id, hour_ts
            ORDER BY hour_ts, station_id
        """)
    finally:
        reader.close()
    return sum(write_hours(store, batch) for _, batch in rows.groupby(pd.to_datetime(rows.hour_ts).dt.date))


def capture(store: Store) -> int:
    """Capture official GBFS, with the time this snapshot was received."""
    status, payload = live._get(live.GBFS_STATUS)
    if status != 200:
        raise live.FeedUnavailable([("velib_gbfs", f"HTTP {status}")])
    now = pd.Timestamp.now(tz="UTC").floor("s")
    raw = pd.DataFrame(payload["data"]["stations"])
    installed = raw.loc[raw.is_installed == 1, ["station_id", "num_bikes_available", "num_docks_available"]]
    rows = installed.rename(columns={"num_bikes_available": "bikes", "num_docks_available": "docks"})
    rows = rows.astype("int64").loc[lambda df: (df.bikes >= 0) & (df.docks >= 0)]
    return write_hours(store, rows.assign(hour_ts=now.floor("h") + pd.Timedelta(hours=1), observed_at=now))


def context_at(store: Store, issued_at: pd.Timestamp, *, require_current: bool = False
               ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    hours = pd.date_range(end=issued_at.tz_convert("UTC"), periods=CONTEXT, freq="h")
    rows = store.df(f"""
        SELECT station_id, hour_ts, bikes, docks
        FROM vp.velib_hourly FINAL
        WHERE hour_ts BETWEEN {_sql_ts(hours[0])} AND {_sql_ts(hours[-1])}
        ORDER BY station_id, hour_ts
    """)
    if rows.empty:
        raise ValueError(f"No hourly observations for the two weeks ending at {issued_at}")
    rows["hour_ts"] = pd.to_datetime(rows.hour_ts, utc=True)
    wide = rows.pivot(index="station_id", columns="hour_ts", values="bikes").reindex(columns=hours)
    wide = wide.loc[wide.notna().mean(axis=1) >= 0.9]
    if wide.empty:
        raise ValueError(f"No station has 90% hourly coverage at {issued_at}")
    if require_current and wide.iloc[:, -1].isna().all():
        raise ValueError("No current hourly context available. Check the official GBFS capture.")
    capacity = (rows.bikes + rows.docks).groupby(rows.station_id).median().reindex(wide.index)
    # Fill an entire short gap. All hours of longer gaps must stay missing.
    missing = wide.isna().to_numpy()
    short = missing.copy()
    for start in range(CONTEXT - 2):
        long_gap = missing[:, start:start + 3].all(axis=1)
        short[long_gap, start:start + 3] = False
    context = np.where(short, wide.ffill(axis=1), wide).astype(np.float32)
    return wide.index.to_numpy(), capacity.to_numpy(dtype=float), context


def _cdf(q: np.ndarray, levels: np.ndarray, threshold: np.ndarray, *, inclusive: bool) -> np.ndarray:
    """Invert the quantile curve with linear interpolation and preserve probability at ties."""
    size = q.shape[-1]
    cut = (q <= threshold).sum(axis=-1) if inclusive else (q < threshold).sum(axis=-1)
    lo, hi = np.maximum(cut - 1, 0), np.minimum(cut, size - 1)
    q_lo = np.take_along_axis(q, lo[..., None], axis=-1)[..., 0]
    q_hi = np.take_along_axis(q, hi[..., None], axis=-1)[..., 0]
    weight = np.divide(threshold[..., 0] - q_lo, q_hi - q_lo, out=np.zeros_like(q_lo), where=q_hi > q_lo)
    p = levels[lo] + weight * (levels[hi] - levels[lo])
    return np.where(cut == 0, 0.0, np.where(cut == size, 1.0, p))


def forecast(store: Store, at: str | None = None) -> dict:
    from timestral import TimestralForecaster

    now = pd.Timestamp.now(tz=C.TZ)
    issued = pd.Timestamp(at or f"{now.date()} 04:00", tz=C.TZ)
    if issued != pd.Timestamp(f"{issued.date()} 04:00", tz=C.TZ) or issued > now:
        raise ValueError("Choose a past or current 04:00 Europe/Paris forecast origin")
    is_replay = issued.date() < now.date()
    ids, capacity, context = context_at(store, issued, require_current=not is_replay)
    model = TimestralForecaster.from_pretrained(MODEL, device="cpu")
    predictions, levels = [], None
    for batch in np.array_split(context, (len(context) + 255) // 256):
        prediction = model.forecast(batch, HORIZON)
        predictions.append(prediction.quantiles[:, 0].detach().cpu().numpy())
        levels = np.round(np.asarray(prediction.quantile_levels, dtype=float), 2)
    q = np.clip(np.sort(np.concatenate(predictions), axis=-1), 0, capacity[:, None, None])
    if not np.isfinite(q).all():
        raise ValueError("Timestral returned non-finite quantiles")
    empty = np.maximum(2, 0.1 * capacity)[:, None, None]
    full = np.minimum(capacity - 2, 0.9 * capacity)[:, None, None]
    cols = {int(round(level * 100)): q[:, :, i] for i, level in enumerate(levels)}
    horizons = np.arange(1, HORIZON + 1)
    target = pd.date_range(start=issued.tz_convert("UTC") + pd.Timedelta(hours=1), periods=HORIZON, freq="h")
    rows = pd.DataFrame({
        "issued_at": issued.as_unit("s").asm8.astype("int64"),
        "station_id": np.repeat(ids, HORIZON),
        "horizon": np.tile(horizons, len(ids)),
        "target_ts": np.tile(target.as_unit("s").asi8, len(ids)),
        "model": MODEL, "is_replay": is_replay, "capacity": np.repeat(capacity, HORIZON),
        **{f"bikes_q{level:02d}": cols[level].ravel() for level in LEVELS},
        "p_empty": _cdf(q, levels, empty, inclusive=True).ravel(),
        "p_full": (1 - _cdf(q, levels, full, inclusive=False)).ravel(),
        "empty_alert": (cols[round(ALPHA * 100)] <= empty[..., 0]).ravel(),
        "full_alert": (cols[round((1 - ALPHA) * 100)] >= full[..., 0]).ravel(),
    })
    fields = ", ".join(f"toDateTime({c}, 'UTC')" if c in ("issued_at", "target_ts") else c for c in rows)
    store._insert_frame(
        "vp.velib_forecasts", rows,
        f"INSERT INTO vp.velib_forecasts ({', '.join(rows)}) SELECT {fields} FROM Python(rows)",
        dates=(("issued_at", "issued_at", "s"), ("target_ts", "target_ts", "s")),
    )
    return {"issued_at": str(issued), "stations": len(ids), "rows": len(rows), "is_replay": is_replay}
