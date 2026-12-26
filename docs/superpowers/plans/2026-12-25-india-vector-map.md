# India-Only Vector Map Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the CesiumJS 3D Earth globe with a pure India-only HTML5 Canvas vector command-center map.

**Architecture:** Extract pure geographic projection, viewport clamping, and marker hit-testing into `frontend/lib/indiaProjection.ts`, render all layers (India boundary, zone hulls, routes, stations, LERP-animated directional trains) on a high-DPI `<canvas>` in `frontend/components/map/IndiaVectorMap.tsx`, and wire it into `Dashboard.tsx` while removing the 23 MB Cesium copy step.

**Tech Stack:** Next.js 15, React 19, TypeScript, HTML5 Canvas 2D, Vitest.

**Spec:** `docs/superpowers/specs/2026-12-25-india-vector-map-design.md`

## Global Constraints
- Show **only India** (`lat 6.0–37.5`, `lng 68.0–97.5`); zero external tile servers (no Esri/OSM).
- Preserve all existing `Dashboard`, `Sidebar`, and `DetailPanel` interactions (train/station selection, replay position, camera follow-lock, layer toggles).
- `npm test`, `npm run typecheck`, and `npm run build` must all pass cleanly.

## Review Focus
- High-DPI (`window.devicePixelRatio`) canvas scaling so lines and labels stay sharp on Retina displays.
- Clamping pan/zoom so the user cannot drag India completely off-screen.
- Hit-testing priority: clicking an overlapping train marker and station dot prefers the train marker, and respects pixel radius tolerance.
- Empty/loading state before `/india.geojson` or `/api/v1/routes` finishes fetching.
- Follow-lock smoothly tracks the selected train without fighting manual zoom.

---

### Task 1: Pure India Projection & Hit-Testing (`indiaProjection.ts`)

**Files:**
- Create: `frontend/lib/indiaProjection.ts`
- Test: `frontend/tests/indiaProjection.test.ts`

**Interfaces:**
- Produces: `INDIA_BOUNDS`, `ViewportState`, `latLngToScreen(lat, lng, vp, width, height)`, `screenToLatLng(x, y, vp, width, height)`, `clampViewport(vp)`, `pickNearest(x, y, candidates, radiusPx)`.

- [ ] **Step 1: Write the failing test** in `frontend/tests/indiaProjection.test.ts` testing round-trip `latLngToScreen` -> `screenToLatLng`, `clampViewport` bounds, and `pickNearest`.
- [ ] **Step 2: Run test to verify it fails**: `npm test` in `frontend/`.
- [ ] **Step 3: Implement `frontend/lib/indiaProjection.ts`** using equirectangular projection scaled by `cos(22°)` centered on India (`lat 22.2`, `lng 82.8`).
- [ ] **Step 4: Run `npm test`** to verify all tests pass.
- [ ] **Step 5: Commit** `indiaProjection.ts` and its tests.

---

### Task 2: `IndiaVectorMap.tsx` Canvas Component

**Files:**
- Create: `frontend/components/map/IndiaVectorMap.tsx`
- Modify: `frontend/app/globals.css` (add `.map-zoom-controls` styling)

**Interfaces:**
- Consumes: `indiaProjection.ts` (`latLngToScreen`, `clampViewport`, `pickNearest`, `INDIA_BOUNDS`).
- Produces: Default export `IndiaVectorMap(p: Props)` and `export interface MapSettings` (`routes`, `stations`, `labels`, `boundary`, `zoneExtents`, `followSelected`).

- [ ] **Step 1: Create `frontend/components/map/IndiaVectorMap.tsx`** fetching `/india.geojson`, drawing radar grid, India silhouette fill + glowing cyan border, optional zone hulls, color-coded routes, station dots + zoom-gated labels, and LERP-animated directional train chevrons/markers with click hit-testing, wheel/drag/touch pan-zoom, `+`/`-`/`Reset` buttons, and follow-lock.
- [ ] **Step 2: Add `.map-zoom-controls` CSS** to `frontend/app/globals.css`.
- [ ] **Step 3: Run `npm run typecheck`** to verify zero TypeScript errors.
- [ ] **Step 4: Commit** `IndiaVectorMap.tsx` and `globals.css`.

---

### Task 3: Wire `Dashboard.tsx`, Remove Cesium Overhead & Verify

**Files:**
- Modify: `frontend/components/Dashboard.tsx`
- Modify: `frontend/package.json` (remove `predev`/`prebuild` `copy-cesium.mjs`)
- Delete: `frontend/components/map/CesiumGlobe.tsx`

- [ ] **Step 1: Update `frontend/components/Dashboard.tsx`** to dynamically import `IndiaVectorMap`, update `DEFAULT_SETTINGS` and the `Map settings` panel (remove `imagery`, `trainModels`, `station3d` controls), and update the footer attribution.
- [ ] **Step 2: Update `frontend/package.json`** to remove `predev`/`prebuild` Cesium copy hooks, and remove `frontend/components/map/CesiumGlobe.tsx`.
- [ ] **Step 3: Run `npm test && npm run typecheck && npm run build`** in `frontend/` and verify clean exit 0.
- [ ] **Step 4: Commit and deploy** to Cloud Run (`bharat-rail-3d`) + push to GitHub.
