"""Check that a video is an MP4 playable everywhere (H.264 + AAC) and convert it otherwise.

No dependency on Django or yt-dlp: only the FFmpeg command line (`ffprobe`, `ffmpeg`) is used.
Shared by the web application and the CLI.

"Compatible" means here (what phones, TVs, browsers, VLC, Windows and macOS play):
- MP4 container;
- H.264 8-bit 4:2:0 video (`yuv420p`): 10-bit or 4:4:4 variants are not played by many devices;
- AAC audio (or no audio);
- index (`moov`) before the data, so playback starts without loading everything.

Only what must be is re-encoded: H.264 video is copied, only audio is converted if needed, and a
compliant file is left alone (at most remuxed losslessly for the index).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

COMPATIBLE_VIDEO = "h264"
COMPATIBLE_PIXEL_FORMATS = frozenset({"yuv420p", "yuvj420p"})
COMPATIBLE_AUDIO = "aac"
PROBE_TIMEOUT = 60
# x264 preset: "veryfast" matches "fast" at equal quality (CRF 20), is faster and gives
# smaller files (measurements in the README, performance section).
DEFAULT_PRESET = "veryfast"
PARTIAL_SUFFIX = ".part"  # ignored by file collection: a file in progress is never offered

ProgressCallback = Callable[[float], None]


class MediaError(RuntimeError):
    """Unreadable file or impossible conversion (French message, technical detail apart)."""

    def __init__(self, message: str, detail: str = "") -> None:
        super().__init__(message)
        self.detail = detail


class MediaToolMissing(MediaError):
    """ffprobe or ffmpeg cannot be found."""


class MediaCancelled(Exception):
    """The conversion was stopped at the user's request."""


@dataclass(frozen=True)
class MediaInfo:
    container: str  # ffprobe "format_name", e.g. "mov,mp4,m4a,3gp,3g2,mj2"
    video_codec: str | None
    pixel_format: str | None
    audio_codec: str | None
    duration: float | None


@dataclass
class Verdict:
    """What is compliant and what is not."""

    container_ok: bool
    video_ok: bool
    audio_ok: bool
    faststart_ok: bool
    problems: list[str] = field(default_factory=list)

    @property
    def compatible(self) -> bool:
        return self.container_ok and self.video_ok and self.audio_ok

    @property
    def intact(self) -> bool:
        return self.compatible and self.faststart_ok


@dataclass(frozen=True)
class Outcome:
    path: Path
    changed: bool
    notes: list[str]


def _tool(name: str) -> str:
    found = shutil.which(name)
    if not found:
        raise MediaToolMissing(f"{name} est introuvable : installez FFmpeg complet (il fournit ffmpeg et ffprobe).")
    return found


def probe(path: Path) -> MediaInfo:
    """Read the file codecs. Raise MediaError if unreadable, MediaToolMissing without ffprobe."""
    command = [_tool("ffprobe"), "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=PROBE_TIMEOUT, check=False)
    except subprocess.TimeoutExpired:
        raise MediaError("La lecture des informations du fichier a pris trop de temps.") from None
    if result.returncode:
        raise MediaError(
            "Le fichier téléchargé est illisible (FFmpeg n'a pas pu l'analyser).",
            result.stderr.strip()[-500:],
        )
    try:
        data = json.loads(result.stdout or "{}")
    except ValueError:
        raise MediaError("Réponse inattendue de ffprobe.", result.stdout[:200]) from None
    streams = data.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video" and not _is_cover(s)), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if video is None:
        raise MediaError("Le fichier téléchargé ne contient aucune image vidéo.")
    duration = (data.get("format") or {}).get("duration")
    try:
        seconds = float(duration) if duration is not None else None
    except (TypeError, ValueError):
        seconds = None
    return MediaInfo(
        container=str((data.get("format") or {}).get("format_name") or ""),
        video_codec=(video.get("codec_name") or None),
        pixel_format=(video.get("pix_fmt") or None),
        audio_codec=(audio.get("codec_name") or None) if audio else None,
        duration=seconds,
    )


def _is_cover(stream: dict) -> bool:
    return bool((stream.get("disposition") or {}).get("attached_pic"))


def has_faststart(path: Path) -> bool:
    """True if the `moov` index precedes the `mdat` data (playable from the start)."""
    try:
        with open(path, "rb") as handle:
            position = 0
            size = os.fstat(handle.fileno()).st_size
            while position + 8 <= size:
                handle.seek(position)
                header = handle.read(16)
                length = int.from_bytes(header[:4], "big")
                kind = header[4:8]
                if length == 1:  # 64-bit size
                    length = int.from_bytes(header[8:16], "big")
                elif length == 0:  # up to the end of the file
                    length = size - position
                if kind == b"moov":
                    return True
                if kind == b"mdat":
                    return False
                if length < 8:
                    return True  # unexpected structure: do nothing
                position += length
    except OSError:
        return True
    return True


def _codec_verdict(info: MediaInfo, container_ok: bool, faststart_ok: bool) -> Verdict:
    video_ok = info.video_codec == COMPATIBLE_VIDEO and info.pixel_format in COMPATIBLE_PIXEL_FORMATS
    audio_ok = info.audio_codec in (None, COMPATIBLE_AUDIO)
    verdict = Verdict(container_ok, video_ok, audio_ok, faststart_ok)
    if not container_ok:
        verdict.problems.append("conteneur autre que MP4")
    if not video_ok:
        detail = info.video_codec or "inconnu"
        if info.video_codec == COMPATIBLE_VIDEO:
            detail += f" {info.pixel_format}"
        verdict.problems.append(f"vidéo {detail}")
    if not audio_ok:
        verdict.problems.append(f"audio {info.audio_codec}")
    return verdict


def check(path: Path, info: MediaInfo | None = None) -> Verdict:
    """Compliance of an .mp4 file (codecs, container, index first)."""
    info = info or probe(path)
    container_ok = path.suffix.lower() == ".mp4" and "mp4" in info.container.split(",")
    return _codec_verdict(info, container_ok, has_faststart(path) if container_ok else False)


def _command(
    source: Path,
    target: Path,
    info: MediaInfo,
    verdict: Verdict,
    threads: int | None = None,
    preset: str = DEFAULT_PRESET,
) -> list[str]:
    """FFmpeg command. `threads` bounds H.264 decoding and encoding threads (None: FFmpeg chooses, which
    may exceed the core count and waste memory).
    """
    command = [_tool("ffmpeg"), "-hide_banner", "-nostdin", "-y", "-v", "error"]
    if threads and not verdict.video_ok:  # placed before -i: applies to the decoder
        command += ["-threads", str(threads)]
    command += ["-i", str(source)]
    command += ["-map", "0:v:0", "-map", "0:a:0?"]  # one picture, one audio track: what everything can play
    if verdict.video_ok:
        command += ["-c:v", "copy"]
    else:
        command += [
            "-c:v",
            "libx264",
            "-preset",
            preset,
            "-crf",
            "20",
            "-profile:v",
            "high",
            "-pix_fmt",
            "yuv420p",
            # H.264 in 4:2:0 requires even dimensions
            "-vf",
            "scale=trunc(iw/2)*2:trunc(ih/2)*2",
        ]
        if threads:
            command += ["-threads", str(threads)]  # after -i: applies to the encoder
    if info.audio_codec is not None:
        command += ["-c:a", "copy"] if verdict.audio_ok else ["-c:a", "aac", "-b:a", "192k"]
    command += ["-movflags", "+faststart", "-f", "mp4", "-progress", "pipe:1", "-nostats", str(target)]
    return command


def _run_ffmpeg(
    command: list[str],
    duration: float | None,
    progress: ProgressCallback | None,
    cancel: threading.Event | None,
) -> None:
    if cancel is not None and cancel.is_set():
        raise MediaCancelled()
    stderr = tempfile.TemporaryFile()
    process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=stderr, text=True)
    last = 0.0

    def read_progress() -> None:
        nonlocal last
        assert process.stdout is not None
        for line in process.stdout:
            key, _, value = line.strip().partition("=")
            if key == "out_time_us" and duration and progress and value.isdigit():
                last = max(last, min(99.0, int(value) / 1_000_000 / duration * 100))
                progress(last)

    reader = threading.Thread(target=read_progress, daemon=True)
    reader.start()
    try:
        while True:
            try:
                process.wait(timeout=0.25)
                break
            except subprocess.TimeoutExpired:
                if cancel is not None and cancel.is_set():
                    process.kill()
                    process.wait()
                    raise MediaCancelled() from None
        reader.join(timeout=2)
        if process.returncode:
            stderr.seek(0)
            raise MediaError(
                "La conversion en MP4 (H.264 + AAC) a échoué.",
                stderr.read().decode("utf-8", "replace").strip()[-800:],
            )
    finally:
        if process.poll() is None:
            process.kill()
        stderr.close()


def ensure_mp4(
    path: Path,
    progress: ProgressCallback | None = None,
    cancel: threading.Event | None = None,
    on_conversion: Callable[[list[str]], None] | None = None,
    *,
    threads: int | None = None,
    preset: str = DEFAULT_PRESET,
) -> Outcome:
    """Ensure an MP4 H.264 + AAC file. Return the final file (same name, `.mp4` extension).

    `on_conversion(problems)` is called just before a slow conversion; `progress(percentage)` during it.
    A compliant file is left as is (or remuxed losslessly, only to move the index first).
    `threads` and `preset` tune H.264 encoding (see `_command`); no effect on a plain copy.
    """
    info = probe(path)
    verdict = check(path, info)
    if verdict.intact:
        return Outcome(path, False, [])

    heavy = not (verdict.video_ok and verdict.audio_ok)
    if heavy and on_conversion:
        on_conversion(verdict.problems)
    target = path.with_suffix(".mp4")
    partial = target.with_name(target.name + ".convert" + PARTIAL_SUFFIX)
    try:
        _run_ffmpeg(
            _command(path, partial, info, verdict, threads, preset), info.duration if heavy else None, progress, cancel
        )
        # Replace the original only if the result is compliant.
        result = _codec_verdict(probe(partial), True, True)
        if not result.compatible:
            raise MediaError("Le fichier converti n'est pas conforme MP4 (H.264 + AAC).", ", ".join(result.problems))
        os.replace(partial, target)
    except BaseException:
        try:
            partial.unlink()
        except OSError:
            pass
        raise
    if path != target:
        try:
            path.unlink()
        except OSError:
            pass
    if heavy:
        note = "Converti en MP4 (H.264 + AAC) pour être lisible partout : " + ", ".join(verdict.problems) + "."
    else:
        note = ""
    return Outcome(target, True, [note] if note else [])
