# Traintrack — "More Advanced, More Polished, Work‑Free" Plan

> Status of this document: **approved implementation scope; work in progress.**
> This is not a completion claim. The current branch contains the W1→W8 implementation
> pass and its remaining validation/audit work is tracked here and in the PR description.
> DEMO/NTES labels are mandatory; replay returns recorded observations only and never
> invents historical telemetry when recordings are missing.

---

## 0. Where the app actually stands right now

Grounded in the current branch (`arena/8b8ddb2b-traintrack`), not the older audit snapshot:

**Solid foundations (do not regress)**
- FastAPI + stdlib `sqlite3` (WAL), single in‑process `TelemetryHub`, deterministic OU delay model, binary 16‑byte WS frames (`[train:i32][lng*1e5:i32][lat*1e5:i32][heading*100:u16][delay:u16]`), cross‑language codec test.
- 2D canvas `IndiaVectorMap` (Cesium dropped): pan/zoom/pinch, LERP train animation, route polylines, station dots, indicative zone hulls, boundary, follow‑selected.
- Real reference network imported from RailGrid India (9,744 stations, 17,551 services, 19 zones, 68 divisions); moving fleet is the clearly‑labelled **DEMO** 111‑train simulator.
- Already‑landed hardening: H1 (OU delay, no more cap pile‑up), H2 (retention + prune), H4 (loop `try/except` + `/health` from tick age → 503), H5 (`Promise.allSettled`), H3a (index), M3 (param cap), M6 (`.dockerignore`).
- Tests: 31 backend pytest + frontend vitest; CI workflow; honest DEMO/NTES labelling throughout.

**Open gaps the audit flagged but the "now" tier did not finish**
- H3 b–d: station list still fetched/ paginated in Python; analytics recomputes station traffic per request; station list not ETag‑cached.
- M2: rate limiter shares one bucket behind the proxy; WS has no connection cap, origin check, or ping/pong.
- M4: ETA uses `distance_km` (timetable) vs `progress_km` (geometry); after a real OSM import these diverge silently (no `route_km` per stop).
- M5: time rendering still shifts against a hardcoded `2026-01-01` date; midnight rollover not shown.
- M7: no lint/coverage/Docker‑build CI jobs; deps unpinned; no chaos test.
- M8/L1: doc drifts (coarse outline disclosure, dead env vars, deep‑links not written by the UI), alert payloads unvalidated, `/alerts/` unpaginated, weather proxy uncached, no CSP/HSTS, write endpoints open by default.

---

## 1. Reframing the three goals

| Goal | What "done" looks like |
|---|---|
| **More advanced** | New *intelligence* the app doesn't have: anomaly detection, predictive ETA, congestion/heatmaps, configurable alert rules, time‑machine replay, network‑graph analytics, multi‑provider reconciliation. |
| **More polished** | UX/perf/visual: clustering, hover‑highlight, smooth empty/error/loading states, accessibility (a11y), i18n, theming, exportable ops reports, deep‑linkable/shareable state. |
| **Work‑free (robust)** | It never *surprises* an operator: no crashes, no silent data corruption, no memory/CPU cliffs, graceful degradation under bad data / network / scale, self‑healing supervision, and every documented claim true. |

The connective tissue is the **anomaly catalogue** (§2): "work‑free" = closing those holes; "advanced"/"polished" = building on top of a base that no longer leaks.

---

## 2. Anomaly & abnormality catalogue (the risk brain)

Each row: **abnormality → what visibly breaks → guard/mitigation.** This is the core of "what could go wrong."

### 2.1 Data / source layer
| Abnormality | Breaks | Guard |
|---|---|---|
| Station codes with no coordinates (173 today) | Plotted in the sea / at 0,0 | Already skipped at import; **also** guard at render (drop `!lat&&!lng` and out‑of‑India bbox). |
| OSM import places route points in water / outside India | Trains swim; green "OSM" line looks authoritative but wrong | Validate each imported vertex against India bbox + a sanity max‑segment‑length; demote offending legs to `mixed`/`schematic`. |
| Duplicate station codes across divisions | Map collisions, ambiguous selection | Enforce `UNIQUE(code)`; dedupe by (code, division) in import; surface count. |
| Route with <2 points or empty geometry | Polyline draw loop crashes / blank | Skip `<2` silently; `route_source` = `none`. |
| Vertices out of order (OSM way reversed) | Route drawn backwards; progress wrong | Orient geometry by matching first vertex to start station. |
| Very long routes (e.g. NDLS→Howrah) | Huge polyline, slow draw | Simplify (Douglas–Peucker) on import; cap vertex count. |

### 2.2 Simulator & delay model
| Abnormality | Breaks | Guard |
|---|---|---|
| Delay clamped at floor −5 / ceil 150 | Pile‑up at extremes; on‑time % pinned | Already bounded; **add** a small reflection so values don't stick at the wall (mean‑reversion already pulls away — verify empirically at 24h). |
| No "terminated/cancelled/diverted" states | Globe looks 100% alive forever; unrealistic | Add rare lifecycle events (terminate → re‑spawn as new trip) for realism + to exercise "train disappeared" paths. |
| No station dwell / acceleration | Speed constant; ETA too smooth; not believable | Model dwell at stops + accel/decel ramps (visual + ETA realism). |
| `progress_km ≥ total_km` wrap to 0 | Train teleports destination→origin on map | Intended loop behaviour, but **animate** the wrap (fade out / fade in) instead of a hard jump. |
| Two trains share a route | Perfect overlap; can't click either | Offset rendered markers slightly; both selectable. |
| RNG reseed on DB reload mid‑run | All trains jump to new positions | Only seed on cold start; persist `tick_count`/offsets across restarts (or accept + show "simulator restarted"). |

### 2.3 Process / lifecycle
| Abnormality | Breaks | Guard |
|---|---|---|
| `--workers 2` started | Two hubs, double ticks, double observations, `database is locked` | Hard‑fail fast if `workers>1` (or move hub to a dedicated singleton/lock). Document loudly. |
| Tick loop slows under CPU contention | Wall‑clock dt ≠ `tick_seconds` → delay model under/over‑advances vs real time | Drive the delay model off **measured** `now()-last_tick_at`, not the configured constant. |
| `/health` stays `degraded` 10–60s before `unhealthy` | Up to 60s of stale data before Docker restarts | Lower the unhealthy threshold (e.g. 3×tick + small slack) **or** add a `/health/ready` that 503s earlier. |
| Process restart loses in‑memory hub | `tick_count`, positions, alert state reset | Persist a lightweight snapshot (positions + delays) every N ticks → warm restart. |
| `record_observations` + feed poll in one `with connect()` | Slow 8s feed poll blocks the tick → health flaps | Move `poll_authorized_feed` to a separate task with its own timeout + circuit breaker. |

### 2.4 Live stream (WebSocket)
| Abnormality | Breaks | Guard |
|---|---|---|
| Client reconnect storm | Many subscribers; leak if disconnect not caught | Already `discard` in `finally`; **add** exponential backoff on client + cap concurrent WS connections. |
| `QueueFull` drops frames silently | Telemetry gaps with no signal | Already `pass`; **add** a `dropped_frames` counter to `/health`. |
| Frame length not a multiple of 16 | `decode` reads garbage | Assert `len%16==0` on client; ignore trailing bytes. |
| Train roster changes mid‑session | Client merge by number handles it, but counts shift | Fine — keep merge‑by‑number; show "fleet size changed". |
| No origin check / no ping‑pong | Hijacked sockets, dead connections linger | Origin allowlist + WS ping/pong keepalive (M2). |

### 2.5 Frontend rendering & state
| Abnormality | Breaks | Guard |
|---|---|---|
| rAF redraws **every frame even when idle** | Battery/CPU burn; 9.7k dots + 111 trains per frame | `requestRenderMode`‑style: redraw only on state/viewport change; settle LERP then stop. |
| LERP factor 0.12 never reaches target | Perpetual redraw | Snap when `Δ<epsilon`; stop loop. |
| Offscreen stations still iterated for draw | Wasted CPU at zoom‑out | Already culled in draw; **also** cull in hit‑test and label grid. |
| `pickNearest` radius 16px at zoom‑out | Ambiguous selection when trains overlap | Prefer station over train only when truly closer; show a "multiple nearby" chooser. |
| `useRailData` recomputes `zones`/`divisions` Sets every 5s | Micro‑jank | `useMemo` keyed on stable identity; compute once per stations load. |
| Switching to Alerts tab calls `refresh()` → reloads stations | Wasteful 1.9 MB fetch | Separate "refresh core" from "reload reference data". |
| WS down → trains freeze at last target | Looks alive but isn't | Render per‑train `stale` badge when `last_updated` age > threshold; show a "LIVE / STALE" banner. |

### 2.6 API & scale
| Abnormality | Breaks | Guard |
|---|---|---|
| `/alerts/` unpaginated, grows forever (H1 history) | 5s dashboard load gets heavier over time | Paginate + default `status=active` + `?since=`. |
| `LIKE '%Delhi%'` search scans all stations | Slows at 10× data | `idx` on `name`; consider FTS5; cap `pageSize`. |
| `feedStats` re‑fetched every 5s though static | Wasted calls | Fetch once; refresh only on manual action. |
| `lib/api.ts` requests `pageSize=10000` for stations | Roster >10k silently truncated | Loop pages using `total`, or server‑push a cached blob with `ETag`. |
| Analytics recomputes station traffic each poll | CPU on single worker | Materialised view refreshed every 60s; ETag. |

### 2.7 Auth & security
| Abnormality | Breaks | Guard |
|---|---|---|
| Write endpoints open by default | Anyone can POST/resolve alerts | Enforce `BR3D_WRITE_API_KEY` (or JWT) when set; document as required for any non‑demo deploy. |
| `CORS=*` + no CSP/HSTS | XSS/clickjacking surface | Deployment‑required CSP/HSTS; narrow CORS to known origins. |
| Empty `JWT_SECRET` default | If auth enforced, forgeable tokens | Refuse to start if `auth_enforced` and secret empty. |
| Alert `severity`/`alert_type` free text | Filter pollution ("Hihg") | Pydantic `Literal`/`Enum`; validate payload size. |
| No max body / rate on alert POST | Abuse | Reuse token‑bucket; cap payload bytes. |

### 2.8 Deployment & ops
| Abnormality | Breaks | Guard |
|---|---|---|
| SQLite + concurrent simulator writes + alert resolves | `database is locked` | WAL (have it) + bounded busy_timeout + single writer queue for sim writes. |
| Horizontal scale duplicates the hub | Divergent state | Document "single instance"; add a lock/leader election if scaling. |
| `.env` `BR3D_HOST/PORT` dead | Confusing | Remove or wire to uvicorn; document. |
| `NEXT_PUBLIC_WS_URL` set at runtime, inlined at build | No effect | Pass as build arg or delete + document heuristic. |
| Postgres version mismatch (compose 15 vs migration 16) | Surprise on `prod` profile | Align versions. |
| No DB migration path SQLite→Postgres | Stuck on SQLite | Alembic/versioned migrations; tested upgrade. |

### 2.9 Replay & history
| Abnormality | Breaks | Guard |
|---|---|---|
| `historical_session` has missing or sparse recordings | Fresh DB / just‑restarted sim could invent a plausible-looking history | Return real recorded points with `complete=false`, or `basis=unavailable` with no points; never reconstruct historical telemetry. |
| Retention prune + sim restart mixes old/new points | Jumpy replay | Tag observations with `sim_run_id`; replay filters to current run. |
| `minutes` up to 1440 with sparse recorded density | Replay looks complete when it is not | Return only real recordings, mark sparse sessions incomplete, and return `unavailable` when none exist. |
| Replay across multiple midnights | Time labels wrong | Use real ISO timestamps + day offset (ties to M5). |

### 2.10 UX / empty‑error / a11y
| Abnormality | Breaks | Guard |
|---|---|---|
| No trains (simulator dead) | Blank map, no message | "Telemetry unavailable — simulator not broadcasting" empty state. |
| WS/REST failing | Silent freeze | Already `failed[]` chip; **add** per‑source retry ETA + banner. |
| Deep‑links never written by UI | Can't share/copy a train view | Write `?train=`/`?station=`/`/historical?train=` on select; read on load (M8). |
| Mobile layout | Sidebar/panel overlap map | Test ≤420px; bottom‑sheet panels; collapsible sidebar. |
| Canvas not keyboard/AT navigable | Excludes users | List/table fallback view of trains+stations; ARIA live region for alerts. |
| No reduced‑motion respect | Vestibular issues | Honour `prefers-reduced-motion` (skip LERP/animations). |
| Color‑blind delay palette | Red/ocking unreadable | Add pattern/shape encoding + legend. |

### 2.11 Numerical / correctness
| Abnormality | Breaks | Guard |
|---|---|---|
| `progress_km` (geometry) vs `distance_km` (timetable) mismatch after OSM import (M4) | ETAs / "completed" flags skew | Store per‑stop `route_km` (arc length along stored polyline); compare against that; test invariant post‑import. |
| Midnight rollover of shifted times (M5) | 22:00+180m renders 01:00 "earlier" | Shared helper returning `time` + `day_offset`; render `+1d`. |
| Heading 359→0 discontinuity | Chevron visual snap at north | Acceptable (no LERP on heading); if smooth needed, shortest‑arc interpolation. |
| `int(train_number)` in frame encodes only numeric trains | Alphanumeric numbers break | Already assumed numeric; **validate** at seed/import; reject non‑numeric or hash to int32 safely. |
| Float `delay_minutes` rounded on output | Sub‑minute jitter in charts | Round consistently; document. |

### 2.12 Concurrency / async
| Abnormality | Breaks | Guard |
|---|---|---|
| `evaluate_auto_alerts` runs 1 SELECT/train every 6s | 111 queries/tick | Already bulk `SELECT` of active; keep it bulk; add index on `(alert_type,status,reference_id)`. |
| `prune_observations` unbounded DELETE | Locks WAL at GB scale | Batch `DELETE … LIMIT 5000` in a loop; run off the hot path. |
| Feed poll exception swallowed | Silent feed death | Already logged; add `failure_count`‑driven health + alert. |

### 2.13 External dependencies
| Abnormality | Breaks | Guard |
|---|---|---|
| Open‑Meteo: no cache, raw error in 502, rate limit, offline | Weather panel breaks; cost | Cache responses (TTL); return graceful "weather unavailable"; never fabricate. |
| OSM Overpass: rate‑limited, partial, timeouts | Import stalls | Respect rate; resume from cache; per‑leg report; graceful schematic fallback. |
| RailGrid upstream tarball schema drift | Import breaks / wrong counts | Pin snapshot version; validate expected columns; warn on mismatch. |

---

## 3. "Advanced" feature opportunities (ranked by leverage)

1. **Anomaly detection engine** (highest leverage, ties directly to §2). Detect: ghost trains (no movement), impossible speed (teleport), stuck‑at‑station‑too‑long, route deviation (position off polyline beyond tolerance), delay spike, data gap. Each becomes a typed, deduped, severity‑ranked alert. This is what makes the app *intelligent* and *self‑healing*.
2. **Predictive ETA & delay propagation.** Estimate arrival from current speed + remaining arc length + live delay; propagate downstream knock‑on delays at junctions. Show "predicted vs scheduled".
3. **Configurable alert rules.** Move thresholds (delay, speed, deviation) into user‑editable rules with persistence, instead of hardcoded constants.
4. **Congestion & delay heatmaps.** Per‑zone delay heat, per‑route congestion, station throughput — toggleable map layers.
5. **Network‑graph analytics.** Most‑delayed corridors, bottleneck stations, on‑time leaderboard, punctuality trend (rolling 24h).
6. **Time‑machine replay.** Scrub to any past timestamp within retention; side‑by‑side compare two trains.
7. **Multi‑provider reconciliation.** When an authorized feed is configured, cross‑check simulator vs feed, flag conflicts, show "consensus".
8. **Notification system.** Browser push / in‑app toast for alerts on watch‑listed trains.
9. **Exportable ops report.** CSV/JSON of trains, alerts, analytics; printable shift summary.
10. **Observability.** Structured logs, Prometheus metrics (`/metrics`), health sub‑endpoints, tracing.

## 4. "Polished" opportunities (ranked)

1. **Idle‑aware rendering + settle‑then‑stop** (kills the rAF‑always‑on CPU burn, §2.5).
2. **Empty / error / loading states** for every panel and the map (§2.10).
3. **Deep‑linkable, shareable state** (write URL on select; read on load) — also fixes M8.
4. **Marker clustering** at low zoom; hover‑highlight route + station; minimap; measure tool.
5. **Accessibility**: list/table fallback, ARIA live alerts, `prefers-reduced-motion`, keyboard nav, color‑blind palette.
6. **i18n** (Hindi / regional) + theming (light/dark/high‑contrast/print).
7. **Mobile‑first responsive** bottom‑sheet panels, collapsible sidebar, touch‑tuned controls.
8. **Detail‑panel richness**: speed & delay sparklines over the journey, dwell‑time bars, live telemetry graph.
9. **Search UX**: fuzzy search, saved searches, filter chips persisted in URL.
10. **Microcopy & honesty surfacing**: clearer "DEMO" framing, recorded-only replay labels, incomplete-history warnings, and data‑freshness badges.

## 5. "Work‑free" hardening roadmap (maps to §2)

- **A. Simulator truthfulness & lifecycle**: measured‑dt delay advance (§2.3), warm‑restart snapshot, single‑worker guard, feed‑poll off the hot path + circuit breaker, `/health/ready` earlier 503.
- **B. Stream resilience**: WS origin allowlist + ping/pong + connection cap, client exponential backoff, `dropped_frames` metric, 16‑byte frame assertion.
- **C. Query/scale hardening**: paginate `/alerts/`, SQL‑side station filter + `GROUP BY` traffic + ETag‑cached station blob, FTS/index search, `sim_run_id` tagging, batched prune, materialised analytics.
- **D. Correctness invariants**: per‑stop `route_km` (M4), shared time+day‑offset helper (M5), numeric‑train validation, OSM vertex validation/demotion.
- **E. Security baseline**: auth‑enforced secret check, validated alert payloads + size cap, CSP/HSTS deployment notes, narrow CORS, body/rate limits.
- **F. UX robustness**: idle render, per‑train stale badges, empty/error states, deep‑links, reduced‑motion, a11y fallback.
- **G. External‑dep hardening**: weather cache + graceful fail, OSM resume/cache, pinned RailGrid snapshot.
- **H. CI/deploy maturity**: add `ruff`+`eslint`, coverage upload, `pip-audit`/`npm audit`, Docker‑build job, pinned deps, chaos test (kill+restart simulator, verify recovery).

---

## 6. Proposed phased plan (waves)

| Wave | Theme | Items (from above) | Impact | Effort | Risk |
|---|---|---|---|---|---|
| **W1 — Truth & resilience** | Stop the simulator from lying / dying silently | §2.3 (measured‑dt, single‑worker guard, warm restart, feed‑poll offload+breaker, ready‑503), §2.4 (WS origin/pingpong/cap, backoff, dropped metric) | High | M | Low |
| **W2 — Correctness invariants** | Numbers you can trust | §2.11 (route_km M4, time+day M5), §2.1 (OSM vertex validation/demotion, dup codes), numeric‑train validation | High | M | Low |
| **W3 — Scale & API hardening** | Holds up at real + 10× data | §2.6 (paginate alerts, SQL filter+GROUP BY+ETag station blob, FTS, sim_run_id), §2.12 (batched prune, bulk alerts), §2.8 (SQLite lock busy_timeout, Postgres align) | High | M | Med |
| **W4 — Anomaly engine (advanced)** | The "intelligent" differentiator | §3.1 anomaly detection (ghost/teleport/stuck/deviation/gap), typed+deduped alerts, §2.10 stale badges | Highest | L | Med |
| **W5 — Predictive & analytics (advanced)** | Foresight | §3.2 predictive ETA, §3.5 network‑graph analytics, §3.4 heatmaps | High | L | Med |
| **W6 — Polish & a11y** | Feels finished | §4.1 idle render, §4.2/§4.3 empty/error/deep‑link, §4.5 a11y+reduced‑motion, §4.7 mobile, §4.6 detail sparklines | High | M | Low |
| **W7 — UX delights & i18n** | Delight | §4.4 clustering/hover/minimap, §4.8 search UX, §4.6 i18n+theming, §3.9 export | Med | M | Low |
| **W8 — Observability & CI maturity** | Sustainable | §3.10 metrics/logs, §2.7 security baseline, §H CI (lint/coverage/audit/Docker/chaos) | Med | M | Low |

W1–W3 are the "work‑free" core (close the holes). W4–W5 are the "advanced" differentiators. W6–W8 are "polish" + sustainability.

---

## 7. Recommended first build wave & open questions

If you say "code", I recommend starting with **W1 (Truth & resilience)** + **W2 (Correctness invariants)** as one coherent, high‑leverage, low‑risk pass — it makes the app honest and robust, which everything else builds on, and each item is independently testable.

**Open questions for you (answer whenever, no rush):**
1. **Scope**: full 8‑wave roadmap, or focus on one pillar (Advanced / Polished / Work‑free)?
2. **First wave**: agree on W1+W2, or do you want the "advanced" anomaly engine (W4) first for the wow factor?
3. **Data honesty**: keep strictly DEMO‑labelled, or do you want me to wire the *authorized‑feed* reconciliation path (W7/§3.7) so a real NTES‑style feed could plug in later?
4. **Scale target**: keep the 111‑train demo fleet, or also harden for the full 17,551‑service reference set being live‑tracked (drives W3 effort)?
5. **Any hard constraints** I should respect (e.g. must stay single‑container demo, no new heavy deps, keep plain CSS)?

I will not write app code until you tell me to.
