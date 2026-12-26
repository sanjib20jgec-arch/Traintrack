"""Regression tests for the W1–W5 correctness/advanced-feature contracts."""
from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.database import connect, init_db, seed_if_empty
from app.predictive import predict_stop
from app.rules import load_rules, save_rule, validate_rule
from app.simulation import LiveTrain, TelemetryHub
from app.tracks import (
    cumulative_lengths,
    nearest_arc_distance,
    route_geometry_issues,
)


def _train() -> LiveTrain:
    points = [(20.0, 70.0), (20.0, 71.0)]
    cum = cumulative_lengths(points)
    return LiveTrain(
        train_number="12951", points=points, cum=cum, total_km=cum[-1],
        stop_distances=[0.0, cum[-1]], progress_km=0.0, speed_kmh=60.0,
        avg_speed_kmh=60.0, delay_minutes=20.0, rng=random.Random(4),
    )


def test_route_validation_and_arc_projection():
    assert route_geometry_issues([(20.0, 70.0), (20.0, 71.0)]) == []
    assert route_geometry_issues([(20.0, 70.0), (0.0, 0.0)])
    assert route_geometry_issues([(20.0, 70.0), (20.0, 90.0)])
    points = [(20.0, 70.0), (20.0, 71.0)]
    assert 0 < nearest_arc_distance(points, (20.0, 70.5)) < cumulative_lengths(points)[-1]


def test_non_finite_and_overflow_geometry_is_rejected():
    from app.tracks import is_valid_coordinate

    assert not is_valid_coordinate((float("nan"), 70.0))
    assert not is_valid_coordinate((float("inf"), 70.0))
    assert not is_valid_coordinate((10**10000, 70.0))
    assert route_geometry_issues([(20.0, 70.0), (float("inf"), 71.0)])


def test_schedule_shift_uses_time_of_day_and_reports_day_offset():
    from app.routers.helpers import shift_hhmm, shifted_schedule

    assert shifted_schedule("22:30", 120) == ("00:30", 1)
    assert shifted_schedule("01:00", -180) == ("22:00", -1)
    assert shift_hhmm("22:30", 120) == "00:30 (+1d)"
    assert shift_hhmm("not-a-time", 30) == "not-a-time"
    assert shift_hhmm("23:59", 1) == "00:00 (+1d)"


def test_predictive_eta_uses_remaining_arc_and_bounded_propagation():
    lt = _train()
    first = predict_stop(lt, lt.total_km / 2, now=datetime.now(timezone.utc), downstream_index=0)
    later = predict_stop(lt, lt.total_km / 2, now=datetime.now(timezone.utc), downstream_index=3)
    assert first["eta_minutes"] > 0
    assert later["predicted_eta_minutes"] >= first["predicted_eta_minutes"]
    assert later["predicted_delay_minutes"] >= first["predicted_delay_minutes"]
    assert later["predicted_eta_minutes"] - first["predicted_eta_minutes"] <= 15


def test_persistent_rules_are_validated(tmp_path: Path):
    conn = connect(tmp_path / "rules.db")
    try:
        init_db(conn)
        save_rule(conn, "delay_warning_min", 40)
        assert load_rules(conn)["delay_warning_min"] == 40
        try:
            validate_rule("delay_warning_min", float("nan"))
        except ValueError:
            pass
        else:
            raise AssertionError("NaN rule was accepted")
    finally:
        conn.close()


def test_seeded_route_km_matches_geometry_invariant(tmp_path: Path):
    conn = connect(tmp_path / "routes.db")
    try:
        init_db(conn)
        seed_if_empty(conn)
        hub = TelemetryHub()
        hub.load(conn)
        for lt in hub.snapshot():
            rows = conn.execute(
                "SELECT route_km FROM train_stops WHERE train_number = ? ORDER BY sequence",
                (lt.train_number,),
            ).fetchall()
            if rows and lt.total_km > 0:
                assert abs(lt.total_km - float(rows[-1]["route_km"])) / lt.total_km < 0.01
    finally:
        conn.close()


def test_historical_session_never_invents_points(tmp_path: Path):
    from app.ingestion import historical_session

    conn = connect(tmp_path / "honest-history.db")
    try:
        init_db(conn)
        seed_if_empty(conn)
        empty = historical_session(conn, None, "12951", 30, "run-empty")
        assert empty["basis"] == "unavailable"
        assert empty["points"] == []

        observed_at = datetime.now(timezone.utc).isoformat()
        conn.execute(
            "INSERT INTO observations(train_number, latitude, longitude, observed_at, sim_run_id)"
            " VALUES ('12951', 20.0, 70.0, ?, 'run-sparse')",
            (observed_at,),
        )
        conn.commit()
        sparse = historical_session(conn, None, "12951", 30, "run-sparse")
        assert sparse["basis"] == "recorded"
        assert sparse["complete"] is False
        assert len(sparse["points"]) == 1
        assert sparse["points"][0]["lat"] == 20.0
    finally:
        conn.close()


def test_history_and_replay_are_scoped_to_one_simulation_run(tmp_path: Path):
    from app.ingestion import historical_session, replay_at

    conn = connect(tmp_path / "run-scoped-history.db")
    try:
        init_db(conn)
        now = datetime.now(timezone.utc)
        rows = []
        for run, start, end in (("run-a", 20.0, 22.0), ("run-b", 50.0, 60.0)):
            rows.extend([
                ("12951", start, 70.0, (now - timedelta(minutes=1)).isoformat(), run),
                ("12951", end, 70.0, (now + timedelta(minutes=1)).isoformat(), run),
            ])
        conn.executemany(
            "INSERT INTO observations(train_number, latitude, longitude, observed_at, sim_run_id)"
            " VALUES (?, ?, ?, ?, ?)", rows,
        )
        conn.commit()
        history = historical_session(conn, None, "12951", 30, "run-a")
        assert history["basis"] == "recorded"
        assert {point["lat"] for point in history["points"]} == {20.0, 22.0}
        replay = replay_at(conn, "12951", now.isoformat(), "run-a")
        assert replay["basis"] == "recorded"
        assert replay["points"][0]["lat"] == 21.0
        missing = replay_at(conn, "12951", now.isoformat(), "missing-run")
        assert missing["basis"] == "unavailable"
        assert missing["points"] == []
    finally:
        conn.close()


def test_recorded_replay_interpolates_without_synthetic_fallback(tmp_path: Path):
    from app.ingestion import replay_at

    conn = connect(tmp_path / "replay.db")
    try:
        init_db(conn)
        now = datetime.now(timezone.utc)
        for i in range(2):
            conn.execute(
                "INSERT INTO observations(train_number, latitude, longitude, observed_at, sim_run_id)"
                " VALUES ('12951', ?, ?, ?, 'run-a')",
                (20.0 + i, 70.0 + i, (now + timedelta(minutes=i)).isoformat()),
            )
        conn.commit()
        result = replay_at(conn, "12951", (now + timedelta(seconds=30)).isoformat(), "run-a")
        assert result["basis"] == "recorded"
        assert result["points"][0]["lat"] == 20.5
        missing = replay_at(conn, "12951", (now - timedelta(days=2)).isoformat(), "run-a")
        assert missing["basis"] == "unavailable"
    finally:
        conn.close()
