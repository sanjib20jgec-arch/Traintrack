"""Station list/detail with arrivals/departures and ETAs."""
from __future__ import annotations

import hashlib
import json

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response

from ..database import db_session
from ..predictive import predict_stop
from ..simulation import TelemetryHub
from .helpers import get_hub, shift_hhmm

router = APIRouter(prefix="/stations", tags=["stations"])


@router.get("")
@router.get("/", include_in_schema=False)
def list_stations(request: Request, response: Response,
                  search: str = "", zone: str = "", division: str = "",
                  page: int = Query(1, ge=1),
                  page_size: int = Query(50, ge=1, le=500, alias="pageSize")):
    where: list[str] = []
    params: list[str | int] = []
    if search:
        pat = f"%{search.lower()}%"
        where.append("(LOWER(s.code) LIKE ? OR LOWER(s.name) LIKE ?)")
        params.extend([pat, pat])
    if zone:
        where.append("z.code = ?")
        params.append(zone)
    if division:
        where.append("d.name = ?")
        params.append(division)
    where_sql = (" WHERE " + " AND ".join(where)) if where else ""
    offset = (page - 1) * page_size
    # Only join reference tables for filtered counts. The page query uses an
    # indexed correlated count instead of aggregating every stop on every poll.
    count_from = " FROM stations s"
    if zone:
        count_from += " JOIN railway_zones z ON z.id = s.zone_id"
    if division:
        count_from += " JOIN railway_divisions d ON d.id = s.division_id"
    with db_session() as conn:
        total = conn.execute(
            "SELECT COUNT(*)" + count_from + where_sql, params,
        ).fetchone()[0]
        rows = conn.execute(
            "SELECT s.*, z.code AS zone_code, z.name AS zone_name,"
            " d.name AS division_name,"
            " (SELECT COUNT(DISTINCT ts.train_number) FROM train_stops ts"
            "  WHERE ts.station_code = s.code) AS trains_served"
            " FROM stations s"
            " LEFT JOIN railway_zones z ON z.id = s.zone_id"
            " LEFT JOIN railway_divisions d ON d.id = s.division_id"
            + where_sql
            + " ORDER BY s.name, s.code LIMIT ? OFFSET ?",
            [*params, page_size, offset],
        ).fetchall()
        revision = conn.execute("PRAGMA user_version").fetchone()[0]
    items = [{
        "code": r["code"], "name": r["name"], "latitude": r["latitude"],
        "longitude": r["longitude"], "zone": r["zone_code"],
        "zone_name": r["zone_name"], "division": r["division_name"],
        "platform_count": r["platform_count"], "type": r["type"],
        "trains_served": r["trains_served"],
    } for r in rows]
    payload = {
        "stations": items, "total": total, "page": page, "pageSize": page_size,
        "roster_revision": f"reference:{revision}",
    }
    # The roster is mostly static. Include the persistent import revision so a
    # changed reference snapshot cannot reuse an old browser/proxy entity tag.
    raw = json.dumps(
        {"revision": revision, "payload": payload},
        sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    ).encode("utf-8")
    etag = '"' + hashlib.sha256(raw).hexdigest() + '"'
    cache_control = "public, max-age=15, stale-while-revalidate=30"
    candidates = {tag.strip() for tag in request.headers.get("if-none-match", "").split(",")}
    if etag in candidates or f"W/{etag}" in candidates or "*" in candidates:
        return Response(status_code=304, headers={"ETag": etag, "Cache-Control": cache_control})
    response.headers["ETag"] = etag
    response.headers["Cache-Control"] = cache_control
    return payload


@router.get("/{code}")
def station_detail(code: str, hub: TelemetryHub = Depends(get_hub)):
    with db_session() as conn:
        st = conn.execute(
            "SELECT s.*, z.code AS zone_code, z.name AS zone_name,"
            " d.name AS division_name FROM stations s"
            " LEFT JOIN railway_zones z ON z.id = s.zone_id"
            " LEFT JOIN railway_divisions d ON d.id = s.division_id"
            " WHERE s.code = ?",
            (code,),
        ).fetchone()
        if st is None:
            raise HTTPException(404, f"Station {code} not found")
        stop_rows = conn.execute(
            "SELECT ts.*, t.train_name, t.category, t.origin_station_code,"
            " t.destination_station_code, t.zone_code, t.avg_speed_kmh, t.status AS train_status"
            " FROM train_stops ts JOIN trains t ON t.train_number = ts.train_number"
            " WHERE ts.station_code = ? ORDER BY ts.sequence",
            (code,),
        ).fetchall()
        if hub.live_mode:
            active_ids = {lt.train_number for lt in hub.snapshot()}
            stop_rows = [row for row in stop_rows if row["train_number"] in active_ids]
        else:
            feed_only_ids = {
                row["train_number"] for row in conn.execute(
                    "SELECT train_number FROM route_geometry WHERE source = 'authorized-feed'"
                ).fetchall()
            }
            stop_rows = [
                row for row in stop_rows if row["train_number"] not in feed_only_ids
            ]

    arrivals, departures = [], []
    for s in stop_rows:
        lt = hub.get(s["train_number"])
        if lt is None:
            delay = None if hub.live_mode else 0
        elif "delay_minutes" in lt.telemetry_missing:
            delay = None
        else:
            delay = int(lt.delay_minutes)
        # W2 (M4): compare progress along the *stored geometry* (route_km) rather
        # than the timetable distance_km, so ETAs stay correct after an OSM import
        # lengthens the route polyline.
        reach_km = float(s["route_km"] if s["route_km"] is not None else s["distance_km"])
        reached = bool(lt and lt.progress_km >= reach_km - 0.01)
        prediction = predict_stop(
            lt, reach_km, downstream_index=max(0, int(s["sequence"]) - 1)
        ) if lt is not None else {
            "eta_minutes": None, "predicted_eta_minutes": None,
            "predicted_delay_minutes": None, "predicted_arrival": None,
            "eta_basis": "unavailable", "confidence": "unknown",
        }
        eta = prediction["eta_minutes"]
        entry = {
            "train_number": s["train_number"], "train_name": s["train_name"],
            "category": s["category"], "origin": s["origin_station_code"],
            "destination": s["destination_station_code"],
            "scheduled_arrival": s["scheduled_arrival"],
            "scheduled_departure": s["scheduled_departure"],
            "estimated_arrival": shift_hhmm(s["scheduled_arrival"], delay),
            "estimated_departure": shift_hhmm(s["scheduled_departure"], delay),
            "delay_minutes": delay, "eta_minutes": eta,
            "predicted_eta_minutes": prediction["predicted_eta_minutes"],
            "predicted_delay_minutes": prediction["predicted_delay_minutes"],
            "predicted_arrival": prediction["predicted_arrival"],
            "eta_basis": prediction["eta_basis"], "eta_confidence": prediction["confidence"],
            "status": "completed" if reached else ("next" if eta is not None and eta < 60 else "upcoming"),
            "current_location": {"lat": lt.lat, "lng": lt.lng} if lt else None,
        }
        if s["station_code"] != s["origin_station_code"]:
            arrivals.append(entry)
        if s["station_code"] != s["destination_station_code"]:
            departures.append(entry)

    def upcoming_first(entries):
        return sorted(entries, key=lambda e: (e["status"] == "completed",
                                              e["eta_minutes"] is None,
                                              e["eta_minutes"] or 0))

    return {
        "code": st["code"], "name": st["name"], "latitude": st["latitude"],
        "longitude": st["longitude"], "zone": st["zone_code"],
        "zone_name": st["zone_name"], "division": st["division_name"],
        "platform_count": st["platform_count"], "type": st["type"],
        "arriving_trains": upcoming_first(arrivals),
        "departing_trains": upcoming_first(departures),
        "next_arrivals": upcoming_first(arrivals)[:5],
        "next_departures": upcoming_first(departures)[:5],
    }
