"""Plateformes prises en charge (YouTube, Facebook) : la seule liste du projet.

Ce module ne dépend ni de Django ni de yt-dlp : la CLI (`ytmovie.py`), la validation
des URL, l'analyse, les messages d'erreur, la gestion des cookies, le CSP des miniatures
et l'interface web s'appuient tous dessus. Pour ajouter un site que yt-dlp sait lire,
on ajoute une entrée à `PLATFORMS` (et son analyseur d'URL dans `downloader/validators.py`).
"""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit


@dataclass(frozen=True)
class Platform:
    key: str
    label: str
    # Hôtes acceptés tels quels dans une URL collée par l'utilisateur (comparaison exacte).
    hosts: frozenset[str]
    # Famille de domaines du site : sert seulement à reconnaître « c'est bien une adresse de
    # cette plateforme, mais d'un type qu'on ne sait pas traiter » pour donner un message précis.
    domains: tuple[str, ...]
    # Domaines dont on conserve les cookies, et noms des cookies qui prouvent une session ouverte.
    cookie_domains: tuple[str, ...]
    login_cookies: frozenset[str]
    # Domaines autorisés pour les miniatures (analyse + Content Security Policy).
    thumbnail_domains: tuple[str, ...]
    # Options yt-dlp propres à la plateforme.
    pacing_args: tuple[str, ...]  # pauses entre requêtes (limites de débit du site)
    analysis_args: tuple[str, ...]  # ajoutées à l'analyse (extract_info sans téléchargement)
    # Facebook annonce parfois des fichiers « tout-en-un » sans codec : on les propose quand même.
    muxed_without_codec: bool
    # Profil MP4 (H.264 + AAC) toujours proposé, et fichier vérifié puis converti après le
    # téléchargement si nécessaire. YouTube fournit nativement H.264/AAC : inutile (et sans risque
    # de régression) de le vérifier ; passer à True pour l'activer aussi.
    ensure_mp4: bool
    example_url: str
    site: str  # nom de domaine à citer à l'utilisateur (cookies à exporter sur ce site)
    display_hosts: tuple[str, ...]  # adresses citées dans les messages (« youtube.com, youtu.be »)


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
            "SID", "HSID", "SSID", "APISID", "SAPISID", "LOGIN_INFO",
            "__Secure-1PSID", "__Secure-3PSID", "__Secure-1PAPISID", "__Secure-3PAPISID",
        }
    ),
    thumbnail_domains=("ytimg.com", "ggpht.com"),
    # Valeurs historiques de la CLI : ne pas les modifier sans raison.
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
    # Les mêmes deux cookies que ceux dont yt-dlp vérifie la présence (session connectée).
    login_cookies=frozenset({"c_user", "xs"}),
    thumbnail_domains=("fbcdn.net", "fbsbx.com"),
    pacing_args=("--sleep-requests", "1"),
    # Une publication avec plusieurs vidéos est une « playlist » pour yt-dlp : on ne résout pas
    # chaque entrée (lent), il suffit de la reconnaître pour demander le lien d'une seule vidéo.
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
    """Plateforme d'une clé ; YouTube (comportement historique) si la clé est vide ou inconnue."""
    return PLATFORMS.get(key or DEFAULT, YOUTUBE)


def names() -> str:
    """« YouTube ou Facebook » : pour les messages destinés à l'utilisateur."""
    return " ou ".join(p.label for p in PLATFORMS.values())


def accepted_text() -> str:
    """« YouTube (youtube.com, youtu.be) et Facebook (facebook.com, fb.watch) »."""
    return " et ".join(f"{p.label} ({', '.join(p.display_hosts)})" for p in PLATFORMS.values())


def _matches(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def hostname(value: str) -> str:
    """Nom d'hôte en minuscules d'une URL collée (le schéma peut manquer) ; vide si illisible."""
    value = (value or "").strip()
    if "://" not in value:
        value = "https://" + value
    try:
        return (urlsplit(value).hostname or "").lower().rstrip(".")
    except ValueError:
        return ""


def by_host(host: str) -> Platform | None:
    """Plateforme dont `host` est un des hôtes acceptés (comparaison exacte)."""
    host = host.lower().rstrip(".")
    return next((p for p in PLATFORMS.values() if host in p.hosts), None)


def family_of(host: str) -> Platform | None:
    """Plateforme à laquelle appartient ce domaine, même pour une adresse qu'on ne traite pas."""
    host = host.lower().rstrip(".")
    return next((p for p in PLATFORMS.values() if any(_matches(host, d) for d in p.domains)), None)


def detect(url: str) -> Platform | None:
    """Plateforme d'une URL d'après son hôte, ou None si elle n'est pas prise en charge."""
    return by_host(hostname(url))


def cookie_domains() -> tuple[str, ...]:
    return tuple(dict.fromkeys(d for p in PLATFORMS.values() for d in p.cookie_domains))


def login_cookie_names() -> frozenset[str]:
    return frozenset(n for p in PLATFORMS.values() for n in p.login_cookies)


def thumbnail_domains() -> tuple[str, ...]:
    return tuple(dict.fromkeys(d for p in PLATFORMS.values() for d in p.thumbnail_domains))


def covers_domains(platform: Platform, domains: list[str] | tuple[str, ...]) -> bool:
    """Vrai si l'un de ces domaines de cookies appartient à la plateforme."""
    return any(_matches(d.lstrip(".").lower(), c) for d in domains for c in platform.cookie_domains)


def public_list() -> list[dict[str, object]]:
    """Description sans donnée sensible, transmise à l'interface (détection au fil de la saisie)."""
    return [
        {"key": p.key, "label": p.label, "hosts": sorted(p.hosts), "example": p.example_url}
        for p in PLATFORMS.values()
    ]
