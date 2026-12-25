"""Provider registry/health + simulated observation archive.

The only active provider is the local DEMO simulator (clearly labelled).
The NTES provider is registered but disabled/unconfigured: no authorized
feed is configured, endpoints are unreachable from this environment, and
the requirements forbid scraping undocumented/protected services.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .simulation import LiveTrain
from .tracks import position_at


@dataclass
class Provider:
    name: str
    kind: str  # 'simulated' | 'authorized-feed'
    base_url: str | None
    is_active: bool


PROVIDERS: list[Provider] = [
    Provider("Local telemetry simulator (DEMO)", "simulated", None, True),
    Provider("NTES (authorized feed)", "authorized-feed", None, False),
    Provider("Open-Meteo weather (optional)", "weather", "https://api.open-meteo.com", False),
]


def provider_health(hub_tick_count: int, last_tick_at: datetime | None) -> list[dict]:
    out = []
    for p in PROVIDERS:
        if p.kind == "simulated" and p.is_active:
            status = "healthy" if last_tick_at is not None else "degraded"
            out.append({
                "name": p.name, "kind": p.kind, "status": status,
                "is_active": True, "base_url": p.base_url,
                "detail": f"{hub_tick_count} ticks broadcast (2s interval)",
            })
        elif p.kind == "weather":
            from .config import settings

            out.append({
                "name": p.name, "kind": p.kind,
                "status": "configured" if settings.weather_enabled else "unconfigured",
                "is_active": bool(settings.weather_enabled), "base_url": p.base_url,
                "detail": ("Enabled via BR3D_WEATHER_ENABLED." if settings.weather_enabled
                           else "Disabled by default; set BR3D_WEATHER_ENABLED=true to enable."),
            })
        else:
            out.append({
                "name": p.name, "kind": p.kind, "status": "unconfigured",
                "is_active": False, "base_url": p.base_url,
                "detail": "No authorized feed configured; provider disabled.",
            })
    return out


def record_observations(conn: sqlite3.Connection, trains: list[LiveTrain]) -> None:
    now = datetime.now(timezone.utc).isoformat()
    conn.executemany(
        "INSERT INTO observations(train_number, latitude, longitude, speed_kmh, heading,"
        " delay_minutes, observed_at, source) VALUES (?, ?, ?, ?, ?, ?, ?, 'simulator')",
        [(lt.train_number, lt.lat, lt.lng, round(lt.speed_kmh, 1), round(lt.heading, 1),
          int(lt.delay_minutes), now) for lt in trains],
    )
    conn.commit()


def historical_session(
    conn: sqlite3.Connection, lt: LiveTrain | None, train_number: str, minutes: int
) -> dict:
    """Replay points: `recorded` from the observation archive when enough
    points exist, else `reconstructed` by walking the route backwards."""
    minutes = max(1, min(24 * 60, int(minutes)))
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()
    rows = conn.execute(
        "SELECT latitude, longitude, speed_kmh, heading, delay_minutes, observed_at"
        " FROM observations WHERE train_number = ? AND observed_at >= ?"
        " ORDER BY observed_at ASC",
        (train_number, cutoff),
    ).fetchall()
    if len(rows) >= 5:
        return {
            "train_number": train_number, "minutes": minutes, "basis": "recorded",
            "points": [
                {"lat": r["latitude"], "lng": r["longitude"], "speed_kmh": r["speed_kmh"],
                 "heading": r["heading"], "delay_minutes": r["delay_minutes"],
                 "timestamp": r["observed_at"]}
                for r in rows
            ],
        }
    # Reconstructed: backwards along route at current speed (DEMO only).
    points = []
    if lt is not None and lt.total_km > 0:
        step_km = max(lt.avg_speed_kmh, 1.0) * (minutes / 60.0) / 30.0
        now = datetime.now(timezone.utc)
        for i in range(30, -1, -1):
            d = lt.progress_km - step_km * i
            d = max(0.0, min(lt.total_km, d))
            (lat, lng), heading, _ = position_at(lt.points, d)
            ts = now - timedelta(minutes=minutes * i / 30.0)
            points.append({"lat": lat, "lng": lng, "speed_kmh": lt.avg_speed_kmh,
                           "heading": heading, "delay_minutes": int(lt.delay_minutes),
                           "timestamp": ts.isoformat()})
    return {"train_number": train_number, "minutes": minutes,
            "basis": "reconstructed", "points": points}
