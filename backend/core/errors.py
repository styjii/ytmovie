"""Common exceptions of `core/`: a short hierarchy without external dependency."""

from __future__ import annotations


class YTMovieError(RuntimeError):
    """Usage error (prerequisites, destination, etc.): the CLI shows it and exits, the Django application
    turns it into a user message.
    """


class FilenameError(YTMovieError):
    """Unusable file name or destination length (message meant for the user)."""
