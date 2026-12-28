"""Django admin address: default value and validation of `DJANGO_ADMIN_URL`.

Hiding the address reduces bot noise; it does not replace authentication, permissions
or CSRF protection.
"""

import re

from django.core.exceptions import ImproperlyConfigured

DEFAULT_ADMIN_URL = "coulisses-7f3k9q/"

_FORBIDDEN = {"admin", "administrator", "administration", "dashboard"}
# Prefixes already used by the application.
_RESERVED = {"accounts", "api", "downloads", "settings", "static", "waitlist"}
_SEGMENT = re.compile(r"[A-Za-z0-9_-]+")


def clean_admin_url(raw: str) -> str:
    """Return the "path/" form (no leading "/"). Empty input gives the default."""
    path = raw.strip().strip("/")

    if not path:
        return DEFAULT_ADMIN_URL
    segments = path.split("/")

    if not all(_SEGMENT.fullmatch(segment) for segment in segments):
        raise ImproperlyConfigured(
            "DJANGO_ADMIN_URL n'accepte que des lettres, chiffres, « - », « _ » et « / » entre deux segments."
        )

    if segments[0].lower() in _RESERVED or any(s.lower() in _FORBIDDEN for s in segments):
        raise ImproperlyConfigured(f"DJANGO_ADMIN_URL={raw!r} est trop prévisible ou déjà utilisé par l'application.")

    return f"{path}/"
