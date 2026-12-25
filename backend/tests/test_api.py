"""Backend tests. Uses a temporary SQLite DB via BR3D_DB_PATH and never
touches backend/br3d_dev.db; no dev servers required."""
import os
import struct
import sys
import tempfile
from pathlib import Path

_tmpdir = tempfile.mkdtemp(prefix="br3d-test-")
os.environ["BR3D_DB_PATH"] = str(Path(_tmpdir) / "test.db")

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from app.simulation import decode_frame  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_health(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "healthy"
    assert body["trains"] >= 17
    assert body["mode"].startswith("DEMO")
    names = [p["name"] for p in body["providers"]]
    assert any("simulator" in n for n in names)


def test_overview_and_analytics(client):
    ov = client.get("/api/v1/overview").json()
    assert ov["total_trains"] >= 17
    assert ov["total_zones"] >= 17
    assert ov["total_stations"] >= 55
    an = client.get("/api/v1/analytics").json()
    assert sum(b["count"] for b in an["delay_distribution"]) == ov["total_trains"]
    assert an["station_traffic"]


def test_train_list_filters(client):
    body = client.get("/api/v1/trains/").json()
    assert body["total"] >= 17
    first = body["trains"][0]
    assert "current_location" in first and "route_progress" in first
    by_search = client.get("/api/v1/trains/", params={"search": "12951"}).json()
    assert by_search["total"] == 1 and by_search["trains"][0]["train_number"] == "12951"
    by_zone = client.get("/api/v1/trains/", params={"zone": "WR"}).json()
    assert all(t["zone"] == "WR" for t in by_zone["trains"]) and by_zone["total"] >= 2


def test_train_detail_and_404(client):
    r = client.get("/api/v1/trains/12951")
    assert r.status_code == 200
    body = r.json()
    assert body["train_number"] == "12951"
    assert len(body["stops"]) >= 5
    assert body["stops"][0]["station_code"] == "MMCT"
    assert body["route"] and body["route_source"] in ("schematic", "mixed", "osm")
    assert client.get("/api/v1/trains/00000").status_code == 404


def test_historical_session(client):
    r = client.get("/api/v1/trains/historical/session",
                   params={"train_number": "12951", "minutes": 30})
    assert r.status_code == 200
    body = r.json()
    assert body["basis"] in ("recorded", "reconstructed")
    assert len(body["points"]) >= 5
    assert client.get("/api/v1/trains/historical/session",
                      params={"train_number": "99999"}).status_code == 404


def test_stations(client):
    body = client.get("/api/v1/stations/").json()
    assert body["total"] >= 55
    d = client.get("/api/v1/stations/NDLS")
    assert d.status_code == 200
    detail = d.json()
    assert detail["zone"] == "NR"
    assert "arriving_trains" in detail and "departing_trains" in detail
    assert client.get("/api/v1/stations/ZZZZ").status_code == 404


def test_zones_and_routes(client):
    zones = client.get("/api/v1/zones").json()
    assert zones["total"] == 17
    er = next(z for z in zones["zones"] if z["code"] == "ER")
    assert er["divisions"] and er["station_count"] >= 3
    routes = client.get("/api/v1/routes").json()
    assert len(routes["routes"]) >= 17
    assert all(rt["source"] in ("schematic", "mixed", "osm") for rt in routes["routes"])


def test_alerts_create_dedup_resolve(client):
    payload = {"reference_type": "train", "reference_id": "12002",
               "alert_type": "delay", "severity": "high",
               "title": "Test delay alert", "description": "created by test"}
    a1 = client.post("/api/v1/alerts/", json=payload).json()
    a2 = client.post("/api/v1/alerts/", json=payload).json()
    assert a1["id"] == a2["id"]  # deduped while active
    resolved = client.post(f"/api/v1/alerts/{a1['id']}/resolve").json()
    assert resolved["status"] == "resolved"
    assert client.post("/api/v1/alerts/999999/resolve").status_code == 404


def test_websocket_binary_frames(client):
    with client.websocket_connect("/api/v1/stream") as ws:
        data = ws.receive_bytes()
    assert len(data) % 16 == 0 and len(data) >= 16
    numbers = set()
    for off in range(0, len(data), 16):
        train, lng_e5, lat_e5, heading_e2, delay = decode_frame(data[off:off + 16])
        numbers.add(train)
        assert -18000000 <= lng_e5 <= 18000000
        assert -9000000 <= lat_e5 <= 9000000
        assert 0 <= heading_e2 < 36000
    assert 12951 in numbers


def test_zones_have_indicative_extent(client):
    zones = client.get("/api/v1/zones").json()["zones"]
    nr = next(z for z in zones if z["code"] == "NR")
    assert nr["extent_kind"] == "station_hull_indicative"
    assert len(nr["extent"]) >= 3
    assert all(len(p) == 2 for p in nr["extent"])  # [lng, lat]


def test_weather_unconfigured_by_default(client):
    r = client.get("/api/v1/weather", params={"station": "NDLS"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "unconfigured"
    assert body["station"] == "NDLS" and body["lat"] is not None
    assert client.get("/api/v1/weather", params={"station": "ZZZZ"}).status_code == 404
    assert client.get("/api/v1/weather").status_code == 422
    health = client.get("/api/v1/health").json()
    assert any(p["kind"] == "weather" for p in health["providers"])


def test_write_auth_when_key_configured(client, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "write_api_key", "test-secret")
    payload = {"reference_type": "train", "reference_id": "12046",
               "alert_type": "delay", "severity": "low", "title": "Auth test alert"}
    assert client.post("/api/v1/alerts/", json=payload).status_code == 401
    ok = client.post("/api/v1/alerts/", json=payload,
                     headers={"X-API-Key": "test-secret"})
    assert ok.status_code == 200
    assert client.post(f"/api/v1/alerts/{ok.json()['id']}/resolve").status_code == 401
    monkeypatch.setattr(settings, "write_api_key", "")


def test_station_division_filter(client):
    all_delhi = client.get("/api/v1/stations/", params={"pageSize": 500}).json()
    div = client.get("/api/v1/stations/", params={"division": "Delhi"}).json()
    assert div["total"] >= 1
    assert all(s["division"] == "Delhi" for s in div["stations"])
    assert div["total"] < all_delhi["total"]
    combined = client.get(
        "/api/v1/stations/", params={"division": "Delhi", "zone": "NR"}).json()
    assert combined["total"] == div["total"]


def test_routes_include_category(client):
    routes = client.get("/api/v1/routes").json()["routes"]
    assert routes and all(r["category"] for r in routes)
    assert any(r["category"] == "rajdhani" for r in routes)


def test_auto_alert_rules(client):
    from app.database import db_session
    from app.ingestion import evaluate_auto_alerts
    from app.main import hub

    lt = hub.get("12046")
    assert lt is not None
    original = lt.delay_minutes
    try:
        lt.delay_minutes = 75
        with db_session() as conn:
            evaluate_auto_alerts(conn, hub.snapshot())
            row = conn.execute(
                "SELECT * FROM alerts WHERE reference_id = '12046'"
                " AND alert_type = 'auto-delay' AND status = 'active'"
            ).fetchone()
            assert row is not None and row["severity"] == "critical"
            # Dedup: evaluating again creates no second active alert.
            evaluate_auto_alerts(conn, hub.snapshot())
            n = conn.execute(
                "SELECT COUNT(*) FROM alerts WHERE reference_id = '12046'"
                " AND alert_type = 'auto-delay' AND status = 'active'"
            ).fetchone()[0]
            assert n == 1
        lt.delay_minutes = 0
        with db_session() as conn:
            evaluate_auto_alerts(conn, hub.snapshot())
            left = conn.execute(
                "SELECT COUNT(*) FROM alerts WHERE reference_id = '12046'"
                " AND alert_type = 'auto-delay' AND status = 'active'"
            ).fetchone()[0]
            assert left == 0  # auto-resolved when delay clears
    finally:
        lt.delay_minutes = original


def test_dataset_scale(client):
    # Seeded DEMO sample expanded beyond the original 17-train dataset.
    ov = client.get("/api/v1/overview").json()
    assert ov["total_trains"] >= 100
    assert ov["total_stations"] >= 100


def test_frame_codec_roundtrip():
    from app.simulation import encode_frame
    frame = encode_frame("12951", 72.8282, 18.972, 123.45, 42)
    assert len(frame) == 16
    train, lng, lat, heading, delay = struct.unpack(">iiiHH", frame)
    assert train == 12951 and delay == 42
    assert lng == round(72.8282 * 100000) and lat == round(18.972 * 100000)


def test_health_reports_simulator_liveness(client):
    body = client.get("/api/v1/health").json()
    assert body["status"] == "healthy"
    sim = body["simulator"]
    assert sim["status"] == "healthy" and sim["last_tick_at"]
    assert sim["error_count"] == 0 and sim["last_error"] is None
    prov = [p for p in body["providers"] if "simulator" in p["name"]][0]
    assert prov["status"] == "healthy"


def test_health_degrades_and_returns_503_when_ticks_stall(client):
    """A stalled simulator must stop reporting green (docker healthcheck)."""
    from datetime import datetime, timedelta, timezone

    from app.main import hub

    original = hub.last_tick_at
    try:
        hub.last_tick_at = datetime.now(timezone.utc) - timedelta(seconds=120)
        r = client.get("/api/v1/health")
        assert r.status_code == 503
        assert r.json()["status"] == "unhealthy"
        assert r.json()["simulator"]["status"] == "unhealthy"
    finally:
        hub.last_tick_at = original


def test_simulator_loop_survives_a_failed_tick(monkeypatch):
    """The loop used to die silently on the first exception."""
    import asyncio

    from app import main as main_module

    calls = {"n": 0}

    def boom(_seconds):
        calls["n"] += 1
        raise RuntimeError("database is locked")

    monkeypatch.setattr(main_module.hub, "tick", boom)
    monkeypatch.setattr(main_module.settings, "tick_seconds", 0.01)
    errors_before = main_module.hub.error_count

    async def run():
        task = asyncio.create_task(main_module.simulator_loop())
        await asyncio.sleep(0.1)
        task.cancel()
        with __import__("contextlib").suppress(asyncio.CancelledError):
            await task

    try:
        asyncio.run(run())
        assert calls["n"] >= 3  # kept looping instead of dying on the first error
        assert main_module.hub.error_count >= errors_before + 3
        assert "database is locked" in (main_module.hub.last_error or "")
    finally:  # leave the shared hub clean for order-independent tests
        main_module.hub.error_count = errors_before
        main_module.hub.last_error = None
        main_module.hub.last_error_at = None


def test_delay_model_stays_realistic_over_an_hour():
    """Regression: a per-tick random walk pinned 110/111 trains at the 150 min
    cap after one hour and flooded the auto-alert board."""
    from app.database import connect, init_db, seed_if_empty
    from app.simulation import DELAY_CEIL, TelemetryHub

    conn = connect()
    try:
        init_db(conn)
        seed_if_empty(conn)
        hub = TelemetryHub()
        hub.load(conn)
    finally:
        conn.close()
    for _ in range(1800):  # 1 hour at the 2 s tick
        hub.tick(2.0)
    delays = [lt.delay_minutes for lt in hub.snapshot()]
    mean = sum(delays) / len(delays)
    delayed = sum(1 for d in delays if d >= 30)
    assert mean < 30, f"mean delay {mean:.1f} min after 1 h is not realistic"
    assert delayed < len(delays) * 0.25, f"{delayed}/{len(delays)} trains delayed after 1 h"
    assert all(d < DELAY_CEIL for d in delays)
    assert any(d < 10 for d in delays)  # fleet is not uniformly late


def test_delay_model_is_tick_rate_independent():
    """Same simulated hour, different tick sizes -> comparable fleet delay.

    Exercises the delay process directly (one chain per seed) so this stays a
    fast test, unlike driving 111 trains through 7,200 ticks.
    """
    import random

    from app.simulation import LiveTrain, TelemetryHub

    hub = TelemetryHub()

    def mean_delay(tick_seconds: float, seeds: int = 8) -> float:
        finals = []
        for seed in range(seeds):
            lt = LiveTrain(train_number=str(12951 + seed), points=[], cum=[],
                           total_km=0.0, stop_distances=[],
                           rng=random.Random(seed + 7), delay_minutes=25)
            for _ in range(int(3600 / tick_seconds)):
                hub._advance_delay(lt, tick_seconds / 60.0)
            finals.append(lt.delay_minutes)
        return sum(finals) / len(finals)

    slow, fast = mean_delay(2.0), mean_delay(0.5)
    assert abs(slow - fast) < 8, f"2 s tick -> {slow:.1f} min, 0.5 s tick -> {fast:.1f} min"


def test_train_stops_station_index_exists():
    from app.database import connect

    conn = connect()
    try:
        names = {r[1] for r in conn.execute("PRAGMA index_list(train_stops)")}
    finally:
        conn.close()
    assert "idx_train_stops_station" in names


def test_page_size_alias_is_rejected(client):
    """?page_size= bypassed the le=500 cap; only ?pageSize= is supported."""
    assert client.get("/api/v1/trains/", params={"page_size": 100000}).status_code == 200
    r = client.get("/api/v1/trains/?page_size=100000")
    assert r.json()["pageSize"] <= 500  # unknown param ignored, cap still enforced
    assert client.get("/api/v1/trains/", params={"pageSize": 100000}).status_code == 422


def test_station_list_filters_paginates_and_counts_in_sql(client):
    # Filters are applied in SQL now; totals must still describe the whole match.
    sr = client.get("/api/v1/stations/", params={"zone": "SR"}).json()
    assert sr["total"] >= 5
    assert all(s["zone"] == "SR" for s in sr["stations"])

    div = client.get("/api/v1/stations/", params={"zone": "NR", "division": "Ambala"}).json()
    assert div["total"] >= 1
    assert all(s["zone"] == "NR" and s["division"] == "Ambala" for s in div["stations"])

    page1 = client.get("/api/v1/stations/", params={"pageSize": 10, "page": 1}).json()
    page2 = client.get("/api/v1/stations/", params={"pageSize": 10, "page": 2}).json()
    assert len(page1["stations"]) == 10 and len(page2["stations"]) == 10
    assert not ({s["code"] for s in page1["stations"]} & {s["code"] for s in page2["stations"]})
    assert page1["total"] == page2["total"] >= 100
    # Ordering is (name, code) across the whole catalog, so pages neither repeat
    # nor skip rows and the concatenation stays sorted.
    everything = client.get("/api/v1/stations/", params={"pageSize": 10000}).json()["stations"]
    names = [s["name"] for s in everything]
    assert names == sorted(names), "station catalog must be ordered by name"
    assert [s["code"] for s in page1["stations"]] == [s["code"] for s in everything[:10]]
    assert [s["code"] for s in page2["stations"]] == [s["code"] for s in everything[10:20]]

    # trains_served is computed for the returned page only, and is real.
    ndls = client.get("/api/v1/stations/", params={"search": "NDLS"}).json()["stations"][0]
    assert ndls["code"] == "NDLS" and ndls["trains_served"] >= 10


def test_station_search_escapes_like_wildcards(client):
    """A literal % or _ must not act as a wildcard (old Python filter matched literally)."""
    everything = client.get("/api/v1/stations/", params={"pageSize": 10000}).json()["total"]
    pct = client.get("/api/v1/stations/", params={"search": "%"}).json()["total"]
    assert pct == 0, f"'%' matched {pct} of {everything} stations — LIKE wildcard leaked"
    underscore = client.get("/api/v1/stations/", params={"search": "_"}).json()["total"]
    assert underscore < everything


def test_station_list_sends_etag_and_revalidates(client):
    r = client.get("/api/v1/stations/", params={"pageSize": 10000})
    assert r.status_code == 200
    etag = r.headers.get("etag")
    assert etag and r.headers.get("cache-control", "").startswith("public")
    again = client.get("/api/v1/stations/", params={"pageSize": 10000},
                       headers={"If-None-Match": etag})
    assert again.status_code == 304 and again.content == b""
    # A different query gets a different validator, so it must not 304.
    other = client.get("/api/v1/stations/", params={"pageSize": 5},
                       headers={"If-None-Match": etag})
    assert other.status_code == 200


def test_analytics_station_traffic_matches_grouped_query(client):
    """The grouped query replaced a per-station correlated subquery; rows must agree."""
    from app.database import db_session

    traffic = client.get("/api/v1/analytics").json()["station_traffic"]
    assert len(traffic) == 10
    assert traffic == sorted(traffic, key=lambda s: (-s["trains"], s["name"]))
    with db_session() as conn:
        expected = [
            {"code": r["code"], "name": r["name"], "trains": r["trains"]}
            for r in conn.execute(
                "SELECT s.code, s.name, COUNT(ts.station_code) AS trains"
                " FROM stations s JOIN train_stops ts ON ts.station_code = s.code"
                " GROUP BY s.code, s.name ORDER BY trains DESC, s.name LIMIT 10")
        ]
    assert traffic == expected
    # Cached view: identical on the next call.
    assert client.get("/api/v1/analytics").json()["station_traffic"] == traffic


def test_zones_are_cached_until_the_dataset_changes(client):
    from app.database import dataset_fingerprint, db_session
    from app.routers import network as network_router

    first = client.get("/api/v1/zones").json()
    assert first["total"] >= 17 and first["zones"][0]["extent"]
    assert client.get("/api/v1/zones").json() == first  # served from cache
    with db_session() as conn:
        conn.execute("DELETE FROM stations WHERE code = 'ZZTEST'")
        conn.commit()
        before = dataset_fingerprint(conn)
        conn.execute(
            "INSERT INTO stations(code, name, zone_id, latitude, longitude)"
            " VALUES ('ZZTEST', 'Zz Test Halt', (SELECT id FROM railway_zones LIMIT 1),"
            " 22.0, 80.0)")
        conn.commit()
        after = dataset_fingerprint(conn)
    assert before != after, "fingerprint must change when the station dataset changes"
    network_router._DERIVED_CACHE.clear()
    with db_session() as conn:
        conn.execute("DELETE FROM stations WHERE code = 'ZZTEST'")
        conn.commit()
    client.get("/api/v1/zones")  # rebuild after the fingerprint change


def test_prune_observations_keeps_recent_rows_only():
    from datetime import datetime, timedelta, timezone

    from app.database import db_session
    from app.ingestion import prune_observations

    now = datetime.now(timezone.utc)
    with db_session() as conn:
        conn.execute("DELETE FROM observations")
        old_ts = (now - timedelta(hours=30)).isoformat()
        new_ts = (now - timedelta(minutes=5)).isoformat()
        rows = [("12951", 19.0, 72.0, 60.0, 90.0, 5, ts, "simulator")
                for ts in (old_ts, old_ts, new_ts)]
        conn.executemany(
            "INSERT INTO observations(train_number, latitude, longitude, speed_kmh,"
            " heading, delay_minutes, observed_at, source) VALUES (?,?,?,?,?,?,?,?)", rows)
        assert conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0] == 3
        assert prune_observations(conn, retention_hours=0) == 0  # disabled
        assert prune_observations(conn, retention_hours=24) == 2
        remaining = conn.execute("SELECT observed_at FROM observations").fetchall()
        assert len(remaining) == 1 and remaining[0][0] == new_ts


def test_health_exposes_observation_retention(client):
    body = client.get("/api/v1/health").json()
    assert body["observation_retention_hours"] > 0


def test_list_endpoints_answer_with_and_without_trailing_slash(client):
    """Proxies normalise paths (Next strips the trailing slash before rewriting),
    and FastAPI's slash redirect points at the internal backend URL — which a
    browser resolves against its own machine. Both forms must serve directly."""
    for path in ("/api/v1/stations", "/api/v1/stations/",
                 "/api/v1/trains", "/api/v1/trains/",
                 "/api/v1/alerts", "/api/v1/alerts/"):
        r = client.get(path, follow_redirects=False)
        assert r.status_code == 200, f"{path} -> {r.status_code} {r.headers.get('location')}"
    same = client.get("/api/v1/stations", params={"pageSize": 5}).json()
    assert same == client.get("/api/v1/stations/", params={"pageSize": 5}).json()
    assert client.post("/api/v1/alerts", json={
        "reference_type": "train", "reference_id": "slash-test",
        "alert_type": "test", "title": "slash test"}).status_code == 200
    assert client.post("/api/v1/alerts/", json={
        "reference_type": "train", "reference_id": "slash-test-2",
        "alert_type": "test", "title": "slash test"}).status_code == 200
