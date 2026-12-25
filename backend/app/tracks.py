"""Pure geometry helpers: distances, bearings, arc-length positioning,
polyline simplification and (for the OSM import script) graph routing."""
from __future__ import annotations

import heapq
import math
from typing import Iterable, Sequence

Point = tuple[float, float]  # (lat, lng)
EARTH_R_KM = 6371.0088


def haversine_km(a: Point, b: Point) -> float:
    lat1, lng1, lat2, lng2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    dlat, dlng = lat2 - lat1, lng2 - lng1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlng / 2) ** 2
    return 2 * EARTH_R_KM * math.asin(min(1.0, math.sqrt(h)))


def bearing_deg(a: Point, b: Point) -> float:
    lat1, lng1, lat2, lng2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    y = math.sin(lng2 - lng1) * math.cos(lat2)
    x = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(lng2 - lng1)
    return (math.degrees(math.atan2(y, x)) + 360.0) % 360.0


def cumulative_lengths(points: Sequence[Point]) -> list[float]:
    out = [0.0]
    for i in range(1, len(points)):
        out.append(out[-1] + haversine_km(points[i - 1], points[i]))
    return out


def total_length(points: Sequence[Point]) -> float:
    cum = cumulative_lengths(points)
    return cum[-1] if cum else 0.0


def position_at(points: Sequence[Point], distance_km: float) -> tuple[Point, float, int]:
    """Return (point, heading_deg, segment_index) at arc distance `distance_km`."""
    if not points:
        return (0.0, 0.0), 0.0, 0
    if len(points) == 1:
        return points[0], 0.0, 0
    cum = cumulative_lengths(points)
    d = max(0.0, min(distance_km, cum[-1]))
    for i in range(1, len(cum)):
        if d <= cum[i] or i == len(cum) - 1:
            seg_len = cum[i] - cum[i - 1]
            frac = 0.0 if seg_len == 0 else (d - cum[i - 1]) / seg_len
            a, b = points[i - 1], points[i]
            pt = (a[0] + (b[0] - a[0]) * frac, a[1] + (b[1] - a[1]) * frac)
            return pt, bearing_deg(a, b), i - 1
    return points[-1], bearing_deg(points[-2], points[-1]), len(points) - 2


def interpolate_position(points: Sequence[Point], frac: float) -> Point:
    total = total_length(points)
    pt, _, _ = position_at(points, max(0.0, min(1.0, frac)) * total)
    return pt


def simplify_points(points: Sequence[Point], tolerance_km: float = 0.15) -> list[Point]:
    """Distance-based thinning: keep points at least `tolerance_km` apart."""
    if len(points) <= 2:
        return list(points)
    kept = [points[0]]
    for p in points[1:-1]:
        if haversine_km(kept[-1], p) >= tolerance_km:
            kept.append(p)
    kept.append(points[-1])
    return kept


def dijkstra_path(
    graph: dict[str, dict[str, float]], start: str, goal: str
) -> list[str] | None:
    """Shortest path in an undirected weighted graph (used by OSM import)."""
    if start not in graph or goal not in graph:
        return None
    dist: dict[str, float] = {start: 0.0}
    prev: dict[str, str] = {}
    pq: list[tuple[float, str]] = [(0.0, start)]
    seen: set[str] = set()
    while pq:
        d, u = heapq.heappop(pq)
        if u in seen:
            continue
        seen.add(u)
        if u == goal:
            break
        for v, w in graph.get(u, {}).items():
            nd = d + w
            if v not in dist or nd < dist[v]:
                dist[v] = nd
                prev[v] = u
                heapq.heappush(pq, (nd, v))
    if goal not in dist:
        return None
    path = [goal]
    while path[-1] != start:
        path.append(prev[path[-1]])
    return list(reversed(path))


def convex_hull(points: Sequence[Point]) -> list[Point]:
    """Monotone-chain convex hull over (lat, lng) points.

    Used only to draw *indicative* zone extents (station hulls) — these are
    explicitly NOT official railway zone boundaries.
    """
    pts = sorted(set(points))
    if len(pts) <= 1:
        return list(pts)

    def cross(o: Point, a: Point, b: Point) -> float:
        # x = lng, y = lat
        return (a[1] - o[1]) * (b[0] - o[0]) - (a[0] - o[0]) * (b[1] - o[1])

    lower: list[Point] = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper: list[Point] = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def points_from_geojson_coords(coords: Iterable[Sequence[float]]) -> list[Point]:
    # GeoJSON is [lng, lat]; our internal points are (lat, lng).
    return [(float(c[1]), float(c[0])) for c in coords]
