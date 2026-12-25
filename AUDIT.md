# Repository audit — Bharat Rail 3D (Traintrack)

**Branch:** `arena/ce34b217-traintrack` @ `f404b96` · **Date:** 2026-12-25 · **Scope:** whole repo
(backend, frontend, data pipeline, tests, CI, Docker, docs).

**Verdict:** the project is in better shape than most demo prototypes: clear layering, honest
"DEMO / not an NTES feed" labelling, deterministic simulator, a binary frame codec that is
implemented *and tested on both sides*, isolated pytest runs, and an import script I was able to
run end-to-end against the real upstream dataset. Everything I checked builds, type-checks and
passes. There are **no** injection, secret-leak, or data-corruption defects.

The problems are concentrated in three areas: (1) the simulator's realism degrades badly within an
hour of uptime, (2) the storage/query layer does not actually hold up at the dataset scale the
README advertises (measured, not guessed), and (3) the "healthy" signal is unearned — the telemetry
loop can die silently. Details and evidence below.

---

## 1. Verification log (what I actually ran)

| Check | Command | Result |
|---|---|---|
| Backend tests | `cd backend && python -m pytest -q` | **24 passed**, 1.00 s |
| Frontend tests | `cd frontend && npm test` | **4 passed** (1 file) |
| Typecheck | `npm run typecheck` (`tsc --noEmit`) | **clean** |
| Production build | `npm run build` | **success**, 7 routes, 103 kB shared JS / 112 kB first load |
| Static analysis | `pyflakes app scripts tests` | 3 findings (see L1) |
| Data import | `python scripts/import_railgrid.py --data-dir … --db …` | **works**, 0.35 s |
| Runtime probes | TestClient benchmarks at 107 and at 9,744 stations | tables in §4 |

Import verification (against the live upstream tarball, `codeload.github.com/134shubhamyadav/railgrid-india`):

```json
{ "zones": 19, "divisions": 68,
  "stations_feed": { "total": 9915, "imported": 9742, "skipped_no_coords": 173 },
  "stations_in_db": 9744, "trains_feed": { "imported": 17551 } }
```

That reproduces the README's numbers exactly (9,915 codes / 9,742 geocoded / 9,744 in DB / 17,551
services / 19 zones / 68 divisions), including the 173 coordinate-less stations being skipped
rather than interpolated. The provenance claims in the README are **true**, which is rare and worth
saying.

---

## 2. Architecture (as built)

```
Next.js 15 / React 19 / TS            FastAPI (Py 3.12) + stdlib sqlite3 (WAL)
  app/{,train,station,zones,historical}    main.py  lifespan → seed → hub.load → simulator_loop
  components/Dashboard → Sidebar/Detail     routers/{trains,stations,alerts,network}
    + map/CesiumGlobe (562 lines)           simulation.py  TelemetryHub (in-process, single worker)
  hooks/useRailData (REST 5 s poll)         ingestion.py   observations, provider registry, auto-alerts
  hooks/useTelemetry (binary WS)            tracks.py      haversine, position_at, Dijkstra, hull
  lib/{api,types,telemetry,positions}       middleware.py  timing + security headers + token bucket
```

Data flow: `simulator_loop` ticks every 2 s → mutates in-memory `LiveTrain` objects → every 3rd
tick writes 111 observation rows + evaluates delay alerts → every tick broadcasts one 1,776-byte
binary message (111 × 16 B) to all WS subscribers. REST endpoints serialise the *same in-memory
hub*, so REST and WS can never disagree except by one tick. WS frames are 16 bytes big-endian
`[train:i32][lng*1e5:i32][lat*1e5:i32][heading*100:u16][delay:u16]`; `lib/telemetry.ts` decodes
exactly that and `tests/telemetry.test.ts` round-trips it. Good design; the codec is the project's
best-tested seam.

Deployment: one backend container, `--workers 1` **required** (hub is process-local) — correctly
documented in the Dockerfile and README. Postgres/PostGIS + Redis exist only as a `prod` compose
profile and a migration file; nothing in the runtime uses them.

---

## 3. Findings

Severity: **H** = fix before leaving a demo running unattended / before any "production-shaped"
use, **M** = real defect or scaling limit with a workaround, **L** = polish.

### H1 — Simulated delays saturate; the alert board floods

`backend/app/simulation.py:126-127`

```python
if lt.rng.random() < 0.18:                      # per tick, not per second
    lt.delay_minutes = max(-5, min(150, lt.delay_minutes + lt.rng.choice([-2,-1,1,2,3])))
```

The random walk fires once per **tick** with a positive-mean step (+0.6 min expected per event,
0.18 probability → +0.108 min/tick → ~+3.2 min of delay per minute of wall clock). Measured on a
seeded hub:

| simulated uptime | mean delay | max | trains ≥30 min ("delayed") |
|---|---|---|---|
| 0 h | 14.0 min | 35 | 18 / 111 |
| **1 h** | **138.9 min** | **150 (cap)** | **106 / 111** |
| 2 h | 142.5 min | 150 | 108 / 111 |
| 3 h | 140.4 min | 150 | 110 / 111 |

Consequences: after an hour the globe is essentially all-red, `on_time_pct` ≈ 4 %, and the
`auto-delay` rule (`ingestion.py:113`) creates one alert per train — I saw **114 active alerts for
111 trains** within a minute of runtime, and they never auto-resolve because the "<5 min" recovery
branch is unreachable once the fleet is pinned at the cap. It is also tick-rate dependent: running
`BR3D_TICK_SECONDS=0.05` produced 28 new alerts in **2 seconds**. A reviewer who leaves the demo
open over lunch sees a broken product.

*Fix:* scale the hazard with `dt` (`p = 1 - exp(-λ*dt)`, λ ≈ 0.09/s) or model delay as a
mean-reverting process in minutes (`d += θ(μ − d)dt + σ√dt·N(0,1)`, μ ≈ 8 min, θ ≈ 1/30 min⁻¹),
and make the recovery threshold relative (e.g. resolve at < 0.5 × creation threshold).

### H2 — The observation archive grows without bound

`backend/app/main.py:24-34`, `backend/app/ingestion.py:62`

111 rows every 6 s = **18.5 rows/s = 1.6 M rows/day ≈ 21 MB/day** (measured). Nothing prunes,
rolls up, or expires rows; `historical_session` only ever reads a ≤24 h window, so >99 % of the
archive will never be read again. WAL mode keeps reads fast for a while, but the file grows into
GBs, backups and `git`-adjacent chores get painful, and `VACUUM` becomes mandatory.

*Fix:* drop the retention decision into config (`BR3D_OBSERVATION_RETENTION_HOURS`, default 48) and
prune on a slow timer (`DELETE FROM observations WHERE observed_at < ?`, batched), or downsample to
1 row/minute beyond the first hour. Add a test that the pruner keeps the last N hours.

### H3 — Station list and analytics do not hold up at the advertised dataset scale

`backend/app/routers/stations.py:26-56`, `backend/app/routers/network.py:112-118`

Both endpoints `SELECT` *everything*, then filter, sort and paginate **in Python**; `analytics`
runs a correlated subquery per station (`SELECT COUNT(*) FROM train_stops WHERE ts.station_code = s.code`)
with no index on `train_stops.station_code` — `EXPLAIN QUERY PLAN` confirms `SCAN s` + `SCAN ts`
inside `CORRELATED SCALAR SUBQUERY`. With the real dataset imported (9,744 stations, 17,551 feed
trains), median of 3:

| endpoint | 107 stations (fresh clone) | 9,744 stations (real import) | payload |
|---|---|---|---|
| `GET /stations/?pageSize=10000` | 15 ms | **763 ms** | **1.89 MB** |
| `GET /stations/?pageSize=50&page=20` | 15 ms | **554 ms** | 9.7 KB |
| `GET /stations/?search=Delhi` | — | **505 ms** | 2.9 KB |
| `GET /analytics` | 12 ms | **445 ms** | 1.4 KB |
| `GET /zones` | 7 ms | 82 ms | 10 KB |
| `GET /overview` / `/trains/?pageSize=200` / `/routes` / `/alerts/` | 8–13 ms | 7–13 ms | — |

The dashboard does `Promise.all([overview, trains, alerts, routes, analytics, zones, stations…])`
**every 5 seconds** (`hooks/useRailData.ts:42`), so at real scale each poll costs ~0.55 s of CPU for
12 KB of useful JSON, and the one-off station fetch is 1.9 MB. Single-worker FastAPI means that CPU
is shared with the simulator loop.

*Fixes, in order of value:* (a) `CREATE INDEX idx_train_stops_station ON train_stops(station_code)`;
(b) replace the correlated subquery with `SELECT station_code, COUNT(*) … GROUP BY station_code`
(or a cached materialised view refreshed every 60 s); (c) do `WHERE/LIKE/ORDER BY/LIMIT/OFFSET` in
SQL instead of Python; (d) serve the station list from a cached JSON blob with `ETag`
(it is static reference data — the frontend even documents that assumption).

### H4 — `/health` reports "healthy" unconditionally; a dead simulator is invisible

`backend/app/main.py:24, 79`

```python
async def simulator_loop() -> None:
    while True:
        ...  # no try/except anywhere
        "status": "healthy",
```

Any exception inside the loop (`sqlite3.OperationalError: database is locked` under write
contention, disk full, a bad row) terminates the background task. The task's exception is never
retrieved, so nothing is logged; `/api/v1/health` still returns `status: "healthy"`, the provider
entry still says `healthy` (it only degrades when `last_tick_at is None`, false after the first
tick), and the Docker `HEALTHCHECK` therefore never fails. The only symptom is `data_freshness`
drifting to `stale` and `simulator.ticks` freezing — visible only if a human watches that number.

*Fix:* wrap the body in `try/except Exception` with `logger.exception`, keep `last_error` and
`last_tick_at` on the hub, and derive `status` from tick age (`> 3 × tick_seconds` → `"degraded"`;
`> 30 s` → `"unhealthy"`, HTTP 503 from a `/health/ready` variant). This is a 20-line change with
outsized value.

### H5 — One failing request blanks the whole dashboard poll

`frontend/hooks/useRailData.ts:42-56`

```ts
const [ov, tr, al, ro, an, zn, st, fs] = await Promise.all([...]);
...
} catch { if (alive.current) setConnected(false); }
```

`Promise.all` rejects on the *first* failure, and the `catch` discards every result: one 429 from
the rate limiter (or one slow `/analytics`), and the train list, alerts, routes and zones all stop
refreshing until the next tick, with the UI showing only `connected=false`. `api.feedStats()` is
the only call that guards itself with `.catch`.

*Fix:* `Promise.allSettled`, apply what arrived, and surface per-source status
(`{overview: true, analytics: false}`) instead of a single boolean.

### M1 — Selecting a train rebuilds the entire Cesium scene

`frontend/components/map/CesiumGlobe.tsx:352-431`

The rebuild signature ends with `"#" + (p.selectedTrain ?? "")` and is also in the effect deps
(`:431`), and the effect starts with `viewer.entities.removeAll()`. So a single click on a train
marker destroys and recreates *every* entity: 111 route polylines, 17 zone hulls, 111 markers, up
to 666 model boxes, and a fresh `PointPrimitiveCollection` of 9,744 station points. The only thing
that actually needs to change is the width/alpha of two polylines and one marker colour.

Separately, the render loop (`step`, `:229`) runs `requestAnimationFrame` permanently and, per
frame, updates every train position plus 5 orientation quaternions per modelled train (~666 entity
writes at 60 fps) — a continuous GPU/CPU bill even when nothing is moving on screen.

*Fix:* drop `selectedTrain` from the signature and restyle the two affected entities in a small
dedicated effect (`ent.polyline.width = …`); batch model boxes into a `Primitive`/`Model` per train
instead of N entities; consider `viewer.scene.requestRenderMode = true` + explicit
`requestRender()` after mutations.

### M2 — The rate limiter cannot work behind the proxy, and its map is unbounded

`backend/app/ratelimit.py`, `backend/app/middleware.py:19`

The browser only ever talks to Next.js (`next.config.mjs` rewrites `/api/v1/*`), so `request.client.host`
is the *proxy's* address for all users: the 600-token/10 rps bucket is shared by the whole
deployment, and one busy tab (or the 5 s poller with several tabs) can 429 everybody — including
the simulator's own health probes if they ever go through the proxy. `_buckets` is a plain dict with
no eviction, so it also grows per distinct client IP when the backend *is* exposed directly.

*Fix:* trust `X-Forwarded-For` (or the proxy-set `X-Real-IP`) when the peer is a known proxy, and
sweep idle buckets periodically (or use an LRU with a cap). Also rate-limit `/api/v1/stream`
connections (currently unlimited WS connections, no origin check, no ping/pong keepalive).

### M3 — `?page_size=` bypasses the documented cap

`backend/app/routers/trains.py:55-59` accepts a second, unvalidated alias:

```
GET /api/v1/trains/?page_size=100000  → 200, returns everything
GET /api/v1/trains/?page_size=0       → 200, {"trains": [], "pageSize": 0}
GET /api/v1/trains/?pageSize=100000   → 422 (correct)
```

Delete the alias (nothing in the repo uses it) or apply the same `Query(ge=1, le=500)`.

### M4 — ETA logic silently depends on route geometry length matching timetable distance

`backend/app/routers/stations.py:85-92` computes `reached`/`eta_minutes` by comparing
`LiveTrain.progress_km` (measured along `route_geometry`) against `train_stops.distance_km`
(timetable cumulative distance). For the seeded schematic geometry these agree (measured ratio
1.000–1.003 across all 111 trains), so the demo looks right. `scripts/import_osm_tracks.py` then
overwrites `route_geometry` with real OSM polylines, which are longer than great-circle schematic
segments — after that, every train's progress runs ahead of its timetable distances and ETAs /
"completed" flags skew silently. No test pins this invariant.

*Fix:* store a per-stop `route_km` (arc length along the stored polyline) at import/seed time and
compare against that, keeping `distance_km` for display; add a test that
`abs(total_km − max(stop_route_km)) < 1 %` for every train after either importer runs.

### M5 — Time formatting on a hard-coded date wraps at midnight; helper duplicated

`trains.py:19` and `stations.py:18` both define `_shift_time` / `_shift` against
`datetime(2026, 1, 1, …)`. A 22:00 departure with +180 min delay renders `01:00`, which reads as
*before* the scheduled time; nothing indicates the day rollover. Duplicate helper invites drift.

*Fix:* one shared helper returning both `time` and `day_offset`, or an ISO datetime; render
`+1d` in the UI.

### M6 — Docker/Compose drift and a 758 MB build context

- **No `.dockerignore` anywhere.** Measured working tree: `frontend/node_modules` 678 MB,
  `frontend/.next` 57 MB, `frontend/public/cesium` 23 MB. With compose's `context: frontend`, every
  `docker compose build` ships ~758 MB to the daemon (and the backend build, context `.`, would ship
  the dev `*.db` and `.git`). Add `.dockerignore` files (root: `**/node_modules`, `**/.next`,
  `**/public/cesium`, `*.db*`, `.git`).
- **Postgres version mismatch:** `docker-compose.yml` uses `postgis/postgis:15-3.4` while
  `backend/migrations/001_postgis.sql` header and `BHARAT_RAIL_3D_DESIGN.md` say PostgreSQL 16 +
  PostGIS 3.4.
- **`NEXT_PUBLIC_WS_URL` is set at runtime** in the frontend service, but `NEXT_PUBLIC_*` is inlined
  at build time — the value in compose has no effect on the browser bundle (the heuristic in
  `lib/api.ts:telemetryWsUrl()` is what actually runs). Either pass it as a build arg or delete the
  env line and document the heuristic.
- **Frontend runtime:** the runner stage copies `node_modules` wholesale (dev dependencies
  included, ~678 MB image layer), has no `HEALTHCHECK`, and `USER node` runs `next start` over
  files owned by root — image-optimizer/`.next/cache` writes may fail with EACCES (unverified here:
  no Docker in this sandbox, which the README also states).
- **Backend image installs test tooling:** `requirements.txt` mixes runtime and dev deps
  (`pytest`, `httpx`), so `pytest` ships into production.

### M7 — CI is thin where the risk is

`.github/workflows/ci.yml` runs pytest + typecheck + vitest + build — good baseline, no Docker
build, and:

- **No linting.** `pyflakes` already finds: `network.py:28` unused `delayed`;
  `stations.py:10` unused `train_item` import; `trains.py:5` unused `sqlite3`. No `ruff`/`eslint`
  config, no `pre-commit`, no `dependabot`.
- **No coverage signal** (backend ~ all routes hit, but nothing measures it) and no pinned
  dependencies — `requirements.txt` uses ranges and `package.json` uses `^`, so CI builds are not
  reproducible; no `pip-audit`/`npm audit`.
- **No concurrency group** (stale runs keep burning minutes), no pip cache, no scheduled smoke run.
- **Frontend coverage is a single 45-line file** (frame codec + position merge). Nothing exercises
  `useTelemetry` reconnect/backoff, `useRailData` polling/`allSettled` behaviour, `Dashboard`
  selection/merge logic, or `telemetryWsUrl()` host rewriting — i.e. every bug class in H5/M1/M2 is
  outside the test net.

### M8 — Documentation vs. reality (mostly honest, a few drifts)

| Claim | Reality |
|---|---|
| README quickstart ("open :3000") | Without `import_railgrid.py` the app shows **107 stations**, not the 9,744 the README headline advertises; the import step is documented only under `feed-stats`. Add one quickstart line. |
| "local `frontend/public/india.geojson` boundary overlay" | It is a **54-point hand-drawn polygon** (`"name": "India (coarse DEMO outline)"`), i.e. not a real boundary dataset. Fine as a demo, but the README should say "coarse schematic outline". |
| `feed-stats` snapshot counts | `scheduled_friday`/`active_scheduled_friday` (13,140 / 11,888) are **hardcoded constants**, returned next to genuinely queried values and, after import, under `available: true`. Recompute from `feed_trains.operating_days` or label them as static reference. |
| Project structure section | Omits `frontend/lib/telemetry.ts`, `lib/positions.ts`, `hooks/useDebouncedValue.ts`, `components/{Dashboard,Charts}.tsx`, `app/{train,station,zones,historical}`; lists `lib/` as "api.ts, types.ts" only. |
| "Phase 10 … deep-link routes" | The routes exist and preselect state, but the app never *writes* the URL when you select a train/station, so links cannot be copied from the UI; `/historical?train=` doesn't open replay. |
| `BR3D_HOST` / `BR3D_PORT` in `.env.example` | Dead — nothing in `app/` reads them (uvicorn CLI owns host/port). |

### L1 — Config, validation, and small correctness items

- `config.py` reads env in the **class body**, so `Settings` is frozen at import; any tool that
  imports `app.main` before setting env gets the old values (tests work around this by ordering
  `os.environ` before the import — fragile).
- Alert payloads have **no validation**: `severity` and `alert_type` are free text, so a typo
  (`"Hihg"`) silently pollutes filters and the dedup key. Use `Literal[...]` / enums.
- `/api/v1/alerts/` is **unpaginated**; it grows forever (see H1) and the dashboard loads it every
  5 s.
- `CORS allow_origins` defaults to `*` with `allow_methods/headers=["*"]`, and `X-Frame-Options:
  SAMEORIGIN` / `Cache-Control: no-store` are applied to API responses only. No CSP/HSTS. Acceptable
  for a demo; they should be deployment requirements in the README, along with "set
  `BR3D_WRITE_API_KEY`" (write endpoints are **open by default**).
- Weather proxy (`network.py:157`) has **no caching** — every panel open hits Open-Meteo — and
  returns the raw upstream exception text in the 502 body.
- `evaluate_auto_alerts` runs one `SELECT` **per train** every 6 s (111 queries/tick); a single
  `WHERE alert_type='auto-delay' AND status='active'` fetch and a set diff would do.
- `/zones` recomputes a convex hull per zone on every request (82 ms at 9.7k stations) — cheap to
  memoise (invalidated by station count).
- `tracks.position_at` recomputes `cumulative_lengths` per call: it is called once per train per
  tick plus per stop lookup; harmless today (measured `/trains/{n}` 4.5 ms), worth caching on the
  `LiveTrain` when routes grow.
- `lib/api.ts` requests `pageSize=10000` for stations — exactly the cap; if the roster grows past
  10k, the extra stations silently vanish from the globe (no paging loop, no `total` check).
- `ws` broadcast drops frames on a full queue **silently** (`simulation.py:151`) — acceptable, but
  worth a counter in `/health` so backpressure is observable.

---

## 4. Measured performance summary (median of 3, single worker, real import)

| endpoint | fresh clone (107 stations) | real RailGrid DB (9,744) | note |
|---|---|---|---|
| `/health` | 6.2 ms | 4.8 ms | |
| `/overview` | 8.1 ms | 6.8 ms | 111 trains from hub |
| `/trains/?pageSize=200` | 11.9 ms | 13.1 ms | 47 KB |
| `/routes` | 8.8 ms | 8.1 ms | 24 KB |
| `/analytics` | 11.6 ms | **444.5 ms** | correlated subquery, polled every 5 s |
| `/zones` | 7.2 ms | 82.2 ms | hull per zone per request |
| `/stations/?pageSize=10000` | 15.4 ms | **762.6 ms** | 1.89 MB, fetched on mount |
| `/stations/?page=20` | 15.0 ms | **554.5 ms** | Python-side pagination |
| `/stations/NDLS` | 8.8 ms | 7.6 ms | fine |
| `/trains/{n}`, `/historical/session` | 5.2 / 4.6 ms | 4.5 / 4.6 ms | index on (train_number, observed_at) works |

Startup (seed + hub load + geometry parse): **0.31 s**; imported DB size **3.7 MB**.

---

## 5. What is genuinely good (don't regress it)

- **Honesty as a feature.** The DEMO/NTES distinction is repeated in the README, `/health.mode`,
  `/overview.mode`, the UI legend, and even the seeded freight/MEMU train names. Weather refuses to
  fabricate data. Zone extents are labelled `station_hull_indicative`, "NOT an official boundary".
- **Zero string-interpolated SQL.** Every query is parameterised; the only f-string SQL is a
  placeholder list built from integers.
- **Test isolation done right:** `BR3D_DB_PATH` + `tempfile.mkdtemp()` before importing the app, so
  the suite never touches `br3d_dev.db` and needs no servers.
- **Deterministic simulator** (`random.Random(int(train_number)*7919 + i)`) — reproducible demos.
- **A cross-language contract test:** the 16-byte frame struct is asserted on both sides
  (`test_api.py` / `tests/telemetry.test.ts`), including partial-tail tolerance.
- **Real data pipeline that actually reconciles with the README** (verified end-to-end above),
  idempotent, and it prunes seed-only divisions rather than silently duplicating them.
- Clean layering: pure geometry in `tracks.py`, I/O in `routers/`, simulation separated from
  ingestion, and a single `train_item` serialiser that prevents REST/WS divergence.

---

## 6. Prioritised action plan

**Now (an hour, high leverage)**
1. H1 — make the delay walk time-based, and make recovery threshold relative.
2. H4 — guard `simulator_loop`, derive `/health` status from tick age.
3. H5 — `Promise.allSettled` in `useRailData`.
4. H3(a) — `CREATE INDEX idx_train_stops_station ON train_stops(station_code)`.
5. M3 — delete the `page_size` alias.
6. Add `.dockerignore` files (M6).

**Next (a day)**
7. H2 — observation retention job + config + test.
8. H3(b,c,d) — SQL-side filtering/pagination + `GROUP BY` station traffic + ETag-cached station list.
9. M1 — remove `selectedTrain` from the Cesium rebuild signature; restyle in place.
10. M2 — proxy-aware rate limiting with bucket eviction; WS connection cap + keepalive.
11. M5/M4 — shared time helper with day offset; per-stop `route_km` so OSM import can't skew ETAs.
12. M7 — add `ruff` + `eslint`, coverage upload, `pip-audit`, concurrency group, Docker build job,
    and 3–4 frontend tests (reconnect backoff, `allSettled` behaviour, `telemetryWsUrl`).

**Then**
13. M8 doc pass (quickstart import step, coarse outline disclosure, structure tree, dead env vars).
14. L1 batch: pydantic enums for alert fields, paginate `/alerts/`, cache `/zones` hulls, split
    dev/runtime requirements, weather caching.

Happy to implement any subset on this branch — items 1–6 are small, self-contained diffs that I can
land with tests in one pass.

---

## 7. Follow-up — "now" tier implemented (same branch)

All six quick-win items from §6 are landed, each with regression coverage.

| Item | Change | Before → after (measured) |
|---|---|---|
| **H1** delay drift | `simulation.py`: per-tick random walk replaced by an exact OU discretisation in wall-clock minutes (mean 8 min, σ≈8.5, 1/25 min⁻¹ reversion, rare incident jumps); `delay_minutes` kept as a float internally, rounded on output | mean delay after 1 h **138.9 → 10.7 min**, trains ≥30 min late **106/111 → 6/111**, stuck at the 150 cap **110 → 0** |
| **H1** alert flood | `ingestion.py`: hysteresis — create at ≥30 (critical ≥60), resolve below **12** instead of 5 | active auto-alerts for 111 trains **114 → 13**, no create/resolve flapping |
| **H4** supervision | `main.py`: `simulator_loop` catches/logs per-tick exceptions and keeps running; hub tracks `error_count`/`last_error`; `/health` derives `status` from tick age (`healthy`/`degraded`/`unhealthy`) and returns **503** when unhealthy; zero-duration first tick at startup | a stalled loop now fails the Docker healthcheck instead of reporting green forever |
| **H5** poll robustness | `lib/settled.ts` (+ `useRailData`): `Promise.all` → `Promise.allSettled`; partial results are applied, failed sources are named in `data.failed` and shown in the header as a warning chip | one 429 no longer blanks trains/alerts/routes/zones |
| **H3a** index | `database.py`: `idx_train_stops_station ON train_stops(station_code)` | `/analytics` **444.5 → 11.5 ms**, `/stations/?page=20` **554 → 72 ms**, `/stations/?pageSize=10000` **763 → 272 ms** (at the real 9,744-station scale) |
| **M3** param cap | `trains.py`: removed the unvalidated `?page_size=` alias | `?page_size=100000` no longer bypasses `le=500`; `?pageSize=100000` → 422 |
| **M6** build context | root + `frontend/.dockerignore` | client build context **758 MB → ~1.3 MB** |
| misc | removed 3 pyflakes findings (unused import/var) | `pyflakes app scripts tests` is clean |

Tests: backend **24 → 31** (`pytest -q`, 2.6 s) covering the delay model over a simulated hour,
tick-rate independence, loop survival after a raising tick, health degradation/503, the new index,
and the removed parameter. Frontend **4 → 7** (`vitest`), covering `settleAll`. `tsc --noEmit` and
`next build` still clean.

Deliberately **not** done in this pass (still open from §3): observation retention (H2), SQL-side
station filtering + materialised station traffic (H3 b–d), Cesium rebuild-on-select (M1),
proxy-aware rate limiting (M2), Docker/Compose drift and the frontend runtime image (M6), lint/
coverage/Docker jobs in CI (M7), and the remaining doc drifts (M8).

---

## 8. Follow-up — storage & scale tier implemented

Second batch from §6. Measured against the real 9,744-station / 17,551-service import.

| Item | Change | Before → after (9,744 stations) |
|---|---|---|
| **H3c** station list | `stations.py`: `WHERE`/`ORDER BY`/`LIMIT` now in SQL (with `LIKE … ESCAPE` so `%`/`_` stay literal); `trains_served` computed only for the returned page via one grouped `IN` query; new `stations(name)` index | page fetch **554 → 10.5 ms**, `?search=Delhi` **505 → 12 ms** (42×), `?zone=SR` **~550 → 8 ms** |
| **H3d** station traffic | `network.py`: correlated subquery per station replaced by one `GROUP BY` join, cached against a dataset fingerprint | `/analytics` **444 → 6.9 ms** |
| **H3d** zone extents | 19 convex hulls cached by fingerprint (invalidated when stations change) | `/zones` **82 → 6.5 ms** |
| **H3e** station payload | `/stations/` now returns `ETag` + `Cache-Control: public, max-age=30`; middleware only defaults to `no-store` when a handler didn't set a policy; the frontend station fetch uses the cache | revalidation **304 with 0 bytes**; the 1.9 MB catalog is no longer re-downloaded on reload |
| **H2** retention | `BR3D_OBSERVATION_RETENTION_HOURS` (default 24, `<=0` disables), `prune_observations()` batches deletes, loop sweeps every ~5 min (tick-rate independent), `observations(observed_at)` index, retention surfaced in `/health` | archive bounded instead of **+1.6 M rows/day forever**; a 3,552-row archive prunes in <10 ms; replay window (≤24 h) untouched |
| misc | `dataset_fingerprint()` helper (counts + name-length sum) drives both caches and ETags | correctness guard: fingerprint changes on any seed/re-import |

Tests: backend **31 → 38** — SQL filtering/pagination invariants (ordered catalog, page
disjointness, totals), LIKE-metacharacter escaping, ETag → 304, `station_traffic` equality with a
direct grouped query, zone-cache invalidation on dataset change, and retention pruning (keeps recent
rows, `<=0` disables). Frontend tests unchanged (7), `tsc --noEmit` clean, `pyflakes` clean.

### Bonus bug found while verifying the preview (deployment-breaking)

`GET /api/v1/stations/`, `/trains/`, `/alerts/` are called by the frontend **with** a trailing slash.
Next.js normalises proxied paths and strips it (`308 -> /api/v1/stations?…`), then FastAPI redirects
the slash-less form back with a **307 to an absolute internal URL**
(`location: http://127.0.0.1:8000/api/v1/stations/?…`). In a browser that redirect resolves against
*the user's own machine*, so the station/train/alert lists would fail in production (`next start`,
Docker, any hosted preview) while appearing fine under `npm run dev`. Fixed by serving the list
endpoints with **and** without the trailing slash (no redirect at all) and by using the canonical
slash-less URLs in `lib/api.ts`; covered by `test_list_endpoints_answer_with_and_without_trailing_slash`.

Still open from §3: Cesium full-scene rebuild on selection (M1), proxy-aware rate limiting (M2),
Docker/Compose drift + frontend runtime image (M6), CI lint/coverage/Docker jobs (M7), doc drifts
(M8). The full catalog fetch itself remains ~316 ms / 1.9 MB of JSON on a cold load (inherent to
serialising 9.7k rows; now amortised by the ETag) — trimming fields or adding a `fields=` projection
is the next lever if that matters.
