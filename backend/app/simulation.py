"""In-process telemetry hub + DEMO simulator.

A 2-second tick advances every train along its (schematic) route geometry,
records a simulated observation, and broadcasts 16-byte binary frames
`[train:int32][lng*1e5:int32][lat*1e5:int32][heading*100:uint16][delay:int16]`
(big-endian) to WebSocket subscribers. This is simulated telemetry
generated locally — NOT an NTES/Indian Railways live feed. When an authorized
feed is active, the hub serves its separate snapshot instead of simulator ticks.

W1/W2 hardening in this module:
- `tick(seconds=None)` derives the elapsed interval from the *measured* wall
  clock when called without an argument (the running loop), so the delay and
  movement models advance by real time, not the configured nominal tick.
- `dropped_frames` is counted whenever a subscriber's queue is full.
- `save_state`/`restore_state` persist progress + delays so a process restart
  resumes instead of reseeding (warm restart).
- Per-train anomaly bookkeeping fields (`prev_*`, `stalled_ticks`,
  `dwell_ticks`, `near_stop`) feed the anomaly engine (W4).
"""
from __future__ import annotations

import asyncio
import json
import math
import random
import sqlite3
import struct
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .tracks import cumulative_lengths, is_valid_coordinate, position_at

# The delay is signed so early trains retain their negative delay instead of
# being collapsed to zero. The field remains 16 bytes wide; positive values
# have the same byte representation as the previous unsigned field.
FRAME = struct.Struct(">iiiHh")  # 16 bytes
# The binary protocol has no nullable fields. Reserve these values for an
# authorized observation that did not supply heading/delay; normal DEMO values
# never use them. Clients must render them as unknown, not as zero.
UNKNOWN_HEADING = 0xFFFF
UNKNOWN_DELAY = -32768
FRESHNESS_FRESH_SECONDS = 10
FRESHNESS_AGING_SECONDS = 60


def is_wire_compatible_train_number(value: object) -> bool:
    """Return whether a non-negative decimal ID fits the int32 wire field."""
    number = str("" if value is None else value).strip()
    try:
        return number.isdigit() and 0 <= int(number) <= 2**31 - 1
    except (ValueError, OverflowError):
        return False


# --- DEMO delay model -----------------------------------------------------
# Delays follow a mean-reverting (Ornstein-Uhlenbeck) process measured in
# minutes of *wall clock*, not per tick: the fleet behaves the same whether
# the simulator ticks every 2 s or every 200 ms.  Calibration:
#   stationary mean  = DELAY_MEAN_MIN                     (~8 min)
#   stationary sigma = DELAY_SIGMA_MIN / sqrt(2 * reversion) (~8.5 min)
#   typical recovery of a late train ~ 1 / reversion      (~25 min)
# A rare incident jump keeps a handful of trains genuinely late so the
# delay/auto-alert paths stay exercised without flooding the alert board.
DELAY_MEAN_MIN = 8.0
DELAY_REVERSION_PER_MIN = 1 / 25.0
DELAY_SIGMA_MIN = 2.4
DELAY_INCIDENT_PER_MIN = 1 / 150.0
DELAY_INCIDENT_JUMP = (5.0, 30.0)
DELAY_FLOOR = -5
DELAY_CEIL = 150

# Plausibility thresholds used for anomaly detection (W4).
TELEPORT_FACTOR = 1.6          # > factor * plausible_distance => teleport
TELEPORT_MIN_KM = 5.0          # always-flag moves larger than this in one tick
STATION_PROXIMITY_KM = 2.5     # within this of a stop => "near a station"
GHOST_STALL_TICKS = 60         # no meaningful movement for this many ticks
DWELL_MAX_TICKS = 300          # stuck at a station longer than this
DEVIATION_KM = 3.0             # off-route by more than this (away from a stop)
DELAY_SPIKE_MIN = 45           # delay jump in a single tick => spike


def encode_frame(
    train_number: str,
    lng: float,
    lat: float,
    heading: float | None,
    delay: int | float | None,
) -> bytes:
    heading_value = (
        UNKNOWN_HEADING if heading is None
        else int(round((heading % 360.0) * 100)) % 36000
    )
    delay_value = (
        UNKNOWN_DELAY if delay is None
        else max(UNKNOWN_DELAY + 1, min(32767, int(delay)))
    )
    return FRAME.pack(
        int(train_number),
        int(round(lng * 100_000)),
        int(round(lat * 100_000)),
        heading_value,
        delay_value,
    )


def decode_frame(data: bytes) -> tuple[int, int, int, int | None, int | None]:
    train, lng, lat, heading, delay = FRAME.unpack(data[:16])
    return (
        train, lng, lat,
        None if heading == UNKNOWN_HEADING else heading,
        None if delay == UNKNOWN_DELAY else delay,
    )


@dataclass
class LiveTrain:
    train_number: str
    points: list[tuple[float, float]]  # (lat, lng)
    cum: list[float]
    total_km: float
    stop_distances: list[float]
    progress_km: float = 0.0
    speed_kmh: float = 0.0
    avg_speed_kmh: float = 60.0
    heading: float = 0.0
    lat: float = 0.0
    lng: float = 0.0
    # Kept as a float: rounding per tick would erase sub-integer drift
    # at fine tick rates. Serialisers round it on output.
    delay_minutes: float = 0.0
    prev_delay_minutes: float = 0.0
    last_seen: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    rng: random.Random = field(default_factory=lambda: random.Random(1))
    # --- anomaly bookkeeping (W4) ---
    prev_lat: float = 0.0
    prev_lng: float = 0.0
    prev_progress_km: float = 0.0
    stalled_ticks: int = 0
    dwell_ticks: int = 0
    near_stop: bool = False
    # Expected destination-to-origin trip wraps are not teleport anomalies.
    wrapped: bool = False
    anomaly_types: list[str] = field(default_factory=list)
    # Provenance is per train so an authorized observation can never be
    # silently presented as simulator-generated telemetry.
    source: str = "simulator"
    # Optional upstream fields are kept as unknown rather than replaced with
    # simulator values. The numeric attributes remain numeric internally for
    # simulator calculations; serializers use this set to emit nulls/sentinels.
    telemetry_missing: set[str] = field(default_factory=set)
    # "ingestion" means the provider omitted observed_at. In that case the
    # fetch time is retained for diagnostics but is not called observation
    # freshness.
    timestamp_source: str = "simulator"

    @property
    def route_progress(self) -> float:
        return (self.progress_km / self.total_km) if self.total_km else 0.0

    @property
    def status(self) -> str:
        if "delay_minutes" in self.telemetry_missing:
            return "unknown"
        if self.delay_minutes >= 30:
            return "delayed"
        return "running"

    @property
    def freshness(self) -> str:
        if self.timestamp_source == "ingestion":
            return "unknown"
        age = (datetime.now(timezone.utc) - self.last_seen).total_seconds()
        if age <= FRESHNESS_FRESH_SECONDS:
            return "fresh"
        if age <= FRESHNESS_AGING_SECONDS:
            return "aging"
        return "stale"


class TelemetryHub:
    def __init__(self) -> None:
        self.trains: dict[str, LiveTrain] = {}
        # Authorized feed snapshots are kept separate from the DEMO simulator.
        # This prevents a simulator tick from overwriting a live position.
        self.feed_trains: dict[str, LiveTrain] = {}
        self.live_mode = False
        self.last_feed_at: datetime | None = None
        self.feed_snapshot_id: str | None = None
        # Feed polling runs in a worker thread while FastAPI broadcasts on the
        # event loop. Snapshots are replaced (never mutated in place), and this
        # lock makes the mode/dictionary handoff atomic to readers.
        self.lock = threading.RLock()
        self.subscribers: set[asyncio.Queue] = set()
        self.tick_count = 0
        self.last_tick_at: datetime | None = None
        self.last_dt_min: float = 0.0
        # Loop supervision: a failed tick used to kill the simulator silently
        # while /health kept reporting "healthy".
        self.error_count = 0
        self.last_error: str | None = None
        self.last_error_at: datetime | None = None
        self.dropped_frames = 0
        self.anomaly_counts: dict[str, int] = {}
        self.sim_run_id: str = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")

    def record_error(self, exc: BaseException) -> None:
        self.error_count += 1
        self.last_error = f"{type(exc).__name__}: {exc}"
        self.last_error_at = datetime.now(timezone.utc)

    def simulator_status(self, tick_seconds: float) -> str:
        """Liveness derived from how stale the last tick is (never hardcoded)."""
        if self.last_tick_at is None:
            return "unhealthy"
        age = (datetime.now(timezone.utc) - self.last_tick_at).total_seconds()
        from .config import settings
        if age <= max(3.0 * float(tick_seconds), settings.health_degraded_seconds):
            return "healthy"
        if age <= settings.health_unhealthy_seconds:
            return "degraded"
        return "unhealthy"

    # --- warm-restart state -------------------------------------------------
    def save_state(self, conn: sqlite3.Connection) -> None:
        # Feed observations are archived by the ingestion path. Do not restore
        # them as simulator progress after a restart.
        if self.live_mode or not self.trains:
            return
        now = datetime.now(timezone.utc).isoformat()
        conn.executemany(
            "INSERT OR REPLACE INTO hub_state"
            "(train_number, progress_km, delay_minutes, lat, lng, saved_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            [(lt.train_number, round(lt.progress_km, 3), round(lt.delay_minutes, 2),
              round(lt.lat, 6), round(lt.lng, 6), now) for lt in self.trains.values()],
        )
        conn.commit()

    def restore_state(self, conn: sqlite3.Connection) -> int:
        if self.live_mode:
            return 0
        rows = conn.execute("SELECT * FROM hub_state").fetchall()
        if not rows:
            return 0
        restored = 0
        for r in rows:
            lt = self.trains.get(r["train_number"])
            if lt is None:
                continue
            lt.progress_km = float(r["progress_km"])
            lt.delay_minutes = float(r["delay_minutes"])
            saved_lat, saved_lng = float(r["lat"]), float(r["lng"])
            lt.lat, lt.lng = saved_lat, saved_lng
            lt.prev_lat, lt.prev_lng = lt.lat, lt.lng
            lt.prev_progress_km = lt.progress_km
            self._place(lt)
            # A feed-imported train can be between route vertices. Restore the
            # saved observation as well as progress; otherwise a warm restart
            # silently snaps an off-route train back onto the polyline.
            if is_valid_coordinate((saved_lat, saved_lng)):
                lt.lat, lt.lng = saved_lat, saved_lng
            restored += 1
        return restored

    def load(self, conn: sqlite3.Connection) -> None:
        self.trains = {}
        rows = conn.execute(
            "SELECT t.train_number, t.avg_speed_kmh, g.geometry_json, g.source"
            " FROM trains t JOIN route_geometry g ON g.train_number = t.train_number"
        ).fetchall()
        stops_by_train: dict[str, list[float]] = {}
        for r in conn.execute(
            "SELECT train_number, distance_km, route_km FROM train_stops ORDER BY sequence"
        ):
            # route_km is the authoritative arc length after an OSM import;
            # older databases may still contain only distance_km.
            stops_by_train.setdefault(r["train_number"], []).append(
                float(r["route_km"] if r["route_km"] is not None else r["distance_km"])
            )
        for i, row in enumerate(rows):
            raw_number = str(row["train_number"])
            if row["source"] == "authorized-feed":
                # Live metadata/observations are restored by the feed poller,
                # never by running the DEMO simulator over them.
                continue
            if not is_wire_compatible_train_number(raw_number):
                # The 16-byte wire format has an int32 train field. Never emit
                # a corrupt frame for an invalid imported identifier.
                continue
            numeric_number = int(raw_number)
            geo = json.loads(row["geometry_json"])  # [[lng, lat], ...]
            points = [(float(p[1]), float(p[0])) for p in geo]
            cum = cumulative_lengths(points)
            total = cum[-1] if cum else 0.0
            lt = LiveTrain(
                train_number=row["train_number"],
                points=points,
                cum=cum,
                total_km=total,
                stop_distances=stops_by_train.get(row["train_number"], []),
                avg_speed_kmh=float(row["avg_speed_kmh"] or 60),
                # Use a deterministic per-service RNG. IDs that cannot be
                # represented in the binary frame were skipped above.
                rng=random.Random(numeric_number * 7919 + i),
            )
            # Stagger start positions deterministically along each route.
            lt.progress_km = total * ((i * 37 % 100) / 100.0) * 0.92
            lt.delay_minutes = lt.rng.choice([0, 0, 3, 7, 12, 18, 24, 35])
            self._place(lt)
            self.trains[lt.train_number] = lt

    def _place(self, lt: LiveTrain) -> None:
        (lat, lng), heading, _ = position_at(lt.points, lt.progress_km)
        lt.lat, lt.lng, lt.heading = lat, lng, heading

    def tick(self, seconds: float | None = None) -> None:
        """Advance the fleet by one tick.

        `seconds` is the nominal tick length (used by tests / deterministic
        callers). When `None`, the elapsed interval is measured from the real
        wall clock so the models advance by *actual* time.
        """
        now = datetime.now(timezone.utc)
        if seconds is not None:
            dt_min = max(0.0, float(seconds)) / 60.0
        elif self.last_tick_at is not None:
            dt_min = max(0.0, min((now - self.last_tick_at).total_seconds() / 60.0, 30.0))
        else:
            dt_min = 0.0
        self.last_dt_min = dt_min
        self.tick_count += 1
        self.last_tick_at = now
        if self.live_mode:
            # The authorized feed is authoritative in live mode. Keep the
            # loop heartbeat, but never advance or re-place feed trains.
            return
        for lt in self.trains.values():
            self._tick_train(lt, dt_min)

    def _tick_train(self, lt: LiveTrain, dt_min: float) -> None:
        if lt.source == "authorized-feed":
            lt.wrapped = False
            return
        lt.wrapped = False
        lt.prev_lat, lt.prev_lng = lt.lat, lt.lng
        lt.prev_progress_km = lt.progress_km
        lt.prev_delay_minutes = lt.delay_minutes
        # Slow near stops, otherwise cruise around the train's average speed.
        # A missing/empty polyline is not a reason to wrap to the origin or to
        # manufacture movement; keep the train stationary and surface it via
        # the existing geometry/anomaly paths.
        if lt.total_km <= 0:
            lt.speed_kmh = 0.0
            wrapped = False
        else:
            lt.speed_kmh = max(8.0, lt.avg_speed_kmh * lt.rng.uniform(0.82, 1.08))
            lt.progress_km += lt.speed_kmh * (dt_min / 60.0)
            wrapped = False
            if lt.progress_km >= lt.total_km:  # reached destination -> fresh trip
                lt.progress_km = 0.0
                lt.delay_minutes = lt.rng.choice([0, 0, 2, 5, 10])
                wrapped = True
        lt.wrapped = wrapped
        self._advance_delay(lt, dt_min)
        self._update_anomaly_bookkeeping(lt, dt_min, wrapped)
        lt.last_seen = self.last_tick_at  # type: ignore[assignment]
        self._place(lt)

    def _update_anomaly_bookkeeping(self, lt: LiveTrain, dt_min: float, wrapped: bool) -> None:
        # Is the train currently near one of its scheduled stops?
        near = any(abs(lt.progress_km - d) <= STATION_PROXIMITY_KM for d in lt.stop_distances)
        lt.near_stop = near or wrapped
        moved_km = abs(lt.progress_km - lt.prev_progress_km)
        if dt_min > 0:
            if moved_km < 0.05:
                lt.stalled_ticks += 1
            else:
                lt.stalled_ticks = 0
            if lt.near_stop:
                lt.dwell_ticks += 1
            else:
                lt.dwell_ticks = 0

    def _advance_delay(self, lt: LiveTrain, dt_min: float) -> None:
        """Advance one train's delay by `dt_min` minutes of wall clock.

        Mean-reverting drift + Brownian noise + a rare incident jump, all
        scaled by dt so the process is tick-rate independent (a per-tick
        random walk made every train hit the 150 min cap within an hour).
        """
        if dt_min <= 0:
            return
        theta = DELAY_REVERSION_PER_MIN
        decay = math.exp(-theta * dt_min)
        mean = DELAY_MEAN_MIN + (lt.delay_minutes - DELAY_MEAN_MIN) * decay
        sigma_dt = DELAY_SIGMA_MIN * math.sqrt((1.0 - decay * decay) / (2.0 * theta))
        delay = mean + lt.rng.gauss(0.0, sigma_dt)
        if lt.rng.random() < 1.0 - math.exp(-DELAY_INCIDENT_PER_MIN * dt_min):
            delay += lt.rng.uniform(*DELAY_INCIDENT_JUMP)
        lt.delay_minutes = max(float(DELAY_FLOOR), min(float(DELAY_CEIL), delay))

    @property
    def feed_pending(self) -> bool:
        """True when live mode is reserved but no valid snapshot has arrived."""
        return self.live_mode and self.last_feed_at is None

    def replace_feed_snapshot(
        self,
        trains: dict[str, LiveTrain],
        fetched_at: datetime,
        snapshot_id: str | None = None,
    ) -> None:
        """Atomically publish a complete, immutable-by-convention feed snapshot.

        The input dictionary and its LiveTrain objects are newly built by the
        ingestion adapter. Readers can therefore keep using an older snapshot
        without seeing a half-updated train or a mixture of two fleets.
        """
        with self.lock:
            self.feed_trains = dict(trains)
            self.live_mode = True
            self.last_feed_at = fetched_at
            self.feed_snapshot_id = snapshot_id or uuid.uuid4().hex

    def snapshot(self) -> list[LiveTrain]:
        with self.lock:
            active = self.feed_trains if self.live_mode else self.trains
            # Iterate values from one dictionary object. A concurrent snapshot
            # replacement swaps dictionaries instead of mutating this one.
            return sorted(active.values(), key=lambda lt: lt.train_number)

    def get(self, train_number: str) -> LiveTrain | None:
        with self.lock:
            active = self.feed_trains if self.live_mode else self.trains
            return active.get(str(train_number))

    def encode_all(self) -> bytes:
        frames = []
        for lt in self.snapshot():
            missing = lt.telemetry_missing
            heading = None if "heading" in missing else lt.heading
            delay = None if "delay_minutes" in missing else lt.delay_minutes
            frames.append(encode_frame(
                lt.train_number, lt.lng, lt.lat, heading, delay,
            ))
        return b"".join(frames)

    async def broadcast(self, payload: bytes) -> None:
        for q in list(self.subscribers):
            try:
                q.put_nowait(payload)
            except asyncio.QueueFull:
                self.dropped_frames += 1


def live_dict(lt: LiveTrain) -> dict:
    missing = lt.telemetry_missing
    return {
        "train_number": lt.train_number,
        "current_location": {"lat": lt.lat, "lng": lt.lng},
        "speed_kmh": None if "speed_kmh" in missing else round(lt.speed_kmh, 1),
        "heading": None if "heading" in missing else round(lt.heading, 1),
        "delay_minutes": None if "delay_minutes" in missing else int(lt.delay_minutes),
        "route_progress": round(lt.route_progress, 4),
        "progress_km": round(lt.progress_km, 1),
        "total_km": round(lt.total_km, 1),
        "status": lt.status,
        "data_freshness": lt.freshness,
        "last_updated": lt.last_seen.isoformat(),
        "timestamp_source": lt.timestamp_source,
        "telemetry_missing": sorted(missing),
        "anomaly_types": list(lt.anomaly_types),
        "source": lt.source,
    }
