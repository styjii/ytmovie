#!/usr/bin/env python3
"""Téléchargeur YouTube et Facebook multiplateforme : Windows, Linux et Xubuntu.

Lanceur de la CLI : il prépare l'environnement (crée .venv à côté du script et y installe les
dépendances du projet si l'interpréteur courant ne les a pas), charge l'application Django du projet
puis passe la main à `downloader/cli.py`. La CLI utilise ainsi les mêmes services, la même
configuration (.env) et les mêmes cookies que l'interface web.
FFmpeg doit être installé séparément et accessible dans le PATH.

Ce module contient aussi les fonctions partagées avec l'application web : arguments yt-dlp,
sélecteurs de formats, noms de fichiers.

Usage :
    python3 ytmovie.py [URL] [-o DOSSIER] [-n NOM] [--profile mp4|webm|mkv|auto] [-q HAUTEUR]
                       [--cookies-from-browser NAVIGATEUR | --cookies FICHIER] [-y]
"""

from __future__ import annotations

import os
import platform
import re
import shutil
import subprocess
import sys
import unicodedata
import venv
from dataclasses import dataclass
from pathlib import Path
from typing import Any

try:
    from core import platforms
except ImportError:  # lancé comme script (python core/ytmovie.py) : seul le dossier core/ est dans sys.path
    import platforms  # type: ignore[no-redef]

MIN_PYTHON = (3, 12)  # Django 6.1, comme l'application web
SCRIPT_DIR = Path(__file__).resolve().parent
VENV_DIR = SCRIPT_DIR / ".venv"
REQUIREMENTS = SCRIPT_DIR.parent / "requirements.txt"  # les mêmes dépendances que l'application web
QUALITIES = ["360", "480", "720", "1080", "1440", "2160"]
# Nom original de la vidéo, sans identifiant. Le web et la CLI passent presque toujours un nom
# précis (voir `suggest_stem` / `free_stem`) ; ce modèle ne sert qu'en dernier recours.
OUTPUT_TEMPLATE = "%(title)s.%(ext)s"


class YTMovieError(RuntimeError):
    """Erreur d'usage (prérequis, destination…) : la CLI l'affiche et quitte,
    l'application Django la transforme en message pour l'utilisateur."""


def default_download_dir() -> Path:
    """Dossier de sortie : variable YTMOVIE_DIR, sinon selon le système."""
    env = os.environ.get("YTMOVIE_DIR")
    if env:
        return Path(env).expanduser()
    if platform.system() == "Windows":
        return Path.home() / "Downloads" / "Video"
    ext = Path("/mnt/ext0")
    if ext.is_dir() and os.access(ext, os.W_OK | os.X_OK):
        return ext / "Movies"
    return Path.home() / "Videos" / "YouTube"


# --------------------------------------------------------------------------
# Environnement virtuel
# --------------------------------------------------------------------------
def venv_python() -> Path:
    return VENV_DIR / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def in_project_venv() -> bool:
    try:
        return Path(sys.prefix).resolve() == VENV_DIR.resolve()
    except OSError:
        return False


def pip_install(py: Path) -> None:
    cmd = [str(py), "-m", "pip", "install", "--upgrade", "pip"]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if REQUIREMENTS.exists():
        cmd = [str(py), "-m", "pip", "install", "-r", str(REQUIREMENTS)]
    else:
        cmd = [str(py), "-m", "pip", "install", "yt-dlp[default]", "curl_cffi"]
    if subprocess.run(cmd).returncode:
        raise SystemExit(
            "Installation des dépendances impossible. Vérifie ta connexion puis réessaie."
        )


def _dependencies_available(py: Path | None = None) -> bool:
    """Django et yt-dlp sont-ils installés (dans l'interpréteur courant, ou dans `py`) ?"""
    code = "import django, yt_dlp, environ"
    if py is None:
        try:
            exec(code, {})
        except ImportError:
            return False
        return True
    return subprocess.run([str(py), "-c", code], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0


def ensure_environment() -> None:
    """S'assure que les dépendances du projet sont là ; sinon crée .venv, les y installe et relance.

    Si l'interpréteur courant a déjà Django et yt-dlp (environnement du projet activé), il est utilisé
    tel quel."""
    if _dependencies_available():
        return
    if in_project_venv():
        print("Installation des dépendances dans .venv…")
        pip_install(Path(sys.executable))
        return

    py = venv_python()
    if not py.exists():
        print(f"Création de l'environnement local : {VENV_DIR}")
        try:
            venv.EnvBuilder(with_pip=True, clear=VENV_DIR.exists()).create(VENV_DIR)
        except Exception as exc:  # ensurepip/venv absent, droits, etc.
            raise SystemExit(
                f"Création de .venv impossible : {exc}\n"
                "Sous Xubuntu / Ubuntu : sudo apt install python3-venv"
            )
    if not _dependencies_available(py):
        print("Installation des dépendances dans .venv…")
        pip_install(py)

    argv = [str(py), str(Path(__file__).resolve()), *sys.argv[1:]]
    if os.name == "nt":  # os.execv se comporte mal sous Windows
        raise SystemExit(subprocess.call(argv))
    os.execv(str(py), argv)


JS_RUNTIMES = ("deno", "node", "bun", "quickjs")


def find_js_runtime() -> tuple[str, str] | None:
    """Premier moteur JavaScript trouvé dans le PATH : (nom, chemin), sinon None."""
    for name in JS_RUNTIMES:
        path = shutil.which(name)
        if path:
            return name, path
    return None


def js_runtime_args(warn: bool = True) -> list[str]:
    """Active le premier moteur JavaScript trouvé (deno, node, bun, quickjs).

    YouTube en a besoin pour déchiffrer certains formats ; sans lui, yt-dlp
    peut ne voir que des formats de qualité réduite.
    """
    runtime = find_js_runtime()
    if runtime:
        return ["--js-runtimes", f"{runtime[0]}:{runtime[1]}"]
    if warn:
        print(
            "\nAttention : aucun moteur JavaScript (deno, node, bun, quickjs) trouvé.\n"
            "YouTube peut alors proposer moins de formats (qualité réduite).\n"
            "Installe Node.js ou Deno, puis relance le programme."
        )
    return []


def common_args(
    cookies_from_browser: str | None = None,
    cookies: Path | str | None = None,
    warn_no_js: bool = True,
) -> list[str]:
    """Options communes à tous les appels de yt-dlp : moteur JS et cookies."""
    args = js_runtime_args(warn_no_js)
    if cookies_from_browser:
        args += ["--cookies-from-browser", cookies_from_browser]
    elif cookies:
        if not Path(cookies).is_file():
            raise YTMovieError(f"Fichier de cookies introuvable : {cookies}")
        args += ["--cookies", str(cookies)]
    return args


def ffmpeg_available() -> bool:
    try:
        subprocess.run(
            ["ffmpeg", "-version"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
    except (FileNotFoundError, subprocess.CalledProcessError, OSError):
        return False
    return True


def require_ffmpeg() -> None:
    if not ffmpeg_available():
        print(
            "\nFFmpeg est requis.\n"
            "Windows : installe FFmpeg et ajoute son dossier bin au PATH.\n"
            "Xubuntu : sudo apt update && sudo apt install ffmpeg"
        )
        raise SystemExit(1)


# --------------------------------------------------------------------------
# Interaction
# --------------------------------------------------------------------------
def ask(prompt: str) -> str:
    try:
        return input(prompt).strip()
    except EOFError:
        raise SystemExit("\nEntrée interrompue.")


def choose(prompt: str, options: list[str], default: str | None = None) -> str:
    print(f"\n{prompt}")
    for i, item in enumerate(options, 1):
        print(f"  {i}. {item}" + (" (défaut)" if item == default else ""))
    while True:
        value = ask("Choix : ")
        if not value and default is not None:
            return default
        if value.isdigit() and 1 <= int(value) <= len(options):
            return options[int(value) - 1]
        print("Choix invalide.")


def languages(prompt: str, available: list[str], default: list[str] | None = None) -> list[str]:
    """Choix de langues. Entrée : `default` (la sélection préparée par l'analyse), sinon aucune."""
    if not available:
        print(f"\n{prompt} : aucune langue disponible.")
        return []
    default = [lang for lang in (default or []) if lang in available]
    print(f"\n{prompt}")
    for i, lang in enumerate(available, 1):
        print(f"  {i}. {lang}" + (" (défaut)" if lang in default else ""))
    print("  A. Toutes\n  N. Aucune")
    while True:
        value = ask("Sélection (ex. 1,2 / A / N) : ").lower()
        if value == "a":
            return available[:]
        if value == "":
            return default[:]
        if value == "n":
            return []
        try:
            indexes = sorted({int(x.strip()) for x in value.split(",")})
            if indexes and all(1 <= x <= len(available) for x in indexes):
                return [available[x - 1] for x in indexes]
        except ValueError:
            pass
        print("Sélection invalide.")


# --------------------------------------------------------------------------
# Informations vidéo et formats
# --------------------------------------------------------------------------
def lang_key(code: str) -> tuple[bool, str]:
    return (not code.lower().startswith("fr"), code.lower())


def ordered_languages(items: dict[str, Any]) -> list[str]:
    # « live_chat » n'est pas un sous-titre exploitable
    return sorted((k for k in items if k != "live_chat"), key=lang_key)


def audio_languages(info: dict[str, Any]) -> list[str]:
    """Langues audio réellement présentes dans les formats, français en premier."""
    found = {
        str(f["language"])
        for f in info.get("formats", [])
        if f.get("language") and f.get("acodec") not in (None, "none")
    }
    return sorted(found, key=lang_key)


@dataclass(frozen=True)
class Profile:
    """Famille de formats proposée à l'utilisateur (conteneur + codecs)."""

    key: str
    label: str
    container: str | None  # None : yt-dlp choisit le conteneur de fusion
    video_codec: str | None  # préfixe du vcodec, ex. « avc1 »
    video_ext: str | None
    audio_codec: str | None  # préfixe de l'acodec, ex. « mp4a »
    audio_ext: str | None


PROFILES: dict[str, Profile] = {
    p.key: p
    for p in (
        Profile("mp4", "MP4 (H.264 + AAC)", "mp4", "avc1", "mp4", "mp4a", "m4a"),
        Profile("webm", "WebM (VP9 + Opus)", "webm", "vp0?9", "webm", "opus", "webm"),
        Profile("mkv", "MKV (AV1 + Opus)", "mkv", "av01", "mp4", "opus", "webm"),
        Profile("auto", "Automatique (meilleure qualité)", None, None, None, None, None),
    )
}
DEFAULT_PROFILE = "mp4"


def format_selector(
    height: str | int, audio_lang: str | None, profile: str = DEFAULT_PROFILE
) -> str:
    """Sélecteur yt-dlp : format préféré d'abord, puis replis successifs.

    Avec le profil par défaut (MP4 / H.264 / AAC), le résultat est celui de la CLI.
    """
    prof = PROFILES[profile]
    if prof.video_codec is None:  # « auto » : le meilleur, sans contrainte de codec
        auto = [f"bv*[height<=?{height}]+ba/b[height<=?{height}]"]
        if audio_lang:
            auto.insert(0, f"bv*[height<=?{height}]+ba[language^={audio_lang}]")
        return "/".join(auto)
    # Le préfixe de codec est une expression régulière pour VP9 (« vp9 » ou « vp09 »).
    if prof.video_codec == "avc1":
        vcodec = "[vcodec^=avc1]"
    else:
        vcodec = f"[vcodec~='^{prof.video_codec}']"
    video_ext = f"[ext={prof.video_ext}]"
    media_video = f"bv*[height<={height}]{video_ext}{vcodec}"
    codec_video = f"bv*[height<={height}]{vcodec}"
    audio = f"ba[ext={prof.audio_ext}][acodec^={prof.audio_codec}]"
    choices = []
    if audio_lang:
        choices.append(
            f"{media_video}+ba[language^={audio_lang}][ext={prof.audio_ext}][acodec^={prof.audio_codec}]"
        )
    choices += [
        f"{media_video}+{audio}",
        f"{media_video}+ba",
        f"{codec_video}+ba",
        f"b[height<={height}]{video_ext}{vcodec}",
        # Replis : tout codec, hauteur inconnue acceptée (« <=? »)
        f"bv*[height<=?{height}]+ba",
        f"b[height<=?{height}]",
    ]
    return "/".join(choices)


def subtitle_languages(info: dict[str, Any]) -> tuple[list[str], list[str]]:
    """(sous-titres manuels, sous-titres automatiques) disponibles, français en premier."""
    return (
        ordered_languages(info.get("subtitles") or {}),
        ordered_languages(info.get("automatic_captions") or {}),
    )


def build_subtitle_args(manual: list[str], automatic: list[str]) -> list[str]:
    """Options yt-dlp pour les langues choisies (conversion en SRT)."""
    langs = list(dict.fromkeys([*manual, *automatic]))  # dédoublonne, garde l'ordre
    if not langs:
        return []
    args = ["--sub-langs", ",".join(langs), "--convert-subs", "srt"]
    if manual:
        args.append("--write-subs")
    if automatic:
        args.append("--write-auto-subs")
    return args


def check_destination(path: Path) -> None:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".ytmovie-write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        raise YTMovieError(f"Destination inaccessible ({path}) : {exc}")


# --------------------------------------------------------------------------
# Nom du fichier
# --------------------------------------------------------------------------
# Un système de fichiers limite la longueur d'un *nom* (pas du chemin) : 255 octets
# UTF-8 sur ext4, btrfs, xfs, APFS ; 143 sur eCryptfs (dossier personnel chiffré) ;
# 255 unités UTF-16 sur NTFS. Dépasser la limite donne « [Errno 36] File name too long ».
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


class FilenameError(YTMovieError):
    """Nom de fichier ou longueur de destination inutilisable (message destiné à l'utilisateur)."""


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


def fs_name_max(directory: Path) -> int:
    """Longueur maximale d'un nom de fichier dans ce dossier (ou son plus proche parent existant)."""
    probe = next((p for p in (directory, *directory.parents) if p.exists()), directory)
    try:
        value = os.pathconf(probe, "PC_NAME_MAX")  # absent sous Windows
    except (AttributeError, ValueError, OSError):
        return DEFAULT_NAME_MAX
    return value if isinstance(value, int) and value > 0 else DEFAULT_NAME_MAX


def stem_limit(directory: Path) -> int:
    """Longueur maximale du nom choisi (sans extension) pour ce dossier de destination."""
    limit = fs_name_max(directory)
    if os.name == "nt":  # Windows limite aussi le chemin complet
        limit = min(limit, WINDOWS_PATH_MAX - len(str(directory)) - 1)
    limit -= NAME_OVERHEAD
    if limit < MIN_STEM:
        raise FilenameError(
            f"Le dossier de destination ({directory}) a un chemin trop long : il ne reste pas "
            "assez de place pour le nom du fichier. Choisissez un dossier moins profond "
            "(YTMOVIE_DIR)."
        )
    return limit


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


# Ce que yt-dlp écrit après le nom choisi : « .mp4 », « .fr.srt », « .f137.mp4.part », « .temp.mp4 »…
_MEDIA_EXT = "|".join(sorted(KNOWN_EXTENSIONS - {"part", "ytdl", "temp"}))
_OWN_FILE = re.compile(
    rf"^(?:(?:[a-z]{{2,3}}(?:-[a-z0-9]{{2,8}})*|f[\w-]+|temp)\.)?(?:{_MEDIA_EXT})(?:\.(?:part|ytdl)[\w.-]*)?$",
    re.IGNORECASE,
)
CASE_INSENSITIVE_FS = os.name == "nt" or sys.platform == "darwin"
MAX_FREE_NAME_TRIES = 999


def files_with_stem(directory: Path, stem: str) -> list[str]:
    """Fichiers de `directory` déjà nommés « stem.* » (vidéo, sous-titres, fichiers partiels).
    Dossier absent : liste vide. Les autres erreurs d'accès (OSError) remontent."""
    wanted = stem.casefold() if CASE_INSENSITIVE_FS else stem
    found: list[str] = []
    try:
        with os.scandir(directory) as entries:
            for entry in entries:
                name = entry.name.casefold() if CASE_INSENSITIVE_FS else entry.name
                if name.startswith(wanted + ".") and _OWN_FILE.match(name[len(wanted) + 1 :]):
                    found.append(entry.name)
    except FileNotFoundError:
        return []
    return sorted(found)


def free_stem(directory: Path, stem: str, limit: int) -> str:
    """Premier nom libre : `stem`, sinon « stem (2) », « stem (3) »… (jamais d'identifiant).
    Évite qu'une autre vidéo de même titre soit confondue avec un fichier déjà présent."""
    candidate = stem
    for number in range(2, MAX_FREE_NAME_TRIES + 2):
        if not files_with_stem(directory, candidate):
            return candidate
        suffix = f" ({number})"
        candidate = fit_stem(stem, max(1, limit - measure(suffix))) + suffix
    raise FilenameError(f"Trop de fichiers portent déjà le nom « {stem} » dans {directory}.")


def download_arguments(
    url: str,
    download_dir: Path,
    quality: str | int,
    audio_lang: str | None,
    subtitle_args: list[str],
    profile: str = DEFAULT_PROFILE,
    newline: bool = False,
    filename: str | None = None,
    platform_key: str | None = None,
) -> list[str]:
    """Arguments yt-dlp du téléchargement, partagés par la CLI et l'application Django.

    `filename` : nom choisi, sans extension (déjà validé par `normalize_stem`). Sans lui,
    le modèle historique « Titre [ID].ext » de la CLI est conservé tel quel.
    `platform_key` : plateforme de l'URL (voir `platforms`) ; elle règle les pauses entre
    requêtes. Sans elle, ce sont les valeurs historiques (YouTube).
    """
    prof = PROFILES[profile]
    template = OUTPUT_TEMPLATE
    if filename is not None:
        # « % » est spécial dans un modèle yt-dlp : on le double ; l'extension reste celle du format.
        template = filename.replace("%", "%%") + ".%(ext)s"
    # Le dossier aussi peut contenir un « % » (ex. « Vidéos 100% »).
    output = str(Path(str(download_dir).replace("%", "%%")) / template)
    return [
        "--no-playlist",
        "--windows-filenames",
        "-f",
        format_selector(quality, audio_lang, profile),
        *(["--merge-output-format", prof.container] if prof.container else []),
        "-o",
        output,
        *platforms.get(platform_key).pacing_args,
        "--retries",
        "10",
        "--fragment-retries",
        "10",
        *(["--newline"] if newline else []),
        *subtitle_args,
        url,
    ]


# --------------------------------------------------------------------------
# Programme principal
# --------------------------------------------------------------------------
def bootstrap_django() -> None:
    """Charge l'application Django du projet (réglages, .env, base) pour la CLI.

    La CLI n'a pas de logique propre : elle utilise les services de l'interface web (`downloader/`),
    donc la même configuration (.env), les mêmes cookies (importés dans l'interface ou indiqués dans
    .env), les mêmes noms de fichiers et les mêmes messages d'erreur."""
    root = SCRIPT_DIR.parent
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    os.environ.setdefault("YTMOVIE_CLI", "1")  # pas de serveur web : la clé secrète n'est pas exigée
    import django

    django.setup()
    from django.core.management import call_command
    from django.db import connection
    from django.db.migrations.executor import MigrationExecutor

    executor = MigrationExecutor(connection)
    if executor.migration_plan(executor.loader.graph.leaf_nodes()):
        print("Initialisation de la base de données (migrate)…")
        call_command("migrate", interactive=False, verbosity=0)


def run_cli() -> None:
    if sys.version_info < MIN_PYTHON:
        raise SystemExit("Python %d.%d ou supérieur est requis." % MIN_PYTHON)
    ensure_environment()
    bootstrap_django()
    from downloader import cli

    raise SystemExit(cli.main())


def main() -> None:
    try:
        run_cli()
    except YTMovieError as exc:
        raise SystemExit(str(exc))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrompu.")
        raise SystemExit(130)
