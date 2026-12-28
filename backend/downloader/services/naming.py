"""File name: suggestion, validation and conflicts with existing files.

Cleaning and length logic lives in `core.filenames` (shared with the CLI); this module applies it
to the server destination folder and turns its refusals into `AppError`, so that every problem
reaches the browser with a clear message.
"""

from __future__ import annotations

from typing import Any

from core.errors import FilenameError
from core.filenames import DestinationDirectory, name_unit, normalize_stem, suggest_stem

from ..errors import AppError, describe_exception
from .files import destination_for

_UNIT_LABELS = {"bytes": "octets", "utf16": "unités de nom (UTF-16)"}
_NOTE_MESSAGES = {
    "characters": (
        "Certains caractères du nom ne sont pas autorisés dans un nom de fichier "
        '(par exemple / \\ : * ? " < > |) : ils ont été remplacés ou retirés.'
    ),
    "extension": ("L'extension saisie a été retirée : elle est ajoutée automatiquement, selon le format choisi."),
    "truncated": ("Le nom a été raccourci à {limit} {unit}, le maximum accepté par le système de fichiers du serveur."),
}


def _destination(owner_id: int | None = None) -> DestinationDirectory:
    """Destination folder of the account (`owner_id`), or the root (CLI)."""
    return DestinationDirectory(destination_for(owner_id))


def name_limit(owner_id: int | None = None) -> int:
    """Maximum name length (without extension) in the destination folder."""
    try:
        return _destination(owner_id).stem_limit()
    except FilenameError as exc:
        raise AppError("destination_error", str(exc), 500, False) from None


def name_info(video: dict[str, Any], owner_id: int | None = None) -> dict[str, Any]:
    """Suggested name (original title, without identifier) and limit, for the web UI.

    If a file already has this name, the suggestion becomes "Title (2)"; the user can still change it,
    and a taken name is rejected at start.
    """
    limit = name_limit(owner_id)
    suggested = suggest_stem(video["title"], limit)
    try:
        suggested = _destination(owner_id).free_stem(suggested, limit)
    except (OSError, FilenameError):
        pass  # unreadable folder: the check at start will give the precise message
    return {
        "suggested": suggested,
        "limit": limit,
        "unit": name_unit(),
    }


def normalize(raw: object, owner_id: int | None = None) -> tuple[str, list[dict[str, str]]]:
    """Return the name to use and the changes made (code + message). Raise AppError if unusable."""
    limit = name_limit(owner_id)
    try:
        result = normalize_stem(raw, limit)
    except FilenameError as exc:
        raise AppError("invalid_filename", str(exc), 400) from None
    unit = _UNIT_LABELS[name_unit()]
    notes = [{"code": code, "message": _NOTE_MESSAGES[code].format(limit=limit, unit=unit)} for code in result.changes]
    return result.stem, notes


def existing_files(stem: str, owner_id: int | None = None) -> list[str]:
    """Return the files of the destination folder that already carry this name."""
    try:
        return _destination(owner_id).files_with_stem(stem)
    except OSError as exc:
        raise AppError(
            "destination_error",
            "Impossible de lire le dossier de destination du serveur : vérifiez qu'il est accessible (YTMOVIE_DIR).",
            500,
            True,
            detail=describe_exception(exc),
        ) from exc


def ensure_free(stem: str | None, video_id: str, owner_id: int | None = None) -> None:
    """Reject a taken name rather than let yt-dlp "succeed" by reusing another video's file.

    A name containing this video's identifier is exempt: it is necessarily that video, and yt-dlp
    resumes its files. Without a chosen name (old item), a free original name is picked at start.
    """
    if not stem or f"[{video_id}]" in stem:
        return
    found = existing_files(stem, owner_id)
    if found:
        more = f" (et {len(found) - 1} autre(s))" if len(found) > 1 else ""
        raise AppError(
            "file_exists",
            f"Un fichier portant ce nom existe déjà dans le dossier de destination : "
            f"« {found[0]} »{more}. Choisissez un autre nom, ou supprimez-le du serveur.",
            409,
        )
