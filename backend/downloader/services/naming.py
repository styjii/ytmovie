"""Nom du fichier : proposition, validation et conflits avec les fichiers déjà présents.

La logique de nettoyage et de longueur vit dans `core.filenames` (partagée avec la CLI) ;
ce module l'applique au dossier de destination du serveur et traduit ses refus en
`AppError`, pour que chaque problème arrive au navigateur avec un message clair.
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
        "(par exemple / \\ : * ? \" < > |) : ils ont été remplacés ou retirés."
    ),
    "extension": (
        "L'extension saisie a été retirée : elle est ajoutée automatiquement, "
        "selon le format choisi."
    ),
    "truncated": (
        "Le nom a été raccourci à {limit} {unit}, le maximum accepté par le système de "
        "fichiers du serveur."
    ),
}


def _destination(owner_id: int | None = None) -> DestinationDirectory:
    """Dossier de destination du compte (`owner_id`), ou la racine (CLI)."""
    return DestinationDirectory(destination_for(owner_id))


def name_limit(owner_id: int | None = None) -> int:
    """Longueur maximale du nom (sans extension) dans le dossier de destination."""
    try:
        return _destination(owner_id).stem_limit()
    except FilenameError as exc:
        raise AppError("destination_error", str(exc), 500, False) from None


def name_info(video: dict[str, Any], owner_id: int | None = None) -> dict[str, Any]:
    """Nom proposé (le titre original, sans identifiant) et limite, pour l'interface.

    Si un fichier porte déjà ce nom, la proposition devient « Titre (2) » : l'utilisateur peut de
    toute façon la modifier, et un nom déjà pris est refusé au lancement."""
    limit = name_limit(owner_id)
    suggested = suggest_stem(video["title"], limit)
    try:
        suggested = _destination(owner_id).free_stem(suggested, limit)
    except (OSError, FilenameError):
        pass  # dossier illisible : la vérification au lancement donnera le message précis
    return {
        "suggested": suggested,
        "limit": limit,
        "unit": name_unit(),
    }


def normalize(raw: object, owner_id: int | None = None) -> tuple[str, list[dict[str, str]]]:
    """Nom à utiliser et modifications apportées (code + message). Lève AppError si inutilisable."""
    limit = name_limit(owner_id)
    try:
        result = normalize_stem(raw, limit)
    except FilenameError as exc:
        raise AppError("invalid_filename", str(exc), 400) from None
    unit = _UNIT_LABELS[name_unit()]
    notes = [
        {"code": code, "message": _NOTE_MESSAGES[code].format(limit=limit, unit=unit)}
        for code in result.changes
    ]
    return result.stem, notes


def existing_files(stem: str, owner_id: int | None = None) -> list[str]:
    """Fichiers déjà présents dans le dossier de destination qui portent ce nom."""
    try:
        return _destination(owner_id).files_with_stem(stem)
    except OSError as exc:
        raise AppError(
            "destination_error",
            "Impossible de lire le dossier de destination du serveur : vérifiez qu'il est "
            "accessible (YTMOVIE_DIR).",
            500,
            True,
            detail=describe_exception(exc),
        ) from exc


def ensure_free(stem: str | None, video_id: str, owner_id: int | None = None) -> None:
    """Refuse un nom déjà pris, plutôt que de laisser yt-dlp « réussir » en réutilisant le fichier
    d'une autre vidéo. Un nom qui contient l'identifiant de cette vidéo est exempté : c'est
    forcément elle, et yt-dlp reprend ses fichiers (comportement historique). Sans nom choisi (ancien
    élément), le nom original est choisi au lancement, parmi les noms libres : rien à vérifier."""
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
