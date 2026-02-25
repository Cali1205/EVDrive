# EVDrive

An EV (Electric Vehicle) analytics dashboard that ingests telemetry data from **Home Assistant** via **InfluxDB**, processes it into structured drives and charging sessions, and serves a rich web dashboard with statistics, maps, charts, and a trip planner.

---

## Features

- **Automatic Data Sync** — Periodically fetches odometer, SoC, charge power, GPS location, battery temperature, and more from InfluxDB
- **Drive Detection** — Identifies individual drives from raw telemetry with distance, duration, and energy consumption
- **Charging Session Tracking** — Detects charging sessions with SoC curves, power levels, and battery temperature
- **Interactive Dashboard** — Bootstrap 5 dark-themed UI with Chart.js graphs and Leaflet maps
- **Round-Trip Detection** — Automatically groups drives into home → away → home round-trips
- **Trip Planner** — Estimate consumption for planned trips using historical data and weather forecasts (Open-Meteo)
- **Multi-Vehicle Support** — Configure multiple EVs, each with its own InfluxDB connection and entity-ID mappings
- **Reverse Geocoding** — Resolves GPS coordinates to human-readable addresses via Nominatim or OpenCage
- **InfluxDB Discovery** — Browse entity IDs, fields, measurements, and domains directly from the Settings UI
- **REST API** — Full JSON API for drives, charging sessions, statistics, and InfluxDB queries
- **Settings UI** — Manage vehicles, InfluxDB connections, and series mappings from the browser

---

## Architecture

```
┌──────────────┐       ┌──────────────────┐       ┌──────────────┐
│  InfluxDB 2  │◄──────│  main_service.py │──────►│  SQLite DB   │
│  (telemetry) │ Flux  │  (ETL / Sync)    │ Store │ ev_drives.db │
└──────────────┘       └──────────────────┘       └──────┬───────┘
                                                         │
                       ┌──────────────────┐              │ Read
                       │ frontend_app.py  │◄─────────────┘
                       │  (Flask, :5001)  │
                       └──────┬───────────┘
                              │ HTTP
                       ┌──────▼───────────┐
                       │   Browser / UI   │
                       └──────────────────┘
```

| Module | Role |
|--------|------|
| `frontend_app.py` | Flask web server — dashboard UI and REST API (port 5001) |
| `main_service.py` | Backend sync service — InfluxDB → SQLite ETL (scheduled or one-shot) |
| `app/config.py` | Environment variable loading and typed defaults |
| `app/database.py` | SQLite schema management, CRUD for drives/charging/vehicles/connections |
| `app/influx_gateway.py` | Flux query builder, series registry, InfluxDB communication |
| `app/data_fetcher.py` | Raw telemetry fetching and DataFrame merging |
| `app/data_processor.py` | Drive and charging session identification algorithms |
| `app/geocoder_service.py` | Reverse geocoding (OpenCage / Nominatim) |

---

## Prerequisites

- **Docker** (recommended) or **Python 3.10+**
- **InfluxDB 2.x** instance with EV telemetry data (typically from Home Assistant)
- Optional: **OpenCage API key** for geocoding (Nominatim is the free default)

---

## Quick Start with Docker

### 1. Clone and configure

```bash
git clone <your-repo-url>
cd EVDrive_Docker
cp .env.example .env
```

Edit `.env` with your values:

```dotenv
# InfluxDB connection
INFLUXDB_URL=http://your-influxdb-host:8086
INFLUXDB_TOKEN=your-influxdb-api-token
INFLUXDB_ORG=your-org
INFLUXDB_BUCKET=your-bucket

# Geocoding (Nominatim is free and the default)
GEOCODING_SERVICE=nominatim
# OPENCAGE_API_KEY=your-key   # Uncomment if using OpenCage

# Home location for round-trip detection
HOME_LOCATION=48.123,8.456
HOME_RADIUS_KM=0.5

# Default battery capacity (kWh)
VEHICLE_BATTERY_CAPACITY_KWH=82.0
```

### 2. Build the Docker image

```bash
docker build -t evdrive .
```

### 3. Run the frontend dashboard

```bash
docker run -d \
  --name evdrive-frontend \
  -p 5001:5001 \
  --env-file .env \
  evdrive \
  python frontend_app.py
```

Open **http://localhost:5001** in your browser.

### 4. Run the backend sync service

```bash
# One-shot sync (fetch new data, then exit)
docker run --rm \
  --env-file .env \
  evdrive \
  python main_service.py --once

# Continuous mode (syncs daily at 04:00 by default)
docker run -d \
  --name evdrive-backend \
  --env-file .env \
  evdrive \
  python main_service.py
```

> **Tip:** Mount a volume for the SQLite database to persist data across container restarts:
> ```bash
> docker run -d -v evdrive-data:/app -p 5001:5001 --env-file .env evdrive python frontend_app.py
> ```

---

## Local Installation (without Docker)

### Option A: Makefile (Linux / macOS)

```bash
make setup    # Creates .venv, installs deps, inits DB, seeds demo data
make run      # Starts frontend on http://127.0.0.1:5001
make test     # Runs pytest suite
```

Other targets: `make seed` (re-seed demo data), `make clean` (remove venv + caches).

### Option B: Manual setup

```bash
# Create and activate virtual environment
python -m venv .venv

# Linux / macOS
source .venv/bin/activate

# Windows PowerShell
.venv\Scripts\Activate.ps1

# Install dependencies
pip install -r requirements-dev.txt

# Initialize the database
python -c "from app import database; database.create_tables()"

# (Optional) Seed demo data for testing
python scripts/seed_demo_data.py

# Start the frontend
python frontend_app.py
```

### Running the backend sync locally

```bash
# One-shot sync
python main_service.py --once

# Sync a specific vehicle
python main_service.py --once --vehicle-id 1

# Continuous scheduled mode
python main_service.py
```

---

## Configuration Reference

All settings are loaded via `app/config.py` from environment variables or a `.env` file:

| Variable | Default | Description |
|----------|---------|-------------|
| `INFLUXDB_URL` | — | InfluxDB server URL |
| `INFLUXDB_TOKEN` | — | InfluxDB API token |
| `INFLUXDB_ORG` | — | InfluxDB organization |
| `INFLUXDB_BUCKET` | — | InfluxDB bucket name |
| `DATABASE_NAME` | `ev_drives.db` | SQLite database filename |
| `GEOCODING_SERVICE` | `nominatim` | `nominatim`, `opencage`, or `nominatim-local` |
| `OPENCAGE_API_KEY` | — | API key for OpenCage geocoding |
| `NOMINATIM_URL` | — | Custom Nominatim instance URL |
| `HOME_LOCATION` | `0.0,0.0` | Home coordinates as `lat,lon` |
| `HOME_RADIUS_KM` | `0.5` | Radius (km) to detect home arrivals |
| `VEHICLE_BATTERY_CAPACITY_KWH` | `82.0` | Default battery capacity in kWh |

---

## Multi-Vehicle Setup

Configure multiple EVs from the **Settings** page (`/settings`) in the web UI:

1. **Add an InfluxDB Connection** — Enter server URL, token, org, and bucket. Use **Test Connection** to verify.
2. **Create a Vehicle** — Set display name, battery capacity, select the connection, and map telemetry series to Home Assistant entity IDs.
3. **Discover Entities** — Use the **Discover** buttons to browse available entity IDs, fields, and measurements from your InfluxDB bucket.

### Required Series Mappings

| Key | Required | Description |
|-----|----------|-------------|
| `soc` | Yes | State of charge (%) |
| `odometer` | Yes | Odometer reading (km) |
| `location_lat` | Yes | GPS latitude |
| `location_lon` | Yes | GPS longitude |
| `charge_power` | Yes | Charger power (kW) |
| `battery_temp` | Recommended | Battery temperature (°C) |
| `location_speed` | Optional | Vehicle speed (km/h) |
| `climate_temp` | Optional | Climate / outside temperature (°C) |

---

## API Endpoints

All endpoints accept an optional `vehicle_id` query parameter.

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/drives` | GET | List drives (with date-range filtering) |
| `/api/stats` | GET | Aggregate statistics with per-vehicle breakdown |
| `/api/charging_sessions` | GET | List charging sessions |
| `/api/round_trips` | GET | Computed round-trips (home → away → home) |
| `/api/charging_session_details` | GET | Time-series data for a charging session |
| `/api/trip_planner` | POST | Trip consumption estimate and planning |
| `/api/influx/series` | GET | List configured telemetry series |
| `/api/influx/query` | GET | Query a named series from InfluxDB |
| `/api/vehicles` | GET | List configured vehicles |
| `/api/connections` | GET | List InfluxDB connections |

---

## Debugging

### Logs

Both services log to stdout. Adjust verbosity by setting the `LOGGING_LEVEL` environment variable.

```bash
# Docker: view logs
docker logs evdrive-frontend
docker logs evdrive-backend
```

### Common Issues

| Problem | Solution |
|---------|----------|
| **No data on dashboard** | Run the backend sync first: `python main_service.py --once` |
| **InfluxDB connection error** | Verify `INFLUXDB_URL`, `INFLUXDB_TOKEN`, `INFLUXDB_ORG`, `INFLUXDB_BUCKET` in `.env` |
| **Empty charging session details** | Check that `charge_power` / `soc` entity IDs are mapped correctly in Settings |
| **Geocoding failures** | Ensure internet access; check `GEOCODING_SERVICE` and API key configuration |
| **Database locked** | Stop other processes accessing `ev_drives.db`; only one writer at a time |

### Inspecting the Database

```bash
sqlite3 ev_drives.db

# Useful queries
SELECT COUNT(*) FROM drives;
SELECT COUNT(*) FROM charging_processes;
SELECT * FROM drives ORDER BY start_time DESC LIMIT 5;
SELECT * FROM vehicles;
```

### Running Tests

```bash
# With Makefile
make test

# Manually
source .venv/bin/activate   # or .venv\Scripts\Activate.ps1 on Windows
pytest -q
```

### Debug Mode (auto-reload)

```bash
# Linux / macOS
FLASK_DEBUG=1 python frontend_app.py

# Windows PowerShell
$env:FLASK_DEBUG="1"; python frontend_app.py
```

---

## Project Structure

```
EVDrive_Docker/
├── frontend_app.py          # Flask web server (dashboard + REST API)
├── main_service.py           # Backend sync service (InfluxDB → SQLite)
├── Dockerfile
├── Makefile
├── requirements.txt          # Production dependencies
├── requirements-dev.txt      # + pytest for development
├── app/
│   ├── config.py             # Environment configuration
│   ├── database.py           # SQLite persistence & migrations
│   ├── influx_gateway.py     # InfluxDB abstraction layer
│   ├── data_fetcher.py       # Telemetry fetching
│   ├── data_processor.py     # Drive/charging detection
│   └── geocoder_service.py   # Reverse geocoding
├── templates/                # Jinja2 HTML templates
├── static/                   # CSS & JavaScript
├── tests/                    # pytest test suite
├── scripts/                  # Setup & seeding helpers
└── docs/                     # Architecture & debugging docs
```

---

## Further Documentation

- [docs/BACKEND_ARCHITECTURE.md](docs/BACKEND_ARCHITECTURE.md) — Data flow and architectural recommendations
- [docs/LOCAL_TESTING.md](docs/LOCAL_TESTING.md) — Local testing environment setup
- [docs/USAGE_AND_DEBUGGING.md](docs/USAGE_AND_DEBUGGING.md) — Comprehensive usage and debugging guide

---

## License

This project is provided as-is for personal use.
