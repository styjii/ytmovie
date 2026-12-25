"""python manage.py ytmovie [URL] : le téléchargeur en ligne de commande (voir downloader/cli.py).

Même programme que `core/ytmovie.py` et `core/ytmovie.sh` : les arguments viennent de
`cli.add_arguments` et l'exécution de `cli.run`, qui valide la configuration, prépare la base de
données et présente les erreurs. Seuls changent l'environnement (celui dans lequel `manage.py` est
lancé, normalement `.venv`) et les options que Django ajoute à toute commande (--settings, -v…).
"""

from __future__ import annotations

import argparse

from django.core.management.base import BaseCommand

from downloader import cli


class Command(BaseCommand):
    help = cli.DESCRIPTION
    # Les vérifications système de Django ne s'appliquent pas à cette commande : `cli.run` applique
    # celles du téléchargeur (FFmpeg, configuration .env), exactement comme le lanceur.
    requires_system_checks = []  # pyright: ignore[reportAssignmentType]  (Django accepte une liste ; le stub dit « str »)

    def create_parser(self, prog_name, subcommand, **kwargs):
        kwargs.setdefault("epilog", cli.EPILOG)
        return super().create_parser(prog_name, subcommand, **kwargs)

    def add_arguments(self, parser) -> None:
        cli.add_arguments(parser)

    def handle(self, *args, **options) -> None:
        code = cli.run(argparse.Namespace(**{k: v for k, v in options.items() if k in cli.ARGUMENT_NAMES}))
        if code:
            raise SystemExit(code)
