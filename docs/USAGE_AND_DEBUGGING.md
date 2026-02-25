# EVDrive — Usage & Debugging Guide

## Table of Contents

- [Project Overview](#project-overview)
- [Project Structure](#project-structure)
- [Prerequisites](#prerequisites)
- [Setup](#setup)
  - [1. Environment Variables](#1-environment-variables)
  - [2. Python Environment](#2-python-environment)
  - [3. Database Initialization](#3-database-initialization)
  - [4. Quick Setup (Linux/macOS)](#4-quick-setup-linuxmacos)
- [Running the Application](#running-the-application)
  - [Frontend Dashboard](#frontend-dashboard)
  - [Backend Sync Service](#backend-sync-service)
  - [Docker Deployment](#docker-deployment)
- [Configuration Reference](#configuration-reference)
- [Multi-Vehicle Setup](#multi-vehicle-setup)
- [API Reference](#api-reference)
  - [Dashboard Data](#dashboard-data)
  - [Charging Session Details](#charging-session-details)
  - [Trip Planner](#trip-planner)
  - [InfluxDB Discovery & Query](#influxdb-discovery--query)
  - [Vehicle & Connection Management](#vehicle--connection-management)
  - [Sync Control](#sync-control)
- [Frontend Dashboard Guide](#frontend-dashboard-guide)
- [Testing](#testing)
- [Debugging](#debugging)
  - [Common Issues](#common-issues)
  - [Debugging the Backend](#debugging-the-backend)
  - [Debugging the Frontend](#debugging-the-frontend)
  - [Debugging InfluxDB Connectivity](#debugging-influxdb-connectivity)
  - [Debugging Data Sync](#debugging-data-sync)
  - [Debugging Charging Session Details](#debugging-charging-session-details)
  - [Database Inspection](#database-inspection)
  - [Logs & Error Handling](#logs--error-handling)

---

## Project Overview

EVDrive is an EV (Electric Vehicle) analytics dashboard that:

1. **Ingests** telemetry data from Home Assistant via InfluxDB (odometer, SoC, charge power, GPS location, battery temperature, etc.)
2. **Processes** raw telemetry into structured **drives** and **charging sessions**
3. **Displays** a rich web dashboard with statistics, maps, charts, and a trip planner

The application supports **multiple vehicles**, each with its own InfluxDB connection and entity-ID mappings.

---

## Project Structure

```
EVDrive_Docker/
├── frontend_app.py          # Flask web server (dashboard + REST API), port 5001
├── main_service.py           # Backend sync service (InfluxDB → SQLite ETL)
├── app/                      # Core library package
│   ├── __init__.py
│   ├── config.py             # Environment variable loading & defaults
│   ├── database.py           # SQLite persistence (tables, CRUD, migrations)
│   ├── influx_gateway.py     # InfluxDB abstraction (Flux queries, series registry)
│   ├── geocoder_service.py   # Reverse geocoding (OpenCage / Nominatim)
│   ├── data_fetcher.py       # Raw telemetry fetching from InfluxDB
│   └── data_processor.py     # Drive/charging session identification from telemetry
├── templates/
│   └── index.html            # Dashboard HTML (Bootstrap 5, dark theme)
├── static/
│   ├── script.js             # Dashboard logic (Chart.js, Leaflet maps)
│   └── style.css             # Glassmorphism dark theme styles
├── tests/
│   ├── test_frontend_app.py  # API endpoint tests
│   ├── test_influx_api.py    # InfluxDB gateway/API tests
│   └── test_main_service.py  # Sync service tests
├── scripts/
│   ├── seed_demo_data.py     # Seeds sample data for local testing
│   └── setup_local_test_env.sh  # One-command local setup (Linux/macOS)
├── docs/
│   ├── BACKEND_ARCHITECTURE.md
│   ├── LOCAL_TESTING.md
│   └── USAGE_AND_DEBUGGING.md  # ← This file
├── .env.example              # Template for environment configuration
├── .gitignore
├── Dockerfile
├── Makefile
├── requirements.txt          # Production dependencies
└── requirements-dev.txt      # + pytest for development
```

### Module Responsibilities

| Module | Role |
|--------|------|
| `frontend_app.py` | Flask app serving the dashboard UI and all REST API endpoints |
| `main_service.py` | Orchestrates periodic or one-shot data sync from InfluxDB to SQLite |
| `app/config.py` | Loads `.env` and exposes typed configuration constants |
| `app/database.py` | SQLite schema management, CRUD for drives/charging/vehicles/connections |
| `app/influx_gateway.py` | Builds Flux queries, manages series registries, handles InfluxDB communication |
| `app/data_fetcher.py` | Fetches raw telemetry series and merges into a unified DataFrame |
| `app/data_processor.py` | Algorithms to detect drive start/end, charging sessions, geocoding, weather |
| `app/geocoder_service.py` | Reverse geocoding with OpenCage, Nominatim, or local Nominatim |

---

## Prerequisites

- **Python 3.10+** (tested with 3.11 and 3.12)
- **InfluxDB 2.x** instance with EV telemetry data (typically from Home Assistant)
- Optional: **OpenCage API key** for geocoding (Nominatim is the free default)

---

## Setup

### 1. Environment Variables

Copy the example and fill in your values:

```bash
cp .env.example .env
```

Edit `.env`:

```dotenv
# InfluxDB connection (used as fallback when no DB-configured connection exists)
INFLUXDB_URL='http://your-influxdb-host:8086'
INFLUXDB_TOKEN='your-influxdb-api-token'
INFLUXDB_ORG='your-org'
INFLUXDB_BUCKET='your-bucket'

# Geocoding (choose one)
GEOCODING_SERVICE='nominatim'          # Free, no key needed
# GEOCODING_SERVICE='opencage'         # Needs API key below
# OPENCAGE_API_KEY='your-key'

# Home location for round-trip detection
HOME_LOCATION="48.123,8.456"
HOME_RADIUS_KM=0.5

# Default battery capacity
VEHICLE_BATTERY_CAPACITY_KWH=82.0
```

> **Security note:** Never commit `.env` — it is listed in `.gitignore`.

### 2. Python Environment

```bash
# Create virtual environment
python -m venv .venv

# Activate (Linux/macOS)
source .venv/bin/activate

# Activate (Windows PowerShell)
.venv\Scripts\Activate.ps1

# Install dependencies
pip install -r requirements-dev.txt
```

### 3. Database Initialization

```python
python -c "from app import database; database.create_tables()"
```

This creates `ev_drives.db` with all required tables. Optionally seed demo data:

```bash
python scripts/seed_demo_data.py
```

### 4. Quick Setup (Linux/macOS)

```bash
make setup    # Creates venv, installs deps, inits DB, seeds demo data
```

---

## Running the Application

### Frontend Dashboard

```bash
python frontend_app.py
```

Opens at **http://127.0.0.1:5001**. The dashboard displays drives, charging sessions, statistics, maps, and charts.

For development with auto-reload:

```bash
# Linux/macOS
FLASK_DEBUG=1 python frontend_app.py

# Windows PowerShell
$env:FLASK_DEBUG="1"; python frontend_app.py
```

### Backend Sync Service

The sync service pulls new data from InfluxDB and processes it into drives/charging sessions:

```bash
# One-shot sync (process new data since last run, then exit)
python main_service.py --once

# Continuous mode (runs sync daily at a scheduled time)
python main_service.py
```

To sync a specific vehicle only:

```bash
python main_service.py --once --vehicle-id 1
```

### Docker Deployment

```bash
docker build -t evdrive .
docker run -p 5001:5001 --env-file .env evdrive python frontend_app.py
```

---

## Configuration Reference

All settings are loaded through `app/config.py` from environment variables or `.env`:

| Variable | Type | Default | Description |
|----------|------|---------|-------------|
| `INFLUXDB_URL` | str | `None` | InfluxDB server URL (fallback for legacy single-vehicle mode) |
| `INFLUXDB_TOKEN` | str | `None` | InfluxDB API token |
| `INFLUXDB_ORG` | str | `None` | InfluxDB organization |
| `INFLUXDB_BUCKET` | str | `None` | InfluxDB bucket name |
| `DATABASE_NAME` | str | `ev_drives.db` | SQLite database filename |
| `GEOCODING_SERVICE` | str | `nominatim` | `nominatim`, `opencage`, or `nominatim-local` |
| `OPENCAGE_API_KEY` | str | `None` | API key for OpenCage geocoding |
| `NOMINATIM_URL` | str | `None` | Custom Nominatim instance URL |
| `HOME_LOCATION` | str | `0.0,0.0` | Home coordinates as `"lat,lon"` |
| `HOME_RADIUS_KM` | float | `0.5` | Radius (km) to detect "home" arrivals |
| `VEHICLE_BATTERY_CAPACITY_KWH` | float | `82.0` | Default battery capacity in kWh |

---

## Multi-Vehicle Setup

The application supports multiple EVs, each with its own InfluxDB connection and entity-ID mappings. Configuration is done through the **Settings** page (`/settings`) in the web UI:

### 1. Create an InfluxDB Connection

Navigate to Settings → Connections and add your InfluxDB server details (URL, token, org, bucket). Use the **Test Connection** button to verify.

### 2. Create a Vehicle Profile

Navigate to Settings → Vehicles and create a vehicle with:

- **Name**: Display name (e.g., "ID.Buzz Pro")
- **Battery capacity** (kWh)
- **InfluxDB connection**: Select from configured connections
- **Series mapping**: Map each telemetry key to its Home Assistant entity ID

### 3. Series Keys

Each vehicle needs entity-ID mappings for its telemetry series. The required and optional keys are:

| Key | Required | Description |
|-----|----------|-------------|
| `soc` | **Yes** | State of charge (%) |
| `odometer` | **Yes** | Odometer reading (km) |
| `location_lat` | **Yes** | GPS latitude |
| `location_lon` | **Yes** | GPS longitude |
| `charge_power` | **Yes** | Charger power (kW) |
| `battery_temp` | Recommended | Battery temperature (°C) |
| `location_speed` | Optional | Vehicle speed (km/h) |
| `climate_temp` | Optional | Climate/outside temperature (°C) |
| `charging_soc` | Optional | SoC during charging (if separate from driving SoC) |
| `charging_power` | Optional | Charge power (if separate entity from `charge_power`) |
| `charging_battery_temp` | Optional | Battery temp during charging |

### 4. Entity ID Discovery

Use the **Discover** buttons in the Settings UI to browse available entity IDs, fields, measurements, and domains from your InfluxDB bucket. You can filter by name pattern (e.g., `*soc*`).

---

## API Reference

All API endpoints accept `vehicle_id` as an optional query parameter to filter by vehicle.

### Dashboard Data

| Endpoint | Method | Parameters | Description |
|----------|--------|------------|-------------|
| `/api/drives` | GET | `start`, `end`, `vehicle_id` | List drives with date-range filtering |
| `/api/stats` | GET | `start`, `end`, `vehicle_id` | Aggregate statistics with per-vehicle breakdown |
| `/api/charging_sessions` | GET | `start`, `end`, `vehicle_id` | List charging sessions |
| `/api/round_trips` | GET | `start`, `end`, `vehicle_id` | Computed round-trips (home→away→home) |

### Charging Session Details

```
GET /api/charging_session_details?start=<ISO>&end=<ISO>&vehicle_id=<int>
```

Returns time-series data for a specific charging session:

```json
[
  {"time": "2025-07-06T11:11:00.000000Z", "soc": 18.0, "power": 184.5, "battery_temp": null},
  {"time": "2025-07-06T11:12:00.000000Z", "soc": 21.0, "power": 185.5, "battery_temp": null},
  ...
]
```

- Timestamps are **ISO 8601 UTC**
- Missing values are serialized as `null` (not `NaN`)
- Data is resampled to **1-minute intervals** with forward-fill

### Trip Planner

```
POST /api/trip_planner
Content-Type: application/json

{
  "date": "2025-08-15",
  "destination": "Munich, Germany",
  "start_soc": 80,
  "reserve_soc": 10,
  "vehicle_id": 1
}
```

Returns consumption estimate, expected arrival SoC, and charging stop recommendations.

### InfluxDB Discovery & Query

| Endpoint | Parameters | Description |
|----------|------------|-------------|
| `/api/influx/series` | `vehicle_id` | List configured series registry |
| `/api/influx/query` | `series`, `start`, `stop`, `window`, `vehicle_id` | Query a named series |
| `/api/discovery/entity_ids` | `connection_id`, `filter` | Discover entity IDs in a bucket |
| `/api/discovery/fields` | `connection_id`, `entity_id` | Discover fields for an entity |
| `/api/discovery/measurements` | `connection_id`, `entity_id` | Discover measurements |
| `/api/discovery/domains` | `connection_id`, `entity_id` | Discover domains |
| `/api/series_keys` | — | List all series keys with defaults |

### Vehicle & Connection Management

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/vehicles` | GET | List all vehicles |
| `/api/vehicles` | POST | Create vehicle (JSON body) |
| `/api/vehicles/<id>` | GET/PUT/DELETE | Read/update/delete vehicle |
| `/api/connections` | GET | List all InfluxDB connections |
| `/api/connections` | POST | Create connection (JSON body) |
| `/api/connections/<id>` | GET/PUT/DELETE | Read/update/delete connection |
| `/api/connections/<id>/test` | POST | Test-ping a connection |

### Sync Control

```
POST /api/sync
Content-Type: application/json

{"vehicle_id": 1}   # Optional — omit to sync all vehicles
```

---

## Frontend Dashboard Guide

The dashboard is a single-page application with four tabs:

### Drives Tab
- **Table**: Lists all drives with start/end time, locations, distance, consumption, duration, and outside temperature
- **Map**: Click a drive row to see start (green) and end (red) markers on the Leaflet map
- **Charts**: Consumption per 100km box plot, SoC trends, distance per month, temperature vs. consumption correlation
- **Sorting**: Click column headers to sort ascending/descending

### Charging Tab
- **Table**: Lists charging sessions with start/end time, location, energy added, max power, SoC range, and duration
- **Detail Charts**: Click a row to see:
  - SoC vs. Time line chart
  - Power vs. SoC scatter plot with linear trend line
  - Battery temperature vs. Time (if data available)

### Round Trips Tab
- Connected sequences of drives and charging stops forming a home→away→home trip
- Click to see the complete route on the map

### Trip Planner Tab
- Enter a destination, date, and SoC parameters
- Get estimated consumption, arrival SoC, and recommended charging stops

### Filters
- **Date range**: Start/end date pickers filter all data
- **Vehicle selector**: Filter by vehicle or view all

---

## Testing

```bash
# Run all tests
python -m pytest tests/ -v

# Run a specific test file
python -m pytest tests/test_frontend_app.py -v

# Run a single test
python -m pytest tests/test_influx_api.py::test_charging_session_details_uses_gateway -v
```

### Test Suite Overview

| Test File | Tests | What It Covers |
|-----------|-------|----------------|
| `test_frontend_app.py` | 4 | Stats endpoint, drives date filter, trip planner validation & fallback |
| `test_influx_api.py` | 4 | Flux query building, series catalog, query endpoint, charging session details |
| `test_main_service.py` | 2 | Full sync pipeline, abort-on-missing-config guard |

Tests use an **in-memory SQLite database** and **mocked InfluxDB gateway** — no external services needed.

---

## Debugging

### Common Issues

| Symptom | Likely Cause | Solution |
|---------|-------------|----------|
| `ModuleNotFoundError: No module named 'app'` | Running from wrong directory | `cd` into `EVDrive_Docker/` before running |
| Charging curves not displaying | NaN values in JSON response | Fixed — backend now converts NaN → `null` |
| `+` in timestamps decoded as space | URL encoding of `+00:00` timezone | Fixed — `_parse_iso_timestamp()` handles this |
| Empty drives/charging tables | No data synced yet | Run `python main_service.py --once` |
| Map tiles not loading | Network/CSP issue | Check browser console for blocked requests |
| "No InfluxDB configuration" error | Missing env vars or DB connection | Set `.env` or configure via Settings page |
| `ConnectionRefusedError` on sync | InfluxDB not reachable | Verify `INFLUXDB_URL` and network access |

### Debugging the Backend

#### Enable Debug Mode

```bash
# Windows PowerShell
$env:FLASK_DEBUG="1"; python frontend_app.py

# Linux/macOS
FLASK_DEBUG=1 python frontend_app.py
```

This enables:
- **Auto-reload** on file changes
- **Detailed error pages** with stack traces in the browser
- **Interactive debugger** (pin shown in terminal)

#### Check API Responses Directly

Use `curl`, `httpie`, or Python to inspect raw API responses:

```bash
# List all drives
curl http://127.0.0.1:5001/api/drives

# Get charging session details
curl "http://127.0.0.1:5001/api/charging_session_details?start=2025-07-06T11:10:00%2B00:00&end=2025-07-06T11:15:00%2B00:00&vehicle_id=1"

# Test with Python
python -c "
import requests, json
r = requests.get('http://127.0.0.1:5001/api/charging_session_details', params={
    'start': '2025-07-06T11:10:00+00:00',
    'end': '2025-07-06T11:15:00+00:00',
    'vehicle_id': 1
})
print(json.dumps(r.json(), indent=2))
"
```

> **Note:** When using `curl` with timestamps containing `+`, encode `+` as `%2B` in the URL.

#### Add Temporary Logging

Add print statements or use Python's `logging` module in any backend file:

```python
import logging
logger = logging.getLogger(__name__)
logger.info("Debug: merged_df shape = %s", merged_df.shape)
logger.info("Debug: columns = %s", list(merged_df.columns))
```

### Debugging the Frontend

#### Browser Developer Tools

1. **Console tab** — JavaScript errors and `console.error()` / `console.log()` output
2. **Network tab** — Inspect API requests/responses:
   - Filter by `XHR` / `Fetch`
   - Check response status codes and bodies
   - Look for failed requests (red entries)
3. **Sources tab** — Set breakpoints in `script.js`

#### Key JavaScript Functions to Inspect

| Function | File:Line | When to Check |
|----------|-----------|---------------|
| `loadDashboard()` | `script.js:1087` | Dashboard not loading at all |
| `fetchJson()` | `script.js:200` | API calls failing silently |
| `onSelectCharging()` | `script.js:902` | Charging detail charts not appearing |
| `renderChargingDetail()` | `script.js:793` | Charts render but look wrong |
| `renderCharts()` | `script.js:570` | Dashboard charts missing or broken |
| `renderStats()` | `script.js:227` | Stats cards showing wrong data |

#### Check for JSON Parse Errors

If a chart doesn't render after clicking a table row, check the browser console for:

```
SyntaxError: Unexpected token N in JSON at position ...
```

This indicates the backend returned `NaN` instead of `null`. This was fixed, but if it recurs for a new endpoint, ensure all DataFrame-to-JSON conversions replace NaN:

```python
import math
records = df.to_dict('records')
for rec in records:
    for k, v in rec.items():
        if isinstance(v, float) and math.isnan(v):
            rec[k] = None
```

### Debugging InfluxDB Connectivity

#### Test Connection from Python

```python
from app import database
from app.influx_gateway import InfluxGateway

# Get vehicle and its connection
vehicle = database.get_vehicle(1)
conn = database.get_influx_connection(vehicle['influx_connection_id'])

# Create gateway
gw = InfluxGateway.for_vehicle(vehicle, conn)

# Test: list available series
print("Series registry:")
for name, series in gw.series_registry.items():
    print(f"  {name}: entity_id={series.entity_id}, field={series.field}")

# Test: query a series
from datetime import datetime, timedelta
end = datetime.utcnow()
start = end - timedelta(hours=24)
df = gw.query_named_series('soc', start=start, stop=end)
print(f"\nSoC data points (last 24h): {len(df)}")
if not df.empty:
    print(df.head())
```

#### Test Connection via API

```bash
# Test-ping a connection (replace <id> with connection ID)
curl -X POST http://127.0.0.1:5001/api/connections/1/test
```

#### Discover Entity IDs

```bash
# Find all entity IDs containing "soc" in bucket
curl "http://127.0.0.1:5001/api/discovery/entity_ids?connection_id=1&filter=soc"
```

### Debugging Data Sync

#### Run a Verbose One-Shot Sync

```python
import logging
logging.basicConfig(level=logging.DEBUG)

from main_service import update_database
update_database(vehicle_id=1)
```

#### Check Sync State

```python
from app import database
import sqlite3

conn = sqlite3.connect('ev_drives.db')
conn.row_factory = sqlite3.Row

# Latest drive
row = conn.execute("SELECT * FROM drives ORDER BY end_time DESC LIMIT 1").fetchone()
if row:
    print(f"Latest drive: {row['start_time']} → {row['end_time']}")
    print(f"  {row['start_location']} → {row['end_location']}")
    print(f"  {row['distance_km']:.1f} km, {row['consumption_kwh']:.1f} kWh")

# Latest charging session
row = conn.execute("SELECT * FROM charging_processes ORDER BY end_time DESC LIMIT 1").fetchone()
if row:
    print(f"\nLatest charging: {row['start_time']} → {row['end_time']}")
    print(f"  {row['location']}, {row['energy_added_kwh']:.1f} kWh")

conn.close()
```

### Debugging Charging Session Details

This is the most common issue area. The endpoint queries InfluxDB live for SoC, power, and battery temperature data.

#### Step-by-Step Diagnosis

1. **Identify the session** — note the `start_time` and `end_time` from the charging table (displayed in local time)

2. **Convert to UTC** — the database stores UTC timestamps. If your local time is CEST (UTC+2):
   ```
   Local "6.7.2025, 13:10:00" → UTC "2025-07-06T11:10:00+00:00"
   ```

3. **Query the API directly**:
   ```bash
   curl "http://127.0.0.1:5001/api/charging_session_details?start=2025-07-06T11:10:00%2B00:00&end=2025-07-06T11:15:00%2B00:00&vehicle_id=1"
   ```

4. **Check raw InfluxDB data**:
   ```python
   from app import database
   from app.influx_gateway import InfluxGateway
   from datetime import datetime

   vehicle = database.get_vehicle(1)
   conn = database.get_influx_connection(vehicle['influx_connection_id'])
   gw = InfluxGateway.for_vehicle(vehicle, conn)

   start = datetime.fromisoformat('2025-07-06T11:10:00+00:00')
   end = datetime.fromisoformat('2025-07-06T11:15:00+00:00')

   for key in ('soc', 'charging_soc', 'charge_power', 'charging_power', 'battery_temp'):
       if key in gw.series_registry:
           try:
               df = gw.query_named_series(key, start=start, stop=end)
               print(f"{key}: {len(df)} rows")
           except Exception as e:
               print(f"{key}: ERROR - {e}")
   ```

5. **Common causes for empty/broken detail charts**:
   - **No SoC data in time range** → endpoint returns `[]`
   - **NaN in response** → JavaScript `JSON.parse()` fails (fixed with NaN→null conversion)
   - **Wrong entity IDs** in vehicle series mapping → reconfigure in Settings
   - **Very short sessions** (< 2 min) → may have only 0-1 data points after 1-min resampling

### Database Inspection

#### Browse Tables

```python
import sqlite3
conn = sqlite3.connect('ev_drives.db')

# List all tables
tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
print("Tables:", [t[0] for t in tables])

# Count records per table
for (table,) in tables:
    count = conn.execute(f"SELECT COUNT(*) FROM [{table}]").fetchone()[0]
    print(f"  {table}: {count} rows")

conn.close()
```

#### Expected Tables

| Table | Purpose |
|-------|---------|
| `drives` | Processed drive records |
| `charging_processes` | Processed charging sessions |
| `vehicles` | Vehicle profiles |
| `influx_connections` | InfluxDB connection configs |
| `location_cache` | Geocoding result cache |
| `weather_cache` | Weather API result cache |

#### Query Examples

```sql
-- All drives for vehicle 1 in July 2025
SELECT * FROM drives
WHERE vehicle_id = 1
  AND start_time >= '2025-07-01'
  AND start_time < '2025-08-01'
ORDER BY start_time;

-- Charging sessions with high power
SELECT * FROM charging_processes
WHERE max_power_kw > 100
ORDER BY max_power_kw DESC;

-- Vehicle configuration
SELECT v.*, ic.url as influx_url, ic.bucket
FROM vehicles v
JOIN influx_connections ic ON v.influx_connection_id = ic.id;
```

### Logs & Error Handling

#### Backend Logging

The application uses Python's `logging` module at `INFO` level by default. Increase verbosity:

```python
# At the top of frontend_app.py or main_service.py (temporarily)
import logging
logging.basicConfig(level=logging.DEBUG)
```

Or set via environment:

```bash
# Not built-in, but you can add to config.py:
# LOGGING_LEVEL = os.getenv('LOGGING_LEVEL', 'INFO')
```

#### Flask Error Responses

All API endpoints return structured JSON errors:

```json
{"error": "Missing start or end time"}     // 400 Bad Request
{"error": "Invalid timestamp format: ..."}  // 400 Bad Request
{"error": "Vehicle not found"}              // 404 Not Found
{"error": "Internal server error detail"}   // 500 Server Error
```

#### Checking Flask Server Output

When running in debug mode, look for:
- `GET /api/... 200` — successful requests
- `GET /api/... 500` — server errors (stack trace printed to terminal)
- `WARNING` — deprecation or config warnings

---

## Appendix: Useful One-Liners

```bash
# Check if Flask is running
curl -s http://127.0.0.1:5001/api/stats | python -m json.tool

# Count total drives
python -c "from app import database; import sqlite3; c=sqlite3.connect('ev_drives.db'); print(c.execute('SELECT COUNT(*) FROM drives').fetchone()[0], 'drives')"

# List vehicles
python -c "from app import database; [print(v) for v in database.get_vehicles()]"

# Quick sync check
python -c "
from app import database
import sqlite3
c = sqlite3.connect('ev_drives.db')
r = c.execute('SELECT MAX(end_time) FROM drives').fetchone()
print('Last drive ended:', r[0])
r = c.execute('SELECT MAX(end_time) FROM charging_processes').fetchone()
print('Last charging ended:', r[0])
"

# Seed demo data for testing
python scripts/seed_demo_data.py

# Run tests with verbose output
python -m pytest tests/ -v --tb=short
```
