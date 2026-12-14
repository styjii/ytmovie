#!/usr/bin/env python3
"""Téléchargeur YouTube et Facebook multiplateforme : Windows, Linux et Xubuntu.

Lanceur de la CLI : il prépare l'environnement (crée .venv à côté du script et y installe les
dépendances du projet si l'interpréteur courant ne les a pas), charge l'application Django du projet
puis passe la main à `downloader/cli.py`. La CLI utilise ainsi les mêmes services, la même
configuration (.env) et les mêmes cookies que l'interface web.
FFmpeg doit être installé séparément et accessible dans le PATH.

Organisation de `core/` :

    errors.py       YTMovieError, FilenameError
    platforms.py    Platform (YouTube, Facebook) et fonctions de détection
    formats.py      Profile (abstraite) et ses spécialisations, langues, sous-titres
    filenames.py    règles de nommage, DestinationDirectory
    command.py      options communes yt-dlp, DownloadCommand
    tools.py        FFmpeg et moteur JavaScript
    mediacheck.py   vérification et conversion MP4 (H.264 + AAC)
    console.py      questions dans le terminal
    environment.py  .venv, démarrage de Django
    ytmovie.py      ce fichier : point d'entrée

Usage :
    python3 ytmovie.py [URL] [-o DOSSIER] [-n NOM] [--profile mp4|webm|mkv|auto] [-q HAUTEUR]
                       [--cookies-from-browser NAVIGATEUR | --cookies FICHIER] [-y]
"""

from __future__ import annotations

import sys
from pathlib import Path

if not __package__:  # lancé comme script (python core/ytmovie.py) : seul le dossier core/ est dans sys.path
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.environment import bootstrap_django, check_python_version, ensure_environment
from core.errors import YTMovieError


def run_cli() -> None:
    check_python_version()
    ensure_environment(Path(__file__))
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
