import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from datetime import datetime, timezone

import pandas as pd
import pytest

import frontend_app
from app.influx_gateway import InfluxGateway


@pytest.fixture()
def client():
    frontend_app.app.config.update(TESTING=True)
    with frontend_app.app.test_client() as test_client:
        yield test_client


def test_build_query_supports_multiple_measurements():
    gateway = InfluxGateway(url="http://localhost", token="x", org="o", bucket="b")
    query = gateway.build_query(
        start=datetime(2026, 1, 1, tzinfo=timezone.utc),
        stop=datetime(2026, 1, 2, tzinfo=timezone.utc),
        entity_id="sensor_1",
        field="value",
        measurement=["W", "kW"],
        domain="sensor",
    )

    assert 'from(bucket: "b")' in query
    assert 'r.entity_id == "sensor_1"' in query
    assert '(r._measurement == "W" or r._measurement == "kW")' in query


def test_influx_series_catalog_endpoint(client):
    response = client.get('/api/influx/series')
    assert response.status_code == 200
    payload = response.get_json()
    assert 'series' in payload
    assert 'soc' in payload['series']


def test_influx_query_endpoint_uses_gateway(monkeypatch: pytest.MonkeyPatch, client):
    expected = [{"time": "2026-01-01T00:00:00.000000Z", "value": 80}]

    def fake_query(self, name, *, start, stop, window="1m"):
        assert name == "soc"
        return expected

    monkeypatch.setattr(InfluxGateway, "query_series_as_records", fake_query)
    response = client.get('/api/influx/query?series=soc&start=2026-01-01T00:00:00Z&stop=2026-01-01T01:00:00Z')

    assert response.status_code == 200
    payload = response.get_json()
    assert payload['count'] == 1
    assert payload['data'] == expected


def test_charging_session_details_uses_gateway(monkeypatch: pytest.MonkeyPatch, client):
    def fake_named(self, name, *, start, stop, window="1m"):
        if name == "soc":
            return pd.DataFrame(
                {
                    "time": pd.to_datetime([
                        "2026-01-01T10:00:00Z",
                        "2026-01-01T10:01:00Z",
                    ], utc=True),
                    "value": [50, 52],
                }
            )
        return pd.DataFrame(
            {
                "time": pd.to_datetime([
                    "2026-01-01T10:00:00Z",
                    "2026-01-01T10:01:00Z",
                ], utc=True),
                "value": [7.2, 7.5],
            }
        )

    monkeypatch.setattr(InfluxGateway, "query_named_series", fake_named)

    response = client.get(
        '/api/charging_session_details?start=2026-01-01T10:00:00&end=2026-01-01T10:01:00'
    )
    assert response.status_code == 200
    payload = response.get_json()
    assert len(payload) >= 2
    assert payload[0]['soc'] == 50
