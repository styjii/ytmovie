"""Attempt limiting (login, sign-up, password reset request).

One counter per key (targeted account + client address), stored in the Django cache: after `limit`
attempts within `window`, the key is blocked until the window ends. Keys are hashed, so no username
or IP address is kept in clear text in the cache.

Designed for a single server process, like the rest of the application (local-memory cache);
with several processes, configure a shared cache (CACHES) so the counter is common to all.
"""

from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass

from downloader.errors import AppError
from django.conf import settings
from django.core.cache import cache
from django.http import HttpRequest


def client_ip(request: HttpRequest) -> str:
    """Client address as seen by the server. `X-Forwarded-For` is deliberately ignored:
    any client could forge it and bypass the limit."""
    return request.META.get("REMOTE_ADDR", "") or "?"


@dataclass(frozen=True)
class Throttle:
    scope: str
    limit: int
    window: int  # seconds

    def _key(self, *parts: str) -> str:
        digest = hashlib.sha256("\x1f".join(p.casefold() for p in parts).encode()).hexdigest()[:32]
        return f"ytmovie-throttle:{self.scope}:{digest}"

    def retry_after(self, *parts: str) -> int:
        """Seconds to wait before the next attempt (0: allowed)."""
        state = cache.get(self._key(*parts))
        if not state or state["n"] < self.limit:
            return 0
        return max(0, int(state["t0"] + self.window - time.time()) + 1)

    def hit(self, *parts: str) -> None:
        """Record one attempt (failed login, request sent, etc.)."""
        key = self._key(*parts)
        now = time.time()
        state = cache.get(key)
        if not state or now - state["t0"] >= self.window:
            state = {"n": 0, "t0": now}
        state["n"] += 1
        cache.set(key, state, timeout=max(1, int(state["t0"] + self.window - now) + 1))

    def reset(self, *parts: str) -> None:
        cache.delete(self._key(*parts))


def wait_text(seconds: int) -> str:
    minutes = -(-seconds // 60)
    return "moins d'une minute" if minutes <= 1 else f"{minutes} minutes"


def login_keys(request, username):
    """Per username and address (protects an account), and per address alone (account scanning)."""
    window, limit, ip = (
        settings.YTMOVIE_LOGIN_LOCK_MINUTES * 60,
        settings.YTMOVIE_LOGIN_MAX_ATTEMPTS,
        client_ip(request),
    )
    return [
        (Throttle("login-user", limit, window), (str(username).strip(), ip)),
        (Throttle("login-ip", limit * 4, window), (ip,)),
    ]


def check(keys):
    if wait := max(t.retry_after(*parts) for t, parts in keys):
        raise AppError("too_many_requests", f"Trop de tentatives. Réessayez dans {wait_text(wait)}.", 429)
