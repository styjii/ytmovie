"""External tools needed by downloads: FFmpeg and a JavaScript runtime.

Neither is installed by pip: only their presence in PATH is checked. No dependency on Django or
yt-dlp.
"""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass

from .errors import YTMovieError

JS_RUNTIMES = ("deno", "node", "bun", "quickjs")
# A single text for all entry points (launcher, `manage.py ytmovie`, web UI).
FFMPEG_MISSING = (
    "FFmpeg est requis, mais il est introuvable dans le PATH.\n"
    "  Windows            : winget install Gyan.FFmpeg, puis rouvrir le terminal\n"
    "  Xubuntu / Ubuntu   : sudo apt update && sudo apt install ffmpeg\n"
    "  macOS              : brew install ffmpeg"
)


@dataclass(frozen=True)
class JavaScriptRuntime:
    """JavaScript runtime found in PATH."""

    name: str
    path: str


def ffmpeg_available() -> bool:
    try:
        subprocess.run(
            ["ffmpeg", "-version"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
    except (FileNotFoundError, subprocess.CalledProcessError, OSError):
        return False
    return True


def require_ffmpeg() -> None:
    """Raise YTMovieError (with install commands) if FFmpeg is missing."""
    if not ffmpeg_available():
        raise YTMovieError(FFMPEG_MISSING)


def find_js_runtime() -> JavaScriptRuntime | None:
    """First JavaScript runtime found in PATH, else None."""
    for name in JS_RUNTIMES:
        path = shutil.which(name)
        if path:
            return JavaScriptRuntime(name, path)
    return None


def js_runtime_args(warn: bool = True) -> list[str]:
    """Enable the first JavaScript runtime found (deno, node, bun, quickjs).

    YouTube needs it to decipher some formats; without it yt-dlp may only see lower quality ones.
    """
    runtime = find_js_runtime()
    if runtime:
        return ["--js-runtimes", f"{runtime.name}:{runtime.path}"]
    if warn:
        print(
            "\nAttention : aucun moteur JavaScript (deno, node, bun, quickjs) trouvé.\n"
            "YouTube peut alors proposer moins de formats (qualité réduite).\n"
            "Installe Node.js ou Deno, puis relance le programme."
        )
    return []
