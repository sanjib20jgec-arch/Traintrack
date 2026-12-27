"""Provider registry/health + observation archive.

The local DEMO simulator is the default provider. An explicitly configured,
authorized feed can activate a separate live snapshot; undocumented or
protected services are never scraped.
"""
from __future__ import annotations

import logging
import math
import random
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

from .anomalies import evaluate_anomaly_alerts  # noqa: F401  (re-exported for callers)
from .rules import load_rules
from .simulation import LiveTrain, is_wire_compatible_train_number
from .tracks import haversine_km, is_valid_coordinate, nearest_arc_distance

log = logging.getLogger(__name__)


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
    "last_error_type": None,
}


def reset_feed_state() -> None:
    """Clear process-global poll history when a new application lifespan starts."""
    _feed_state.update({
        "last_successful_fetch": None,
        "last_failure": None,
        "success_count": 0,
        "failure_count": 0,
        "consecutive_failures": 0,
        "circuit_open_until": 0.0,
        "last_error_type": None,
        "reconciliation_conflicts": 0,
    })


def provider_health(
    hub_tick_count: int,
    last_tick_at: datetime | None,
    status: str = "healthy",
    live_mode: bool = False,
) -> list[dict]:
    from .config import settings

    out = []
    for p in PROVIDERS:
        if p.kind == "simulated" and p.is_active:
            if live_mode:
                out.append({
                    "name": p.name, "kind": p.kind, "status": "standby",
                    "is_active": False, "base_url": p.base_url,
                    "detail": "Standby while the authorized feed is active",
                })
            else:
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
                feed_status = authorized_feed_status() if succs > 0 else "unhealthy"
                detail = f"success={succs}, failures={fails}"
                if not live_mode:
                    detail += "; configured, waiting for a valid snapshot"
                if _feed_state.get("last_error_type"):
                    detail += f"; last error={_feed_state['last_error_type']}"
                out.append({
                    "name": p.name, "kind": p.kind, "status": feed_status,
                    # Do not echo query strings or other possible credentials.
                    "is_active": live_mode, "base_url": None,
                    "detail": detail,
                    "last_successful_fetch": _feed_state["last_successful_fetch"],
                    "last_failure": _feed_state["last_failure"],
                    "last_error_type": _feed_state.get("last_error_type"),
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


def authorized_feed_status() -> str:
    """Derive live health from actual feed freshness and recent failures."""
    from .config import settings

    raw = _feed_state.get("last_successful_fetch")
    if not raw:
        return "unhealthy"
    try:
        last = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return "unhealthy"
    age = max(0.0, (datetime.now(timezone.utc) - last.astimezone(timezone.utc)).total_seconds())
    poll_window = max(3.0 * float(settings.ntes_poll_seconds), 1.0)
    failures = int(_feed_state.get("consecutive_failures") or 0)
    circuit_open = time.monotonic() < float(_feed_state.get("circuit_open_until") or 0.0)
    if (age <= max(poll_window, float(settings.health_degraded_seconds))
            and not circuit_open):
        # A recent valid snapshot remains useful through an isolated failed
        # refresh; an open circuit or stale snapshot is the stronger signal.
        return "healthy"
    if age <= max(poll_window, float(settings.health_unhealthy_seconds)) or failures:
        return "degraded"
    return "unhealthy"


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
    conn: sqlite3.Connection,
    lt: LiveTrain | None,
    train_number: str,
    minutes: int,
    sim_run_id: str | None = None,
    source: str | None = None,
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
    source_filter = ""
    if source:
        source_filter = " AND source = ?"
        params.append(source)
    rows = conn.execute(
        "SELECT latitude, longitude, speed_kmh, heading, delay_minutes, observed_at"
        " FROM observations WHERE train_number = ? AND observed_at >= ?"
        + run_filter + source_filter + " ORDER BY observed_at ASC", params,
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
    conn: sqlite3.Connection,
    train_number: str,
    at: str,
    sim_run_id: str | None = None,
    source: str | None = None,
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
    source_filter = ""
    if source:
        source_filter = " AND source = ?"
        params.append(source)
    # A small window on either side is enough to interpolate; the retention
    # prune remains the upper bound on how far back a user can scrub.
    rows = conn.execute(
        "SELECT latitude, longitude, speed_kmh, heading, delay_minutes, observed_at"
        " FROM observations WHERE train_number = ? AND observed_at >= ?"
        + run_filter + source_filter + " ORDER BY observed_at DESC LIMIT 5000", params,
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
        if "delay_minutes" in lt.telemetry_missing:
            continue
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


def _ensure_feed_train_row(conn: sqlite3.Connection, rec: dict, number: str) -> None:
    """Create minimal reference metadata for a previously unknown feed train.

    The row makes the train visible to the existing REST APIs. Unknown route,
    station, and category fields stay explicit instead of being invented.
    """
    def text(keys: tuple[str, ...], default: str = "", limit: int = 200) -> str:
        for key in keys:
            value = rec.get(key)
            if value is not None and str(value).strip():
                return str(value).strip()[:limit]
        return default

    try:
        average_speed = float(rec.get("avg_speed_kmh", 60))
        if not math.isfinite(average_speed):
            average_speed = 60.0
    except (TypeError, ValueError, OverflowError):
        average_speed = 60.0
    average_speed = max(0.0, min(500.0, average_speed))
    conn.execute(
        "INSERT OR IGNORE INTO trains "
        "(train_number, train_name, category, origin_station_code, destination_station_code,"
        " zone_code, avg_speed_kmh, status) VALUES (?, ?, ?, ?, ?, ?, ?, 'active')",
        (
            number,
            text(("train_name", "name"), f"Unknown train {number}"),
            text(("category",), "unknown", 80),
            text(("origin_station_code", "origin", "src"), "UNK", 20),
            text(("destination_station_code", "destination", "dest"), "UNK", 20),
            text(("zone_code", "zone"), "") or None,
            average_speed,
        ),
    )
    conn.execute(
        "INSERT OR IGNORE INTO route_geometry(train_number, geometry_json, source)"
        " VALUES (?, '[]', 'authorized-feed')",
        (number,),
    )


def _new_feed_train(
    hub: object,
    number: str,
    lat: float,
    lng: float,
    speed: float,
    heading: float,
    delay: float,
    observed_at: datetime,
    *,
    template: LiveTrain | None = None,
    telemetry_missing: set[str] | None = None,
    timestamp_source: str = "observation",
) -> LiveTrain:
    """Build a new feed-only train from reference geometry, never DEMO telemetry.

    A fresh object is important: the previous snapshot may still be referenced
    by a REST response or WebSocket sender while this snapshot is being built.
    """
    if template is None:
        template = hub.trains.get(number)  # type: ignore[attr-defined]
        if template is None:
            template = getattr(hub, "feed_trains", {}).get(number)
    points = list(template.points) if template is not None else []
    cum = list(template.cum) if template is not None else []
    total = float(template.total_km) if template is not None else 0.0
    progress = nearest_arc_distance(points, (lat, lng)) if points else 0.0
    return LiveTrain(
        train_number=number,
        points=points,
        cum=cum,
        total_km=total,
        stop_distances=list(template.stop_distances) if template is not None else [],
        progress_km=progress,
        speed_kmh=speed,
        # Average speed is reference metadata, not a substitute for a missing
        # measured speed. Missing measured fields are tracked separately.
        avg_speed_kmh=float(template.avg_speed_kmh) if template is not None else 60.0,
        heading=heading,
        lat=lat,
        lng=lng,
        delay_minutes=delay,
        last_seen=observed_at,
        prev_lat=lat,
        prev_lng=lng,
        rng=random.Random(0),
        source="authorized-feed",
        telemetry_missing=set(telemetry_missing or ()),
        timestamp_source=timestamp_source,
    )


def _complete_snapshot(records: list[dict]) -> bool:
    """Validate every record before any reference row or snapshot is changed.

    Live counts describe the complete response, so silently omitting a bad
    record would under-count the fleet. Optional telemetry may be unknown, but
    identity, position, numeric values, and any supplied timestamp must be valid.
    """
    if not records:
        return False
    seen: set[str] = set()
    for rec in records:
        if not isinstance(rec, dict):
            return False
        # This adapter publishes active, full snapshots only. Do not silently
        # count a cancelled/deleted/inactive entity or reinterpret a differential
        # lifecycle update as a complete active fleet.
        deleted_values = (rec.get("is_deleted"), rec.get("deleted"))
        if any(
            value is True or str(value or "").strip().lower() in {"1", "true", "yes"}
            for value in deleted_values
        ):
            return False
        active = rec.get("active")
        if active in (False, 0) or str(active or "").strip().lower() in {
            "0", "false", "no", "inactive",
        }:
            return False
        for key in ("status", "train_status", "state"):
            value = rec.get(key)
            if value is not None and str(value).strip().lower() in {
                "cancelled", "canceled", "deleted", "inactive", "completed",
                "no_data", "diverted", "rescheduled",
            }:
                return False
        relationship = rec.get("schedule_relationship")
        if relationship is not None and str(relationship).strip() and str(
            relationship
        ).strip().upper() not in {"SCHEDULED", "ACTIVE", "RUNNING"}:
            return False
        number = str(rec.get("train_number") or "").strip()
        if not is_wire_compatible_train_number(number) or number in seen:
            return False
        seen.add(number)
        if any(rec.get(key) is None or (
            isinstance(rec.get(key), str) and not rec[key].strip()
        ) for key in ("lat", "lng")):
            return False
        try:
            lat, lng = float(rec["lat"]), float(rec["lng"])
        except (TypeError, ValueError, OverflowError):
            return False
        if not is_valid_coordinate((lat, lng)):
            return False
        for key in ("speed_kmh", "heading", "delay_minutes"):
            raw = rec.get(key)
            if raw is None or (isinstance(raw, str) and not raw.strip()):
                continue
            try:
                if not math.isfinite(float(raw)):
                    return False
            except (TypeError, ValueError, OverflowError):
                return False
        observed = rec.get("observed_at")
        if observed is not None and not (
            isinstance(observed, str) and not observed.strip()
        ):
            try:
                datetime.fromisoformat(str(observed).replace("Z", "+00:00"))
            except (ValueError, AttributeError):
                return False
    return True


def apply_feed_observations(
    conn: sqlite3.Connection,
    hub: object,
    records: list[dict],
    source: str = "authorized-feed",
    activate: bool = False,
) -> int:
    """Normalize and archive authorized observations.

    Activation is a complete-snapshot operation. Every activated record must
    contain its own coordinates and timestamp semantics; no coordinate, speed,
    heading, or delay is inherited from the DEMO simulator. Optional telemetry
    that is absent is represented as unknown in API/binary output. The previous
    snapshot remains untouched until the new snapshot has been committed.
    """
    if activate and not _complete_snapshot(records):
        # Do not publish a partial snapshot or create reference rows for a
        # response that cannot be represented as a complete live count.
        return 0
    now_dt = datetime.now(timezone.utc)
    now_iso = now_dt.isoformat()
    applied = 0
    obs_rows: list[tuple] = []
    seen: set[str] = set()
    if not hasattr(hub, "feed_trains"):
        hub.feed_trains = {}  # type: ignore[attr-defined]
    old_feed: dict[str, LiveTrain] = hub.feed_trains  # type: ignore[attr-defined]
    next_feed: dict[str, LiveTrain] = {}

    for rec in records:
        if not isinstance(rec, dict):
            continue
        num = str(rec.get("train_number") or "").strip()
        if not is_wire_compatible_train_number(num) or num in seen:
            continue
        existing = old_feed.get(num) if activate else hub.get(num)  # type: ignore[attr-defined]
        sim_template = hub.trains.get(num)  # type: ignore[attr-defined]
        if existing is None and not activate:
            # Legacy reconciliation callers never created unknown trains.
            continue

        missing: set[str] = set()
        if activate:
            # In particular, do not use sim_template.lat/lng here. A feed record
            # without coordinates is incomplete, not a reason to borrow a DEMO
            # position and relabel it as authorized live telemetry.
            if any(rec.get(key) is None or (
                isinstance(rec.get(key), str) and not rec[key].strip()
            ) for key in ("lat", "lng")):
                continue
            try:
                lat = float(rec["lat"])
                lng = float(rec["lng"])
            except (TypeError, ValueError, OverflowError):
                continue
            values: dict[str, float] = {}
            valid_optional = True
            for key in ("speed_kmh", "heading", "delay_minutes"):
                raw = rec.get(key)
                if raw is None or (isinstance(raw, str) and not raw.strip()):
                    missing.add(key)
                    values[key] = 0.0
                    continue
                try:
                    values[key] = float(raw)
                except (TypeError, ValueError, OverflowError):
                    valid_optional = False
                    break
            if not valid_optional:
                continue
            speed = values["speed_kmh"]
            heading = values["heading"]
            delay = values["delay_minutes"]
        else:
            # Preserve the old reconciliation API's partial-update behavior,
            # but only fall back to an existing observation, never a template.
            if existing is None:
                continue
            try:
                lat = float(rec.get("lat", existing.lat))
                lng = float(rec.get("lng", existing.lng))
                speed = float(rec.get("speed_kmh", existing.speed_kmh))
                heading = float(rec.get("heading", existing.heading))
                delay = float(rec.get("delay_minutes", existing.delay_minutes))
            except (TypeError, ValueError, OverflowError):
                continue

        if not all(math.isfinite(v) for v in (lat, lng, speed, heading, delay)):
            continue
        if not is_valid_coordinate((lat, lng)):
            continue

        observed_raw = rec.get("observed_at")
        timestamp_source = "observation"
        if observed_raw is None or (
            isinstance(observed_raw, str) and not observed_raw.strip()
        ):
            observed_dt = now_dt
            observed_iso = now_iso
            # A fetch timestamp is useful for diagnostics, but it is not an
            # upstream observation timestamp and must not claim freshness.
            timestamp_source = "ingestion"
        else:
            try:
                observed_dt = datetime.fromisoformat(str(observed_raw).replace("Z", "+00:00"))
                if observed_dt.tzinfo is None:
                    observed_dt = observed_dt.replace(tzinfo=timezone.utc)
                observed_dt = observed_dt.astimezone(timezone.utc)
                observed_iso = observed_dt.isoformat()
            except (ValueError, AttributeError):
                # A malformed upstream timestamp must not look like a fresh
                # observation or poison replay.
                continue

        if activate:
            _ensure_feed_train_row(conn, rec, num)
            # Reconciliation is only against the simulator reference train,
            # never against the previous authorized snapshot.
            if sim_template is not None and "delay_minutes" not in missing:
                _record_provider_reconciliation(
                    conn, sim_template, lat, lng, delay, source,
                )
            lt = _new_feed_train(
                hub, num, lat, lng, speed, heading, delay, observed_dt,
                template=sim_template or existing,
                telemetry_missing=missing,
                timestamp_source=timestamp_source,
            )
            next_feed[num] = lt
        else:
            lt = existing
            lt.prev_lat, lt.prev_lng = lt.lat, lt.lng
            lt.prev_progress_km = lt.progress_km
            lt.prev_delay_minutes = lt.delay_minutes
            lt.telemetry_missing = set()
            if lt.source == "authorized-feed":
                lt.timestamp_source = timestamp_source

        lt.wrapped = False
        lt.lat, lt.lng = lat, lng
        lt.speed_kmh = max(0.0, min(500.0, speed))
        lt.heading = heading % 360.0
        lt.delay_minutes = max(-5.0, min(300.0, delay))
        if lt.points:
            lt.progress_km = nearest_arc_distance(lt.points, (lat, lng))
        lt.last_seen = observed_dt if activate else now_dt
        if activate:
            lt.source = source
        obs_rows.append((
            num, lt.lat, lt.lng,
            None if "speed_kmh" in missing else round(lt.speed_kmh, 1),
            None if "heading" in missing else round(lt.heading, 1),
            None if "delay_minutes" in missing else int(lt.delay_minutes),
            observed_iso, source,
            None if activate else getattr(hub, "sim_run_id", None),
        ))
        seen.add(num)
        applied += 1

    if obs_rows:
        conn.executemany(
            "INSERT INTO observations(train_number, latitude, longitude, speed_kmh, heading,"
            " delay_minutes, observed_at, source, sim_run_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            obs_rows,
        )
        conn.commit()
    if activate and seen:
        # Publish only a fully validated, newly built dictionary. Empty or
        # wholly invalid responses never reach this branch.
        replace = getattr(hub, "replace_feed_snapshot", None)
        if callable(replace):
            replace(next_feed, now_dt)
        else:  # small test-double compatibility
            hub.feed_trains = next_feed  # type: ignore[attr-defined]
            hub.live_mode = True  # type: ignore[attr-defined]
            hub.last_feed_at = now_dt  # type: ignore[attr-defined]
    if not activate or seen:
        _feed_state["last_successful_fetch"] = now_iso
        _feed_state["success_count"] = int(_feed_state["success_count"] or 0) + 1
        _feed_state["consecutive_failures"] = 0
    return applied


def feed_breaker_open() -> bool:
    """True if the circuit breaker is currently open (feed calls should back off)."""
    return time.monotonic() < float(_feed_state["circuit_open_until"] or 0.0)


def feed_state_snapshot() -> dict:
    """Return operational feed state without credentials or upstream payloads."""
    from .config import settings

    return {
        "configured": bool(settings.ntes_feed_url),
        "last_successful_fetch": _feed_state.get("last_successful_fetch"),
        "last_failure": _feed_state.get("last_failure"),
        "success_count": int(_feed_state.get("success_count") or 0),
        "failure_count": int(_feed_state.get("failure_count") or 0),
        "consecutive_failures": int(_feed_state.get("consecutive_failures") or 0),
        "circuit_open": feed_breaker_open(),
        "last_error_type": _feed_state.get("last_error_type"),
    }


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

        parsed = urlsplit(settings.ntes_feed_url)
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname
                or parsed.username or parsed.password):
            raise ValueError("Authorized feed URL must be HTTP(S) without embedded credentials")
        timeout = max(0.1, float(getattr(settings, "feed_timeout_seconds", 8.0)))
        max_records = max(1, int(getattr(settings, "feed_max_records", 50000)))
        resp = httpx.get(settings.ntes_feed_url, headers=headers, timeout=timeout)
        resp.raise_for_status()
        body = resp.json()
        if isinstance(body, dict):
            incrementality = body.get("incrementality")
            if incrementality is not None and str(incrementality).strip().upper() not in {
                "FULL", "FULL_DATASET",
            }:
                raise ValueError("Only FULL_DATASET authorized snapshots are supported")
        records = body.get("trains", body) if isinstance(body, dict) else body
        if not isinstance(records, list):
            raise ValueError("Feed payload must be a JSON list or {'trains': [...]}")
        if not records:
            raise ValueError("Feed returned an empty train snapshot")
        if len(records) > max_records:
            raise ValueError(f"Feed snapshot exceeds the {max_records}-record limit")
        applied = apply_feed_observations(conn, hub, records, activate=True)
        if applied == 0:
            raise ValueError("Feed contained no valid train observations")
        _feed_state["last_error_type"] = None
        _feed_state["circuit_open_until"] = 0.0
        return applied
    except Exception as exc:
        # Keep credentials and upstream URLs out of health/log payloads. The
        # exception type is enough for operators to diagnose configuration vs
        # transport/validation failures without leaking a bearer token.
        _feed_state["last_failure"] = datetime.now(timezone.utc).isoformat()
        _feed_state["last_error_type"] = type(exc).__name__
        _feed_state["failure_count"] = int(_feed_state["failure_count"] or 0) + 1
        _feed_state["consecutive_failures"] = int(_feed_state["consecutive_failures"] or 0) + 1
        if int(_feed_state["consecutive_failures"]) >= settings.feed_max_failures:
            _feed_state["circuit_open_until"] = time.monotonic() + settings.feed_cooldown_seconds
        log.warning("authorized feed poll failed (%s)", type(exc).__name__)
        return 0
