"""Focused regression tests for lifecycle, feed, and credential hardening."""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.auth import issue_jwt, verify_jwt
from app.database import connect, init_db, seed_if_empty
from app.ingestion import apply_feed_observations
from app.simulation import LiveTrain, TelemetryHub


def test_jwt_requires_an_expiry(tmp_path: Path):
    secret = "a-test-secret-with-enough-length"
    token = issue_jwt("operator", "operator", secret)
    assert verify_jwt(token, secret)["role"] == "operator"
    header, payload, signature = token.split(".")
    # A structurally valid signature without exp must not be accepted.
    import base64
    import json
    import hmac
    import hashlib

    def decode(segment: str):
        return json.loads(base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4)))

    claims = decode(payload)
    claims.pop("exp")
    encoded = base64.urlsafe_b64encode(
        json.dumps(claims, separators=(",", ":")).encode()
    ).rstrip(b"=").decode()
    signing_input = f"{header}.{encoded}".encode()
    sig = base64.urlsafe_b64encode(
        hmac.new(secret.encode(), signing_input, hashlib.sha256).digest()
    ).rstrip(b"=").decode()
    assert verify_jwt(f"{header}.{encoded}.{sig}", secret) is None


def test_warm_restore_preserves_saved_observation(tmp_path: Path):
    conn = connect(tmp_path / "warm.db")
    try:
        init_db(conn)
        seed_if_empty(conn)
        first = TelemetryHub()
        first.load(conn)
        train = first.get("12951")
        assert train is not None
        saved_lat, saved_lng = 20.1234, 75.4321
        conn.execute(
            "INSERT OR REPLACE INTO hub_state"
            "(train_number, progress_km, delay_minutes, lat, lng, saved_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (train.train_number, train.progress_km, 17.0, saved_lat, saved_lng,
             datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()
        restored = TelemetryHub()
        restored.load(conn)
        assert restored.restore_state(conn) == 1
        assert restored.get("12951").lat == saved_lat
        assert restored.get("12951").lng == saved_lng
    finally:
        conn.close()


def test_feed_rejects_bad_timestamp_without_mutating_train(tmp_path: Path):
    conn = connect(tmp_path / "feed.db")
    try:
        init_db(conn)
        seed_if_empty(conn)
        hub = TelemetryHub()
        hub.load(conn)
        hub.sim_run_id = "feed-run-test"
        train = hub.get("12951")
        assert train is not None
        before = (train.lat, train.lng, train.delay_minutes)
        applied = apply_feed_observations(conn, hub, [
            {"train_number": "12951", "lat": 22.0, "lng": 76.0,
             "delay_minutes": 99, "observed_at": "not-a-timestamp"},
            {"train_number": "12951", "lat": 22.0, "lng": 76.0,
             "delay_minutes": 9, "observed_at": "2026-01-01T00:00:00Z"},
        ])
        assert applied == 1
        row = conn.execute(
            "SELECT observed_at, sim_run_id FROM observations"
            " WHERE train_number='12951' ORDER BY id DESC LIMIT 1"
        ).fetchone()
        assert row["sim_run_id"] == "feed-run-test"
        assert row["observed_at"].startswith("2026-01-01T00:00:00")
        # The invalid record was rejected before changing live state; the valid
        # record is the only one applied.
        assert train.delay_minutes == 9
        assert before != (train.lat, train.lng, train.delay_minutes)
    finally:
        conn.close()


def test_empty_geometry_does_not_wrap_or_move():
    hub = TelemetryHub()
    hub.last_tick_at = datetime.now(timezone.utc)
    hub.trains["empty"] = LiveTrain(
        train_number="empty", points=[], cum=[], total_km=0.0,
        stop_distances=[], progress_km=0.0, rng=random.Random(1),
    )
    hub.tick(2.0)
    train = hub.trains["empty"]
    assert train.progress_km == 0
    assert train.speed_kmh == 0
