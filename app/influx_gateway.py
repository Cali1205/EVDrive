"""Reusable InfluxDB gateway with simple helpers for Flux-backed APIs.

Supports both the legacy hardcoded SERIES_REGISTRY (for backwards-compat)
and dynamic per-vehicle series mappings stored in the database.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional

import pandas as pd
from influxdb_client import InfluxDBClient

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class InfluxSeries:
    """Definition for a named Influx series."""

    entity_id: str
    field: str
    measurement: Optional[Iterable[str]] = None
    domain: Optional[str] = None


# Default registry – used as a fallback / template when no vehicle-specific
# mapping is configured.  Replace the placeholder entity IDs with your own
# Home-Assistant entity names, or configure them per-vehicle in the Settings UI.
DEFAULT_SERIES_REGISTRY: Dict[str, InfluxSeries] = {
    "odometer": InfluxSeries("your_vehicle_odometer", "value", ["km"], "sensor"),
    "soc": InfluxSeries("your_vehicle_state_of_charge", "value", ["%"], "sensor"),
    "car_active": InfluxSeries("your_vehicle_car_is_active", "value", ["state"], None),
    "location_lat": InfluxSeries("your_vehicle_tracker", "latitude", ["state"], None),
    "location_lon": InfluxSeries("your_vehicle_tracker", "longitude", ["state"], None),
    "charging_state": InfluxSeries("your_vehicle_charging_state", "state", ["state"], "sensor"),
    "charge_power": InfluxSeries("your_vehicle_charge_power", "value", ["W", "kW"], "sensor"),
    "battery_temp": InfluxSeries("your_vehicle_battery_temperature", "value", ["°C"], "sensor"),
}

# Optional charging-specific overrides — if configured, these take priority
# over the general soc/charge_power/battery_temp keys when querying charging
# session detail data.  Leave empty by default (the general keys are used).
CHARGING_SERIES_KEYS: List[str] = ["charging_soc", "charging_power", "charging_battery_temp"]

# Backwards-compat alias
SERIES_REGISTRY = DEFAULT_SERIES_REGISTRY

# All known series keys that the data pipeline expects
SERIES_KEYS: List[str] = list(DEFAULT_SERIES_REGISTRY.keys()) + CHARGING_SERIES_KEYS


def series_mapping_from_dict(mapping: Dict[str, Dict[str, Any]]) -> Dict[str, InfluxSeries]:
    """Convert a JSON-serializable mapping dict to InfluxSeries objects.

    Each value in *mapping* is expected to have at least ``entity_id`` and
    ``field``.  Optional keys: ``measurement`` (list of strings) and
    ``domain`` (string or None).
    """
    result: Dict[str, InfluxSeries] = {}
    for key, cfg in mapping.items():
        if not cfg.get("entity_id") or not cfg.get("field"):
            continue
        meas = cfg.get("measurement")
        if isinstance(meas, str):
            meas = [meas]
        result[key] = InfluxSeries(
            entity_id=cfg["entity_id"],
            field=cfg["field"],
            measurement=meas or None,
            domain=cfg.get("domain") or None,
        )
    return result


class InfluxGateway:
    """Thin abstraction around Flux queries to keep app code simple.

    Can optionally receive ``series_registry`` – a per-vehicle mapping
    that overrides the global ``DEFAULT_SERIES_REGISTRY``.
    """

    def __init__(
        self,
        *,
        url: str,
        token: str,
        org: str,
        bucket: str,
        timeout_ms: int = 30_000,
        series_registry: Optional[Dict[str, InfluxSeries]] = None,
    ):
        self.url = url
        self.token = token
        self.org = org
        self.bucket = bucket
        self.timeout_ms = timeout_ms
        self.series_registry: Dict[str, InfluxSeries] = (
            series_registry if series_registry is not None else DEFAULT_SERIES_REGISTRY
        )

    # ------------------------------------------------------------------
    # Factory helpers
    # ------------------------------------------------------------------

    @classmethod
    def from_connection(cls, conn_dict: Dict[str, Any], series_registry: Optional[Dict[str, InfluxSeries]] = None):
        """Create an InfluxGateway from a connection dict (as stored in DB)."""
        return cls(
            url=conn_dict["url"],
            token=conn_dict["token"],
            org=conn_dict["org"],
            bucket=conn_dict["bucket"],
            series_registry=series_registry,
        )

    @classmethod
    def for_vehicle(cls, vehicle: Dict[str, Any], connection: Dict[str, Any]):
        """Create an InfluxGateway fully configured for a vehicle profile."""
        mapping = vehicle.get("series_mapping", {})
        if isinstance(mapping, dict) and mapping:
            registry = series_mapping_from_dict(mapping)
        else:
            registry = DEFAULT_SERIES_REGISTRY
        return cls.from_connection(connection, series_registry=registry)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _client(self) -> InfluxDBClient:
        return InfluxDBClient(
            url=self.url,
            token=self.token,
            org=self.org,
            timeout=self.timeout_ms,
        )

    @staticmethod
    def _format_iso(dt: datetime) -> str:
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        dt = dt.astimezone(timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    # ------------------------------------------------------------------
    # Query building / execution
    # ------------------------------------------------------------------

    def build_query(
        self,
        *,
        start: datetime,
        stop: datetime,
        entity_id: str,
        field: str,
        measurement: Optional[Iterable[str]] = None,
        domain: Optional[str] = None,
        window: str = "1m",
    ) -> str:
        """Build a Flux query for a single time-series selector."""

        conditions = [f'r.entity_id == "{entity_id}"', f'r._field == "{field}"']
        if measurement:
            meas = list(measurement)
            if len(meas) == 1:
                conditions.append(f'r._measurement == "{meas[0]}"')
            else:
                joined = " or ".join([f'r._measurement == "{item}"' for item in meas])
                conditions.append(f"({joined})")
        if domain:
            conditions.append(f'r.domain == "{domain}"')

        where = " and ".join(conditions)
        return (
            f'from(bucket: "{self.bucket}")\n'
            f"  |> range(start: {self._format_iso(start)}, stop: {self._format_iso(stop)})\n"
            f"  |> filter(fn: (r) => {where})\n"
            f"  |> aggregateWindow(every: {window}, fn: last, createEmpty: false)"
        )

    def query_dataframe(self, query: str) -> pd.DataFrame:
        """Run a Flux query and return a normalized time/value DataFrame."""

        with self._client() as client:
            result = client.query_api().query_data_frame(query, org=self.org)

        if isinstance(result, list):
            frame = pd.concat(result, ignore_index=True) if result else pd.DataFrame()
        else:
            frame = result

        if frame.empty:
            return pd.DataFrame(columns=["time", "value"])

        frame = frame[["_time", "_value"]].rename(columns={"_time": "time", "_value": "value"})
        frame["time"] = pd.to_datetime(frame["time"], utc=True)
        return frame.sort_values("time").reset_index(drop=True)

    def query_named_series(self, name: str, *, start: datetime, stop: datetime, window: str = "1m") -> pd.DataFrame:
        """Run a query for a named series using the instance's registry."""

        series = self.series_registry.get(name)
        if series is None:
            raise ValueError(f"Unknown series: {name}")

        query = self.build_query(
            start=start,
            stop=stop,
            entity_id=series.entity_id,
            field=series.field,
            measurement=series.measurement,
            domain=series.domain,
            window=window,
        )
        return self.query_dataframe(query)

    def query_series_as_records(
        self,
        name: str,
        *,
        start: datetime,
        stop: datetime,
        window: str = "1m",
    ) -> list[Dict[str, Any]]:
        """Convenience method to return JSON-serializable records."""

        frame = self.query_named_series(name, start=start, stop=stop, window=window)
        if frame.empty:
            return []
        frame["time"] = frame["time"].dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        return frame.to_dict("records")

    # ------------------------------------------------------------------
    # Discovery helpers  (for Settings GUI)
    # ------------------------------------------------------------------

    def discover_entity_ids(self, *, hours: int = 24, name_filter: str = "") -> List[str]:
        """Return all distinct entity_id values seen in the bucket.

        When *name_filter* is given, only entity IDs whose name contains the
        filter string (case-insensitive) are returned.
        """
        query = (
            f'import "influxdata/influxdb/schema"\n'
            f'schema.tagValues(bucket: "{self.bucket}", tag: "entity_id")'
        )
        try:
            with self._client() as client:
                tables = client.query_api().query(query, org=self.org)
            values = [r.get_value() for table in tables for r in table.records]
            result = sorted(set(v for v in values if v))
            if name_filter:
                nf = name_filter.lower()
                result = [v for v in result if nf in v.lower()]
            return result
        except Exception as exc:
            logger.warning("discover_entity_ids failed: %s", exc)
            return []

    def discover_fields(self, entity_id: str, *, hours: int = 24) -> List[str]:
        """Return all distinct _field values for a given entity_id."""
        query = (
            f'from(bucket: "{self.bucket}")\n'
            f"  |> range(start: -{hours}h)\n"
            f'  |> filter(fn: (r) => r.entity_id == "{entity_id}")\n'
            f"  |> keep(columns: [\"_field\"])\n"
            f"  |> distinct(column: \"_field\")"
        )
        try:
            with self._client() as client:
                tables = client.query_api().query(query, org=self.org)
            values = [r.get_value() for table in tables for r in table.records]
            return sorted(set(v for v in values if v))
        except Exception as exc:
            logger.warning("discover_fields failed: %s", exc)
            return []

    def discover_measurements(self, entity_id: str, *, hours: int = 24) -> List[str]:
        """Return all distinct _measurement values for a given entity_id."""
        query = (
            f'from(bucket: "{self.bucket}")\n'
            f"  |> range(start: -{hours}h)\n"
            f'  |> filter(fn: (r) => r.entity_id == "{entity_id}")\n'
            f"  |> keep(columns: [\"_measurement\"])\n"
            f"  |> distinct(column: \"_measurement\")"
        )
        try:
            with self._client() as client:
                tables = client.query_api().query(query, org=self.org)
            values = [r.get_value() for table in tables for r in table.records]
            return sorted(set(v for v in values if v))
        except Exception as exc:
            logger.warning("discover_measurements failed: %s", exc)
            return []

    def discover_domains(self, entity_id: str, *, hours: int = 24) -> List[str]:
        """Return all distinct domain values for a given entity_id."""
        query = (
            f'from(bucket: "{self.bucket}")\n'
            f"  |> range(start: -{hours}h)\n"
            f'  |> filter(fn: (r) => r.entity_id == "{entity_id}")\n'
            f"  |> keep(columns: [\"domain\"])\n"
            f"  |> distinct(column: \"domain\")"
        )
        try:
            with self._client() as client:
                tables = client.query_api().query(query, org=self.org)
            values = [r.get_value() for table in tables for r in table.records]
            return sorted(set(v for v in values if v))
        except Exception as exc:
            logger.warning("discover_domains failed: %s", exc)
            return []

    def test_connection(self) -> Dict[str, Any]:
        """Test the InfluxDB connection and return status info."""
        try:
            with self._client() as client:
                health = client.health()
                return {
                    "ok": health.status == "pass",
                    "message": health.message or "Connected",
                    "version": health.version,
                }
        except Exception as exc:
            return {"ok": False, "message": str(exc), "version": None}
