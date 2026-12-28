"""Formats offered to the user: profiles (container + codecs), languages and subtitles.

Only the format selector varies between profiles, hence an abstract `Profile` class and two
specialisations: `CodecProfile` imposes container and codecs, `AutoProfile` lets yt-dlp choose.
No dependency on Django or yt-dlp.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class Profile(ABC):
    """Format family offered to the user (container + codecs)."""

    def __init__(self, key: str, label: str, container: str | None) -> None:
        self.key = key
        self.label = label
        self.container = container  # None: yt-dlp chooses the merge container

    @abstractmethod
    def format_selector(self, height: str | int, audio_lang: str | None) -> str:
        """yt-dlp selector: preferred format first, then successive fallbacks."""

    def merge_args(self) -> list[str]:
        """Merge container imposed on yt-dlp (none for "auto")."""
        return ["--merge-output-format", self.container] if self.container else []

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self.key!r})"


class CodecProfile(Profile):
    """Profile that imposes a container and video and audio codecs."""

    def __init__(
        self,
        key: str,
        label: str,
        container: str,
        video_codec: str,  # vcodec prefix, e.g. "avc1"
        video_ext: str,
        audio_codec: str,  # acodec prefix, e.g. "mp4a"
        audio_ext: str,
    ) -> None:
        super().__init__(key, label, container)
        self.video_codec = video_codec
        self.video_ext = video_ext
        self.audio_codec = audio_codec
        self.audio_ext = audio_ext

    def format_selector(self, height: str | int, audio_lang: str | None) -> str:
        # The codec prefix is a regular expression for VP9 ("vp9" or "vp09").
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
            # Fallbacks: any codec, unknown height accepted ("<=?")
            f"bv*[height<=?{height}]+ba",
            f"b[height<=?{height}]",
        ]
        return "/".join(choices)


class AutoProfile(Profile):
    """Best available format, without codec or container constraint."""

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
    """Language sort key: French first, then alphabetical order."""
    return (not code.lower().startswith("fr"), code.lower())


def ordered_languages(items: dict[str, Any]) -> list[str]:
    # "live_chat" is not a usable subtitle
    return sorted((k for k in items if k != "live_chat"), key=lang_key)


def audio_languages(info: dict[str, Any]) -> list[str]:
    """Audio languages actually present in the formats, French first."""
    found = {
        str(f["language"])
        for f in info.get("formats", [])
        if f.get("language") and f.get("acodec") not in (None, "none")
    }
    return sorted(found, key=lang_key)


def subtitle_languages(info: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Available (manual subtitles, automatic subtitles), French first."""
    return (
        ordered_languages(info.get("subtitles") or {}),
        ordered_languages(info.get("automatic_captions") or {}),
    )


def build_subtitle_args(manual: list[str], automatic: list[str]) -> list[str]:
    """yt-dlp options for the chosen languages (converted to SRT)."""
    langs = list(dict.fromkeys([*manual, *automatic]))  # deduplicate, keep order
    if not langs:
        return []
    args = ["--sub-langs", ",".join(langs), "--convert-subs", "srt"]
    if manual:
        args.append("--write-subs")
    if automatic:
        args.append("--write-auto-subs")
    return args
