"""Browser-origin and WebSocket input-boundary regression tests."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest
from starlette.datastructures import Headers

from app.config import settings
from app.main import _ws_origin_allowed, _ws_receiver


def _socket(headers: dict[str, str], *, scheme: str = "ws", peer: str = "127.0.0.1"):
    return SimpleNamespace(
        headers=Headers(headers),
        client=SimpleNamespace(host=peer),
        url=SimpleNamespace(scheme=scheme),
    )


def _production(monkeypatch) -> None:
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "cors_origins", [])
    monkeypatch.setattr(settings, "ws_allowed_origins", "")
    monkeypatch.setattr(settings, "trusted_proxies", [])


def test_production_allows_direct_same_origin_but_not_cross_origin(monkeypatch):
    _production(monkeypatch)
    same = _socket({"host": "rail.example", "origin": "https://rail.example"}, scheme="wss")
    cross = _socket({"host": "rail.example", "origin": "https://evil.example"}, scheme="wss")
    assert _ws_origin_allowed(same)
    assert not _ws_origin_allowed(cross)


def test_trusted_proxy_can_forward_same_origin(monkeypatch):
    _production(monkeypatch)
    monkeypatch.setattr(settings, "trusted_proxies", ["127.0.0.1/32"])
    proxied = _socket({
        "host": "backend:8000",
        "origin": "https://rail.example",
        "x-forwarded-host": "rail.example",
        "x-forwarded-proto": "https",
    })
    assert _ws_origin_allowed(proxied)


def test_untrusted_forwarded_headers_cannot_bypass_origin_check(monkeypatch):
    _production(monkeypatch)
    spoofed = _socket({
        "host": "backend:8000",
        "origin": "http://evil.example",
        "x-forwarded-host": "evil.example",
        "x-forwarded-proto": "http",
    }, peer="10.20.30.40")
    assert not _ws_origin_allowed(spoofed)


def test_explicit_websocket_allowlist_is_enforced(monkeypatch):
    _production(monkeypatch)
    monkeypatch.setattr(settings, "ws_allowed_origins", "https://rail.example")
    allowed = _socket({"host": "backend:8000", "origin": "https://rail.example"})
    denied = _socket({"host": "backend:8000", "origin": "https://evil.example"})
    assert _ws_origin_allowed(allowed)
    assert not _ws_origin_allowed(denied)


class _ReceiverSocket:
    def __init__(self, messages: list[dict]):
        self.messages = messages
        self.closed: tuple[int, str] | None = None
        self.sent: list[str] = []

    async def receive(self) -> dict:
        if not self.messages:
            raise RuntimeError("stop test receiver")
        return self.messages.pop(0)

    async def close(self, code: int, reason: str = "") -> None:
        self.closed = (code, reason)

    async def send_text(self, text: str) -> None:
        self.sent.append(text)


def test_receiver_rejects_oversized_and_unexpected_messages(monkeypatch):
    monkeypatch.setattr(settings, "ws_max_message_bytes", 16)
    oversized = _ReceiverSocket([{"type": "websocket.receive", "text": "x" * 17}])
    asyncio.run(_ws_receiver(oversized))  # type: ignore[arg-type]
    assert oversized.closed is not None and oversized.closed[0] == 1009

    unexpected = _ReceiverSocket([{"type": "websocket.receive", "bytes": b"not-a-keepalive"}])
    asyncio.run(_ws_receiver(unexpected))  # type: ignore[arg-type]
    assert unexpected.closed is not None and unexpected.closed[0] == 1008


def test_receiver_answers_only_the_keepalive(monkeypatch):
    monkeypatch.setattr(settings, "ws_max_message_bytes", 1024)
    socket = _ReceiverSocket([{"type": "websocket.receive", "text": "ping"}])
    with pytest.raises(RuntimeError, match="stop test receiver"):
        asyncio.run(_ws_receiver(socket))  # type: ignore[arg-type]
    assert socket.sent == ["pong"]
