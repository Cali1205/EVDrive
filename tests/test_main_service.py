import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd

import main_service


def test_run_local_test_sync_processes_data(monkeypatch):
    calls = {"create_tables": 0, "fetch": 0, "process": 0}

    monkeypatch.setattr(main_service, "_validate_influx_configuration", lambda: True)
    monkeypatch.setattr(main_service.database, "create_tables", lambda: calls.__setitem__("create_tables", calls["create_tables"] + 1))
    monkeypatch.setattr(main_service.database, "get_vehicles", lambda: [])
    monkeypatch.setattr(
        main_service,
        "_determine_time_range",
        lambda vehicle_id=None: (pd.Timestamp("2024-01-01T00:00:00Z").to_pydatetime(), pd.Timestamp("2024-01-01T01:00:00Z").to_pydatetime()),
    )

    class DummyClient:
        def __enter__(self):
            return object()

        def __exit__(self, exc_type, exc, tb):
            return False

    monkeypatch.setattr(main_service, "influx_client", lambda url=None, token=None, org=None: DummyClient())

    def _fetch(_client, _start, _stop, gateway=None):
        calls["fetch"] += 1
        return pd.DataFrame({"time": ["2024-01-01T00:00:00Z"], "value_soc": [80]})

    monkeypatch.setattr(main_service.data_fetcher, "fetch_data_from_influx", _fetch)

    def _process(_frame, vehicle_id=None, battery_capacity_kwh=None):
        calls["process"] += 1

    monkeypatch.setattr(main_service, "_process_raw_data", _process)

    assert main_service.run_local_test_sync() is True
    assert calls == {"create_tables": 1, "fetch": 1, "process": 1}


def test_update_database_aborts_without_influx_configuration(monkeypatch):
    monkeypatch.setattr(main_service.database, "create_tables", lambda: None)
    monkeypatch.setattr(main_service.database, "get_vehicles", lambda: [])
    monkeypatch.setattr(main_service, "_validate_influx_configuration", lambda: False)
    assert main_service.update_database() is False
