"""Timing/security headers + rate-limit middleware."""
from __future__ import annotations

import time

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from .ratelimit import TokenBucketLimiter

limiter = TokenBucketLimiter()


class RailMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.url.path.startswith("/api/"):
            xff = request.headers.get("x-forwarded-for", "")
            client = (
                xff.split(",")[0].strip()
                or request.headers.get("x-real-ip", "").strip()
                or (request.client.host if request.client else "unknown")
            )
            if not limiter.allow(client):
                return JSONResponse(
                    {"detail": "Rate limit exceeded. Slow down and retry shortly."},
                    status_code=429,
                    headers={"Retry-After": "60"},
                )
        start = time.perf_counter()
        response = await call_next(request)
        response.headers["X-Response-Time-Ms"] = f"{(time.perf_counter() - start) * 1000:.1f}"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response
