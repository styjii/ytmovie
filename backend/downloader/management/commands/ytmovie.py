"""python manage.py ytmovie [URL]: the command-line downloader (see downloader/cli.py).

Same program as `core/ytmovie.py` and `core/ytmovie.sh`: arguments come from `cli.add_arguments` and
execution from `cli.run`. Only the environment and the options Django adds to every command differ.
"""

from __future__ import annotations

import argparse

from django.core.management.base import BaseCommand

from downloader import cli


class Command(BaseCommand):
    help = cli.DESCRIPTION
    # Django system checks do not apply to this command: `cli.run` applies the downloader's own
    # (FFmpeg, .env configuration), exactly like the launcher.
    requires_system_checks = []  # pyright: ignore[reportAssignmentType]  (Django accepts a list; the stub says "str")

    def create_parser(self, prog_name, subcommand, **kwargs):
        kwargs.setdefault("epilog", cli.EPILOG)
        return super().create_parser(prog_name, subcommand, **kwargs)

    def add_arguments(self, parser) -> None:
        cli.add_arguments(parser)

    def handle(self, *args, **options) -> None:
        code = cli.run(argparse.Namespace(**{k: v for k, v in options.items() if k in cli.ARGUMENT_NAMES}))
        if code:
            raise SystemExit(code)
