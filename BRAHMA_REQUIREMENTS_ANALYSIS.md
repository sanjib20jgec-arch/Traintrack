# Bharat Rail 3D - Requirements Analysis

> **Historical requirements note (2026-12-26):** 3D/Cesium and PostgreSQL were earlier target
> choices. Current runtime behavior and the approved execution sequence are defined by
> `README.md` and `docs/IMPROVEMENT_ROADMAP.md`; simulated data remains explicitly labelled DEMO.

## Project Vision
A real-time national Indian railway monitoring and digital twin platform combining:
- Interactive 3D geographical environment of India
- Railway infrastructure visualization (tracks, stations, zones, divisions)
- Live train tracking with 3D models following actual route geometry
- Station monitoring dashboards
- National command centre statistics
- Historical playback
- Alerts and intelligence
- Weather integration

## Key Constraints & Limitations

### Data Source Constraints
1. **No undocumented APIs** - must use authorized/licensed sources only
2. **No scraping** of protected services
3. **No fake/live data** - all must come from real sources
4. **Development simulation permitted only when clearly marked DEMO/SIMULATED**

### Technical Constraints
1. **CesiumJS** as primary geospatial engine
2. **Three.js** for 3D train models
3. **Next.js + React + TypeScript** frontend
4. **Python FastAPI** backend
5. **PostgreSQL + PostGIS** for spatial data
6. **Modular, incremental development** - cannot build everything at once

### Priority Features (from requirements)
1. 3D India map with correct geography
2. Railway infrastructure import (tracks, stations, zones)
3. Train data ingestion from authorized sources
4. 3D train models on track geometry
5. Train/station monitoring dashboards
6. National statistics from validated records
7. Search and filtering
8. Historical playback (where data exists)
9. Alert system
10. Weather layer (authorized provider)

## Unknowns Requiring Investigation
- Actual Indian Railways API availability and licensing
- OpenStreetMap railway dataset coverage of India
- GeoJSON/TopoJSON availability for Indian railway geometry
- 3D train model availability (GLTF/GLB)
- CesiumJS India base map accessibility
- PostGIS spatial index performance for national-scale data

## Immediate Next Steps
1. Investigate data source availability
2. Design database schema
3. Create project directory structure
4. Set up development environment
5. Begin with Phase 1 foundation