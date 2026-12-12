"""Fichiers produits par un téléchargement : collecte et accès sécurisé."""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

from django.conf import settings

log = logging.getLogger("ytmovie")

SUBTITLE_EXTENSIONS = {".srt", ".vtt", ".ass", ".lrc", ".ttml", ".srv1", ".srv2", ".srv3", ".json3"}
PARTIAL_SUFFIXES = (".part", ".ytdl", ".temp")


def download_root() -> Path:
    return Path(settings.YTMOVIE_DIR).resolve()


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
    info: dict[str, Any], video_id: str, since: float, stem: str | None = None
) -> list[dict[str, Any]]:
    """Vidéo et sous-titres produits : d'après la réponse de yt-dlp, sinon par recherche
    (fichiers « Nom.* » si l'utilisateur a choisi un nom, sinon « Titre [ID].* »)."""
    root = download_root()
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
                p for p in root.iterdir() if (p.name.startswith(marker) if stem else marker in p.name)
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


def resolve_download_file(name: str) -> Path | None:
    """Chemin réel d'un fichier enregistré, ou None s'il sort du dossier de destination."""
    root = download_root()
    try:
        target = (root / name).resolve()
    except (OSError, ValueError):
        return None
    if not target.is_relative_to(root) or not target.is_file():
        return None
    return target
