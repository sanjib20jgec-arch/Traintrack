"""Contract tests for an authorized, complete live-train snapshot.

The records are synthetic fixtures used only to test the adapter. They are not
presented as NTES data and do not enable a live provider by themselves.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from app.config import settings
from app.database import connect, init_db, seed_if_empty
from app.ingestion import apply_feed_observations, historical_session, poll_authorized_feed
from app.routers.network import feed_stats, overview
from app.routers.trains import historical, list_trains, train_detail
from app.simulation import TelemetryHub, decode_frame, live_dict


def _live_hub(path: Path) -> tuple[object, TelemetryHub]:
    conn = connect(path)
    init_db(conn)
    seed_if_empty(conn)
    hub = TelemetryHub()
    hub.load(conn)
    return conn, hub


def _records() -> list[dict]:
    return [
        {"train_number": "12951", "lat": 22.0, "lng": 76.0, "delay_minutes": 9},
        {
            "train_number": "99999",
            "train_name": "Fixture Live Train",
            "lat": 25.0,
            "lng": 78.0,
            "speed_kmh": 55,
            "heading": 90,
            "delay_minutes": -3,
        },
    ]


def test_feed_pending_is_not_a_live_count(tmp_path: Path, monkeypatch):
    conn, hub = _live_hub(tmp_path / "pending.db")
    try:
        hub.live_mode = True
        assert hub.feed_pending
        body = feed_stats(hub=hub)
        assert body["live_available"] is False
        assert body["live_train_count"] is None
        assert body["count_basis"].startswith("waiting")
        assert overview(hub=hub)["mode"].startswith("PENDING")
        monkeypatch.setattr(settings, "db_path", tmp_path / "pending.db")
    finally:
        conn.close()


def test_live_snapshot_adds_unknown_train_and_simulator_cannot_overwrite(tmp_path: Path):
    conn, hub = _live_hub(tmp_path / "live.db")
    try:
        assert apply_feed_observations(conn, hub, _records(), activate=True) == 2
        assert hub.live_mode
        assert len(hub.snapshot()) == 2
        live = hub.get("99999")
        assert live is not None
        assert live.source == "authorized-feed"
        before = (live.lat, live.lng, live.delay_minutes)

        hub.tick(2)

        assert before == (live.lat, live.lng, live.delay_minutes)
        frames = hub.encode_all()
        assert len(frames) == 32
        assert decode_frame(frames[16:])[-1] == -3
        row = conn.execute(
            "SELECT train_name, origin_station_code FROM trains WHERE train_number='99999'"
        ).fetchone()
        assert row["train_name"] == "Fixture Live Train"
        assert row["origin_station_code"] == "UNK"
    finally:
        conn.close()


def test_live_snapshot_replaces_stale_active_trains(tmp_path: Path):
    conn, hub = _live_hub(tmp_path / "live.db")
    try:
        apply_feed_observations(conn, hub, _records(), activate=True)
        apply_feed_observations(
            conn,
            hub,
            [{"train_number": "99999", "lat": 26.0, "lng": 79.0}],
            activate=True,
        )

        assert [train.train_number for train in hub.snapshot()] == ["99999"]
        assert hub.get("12951") is None
        # Reference metadata is retained, but it is not an active train.
        assert conn.execute(
            "SELECT 1 FROM trains WHERE train_number='12951'"
        ).fetchone() is not None
    finally:
        conn.close()


def test_poll_activates_only_a_valid_nonempty_snapshot(
    tmp_path: Path, monkeypatch
):
    conn, hub = _live_hub(tmp_path / "live.db")
    try:
        monkeypatch.setattr(settings, "ntes_feed_url", "https://feed.invalid/trains")
        monkeypatch.setattr(settings, "ntes_api_key", "")

        class Response:
            def __init__(self, body):
                self.body = body

            def raise_for_status(self):
                return None

            def json(self):
                return self.body

        monkeypatch.setattr(
            "httpx.get", lambda *args, **kwargs: Response({"trains": _records()})
        )
        assert poll_authorized_feed(conn, hub) == 2
        assert hub.live_mode
        assert len(hub.snapshot()) == 2

        monkeypatch.setattr(
            "httpx.get", lambda *args, **kwargs: Response({"trains": [{"bad": True}]})
        )
        assert poll_authorized_feed(conn, hub) == 0
        # A failed refresh must not replace the last good live snapshot.
        assert len(hub.snapshot()) == 2
    finally:
        conn.close()


def test_live_api_count_uses_feed_snapshot_not_demo_rows(
    tmp_path: Path, monkeypatch
):
    conn, hub = _live_hub(tmp_path / "live.db")
    try:
        apply_feed_observations(conn, hub, _records(), activate=True)
        monkeypatch.setattr(settings, "db_path", tmp_path / "live.db")

        body = overview(hub=hub)
        assert body["total_trains"] == 2
        assert body["mode"].startswith("LIVE")

        listed = list_trains(
            search="", category="", zone="", status="", freshness="",
            sort="train_number", order="asc", page=1, page_size=50, hub=hub,
        )
        assert listed["total"] == 2
        assert {train["train_number"] for train in listed["trains"]} == {"12951", "99999"}

        detail = train_detail("99999", hub=hub)
        assert detail["source"] == "authorized-feed"
        assert detail["origin"] == "UNK"
    finally:
        conn.close()


def test_live_roster_revision_tracks_membership_not_position(
    tmp_path: Path, monkeypatch
):
    conn, hub = _live_hub(tmp_path / "revision.db")
    try:
        apply_feed_observations(conn, hub, _records(), activate=True)
        monkeypatch.setattr(settings, "db_path", tmp_path / "revision.db")

        def page(number: int) -> dict:
            return list_trains(
                search="", category="", zone="", status="", freshness="",
                sort="train_number", order="asc", page=number, page_size=1, hub=hub,
            )

        first = page(1)
        assert first["total"] == 2
        original_revision = first["roster_revision"]
        assert original_revision.startswith("feed:")

        moved = _records()
        moved[0]["lat"] = 23.0
        apply_feed_observations(conn, hub, moved, activate=True)
        assert page(2)["roster_revision"] == original_revision

        replaced = _records()
        replaced[0]["train_number"] = "12952"
        apply_feed_observations(conn, hub, replaced, activate=True)
        changed = page(1)
        assert changed["total"] == first["total"]
        assert changed["roster_revision"] != original_revision
    finally:
        conn.close()


def test_activation_rejects_missing_coordinates_and_marks_partial_telemetry(
    tmp_path: Path,
):
    conn, hub = _live_hub(tmp_path / "partial.db")
    try:
        demo = hub.get("12951")
        assert demo is not None
        before = (demo.lat, demo.lng, demo.delay_minutes)

        # A known DEMO train must not supply a missing feed position.
        assert apply_feed_observations(
            conn, hub, [{"train_number": "12951", "delay_minutes": 99}],
            activate=True,
        ) == 0
        assert not hub.live_mode
        assert before == (demo.lat, demo.lng, demo.delay_minutes)

        # Position is sufficient to report a train, but absent optional fields
        # remain unknown rather than becoming zero/on-time/simulator values.
        assert apply_feed_observations(
            conn,
            hub,
            [{"train_number": "99999", "lat": 25.0, "lng": 78.0}],
            activate=True,
        ) == 1
        live = hub.get("99999")
        assert live is not None
        item = live_dict(live)
        assert item["speed_kmh"] is None
        assert item["heading"] is None
        assert item["delay_minutes"] is None
        assert item["status"] == "unknown"
        assert item["data_freshness"] == "unknown"
        assert item["timestamp_source"] == "ingestion"
        assert set(item["telemetry_missing"]) == {
            "speed_kmh", "heading", "delay_minutes",
        }
        decoded = decode_frame(hub.encode_all())
        assert decoded[-2] is None and decoded[-1] is None
        row = conn.execute(
            "SELECT speed_kmh, heading, delay_minutes, sim_run_id"
            " FROM observations WHERE train_number='99999'"
        ).fetchone()
        assert row["speed_kmh"] is None
        assert row["heading"] is None
        assert row["delay_minutes"] is None
        assert row["sim_run_id"] is None
    finally:
        conn.close()


def test_mixed_snapshot_is_rejected_without_partial_publication(tmp_path: Path):
    conn, hub = _live_hub(tmp_path / "mixed.db")
    try:
        assert apply_feed_observations(conn, hub, _records(), activate=True) == 2
        previous = hub.snapshot()
        old = hub.get("99999")
        assert old is not None
        old_position = (old.lat, old.lng, old.delay_minutes)

        # A valid record must not be silently omitted because another record is
        # incomplete: the response is not a complete, countable snapshot.
        assert apply_feed_observations(
            conn,
            hub,
            [
                {"train_number": "99999", "lat": 26.0, "lng": 79.0},
                {"train_number": "88888", "lat": 25.0},
            ],
            activate=True,
        ) == 0
        assert hub.snapshot() == previous
        assert (hub.get("99999").lat, hub.get("99999").lng,
                hub.get("99999").delay_minutes) == old_position
        assert conn.execute(
            "SELECT 1 FROM trains WHERE train_number='88888'"
        ).fetchone() is None
    finally:
        conn.close()


def test_snapshot_replacement_leaves_previous_snapshot_immutable(tmp_path: Path):
    conn, hub = _live_hub(tmp_path / "atomic.db")
    try:
        apply_feed_observations(conn, hub, _records(), activate=True)
        previous = hub.snapshot()
        old = hub.get("99999")
        assert old is not None
        old_position = (old.lat, old.lng, old.delay_minutes)

        apply_feed_observations(
            conn,
            hub,
            [{
                "train_number": "99999", "lat": 26.0, "lng": 79.0,
                "speed_kmh": 50, "heading": 90, "delay_minutes": 4,
            }],
            activate=True,
        )

        assert old_position == (old.lat, old.lng, old.delay_minutes)
        assert previous[-1] is old  # the old list still describes the old fleet
        current = hub.get("99999")
        assert current is not old
        assert (current.lat, current.lng, current.delay_minutes) == (26.0, 79.0, 4.0)
        assert len(hub.snapshot()) == 1
    finally:
        conn.close()


def test_feed_only_rows_do_not_return_as_demo_trains_after_restart(
    tmp_path: Path, monkeypatch
):
    path = tmp_path / "restart.db"
    conn, hub = _live_hub(path)
    try:
        apply_feed_observations(
            conn,
            hub,
            [{"train_number": "99999", "lat": 25.0, "lng": 78.0}],
            activate=True,
        )
        restarted = TelemetryHub()
        restarted.load(conn)
        assert restarted.get("99999") is None
        assert len(restarted.snapshot()) == 111

        monkeypatch.setattr(settings, "db_path", path)
        listed = list_trains(
            search="", category="", zone="", status="", freshness="",
            sort="train_number", order="asc", page=1, page_size=500, hub=restarted,
        )
        assert listed["total"] == 111
        assert all(row["train_number"] != "99999" for row in listed["trains"])
    finally:
        conn.close()


def test_live_detail_and_history_exclude_simulator_observations(
    tmp_path: Path, monkeypatch
):
    conn, hub = _live_hub(tmp_path / "sources.db")
    try:
        observed_at = datetime.now(timezone.utc).isoformat()
        apply_feed_observations(
            conn,
            hub,
            [{
                "train_number": "12951", "lat": 22.0, "lng": 76.0,
                "speed_kmh": 50, "heading": 90, "delay_minutes": 4,
                "observed_at": observed_at,
            }],
            activate=True,
        )
        conn.execute(
            "INSERT INTO observations(train_number, latitude, longitude, speed_kmh,"
            " heading, delay_minutes, observed_at, source, sim_run_id)"
            " VALUES ('12951', 1.0, 2.0, 10, 20, 99, ?, 'simulator', ?)",
            (observed_at, hub.sim_run_id),
        )
        conn.commit()
        monkeypatch.setattr(settings, "db_path", tmp_path / "sources.db")

        detail = train_detail("12951", hub=hub)
        assert [point["lat"] for point in detail["trajectory"]] == [22.0]
        session = historical(
            train_number="12951", minutes=30, sim_run_id="", at="", hub=hub,
        )
        assert [point["lat"] for point in session["points"]] == [22.0]
        simulator_session = historical_session(
            conn, hub.get("12951"), "12951", 30, source="simulator",
        )
        assert [point["lat"] for point in simulator_session["points"]] == [1.0]
    finally:
        conn.close()


def test_unsupported_lifecycle_records_do_not_become_active(
    tmp_path: Path,
):
    conn, hub = _live_hub(tmp_path / "lifecycle.db")
    try:
        apply_feed_observations(conn, hub, _records(), activate=True)
        previous = hub.snapshot()
        invalid_records = [
            {"train_number": "88888", "lat": 25.0, "lng": 78.0,
             "schedule_relationship": "CANCELLED"},
            {"train_number": "88888", "lat": 25.0, "lng": 78.0,
             "is_deleted": True},
            {"train_number": "88888", "lat": 25.0, "lng": 78.0, "active": 0},
            {"train_number": "88888", "lat": 25.0, "lng": 78.0, "active": "0"},
            {"train_number": "88888", "lat": 25.0, "lng": 78.0, "active": "inactive"},
            {"train_number": "88888", "lat": 25.0, "lng": 78.0, "status": "CANCELLED"},
        ]
        for record in invalid_records:
            assert apply_feed_observations(conn, hub, [record], activate=True) == 0
            assert hub.snapshot() == previous
            assert conn.execute(
                "SELECT 1 FROM trains WHERE train_number='88888'"
            ).fetchone() is None
    finally:
        conn.close()


def test_poll_rejects_differential_and_oversized_snapshots(
    tmp_path: Path, monkeypatch
):
    conn, hub = _live_hub(tmp_path / "poll-contract.db")
    try:
        monkeypatch.setattr(settings, "ntes_feed_url", "https://feed.invalid/trains")
        monkeypatch.setattr(settings, "ntes_api_key", "")
        monkeypatch.setattr(settings, "feed_max_records", 1)

        class Response:
            def __init__(self, body):
                self.body = body

            def raise_for_status(self):
                return None

            def json(self):
                return self.body

        monkeypatch.setattr(
            "httpx.get",
            lambda *args, **kwargs: Response({
                "trains": _records(), "incrementality": "DIFFERENTIAL",
            }),
        )
        assert poll_authorized_feed(conn, hub) == 0
        assert not hub.live_mode

        monkeypatch.setattr(
            "httpx.get", lambda *args, **kwargs: Response({"trains": _records()})
        )
        assert poll_authorized_feed(conn, hub) == 0
        assert not hub.live_mode
    finally:
        conn.close()


def test_feed_stats_separates_reference_and_live_counts(tmp_path: Path, monkeypatch):
    conn, hub = _live_hub(tmp_path / "stats.db")
    try:
        apply_feed_observations(
            conn,
            hub,
            [{"train_number": "99999", "lat": 25.0, "lng": 78.0}],
            activate=True,
        )
        monkeypatch.setattr(settings, "db_path", tmp_path / "stats.db")
        body = feed_stats(hub=hub)
        assert body["live_available"] is True
        assert body["live_train_count"] == 1
        assert body["simulated_trains"] == 111
        assert "not a live count" in body["count_basis"]

        restarted = TelemetryHub()
        restarted.load(conn)
        demo_body = feed_stats(hub=restarted)
        assert demo_body["live_available"] is False
        assert demo_body["live_train_count"] is None
        assert demo_body["simulated_trains"] == 111
    finally:
        conn.close()
