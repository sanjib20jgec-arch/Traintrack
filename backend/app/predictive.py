"""Predictive ETA helpers for the DEMO fleet.

The estimate is intentionally explainable: remaining arc length / current
speed gives the travel time. A bounded knock-on component is added for stops
 downstream of the current one; the current train's delay is *not* added a
second time merely because it is already visible in its position/delay fields.
No claim is made that this is an official Indian Railways prediction.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .simulation import LiveTrain


def _now(value: datetime | None) -> datetime:
    if value is None:
        return datetime.now(timezone.utc)
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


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
    """
    current = _now(now)
    remaining = max(0.0, float(target_route_km) - float(lt.progress_km))
    if remaining <= 0.01:
        return {
            "eta_minutes": 0,
            "predicted_eta_minutes": 0,
            "predicted_delay_minutes": round(max(0.0, lt.delay_minutes), 1),
            "predicted_arrival": current.isoformat(),
            "eta_basis": "completed",
            "confidence": "high",
        }

    # A stationary/feeding train still gets a conservative estimate based on
    # its average speed, rather than infinity or a fabricated zero ETA.
    measured_speed = float(lt.speed_kmh)
    speed = measured_speed if measured_speed > 0 else max(5.0, float(lt.avg_speed_kmh) * 0.5)
    travel_minutes = remaining / speed * 60.0
    propagation = min(15.0, max(0, int(downstream_index)) * 2.0)
    predicted_minutes = travel_minutes + propagation
    delay = max(0.0, float(lt.delay_minutes) + propagation)
    confidence = "medium" if measured_speed > 0 else "low"
    return {
        "eta_minutes": round(travel_minutes),
        "predicted_eta_minutes": round(predicted_minutes),
        "predicted_delay_minutes": round(delay, 1),
        "predicted_arrival": (current + timedelta(minutes=predicted_minutes)).isoformat(),
        "eta_basis": "remaining_route_km/current_speed+bounded_downstream_propagation",
        "confidence": confidence,
    }


def predict_train_stops(lt: LiveTrain, stops: list[dict]) -> list[dict]:
    """Convenience helper for callers with a sequence-ordered stop list."""
    out: list[dict] = []
    for stop in stops:
        target = float(stop.get("route_km", stop.get("distance_km", 0.0)) or 0.0)
        prediction = predict_stop(
            lt, target, downstream_index=max(0, int(stop.get("sequence", 1)) - 1)
        )
        out.append({**stop, **prediction})
    return out
