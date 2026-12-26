"""Representative-roster API budgets for Phase 2 pagination and SQL filtering."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from starlette.requests import Request
from starlette.responses import Response

from app.config import settings
from app.database import connect, init_db, seed_if_empty
from app.routers.stations import list_stations
from app.routers.trains import list_trains
from app.simulation import TelemetryHub


def test_large_roster_pages_and_live_sql_filters_stay_within_budget(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "representative.db"
    conn = connect(db_path)
    try:
        init_db(conn)
        seed_if_empty(conn)
        zone_id = conn.execute("SELECT id FROM railway_zones WHERE code = 'NR'").fetchone()[0]
        conn.executemany(
            "INSERT INTO stations(code, name, zone_id, division_id, latitude, longitude,"
            " platform_count, type) VALUES (?, ?, ?, NULL, ?, ?, 1, 'halt')",
            [
                (f"BULK{i:04d}", f"Bulk Station {i:04d}", zone_id,
                 20.0 + (i % 100) * 0.01, 70.0 + (i % 100) * 0.01)
                for i in range(1200)
            ],
        )
        conn.executemany(
            "INSERT INTO trains(train_number, train_name, category, origin_station_code,"
            " destination_station_code, zone_code, avg_speed_kmh, status)"
            " VALUES (?, ?, 'express', 'NDLS', 'MMCT', 'NR', 60, 'active')",
            [(f"T{i:04d}", f"Bulk Train {i:04d}") for i in range(2000)],
        )
        conn.commit()
        hub = TelemetryHub()
        hub.load(conn)
    finally:
        conn.close()
    monkeypatch.setattr(settings, "db_path", db_path)
    request = Request({"type": "http", "method": "GET", "headers": []})

    started = time.perf_counter()
    first = list_stations(
        request, Response(), search="", zone="", division="", page=1, page_size=500,
    )
    station_elapsed = time.perf_counter() - started
    second = list_stations(
        request, Response(), search="", zone="", division="", page=2, page_size=500,
    )
    assert first["total"] >= 1200
    assert len(first["stations"]) == len(second["stations"]) == 500
    assert not ({row["code"] for row in first["stations"]}
                & {row["code"] for row in second["stations"]})
    # This is deliberately a generous CI budget, not a microbenchmark. The
    # real RailGrid benchmark is run separately against the full snapshot.
    assert station_elapsed < 2.0

    started = time.perf_counter()
    page = list_trains(
        search="", category="", zone="nr", status="", freshness="", sort="name",
        order="asc", page=1, page_size=200, hub=hub,
    )
    train_elapsed = time.perf_counter() - started
    assert page["total"] >= 2000
    assert len(page["trains"]) == 200
    names = [row["train_name"] for row in page["trains"]]
    assert names == sorted(names)
    assert train_elapsed < 2.0

    live = hub.get("12951")
    assert live is not None
    live.delay_minutes = 45
    live.last_seen = datetime.now(timezone.utc) - timedelta(minutes=5)
    delayed = list_trains(
        search="", category="", zone="", status="delayed", freshness="", sort="delay",
        order="desc", page=1, page_size=500, hub=hub,
    )
    assert "12951" in {row["train_number"] for row in delayed["trains"]}
    assert all(row["status"] == "delayed" for row in delayed["trains"])
    delays = [row["delay_minutes"] for row in delayed["trains"]]
    assert delays == sorted(delays, reverse=True)
    stale = list_trains(
        search="", category="", zone="", status="", freshness="stale", sort="train_number",
        order="asc", page=1, page_size=500, hub=hub,
    )
    assert "12951" in {row["train_number"] for row in stale["trains"]}
    assert all(row["data_freshness"] == "stale" for row in stale["trains"])
