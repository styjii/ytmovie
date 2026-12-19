"""Vérifie qu'une vidéo est un MP4 lisible partout (H.264 + AAC) et la convertit sinon.

Sans dépendance à Django ni à yt-dlp : seule la ligne de commande FFmpeg (`ffprobe`, `ffmpeg`)
est utilisée. Partagé par l'application web et la CLI.

Ce que « compatible » veut dire ici (ce que lisent téléphones, télévisions, navigateurs,
VLC, Windows, macOS) :
- conteneur MP4 ;
- vidéo H.264 en 8 bits 4:2:0 (`yuv420p`) : les variantes 10 bits ou 4:4:4 de H.264 ne sont
  pas lues par beaucoup d'appareils ;
- audio AAC (ou pas d'audio du tout) ;
- index (`moov`) placé avant les données, pour démarrer la lecture sans tout charger.

On ne ré-encode que ce qui doit l'être : une vidéo déjà en H.264 garde son image intacte
(copie), seul l'audio est converti si besoin, et un fichier déjà conforme n'est pas touché
(au plus remballé sans perte pour l'index).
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
# Réglage x264 : « veryfast » est aussi bon que « fast » à qualité égale (CRF 20) et plus rapide,
# avec des fichiers plus petits (mesures dans le README, section « Performances »).
DEFAULT_PRESET = "veryfast"
PARTIAL_SUFFIX = ".part"  # ignoré par la collecte des fichiers : un fichier en cours n'est jamais proposé

ProgressCallback = Callable[[float], None]


class MediaError(RuntimeError):
    """Fichier illisible ou conversion impossible (message en français, détail technique à part)."""

    def __init__(self, message: str, detail: str = "") -> None:
        super().__init__(message)
        self.detail = detail


class MediaToolMissing(MediaError):
    """ffprobe ou ffmpeg est introuvable."""


class MediaCancelled(Exception):
    """La conversion a été interrompue à la demande de l'utilisateur."""


@dataclass(frozen=True)
class MediaInfo:
    container: str  # « format_name » de ffprobe, ex. « mov,mp4,m4a,3gp,3g2,mj2 »
    video_codec: str | None
    pixel_format: str | None
    audio_codec: str | None
    duration: float | None


@dataclass
class Verdict:
    """Ce qui est conforme et ce qui ne l'est pas."""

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
        raise MediaToolMissing(
            f"{name} est introuvable : installez FFmpeg complet (il fournit ffmpeg et ffprobe)."
        )
    return found


def probe(path: Path) -> MediaInfo:
    """Lit les codecs du fichier. Lève MediaError s'il est illisible, MediaToolMissing sans ffprobe."""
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
    """Vrai si l'index `moov` précède les données `mdat` (lecture possible dès le début)."""
    try:
        with open(path, "rb") as handle:
            position = 0
            size = os.fstat(handle.fileno()).st_size
            while position + 8 <= size:
                handle.seek(position)
                header = handle.read(16)
                length = int.from_bytes(header[:4], "big")
                kind = header[4:8]
                if length == 1:  # taille sur 64 bits
                    length = int.from_bytes(header[8:16], "big")
                elif length == 0:  # jusqu'à la fin du fichier
                    length = size - position
                if kind == b"moov":
                    return True
                if kind == b"mdat":
                    return False
                if length < 8:
                    return True  # structure inattendue : on ne tente rien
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
    """Conformité d'un fichier .mp4 (codecs, conteneur, index au début)."""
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
    """Commande FFmpeg. `threads` borne les fils du décodage et de l'encodage H.264 (None : FFmpeg
    choisit, ce qui peut dépasser le nombre de cœurs et coûter de la mémoire pour rien)."""
    command = [_tool("ffmpeg"), "-hide_banner", "-nostdin", "-y", "-v", "error"]
    if threads and not verdict.video_ok:  # placé avant -i : concerne le décodeur
        command += ["-threads", str(threads)]
    command += ["-i", str(source)]
    command += ["-map", "0:v:0", "-map", "0:a:0?"]  # une image, une piste audio : ce que lit tout le monde
    if verdict.video_ok:
        command += ["-c:v", "copy"]
    else:
        command += [
            "-c:v", "libx264", "-preset", preset, "-crf", "20", "-profile:v", "high",
            "-pix_fmt", "yuv420p",
            # H.264 en 4:2:0 exige des dimensions paires
            "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
        ]
        if threads:
            command += ["-threads", str(threads)]  # après -i : concerne l'encodeur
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
    """Garantit un MP4 H.264 + AAC. Renvoie le fichier final (même nom, extension `.mp4`).

    `on_conversion(problèmes)` est appelé juste avant une conversion qui prend du temps ;
    `progress(pourcentage)` pendant celle-ci. Si le fichier est déjà conforme, il est laissé tel
    quel (ou remballé sans perte, seulement pour placer l'index au début).
    `threads` et `preset` règlent l'encodage H.264 (voir `_command`) ; sans effet sur une simple copie.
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
        _run_ffmpeg(_command(path, partial, info, verdict, threads, preset), info.duration if heavy else None, progress, cancel)
        # On ne remplace le fichier d'origine que si le résultat est bien conforme.
        result = _codec_verdict(probe(partial), True, True)
        if not result.compatible:
            raise MediaError(
                "Le fichier converti n'est pas conforme MP4 (H.264 + AAC).", ", ".join(result.problems)
            )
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
