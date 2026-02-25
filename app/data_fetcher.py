"""Utilities for fetching raw EV telemetry data from InfluxDB."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Dict, Iterable, Optional

import pandas as pd
from influxdb_client import InfluxDBClient

from app import config
from app.influx_gateway import InfluxGateway, DEFAULT_SERIES_REGISTRY, CHARGING_SERIES_KEYS

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Flux query definitions
# ---------------------------------------------------------------------------

def get_influx_queries(
    start_date: datetime,
    stop_date: datetime,
    gateway: Optional[InfluxGateway] = None,
) -> Dict[str, str]:
    """Generate Flux queries for all required telemetry series.

    If *gateway* is provided its own ``series_registry`` is used, otherwise
    we fall back to the legacy behaviour using env-var config and the global
    ``DEFAULT_SERIES_REGISTRY``.
    """

    if gateway is None:
        gateway = InfluxGateway(
            url=config.INFLUXDB_URL,
            token=config.INFLUXDB_TOKEN,
            org=config.INFLUXDB_ORG,
            bucket=config.INFLUXDB_BUCKET,
        )

    # Skip charging-detail-only keys — they are only used in the
    # /api/charging_session_details endpoint, not in the main pipeline.
    skip = set(CHARGING_SERIES_KEYS)

    return {
        key: gateway.build_query(
            start=start_date,
            stop=stop_date,
            entity_id=series.entity_id,
            field=series.field,
            measurement=series.measurement,
            domain=series.domain,
        )
        for key, series in gateway.series_registry.items()
        if key not in skip
    }


# ---------------------------------------------------------------------------
# InfluxDB data fetching helpers
# ---------------------------------------------------------------------------

def _query_to_dataframe(query_api, key: str, query: str, org: Optional[str] = None) -> pd.DataFrame:
    """Execute a Flux query and convert the result into a tidy DataFrame."""

    try:
        result = query_api.query(query, org=org or config.INFLUXDB_ORG)
    except Exception as exc:  # pragma: no cover - defensive logging
        logger.error("Error querying InfluxDB for %s: %s", key, exc)
        return _empty_dataframe(key)

    records = [
        {"time": record.get_time(), f"value_{key}": record.get_value()}
        for table in result
        for record in table.records
    ]
    if not records:
        logger.debug("No records returned for %s", key)
        return _empty_dataframe(key)

    frame = pd.DataFrame(records)
    frame.sort_values("time", inplace=True)
    return frame


def _empty_dataframe(key: str) -> pd.DataFrame:
    """Return an empty DataFrame with the expected schema for a query key."""

    return pd.DataFrame(columns=["time", f"value_{key}"])


def _merge_query_results(frames: Iterable[pd.DataFrame]) -> Optional[pd.DataFrame]:
    """Merge multiple query result frames on their timestamp index."""

    prepared_frames = []
    for frame in frames:
        if frame.empty:
            continue
        prepared_frames.append(frame.set_index("time"))

    if not prepared_frames:
        return None

    merged = pd.concat(prepared_frames, axis=1).sort_index()
    merged = merged.groupby(level=0).last()
    return merged


def _post_process_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    """Perform type conversions and resampling on the merged telemetry data."""

    df = df.resample("1T").asfreq()

    numeric_cols = [col for col in df.columns if col.startswith("value_") and col != "value_charging_state"]
    df[numeric_cols] = df[numeric_cols].apply(pd.to_numeric, errors="coerce")

    df = df.ffill()

    if "value_car_active" in df.columns:
        df["value_car_active"] = df["value_car_active"].fillna(0).astype(int)

    df.reset_index(inplace=True)
    df.rename(columns={"index": "time"}, inplace=True)
    return df


def fetch_data_from_influx(
    client: InfluxDBClient,
    start_date: datetime,
    stop_date: datetime,
    gateway: Optional[InfluxGateway] = None,
) -> pd.DataFrame:
    """Fetch, merge, and clean raw vehicle data from InfluxDB.

    When *gateway* is provided, its series registry drives which queries are
    executed.  Otherwise falls back to the global default configuration.
    """

    queries = get_influx_queries(start_date, stop_date, gateway=gateway)
    org = gateway.org if gateway else config.INFLUXDB_ORG
    query_api = client.query_api()

    frames = [_query_to_dataframe(query_api, key, query, org=org) for key, query in queries.items()]
    merged = _merge_query_results(frames)
    if merged is None:
        return pd.DataFrame()

    logger.info("Successfully fetched data with shape %s before post-processing", merged.shape)
    processed = _post_process_dataframe(merged)
    logger.info("Successfully prepared data. Final shape: %s", processed.shape)
    return processed
