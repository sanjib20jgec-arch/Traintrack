"""Reference/weather cache correctness regressions."""
from __future__ import annotations

from pathlib import Path

import httpx

from app.config import settings
from app.database import connect, init_db, seed_if_empty
from app.routers import network


def test_weather_cache_separates_nearby_stations(tmp_path: Path, monkeypatch):
    db_path = tmp_path / "weather.db"
    conn = connect(db_path)
    try:
        init_db(conn)
        seed_if_empty(conn)
        ndls = conn.execute(
            "SELECT latitude, longitude FROM stations WHERE code = 'NDLS'"
        ).fetchone()
        nearby_lat = ndls["latitude"] + 0.0001
        conn.execute(
            "UPDATE stations SET latitude = ?, longitude = ? WHERE code = 'MMCT'",
            (nearby_lat, ndls["longitude"]),
        )
        conn.commit()
    finally:
        conn.close()
    monkeypatch.setattr(settings, "db_path", db_path)
    monkeypatch.setattr(settings, "weather_enabled", True)
    monkeypatch.setattr(settings, "weather_base_url", "https://weather.example")
    network._weather_cache.clear()
    calls = []

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"current": {
                "time": "2026-12-26T08:00", "temperature_2m": 25.0,
                "weather_code": 1, "wind_speed_10m": 5.0, "wind_direction_10m": 90,
            }}

    def fake_get(url, params, timeout):
        calls.append((url, params, timeout))
        return FakeResponse()

    monkeypatch.setattr(httpx, "get", fake_get)
    try:
        first = network.weather(station="NDLS", lat=None, lng=None)
        second = network.weather(station="MMCT", lat=None, lng=None)
        assert len(calls) == 2
        assert first["station"] == "NDLS"
        assert second["station"] == "MMCT"
        assert second["lat"] == nearby_lat
        cached = network.weather(station="MMCT", lat=None, lng=None)
        assert cached["lat"] == nearby_lat
        assert cached["station_name"] == second["station_name"]
        assert len(calls) == 2
    finally:
        network._weather_cache.clear()
