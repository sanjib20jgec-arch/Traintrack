"""Regression tests for telemetry and simulator correctness edge cases."""
from __future__ import annotations

import random
from datetime import datetime, timezone

from app.anomalies import detect_train_anomalies
from app.simulation import LiveTrain, TelemetryHub, decode_frame, encode_frame
from app.tracks import cumulative_lengths


def _wrapped_train(*, wrapped: bool) -> LiveTrain:
    points = [(20.0, 70.0), (30.0, 80.0)]
    return LiveTrain(
        train_number="12951",
        points=points,
        cum=cumulative_lengths(points),
        total_km=cumulative_lengths(points)[-1],
        stop_distances=[0.0, cumulative_lengths(points)[-1]],
        progress_km=0.0,
        speed_kmh=60.0,
        avg_speed_kmh=60.0,
        prev_lat=30.0,
        prev_lng=80.0,
        lat=20.0,
        lng=70.0,
        last_seen=datetime.now(timezone.utc),
        near_stop=True,
        wrapped=wrapped,
        rng=random.Random(1),
    )


def test_signed_delay_roundtrips_without_losing_early_arrivals():
    early = encode_frame("12951", 70.0, 20.0, 90.0, -5)
    delayed = encode_frame("12951", 70.0, 20.0, 90.0, 42)

    assert len(early) == len(delayed) == 16
    assert decode_frame(early)[-1] == -5
    assert decode_frame(delayed)[-1] == 42


def test_expected_trip_wrap_is_not_a_teleport_anomaly():
    wrapped = _wrapped_train(wrapped=True)
    assert "teleport" not in detect_train_anomalies(wrapped, 2 / 60)

    # The same large jump is still suspicious when it is not an expected wrap.
    unexpected = _wrapped_train(wrapped=False)
    assert "teleport" in detect_train_anomalies(unexpected, 2 / 60)


def test_simulator_sets_wrap_state_before_anomaly_detection():
    points = [(20.0, 70.0), (30.0, 80.0)]
    cum = cumulative_lengths(points)
    train = LiveTrain(
        train_number="12951",
        points=points,
        cum=cum,
        total_km=cum[-1],
        stop_distances=[0.0, cum[-1]],
        progress_km=cum[-1] - 0.001,
        avg_speed_kmh=60.0,
        rng=random.Random(1),
    )
    hub = TelemetryHub()
    hub.trains[train.train_number] = train
    hub._place(train)

    hub.tick(2)

    assert train.wrapped
    assert "teleport" not in detect_train_anomalies(train, hub.last_dt_min)
