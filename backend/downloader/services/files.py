"""Fichiers produits par un téléchargement : collecte et accès sécurisé."""

from __future__ import annotations

import logging
import re
import unicodedata
from pathlib import Path
from typing import Any

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction

from core.filenames import is_own_file

log = logging.getLogger("ytmovie")

SUBTITLE_EXTENSIONS = {".srt", ".vtt", ".ass", ".lrc", ".ttml", ".srv1", ".srv2", ".srv3", ".json3"}
PARTIAL_SUFFIXES = (".part", ".ytdl", ".temp")


def download_root() -> Path:
    return Path(settings.YTMOVIE_DIR).resolve()


# Tous les chemins de téléchargement sont résolus ici. Chaque compte a son sous-dossier, nommé d'après
# son identifiant de connexion ; la CLI écrit à la racine. Le nom est attribué une seule fois puis
# conservé en base (`UserFolder`) : renommer un compte ne déplace rien, et le dossier d'un compte
# supprimé n'est jamais redonné à un autre.
_LEGACY_DIR = re.compile(r"^u\d+$", re.IGNORECASE)  # anciens dossiers « u<id> » : noms réservés
_FORBIDDEN = re.compile(r"[^\w.@+-]")
_WINDOWS_RESERVED = {"con", "prn", "aux", "nul", *(f"{p}{n}" for p in ("com", "lpt") for n in range(1, 10))}
_MAX_DIR_BYTES = 100
_MAX_DIR_TRIES = 1000


def legacy_dir_name(owner_id: int) -> str:
    """Ancien dossier « u<id> », encore lu pour les téléchargements déjà enregistrés."""
    return f"u{int(owner_id)}"


def safe_dir_name(username: str) -> str:
    """Identifiant transformé en nom de dossier valide sous Linux et Windows."""
    name = _FORBIDDEN.sub("_", unicodedata.normalize("NFC", username))
    name = name.encode("utf-8")[:_MAX_DIR_BYTES].decode("utf-8", "ignore").strip(". ")
    if not name:
        return "compte"
    stem, dot, rest = name.partition(".")
    return f"{stem}_{dot}{rest}" if stem.casefold() in _WINDOWS_RESERVED else name


def _used_on_disk(name: str) -> bool:
    """Un dossier non vide (ou un fichier) porte déjà ce nom, à la casse près."""
    root = download_root()
    try:
        return any(
            entry.name.casefold() == name.casefold() and (not entry.is_dir() or any(entry.iterdir()))
            for entry in root.iterdir()
        )
    except FileNotFoundError:
        return False
    except OSError as exc:  # la vérification d'écriture du téléchargement donnera l'erreur précise
        log.warning("Dossier de destination illisible (%s) : %s", root, exc)
        return False


def user_dir_name(owner_id: int) -> str:
    """Nom du sous-dossier d'un compte, attribué à la première demande."""
    from ..models import UserFolder

    known = UserFolder.objects.filter(user_id=owner_id).values_list("name", flat=True)
    if name := known.first():
        return name
    base = safe_dir_name(get_user_model().objects.get(pk=owner_id).get_username())
    for number in range(1, _MAX_DIR_TRIES):
        name = base if number == 1 else f"{base}-{number}"
        if _LEGACY_DIR.match(name) or _used_on_disk(name):
            continue
        try:
            with transaction.atomic():
                UserFolder.objects.create(user_id=owner_id, name=name, key=name.casefold())
            return name
        except IntegrityError:  # nom pris par un autre compte, ou attribution simultanée
            if current := known.first():
                return current
    raise RuntimeError(f"Aucun nom de dossier libre pour le compte {owner_id}.")


def destination_for(owner_id: int | None = None) -> Path:
    """Dossier de destination d'un compte (la racine sans compte : CLI, anciens téléchargements)."""
    root = download_root()
    return root if owner_id is None else root / user_dir_name(owner_id)


def is_partial(name: str) -> bool:
    return name.endswith(PARTIAL_SUFFIXES) or ".part-Frag" in name


def adopt_partials(owner_id: int, stem: str) -> None:
    """Reprise après échec : les fichiers partiels restés dans « u<id> » suivent dans le dossier actuel."""
    old = download_root() / legacy_dir_name(owner_id)
    if not stem or old.is_symlink() or not old.is_dir():
        return
    try:
        partials = [p for p in old.iterdir() if is_own_file(p.name, stem) and is_partial(p.name)]
        if not partials:
            return
        new = destination_for(owner_id)
        new.mkdir(parents=True, exist_ok=True)
        for path in partials:
            if not (new / path.name).exists():
                path.rename(new / path.name)
    except OSError as exc:  # au pire, le téléchargement repart de zéro
        log.warning("Fichiers partiels non repris (%s) : %s", old, exc)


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

    Avec `owner_id`, seuls sont admis son dossier, son ancien dossier « u<id> » et les fichiers
    posés à la racine (anciens téléchargements) ; la tâche appartient déjà à ce compte."""
    root = download_root()
    try:
        target = (root / name).resolve()
    except (OSError, ValueError):
        return None
    if not target.is_relative_to(root) or not target.is_file():
        return None
    if owner_id is not None:
        parts = target.relative_to(root).parts
        if len(parts) > 1 and parts[0] not in (legacy_dir_name(owner_id), user_dir_name(owner_id)):
            return None
    return target
