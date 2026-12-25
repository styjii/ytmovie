"""Formats proposés à l'utilisateur : profils (conteneur + codecs), langues et sous-titres.

Seul le sélecteur de format varie d'un profil à l'autre, d'où une classe abstraite `Profile` et
deux spécialisations : `CodecProfile` impose conteneur et codecs, `AutoProfile` laisse yt-dlp choisir.
Sans dépendance à Django ni à yt-dlp.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class Profile(ABC):
    """Famille de formats proposée à l'utilisateur (conteneur + codecs)."""

    def __init__(self, key: str, label: str, container: str | None) -> None:
        self.key = key
        self.label = label
        self.container = container  # None : yt-dlp choisit le conteneur de fusion

    @abstractmethod
    def format_selector(self, height: str | int, audio_lang: str | None) -> str:
        """Sélecteur yt-dlp : format préféré d'abord, puis replis successifs."""

    def merge_args(self) -> list[str]:
        """Conteneur de fusion imposé à yt-dlp (rien pour « auto »)."""
        return ["--merge-output-format", self.container] if self.container else []

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.key!r})"


class CodecProfile(Profile):
    """Profil qui impose un conteneur et des codecs vidéo et audio."""

    def __init__(
        self,
        key: str,
        label: str,
        container: str,
        video_codec: str,  # préfixe du vcodec, ex. « avc1 »
        video_ext: str,
        audio_codec: str,  # préfixe de l'acodec, ex. « mp4a »
        audio_ext: str,
    ) -> None:
        super().__init__(key, label, container)
        self.video_codec = video_codec
        self.video_ext = video_ext
        self.audio_codec = audio_codec
        self.audio_ext = audio_ext

    def format_selector(self, height: str | int, audio_lang: str | None) -> str:
        # Le préfixe de codec est une expression régulière pour VP9 (« vp9 » ou « vp09 »).
        if self.video_codec == "avc1":
            vcodec = "[vcodec^=avc1]"
        else:
            vcodec = f"[vcodec~='^{self.video_codec}']"
        video_ext = f"[ext={self.video_ext}]"
        media_video = f"bv*[height<={height}]{video_ext}{vcodec}"
        codec_video = f"bv*[height<={height}]{vcodec}"
        audio = f"ba[ext={self.audio_ext}][acodec^={self.audio_codec}]"
        choices = []
        if audio_lang:
            choices.append(
                f"{media_video}+ba[language^={audio_lang}][ext={self.audio_ext}][acodec^={self.audio_codec}]"
            )
        choices += [
            f"{media_video}+{audio}",
            f"{media_video}+ba",
            f"{codec_video}+ba",
            f"b[height<={height}]{video_ext}{vcodec}",
            # Replis : tout codec, hauteur inconnue acceptée (« <=? »)
            f"bv*[height<=?{height}]+ba",
            f"b[height<=?{height}]",
        ]
        return "/".join(choices)


class AutoProfile(Profile):
    """Le meilleur format disponible, sans contrainte de codec ni de conteneur."""

    def __init__(self) -> None:
        super().__init__("auto", "Automatique (meilleure qualité)", None)

    def format_selector(self, height: str | int, audio_lang: str | None) -> str:
        auto = [f"bv*[height<=?{height}]+ba/b[height<=?{height}]"]
        if audio_lang:
            auto.insert(0, f"bv*[height<=?{height}]+ba[language^={audio_lang}]")
        return "/".join(auto)


PROFILES: dict[str, Profile] = {
    p.key: p
    for p in (
        CodecProfile("mp4", "MP4 (H.264 + AAC)", "mp4", "avc1", "mp4", "mp4a", "m4a"),
        CodecProfile("webm", "WebM (VP9 + Opus)", "webm", "vp0?9", "webm", "opus", "webm"),
        CodecProfile("mkv", "MKV (AV1 + Opus)", "mkv", "av01", "mp4", "opus", "webm"),
        AutoProfile(),
    )
}
DEFAULT_PROFILE = "mp4"


def lang_key(code: str) -> tuple[bool, str]:
    """Clé de tri des langues : le français d'abord, puis l'ordre alphabétique."""
    return (not code.lower().startswith("fr"), code.lower())


def ordered_languages(items: dict[str, Any]) -> list[str]:
    # « live_chat » n'est pas un sous-titre exploitable
    return sorted((k for k in items if k != "live_chat"), key=lang_key)


def audio_languages(info: dict[str, Any]) -> list[str]:
    """Langues audio réellement présentes dans les formats, français en premier."""
    found = {
        str(f["language"])
        for f in info.get("formats", [])
        if f.get("language") and f.get("acodec") not in (None, "none")
    }
    return sorted(found, key=lang_key)


def subtitle_languages(info: dict[str, Any]) -> tuple[list[str], list[str]]:
    """(sous-titres manuels, sous-titres automatiques) disponibles, français en premier."""
    return (
        ordered_languages(info.get("subtitles") or {}),
        ordered_languages(info.get("automatic_captions") or {}),
    )


def build_subtitle_args(manual: list[str], automatic: list[str]) -> list[str]:
    """Options yt-dlp pour les langues choisies (conversion en SRT)."""
    langs = list(dict.fromkeys([*manual, *automatic]))  # dédoublonne, garde l'ordre
    if not langs:
        return []
    args = ["--sub-langs", ",".join(langs), "--convert-subs", "srt"]
    if manual:
        args.append("--write-subs")
    if automatic:
        args.append("--write-auto-subs")
    return args
