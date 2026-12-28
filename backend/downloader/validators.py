"""Server-side validation of video URLs (YouTube and Facebook).

Only videos from the platforms declared in `core.platforms` are accepted. The given URL is never
passed to yt-dlp as is: the video identifier (or short-link token) is extracted and a canonical URL
is rebuilt. This rules out exotic schemes (file://), internal hosts (SSRF), credentials in the URL
and playlist parameters.

Common checks (type, length, scheme, credentials, port, host) are done once; then each platform has
its own parser, which knows its address formats.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable
from urllib.parse import SplitResult, parse_qs, urlsplit

from core import platforms

from .errors import AppError

MAX_URL_LENGTH = 2048


@dataclass(frozen=True)
class ParsedMediaUrl:
    video_id: str  # video identifier, or short-link token (resolved after analysis)
    canonical_url: str
    platform: str = platforms.DEFAULT


# Former name, still imported by the analysis service and the tests.
ParsedVideoUrl = ParsedMediaUrl


def _invalid(message: str, code: str = "invalid_url") -> AppError:
    return AppError(code, message, status=400)


def _playlist_error(label: str = "") -> AppError:
    what = f"Les playlists {label}".strip() + " ne sont pas prises en charge"
    return _invalid(f"{what} : indiquez l'URL d'une vidéo.", "playlist_unsupported")


# --------------------------------------------------------------------------
# YouTube
# --------------------------------------------------------------------------
YOUTUBE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
VIDEO_ID_RE = YOUTUBE_ID_RE  # former name
YOUTUBE_SHORT_HOSTS = frozenset({"youtu.be", "www.youtu.be"})
VIDEO_PATH_PREFIXES = frozenset({"shorts", "live", "embed", "v", "e"})
CHANNEL_PATH_PREFIXES = frozenset({"channel", "c", "user"})


def youtube_canonical_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


canonical_url = youtube_canonical_url  # former name


def _parse_youtube(host: str, parts: SplitResult) -> ParsedMediaUrl:
    segments = [s for s in parts.path.split("/") if s]
    query = parse_qs(parts.query)
    first = segments[0] if segments else ""

    if host in YOUTUBE_SHORT_HOSTS:
        candidate = first
    elif first == "watch":
        candidate = (query.get("v") or [""])[0]
    elif first in VIDEO_PATH_PREFIXES and len(segments) >= 2:
        candidate = segments[1]
    elif first == "playlist":
        raise _playlist_error()
    elif first.startswith("@") or first in CHANNEL_PATH_PREFIXES:
        raise _invalid(
            "Les chaînes ne sont pas prises en charge : indiquez l'URL d'une vidéo.",
            "channel_unsupported",
        )
    else:
        candidate = ""

    if not YOUTUBE_ID_RE.match(candidate):
        if "list" in query and not candidate:
            raise _playlist_error()
        raise _invalid("Aucune vidéo YouTube n'a été trouvée dans cette URL.")
    return ParsedMediaUrl(candidate, youtube_canonical_url(candidate), "youtube")


# --------------------------------------------------------------------------
# Facebook
# --------------------------------------------------------------------------
FACEBOOK_SHORT_HOSTS = frozenset({"fb.watch", "www.fb.watch"})
FB_VIDEO_ID_RE = re.compile(r"^\d{6,25}$")
FB_POST_ID_RE = re.compile(r"^(?:pfbid[A-Za-z0-9]{10,}|\d{6,25})$")
FB_NAME_RE = re.compile(r"^(?!\.+$)[A-Za-z0-9._-]{1,100}$")  # page, profile or group (never "..")
FB_TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{4,64}$")  # short link (fb.watch, /share/...)
FB_SHARE_KINDS = frozenset({"v", "r", "p"})  # video, reel, post
FB_STORY_PAGES = frozenset({"permalink.php", "story.php"})
FB_VIDEO_PAGES = frozenset({"video.php"})
FB_BASE = "https://www.facebook.com"

FB_NOT_A_VIDEO = (
    "Cette adresse Facebook ne désigne pas une vidéo précise (page, profil, groupe, liste de "
    "vidéos ou publication). Ouvrez la vidéo, puis copiez son lien : menu « Partager » puis "
    "« Copier le lien »."
)


def _fb_watch_url(video_id: str) -> ParsedMediaUrl:
    return ParsedMediaUrl(video_id, f"{FB_BASE}/watch/?v={video_id}", "facebook")


def _first(query: dict[str, list[str]], *names: str) -> str:
    for name in names:
        value = (query.get(name) or [""])[0]
        if value:
            return value
    return ""


def _parse_facebook_short(parts: SplitResult) -> ParsedMediaUrl:
    segments = [s for s in parts.path.split("/") if s]
    if len(segments) != 1 or not FB_TOKEN_RE.match(segments[0]):
        raise _invalid("Ce lien fb.watch est incomplet : copiez-le en entier.")
    token = segments[0]
    return ParsedMediaUrl(token, f"https://fb.watch/{token}/", "facebook")


def _parse_facebook(host: str, parts: SplitResult) -> ParsedMediaUrl:
    if host in FACEBOOK_SHORT_HOSTS:
        return _parse_facebook_short(parts)

    segments = [s for s in parts.path.split("/") if s]
    query = parse_qs(parts.query)
    if not segments:
        raise _invalid(FB_NOT_A_VIDEO, "not_a_video")
    first = segments[0].lower()

    # facebook.com/watch/?v=ID  and  facebook.com/watch/live/?v=ID
    if first == "watch" and (len(segments) == 1 or segments[1:] == ["live"]):
        video_id = _first(query, "v")
        if FB_VIDEO_ID_RE.match(video_id):
            return _fb_watch_url(video_id)
        raise _invalid(FB_NOT_A_VIDEO, "not_a_video")

    # facebook.com/reel/ID
    if first == "reel":
        if len(segments) >= 2 and FB_VIDEO_ID_RE.match(segments[1]):
            return ParsedMediaUrl(segments[1], f"{FB_BASE}/reel/{segments[1]}", "facebook")
        raise _invalid(FB_NOT_A_VIDEO, "not_a_video")

    # facebook.com/share/v/TOKEN, /share/r/TOKEN, /share/p/TOKEN, /share/TOKEN ("Share" links)
    if first == "share":
        rest = segments[1:]
        if len(rest) == 2 and rest[0] in FB_SHARE_KINDS and FB_TOKEN_RE.match(rest[1]):
            return ParsedMediaUrl(rest[1], f"{FB_BASE}/share/{rest[0]}/{rest[1]}/", "facebook")
        if len(rest) == 1 and FB_TOKEN_RE.match(rest[0]):
            return ParsedMediaUrl(rest[0], f"{FB_BASE}/share/{rest[0]}/", "facebook")
        raise _invalid(FB_NOT_A_VIDEO, "not_a_video")

    # facebook.com/video.php?v=ID  and  facebook.com/video/video.php?v=ID
    if first in FB_VIDEO_PAGES or (first == "video" and segments[1:] == ["video.php"]):
        video_id = _first(query, "v", "video_id")
        if FB_VIDEO_ID_RE.match(video_id):
            return _fb_watch_url(video_id)
        raise _invalid(FB_NOT_A_VIDEO, "not_a_video")

    # facebook.com/permalink.php?story_fbid=ID&id=PAGE  and  story.php
    if first in FB_STORY_PAGES:
        story = _first(query, "story_fbid")
        page = _first(query, "id")
        if not FB_POST_ID_RE.match(story):
            raise _invalid(FB_NOT_A_VIDEO, "not_a_video")
        extra = f"&id={page}" if FB_VIDEO_ID_RE.match(page) else ""
        return ParsedMediaUrl(story, f"{FB_BASE}/{first}?story_fbid={story}{extra}", "facebook")

    # facebook.com/groups/GROUP/permalink/ID  and  /groups/GROUP/posts/ID
    if first == "groups":
        if len(segments) >= 4 and segments[2] in ("permalink", "posts") and FB_NAME_RE.match(segments[1]):
            post_id = segments[-1]
            if FB_POST_ID_RE.match(post_id):
                return ParsedMediaUrl(post_id, f"{FB_BASE}/groups/{segments[1]}/{segments[2]}/{post_id}/", "facebook")
        raise _invalid(FB_NOT_A_VIDEO, "not_a_video")

    if first == "media":  # facebook.com/media/set/?set=... : album
        raise _playlist_error("Facebook")
    if first in ("photo", "photo.php", "photos") or (len(segments) >= 2 and segments[1].lower() == "photos"):
        raise _invalid(
            "Les photos Facebook ne sont pas prises en charge : indiquez le lien d'une vidéo.",
            "photo_unsupported",
        )

    # facebook.com/PAGE/videos/ID  and  facebook.com/PAGE/videos/TITLE/ID
    if len(segments) >= 2 and segments[1].lower() == "videos":
        if len(segments) in (3, 4) and FB_NAME_RE.match(segments[0]) and FB_VIDEO_ID_RE.match(segments[-1]):
            return _fb_watch_url(segments[-1])
        raise _invalid(FB_NOT_A_VIDEO, "not_a_video")

    # facebook.com/PAGE/posts/ID  (post that may contain a video)
    if len(segments) == 3 and segments[1].lower() == "posts":
        if FB_NAME_RE.match(segments[0]) and FB_POST_ID_RE.match(segments[2]):
            return ParsedMediaUrl(segments[2], f"{FB_BASE}/{segments[0]}/posts/{segments[2]}", "facebook")

    raise _invalid(FB_NOT_A_VIDEO, "not_a_video")


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------
_PARSERS: dict[str, Callable[[str, SplitResult], ParsedMediaUrl]] = {
    "youtube": _parse_youtube,
    "facebook": _parse_facebook,
}


def _unsupported_host(host: str) -> AppError:
    family = platforms.family_of(host)
    if family is not None:  # a platform address, but not an accepted format
        return _invalid(
            f"Cette adresse {family.label} n'est pas prise en charge ({host}). Utilisez le lien "
            f"direct de la vidéo ({', '.join(family.display_hosts)}).",
            "unsupported_host",
        )
    return _invalid(f"Seules les URL {platforms.accepted_text()} sont acceptées.", "unsupported_host")


def parse_media_url(raw: object) -> ParsedMediaUrl:
    """Validate a YouTube or Facebook URL; return the platform, identifier and canonical URL."""
    names = platforms.names()
    if not isinstance(raw, str):
        raise _invalid(f"Indiquez l'URL d'une vidéo {names}.")
    value = raw.strip()
    if not value:
        raise _invalid(f"Collez l'URL d'une vidéo {names}.")
    if len(value) > MAX_URL_LENGTH:
        raise _invalid("L'URL est trop longue.")
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise _invalid("L'URL contient des caractères non valides.")

    if "://" not in value:  # tolerate "youtu.be/xxxx" or "fb.watch/xxxx" pasted without a scheme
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
    platform = platforms.by_host(host)
    if platform is None:
        raise _unsupported_host(host)
    return _PARSERS[platform.key](host, parts)


def parse_youtube_url(raw: object) -> ParsedMediaUrl:
    """Like `parse_media_url`, but accept YouTube only."""
    parsed = parse_media_url(raw)
    if parsed.platform != "youtube":
        raise _invalid("Seules les URL YouTube sont acceptées (youtube.com ou youtu.be).", "unsupported_host")
    return parsed
