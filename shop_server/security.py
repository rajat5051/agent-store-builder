"""Public-internet hardening: rate limiting, client address and security headers."""

from __future__ import annotations

import os
import threading
import time

LOGIN_LIMIT = 5            # attempts per client per window (a success resets it)
LOGIN_GLOBAL_LIMIT = 200   # ceiling across all clients, in case addresses are spoofed
LOGIN_WINDOW = 15 * 60
ORDER_WINDOW = 10 * 60
MIN_PRODUCTION_PASSCODE = 12

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; media-src 'self'; object-src 'none'; base-uri 'self'; "
        "form-action 'self'; frame-ancestors 'none'"
    ),
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}
HSTS = "max-age=31536000"


def env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


class RateLimiter:
    """Thread-safe sliding window, held in memory (single process). limit=0 disables."""

    def __init__(self, limit: int, window: float) -> None:
        self.limit = limit
        self.window = window
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str) -> int:
        """Record an attempt. Return 0 if allowed, else seconds to wait."""
        if self.limit <= 0:
            return 0
        now = time.monotonic()
        with self._lock:
            if len(self._hits) > 10_000:
                self._hits = {k: v for k, v in self._hits.items() if now - v[-1] < self.window}
            recent = [t for t in self._hits.get(key, []) if now - t < self.window]
            if len(recent) >= self.limit:
                self._hits[key] = recent
                return int(self.window - (now - recent[0])) + 1
            recent.append(now)
            self._hits[key] = recent
            return 0

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)


def client_address(headers, peer: str, trust_proxy: bool) -> str:
    """Proxy headers can be forged, so read them only when a proxy is trusted."""
    if trust_proxy:
        for name in ("True-Client-IP", "CF-Connecting-IP"):
            value = headers.get(name, "").strip()
            if value:
                return value
        forwarded = headers.get("X-Forwarded-For", "").split(",")[-1].strip()
        if forwarded:
            return forwarded
    return peer
