"""Main orchestration service for fetching and processing EV drive data.

Supports multi-vehicle processing: when vehicles are configured in the
database, each active vehicle is synced independently.  Otherwise the
legacy env-var-based single-vehicle mode is used.
"""

from __future__ import annotations

import argparse
import logging
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Dict, Any, Generator, Optional

import schedule
from influxdb_client import InfluxDBClient

from app import config
from app import data_fetcher
from app import data_processor
from app import database
from app.influx_gateway import InfluxGateway

# --- Basic Logging Setup ---
logging.basicConfig(level=config.LOGGING_LEVEL, format=config.LOGGING_FORMAT)
logger = logging.getLogger(__name__)


def _validate_influx_configuration() -> bool:
    """Return ``True`` when all required InfluxDB settings are present."""

    required_settings = {
        "INFLUXDB_URL": config.INFLUXDB_URL,
        "INFLUXDB_TOKEN": config.INFLUXDB_TOKEN,
        "INFLUXDB_ORG": config.INFLUXDB_ORG,
        "INFLUXDB_BUCKET": config.INFLUXDB_BUCKET,
    }
    missing = [name for name, value in required_settings.items() if not value]
    if missing:
        logger.error("Missing InfluxDB configuration values: %s", ", ".join(missing))
        return False
    return True


@contextmanager
def influx_client(url: str = None, token: str = None, org: str = None) -> Generator[InfluxDBClient, None, None]:
    """Yield an InfluxDB client configured for this application."""

    client = InfluxDBClient(
        url=url or config.INFLUXDB_URL,
        token=token or config.INFLUXDB_TOKEN,
        org=org or config.INFLUXDB_ORG,
        timeout=30_000,
    )
    try:
        yield client
    finally:
        client.close()
        logger.info("InfluxDB client closed.")


def _determine_time_range(vehicle_id: Optional[int] = None) -> tuple[datetime, datetime]:
    """Determine the start and stop dates for the next synchronization."""

    last_entry_str = database.get_last_drive_timestamp(vehicle_id=vehicle_id)
    if last_entry_str:
        start_date = datetime.fromisoformat(last_entry_str).replace(tzinfo=timezone.utc) + timedelta(seconds=1)
    else:
        start_date = datetime(2023, 1, 1, tzinfo=timezone.utc)

    stop_date = datetime.now(timezone.utc)
    return start_date, stop_date


def _process_raw_data(raw_df, vehicle_id: Optional[int] = None, battery_capacity_kwh: float = None):
    logger.info("Processing %s rows of new data...", len(raw_df))
    drives = data_processor.identify_drives(raw_df, battery_capacity_kwh=battery_capacity_kwh)
    charging_sessions = data_processor.identify_charging_sessions(raw_df, battery_capacity_kwh=battery_capacity_kwh)
    database.store_drives(drives, vehicle_id=vehicle_id)
    database.store_charging_processes(charging_sessions, vehicle_id=vehicle_id)


def _update_single_vehicle(vehicle: Dict[str, Any]) -> bool:
    """Fetch and process data for one configured vehicle."""
    vehicle_id = vehicle["id"]
    vehicle_name = vehicle["name"]
    battery_cap = vehicle.get("battery_capacity_kwh", config.VEHICLE_BATTERY_CAPACITY_KWH)

    conn_info = database.get_influx_connection(vehicle["influx_connection_id"])
    if not conn_info:
        logger.error("Vehicle '%s' has no valid InfluxDB connection.", vehicle_name)
        return False

    gateway = InfluxGateway.for_vehicle(vehicle, conn_info)

    start_date, stop_date = _determine_time_range(vehicle_id=vehicle_id)
    if start_date >= stop_date:
        logger.info("Vehicle '%s' is already up-to-date.", vehicle_name)
        return True

    logger.info("Fetching data for vehicle '%s' from %s to %s",
                vehicle_name, start_date.isoformat(), stop_date.isoformat())

    with influx_client(url=conn_info["url"], token=conn_info["token"], org=conn_info["org"]) as client:
        raw_df = data_fetcher.fetch_data_from_influx(client, start_date, stop_date, gateway=gateway)

    if raw_df.empty:
        logger.info("No new data for vehicle '%s'.", vehicle_name)
        return True

    _process_raw_data(raw_df, vehicle_id=vehicle_id, battery_capacity_kwh=battery_cap)
    logger.info("Vehicle '%s' update completed successfully.", vehicle_name)
    return True


def update_database() -> bool:
    """Fetch, process, and persist new EV telemetry data.

    When vehicles are configured in the DB, processes each active vehicle
    independently.  Otherwise falls back to legacy env-var-based mode.

    Returns:
        ``True`` when the update workflow ran without an exception.
    """

    logger.info("Starting database update process...")
    database.create_tables()

    try:
        vehicles = database.get_vehicles()
        active_vehicles = [v for v in vehicles if v.get("is_active", 1)]

        if active_vehicles:
            logger.info("Multi-vehicle mode: processing %d active vehicles.", len(active_vehicles))
            all_ok = True
            for vehicle in active_vehicles:
                try:
                    ok = _update_single_vehicle(vehicle)
                    all_ok = all_ok and ok
                except Exception as exc:
                    logger.error("Error updating vehicle '%s': %s", vehicle["name"], exc, exc_info=True)
                    all_ok = False
            return all_ok
        else:
            # Fallback: legacy single-vehicle mode using env-var config
            logger.info("No vehicles configured. Using legacy env-var mode.")
            if not _validate_influx_configuration():
                return False

            start_date, stop_date = _determine_time_range()
            if start_date >= stop_date:
                logger.info("Database is already up-to-date. No new time range to process.")
                return True

            logger.info("Fetching data from %s to %s", start_date.isoformat(), stop_date.isoformat())

            with influx_client() as client:
                raw_df = data_fetcher.fetch_data_from_influx(client, start_date, stop_date)

            if raw_df.empty:
                logger.info("No new data fetched from InfluxDB. Nothing to process.")
                return True

            _process_raw_data(raw_df)
            logger.info("Database update completed successfully.")
            return True

    except Exception as exc:
        logger.error("An unexpected error occurred during the update process: %s", exc, exc_info=True)
        return False


def run_scheduler(update_time: str = "04:00", poll_interval_seconds: int = 60):
    """Configure and run the scheduled update loop."""

    logger.info("Scheduler started. Update job will run once a day at %s.", update_time)
    schedule.every().day.at(update_time).do(update_database)

    while True:
        schedule.run_pending()
        time.sleep(poll_interval_seconds)


def run_local_test_sync() -> bool:
    """Run exactly one synchronization cycle for local testing without Docker."""

    logger.info("Running single backend sync cycle (local test mode).")
    return update_database()


def main():
    """CLI entrypoint for backend execution modes."""

    parser = argparse.ArgumentParser(description="EV Drive backend service")
    parser.add_argument(
        "--once",
        action="store_true",
        help="run one sync cycle and exit (useful for local testing without Docker)",
    )
    args = parser.parse_args()

    logger.info("--- Starting EV Drive Analysis Service ---")
    if args.once:
        success = run_local_test_sync()
        raise SystemExit(0 if success else 1)

    update_database()  # Run once on startup to ensure data is fresh
    run_scheduler()    # Then run on the scheduled interval


if __name__ == "__main__":
    main()
