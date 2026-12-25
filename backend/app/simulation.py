"""In-process telemetry hub + DEMO simulator.

A 2-second tick advances every train along its (schematic) route geometry,
records a simulated observation, and broadcasts 16-byte binary frames
`[train:int32][lng*1e5:int32][lat*1e5:int32][heading*100:uint16][delay:uint16]`
(big-endian) to WebSocket subscribers. This is simulated telemetry
generated locally — NOT an NTES/Indian Railways live feed.
"""
from __future__ import annotations

import asyncio
import json
import random
import sqlite3
import struct
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .tracks import cumulative_lengths, position_at

FRAME = struct.Struct(">iiiHH")  # 16 bytes


def encode_frame(train_number: str, lng: float, lat: float, heading: float, delay: int) -> bytes:
    return FRAME.pack(
        int(train_number),
        int(round(lng * 100_000)),
        int(round(lat * 100_000)),
        int(round((heading % 360.0) * 100)) % 36000,
        max(0, min(65535, int(delay))),
    )


def decode_frame(data: bytes) -> tuple[int, int, int, int, int]:
    train, lng, lat, heading, delay = FRAME.unpack(data[:16])
    return train, lng, lat, heading, delay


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
    delay_minutes: int = 0
    last_seen: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    rng: random.Random = field(default_factory=lambda: random.Random(1))

    @property
    def route_progress(self) -> float:
        return (self.progress_km / self.total_km) if self.total_km else 0.0

    @property
    def status(self) -> str:
        if self.delay_minutes >= 30:
            return "delayed"
        return "running"

    @property
    def freshness(self) -> str:
        age = (datetime.now(timezone.utc) - self.last_seen).total_seconds()
        if age <= 10:
            return "fresh"
        if age <= 60:
            return "aging"
        return "stale"


class TelemetryHub:
    def __init__(self) -> None:
        self.trains: dict[str, LiveTrain] = {}
        self.subscribers: set[asyncio.Queue] = set()
        self.tick_count = 0
        self.last_tick_at: datetime | None = None

    def load(self, conn: sqlite3.Connection) -> None:
        self.trains = {}
        rows = conn.execute(
            "SELECT t.train_number, t.avg_speed_kmh, g.geometry_json FROM trains t"
            " JOIN route_geometry g ON g.train_number = t.train_number"
        ).fetchall()
        stops_by_train: dict[str, list[float]] = {}
        for r in conn.execute("SELECT train_number, distance_km FROM train_stops ORDER BY sequence"):
            stops_by_train.setdefault(r["train_number"], []).append(r["distance_km"])
        for i, row in enumerate(rows):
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
                rng=random.Random(int(row["train_number"]) * 7919 + i),
            )
            # Stagger start positions deterministically along each route.
            lt.progress_km = total * ((i * 37 % 100) / 100.0) * 0.92
            lt.delay_minutes = lt.rng.choice([0, 0, 3, 7, 12, 18, 24, 35])
            self._place(lt)
            self.trains[lt.train_number] = lt

    def _place(self, lt: LiveTrain) -> None:
        (lat, lng), heading, _ = position_at(lt.points, lt.progress_km)
        lt.lat, lt.lng, lt.heading = lat, lng, heading

    def tick(self, tick_seconds: float = 2.0) -> None:
        self.tick_count += 1
        self.last_tick_at = datetime.now(timezone.utc)
        for lt in self.trains.values():
            # Slow near stops, otherwise cruise around the train's average speed.
            lt.speed_kmh = max(8.0, lt.avg_speed_kmh * lt.rng.uniform(0.82, 1.08))
            lt.progress_km += lt.speed_kmh * (tick_seconds / 3600.0)
            if lt.progress_km >= lt.total_km:  # reached destination -> fresh trip
                lt.progress_km = 0.0
                lt.delay_minutes = lt.rng.choice([0, 0, 2, 5, 10])
            if lt.rng.random() < 0.18:  # random-walk the delay a little
                lt.delay_minutes = max(-5, min(150, lt.delay_minutes + lt.rng.choice([-2, -1, 1, 2, 3])))
            lt.last_seen = self.last_tick_at
            self._place(lt)

    def snapshot(self) -> list[LiveTrain]:
        return [self.trains[k] for k in sorted(self.trains)]

    def get(self, train_number: str) -> LiveTrain | None:
        return self.trains.get(str(train_number))

    def encode_all(self) -> bytes:
        return b"".join(
            encode_frame(lt.train_number, lt.lng, lt.lat, lt.heading, lt.delay_minutes)
            for lt in self.snapshot()
        )

    async def broadcast(self, payload: bytes) -> None:
        for q in list(self.subscribers):
            try:
                q.put_nowait(payload)
            except asyncio.QueueFull:
                pass


def live_dict(lt: LiveTrain) -> dict:
    return {
        "train_number": lt.train_number,
        "current_location": {"lat": lt.lat, "lng": lt.lng},
        "speed_kmh": round(lt.speed_kmh, 1),
        "heading": round(lt.heading, 1),
        "delay_minutes": int(lt.delay_minutes),
        "route_progress": round(lt.route_progress, 4),
        "progress_km": round(lt.progress_km, 1),
        "total_km": round(lt.total_km, 1),
        "status": lt.status,
        "data_freshness": lt.freshness,
        "last_updated": lt.last_seen.isoformat(),
    }
