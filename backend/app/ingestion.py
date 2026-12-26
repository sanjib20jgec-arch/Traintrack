"""Provider registry/health + simulated observation archive.

The only active provider is the local DEMO simulator (clearly labelled).
The NTES provider is registered but disabled/unconfigured: no authorized
feed is configured, endpoints are unreachable from this environment, and
the requirements forbid scraping undocumented/protected services.
"""
from __future__ import annotations

import math
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from .anomalies import evaluate_anomaly_alerts  # noqa: F401  (re-exported for callers)
from .rules import load_rules
from .simulation import LiveTrain
from .tracks import haversine_km, is_valid_coordinate, nearest_arc_distance


@dataclass
class Provider:
    name: str
    kind: str  # 'simulated' | 'authorized-feed' | 'weather'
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
    # Circuit breaker for the authorized-feed poller.
    "consecutive_failures": 0,
    "circuit_open_until": 0.0,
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
                fails = int(_feed_state["failure_count"] or 0)
                succs = int(_feed_state["success_count"] or 0)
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


def record_observations(
    conn: sqlite3.Connection, trains: list[LiveTrain], sim_run_id: str | None = None
) -> None:
    now = datetime.now(timezone.utc).isoformat()
    conn.executemany(
        "INSERT INTO observations(train_number, latitude, longitude, speed_kmh, heading,"
        " delay_minutes, observed_at, source, sim_run_id) VALUES (?, ?, ?, ?, ?, ?, ?, 'simulator', ?)",
        [(lt.train_number, lt.lat, lt.lng, round(lt.speed_kmh, 1), round(lt.heading, 1),
          int(lt.delay_minutes), now, sim_run_id) for lt in trains],
    )
    conn.commit()


def historical_session(
    conn: sqlite3.Connection, lt: LiveTrain | None, train_number: str, minutes: int,
    sim_run_id: str | None = None,
) -> dict:
    """Return only observations actually present in the archive.

    A route-based reconstruction is deliberately not used as a fallback: it
    would fabricate historical telemetry on a fresh database or after a
    restart. Sparse real observations are returned with ``complete=False``;
    when there are none, the response is explicitly ``unavailable``.
    """
    minutes = max(1, min(24 * 60, int(minutes)))
    cutoff = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).isoformat()
    params: list[object] = [train_number, cutoff]
    run_filter = ""
    if sim_run_id:
        run_filter = " AND sim_run_id = ?"
        params.append(sim_run_id)
    rows = conn.execute(
        "SELECT latitude, longitude, speed_kmh, heading, delay_minutes, observed_at"
        " FROM observations WHERE train_number = ? AND observed_at >= ?" + run_filter
        + " ORDER BY observed_at ASC", params,
    ).fetchall()
    points = [
        {"lat": r["latitude"], "lng": r["longitude"], "speed_kmh": r["speed_kmh"],
         "heading": r["heading"], "delay_minutes": r["delay_minutes"],
         "timestamp": r["observed_at"]}
        for r in rows
    ]
    if points:
        return {
            "train_number": train_number, "minutes": minutes, "basis": "recorded",
            "recorded": True, "interpolated": False, "complete": len(points) >= 5,
            "recorded_count": len(points), "points": points,
        }
    return {
        "train_number": train_number, "minutes": minutes, "basis": "unavailable",
        "recorded": False, "interpolated": False, "complete": False,
        "recorded_count": 0, "points": [],
        "detail": "No recorded observations are available for this interval; no historical position was fabricated.",
    }


def replay_at(
    conn: sqlite3.Connection, train_number: str, at: str, sim_run_id: str | None = None
) -> dict:
    """Scrub to an ISO timestamp using recorded observations only.

    If the archive has no bracketing data, return an explicit ``unavailable``
    basis rather than inventing a historical position.
    """
    try:
        target = datetime.fromisoformat(at.replace("Z", "+00:00"))
        if target.tzinfo is None:
            target = target.replace(tzinfo=timezone.utc)
    except (ValueError, AttributeError) as exc:
        raise ValueError("at must be an ISO-8601 timestamp") from exc
    target = target.astimezone(timezone.utc)
    from .config import settings
    cutoff = (target - timedelta(hours=settings.observation_retention_hours)).isoformat()
    params: list[object] = [train_number, cutoff]
    run_filter = ""
    if sim_run_id:
        run_filter = " AND sim_run_id = ?"
        params.append(sim_run_id)
    # A small window on either side is enough to interpolate; the retention
    # prune remains the upper bound on how far back a user can scrub.
    rows = conn.execute(
        "SELECT latitude, longitude, speed_kmh, heading, delay_minutes, observed_at"
        " FROM observations WHERE train_number = ? AND observed_at >= ?" + run_filter
        + " ORDER BY observed_at DESC LIMIT 5000", params,
    ).fetchall()
    rows = list(reversed(rows))
    if not rows:
        return {"train_number": train_number, "basis": "unavailable", "points": [],
                "timestamp": target.isoformat(), "recorded": False}
    before = [r for r in rows if r["observed_at"] <= target.isoformat()]
    after = [r for r in rows if r["observed_at"] >= target.isoformat()]
    if not before or not after:
        return {"train_number": train_number, "basis": "unavailable", "points": [],
                "timestamp": target.isoformat(), "recorded": False,
                "detail": "No recorded observation brackets the requested timestamp."}
    left, right = before[-1], after[0]
    t0 = datetime.fromisoformat(left["observed_at"].replace("Z", "+00:00"))
    t1 = datetime.fromisoformat(right["observed_at"].replace("Z", "+00:00"))
    fraction = 0.0 if t1 == t0 else max(0.0, min(1.0, (target - t0).total_seconds() / (t1 - t0).total_seconds()))
    def lerp(key: str) -> float | None:
        a, b = left[key], right[key]
        if a is None or b is None:
            return a if fraction == 0 else b if fraction == 1 else None
        return float(a) + (float(b) - float(a)) * fraction
    point = {
        "lat": lerp("latitude"), "lng": lerp("longitude"),
        "speed_kmh": lerp("speed_kmh"), "heading": lerp("heading"),
        "delay_minutes": lerp("delay_minutes"), "timestamp": target.isoformat(),
    }
    return {"train_number": train_number, "basis": "recorded", "recorded": True,
            "interpolated": left["observed_at"] != right["observed_at"],
            "timestamp": target.isoformat(), "points": [point]}


def prune_observations(conn: sqlite3.Connection, retention_hours: float) -> int:
    """Delete simulated observations older than `retention_hours`, batched so a
    large WAL does not lock on a single giant DELETE."""
    if retention_hours <= 0:
        return 0
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=float(retention_hours))).isoformat()
    total = 0
    while True:
        cur = conn.execute(
            "DELETE FROM observations WHERE id IN ("
            " SELECT id FROM observations WHERE observed_at < ? LIMIT 5000)", (cutoff,))
        deleted = cur.rowcount
        if deleted == 0:
            break
        conn.commit()
        total += deleted
    return total


def prune_alerts(conn: sqlite3.Connection, retention_hours: float) -> int:
    """Prune old resolved alerts in batches; never delete active alerts."""
    if retention_hours <= 0:
        return 0
    cutoff = (datetime.now(timezone.utc) - timedelta(hours=float(retention_hours))).isoformat()
    total = 0
    while True:
        cur = conn.execute(
            "DELETE FROM alerts WHERE id IN ("
            " SELECT id FROM alerts WHERE status = 'resolved'"
            " AND datetime(COALESCE(resolved_at, created_at)) < datetime(?) LIMIT 5000)", (cutoff,))
        deleted = cur.rowcount
        if deleted == 0:
            break
        conn.commit()
        total += deleted
    return total


def evaluate_auto_alerts(conn: sqlite3.Connection, trains: list[LiveTrain]) -> int:
    """Create/dedupe/resolve delay alerts using persisted, validated rules.

    The active-alert query is bulk (not one query per train). Severity is
    upgraded when a train crosses the critical threshold, while the resolve
    threshold provides hysteresis and prevents alert flapping.
    """
    rules = load_rules(conn)
    warning = rules["delay_warning_min"]
    critical = rules["delay_critical_min"]
    resolve = rules["delay_resolve_min"]
    active_rows = conn.execute(
        "SELECT id, reference_id, severity FROM alerts"
        " WHERE reference_type = 'train' AND alert_type = 'auto-delay' AND status = 'active'"
    ).fetchall()
    active_by_train = {r["reference_id"]: r for r in active_rows}

    changed = 0
    for lt in trains:
        existing = active_by_train.get(lt.train_number)
        if lt.delay_minutes >= warning:
            severity = "critical" if lt.delay_minutes >= critical else "high"
            if existing is None:
                conn.execute(
                    "INSERT INTO alerts(reference_type, reference_id, alert_type,"
                    " severity, title, description, status)"
                    " VALUES ('train', ?, 'auto-delay', ?, ?, ?, 'active')",
                    (lt.train_number, severity,
                     f"[AUTO] Train {lt.train_number} delay {round(lt.delay_minutes)} min",
                     "Auto-generated by delay-threshold rule from simulated telemetry (DEMO)."),
                )
                changed += 1
            elif existing["severity"] != severity:
                conn.execute("UPDATE alerts SET severity = ? WHERE id = ?", (severity, existing["id"]))
                changed += 1
        elif lt.delay_minutes < resolve and existing is not None:
            conn.execute(
                "UPDATE alerts SET status = 'resolved', resolved_at = datetime('now') WHERE id = ?",
                (existing["id"],),
            )
            changed += 1
    if changed:
        conn.commit()
    return changed


def _record_provider_reconciliation(
    conn: sqlite3.Connection, lt: LiveTrain, feed_lat: float, feed_lng: float,
    feed_delay: float, source: str,
) -> None:
    """Persist an explicit conflict instead of silently mixing two providers."""
    from .config import settings

    if source != "authorized-feed" or not settings.ntes_feed_url:
        return
    rules = load_rules(conn)
    distance = haversine_km((lt.lat, lt.lng), (feed_lat, feed_lng))
    delay_delta = abs(float(lt.delay_minutes) - float(feed_delay))
    conflict = (
        distance > rules["provider_mismatch_km"]
        or delay_delta > rules["provider_delay_mismatch_min"]
    )
    existing = conn.execute(
        "SELECT id FROM alerts WHERE reference_type = 'train' AND reference_id = ?"
        " AND alert_type = 'reconciliation:mismatch' AND status = 'active'",
        (lt.train_number,),
    ).fetchone()
    if conflict:
        title = f"[FEED CONFLICT] Train {lt.train_number} provider mismatch"
        description=(
            f"Authorized feed differs from the DEMO simulator by {distance:.1f} km and "
            f"{delay_delta:.1f} min. Values are not presented as consensus; verify the feed."
        )
        if existing is None:
            conn.execute(
                "INSERT INTO alerts(reference_type, reference_id, alert_type, severity,"
                " title, description, status) VALUES ('train', ?, 'reconciliation:mismatch',"
                " 'high', ?, ?, 'active')",
                (lt.train_number, title, description),
            )
        else:
            conn.execute(
                "UPDATE alerts SET title = ?, description = ? WHERE id = ?",
                (title, description, existing["id"]),
            )
        _feed_state["reconciliation_conflicts"] = int(_feed_state.get("reconciliation_conflicts", 0) or 0) + 1
    elif existing is not None:
        conn.execute(
            "UPDATE alerts SET status = 'resolved', resolved_at = datetime('now') WHERE id = ?",
            (existing["id"],),
        )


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
        if not isinstance(rec, dict):
            continue
        num = str(rec.get("train_number") or "").strip()
        if not num:
            continue
        lt = hub.get(num)  # type: ignore[attr-defined]
        if lt is None:
            continue
        try:
            lat = float(rec.get("lat", lt.lat))
            lng = float(rec.get("lng", lt.lng))
            speed = float(rec.get("speed_kmh", lt.speed_kmh))
            heading = float(rec.get("heading", lt.heading))
            delay = float(rec.get("delay_minutes", lt.delay_minutes))
        except (TypeError, ValueError, OverflowError):
            continue
        if not all(math.isfinite(v) for v in (lat, lng, speed, heading, delay)):
            continue
        if not is_valid_coordinate((lat, lng)):
            continue
        observed_raw = rec.get("observed_at")
        if observed_raw:
            try:
                observed_dt = datetime.fromisoformat(str(observed_raw).replace("Z", "+00:00"))
                if observed_dt.tzinfo is None:
                    observed_dt = observed_dt.replace(tzinfo=timezone.utc)
                observed_iso = observed_dt.astimezone(timezone.utc).isoformat()
            except (ValueError, AttributeError):
                # Do not let a malformed upstream timestamp poison replay or
                # make a future observation look like it arrived just now.
                continue
        else:
            observed_iso = now_iso
        _record_provider_reconciliation(conn, lt, lat, lng, delay, source)
        # Keep the previous position for teleport/deviation detection and keep
        # progress on the same route-arc basis as the REST ETA calculations.
        lt.prev_lat, lt.prev_lng = lt.lat, lt.lng
        lt.prev_progress_km = lt.progress_km
        lt.prev_delay_minutes = lt.delay_minutes
        lt.lat, lt.lng = lat, lng
        lt.speed_kmh = max(0.0, min(500.0, speed))
        lt.heading = heading % 360.0
        lt.delay_minutes = max(-5.0, min(300.0, delay))
        if lt.points:
            lt.progress_km = nearest_arc_distance(lt.points, (lat, lng))
        lt.last_seen = now_dt
        obs_rows.append((
            num, lt.lat, lt.lng, round(lt.speed_kmh, 1), round(lt.heading, 1),
            int(lt.delay_minutes), observed_iso, source,
            getattr(hub, "sim_run_id", None),
        ))
        applied += 1
    if obs_rows:
        conn.executemany(
            "INSERT INTO observations(train_number, latitude, longitude, speed_kmh, heading,"
            " delay_minutes, observed_at, source, sim_run_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            obs_rows,
        )
        conn.commit()
    _feed_state["last_successful_fetch"] = now_iso
    _feed_state["success_count"] = int(_feed_state["success_count"] or 0) + 1
    _feed_state["consecutive_failures"] = 0
    return applied


def feed_breaker_open() -> bool:
    """True if the circuit breaker is currently open (feed calls should back off)."""
    return time.monotonic() < float(_feed_state["circuit_open_until"] or 0.0)


def poll_authorized_feed(conn: sqlite3.Connection, hub: object) -> int:
    """Fetch observations from BR3D_NTES_FEED_URL when configured (no scraping).

    Guarded by a circuit breaker: after `feed_max_failures` consecutive
    failures it stops calling the upstream for `feed_cooldown_seconds`, so a
    dead feed cannot hammer the network every poll or wedge the event loop.
    """
    from .config import settings

    if not settings.ntes_feed_url:
        return 0
    if feed_breaker_open():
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
        applied = apply_feed_observations(conn, hub, records)
        return applied
    except Exception:
        _feed_state["last_failure"] = datetime.now(timezone.utc).isoformat()
        _feed_state["failure_count"] = int(_feed_state["failure_count"] or 0) + 1
        _feed_state["consecutive_failures"] = int(_feed_state["consecutive_failures"] or 0) + 1
        if int(_feed_state["consecutive_failures"]) >= settings.feed_max_failures:
            _feed_state["circuit_open_until"] = time.monotonic() + settings.feed_cooldown_seconds
        return 0
