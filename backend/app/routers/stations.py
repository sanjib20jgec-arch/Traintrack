"""Station list/detail with arrivals/departures and ETAs."""
from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query

from ..database import db_session
from ..simulation import TelemetryHub
from .helpers import get_hub, train_item

router = APIRouter(prefix="/stations", tags=["stations"])


def _shift(hhmm: str | None, delay: int) -> str | None:
    if not hhmm:
        return None
    try:
        base = datetime(2026, 1, 1, int(hhmm[:2]), int(hhmm[3:5]))
    except (ValueError, IndexError):
        return hhmm
    return (base + timedelta(minutes=int(delay))).strftime("%H:%M")


@router.get("/")
def list_stations(search: str = "", zone: str = "", division: str = "",
                  page: int = Query(1, ge=1),
                  page_size: int = Query(50, ge=1, le=10000, alias="pageSize")):
    with db_session() as conn:
        rows = conn.execute(
            "SELECT s.*, z.code AS zone_code, z.name AS zone_name,"
            " d.name AS division_name,"
            " (SELECT COUNT(*) FROM train_stops ts WHERE ts.station_code = s.code)"
            "   AS trains_served"
            " FROM stations s"
            " LEFT JOIN railway_zones z ON z.id = s.zone_id"
            " LEFT JOIN railway_divisions d ON d.id = s.division_id"
            " ORDER BY s.name"
        ).fetchall()
    items = [{
        "code": r["code"], "name": r["name"], "latitude": r["latitude"],
        "longitude": r["longitude"], "zone": r["zone_code"],
        "zone_name": r["zone_name"], "division": r["division_name"],
        "platform_count": r["platform_count"], "type": r["type"],
        "trains_served": r["trains_served"],
    } for r in rows]
    if search:
        s = search.lower()
        items = [i for i in items if s in i["code"].lower() or s in i["name"].lower()]
    if zone:
        items = [i for i in items if i["zone"] == zone]
    if division:
        items = [i for i in items if i["division"] == division]
    total = len(items)
    start = (page - 1) * page_size
    return {"stations": items[start:start + page_size], "total": total,
            "page": page, "pageSize": page_size}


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

    arrivals, departures = [], []
    for s in stop_rows:
        lt = hub.get(s["train_number"])
        delay = int(lt.delay_minutes) if lt else 0
        reached = bool(lt and lt.progress_km >= s["distance_km"] - 0.01)
        eta = None
        if lt and not reached and lt.speed_kmh > 0:
            eta = round((s["distance_km"] - lt.progress_km) / lt.speed_kmh * 60)
        entry = {
            "train_number": s["train_number"], "train_name": s["train_name"],
            "category": s["category"], "origin": s["origin_station_code"],
            "destination": s["destination_station_code"],
            "scheduled_arrival": s["scheduled_arrival"],
            "scheduled_departure": s["scheduled_departure"],
            "estimated_arrival": _shift(s["scheduled_arrival"], delay),
            "estimated_departure": _shift(s["scheduled_departure"], delay),
            "delay_minutes": delay, "eta_minutes": eta,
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
