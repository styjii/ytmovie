"""Validation du choix de l'utilisateur contre l'analyse de la vidéo."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from ..errors import AppError
from . import naming

MAX_SUBTITLE_CODES = 400


@dataclass(frozen=True)
class DownloadOptions:
    profile: str
    resolution: str  # petit côté de l'image, ex. « 1080 »
    cap: int  # plafond de hauteur transmis au sélecteur de formats
    audio_language: str | None
    manual_subtitles: tuple[str, ...] = ()
    auto_subtitles: tuple[str, ...] = ()
    filename: str | None = None  # nom choisi, sans extension ; None : nom original de la vidéo
    # Modifications apportées au nom (pour en informer l'utilisateur) ; non conservées en base.
    filename_notes: tuple[dict[str, str], ...] = ()

    def to_json(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("filename_notes")
        data["manual_subtitles"] = list(self.manual_subtitles)
        data["auto_subtitles"] = list(self.auto_subtitles)
        return data

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> DownloadOptions:
        return cls(
            profile=data["profile"],
            resolution=data["resolution"],
            cap=int(data["cap"]),
            audio_language=data.get("audio_language"),
            manual_subtitles=tuple(data.get("manual_subtitles") or ()),
            auto_subtitles=tuple(data.get("auto_subtitles") or ()),
            filename=data.get("filename") or None,
        )


def _invalid(message: str) -> AppError:
    return AppError("invalid_options", message, status=400)


def _subtitle_codes(value: object, allowed: set[str], kind: str) -> tuple[str, ...]:
    if value in (None, ""):
        return ()
    if not isinstance(value, list) or len(value) > MAX_SUBTITLE_CODES:
        raise _invalid(f"La liste des sous-titres {kind} est invalide.")
    codes: list[str] = []
    for code in value:
        if not isinstance(code, str) or code not in allowed:
            raise _invalid(f"Sous-titres {kind} indisponibles pour cette vidéo : {str(code)[:40]}.")
        if code not in codes:
            codes.append(code)
    return tuple(codes)


def parse_filename(
    analysis: dict[str, Any], raw: object, owner_id: int | None = None
) -> tuple[str, list[dict[str, str]]]:
    """Nom du fichier demandé ; sans choix de l'utilisateur, le nom proposé (le titre original, sans identifiant)."""
    if raw is None:
        video = analysis["video"]
        raw = naming.name_info(video, owner_id)["suggested"]
    return naming.normalize(raw, owner_id)


def parse_download_request(
    analysis: dict[str, Any], payload: dict[str, Any], owner_id: int | None = None
) -> DownloadOptions:
    """Refuse toute option que l'analyse ne propose pas pour cette vidéo."""
    profiles = {p["key"]: p for p in analysis["profiles"]}
    profile_key = payload.get("profile")
    if not isinstance(profile_key, str) or profile_key not in profiles:
        raise _invalid("Ce format n'est pas disponible pour cette vidéo.")
    profile = profiles[profile_key]

    resolution = payload.get("resolution")
    resolution = str(resolution) if isinstance(resolution, (int, str)) else ""
    chosen = next((r for r in profile["resolutions"] if r["value"] == resolution), None)
    if chosen is None:
        raise _invalid("Cette résolution n'est pas disponible avec ce format.")

    audio = payload.get("audio_language")
    languages = analysis.get("audio_languages") or []
    if audio in (None, ""):
        audio = None
    elif not isinstance(audio, str) or audio not in languages:
        raise _invalid("Cette langue audio n'est pas disponible pour cette vidéo.")
    elif len(languages) <= 1:
        audio = None  # une seule piste : aucune priorité à exprimer

    subtitles = payload.get("subtitles") or {}
    if not isinstance(subtitles, dict):
        raise _invalid("Les options de sous-titres sont invalides.")
    manual_allowed = {e["code"] for e in analysis["subtitles"]["manual"]}
    auto_allowed = {e["code"] for e in analysis["subtitles"]["automatic"]}
    filename, notes = parse_filename(analysis, payload.get("filename"), owner_id)
    return DownloadOptions(
        profile=profile_key,
        resolution=chosen["value"],
        cap=int(chosen["cap"]),
        audio_language=audio,
        manual_subtitles=_subtitle_codes(subtitles.get("manual"), manual_allowed, "manuels"),
        auto_subtitles=_subtitle_codes(subtitles.get("automatic"), auto_allowed, "automatiques"),
        filename=filename,
        filename_notes=tuple(notes),
    )
