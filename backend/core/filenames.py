"""File names and destination folder.

- `clean_stem`, `fit_stem`, `normalize_stem`, `suggest_stem`: naming rules shared by the CLI and
  the web application;
- `DestinationDirectory`: a concrete destination folder (writing, file system length limit,
  existing files, first free name).

A file system limits the length of a *name* (not of the path): 255 UTF-8 bytes on ext4, btrfs, xfs,
APFS; 143 on eCryptfs; 255 UTF-16 units on NTFS. Exceeding it gives "[Errno 36] File name too long".

No dependency on Django or yt-dlp.
"""

from __future__ import annotations

import os
import platform
import re
import sys
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from .errors import FilenameError, YTMovieError

DEFAULT_NAME_MAX = 255
WINDOWS_PATH_MAX = 259  # MAX_PATH minus the final null character
# Room kept after the chosen name for yt-dlp temporary suffixes, e.g.
# ".f251-1.webm.part-Frag12345" (up to 39 characters) or ".zh-Hans-orig.vtt.part";
# 48 leaves a margin, including for a 32-character language code.
NAME_OVERHEAD = 48
MIN_STEM = 12  # below this no readable name fits: the destination is unusable
# Extensions yt-dlp adds itself: typing them in the name is useless and misleading.
KNOWN_EXTENSIONS = frozenset(
    {
        "mp4",
        "mkv",
        "webm",
        "m4a",
        "mp3",
        "opus",
        "ogg",
        "flv",
        "mov",
        "avi",
        "3gp",
        "srt",
        "vtt",
        "ass",
        "lrc",
        "ttml",
        "json3",
        "part",
        "ytdl",
        "temp",
    }
)
WINDOWS_RESERVED = frozenset(
    {"CON", "PRN", "AUX", "NUL", *(f"COM{n}" for n in range(1, 10)), *(f"LPT{n}" for n in range(1, 10))}
)
_REPLACEMENTS = {"/": "-", "\\": "-", ":": " -", '"': "'", "<": "(", ">": ")", "|": "-", "?": "", "*": ""}
_BIDI_CONTROLS = frozenset("\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
_TRIM = " ."  # forbidden at the end of a name on Windows; a leading dot hides the file
_CUT_TRIM = " .\u200d\ufe0f"  # after a cut: also leftovers of an emoji sequence

# What yt-dlp writes after the chosen name: ".mp4", ".fr.srt", ".f137.mp4.part", ".temp.mp4", etc.
_MEDIA_EXT = "|".join(sorted(KNOWN_EXTENSIONS - {"part", "ytdl", "temp"}))
_OWN_FILE = re.compile(
    rf"^(?:(?:[a-z]{{2,3}}(?:-[a-z0-9]{{2,8}})*|f[\w-]+|temp)\.)?(?:{_MEDIA_EXT})(?:\.(?:part|ytdl)[\w.-]*)?$",
    re.IGNORECASE,
)
CASE_INSENSITIVE_FS = os.name == "nt" or sys.platform == "darwin"
MAX_FREE_NAME_TRIES = 999


@dataclass(frozen=True)
class NameCheck:
    """Result of `normalize_stem`: the retained name and what had to change."""

    stem: str
    changes: tuple[str, ...] = ()  # "characters", "extension", "truncated"


def measure(text: str) -> int:
    """Length of a name as the file system counts it (UTF-8 bytes, or UTF-16 units on Windows)."""
    if os.name == "nt":
        return len(text.encode("utf-16-le", errors="surrogatepass")) // 2
    return len(text.encode("utf-8", errors="surrogatepass"))


def name_unit() -> str:
    return "utf16" if os.name == "nt" else "bytes"


def clean_stem(text: object) -> str:
    """Make a text usable as a file name on every system (without shortening it)."""
    value = unicodedata.normalize("NFC", str(text))
    value = "".join(_REPLACEMENTS.get(ch, ch) for ch in value)
    value = re.sub(r"\s+", " ", value)
    value = "".join(ch for ch in value if unicodedata.category(ch) not in ("Cc", "Cs") and ch not in _BIDI_CONTROLS)
    value = value.strip(_TRIM)
    if value.split(".")[0].upper() in WINDOWS_RESERVED:  # "CON", "NUL.txt", etc.
        value = f"_{value}"
    return value


def fit_stem(text: str, limit: int) -> str:
    """Cut the name to fit `limit`, never splitting a character."""
    if measure(text) <= limit:
        return text
    kept: list[str] = []
    used = 0
    for ch in text:
        width = measure(ch)
        if used + width > limit:
            break
        kept.append(ch)
        used += width
    return "".join(kept).rstrip(_CUT_TRIM)


def normalize_stem(raw: object, limit: int) -> NameCheck:
    """Validate the name typed by the user. Raise FilenameError if unusable; otherwise return the name to
    use and the list of changes (never silent).
    """
    if not isinstance(raw, str):
        raise FilenameError("Le nom du fichier doit être un texte.")
    changes: list[str] = []
    stem = clean_stem(raw)
    if stem != re.sub(r"\s+", " ", unicodedata.normalize("NFC", raw)).strip():
        changes.append("characters")
    while "." in stem and stem.rsplit(".", 1)[1].lower() in KNOWN_EXTENSIONS:
        stem = stem.rsplit(".", 1)[0].rstrip(_TRIM)
        if "extension" not in changes:
            changes.append("extension")
    if not stem:
        raise FilenameError("Le nom du fichier est vide ou ne contient que des caractères non autorisés.")
    fitted = fit_stem(stem, limit)
    if fitted != stem:
        changes.append("truncated")
    if not fitted:
        raise FilenameError("Le nom du fichier est vide après raccourcissement.")
    return NameCheck(fitted, tuple(changes))


def suggest_stem(title: str, limit: int) -> str:
    """Suggested name: original video title, without identifier, cleaned of forbidden characters and
    shortened to fit the limit.
    """
    return fit_stem(clean_stem(title) or "video", max(1, limit)) or "video"


def is_own_file(filename: str, stem: str) -> bool:
    """Tell whether this file is "stem.*" (video, subtitles, yt-dlp partial file)."""
    if CASE_INSENSITIVE_FS:
        filename, stem = filename.casefold(), stem.casefold()
    return filename.startswith(stem + ".") and bool(_OWN_FILE.match(filename[len(stem) + 1 :]))


class DestinationDirectory:
    """Folder where files are saved."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)

    @classmethod
    def default(cls) -> DestinationDirectory:
        """Output folder: YTMOVIE_DIR, otherwise depending on the system."""
        env = os.environ.get("YTMOVIE_DIR")
        if env:
            return cls(Path(env).expanduser())
        if platform.system() == "Windows":
            return cls(Path.home() / "Downloads" / "Video")
        ext = Path("/mnt/ext0")
        if ext.is_dir() and os.access(ext, os.W_OK | os.X_OK):
            return cls(ext / "Movies")
        return cls(Path.home() / "Videos" / "YouTube")

    def check_writable(self) -> None:
        """Create the folder if needed and check it is writable. Raise YTMovieError otherwise."""
        try:
            self.path.mkdir(parents=True, exist_ok=True)
            probe = self.path / ".ytmovie-write-test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
        except OSError as exc:
            raise YTMovieError(f"Destination inaccessible ({self.path}) : {exc}")

    def name_max(self) -> int:
        """Maximum file name length in this folder (or its closest existing parent)."""
        probe = next((p for p in (self.path, *self.path.parents) if p.exists()), self.path)
        try:
            value = os.pathconf(probe, "PC_NAME_MAX")  # absent on Windows
        except (AttributeError, ValueError, OSError):
            return DEFAULT_NAME_MAX
        return value if isinstance(value, int) and value > 0 else DEFAULT_NAME_MAX

    def stem_limit(self) -> int:
        """Maximum length of the chosen name (without extension) for this folder."""
        limit = self.name_max()
        if os.name == "nt":  # Windows also limits the full path
            limit = min(limit, WINDOWS_PATH_MAX - len(str(self.path)) - 1)
        limit -= NAME_OVERHEAD
        if limit < MIN_STEM:
            raise FilenameError(
                f"Le dossier de destination ({self.path}) a un chemin trop long : il ne reste pas "
                "assez de place pour le nom du fichier. Choisissez un dossier moins profond "
                "(YTMOVIE_DIR)."
            )
        return limit

    def files_with_stem(self, stem: str) -> list[str]:
        """Files already named "stem.*" (video, subtitles, partial files). Missing folder: empty list. Other
        access errors (OSError) propagate.
        """
        try:
            with os.scandir(self.path) as entries:
                return sorted(e.name for e in entries if is_own_file(e.name, stem))
        except FileNotFoundError:
            return []

    def free_stem(self, stem: str, limit: int) -> str:
        """First free name: `stem`, else "stem (2)", "stem (3)", etc. (never an identifier), so another video
        with the same title is not mistaken for an existing file.
        """
        candidate = stem
        for number in range(2, MAX_FREE_NAME_TRIES + 2):
            if not self.files_with_stem(candidate):
                return candidate
            suffix = f" ({number})"
            candidate = fit_stem(stem, max(1, limit - measure(suffix))) + suffix
        raise FilenameError(f"Trop de fichiers portent déjà le nom « {stem} » dans {self.path}.")

    def __str__(self) -> str:
        return str(self.path)
