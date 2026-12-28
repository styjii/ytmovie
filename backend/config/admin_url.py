"""Adresse de l'administration Django : valeur par défaut et contrôle de `DJANGO_ADMIN_URL`.

Masquer l'adresse réduit le bruit des robots, sans remplacer l'authentification, les permissions
ni la protection CSRF.
"""

import re

from django.core.exceptions import ImproperlyConfigured

DEFAULT_ADMIN_URL = "coulisses-7f3k9q/"

_FORBIDDEN = {"admin", "administrator", "administration", "dashboard"}
# Préfixes déjà utilisés par l'application.
_RESERVED = {"accounts", "api", "downloads", "settings", "static", "waitlist"}
_SEGMENT = re.compile(r"[A-Za-z0-9_-]+")


def clean_admin_url(raw: str) -> str:
    """Forme « chemin/ » (sans « / » initial). Vide : valeur par défaut."""
    path = raw.strip().strip("/")

    if not path:
        return DEFAULT_ADMIN_URL
    segments = path.split("/")
    
    if not all(_SEGMENT.fullmatch(segment) for segment in segments):
        raise ImproperlyConfigured(
            "DJANGO_ADMIN_URL n'accepte que des lettres, chiffres, « - », « _ » et « / » entre deux segments."
        )
    
    if segments[0].lower() in _RESERVED or any(s.lower() in _FORBIDDEN for s in segments):
        raise ImproperlyConfigured(
            f"DJANGO_ADMIN_URL={raw!r} est trop prévisible ou déjà utilisé par l'application."
        )
    
    return f"{path}/"
