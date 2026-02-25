"""Seed local sqlite with demo data for manual frontend testing."""

from __future__ import annotations

import sys
from pathlib import Path

# Ensure the project root is importable
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import sqlite3

from app import database


def main() -> None:
    database.create_tables()
    conn = sqlite3.connect("ev_drives.db")
    cur = conn.cursor()

    cur.execute(
        """
        INSERT OR IGNORE INTO drives (
            start_time, end_time, duration, distance, avg_speed, start_soc, end_soc,
            soc_change, energy_consumption, start_odometer, end_odometer,
            start_latitude, start_longitude, end_latitude, end_longitude,
            start_address, end_address, start_temp_celsius, end_temp_celsius
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "2026-02-10T08:00:00",
            "2026-02-10T08:45:00",
            45,
            42.5,
            56.6,
            78,
            66,
            12,
            19.7,
            12000,
            12042.5,
            52.5200,
            13.4050,
            52.4064,
            16.9252,
            "Berlin",
            "Poznań",
            6.0,
            8.0,
        ),
    )

    cur.execute(
        """
        INSERT OR IGNORE INTO charging_processes (
            start_time, end_time, duration, start_soc, end_soc, soc_change,
            energy_charged, start_odometer, latitude, longitude, location_name,
            charge_type, avg_charge_power, max_charge_power, avg_battery_temp, max_battery_temp
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "2026-02-10T09:00:00",
            "2026-02-10T09:25:00",
            0.42,
            66,
            85,
            19,
            14.8,
            12042.5,
            52.4100,
            16.9300,
            "Fast Charger A2",
            "DC",
            72.0,
            110.0,
            23.0,
            31.0,
        ),
    )

    conn.commit()
    conn.close()
    print("Demo data seeded into ev_drives.db")


if __name__ == "__main__":
    main()
