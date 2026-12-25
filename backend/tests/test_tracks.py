"""Geographic-accuracy + performance tests for the pure geometry helpers."""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.tracks import (  # noqa: E402
    bearing_deg,
    convex_hull,
    cumulative_lengths,
    haversine_km,
    position_at,
)

NDLS = (28.6448, 77.2167)
MMCT = (18.9720, 72.8282)
MAS = (13.0826, 80.2707)


def test_haversine_known_distances():
    # Delhi-New Delhi to Mumbai Central straight-line is ~1,160 km.
    d = haversine_km(NDLS, MMCT)
    assert 1100 < d < 1220
    # Delhi to Chennai straight-line is ~1,760 km.
    d2 = haversine_km(NDLS, MAS)
    assert 1680 < d2 < 1850
    assert haversine_km(NDLS, NDLS) == 0.0


def test_bearing_cardinal():
    north = bearing_deg((20.0, 77.0), (25.0, 77.0))
    assert north < 1.0 or north > 359.0
    east = bearing_deg((20.0, 77.0), (20.0, 82.0))
    assert 80 < east < 100


def test_position_at_endpoints_and_midpoint():
    pts = [(10.0, 77.0), (20.0, 77.0), (30.0, 77.0)]
    total = cumulative_lengths(pts)[-1]
    start, heading, _ = position_at(pts, 0)
    assert start == pts[0] and heading < 1.0
    end, _, _ = position_at(pts, total + 999)  # clamps to destination
    assert end == pts[-1]
    mid, _, _ = position_at(pts, total / 2)
    assert abs(mid[0] - 20.0) < 0.01  # equal legs -> midpoint is the middle point


def test_convex_hull_square():
    pts = [(0.0, 0.0), (0.0, 10.0), (10.0, 10.0), (10.0, 0.0), (5.0, 5.0)]
    hull = convex_hull(pts)
    assert len(hull) == 4  # interior point excluded
    assert (5.0, 5.0) not in hull


def test_position_at_performance_long_route():
    # 1,500-point route: arc-length lookup must stay fast (called per tick).
    pts = [(8.0 + i * 0.02, 68.0 + i * 0.02) for i in range(1500)]
    total = cumulative_lengths(pts)[-1]
    start = time.perf_counter()
    for k in range(200):
        position_at(pts, total * (k % 100) / 100.0)
    assert time.perf_counter() - start < 2.0
