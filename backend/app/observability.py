"""Small dependency-free request metrics and Prometheus text renderer."""
from __future__ import annotations

import threading
import time
from collections import defaultdict


class RequestMetrics:
    def __init__(self) -> None:
        self.started_at = time.time()
        self._lock = threading.Lock()
        self.requests = 0
        self.by_status: dict[int, int] = defaultdict(int)
        self.by_path: dict[str, int] = defaultdict(int)
        self.errors = 0

    def record(self, path: str, status: int) -> None:
        # Route templates are preferable to raw URLs; the middleware supplies a
        # bounded path here so high-cardinality train IDs cannot exhaust memory.
        route = path if len(path) < 120 else path[:117] + "..."
        with self._lock:
            self.requests += 1
            self.by_status[status] += 1
            self.by_path[route] += 1
            self.errors += int(status >= 500)

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "uptime_seconds": round(time.time() - self.started_at, 3),
                "requests": self.requests,
                "errors": self.errors,
                "by_status": dict(self.by_status),
                "by_path": dict(self.by_path),
            }

    def prometheus(self, extra: dict[str, float | int] | None = None) -> str:
        snap = self.snapshot()
        lines = [
            "# HELP traintrack_requests_total Total HTTP requests.",
            "# TYPE traintrack_requests_total counter",
            f"traintrack_requests_total {snap['requests']}",
            "# HELP traintrack_request_errors_total HTTP 5xx responses.",
            "# TYPE traintrack_request_errors_total counter",
            f"traintrack_request_errors_total {snap['errors']}",
            "# HELP traintrack_process_uptime_seconds Process uptime.",
            "# TYPE traintrack_process_uptime_seconds gauge",
            f"traintrack_process_uptime_seconds {snap['uptime_seconds']}",
        ]
        for status, count in sorted(snap["by_status"].items()):
            lines.append(f'traintrack_http_responses{{status="{status}"}} {count}')
        for key, value in (extra or {}).items():
            lines.append(f"traintrack_{key} {value}")
        return "\n".join(lines) + "\n"


metrics = RequestMetrics()
