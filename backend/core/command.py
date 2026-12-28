"""yt-dlp arguments: common options and download command.

Shared by the CLI and the Django application. No dependency on Django or yt-dlp.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import platforms
from .errors import YTMovieError
from .formats import DEFAULT_PROFILE, PROFILES
from .tools import js_runtime_args

QUALITIES = ["360", "480", "720", "1080", "1440", "2160"]
# Original video name, without identifier. Web and CLI almost always pass a precise name (see
# `suggest_stem` and `DestinationDirectory.free_stem`); this template is a last resort.
OUTPUT_TEMPLATE = "%(title)s.%(ext)s"


def common_args(
    cookies_from_browser: str | None = None,
    cookies: Path | str | None = None,
    warn_no_js: bool = True,
) -> list[str]:
    """Options common to every yt-dlp call: JavaScript runtime and cookies."""
    args = js_runtime_args(warn_no_js)
    if cookies_from_browser:
        args += ["--cookies-from-browser", cookies_from_browser]
    elif cookies:
        if not Path(cookies).is_file():
            raise YTMovieError(f"Fichier de cookies introuvable : {cookies}")
        args += ["--cookies", str(cookies)]
    return args


@dataclass(frozen=True)
class DownloadCommand:
    """yt-dlp arguments of a download, shared by the CLI and the Django application.

    `filename`: chosen name without extension (already validated by `normalize_stem`); without it the
    "Title.ext" template is kept.
    `platform_key`: platform of the URL (see `platforms`), which sets the pauses between requests;
    without it, the historical (YouTube) values apply.
    `subtitle_args`: see `formats.build_subtitle_args`.
    `concurrent_fragments`: HLS/DASH fragments downloaded in parallel (`hardware.fragment_threads`);
    1 = historical behaviour, no option. No effect on a non-fragmented file.
    """

    url: str
    download_dir: Path
    quality: str | int
    audio_lang: str | None = None
    subtitle_args: list[str] = field(default_factory=list)
    profile: str = DEFAULT_PROFILE
    newline: bool = False
    filename: str | None = None
    platform_key: str | None = None
    concurrent_fragments: int = 1

    def output(self) -> str:
        """yt-dlp output template: folder, name and format extension."""
        template = OUTPUT_TEMPLATE
        if self.filename is not None:
            # "%" is special in a yt-dlp template, so it is doubled; the extension stays the format one.
            template = self.filename.replace("%", "%%") + ".%(ext)s"
        # The folder may contain "%" too (e.g. "Videos 100%").
        return str(Path(str(self.download_dir).replace("%", "%%")) / template)

    def arguments(self) -> list[str]:
        profile = PROFILES[self.profile]
        return [
            "--no-playlist",
            "--windows-filenames",
            "-f",
            profile.format_selector(self.quality, self.audio_lang),
            *profile.merge_args(),
            "-o",
            self.output(),
            *platforms.get(self.platform_key).pacing_args,
            "--retries",
            "10",
            "--fragment-retries",
            "10",
            *(["--concurrent-fragments", str(self.concurrent_fragments)] if self.concurrent_fragments > 1 else []),
            *(["--newline"] if self.newline else []),
            *self.subtitle_args,
            self.url,
        ]
