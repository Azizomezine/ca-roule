"""Inputs and held-out outcomes for the 28M historical block replay."""

import numpy as np
import pandas as pd

from . import agent, config as C, daily, planner
from .store import Store, _sql_ts


def origins(store: Store) -> list[pd.Timestamp]:
    tables = store.df("SELECT count() AS n FROM system.tables WHERE database = 'vp' AND name IN "
                      "('velib_forecasts', 'velib_stations')")
    if tables.n.iloc[0] != 2:
        return []
    rows = store.df(f"SELECT DISTINCT issued_at FROM vp.velib_forecasts FINAL "
                    f"WHERE is_replay AND model = '{daily.MODEL}' ORDER BY issued_at DESC")
    return list(pd.to_datetime(rows.issued_at, utc=True).dt.tz_convert(C.TZ)) if not rows.empty else []


def replay(store: Store, issued: pd.Timestamp, number: int) -> tuple[agent.Snapshot, pd.DataFrame]:
    start = issued + pd.Timedelta(hours=3 * (number - 1) + 1)
    forecast_sql = f"""
        SELECT station_id, horizon, target_ts, capacity, bikes_q10, bikes_q50,
               bikes_q90, p_empty, p_full, empty_alert, full_alert
        FROM vp.velib_forecasts FINAL
        WHERE issued_at = {_sql_ts(issued)} AND model = '{daily.MODEL}' AND is_replay
          AND intDiv(horizon - 1, 3) + 1 = {int(number)}
        ORDER BY station_id, horizon
    """
    stock_sql = f"""
        SELECT h.station_id, h.bikes AS bikes_now, h.docks AS docks_now, s.name, s.lat, s.lon
        FROM (SELECT * FROM vp.velib_hourly FINAL) AS h
        INNER JOIN (SELECT * FROM vp.velib_stations FINAL) AS s ON h.station_id = s.station_id
        WHERE h.hour_ts = {_sql_ts(start)}
    """
    hourly = store.df(forecast_sql)
    if hourly.empty:
        raise ValueError("This block has no stored forecast")
    hourly.target_ts = pd.to_datetime(hourly.target_ts, utc=True)
    by_station = hourly.groupby("station_id").agg(
        p_empty_60=("p_empty", "max"), p_full_60=("p_full", "max"),
        min_q10_2h=("bikes_q10", "min"), capacity=("capacity", "first"),
        empty_alert=("empty_alert", "max"), full_alert=("full_alert", "max"),
    )
    targets = hourly.loc[hourly.empty_alert.astype(bool)].drop_duplicates("station_id").set_index("station_id")
    by_station = by_station.join(targets[["bikes_q10", "bikes_q50", "bikes_q90", "target_ts"]])
    by_station = by_station.rename(columns={"bikes_q10": "q10_60", "bikes_q50": "q50_60", "bikes_q90": "q90_60"})
    by_station["minutes_to_empty"] = (by_station.target_ts - start).dt.total_seconds() / 60
    stock = store.df(stock_sql)
    risk = by_station.iloc[:0].reset_index() if stock.empty else by_station.reset_index().merge(stock, on="station_id")
    risk["empty_alert"] = risk.empty_alert.astype(bool)
    risk["full_alert"] = risk.full_alert.astype(bool)
    params = {
        "model": daily.MODEL, "issued_at": str(issued), "horizon_min": 1440, "decision_horizon_min": 180,
        "context_steps": daily.CONTEXT, "context_days": 14, "covariates": False, "alpha": daily.ALPHA,
        "aggregation": "any of three hours", "empty_rule": "q20 <= max(2, 0.1 * capacity)",
        "full_rule": "q80 >= min(capacity - 2, 0.9 * capacity)", "quantiles_source": "stored in vp.velib_forecasts",
    }
    queries = [{"label": "28M hourly quantiles and alert flags", "sql": forecast_sql},
               {"label": "Stocks observed at the block start", "sql": stock_sql}]
    snap = agent.Snapshot(start, None, None, risk, planner.candidates(risk) if not risk.empty else [], queries, params)
    return snap, hourly


def scores(store: Store, hourly: pd.DataFrame) -> pd.DataFrame:
    start, end = hourly.target_ts.min(), hourly.target_ts.max()
    actual = store.df(f"""
        SELECT station_id, hour_ts, bikes FROM vp.velib_hourly FINAL
        WHERE hour_ts BETWEEN {_sql_ts(start)} AND {_sql_ts(end)}
    """)
    if actual.empty:
        return pd.DataFrame()
    actual.hour_ts = pd.to_datetime(actual.hour_ts, utc=True)
    joined = hourly.merge(actual, left_on=["station_id", "target_ts"], right_on=["station_id", "hour_ts"])
    joined["observed_empty"] = joined.bikes <= np.maximum(2, joined.capacity * 0.1)
    joined["observed_full"] = joined.bikes >= np.minimum(joined.capacity - 2, joined.capacity * 0.9)
    fields = ["empty_alert", "full_alert", "observed_empty", "observed_full"]
    group = joined.groupby("station_id")
    compared = group[fields].any().loc[group.size() == 3]
    if compared.empty:
        return pd.DataFrame()
    rows = []
    for kind, label in (("empty", "Low bike stock"), ("full", "Low free docks")):
        predicted, observed = compared[f"{kind}_alert"], compared[f"observed_{kind}"]
        overlap = int((predicted & observed).sum())
        denominator = int(predicted.sum() + observed.sum())
        rows.append({"Alert": label, "Predicted": int(predicted.sum()), "Observed": int(observed.sum()),
                     "Correct alerts": overlap, "F1": round(2 * overlap / denominator, 3) if denominator else None})
    return pd.DataFrame(rows).assign(Stations=len(compared))
