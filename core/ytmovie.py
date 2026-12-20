#!/usr/bin/env python3
"""Téléchargeur YouTube et Facebook multiplateforme : Windows, Linux et Xubuntu.

Lanceur de la CLI : il utilise l'environnement virtuel du projet (`.venv` à la RACINE, celui de
`python manage.py`), le crée et y installe `requirements.txt` si besoin, charge l'application Django
puis passe la main à `downloader/cli.py`. La CLI a ainsi les mêmes dépendances, la même configuration
(.env), les mêmes services et les mêmes cookies que l'interface web et que `python manage.py ytmovie`,
qui exécute le même code (`downloader.cli.run`). FFmpeg doit être installé séparément (PATH).

Organisation de `core/` :

    errors.py       YTMovieError, FilenameError
    platforms.py    Platform (YouTube, Facebook) et fonctions de détection
    formats.py      Profile (abstraite) et ses spécialisations, langues, sous-titres
    filenames.py    règles de nommage, DestinationDirectory
    command.py      options communes yt-dlp, DownloadCommand
    tools.py        FFmpeg et moteur JavaScript
    mediacheck.py   vérification et conversion MP4 (H.264 + AAC)
    hardware.py     cœurs et mémoire, réglages de performance
    console.py      questions dans le terminal
    environment.py  .venv, dépendances, démarrage de Django
    ytmovie.py      ce fichier : point d'entrée (lanceur)

Usage : voir USAGE ci-dessous, ou `python3 ytmovie.py --help` une fois l'environnement prêt.
"""

from __future__ import annotations

import sys
from pathlib import Path

if not __package__:  # lancé comme script (python core/ytmovie.py) : seul le dossier core/ est dans sys.path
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
# Affiché quand l'aide est demandée alors que l'environnement n'est pas encore installé : on ne
# crée pas 200 Mo de dépendances pour afficher de l'aide.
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
    """Prépare l'environnement puis lance la CLI. Renvoie le code de sortie."""
    check_python_version()
    from core.tools import require_ffmpeg  # après le contrôle de version : ce module demande Python 3.12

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
        require_ffmpeg()  # avant d'installer quoi que ce soit : inutile de préparer .venv sans FFmpeg
    ensure_environment(Path(__file__))
    bootstrap_django()
    from downloader import cli

    return cli.main(argv, launcher_epilog=LAUNCHER_EPILOG)


def main(argv: list[str] | None = None) -> None:
    try:
        code = run_cli(sys.argv[1:] if argv is None else argv)
    except YTMovieError as exc:
        print(f"\nErreur : {exc}", file=sys.stderr)  # même présentation que downloader.cli
        code = EXIT_ERROR
    raise SystemExit(code)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrompu.", file=sys.stderr)
        raise SystemExit(EXIT_INTERRUPTED)
