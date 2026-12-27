"""Train list/detail + historical replay endpoints."""
from __future__ import annotations

import hashlib
import json

from fastapi import APIRouter, Depends, HTTPException, Query

from ..database import db_session, reference_revision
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
    # Never join DEMO observations into an authorized-feed replay. Feed rows
    # deliberately have no simulator run ID; live history is selected by source.
    source = "authorized-feed" if hub.live_mode else "simulator"
    run_id = "" if hub.live_mode else (sim_run_id or hub.sim_run_id)
    with db_session() as conn:
        if not conn.execute(
            "SELECT 1 FROM trains WHERE train_number = ?", (train_number,)
        ).fetchone() or (hub.live_mode and hub.get(train_number) is None):
            raise HTTPException(404, f"Train {train_number} not found")
        if at:
            try:
                return replay_at(
                    conn, train_number, at, run_id or None, source=source,
                )
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
        return historical_session(
            conn, hub.get(train_number), train_number, minutes,
            run_id or None, source=source,
        )


@router.get("")
@router.get("/", include_in_schema=False)
def list_trains(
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
    # Capture one roster for the whole request. Besides making the temporary
    # state table consistent, the live membership hash detects a same-total
    # snapshot replacement between separately fetched pages.
    with hub.lock:
        live_mode = hub.live_mode
        active_trains = hub.feed_trains if live_mode else hub.trains
        roster = sorted(active_trains.values(), key=lambda train: train.train_number)
        roster_by_number = {train.train_number: train for train in roster}
        roster_hash = hashlib.sha256(
            "\0".join(sorted(roster_by_number)).encode("utf-8")
        ).hexdigest()
    # Live values are copied into a tiny per-request temp table. This lets
    # SQLite own every filter, sort, count, and page without serializing the
    # full fleet to Python on each dashboard poll.
    where: list[str] = []
    params: list[str | int] = []
    if search:
        pat = f"%{search.lower()}%"
        where.append(
            "(LOWER(t.train_number) LIKE ? OR LOWER(t.train_name) LIKE ?"
            " OR LOWER(t.origin_station_code) LIKE ? OR LOWER(t.destination_station_code) LIKE ?)"
        )
        params.extend([pat, pat, pat, pat])
    if category:
        where.append("LOWER(t.category) = LOWER(?)")
        params.append(category)
    if zone:
        where.append("LOWER(t.zone_code) = LOWER(?)")
        params.append(zone)
    if status:
        where.append("LOWER(COALESCE(ls.status, t.status)) = LOWER(?)")
        params.append(status)
    if freshness:
        where.append("LOWER(COALESCE(ls.freshness, 'unknown')) = LOWER(?)")
        params.append(freshness)
    if not live_mode:
        # Reference-only rows (including rows without geometry) remain visible
        # in DEMO, but rows created solely for an authorized feed do not.
        where.append(
            "NOT EXISTS (SELECT 1 FROM route_geometry fg"
            " WHERE fg.train_number = t.train_number AND fg.source = 'authorized-feed')"
        )
    where_sql = " WHERE " + " AND ".join(where) if where else ""
    sort_columns = {
        "train_number": "t.train_number",
        "name": "t.train_name",
        "delay": "COALESCE(ls.delay_minutes, 0)",
        "speed": "COALESCE(ls.speed_kmh, 0)",
        "progress": "ROUND(COALESCE(ls.route_progress, 0), 4)",
    }
    sort_column = sort_columns.get(sort, "t.train_number")
    direction = "DESC" if order.lower() == "desc" else "ASC"
    offset = (page - 1) * page_size
    with db_session() as conn:
        conn.execute(
            "CREATE TEMP TABLE live_train_state ("
            " train_number TEXT PRIMARY KEY, delay_minutes REAL, speed_kmh REAL,"
            " route_progress REAL, status TEXT, freshness TEXT)"
        )
        conn.executemany(
            "INSERT INTO temp.live_train_state VALUES (?, ?, ?, ?, ?, ?)",
            [(
                lt.train_number,
                None if "delay_minutes" in lt.telemetry_missing else lt.delay_minutes,
                None if "speed_kmh" in lt.telemetry_missing else lt.speed_kmh,
                lt.route_progress, lt.status, lt.freshness,
            ) for lt in roster],
        )
        join_type = "JOIN" if live_mode else "LEFT JOIN"
        from_sql = (
            f" FROM trains t {join_type} temp.live_train_state ls"
            " ON ls.train_number = t.train_number"
        )
        total = conn.execute(
            "SELECT COUNT(*)" + from_sql + where_sql, params,
        ).fetchone()[0]
        rows = conn.execute(
            "SELECT t.*" + from_sql + where_sql
            + f" ORDER BY {sort_column} {direction}, t.train_number ASC LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        ).fetchall()
        roster_revision = (
            f"feed:{roster_hash}" if live_mode
            else f"reference:{reference_revision(conn)}"
        )
    items = [
        train_item(
            r, hub, live_train=roster_by_number.get(r["train_number"]),
            live_mode=live_mode,
        )
        for r in rows
    ]
    return {
        "trains": items, "total": total, "page": page, "pageSize": page_size,
        "roster_revision": roster_revision,
    }


@router.get("/{train_number}")
def train_detail(train_number: str, hub: TelemetryHub = Depends(get_hub)):
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM trains WHERE train_number = ?", (train_number,)
        ).fetchone()
        if row is None or (hub.live_mode and hub.get(train_number) is None):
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
        trajectory_source = "authorized-feed" if hub.live_mode else "simulator"
        traj_rows = conn.execute(
            "SELECT latitude, longitude, speed_kmh, heading, delay_minutes, observed_at"
            " FROM observations WHERE train_number = ? AND source = ?"
            " ORDER BY observed_at DESC LIMIT 60",
            (train_number, trajectory_source),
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
