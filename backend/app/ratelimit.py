"""In-memory per-IP token-bucket rate limiter (REST only)."""
from __future__ import annotations

import time


class TokenBucketLimiter:
    def __init__(
        self,
        capacity: int = 600,
        refill_per_second: float = 10.0,
        max_buckets: int = 10000,
        stale_seconds: float = 3600.0,
    ) -> None:
        self.capacity = capacity
        self.refill = refill_per_second
        self.max_buckets = max_buckets
        self.stale_seconds = stale_seconds
        self._buckets: dict[str, tuple[float, float]] = {}

    def _evict_if_needed(self, now: float) -> None:
        if len(self._buckets) < self.max_buckets:
            return
        cutoff = now - self.stale_seconds
        stale = [k for k, (_, last) in self._buckets.items() if last < cutoff]
        for k in stale:
            del self._buckets[k]
        if len(self._buckets) >= self.max_buckets:
            oldest = sorted(self._buckets.items(), key=lambda kv: kv[1][1])
            for k, _ in oldest[: len(self._buckets) - self.max_buckets + 1]:
                del self._buckets[k]

    def allow(self, key: str) -> bool:
        from .cache import cache

        dist_count = cache.incr_window(f"rl:{key}", window_seconds=60)
        if dist_count is not None:
            return dist_count <= self.capacity

        now = time.monotonic()
        if key not in self._buckets:
            self._evict_if_needed(now)
        tokens, last = self._buckets.get(key, (float(self.capacity), now))
        tokens = min(float(self.capacity), tokens + (now - last) * self.refill)
        if tokens >= 1.0:
            self._buckets[key] = (tokens - 1.0, now)
            return True
        self._buckets[key] = (tokens, now)
        return False
