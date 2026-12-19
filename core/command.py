"""Arguments yt-dlp : options communes et commande de téléchargement.

Partagé par la CLI et l'application Django. Sans dépendance à Django ni à yt-dlp.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import platforms
from .errors import YTMovieError
from .formats import DEFAULT_PROFILE, PROFILES
from .tools import js_runtime_args

QUALITIES = ["360", "480", "720", "1080", "1440", "2160"]
# Nom original de la vidéo, sans identifiant. Le web et la CLI passent presque toujours un nom
# précis (voir `suggest_stem` et `DestinationDirectory.free_stem`) ; ce modèle ne sert qu'en dernier recours.
OUTPUT_TEMPLATE = "%(title)s.%(ext)s"


def common_args(
    cookies_from_browser: str | None = None,
    cookies: Path | str | None = None,
    warn_no_js: bool = True,
) -> list[str]:
    """Options communes à tous les appels de yt-dlp : moteur JS et cookies."""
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
    """Arguments yt-dlp d'un téléchargement, partagés par la CLI et l'application Django.

    `filename` : nom choisi, sans extension (déjà validé par `normalize_stem`). Sans lui,
    le modèle « Titre.ext » est conservé tel quel.
    `platform_key` : plateforme de l'URL (voir `platforms`) ; elle règle les pauses entre
    requêtes. Sans elle, ce sont les valeurs historiques (YouTube).
    `subtitle_args` : voir `formats.build_subtitle_args`.
    `concurrent_fragments` : fragments HLS/DASH téléchargés en parallèle (`hardware.fragment_threads`) ;
    1 = comportement historique, sans option. Sans effet sur un fichier non fragmenté.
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
        """Modèle de sortie yt-dlp : dossier, nom et extension du format."""
        template = OUTPUT_TEMPLATE
        if self.filename is not None:
            # « % » est spécial dans un modèle yt-dlp : on le double ; l'extension reste celle du format.
            template = self.filename.replace("%", "%%") + ".%(ext)s"
        # Le dossier aussi peut contenir un « % » (ex. « Vidéos 100% »).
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
