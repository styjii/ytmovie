"""Fichiers produits par un téléchargement : collecte et accès sécurisé."""

from __future__ import annotations

import logging
import re
import time
from pathlib import Path
from typing import Any

from django.conf import settings

log = logging.getLogger("ytmovie")

SUBTITLE_EXTENSIONS = {".srt", ".vtt", ".ass", ".lrc", ".ttml", ".srv1", ".srv2", ".srv3", ".json3"}
PARTIAL_SUFFIXES = (".part", ".ytdl", ".temp")


def download_root() -> Path:
    return Path(settings.YTMOVIE_DIR).resolve()


# Chaque compte télécharge dans son propre sous-dossier (« u<identifiant> ») : deux utilisateurs ne
# partagent ni noms de fichiers, ni fichiers, ni conflits de noms. La CLI, elle, écrit à la racine.
_USER_DIR = re.compile(r"^u\d+$")


def user_dir_name(owner_id: int) -> str:
    return f"u{int(owner_id)}"


def destination_for(owner_id: int | None = None) -> Path:
    """Dossier de destination d'un compte (la racine sans compte : CLI, anciens téléchargements)."""
    root = download_root()
    return root if owner_id is None else root / user_dir_name(owner_id)


def _kind(path: Path) -> str:
    return "subtitle" if path.suffix.lower() in SUBTITLE_EXTENSIONS else "video"


def _entry(path: Path, root: Path) -> dict[str, Any] | None:
    try:
        resolved = path.resolve()
        if not resolved.is_file() or not resolved.is_relative_to(root):
            return None
        if resolved.name.endswith(PARTIAL_SUFFIXES):
            return None
        return {
            "name": resolved.relative_to(root).as_posix(),
            "size": resolved.stat().st_size,
            "kind": _kind(resolved),
        }
    except OSError as exc:
        log.warning("Fichier ignoré (%s) : %s", path, exc)
        return None


def file_entry(path: Path) -> dict[str, Any] | None:
    """Description (nom relatif, taille, type) d'un fichier du dossier de destination."""
    return _entry(path, download_root())


def collect_files(
    info: dict[str, Any], video_id: str, since: float, stem: str | None = None, directory: Path | None = None
) -> list[dict[str, Any]]:
    """Vidéo et sous-titres produits : d'après la réponse de yt-dlp, sinon par recherche
    (fichiers « Nom.* » si l'utilisateur a choisi un nom, sinon « Titre [ID].* »)."""
    root = download_root()
    search_dir = Path(directory) if directory is not None else root  # dossier du compte, pour le repli
    paths: list[Path] = []

    def add(value: object) -> None:
        if isinstance(value, str) and value:
            paths.append(Path(value))

    for download in info.get("requested_downloads") or []:
        add(download.get("filepath") or download.get("_filename"))
        for sub in (download.get("requested_subtitles") or {}).values():
            add(sub.get("filepath"))
    for sub in (info.get("requested_subtitles") or {}).values():
        add(sub.get("filepath"))

    entries: dict[str, dict[str, Any]] = {}
    for path in paths:
        entry = _entry(path, root)
        if entry:
            entries[entry["name"]] = entry

    if not entries:  # repli : fichiers récents du dossier qui portent le nom du téléchargement
        marker = f"{stem}." if stem else f"[{video_id}]"
        try:
            candidates = [
                p for p in search_dir.iterdir() if (p.name.startswith(marker) if stem else marker in p.name)
            ]
        except OSError as exc:
            log.warning("Dossier de destination illisible (%s) : %s", root, exc)
            candidates = []
        for path in candidates:
            try:
                if path.stat().st_mtime < since - 5:
                    continue
            except OSError as exc:
                log.warning("Fichier illisible (%s) : %s", path, exc)
                continue
            entry = _entry(path, root)
            if entry:
                entries[entry["name"]] = entry

    # vidéo d'abord, puis sous-titres par ordre alphabétique
    return sorted(entries.values(), key=lambda e: (e["kind"] != "video", e["name"]))


def resolve_download_file(name: str, owner_id: int | None = None) -> Path | None:
    """Chemin réel d'un fichier enregistré, ou None s'il sort du dossier de destination.

    Avec `owner_id`, le fichier ne doit pas se trouver dans le dossier d'un autre compte
    (contrôle supplémentaire : le chemin vient déjà d'une tâche qui appartient à ce compte)."""
    root = download_root()
    try:
        target = (root / name).resolve()
    except (OSError, ValueError):
        return None
    if not target.is_relative_to(root) or not target.is_file():
        return None
    if owner_id is not None:
        top = target.relative_to(root).parts[0]
        if _USER_DIR.match(top) and top != user_dir_name(owner_id):
            return None
    return target
