"""Predictive ETA helpers for the DEMO fleet.

The estimate is intentionally explainable: remaining arc length / current
speed gives the travel time. A bounded knock-on component is added for stops
 downstream of the current one; the current train's delay is *not* added a
second time merely because it is already visible in its position/delay fields.
No claim is made that this is an official Indian Railways prediction.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from .simulation import LiveTrain


def _now(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _unavailable_eta() -> dict:
    return {
        "eta_minutes": None, "predicted_eta_minutes": None,
        "predicted_delay_minutes": None, "predicted_arrival": None,
        "eta_basis": "unavailable", "confidence": "unknown",
    }


def predict_stop(
    lt: LiveTrain,
    target_route_km: float,
    *,
    now: datetime | None = None,
    downstream_index: int = 0,
) -> dict:
    """Return travel, predicted ETA and delay-propagation metadata for a stop.

    ``downstream_index`` is zero for the next stop and increases for later
    stops. At most 15 minutes of knock-on delay is added, preventing a single
    delayed train from producing absurd multi-hour cascades in the demo.
    Missing geometry or unusable numeric state is explicitly unavailable.
    """
    current = _now(now)
    if "delay_minutes" in getattr(lt, "telemetry_missing", set()):
        # A missing upstream delay is unknown, not a zero-delay observation.
        return _unavailable_eta()
    try:
        points = lt.points
        target = float(target_route_km)
        progress = float(lt.progress_km)
        total = float(lt.total_km)
        delay = float(lt.delay_minutes)
        measured_speed = float(lt.speed_kmh)
        average_speed = float(lt.avg_speed_kmh)
        downstream = max(0, int(downstream_index))
    except (AttributeError, TypeError, ValueError, OverflowError):
        return _unavailable_eta()
    numeric = (target, progress, total, delay, measured_speed, average_speed)
    if (not points or not all(math.isfinite(value) for value in numeric)
            or target < 0 or progress < 0 or total <= 0
            or measured_speed < 0 or average_speed < 0
            or progress > total + 0.01):
        return _unavailable_eta()
    if target > total:
        # Stored route distances are rounded (often to 0.1 km), while
        # total_km is the precise polyline length. Clamp only that small
        # rounding discrepancy; genuinely off-route targets stay unavailable.
        tolerance = max(0.1, total * 0.001)
        if target - total > tolerance:
            return _unavailable_eta()
        target = total
    remaining = max(0.0, target - progress)
    if remaining <= 0.01:
        return {
            "eta_minutes": 0,
            "predicted_eta_minutes": 0,
            "predicted_delay_minutes": round(max(0.0, delay), 1),
            "predicted_arrival": current.isoformat(),
            "eta_basis": "completed",
            "confidence": "high",
        }

    # A stationary train may use its known average speed with low confidence;
    # no speed or geometry means no invented ETA.
    if measured_speed > 0:
        speed = measured_speed
        confidence = "medium"
        eta_basis = "remaining_route_km/current_speed+bounded_downstream_propagation"
    elif average_speed > 0:
        speed = average_speed * 0.5
        confidence = "low"
        eta_basis = "remaining_route_km/average_speed+bounded_downstream_propagation"
    else:
        return _unavailable_eta()
    travel_minutes = remaining / speed * 60.0
    if not math.isfinite(travel_minutes) or travel_minutes > 7 * 24 * 60:
        return _unavailable_eta()
    # Avoid converting an arbitrarily large sequence number to float before
    # applying the cap; malformed input must not turn into a 500 response.
    propagation = 15.0 if downstream >= 8 else downstream * 2.0
    predicted_minutes = travel_minutes + propagation
    delay = max(0.0, delay + propagation)
    return {
        "eta_minutes": round(travel_minutes),
        "predicted_eta_minutes": round(predicted_minutes),
        "predicted_delay_minutes": round(delay, 1),
        "predicted_arrival": (current + timedelta(minutes=predicted_minutes)).isoformat(),
        "eta_basis": eta_basis,
        "confidence": confidence,
    }


def predict_train_stops(lt: LiveTrain, stops: list[dict]) -> list[dict]:
    """Convenience helper for callers with a sequence-ordered stop list."""
    out: list[dict] = []
    for stop in stops:
        try:
            raw_target = stop.get("route_km", stop.get("distance_km"))
            if raw_target is None or stop.get("sequence", 1) is None:
                raise ValueError("stop is missing route or sequence data")
            target = float(raw_target)
            downstream = max(0, int(stop.get("sequence", 1)) - 1)
        except (AttributeError, TypeError, ValueError, OverflowError):
            if isinstance(stop, dict):
                out.append({**stop, **_unavailable_eta()})
            else:
                out.append(_unavailable_eta())
            continue
        prediction = predict_stop(lt, target, downstream_index=downstream)
        out.append({**stop, **prediction})
    return out
