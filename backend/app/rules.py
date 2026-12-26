"""Persistent, validated thresholds for the DEMO anomaly/auto-alert engine.

Rules are deliberately stored as numbers in SQLite rather than hidden in
frontend state. A restart therefore keeps the operator's configuration, and a
malformed value can never silently disable a safety rule.
"""
from __future__ import annotations

import math
import sqlite3
from typing import Any


DEFAULT_RULES: dict[str, float] = {
    "delay_warning_min": 30.0,
    "delay_critical_min": 60.0,
    "delay_resolve_min": 12.0,
    "delay_spike_min": 45.0,
    "teleport_min_km": 5.0,
    "teleport_factor": 1.6,
    "deviation_km": 3.0,
    "ghost_stall_ticks": 60.0,
    "dwell_max_ticks": 300.0,
    "data_gap_seconds": 120.0,
    "provider_mismatch_km": 5.0,
    "provider_delay_mismatch_min": 15.0,
}

# Inclusive bounds prevent NaN, negative thresholds, and accidental rule
# disabling through a huge value. All values are in the units in their names.
RULE_LIMITS: dict[str, tuple[float, float]] = {
    "delay_warning_min": (1.0, 600.0),
    "delay_critical_min": (2.0, 1440.0),
    "delay_resolve_min": (0.0, 600.0),
    "delay_spike_min": (1.0, 600.0),
    "teleport_min_km": (0.1, 1000.0),
    "teleport_factor": (1.0, 10.0),
    "deviation_km": (0.1, 500.0),
    "ghost_stall_ticks": (1.0, 100000.0),
    "dwell_max_ticks": (1.0, 100000.0),
    "data_gap_seconds": (5.0, 86400.0),
    "provider_mismatch_km": (0.1, 1000.0),
    "provider_delay_mismatch_min": (0.0, 600.0),
}


def load_rules(conn: sqlite3.Connection) -> dict[str, float]:
    rules = dict(DEFAULT_RULES)
    try:
        rows = conn.execute("SELECT key, value FROM alert_rules").fetchall()
    except sqlite3.OperationalError:
        # Before the first migration, defaults are a safe fallback.
        return rules
    for row in rows:
        key = str(row["key"])
        if key not in RULE_LIMITS:
            continue
        try:
            value = float(row["value"])
        except (TypeError, ValueError):
            continue
        lo, hi = RULE_LIMITS[key]
        if math.isfinite(value) and lo <= value <= hi:
            rules[key] = value
    # Critical must remain above warning; resolve must be below warning. If an
    # operator saves an inconsistent pair, retain the safe default relationship
    # rather than creating an alert flap.
    if rules["delay_critical_min"] <= rules["delay_warning_min"]:
        rules["delay_critical_min"] = rules["delay_warning_min"] + 1.0
    if rules["delay_resolve_min"] >= rules["delay_warning_min"]:
        rules["delay_resolve_min"] = max(0.0, rules["delay_warning_min"] / 2.0)
    return rules


def validate_rule(key: str, value: Any) -> float:
    if key not in RULE_LIMITS:
        raise ValueError(f"Unknown alert rule: {key}")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Rule {key} must be numeric") from exc
    lo, hi = RULE_LIMITS[key]
    if not math.isfinite(number) or not lo <= number <= hi:
        raise ValueError(f"Rule {key} must be between {lo} and {hi}")
    return number


def save_rule(conn: sqlite3.Connection, key: str, value: Any) -> dict[str, float]:
    number = validate_rule(key, value)
    conn.execute(
        "INSERT INTO alert_rules(key, value, updated_at) VALUES (?, ?, datetime('now'))"
        " ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=datetime('now')",
        (key, number),
    )
    conn.commit()
    return load_rules(conn)
