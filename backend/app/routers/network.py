"""Overview, zones, routes and national analytics."""
from __future__ import annotations

import json
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

from ..auth import require_role as _require_role
from ..config import settings
from ..database import db_session, reference_revision
from ..simulation import TelemetryHub, is_wire_compatible_train_number
from ..tracks import convex_hull, is_valid_coordinate
from .helpers import delay_summary, freshness_counts, get_hub, train_item

router = APIRouter(tags=["network"])

_zones_cache: tuple[str, int, object, dict] | None = None
_weather_cache: dict[tuple[int, str, float, float, str], tuple[float, dict]] = {}
_WEATHER_TTL_SEC = 300.0
_STATION_TRAFFIC_TTL_SEC = 60.0
_station_traffic_cache: tuple[str, int, float, list[dict]] | None = None


@router.get("/overview")
def overview(hub: TelemetryHub = Depends(get_hub)):
    with db_session() as conn:
        zones = conn.execute("SELECT COUNT(*) FROM railway_zones").fetchone()[0]
        divisions = conn.execute("SELECT COUNT(*) FROM railway_divisions").fetchone()[0]
        stations = conn.execute("SELECT COUNT(*) FROM stations").fetchone()[0]
        train_rows = conn.execute(
            "SELECT t.*, g.source AS geometry_source FROM trains t"
            " LEFT JOIN route_geometry g ON g.train_number = t.train_number"
        ).fetchall()
        if hub.live_mode:
            active_ids = {lt.train_number for lt in hub.snapshot()}
            train_rows = [r for r in train_rows if r["train_number"] in active_ids]
        else:
            train_rows = [
                r for r in train_rows if r["geometry_source"] != "authorized-feed"
            ]
    items = [train_item(r, hub) for r in train_rows]
    summary = delay_summary(items)
    zone_breakdown = []
    by_zone: dict[str, list[dict]] = defaultdict(list)
    for i in items:
        by_zone[i["zone"] or "UNK"].append(i)
    for code, group in sorted(by_zone.items()):
        zone_breakdown.append({
            "code": code, "trains": len(group),
            "running": sum(1 for g in group if g["status"] == "running"),
            "delayed": sum(1 for g in group if g["status"] == "delayed"),
            "avg_delay_minutes": delay_summary(group)["average_delay_minutes"],
        })
    return {
        "total_trains": len(items),
        "running_trains": sum(1 for i in items if i["status"] == "running"),
        "delayed_trains": sum(1 for i in items if i["status"] == "delayed"),
        "average_delay_minutes": summary["average_delay_minutes"],
        "max_delay_minutes": summary["max_delay_minutes"],
        "on_time_pct": summary["on_time_pct"],
        "delay_known_count": summary["delay_known_count"],
        "delay_unknown_count": summary["delay_unknown_count"],
        "total_stations": stations, "total_zones": zones,
        "total_divisions": divisions,
        "data_freshness": freshness_counts(hub),
        "zone_breakdown": zone_breakdown,
        "anomaly_counts": dict(hub.anomaly_counts),
        "mode": (
            "PENDING (authorized feed configured; waiting for a valid snapshot)"
            if hub.feed_pending else
            "LIVE (authorized NTES/CRIS feed)" if hub.live_mode
            else "DEMO (simulated telemetry)"
        ),
    }


@router.get("/zones")
def zones(hub: TelemetryHub = Depends(get_hub)):
    global _zones_cache
    with db_session() as conn:
        revision = reference_revision(conn)
        active_ids = (
            tuple(sorted(lt.train_number for lt in hub.snapshot())) if hub.live_mode else ()
        )
        demo_train_count = 0 if hub.live_mode else conn.execute(
            "SELECT COUNT(*) FROM trains t WHERE NOT EXISTS ("
            " SELECT 1 FROM route_geometry g WHERE g.train_number = t.train_number"
            " AND g.source = 'authorized-feed')"
        ).fetchone()[0]
        counts = (
            conn.execute("SELECT COUNT(*) FROM railway_zones").fetchone()[0],
            conn.execute("SELECT COUNT(*) FROM stations").fetchone()[0],
            active_ids if hub.live_mode else demo_train_count,
        )
        cache_key = (str(settings.db_path), revision, counts)
        if _zones_cache is not None and _zones_cache[:3] == cache_key:
            return _zones_cache[3]
        zone_rows = conn.execute("SELECT * FROM railway_zones ORDER BY name").fetchall()
        division_rows = conn.execute(
            "SELECT id, name, code, zone_id FROM railway_divisions ORDER BY zone_id, name"
        ).fetchall()
        station_rows = conn.execute(
            "SELECT zone_id, division_id, latitude, longitude FROM stations"
        ).fetchall()
        if hub.live_mode:
            active_set = set(active_ids)
            train_rows = conn.execute("SELECT train_number, zone_code FROM trains").fetchall()
            train_counts = Counter(
                row["zone_code"] for row in train_rows
                if row["train_number"] in active_set and row["zone_code"]
            )
        else:
            train_counts = {
                row["zone_code"]: row["count"]
                for row in conn.execute(
                    "SELECT t.zone_code, COUNT(*) AS count FROM trains t"
                    " WHERE NOT EXISTS (SELECT 1 FROM route_geometry g"
                    " WHERE g.train_number = t.train_number AND g.source = 'authorized-feed')"
                    " GROUP BY t.zone_code"
                ).fetchall()
            }

    stations_by_zone: dict[int, list[tuple[float, float]]] = defaultdict(list)
    station_counts_by_zone: Counter[int] = Counter()
    invalid_station_counts: Counter[int] = Counter()
    division_station_counts: Counter[int] = Counter()
    for row in station_rows:
        if row["zone_id"] is not None:
            station_counts_by_zone[row["zone_id"]] += 1
            coordinate = (row["latitude"], row["longitude"])
            if is_valid_coordinate(coordinate):
                stations_by_zone[row["zone_id"]].append(coordinate)
            else:
                invalid_station_counts[row["zone_id"]] += 1
        if row["division_id"] is not None:
            division_station_counts[row["division_id"]] += 1
    divisions_by_zone: dict[int, list[dict]] = defaultdict(list)
    for row in division_rows:
        divisions_by_zone[row["zone_id"]].append({
            "id": row["id"], "name": row["name"], "code": row["code"],
            "station_count": division_station_counts[row["id"]],
        })

    out = []
    for zone in zone_rows:
        coordinates = stations_by_zone[zone["id"]]
        # Indicative extent = convex hull of valid station coordinates, never
        # an official administrative boundary.
        hull = convex_hull(coordinates)
        out.append({
            "id": zone["id"], "code": zone["code"], "name": zone["name"],
            "station_count": station_counts_by_zone[zone["id"]],
            "invalid_station_count": invalid_station_counts[zone["id"]],
            "train_count": train_counts.get(zone["code"], 0),
            "extent": [[lng, lat] for lat, lng in hull],
            "extent_kind": "station_hull_indicative",
            "divisions": divisions_by_zone[zone["id"]],
        })
    result = {"zones": out, "total": len(out)}
    _zones_cache = (*cache_key, result)
    return result


@router.get("/routes")
def routes(hub: TelemetryHub = Depends(get_hub)):
    with db_session() as conn:
        rows = conn.execute(
            "SELECT t.train_number, t.train_name, t.category, g.geometry_json, g.source"
            " FROM trains t JOIN route_geometry g ON g.train_number = t.train_number"
            " ORDER BY t.train_number"
        ).fetchall()
        if hub.live_mode:
            active_ids = {lt.train_number for lt in hub.snapshot()}
            rows = [row for row in rows if row["train_number"] in active_ids]
        else:
            rows = [row for row in rows if row["source"] != "authorized-feed"]
    return {
        "routes": [
            {"train_number": r["train_number"], "train_name": r["train_name"],
             "category": r["category"],
             "source": r["source"], "points": json.loads(r["geometry_json"])}
            for r in rows
        ]
    }


def _network_analytics(items: list[dict], conn, live_mode: bool = False) -> dict:
    """Pure-ish network views over live train state and recorded observations."""
    corridors: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for item in items:
        corridors[(item.get("origin") or "?", item.get("destination") or "?")].append(item)
    corridor_rows = []
    for (origin, destination), group in corridors.items():
        summary = delay_summary(group)
        corridor_rows.append({
            "origin": origin, "destination": destination, "trains": len(group),
            "average_delay_minutes": summary["average_delay_minutes"],
            "max_delay_minutes": summary["max_delay_minutes"],
            "on_time_pct": summary["on_time_pct"],
            "delay_known_count": summary["delay_known_count"],
        })
    corridor_rows.sort(key=lambda r: (
        r["average_delay_minutes"] is None,
        -(r["average_delay_minutes"] or 0), r["origin"], r["destination"],
    ))

    # Join the live delay to each scheduled stop to find actual bottlenecks,
    # rather than confusing a busy station with a delayed one.
    stop_rows = conn.execute("SELECT station_code, train_number FROM train_stops").fetchall()
    by_train = {str(i["train_number"]): i for i in items}
    station_stats: dict[str, dict] = defaultdict(
        lambda: {"trains": 0, "delayed": 0, "delay_sum": 0.0, "delay_known": 0}
    )
    for row in stop_rows:
        item = by_train.get(str(row["train_number"]))
        if item is None:
            continue
        stat = station_stats[str(row["station_code"])]
        stat["trains"] += 1
        raw_delay = item.get("delay_minutes")
        if isinstance(raw_delay, (int, float)) and not isinstance(raw_delay, bool):
            stat["delay_sum"] += float(raw_delay)
            stat["delay_known"] += 1
            stat["delayed"] += int(raw_delay >= 30)
    bottlenecks = [
        {"code": code, "trains": s["trains"], "delayed_trains": s["delayed"],
         "average_delay_minutes": (
             round(s["delay_sum"] / s["delay_known"], 1) if s["delay_known"] else None
         ),
         "delay_known_count": s["delay_known"]}
        for code, s in station_stats.items()
    ]
    bottlenecks.sort(key=lambda r: (-r["delayed_trains"], -r["trains"], r["code"]))
    if bottlenecks:
        placeholders = ",".join("?" for _ in bottlenecks[:20])
        codes = [r["code"] for r in bottlenecks[:20]]
        station_rows = conn.execute(
            f"SELECT code, name, latitude, longitude FROM stations WHERE code IN ({placeholders})",
            codes,
        ).fetchall()
        names = {r["code"]: r for r in station_rows}
        for row in bottlenecks[:20]:
            st = names.get(row["code"])
            if st:
                row.update({"name": st["name"], "latitude": st["latitude"], "longitude": st["longitude"]})

    zone_groups: dict[str, list[dict]] = defaultdict(list)
    for item in items:
        zone_groups[item.get("zone") or "UNK"].append(item)
    heatmap = []
    for zone, group in zone_groups.items():
        summary = delay_summary(group)
        avg = summary["average_delay_minutes"]
        heatmap.append({
            "zone": zone, "trains": len(group),
            "average_delay_minutes": avg,
            "max_delay_minutes": summary["max_delay_minutes"],
            "intensity": (
                "unknown" if avg is None else
                "high" if avg >= 30 else ("medium" if avg >= 15 else "low")
            ),
            "delay_known_count": summary["delay_known_count"],
        })
    heatmap.sort(key=lambda r: (
        r["average_delay_minutes"] is None,
        -(r["average_delay_minutes"] or 0),
    ))

    cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    trend_rows = conn.execute(
        "SELECT substr(observed_at, 1, 13) AS hour, AVG(delay_minutes) AS avg_delay,"
        " COUNT(*) AS observations FROM observations"
        " WHERE observed_at >= ? AND delay_minutes IS NOT NULL AND source = ?"
        " GROUP BY substr(observed_at, 1, 13) ORDER BY hour",
        (cutoff, "authorized-feed" if live_mode else "simulator"),
    ).fetchall()
    trend = [{
        "hour": r["hour"], "average_delay_minutes": round(float(r["avg_delay"]), 1),
        "observations": r["observations"],
    } for r in trend_rows]
    return {
        "corridors": corridor_rows[:20],
        "bottleneck_stations": bottlenecks[:20],
        "delay_heatmap": heatmap,
        "punctuality_trend": trend,
        "analytics_basis": (
            "authorized feed state + recorded observations only; no synthetic history"
            if live_mode else
            "live DEMO state + recorded observations only; no synthetic history"
        ),
    }


@router.get("/analytics")
def analytics(hub: TelemetryHub = Depends(get_hub)):
    global _station_traffic_cache
    now = time.monotonic()
    with db_session() as conn:
        revision = reference_revision(conn)
        cache_key = (str(settings.db_path), revision)
        if (_station_traffic_cache is not None
                and _station_traffic_cache[:2] == cache_key
                and now - _station_traffic_cache[2] < _STATION_TRAFFIC_TTL_SEC):
            traffic_items = _station_traffic_cache[3]
        else:
            traffic_items = None
        train_rows = conn.execute(
            "SELECT t.*, g.source AS geometry_source FROM trains t"
            " LEFT JOIN route_geometry g ON g.train_number = t.train_number"
        ).fetchall()
        if hub.live_mode:
            active_ids = {lt.train_number for lt in hub.snapshot()}
            train_rows = [r for r in train_rows if r["train_number"] in active_ids]
        else:
            train_rows = [
                r for r in train_rows if r["geometry_source"] != "authorized-feed"
            ]
        if traffic_items is None:
            traffic_rows = conn.execute(
                "SELECT s.code, s.name, COUNT(DISTINCT ts.train_number) AS trains"
                " FROM stations s"
                " LEFT JOIN train_stops ts ON ts.station_code = s.code"
                " GROUP BY s.code, s.name"
                " ORDER BY trains DESC, s.name, s.code LIMIT 10"
            ).fetchall()
            traffic_items = [
                {"code": r["code"], "name": r["name"], "trains": r["trains"]}
                for r in traffic_rows
            ]
            _station_traffic_cache = (*cache_key, now, traffic_items)
    items = [train_item(r, hub) for r in train_rows]
    with db_session() as conn:
        network_views = _network_analytics(items, conn, live_mode=hub.live_mode)
    summary = delay_summary(items)
    delays = [
        float(i["delay_minutes"]) for i in items
        if isinstance(i.get("delay_minutes"), (int, float))
        and not isinstance(i.get("delay_minutes"), bool)
    ]

    def bucket(lo, hi):
        return sum(1 for d in delays if lo <= d < hi)

    delay_distribution = [
        {"label": "≤0 min", "count": bucket(-10**9, 1)},
        {"label": "1–15 min", "count": bucket(1, 16)},
        {"label": "16–30 min", "count": bucket(16, 31)},
        {"label": "31–60 min", "count": bucket(31, 61)},
        {"label": "60+ min", "count": bucket(61, 10**9)},
    ]
    if summary["delay_unknown_count"]:
        delay_distribution.append({
            "label": "unknown", "count": summary["delay_unknown_count"],
        })
    zone_dist = Counter(i["zone"] for i in items)
    cat_dist = Counter(i["category"] for i in items)
    return {
        "delay_distribution": delay_distribution,
        "punctuality": {
            "on_time_pct": summary["on_time_pct"],
            "average_delay_minutes": summary["average_delay_minutes"],
            "max_delay_minutes": summary["max_delay_minutes"],
            "delay_known_count": summary["delay_known_count"],
            "delay_unknown_count": summary["delay_unknown_count"],
        },
        "zone_distribution": [
            {"zone": k, "trains": v} for k, v in sorted(zone_dist.items())
        ],
        "category_distribution": [
            {"category": k, "trains": v} for k, v in sorted(cat_dist.items())
        ],
        "station_traffic": traffic_items,
        "data_freshness": freshness_counts(hub),
        **network_views,
    }


@router.get("/anomalies")
def anomaly_overview(hub: TelemetryHub = Depends(get_hub)):
    """Current anomaly counts plus the active typed alerts for operators."""
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM alerts WHERE alert_type LIKE 'anomaly:%' AND status = 'active'"
            " ORDER BY created_at DESC, id DESC LIMIT 200"
        ).fetchall()
    alerts = [{
        "id": r["id"], "reference_type": r["reference_type"],
        "reference_id": r["reference_id"], "alert_type": r["alert_type"],
        "severity": r["severity"], "title": r["title"],
        "description": r["description"], "status": r["status"],
        "created_at": r["created_at"], "resolved_at": r["resolved_at"],
    } for r in rows]
    return {
        "counts": dict(hub.anomaly_counts), "alerts": alerts,
        "mode": (
            "LIVE anomaly detection on authorized observations" if hub.live_mode
            else "DEMO anomaly detection on simulated/authorized observations"
        ),
    }


@router.get("/reconciliation")
def reconciliation():
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM alerts WHERE alert_type = 'reconciliation:mismatch'"
            " ORDER BY created_at DESC, id DESC LIMIT 200"
        ).fetchall()
    return {
        "configured": bool(settings.ntes_feed_url),
        "status": "configured" if settings.ntes_feed_url else "unconfigured",
        "conflicts": [{
            "id": r["id"], "reference_id": r["reference_id"], "title": r["title"],
            "description": r["description"], "status": r["status"], "created_at": r["created_at"],
        } for r in rows],
        "mode": "Authorized feed vs DEMO simulator; conflicts are not silently merged",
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
    revision: int | None = None
    if station:
        with db_session() as conn:
            revision = reference_revision(conn)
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
    if revision is None:
        with db_session() as conn:
            revision = reference_revision(conn)
    # Station identity and exact coordinates are part of the key. Rounded
    # coordinates alone can make two nearby stations share a payload with the
    # wrong lat/lng (or station name) after a cache hit.
    key = (revision, station or "", float(lat), float(lng), settings.weather_base_url)
    now_mono = time.monotonic()
    cached = _weather_cache.get(key)
    if cached is not None and (now_mono - cached[0]) < _WEATHER_TTL_SEC:
        return {**cached[1], **base}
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
    """Reference-roster statistics plus, when present, authorized live state.

    RailGrid/eRail counts describe a timetable snapshot, never a real-time
    fleet. The separate ``live_*`` fields are the only values that can describe
    the currently active authorized snapshot.
    """
    snapshot_constants = {
        "snapshot": "2026.12.15",
        "source": "RailGrid India open dataset (github.com/134shubhamyadav/railgrid-india): Datameet/official-roster stations + eRail train catalogue",
        "railgrid_station_codes": 9915,
        "railgrid_geocoded": 9742,
    }
    live_trains = hub.snapshot() if hub.live_mode else []
    live_payload = {
        "mode": (
            "PENDING (authorized feed configured; waiting for a valid snapshot)"
            if hub.feed_pending else
            "LIVE (authorized NTES/CRIS feed)" if hub.live_mode
            else "DEMO (simulated telemetry)"
        ),
        "live_available": bool(hub.live_mode and live_trains),
        "live_train_count": (
            len(live_trains) if hub.live_mode and not hub.feed_pending else None
        ),
        "live_last_feed_at": (
            hub.last_feed_at.isoformat() if hub.live_mode and hub.last_feed_at else None
        ),
        "live_data_freshness": freshness_counts(hub) if hub.live_mode else None,
        "count_basis": (
            "waiting for the first valid authorized snapshot; no live count is available"
            if hub.feed_pending else
            "latest complete authorized snapshot; reference roster is not a live count"
            if hub.live_mode else "no authorized live snapshot; DEMO simulator only"
        ),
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
                "simulated_trains": len(hub.trains), "imported_at": None,
                **live_payload,
                "detail": "Reference roster not imported yet — run backend/scripts/import_railgrid.py. "
                          "These are timetable/reference counts, not real-time train counts.",
            }
        columns = {row[1] for row in conn.execute("PRAGMA table_info(feed_trains)")}
        wire_incompatible_sql = (
            "COALESCE(SUM(wire_compatible = 0), 0)" if "wire_compatible" in columns else "0"
        )
        stats = conn.execute(
            "SELECT COUNT(*) AS total,"
            " COALESCE(SUM(train_status = 'ACTIVE'), 0) AS active,"
            " COALESCE(SUM(operating_days LIKE '%Friday%'), 0) AS fri_all,"
            " COALESCE(SUM(train_status = 'ACTIVE' AND operating_days LIKE '%Friday%'), 0) AS fri_active,"
            f" {wire_incompatible_sql} AS wire_incompatible FROM feed_trains"
        ).fetchone()
        total = stats["total"]
        active = stats["active"]
        fri_all = stats["fri_all"]
        fri_active = stats["fri_active"]
        wire_incompatible = stats["wire_incompatible"]
        if "wire_compatible" not in columns:
            # Read-only compatibility check for databases created before the
            # importer added the flag; never mutate a GET request's database.
            wire_incompatible = sum(
                not is_wire_compatible_train_number(row["train_number"])
                for row in conn.execute("SELECT train_number FROM feed_trains").fetchall()
            )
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
        "wire_compatible_train_services": total - wire_incompatible,
        "wire_incompatible_train_numbers": wire_incompatible,
        "stations_in_db": stations_in_db,
        "simulated_trains": len(hub.trains),
        "imported_at": meta.get("imported_at"),
        **live_payload,
    }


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
    max_records = max(1, int(getattr(settings, "feed_max_records", 50000)))
    if len(records) > max_records:
        raise HTTPException(422, f"A feed batch is limited to {max_records} observations")
    with db_session() as conn:
        applied = apply_feed_observations(conn, request_hub, records)
    return {"applied": applied, "total_received": len(records)}
