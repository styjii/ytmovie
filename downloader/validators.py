"""Validation côté serveur des URL YouTube.

Seules les vidéos YouTube sont acceptées. L'URL fournie n'est jamais transmise à
yt-dlp telle quelle : on en extrait l'identifiant de la vidéo puis on reconstruit
une URL canonique. Cela écarte les schémas exotiques (file://), les hôtes
internes (SSRF), les identifiants dans l'URL et les paramètres de playlist.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlsplit

from .errors import AppError

MAX_URL_LENGTH = 2048
VIDEO_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")

YOUTUBE_HOSTS = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "youtube-nocookie.com",
        "www.youtube-nocookie.com",
    }
)
SHORT_HOSTS = frozenset({"youtu.be", "www.youtu.be"})
VIDEO_PATH_PREFIXES = frozenset({"shorts", "live", "embed", "v", "e"})
CHANNEL_PATH_PREFIXES = frozenset({"channel", "c", "user"})


@dataclass(frozen=True)
class ParsedVideoUrl:
    video_id: str
    canonical_url: str


def _invalid(message: str, code: str = "invalid_url") -> AppError:
    return AppError(code, message, status=400)


def canonical_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def parse_youtube_url(raw: object) -> ParsedVideoUrl:
    """Valide une URL YouTube et renvoie l'identifiant de la vidéo et l'URL canonique."""
    if not isinstance(raw, str):
        raise _invalid("Indiquez l'URL d'une vidéo YouTube.")
    value = raw.strip()
    if not value:
        raise _invalid("Collez l'URL d'une vidéo YouTube.")
    if len(value) > MAX_URL_LENGTH:
        raise _invalid("L'URL est trop longue.")
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise _invalid("L'URL contient des caractères non valides.")

    if "://" not in value:  # tolère « youtu.be/xxxx » collé sans schéma
        value = "https://" + value
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise _invalid("Cette URL n'est pas valide.") from None

    if parts.scheme not in ("http", "https"):
        raise _invalid("Seules les adresses http et https sont acceptées.")
    if parts.username is not None or parts.password is not None:
        raise _invalid("Les identifiants dans l'URL ne sont pas acceptés.")
    if port not in (None, 80, 443):
        raise _invalid("Les ports personnalisés ne sont pas acceptés.")

    host = (parts.hostname or "").lower().rstrip(".")
    if host not in YOUTUBE_HOSTS and host not in SHORT_HOSTS:
        raise _invalid(
            "Seules les URL YouTube sont acceptées (youtube.com ou youtu.be).",
            "unsupported_host",
        )

    segments = [s for s in parts.path.split("/") if s]
    query = parse_qs(parts.query)
    first = segments[0] if segments else ""

    if host in SHORT_HOSTS:
        candidate = first
    elif first == "watch":
        candidate = (query.get("v") or [""])[0]
    elif first in VIDEO_PATH_PREFIXES and len(segments) >= 2:
        candidate = segments[1]
    elif first == "playlist":
        raise _invalid(
            "Les playlists ne sont pas prises en charge : indiquez l'URL d'une vidéo.",
            "playlist_unsupported",
        )
    elif first.startswith("@") or first in CHANNEL_PATH_PREFIXES:
        raise _invalid(
            "Les chaînes ne sont pas prises en charge : indiquez l'URL d'une vidéo.",
            "channel_unsupported",
        )
    else:
        candidate = ""

    if not VIDEO_ID_RE.match(candidate):
        if "list" in query and not candidate:
            raise _invalid(
                "Les playlists ne sont pas prises en charge : indiquez l'URL d'une vidéo.",
                "playlist_unsupported",
            )
        raise _invalid("Aucune vidéo YouTube n'a été trouvée dans cette URL.")
    return ParsedVideoUrl(video_id=candidate, canonical_url=canonical_url(candidate))
