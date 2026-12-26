"""Import the RailGrid India open dataset (real network reference data)
into the app database.

Source: RailGrid India dataset snapshot 2026.12.15
(https://github.com/134shubhamyadav/railgrid-india, MIT-licensed repo;
stations from Datameet/official roster cross-verification, train catalogue
from the eRail live catalogue + official notices — see the upstream
`datasets/data-sources.json` for per-source provenance/licenses).

Download the four files into backend/data/railgrid/ (gitignored), e.g.:
  stations.csv            datasets/stations/stations.csv
  trains.csv              datasets/trains/trains.csv
  railway-zones.json      datasets/railway-zones/railway-zones.json
  railway-divisions.json  datasets/railway-divisions/railway-divisions.json
via https://codeload.github.com/134shubhamyadav/railgrid-india/tar.gz/refs/heads/main
(extract just `datasets/`), then run:

  python scripts/import_railgrid.py [--data-dir data/railgrid] [--db br3d_dev.db]

What it does (idempotent):
- Upserts zones (19 entities incl. South Coast + Konkan KRCL) and
  divisions (68) from the official roster files when present.
- Upserts geocoded stations into the operational `stations` table
  (stations without coordinates are skipped, never interpolated).
  Pre-existing seeded stations absent from the feed (ESP, VNS) are kept.
- Replaces the `feed_trains` reference table with the full train
  catalogue (17,551 services in the 2026.12.15 snapshot).
- Records import metadata in `feed_meta` for /api/v1/network/feed-stats.

The simulator fleet remains the seeded DEMO trains with route geometry;
feed_trains is reference/timetable data, not live positions.
"""
from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

SNAPSHOT = "2026.12.15"

from app.database import bump_reference_revision
from app.simulation import is_wire_compatible_train_number
from app.tracks import is_valid_coordinate

FEED_SCHEMA = """
CREATE TABLE IF NOT EXISTS feed_trains (
    train_number TEXT PRIMARY KEY,
    train_name TEXT,
    train_type TEXT,
    service_type TEXT,
    train_status TEXT,
    origin_station TEXT,
    destination_station TEXT,
    railway_zone TEXT,
    departure_time TEXT,
    arrival_time TEXT,
    stop_count INTEGER,
    total_distance_km REAL,
    operating_days TEXT,
    wire_compatible INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS feed_meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
"""


def ensure_feed_schema(conn: sqlite3.Connection) -> None:
    """Create or migrate the reference table without discarding old rows."""
    conn.executescript(FEED_SCHEMA)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(feed_trains)")}
    if "wire_compatible" not in columns:
        conn.execute(
            "ALTER TABLE feed_trains ADD COLUMN wire_compatible INTEGER NOT NULL DEFAULT 1"
        )
        # SQLite's default cannot know whether a legacy non-numeric ID fits
        # the binary wire format. Backfill existing rows instead of trusting
        # that default; the next import will refresh the whole catalogue.
        conn.executemany(
            "UPDATE feed_trains SET wire_compatible = ? WHERE train_number = ?",
            [
                (int(is_wire_compatible_train_number(row[0])), row[0])
                for row in conn.execute("SELECT train_number FROM feed_trains").fetchall()
            ],
        )


TYPE_MAP = {
    "MAINLINE_STATION": "major",
    "JUNCTION": "junction",
    "HALT": "halt",
    "TERMINAL": "terminal",
    "SUBURBAN_STATION": "suburban",
    "OPERATIONAL_CABIN": "cabin",
}


def norm_zone(code: str | None) -> str:
    c = (code or "").strip().upper()
    if c == "MTP":
        return "MR"
    return c  # ECoR -> ECOR, SCoR -> SCOR handled by upper()


def ensure_zones(conn: sqlite3.Connection, zones_path: Path | None) -> dict[str, int]:
    zones: dict[str, int] = {}
    entries: list[tuple[str, str]] = []
    if zones_path and zones_path.exists():
        data = json.loads(zones_path.read_text(encoding="utf-8"))
        for z in data.get("zones", []):
            entries.append((norm_zone(z.get("zone_code")), z.get("zone_name") or ""))
    # Always ensure the two zones missing from the original seed exist.
    for code, name in [("SCOR", "South Coast Railway"), ("KR", "Konkan Railway Corporation Ltd")]:
        if code not in {c for c, _ in entries}:
            entries.append((code, name))
    for code, name in entries:
        if not code:
            continue
        conn.execute(
            "INSERT INTO railway_zones(name, code) VALUES (?, ?)"
            " ON CONFLICT(code) DO UPDATE SET name = excluded.name",
            (name, code),
        )
    for code, zid in conn.execute("SELECT code, id FROM railway_zones"):
        zones[code] = zid
    return zones


def ensure_divisions(
    conn: sqlite3.Connection, divisions_path: Path | None, zones: dict[str, int]
) -> dict[tuple[str, str], int]:
    mapping: dict[tuple[str, str], int] = {}
    if divisions_path and divisions_path.exists():
        data = json.loads(divisions_path.read_text(encoding="utf-8"))
        for d in data.get("divisions", []):
            zcode = norm_zone(d.get("zone_code"))
            dcode = (d.get("division_code") or "").strip()
            zid = zones.get(zcode)
            if not dcode or zid is None:
                continue
            exists = conn.execute(
                "SELECT id FROM railway_divisions WHERE zone_id = ? AND code = ?",
                (zid, dcode),
            ).fetchone()
            if exists:
                mapping[(zcode, dcode)] = exists[0]
                continue
            cur = conn.execute(
                "INSERT INTO railway_divisions(name, zone_id, code) VALUES (?, ?, ?)",
                (d.get("division_name") or dcode, zid, dcode),
            )
            mapping[(zcode, dcode)] = cur.lastrowid
    return mapping


def import_stations(
    conn: sqlite3.Connection, stations_csv: Path, zones: dict[str, int],
    divisions: dict[tuple[str, str], int],
) -> dict:
    total = imported = skipped_no_coords = skipped_invalid_coords = 0
    rows = []
    with open(stations_csv, encoding="utf-8", errors="replace", newline="") as f:
        for r in csv.DictReader(f):
            total += 1
            code = (r.get("station_code") or "").strip()
            lat_s, lng_s = (r.get("latitude") or "").strip(), (r.get("longitude") or "").strip()
            if not code or not lat_s or not lng_s:
                skipped_no_coords += 1
                continue
            try:
                lat, lng = float(lat_s), float(lng_s)
            except (TypeError, ValueError, OverflowError):
                skipped_invalid_coords += 1
                continue
            if not is_valid_coordinate((lat, lng)):
                # NaN, infinity, and coordinates outside the railway bbox are
                # not silently converted into a plausible station position.
                skipped_invalid_coords += 1
                continue
            zcode = norm_zone(r.get("railway_zone"))
            dcode = (r.get("railway_division") or "").strip()
            rows.append((
                code, (r.get("station_name") or code).strip(),
                zones.get(zcode), divisions.get((zcode, dcode)),
                lat, lng, TYPE_MAP.get((r.get("station_category") or "").strip(), "major"),
            ))
            imported += 1
    conn.executemany(
        "INSERT INTO stations(code, name, zone_id, division_id, latitude, longitude,"
        " platform_count, type) VALUES (?, ?, ?, ?, ?, ?, NULL, ?)"
        " ON CONFLICT(code) DO UPDATE SET name = excluded.name,"
        " zone_id = excluded.zone_id, division_id = excluded.division_id,"
        " latitude = excluded.latitude, longitude = excluded.longitude,"
        " type = excluded.type",
        rows,
    )
    summary = {"total": total, "imported": imported, "skipped_no_coords": skipped_no_coords}
    if skipped_invalid_coords:
        # Keep the original summary shape for consumers when no invalid rows
        # were encountered, while making data-quality failures explicit.
        summary["skipped_invalid_coords"] = skipped_invalid_coords
    return summary


def import_trains(conn: sqlite3.Connection, trains_csv: Path) -> dict:
    conn.execute("DELETE FROM feed_trains")
    rows = []
    with open(trains_csv, encoding="utf-8", errors="replace", newline="") as f:
        for r in csv.DictReader(f):
            def _int(v):
                try:
                    return int(float(v))
                except (TypeError, ValueError, OverflowError):
                    return None

            def _float(v):
                try:
                    return float(v)
                except (TypeError, ValueError, OverflowError):
                    return None

            number = (r.get("train_number") or "").strip()
            wire_compatible = is_wire_compatible_train_number(number)
            rows.append((
                number, r.get("train_name"),
                r.get("train_type"), r.get("service_type"), r.get("train_status"),
                r.get("origin_station"), r.get("destination_station"),
                norm_zone(r.get("railway_zone")) or None,
                r.get("departure_time"), r.get("arrival_time"),
                _int(r.get("stop_count")), _float(r.get("total_distance_km")),
                r.get("operating_days"), int(wire_compatible),
            ))
    rows = [r for r in rows if r[0]]
    conn.executemany(
        "INSERT INTO feed_trains (train_number, train_name, train_type, service_type,"
        " train_status, origin_station, destination_station, railway_zone, departure_time,"
        " arrival_time, stop_count, total_distance_km, operating_days, wire_compatible)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    return {
        "imported": len(rows),
        "wire_incompatible": sum(1 for row in rows if not row[-1]),
    }


def import_dataset(
    conn: sqlite3.Connection,
    stations_csv: Path,
    trains_csv: Path,
    zones_json: Path | None = None,
    divisions_json: Path | None = None,
) -> dict:
    ensure_feed_schema(conn)
    zones = ensure_zones(conn, zones_json)
    divisions = ensure_divisions(conn, divisions_json, zones)
    stations_summary = import_stations(conn, stations_csv, zones, divisions)
    # Prune seeded divisions that are not part of the official roster so
    # division counts/lists reflect the real network (68); seed-only
    # stations pointing at a pruned division get division_id NULL.
    official_division_ids = sorted(set(divisions.values()))
    if official_division_ids:
        placeholders = ",".join("?" * len(official_division_ids))
        conn.execute(
            "UPDATE stations SET division_id = NULL"
            f" WHERE division_id IS NOT NULL AND division_id NOT IN ({placeholders})",
            official_division_ids,
        )
        conn.execute(
            f"DELETE FROM railway_divisions WHERE id NOT IN ({placeholders})",
            official_division_ids,
        )
    trains_summary = import_trains(conn, trains_csv)
    geocoded = conn.execute(
        "SELECT COUNT(*) FROM stations WHERE latitude BETWEEN 6 AND 36"
        " AND longitude BETWEEN 68 AND 98"
    ).fetchone()[0]
    from datetime import datetime, timezone

    meta = {
        "snapshot": SNAPSHOT,
        "railgrid_station_codes": str(stations_summary["total"]),
        "railgrid_geocoded": str(stations_summary["imported"]),
        "wire_incompatible_train_numbers": str(trains_summary["wire_incompatible"]),
        "source_repo": "134shubhamyadav/railgrid-india",
        "imported_at": datetime.now(timezone.utc).isoformat(),
    }
    conn.executemany(
        "INSERT INTO feed_meta(key, value) VALUES (?, ?)"
        " ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        list(meta.items()),
    )
    bump_reference_revision(conn)
    conn.commit()
    return {
        "snapshot": SNAPSHOT,
        "zones": len(zones),
        "divisions": len(list(conn.execute("SELECT 1 FROM railway_divisions"))),
        "stations_feed": stations_summary,
        "stations_in_db": conn.execute("SELECT COUNT(*) FROM stations").fetchone()[0],
        "stations_geocoded_in_db": geocoded,
        "trains_feed": trains_summary,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--data-dir", default=str(BACKEND / "data" / "railgrid"))
    ap.add_argument("--db", default="")
    args = ap.parse_args()
    data_dir = Path(args.data_dir)
    from app.database import connect, init_db, seed_if_empty

    db_path = Path(args.db) if args.db else None
    conn = connect(db_path)
    try:
        init_db(conn)
        seed_if_empty(conn)
        summary = import_dataset(
            conn,
            data_dir / "stations.csv",
            data_dir / "trains.csv",
            data_dir / "railway-zones.json",
            data_dir / "railway-divisions.json",
        )
    finally:
        conn.close()
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
