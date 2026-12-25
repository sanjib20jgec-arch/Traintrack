"""SQLite access (WAL). BR3D_DB_PATH overrides the dev DB location;
tests point it at a temporary file so they never touch br3d_dev.db."""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .config import settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS railway_zones (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    code TEXT UNIQUE NOT NULL,
    boundary_geom TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS railway_divisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    zone_id INTEGER REFERENCES railway_zones(id),
    code TEXT,
    boundary_geom TEXT,
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS stations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT UNIQUE NOT NULL,
    name TEXT NOT NULL,
    zone_id INTEGER REFERENCES railway_zones(id),
    division_id INTEGER REFERENCES railway_divisions(id),
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    platform_count INTEGER,
    type TEXT DEFAULT 'major',
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS trains (
    train_number TEXT PRIMARY KEY,
    train_name TEXT NOT NULL,
    category TEXT,
    origin_station_code TEXT NOT NULL,
    destination_station_code TEXT NOT NULL,
    zone_code TEXT,
    avg_speed_kmh REAL DEFAULT 60,
    status TEXT DEFAULT 'active',
    created_at TEXT DEFAULT (datetime('now')),
    updated_at TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS train_stops (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    train_number TEXT NOT NULL REFERENCES trains(train_number),
    station_code TEXT NOT NULL REFERENCES stations(code),
    sequence INTEGER NOT NULL,
    scheduled_arrival TEXT,
    scheduled_departure TEXT,
    distance_km REAL DEFAULT 0,
    UNIQUE(train_number, sequence)
);
CREATE TABLE IF NOT EXISTS route_geometry (
    train_number TEXT PRIMARY KEY REFERENCES trains(train_number),
    geometry_json TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'schematic'
);
CREATE TABLE IF NOT EXISTS observations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    train_number TEXT NOT NULL,
    latitude REAL NOT NULL,
    longitude REAL NOT NULL,
    speed_kmh REAL,
    heading REAL,
    delay_minutes INTEGER,
    observed_at TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'simulator'
);
CREATE INDEX IF NOT EXISTS idx_observations_train_time
    ON observations(train_number, observed_at);
-- Station lookups (arrivals/departures, analytics traffic) join and count on
-- train_stops.station_code; without this the catalog-wide counts full-scan.
CREATE INDEX IF NOT EXISTS idx_train_stops_station
    ON train_stops(station_code);
-- Retention pruning deletes by timestamp alone (the train_number index cannot
-- serve that predicate).
CREATE INDEX IF NOT EXISTS idx_observations_time
    ON observations(observed_at);
-- Station list is ordered by name and paged in SQL.
CREATE INDEX IF NOT EXISTS idx_stations_name
    ON stations(name);
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    reference_type TEXT NOT NULL,
    reference_id TEXT NOT NULL,
    alert_type TEXT NOT NULL,
    severity TEXT DEFAULT 'medium',
    title TEXT NOT NULL,
    description TEXT,
    status TEXT DEFAULT 'active',
    created_at TEXT DEFAULT (datetime('now')),
    resolved_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_alerts_dedup
    ON alerts(reference_type, reference_id, alert_type) WHERE status = 'active';
"""


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    path = Path(db_path or settings.db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def db_session(db_path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = connect(db_path)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def dataset_fingerprint(conn: sqlite3.Connection) -> str:
    """Cheap fingerprint of the reference dataset (changes on seed/re-import).

    Used to key in-process caches of derived station data (zone extents,
    per-station traffic) and to build ETags. Queries are count/sum only, so
    this stays in the low milliseconds even at the full ~9.7k-station scale.
    """
    row = conn.execute(
        "SELECT (SELECT COUNT(*) FROM stations),"
        " (SELECT COALESCE(MAX(rowid), 0) FROM stations),"
        " (SELECT COALESCE(SUM(LENGTH(name)), 0) FROM stations),"
        " (SELECT COUNT(*) FROM train_stops),"
        " (SELECT COUNT(*) FROM trains),"
        " (SELECT COUNT(*) FROM railway_zones),"
        " (SELECT COUNT(*) FROM railway_divisions)"
    ).fetchone()
    return ":".join(str(v) for v in row)


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()


def seed_if_empty(conn: sqlite3.Connection) -> bool:
    count = conn.execute("SELECT COUNT(*) FROM railway_zones").fetchone()[0]
    if count:
        return False
    from .seed_data import seed_all

    seed_all(conn)
    conn.commit()
    return True
