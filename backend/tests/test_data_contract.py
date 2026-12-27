"""Contract tests for truthful provider/snapshot metadata."""
from __future__ import annotations

from pathlib import Path

import app.main as main
from app.config import settings
from app.database import connect, init_db, seed_if_empty
from app.ingestion import apply_feed_observations
from app.simulation import TelemetryHub


def _hub(path: Path) -> tuple[object, TelemetryHub]:
    conn = connect(path)
    init_db(conn)
    seed_if_empty(conn)
    hub = TelemetryHub()
    hub.load(conn)
    return conn, hub


def test_data_contract_distinguishes_demo_and_pending(
    tmp_path: Path, monkeypatch
):
    conn, hub = _hub(tmp_path / "contract-demo.db")
    try:
        monkeypatch.setattr(main, "hub", hub)
        monkeypatch.setattr(settings, "ntes_feed_url", "")
        monkeypatch.setattr(settings, "feed_license", "")
        monkeypatch.setattr(settings, "feed_dataset_date", "")
        body = main.data_contract()
        assert body["contract_version"] == "1.0"
        assert body["provider"]["kind"] == "simulator"
        assert body["provider"]["license"] is None
        assert body["snapshot"]["kind"] == "demo"
        assert body["snapshot"]["complete"] is None
        assert body["snapshot"]["train_count"] is None
        assert "not a real-time active count" in body["active_definition"]

        hub.live_mode = True
        body = main.data_contract()
        assert body["mode"].startswith("PENDING")
        assert body["provider"]["kind"] == "authorized-feed"
        assert body["snapshot"]["kind"] == "pending"
        assert body["snapshot"]["complete"] is False
        assert body["snapshot"]["id"] is None
        assert body["snapshot"]["train_count"] is None
        assert body["active_definition"].startswith("No active count")
    finally:
        conn.close()


def test_data_contract_exposes_only_operator_supplied_feed_metadata(
    tmp_path: Path, monkeypatch
):
    conn, hub = _hub(tmp_path / "contract-live.db")
    try:
        monkeypatch.setattr(main, "hub", hub)
        monkeypatch.setattr(settings, "ntes_feed_url", "https://feed.invalid/trains")
        monkeypatch.setattr(settings, "feed_source_name", "Synthetic fixture provider")
        monkeypatch.setattr(settings, "feed_schema_version", "fixture-v1")
        monkeypatch.setattr(settings, "feed_license", "fixture-license")
        monkeypatch.setattr(settings, "feed_dataset_date", "2026-01-01")
        apply_feed_observations(
            conn,
            hub,
            [{"train_number": "99999", "lat": 25.0, "lng": 78.0}],
            activate=True,
        )
        body = main.data_contract()
        assert body["mode"].startswith("LIVE")
        assert body["provider"] == {
            "kind": "authorized-feed",
            "name": "Synthetic fixture provider",
            "configured": True,
            "schema_version": "fixture-v1",
            "license": "fixture-license",
            "dataset_date": "2026-01-01",
        }
        assert body["snapshot"]["kind"] == "authorized-full"
        assert body["snapshot"]["complete"] is True
        assert body["snapshot"]["incrementality"] == "FULL_DATASET"
        assert body["snapshot"]["train_count"] == 1
        assert body["snapshot"]["id"] == hub.feed_snapshot_id
        assert body["active_definition"].startswith("Membership")

        first_snapshot_id = hub.feed_snapshot_id
        apply_feed_observations(
            conn,
            hub,
            [{"train_number": "99999", "lat": 26.0, "lng": 79.0}],
            activate=True,
        )
        assert hub.feed_snapshot_id != first_snapshot_id
        assert main.data_contract()["snapshot"]["id"] == hub.feed_snapshot_id
    finally:
        conn.close()
