"""Import OSM track geometry for train legs via the Overpass API.

For every leg between consecutive stops the script fetches railway ways in
the leg bounding box (cached under backend/data/osm/), builds a graph,
finds the shortest rail path between the stop nodes, and stitches the legs
into per-train polylines stored in `route_geometry`.

Any leg that cannot be fetched (offline, no network route to Overpass) or
connected degrades to a straight line and the train is labelled `mixed` /
`schematic` in the geometry `source`.

Usage:
  python scripts/import_osm_tracks.py [--db br3d_dev.db] [--offline]
                                      [--force] [--train 12951]
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.database import connect  # noqa: E402
from app.tracks import dijkstra_path, haversine_km, simplify_points  # noqa: E402

BACKEND = Path(__file__).resolve().parents[1]
CACHE_DIR = BACKEND / "data" / "osm"
OVERPASS = "https://overpass-api.de/api/interpreter"
PAD_DEG = 0.35


def fetch_leg(cache_key: str, a, b, force: bool) -> dict | None:
    cache = CACHE_DIR / f"{cache_key}.json"
    if cache.exists() and not force:
        return json.loads(cache.read_text(encoding="utf-8"))
    lat_lo, lat_hi = sorted([a[0], b[0]])
    lng_lo, lng_hi = sorted([a[1], b[1]])
    bbox = f"{lat_lo - PAD_DEG},{lng_lo - PAD_DEG},{lat_hi + PAD_DEG},{lng_hi + PAD_DEG}"
    query = (
        f'[out:json][timeout:60];way["railway"~"^(rail|train)$"]({bbox});'
        f"out geom;"
    )
    data = urllib.parse.urlencode({"data": query}).encode()
    req = urllib.request.Request(OVERPASS, data=data, headers={"User-Agent": "BharatRail3D/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=90) as resp:  # noqa: S310 (fixed host)
            payload = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:  # offline / unreachable -> caller falls back
        print(f"  fetch failed ({exc}); using straight-line fallback", file=sys.stderr)
        return None
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps(payload), encoding="utf-8")
    return payload


def build_graph(payload: dict) -> tuple[dict, dict]:
    """Nodes keyed by rounded (lat,lng); edges weighted by haversine km."""
    graph: dict[str, dict[str, float]] = {}
    nodes: dict[str, tuple[float, float]] = {}

    def nid(lat, lng):
        key = f"{round(lat, 5)},{round(lng, 5)}"
        nodes[key] = (lat, lng)
        return key

    for el in payload.get("elements", []):
        geom = el.get("geometry") or []
        ids = [nid(g["lat"], g["lon"]) for g in geom]
        for u, v in zip(ids, ids[1:]):
            w = haversine_km(nodes[u], nodes[v])
            graph.setdefault(u, {}).setdefault(v, w)
            graph.setdefault(v, {}).setdefault(u, w)
    return graph, nodes


def nearest_node(nodes: dict, pt) -> str | None:
    best, best_d = None, float("inf")
    for key, coord in nodes.items():
        d = haversine_km(pt, coord)
        if d < best_d:
            best, best_d = key, d
    return best


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="br3d_dev.db")
    ap.add_argument("--offline", action="store_true", help="rebuild from cache only")
    ap.add_argument("--force", action="store_true", help="refetch even if cached")
    ap.add_argument("--train", default="", help="only import this train number")
    args = ap.parse_args()

    db_path = Path(args.db)
    if not db_path.is_absolute():
        db_path = BACKEND / db_path
    conn = connect(db_path)
    trains = conn.execute("SELECT train_number FROM trains ORDER BY train_number").fetchall()
    report = {}
    for t in trains:
        num = t["train_number"]
        if args.train and num != args.train:
            continue
        stops = conn.execute(
            "SELECT s.code, s.latitude, s.longitude FROM train_stops ts"
            " JOIN stations s ON s.code = ts.station_code"
            " WHERE ts.train_number = ? ORDER BY ts.sequence", (num,),
        ).fetchall()
        coords = [(r["latitude"], r["longitude"]) for r in stops]
        stitched: list[tuple[float, float]] = [coords[0]]
        legs_ok = 0
        for i, (a, b) in enumerate(zip(coords, coords[1:])):
            leg_pts = None
            if not args.offline:
                payload = fetch_leg(f"{num}_leg{i}", a, b, args.force)
            else:
                cache = CACHE_DIR / f"{num}_leg{i}.json"
                payload = json.loads(cache.read_text()) if cache.exists() else None
            if payload:
                graph, nodes = build_graph(payload)
                start, goal = nearest_node(nodes, a), nearest_node(nodes, b)
                path = dijkstra_path(graph, start, goal) if start and goal else None
                if path:
                    leg_pts = [nodes[n] for n in path]
                    legs_ok += 1
            if leg_pts:
                stitched.extend(leg_pts[1:])
            else:
                stitched.append(b)
        source = "osm" if legs_ok == len(coords) - 1 else ("mixed" if legs_ok else "schematic")
        simplified = simplify_points(stitched, tolerance_km=0.1)
        geometry = [[lng, lat] for lat, lng in simplified]
        conn.execute(
            "INSERT OR REPLACE INTO route_geometry(train_number, geometry_json, source)"
            " VALUES (?, ?, ?)",
            (num, json.dumps(geometry), source),
        )
        report[num] = {"source": source, "points": len(geometry),
                       "legs_osm": legs_ok, "legs_total": len(coords) - 1}
        print(f"{num}: {source} ({len(geometry)} points, {legs_ok}/{len(coords)-1} legs on OSM)")
    conn.commit()
    conn.close()
    (BACKEND / "data").mkdir(exist_ok=True)
    (BACKEND / "data" / "osm_import_report.json").write_text(
        json.dumps(report, indent=2), encoding="utf-8")
    print(f"Report: {BACKEND / 'data' / 'osm_import_report.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
