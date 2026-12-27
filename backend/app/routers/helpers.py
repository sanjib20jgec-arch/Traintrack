"""Shared serializers/helpers for routers."""
from __future__ import annotations

import sqlite3
from typing import cast

from fastapi import Request

from ..auth import require_role
from ..simulation import LiveTrain, TelemetryHub, live_dict

_require_operator = require_role("operator")


def shifted_schedule(hhmm: str | None, delay_minutes: int | None) -> tuple[str | None, int]:
    """Shift an HH:MM schedule string by `delay_minutes`.

    Returns (display_string, day_offset) where day_offset is the number of
    calendar days the shifted time rolled past midnight (>=0 forward, <0 back).
    The UI uses the offset to render e.g. "01:00 (+1d)" so a 22:00 departure
    delayed 180 min no longer reads as *before* its scheduled time.
    """
    if not hhmm:
        return None, 0
    # An unknown delay cannot produce a trustworthy estimated time. Keep the
    # scheduled field separate and return an explicit unavailable estimate.
    if delay_minutes is None:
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


def shift_hhmm(hhmm: str | None, delay_minutes: int | None) -> str | None:
    """Shift an HH:MM schedule string by `delay_minutes`, appending +Nd on day rollover."""
    out, day_offset = shifted_schedule(hhmm, delay_minutes)
    if out is None or day_offset == 0:
        return out
    return f"{out} (+{day_offset}d)" if day_offset > 0 else f"{out} ({day_offset}d)"


def get_hub(request: Request) -> TelemetryHub:
    return request.app.state.hub


def require_write_key(request: Request) -> None:
    """Require the operator role for writes, including fail-closed production mode."""
    _require_operator(request)


_UNSET = object()


def train_item(
    row: sqlite3.Row,
    hub: TelemetryHub,
    *,
    live_train: LiveTrain | None | object = _UNSET,
    live_mode: bool | None = None,
) -> dict:
    """Serialize a row, optionally from one captured hub snapshot.

    The optional state is used by paginated list requests so a feed replacement
    during serialization cannot combine two different roster snapshots.
    """
    lt = (
        hub.get(row["train_number"]) if live_train is _UNSET
        else cast(LiveTrain | None, live_train)
    )
    is_live = hub.live_mode if live_mode is None else live_mode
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
            "current_location": None,
            "speed_kmh": None if is_live else 0,
            "heading": None if is_live else 0,
            "delay_minutes": None if is_live else 0,
            "route_progress": 0, "progress_km": 0,
            "total_km": 0, "data_freshness": "unknown", "last_updated": None,
            "status": "unknown" if is_live else row["status"],
            "source": "authorized-feed" if is_live else "simulator",
        })
    return item


def freshness_counts(hub: TelemetryHub) -> dict:
    counts = {"fresh": 0, "aging": 0, "stale": 0, "unknown": 0}
    for lt in hub.snapshot():
        counts[lt.freshness] = counts.get(lt.freshness, 0) + 1
    return counts


def delay_summary(items: list[dict]) -> dict:
    """Summarize only observed delays; unknown is never treated as on-time."""
    delays = [
        float(item["delay_minutes"])
        for item in items
        if isinstance(item.get("delay_minutes"), (int, float))
        and not isinstance(item.get("delay_minutes"), bool)
    ]
    return {
        "average_delay_minutes": (
            round(sum(delays) / len(delays), 1) if delays else None
        ),
        "max_delay_minutes": max(delays) if delays else None,
        "on_time_pct": (
            round(100.0 * sum(delay <= 15 for delay in delays) / len(delays), 1)
            if delays else None
        ),
        "delay_known_count": len(delays),
        "delay_unknown_count": len(items) - len(delays),
    }
