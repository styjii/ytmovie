"""python manage.py ytmovie [URL] : le téléchargeur en ligne de commande (voir downloader/cli.py)."""

from __future__ import annotations

from django.core.management.base import BaseCommand

from downloader import cli


class Command(BaseCommand):
    help = "Télécharge une vidéo YouTube ou Facebook avec les mêmes options et les mêmes cookies que l'interface web."

    def add_arguments(self, parser) -> None:
        cli.add_arguments(parser)

    def handle(self, *args, **options) -> None:
        import argparse

        code = cli.run(argparse.Namespace(**{k: v for k, v in options.items() if k in cli.ARGUMENT_NAMES}))
        if code:
            raise SystemExit(code)
