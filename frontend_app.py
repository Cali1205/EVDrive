import json
import math
import os
import sqlite3
import subprocess
from datetime import datetime, timedelta

import pandas as pd
import requests
from flask import Flask, jsonify, render_template, request
from geopy.distance import geodesic
from app.influx_gateway import InfluxGateway, SERIES_REGISTRY, SERIES_KEYS, DEFAULT_SERIES_REGISTRY
from app import database

app = Flask(__name__)


def _compute_git_version() -> str:
    """Return the current git commit hash or a fallback identifier."""
    try:
        version = subprocess.check_output(
            ["git", "rev-parse", "--short", "HEAD"],
            stderr=subprocess.DEVNULL,
        ).decode("utf-8").strip()
        return version or "unknown"
    except (subprocess.SubprocessError, FileNotFoundError):
        return "unknown"


APP_VERSION = os.getenv("APP_VERSION") or _compute_git_version()
_home_location_str = os.getenv("HOME_LOCATION", "0.0,0.0")
HOME_LOCATION = tuple(map(float, _home_location_str.split(',')))
HOME_RADIUS_KM = float(os.getenv("HOME_RADIUS_KM", "0.5"))
VEHICLE_BATTERY_CAPACITY_KWH = float(os.getenv("VEHICLE_BATTERY_CAPACITY_KWH", "82.0"))

INFLUXDB_URL = os.getenv("INFLUXDB_URL")
INFLUXDB_TOKEN = os.getenv("INFLUXDB_TOKEN")
INFLUXDB_ORG = os.getenv("INFLUXDB_ORG")
INFLUXDB_BUCKET = os.getenv("INFLUXDB_BUCKET")


def _get_influx_gateway(vehicle_id=None) -> InfluxGateway:
    """Build an InfluxGateway.

    When *vehicle_id* is given, uses that vehicle's stored connection and
    series mapping.  Otherwise falls back to env-var config.
    """
    if vehicle_id:
        vehicle = database.get_vehicle(int(vehicle_id))
        if vehicle:
            conn = database.get_influx_connection(vehicle["influx_connection_id"])
            if conn:
                return InfluxGateway.for_vehicle(vehicle, conn)
    return InfluxGateway(
        url=INFLUXDB_URL,
        token=INFLUXDB_TOKEN,
        org=INFLUXDB_ORG,
        bucket=INFLUXDB_BUCKET,
    )


def get_db_connection():
    """Establishes a connection to the SQLite database."""
    conn = sqlite3.connect('ev_drives.db')
    conn.row_factory = sqlite3.Row
    return conn


def _get_vehicle_id():
    """Return the vehicle_id query parameter (or None)."""
    vid = request.args.get('vehicle_id')
    return int(vid) if vid else None


def _get_date_range_filters():
    """Returns parsed date range arguments if both values are provided."""
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    if start_date and end_date:
        return start_date, end_date
    return None, None


def _parse_iso_timestamp(value: str) -> datetime:
    """Parse an ISO-8601 timestamp, tolerating ``+`` decoded as space.

    URL query strings encode ``+`` as ``%2B``, but some clients or proxies
    may decode it as a space.  This helper re-inserts the ``+`` when the
    timezone offset contains a leading space so that ``fromisoformat`` works.
    """
    import re
    # Pattern: datetime part, then a space followed by HH:MM at the end
    value = re.sub(r' (\d{2}:\d{2})$', r'+\1', value.strip())
    return datetime.fromisoformat(value)


def _safe_select(query: str, params=None):
    """Executes select query and returns list[dict] while shielding missing table errors."""
    params = params or []
    conn = get_db_connection()
    try:
        return [dict(row) for row in conn.execute(query, params).fetchall()]
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()


def is_near_home(lat, lon):
    """Checks if a coordinate is near the defined HOME_LOCATION."""
    if lat is None or lon is None:
        return False
    return geodesic(HOME_LOCATION, (lat, lon)).km <= HOME_RADIUS_KM


def _geocode_destination(destination: str):
    """Simple geocoding via Nominatim for trip planning."""
    if not destination:
        return None
    try:
        response = requests.get(
            "https://nominatim.openstreetmap.org/search",
            params={"q": destination, "format": "json", "limit": 1},
            timeout=8,
            headers={"User-Agent": "ev-drive-analysis-dashboard"},
        )
        response.raise_for_status()
        payload = response.json()
        if not payload:
            return None
        return float(payload[0]["lat"]), float(payload[0]["lon"]), payload[0].get("display_name", destination)
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return None


def _fetch_forecast_temperature(lat: float, lon: float, date_iso: str):
    """Fetches mean forecast temperature for a given day from Open-Meteo."""
    try:
        response = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": lat,
                "longitude": lon,
                "daily": "temperature_2m_mean",
                "start_date": date_iso,
                "end_date": date_iso,
                "timezone": "Europe/Berlin",
            },
            timeout=8,
        )
        response.raise_for_status()
        payload = response.json()
        values = payload.get("daily", {}).get("temperature_2m_mean", [])
        if not values:
            return None
        return float(values[0])
    except (requests.RequestException, ValueError, TypeError):
        return None


def _estimate_consumption(distance_km: float, temp_c: float):
    """Estimate trip consumption from history plus temperature correction."""
    history = _safe_select(
        "SELECT distance, energy_consumption, avg_temp_celsius FROM drives "
        "WHERE distance IS NOT NULL AND distance > 0 AND energy_consumption IS NOT NULL"
    )
    if not history:
        base = 21.5
    else:
        near_distance = [
            row for row in history
            if abs(float(row["distance"]) - distance_km) <= max(25.0, distance_km * 0.35)
        ]
        source = near_distance if near_distance else history
        base = sum(float(row["energy_consumption"]) for row in source) / len(source)

    if temp_c is None:
        return round(base, 2), "historical-average"

    cold_penalty = max(0.0, 20.0 - temp_c) * 0.35
    heat_penalty = max(0.0, temp_c - 24.0) * 0.12
    adjusted = base + cold_penalty + heat_penalty
    return round(adjusted, 2), "history+temperature-adjusted"


@app.route('/')
def index():
    return render_template('index.html', app_version=APP_VERSION)


@app.route('/api/drives')
def get_drives():
    start_date, end_date = _get_date_range_filters()
    vehicle_id = _get_vehicle_id()
    query = 'SELECT d.*, v.name AS vehicle_name FROM drives d LEFT JOIN vehicles v ON d.vehicle_id = v.id'
    params = []
    conditions = []
    if start_date and end_date:
        conditions.append('date(d.start_time) BETWEEN ? AND ?')
        params.extend([start_date, end_date])
    if vehicle_id:
        conditions.append('d.vehicle_id = ?')
        params.append(vehicle_id)
    if conditions:
        query += ' WHERE ' + ' AND '.join(conditions)
    query += ' ORDER BY d.start_time DESC'

    rows = _safe_select(query, params)
    for row in rows:
        if row.get('avg_temp_celsius') is not None:
            continue
        start_temp = row.get('start_temp_celsius')
        end_temp = row.get('end_temp_celsius')
        if start_temp is not None and end_temp is not None:
            row['avg_temp_celsius'] = (start_temp + end_temp) / 2.0
        else:
            row['avg_temp_celsius'] = start_temp if start_temp is not None else end_temp
    return jsonify(rows)


@app.route('/api/stats')
def get_stats():
    start_date, end_date = _get_date_range_filters()
    vehicle_id = _get_vehicle_id()
    conditions = []
    params = []
    if start_date and end_date:
        conditions.append('date(start_time) BETWEEN ? AND ?')
        params.extend([start_date, end_date])
    if vehicle_id:
        conditions.append('vehicle_id = ?')
        params.append(vehicle_id)
    where_clause = (' WHERE ' + ' AND '.join(conditions)) if conditions else ''

    conn = get_db_connection()
    try:
        agg_cols = (
            "COUNT(*) as total_drives, SUM(distance) as total_distance, "
            "SUM(duration)/60 as total_duration_hours, AVG(energy_consumption) as avg_consumption, "
            "AVG(distance) as avg_distance"
        )
        # Overall stats
        total_row = conn.execute(f"SELECT {agg_cols} FROM drives {where_clause}", params).fetchone()
        result = dict(total_row) if total_row else {
            "total_drives": 0, "total_distance": 0, "total_duration_hours": 0,
            "avg_consumption": 0, "avg_distance": 0
        }

        # Per-vehicle stats
        date_conditions = []
        date_params = []
        if start_date and end_date:
            date_conditions.append('date(d.start_time) BETWEEN ? AND ?')
            date_params.extend([start_date, end_date])
        if vehicle_id:
            date_conditions.append('d.vehicle_id = ?')
            date_params.append(vehicle_id)
        vw = (' WHERE ' + ' AND '.join(date_conditions)) if date_conditions else ''

        per_vehicle_rows = conn.execute(
            f"SELECT v.name as vehicle_name, d.vehicle_id, "
            f"COUNT(*) as total_drives, SUM(d.distance) as total_distance, "
            f"SUM(d.duration)/60 as total_duration_hours, AVG(d.energy_consumption) as avg_consumption, "
            f"AVG(d.distance) as avg_distance "
            f"FROM drives d LEFT JOIN vehicles v ON d.vehicle_id = v.id {vw} "
            f"GROUP BY d.vehicle_id ORDER BY v.name",
            date_params,
        ).fetchall()
        result['per_vehicle'] = [dict(r) for r in per_vehicle_rows]

        return jsonify(result)
    except sqlite3.OperationalError:
        return jsonify({"total_drives": 0, "total_distance": 0, "total_duration_hours": 0, "avg_consumption": 0, "avg_distance": 0, "per_vehicle": []})
    finally:
        conn.close()


@app.route('/api/charging_sessions')
def get_charging_sessions():
    start_date, end_date = _get_date_range_filters()
    vehicle_id = _get_vehicle_id()
    query = 'SELECT c.*, v.name AS vehicle_name FROM charging_processes c LEFT JOIN vehicles v ON c.vehicle_id = v.id'
    params = []
    conditions = []
    if start_date and end_date:
        conditions.append('date(c.start_time) BETWEEN ? AND ?')
        params.extend([start_date, end_date])
    if vehicle_id:
        conditions.append('c.vehicle_id = ?')
        params.append(vehicle_id)
    if conditions:
        query += ' WHERE ' + ' AND '.join(conditions)
    query += ' ORDER BY c.start_time DESC'
    return jsonify(_safe_select(query, params))


@app.route('/api/charging_session_details')
def get_charging_session_details():
    start_time_str = request.args.get('start')
    end_time_str = request.args.get('end')
    vehicle_id = _get_vehicle_id()
    if not start_time_str or not end_time_str:
        return jsonify({"error": "Missing start or end time"}), 400

    try:
        start_dt = _parse_iso_timestamp(start_time_str) - timedelta(seconds=10)
        end_dt = _parse_iso_timestamp(end_time_str) + timedelta(seconds=59)
    except ValueError as exc:
        return jsonify({"error": f"Invalid timestamp format: {exc}"}), 400

    try:
        gateway = _get_influx_gateway(vehicle_id=vehicle_id)
        registry = gateway.series_registry

        # Query SOC — use charging_soc if configured, otherwise fall back to soc
        soc_df = pd.DataFrame()
        for key in ("charging_soc", "soc"):
            if key in registry:
                try:
                    soc_df = gateway.query_named_series(key, start=start_dt, stop=end_dt)
                except Exception:
                    continue
                if not soc_df.empty:
                    break

        if soc_df.empty:
            return jsonify([])
        soc_df = soc_df.rename(columns={"value": "soc"})

        # Query charge power — use charging_power if configured, otherwise charge_power
        power_df = pd.DataFrame()
        for key in ("charging_power", "charge_power"):
            if key in registry:
                try:
                    power_df = gateway.query_named_series(key, start=start_dt, stop=end_dt)
                except Exception:
                    continue
                if not power_df.empty:
                    break

        if not power_df.empty:
            power_df = power_df.rename(columns={"value": "power"})
            merged_df = pd.merge(soc_df, power_df, on='time', how='outer').sort_values('time')
        else:
            merged_df = soc_df.sort_values('time')

        # Query battery temperature if available
        temp_df = pd.DataFrame()
        for key in ("charging_battery_temp", "battery_temp"):
            if key in registry:
                try:
                    temp_df = gateway.query_named_series(key, start=start_dt, stop=end_dt)
                except Exception:
                    continue
                if not temp_df.empty:
                    break

        if not temp_df.empty:
            temp_df = temp_df.rename(columns={"value": "battery_temp"})
            merged_df = pd.merge(merged_df, temp_df, on='time', how='outer').sort_values('time')

        merged_df['time'] = pd.to_datetime(merged_df['time'], utc=True)
        merged_df = merged_df.set_index('time').resample('1min').asfreq().ffill().reset_index()
        merged_df = merged_df.dropna(subset=['soc'])
        merged_df['time'] = merged_df['time'].dt.strftime('%Y-%m-%dT%H:%M:%S.%fZ')
        # Replace NaN with None so JSON serialization produces null (not invalid NaN)
        records = merged_df.to_dict('records')
        for rec in records:
            for k, v in rec.items():
                if isinstance(v, float) and math.isnan(v):
                    rec[k] = None
        return jsonify(records)
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route('/api/influx/series')
def list_influx_series():
    vehicle_id = _get_vehicle_id()
    gateway = _get_influx_gateway(vehicle_id=vehicle_id)
    return jsonify({
        "series": {
            name: {
                "entity_id": series.entity_id,
                "field": series.field,
                "measurement": list(series.measurement) if series.measurement else None,
                "domain": series.domain,
            }
            for name, series in gateway.series_registry.items()
        }
    })


@app.route('/api/influx/query')
def query_influx_series():
    series = request.args.get('series')
    start = request.args.get('start')
    stop = request.args.get('stop')
    window = request.args.get('window', '1m')

    if not series or not start or not stop:
        return jsonify({"error": "Missing required params: series,start,stop"}), 400

    try:
        start_dt = datetime.fromisoformat(start.replace('Z', '+00:00'))
        stop_dt = datetime.fromisoformat(stop.replace('Z', '+00:00'))
    except ValueError:
        return jsonify({"error": "Invalid datetime format. Use ISO-8601."}), 400

    try:
        gateway = _get_influx_gateway(vehicle_id=request.args.get('vehicle_id'))
        data = gateway.query_series_as_records(series, start=start_dt, stop=stop_dt, window=window)
        return jsonify({"series": series, "count": len(data), "data": data})
    except ValueError as exc:
        return jsonify({"error": str(exc), "available_series": sorted(SERIES_KEYS)}), 400
    except Exception as exc:
        return jsonify({"error": str(exc)}), 500


@app.route('/api/round_trips')
def get_round_trips():
    start_date, end_date = _get_date_range_filters()
    vehicle_id = _get_vehicle_id()
    conditions_d = []
    conditions_c = []
    params = []
    if start_date and end_date:
        conditions_d.append('date(d.start_time) BETWEEN ? AND ?')
        conditions_c.append('date(start_time) BETWEEN ? AND ?')
        params.extend([start_date, end_date])
    if vehicle_id:
        conditions_d.append('d.vehicle_id = ?')
        conditions_c.append('vehicle_id = ?')
        params.append(vehicle_id)
    where_d = (' WHERE ' + ' AND '.join(conditions_d)) if conditions_d else ''
    where_c = (' WHERE ' + ' AND '.join(conditions_c)) if conditions_c else ''

    conn = get_db_connection()
    try:
        drives = conn.execute(
            f'SELECT d.*, v.name AS vehicle_name FROM drives d LEFT JOIN vehicles v ON d.vehicle_id = v.id {where_d} ORDER BY d.start_time ASC',
            params,
        ).fetchall()
        charging_sessions = conn.execute(
            f'SELECT * FROM charging_processes {where_c} ORDER BY start_time ASC',
            params,
        ).fetchall()
    except sqlite3.OperationalError:
        conn.close()
        return jsonify([])
    conn.close()

    round_trips, current_trip_drives, trip_id_counter = [], [], 1
    for drive in drives:
        drive_dict = dict(drive)
        starts_at_home = is_near_home(drive_dict['start_latitude'], drive_dict['start_longitude'])
        ends_at_home = is_near_home(drive_dict['end_latitude'], drive_dict['end_longitude'])

        if not current_trip_drives and starts_at_home:
            current_trip_drives.append(drive_dict)
        elif current_trip_drives:
            current_trip_drives.append(drive_dict)

        if current_trip_drives and ends_at_home:
            start_time = datetime.fromisoformat(current_trip_drives[0]['start_time'])
            end_time = datetime.fromisoformat(current_trip_drives[-1]['end_time'])
            trip_charging = [dict(s) for s in charging_sessions if start_time <= datetime.fromisoformat(s['start_time']) <= end_time]
            temps = [temp for d in current_trip_drives for temp in (d.get('start_temp_celsius'), d.get('end_temp_celsius')) if temp is not None]
            total_distance = sum(d.get('distance', 0) or 0 for d in current_trip_drives)
            total_duration_mins = sum(d.get('duration', 0) or 0 for d in current_trip_drives)
            sum_soc_used = sum(d.get('soc_change', 0) or 0 for d in current_trip_drives)

            total_duration_hours = total_duration_mins / 60
            avg_speed = (total_distance / total_duration_hours) if total_duration_hours > 0 else 0

            round_trips.append({
                'id': trip_id_counter,
                'vehicle_id': current_trip_drives[0].get('vehicle_id'),
                'vehicle_name': current_trip_drives[0].get('vehicle_name', ''),
                'start_time': start_time.isoformat(),
                'end_time': end_time.isoformat(),
                'total_distance': total_distance,
                'total_duration_mins': total_duration_mins,
                'drive_count': len(current_trip_drives),
                'charging_session_count': len(trip_charging),
                'drives': current_trip_drives,
                'charging_sessions': trip_charging,
                'avg_temp_celsius': sum(temps) / len(temps) if temps else None,
                'sum_soc_used': sum_soc_used,
                'soc_per_100km': (sum_soc_used / total_distance) * 100 if total_distance > 0 else 0,
                'avg_speed': avg_speed,
            })
            trip_id_counter += 1
            current_trip_drives = []

    return jsonify(round_trips)


@app.route('/api/trip_planner', methods=['POST'])
def trip_planner():
    payload = request.get_json(silent=True) or {}
    date_iso = payload.get('trip_date')
    destination = payload.get('destination', '').strip()
    start_soc = float(payload.get('start_soc', 80))
    reserve_soc = float(payload.get('reserve_soc', 12))

    if not date_iso or not destination:
        return jsonify({"error": "trip_date and destination are required"}), 400

    geocode = _geocode_destination(destination)
    geocode_warning = None
    if geocode:
        dest_lat, dest_lon, resolved_name = geocode
    else:
        try:
            dest_lat = float(payload.get('destination_lat'))
            dest_lon = float(payload.get('destination_lon'))
            resolved_name = destination
            geocode_warning = "Geocoding unavailable, used provided coordinates"
        except (TypeError, ValueError):
            dest_lat, dest_lon = HOME_LOCATION
            resolved_name = destination
            geocode_warning = "Geocoding unavailable, used home location fallback"
    direct_distance = geodesic(HOME_LOCATION, (dest_lat, dest_lon)).km
    route_distance = direct_distance * 1.18

    forecast_temp = _fetch_forecast_temperature(dest_lat, dest_lon, date_iso)
    predicted_consumption, model_source = _estimate_consumption(route_distance, forecast_temp)

    required_kwh = route_distance * predicted_consumption / 100
    required_soc = (required_kwh / VEHICLE_BATTERY_CAPACITY_KWH) * 100
    arrival_soc = start_soc - required_soc

    usable_per_stop_soc = 58.0
    stops_needed = 0
    if arrival_soc < reserve_soc:
        deficit = reserve_soc - arrival_soc
        stops_needed = int(math.ceil(deficit / usable_per_stop_soc))

    suggested_stop_soc_targets = []
    current_soc = start_soc
    for stop_no in range(stops_needed):
        projected_before_stop = max(reserve_soc, current_soc - (required_soc / (stops_needed + 1)))
        suggested_stop_soc_targets.append({
            "stop": stop_no + 1,
            "arrive_soc_percent": round(projected_before_stop, 1),
            "charge_to_soc_percent": round(min(90.0, projected_before_stop + usable_per_stop_soc), 1),
        })
        current_soc = min(90.0, projected_before_stop + usable_per_stop_soc)

    return jsonify({
        "trip_date": date_iso,
        "destination": resolved_name,
        "destination_lat": round(dest_lat, 6),
        "destination_lon": round(dest_lon, 6),
        "estimated_route_distance_km": round(route_distance, 1),
        "forecast_temperature_c": forecast_temp,
        "predicted_consumption_kwh_100km": predicted_consumption,
        "prediction_model": model_source,
        "estimated_energy_needed_kwh": round(required_kwh, 2),
        "start_soc_percent": round(start_soc, 1),
        "reserve_soc_percent": round(reserve_soc, 1),
        "estimated_arrival_soc_percent": round(arrival_soc, 1),
        "recommended_stops": stops_needed,
        "stop_plan": suggested_stop_soc_targets,
        "geocode_warning": geocode_warning,
        "assumptions": [
            "Route distance estimated from geodesic distance * 1.18",
            "Consumption based on historical drives and optional weather correction",
            "One stop assumes ~58% SOC usable fast charge window",
        ],
    })


# ============================================================================
# Settings page
# ============================================================================

@app.route('/settings')
def settings_page():
    return render_template('settings.html', app_version=APP_VERSION)


# ============================================================================
# Vehicle API
# ============================================================================

@app.route('/api/vehicles')
def api_list_vehicles():
    return jsonify(database.get_vehicles())


@app.route('/api/vehicles', methods=['POST'])
def api_create_vehicle():
    data = request.get_json(silent=True) or {}
    if not data.get('name') or not data.get('influx_connection_id'):
        return jsonify({"error": "name and influx_connection_id are required"}), 400
    vid = database.save_vehicle(data)
    return jsonify(database.get_vehicle(vid)), 201


@app.route('/api/vehicles/<int:vehicle_id>', methods=['GET'])
def api_get_vehicle(vehicle_id):
    v = database.get_vehicle(vehicle_id)
    if not v:
        return jsonify({"error": "not found"}), 404
    return jsonify(v)


@app.route('/api/vehicles/<int:vehicle_id>', methods=['PUT'])
def api_update_vehicle(vehicle_id):
    data = request.get_json(silent=True) or {}
    data['id'] = vehicle_id
    database.save_vehicle(data)
    return jsonify(database.get_vehicle(vehicle_id))


@app.route('/api/vehicles/<int:vehicle_id>', methods=['DELETE'])
def api_delete_vehicle(vehicle_id):
    database.delete_vehicle(vehicle_id)
    return jsonify({"ok": True})


# ============================================================================
# InfluxDB Connection API
# ============================================================================

@app.route('/api/connections')
def api_list_connections():
    return jsonify(database.get_influx_connections())


@app.route('/api/connections', methods=['POST'])
def api_create_connection():
    data = request.get_json(silent=True) or {}
    required = ['name', 'url', 'token', 'org', 'bucket']
    missing = [k for k in required if not data.get(k)]
    if missing:
        return jsonify({"error": f"Missing fields: {', '.join(missing)}"}), 400
    cid = database.save_influx_connection(data)
    return jsonify(database.get_influx_connection(cid)), 201


@app.route('/api/connections/<int:conn_id>', methods=['GET'])
def api_get_connection(conn_id):
    c = database.get_influx_connection(conn_id)
    if not c:
        return jsonify({"error": "not found"}), 404
    return jsonify(c)


@app.route('/api/connections/<int:conn_id>', methods=['PUT'])
def api_update_connection(conn_id):
    data = request.get_json(silent=True) or {}
    data['id'] = conn_id
    database.save_influx_connection(data)
    return jsonify(database.get_influx_connection(conn_id))


@app.route('/api/connections/<int:conn_id>', methods=['DELETE'])
def api_delete_connection(conn_id):
    database.delete_influx_connection(conn_id)
    return jsonify({"ok": True})


@app.route('/api/connections/<int:conn_id>/test', methods=['POST'])
def api_test_connection(conn_id):
    c = database.get_influx_connection(conn_id)
    if not c:
        return jsonify({"error": "not found"}), 404
    gw = InfluxGateway.from_connection(c)
    return jsonify(gw.test_connection())


# ============================================================================
# InfluxDB Discovery API
# ============================================================================

@app.route('/api/discovery/entity_ids')
def api_discover_entity_ids():
    conn_id = request.args.get('connection_id')
    if not conn_id:
        return jsonify({"error": "connection_id required"}), 400
    c = database.get_influx_connection(int(conn_id))
    if not c:
        return jsonify({"error": "connection not found"}), 404
    hours = int(request.args.get('hours', 24))
    name_filter = request.args.get('filter', '').strip()
    gw = InfluxGateway.from_connection(c)
    return jsonify(gw.discover_entity_ids(hours=hours, name_filter=name_filter))


@app.route('/api/discovery/fields')
def api_discover_fields():
    conn_id = request.args.get('connection_id')
    entity_id = request.args.get('entity_id')
    if not conn_id or not entity_id:
        return jsonify({"error": "connection_id and entity_id required"}), 400
    c = database.get_influx_connection(int(conn_id))
    if not c:
        return jsonify({"error": "connection not found"}), 404
    hours = int(request.args.get('hours', 24))
    gw = InfluxGateway.from_connection(c)
    return jsonify(gw.discover_fields(entity_id, hours=hours))


@app.route('/api/discovery/measurements')
def api_discover_measurements():
    conn_id = request.args.get('connection_id')
    entity_id = request.args.get('entity_id')
    if not conn_id or not entity_id:
        return jsonify({"error": "connection_id and entity_id required"}), 400
    c = database.get_influx_connection(int(conn_id))
    if not c:
        return jsonify({"error": "connection not found"}), 404
    hours = int(request.args.get('hours', 24))
    gw = InfluxGateway.from_connection(c)
    return jsonify(gw.discover_measurements(entity_id, hours=hours))


@app.route('/api/discovery/domains')
def api_discover_domains():
    conn_id = request.args.get('connection_id')
    entity_id = request.args.get('entity_id')
    if not conn_id or not entity_id:
        return jsonify({"error": "connection_id and entity_id required"}), 400
    c = database.get_influx_connection(int(conn_id))
    if not c:
        return jsonify({"error": "connection not found"}), 404
    hours = int(request.args.get('hours', 24))
    gw = InfluxGateway.from_connection(c)
    return jsonify(gw.discover_domains(entity_id, hours=hours))


@app.route('/api/series_keys')
def api_series_keys():
    """Return the list of all required series keys for vehicle configuration."""
    return jsonify({
        "keys": SERIES_KEYS,
        "defaults": {
            name: {
                "entity_id": series.entity_id,
                "field": series.field,
                "measurement": list(series.measurement) if series.measurement else None,
                "domain": series.domain,
            }
            for name, series in DEFAULT_SERIES_REGISTRY.items()
        }
    })


@app.route('/api/sync', methods=['POST'])
def api_trigger_sync():
    """Manually trigger a data sync for a specific vehicle or all vehicles."""
    import main_service
    vehicle_id = request.get_json(silent=True, force=True) or {}
    vehicle_id = vehicle_id.get('vehicle_id')
    if vehicle_id:
        vehicle = database.get_vehicle(int(vehicle_id))
        if not vehicle:
            return jsonify({"error": "vehicle not found"}), 404
        ok = main_service._update_single_vehicle(vehicle)
        return jsonify({"ok": ok, "vehicle": vehicle["name"]})
    else:
        ok = main_service.update_database()
        return jsonify({"ok": ok})


if __name__ == '__main__':
    database.create_tables()
    app.run(debug=True, port=5001)
