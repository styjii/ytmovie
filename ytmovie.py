#!/usr/bin/env python3
"""YouTube Downloader multiplateforme : Windows, Linux et Xubuntu.

Crée automatiquement .venv à côté du script et y installe yt-dlp.
FFmpeg doit être installé séparément et accessible dans le PATH.

Usage :
    python3 ytmovie.py [URL] [-o DOSSIER] [--cookies-from-browser NAVIGATEUR | --cookies FICHIER]
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import venv
from pathlib import Path
from typing import Any

MIN_PYTHON = (3, 10)
SCRIPT_DIR = Path(__file__).resolve().parent
VENV_DIR = SCRIPT_DIR / ".venv"
REQUIREMENTS = SCRIPT_DIR / "requirements.txt"
QUALITIES = ["360", "480", "720", "1080", "1440", "2160"]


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
        raise SystemExit("Installation de yt-dlp impossible. "
                         "Vérifie ta connexion puis réessaie.")


def ensure_yt_dlp() -> None:
    """Crée .venv si besoin, y installe yt-dlp, puis relance le script dedans."""
    if in_project_venv():
        try:
            import yt_dlp  # noqa: F401
        except ImportError:
            print("Installation de yt-dlp dans .venv…")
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
                "Sous Xubuntu / Ubuntu : sudo apt install python3-venv")
    ok = subprocess.run([str(py), "-c", "import yt_dlp"],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if ok.returncode:
        print("Installation de yt-dlp dans .venv…")
        pip_install(py)

    argv = [str(py), str(Path(__file__).resolve()), *sys.argv[1:]]
    if os.name == "nt":  # os.execv se comporte mal sous Windows
        raise SystemExit(subprocess.call(argv))
    os.execv(str(py), argv)


# Options communes à tous les appels de yt-dlp (moteur JS, cookies), remplies dans main().
COMMON_ARGS: list[str] = []
JS_RUNTIMES = ("deno", "node", "bun", "quickjs")


def js_runtime_args() -> list[str]:
    """Active le premier moteur JavaScript trouvé (deno, node, bun, quickjs).

    YouTube en a besoin pour déchiffrer certains formats ; sans lui, yt-dlp
    peut ne voir que des formats de qualité réduite.
    """
    for name in JS_RUNTIMES:
        path = shutil.which(name)
        if path:
            return ["--js-runtimes", f"{name}:{path}"]
    print("\nAttention : aucun moteur JavaScript (deno, node, bun, quickjs) trouvé.\n"
          "YouTube peut alors proposer moins de formats (qualité réduite).\n"
          "Installe Node.js ou Deno, puis relance le programme.")
    return []


def run_ytdlp(args: list[str], capture: bool = False) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-m", "yt_dlp", *COMMON_ARGS, *args],
                          text=True, encoding="utf-8", errors="replace",
                          capture_output=capture)


def require_ffmpeg() -> None:
    try:
        subprocess.run(["ffmpeg", "-version"], stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, check=True)
    except (FileNotFoundError, subprocess.CalledProcessError, OSError):
        print("\nFFmpeg est requis.\n"
              "Windows : installe FFmpeg et ajoute son dossier bin au PATH.\n"
              "Xubuntu : sudo apt update && sudo apt install ffmpeg")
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


def languages(prompt: str, available: list[str]) -> list[str]:
    if not available:
        print(f"\n{prompt} : aucune langue disponible.")
        return []
    print(f"\n{prompt}")
    for i, lang in enumerate(available, 1):
        print(f"  {i}. {lang}")
    print("  A. Toutes\n  N. Aucune")
    while True:
        value = ask("Sélection (ex. 1,2 / A / N) : ").lower()
        if value == "a":
            return available[:]
        if value in ("", "n"):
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
def video_info(url: str) -> dict[str, Any]:
    print("\nAnalyse de la vidéo et des langues…")
    result = run_ytdlp(["--no-warnings", "--no-playlist", "--skip-download",
                        "--dump-single-json", url], True)
    if result.returncode or not result.stdout.strip():
        raise SystemExit(result.stderr.strip() or "Impossible de récupérer les informations.")
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError:
        raise SystemExit("Informations reçues illisibles.")


def lang_key(code: str) -> tuple[bool, str]:
    return (not code.lower().startswith("fr"), code.lower())


def ordered_languages(items: dict[str, Any]) -> list[str]:
    # « live_chat » n'est pas un sous-titre exploitable
    return sorted((k for k in items if k != "live_chat"), key=lang_key)


def select_audio(info: dict[str, Any]) -> str | None:
    found = {str(f["language"]) for f in info.get("formats", [])
             if f.get("language") and f.get("acodec") not in (None, "none")}
    available = sorted(found, key=lang_key)
    if not available:
        print("\nLangue audio non indiquée par YouTube : meilleure piste automatique.")
        return None
    selected = languages("Langue audio (français en premier)", available)
    if not selected or len(selected) == len(available):
        return None
    if len(selected) > 1:
        print("Une seule langue sera priorisée : la première sélectionnée.")
    return selected[0]


def format_selector(height: str, audio_lang: str | None) -> str:
    """Sélecteur yt-dlp : MP4/H.264 + AAC d'abord, puis replis successifs."""
    mp4_video = f"bv*[height<={height}][ext=mp4][vcodec^=avc1]"
    avc_video = f"bv*[height<={height}][vcodec^=avc1]"
    aac_audio = "ba[ext=m4a][acodec^=mp4a]"
    choices = []
    if audio_lang:
        choices.append(f"{mp4_video}+ba[language^={audio_lang}][ext=m4a][acodec^=mp4a]")
    choices += [
        f"{mp4_video}+{aac_audio}",
        f"{mp4_video}+ba",
        f"{avc_video}+ba",
        f"b[height<={height}][ext=mp4][vcodec^=avc1]",
        # Replis : tout codec, hauteur inconnue acceptée (« <=? »)
        f"bv*[height<=?{height}]+ba",
        f"b[height<=?{height}]",
    ]
    return "/".join(choices)


def subtitle_arguments(info: dict[str, Any]) -> list[str]:
    manual = info.get("subtitles") or {}
    automatic = info.get("automatic_captions") or {}
    mode = choose("Type de sous-titres",
                  ["Aucun", "Manuels", "Automatiques", "Manuels et automatiques"],
                  "Manuels")
    langs: list[str] = []
    want_manual = want_auto = False
    if mode in ("Manuels", "Manuels et automatiques"):
        chosen = languages("Sous-titres manuels", ordered_languages(manual))
        want_manual = bool(chosen)
        langs += chosen
    if mode in ("Automatiques", "Manuels et automatiques"):
        chosen = languages("Sous-titres automatiques", ordered_languages(automatic))
        want_auto = bool(chosen)
        langs += chosen
    langs = list(dict.fromkeys(langs))  # dédoublonne en gardant l'ordre
    if not langs:
        return []
    args = ["--sub-langs", ",".join(langs), "--convert-subs", "srt"]
    if want_manual:
        args.append("--write-subs")
    if want_auto:
        args.append("--write-auto-subs")
    return args


def check_destination(path: Path) -> None:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".ytmovie-write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
    except OSError as exc:
        raise SystemExit(f"Destination inaccessible ({path}) : {exc}")


# --------------------------------------------------------------------------
# Programme principal
# --------------------------------------------------------------------------
def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Télécharge une vidéo YouTube en MP4 (H.264/AAC) avec sous-titres SRT.")
    parser.add_argument("url", nargs="?", help="URL de la vidéo (sinon demandée au lancement)")
    parser.add_argument("-o", "--output", type=Path,
                        help="dossier de destination (défaut : selon le système, ou $YTMOVIE_DIR)")
    auth = parser.add_mutually_exclusive_group()
    auth.add_argument("--cookies-from-browser", metavar="NAVIGATEUR",
                      help="lit les cookies d'un navigateur (firefox, chrome, chromium, brave, edge…) ; "
                           "utile si YouTube demande de confirmer que vous n'êtes pas un robot")
    auth.add_argument("--cookies", type=Path, metavar="FICHIER",
                      help="fichier de cookies au format Netscape (cookies.txt)")
    return parser.parse_args()


def main() -> None:
    if sys.version_info < MIN_PYTHON:
        raise SystemExit("Python %d.%d ou supérieur est requis." % MIN_PYTHON)
    args_cli = parse_args()
    ensure_yt_dlp()
    require_ffmpeg()

    COMMON_ARGS.extend(js_runtime_args())
    if args_cli.cookies_from_browser:
        COMMON_ARGS.extend(["--cookies-from-browser", args_cli.cookies_from_browser])
    elif args_cli.cookies:
        if not args_cli.cookies.is_file():
            raise SystemExit(f"Fichier de cookies introuvable : {args_cli.cookies}")
        COMMON_ARGS.extend(["--cookies", str(args_cli.cookies)])

    download_dir = (args_cli.output.expanduser() if args_cli.output
                    else default_download_dir())
    print("=" * 58 + "\n YouTube Downloader — MP4 compatible\n" + "=" * 58)
    url = args_cli.url or ask("\nURL YouTube : ")
    if not url:
        raise SystemExit("URL vide.")
    info = video_info(url)
    print(f"\nTitre : {info.get('title', 'Sans titre')}")
    quality = choose("Résolution maximale", QUALITIES, "480")
    audio_lang = select_audio(info)
    subtitle_args = subtitle_arguments(info)

    check_destination(download_dir)
    print(f"\nDestination : {download_dir}")
    print("Priorité : MP4 H.264 + AAC pour une bonne compatibilité.")
    print("Si ces codecs ne sont pas disponibles, yt-dlp peut utiliser une solution de repli.")
    if ask("\nLancer le téléchargement ? [O/n] : ").lower() not in ("", "o", "oui", "y", "yes"):
        print("Annulé.")
        return

    cmd = ["--no-playlist", "--windows-filenames",
           "-f", format_selector(quality, audio_lang),
           "--merge-output-format", "mp4",
           "-o", str(download_dir / "%(title)s [%(id)s].%(ext)s"),
           "--sleep-requests", "2", "--sleep-subtitles", "5",
           "--retries", "10", "--fragment-retries", "10",
           *([] if sys.stdout.isatty() else ["--newline"]),  # une seule ligne de progression en terminal
           *subtitle_args, url]
    print("\nTéléchargement en cours…\n")
    if run_ytdlp(cmd).returncode:
        raise SystemExit("\nÉchec. Consulte les messages affichés ci-dessus.")
    print(f"\nTerminé. Fichiers enregistrés dans : {download_dir}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrompu.")
        raise SystemExit(130)
