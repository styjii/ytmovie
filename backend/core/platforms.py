"""Supported platforms (YouTube, Facebook): the only list of the project.

No dependency on Django or yt-dlp: the CLI, URL validation, analysis, error messages, cookie
management, thumbnail filtering and web UI all rely on it. To add a site yt-dlp can read, add an
entry to `PLATFORMS` (and its URL parser in `downloader/validators.py`).
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Platform:
    key: str
    label: str
    # Hosts accepted as is in a URL pasted by the user (exact match).
    hosts: frozenset[str]
    # Domain family of the site: only used to recognise "an address of this platform, but of a
    # type we cannot handle", to give a precise message.
    domains: tuple[str, ...]
    # Domains whose cookies are kept, and names of the cookies proving an open session.
    cookie_domains: tuple[str, ...]
    login_cookies: frozenset[str]
    # Domains allowed for thumbnails.
    thumbnail_domains: tuple[str, ...]
    # Platform-specific yt-dlp options.
    pacing_args: tuple[str, ...]  # pauses between requests (site rate limits)
    analysis_args: tuple[str, ...]  # added to the analysis (extract_info without download)
    # Facebook sometimes announces "all-in-one" files without codec: offer them anyway.
    muxed_without_codec: bool
    # MP4 (H.264 + AAC) profile always offered, and file checked then converted after download if
    # needed. YouTube provides H.264/AAC natively, so it is not checked; set True to enable it.
    ensure_mp4: bool
    example_url: str
    site: str  # domain name to quote to the user (cookies to export from this site)
    display_hosts: tuple[str, ...]  # addresses quoted in messages ("youtube.com, youtu.be")


YOUTUBE = Platform(
    key="youtube",
    label="YouTube",
    hosts=frozenset(
        {
            "youtube.com",
            "www.youtube.com",
            "m.youtube.com",
            "music.youtube.com",
            "youtube-nocookie.com",
            "www.youtube-nocookie.com",
            "youtu.be",
            "www.youtu.be",
        }
    ),
    domains=("youtube.com", "youtube-nocookie.com", "youtu.be"),
    cookie_domains=("youtube.com", "youtube-nocookie.com", "google.com", "googlevideo.com"),
    login_cookies=frozenset(
        {
            "SID",
            "HSID",
            "SSID",
            "APISID",
            "SAPISID",
            "LOGIN_INFO",
            "__Secure-1PSID",
            "__Secure-3PSID",
            "__Secure-1PAPISID",
            "__Secure-3PAPISID",
        }
    ),
    thumbnail_domains=("ytimg.com", "ggpht.com"),
    # Historical CLI values: do not change without reason.
    pacing_args=("--sleep-requests", "2", "--sleep-subtitles", "5"),
    analysis_args=(),
    muxed_without_codec=False,
    ensure_mp4=False,
    example_url="https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    site="youtube.com",
    display_hosts=("youtube.com", "youtu.be"),
)

FACEBOOK = Platform(
    key="facebook",
    label="Facebook",
    hosts=frozenset(
        {
            "facebook.com",
            "www.facebook.com",
            "m.facebook.com",
            "web.facebook.com",
            "mbasic.facebook.com",
            "touch.facebook.com",
            "mobile.facebook.com",
            "fb.watch",
            "www.fb.watch",
        }
    ),
    domains=("facebook.com", "fb.watch", "fb.com", "fb.me"),
    cookie_domains=("facebook.com",),
    # The same two cookies whose presence yt-dlp checks (signed-in session).
    login_cookies=frozenset({"c_user", "xs"}),
    thumbnail_domains=("fbcdn.net", "fbsbx.com"),
    pacing_args=("--sleep-requests", "1"),
    # A post with several videos is a "playlist" for yt-dlp: entries are not resolved (slow),
    # recognising it is enough to ask for the link of a single video.
    analysis_args=("--flat-playlist",),
    muxed_without_codec=True,
    ensure_mp4=True,
    example_url="https://www.facebook.com/watch/?v=1234567890123456",
    site="facebook.com",
    display_hosts=("facebook.com", "fb.watch"),
)

PLATFORMS: dict[str, Platform] = {p.key: p for p in (YOUTUBE, FACEBOOK)}
DEFAULT = YOUTUBE.key


def get(key: str | None) -> Platform:
    """Platform of a key; YouTube (historical behaviour) if the key is empty or unknown."""
    return PLATFORMS.get(key or DEFAULT, YOUTUBE)


def names() -> str:
    """ "YouTube ou Facebook": for user-facing messages."""
    return " ou ".join(p.label for p in PLATFORMS.values())


def accepted_text() -> str:
    """ "YouTube (youtube.com, youtu.be) et Facebook (facebook.com, fb.watch)"."""
    return " et ".join(f"{p.label} ({', '.join(p.display_hosts)})" for p in PLATFORMS.values())


def _matches(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def hostname(value: str) -> str:
    """Lowercase host name of a pasted URL (the scheme may be missing); empty if unreadable."""
    value = (value or "").strip()
    if "://" not in value:
        value = "https://" + value
    try:
        return (urlsplit(value).hostname or "").lower().rstrip(".")
    except ValueError:
        return ""


def by_host(host: str) -> Platform | None:
    """Platform for which `host` is an accepted host (exact match)."""
    host = host.lower().rstrip(".")
    return next((p for p in PLATFORMS.values() if host in p.hosts), None)


def family_of(host: str) -> Platform | None:
    """Platform owning this domain, even for an address that is not handled."""
    host = host.lower().rstrip(".")
    return next((p for p in PLATFORMS.values() if any(_matches(host, d) for d in p.domains)), None)


def detect(url: str) -> Platform | None:
    """Platform of a URL from its host, or None if unsupported."""
    return by_host(hostname(url))


def cookie_domains() -> tuple[str, ...]:
    return tuple(dict.fromkeys(d for p in PLATFORMS.values() for d in p.cookie_domains))


def login_cookie_names() -> frozenset[str]:
    return frozenset(n for p in PLATFORMS.values() for n in p.login_cookies)


def covers_domains(platform: Platform, domains: list[str] | tuple[str, ...]) -> bool:
    """True if one of these cookie domains belongs to the platform."""
    return any(_matches(d.lstrip(".").lower(), c) for d in domains for c in platform.cookie_domains)


def public_list() -> list[dict[str, object]]:
    """Description without sensitive data, sent to the web UI (detection while typing)."""
    return [
        {"key": p.key, "label": p.label, "hosts": sorted(p.hosts), "example": p.example_url} for p in PLATFORMS.values()
    ]
