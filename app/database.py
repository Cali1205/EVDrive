# improved_code/database.py
import json
import sqlite3
import logging
from contextlib import contextmanager
from typing import List, Dict, Any, Optional

logger = logging.getLogger(__name__)

@contextmanager
def get_db_connection():
    """Provides a database connection using a context manager."""
    conn = None
    try:
        conn = sqlite3.connect('ev_drives.db')
        conn.row_factory = sqlite3.Row
        yield conn
    finally:
        if conn:
            conn.close()

def create_tables():
    """Creates all necessary tables in the database if they don't exist."""
    with get_db_connection() as conn:
        cursor = conn.cursor()

        # --- InfluxDB connection settings ---
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS influx_connections (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            url TEXT NOT NULL,
            token TEXT NOT NULL,
            org TEXT NOT NULL,
            bucket TEXT NOT NULL,
            is_default INTEGER DEFAULT 0,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )''')

        # --- Vehicle profiles ---
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS vehicles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            influx_connection_id INTEGER NOT NULL,
            battery_capacity_kwh REAL NOT NULL DEFAULT 82.0,
            series_mapping TEXT NOT NULL DEFAULT '{}',
            is_active INTEGER DEFAULT 1,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (influx_connection_id) REFERENCES influx_connections(id)
        )''')

        # --- Main data tables (now with vehicle_id) ---
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS drives (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            vehicle_id INTEGER,
            start_time TEXT,
            end_time TEXT,
            duration REAL,
            distance REAL,
            avg_speed REAL,
            start_soc REAL,
            end_soc REAL,
            soc_change REAL,
            energy_consumption REAL,
            start_odometer REAL,
            end_odometer REAL,
            start_latitude REAL,
            start_longitude REAL,
            end_latitude REAL,
            end_longitude REAL,
            start_address TEXT,
            end_address TEXT,
            start_temp_celsius REAL,
            end_temp_celsius REAL,
            UNIQUE(vehicle_id, start_time),
            FOREIGN KEY (vehicle_id) REFERENCES vehicles(id)
        )''')

        cursor.execute('''
        CREATE TABLE IF NOT EXISTS charging_processes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            vehicle_id INTEGER,
            start_time TEXT,
            end_time TEXT,
            duration REAL,
            start_soc REAL,
            end_soc REAL,
            soc_change REAL,
            energy_charged REAL,
            start_odometer REAL,
            latitude REAL,
            longitude REAL,
            location_name TEXT,
            charge_type TEXT,
            avg_charge_power REAL,
            max_charge_power REAL,
            avg_battery_temp REAL,
            max_battery_temp REAL,
            UNIQUE(vehicle_id, start_time),
            FOREIGN KEY (vehicle_id) REFERENCES vehicles(id)
        )''')

        # Create cache tables
        cursor.execute('''
        CREATE TABLE IF NOT EXISTS location_cache (
            latitude REAL,
            longitude REAL,
            address TEXT,
            PRIMARY KEY (latitude, longitude)
        )''')

        cursor.execute('''
        CREATE TABLE IF NOT EXISTS weather_cache (
            latitude REAL,
            longitude REAL,
            date TEXT,
            hourly_temps_json TEXT,
            PRIMARY KEY (latitude, longitude, date)
        )''')

        # --- Migration: add vehicle_id columns to existing tables ---
        for table in ("drives", "charging_processes"):
            try:
                cursor.execute(f"ALTER TABLE {table} ADD COLUMN vehicle_id INTEGER")
                logger.info("Added 'vehicle_id' column to '%s' table.", table)
            except sqlite3.OperationalError as e:
                if "duplicate column name" not in str(e):
                    raise

        # Safely add temperature columns to drives
        try:
            cursor.execute("ALTER TABLE drives ADD COLUMN start_temp_celsius REAL")
            cursor.execute("ALTER TABLE drives ADD COLUMN end_temp_celsius REAL")
            logger.info("Added temperature columns to 'drives' table.")
        except sqlite3.OperationalError as e:
            if "duplicate column name" in str(e):
                logger.debug("'drives' table already has temperature columns.")
            else:
                raise

        conn.commit()
        logger.info("Database tables created or verified successfully.")


# ---------------------------------------------------------------------------
# InfluxDB Connection CRUD
# ---------------------------------------------------------------------------

def get_influx_connections() -> List[Dict[str, Any]]:
    """Return all stored InfluxDB connections."""
    with get_db_connection() as conn:
        rows = conn.execute("SELECT * FROM influx_connections ORDER BY name").fetchall()
        return [dict(r) for r in rows]


def get_influx_connection(conn_id: int) -> Optional[Dict[str, Any]]:
    """Return a single InfluxDB connection by id."""
    with get_db_connection() as conn:
        row = conn.execute("SELECT * FROM influx_connections WHERE id = ?", (conn_id,)).fetchone()
        return dict(row) if row else None


def save_influx_connection(data: Dict[str, Any]) -> int:
    """Insert or update an InfluxDB connection. Returns the row id."""
    with get_db_connection() as conn:
        conn_id = data.get("id")
        if conn_id:
            conn.execute(
                "UPDATE influx_connections SET name=?, url=?, token=?, org=?, bucket=?, is_default=? WHERE id=?",
                (data["name"], data["url"], data["token"], data["org"], data["bucket"],
                 int(data.get("is_default", 0)), conn_id),
            )
            conn.commit()
            return conn_id
        else:
            cursor = conn.execute(
                "INSERT INTO influx_connections (name, url, token, org, bucket, is_default) VALUES (?,?,?,?,?,?)",
                (data["name"], data["url"], data["token"], data["org"], data["bucket"],
                 int(data.get("is_default", 0))),
            )
            conn.commit()
            return cursor.lastrowid


def delete_influx_connection(conn_id: int):
    """Delete an InfluxDB connection."""
    with get_db_connection() as conn:
        conn.execute("DELETE FROM influx_connections WHERE id = ?", (conn_id,))
        conn.commit()


# ---------------------------------------------------------------------------
# Vehicle CRUD
# ---------------------------------------------------------------------------

def get_vehicles() -> List[Dict[str, Any]]:
    """Return all vehicle profiles."""
    with get_db_connection() as conn:
        rows = conn.execute(
            "SELECT v.*, ic.name as connection_name FROM vehicles v "
            "LEFT JOIN influx_connections ic ON v.influx_connection_id = ic.id "
            "ORDER BY v.name"
        ).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d["series_mapping"] = json.loads(d.get("series_mapping") or "{}")
            result.append(d)
        return result


def get_vehicle(vehicle_id: int) -> Optional[Dict[str, Any]]:
    """Return a single vehicle profile by id."""
    with get_db_connection() as conn:
        row = conn.execute(
            "SELECT v.*, ic.name as connection_name FROM vehicles v "
            "LEFT JOIN influx_connections ic ON v.influx_connection_id = ic.id "
            "WHERE v.id = ?", (vehicle_id,)
        ).fetchone()
        if not row:
            return None
        d = dict(row)
        d["series_mapping"] = json.loads(d.get("series_mapping") or "{}")
        return d


def save_vehicle(data: Dict[str, Any]) -> int:
    """Insert or update a vehicle profile. Returns the row id."""
    mapping_json = json.dumps(data.get("series_mapping", {}))
    with get_db_connection() as conn:
        vehicle_id = data.get("id")
        if vehicle_id:
            conn.execute(
                "UPDATE vehicles SET name=?, influx_connection_id=?, battery_capacity_kwh=?, "
                "series_mapping=?, is_active=? WHERE id=?",
                (data["name"], data["influx_connection_id"],
                 data.get("battery_capacity_kwh", 82.0),
                 mapping_json, int(data.get("is_active", 1)), vehicle_id),
            )
            conn.commit()
            return vehicle_id
        else:
            cursor = conn.execute(
                "INSERT INTO vehicles (name, influx_connection_id, battery_capacity_kwh, series_mapping, is_active) "
                "VALUES (?,?,?,?,?)",
                (data["name"], data["influx_connection_id"],
                 data.get("battery_capacity_kwh", 82.0),
                 mapping_json, int(data.get("is_active", 1))),
            )
            conn.commit()
            return cursor.lastrowid


def delete_vehicle(vehicle_id: int):
    """Delete a vehicle and its associated drives/charging data."""
    with get_db_connection() as conn:
        conn.execute("DELETE FROM drives WHERE vehicle_id = ?", (vehicle_id,))
        conn.execute("DELETE FROM charging_processes WHERE vehicle_id = ?", (vehicle_id,))
        conn.execute("DELETE FROM vehicles WHERE id = ?", (vehicle_id,))
        conn.commit()


# ---------------------------------------------------------------------------
# Cache helpers
# ---------------------------------------------------------------------------

def get_cached_address(lat: float, lon: float) -> Optional[str]:
    """Retrieves a formatted address from the cache."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT address FROM location_cache WHERE latitude = ? AND longitude = ?", (lat, lon))
        result = cursor.fetchone()
        return result[0] if result else None

def add_to_location_cache(lat: float, lon: float, address: str):
    """Adds a new location and its formatted address to the cache."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("INSERT OR IGNORE INTO location_cache (latitude, longitude, address) VALUES (?, ?, ?)", (lat, lon, address))
        conn.commit()

def get_cached_weather(lat: float, lon: float, date: str) -> Optional[str]:
    """Retrieves cached weather data."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT hourly_temps_json FROM weather_cache WHERE latitude = ? AND longitude = ? AND date = ?", (lat, lon, date))
        result = cursor.fetchone()
        return result[0] if result else None

def add_to_weather_cache(lat: float, lon: float, date: str, hourly_temps_json: str):
    """Adds weather data to the cache."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("INSERT OR IGNORE INTO weather_cache (latitude, longitude, date, hourly_temps_json) VALUES (?, ?, ?, ?)", (lat, lon, date, hourly_temps_json))
        conn.commit()


# ---------------------------------------------------------------------------
# Drive / charging data helpers (now vehicle-aware)
# ---------------------------------------------------------------------------

def get_last_drive_timestamp(vehicle_id: Optional[int] = None) -> Optional[str]:
    """Fetches the end time of the most recent drive, optionally per vehicle."""
    with get_db_connection() as conn:
        cursor = conn.cursor()
        if vehicle_id is not None:
            cursor.execute("SELECT MAX(end_time) FROM drives WHERE vehicle_id = ?", (vehicle_id,))
        else:
            cursor.execute("SELECT MAX(end_time) FROM drives")
        result = cursor.fetchone()
        return result[0] if result and result[0] else None

def store_drives(drives: List[Dict[str, Any]], vehicle_id: Optional[int] = None):
    """Stores a list of drive dictionaries in the database."""
    if not drives:
        return
    for d in drives:
        if vehicle_id is not None:
            d["vehicle_id"] = vehicle_id
        elif "vehicle_id" not in d:
            d["vehicle_id"] = None
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.executemany('''
            INSERT OR IGNORE INTO drives (
                vehicle_id, start_time, end_time, duration, distance, avg_speed, start_soc, end_soc,
                soc_change, energy_consumption, start_odometer, end_odometer, start_latitude,
                start_longitude, end_latitude, end_longitude, start_address, end_address,
                start_temp_celsius, end_temp_celsius
            ) VALUES (
                :vehicle_id, :start_time, :end_time, :duration, :distance, :avg_speed, :start_soc, :end_soc,
                :soc_change, :energy_consumption, :start_odometer, :end_odometer, :start_latitude,
                :start_longitude, :end_latitude, :end_longitude, :start_address, :end_address,
                :start_temp_celsius, :end_temp_celsius
            )
        ''', drives)
        conn.commit()
        logger.info(f"Successfully stored {cursor.rowcount} of {len(drives)} new drives.")

def store_charging_processes(processes: List[Dict[str, Any]], vehicle_id: Optional[int] = None):
    """Stores a list of charging process dictionaries in the database."""
    if not processes:
        return
    for p in processes:
        if vehicle_id is not None:
            p["vehicle_id"] = vehicle_id
        elif "vehicle_id" not in p:
            p["vehicle_id"] = None
    with get_db_connection() as conn:
        cursor = conn.cursor()
        cursor.executemany('''
            INSERT OR IGNORE INTO charging_processes (
                vehicle_id, start_time, end_time, duration, start_soc, end_soc, soc_change,
                energy_charged, start_odometer, latitude, longitude, location_name,
                charge_type, avg_charge_power, max_charge_power,
                avg_battery_temp, max_battery_temp
            ) VALUES (
                :vehicle_id, :start_time, :end_time, :duration, :start_soc, :end_soc, :soc_change,
                :energy_charged, :start_odometer, :latitude, :longitude, :location_name,
                :charge_type, :avg_charge_power, :max_charge_power,
                :avg_battery_temp, :max_battery_temp
            )
        ''', processes)
        conn.commit()
        logger.info(f"Successfully stored {cursor.rowcount} of {len(processes)} new charging processes.")