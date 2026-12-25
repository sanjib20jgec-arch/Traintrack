"""In-memory per-IP token-bucket rate limiter (REST only)."""
from __future__ import annotations

import time


class TokenBucketLimiter:
    def __init__(self, capacity: int = 600, refill_per_second: float = 10.0) -> None:
        self.capacity = capacity
        self.refill = refill_per_second
        self._buckets: dict[str, tuple[float, float]] = {}

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        tokens, last = self._buckets.get(key, (float(self.capacity), now))
        tokens = min(float(self.capacity), tokens + (now - last) * self.refill)
        if tokens >= 1.0:
            self._buckets[key] = (tokens - 1.0, now)
            return True
        self._buckets[key] = (tokens, now)
        return False
