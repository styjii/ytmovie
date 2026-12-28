"""Gateway to yt-dlp: common options, silent logger, hooks.

Arguments come from `core.command` (the same command line as the CLI); `yt_dlp.parse_options` turns
them into Python API options, so progress hooks can be attached without duplicating download logic.
"""

from __future__ import annotations

from typing import Any


from core.command import common_args
from core.errors import YTMovieError

from ..errors import AppError, clean_message


class CollectingLogger:
    """yt-dlp logger that prints nothing and keeps the latest messages."""

    def __init__(self, keep: int = 30) -> None:
        self.lines: list[str] = []  # cleaned warnings and errors, oldest first
        self.errors: list[str] = []  # subset that yt-dlp reported as errors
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

    def debug(self, msg: object) -> None:  # yt-dlp also sends information here
        pass

    def info(self, msg: object) -> None:
        pass

    def warning(self, msg: object) -> None:
        self._add(msg)

    def error(self, msg: object) -> None:
        self._add(msg, error=True)


def build_ydl_opts(args: list[str], source=None) -> tuple[Any, CollectingLogger]:
    """Return yt-dlp API options for a list of CLI arguments.

    `source`: cookie source chosen by `services.cookies` (no cookie when absent).
    """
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
    # --ignore-config: do not inherit a personal yt-dlp.conf (output, proxy, etc.),
    # so that behaviour is the same on every machine.
    argv = ["--ignore-config", *common, *args]
    try:
        parsed = yt_dlp.parse_options(argv)
    except SystemExit:  # optparse exits instead of raising
        raise AppError(
            "config_error",
            "Les options yt-dlp sont invalides. Vérifiez la configuration des cookies "
            "(Paramètres > Cookies, ou YTMOVIE_COOKIES_FROM_BROWSER dans .env).",
            status=500,
        ) from None
    logger = CollectingLogger()
    opts = dict(parsed.ydl_opts)
    opts.update(
        # The CLI ignores errors by default; here they must raise,
        # or the real cause (private video, network, anti-bot) would be lost.
        ignoreerrors=False,
        quiet=True,
        no_warnings=True,
        noprogress=True,
        logger=logger,
        color={"stdout": "no_color", "stderr": "no_color"},
    )
    return opts, logger
