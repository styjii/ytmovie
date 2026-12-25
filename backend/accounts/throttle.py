"""Limitation des tentatives (connexion, inscription, demande de réinitialisation).

Un compteur par clé (compte visé + adresse du client), stocké dans le cache de Django : après
`limit` tentatives dans la fenêtre `window`, la clé est bloquée jusqu'à la fin de la fenêtre. Les
clés sont hachées : ni identifiant ni adresse IP en clair dans le cache.

Prévu pour un seul processus serveur, comme le reste de l'application (cache en mémoire locale) ;
avec plusieurs processus, configurez un cache partagé (CACHES) pour que le compteur soit commun.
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
    """Adresse du client telle que la voit le serveur. `X-Forwarded-For` n'est volontairement pas lu :
    n'importe quel client pourrait l'écrire et contourner la limite."""
    return request.META.get("REMOTE_ADDR", "") or "?"


@dataclass(frozen=True)
class Throttle:
    scope: str
    limit: int
    window: int  # secondes

    def _key(self, *parts: str) -> str:
        digest = hashlib.sha256("\x1f".join(p.casefold() for p in parts).encode()).hexdigest()[:32]
        return f"ytmovie-throttle:{self.scope}:{digest}"

    def retry_after(self, *parts: str) -> int:
        """Secondes à attendre avant une nouvelle tentative (0 : autorisé)."""
        state = cache.get(self._key(*parts))
        if not state or state["n"] < self.limit:
            return 0
        return max(0, int(state["t0"] + self.window - time.time()) + 1)

    def hit(self, *parts: str) -> None:
        """Compte une tentative (échec de connexion, demande envoyée…)."""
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
    """Par identifiant + adresse (protège un compte), et par adresse seule (balayage de comptes)."""
    window, limit, ip = settings.YTMOVIE_LOGIN_LOCK_MINUTES * 60, settings.YTMOVIE_LOGIN_MAX_ATTEMPTS, client_ip(request)
    return [(Throttle("login-user", limit, window), (str(username).strip(), ip)),
            (Throttle("login-ip", limit * 4, window), (ip,))]


def check(keys):
    if wait := max(t.retry_after(*parts) for t, parts in keys):
        raise AppError("too_many_requests", f"Trop de tentatives. Réessayez dans {wait_text(wait)}.", 429)
