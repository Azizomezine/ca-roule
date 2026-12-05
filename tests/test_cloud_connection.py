from unittest.mock import Mock, patch

import pandas as pd
import pytest

from videplein.store import Store


def test_cloud_connection_check_is_read_only(monkeypatch):
    monkeypatch.setenv("CLICKHOUSE_HOST", "test.clickhouse.cloud")
    monkeypatch.setenv("CLICKHOUSE_USER", "demo")
    monkeypatch.setenv("CLICKHOUSE_PASSWORD", "test-only")
    monkeypatch.delenv("CLICKHOUSE_PORT", raising=False)
    client = Mock()
    client.query_df.return_value = pd.DataFrame({"version": ["test"]})

    with patch("clickhouse_connect.get_client", return_value=client) as connect:
        store = Store.configured(init_schema=False)
        try:
            assert store.df("SELECT version() AS version").version.tolist() == ["test"]
        finally:
            store.close()

    connect.assert_called_once_with(host="test.clickhouse.cloud", port=8443, secure=True,
                                   username="demo", password="test-only", autogenerate_session_id=False)
    client.command.assert_not_called()
    client.close.assert_called_once()


def test_cloud_credentials_missing_fail_before_connect(monkeypatch):
    monkeypatch.setenv("CLICKHOUSE_HOST", "test.clickhouse.cloud")
    monkeypatch.delenv("CLICKHOUSE_USER", raising=False)
    monkeypatch.delenv("CLICKHOUSE_PASSWORD", raising=False)
    with pytest.raises(ValueError, match="CLICKHOUSE_USER and CLICKHOUSE_PASSWORD"):
        Store.configured()


def test_cloud_writes_forecasts_and_action_log_via_driver():
    client = Mock()
    store = Store(client=client)
    origin = pd.Timestamp("2026-11-30 07:00", tz="Europe/Paris")
    steps = pd.DataFrame({
        "origin": [origin], "station_id": [1], "step": [1],
        "target_ts": [origin + pd.Timedelta(minutes=15)], "q10": [0.0], "q50": [1.0],
        "q90": [2.0], "actual": [float("nan")],
    })
    assert store.write_steps("forecast-demo", steps) == 1
    args, kwargs = client.insert_df.call_args
    table, frame = args
    assert table == "vp.forecast_steps"
    assert kwargs["column_names"] == list(frame.columns)
    assert frame.origin.iloc[0] == origin.tz_convert("UTC")
    assert frame.target_ts.iloc[0] == steps.target_ts.iloc[0].tz_convert("UTC")
    assert pd.isna(frame.actual.iloc[0])
    store.log_event("action-demo", "proposed", "agent", {"moves": []})
    assert client.insert_df.call_args.args[0] == "vp.action_log"
    assert all("Python(" not in str(call) for call in client.command.call_args_list)
