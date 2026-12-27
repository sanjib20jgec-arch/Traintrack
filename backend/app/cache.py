"""Cache & pub/sub abstraction: Redis when BR3D_REDIS_URL is configured,
with automatic in-memory fallback for single-node / dev deployments."""
from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any

from .config import settings

log = logging.getLogger("br3d.cache")


class CacheService:
    def __init__(self, redis_url: str = "") -> None:
        self._redis_url = redis_url.strip()
        self._client: Any = None
        self._mem: dict[str, tuple[float, str]] = {}
        self._lock = threading.Lock()
        self.hits = 0
        self.misses = 0
        self.sets = 0
        self.errors = 0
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
            # Redis URLs can contain credentials; never log the connection string
            # or a driver error that may include it.
            log.info("Connected to Redis cache")
        except Exception as exc:
            log.warning("Redis unavailable (%s); falling back to in-memory cache", type(exc).__name__)
            self._client = None

    @property
    def backend(self) -> str:
        return "redis" if self._client is not None else "in-memory"

    def _increment(self, name: str) -> None:
        with self._lock:
            setattr(self, name, getattr(self, name) + 1)

    def snapshot(self) -> dict[str, int | str]:
        """Return counters without exposing cache keys or cached values."""
        with self._lock:
            return {
                "backend": self.backend,
                "hits": self.hits,
                "misses": self.misses,
                "sets": self.sets,
                "errors": self.errors,
                "memory_entries": len(self._mem),
                "memory_bytes": sum(len(k.encode("utf-8")) + len(raw.encode("utf-8"))
                                    for k, (_, raw) in self._mem.items()),
            }

    def get_json(self, key: str) -> Any | None:
        if self._client is not None:
            try:
                raw = self._client.get(key)
                if raw is not None:
                    value = json.loads(raw)
                    self._increment("hits")
                    return value
            except Exception:
                self._increment("errors")
        entry = self._mem.get(key)
        if entry is None:
            self._increment("misses")
            return None
        expires_at, raw_str = entry
        if time.monotonic() > expires_at:
            self._mem.pop(key, None)
            self._increment("misses")
            return None
        try:
            value = json.loads(raw_str)
        except (TypeError, ValueError):
            self._mem.pop(key, None)
            self._increment("errors")
            self._increment("misses")
            return None
        self._increment("hits")
        return value

    def set_json(self, key: str, value: Any, ttl_seconds: float = 300.0) -> None:
        encoded = json.dumps(value)
        if self._client is not None:
            try:
                self._client.setex(key, max(1, int(ttl_seconds)), encoded)
                self._increment("sets")
                return
            except Exception:
                self._increment("errors")
        if len(self._mem) > 2048:
            now = time.monotonic()
            for k in [k for k, (exp, _) in self._mem.items() if now > exp]:
                del self._mem[k]
            if len(self._mem) > 2048:
                self._mem.clear()
        self._mem[key] = (time.monotonic() + ttl_seconds, encoded)
        self._increment("sets")

    def publish_bytes(self, channel: str, payload: bytes) -> bool:
        if self._client is None:
            return False
        try:
            self._client.publish(channel, payload)
            return True
        except Exception:
            self._increment("errors")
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
