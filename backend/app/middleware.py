"""Timing, proxy-aware rate limits, body caps and security headers."""
from __future__ import annotations

import ipaddress
import time

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from .config import settings
from .observability import metrics
from .ratelimit import TokenBucketLimiter

limiter = TokenBucketLimiter()
write_limiter = TokenBucketLimiter(capacity=30, refill_per_second=1.0, max_buckets=10000)


def _trusted_peer(peer: str) -> bool:
    try:
        address = ipaddress.ip_address(peer)
    except ValueError:
        return False
    for raw in settings.trusted_proxies:
        try:
            network = ipaddress.ip_network(raw, strict=False)
            if address in network:
                return True
        except ValueError:
            if raw == peer:
                return True
    return False


def _client_key(request: Request) -> str:
    peer = request.client.host if request.client else "unknown"
    if _trusted_peer(peer):
        forwarded = request.headers.get("x-forwarded-for", "")
        real = request.headers.get("x-real-ip", "")
        return forwarded.split(",")[0].strip() or real.strip() or peer
    # Do not let an Internet client spoof X-Forwarded-For and evade its bucket.
    return peer


def _metric_path(path: str) -> str:
    parts = [p for p in path.split("/") if p]
    if len(parts) >= 4 and parts[:3] == ["api", "v1", "trains"]:
        return "/api/v1/trains/{train_number}" if parts[3] != "historical" else "/api/v1/trains/historical/session"
    if len(parts) >= 4 and parts[:3] == ["api", "v1", "stations"]:
        return "/api/v1/stations/{code}"
    if len(parts) >= 5 and parts[:3] == ["api", "v1", "alerts"]:
        return "/api/v1/alerts/{alert_id}/resolve"
    return path if len(path) < 120 else path[:117] + "..."


class RailMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        started = time.perf_counter()
        path = request.url.path
        if path.startswith("/api/"):
            client = _client_key(request)
            selected = write_limiter if request.method in {"POST", "PUT", "PATCH", "DELETE"} else limiter
            key = f"{'write:' if selected is write_limiter else ''}{client}"
            if not selected.allow(key):
                metrics.record(_metric_path(path), 429, (time.perf_counter() - started) * 1000)
                return JSONResponse(
                    {"detail": "Rate limit exceeded. Slow down and retry shortly."},
                    status_code=429, headers={"Retry-After": "60"},
                )
            length = request.headers.get("content-length")
            if length and length.isdigit() and int(length) > settings.max_request_body_bytes:
                metrics.record(_metric_path(path), 413, (time.perf_counter() - started) * 1000)
                return JSONResponse({"detail": "Request body too large"}, status_code=413)
        try:
            response = await call_next(request)
        except Exception:
            metrics.record(_metric_path(path), 500, (time.perf_counter() - started) * 1000)
            raise
        metrics.record(_metric_path(path), response.status_code, (time.perf_counter() - started) * 1000)
        response.headers["X-Response-Time-Ms"] = f"{(time.perf_counter() - started) * 1000:.1f}"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if path.startswith("/api/") and "Cache-Control" not in response.headers:
            response.headers["Cache-Control"] = (
                "no-cache" if path.startswith("/api/v1/stations") and request.method == "GET" else "no-store"
            )
        return response
