# TrainTrack — Indian Railway Monitoring (DEMO)

TrainTrack is an Indian railway operations dashboard with a 2D vector map,
train/station details, alerts, replay, analytics, and a telemetry stream. The default
fleet is a **DEMO simulator**, not a live NTES or Indian Railways feed. An explicitly
authorized bulk feed can be enabled separately; the UI then labels its snapshot as LIVE.

> **Data provenance:** station and timetable reference data can be imported from the open
> RailGrid India snapshot, while the default moving fleet is a seeded **DEMO simulator**
> with simulated positions and observations. Route geometry is schematic unless an OSM
> import is performed. Estimated arrivals are labelled estimates; missing history is never
> invented. RailGrid/eRail roster totals are reference data, never a real-time train count.

## Architecture

```text
Browser
  -> Next.js UI + custom Node server (same-origin HTTP/WS proxy)
       -> FastAPI (the only domain/telemetry engine)
            -> SQLite/WAL (development and single-node default)
            -> in-process simulator + binary WebSocket stream
```

There is intentionally **no second TypeScript simulator**. The custom Node server reads
`NEXT_BACKEND_URL` at process runtime and proxies `/api/v1/*` and `/metrics` to FastAPI.
The browser always uses same-origin URLs; it never needs a backend hostname or API key.

| Layer | Implementation |
|---|---|
| Frontend | Next.js 16 (App Router), React 19, TypeScript, plain CSS |
| Map | India-only HTML canvas vector map; no Cesium/3D runtime |
| Server | Custom Node server for Next, REST proxy, and WebSocket tunnel |
| Backend | FastAPI (Python 3.12), stdlib `sqlite3` with WAL |
| Telemetry | 2-second simulator tick; 16-byte binary frames at `/api/v1/stream` |
| Storage | SQLite development/single-node default; PostgreSQL/PostGIS is optional expansion work |

## Quickstart

Prerequisites: Python 3.12 (3.11+ should work), Node.js 22+, and npm.

### 1. Start FastAPI

```bash
cd backend
python -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt   # runtime + test/lint/audit tools
uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1
```

For a runtime-only installation, use `pip install -r requirements.txt` instead.
The API docs are available at `http://127.0.0.1:8000/docs`.

### 2. Start the web application

In a second terminal:

```bash
cd frontend
npm ci
NEXT_BACKEND_URL=http://127.0.0.1:8000 npm run dev
```

Open `http://localhost:3000`. The frontend proxies API requests and WebSockets to the
backend; no separate frontend API implementation is required.

On Windows PowerShell, activate the venv with `.venv\Scripts\Activate.ps1`, then use the
same commands. Set `NEXT_BACKEND_URL` to the backend address reachable from the Node process.

## Docker Compose

```bash
docker compose up --build
```

This starts:

- `backend`: FastAPI + persistent SQLite volume, with readiness healthcheck.
- `frontend`: production Next build + custom server, proxying to `http://backend:8000`.

Open `http://localhost:3000`. The default Compose file intentionally does not claim an
active PostgreSQL/PostGIS or Redis production profile. Those are separate expansion work.

## Tests and checks

```bash
cd backend
python -m pytest -q
ruff check app scripts tests
pip-audit -r requirements.txt
```

Tests use a temporary SQLite database and do not require running servers.

```bash
cd frontend
npm run lint
npm run typecheck
npm test
npm run build
npm audit
npm audit --omit=dev
```

Frontend tests include projection, telemetry codec, partial-result handling, and real
HTTP proxy contract tests. CI runs the same checks plus container smoke tests.

## API surface

All browser API calls are same-origin and proxied to FastAPI:

| Endpoint | Purpose |
|---|---|
| `GET /api/v1/health`, `/api/v1/health/ready` | Simulator/provider health and readiness |
| `GET /api/v1/overview` | National command-centre statistics |
| `GET /api/v1/trains/` | Searchable/filterable/paginated train list |
| `GET /api/v1/trains/{number}` | Train detail, stops, route, trajectory, telemetry |
| `GET /api/v1/trains/historical/session` | Recorded replay points or explicit `unavailable` |
| `GET /api/v1/stations/`, `/api/v1/stations/{code}` | Station list/detail and ETAs |
| `GET|POST /api/v1/alerts/`, `POST /api/v1/alerts/{id}/resolve` | Alerts and resolution |
| `GET /api/v1/zones`, `/api/v1/routes`, `/api/v1/analytics` | Network reference and analytics |
| `GET /api/v1/rules` | Read configurable alert thresholds |
| `WS /api/v1/stream` | Binary simulated telemetry stream |
| `GET /metrics` | Prometheus-style service metrics |

Write/admin endpoints use the FastAPI authorization configuration. Local demo mode is open;
production deployments must configure authentication and narrow CORS/origin settings.
With `BR3D_ENVIRONMENT=production` (or `ENVIRONMENT=production`), writes and admin actions
are denied when no valid credential is configured. Same-origin WebSocket browsers are allowed
by default; cross-origin browser origins require `BR3D_WS_ALLOWED_ORIGINS` or a narrow
`BR3D_CORS_ORIGINS` allowlist. When the Node proxy forwards to FastAPI, configure
`BR3D_TRUSTED_PROXIES` on the backend with the proxy's IP/network so forwarded same-origin
headers are trusted only from that proxy.

`/metrics` includes request latency/errors, simulator and WebSocket health, cache hit/miss and
memory counters, and SQLite database/observation growth gauges. Cache keys and values are not
exported.

## Dashboard interaction

- Press `/` to focus search, use arrow keys to move through train rows, and press
  `Escape` to close the current detail panel. Filter result counts are announced
  to assistive technology.
- Dashboard URLs preserve `q`, `status`, `zone`, `division`, `train`, `station`,
  and `tab` parameters, so Share view copies the complete filtered view.
- On small screens, selecting a train or station opens a focused bottom sheet.
  Background REST polling pauses while search is focused or replay is playing and
  resumes afterward; WebSocket telemetry remains active.
- The detail panel's **Data source** section uses `/api/v1/meta`; unknown provider
  provenance and telemetry remain explicitly unknown.

## Reference data and geometry

The default database is seeded locally. To import the larger open reference dataset, use
`backend/scripts/import_railgrid.py` with a dataset snapshot and a separate database.
The import is idempotent and never turns simulated positions into live NTES data.

`backend/scripts/import_osm_tracks.py` can fetch OSM railway geometry for route legs. It
uses cached responses where available and falls back to explicitly labelled schematic or
mixed geometry when a leg cannot be matched. The local India outline is a coarse demo
boundary, not an authoritative administrative boundary.

## Environment

Backend settings use the `BR3D_` prefix; see `backend/.env.example`. Important settings
include database path, tick rate, retention, health thresholds, WebSocket limits, CORS,
origin allowlists, authentication keys, and optional authorized-feed/weather providers.
`BR3D_REDIS_URL` is a **backend** setting for optional Redis cache and distributed
rate-limit counters; without it, single-process DEMO uses the in-memory fallback.

Frontend runtime settings:

- `NEXT_BACKEND_URL`: absolute HTTP(S) backend URL used by the custom Node proxy.
- `PORT`: frontend listener port (default `3000`).
- `BR3D_WS_ALLOWED_ORIGINS` / `BR3D_CORS_ORIGINS`: optional WebSocket origin allowlist.
- `BR3D_WS_MAX_CONNECTIONS`: proxy connection cap (default `500`).
- `BR3D_WS_MAX_MESSAGE_BYTES`: backend client-message limit (default `1024` bytes).

### Authorized live feed

Set `BR3D_NTES_FEED_URL` to an authorized HTTP(S) endpoint that returns either a
JSON list or `{"trains": [...]}`. Each record needs a numeric `train_number` and
its own `lat`/`lng`; optional fields are `speed_kmh`, `heading`, `delay_minutes`,
`observed_at`, `train_name`, `category`, `origin`, `destination`, and `zone`.
A valid non-empty response is treated as a complete live snapshot and switches
the API/UI to live mode. **Active** means membership in the latest valid complete
snapshot; it does not mean that a train is moving or that its timetable row is real.
Freshness is reported separately from that membership count.

Activation never borrows coordinates or telemetry from the DEMO simulator. Missing
optional speed/heading/delay values are emitted as `null`/unknown (and reserved
binary sentinels), not zero or on-time values. If `observed_at` is omitted, the
fetch time is retained for diagnostics but freshness is `unknown`; provide an
upstream timestamp for observation-level freshness. New train IDs are added with
explicitly unknown route metadata; the DEMO simulator goes on standby and cannot
overwrite feed positions. Empty or wholly invalid responses do not replace the
last good snapshot. History and analytics are source-filtered so DEMO observations
are not mixed into authorized-feed replay.

`BR3D_NTES_API_KEY`, when present, is sent as a Bearer token. Keep it in the
backend environment, not in Git or browser variables. `BR3D_FEED_TIMEOUT_SECONDS`
(default 8) bounds each request and `BR3D_FEED_MAX_RECORDS` (default 50000) bounds
a snapshot. Do not scrape undocumented NTES endpoints; use an authorized feed and
verify its payload contract before claiming a live all-India count. The
`/network/feed-stats` response keeps RailGrid/eRail reference totals separate from
`live_train_count`, `live_last_feed_at`, and `live_data_freshness`.

`/api/v1/meta` describes the data contract: DEMO/pending/live mode, authorized
full-snapshot identity and incrementality, the definition of `active`, freshness
thresholds, and resource limits. Operators can declare feed provenance with
`BR3D_FEED_SOURCE_NAME`, `BR3D_FEED_SCHEMA_VERSION`, `BR3D_FEED_LICENSE`, and
`BR3D_FEED_DATASET_DATE`. Unspecified values remain `null`; the application does
not invent a licence, dataset date, or provider schema version.

Do not put backend secrets in `NEXT_PUBLIC_*` variables; they would be exposed to browsers.

## Project layout

```text
backend/
  app/                 FastAPI routers, simulator, storage, auth, analytics
  migrations/          PostgreSQL/PostGIS expansion schema (not active by default)
  scripts/             Reference data and OSM import utilities
  tests/               Isolated backend tests
frontend/
  app/                 Next.js pages and layout
  components/          Dashboard, map, sidebar, details, accessibility fallback
  hooks/               REST polling and WebSocket reconnection
  lib/                 Browser API/types plus server-side proxy helpers
  server.ts            Custom Next + FastAPI proxy entrypoint
  tests/               Frontend unit and proxy contract tests
```

## Roadmap and status

The current implementation plan and phase exit criteria are maintained in
[`docs/IMPROVEMENT_ROADMAP.md`](docs/IMPROVEMENT_ROADMAP.md). Older design/audit documents
are historical context; this README describes the current runtime.

## Attribution

- Railway geometry: © OpenStreetMap contributors, ODbL, when OSM import is used.
- Reference station/timetable data: RailGrid India open dataset snapshot where imported.
- Train movement and telemetry in the default app are simulated demo data.
