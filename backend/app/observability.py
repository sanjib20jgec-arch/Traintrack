"""Dependency-free request metrics and Prometheus text rendering.

Paths are normalized by middleware before they reach this module. Latency is
kept as bounded per-route sum/count/max values rather than an unbounded sample
list, and raw train/station identifiers are never used as metric labels.
"""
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
        self._latency_sum: dict[str, float] = defaultdict(float)
        self._latency_count: dict[str, int] = defaultdict(int)
        self._latency_max: dict[str, float] = defaultdict(float)

    def record(self, path: str, status: int, duration_ms: float | None = None) -> None:
        route = path if len(path) < 120 else path[:117] + "..."
        with self._lock:
            self.requests += 1
            self.by_status[status] += 1
            self.by_path[route] += 1
            self.errors += int(status >= 500)
            if duration_ms is not None and duration_ms >= 0:
                self._latency_sum[route] += float(duration_ms) / 1000.0
                self._latency_count[route] += 1
                self._latency_max[route] = max(self._latency_max[route], float(duration_ms) / 1000.0)

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "uptime_seconds": round(time.time() - self.started_at, 3),
                "requests": self.requests,
                "errors": self.errors,
                "by_status": dict(self.by_status),
                "by_path": dict(self.by_path),
                "latency_seconds": {
                    path: {
                        "sum": self._latency_sum[path],
                        "count": self._latency_count[path],
                        "max": self._latency_max[path],
                    }
                    for path in self._latency_count
                },
            }

    @staticmethod
    def _label(value: str) -> str:
        return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")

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
            "# HELP traintrack_http_request_duration_seconds Request latency summary.",
            "# TYPE traintrack_http_request_duration_seconds summary",
        ]
        for status, count in sorted(snap["by_status"].items()):
            lines.append(f'traintrack_http_responses{{status="{status}"}} {count}')
        for path, values in sorted(snap["latency_seconds"].items()):
            label = self._label(path)
            lines.append(f'traintrack_http_request_duration_seconds_sum{{path="{label}"}} {values["sum"]:.6f}')
            lines.append(f'traintrack_http_request_duration_seconds_count{{path="{label}"}} {values["count"]}')
            lines.append(f'traintrack_http_request_duration_seconds_max{{path="{label}"}} {values["max"]:.6f}')
        for key, value in (extra or {}).items():
            lines.append(f"traintrack_{key} {value}")
        return "\n".join(lines) + "\n"


metrics = RequestMetrics()
