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
    assert ov["total_zones"] == 17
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
