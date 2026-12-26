# Bharat Rail 3D - System Design Document

> **Historical design note (2026-12-26):** this document describes an earlier Cesium/3D and
> PostgreSQL target architecture. It is retained for context only. The current implementation
> uses a 2D canvas map and FastAPI + SQLite; see `README.md` and `docs/IMPROVEMENT_ROADMAP.md`.

## 1. Architecture Overview

### 1.1 Technology Stack
- **Frontend**: Next.js 14 (App Router), React 19, TypeScript, CesiumJS, Three.js, Tailwind CSS
- **Backend**: FastAPI (Python 3.12), asyncpg, Redis, httpx
- **Database**: PostgreSQL 16 + PostGIS 3.4
- **Cache**: Redis 7.2 (token bucket rate limiter)
- **3D Models**: GLTF/GLB train models
- **Data Format**: GeoJSON/TopoJSON for railway geometry, binary WebSocket for telemetry

### 1.2 System Diagram
```
┌─────────────────────────────────────────────────────────────────┐
│                        Frontend (Next.js)                       │
│  CesiumGLobe ─ TrackLayer ─ TrainModel ─ SearchBar ─ InfoPanel │
│       │                    │                │                 │
│       └──── WebSocket Binary Stream ──────────────────────────┘
└──────────────────────────┬──────────────────────────────────────┘
                           │ WebSocket / REST
┌──────────────────────────┴──────────────────────────────────────┐
│                     Backend (FastAPI)                            │
│  /trains  /stations  /stream (WS)                               │
│       │         │              │                                 │
│  CacheService  Broadcaster  IngestionWorker                     │
│       │         │              │                                 │
│       └──── Redis (pub/sub + token bucket) ──┘                  │
│                       │                                          │
│               NTES / Authorized API scraper                   │
│               with rate limiting, fallbacks, deduplication     │
└──────────────────────────┬──────────────────────────────────────┘
                           │
┌──────────────────────────┴──────────────────────────────────────┐
│              PostgreSQL 16 + PostGIS 3.4                        │
│  tables: stations, tracks, train_routes, train_current_states │
│           train_location_observations, railway_zones,           │
│           railway_divisions, data_providers, provider_health    │
└─────────────────────────────────────────────────────────────────┘
```

### 1.3 Data Flow
1. **Ingestion Worker**: Scrapes NTES API every 120s (configurable)
2. **Normalization**: Converts raw API response to internal schema
3. **Deduplication**: Filters duplicate/old observations based on freshness
4. **Caching**: Stores in Redis with 120s active / 30min inactive TTL
5. **PostgreSQL**: Persists to PostGIS tables with spatial indexes
6. **WebSocket Broadcast**: Binary 16-byte frames `[TrainID:4][Lng:4][Lat:4][Bearing:2][Delay:2]`
7. **CesiumJS**: Decodes frames and renders trains on track geometry

## 2. Database Schema (PostgreSQL + PostGIS)

### 2.1 Core Tables

#### 2.1.1 data_providers
```sql
CREATE TABLE data_providers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(100) NOT NULL,
    base_url TEXT,
    auth_type VARCHAR(50),
    auth_config JSONB,
    is_active BOOLEAN DEFAULT true,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);
```

#### 2.1.2 provider_health
```sql
CREATE TABLE provider_health (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id UUID REFERENCES data_providers(id),
    status VARCHAR(20) NOT NULL, -- 'healthy', 'degraded', 'unhealthy'
    last_successful_fetch TIMESTAMPTZ,
    last_failure TIMESTAMPTZ,
    failure_count INTEGER DEFAULT 0,
    success_count INTEGER DEFAULT 0,
    avg_response_time_ms INTEGER,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);
```

#### 2.1.3 railway_zones
```sql
CREATE TABLE railway_zones (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    code VARCHAR(10) UNIQUE,
    boundary_geom GEOMETRY(Polygon, 4326),
    created_at TIMESTAMPTZ DEFAULT now()
);
-- Index: CREATE INDEX idx_zones_geom ON railway_zones USING GIST (boundary_geom);
```

#### 2.1.4 railway_divisions
```sql
CREATE TABLE railway_divisions (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    zone_id INTEGER REFERENCES railway_zones(id),
    code VARCHAR(10),
    boundary_geom GEOMETRY(Polygon, 4326),
    created_at TIMESTAMPTZ DEFAULT now()
);
-- Index: CREATE INDEX idx_divisions_geom ON railway_divisions USING GIST (boundary_geom);
```

#### 2.1.5 stations
```sql
CREATE TABLE stations (
    id SERIAL PRIMARY KEY,
    code VARCHAR(10) UNIQUE NOT NULL,
    name VARCHAR(200) NOT NULL,
    zone_id INTEGER REFERENCES railway_zones(id),
    division_id INTEGER REFERENCES railway_divisions(id),
    latitude DOUBLE PRECISION NOT NULL,
    longitude DOUBLE PRECISION NOT NULL,
    geom GEOMETRY(Point, 4326),
    platform_count INTEGER,
    type VARCHAR(50), -- 'major', 'minor', 'halt', 'junction'
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);
-- Index: CREATE INDEX idx_stations_geom ON stations USING GIST (geom);
-- Index: CREATE idx_stations_code ON stations(code);
```

#### 2.1.6 train_routes
```sql
CREATE TABLE train_routes (
    id SERIAL PRIMARY KEY,
    train_number VARCHAR(10) NOT NULL,
    train_name VARCHAR(200),
    category VARCHAR(50),
    origin_station_code VARCHAR(10),
    destination_station_code VARCHAR(10),
    status VARCHAR(20) DEFAULT 'active',
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);
-- Index: CREATE idx_routes_train ON train_routes(train_number);
```

#### 2.1.7 train_route_segments
```sql
CREATE TABLE train_route_segments (
    id SERIAL PRIMARY KEY,
    route_id INTEGER REFERENCES train_routes(id),
    station_code VARCHAR(10) NOT NULL,
    sequence INTEGER NOT NULL,
    arrival_time TIME,
    departure_time TIME,
--  distance_km DOUBLE PRECISION,
--  day_of_operation INTEGER, -- bitmask
    geom GEOMETRY(Linestring, 4326), -- track segment geometry
    created_at TIMESTAMPTZ DEFAULT now()
);
-- Index: CREATE idx_segments_route ON train_route_segments(route_id, sequence);
-- Index: CREATE idx_segments_geom ON train_route_segments USING GIST (geom);
```

#### 2.1.8 train_schedules
```sql
CREATE TABLE train_schedules (
    id SERIAL PRIMARY KEY,
    train_id INTEGER REFERENCES train_routes(id),
    station_code VARCHAR(10) NOT NULL,
    scheduled_arrival TIME,
    scheduled_departure TIME,
    actual_arrival TIME,
    actual_departure TIME,
    day_of_week INTEGER, -- 0-6
    platform_number INTEGER,
    halt_duration INTEGER, -- minutes
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);
-- Index: CREATE idx_schedule_train ON train_schedules(train_id);
-- Index: CREATE idx_schedule_station ON train_schedules(station_code);
```

#### 2.1.9 train_current_states
```sql
CREATE TABLE train_current_states (
    id SERIAL PRIMARY KEY,
    train_number VARCHAR(10) NOT NULL,
    last_observed_latitude DOUBLE PRECISION NOT NULL,
    last_observed_longitude DOUBLE PRECISION NOT NULL,
    last_observed_timestamp TIMESTAMPTZ NOT NULL,
    current_speed_kmh DOUBLE PRECISION,
    current_heading DOUBLE PRECISION, -- degrees true north
    data_freshness VARCHAR(20), -- 'fresh', 'aging', 'stale', 'unknown'
    source_provider VARCHAR(100),
    accuracy_meters DOUBLE PRECISION,
    route_progress DOUBLE PRECISION, -- 0.0 to 1.0 along route
    heading_direction VARCHAR(10), -- 'forward', 'reverse'
    last_updated TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT unique_train_current UNIQUE (train_number)
);
-- Index: CREATE idx_current_train ON train_current_states(train_number);
-- Index: CREATE idx_current_geom ON train_current_states USING GIST (ST_SetSRID(ST_MakePoint(longitude, latitude), 4326));
```

#### 2.1.10 train_location_observations
```sql
CREATE TABLE train_location_observations (
    id SERIAL PRIMARY KEY,
    train_number VARCHAR(10) NOT NULL,
    observed_latitude DOUBLE PRECISION NOT NULL,
    observed_longitude DOUBLE PRECISION NOT NULL,
    observed_speed_kmh DOUBLE PRECISION,
    observed_heading DOUBLE PRECISION,
    observed_timestamp TIMESTAMPTZ NOT NULL,
    retrieved_timestamp TIMESTAMPTZ NOT NULL,
    source_provider VARCHAR(100) NOT NULL,
    data_quality VARCHAR(20), -- 'verified', 'unverified', 'simulated'
    accuracy_meters DOUBLE PRECISION
);
-- Index: CREATE idx_observations_train ON train_location_observations(train_number);
-- Index: CREATE idx_observations_ts ON train_location_observations(observed_timestamp);
-- Index: CREATE idx_observations_geom ON train_location_observations USING GIST (ST_SetSRID(ST_MakePoint(observed_longitude, observed_latitude), 4326));
```

#### 2.1.11 railway_alerts
```sql
CREATE TABLE railway_alerts (
    id SERIAL PRIMARY KEY,
    reference_id VARCHAR(50) NOT NULL, -- train_number or station_code
    reference_type VARCHAR(20), -- 'train' or 'station'
    alert_type VARCHAR(50) NOT NULL, -- 'delay', 'halt', 'deviation', etc.
    severity VARCHAR(20) DEFAULT 'medium', -- 'low', 'medium', 'high', 'critical'
    title VARCHAR(300) NOT NULL,
    description TEXT,
    evidence JSONB, -- supporting data
    status VARCHAR(20) DEFAULT 'active', -- 'active', 'resolved'
    created_at TIMESTAMPTZ DEFAULT now(),
    resolved_at TIMESTAMPTZ,
    CONSTRAINT unique_active_alert UNIQUE (reference_type, reference_id, alert_type)
);
-- Index: CREATE idx_alerts_status ON railway_alerts(status);
-- Index: CREATE idx_alerts_created ON railway_alerts(created_at);
```

## 3. API Contracts

### 3.1 Backend REST APIs (FastAPI)

#### 3.1.1 GET /api/v1/health
```json
{
  "status": "healthy",
  "timestamp": "2026-12-25T10:30:00Z",
  "data_freshness": {
    "fresh_trains": 45,
    "aging_trains": 12,
    "stale_trains": 3
  }
}
```

#### 3.1.2 GET /api/v1/trains/
List trains with pagination and filters
```json
{
  "trains": [
    {
      "train_number": "12345",
      "train_name": "Rajdhani Express",
      "category": "rajdhani",
      "current_location": {"lat": 28.6139, "lng": 77.2090},
      "data_freshness": "fresh",
      "route_progress": 0.45
    }
  ],
  "total": 124,
  "page": 1,
  "pageSize": 50
}
```

#### 3.1.3 GET /api/v1/trains/{train_number}
Get detailed train information
```json
{
  "train_number": "12345",
  "train_name": "Rajdhani Express",
  "category": "rajdhani",
  "origin": "DELHI",
  "destination": "MUMBAI",
  "current_state": {
    "location": {"lat": 28.6139, "lng": 77.2090},
    "speed": 85,
    "heading": 270,
    "freshness": "fresh",
    "last_observed": "2026-12-25T10:28:00Z"
  },
  "schedule": [...],
  "route_progress": 0.45,
  "delay_minutes": 5
}
```

#### 3.1.4 GET /api/v1/stations/
List stations with pagination
```json
{
  "stations": [
    {
      "code": "NDLS",
      "name": "New Delhi",
      "latitude": 28.6448,
      "longitude": 77.2167,
      "zone": "Northern Railway",
      "arriving_trains": 3,
      "departing_trains": 5
    }
  ],
  "total": 7300,
  "page": 1,
  "pageSize": 50
}
```

#### 3.1.5 GET /api/v1/stations/{code}
Get station details with arrivals/departures
```json
{
  "code": "NDLS",
  "name": "New Delhi",
  "zone": "Northern Railway",
  "coordinates": {"lat": 28.6448, "lng": 77.2167},
  "arriving_trains": [...],
  "departing_trains": [...],
  "next_arrivals": [...],
  "next_departures": [...]
}
```

#### 3.1.6 GET /api/v1/alerts
List active alerts with optional filters
```json
{
  "alerts": [
    {
      "id": "alert-123",
      "reference_type": "train",
      "reference_id": "12345",
      "alert_type": "delay",
      "severity": "high",
      "title": "Rajdhani Express running 30 min late",
      "status": "active",
      "created_at": "2026-12-25T10:15:00Z"
    }
  ],
  "total": 8,
  "active": 8
}
```

#### 3.1.7 WS /api/v1/stream
Binary WebSocket stream with 16-byte frames

### 3.2 WebSocket Binary Protocol
Frame format: `[TrainID:4 bytes big-endian][Lng:4 bytes][Lat:4 bytes][Bearing:2 bytes][Delay:2 bytes]`

- TrainID: Train number encoded as 4-byte big-endian integer (or hash lookup)
- Lng: Longitude in degrees × 100,000 (4 bytes, big-endian)
- Lat: Latitude in degrees × 100,000 (4 bytes, big-endian)  
- Bearing: Heading in degrees × 100 (2 bytes, big-endian)
- Delay: Delay in minutes (2 bytes, big-endian)

Max values: longitude ±18000000, latitude ±9000000, bearing ±35999, delay ±65535

### 3.3 Frontend APIs (Next.js)

#### 3.3.1 GET /api/bharat-rail/tiles/:z/:x/:y
Vector tile endpoint for CesiumJS base layers

#### 3.3.2 GET /api/bharat-rail/search
Global search endpoint
```json
{
  "query": "12345",
  "type": "train|station|zone|division",
  "results": [...]
}
```

## 4. Frontend Architecture (Next.js + CesiumJS)

### 4.1 Page Structure
- `/` - Main application with Cesium globe
- `/train/[number]` - Train monitoring dashboard
- `/station/[code]` - Station information dashboard
- `/zones` - Railway zones overview
- `/historical` - Historical playback

### 4.2 CesiumJS Configuration
- WGS84 coordinate system
- Indian base map (through custom tile server or Cesium ion)
- Track geometry as GeoJSON layers
- Train models as GLTF with Three.js integration
- Collision detection for pick testing

### 4.3 State Management (Zustand)
- Train store: active trains, selected train, WebSocket connection
- Map store: camera state, zoom level, visible entities
- Alert store: active alerts, acknowledgment state
- Search store: query, debounced results, filters

### 4.4 Key Components
- `CesiumGlobe` - Base globe with India territory
- `TrackLayer` - Render railway segments with glowing effect
- `TrainModel` - 3D train GLTF model with route progress
- `StationVisualizer` - 3D station representation
- `InfoPanel` - Right-side contextual information
- `SearchBar` - Global search with debounce
- `BottomBar` - National statistics monitoring

## 5. phased Implementation Plan

### Phase 1 - Foundation (Weeks 1-3)
- [ ] Project structure setup (Next.js + FastAPI + PostGIS)
- [ ] CesiumJS India globe with basic geography
- [ ] Tailwind CSS design system (dark navy/charcoal theme)
- [ ] Top navigation bar, left sidebar, right panel, bottom bar
- [ ] Database schema migration scripts
- [ ] Basic data provider interface

**Deliverable**: Working 3D India map application with navigation

### Phase 2 - Railway Infrastructure (Weeks 4-6)
- [ ] Import OpenStreetMap Indian railway geometry
- [ ] Import station data from OSM/NTES
- [ ] Railway zones and divisions visualization
- [ ] Track segment rendering with level-of-detail
- [ ] Geographic search by station/zone/division
- [ ] Map settings panel

**Deliverable**: Interactive Indian railway infrastructure map

### Phase 3 - Train Data Engine (Weeks 7-9)
- [ ] NTES API scraper with rate limiting
- [ ] Data normalization and freshness tracking
- [ ] Redis cache implementation
- [ ] WebSocket binary stream implementation
- [ ] Train current states table maintenance
- [ ] Location observations persistence

**Deliverable**: Working train data ingestion and monitoring backend

### Phase 4 - 3D Train Engine (Weeks 10-12)
- [ ] GLTF train model creation (passenger, express, freight)
- [ ] Route matching engine (associate train with track geometry)
- [ ] Track-based positioning (not straight-line)
- [ ] Smooth interpolation (LERP) between observations
- [ ] Heading calculation and rotation
- [ ] Camera follow functionality

**Deliverable**: Realistic 3D train movement on railway tracks

### Phase 5 - Train & Station Dashboards (Weeks 13-15)
- [ ] Train information panels with live telemetry
- [ ] Journey progress timeline with scheduled/actual times
- [ ] Professional speedometer animation
- [ ] Station information dashboard
- [ ] Arrivals and departures panel
- [ ] Train search with debounce

**Deliverable**: Complete train and station monitoring

### Phase 6 - National Intelligence (Weeks 16-18)
- [ ] National statistics calculation from validated records
- [ ] Zone-wise train distribution charts
- [ ] Delay distribution analysis
- [ ] Punctuality statistics
- [ ] Station traffic statistics
- [ ] Data freshness statistics

**Deliverable**: National railway command centre

### Phase 7 - Advanced Features (Weeks 19-21)
- [ ] Historical playback engine
- [ ] Alerts and intelligence system
- [ ] Weather information layer (authorized provider)
- [ ] Advanced 3D station views
- [ ] Mobile optimization
- [ ] Performance optimization (LOD, clustering)

**Deliverable**: Advanced digital twin experience

### Phase 8 - Testing & Deployment (Weeks 22-24)
- [ ] Unit tests (backend APIs, data normalization)
- [ ] Integration tests (WebSocket, data flow)
- [ ] Geographic accuracy tests
- [ ] Rendering performance tests
- [ ] Security tests
- [ ] Deployment documentation

**Deliverable**: Production-ready application with documented data dependencies

## 6. Development Rules Compliance
1. No fake data in live mode - all from documented sources
2. No invented railway track geometry - from OSM/authorized sources
3. No fictional train speeds - from actual observations
4. Modular, reusable components
5. Proper TypeScript types throughout
6. Document data provenance
7. Error handling on all external integrations
8. Secure authentication, RBAC
9. Rate limiting on all APIs
10. Graceful degradation on lower-powered devices