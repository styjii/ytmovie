"""Noms de fichiers et dossier de destination.

- fonctions `clean_stem`, `fit_stem`, `normalize_stem`, `suggest_stem` : règles de nommage,
  partagées par la CLI et l'application web ;
- `DestinationDirectory` : un dossier de destination concret (écriture, limite de longueur du
  système de fichiers, fichiers déjà présents, premier nom libre).

Un système de fichiers limite la longueur d'un *nom* (pas du chemin) : 255 octets UTF-8 sur
ext4, btrfs, xfs, APFS ; 143 sur eCryptfs (dossier personnel chiffré) ; 255 unités UTF-16 sur
NTFS. Dépasser la limite donne « [Errno 36] File name too long ».

Sans dépendance à Django ni à yt-dlp.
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
WINDOWS_PATH_MAX = 259  # MAX_PATH moins le caractère nul final
# Place gardée derrière le nom choisi. yt-dlp y ajoute des suffixes temporaires, par ex.
# « .f251-1.webm.part-Frag12345 » (jusqu'à 39 caractères) ou « .zh-Hans-orig.vtt.part » ;
# 48 laisse de la marge, y compris pour un code de langue de 32 caractères.
NAME_OVERHEAD = 48
MIN_STEM = 12  # en dessous, aucun nom lisible ne tient : la destination est inutilisable
# Extensions que yt-dlp ajoute lui-même : inutile (et trompeur) de les taper dans le nom.
KNOWN_EXTENSIONS = frozenset(
    {"mp4", "mkv", "webm", "m4a", "mp3", "opus", "ogg", "flv", "mov", "avi", "3gp",
     "srt", "vtt", "ass", "lrc", "ttml", "json3", "part", "ytdl", "temp"}
)
WINDOWS_RESERVED = frozenset(
    {"CON", "PRN", "AUX", "NUL", *(f"COM{n}" for n in range(1, 10)), *(f"LPT{n}" for n in range(1, 10))}
)
_REPLACEMENTS = {"/": "-", "\\": "-", ":": " -", '"': "'", "<": "(", ">": ")", "|": "-", "?": "", "*": ""}
_BIDI_CONTROLS = frozenset("\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
_TRIM = " ."  # interdits en fin de nom sous Windows, et un point initial cache le fichier
_CUT_TRIM = " .\u200d\ufe0f"  # après une coupe : aussi les reliquats d'une séquence d'emoji

# Ce que yt-dlp écrit après le nom choisi : « .mp4 », « .fr.srt », « .f137.mp4.part », « .temp.mp4 »…
_MEDIA_EXT = "|".join(sorted(KNOWN_EXTENSIONS - {"part", "ytdl", "temp"}))
_OWN_FILE = re.compile(
    rf"^(?:(?:[a-z]{{2,3}}(?:-[a-z0-9]{{2,8}})*|f[\w-]+|temp)\.)?(?:{_MEDIA_EXT})(?:\.(?:part|ytdl)[\w.-]*)?$",
    re.IGNORECASE,
)
CASE_INSENSITIVE_FS = os.name == "nt" or sys.platform == "darwin"
MAX_FREE_NAME_TRIES = 999


@dataclass(frozen=True)
class NameCheck:
    """Résultat de `normalize_stem` : le nom retenu et ce qui a dû être modifié."""

    stem: str
    changes: tuple[str, ...] = ()  # « characters », « extension », « truncated »


def measure(text: str) -> int:
    """Longueur d'un nom telle que le système de fichiers la compte (octets UTF-8, ou unités
    UTF-16 sous Windows)."""
    if os.name == "nt":
        return len(text.encode("utf-16-le", errors="surrogatepass")) // 2
    return len(text.encode("utf-8", errors="surrogatepass"))


def name_unit() -> str:
    return "utf16" if os.name == "nt" else "bytes"


def clean_stem(text: object) -> str:
    """Rend un texte utilisable comme nom de fichier sur tous les systèmes (sans le raccourcir)."""
    value = unicodedata.normalize("NFC", str(text))
    value = "".join(_REPLACEMENTS.get(ch, ch) for ch in value)
    value = re.sub(r"\s+", " ", value)
    value = "".join(
        ch
        for ch in value
        if unicodedata.category(ch) not in ("Cc", "Cs") and ch not in _BIDI_CONTROLS
    )
    value = value.strip(_TRIM)
    if value.split(".")[0].upper() in WINDOWS_RESERVED:  # « CON », « NUL.txt »…
        value = f"_{value}"
    return value


def fit_stem(text: str, limit: int) -> str:
    """Coupe le nom pour qu'il tienne dans `limit`, sans jamais couper un caractère en deux."""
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
    """Valide le nom saisi par l'utilisateur. Lève FilenameError s'il est inutilisable ;
    sinon renvoie le nom à utiliser et la liste de ce qui a été modifié (jamais en silence)."""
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
        raise FilenameError(
            "Le nom du fichier est vide ou ne contient que des caractères non autorisés."
        )
    fitted = fit_stem(stem, limit)
    if fitted != stem:
        changes.append("truncated")
    if not fitted:
        raise FilenameError("Le nom du fichier est vide après raccourcissement.")
    return NameCheck(fitted, tuple(changes))


def suggest_stem(title: str, limit: int) -> str:
    """Nom proposé : le titre original de la vidéo, sans identifiant, nettoyé des caractères
    interdits et raccourci pour tenir dans la limite."""
    return fit_stem(clean_stem(title) or "video", max(1, limit)) or "video"


def is_own_file(filename: str, stem: str) -> bool:
    """Ce fichier est-il « stem.* » (vidéo, sous-titres, fichier partiel de yt-dlp) ?"""
    if CASE_INSENSITIVE_FS:
        filename, stem = filename.casefold(), stem.casefold()
    return filename.startswith(stem + ".") and bool(_OWN_FILE.match(filename[len(stem) + 1 :]))


class DestinationDirectory:
    """Dossier où les fichiers sont enregistrés."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)

    @classmethod
    def default(cls) -> DestinationDirectory:
        """Dossier de sortie : variable YTMOVIE_DIR, sinon selon le système."""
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
        """Crée le dossier si besoin et vérifie qu'on peut y écrire. Lève YTMovieError sinon."""
        try:
            self.path.mkdir(parents=True, exist_ok=True)
            probe = self.path / ".ytmovie-write-test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
        except OSError as exc:
            raise YTMovieError(f"Destination inaccessible ({self.path}) : {exc}")

    def name_max(self) -> int:
        """Longueur maximale d'un nom de fichier dans ce dossier (ou son plus proche parent existant)."""
        probe = next((p for p in (self.path, *self.path.parents) if p.exists()), self.path)
        try:
            value = os.pathconf(probe, "PC_NAME_MAX")  # absent sous Windows
        except (AttributeError, ValueError, OSError):
            return DEFAULT_NAME_MAX
        return value if isinstance(value, int) and value > 0 else DEFAULT_NAME_MAX

    def stem_limit(self) -> int:
        """Longueur maximale du nom choisi (sans extension) pour ce dossier de destination."""
        limit = self.name_max()
        if os.name == "nt":  # Windows limite aussi le chemin complet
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
        """Fichiers déjà nommés « stem.* » (vidéo, sous-titres, fichiers partiels).
        Dossier absent : liste vide. Les autres erreurs d'accès (OSError) remontent."""
        try:
            with os.scandir(self.path) as entries:
                return sorted(e.name for e in entries if is_own_file(e.name, stem))
        except FileNotFoundError:
            return []

    def free_stem(self, stem: str, limit: int) -> str:
        """Premier nom libre : `stem`, sinon « stem (2) », « stem (3) »… (jamais d'identifiant).
        Évite qu'une autre vidéo de même titre soit confondue avec un fichier déjà présent."""
        candidate = stem
        for number in range(2, MAX_FREE_NAME_TRIES + 2):
            if not self.files_with_stem(candidate):
                return candidate
            suffix = f" ({number})"
            candidate = fit_stem(stem, max(1, limit - measure(suffix))) + suffix
        raise FilenameError(f"Trop de fichiers portent déjà le nom « {stem} » dans {self.path}.")

    def __str__(self) -> str:
        return str(self.path)
