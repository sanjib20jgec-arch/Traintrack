-- Bharat Rail 3D — PostgreSQL 16 + PostGIS 3.4 schema (production target).
-- The dev runtime uses SQLite (backend/app/database.py); this migration is
-- the equivalent production schema from BHARAT_RAIL_3D_DESIGN.md §2 and is
-- mounted into the optional `prod` compose profile's initdb directory.
CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE IF NOT EXISTS data_providers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(100) NOT NULL,
    base_url TEXT,
    auth_type VARCHAR(50),
    auth_config JSONB,
    is_active BOOLEAN DEFAULT true,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS provider_health (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider_id UUID REFERENCES data_providers(id),
    status VARCHAR(20) NOT NULL,
    last_successful_fetch TIMESTAMPTZ,
    last_failure TIMESTAMPTZ,
    failure_count INTEGER DEFAULT 0,
    success_count INTEGER DEFAULT 0,
    avg_response_time_ms INTEGER,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

CREATE TABLE IF NOT EXISTS railway_zones (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    code VARCHAR(10) UNIQUE,
    boundary_geom GEOMETRY(Polygon, 4326),
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_zones_geom ON railway_zones USING GIST (boundary_geom);

CREATE TABLE IF NOT EXISTS railway_divisions (
    id SERIAL PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    zone_id INTEGER REFERENCES railway_zones(id),
    code VARCHAR(10),
    boundary_geom GEOMETRY(Polygon, 4326),
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_divisions_geom ON railway_divisions USING GIST (boundary_geom);

CREATE TABLE IF NOT EXISTS stations (
    id SERIAL PRIMARY KEY,
    code VARCHAR(10) UNIQUE NOT NULL,
    name VARCHAR(200) NOT NULL,
    zone_id INTEGER REFERENCES railway_zones(id),
    division_id INTEGER REFERENCES railway_divisions(id),
    latitude DOUBLE PRECISION NOT NULL,
    longitude DOUBLE PRECISION NOT NULL,
    geom GEOMETRY(Point, 4326),
    platform_count INTEGER,
    type VARCHAR(50),
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_stations_geom ON stations USING GIST (geom);
CREATE INDEX IF NOT EXISTS idx_stations_code ON stations(code);

CREATE TABLE IF NOT EXISTS train_routes (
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
CREATE INDEX IF NOT EXISTS idx_routes_train ON train_routes(train_number);

CREATE TABLE IF NOT EXISTS train_route_segments (
    id SERIAL PRIMARY KEY,
    route_id INTEGER REFERENCES train_routes(id),
    station_code VARCHAR(10) NOT NULL,
    sequence INTEGER NOT NULL,
    arrival_time TIME,
    departure_time TIME,
    distance_km DOUBLE PRECISION,
    geom GEOMETRY(Linestring, 4326),
    created_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_segments_route ON train_route_segments(route_id, sequence);
CREATE INDEX IF NOT EXISTS idx_segments_geom ON train_route_segments USING GIST (geom);

CREATE TABLE IF NOT EXISTS train_schedules (
    id SERIAL PRIMARY KEY,
    train_id INTEGER REFERENCES train_routes(id),
    station_code VARCHAR(10) NOT NULL,
    scheduled_arrival TIME,
    scheduled_departure TIME,
    actual_arrival TIME,
    actual_departure TIME,
    day_of_week INTEGER,
    platform_number INTEGER,
    halt_duration INTEGER,
    created_at TIMESTAMPTZ DEFAULT now()
);
CREATE INDEX IF NOT EXISTS idx_schedule_train ON train_schedules(train_id);
CREATE INDEX IF NOT EXISTS idx_schedule_station ON train_schedules(station_code);

CREATE TABLE IF NOT EXISTS train_current_states (
    id SERIAL PRIMARY KEY,
    train_number VARCHAR(10) NOT NULL,
    last_observed_latitude DOUBLE PRECISION NOT NULL,
    last_observed_longitude DOUBLE PRECISION NOT NULL,
    last_observed_timestamp TIMESTAMPTZ NOT NULL,
    current_speed_kmh DOUBLE PRECISION,
    current_heading DOUBLE PRECISION,
    data_freshness VARCHAR(20),
    source_provider VARCHAR(100),
    accuracy_meters DOUBLE PRECISION,
    route_progress DOUBLE PRECISION,
    heading_direction VARCHAR(10),
    last_updated TIMESTAMPTZ DEFAULT now(),
    CONSTRAINT unique_train_current UNIQUE (train_number)
);

CREATE TABLE IF NOT EXISTS train_location_observations (
    id SERIAL PRIMARY KEY,
    train_number VARCHAR(10) NOT NULL,
    observed_latitude DOUBLE PRECISION NOT NULL,
    observed_longitude DOUBLE PRECISION NOT NULL,
    observed_speed_kmh DOUBLE PRECISION,
    observed_heading DOUBLE PRECISION,
    observed_timestamp TIMESTAMPTZ NOT NULL,
    retrieved_timestamp TIMESTAMPTZ NOT NULL,
    source_provider VARCHAR(100) NOT NULL,
    data_quality VARCHAR(20),
    accuracy_meters DOUBLE PRECISION
);
CREATE INDEX IF NOT EXISTS idx_observations_train ON train_location_observations(train_number);
CREATE INDEX IF NOT EXISTS idx_observations_ts ON train_location_observations(observed_timestamp);

CREATE TABLE IF NOT EXISTS railway_alerts (
    id SERIAL PRIMARY KEY,
    reference_id VARCHAR(50) NOT NULL,
    reference_type VARCHAR(20),
    alert_type VARCHAR(50) NOT NULL,
    severity VARCHAR(20) DEFAULT 'medium',
    title VARCHAR(300) NOT NULL,
    description TEXT,
    evidence JSONB,
    status VARCHAR(20) DEFAULT 'active',
    created_at TIMESTAMPTZ DEFAULT now(),
    resolved_at TIMESTAMPTZ,
    CONSTRAINT unique_active_alert UNIQUE (reference_type, reference_id, alert_type)
);
