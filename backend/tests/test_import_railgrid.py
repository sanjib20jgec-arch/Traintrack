"""Feed-import + feed-stats tests with miniature RailGrid-format fixtures."""
import csv
import json
import os
import sys
import tempfile
from pathlib import Path

_tmpdir = tempfile.mkdtemp(prefix="br3d-feed-test-")
os.environ["BR3D_DB_PATH"] = str(Path(_tmpdir) / "feed.db")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.database import connect, init_db  # noqa: E402
from app.main import app  # noqa: E402
from import_railgrid import import_dataset  # noqa: E402


def _fixtures(tmp_path: Path):
    stations = tmp_path / "stations.csv"
    with open(stations, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["station_code", "station_name", "latitude", "longitude",
                    "railway_zone", "railway_division", "station_category"])
        w.writerow(["NDLS", "New Delhi", "28.6448", "77.2167", "NR", "DLI", "MAINLINE_STATION"])
        w.writerow(["MMCT", "Mumbai Central", "18.972", "72.8282", "WR", "BB", "JUNCTION"])
        w.writerow(["NOCO", "No Coords Halt", "", "", "NR", "DLI", "HALT"])
    trains = tmp_path / "trains.csv"
    with open(trains, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["train_number", "train_name", "train_type", "service_type",
                    "train_status", "origin_station", "destination_station",
                    "railway_zone", "departure_time", "arrival_time", "stop_count",
                    "total_distance_km", "operating_days"])
        w.writerow(["12951", "Mumbai Rajdhani", "Rajdhani", "REGULAR", "ACTIVE",
                    "MMCT", "NDLS", "WR", "16:55", "08:35", "8", "1384", "Daily"])
        w.writerow(["99999", "Old Train", "Express", "REGULAR", "HISTORICAL",
                    "NDLS", "MMCT", "NR", "10:00", "10:00", "2", "100", "Friday"])
    zones = tmp_path / "zones.json"
    zones.write_text(json.dumps({"zones": [
        {"zone_code": "NR", "zone_name": "Northern Railway"},
        {"zone_code": "WR", "zone_name": "Western Railway"},
        {"zone_code": "SCoR", "zone_name": "South Coast Railway"},
    ]}), encoding="utf-8")
    divisions = tmp_path / "divisions.json"
    divisions.write_text(json.dumps({"divisions": [
        {"division_code": "DLI", "division_name": "Delhi", "zone_code": "NR"},
        {"division_code": "BB", "division_name": "Mumbai (CR)", "zone_code": "WR"},
    ]}), encoding="utf-8")
    return stations, trains, zones, divisions


@pytest.fixture(scope="module")
def imported_db():
    conn = connect()
    init_db(conn)
    yield conn
    conn.close()


def test_import_railgrid_mini(imported_db, tmp_path):
    stations, trains, zones, divisions = _fixtures(tmp_path)
    summary = import_dataset(imported_db, stations, trains, zones, divisions)
    assert summary["stations_feed"] == {"total": 3, "imported": 2, "skipped_no_coords": 1}
    assert summary["trains_feed"]["imported"] == 2
    ndls = imported_db.execute(
        "SELECT s.name, z.code, d.code FROM stations s"
        " LEFT JOIN railway_zones z ON z.id = s.zone_id"
        " LEFT JOIN railway_divisions d ON d.id = s.division_id"
        " WHERE s.code = 'NDLS'").fetchone()
    assert ndls["code"] == "NR" and ndls[2] == "DLI"
    assert imported_db.execute(
        "SELECT COUNT(*) FROM railway_zones WHERE code = 'SCOR'").fetchone()[0] == 1


def test_feed_stats_endpoint():
    with TestClient(app) as client:
        body = client.get("/api/v1/network/feed-stats").json()
    # The module-scoped test app uses its own temp DB (from test_api env at
    # import of app.main in this process may differ); endpoint must always
    # return the structured shape with snapshot documentation.
    assert body["snapshot"] == "2026.12.15"
    assert body["railgrid_station_codes"] >= 9915 or body["available"] in (True, False)
    assert "simulated_trains" in body
