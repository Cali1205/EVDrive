# Backend data flow and architecture improvements

## Current end-to-end flow (InfluxDB -> SQLite)

1. `main_service.update_database()` determines the incremental time-range based on the latest processed drive end-time in SQLite.
2. It queries InfluxDB for the configured telemetry series using Flux (odometer, SoC, charger power, location, battery temperature, etc.).
3. The raw timeseries are merged and normalized to 1-minute intervals.
4. `data_processor` derives high-level entities (`drives`, `charging_processes`) from telemetry.
5. Derived entities are persisted in SQLite (`ev_drives.db`) through insert-or-ignore semantics.

## What was improved in this change

- Introduced `influx_gateway.py` as a dedicated Influx communication layer.
- Reused the same Flux-series registry for both ETL (`data_fetcher.py`) and API routes (`frontend_app.py`) to avoid drift.
- Added new API endpoints to simplify Flux access:
  - `GET /api/influx/series` to discover available named series.
  - `GET /api/influx/query?series=...&start=...&stop=...&window=...` to query a named series without writing Flux.
- Refactored charging-session detail endpoint to use the gateway instead of hand-written Flux in the route handler.

## Architectural recommendations for long-term stability

### 1) Split into clear layers

- **Ingestion layer**: only raw acquisition from Influx (gateway + fetchers).
- **Domain layer**: drive/session identification and business rules.
- **Persistence layer**: SQLite repositories and migrations.
- **API layer**: read-only serving + query endpoints, no direct Flux composition in handlers.

### 2) Add robust incremental sync state

Instead of deriving the cursor from `MAX(end_time)` of `drives`, track ETL cursors per source series in a dedicated table, e.g.:

- `etl_state(stream_name TEXT PRIMARY KEY, last_success_ts TEXT, updated_at TEXT)`

This prevents skipped data when domain extraction rules change or if an update run partially fails.

### 3) Introduce idempotent staging

Store raw minute-level snapshots in a `telemetry_minute` table (or Parquet files) before deriving drives/sessions. Benefits:

- deterministic reprocessing
- easier debugging
- schema evolution support

### 4) Migrations and schema management

Use Alembic (or a light migration system) instead of inline `ALTER TABLE` calls. This gives reproducible deployments and safer rollbacks.

### 5) API framework option

If the project grows, move API to FastAPI:

- automatic OpenAPI docs
- pydantic validation for query payloads
- better dependency injection for database and gateway clients

You can keep Flask UI separate and run a focused backend service for future projects.

### 6) Performance and reliability

- Add indexes for high-traffic filters (`drives.start_time`, `charging_processes.start_time`).
- Set bounded retry/backoff for Influx queries.
- Add circuit-breaker behavior when Influx is unavailable.
- Capture ETL metrics (rows fetched, processed drives, lag) for observability.

### 7) Testing strategy

- Unit test Flux query generation (already started with gateway tests).
- Contract test API endpoints with mocked gateway responses.
- Add integration tests with a temporary SQLite DB and deterministic telemetry fixtures.

## Suggested next step roadmap

1. Add `etl_state` table and cursor-based synchronization.
2. Add staging table for minute telemetry.
3. Move API contracts to a dedicated backend package (FastAPI optional) and publish OpenAPI.
4. Keep frontend focused on visualization and call backend APIs only.
