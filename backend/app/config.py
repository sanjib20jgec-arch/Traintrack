"""BR3D_-prefixed settings (BR3D_DB_PATH, BR3D_TICK_SECONDS, ...)."""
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


class Settings:
    db_path: Path = _db_path()
    tick_seconds: float = float(os.getenv("BR3D_TICK_SECONDS", "2"))
    host: str = os.getenv("BR3D_HOST", "0.0.0.0")
    port: int = int(os.getenv("BR3D_PORT", "8000"))
    cors_origins: list[str] = [
        o.strip() for o in os.getenv("BR3D_CORS_ORIGINS", "*").split(",") if o.strip()
    ] or ["*"]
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
        os.getenv("BR3D_OBSERVATION_RETENTION_HOURS", "48")
    )
    # Production targets (optional in DEMO mode; SQLite + in-memory remain defaults).
    redis_url: str = os.getenv("BR3D_REDIS_URL", "").strip()
    database_url: str = os.getenv("BR3D_DATABASE_URL", "").strip()
    # Authorized external feed (disabled unless BR3D_NTES_FEED_URL is configured).
    ntes_feed_url: str = os.getenv("BR3D_NTES_FEED_URL", "").strip()
    ntes_api_key: str = os.getenv("BR3D_NTES_API_KEY", "").strip()
    ntes_poll_seconds: float = float(os.getenv("BR3D_NTES_POLL_SECONDS", "120"))


settings = Settings()
