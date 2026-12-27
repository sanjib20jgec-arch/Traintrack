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


def test_metrics_expose_cache_and_storage_growth(client):
    response = client.get("/metrics")
    assert response.status_code == 200
    assert "traintrack_cache_hits_total" in response.text
    assert "traintrack_cache_memory_entries" in response.text
    assert "traintrack_storage_database_bytes" in response.text
    assert "traintrack_storage_observation_count" in response.text
    assert "traintrack_storage_alert_count" in response.text
    assert "traintrack_storage_resolved_alert_count" in response.text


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
    # A fresh test database has no synthetic history to fall back on.
    assert body["basis"] in ("recorded", "unavailable")
    assert body["basis"] != "reconstructed"
    if body["basis"] == "recorded":
        assert body["points"] and body["recorded"] is True
    else:
        assert body["points"] == []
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


def test_station_pages_are_bounded_and_etag_revalidates(client):
    first = client.get("/api/v1/stations/", params={"page": 1, "pageSize": 500})
    assert first.status_code == 200
    assert len(first.json()["stations"]) <= 500
    etag = first.headers["ETag"]
    cached = client.get(
        "/api/v1/stations/", params={"page": 1, "pageSize": 500},
        headers={"If-None-Match": etag},
    )
    assert cached.status_code == 304
    assert cached.headers["ETag"] == etag
    second = client.get("/api/v1/stations/", params={"page": 2, "pageSize": 500})
    assert second.status_code == 200
    assert not ({row["code"] for row in first.json()["stations"]}
                & {row["code"] for row in second.json()["stations"]})
    assert client.get("/api/v1/stations/", params={"pageSize": 501}).status_code == 422


def test_train_sql_filters_sorting_and_pagination(client):
    delayed = client.get("/api/v1/trains/", params={"status": "delayed", "pageSize": 500}).json()
    assert all(row["status"] == "delayed" for row in delayed["trains"])
    assert delayed["total"] == len(delayed["trains"])
    by_zone = client.get("/api/v1/trains/", params={"zone": "wr", "pageSize": 500}).json()
    assert by_zone["total"] >= 2
    assert all(row["zone"] == "WR" for row in by_zone["trains"])
    first = client.get(
        "/api/v1/trains/", params={"page": 1, "pageSize": 10, "sort": "name"},
    ).json()
    second = client.get(
        "/api/v1/trains/", params={"page": 2, "pageSize": 10, "sort": "name"},
    ).json()
    names = [row["train_name"] for row in first["trains"] + second["trains"]]
    assert names == sorted(names)
    assert not ({row["train_number"] for row in first["trains"]}
                & {row["train_number"] for row in second["trains"]})
    delays = client.get(
        "/api/v1/trains/", params={"pageSize": 500, "sort": "delay", "order": "desc"},
    ).json()["trains"]
    assert [row["delay_minutes"] for row in delays] == sorted(
        [row["delay_minutes"] for row in delays], reverse=True,
    )


def test_zones_and_routes(client):
    zones = client.get("/api/v1/zones").json()
    assert zones["total"] == 17
    er = next(z for z in zones["zones"] if z["code"] == "ER")
    assert er["divisions"] and er["station_count"] >= 3
    routes = client.get("/api/v1/routes").json()
    assert len(routes["routes"]) >= 17
    assert all(rt["source"] in ("schematic", "mixed", "osm") for rt in routes["routes"])


def test_reference_revision_invalidates_zone_cache(client):
    from app.database import bump_reference_revision, db_session, reference_revision

    before = client.get("/api/v1/zones").json()
    original = next(zone["name"] for zone in before["zones"] if zone["code"] == "ER")
    with db_session() as conn:
        original_revision = reference_revision(conn)
    try:
        with db_session() as conn:
            conn.execute("UPDATE railway_zones SET name = ? WHERE code = 'ER'", (original + " [test]",))
            bump_reference_revision(conn)
        after = client.get("/api/v1/zones").json()
        assert next(zone["name"] for zone in after["zones"] if zone["code"] == "ER") == original + " [test]"
    finally:
        with db_session() as conn:
            conn.execute("UPDATE railway_zones SET name = ? WHERE code = 'ER'", (original,))
            conn.execute(f"PRAGMA user_version = {original_revision}")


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


def test_websocket_disconnect_removes_subscriber(client):
    from app.main import hub

    before = len(hub.subscribers)
    with client.websocket_connect("/api/v1/stream") as ws:
        assert len(hub.subscribers) == before + 1
        assert len(ws.receive_bytes()) >= 16
    assert len(hub.subscribers) == before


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


def test_production_defaults_closed_without_credentials(client, monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "write_api_key", "")
    monkeypatch.setattr(settings, "admin_api_key", "")
    monkeypatch.setattr(settings, "jwt_secret", "")
    payload = {"reference_type": "train", "reference_id": "12047",
               "alert_type": "delay", "severity": "low", "title": "Production auth test"}
    assert client.post("/api/v1/alerts/", json=payload).status_code == 401
    assert client.get("/api/v1/health").status_code == 200
    me = client.get("/api/v1/auth/me").json()
    assert me["enforced"] is True and me["role"] == "viewer"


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
    train, lng, lat, heading, delay = struct.unpack(">iiiHh", frame)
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


def test_list_endpoints_accept_without_trailing_slash_no_redirect(client):
    """Next.js proxy strips trailing slashes; FastAPI must not 307-redirect to backend host."""
    for path in ("/api/v1/trains", "/api/v1/trains/", "/api/v1/stations", "/api/v1/stations/",
                 "/api/v1/alerts", "/api/v1/alerts/"):
        r = client.get(path, follow_redirects=False)
        assert r.status_code == 200, f"{path} returned {r.status_code}"


def test_prune_observations_respects_retention_hours(client):
    from datetime import datetime, timedelta, timezone

    from app.database import db_session
    from app.ingestion import prune_observations

    now = datetime.now(timezone.utc)
    old_ts = (now - timedelta(hours=72)).isoformat()
    fresh_ts = (now - timedelta(hours=1)).isoformat()
    with db_session() as conn:
        conn.execute("DELETE FROM observations")
        conn.execute(
            "INSERT INTO observations(train_number, latitude, longitude, speed_kmh,"
            " heading, delay_minutes, observed_at, source)"
            " VALUES ('12951', 20.0, 75.0, 90.0, 0.0, 0, ?, 'simulator')",
            (old_ts,),
        )
        conn.execute(
            "INSERT INTO observations(train_number, latitude, longitude, speed_kmh,"
            " heading, delay_minutes, observed_at, source)"
            " VALUES ('12951', 20.1, 75.1, 90.0, 0.0, 0, ?, 'simulator')",
            (fresh_ts,),
        )
        conn.commit()
        deleted = prune_observations(conn, 48.0)
        remaining = conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
    assert deleted == 1
    assert remaining == 1


def test_rate_limiter_evicts_when_full():
    from app.ratelimit import TokenBucketLimiter

    lim = TokenBucketLimiter(capacity=5, refill_per_second=1.0, max_buckets=3, stale_seconds=0.0)
    for i in range(10):
        assert lim.allow(f"10.0.0.{i}")
    assert len(lim._buckets) <= 3


def test_rate_limiter_uses_distributed_counter_when_available(monkeypatch):
    from app.ratelimit import TokenBucketLimiter

    calls = []

    def distributed(key, window_seconds=60):
        calls.append((key, window_seconds))
        return 2

    monkeypatch.setattr("app.cache.cache.incr_window", distributed)
    limiter = TokenBucketLimiter(capacity=1, refill_per_second=0)
    assert limiter.allow("192.0.2.1") is False
    assert calls == [("rl:192.0.2.1", 60)]


def test_rate_limit_middleware_returns_retryable_429(client, monkeypatch):
    import app.cache as cache_module
    from app import middleware
    from app.cache import CacheService
    from app.ratelimit import TokenBucketLimiter

    monkeypatch.setattr(cache_module, "cache", CacheService(""))
    monkeypatch.setattr(middleware, "limiter", TokenBucketLimiter(capacity=1, refill_per_second=0))
    assert client.get("/api/v1/health").status_code == 200
    response = client.get("/api/v1/health")
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "60"
    assert "Rate limit exceeded" in response.json()["detail"]


def test_shift_hhmm_midnight_rollover():
    from app.routers.helpers import shift_hhmm

    assert shift_hhmm("10:15", 20) == "10:35"
    assert shift_hhmm("22:30", 120) == "00:30 (+1d)"
    assert shift_hhmm(None, 30) is None


def test_create_alert_rejects_invalid_severity_or_reference_type(client):
    r1 = client.post("/api/v1/alerts", json={
        "reference_type": "invalid", "reference_id": "12951",
        "severity": "medium", "title": "Bad ref",
    })
    assert r1.status_code == 422
    r2 = client.post("/api/v1/alerts", json={
        "reference_type": "train", "reference_id": "12951",
        "severity": "Hihg", "title": "Typo severity",
    })
    assert r2.status_code == 422


def test_cache_service_in_memory_ttl():
    from app.cache import CacheService

    c = CacheService("")
    assert c.backend == "in-memory"
    c.set_json("k1", {"ok": True}, ttl_seconds=60.0)
    assert c.get_json("k1") == {"ok": True}
    c.set_json("k2", {"expired": True}, ttl_seconds=-1.0)
    assert c.get_json("k2") is None
    snapshot = c.snapshot()
    assert snapshot["hits"] == 1
    assert snapshot["misses"] == 1
    assert snapshot["sets"] == 2
    assert snapshot["memory_entries"] >= 1


def test_rbac_jwt_and_api_keys(client, monkeypatch):
    from app.auth import issue_jwt
    from app.config import settings

    monkeypatch.setattr(settings, "jwt_secret", "test-secret-key")
    monkeypatch.setattr(settings, "write_api_key", "op-key")
    monkeypatch.setattr(settings, "admin_api_key", "adm-key")

    # Anonymous viewer cannot write or ingest
    assert client.get("/api/v1/auth/me").json()["role"] == "viewer"
    assert client.post("/api/v1/alerts", json={
        "reference_type": "train", "reference_id": "12951",
        "severity": "medium", "title": "Unauth",
    }).status_code == 401

    # Operator JWT can create alert, but cannot call admin-only /network/ingest
    op_tok = issue_jwt("op1", "operator", "test-secret-key")
    assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {op_tok}"}).json()["role"] == "operator"
    assert client.post(
        "/api/v1/network/ingest",
        json={"trains": []},
        headers={"Authorization": f"Bearer {op_tok}"},
    ).status_code == 403

    # Admin key can call /network/ingest
    r = client.post(
        "/api/v1/network/ingest",
        json={"trains": [{"train_number": "12951", "lat": 21.1, "lng": 73.2, "delay_minutes": 9}]},
        headers={"X-API-Key": "adm-key"},
    )
    assert r.status_code == 200
    assert r.json()["applied"] == 1



