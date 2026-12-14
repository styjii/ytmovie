"""Passerelle vers yt-dlp : options communes, journal silencieux, hooks.

Les arguments viennent de `core.command` (la même ligne de commande que la CLI) ;
`yt_dlp.parse_options` les convertit en options pour l'API Python, ce qui permet
d'y brancher des hooks de progression sans dupliquer la logique de téléchargement.
"""

from __future__ import annotations

from django.conf import settings

from core.command import common_args
from core.errors import YTMovieError

from ..errors import AppError, clean_message


class CollectingLogger:
    """Logger yt-dlp qui ne parle pas sur la console et garde les derniers messages."""

    def __init__(self, keep: int = 30) -> None:
        self.lines: list[str] = []  # avertissements et erreurs, nettoyés, du plus ancien au plus récent
        self.errors: list[str] = []  # sous-ensemble : ce que yt-dlp a signalé comme erreur
        self._keep = keep

    def _add(self, msg: object, error: bool = False) -> None:
        line = clean_message(msg)
        if not line:
            return
        self.lines.append(line)
        del self.lines[: -self._keep]
        if error:
            self.errors.append(line)
            del self.errors[: -self._keep]

    def debug(self, msg: object) -> None:  # yt-dlp envoie aussi l'info ici
        pass

    def info(self, msg: object) -> None:
        pass

    def warning(self, msg: object) -> None:
        self._add(msg)

    def error(self, msg: object) -> None:
        self._add(msg, error=True)


def build_ydl_opts(args: list[str], source=None) -> tuple[dict, CollectingLogger]:
    """Options de l'API yt-dlp pour une liste d'arguments de la CLI.

    `source` : source de cookies choisie par `services.cookies` (aucun cookie si absente)."""
    import yt_dlp

    try:
        common = common_args(
            cookies_from_browser=getattr(source, "browser_spec", None),
            cookies=getattr(source, "file_path", None),
            warn_no_js=False,
        )
    except YTMovieError:
        raise AppError(
            "config_error",
            "Le fichier de cookies indiqué dans .env est introuvable.",
            status=500,
        ) from None
    # --ignore-config : on n'hérite pas d'un yt-dlp.conf personnel (sortie, proxy…),
    # pour que le comportement soit le même sur toutes les machines.
    argv = ["--ignore-config", *common, *args]
    try:
        parsed = yt_dlp.parse_options(argv)
    except SystemExit:  # optparse quitte au lieu de lever une exception
        raise AppError(
            "config_error",
            "Les options yt-dlp sont invalides. Vérifiez la configuration des cookies "
            "(Paramètres > Cookies, ou YTMOVIE_COOKIES_FROM_BROWSER dans .env).",
            status=500,
        ) from None
    logger = CollectingLogger()
    opts = dict(parsed.ydl_opts)
    opts.update(
        # La CLI ignore les erreurs par défaut ; ici on veut les recevoir en exception,
        # sinon la cause réelle (vidéo privée, réseau, anti-robot) serait perdue.
        ignoreerrors=False,
        quiet=True,
        no_warnings=True,
        noprogress=True,
        logger=logger,
        color={"stdout": "no_color", "stderr": "no_color"},
    )
    return opts, logger
