"""Bharat Rail 3D FastAPI app: lifespan, simulator loop, binary
WebSocket stream at /api/v1/stream, health, CORS + middleware."""
from __future__ import annotations

import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from .auth import auth_is_enforced, resolve_principal
from .cache import cache
from .config import settings
from .database import connect, init_db, seed_if_empty
from .ingestion import (
    evaluate_auto_alerts,
    poll_authorized_feed,
    provider_health,
    prune_observations,
    record_observations,
)
from .middleware import RailMiddleware
from .routers import alerts, network, stations, trains
from .routers.helpers import freshness_counts
from .simulation import TelemetryHub

log = logging.getLogger("br3d.simulator")

hub = TelemetryHub()


async def simulator_loop() -> None:
    feed_every_ticks = max(1, int(round(settings.ntes_poll_seconds / max(0.5, settings.tick_seconds))))
    while True:
        await asyncio.sleep(settings.tick_seconds)
        try:
            hub.tick(settings.tick_seconds)
            # Record simulated observations for historical replay and apply
            # auto-alert rules (delay thresholds) every 3rd tick (6s): with
            # 100+ trains, recording every 2s tick would grow the archive
            # unnecessarily fast; 6s sampling is plenty for replay.
            if hub.tick_count % 3 == 0:
                snapshot = hub.snapshot()
                with contextlib.closing(connect()) as conn:
                    record_observations(conn, snapshot)
                    evaluate_auto_alerts(conn, snapshot)
                    if settings.ntes_feed_url and hub.tick_count % feed_every_ticks == 0:
                        poll_authorized_feed(conn, hub)
                    if hub.tick_count % 150 == 0:
                        prune_observations(conn, settings.observation_retention_hours)
            payload = hub.encode_all()
            cache.publish_bytes("telemetry:frames", payload)
            await hub.broadcast(payload)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # keep the loop alive; surface it via /health
            hub.record_error(exc)
            log.exception("simulator tick %s failed; retrying", hub.tick_count + 1)


@asynccontextmanager
async def lifespan(app: FastAPI):
    conn = connect()
    try:
        init_db(conn)
        seed_if_empty(conn)
        hub.load(conn)
    finally:
        conn.close()
    hub.tick(0.0)  # stamp a first (zero-duration) tick so health is never "starting"
    app.state.hub = hub
    task = asyncio.create_task(simulator_loop())
    try:
        yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


app = FastAPI(title="Bharat Rail 3D API", version="1.0.0", lifespan=lifespan)
app.add_middleware(RailMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

api = "/api/v1"
app.include_router(trains.router, prefix=api)
app.include_router(stations.router, prefix=api)
app.include_router(alerts.router, prefix=api)
app.include_router(network.router, prefix=api)


def _health() -> dict:
    with contextlib.closing(connect()) as conn:
        train_count = conn.execute("SELECT COUNT(*) FROM trains").fetchone()[0]
    status = hub.simulator_status(settings.tick_seconds)
    return {
        "status": status,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "mode": "DEMO (simulated telemetry — not a live NTES feed)",
        "trains": train_count,
        "simulator": {
            "status": status,
            "ticks": hub.tick_count,
            "last_tick_at": hub.last_tick_at.isoformat() if hub.last_tick_at else None,
            "tick_seconds": settings.tick_seconds,
            "error_count": hub.error_count,
            "last_error": hub.last_error,
            "last_error_at": hub.last_error_at.isoformat() if hub.last_error_at else None,
        },
        "data_freshness": freshness_counts(hub),
        "providers": provider_health(hub.tick_count, hub.last_tick_at, status),
        "cache": {"backend": cache.backend},
        "storage": {"backend": "postgresql+postgis" if settings.database_url else "sqlite"},
        "auth": {"enforced": auth_is_enforced()},
    }


@app.get("/api/v1/auth/me")
def auth_me(request: Request):
    return {**resolve_principal(request), "enforced": auth_is_enforced()}


@app.get("/api/v1/health")
@app.get("/health")
def health(response: Response):
    """Liveness probe: `status` comes from the simulator's last tick age, and
    an `unhealthy` result returns 503 so container health checks / restarts
    react to a stalled telemetry loop instead of reporting green forever."""
    body = _health()
    if body["status"] == "unhealthy":
        response.status_code = 503
    return body


@app.get("/")
def root():
    return {"service": "Bharat Rail 3D API", "mode": "DEMO (simulated telemetry)",
            "docs": "/docs", "health": "/api/v1/health"}


@app.websocket("/api/v1/stream")
async def stream(ws: WebSocket):
    await ws.accept()
    queue: asyncio.Queue = asyncio.Queue(maxsize=64)
    hub.subscribers.add(queue)
    try:
        # Send the current state immediately, then one binary batch per tick:
        # concatenated 16-byte frames [train:int32][lng*1e5:int32][lat*1e5:int32]
        # [heading*100:uint16][delay:uint16], big-endian.
        await ws.send_bytes(hub.encode_all())
        while True:
            payload = await queue.get()
            await ws.send_bytes(payload)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        hub.subscribers.discard(queue)
