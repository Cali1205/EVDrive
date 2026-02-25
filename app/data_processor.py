"""Data processing utilities for extracting drives and charging sessions."""

from __future__ import annotations

import json
import logging
import time
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Tuple

import pandas as pd
import requests
from tqdm import tqdm

from app import config
from app import database
from app.geocoder_service import Geocoder

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Coordinate and geocoding helpers
# ---------------------------------------------------------------------------

def round_coordinates(lat: float, lon: float, precision: int = 5) -> Tuple[Optional[float], Optional[float]]:
    """Round coordinates to a precision suitable for caching."""

    if pd.isna(lat) or pd.isna(lon):  # Use pandas isna check
        return None, None
    return round(lat, precision), round(lon, precision)


def geocode_and_format_address(lat: float, lon: float, geocoder: Geocoder) -> str:
    """Return a clean address for coordinates, using the cache when available."""

    if pd.isna(lat) or pd.isna(lon):
        return "Invalid Coordinates"

    r_lat, r_lon = round_coordinates(lat, lon)
    if r_lat is None or r_lon is None:
        return "Invalid Coordinates"

    cached_address = database.get_cached_address(r_lat, r_lon)
    if cached_address:
        logger.debug("CACHE HIT for (%s, %s)", r_lat, r_lon)
        return cached_address

    logger.info("CACHE MISS for (%s, %s). Calling geocoding API...", r_lat, r_lon)
    try:
        time.sleep(1.1)
        full_address, _ = geocoder.get_location_info(r_lat, r_lon)
        if "failed" in full_address.lower() or "unknown" in full_address.lower():
            return full_address

        clean_address = ", ".join(full_address.split(",")[:2])
        database.add_to_location_cache(r_lat, r_lon, clean_address)
        return clean_address
    except Exception as exc:  # pragma: no cover - defensive logging
        logger.error("An unexpected geocoding error occurred for (%s, %s): %s", lat, lon, exc)
        return "Geocoding Error"


def get_temperature_for_drive(lat: float, lon: float, timestamp: datetime) -> Optional[float]:
    """Return historical temperature for a specific location and time, using caching."""

    if pd.isna(lat) or pd.isna(lon):
        return None

    r_lat, r_lon = round_coordinates(lat, lon)
    if r_lat is None or r_lon is None:
        return None

    date_str = timestamp.strftime("%Y-%m-%d")
    hour = timestamp.hour

    try:
        cached_data = database.get_cached_weather(r_lat, r_lon, date_str)
        if cached_data:
            logger.debug("WEATHER CACHE HIT for (%s, %s) on %s", r_lat, r_lon, date_str)
            hourly_temps = json.loads(cached_data)
            return hourly_temps[hour]

        logger.info("WEATHER CACHE MISS for (%s, %s) on %s. Calling API...", r_lat, r_lon, date_str)
        api_url = (
            "https://archive-api.open-meteo.com/v1/archive?"
            f"latitude={r_lat}&longitude={r_lon}&start_date={date_str}&end_date={date_str}&hourly=temperature_2m"
        )
        response = requests.get(api_url, timeout=10)
        response.raise_for_status()

        data = response.json()
        temps = data["hourly"]["temperature_2m"]
        database.add_to_weather_cache(r_lat, r_lon, date_str, json.dumps(temps))

        return temps[hour]
    except requests.RequestException as exc:
        logger.error("Weather API request failed: %s", exc)
        return None
    except (KeyError, IndexError) as exc:
        logger.error("Failed to parse weather data: %s", exc)
        return None


# ---------------------------------------------------------------------------
# Drive extraction helpers
# ---------------------------------------------------------------------------

def _drive_candidate_indices(df: pd.DataFrame) -> Tuple[pd.Index, pd.Index]:
    df = df.copy()
    df["active_state_change"] = df["value_car_active"].diff()
    drive_starts = df[df["active_state_change"] == 1].index
    drive_stops = df[df["active_state_change"] == -1].index
    return drive_starts, drive_stops


def _find_stop_index(start_idx: int, drive_stops: pd.Index) -> Optional[int]:
    future_stops = drive_stops[drive_stops > start_idx]
    if future_stops.empty:
        return None
    return future_stops[0]


def _select_drive_rows(drive_df: pd.DataFrame) -> Optional[Tuple[pd.Series, pd.Series]]:
    first_valid_loc_idx = drive_df["value_location_lat"].first_valid_index()
    last_valid_loc_idx = drive_df["value_location_lat"].last_valid_index()

    if first_valid_loc_idx is None or last_valid_loc_idx is None:
        return None

    return drive_df.loc[first_valid_loc_idx], drive_df.loc[last_valid_loc_idx]


def _compute_drive_metrics(start_row: pd.Series, end_row: pd.Series, drive_df: pd.DataFrame, geocoder: Geocoder, battery_capacity_kwh: float = None) -> Optional[Dict[str, Any]]:
    battery_cap = battery_capacity_kwh if battery_capacity_kwh is not None else config.VEHICLE_BATTERY_CAPACITY_KWH
    distance = end_row["value_odometer"] - start_row["value_odometer"]
    if distance <= 0.5:
        return None

    start_lat, start_lon = round_coordinates(start_row["value_location_lat"], start_row["value_location_lon"])
    end_lat, end_lon = round_coordinates(end_row["value_location_lat"], end_row["value_location_lon"])

    start_address = geocode_and_format_address(start_lat, start_lon, geocoder)
    end_address = geocode_and_format_address(end_lat, end_lon, geocoder)

    start_time = drive_df["time"].iloc[0]
    end_time = drive_df["time"].iloc[-1]
    duration_min = (end_time - start_time).total_seconds() / 60

    start_soc = start_row["value_soc"]
    end_soc = end_row["value_soc"]
    soc_change = start_soc - end_soc

    start_temp = get_temperature_for_drive(start_lat, start_lon, start_time)
    end_temp = get_temperature_for_drive(end_lat, end_lon, end_time)

    return {
        "start_time": start_time.isoformat(),
        "end_time": end_time.isoformat(),
        "duration": duration_min,
        "distance": distance,
        "avg_speed": (distance / (duration_min / 60)) if duration_min > 0 else 0,
        "start_soc": start_soc,
        "end_soc": end_soc,
        "soc_change": soc_change,
        "energy_consumption": (
            (soc_change / 100 * battery_cap) / distance * 100
            if distance > 0
            else 0
        ),
        "start_odometer": start_row["value_odometer"],
        "end_odometer": end_row["value_odometer"],
        "start_latitude": start_lat,
        "start_longitude": start_lon,
        "end_latitude": end_lat,
        "end_longitude": end_lon,
        "start_address": start_address,
        "end_address": end_address,
        "start_temp_celsius": start_temp,
        "end_temp_celsius": end_temp,
    }


def identify_drives(df: pd.DataFrame, *, geocoder: Optional[Geocoder] = None, battery_capacity_kwh: float = None) -> List[Dict[str, Any]]:
    """Identify vehicle drives from the processed telemetry DataFrame."""

    logger.info("Starting drive identification process...")

    if "value_car_active" not in df.columns:
        logger.warning("'value_car_active' column not found in DataFrame. Skipping drive identification.")
        return []

    working_df = df.copy()
    geocoder = geocoder or Geocoder()
    drives: List[Dict[str, Any]] = []

    drive_starts, drive_stops = _drive_candidate_indices(working_df)
    for start_idx in tqdm(drive_starts, desc="Processing Drives"):
        stop_idx = _find_stop_index(start_idx, drive_stops)
        if stop_idx is None:
            continue

        drive_df = working_df.loc[start_idx:stop_idx]
        selected_rows = _select_drive_rows(drive_df)
        if selected_rows is None:
            logger.debug("Skipping drive from index %s due to missing location data.", start_idx)
            continue

        start_row, end_row = selected_rows
        metrics = _compute_drive_metrics(start_row, end_row, drive_df, geocoder, battery_capacity_kwh=battery_capacity_kwh)
        if metrics:
            drives.append(metrics)

    logger.info("Identified %s new drives.", len(drives))
    return drives


# ---------------------------------------------------------------------------
# Charging session helpers
# ---------------------------------------------------------------------------

def _charging_candidates(df: pd.DataFrame) -> pd.DataFrame:
    working = df.copy()
    working["odometer_diff"] = working["value_odometer"].diff().fillna(0)
    working["is_plugged_in_charging"] = (working["value_charge_power"] > 0) & (working["odometer_diff"] < 0.01)
    working["charging_started"] = working["is_plugged_in_charging"] & ~working["is_plugged_in_charging"].shift(1, fill_value=False)
    working["charging_stopped"] = ~working["is_plugged_in_charging"] & working["is_plugged_in_charging"].shift(1, fill_value=False)
    return working


def _iter_session_windows(df: pd.DataFrame) -> Iterable[Tuple[int, int]]:
    start_indices = df[df["charging_started"]].index
    stop_indices = df[df["charging_stopped"]].index

    for start_idx in start_indices:
        future_stops = stop_indices[stop_indices > start_idx]
        if future_stops.empty:
            continue
        yield start_idx, future_stops[0]


def _build_charging_session(df: pd.DataFrame, start_idx: int, stop_idx: int, geocoder: Geocoder, battery_capacity_kwh: float = None) -> Optional[Dict[str, Any]]:
    battery_cap = battery_capacity_kwh if battery_capacity_kwh is not None else config.VEHICLE_BATTERY_CAPACITY_KWH
    start_row = df.loc[start_idx]
    end_row = df.loc[stop_idx]

    start_time = start_row["time"]
    end_time = end_row["time"]
    if (end_time - start_time).total_seconds() < 300:
        return None

    start_soc = start_row["value_soc"]
    end_soc = end_row["value_soc"]
    soc_change = end_soc - start_soc
    if soc_change <= 0:
        return None

    session_df = df.loc[start_idx:stop_idx]
    charging_points_df = session_df[session_df["is_plugged_in_charging"]]

    lat, lon = round_coordinates(start_row["value_location_lat"], start_row["value_location_lon"])
    location_name = geocode_and_format_address(lat, lon, geocoder)

    return {
        "start_time": start_time.isoformat(),
        "end_time": end_time.isoformat(),
        "duration": (end_time - start_time).total_seconds() / 3600,
        "start_soc": start_soc,
        "end_soc": end_soc,
        "soc_change": soc_change,
        "energy_charged": (soc_change / 100) * battery_cap,
        "start_odometer": start_row["value_odometer"],
        "latitude": lat,
        "longitude": lon,
        "location_name": location_name,
        "charge_type": "Unknown",
        "avg_charge_power": charging_points_df["value_charge_power"].mean(),
        "max_charge_power": charging_points_df["value_charge_power"].max(),
        "avg_battery_temp": charging_points_df["value_battery_temp"].mean(),
        "max_battery_temp": charging_points_df["value_battery_temp"].max(),
        "avg_charge_rate": 0,
    }


def identify_charging_sessions(df: pd.DataFrame, *, geocoder: Optional[Geocoder] = None, battery_capacity_kwh: float = None) -> List[Dict[str, Any]]:
    """Identify charging sessions using power readings and odometer changes."""

    logger.info("Starting charging session identification using power and odometer logic...")

    required_columns = {"value_odometer", "value_charge_power"}
    if not required_columns.issubset(df.columns):
        logger.warning("Required columns for charging identification are missing. Skipping.")
        return []

    geocoder = geocoder or Geocoder()
    working_df = _charging_candidates(df)

    sessions: List[Dict[str, Any]] = []
    for start_idx, stop_idx in _iter_session_windows(working_df):
        session = _build_charging_session(working_df, start_idx, stop_idx, geocoder, battery_capacity_kwh=battery_capacity_kwh)
        if session:
            sessions.append(session)

    logger.info("Identified %s new charging sessions.", len(sessions))
    return sessions
