"""Train list/detail + historical replay endpoints."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from ..database import db_session
from ..ingestion import historical_session
from ..simulation import TelemetryHub
from .helpers import get_hub, train_item

router = APIRouter(prefix="/trains", tags=["trains"])


def _shift_time(hhmm: str | None, delay_minutes: int) -> str | None:
    if not hhmm:
        return None
    try:
        base = datetime(2026, 1, 1, int(hhmm[:2]), int(hhmm[3:5]))
    except (ValueError, IndexError):
        return hhmm
    return (base + timedelta(minutes=int(delay_minutes))).strftime("%H:%M")


@router.get("/historical/session")
def historical(
    train_number: str = Query(...),
    minutes: int = Query(30, ge=1, le=1440),
    hub: TelemetryHub = Depends(get_hub),
):
    # Defined before /{train_number} so "historical" is not treated as a number.
    with db_session() as conn:
        if not conn.execute(
            "SELECT 1 FROM trains WHERE train_number = ?", (train_number,)
        ).fetchone():
            raise HTTPException(404, f"Train {train_number} not found")
        return historical_session(conn, hub.get(train_number), train_number, minutes)


@router.get("/")
def list_trains(
    request: Request,
    search: str = "",
    category: str = "",
    zone: str = "",
    status: str = "",
    freshness: str = "",
    sort: str = "train_number",
    order: str = "asc",
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=500, alias="pageSize"),
    page_size_alias: int | None = Query(None, alias="page_size"),
    hub: TelemetryHub = Depends(get_hub),
):
    if page_size_alias is not None:
        page_size = page_size_alias
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM trains").fetchall()
    items = [train_item(r, hub) for r in rows]
    if search:
        s = search.lower()
        items = [i for i in items if s in i["train_number"].lower()
                 or s in i["train_name"].lower() or s in i["origin"].lower()
                 or s in i["destination"].lower()]
    if category:
        items = [i for i in items if (i["category"] or "") == category]
    if zone:
        items = [i for i in items if (i["zone"] or "") == zone]
    if status:
        items = [i for i in items if i["status"] == status]
    if freshness:
        items = [i for i in items if i["data_freshness"] == freshness]
    key = {
        "train_number": lambda i: i["train_number"],
        "name": lambda i: i["train_name"],
        "delay": lambda i: i["delay_minutes"],
        "speed": lambda i: i["speed_kmh"],
        "progress": lambda i: i["route_progress"],
    }.get(sort, lambda i: i["train_number"])
    items.sort(key=key, reverse=(order == "desc"))
    total = len(items)
    start = (page - 1) * page_size
    return {"trains": items[start:start + page_size], "total": total,
            "page": page, "pageSize": page_size}


@router.get("/{train_number}")
def train_detail(train_number: str, hub: TelemetryHub = Depends(get_hub)):
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM trains WHERE train_number = ?", (train_number,)
        ).fetchone()
        if row is None:
            raise HTTPException(404, f"Train {train_number} not found")
        item = train_item(row, hub)
        lt = hub.get(train_number)
        delay = item["delay_minutes"]
        stop_rows = conn.execute(
            "SELECT ts.*, s.name AS station_name, s.latitude, s.longitude"
            " FROM train_stops ts JOIN stations s ON s.code = ts.station_code"
            " WHERE ts.train_number = ? ORDER BY ts.sequence",
            (train_number,),
        ).fetchall()
        geo_row = conn.execute(
            "SELECT geometry_json, source FROM route_geometry WHERE train_number = ?",
            (train_number,),
        ).fetchone()
        traj_rows = conn.execute(
            "SELECT latitude, longitude, speed_kmh, heading, delay_minutes, observed_at"
            " FROM observations WHERE train_number = ? ORDER BY observed_at DESC LIMIT 60",
            (train_number,),
        ).fetchall()

    stops = []
    for s in stop_rows:
        if lt is None:
            state = "upcoming"
        elif lt.progress_km >= s["distance_km"] - 0.01:
            state = "completed"
        elif lt.stop_distances and s["distance_km"] <= lt.progress_km + 25:
            state = "next"
        else:
            state = "upcoming"
        eta_min = None
        if lt is not None and s["distance_km"] > lt.progress_km and lt.speed_kmh > 0:
            eta_min = round((s["distance_km"] - lt.progress_km) / lt.speed_kmh * 60)
        stops.append({
            "sequence": s["sequence"], "station_code": s["station_code"],
            "station_name": s["station_name"],
            "latitude": s["latitude"], "longitude": s["longitude"],
            "scheduled_arrival": s["scheduled_arrival"],
            "scheduled_departure": s["scheduled_departure"],
            "estimated_arrival": _shift_time(s["scheduled_arrival"], delay),
            "estimated_departure": _shift_time(s["scheduled_departure"], delay),
            "distance_km": s["distance_km"], "status": state,
            "eta_minutes": eta_min, "delay_minutes": delay,
        })

    item["stops"] = stops
    item["route"] = json.loads(geo_row["geometry_json"]) if geo_row else []
    item["route_source"] = geo_row["source"] if geo_row else "schematic"
    item["trajectory"] = [
        {"lat": t["latitude"], "lng": t["longitude"], "speed_kmh": t["speed_kmh"],
         "heading": t["heading"], "delay_minutes": t["delay_minutes"],
         "timestamp": t["observed_at"]}
        for t in reversed(traj_rows)
    ]
    item["telemetry"] = {k: item[k] for k in (
        "current_location", "speed_kmh", "heading", "delay_minutes",
        "route_progress", "progress_km", "total_km", "data_freshness", "last_updated")}
    return item
