"""Cache & pub/sub abstraction: Redis when BR3D_REDIS_URL is configured,
with automatic in-memory fallback for single-node / dev deployments."""
from __future__ import annotations

import json
import logging
import time
from typing import Any

from .config import settings

log = logging.getLogger("br3d.cache")


class CacheService:
    def __init__(self, redis_url: str = "") -> None:
        self._redis_url = redis_url.strip()
        self._client: Any = None
        self._mem: dict[str, tuple[float, str]] = {}
        if self._redis_url:
            self._connect_redis()

    def _connect_redis(self) -> None:
        try:
            import redis  # type: ignore[import-not-found]

            client = redis.Redis.from_url(
                self._redis_url,
                socket_connect_timeout=1.5,
                socket_timeout=1.5,
                decode_responses=False,
            )
            client.ping()
            self._client = client
            log.info("Connected to Redis cache at %s", self._redis_url)
        except Exception as exc:
            log.warning("Redis unavailable (%s); falling back to in-memory cache", exc)
            self._client = None

    @property
    def backend(self) -> str:
        return "redis" if self._client is not None else "in-memory"

    def get_json(self, key: str) -> Any | None:
        if self._client is not None:
            try:
                raw = self._client.get(key)
                return json.loads(raw) if raw is not None else None
            except Exception:
                pass
        entry = self._mem.get(key)
        if entry is None:
            return None
        expires_at, raw_str = entry
        if time.monotonic() > expires_at:
            self._mem.pop(key, None)
            return None
        return json.loads(raw_str)

    def set_json(self, key: str, value: Any, ttl_seconds: float = 300.0) -> None:
        encoded = json.dumps(value)
        if self._client is not None:
            try:
                self._client.setex(key, max(1, int(ttl_seconds)), encoded)
                return
            except Exception:
                pass
        if len(self._mem) > 2048:
            now = time.monotonic()
            for k in [k for k, (exp, _) in self._mem.items() if now > exp]:
                del self._mem[k]
            if len(self._mem) > 2048:
                self._mem.clear()
        self._mem[key] = (time.monotonic() + ttl_seconds, encoded)

    def publish_bytes(self, channel: str, payload: bytes) -> bool:
        if self._client is None:
            return False
        try:
            self._client.publish(channel, payload)
            return True
        except Exception:
            return False

    def incr_window(self, key: str, window_seconds: int = 60) -> int | None:
        """Distributed fixed-window counter via Redis; returns None if in-memory."""
        if self._client is None:
            return None
        try:
            pipe = self._client.pipeline()
            pipe.incr(key)
            pipe.expire(key, window_seconds, nx=True)
            count, _ = pipe.execute()
            return int(count)
        except Exception:
            return None


cache = CacheService(settings.redis_url)
