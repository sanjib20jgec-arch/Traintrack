"""Overview, zones, routes and national analytics."""
from __future__ import annotations

import json
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

from ..config import settings
from ..database import db_session
from ..simulation import TelemetryHub
from ..tracks import convex_hull
from .helpers import freshness_counts, get_hub, train_item

router = APIRouter(tags=["network"])

_zones_cache: tuple[tuple[int, int, int], dict] | None = None
_weather_cache: dict[tuple[float, float], tuple[float, dict]] = {}
_WEATHER_TTL_SEC = 300.0


@router.get("/overview")
def overview(hub: TelemetryHub = Depends(get_hub)):
    with db_session() as conn:
        zones = conn.execute("SELECT COUNT(*) FROM railway_zones").fetchone()[0]
        divisions = conn.execute("SELECT COUNT(*) FROM railway_divisions").fetchone()[0]
        stations = conn.execute("SELECT COUNT(*) FROM stations").fetchone()[0]
        train_rows = conn.execute("SELECT * FROM trains").fetchall()
    items = [train_item(r, hub) for r in train_rows]
    delays = [i["delay_minutes"] for i in items]
    on_time = [i for i in items if i["delay_minutes"] <= 15]
    zone_breakdown = []
    by_zone: dict[str, list[dict]] = defaultdict(list)
    for i in items:
        by_zone[i["zone"] or "UNK"].append(i)
    for code, group in sorted(by_zone.items()):
        zone_breakdown.append({
            "code": code, "trains": len(group),
            "running": sum(1 for g in group if g["status"] == "running"),
            "delayed": sum(1 for g in group if g["status"] == "delayed"),
            "avg_delay_minutes": round(
                sum(g["delay_minutes"] for g in group) / len(group), 1) if group else 0,
        })
    return {
        "total_trains": len(items),
        "running_trains": sum(1 for i in items if i["status"] == "running"),
        "delayed_trains": sum(1 for i in items if i["status"] == "delayed"),
        "average_delay_minutes": round(sum(delays) / len(delays), 1) if delays else 0,
        "max_delay_minutes": max(delays) if delays else 0,
        "on_time_pct": round(100.0 * len(on_time) / len(items), 1) if items else 100.0,
        "total_stations": stations, "total_zones": zones,
        "total_divisions": divisions,
        "data_freshness": freshness_counts(hub),
        "zone_breakdown": zone_breakdown,
        "mode": "DEMO (simulated telemetry)",
    }


@router.get("/zones")
def zones(hub: TelemetryHub = Depends(get_hub)):
    global _zones_cache
    with db_session() as conn:
        counts = (
            conn.execute("SELECT COUNT(*) FROM railway_zones").fetchone()[0],
            conn.execute("SELECT COUNT(*) FROM stations").fetchone()[0],
            conn.execute("SELECT COUNT(*) FROM trains").fetchone()[0],
        )
        if _zones_cache is not None and _zones_cache[0] == counts:
            return _zones_cache[1]
        zone_rows = conn.execute(
            "SELECT * FROM railway_zones ORDER BY name").fetchall()
        out = []
        for z in zone_rows:
            divs = conn.execute(
                "SELECT d.id, d.name, d.code,"
                " (SELECT COUNT(*) FROM stations s WHERE s.division_id = d.id) AS stations"
                " FROM railway_divisions d WHERE d.zone_id = ? ORDER BY d.name",
                (z["id"],),
            ).fetchall()
            station_count = conn.execute(
                "SELECT COUNT(*) FROM stations WHERE zone_id = ?", (z["id"],)).fetchone()[0]
            train_count = conn.execute(
                "SELECT COUNT(*) FROM trains WHERE zone_code = ?",
                (z["code"],)).fetchone()[0]
            # Indicative extent = convex hull of the zone's seeded stations.
            # Explicitly NOT an official zone boundary polygon.
            srows = conn.execute(
                "SELECT latitude, longitude FROM stations WHERE zone_id = ?",
                (z["id"],),
            ).fetchall()
            hull = convex_hull([(r["latitude"], r["longitude"]) for r in srows])
            extent = [[lng, lat] for lat, lng in hull]
            out.append({
                "id": z["id"], "code": z["code"], "name": z["name"],
                "station_count": station_count, "train_count": train_count,
                "extent": extent, "extent_kind": "station_hull_indicative",
                "divisions": [{"id": d["id"], "name": d["name"], "code": d["code"],
                               "station_count": d["stations"]} for d in divs],
            })
    result = {"zones": out, "total": len(out)}
    _zones_cache = (counts, result)
    return result


@router.get("/routes")
def routes():
    with db_session() as conn:
        rows = conn.execute(
            "SELECT t.train_number, t.train_name, t.category, g.geometry_json, g.source"
            " FROM trains t JOIN route_geometry g ON g.train_number = t.train_number"
            " ORDER BY t.train_number"
        ).fetchall()
    return {
        "routes": [
            {"train_number": r["train_number"], "train_name": r["train_name"],
             "category": r["category"],
             "source": r["source"], "points": json.loads(r["geometry_json"])}
            for r in rows
        ]
    }


@router.get("/analytics")
def analytics(hub: TelemetryHub = Depends(get_hub)):
    with db_session() as conn:
        train_rows = conn.execute("SELECT * FROM trains").fetchall()
        traffic_rows = conn.execute(
            "SELECT s.code, s.name, COUNT(ts.id) AS trains"
            " FROM stations s"
            " LEFT JOIN train_stops ts ON ts.station_code = s.code"
            " GROUP BY s.code, s.name"
            " ORDER BY trains DESC, s.name LIMIT 10"
        ).fetchall()
    items = [train_item(r, hub) for r in train_rows]
    delays = [i["delay_minutes"] for i in items]

    def bucket(lo, hi):
        return sum(1 for d in delays if lo <= d < hi)

    delay_distribution = [
        {"label": "≤0 min", "count": bucket(-10**9, 1)},
        {"label": "1–15 min", "count": bucket(1, 16)},
        {"label": "16–30 min", "count": bucket(16, 31)},
        {"label": "31–60 min", "count": bucket(31, 61)},
        {"label": "60+ min", "count": bucket(61, 10**9)},
    ]
    zone_dist = Counter(i["zone"] for i in items)
    cat_dist = Counter(i["category"] for i in items)
    return {
        "delay_distribution": delay_distribution,
        "punctuality": {
            "on_time_pct": round(
                100.0 * sum(1 for d in delays if d <= 15) / len(delays), 1) if delays else 100.0,
            "average_delay_minutes": round(sum(delays) / len(delays), 1) if delays else 0,
            "max_delay_minutes": max(delays) if delays else 0,
        },
        "zone_distribution": [
            {"zone": k, "trains": v} for k, v in sorted(zone_dist.items())
        ],
        "category_distribution": [
            {"category": k, "trains": v} for k, v in sorted(cat_dist.items())
        ],
        "station_traffic": [
            {"code": r["code"], "name": r["name"], "trains": r["trains"]}
            for r in traffic_rows
        ],
        "data_freshness": freshness_counts(hub),
    }


@router.get("/weather")
def weather(
    station: str = "",
    lat: float | None = Query(None, ge=-90, le=90),
    lng: float | None = Query(None, ge=-180, le=180),
):
    """Weather layer (Phase 9). Disabled by default: returns a structured
    `unconfigured` result and never fabricates observations. When enabled
    (BR3D_WEATHER_ENABLED=true) it proxies Open-Meteo current conditions;
    upstream failures surface as 502s, not synthetic data."""
    station_name = None
    if station:
        with db_session() as conn:
            row = conn.execute(
                "SELECT name, latitude, longitude FROM stations WHERE code = ?",
                (station,),
            ).fetchone()
        if row is None:
            raise HTTPException(404, f"Station {station} not found")
        station_name = row["name"]
        lat, lng = row["latitude"], row["longitude"]
    if lat is None or lng is None:
        raise HTTPException(422, "Provide either ?station=CODE or ?lat=&lng=")
    base = {"station": station or None, "station_name": station_name,
            "lat": lat, "lng": lng, "provider": "Open-Meteo"}
    if not settings.weather_enabled:
        return {**base, "status": "unconfigured",
                "detail": "Weather layer disabled. Set BR3D_WEATHER_ENABLED=true "
                          "(and optionally BR3D_WEATHER_BASE_URL) on the backend."}
    key = (round(lat, 2), round(lng, 2))
    now_mono = time.monotonic()
    cached = _weather_cache.get(key)
    if cached is not None and (now_mono - cached[0]) < _WEATHER_TTL_SEC:
        return {**cached[1], "station": station or None, "station_name": station_name}
    try:
        import httpx

        resp = httpx.get(
            settings.weather_base_url,
            params={"latitude": lat, "longitude": lng, "timezone": "Asia/Kolkata",
                    "current": "temperature_2m,weather_code,wind_speed_10m,wind_direction_10m"},
            timeout=6.0,
        )
        resp.raise_for_status()
        cur = resp.json().get("current") or {}
    except Exception as exc:
        raise HTTPException(502, "Weather provider unavailable") from exc
    payload = {
        **base, "status": "ok",
        "observed_at": cur.get("time"),
        "temperature_c": cur.get("temperature_2m"),
        "weather_code": cur.get("weather_code"),
        "wind_kmh": cur.get("wind_speed_10m"),
        "wind_direction_deg": cur.get("wind_direction_10m"),
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }
    if len(_weather_cache) > 512:
        _weather_cache.clear()
    _weather_cache[key] = (now_mono, payload)
    return payload


@router.get("/network/feed-stats")
def feed_stats(hub: TelemetryHub = Depends(get_hub)):
    """Verified real-network counts from the imported RailGrid feed dataset
    (snapshot 2026.12.15) vs. the seeded DEMO simulator fleet. When the
    feed has not been imported yet (feed_trains empty), returns the
    snapshot numbers as documentation with available=false."""
    snapshot_constants = {
        "snapshot": "2026.12.15",
        "source": "RailGrid India open dataset (github.com/134shubhamyadav/railgrid-india): Datameet/official-roster stations + eRail train catalogue",
        "railgrid_station_codes": 9915,
        "railgrid_geocoded": 9742,
    }
    with db_session() as conn:
        has_feed = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='feed_trains'"
        ).fetchone()
        if not has_feed:
            return {
                **snapshot_constants, "available": False,
                "train_services": 17551, "active_train_numbers": 15318,
                "scheduled_friday": 13140, "active_scheduled_friday": 11888,
                "stations_in_db": conn.execute(
                    "SELECT COUNT(*) FROM stations").fetchone()[0],
                "simulated_trains": len(hub.snapshot()), "imported_at": None,
                "detail": "Feed not imported yet — run backend/scripts/import_railgrid.py. "
                          "Numbers shown are the verified snapshot counts.",
            }
        total = conn.execute("SELECT COUNT(*) FROM feed_trains").fetchone()[0]
        active = conn.execute(
            "SELECT COUNT(*) FROM feed_trains WHERE train_status = 'ACTIVE'").fetchone()[0]
        fri_all = conn.execute(
            "SELECT COUNT(*) FROM feed_trains WHERE operating_days LIKE '%Friday%'").fetchone()[0]
        fri_active = conn.execute(
            "SELECT COUNT(*) FROM feed_trains WHERE train_status = 'ACTIVE'"
            " AND operating_days LIKE '%Friday%'").fetchone()[0]
        meta = dict(conn.execute("SELECT key, value FROM feed_meta").fetchall()) \
            if conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='feed_meta'").fetchone() else {}
        stations_in_db = conn.execute("SELECT COUNT(*) FROM stations").fetchone()[0]
    return {
        **snapshot_constants,
        "available": total > 0,
        "railgrid_station_codes": int(meta.get("railgrid_station_codes", snapshot_constants["railgrid_station_codes"])),
        "railgrid_geocoded": int(meta.get("railgrid_geocoded", snapshot_constants["railgrid_geocoded"])),
        "train_services": total,
        "active_train_numbers": active,
        "scheduled_friday": fri_all,
        "active_scheduled_friday": fri_active,
        "stations_in_db": stations_in_db,
        "simulated_trains": len(hub.snapshot()),
        "imported_at": meta.get("imported_at"),
    }


from ..auth import require_role as _require_role


@router.post("/network/ingest", dependencies=[Depends(_require_role("admin"))])
def ingest_feed_batch(
    payload: dict,
    request_hub: TelemetryHub = Depends(get_hub),
):
    """Ingest a batch of authorized feed observations (requires admin role when auth is enforced)."""
    from ..ingestion import apply_feed_observations

    records = payload.get("trains") if isinstance(payload, dict) else None
    if not isinstance(records, list):
        raise HTTPException(422, "Payload must contain a 'trains' list")
    with db_session() as conn:
        applied = apply_feed_observations(conn, request_hub, records)
    return {"applied": applied, "total_received": len(records)}
