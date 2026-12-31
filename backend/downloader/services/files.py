"""Files produced by a download: collection and safe access."""

from __future__ import annotations

import logging
import re
import unicodedata
from pathlib import Path
from typing import Any

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction

from core.filenames import CASE_INSENSITIVE_FS, is_own_file

log = logging.getLogger("ytmovie")

SUBTITLE_EXTENSIONS = {".srt", ".vtt", ".ass", ".lrc", ".ttml", ".srv1", ".srv2", ".srv3", ".json3"}
PARTIAL_SUFFIXES = (".part", ".ytdl", ".temp")


def download_root() -> Path:
    return Path(settings.YTMOVIE_DIR).resolve()


# All download paths are resolved here. Each account has its subfolder, named after its
# username; the CLI writes at the root. The name is assigned once, then kept in the database
# (`UserFolder`): renaming an account moves nothing, and the folder of a deleted account
# is never given to another one.
_LEGACY_DIR = re.compile(r"^u\d+$", re.IGNORECASE)  # former "u<id>" folders: reserved names
_FORBIDDEN = re.compile(r"[^\w.@+-]")
_WINDOWS_RESERVED = {"con", "prn", "aux", "nul", *(f"{p}{n}" for p in ("com", "lpt") for n in range(1, 10))}
_MAX_DIR_BYTES = 100
_MAX_DIR_TRIES = 1000


def legacy_dir_name(owner_id: int) -> str:
    """Former "u<id>" folder, still read for downloads already recorded."""
    return f"u{int(owner_id)}"


def safe_dir_name(username: str) -> str:
    """Turn a username into a folder name valid on Linux and Windows."""
    name = _FORBIDDEN.sub("_", unicodedata.normalize("NFC", username))
    name = name.encode("utf-8")[:_MAX_DIR_BYTES].decode("utf-8", "ignore").strip(". ")
    if not name:
        return "compte"
    stem, dot, rest = name.partition(".")
    return f"{stem}_{dot}{rest}" if stem.casefold() in _WINDOWS_RESERVED else name


def _used_on_disk(name: str) -> bool:
    """Tell whether a non-empty folder (or a file) already has this name, ignoring case."""
    root = download_root()
    try:
        return any(
            entry.name.casefold() == name.casefold() and (not entry.is_dir() or any(entry.iterdir()))
            for entry in root.iterdir()
        )
    except FileNotFoundError:
        return False
    except OSError as exc:  # the download's write check will report the precise error
        log.warning("Dossier de destination illisible (%s) : %s", root, exc)
        return False


def user_dir_name(owner_id: int) -> str:
    """Subfolder name of an account, assigned on first request."""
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
        except IntegrityError:  # name taken by another account, or concurrent assignment
            if current := known.first():
                return current
    raise RuntimeError(f"Aucun nom de dossier libre pour le compte {owner_id}.")


def destination_for(owner_id: int | None = None) -> Path:
    """Destination folder of an account (the root without an account: CLI, old downloads)."""
    root = download_root()
    return root if owner_id is None else root / user_dir_name(owner_id)


def is_partial(name: str) -> bool:
    return name.endswith(PARTIAL_SUFFIXES) or ".part-Frag" in name


def adopt_partials(owner_id: int, stem: str) -> None:
    """Resume after failure: partial files left in "u<id>" move to the current folder."""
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
    except OSError as exc:  # at worst the download starts from scratch
        log.warning("Fichiers partiels non repris (%s) : %s", old, exc)


def _belongs_to(filename: str, stem: str) -> bool:
    """Like `is_own_file`, plus the temporary file of an MP4 conversion ("Name.mp4.convert.part")."""
    return is_own_file(filename.removesuffix(".convert.part"), stem)


def delete_leftovers(owner_id: int | None, stem: str, video_id: str, keep: set[str], other_stems: set[str]) -> None:
    """Permanently delete what an unfinished download left in the account's folders.

    `keep`: files recorded by other downloads (names relative to the root). `other_stems`: names used by
    other downloads, so that deleting "Name" spares the files of "Name.fr". Without a `stem` (old
    downloads), only partial files carrying the video identifier are removed.

    Every file is tried; the first OSError is then raised.
    """
    root = download_root()
    folders = [destination_for(owner_id)]
    if owner_id is not None:
        folders.append(root / legacy_dir_name(owner_id))
    fold = str.casefold if CASE_INSENSITIVE_FS else str
    longer = [s for s in other_stems if stem and fold(s).startswith(fold(stem) + ".")]
    failure: OSError | None = None
    for folder in folders:
        if folder.is_symlink() or not folder.is_dir():
            continue
        for path in list(folder.iterdir()):
            name = path.name
            if stem:
                mine = _belongs_to(name, stem) and not any(_belongs_to(name, s) for s in longer)
            else:
                mine = f"[{video_id}]" in name and is_partial(name)
            if not mine or path.is_dir() or path.relative_to(root).as_posix() in keep:
                continue
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                log.warning("Fichier non supprimé (%s) : %s", path, exc)
                failure = failure or exc
    if failure:
        raise failure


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
    """Description (relative name, size, type) of a file in the destination folder."""
    return _entry(path, download_root())


def collect_files(
    info: dict[str, Any], video_id: str, since: float, stem: str | None = None, directory: Path | None = None
) -> list[dict[str, Any]]:
    """Video and subtitles produced: from the yt-dlp response, otherwise by searching
    ("Name.*" files if the user chose a name, else "Title [ID].*").
    """
    root = download_root()
    search_dir = Path(directory) if directory is not None else root  # account folder, for the fallback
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

    if not entries:  # fallback: recent files of the folder that carry the download name
        marker = f"{stem}." if stem else f"[{video_id}]"
        try:
            candidates = [p for p in search_dir.iterdir() if (p.name.startswith(marker) if stem else marker in p.name)]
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

    # video first, then subtitles in alphabetical order
    return sorted(entries.values(), key=lambda e: (e["kind"] != "video", e["name"]))


def resolve_download_file(name: str, owner_id: int | None = None) -> Path | None:
    """Real path of a recorded file, or None if it leaves the destination folder.

    With `owner_id`, only its folder, its former "u<id>" folder and files at the root (old downloads)
    are allowed; the job already belongs to this account.
    """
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
