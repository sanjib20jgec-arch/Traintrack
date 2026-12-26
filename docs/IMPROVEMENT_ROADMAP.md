# TrainTrack — Detailed Improvement & Execution Roadmap

**Status:** Phases 0–3 implemented and verified locally; Docker and remote GitHub Actions execution remain pending

**Date:** 2026-12-26

**Branch:** `arena/d43d4b35-traintrack`

**Base:** `0837a0546146c16845f229050ee746e146677fd2`

**Scope:** Current frontend, backend, data engine, API, testing, CI, Docker, deployment configuration, documentation, and product UX.

> This document supersedes conflicting roadmap/status claims for planning purposes. The code and verified test results are the source of truth. Existing documentation will be reconciled during Phase 0.

---

## 1. Executive recommendation

TrainTrack already has a substantial foundation: a Next.js/React frontend, a 2D canvas railway map, FastAPI, SQLite, a simulated telemetry hub, binary WebSocket streaming, train/station details, alerts, anomaly rules, predictive ETA helpers, replay, analytics, authentication helpers, metrics, tests, and CI.

The best next improvement is **not** another visual effect. The highest-value order is:

1. **Make one runtime the source of truth and make deployment work.**
2. **Remove vulnerable dependencies and establish security/reliability gates.**
3. **Prove data correctness and performance at the advertised dataset scale.**
4. **Polish the operator experience, accessibility, mobile layout, themes, and translations.**
5. **Add map exploration and operator workflows that save time.**
6. **Improve predictive intelligence without presenting estimates as official railway data.**
7. **Make the single-node deployment genuinely production-shaped and verify it end to end.**

A full multi-node PostgreSQL/PostGIS rewrite, a real NTES connection, and a 3D globe are treated as separate expansion work, not hidden inside the unattended core commitment.

---

## 2. Verified current state

### 2.1 Application capabilities already present

- Next.js 16, React 19, TypeScript, and a custom Node server.
- India-only 2D canvas map with pan, zoom, touch gestures, route/station layers, indicative zone hulls, delay heatmap, follow-selected, and reduced-motion handling.
- FastAPI backend with SQLite/WAL, schema migrations, seed data, and an in-process telemetry hub.
- Simulated train movement with mean-reverting delay behavior and warm-restart state.
- Binary 16-byte WebSocket telemetry frames and REST APIs.
- Train and station search/filtering, details, journey stops, arrivals/departures, and ETAs.
- Alert creation/resolution, configurable thresholds, deduplication, and hysteresis.
- Basic anomaly detection: teleport, ghost, stuck, deviation, delay spike, and data gap.
- Recorded-observation replay with an explicit `unavailable` result when history is missing.
- Analytics for delays, zones, categories, corridors, bottlenecks, freshness, and punctuality.
- Weather proxy framework, optional authorized-feed reconciliation, RBAC/API-key/JWT helpers, Prometheus metrics, health/readiness endpoints, Dockerfiles, and GitHub Actions.
- English, Hindi, and Bengali dictionaries, three themes, saved searches, deep links, CSV/JSON export, and a DOM accessibility fallback.

### 2.2 Initial baseline before remediation

| Check | Verified result |
|---|---|
| Backend tests | **49 passed** |
| Frontend tests | **19 passed across 3 files** |
| Frontend type-check | **Passed** |
| Next.js production build | **Passed** |
| Working tree after checks | **Clean before this roadmap was added** |
| Full `npm audit` | **6 findings: 2 critical, 2 high, 2 moderate** |
| Production-only `npm audit --omit=dev` | **3 findings: 0 critical, 2 high, 1 moderate** |

The critical findings are in the development/test dependency chain (`vitest`/`tinypool`). Production findings include the direct `ws` dependency and the `next`/`postcss` chain. These require deliberate upgrades and regression tests, not a blind forced audit fix.

### 2.3 Current execution status

| Phase | Status |
|---|---|
| 0 — Runtime/dependencies/deployment | Committed locally as `ec2ab36`; container execution was not available locally. |
| 1 — Security/observability/CI | Committed locally as `5574dd5`; GitHub Actions and Docker execution remain pending. |
| 2 — Representative data and bounded storage | Committed locally as `12e27eb`; backend verification passed. |
| 3 — UX, accessibility, themes, and localization | Implemented and verified locally; see `docs/PHASE3_VERIFICATION.md`. Physical screen-reader, Docker, and remote CI checks remain pending. |
| 4–7 | Not started; execution remains sequential. |

| Current local check | Verified result |
|---|---|
| Backend tests | **76 passed** (Python 3.11 locally); coverage was not rerun for this update |
| Backend Ruff | **Passed** |
| Frontend tests | **42 passed across 10 files** |
| Frontend lint / typecheck / production build | **Passed** |
| Phase 3 real-browser smoke | **Passed** for desktop/mobile flows, keyboard/focus behavior, print styles, and axe serious/critical checks; see `docs/PHASE3_VERIFICATION.md` |
| Full and production-only npm audits | **0 vulnerabilities each** |
| Production-mode security smoke | **Passed** for headers, fail-closed writes, CORS, and direct/proxied WebSocket origins |
| Docker build/start | **Not run:** Docker is unavailable in this environment |
| GitHub Actions workflow | **Added, not executed** |

---

## 3. Priority findings from the initial baseline

This table preserves the original audit context; it is not a claim that every row remains open.
Current execution status is recorded in §2.3, and later-phase findings remain tracked below.

| ID | Severity | Finding | Why it matters | Phase |
|---|---|---|---|---|
| F01 | Critical | There are two domain/runtime implementations: FastAPI and `frontend/lib/server/railEngine.ts`, with many Next route handlers importing the TypeScript engine. | REST, WebSocket, persistence, authentication, analytics, and alert behavior can diverge between local and deployed modes. | 0 |
| F02 | Critical | `frontend/Dockerfile.frontend` runs `tsx server.ts` but does not copy `server.ts` into the runner image. | The production frontend image is not a dependable start path. | 0 |
| F03 | High | Backend proxy configuration is split between build-time Next rewrites and runtime custom-server behavior. The verified current build has empty rewrite lists. | Compose can produce mixed REST/WebSocket behavior or an unused backend instead of one coherent application. | 0 |
| F04 | High | Dependency audit findings exist, including a direct `ws` production finding. | Known vulnerable components should not be carried into new feature work. | 0/1 |
| F05 | High | The standalone TypeScript engine reports open admin/demo authentication while FastAPI has RBAC helpers. | Security behavior depends on which runtime answers a request. | 0/1 |
| F06 | High | The Compose `prod` profile starts PostgreSQL/Redis, but the application runtime remains SQLite and does not configure those services. | The profile name implies capabilities that are not actually wired. | 0/7 |
| F07 | Medium | README and roadmap documents still describe Cesium/3D and different implementation/test states. | Operators cannot trust setup or feature documentation. | 0 |
| F08 | Medium | Many visible strings remain hard-coded despite the i18n provider; canvas colors do not consistently follow theme tokens. | Hindi/Bengali and light/high-contrast modes are only partially applied. | 3 |
| F09 | Medium | Large station data, repeated analytics work, canvas drawing, and DOM lists need scale measurements and budgets. | The app can degrade as reference data and operator usage grow. | 2/4 |
| F10 | Medium | Testing is strong at unit level but lacks end-to-end runtime-mode, container, accessibility, soak, and failure-injection coverage. | Integration regressions can pass CI unnoticed. | 1/7 |

---

## 4. Improvement brainstorm

### 4.1 Product identity and data truth

- Rename the product to match reality: it is currently a **2D vector map**, despite “3D” naming.
- Add a persistent provenance panel: reference data, simulator, authorized feed, weather, geometry source, snapshot, freshness, and estimate confidence.
- Distinguish scheduled, predicted, observed, and reconstructed values everywhere they appear.
- Add a data-quality view for missing coordinates, schematic geometry, stale observations, invalid train IDs, and provider conflicts.
- Keep the strong current rule: **never invent live railway data or missing history**.

### 4.2 Operator experience

- Simplify the crowded top bar into primary actions plus overflow menus.
- Add responsive sidebar/detail panels, mobile bottom sheets, and collapsible map controls.
- Add skeleton loading, empty states, retry actions, offline banners, and non-blocking toast feedback.
- Add train/station watchlists and a personalized “My trains” view.
- Add alert filtering by severity/type/age, acknowledge/resolve workflows, and an audit trail.
- Add optional browser notifications for watched trains, with explicit user permission.
- Add richer train details: speed/delay sparklines, dwell time, route progress, anomaly explanations, and ETA confidence.
- Add station arrival/departure filters, search, and clearer scheduled-versus-predicted times.
- Add date/time-range replay, playback speed, recorded-coverage indicators, and train comparison.
- Add CSV/JSON exports, printable shift summaries, and shareable filtered views.

### 4.3 Map and exploration

- Cluster trains/stations at low zoom and disambiguate overlapping markers.
- Add hover tooltips, route highlighting, station catchment/detail previews, and a minimap.
- Add a measure-distance tool and saved map layers/views.
- Put search, filters, selection, tab, and map state into shareable URLs.
- Use virtualized/paged station lists instead of truncating large result sets.
- Cache static canvas layers and cull offscreen geometry to reduce rendering work.
- Replace or clearly label the coarse India outline with a properly sourced boundary dataset.
- Consider a 3D globe only after the 2D product is stable; it is optional expansion, not a prerequisite.

### 4.4 Intelligence and analytics

- Improve anomaly rules to use elapsed time rather than tick counts.
- Add false-positive/false-negative tests for every anomaly type.
- Improve ETA using rolling observed speed, station dwell, recent punctuality, and confidence ranges.
- Model delay propagation along shared corridors without double-counting delay.
- Add corridor/junction bottleneck analysis and recorded trend comparisons.
- Add clearly labelled what-if simulation scenarios, such as a delayed train or station disruption.
- Provide an authorized-feed adapter with fixture-based contract tests; do not scrape undocumented services.
- Keep provider conflicts visible instead of silently merging incompatible sources.

### 4.5 Reliability, security, and operations

- Establish explicit local-demo versus production security modes.
- Ensure all write/admin operations enforce the same authorization policy in every runtime mode.
- Apply CSP, HSTS, frame protection, referrer policy, secure cookies where applicable, and narrow CORS in production.
- Harden WebSocket origins, message sizes, connection limits, keepalive, and backpressure.
- Add structured logs, request latency histograms, error rates, cache metrics, archive size, and stream health.
- Add backup/restore procedures, retention controls, and bounded memory/disk usage.
- Add linting, dependency auditing, contract tests, end-to-end tests, Docker smoke tests, load tests, and soak tests.
- Make health, readiness, and startup failure behavior consistent across processes and containers.

### 4.6 Later expansion ideas

These are valuable but intentionally outside the unattended core plan unless separately approved:

- Real PostgreSQL/PostGIS and Redis-backed multi-instance telemetry.
- Real authorized NTES/Indian Railways feed integration with credentials and contractual approval.
- A true 3D digital twin with sourced models.
- Progressive Web App/offline reference data.
- Additional languages and regional station-name search.
- Email/SMS/push notification providers.
- Multi-user workspaces, roles, and collaborative saved views.
- Natural-language train/station queries with deterministic, source-backed answers.

---

## 5. Execution defaults for unattended work

To avoid routine interruptions, the following decisions are pre-approved as the default plan:

1. **FastAPI is the sole domain/telemetry source of truth.** Next.js remains the UI and same-origin proxy/WebSocket tunnel. The duplicate TypeScript runtime will be removed or reduced to non-runtime test fixtures after parity checks.
2. **The 2D canvas remains the default map.** No expensive 3D rewrite is hidden in the core plan.
3. **Simulated data remains clearly labelled.** No fake live feed, history, weather, or official ETA is created.
4. **SQLite remains the default development/single-node store.** A full PostgreSQL/PostGIS migration is optional expansion work.
5. **No undocumented NTES scraping.** Real feed integration requires separate authorization and credentials.
6. **Dependency upgrades are tested individually.** Major framework/test-runner upgrades will not be forced blindly.
7. **Work stays on the current session branch.** Each phase receives its own commit and verification result.
8. **Routine implementation choices are made by the agent.** The agent will not pause to ask about variable names, file layout, tests, refactors, or ordinary trade-offs covered by this document.

---

## 6. Phase-by-phase execution plan

Relative effort: **S** = small, **M** = medium, **L** = large. These are engineering-effort estimates, not wall-clock promises.

### Phase 0 — Runtime truth, dependency safety, and deployment baseline

**Effort:** L · **Risk if skipped:** Critical

**Work**

1. Record the baseline test/build/audit results and create API/runtime contract tests.
2. Upgrade `ws` to a patched release; assess and test the `next`/`postcss` and `vitest`/`tinypool` upgrade paths without blind forced fixes.
3. Separate runtime and development Python dependencies and introduce reproducible locking/pinning.
4. Consolidate on FastAPI as the only runtime domain engine; remove the duplicate TypeScript execution path after compatibility checks.
5. Make backend URL/proxy configuration explicit and identical for REST and WebSocket traffic in local and container modes.
6. Repair the frontend image so the actual start script and all required files are present.
7. Add container startup smoke tests for both services and verify which engine serves each API.
8. Reconcile the README, environment example, Compose comments, and roadmap status with the real application.

**Exit criteria**

- One runtime serves each API response; no split REST/WebSocket state.
- Dependency audit findings are fixed or have a documented, tested remediation path.
- Both Docker images build and start; frontend health and backend readiness pass.
- Existing backend/frontend tests, type-check, and production build pass.
- Setup and architecture documentation matches the code.

### Phase 1 — Security, resilience, observability, and CI gates

**Effort:** M · **Risk:** Low after Phase 0

**Work**

- Define explicit demo and production modes; production writes/admin actions fail closed without valid authorization.
- Ensure browser code never receives backend secrets; design any operator login flow without exposing API keys.
- Apply production CORS, CSP, HSTS, frame, referrer, and permissions policies to frontend and API responses.
- Harden WebSocket origin checks, frame/message limits, connection caps, keepalive, timeouts, and dropped-frame metrics.
- Verify proxy-aware rate limiting and bounded limiter/cache state.
- Add structured logs and useful Prometheus metrics for latency, errors, subscribers, dropped frames, cache behavior, and storage growth.
- Add linting, coverage reporting, npm/pip auditing, CI concurrency/caching, and Docker build jobs.
- Add fault-injection tests for simulator failure, backend outage, WebSocket disconnect, malformed payloads, and rate limiting.

**Exit criteria**

- Authorization behavior is identical through every proxy/runtime path.
- Fault-injection tests demonstrate recovery and honest health statuses.
- CI runs tests, type-check, lint, build, audits, and container smoke checks.
- No known unaccepted critical/high production dependency finding remains.

### Phase 2 — Data correctness, query performance, and bounded storage

**Effort:** L · **Risk:** Medium because queries and migrations change

**Work**

- Benchmark representative APIs with the real imported reference dataset, not only the small seed.
- Move filtering, sorting, and pagination fully into SQL; optimize station traffic, analytics, zones, and alert queries.
- Add/verify indexes and cache invalidation for reference data, zones, weather, and analytics.
- Make station ETag caching effective and page large rosters instead of silently truncating them.
- Verify `route_km`, scheduled-distance, ETA, midnight/day-offset, numeric train ID, and geometry invariants.
- Validate imported coordinates and degrade invalid/schematic geometry honestly.
- Bound observation/alert retention with batched pruning, run identifiers, and storage metrics.
- Record performance budgets and regression benchmarks before later UI/map work.

**Exit criteria**

- Correctness invariants have automated tests.
- Large station pages remain bounded and representative API benchmarks meet the recorded budgets.
- Archive and alert storage remain bounded over a soak test.
- No synthetic history or ETA is introduced to make missing data look complete.

### Phase 3 — UX, accessibility, themes, and localization polish

**Effort:** M · **Risk:** Low

**Work**

- Simplify and responsively reorganize the top bar, sidebar, map controls, and detail panel.
- Add consistent loading, empty, error, stale, offline, and success states with retry/dismiss actions.
- Complete localization of hard-coded visible strings in English, Hindi, and Bengali.
- Make canvas and SVG colors follow light/dark/high-contrast theme tokens.
- Add keyboard tab navigation, logical focus movement, modal/panel focus handling, ARIA live regions, and accessible control names.
- Preserve the DOM alternative with virtualized/paged results and color-independent status indicators.
- Honor reduced motion across map animation, replay, and UI transitions.
- Test small mobile screens, touch interactions, print styles, and the accurate 2D product name/metadata.

**Exit criteria**

- Keyboard-only and screen-reader smoke tests pass.
- Automated accessibility checks report no serious/critical issues in core flows.
- Core workflows work at mobile and desktop sizes.
- No core visible string remains accidentally hard-coded in another language.

### Phase 4 — Map exploration and large-data interaction

**Effort:** M · **Risk:** Medium because rendering code is performance-sensitive

**Work**

- Add low-zoom clustering and overlap disambiguation.
- Add hover tooltips, selected route/station highlighting, minimap, and measure-distance controls.
- Persist filters/selection/map state into shareable URLs and saved views.
- Virtualize or paginate station/train DOM lists.
- Cache static map layers, use spatial culling/indexing, and avoid unnecessary redraws.
- Add a properly sourced/labeled boundary dataset or retain the explicit coarse-outline disclosure.
- Add performance tests for pan/zoom, selection, replay, and large station counts.

**Exit criteria**

- Map interactions remain responsive under the Phase 2 reference dataset.
- Large lists do not create unbounded DOM work.
- All new map controls have keyboard/accessibility alternatives.
- Geometry and zone extents remain honestly labelled.

### Phase 5 — Operator workflows, watchlists, replay, and reports

**Effort:** M · **Risk:** Low to medium

**Work**

- Add persistent train/station watchlists and a “My trains” operator view.
- Add alert severity/type/age filters, acknowledge/resolve actions, and an audit history.
- Add optional browser notifications for watched trains with explicit permission and graceful unsupported-browser behavior.
- Enrich train details with sparklines, dwell information, anomaly explanations, and ETA confidence.
- Enrich station details with arrival/departure filters and clearer scheduled/predicted/observed times.
- Add replay timeline controls, playback speed, recording-coverage warnings, and train comparison.
- Add filtered CSV/JSON exports, printable shift summaries, and shareable operator views.

**Exit criteria**

- A complete watch → alert → inspect → replay → export workflow works end to end.
- Notification permission denial never breaks the application.
- Reports contain provenance and estimate labels.
- Workflows have frontend and API tests.

### Phase 6 — Advanced intelligence and provider adapters

**Effort:** L · **Risk:** Medium; estimates require careful validation

**Work**

- Convert anomaly thresholds from tick-count-based behavior to elapsed-time behavior where appropriate.
- Add deterministic false-positive/false-negative tests for anomaly detection.
- Improve ETA with rolling observed speed, dwell, recent punctuality, and confidence intervals.
- Add corridor-level delay propagation without double-counting the current train’s delay.
- Add recorded trend comparisons and clearly labelled simulation scenarios.
- Build an authorized-feed adapter interface with fixture-based validation, timeouts, circuit breaking, and reconciliation tests.
- Keep simulator and authorized observations explicitly separated in UI and APIs.

**Exit criteria**

- Prediction and anomaly outputs include basis/confidence and are covered by deterministic tests.
- Feed fixtures cover valid, stale, malformed, duplicate, and conflicting observations.
- No real external feed is claimed without real authorization and a live verification step.

### Phase 7 — Single-node production hardening and final release validation

**Effort:** L · **Risk:** Medium

**Work**

- Make the default Compose deployment coherent; either wire optional services correctly or remove misleading profile claims.
- Use production-only frontend dependencies, correct runtime files, non-root users, persistent volumes, and working healthchecks.
- Add backup/restore documentation and a tested restore procedure for the chosen default store.
- Add end-to-end browser tests for core operator workflows in local and container modes.
- Run load, memory, disk-growth, reconnect, and extended simulator soak tests.
- Verify logs, metrics, alerts, rollback steps, environment variables, and startup failure behavior.
- Update all documentation, changelog/status records, and the final release checklist.

**Exit criteria**

- Clean checkout can be built, started, tested, and used without undocumented manual repairs.
- Backup/restore and failure-recovery procedures are verified.
- Final tests, type-check, lint, builds, audits, accessibility checks, and container smoke tests pass.
- Roadmap statuses reflect verified outcomes rather than intention.

---

## 7. Explicit optional expansion — not part of the unattended core promise

The following require a separate product decision and, in some cases, external credentials or infrastructure:

- **Phase 8A:** Real PostgreSQL/PostGIS, Redis pub/sub, leader election, and multi-instance telemetry.
- **Phase 8B:** Real authorized NTES/Indian Railways feed integration and live provider verification.
- **Phase 8C:** True 3D globe/models and sourced 3D assets.
- **Phase 8D:** PWA/offline mode, additional languages, external email/SMS/push providers, multi-user workspaces, or natural-language queries.

These will not be silently started or represented as complete during Phases 0–7.

---

## 8. “One signal” execution contract

When the user replies with **“Proceed with the full roadmap”**, the agent will:

1. Execute **Phases 0 through 7 in order** on the current branch.
2. Implement each phase, add regression tests, run its verification suite, fix ordinary failures, and record a phase commit/status.
3. Continue to the next phase automatically when that phase’s exit criteria pass.
4. Avoid routine questions and use the pre-approved defaults in section 5.
5. Produce a final report containing changed areas, test results, audit results, container verification, and any explicitly excluded external work.

### What the single signal does **not** authorize

- Pushing to a remote branch, opening a pull request, or deploying to a public/live environment.
- Deleting user data, dropping databases, or performing destructive production operations.
- Using real NTES credentials, scraping undocumented services, or claiming a live railway feed.
- Starting the optional Phase 8 expansion items.

A pause is therefore only necessary if new external authorization, credentials, data-destruction, or work outside this approved scope becomes necessary. Ordinary code, test, refactor, dependency, and documentation decisions do **not** require interruption.

---

## 9. Final definition of done

The core roadmap is complete when:

- Phases 0–7 have verified exit results, not merely checked boxes.
- One runtime architecture and one deployment path are documented and tested.
- Backend tests, frontend tests, type-checking, linting, production builds, dependency audits, accessibility checks, and container smoke tests pass.
- Core operator workflows work on desktop and mobile and have keyboard alternatives.
- Performance and storage soak tests meet the recorded budgets.
- Demo, reference, predicted, observed, and unavailable data are clearly distinguished.
- README and operational documentation match the implementation.
- Optional external expansions are listed separately rather than falsely marked complete.

---

## 10. Approval signal

To authorize Phases 0–7 without routine interruptions, reply exactly:

> **Proceed with the full roadmap**

To authorize only the immediate foundation instead, reply:

> **Start with Phase 0**
