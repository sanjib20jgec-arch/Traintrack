"""RBAC & authentication (API key + HS256 JWT).

Roles: viewer < operator < admin.
When none of BR3D_WRITE_API_KEY, BR3D_ADMIN_API_KEY, or BR3D_JWT_SECRET are
configured, development runs in open DEMO mode (resolved role = 'admin');
production remains fail-closed and resolves anonymous callers as viewers.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Literal

from fastapi import HTTPException, Request

from .config import settings

Role = Literal["viewer", "operator", "admin"]
_ROLE_RANK: dict[str, int] = {"viewer": 0, "operator": 1, "admin": 2}


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    pad = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + pad)


def issue_jwt(sub: str, role: Role, secret: str, ttl_seconds: int = 3600) -> str:
    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode())
    payload = _b64url_encode(json.dumps(
        {"sub": sub, "role": role, "exp": int(time.time()) + ttl_seconds},
        separators=(",", ":"),
    ).encode())
    signing_input = f"{header}.{payload}".encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header}.{payload}.{_b64url_encode(sig)}"


def verify_jwt(token: str, secret: str) -> dict | None:
    parts = token.split(".")
    if len(parts) != 3:
        return None
    header_b64, payload_b64, sig_b64 = parts
    signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
    expected = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    try:
        header = json.loads(_b64url_decode(header_b64))
        if not isinstance(header, dict) or header.get("alg") != "HS256":
            return None
        actual = _b64url_decode(sig_b64)
        if not hmac.compare_digest(expected, actual):
            return None
        payload = json.loads(_b64url_decode(payload_b64))
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    exp = payload.get("exp")
    # A token without a real expiry must not become a permanent credential.
    if not isinstance(exp, (int, float)) or isinstance(exp, bool) or time.time() >= float(exp):
        return None
    role = payload.get("role", "viewer")
    if role not in _ROLE_RANK:
        return None
    return {"sub": str(payload.get("sub") or "jwt-user"), "role": role}


def auth_is_enforced() -> bool:
    # Production is fail-closed even when no credentials have been configured.
    return settings.writes_require_auth


def resolve_principal(request: Request) -> dict:
    if not auth_is_enforced():
        return {"sub": "demo-open", "role": "admin", "mode": "open"}

    auth_hdr = request.headers.get("authorization", "")
    if auth_hdr.lower().startswith("bearer ") and settings.jwt_secret:
        token = auth_hdr[7:].strip()
        claims = verify_jwt(token, settings.jwt_secret)
        if claims is None:
            raise HTTPException(401, "Invalid or expired Bearer token")
        return {**claims, "mode": "jwt"}

    api_key = request.headers.get("x-api-key", "").strip()
    if api_key:
        if settings.admin_api_key and hmac.compare_digest(api_key, settings.admin_api_key):
            return {"sub": "api-key-admin", "role": "admin", "mode": "api-key"}
        if settings.write_api_key and hmac.compare_digest(api_key, settings.write_api_key):
            return {"sub": "api-key-operator", "role": "operator", "mode": "api-key"}
        raise HTTPException(401, "Invalid X-API-Key")

    return {"sub": "anonymous", "role": "viewer", "mode": "anonymous"}


def require_role(min_role: Role):
    def _dep(request: Request) -> dict:
        principal = resolve_principal(request)
        if _ROLE_RANK[principal["role"]] < _ROLE_RANK[min_role]:
            status = 401 if principal["mode"] == "anonymous" else 403
            raise HTTPException(status, f"Requires '{min_role}' role")
        return principal

    return _dep
