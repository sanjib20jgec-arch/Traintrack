"""Phase 2 import, migration, ETA, and retention regression tests."""
from __future__ import annotations

import csv
import json
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND / "scripts"))

from import_railgrid import ensure_feed_schema, import_dataset  # noqa: E402

from app.database import (  # noqa: E402
    connect,
    init_db,
    reference_revision,
    seed_if_empty,
)
from app.ingestion import prune_alerts, prune_observations, replay_at  # noqa: E402
from app.predictive import predict_stop, predict_train_stops  # noqa: E402
from app.simulation import LiveTrain, is_wire_compatible_train_number  # noqa: E402
from app.tracks import cumulative_lengths  # noqa: E402


def _import_files(tmp_path: Path):
    stations = tmp_path / "stations.csv"
    with stations.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "station_code", "station_name", "latitude", "longitude",
            "railway_zone", "railway_division", "station_category",
        ])
        writer.writerows([
            ["GOOD1", "Good Station", "17.4", "78.4", "WR", "BB", "JUNCTION"],
            ["MISSING", "Missing Coordinates", "", "", "WR", "BB", "HALT"],
            ["BAD_TEXT", "Text Coordinate", "north", "78.4", "WR", "BB", "HALT"],
            ["BAD_OUTSIDE", "Outside India", "99", "78.4", "WR", "BB", "HALT"],
            ["BAD_NAN", "Not a Number", "nan", "78.4", "WR", "BB", "HALT"],
            ["BAD_INF", "Infinite Coordinate", "inf", "78.4", "WR", "BB", "HALT"],
        ])
    trains = tmp_path / "trains.csv"
    with trains.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow([
            "train_number", "train_name", "train_type", "service_type",
            "train_status", "origin_station", "destination_station",
            "railway_zone", "departure_time", "arrival_time", "stop_count",
            "total_distance_km", "operating_days",
        ])
        writer.writerows([
            ["12951", "Numeric Service", "Express", "REGULAR", "ACTIVE",
             "GOOD1", "GOOD1", "WR", "10:00", "11:00", "2", "100", "Daily"],
            ["-Slip", "Special Service", "Express", "REGULAR", "ACTIVE",
             "GOOD1", "GOOD1", "WR", "10:00", "11:00", "2", "100", "Daily"],
            ["999999999999999999999", "Overflow Service", "Express", "REGULAR", "ACTIVE",
             "GOOD1", "GOOD1", "WR", "10:00", "11:00", "2", "100", "Daily"],
        ])
    zones = tmp_path / "zones.json"
    zones.write_text(json.dumps({"zones": [
        {"zone_code": "WR", "zone_name": "Western Railway"},
    ]}), encoding="utf-8")
    divisions = tmp_path / "divisions.json"
    divisions.write_text(json.dumps({"divisions": [
        {"division_code": "BB", "division_name": "Mumbai", "zone_code": "WR"},
    ]}), encoding="utf-8")
    return stations, trains, zones, divisions


def test_import_invariants_reject_bad_geometry_and_flag_wire_ids(tmp_path: Path):
    conn = connect(tmp_path / "import.db")
    try:
        init_db(conn)
        seed_if_empty(conn)
        before = reference_revision(conn)
        summary = import_dataset(conn, *_import_files(tmp_path))
        assert summary["stations_feed"] == {
            "total": 6, "imported": 1, "skipped_no_coords": 1,
            "skipped_invalid_coords": 4,
        }
        assert summary["trains_feed"] == {"imported": 3, "wire_incompatible": 2}
        assert reference_revision(conn) > before
        flags = dict(conn.execute(
            "SELECT train_number, wire_compatible FROM feed_trains"
        ).fetchall())
        assert flags == {"12951": 1, "-Slip": 0, "999999999999999999999": 0}
        assert conn.execute(
            "SELECT COUNT(*) FROM stations WHERE code IN "
            "('MISSING', 'BAD_TEXT', 'BAD_OUTSIDE', 'BAD_NAN', 'BAD_INF')"
        ).fetchone()[0] == 0
        assert conn.execute(
            "SELECT value FROM feed_meta WHERE key = 'wire_incompatible_train_numbers'"
        ).fetchone()[0] == "2"

        # Re-importing is idempotent for reference rows, while still advancing
        # the persistent revision used by browser/proxy caches.
        second = import_dataset(conn, *_import_files(tmp_path))
        assert second["stations_feed"]["imported"] == 1
        assert conn.execute("SELECT COUNT(*) FROM feed_trains").fetchone()[0] == 3
        assert conn.execute(
            "SELECT COUNT(*) FROM stations WHERE code = 'GOOD1'"
        ).fetchone()[0] == 1
        assert reference_revision(conn) > before + 1
    finally:
        conn.close()


def test_wire_id_boundaries():
    assert is_wire_compatible_train_number(0)
    assert is_wire_compatible_train_number("2147483647")
    assert not is_wire_compatible_train_number("2147483648")
    assert not is_wire_compatible_train_number("-1")
    assert not is_wire_compatible_train_number("-Slip")


def test_legacy_feed_schema_gains_wire_compatibility_without_data_loss(tmp_path: Path):
    conn = connect(tmp_path / "legacy-feed.db")
    try:
        init_db(conn)
        conn.execute("""
            CREATE TABLE feed_trains (
                train_number TEXT PRIMARY KEY, train_name TEXT, train_type TEXT,
                service_type TEXT, train_status TEXT, origin_station TEXT,
                destination_station TEXT, railway_zone TEXT, departure_time TEXT,
                arrival_time TEXT, stop_count INTEGER, total_distance_km REAL,
                operating_days TEXT
            )
        """)
        conn.executemany(
            "INSERT INTO feed_trains(train_number, train_name) VALUES (?, ?)",
            [("12951", "Old numeric row"), ("-Slip", "Old special row")],
        )
        ensure_feed_schema(conn)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(feed_trains)")}
        assert "wire_compatible" in columns
        rows = conn.execute(
            "SELECT train_number, wire_compatible FROM feed_trains ORDER BY train_number"
        ).fetchall()
        assert {row["train_number"]: row["wire_compatible"] for row in rows} == {
            "12951": 1, "-Slip": 0,
        }
    finally:
        conn.close()


def test_legacy_database_migration_preserves_rows_and_backfills_route_km(tmp_path: Path):
    conn = connect(tmp_path / "legacy.db")
    try:
        conn.executescript("""
            CREATE TABLE train_stops (
                id INTEGER PRIMARY KEY AUTOINCREMENT, train_number TEXT,
                station_code TEXT, sequence INTEGER, distance_km REAL
            );
            CREATE TABLE observations (
                id INTEGER PRIMARY KEY AUTOINCREMENT, train_number TEXT,
                latitude REAL, longitude REAL, observed_at TEXT
            );
            INSERT INTO train_stops(train_number, station_code, sequence, distance_km)
            VALUES ('12951', 'NDLS', 1, 12.5);
            INSERT INTO observations(train_number, latitude, longitude, observed_at)
            VALUES ('12951', 28.6, 77.2, '2026-01-01T00:00:00+00:00');
        """)
        init_db(conn)
        init_db(conn)  # migrations are idempotent
        stop = conn.execute("SELECT route_km FROM train_stops").fetchone()
        assert stop[0] == 12.5
        observation = conn.execute(
            "SELECT observed_at, sim_run_id FROM observations"
        ).fetchone()
        assert observation[0] == "2026-01-01T00:00:00+00:00"
        assert observation[1] is None
        indexes = {row[1] for row in conn.execute("PRAGMA index_list(observations)")}
        assert "idx_observations_run_train_time" in indexes
        alert_indexes = {row[1] for row in conn.execute("PRAGMA index_list(alerts)")}
        assert "idx_alerts_retention" in alert_indexes
    finally:
        conn.close()


def _live_train() -> LiveTrain:
    points = [(20.0, 70.0), (20.0, 71.0)]
    cum = cumulative_lengths(points)
    return LiveTrain(
        train_number="12951", points=points, cum=cum, total_km=cum[-1],
        stop_distances=[0.0, cum[-1]], speed_kmh=60.0, avg_speed_kmh=60.0,
        rng=random.Random(4),
    )


def test_eta_handles_malformed_stop_values_without_inventing_an_arrival():
    stops = [
        {"station_code": "BAD_ROUTE", "route_km": "not-a-number", "sequence": 2},
        {"station_code": "BAD_SEQUENCE", "route_km": 50.0, "sequence": "later"},
        {"station_code": "MISSING_ROUTE", "sequence": 2},
        {"station_code": "HUGE_SEQUENCE", "route_km": 50.0, "sequence": 10**1000},
    ]
    result = predict_train_stops(_live_train(), stops)
    assert len(result) == len(stops)
    assert all(row["eta_basis"] == "unavailable" for row in result[:3])
    assert all(row["eta_minutes"] is None for row in result[:3])
    assert result[-1]["eta_basis"] != "unavailable"
    assert result[-1]["eta_minutes"] is not None
    assert result[-1]["predicted_eta_minutes"] <= 7 * 24 * 60 + 15

    lt = _live_train()
    rounded_final_stop = predict_stop(lt, lt.total_km + 0.05)
    assert rounded_final_stop["eta_basis"] != "unavailable"
    assert rounded_final_stop["eta_minutes"] is not None
    assert predict_stop(lt, lt.total_km + 10)["eta_basis"] == "unavailable"
    lt.speed_kmh = 0.0
    stationary = predict_stop(lt, lt.total_km / 2)
    assert stationary["confidence"] == "low"
    assert stationary["eta_basis"].startswith("remaining_route_km/average_speed")
    assert predict_stop(None, 10)["eta_basis"] == "unavailable"  # type: ignore[arg-type]


def test_retention_prunes_in_batches_and_preserves_fresh_and_active_rows(tmp_path: Path):
    conn = connect(tmp_path / "retention.db")
    try:
        init_db(conn)
        now = datetime.now(timezone.utc)
        old_iso = (now - timedelta(hours=2)).isoformat()
        fresh_iso = now.isoformat()
        old_sqlite = (now - timedelta(hours=2)).strftime("%Y-%m-%d %H:%M:%S")
        fresh_sqlite = now.strftime("%Y-%m-%d %H:%M:%S")
        conn.executemany(
            "INSERT INTO observations(train_number, latitude, longitude, observed_at)"
            " VALUES ('12951', 20.0, 70.0, ?)",
            [(old_iso,)] * 5001 + [(fresh_iso,)],
        )
        alert_rows = [
            ("train", f"old-{i}", "delay", "high", f"Old {i}", None,
             "resolved", old_sqlite, old_sqlite)
            for i in range(5001)
        ]
        alert_rows.extend([
            ("train", "fresh", "delay", "high", "Fresh", None,
             "resolved", fresh_sqlite, fresh_sqlite),
            ("train", "active", "delay", "high", "Active", None,
             "active", old_sqlite, old_sqlite),
        ])
        conn.executemany(
            "INSERT INTO alerts(reference_type, reference_id, alert_type, severity, title,"
            " description, status, created_at, resolved_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            alert_rows,
        )
        conn.commit()
        assert prune_observations(conn, 1) == 5001
        assert prune_alerts(conn, 1) == 5001
        assert conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0] == 1
        assert conn.execute(
            "SELECT COUNT(*) FROM alerts WHERE status = 'resolved'"
        ).fetchone()[0] == 1
        assert conn.execute(
            "SELECT COUNT(*) FROM alerts WHERE status = 'active'"
        ).fetchone()[0] == 1
        assert conn.execute(
            "SELECT reference_id FROM alerts WHERE status = 'resolved'"
        ).fetchone()[0] == "fresh"
    finally:
        conn.close()


def test_retention_soak_remains_bounded(tmp_path: Path):
    """Repeated retention cycles must not accumulate another archive batch."""
    conn = connect(tmp_path / "retention-soak.db")
    try:
        init_db(conn)
        now = datetime.now(timezone.utc)
        fresh_iso = now.isoformat()
        fresh_sqlite = now.strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            "INSERT INTO observations(train_number, latitude, longitude, observed_at)"
            " VALUES ('FRESH', 20.0, 70.0, ?)", (fresh_iso,),
        )
        conn.executemany(
            "INSERT INTO alerts(reference_type, reference_id, alert_type, severity, title,"
            " description, status, created_at, resolved_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                ("train", "fresh-resolved", "delay", "high", "Fresh", None,
                 "resolved", fresh_sqlite, fresh_sqlite),
                ("train", "persistent-active", "delay", "high", "Active", None,
                 "active", fresh_sqlite, None),
            ],
        )
        conn.commit()
        for round_number in range(3):
            old = now - timedelta(hours=2 + round_number)
            old_iso = old.isoformat()
            old_sqlite = old.strftime("%Y-%m-%d %H:%M:%S")
            conn.executemany(
                "INSERT INTO observations(train_number, latitude, longitude, observed_at)"
                " VALUES ('SOAK', 20.0, 70.0, ?)", [(old_iso,)] * 5001,
            )
            conn.executemany(
                "INSERT INTO alerts(reference_type, reference_id, alert_type, severity, title,"
                " description, status, created_at, resolved_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    ("train", f"soak-{round_number}-{i}", "delay", "high", "Old", None,
                     "resolved", old_sqlite, old_sqlite)
                    for i in range(5001)
                ],
            )
            conn.commit()
            assert prune_observations(conn, 1) == 5001
            assert prune_alerts(conn, 1) == 5001
            assert conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0] == 1
            assert conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0] == 2
    finally:
        conn.close()


def test_replay_does_not_use_observations_beyond_retention(tmp_path: Path, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "observation_retention_hours", 1)
    conn = connect(tmp_path / "replay-retention.db")
    try:
        init_db(conn)
        now = datetime.now(timezone.utc)
        old = (now - timedelta(hours=3)).isoformat()
        conn.executemany(
            "INSERT INTO observations(train_number, latitude, longitude, observed_at, sim_run_id)"
            " VALUES ('OLD', ?, ?, ?, 'run-old')",
            [(20.0, 70.0, old), (21.0, 71.0, old)],
        )
        conn.commit()
        result = replay_at(conn, "OLD", now.isoformat(), "run-old")
        assert result["basis"] == "unavailable"
        assert result["points"] == []
    finally:
        conn.close()
