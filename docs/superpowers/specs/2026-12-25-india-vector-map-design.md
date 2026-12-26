# India-Only Vector Command-Center Map Design

**Date:** 2026-12-25
**Status:** Approved

## Intent & Why
Replace the 3D Earth globe (`CesiumGlobe.tsx`) and external imagery tiles (Esri/OSM) with a pure **India-only Command-Center Vector/Canvas Map** (`IndiaVectorMap.tsx`). The viewport shows *only India* (no Earth sphere, no surrounding countries, no external tile CORS/proxy failures, instant load).

## Goals & Non-Goals
- **Goals:**
  - Interactive pan & zoom (mouse wheel, drag, touch, `+` / `-` / `Reset India` controls) clamped to India (`lat 6.0–37.5`, `lng 68.0–97.5`).
  - Dark radar/command-center canvas rendering: India GeoJSON boundary (`/india.geojson`), optional indicative zone hulls, color-coded route polylines (`osm` lime, `mixed` yellow, `schematic` sky-blue), 107+ station dots with zoom-gated code labels, and 111+ smoothly LERP-animated directional train markers (orange = running, red = delayed ≥30m, yellow = selected).
  - Click-to-select train or station markers and camera follow-lock for the selected train.
  - Remove CesiumJS static copy (`copy-cesium.mjs` from `predev`/`prebuild`) to keep builds & Cloud Run deploys fast and lightweight.
- **Non-Goals:**
  - External tile servers (Esri World Imagery / OpenStreetMap).
  - 3D Earth globe, 3D extruded station blocks, or GLTF/box train models.

## Approach Chosen
Option 2 (**HTML5 Canvas + GeoJSON equirectangular-cos(22°) projection**) over Option 1 (Leaflet tiles) and Option 3 (Cesium `SCENE2D`), because it renders *only India* with zero external tile dependencies and minimal bundle size.

## Files Touched
- Create: `frontend/lib/indiaProjection.ts` (pure projection, hit-testing, and viewport clamp math)
- Create: `frontend/tests/indiaProjection.test.ts` (unit tests for projection, bounds clamp, hit-testing)
- Create: `frontend/components/map/IndiaVectorMap.tsx` (interactive Canvas map component)
- Modify: `frontend/components/Dashboard.tsx` (swap `CesiumGlobe` -> `IndiaVectorMap`, clean up `MapSettings`)
- Modify: `frontend/app/globals.css` (zoom/reset control button styles)
- Modify: `frontend/package.json` (remove `predev`/`prebuild` Cesium copy script)
- Delete: `frontend/components/map/CesiumGlobe.tsx` (replaced by `IndiaVectorMap.tsx`)
