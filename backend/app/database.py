"""SQLite access (WAL). BR3D_DB_PATH overrides the dev DB location;
tests point it at a temporary file so they never touch br3d_dev.db.

`migrate()` makes the schema forward-compatible so an existing br3d_dev.db
gains new columns/tables (route_km, sim_run_id, hub_state) without a full
reseed.
"""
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
    route_km REAL DEFAULT 0,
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
    source TEXT NOT NULL DEFAULT 'simulator',
    sim_run_id TEXT
);
CREATE INDEX IF NOT EXISTS idx_observations_train_time
    ON observations(train_number, observed_at);
-- Station lookups (arrivals/departures, analytics traffic) join and count on
-- train_stops.station_code; without this the catalog-wide counts full-scan.
CREATE INDEX IF NOT EXISTS idx_train_stops_station
    ON train_stops(station_code);
CREATE INDEX IF NOT EXISTS idx_stations_name_lower
    ON stations(LOWER(name));
CREATE INDEX IF NOT EXISTS idx_stations_zone
    ON stations(zone_id);
CREATE INDEX IF NOT EXISTS idx_stations_division
    ON stations(division_id);
CREATE INDEX IF NOT EXISTS idx_stations_name
    ON stations(name);
CREATE INDEX IF NOT EXISTS idx_train_stops_station_train
    ON train_stops(station_code, train_number);
CREATE INDEX IF NOT EXISTS idx_trains_zone
    ON trains(zone_code);
CREATE INDEX IF NOT EXISTS idx_trains_category
    ON trains(category);
CREATE INDEX IF NOT EXISTS idx_trains_origin
    ON trains(origin_station_code);
CREATE INDEX IF NOT EXISTS idx_trains_destination
    ON trains(destination_station_code);
CREATE INDEX IF NOT EXISTS idx_observations_time
    ON observations(observed_at);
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
CREATE INDEX IF NOT EXISTS idx_alerts_status_created
    ON alerts(status, created_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_alerts_reference_status
    ON alerts(reference_id, status);
CREATE UNIQUE INDEX IF NOT EXISTS idx_alerts_dedup
    ON alerts(reference_type, reference_id, alert_type) WHERE status = 'active';
CREATE TABLE IF NOT EXISTS alert_rules (
    key TEXT PRIMARY KEY,
    value REAL NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS hub_state (
    train_number TEXT PRIMARY KEY,
    progress_km REAL NOT NULL,
    delay_minutes REAL NOT NULL,
    lat REAL NOT NULL,
    lng REAL NOT NULL,
    saved_at TEXT NOT NULL
);
"""

_MIGRATIONS: list[str] = [
    # Forward-compat for older DBs (idempotent; each is guarded by column checks).
    "ALTER TABLE train_stops ADD COLUMN route_km REAL DEFAULT 0",
    "ALTER TABLE observations ADD COLUMN sim_run_id TEXT",
    "CREATE INDEX IF NOT EXISTS idx_observations_run ON observations(sim_run_id, observed_at)",
    "CREATE INDEX IF NOT EXISTS idx_observations_run_train_time"
    " ON observations(train_number, sim_run_id, observed_at)",
    "CREATE INDEX IF NOT EXISTS idx_stations_name_lower ON stations(LOWER(name))",
    "CREATE TABLE IF NOT EXISTS hub_state ("
    " train_number TEXT PRIMARY KEY, progress_km REAL NOT NULL,"
    " delay_minutes REAL NOT NULL, lat REAL NOT NULL, lng REAL NOT NULL, saved_at TEXT NOT NULL)",
    "CREATE TABLE IF NOT EXISTS alert_rules ("
    " key TEXT PRIMARY KEY, value REAL NOT NULL,"
    " updated_at TEXT NOT NULL DEFAULT (datetime('now')))",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_alerts_dedup ON "
    "alerts(reference_type, reference_id, alert_type) WHERE status = 'active'",
    "CREATE INDEX IF NOT EXISTS idx_alerts_retention ON alerts("
    "status, datetime(COALESCE(resolved_at, created_at)))",
]


def _column_exists(conn: sqlite3.Connection, table: str, column: str) -> bool:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return any(r[1] == column for r in rows)


def migrate(conn: sqlite3.Connection) -> None:
    """Apply forward-compatible schema changes to an existing database.

    Always run the guarded statements: an old DB may already have a new column
    but lack its index, and a newly added ``route_km`` column needs a backfill.
    """
    for stmt in _MIGRATIONS:
        try:
            conn.execute(stmt)
        except sqlite3.OperationalError:
            pass  # already applied / not applicable to this SQLite version
    # Existing schematic databases predate route_km. distance_km is exactly the
    # same basis for their straight-line geometry; OSM imports overwrite it with
    # true polyline arc lengths later.
    conn.execute(
        "UPDATE train_stops SET route_km = distance_km"
        " WHERE route_km IS NULL OR route_km = 0"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_alerts_type_status_ref"
        " ON alerts(alert_type, status, reference_id)"
    )
    conn.commit()


def _table_exists(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return row is not None


def reference_revision(conn: sqlite3.Connection) -> int:
    """Persistent revision used to invalidate reference-data caches."""
    return int(conn.execute("PRAGMA user_version").fetchone()[0])


def bump_reference_revision(conn: sqlite3.Connection) -> int:
    """Advance the revision; the caller commits it with reference-data changes."""
    revision = reference_revision(conn) + 1
    conn.execute(f"PRAGMA user_version = {revision}")
    return revision


def connect(db_path: Path | None = None) -> sqlite3.Connection:
    path = Path(db_path or settings.db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    # Survive brief write contention between the simulator loop and alert
    # resolution instead of raising "database is locked".
    conn.execute("PRAGMA busy_timeout=8000")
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


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    migrate(conn)
    conn.commit()


def seed_if_empty(conn: sqlite3.Connection) -> bool:
    count = conn.execute("SELECT COUNT(*) FROM railway_zones").fetchone()[0]
    if count:
        migrate(conn)
        return False
    from .seed_data import seed_all

    seed_all(conn)
    bump_reference_revision(conn)
    conn.commit()
    return True
