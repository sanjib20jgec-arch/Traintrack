"""BR3D_-prefixed settings (BR3D_DB_PATH, BR3D_TICK_SECONDS, ...).

All values are read from the environment at import time (class-body reads).
This keeps a single, well-known place for operational tuning; see README
"Deployment status" for which knobs are DEMO-only vs production-relevant.
"""
from __future__ import annotations

import os
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _db_path() -> Path:
    raw = os.getenv("BR3D_DB_PATH", "").strip()
    if not raw:
        return BACKEND_DIR / "br3d_dev.db"
    p = Path(raw)
    return p if p.is_absolute() else (BACKEND_DIR / p)


def _environment() -> str:
    return os.getenv("BR3D_ENVIRONMENT", os.getenv("ENVIRONMENT", "development")).strip().lower()


def _cors_origins(environment: str) -> list[str]:
    raw = os.getenv("BR3D_CORS_ORIGINS")
    if raw is None:
        # Same-origin deployments need no CORS permission. Development retains
        # the convenient open demo default; production fails closed instead.
        return [] if environment in {"production", "prod"} else ["*"]
    return [origin.strip() for origin in raw.split(",") if origin.strip()]


class Settings:
    environment: str = _environment()
    db_path: Path = _db_path()
    tick_seconds: float = float(os.getenv("BR3D_TICK_SECONDS", "2"))
    host: str = os.getenv("BR3D_HOST", "0.0.0.0")
    port: int = int(os.getenv("BR3D_PORT", "8000"))
    cors_origins: list[str] = _cors_origins(environment)
    # Phase 9: optional weather layer (Open-Meteo by default, disabled unless
    # explicitly enabled — no fake weather data is ever returned).
    weather_enabled: bool = os.getenv("BR3D_WEATHER_ENABLED", "").strip().lower() in ("1", "true", "yes")
    weather_base_url: str = os.getenv(
        "BR3D_WEATHER_BASE_URL", "https://api.open-meteo.com/v1/forecast")
    # Phase 9: if set, write endpoints (POST alerts/resolve) require X-API-Key.
    # Unset (dev/demo default) = open, matching previous behaviour.
    write_api_key: str = os.getenv("BR3D_WRITE_API_KEY", "").strip()
    admin_api_key: str = os.getenv("BR3D_ADMIN_API_KEY", "").strip()
    jwt_secret: str = os.getenv("BR3D_JWT_SECRET", "").strip()
    observation_retention_hours: float = float(
        os.getenv("BR3D_OBSERVATION_RETENTION_HOURS", "48"))
    alert_retention_hours: float = float(
        os.getenv("BR3D_ALERT_RETENTION_HOURS", "720"))
    # Production targets (optional in DEMO mode; SQLite + in-memory remain defaults).
    redis_url: str = os.getenv("BR3D_REDIS_URL", "").strip()
    database_url: str = os.getenv("BR3D_DATABASE_URL", "").strip()
    # Authorized external feed (disabled unless BR3D_NTES_FEED_URL is configured).
    ntes_feed_url: str = os.getenv("BR3D_NTES_FEED_URL", "").strip()
    ntes_api_key: str = os.getenv("BR3D_NTES_API_KEY", "").strip()
    # Operator-supplied provenance. These are deliberately optional: the
    # application must never invent a licence, dataset date, or schema version.
    feed_source_name: str = os.getenv("BR3D_FEED_SOURCE_NAME", "").strip()
    feed_schema_version: str = os.getenv("BR3D_FEED_SCHEMA_VERSION", "").strip()
    feed_license: str = os.getenv("BR3D_FEED_LICENSE", "").strip()
    feed_dataset_date: str = os.getenv("BR3D_FEED_DATASET_DATE", "").strip()
    ntes_poll_seconds: float = float(os.getenv("BR3D_NTES_POLL_SECONDS", "120"))
    feed_timeout_seconds: float = float(os.getenv("BR3D_FEED_TIMEOUT_SECONDS", "8"))
    feed_max_records: int = int(os.getenv("BR3D_FEED_MAX_RECORDS", "50000"))

    # --- W1: resilience / supervision knobs ---
    # Single-instance guard: when set, refuse to start if another process
    # already holds the advisory lock (prevents the double-hub bug from
    # `--workers 2`).
    single_instance_lock: str = os.getenv("BR3D_SINGLE_INSTANCE_LOCK",
                                          str(BACKEND_DIR / ".br3d-singleton.lock"))
    # Health liveness thresholds (seconds of tick staleness).
    health_degraded_seconds: float = float(os.getenv("BR3D_HEALTH_DEGRADED_SECONDS", "12"))
    health_unhealthy_seconds: float = float(os.getenv("BR3D_HEALTH_UNHEALTHY_SECONDS", "30"))
    # Warm-restart snapshot of the telemetry hub (positions + delays).
    hub_state_enabled: bool = os.getenv("BR3D_HUB_STATE_ENABLED", "1").strip().lower() in ("1", "true", "yes")
    hub_state_interval_ticks: int = int(os.getenv("BR3D_HUB_STATE_INTERVAL_TICKS", "150"))
    # WebSocket connection cap (unlimited when 0). Also origin allowlist.
    ws_max_connections: int = int(os.getenv("BR3D_WS_MAX_CONNECTIONS", "500"))
    ws_allowed_origins: str = os.getenv("BR3D_WS_ALLOWED_ORIGINS", "").strip()
    ws_ping_seconds: float = float(os.getenv("BR3D_WS_PING_SECONDS", "20"))
    ws_queue_size: int = int(os.getenv("BR3D_WS_QUEUE_SIZE", "64"))
    # Clients only need to send the small text keepalive. Reject larger or
    # unexpected messages instead of allowing unbounded socket input.
    ws_max_message_bytes: int = int(os.getenv("BR3D_WS_MAX_MESSAGE_BYTES", "1024"))
    # Circuit breaker for the authorized-feed poller.
    feed_max_failures: int = int(os.getenv("BR3D_FEED_MAX_FAILURES", "5"))
    feed_cooldown_seconds: float = float(os.getenv("BR3D_FEED_COOLDOWN_SECONDS", "300"))
    # Max request body (bytes) accepted by write endpoints.
    max_request_body_bytes: int = int(os.getenv("BR3D_MAX_REQUEST_BODY_BYTES", "262144"))
    # Proxy headers are trusted only for explicitly configured proxy IPs/networks.
    trusted_proxies: list[str] = [
        x.strip() for x in os.getenv("BR3D_TRUSTED_PROXIES", "").split(",") if x.strip()
    ]

    @property
    def auth_enforced(self) -> bool:
        return bool(self.write_api_key or self.admin_api_key or self.jwt_secret)

    @property
    def is_production(self) -> bool:
        return self.environment in {"production", "prod"}

    @property
    def writes_require_auth(self) -> bool:
        """Production never treats a missing credential as an open admin session."""
        return self.is_production or self.auth_enforced

    def security_warnings(self) -> list[str]:
        """Operational warnings surfaced at startup (never blocks dev mode)."""
        w: list[str] = []
        if self.jwt_secret and len(self.jwt_secret) < 16:
            w.append("BR3D_JWT_SECRET is set but shorter than 16 chars — use a long random secret.")
        if self.is_production and not self.auth_enforced:
            w.append("PRODUCTION: write/admin endpoints are disabled until BR3D_WRITE_API_KEY, "
                     "BR3D_ADMIN_API_KEY, or BR3D_JWT_SECRET is configured.")
        elif not self.auth_enforced:
            w.append("Running in OPEN DEMO mode: write/admin endpoints require no auth. "
                     "Set credentials before a non-demo deploy.")
        if "*" in self.cors_origins:
            w.append("CORS is wide-open ('*'). Set BR3D_CORS_ORIGINS to your frontend origin in production.")
        if self.is_production and not self.cors_origins:
            w.append("Production CORS is closed by default; configure BR3D_CORS_ORIGINS for cross-origin clients.")
        if self.is_production and not self.ws_allowed_origins and "*" not in self.cors_origins:
            w.append("Production cross-origin WebSocket browsers require BR3D_WS_ALLOWED_ORIGINS "
                     "or an explicit CORS allowlist; same-origin sockets remain available.")
        return w


settings = Settings()
