"""Train list/detail + historical replay endpoints."""
from __future__ import annotations

import json

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from ..database import db_session
from ..ingestion import historical_session, replay_at
from ..predictive import predict_stop
from ..simulation import TelemetryHub
from .helpers import get_hub, shift_hhmm, train_item

router = APIRouter(prefix="/trains", tags=["trains"])


@router.get("/historical/session")
def historical(
    train_number: str = Query(...),
    minutes: int = Query(30, ge=1, le=1440),
    sim_run_id: str = Query("", max_length=80),
    at: str = Query("", max_length=80),
    hub: TelemetryHub = Depends(get_hub),
):
    # Defined before /{train_number} so "historical" is not treated as a number.
    with db_session() as conn:
        if not conn.execute(
            "SELECT 1 FROM trains WHERE train_number = ?", (train_number,)
        ).fetchone():
            raise HTTPException(404, f"Train {train_number} not found")
        if at:
            try:
                return replay_at(conn, train_number, at, sim_run_id or hub.sim_run_id)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        return historical_session(
            conn, hub.get(train_number), train_number, minutes, sim_run_id or hub.sim_run_id
        )


@router.get("")
@router.get("/", include_in_schema=False)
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
    hub: TelemetryHub = Depends(get_hub),
):
    # Static filters belong in SQL; only live status/freshness/sorting need the
    # in-memory hub. This keeps large imported rosters out of Python loops.
    where: list[str] = []
    params: list[str] = []
    if search:
        pat = f"%{search.lower()}%"
        where.append(
            "(LOWER(train_number) LIKE ? OR LOWER(train_name) LIKE ?"
            " OR LOWER(origin_station_code) LIKE ? OR LOWER(destination_station_code) LIKE ?)"
        )
        params.extend([pat, pat, pat, pat])
    if category:
        where.append("LOWER(category) = LOWER(?)")
        params.append(category)
    if zone:
        where.append("LOWER(zone_code) = LOWER(?)")
        params.append(zone)
    where_sql = " WHERE " + " AND ".join(where) if where else ""
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM trains" + where_sql, params).fetchall()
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
        # Cache arc-lengths along the stored geometry so ETA compares against the
        # same basis as progress_km (W2 / M4).
        reach_by_seq: dict[int, float] = {
            int(r["sequence"]): float(r["route_km"] if r["route_km"] is not None else r["distance_km"])
            for r in stop_rows
        }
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
        reach_km = reach_by_seq.get(int(s["sequence"]), float(s["distance_km"]))
        if lt is None:
            state = "upcoming"
        elif lt.progress_km >= reach_km - 0.01:
            state = "completed"
        elif lt.stop_distances and reach_km <= lt.progress_km + 25:
            state = "next"
        else:
            state = "upcoming"
        prediction = predict_stop(
            lt, reach_km, downstream_index=max(0, int(s["sequence"]) - 1)
        ) if lt is not None else {
            "eta_minutes": None, "predicted_eta_minutes": None,
            "predicted_delay_minutes": None, "predicted_arrival": None,
            "eta_basis": "unavailable", "confidence": "unknown",
        }
        eta_min = prediction["eta_minutes"]
        stops.append({
            "sequence": s["sequence"], "station_code": s["station_code"],
            "station_name": s["station_name"],
            "latitude": s["latitude"], "longitude": s["longitude"],
            "scheduled_arrival": s["scheduled_arrival"],
            "scheduled_departure": s["scheduled_departure"],
            "estimated_arrival": shift_hhmm(s["scheduled_arrival"], delay),
            "estimated_departure": shift_hhmm(s["scheduled_departure"], delay),
            "distance_km": s["distance_km"], "route_km": reach_km, "status": state,
            "eta_minutes": eta_min, "delay_minutes": delay,
            "predicted_eta_minutes": prediction["predicted_eta_minutes"],
            "predicted_delay_minutes": prediction["predicted_delay_minutes"],
            "predicted_arrival": prediction["predicted_arrival"],
            "eta_basis": prediction["eta_basis"], "eta_confidence": prediction["confidence"],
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
