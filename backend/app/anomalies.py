"""Anomaly detection for the live DEMO fleet (W4).

Operates on the in-memory `LiveTrain` bookkeeping fields maintained by the
simulator each tick and raises *typed, deduped* alerts of type
`anomaly:<subtype>`. Each subtype is independent so two anomalies can be open
for the same train at once (e.g. a delayed train that is also off-route).

Detected subtypes:
  - teleport   : moved farther in one tick than physically plausible
  - ghost      : no meaningful movement for a long time while not at a station
  - stuck      : dwelling at a station far longer than the scheduled dwell
  - deviation  : position is off the route polyline (away from any stop)
  - delay_spike: delay jumped implausibly in a single tick

All thresholds come from `simulation` so they can be tuned in one place.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

from .rules import load_rules
from .simulation import (
    DELAY_SPIKE_MIN,
    DEVIATION_KM,
    DWELL_MAX_TICKS,
    GHOST_STALL_TICKS,
    TELEPORT_FACTOR,
    TELEPORT_MIN_KM,
    LiveTrain,
    TelemetryHub,
)
from .tracks import distance_to_polyline, haversine_km

SEVERITY = {
    "teleport": "high",
    "ghost": "high",
    "stuck": "high",
    "deviation": "medium",
    "delay_spike": "medium",
    "data_gap": "high",
}


def detect_train_anomalies(
    lt: LiveTrain, dt_min: float, rules: dict[str, float] | None = None
) -> list[str]:
    """Return the list of anomaly subtypes currently true for `lt`.

    ``rules`` is optional for deterministic unit tests; the database evaluator
    always supplies the persisted, validated thresholds.
    """
    found: list[str] = []
    r = rules or {}

    # --- teleport: implausible single-tick movement ---
    if not lt.wrapped and lt.prev_lat and lt.prev_lng:
        moved = haversine_km((lt.prev_lat, lt.prev_lng), (lt.lat, lt.lng))
        plausible = max(lt.avg_speed_kmh, 1.0) * (dt_min / 60.0) * float(
            r.get("teleport_factor", TELEPORT_FACTOR)
        )
        if moved > float(r.get("teleport_min_km", TELEPORT_MIN_KM)) and moved > plausible:
            found.append("teleport")

    # --- ghost: no movement while away from any station ---
    if not lt.near_stop and lt.stalled_ticks >= float(r.get("ghost_stall_ticks", GHOST_STALL_TICKS)):
        found.append("ghost")

    # --- stuck: dwelling at a station far longer than expected ---
    if lt.near_stop and lt.dwell_ticks >= float(r.get("dwell_max_ticks", DWELL_MAX_TICKS)):
        found.append("stuck")

    # --- deviation: off the route polyline, away from any stop ---
    if not lt.near_stop and lt.points:
        off = distance_to_polyline((lt.lat, lt.lng), lt.points)
        if off > float(r.get("deviation_km", DEVIATION_KM)):
            found.append("deviation")

    # --- delay_spike: implausible single-tick delay jump ---
    if ("delay_minutes" not in lt.telemetry_missing
            and lt.delay_minutes - lt.prev_delay_minutes
            >= float(r.get("delay_spike_min", DELAY_SPIKE_MIN))):
        found.append("delay_spike")

    # A missing heartbeat is different from a train that is merely stationary.
    # Use the last observed timestamp, not the configured tick duration.
    age_seconds = (datetime.now(timezone.utc) - lt.last_seen).total_seconds()
    if age_seconds >= float(r.get("data_gap_seconds", 120.0)):
        found.append("data_gap")

    return found


def evaluate_anomaly_alerts(
    conn: sqlite3.Connection,
    trains: list[LiveTrain],
    hub: TelemetryHub,
    dt_min: float,
) -> int:
    """Create/resolve typed anomaly alerts with hysteresis.

    Returns the number of alerts created or resolved this evaluation.
    """
    active_rows = conn.execute(
        "SELECT id, reference_id, alert_type FROM alerts"
        " WHERE reference_type = 'train' AND alert_type LIKE 'anomaly:%' AND status = 'active'"
    ).fetchall()
    active: dict[tuple[str, str], int] = {
        (r["reference_id"], r["alert_type"]): r["id"] for r in active_rows
    }
    rules = load_rules(conn)

    counts: dict[str, int] = {}
    changed = 0
    seen_trains: set[str] = set()
    for lt in trains:
        seen_trains.add(lt.train_number)
        detected = set(detect_train_anomalies(lt, dt_min, rules))
        lt.anomaly_types = sorted(detected)
        for sub in detected:
            counts[sub] = counts.get(sub, 0) + 1
            key = (lt.train_number, f"anomaly:{sub}")
            if key in active:
                continue  # already open
            severity = SEVERITY.get(sub, "medium")
            title, description = _describe(sub, lt)
            conn.execute(
                "INSERT INTO alerts(reference_type, reference_id, alert_type,"
                " severity, title, description, status)"
                " VALUES ('train', ?, ?, ?, ?, ?, 'active')",
                (lt.train_number, f"anomaly:{sub}", severity, title, description),
            )
            changed += 1
        # Resolve anomalies that are no longer detected.
        for (ref_id, atype), aid in list(active.items()):
            if ref_id == lt.train_number and atype.startswith("anomaly:") \
                    and atype.split(":", 1)[1] not in detected:
                conn.execute(
                    "UPDATE alerts SET status = 'resolved', resolved_at = datetime('now')"
                    " WHERE id = ?", (aid,))
                changed += 1
                del active[(ref_id, atype)]

    # If a train disappears from the roster, do not leave a stale active
    # anomaly pointing at a train that can no longer be inspected.
    for (ref_id, atype), aid in list(active.items()):
        if ref_id not in seen_trains and atype.startswith("anomaly:"):
            conn.execute(
                "UPDATE alerts SET status = 'resolved', resolved_at = datetime('now') WHERE id = ?",
                (aid,),
            )
            changed += 1
            del active[(ref_id, atype)]

    hub.anomaly_counts = counts
    if changed:
        conn.commit()
    return changed


def _describe(sub: str, lt: LiveTrain) -> tuple[str, str]:
    if sub == "teleport":
        return (f"[ANOMALY] Train {lt.train_number} teleported",
                "Position jumped farther in one tick than physically plausible (DEMO simulator).")
    if sub == "ghost":
        return (f"[ANOMALY] Train {lt.train_number} not moving",
                "No meaningful movement for an extended period while away from a station.")
    if sub == "stuck":
        return (f"[ANOMALY] Train {lt.train_number} stuck at station",
                "Dwelling at a station far longer than the scheduled dwell window.")
    if sub == "deviation":
        return (f"[ANOMALY] Train {lt.train_number} off-route",
                "Position is off the route polyline and away from any scheduled stop.")
    if sub == "delay_spike":
        return (f"[ANOMALY] Train {lt.train_number} delay spike",
                "Delay jumped implausibly in a single tick.")
    if sub == "data_gap":
        return (f"[ANOMALY] Train {lt.train_number} telemetry gap",
                "No heartbeat for longer than the configured freshness threshold.")
    return (f"[ANOMALY] Train {lt.train_number} {sub}", "Auto-detected anomaly.")
