#!/usr/bin/env python3
"""Cross-platform YouTube and Facebook downloader: Windows, Linux and Xubuntu.

CLI launcher: it uses the project virtual environment (`.venv` at the ROOT, the one of
`python manage.py`), creates it and installs `requirements.txt` if needed, loads the Django
application then hands over to `downloader/cli.py`. The CLI thus has the same dependencies,
configuration (.env), services and cookies as the web UI. FFmpeg must be installed separately (PATH).

Layout of `core/`:

errors.py       YTMovieError, FilenameError
platforms.py    Platform (YouTube, Facebook) and detection functions
formats.py      Profile (abstract) and its specialisations, languages, subtitles
filenames.py    naming rules, DestinationDirectory
command.py      common yt-dlp options, DownloadCommand
tools.py        FFmpeg and JavaScript runtime
mediacheck.py   MP4 (H.264 + AAC) check and conversion
hardware.py     cores and memory, performance settings
console.py      terminal questions
environment.py  .venv, dependencies, Django start-up
ytmovie.py      this file: entry point (launcher)

Usage: see USAGE below, or `python3 ytmovie.py --help` once the environment is ready.
"""

from __future__ import annotations

import sys
from pathlib import Path

if not __package__:  # run as a script (python core/ytmovie.py): only core/ is in sys.path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.environment import (
    bootstrap_django,
    check_python_version,
    ensure_environment,
    environment_ready,
    reset_environment,
    update_dependencies,
)
from core.errors import YTMovieError

EXIT_ERROR, EXIT_INTERRUPTED = 1, 130
# Shown when help is requested before the environment is installed: do not create
# 200 MB of dependencies to display help.
USAGE = """\
Usage :
  ytmovie [URL] [-o DOSSIER] [-n NOM] [--profile mp4|webm|mkv|auto] [-q HAUTEUR]
          [--audio-lang CODE] [--subs CODES] [--auto-subs CODES]
          [--cookies-from-browser NAVIGATEUR | --cookies FICHIER] [-y]
  ytmovie --update   prépare ou met à jour l'environnement (.venv à la racine du projet) et yt-dlp
  ytmovie --reset    supprime .venv (recréé au prochain lancement)

L'environnement n'est pas encore installé : la description détaillée de chaque option s'affichera
dès qu'il le sera (après --update, ou au premier téléchargement).
"""
LAUNCHER_EPILOG = (
    "Outils du lanceur (seuls sur la ligne de commande) :\n"
    "  --update   prépare ou met à jour .venv (à la racine du projet) et yt-dlp\n"
    "  --reset    supprime .venv (recréé au prochain lancement)"
)


def run_cli(argv: list[str]) -> int:
    """Prepare the environment, then run the CLI. Return the exit code."""
    check_python_version()
    from core.tools import require_ffmpeg  # after the version check: this module requires Python 3.12

    if argv == ["--update"]:
        update_dependencies()
        return 0
    if argv == ["--reset"]:
        reset_environment()
        return 0
    help_requested = any(arg in ("-h", "--help") for arg in argv)
    if help_requested and not environment_ready():
        print(USAGE)
        return 0
    if not help_requested:
        require_ffmpeg()  # before installing anything: no point preparing .venv without FFmpeg
    ensure_environment(Path(__file__))
    bootstrap_django()
    from downloader import cli

    return cli.main(argv, launcher_epilog=LAUNCHER_EPILOG)


def main(argv: list[str] | None = None) -> None:
    try:
        code = run_cli(sys.argv[1:] if argv is None else argv)
    except YTMovieError as exc:
        print(f"\nErreur : {exc}", file=sys.stderr)  # same presentation as downloader.cli
        code = EXIT_ERROR
    raise SystemExit(code)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrompu.", file=sys.stderr)
        raise SystemExit(EXIT_INTERRUPTED)
