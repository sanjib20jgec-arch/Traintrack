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


# Auto-alert hysteresis: alert at >= 30 min, but only clear below half of that,
# so a train hovering around the threshold cannot flap create/resolve forever.
ALERT_CREATE_MIN = 30
ALERT_CRITICAL_MIN = 60
ALERT_RESOLVE_MIN = 12

PROVIDERS: list[Provider] = [
    Provider("Local telemetry simulator (DEMO)", "simulated", None, True),
    Provider("NTES (authorized feed)", "authorized-feed", None, False),
    Provider("Open-Meteo weather (optional)", "weather", "https://api.open-meteo.com", False),
]


_feed_state: dict[str, object] = {
    "last_successful_fetch": None,
    "last_failure": None,
    "success_count": 0,
    "failure_count": 0,
}


def provider_health(
    hub_tick_count: int, last_tick_at: datetime | None, status: str = "healthy"
) -> list[dict]:
    from .config import settings

    out = []
    for p in PROVIDERS:
        if p.kind == "simulated" and p.is_active:
            out.append({
                "name": p.name, "kind": p.kind, "status": status,
                "is_active": True, "base_url": p.base_url,
                "detail": f"{hub_tick_count} ticks broadcast ({status})",
            })
        elif p.kind == "authorized-feed":
            configured = bool(settings.ntes_feed_url)
            if not configured:
                out.append({
                    "name": p.name, "kind": p.kind, "status": "unconfigured",
                    "is_active": False, "base_url": p.base_url,
                    "detail": "No authorized feed configured (set BR3D_NTES_FEED_URL); provider disabled.",
                })
            else:
                fails = int(_feed_state["failure_count"] or 0)  # type: ignore[arg-type]
                succs = int(_feed_state["success_count"] or 0)  # type: ignore[arg-type]
                feed_status = "healthy" if succs > 0 and fails == 0 else ("degraded" if succs > 0 else "unhealthy")
                out.append({
                    "name": p.name, "kind": p.kind, "status": feed_status,
                    "is_active": True, "base_url": settings.ntes_feed_url,
                    "detail": f"success={succs}, failures={fails}",
                    "last_successful_fetch": _feed_state["last_successful_fetch"],
                    "last_failure": _feed_state["last_failure"],
                })
        elif p.kind == "weather":
            out.append({
                "name": p.name, "kind": p.kind,
                "status": "configured" if settings.weather_enabled else "unconfigured",
                "is_active": bool(settings.weather_enabled), "base_url": p.base_url,
                "detail": ("Enabled via BR3D_WEATHER_ENABLED." if settings.weather_enabled
                           else "Disabled by default; set BR3D_WEATHER_ENABLED=true to enable."),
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


def prune_observations(conn: sqlite3.Connection, retention_hours: float) -> int:
    """Delete simulated observations older than `retention_hours` to bound DB growth."""
    if retention_hours <= 0:
        return 0
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=float(retention_hours))).isoformat()
    cur = conn.execute("DELETE FROM observations WHERE observed_at < ?", (cutoff,))
    if cur.rowcount:
        conn.commit()
    return cur.rowcount


def evaluate_auto_alerts(conn: sqlite3.Connection, trains: list[LiveTrain]) -> int:
    """Phase 10 auto-alert rules (DEMO simulator source only).

    - delay >= 60  -> create (deduped) `auto-delay` alert, severity critical
    - delay >= 30  -> create (deduped) `auto-delay` alert, severity high
    - delay < ALERT_RESOLVE_MIN while an auto-delay alert is active ->
      auto-resolve it
    Returns the number of alerts created/resolved this evaluation.
    Manual alerts (other alert_types) are never touched.
    """
    active_rows = conn.execute(
        "SELECT id, reference_id FROM alerts"
        " WHERE reference_type = 'train' AND alert_type = 'auto-delay' AND status = 'active'"
    ).fetchall()
    active_by_train = {r["reference_id"]: r["id"] for r in active_rows}

    changed = 0
    for lt in trains:
        existing_id = active_by_train.get(lt.train_number)
        if lt.delay_minutes >= ALERT_CREATE_MIN:
            if existing_id is None:
                severity = "critical" if lt.delay_minutes >= ALERT_CRITICAL_MIN else "high"
                conn.execute(
                    "INSERT INTO alerts(reference_type, reference_id, alert_type,"
                    " severity, title, description, status)"
                    " VALUES ('train', ?, 'auto-delay', ?, ?, ?, 'active')",
                    (lt.train_number, severity,
                     f"[AUTO] Train {lt.train_number} delay {round(lt.delay_minutes)} min",
                     "Auto-generated by delay-threshold rule from simulated telemetry (DEMO)."),
                )
                changed += 1
        elif lt.delay_minutes < ALERT_RESOLVE_MIN and existing_id is not None:
            conn.execute(
                "UPDATE alerts SET status = 'resolved', resolved_at = datetime('now')"
                " WHERE id = ?",
                (existing_id,),
            )
            changed += 1
    if changed:
        conn.commit()
    return changed


def apply_feed_observations(
    conn: sqlite3.Connection,
    hub: object,
    records: list[dict],
    source: str = "authorized-feed",
) -> int:
    """Normalize and apply authorized feed observations to the TelemetryHub and archive."""
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()
    applied = 0
    obs_rows: list[tuple] = []
    for rec in records:
        num = str(rec.get("train_number") or "").strip()
        if not num:
            continue
        lt = hub.get(num)  # type: ignore[attr-defined]
        if lt is None:
            continue
        lat = float(rec.get("lat", lt.lat))
        lng = float(rec.get("lng", lt.lng))
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lng <= 180.0):
            continue
        lt.lat = lat
        lt.lng = lng
        if rec.get("speed_kmh") is not None:
            lt.speed_kmh = max(0.0, float(rec["speed_kmh"]))
        if rec.get("heading") is not None:
            lt.heading = float(rec["heading"]) % 360.0
        if rec.get("delay_minutes") is not None:
            lt.delay_minutes = max(-5.0, min(300.0, float(rec["delay_minutes"])))
        lt.last_updated = now_dt
        obs_rows.append((
            num, lt.lat, lt.lng, round(lt.speed_kmh, 1), round(lt.heading, 1),
            int(lt.delay_minutes), str(rec.get("observed_at") or now_iso), source,
        ))
        applied += 1
    if obs_rows:
        conn.executemany(
            "INSERT INTO observations(train_number, latitude, longitude, speed_kmh, heading,"
            " delay_minutes, observed_at, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            obs_rows,
        )
        conn.commit()
    _feed_state["last_successful_fetch"] = now_iso
    _feed_state["success_count"] = int(_feed_state["success_count"] or 0) + 1  # type: ignore[arg-type]
    return applied


def poll_authorized_feed(conn: sqlite3.Connection, hub: object) -> int:
    """Fetch observations from BR3D_NTES_FEED_URL when configured (no scraping)."""
    from .config import settings

    if not settings.ntes_feed_url:
        return 0
    headers = {"Accept": "application/json"}
    if settings.ntes_api_key:
        headers["Authorization"] = f"Bearer {settings.ntes_api_key}"
    try:
        import httpx

        resp = httpx.get(settings.ntes_feed_url, headers=headers, timeout=8.0)
        resp.raise_for_status()
        body = resp.json()
        records = body.get("trains", body) if isinstance(body, dict) else body
        if not isinstance(records, list):
            raise ValueError("Feed payload must be a JSON list or {'trains': [...]}")
        return apply_feed_observations(conn, hub, records)
    except Exception:
        _feed_state["last_failure"] = datetime.now(timezone.utc).isoformat()
        _feed_state["failure_count"] = int(_feed_state["failure_count"] or 0) + 1  # type: ignore[arg-type]
        return 0
