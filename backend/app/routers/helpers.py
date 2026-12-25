"""Shared serializers/helpers for routers."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

from fastapi import HTTPException, Request

from ..config import settings
from ..simulation import TelemetryHub, live_dict


def shift_hhmm(hhmm: str | None, delay_minutes: int) -> str | None:
    """Shift an HH:MM schedule string by `delay_minutes`, appending +Nd on day rollover."""
    if not hhmm:
        return None
    try:
        base = datetime(2026, 1, 1, int(hhmm[:2]), int(hhmm[3:5]))
    except (ValueError, IndexError):
        return hhmm
    shifted = base + timedelta(minutes=int(delay_minutes))
    day_offset = (shifted.date() - base.date()).days
    out = shifted.strftime("%H:%M")
    if day_offset > 0:
        return f"{out} (+{day_offset}d)"
    if day_offset < 0:
        return f"{out} ({day_offset}d)"
    return out


def get_hub(request: Request) -> TelemetryHub:
    return request.app.state.hub


def require_write_key(request: Request) -> None:
    """Phase 9 write protection: active only when BR3D_WRITE_API_KEY is set.
    In the default DEMO/dev configuration (unset) writes stay open."""
    if settings.write_api_key and request.headers.get("x-api-key") != settings.write_api_key:
        raise HTTPException(401, "Missing or invalid X-API-Key for write operation")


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
