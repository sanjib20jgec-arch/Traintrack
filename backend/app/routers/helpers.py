"""Shared serializers/helpers for routers."""
from __future__ import annotations

import sqlite3

from fastapi import HTTPException, Request

from ..auth import require_role
from ..simulation import TelemetryHub, live_dict

_require_operator = require_role("operator")


def shifted_schedule(hhmm: str | None, delay_minutes: int) -> tuple[str | None, int]:
    """Shift an HH:MM schedule string by `delay_minutes`.

    Returns (display_string, day_offset) where day_offset is the number of
    calendar days the shifted time rolled past midnight (>=0 forward, <0 back).
    The UI uses the offset to render e.g. "01:00 (+1d)" so a 22:00 departure
    delayed 180 min no longer reads as *before* its scheduled time.
    """
    if not hhmm:
        return None, 0
    # Schedule fields in the reference data are time-of-day values, not full
    # timestamps. Do arithmetic on minutes instead of anchoring them to an
    # arbitrary date (which used to make the helper misleading and brittle).
    try:
        hour_text, minute_text = hhmm.split(":", 1)
        hour, minute = int(hour_text), int(minute_text[:2])
        if len(hour_text) != 2 or len(minute_text) < 2 or not (0 <= hour <= 23 and 0 <= minute <= 59):
            return hhmm, 0
        total = hour * 60 + minute + int(delay_minutes)
    except (AttributeError, TypeError, ValueError):
        return hhmm, 0
    day_offset, minute_of_day = divmod(total, 1440)
    return f"{minute_of_day // 60:02d}:{minute_of_day % 60:02d}", day_offset


def shift_hhmm(hhmm: str | None, delay_minutes: int) -> str | None:
    """Shift an HH:MM schedule string by `delay_minutes`, appending +Nd on day rollover."""
    out, day_offset = shifted_schedule(hhmm, delay_minutes)
    if out is None or day_offset == 0:
        return out
    return f"{out} (+{day_offset}d)" if day_offset > 0 else f"{out} ({day_offset}d)"


def get_hub(request: Request) -> TelemetryHub:
    return request.app.state.hub


def require_write_key(request: Request) -> None:
    """Phase 9/RBAC write protection: requires 'operator' role when auth keys/JWT are configured."""
    _require_operator(request)


def train_item(row: sqlite3.Row, hub: TelemetryHub) -> dict:
    lt = hub.get(row["train_number"])
    item = {
        "train_number": row["train_number"],
        "train_name": row["train_name"],
        "category": row["category"],
        "origin": row["origin_station_code"],
        "destination": row["destination_station_code"],
        "zone": row["zone_code"],
        "avg_speed_kmh": row["avg_speed_kmh"],
        "status": row["status"],
    }
    if lt is not None:
        item.update(live_dict(lt))
        item["train_number"] = row["train_number"]
    else:
        item.update({
            "current_location": None, "speed_kmh": 0, "heading": 0,
            "delay_minutes": 0, "route_progress": 0, "progress_km": 0,
            "total_km": 0, "data_freshness": "unknown", "last_updated": None,
        })
    return item


def freshness_counts(hub: TelemetryHub) -> dict:
    counts = {"fresh": 0, "aging": 0, "stale": 0, "unknown": 0}
    for lt in hub.snapshot():
        counts[lt.freshness] = counts.get(lt.freshness, 0) + 1
    return counts
