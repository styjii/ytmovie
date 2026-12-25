"""Analyse d'une vidéo : extraction des métadonnées puis description des options.

`extract_video_info` interroge la plateforme (YouTube, Facebook) sans rien télécharger
(`extract_info`).
`build_analysis` transforme la réponse de yt-dlp en une description des seules
options réellement disponibles ; c'est aussi la référence qui sert à valider le
choix de l'utilisateur au moment de confirmer le téléchargement.
"""

from __future__ import annotations

import copy
import datetime as dt
import re
from typing import Any, cast
from urllib.parse import urlsplit

from django.conf import settings

from core import platforms
from core.command import QUALITIES
from core.formats import PROFILES, audio_languages, subtitle_languages

from ..errors import AppError, classify_exception, clean_message
from ..validators import ParsedVideoUrl
from . import info_cache
from .ytdlp import build_ydl_opts

VIDEO_FAMILIES = {
    "avc1": "h264",
    "vp9": "vp9",
    "vp09": "vp9",
    "av01": "av1",
    "hev1": "h265",
    "hvc1": "h265",
}
AUDIO_FAMILIES = {"mp4a": "aac", "opus": "opus"}
FAMILY_LABELS = {"h264": "H.264", "vp9": "VP9", "av1": "AV1", "aac": "AAC", "opus": "Opus"}
# Profil de la CLI -> (famille vidéo, famille audio) ; « auto » accepte tout.
CONTAINER_NAMES = {"mp4": "MP4", "webm": "WebM", "mkv": "MKV"}
PROFILE_FAMILIES = {
    "mp4": ("h264", "aac"),
    "webm": ("vp9", "opus"),
    "mkv": ("av1", "opus"),
}
VIDEO_ID_SAFE_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
# Remarques propres à une plateforme, affichées avec l'analyse.
PLATFORM_NOTES = {
    "facebook": [
        "Facebook ne précise pas toujours la langue des sous-titres ni des pistes audio : "
        "celles indiquées sont celles que yt-dlp a pu lire.",
        "Le fichier est vérifié après le téléchargement : s'il n'est pas en MP4 (H.264 + AAC), "
        "il est converti pour être lisible sur tous les appareils.",
    ],
}
CONVERSION_NOTE = (
    "Cette vidéo n'est pas fournie en H.264 + AAC : elle sera convertie en MP4 après le "
    "téléchargement, ce qui allonge l'opération."
)
UNSUPPORTED_LIVE_STATUSES = {"is_live", "is_upcoming", "post_live"}
DEFAULT_MAX_HEIGHT = int(QUALITIES[1])  # défaut de la CLI : 480


def extract_video_info(url: str) -> dict[str, Any]:
    """Interroge la plateforme de l'URL avec yt-dlp (`extract_info`, sans téléchargement).

    L'URL est l'URL canonique reconstruite par `validators` : la plateforme s'en déduit."""
    import yt_dlp

    from . import cookies

    site = platforms.get(getattr(platforms.detect(url), "key", None))

    def run(source) -> dict[str, Any]:
        opts, _logger = build_ydl_opts(["--no-playlist", "--skip-download", *site.analysis_args], source)
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
            if not info:
                raise AppError("analysis_failed", f"{site.label} n'a renvoyé aucune information.", 502)
            return cast("dict[str, Any]", ydl.sanitize_info(info))

    try:
        info = cookies.run_with_cookies(run, platform=site.key)
    except AppError:
        raise
    except Exception as exc:  # yt-dlp, réseau, plantage d'un extracteur…
        raise classify_exception(exc, site.key) from None
    if settings.YTMOVIE_REUSE_ANALYSIS:
        # Le téléchargement qui suivra n'aura pas à refaire cette extraction (voir info_cache).
        info_cache.remember(site.key, info.get("id"), copy.deepcopy(info))
    return info


def _int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


def _family(codec: str | None, table: dict[str, str]) -> str | None:
    if not codec or codec == "none":
        return None
    return table.get(codec.split(".")[0].lower(), "other")


def _size(fmt: dict[str, Any]) -> int | None:
    return _int(fmt.get("filesize")) or _int(fmt.get("filesize_approx"))


def _resolution(fmt: dict[str, Any]) -> int:
    """Petit côté de l'image : 1080 pour 1920×1080 comme pour une vidéo verticale 1080×1920."""
    height, width = fmt["height"], _int(fmt.get("width"))
    return min(width, height) if width else height


def _safe_thumbnail(info: dict[str, Any], video_id: str, site: platforms.Platform) -> str:
    """Miniature de la plateforme (https, domaine connu) ; sinon celle que YouTube permet de déduire."""
    candidates = [info.get("thumbnail")]
    thumbs = [t for t in info.get("thumbnails") or [] if isinstance(t, dict)]
    thumbs.sort(key=lambda t: (_int(t.get("width")) or 0), reverse=True)
    candidates += [t.get("url") for t in thumbs]
    for candidate in candidates:
        if not isinstance(candidate, str):
            continue
        parts = urlsplit(candidate)
        host = (parts.hostname or "").lower()
        if parts.scheme == "https" and any(
            host == s or host.endswith("." + s) for s in site.thumbnail_domains
        ):
            return candidate
    # Seul YouTube a une miniature prévisible ; ailleurs, l'interface n'affiche aucune image.
    return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg" if site.key == "youtube" else ""


def _video_id(info: dict[str, Any], parsed: ParsedVideoUrl, site: platforms.Platform) -> str:
    """Identifiant retenu. Un lien court ou de partage Facebook ne contient pas l'identifiant réel :
    on prend celui que yt-dlp a lu, car c'est lui qui nomme les fichiers (« Titre [ID].ext »)."""
    if site.key == "youtube":
        return parsed.video_id
    found = str(info.get("id") or "")
    return found if VIDEO_ID_SAFE_RE.match(found) else parsed.video_id


def _is_video_format(fmt: dict[str, Any], site: platforms.Platform) -> bool:
    """Format qui porte une image. Facebook annonce parfois un fichier « tout-en-un » sans codec
    (vcodec absent) : yt-dlp le sélectionne comme vidéo, on le propose donc aussi."""
    vcodec = fmt.get("vcodec")
    if vcodec == "none" or not _int(fmt.get("height")):
        return False
    return vcodec is not None or (site.muxed_without_codec and fmt.get("acodec") != "none")


def _upload_date(value: Any) -> str | None:
    try:
        return dt.datetime.strptime(str(value), "%Y%m%d").date().isoformat()
    except ValueError:
        return None


def _language_entries(codes: list[str], source: dict[str, Any]) -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    for code in codes:
        tracks = source.get(code)
        name = tracks[0].get("name") if tracks and isinstance(tracks[0], dict) else None
        entries.append({"code": code, "name": clean_message(name)[:60] if name else None})
    return entries


def _default_resolution(values: list[int]) -> int:
    below = [v for v in values if v <= DEFAULT_MAX_HEIGHT]
    return max(below) if below else min(values)


def _resolutions(
    videos: list[dict[str, Any]], audio_size: int | None
) -> list[dict[str, Any]]:
    """Une entrée par résolution disponible : étiquette, plafond de hauteur, taille estimée."""
    groups: dict[int, list[dict[str, Any]]] = {}
    for fmt in videos:
        groups.setdefault(_resolution(fmt), []).append(fmt)
    result = []
    for res in sorted(groups):
        group = groups[res]
        video_only = [f for f in group if f.get("acodec") in (None, "none")]
        if video_only:
            sizes = [s for s in map(_size, video_only) if s]
            size = (max(sizes) + (audio_size or 0)) if sizes else None
        else:  # formats « tout-en-un » : l'audio est déjà inclus
            sizes = [s for s in map(_size, group) if s]
            size = max(sizes) if sizes else None
        fps_values = [f for f in (_int(g.get("fps")) for g in group) if f]
        result.append(
            {
                "value": str(res),
                "label": f"{res}p",
                "cap": max(f["height"] for f in group),
                "fps": max(fps_values) if fps_values else None,
                "size": size,
            }
        )
    return result


def build_analysis(info: dict[str, Any], parsed: ParsedVideoUrl) -> dict[str, Any]:
    """Décrit la vidéo et les options disponibles. Lève AppError si elle n'est pas téléchargeable."""
    site = platforms.get(parsed.platform)
    if info.get("_type") == "playlist":
        raise AppError(
            "playlist_unsupported",
            "Les playlists ne sont pas prises en charge : indiquez l'URL d'une vidéo."
            if site.key == "youtube"
            else f"Cette adresse {site.label} désigne plusieurs vidéos (publication, album ou liste) : "
            "ouvrez celle que vous voulez et copiez son lien.",
        )
    if info.get("is_live") or info.get("live_status") in UNSUPPORTED_LIVE_STATUSES:
        raise AppError(
            "live_unsupported",
            "Les directs et les premières à venir ne sont pas pris en charge.",
            status=422,
        )

    formats = [f for f in info.get("formats") or [] if isinstance(f, dict) and not f.get("has_drm")]
    videos = [f for f in formats if _is_video_format(f, site)]
    audios = [
        f
        for f in formats
        if f.get("acodec") not in (None, "none") and f.get("vcodec") in (None, "none")
    ]
    if not videos:
        raise AppError(
            "no_video_format",
            "Aucun format vidéo téléchargeable n'a été trouvé pour cette vidéo.",
            status=422,
        )

    video_families = {_family(f.get("vcodec"), VIDEO_FAMILIES) for f in videos}
    audio_families = {_family(f.get("acodec"), AUDIO_FAMILIES) for f in formats}

    def best_audio_size(family: str | None) -> int | None:
        sizes = [
            s
            for f in audios
            if family is None or _family(f.get("acodec"), AUDIO_FAMILIES) == family
            if (s := _size(f))
        ]
        return max(sizes) if sizes else None

    profiles = []
    converted = False
    for key, prof in PROFILES.items():
        if key == "auto":
            subset, audio_family, label = videos, None, prof.label
            video_label, audio_label = None, None
        else:
            video_family, audio_family = PROFILE_FAMILIES[key]
            subset = [f for f in videos if _family(f.get("vcodec"), VIDEO_FAMILIES) == video_family]
            if not subset and key == "mp4" and site.ensure_mp4:
                # Pas de H.264 natif (VP9 seul, ou fichier sans codec annoncé) : le MP4 reste proposé,
                # le fichier sera converti après le téléchargement.
                subset, converted = videos, True
            elif not subset:
                continue  # ce codec n'existe pas pour cette vidéo : on ne le propose pas
            video_label = FAMILY_LABELS[video_family]
            audio_label = FAMILY_LABELS[audio_family] if audio_family in audio_families else None
            audio_text = f" + {audio_label}" if audio_label else ""
            label = f"{CONTAINER_NAMES[key]} ({video_label}{audio_text})"
        resolutions = _resolutions(subset, best_audio_size(audio_family))
        values = [int(r["value"]) for r in resolutions]
        profiles.append(
            {
                "key": key,
                "label": label,
                "container": prof.container,
                "video_codec": video_label,
                "audio_codec": audio_label,
                "resolutions": resolutions,
                "default_resolution": str(_default_resolution(values)),
            }
        )

    languages = audio_languages(info)
    manual, automatic = subtitle_languages(info)
    manual_entries = _language_entries(manual, info.get("subtitles") or {})
    auto_entries = _language_entries(automatic, info.get("automatic_captions") or {})
    default_audio = languages[0] if len(languages) > 1 and languages[0].lower().startswith("fr") else None
    default_manual = [e["code"] for e in manual_entries if e["code"].lower().startswith("fr")][:1]

    duration = _int(info.get("duration"))
    video_id = _video_id(info, parsed, site)
    return {
        "platform": {"key": site.key, "label": site.label},
        "notes": [*PLATFORM_NOTES.get(site.key, []), *([CONVERSION_NOTE] if converted else [])],
        "video": {
            "id": video_id,
            "title": clean_message(info.get("title") or "Sans titre")[:300],
            "channel": clean_message(info.get("channel") or info.get("uploader") or "")[:200],
            "duration": duration,
            "upload_date": _upload_date(info.get("upload_date")),
            "view_count": _int(info.get("view_count")),
            "thumbnail": _safe_thumbnail(info, video_id, site),
            "url": parsed.canonical_url,
        },
        "available": {
            "video_codecs": sorted(FAMILY_LABELS[f] for f in video_families if f in FAMILY_LABELS),
            "audio_codecs": sorted(FAMILY_LABELS[f] for f in audio_families if f in FAMILY_LABELS),
            "containers": sorted({f["ext"] for f in videos if isinstance(f.get("ext"), str)}),
            "max_resolution": max(_resolution(f) for f in videos),
        },
        "profiles": profiles,
        "default_profile": "mp4" if any(p["key"] == "mp4" for p in profiles) else "auto",
        "audio_languages": languages,
        "default_audio_language": default_audio,
        "subtitles": {
            "manual": manual_entries,
            "automatic": auto_entries,
            "default_manual": default_manual,
        },
    }
