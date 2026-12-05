"""Data and evaluation layer: SQL cutoff, ClickHouse round trips, rollups, statistics, calibration.

Offline: a small synthetic store, no model, no data files.
"""

from __future__ import annotations

import hashlib

import numpy as np
import pandas as pd
import pytest

from videplein import backtest, calibrate
from videplein import metrics as M
from videplein.store import BAND_COLUMNS, RISK_COLUMNS, Store

START = pd.Timestamp("2026-11-20 00:00", tz="UTC")
SLOTS = 40
SENTINEL = 999  # bikes value planted at and after the origin; must never reach the history


def status_rows(origin_slot: int) -> pd.DataFrame:
    """Four stations over 40 slots. Station 3 reports in a third of the slots (dropped by the
    coverage filter); stations 1 and 2 have gaps; from `origin_slot` on, bikes are SENTINEL."""
    rng = np.random.default_rng(0)
    rows = []
    for sid in (1, 2, 3, 4):
        for k in range(SLOTS):
            if (sid == 1 and k in (5, 6, 17)) or (sid == 2 and k % 9 == 4) or (sid == 3 and k % 3):
                continue
            bikes = SENTINEL if k >= origin_slot else int(rng.integers(0, 20))
            rows.append((sid, START + k * pd.Timedelta(minutes=15), bikes, 25 - min(bikes, 25)))
    return pd.DataFrame(rows, columns=["station_id", "ts", "bikes", "docks"])


def load_status(store: Store, rows: pd.DataFrame) -> None:
    df = rows.assign(ts=rows.ts.astype("datetime64[s, UTC]").astype("int64"))  # noqa: F841 - read by chDB
    store.session.query("TRUNCATE TABLE vp.status_15m")
    store.session.query("INSERT INTO vp.status_15m SELECT station_id, toDateTime(ts, 'UTC'), bikes, docks "
                        "FROM Python(df)")


@pytest.fixture(scope="module")
def store():
    s = Store(None)
    yield s
    s.close()


# --- G6: cutoff in SQL ------------------------------------------------------------------


@pytest.mark.parametrize("minutes_after_start", [0, 15, 7 * 15 + 7, 25 * 15, 39 * 15, 39 * 15 + 14])
def test_sql_history_equals_grid_until(store, minutes_after_start):
    origin = START + pd.Timedelta(minutes=minutes_after_start)
    origin_slot = -(-minutes_after_start // 15)  # first slot at or after the origin
    load_status(store, status_rows(origin_slot))
    grid = store.matrix()
    assert 3 not in grid.station_ids and len(grid.station_ids) == 3
    expect = grid.until(origin)
    got = store.history(origin, grid.station_ids, grid.index[0])
    assert backtest.same_grid(got, expect)
    assert got.bikes.dtype == expect.bikes.dtype == np.float64
    assert not (got.bikes == SENTINEL).any()
    assert len(got.index) == min(origin_slot, SLOTS) and (got.index < origin).all()
    assert backtest.checked_history(store, grid, origin.tz_convert("Europe/Paris")).bikes.shape == expect.bikes.shape


def test_checked_history_refuses_a_leak(store):
    load_status(store, status_rows(20))
    grid = store.matrix()
    origin = START + 20 * pd.Timedelta(minutes=15)
    leaky = backtest.Grid(grid.station_ids, grid.index, grid.bikes, grid.docks)
    leaky.until = lambda o: grid.until(o + pd.Timedelta(minutes=15))  # one slot too many
    with pytest.raises(RuntimeError, match="differs"):
        backtest.checked_history(store, leaky, origin)


# --- G5: ClickHouse as system of record -------------------------------------------------


def replay_frame(origin: pd.Timestamp, ids=(7, 3, 5)) -> pd.DataFrame:
    n = len(ids)
    rows = pd.DataFrame({
        "station_id": np.array(ids, dtype=np.uint32), "name": [f"Station {i} - é" for i in ids],
        "lat": np.linspace(48.85, 48.86, n), "lon": np.linspace(2.33, 2.34, n), "capacity": [20.0, 30.0, 25.0][:n],
        "bikes_now": [3.0, 0.0, 12.0][:n], "docks_now": [17.0, 30.0, 13.0][:n],
        "q10_60": [0.1, 0.0, 9.5][:n], "q50_60": [1.25, 0.0, 11.0][:n], "q90_60": [3.0, 1.0, 13.0][:n],
        "min_q10_2h": [0.0, 0.0, 8.0][:n], "p_empty_60": [0.7, 0.95, 0.0][:n], "p_full_60": [0.0, 0.0, 0.01][:n],
        "minutes_to_empty": [45.0, 15.0, np.nan][:n], "origin": origin,
        "went_empty_60": [True, False, False][:n], "eligible": [True, False, True][:n],
        "actual_min_60": [0.0, np.nan, 11.0][:n],
    })
    rows["origin"] = rows.origin.astype("datetime64[us, Europe/Paris]")
    return rows[list(RISK_COLUMNS)]


def test_risk_round_trip_matches_replay_columns(store):
    o1 = pd.Timestamp("2026-11-28 07:00", tz="Europe/Paris")
    o2 = pd.Timestamp("2026-11-28 09:00", tz="Europe/Paris")
    old = replay_frame(o1).assign(p_empty_60=0.5)
    store.write_risk("20261205T000000Z-aaaaaa", "holdout", old)
    new = replay_frame(o1)
    store.write_risk("20261205T010000Z-bbbbbb", "holdout", pd.concat([new, replay_frame(o2)]))
    store.write_risk("20261205T020000Z-cal-cc", "calibration",
                     replay_frame(pd.Timestamp("2026-11-21 07:00", tz="Europe/Paris")))
    assert store.origins() == [o1, o2]
    assert store.origins("calibration") == [pd.Timestamp("2026-11-21 07:00", tz="Europe/Paris")]
    got = store.risk_at(o1)
    want = new.sort_values("station_id").reset_index(drop=True)
    assert list(got.columns) == list(RISK_COLUMNS)
    assert dict(got.dtypes) == dict(want.dtypes)
    pd.testing.assert_frame_equal(got, want)  # latest run wins, NaN survives, floats exact
    assert store.risk_at(pd.Timestamp("2026-11-29 07:00", tz="Europe/Paris")).empty


def test_band_round_trip_keeps_missing_actuals(store):
    origin = pd.Timestamp("2026-11-28 17:00", tz="Europe/Paris")
    target = pd.date_range(origin.tz_convert("UTC"), periods=8, freq="15min")
    steps = pd.DataFrame({"origin": origin, "station_id": np.repeat([5, 9], 8), "step": np.tile(np.arange(1, 9), 2),
                          "target_ts": target[np.tile(np.arange(8), 2)], "q10": np.arange(16) * 0.1,
                          "q50": np.arange(16) * 0.2, "q90": np.arange(16) * 0.3 + 1 / 3,
                          "actual": [np.nan if k % 5 == 0 else float(k) for k in range(16)]})
    assert store.write_steps("20261205T010000Z-bbbbbb", steps) == 16
    b = store.band(origin, [9])
    assert list(b.columns) == list(BAND_COLUMNS) and len(b) == 8
    assert (b.target_ts.dt.tz_convert("UTC") == target).all()
    np.testing.assert_array_equal(b.q90.to_numpy(), steps.q90.to_numpy()[8:])
    np.testing.assert_array_equal(b.actual.to_numpy(), steps.actual.to_numpy()[8:])
    assert np.isnan(b.actual.to_numpy()[2]) and len(store.band(origin, [5, 9])) == 16
    assert store.band(origin, []).empty


def test_rollup_views(store):
    t = [START + k * pd.Timedelta(minutes=15) for k in range(8)]  # two hours
    rows = pd.DataFrame([
        (1, t[0], 0, 20), (1, t[1], 3, 17), (1, t[4], 0, 20), (1, t[5], 0, 20),
        (2, t[0], 5, 0), (2, t[2], 0, 25), (2, t[6], 4, 21),
        (3, t[3], 2, 18),
    ], columns=["station_id", "ts", "bikes", "docks"])
    load_status(store, rows)
    h = store.empty_by_hour()
    assert h.stations_empty.tolist() == [2, 1] and h.stations_full.tolist() == [1, 0]
    assert h.stations_reporting.tolist() == [3, 2]
    assert h.mean_empty_per_slot.tolist() == [2 / 4, 2 / 3]
    assert str(h.hour.dt.tz) == "Europe/Paris" and h.hour.iloc[0] == START
    assert len(store.empty_by_hour(start=START + pd.Timedelta(hours=1))) == 1
    d = store.empty_minutes_daily([1, 2])
    assert d.set_index("station_id").empty_min.to_dict() == {1: 45, 2: 15}
    assert d.set_index("station_id").full_min.to_dict() == {1: 0, 2: 15}


# --- G7: statistics -----------------------------------------------------------------------


def test_pinball_and_wql_known_values():
    y = np.array([10.0, 0.0, 4.0, np.nan])
    assert M.pinball(np.array([3.0]), np.array([1.0]), 0.9)[0] == pytest.approx(1.8)
    assert M.pinball(np.array([1.0]), np.array([3.0]), 0.9)[0] == pytest.approx(0.2)
    point = np.array([8.0, 1.0, 4.0, 2.0])
    levels = np.array([0.1, 0.5, 0.9])
    # point forecast at every level: WQL = sum|e| / sum|y|
    assert M.wql(y, np.repeat(point[:, None], 3, axis=1), levels) == pytest.approx(3 / 14)
    q = np.column_stack([y - 1, y, y + 2])
    parts = [M.pinball_sums(y[:2], q[:2], levels), M.pinball_sums(y[2:], q[2:], levels)]
    assert M.wql_from_sums(parts) == pytest.approx(M.wql(y, q, levels))
    assert parts[1]["cells"] == 1
    assert M.coverage(y, y - 1, y + 1) == 1.0 and M.coverage(y, y + 1, y + 2) == 0.0


def test_bootstrap_intervals_are_paired_and_deterministic():
    a = np.array([20, 15, 18, 12, 16, 19, 14, 17])
    b = a - np.array([3, 4, 2, 5, 3, 4, 3, 4])
    ci = M.precision_diff_ci(a, b, 30)
    assert ci["point"] == pytest.approx(28 / 240)
    assert ci["ci95"][0] > 0 and ci["ci95"][0] <= ci["point"] <= ci["ci95"][1]
    assert ci == M.precision_diff_ci(a, b, 30)
    same = M.precision_diff_ci(a, a, 30)
    assert same["ci95"] == [0.0, 0.0]  # paired: identical methods never differ
    r = M.ratio_ci(np.array([1.0, 2.0, 3.0]), np.array([2.0, 4.0, 6.0]))
    assert r["point"] == 0.5 and r["ci95"] == [0.5, 0.5]


def test_input_hashes(tmp_path):
    (tmp_path / "snapshots").mkdir()
    (tmp_path / "stations.csv").write_bytes(b"a,b\n")
    (tmp_path / "snapshots" / "x.parquet").write_bytes(b"123")
    h = M.input_hashes(tmp_path)
    assert h["count"] == 2
    assert h["files"]["snapshots/x.parquet"] == hashlib.sha256(b"123").hexdigest()


def test_protocol_hash_ignores_only_the_appendix():
    frozen = "# Protocol\n\nPass line.\n"
    assert backtest.protocol_sha256(frozen) == hashlib.sha256(frozen.encode()).hexdigest()
    appended = frozen + "\n## Added after the run (2026-12-05)\n- WQL\n"
    assert backtest.protocol_sha256(appended) == backtest.protocol_sha256(frozen)
    assert backtest.protocol_sha256(frozen.replace("Pass", "Fail") + appended[len(frozen):]) != \
        backtest.protocol_sha256(frozen)


# --- G8: calibration ------------------------------------------------------------------------


def test_isotonic_is_monotone_and_matches_pav_by_hand():
    iso = calibrate.Isotonic().fit(np.array([0.1, 0.2, 0.3, 0.4]), np.array([0.0, 1.0, 0.0, 1.0]))
    np.testing.assert_allclose(iso.predict(np.array([0.1, 0.2, 0.3, 0.4])), [0.0, 0.5, 0.5, 1.0])
    assert iso.predict(np.array([-1.0, 2.0])).tolist() == [0.0, 1.0]  # clipped at the ends
    rng = np.random.default_rng(1)
    x = rng.random(2000)
    y = (rng.random(2000) < x**2).astype(float)
    fit = calibrate.Isotonic().fit(x, y).predict(np.sort(x))
    assert (np.diff(fit) >= -1e-12).all()


def test_calibration_repairs_overconfident_probabilities():
    rng = np.random.default_rng(2)

    def frame(n, origin):
        true_p = rng.random(n) * 0.5
        y = rng.random(n) < true_p
        raw = np.clip(true_p * 1.8, 0, 1)  # overconfident model
        return pd.DataFrame({"origin": origin, "p_empty_60": raw, "went_empty_60": y,
                             "eligible": rng.random(n) < 0.9})

    out = calibrate.evaluate(frame(20000, "a"), frame(20000, "b"))
    t = out["test"]
    assert t["isotonic"]["brier"] < t["raw"]["brier"] and t["platt"]["brier"] < t["raw"]["brier"]
    assert abs(t["platt"]["mean_pred"] - t["positive_rate"]) < 0.01
    assert sum(b["n"] for b in t["raw"]["bins"]) == t["rows"]
    assert 0 < out["platt_params"]["a"] < 1  # shrinks the overconfident logits


def test_calibration_origins_are_the_week_before_holdout():
    o = calibrate.origins()
    assert len(o) == 28 and o[0] == pd.Timestamp("2026-11-21 07:00", tz="Europe/Paris")
    assert max(o) < backtest.origins()[0] and calibrate.FIT_END == backtest.C.HOLDOUT_START


def test_import_results_fills_tables_once(store, tmp_path):
    origin = pd.Timestamp("2026-12-02 12:00", tz="Europe/Paris")
    (tmp_path / "backtest.json").write_text('{"model": "m"}')  # an old summary without run_id
    replay_frame(origin).to_parquet(tmp_path / "replay.parquet", index=False)
    assert store.import_results(tmp_path) == {"risk_rows": 3}
    assert store.import_results(tmp_path) == {}
    pd.testing.assert_frame_equal(store.risk_at(origin), replay_frame(origin).sort_values("station_id")
                                  .reset_index(drop=True))
    store.write_risk("20261205T030000Z-dddddd", "holdout", replay_frame(origin).assign(p_empty_60=0.25))
    assert (store.risk_at(origin).p_empty_60 == 0.25).all()  # a real run outranks the import


# --- SQL shown to the judges is the SQL that ran ------------------------------------------


def test_replay_sql_is_the_executed_sql_and_scale_counts_rows():
    s = Store(None)
    try:
        load_status(s, status_rows(20))
        o = pd.Timestamp("2026-11-20 05:00", tz="Europe/Paris")  # 04:00 UTC, slot 16
        s.write_risk("20261205T000000Z-aaaaaa", "holdout", replay_frame(o))
        shown = s.replay_sql(o, "20261205T000000Z-aaaaaa", [1, 2, 4])
        assert [q["label"].split(" (")[0] for q in shown] == ["Risk table read now",
                                                               "History the backtest forecast from"]
        risk_sql, hist_sql = shown[0]["sql"], shown[1]["sql"]
        assert "FROM vp.risk_60" in risk_sql and "20261205T000000Z-aaaaaa" in risk_sql
        assert len(s.df(risk_sql)) == len(s.risk_at(o, run_id="20261205T000000Z-aaaaaa")) == 3
        assert "ts < toDateTime(" in hist_sql and "station_id IN (1, 2, 4)" in hist_sql
        rows = s.df(hist_sql)
        assert len(rows) and (pd.to_datetime(rows.ts, utc=True) < o.tz_convert("UTC")).all()
        assert not (rows.bikes == SENTINEL).any()
        grid = s.matrix()
        assert "FROM vp.status_15m" in s.last_matrix_sql
        assert len(s.df(s.last_matrix_sql)) == int((~np.isnan(grid.bikes)).sum())
        sc = s.scale()  # in-memory chDB sessions share tables across tests: compare with direct counts
        assert sc["status_15m_rows"] == len(status_rows(20)) and sc["stations_reporting"] == 4
        assert sc["risk_rows"] == int(s.df("SELECT count() AS n FROM vp.risk_60").n[0]) >= 3
        assert sc["forecast_step_rows"] == int(s.df("SELECT count() AS n FROM vp.forecast_steps").n[0])
        assert sc["stored_forecast_origins"] >= 1
    finally:
        s.close()
