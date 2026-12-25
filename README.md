# Bharat Rail 3D — National Railway Monitoring & Digital Twin

A real-time Indian railway monitoring dashboard: a CesiumJS 3D globe of India with railway
zones/divisions, major stations, route geometry, live-updating train markers over a binary
WebSocket stream, train/station detail panels, alerts, historical replay and national
statistics.

> **Data provenance:** the real reference network is imported from the open **RailGrid India**
> dataset (snapshot 2026.12.15): **9,915 station codes (9,742 geocoded), 17,551 train services
> (15,318 active; 11,888 active services scheduled on a Friday), 19 zones, 68 divisions** —
> see `GET /api/v1/network/feed-stats` and `backend/scripts/import_railgrid.py`. The moving
> trains on the globe are a **seeded DEMO simulator fleet (111 trains**, incl. clearly-labelled
> illustrative MEMU/freight demo services) with simulated telemetry — a sample, labelled in the
> UI; **not** a live NTES/Indian Railways feed. Train movement is generated locally by
> a telemetry simulator and recorded as **simulated observations**. This is **not** an NTES or
> Indian Railways live feed. Route geometry comes from **OpenStreetMap** (`© OpenStreetMap
> contributors`, ODbL) via the Overpass API; any leg that could not be matched falls back to a
> straight line and is labelled `schematic` / `mixed`.
>
> Design authority: [`BHARAT_RAIL_3D_DESIGN.md`](BHARAT_RAIL_3D_DESIGN.md).

## Architecture

| Layer | Implementation |
|---|---|
| Frontend | Next.js 15 (App Router), React 19, TypeScript, CesiumJS 1.148 copied to `frontend/public/cesium` by `scripts/copy-cesium.mjs` (predev/prebuild) |
| Backend | FastAPI (Python 3.12), stdlib `sqlite3` (WAL), in-process telemetry hub, binary WebSocket stream |
| Database | SQLite for development (`backend/br3d_dev.db`). PostgreSQL/PostGIS SQL migrations live in `backend/migrations/` as the production target |
| Telemetry | 2-second simulator tick → 16-byte binary frames `[train:int32][lng*1e5:int32][lat*1e5:int32][heading*100:uint16][delay:uint16]` big-endian at `ws://127.0.0.1:8000/api/v1/stream` |
| Basemap | Esri World Imagery tiles + local `frontend/public/india.geojson` boundary overlay |

## Quickstart

Prerequisites: Python 3.12 (3.11+ works), Node.js 20+.

```bash
# 1. Backend
cd backend
python -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000

# 2. Frontend (new terminal) — first run installs deps and copies Cesium into public/
cd frontend
npm install
npm run dev
```

Windows PowerShell instead of the venv activation above:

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
Notable ones: `BR3D_TICK_SECONDS` (simulator cadence, never changes simulated behaviour — the delay
model is wall-clock based), `BR3D_OBSERVATION_RETENTION_HOURS` (default 24; the simulated
observation archive is pruned in batches every ~5 min so it does not grow forever),
`BR3D_WRITE_API_KEY` (locks alert writes behind `X-API-Key`), `BR3D_WEATHER_ENABLED`.

## Tests

```powershell
cd backend
python -m pytest -q
```

Tests use a temporary SQLite database via `BR3D_DB_PATH` and never touch `backend/br3d_dev.db`
or require the dev servers to be running.

Frontend unit tests (vitest) cover the binary frame codec, REST/WS position merging and the
`allSettled` dashboard refresh; type-check with:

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
| `GET /api/v1/health` (`/health`) | Service health derived from the simulator's last tick age (`healthy` / `degraded` / `unhealthy`; 503 when unhealthy), train count, data-freshness counts, provider status, tick error counters |
| `GET /api/v1/overview` | National command-centre statistics |
| `GET /api/v1/trains/` | List with search, category/zone/status/freshness filters, sorting |
| `GET /api/v1/trains/{number}` | Detail: stops, route polyline, trajectory, telemetry |
| `GET /api/v1/trains/historical/session?train_number=&minutes=` | Replay points (`basis: recorded` from the observation archive, else `reconstructed`) |
| `GET /api/v1/stations/`, `/api/v1/stations/{code}` | Station list/detail with upcoming trains and ETAs (list is filtered/ordered/paged in SQL, `ETag` + 30 s `Cache-Control`, `trains_served` computed per page) |
| `GET /api/v1/alerts/`, `POST /api/v1/alerts/`, `POST /api/v1/alerts/{id}/resolve` | Alerts with dedup + resolution |
| `GET /api/v1/zones`, `/api/v1/routes`, `/api/v1/analytics` | Zones with divisions (hulls cached per dataset fingerprint), route geometry, national analytics (station traffic via one grouped query) |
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

Implemented phase-by-phase in this repo (DEMO runtime). Items that need an
external/licensed input are explicitly still pending rather than faked.

| Phase | Status |
|---|---|
| 1 Foundation | Done for dev runtime (Next.js 15 + FastAPI + SQLite; plain CSS theme instead of Tailwind; PostGIS migration `backend/migrations/001_postgis.sql` is the production target, not run against live PG here) |
| 2 Railway infrastructure | Done: real reference network imported from RailGrid India (snapshot 2026.12.15) — 19 zones, 68 divisions, 9,744 geocoded stations in DB (9,915 codes in feed; 173 without coordinates skipped, never interpolated), 17,551 train services as reference/timetable data (`feed_trains`; see `/network/feed-stats`); the moving fleet remains the seeded 111-train DEMO simulator — positions are simulated, never NTES; OSM import script done with schematic fallback (run `scripts/import_osm_tracks.py` with internet access to Overpass to replace schematic legs); indicative zone extents (station hulls) added in Phase 9 — official zone boundary polygons still pending an authoritative source |
| 3 Train data engine | Done for DEMO: provider registry + health, observation archive, freshness, binary WS, rate limiting; NTES ingestion not connected (no authorized feed configured; provider is disabled/unconfigured, scraping is out of scope per requirements); cache is in-process (Redis is the optional `prod` profile) |
| 4 3D train engine | Track-based positioning along route geometry (schematic until OSM import), client-side interpolation, heading and camera fly-to done; Phase 9 adds procedural 3D train models (loco + coaches, exaggerated scale, toggleable) — a sourced GLTF asset can replace them later |
| 5 Dashboards | Done: train panel with speedometer + journey stops, station panel with explicit arrivals/departures split and ETAs, search + zone/status filters |
| 6 National intelligence | Done: analytics API + charts UI (delay/zone/category distributions, station traffic, punctuality) |
| 7 Advanced features | Done: 30-minute replay (recorded simulated archive, reconstructed fallback), alerts with dedup/resolve, mobile layout, zoom-gated 3D station blocks (Phase 9); weather layer framework added in Phase 9 (Open-Meteo, disabled by default — enable with `BR3D_WEATHER_ENABLED=true`) |
| 8 Testing & deployment | Done: backend pytest suite (temp DB; 38 tests incl. geographic-accuracy, dataset-scale, delay-model, retention, station-query/ETag and RailGrid-import tests) + frontend vitest suite; Dockerfiles fixed (see below) but images not built/verified in the dev sandbox (no Docker there) |
| 9 Map/model upgrades + hardening | Done: map-settings panel (persisted in browser) with layer toggles + Esri/OSM basemap switch, indicative zone-extent hulls, procedural train models, 3D station blocks, weather endpoint/panel (never fabricates data), optional write-API key (`BR3D_WRITE_API_KEY` → `X-API-Key` on alert writes), GitHub Actions CI (`.github/workflows/ci.yml`) |
| 10 Code-only completion | Done: division filter (API `GET /stations/?division=` + sidebar stations-tab select, 300ms debounced search), continuous camera follow-lock for the selected train, category-specific procedural train models (rajdhani/shatabdi/duronto/express/freight specs via `/routes` category), auto-alert rules (simulator delay ≥30m creates deduped `[AUTO]` alert, auto-resolves below 5m), freshness chart in analytics, deep-link routes (`/train/[number]`, `/station/[code]`, `/zones`, `/historical?train=`), geographic-accuracy + geometry-performance backend tests and vitest frontend tests (frame codec, position merging) |

## Deployment status

- `Dockerfile` (backend): single-stage `python:3.12-slim`, installs `backend/requirements.txt`,
  runs uvicorn with **one worker** (the telemetry hub is in-process), healthcheck via stdlib
  `urllib` (no `curl` needed). DB persists in the `backend_data` volume. The healthcheck hits
  `/api/v1/health`, which returns 503 once the simulator's ticks go stale, so a stalled telemetry
  loop restarts the container instead of reporting green.
- `.dockerignore` (root + `frontend/`) keeps build contexts ~1 MB instead of shipping local
  `node_modules`/`.next`/`public/cesium` (previously ~758 MB per frontend build).
- `frontend/Dockerfile.frontend`: `npm ci` + `npm run build` (prebuild copies Cesium into
  `public/cesium`), served with `next start`; `NEXT_BACKEND_URL=http://backend:8000` makes the
  Next rewrites proxy `/api/v1/*` to the backend container.
- `docker-compose.yml`: default stack is backend + frontend (DEMO). PostgreSQL/PostGIS and
  Redis are the production target under the `prod` profile
  (`docker compose --profile prod up`) and are not wired into the DEMO runtime.

## Attribution

- Railway geometry © OpenStreetMap contributors, Open Database Licence (ODbL), via Overpass API.
- Imagery: Esri World Imagery. CesiumJS © Cesium GS, Inc. Station coordinates and schedules are
  seeded reference data for demonstration only.
