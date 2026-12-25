# Bharat Rail 3D — National Railway Monitoring & Digital Twin

A real-time Indian railway monitoring dashboard: a CesiumJS 3D globe of India with railway
zones/divisions, major stations, route geometry, live-updating train markers over a binary
WebSocket stream, train/station detail panels, alerts, historical replay and national
statistics.

> **Data provenance:** the network dataset (17 zones, 45 divisions, 55 stations, 17 long-distance
> trains, schedules, alerts) is a **seeded demo dataset**. Train movement is generated locally by
> a telemetry simulator and recorded as **simulated observations**. This is **not** an NTES or
> Indian Railways live feed. Route geometry comes from **OpenStreetMap** (`© OpenStreetMap
> contributors`, ODbL) via the Overpass API; any leg that could not be matched falls back to a
> straight line and is labelled `schematic` / `mixed`.
>
> Design authority: [`BHARAT_RAIL_3D_DESIGN.md`](BHARAT_RAIL_3D_DESIGN.md).

## Architecture

| Layer | Implementation |
|---|---|
| Frontend | Next.js 16 (App Router), React 19, TypeScript, CesiumJS 1.148 served from `frontend/public/cesium` |
| Backend | FastAPI (Python 3.12), stdlib `sqlite3` (WAL), in-process telemetry hub, binary WebSocket stream |
| Database | SQLite for development (`backend/br3d_dev.db`). PostgreSQL/PostGIS SQL migrations live in `backend/migrations/` as the production target |
| Telemetry | 2-second simulator tick → 16-byte binary frames `[train:int32][lng*1e5:int32][lat*1e5:int32][heading*100:uint16][delay:uint16]` big-endian at `ws://127.0.0.1:8000/api/v1/stream` |
| Basemap | Esri World Imagery tiles + local `frontend/public/india.geojson` boundary overlay |

## Quickstart (Windows PowerShell)

Prerequisites: Python 3.12, Node.js 20+.

```powershell
# 1. Backend
cd backend
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000

# 2. Frontend (new terminal)
cd frontend
cmd /c npm install
cmd /c npm run dev
```

Open <http://localhost:3000>. API docs: <http://127.0.0.1:8000/docs>.

Environment overrides use the `BR3D_` prefix — see [`backend/.env.example`](backend/.env.example).

## Tests

```powershell
cd backend
python -m pytest -q
```

Tests use a temporary SQLite database via `BR3D_DB_PATH` and never touch `backend/br3d_dev.db`
or require the dev servers to be running.

Type-check the frontend:

```powershell
cd frontend
cmd /c "node node_modules\typescript\bin\tsc --noEmit"
```

## OSM track geometry import

`backend/scripts/import_osm_tracks.py` fetches railway track ways from the Overpass API for every
leg between consecutive stops, finds the shortest rail path along the fetched graph, stitches it
into per-train polylines, and stores them in the `route_geometry` table.

```powershell
cd backend
python scripts\import_osm_tracks.py --db br3d_dev.db            # fetch (uses cache when present)
python scripts\import_osm_tracks.py --offline                   # rebuild DB from cached legs only
python scripts\import_osm_tracks.py --force --train 12951       # refetch one train
```

Raw Overpass responses are cached under `backend/data/osm/`; a per-leg report is written to
`backend/data/osm_import_report.json`. Legs that fail to fetch or cannot be connected degrade to a
straight line and are labelled `mixed` / `schematic` in `/api/v1/routes` and `/api/v1/trains/{n}`.

## API surface

| Endpoint | Purpose |
|---|---|
| `GET /api/v1/health` (`/health`) | Service health, train count, data-freshness counts, provider status |
| `GET /api/v1/overview` | National command-centre statistics |
| `GET /api/v1/trains/` | List with search, category/zone/status/freshness filters, sorting |
| `GET /api/v1/trains/{number}` | Detail: stops, route polyline, trajectory, telemetry |
| `GET /api/v1/trains/historical/session?train_number=&minutes=` | Replay points (`basis: recorded` from the observation archive, else `reconstructed`) |
| `GET /api/v1/stations/`, `/api/v1/stations/{code}` | Station list/detail with upcoming trains and ETAs |
| `GET /api/v1/alerts/`, `POST /api/v1/alerts/`, `POST /api/v1/alerts/{id}/resolve` | Alerts with dedup + resolution |
| `GET /api/v1/zones`, `/api/v1/routes`, `/api/v1/analytics` | Zones with divisions, route geometry, national analytics |
| `WS /api/v1/stream` | Binary telemetry stream |

## Project structure

```
backend/
  app/
    main.py          FastAPI app, lifespan, WebSocket stream, health
    config.py        BR3D_-prefixed settings
    database.py      SQLite access (BR3D_DB_PATH override)
    seed_data.py     Schema + seeded reference dataset
    tracks.py        Pure geometry: simplification, arc-length positioning, OSM graph routing
    simulation.py    Telemetry hub, frame encoding, serializers
    ingestion.py     Observation archive, provider registry/health, history
    ratelimit.py     In-memory token-bucket limiter
    middleware.py    Timing/cache, security headers, rate-limit middleware
    routers/         trains, stations, alerts, network (overview/zones/routes/analytics)
  scripts/import_osm_tracks.py
  data/osm/          Cached Overpass responses
  migrations/        PostgreSQL + PostGIS schema (production target)
  tests/             pytest suite
frontend/
  app/               page.tsx, layout.tsx, globals.css, icon.svg
  components/        Sidebar, DetailPanel, Icons, map/CesiumGlobe.tsx
  hooks/             useRailData (REST polling), useTelemetry (binary WebSocket)
  lib/               api.ts, types.ts
  public/            cesium/ build, india.geojson, favicon.ico
```

## Blueprint status

| Phase | Status |
|---|---|
| 1 Foundation | Done for dev runtime (Next.js + FastAPI + SQLite; plain CSS theme instead of Tailwind; PostGIS migrations written but not run) |
| 2 Railway infrastructure | OSM track geometry import done; stations/zones/divisions seeded; no zone boundary polygons or map-settings panel yet |
| 3 Train data engine | Provider registry + health, observation archive, freshness, binary WS, rate limiting done; NTES ingestion not connected (endpoints unreachable, no feed configured; provider is disabled/unconfigured); cache is in-process |
| 4 3D train engine | Track-based positioning along OSM geometry done (with schematic fallback); GLTF train models, client-side interpolation and camera follow pending |
| 5 Dashboards | Train/station panels, search, journey stops done; speedometer animation and explicit arrivals/departures split pending |
| 6 National intelligence | Analytics API done; charts UI pending |
| 7 Advanced features | 30-minute replay (recorded simulated archive), alerts, mobile layout done; weather layer and 3D station views pending |
| 8 Testing & deployment | Backend pytest suite done; Docker images not verified (see gaps below) |

## Deployment status

- `Dockerfile` (backend) currently cannot build: it references `backend/app/production.py`
  (does not exist), relies on `gunicorn` which is not in `requirements.txt`, installs packages in a
  builder stage that the runtime stage does not copy, and its `HEALTHCHECK` uses `curl` which is
  not installed in `python:3.12-slim`.
- `frontend/Dockerfile.frontend` assumes `npm ci` with a lockfile matching `package.json`
  (including the `cesium` package, while the dev runtime serves Cesium from `public/cesium`).
- A working deployment setup is deferred to a later milestone.

## Attribution

- Railway geometry © OpenStreetMap contributors, Open Database Licence (ODbL), via Overpass API.
- Imagery: Esri World Imagery. CesiumJS © Cesium GS, Inc. Station coordinates and schedules are
  seeded reference data for demonstration only.
