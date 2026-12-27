"""Bharat Rail 3D FastAPI app: lifespan, simulator loop, binary
WebSocket stream at /api/v1/stream, health, CORS + middleware."""
from __future__ import annotations

import asyncio
import contextlib
import logging
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from .auth import auth_is_enforced, resolve_principal
from .cache import cache
from .config import settings
from .database import connect, init_db, seed_if_empty
from .ingestion import (
    authorized_feed_status,
    evaluate_anomaly_alerts,
    evaluate_auto_alerts,
    feed_state_snapshot,
    poll_authorized_feed,
    provider_health,
    prune_alerts,
    prune_observations,
    record_observations,
    reset_feed_state,
)
from .logging_config import configure_logging
from .middleware import RailMiddleware, _trusted_peer
from .observability import metrics
from .routers import alerts, network, reports, rules, stations, trains
from .routers.helpers import freshness_counts
from .simulation import (
    FRESHNESS_AGING_SECONDS,
    FRESHNESS_FRESH_SECONDS,
    TelemetryHub,
)

log = logging.getLogger("br3d.simulator")

hub = TelemetryHub()


def acquire_singleton_lock() -> None:
    """Advisory lock so two processes (e.g. `--workers 2`) cannot both run the
    in-process telemetry hub. Hard-fails fast instead of silently diverging."""
    path = settings.single_instance_lock
    if not path:
        return
    try:
        import fcntl
        from pathlib import Path

        lock_path = Path(path)
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_fd = open(lock_path, "a+")  # noqa: SIM115 (process-lifetime handle)
        fcntl.flock(lock_fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        # Keep the file descriptor alive for the process lifetime.
        acquire_singleton_lock._fd = lock_fd  # type: ignore[attr-defined]
    except ImportError:  # pragma: no cover - non-POSIX platforms
        return
    except OSError as exc:
        raise RuntimeError(
            f"Another Bharat Rail 3D backend already holds the singleton lock at {path}. "
            "Run a single worker/process (uvicorn --workers 1)."
        ) from exc


def release_singleton_lock() -> None:
    """Release the process-lifetime flock (also makes repeated tests reliable)."""
    lock_fd = getattr(acquire_singleton_lock, "_fd", None)
    if lock_fd is None:
        return
    try:
        import fcntl
        fcntl.flock(lock_fd.fileno(), fcntl.LOCK_UN)
    except (OSError, ImportError):
        pass
    try:
        lock_fd.close()
    finally:
        acquire_singleton_lock._fd = None  # type: ignore[attr-defined]


async def simulator_loop() -> None:
    while True:
        await asyncio.sleep(settings.tick_seconds)
        try:
            # Pass None explicitly: the hub measures real elapsed time, while
            # older test doubles that require a positional argument still work.
            hub.tick(None)  # measured-dt: advances by real elapsed time
            dt_min = hub.last_dt_min
            if not hub.live_mode and hub.tick_count % 3 == 0:
                snapshot = hub.snapshot()
                with contextlib.closing(connect()) as conn:
                    record_observations(conn, snapshot, hub.sim_run_id)
                    evaluate_auto_alerts(conn, snapshot)
                    evaluate_anomaly_alerts(conn, snapshot, hub, dt_min)
                    if hub.tick_count % max(1, settings.hub_state_interval_ticks) == 0:
                        if settings.hub_state_enabled:
                            hub.save_state(conn)
                        prune_observations(conn, settings.observation_retention_hours)
                        prune_alerts(conn, settings.alert_retention_hours)
            payload = hub.encode_all()
            cache.publish_bytes("telemetry:frames", payload)
            await hub.broadcast(payload)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # keep the loop alive; surface it via /health
            hub.record_error(exc)
            log.exception("simulator tick %s failed; retrying", hub.tick_count + 1)


def _poll_feed_once() -> None:
    # The connection is created and used in the same worker thread. SQLite's
    # default thread check therefore remains valid, and a slow HTTP request
    # cannot block the event loop / simulator tick.
    with contextlib.closing(connect()) as conn:
        poll_authorized_feed(conn, hub)


async def feed_poll_loop() -> None:
    """Decoupled from the simulator tick: polls the authorized feed (when
    configured) on its own cadence with a circuit breaker, so a slow/down
    upstream can never block or skew the telemetry loop."""
    if not settings.ntes_feed_url:
        return
    while True:
        try:
            # Fetch immediately at startup; waiting one full poll interval
            # would leave a live-configured dashboard empty for two minutes.
            await asyncio.to_thread(_poll_feed_once)
        except Exception:  # pragma: no cover - defensive
            log.exception("feed poll failed")
        await asyncio.sleep(max(1.0, settings.ntes_poll_seconds))


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging()
    acquire_singleton_lock()
    # A configured feed opts into live mode; otherwise always restore the
    # original DEMO behavior (including across repeated test lifespans).
    # Poll counters are process-global, so do not leak a previous lifespan's
    # successful fetch into this hub's health response.
    reset_feed_state()
    with hub.lock:
        hub.live_mode = bool(settings.ntes_feed_url)
        hub.feed_trains = {}
        hub.last_feed_at = None
        hub.feed_snapshot_id = None
    conn = connect()
    try:
        init_db(conn)
        seed_if_empty(conn)
        hub.load(conn)
        if settings.hub_state_enabled:
            hub.restore_state(conn)
    finally:
        conn.close()
    hub.tick(0.0)  # stamp a first (zero-duration) tick so health is never "starting"
    app.state.hub = hub
    sim_task = asyncio.create_task(simulator_loop())
    feed_task = asyncio.create_task(feed_poll_loop())
    for w in settings.security_warnings():
        log.warning("SECURITY: %s", w)
    try:
        yield
    finally:
        sim_task.cancel()
        feed_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await sim_task
        with contextlib.suppress(asyncio.CancelledError):
            await feed_task
        # Persist the last known state before releasing the singleton lock.
        try:
            with contextlib.closing(connect()) as conn:
                if settings.hub_state_enabled:
                    hub.save_state(conn)
        except Exception:
            log.exception("could not save telemetry hub state during shutdown")
        release_singleton_lock()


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
app.include_router(rules.router, prefix=api)
app.include_router(reports.router, prefix=api)
app.include_router(network.router, prefix=api)


def _storage_stats() -> dict[str, int]:
    """Read storage growth without creating or modifying the database."""
    path = settings.db_path
    size = 0
    found = False
    for candidate in (path, path.with_name(path.name + "-wal")):
        try:
            size += candidate.stat().st_size
            found = True
        except OSError:
            pass
    observations = alert_count = resolved_alert_count = -1
    if found:
        try:
            # Open read-only: scraping metrics must never create a DB or commit.
            conn = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
            try:
                observations = conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
                alert_count = conn.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
                resolved_alert_count = conn.execute(
                    "SELECT COUNT(*) FROM alerts WHERE status = 'resolved'"
                ).fetchone()[0]
            finally:
                conn.close()
        except (OSError, sqlite3.Error, ValueError):
            observations = alert_count = resolved_alert_count = -1
    return {
        "database_bytes": size if found else -1,
        "observation_count": observations,
        "alert_count": alert_count,
        "resolved_alert_count": resolved_alert_count,
    }


def _health() -> dict:
    live = hub.live_mode
    pending = hub.feed_pending
    # Feed-created reference rows must not inflate a later DEMO count after a
    # restart. Other reference-only rows retain their existing DEMO semantics.
    if live:
        train_count = len(hub.snapshot())
    else:
        with contextlib.closing(connect()) as conn:
            train_count = conn.execute(
                "SELECT COUNT(*) FROM trains t WHERE NOT EXISTS ("
                " SELECT 1 FROM route_geometry g WHERE g.train_number = t.train_number"
                " AND g.source = 'authorized-feed')"
            ).fetchone()[0]
    simulator_status = hub.simulator_status(settings.tick_seconds)
    status = authorized_feed_status() if live else simulator_status
    return {
        "status": status,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "mode": (
            "PENDING (authorized feed configured; waiting for a valid snapshot)" if pending
            else "LIVE (authorized NTES/CRIS feed)" if live
            else "DEMO (simulated telemetry — not a live NTES feed)"
        ),
        "trains": train_count,
        "simulator": {
            "status": "standby" if live else simulator_status,
            "ticks": hub.tick_count,
            "last_tick_at": hub.last_tick_at.isoformat() if hub.last_tick_at else None,
            "tick_seconds": settings.tick_seconds,
            "error_count": hub.error_count,
            "last_error": hub.last_error,
            "last_error_at": hub.last_error_at.isoformat() if hub.last_error_at else None,
            "dropped_frames": hub.dropped_frames,
            "subscribers": len(hub.subscribers),
            "anomaly_counts": hub.anomaly_counts,
            "sim_run_id": hub.sim_run_id,
        },
        "data_freshness": freshness_counts(hub),
        "feed": feed_state_snapshot(),
        "providers": provider_health(hub.tick_count, hub.last_tick_at, status, live_mode=live),
        "cache": cache.snapshot(),
        "storage": {
            "backend": "sqlite",
            "path": str(settings.db_path),
            "database_url_configured": bool(settings.database_url),
            "postgresql_supported": False,
        },
        "auth": {"enforced": auth_is_enforced()},
        "security": {
            "environment": settings.environment,
            "write_auth_required": settings.writes_require_auth,
            "cors_origins": settings.cors_origins,
        },
    }


@app.get("/api/v1/auth/me")
def auth_me(request: Request):
    return {**resolve_principal(request), "enforced": auth_is_enforced()}


@app.get("/api/v1/health")
@app.get("/health")
def health(response: Response):
    """Report simulator health in DEMO mode or feed freshness in live mode.

    An `unhealthy` result returns 503 so container health checks react to a
    stalled telemetry source instead of reporting green forever.
    """
    body = _health()
    if body["status"] == "unhealthy":
        response.status_code = 503
    return body


@app.get("/api/v1/health/ready")
def health_ready(response: Response):
    """Readiness requires a healthy simulator or a fresh authorized feed."""
    body = _health()
    if body["status"] != "healthy":
        response.status_code = 503
    return {
        "status": body["status"], "mode": body["mode"], "trains": body["trains"],
        "data_freshness": body["data_freshness"], "feed": body["feed"],
        "simulator": body["simulator"],
    }


@app.get("/metrics")
@app.get("/api/v1/metrics", include_in_schema=False)
def prometheus_metrics():
    tick_age = (
        max(0.0, (datetime.now(timezone.utc) - hub.last_tick_at).total_seconds())
        if hub.last_tick_at else -1.0
    )
    cache_stats = cache.snapshot()
    storage_stats = _storage_stats()
    feed_state = feed_state_snapshot()
    return Response(
        metrics.prometheus({
            "simulator_ticks": hub.tick_count,
            "simulator_errors": hub.error_count,
            "simulator_tick_age_seconds": round(tick_age, 3),
            "websocket_dropped_frames": hub.dropped_frames,
            "websocket_subscribers": len(hub.subscribers),
            "feed_success_total": feed_state["success_count"],
            "feed_failure_total": feed_state["failure_count"],
            "feed_consecutive_failures": feed_state["consecutive_failures"],
            "feed_circuit_open": int(feed_state["circuit_open"]),
            "cache_hits_total": int(cache_stats["hits"]),
            "cache_misses_total": int(cache_stats["misses"]),
            "cache_sets_total": int(cache_stats["sets"]),
            "cache_errors_total": int(cache_stats["errors"]),
            "cache_memory_entries": int(cache_stats["memory_entries"]),
            "cache_memory_bytes": int(cache_stats["memory_bytes"]),
            "storage_database_bytes": storage_stats["database_bytes"],
            "storage_observation_count": storage_stats["observation_count"],
            "storage_alert_count": storage_stats["alert_count"],
            "storage_resolved_alert_count": storage_stats["resolved_alert_count"],
        }),
        media_type="text/plain; version=0.0.4; charset=utf-8",
    )


@app.get("/api/v1/meta")
def data_contract():
    """Describe the data contract without inventing provider provenance.

    Operator-supplied feed metadata is optional and remains null when unknown.
    In particular, a DEMO roster and a pending feed are never presented as an
    active real-time fleet count.
    """
    # Capture one locked view so a concurrent feed replacement cannot pair a
    # snapshot ID with a count from a different snapshot.
    with hub.lock:
        live = hub.live_mode
        pending = hub.feed_pending
        active_trains = hub.feed_trains if live else hub.trains
        snapshot_trains = sorted(active_trains.values(), key=lambda train: train.train_number)
        feed_snapshot_id = hub.feed_snapshot_id
        last_feed_at = hub.last_feed_at
        last_tick_at = hub.last_tick_at
        sim_run_id = hub.sim_run_id
    feed_configured = bool(settings.ntes_feed_url)
    has_live_snapshot = bool(live and not pending and snapshot_trains)
    if live:
        mode = (
            "PENDING (authorized feed configured; waiting for a valid snapshot)"
            if pending else "LIVE (authorized NTES/CRIS feed)"
        )
        active_definition = (
            "No active count yet; waiting for the first valid complete authorized snapshot"
            if pending else "Membership in the latest valid complete authorized snapshot"
        )
        snapshot = {
            "id": feed_snapshot_id if has_live_snapshot else None,
            "run_id": None,
            "kind": "authorized-full" if has_live_snapshot else "pending",
            "created_at": last_feed_at.isoformat() if last_feed_at else None,
            "complete": has_live_snapshot,
            "incrementality": "FULL_DATASET" if has_live_snapshot else None,
            "train_count": len(snapshot_trains) if has_live_snapshot else None,
        }
    else:
        mode = "DEMO (simulated telemetry — not a live NTES feed)"
        active_definition = "DEMO simulator roster; not a real-time active count"
        snapshot = {
            "id": None,
            "run_id": sim_run_id,
            "kind": "demo",
            "created_at": last_tick_at.isoformat() if last_tick_at else None,
            "complete": None,
            "incrementality": None,
            "train_count": None,
        }
    feed_metadata = live or feed_configured
    return {
        "contract_version": "1.0",
        "mode": mode,
        "provider": {
            "kind": "authorized-feed" if feed_metadata else "simulator",
            "name": (
                settings.feed_source_name or "authorized-feed"
            ) if feed_metadata else "local-simulator",
            "configured": feed_configured,
            "schema_version": settings.feed_schema_version if feed_metadata else None,
            "license": settings.feed_license if feed_metadata else None,
            "dataset_date": settings.feed_dataset_date if feed_metadata else None,
        },
        "snapshot": snapshot,
        "active_definition": active_definition,
        "freshness": {
            "fresh_seconds": FRESHNESS_FRESH_SECONDS,
            "aging_seconds": FRESHNESS_AGING_SECONDS,
            "unknown_timestamp_source": "ingestion",
            "feed_poll_seconds": settings.ntes_poll_seconds,
        },
        "reference_data": {
            "live": False,
            "count_basis": "timetable/reference only; not a real-time count",
        },
        "limits": {
            "max_feed_records": settings.feed_max_records,
            "max_request_body_bytes": settings.max_request_body_bytes,
            "max_page_size": 500,
            "max_websocket_message_bytes": settings.ws_max_message_bytes,
        },
    }


@app.get("/")
def root():
    mode = (
        "PENDING (authorized feed configured; waiting for a valid snapshot)"
        if hub.feed_pending else
        "LIVE (authorized NTES/CRIS feed)" if hub.live_mode else
        "DEMO (simulated telemetry)"
    )
    return {"service": "Bharat Rail 3D API", "mode": mode,
            "docs": "/docs", "health": "/api/v1/health"}


def _origin_parts(value: str) -> tuple[str, str, int] | None:
    """Return a normalized HTTP origin, rejecting credentials and odd URLs."""
    try:
        parsed = urlsplit(value.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            return None
        if parsed.username or parsed.password or parsed.path not in {"", "/"}:
            return None
        if parsed.query or parsed.fragment:
            return None
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        return parsed.scheme, parsed.hostname.lower(), port
    except (TypeError, ValueError):
        return None


def _ws_origin_allowed(ws: WebSocket) -> bool:
    """Enforce an explicit allowlist, or same-origin browser connections.

    A missing Origin is allowed for non-browser clients. With no allowlist,
    production still permits the frontend's own origin; cross-origin browser
    sockets remain closed. Forwarded host/scheme headers are used only from a
    configured trusted proxy, so clients cannot spoof them to bypass the check.
    """
    origin = ws.headers.get("origin", "").strip()
    if not origin:
        return True  # non-browser clients and same-origin test clients
    configured = [x.strip() for x in settings.ws_allowed_origins.split(",") if x.strip()]
    if not configured:
        configured = list(settings.cors_origins)
    if "*" in configured or origin in configured:
        return True

    origin_parts = _origin_parts(origin)
    if origin_parts is None:
        return False
    peer = ws.client.host if ws.client else ""
    trusted_proxy = _trusted_peer(peer)
    host = (ws.headers.get("x-forwarded-host") if trusted_proxy else "") or ws.headers.get("host", "")
    scheme = (ws.headers.get("x-forwarded-proto") if trusted_proxy else "") or ws.url.scheme
    scheme = scheme.split(",", 1)[0].strip().lower()
    scheme = {"ws": "http", "wss": "https"}.get(scheme, scheme)
    host = host.split(",", 1)[0].strip()
    expected = _origin_parts(f"{scheme}://{host}")
    return expected is not None and origin_parts == expected


async def _ws_sender(ws: WebSocket, queue: asyncio.Queue, initial: bytes) -> None:
    await ws.send_bytes(initial)
    while True:
        try:
            payload = await asyncio.wait_for(queue.get(), timeout=max(1.0, settings.ws_ping_seconds))
        except asyncio.TimeoutError:
            # Application-level ping keeps intermediaries alive without adding
            # bytes to the 16-byte telemetry binary stream.
            await ws.send_text("ping")
            continue
        await ws.send_bytes(payload)


async def _ws_receiver(ws: WebSocket) -> None:
    while True:
        message = await ws.receive()
        if message["type"] == "websocket.disconnect":
            raise WebSocketDisconnect(message.get("code", 1000))
        if message["type"] != "websocket.receive":
            continue
        payload = message.get("bytes")
        text = message.get("text")
        size = len(payload) if payload is not None else len((text or "").encode("utf-8"))
        if size > max(1, settings.ws_max_message_bytes):
            await ws.close(code=1009, reason="WebSocket message too large")
            return
        # The protocol is intentionally one-way telemetry plus a tiny text
        # keepalive. Reject binary or unexpected text instead of buffering it.
        if payload is not None or text != "ping":
            await ws.close(code=1008, reason="Unexpected WebSocket message")
            return
        await ws.send_text("pong")


@app.websocket("/api/v1/stream")
async def stream(ws: WebSocket):
    queue: asyncio.Queue = asyncio.Queue(maxsize=max(1, settings.ws_queue_size))
    sender: asyncio.Task | None = None
    receiver: asyncio.Task | None = None
    try:
        if not _ws_origin_allowed(ws):
            await ws.close(code=1008)
            return
        if settings.ws_max_connections > 0 and len(hub.subscribers) >= settings.ws_max_connections:
            await ws.close(code=1013)
            return
        # Reserve the slot before the first await so concurrent handshakes
        # cannot both observe the same available connection count.
        hub.subscribers.add(queue)
        await ws.accept()
        sender = asyncio.create_task(_ws_sender(ws, queue, hub.encode_all()))
        receiver = asyncio.create_task(_ws_receiver(ws))
        done, _ = await asyncio.wait({sender, receiver}, return_when=asyncio.FIRST_COMPLETED)
        for task in done:
            task.result()
    except (WebSocketDisconnect, RuntimeError, asyncio.CancelledError):
        # TestClient and real proxies can cancel the ASGI task immediately after
        # sending websocket.disconnect. Treat that as a normal client exit, not
        # an application failure (and do not leak the two worker tasks).
        pass
    finally:
        hub.subscribers.discard(queue)
        tasks = [task for task in (sender, receiver) if task is not None]
        for task in tasks:
            task.cancel()
        if tasks:
            try:
                await asyncio.gather(*tasks, return_exceptions=True)
            except asyncio.CancelledError:
                # The parent ASGI task may already be cancelled; the child
                # tasks have still been asked to stop above.
                pass
