import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import sqlite3
import pytest

from app import database
import frontend_app


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_path = tmp_path / "ev_drives.db"

    monkeypatch.chdir(tmp_path)

    database.create_tables()

    def _conn():
        conn = sqlite3.connect(db_path)
        conn.row_factory = sqlite3.Row
        return conn

    monkeypatch.setattr(frontend_app, "get_db_connection", _conn)
    frontend_app.app.config.update(TESTING=True)

    with frontend_app.app.test_client() as test_client:
        yield test_client


def test_stats_endpoint_without_data(client):
    response = client.get("/api/stats")
    assert response.status_code == 200
    payload = response.get_json()
    assert payload["total_drives"] == 0


def test_drives_endpoint_with_date_filter(client):
    conn = frontend_app.get_db_connection()
    conn.execute(
        """
        INSERT INTO drives (
            start_time, end_time, duration, distance, avg_speed, start_soc, end_soc,
            soc_change, energy_consumption, start_odometer, end_odometer,
            start_latitude, start_longitude, end_latitude, end_longitude,
            start_address, end_address
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "2026-01-05T10:00:00",
            "2026-01-05T10:30:00",
            30,
            20,
            40,
            80,
            70,
            10,
            18,
            1000,
            1020,
            52.5,
            13.4,
            52.6,
            13.5,
            "A",
            "B",
        ),
    )
    conn.commit()
    conn.close()

    response = client.get("/api/drives?start_date=2026-01-01&end_date=2026-01-31")
    assert response.status_code == 200
    data = response.get_json()
    assert len(data) == 1


def test_trip_planner_requires_required_fields(client):
    response = client.post("/api/trip_planner", json={})
    assert response.status_code == 400
    assert "required" in response.get_json()["error"]


def test_trip_planner_with_fallback_coordinates(client):
    payload = {
        "trip_date": "2026-03-20",
        "destination": "Testziel",
        "destination_lat": 48.137154,
        "destination_lon": 11.576124,
        "start_soc": 85,
        "reserve_soc": 12,
    }
    response = client.post("/api/trip_planner", json=payload)
    assert response.status_code == 200
    result = response.get_json()
    assert "predicted_consumption_kwh_100km" in result
    assert "recommended_stops" in result
