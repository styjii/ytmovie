"""Background download execution.

Each download runs in a thread, outside the request/response cycle. Its state (progress, error,
files) is written to the database, so the page can be reloaded without losing anything. The `_active`
registry holds only the live jobs of this process: a "running" job missing from it was interrupted
(server restart) and is marked failed, with the option to resume.

Designed for a single server process (runserver, or gunicorn with one worker and threads).
"""

from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, cast

from django.conf import settings
from django.db import connections, transaction
from django.utils import timezone

from core import hardware, mediacheck
from core import platforms
from core.command import DownloadCommand
from core.errors import YTMovieError
from core.filenames import CASE_INSENSITIVE_FS, DestinationDirectory, suggest_stem
from core.formats import build_subtitle_args

from ..errors import AppError, classify_error, classify_exception, clean_message, describe_exception
from ..models import DownloadJob, VideoAnalysis, WaitingItem
from .files import (
    adopt_partials,
    collect_files,
    delete_leftovers,
    destination_for,
    file_entry,
    resolve_download_file,
)
from .options import DownloadOptions
from . import cookies, info_cache, steps
from .ytdlp import build_ydl_opts

log = logging.getLogger("ytmovie")

_lock = threading.RLock()
_active: dict[str, threading.Event] = {}  # job id -> cancellation request

MAX_WARNINGS = 20
PROGRESS_THROTTLE_SECONDS = 0.5
SUBTITLE_EXT = {"vtt", "srt", "ass", "lrc", "ttml", "srv1", "srv2", "srv3", "json3", "sbv"}
Status = DownloadJob.Status


# --------------------------------------------------------------------------
# Progress tracking
# --------------------------------------------------------------------------
# A "sink" receives the progress fields (phase, progress, downloaded_bytes, total_bytes,
# speed, eta) at each update, and the step history (`steps`, see `services.steps`).
Sink = Callable[[dict[str, Any]], None]


def database_sink(job_id: Any) -> Sink:
    """Store progress in the job (while it is "running")."""

    def write(fields: dict[str, Any]) -> None:
        DownloadJob.objects.filter(pk=job_id, status=Status.RUNNING).update(**fields)

    return write


# Phases where bytes are downloaded (the rest is post-processing or waiting).
DOWNLOAD_PHASES = frozenset({"video", "audio", "media", "subtitles"})
# yt-dlp post-processors by name: no measurable progress (merge, extraction, etc.).
POST_PHASES = {
    "Merger": "merging",
    "FFmpegMerger": "merging",
    "ExtractAudio": "extracting_audio",
    "FFmpegExtractAudio": "extracting_audio",
    "VideoConvertor": "recoding",
    "FFmpegVideoConvertor": "recoding",
    "VideoRemuxer": "recoding",
    "FFmpegVideoRemuxer": "recoding",
}
PLANNER_NAME = "FormatPlanner"
# Stream kind -> step of the history.
STREAM_STEPS = {"video": "video", "audio": "audio", "media": "media", "subtitle": "subtitles"}
# Post-processing phase -> step; any other post-processor belongs to the finalisation.
PHASE_STEPS = {"merging": "merge", "extracting_audio": "convert", "recoding": "convert"}
SPEED_WINDOW_SECONDS = 5.0
MIN_SPEED_SPAN_SECONDS = 0.5
MERGE_POLL_SECONDS = 0.5


class _Stream:
    """A file downloaded by yt-dlp (video, audio, single stream) and what is known about it."""

    __slots__ = (
        "key",
        "kind",
        "downloaded",
        "hook_total",
        "hook_estimate",
        "frag_index",
        "frag_count",
        "planned",
        "planned_exact",
        "finished",
        "contradicted",
        "_seen",
    )

    def __init__(self, key: str, kind: str) -> None:
        self.key, self.kind = key, kind
        self.downloaded = 0
        self.hook_total: int | None = None  # exact size announced by the server
        self.hook_estimate: int | None = None  # yt-dlp estimate (stream without exact size)
        self.frag_index: int | None = None  # completed fragments
        self.frag_count: int | None = None
        self.planned: int | None = None  # size announced by the extractor, before transfer
        self.planned_exact = False
        self.finished = False
        self.contradicted = False  # a size source proved smaller than the bytes received
        self._seen = False

    def measure(self) -> tuple[float, int, bool] | None:
        """Return (done fraction 0-1, total size, exact size?) or None if nothing is reliable.

        A size source is used only if compatible with the bytes already received: a smaller size is a stale
        estimate. Then try the next source, or declare the size unknown.
        """
        done = self.downloaded
        if self.finished:
            return 1.0, done, True
        if self.hook_total:
            if self.hook_total >= done:
                return done / self.hook_total, self.hook_total, True
            self.contradicted = True
        if self.frag_count and self.frag_index is not None and 0 <= self.frag_index <= self.frag_count:
            fraction = self.frag_index / self.frag_count
            if fraction >= 0.05:  # reliable extrapolation: fragments have comparable durations
                return fraction, max(done, round(done / fraction)), False
            if self.planned and self.planned >= done:  # at the start the announced size beats an extrapolation
                return fraction, self.planned, self.planned_exact
            if fraction > 0:
                return fraction, max(done, round(done / fraction)), False
        if self.hook_estimate:
            if self.hook_estimate >= done:
                return done / self.hook_estimate, int(self.hook_estimate), False
            self.contradicted = True
        if self.planned:
            if self.planned >= done:
                return done / self.planned, self.planned, self.planned_exact
            self.contradicted = True
        return None


class ProgressTracker:
    """Turn yt-dlp events into persisted progress.

    An MP4 download is made of several files (video, audio), each with its own size: exact
    (Content-Length), fragmented (HLS/DASH estimate) or unknown. Overall progress is weighted by file
    sizes: if one is unknown, the percentage and total are unknown too (indeterminate bar) rather than
    wrong. Speed and remaining time are computed here from the traffic actually received, since yt-dlp
    gives them per file.

    Post-processing (merge, audio extraction, etc.) is a separate phase without percentage.
    """

    def __init__(
        self,
        job_id: Any,
        cancel: threading.Event | None = None,
        sink: "Sink | None" = None,
        clock: Callable[[], float] = time.monotonic,
        step_log: steps.StepLog | None = None,
    ) -> None:
        self.steps = step_log or steps.StepLog()
        self.job_id = job_id
        self.cancel = cancel
        # Where progress goes: database (web UI) or terminal (CLI), chosen by the caller.
        self.sink = sink or database_sink(job_id)
        self._clock = clock
        self._streams: dict[str, _Stream] = {}
        self._transferred = 0  # bytes actually received (excluding a resumed partial file)
        self._samples: list[tuple[float, int]] = []
        self._progress = 0.0
        self._last_flush = 0.0
        self.phase = "starting"
        self.speed: float | None = None
        self.eta: int | None = None
        self._estimated_step = False  # merge: percentage estimated from the size written
        self._merge_stop = threading.Event()
        self._merge_thread: threading.Thread | None = None

    # -- plan: formats chosen by yt-dlp, known before the first byte ------------
    def plan(self, info: dict[str, Any]) -> None:
        for fmt in info.get("requested_formats") or [info]:
            kind = self._kind(fmt)
            key = str(fmt.get("format_id") or fmt.get("id") or "?")
            stream = self._streams.setdefault(key, _Stream(key, kind))
            exact, approx = fmt.get("filesize"), fmt.get("filesize_approx")
            stream.planned = int(exact or approx or 0) or None
            stream.planned_exact = bool(exact)
        self.steps.done("extract")
        merge = ["merge"] if len(info.get("requested_formats") or []) > 1 else []
        self.steps.add(*(STREAM_STEPS[s.kind] for s in self._streams.values()), *merge)

    # -- yt-dlp hooks ---------------------------------------------------
    def hook(self, d: dict[str, Any]) -> None:
        if self.cancel is not None and self.cancel.is_set():
            import yt_dlp.utils

            raise yt_dlp.utils.DownloadCancelled()
        info = d.get("info_dict") or {}
        key = str(info.get("format_id") or d.get("filename") or d.get("tmpfilename") or info.get("id") or "?")
        stream = self._streams.get(key)
        if stream is None:
            stream = self._streams[key] = _Stream(key, self._kind(info))
            # Without a plan, `info` describes this single file. (With a plan, an event's `filesize_approx`
            # may be the sum of all formats: it is not used.)
            if not any(s.planned for s in self._streams.values()):
                size = info.get("filesize") or info.get("filesize_approx")
                stream.planned, stream.planned_exact = (int(size) if size else None), bool(info.get("filesize"))

        status = d.get("status")
        downloaded = int(d.get("downloaded_bytes") or 0)
        if status in ("downloading", "finished"):
            self._count_traffic(stream, downloaded)
            stream.downloaded = downloaded
            total = d.get("total_bytes")
            stream.hook_total = int(total) if total else stream.hook_total
            estimate = d.get("total_bytes_estimate")
            stream.hook_estimate = int(estimate) if estimate else None
            if d.get("fragment_count"):
                stream.frag_count = int(d["fragment_count"])
                stream.frag_index = int(d.get("fragment_index") or 0)
        if status == "finished":
            stream.finished = True
            stream.downloaded = downloaded or stream.downloaded
        self.phase = {"video": "video", "audio": "audio", "subtitle": "subtitles"}.get(stream.kind, "media")
        self._update_progress()
        self._update_rates()
        self._update_step(stream, status)
        self.flush()

    def _update_step(self, stream: _Stream, status: Any) -> None:
        if status not in ("downloading", "finished"):
            return
        step = STREAM_STEPS[stream.kind]
        self.steps.done("extract")
        self.steps.start(step)
        if stream.kind != "subtitle":  # one percentage per subtitle file would jump back and forth
            measure = stream.measure()
            self.steps.progress(step, None if measure is None else measure[0] * 100)
        if status == "finished":
            self.steps.done(step)

    def postprocessor_hook(self, d: dict[str, Any]) -> None:
        name = str(d.get("postprocessor") or "")
        if POST_PHASES.get(name) == "merging" and d.get("status") == "finished":
            self.close()
            self.steps.done("merge")
        if d.get("status") != "started" or name == PLANNER_NAME:
            return
        # Some post-processors run BEFORE the download (e.g. subtitle conversion):
        # they do not mean the download is finished.
        if not self.downloads_complete():
            return
        self.phase = POST_PHASES.get(name, "processing")
        self.speed, self.eta = None, None
        self.steps.start(PHASE_STEPS.get(self.phase, "finalize"))
        self.flush(force=True)
        if self.phase == "merging":
            self._watch_merge(d.get("info_dict") or {})

    # -- merge ------------------------------------------------------------
    def _watch_merge(self, info: dict[str, Any]) -> None:
        """yt-dlp reports no progress during the merge. Streams are copied without re-encoding, so the
        temporary file approaches the sum of the input files.
        """
        output = info.get("filepath")
        try:
            expected = sum(Path(p).stat().st_size for p in info.get("__files_to_merge") or [])
        except OSError:
            return
        if not output or not expected:
            return
        from yt_dlp.utils import prepend_extension

        temporary = Path(prepend_extension(str(output), "temp"))
        self.close()
        self._merge_stop = threading.Event()
        self._estimated_step = True
        self._progress = 0.0
        self.flush(force=True)

        def watch() -> None:
            try:
                while not self._merge_stop.wait(MERGE_POLL_SECONDS):
                    try:
                        written = temporary.stat().st_size
                    except OSError:  # not created yet, or already renamed
                        continue
                    # 99% at most: FFmpeg still finalises the file after copying.
                    value = min(99.0, written / expected * 100)
                    if value > self._progress:
                        self._progress = value
                        self.steps.progress("merge", value)
                        self.flush(force=True)
            finally:
                connections.close_all()

        self._merge_thread = threading.Thread(target=watch, daemon=True)
        self._merge_thread.start()

    def close(self) -> None:
        """Stop watching the merge (finished, failed or interrupted)."""
        self._merge_stop.set()
        if self._merge_thread is not None:
            self._merge_thread.join()
            self._merge_thread = None
        self._estimated_step = False

    # -- computations -----------------------------------------------------
    @staticmethod
    def _kind(info: dict[str, Any]) -> str:
        vcodec, acodec = info.get("vcodec"), info.get("acodec")
        if vcodec and vcodec != "none":
            return "video"
        if acodec and acodec != "none":
            return "audio"
        if str(info.get("ext") or "").lower() in SUBTITLE_EXT:
            return "subtitle"
        return "media"

    def _media(self) -> list[_Stream]:
        return [s for s in self._streams.values() if s.kind != "subtitle"]

    def downloads_complete(self) -> bool:
        media = self._media()
        return bool(media) and all(s.finished for s in media)

    def _count_traffic(self, stream: _Stream, downloaded: int) -> None:
        if stream._seen and downloaded > stream.downloaded:
            self._transferred += downloaded - stream.downloaded
        stream._seen = True  # the first event sets the baseline (including a resumed .part)

    def totals(self) -> tuple[int, int | None, bool]:
        """Return (bytes received, total or None if unknown, is the size an estimate?).
        One unknown file size makes the total unknown: never a partial sum.
        """
        media = self._media()
        done = sum(s.downloaded for s in media)
        measures = [s.measure() for s in media]
        known = [m for m in measures if m is not None]
        if not media or len(known) != len(measures):
            return done, None, False
        return done, sum(m[1] for m in known), not all(m[2] for m in known)

    def percent(self) -> float | None:
        media = self._media()
        measures = [s.measure() for s in media]
        known = [m for m in measures if m is not None]
        if not media or len(known) != len(measures):
            return None
        total = sum(m[1] for m in known)
        if not total:
            return None
        value = sum(m[0] * m[1] for m in known) / total * 100
        # 100% is reserved for when each file is finished; before that the estimate
        # (counted fragments, last byte not yet received) stays below.
        return value if self.downloads_complete() else min(value, 99.9)

    def _update_progress(self) -> None:
        value = self.percent()
        self._progress = 0.0 if value is None else value

    def _update_rates(self) -> None:
        now = self._clock()
        self._samples.append((now, self._transferred))
        while len(self._samples) > 2 and now - self._samples[1][0] >= SPEED_WINDOW_SECONDS:
            self._samples.pop(0)
        first_time, first_bytes = self._samples[0]
        span = now - first_time
        if span < MIN_SPEED_SPAN_SECONDS:
            return
        self.speed = (self._transferred - first_bytes) / span
        done, total, _ = self.totals()
        if total is not None and self.speed >= 1:
            self.eta = int(max(0, total - done) / self.speed)
        else:  # unknown size or stalled transfer: no remaining time rather than a wrong one
            self.eta = None

    # -- persistence ------------------------------------------------------
    def flush(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last_flush < PROGRESS_THROTTLE_SECONDS:
            return
        self._last_flush = now
        downloaded, total, estimated = self.totals()
        self.sink(
            {
                "phase": self.phase,
                "progress": round(self._progress, 1),
                "downloaded_bytes": downloaded,
                "total_bytes": total,
                "total_estimated": estimated or self._estimated_step,
                "speed": self.speed,
                "eta": self.eta,
                "steps": self.steps.snapshot(),
            }
        )


def planner_postprocessor(tracker: ProgressTracker):
    """ "Before download" post-processor that passes yt-dlp's chosen formats (`requested_formats`), absent
    from progress events, to the tracker.
    """
    from yt_dlp.postprocessor.common import PostProcessor

    class FormatPlanner(PostProcessor):
        def run(self, information: Any) -> tuple[list[str], Any]:  # parameter name imposed by yt-dlp
            tracker.plan(information)
            return [], information

    return FormatPlanner()


# --------------------------------------------------------------------------
# Job execution
# --------------------------------------------------------------------------
def _finish(job_id: Any, **fields: Any) -> None:
    DownloadJob.objects.filter(pk=job_id).update(finished_at=timezone.now(), **fields)


def _interrupted_steps(job_id: Any) -> list[dict[str, Any]]:
    saved = DownloadJob.objects.filter(pk=job_id).values_list("steps", flat=True).first()
    return steps.interrupted(saved or [])


def _fail(job_id: Any, error: AppError) -> None:
    _finish(
        job_id,
        status=Status.FAILED,
        phase="",
        speed=None,
        eta=None,
        error_code=error.code,
        error_message=error.message,
        error_detail=error.detail,
        retryable=error.retryable,
        steps=_interrupted_steps(job_id),
    )


def _annotate(error: AppError, notes: list[str]) -> AppError:
    if notes:
        error.detail = "\n".join(filter(None, [error.detail, *notes]))
    return error


def missing_subtitles(options: DownloadOptions, files: list[dict[str, Any]]) -> list[str]:
    """Return the requested subtitle languages for which no file was produced."""
    names = [f["name"] for f in files if f["kind"] == "subtitle"]
    requested = dict.fromkeys([*options.manual_subtitles, *options.auto_subtitles])
    return [code for code in requested if not any(re.search(rf"\.{re.escape(code)}\.[^.]+$", name) for name in names)]


def result_warnings(logger: Any, options: DownloadOptions, files: list[dict[str, Any]]) -> list[str]:
    """Collect everything that went wrong without failing the download. yt-dlp treats a missing subtitle,
    for example, as a mere warning: report it anyway.
    """
    warnings: list[str] = []
    missing = missing_subtitles(options, files)
    if missing:
        warnings.append(
            "Sous-titres demandés mais non enregistrés : "
            f"{', '.join(missing)}. Voir les messages de yt-dlp ci-dessous pour la cause."
        )
    for line in dict.fromkeys(logger.lines):
        warnings.append(f"Erreur signalée par yt-dlp : {line}" if line in logger.errors else line)
    return warnings[:MAX_WARNINGS]


def conversion_threads() -> int:
    """FFmpeg threads for a conversion: set in .env, else cores divided among active jobs (the starting
    conversion counts), so conversions do not compete for CPU or multiply memory use.
    """
    if settings.YTMOVIE_FFMPEG_THREADS:
        return settings.YTMOVIE_FFMPEG_THREADS
    with _lock:
        active = len(_active)
    return hardware.ffmpeg_threads(settings.YTMOVIE_RESOURCES, max(1, active))


def _ensure_mp4(
    sink: Sink, files: list[dict[str, Any]], cancel: threading.Event | None, step_log: steps.StepLog | None = None
) -> tuple[list[dict[str, Any]], list[str]]:
    """Check each downloaded video and convert it to MP4 (H.264 + AAC) if needed.

    Return the updated files (the name changes with the extension) and the notes to show. Without
    ffprobe no check is possible: the file is kept and the user is told.
    """
    import yt_dlp.utils

    step_log = step_log or steps.StepLog()
    converting = False
    notes: list[str] = []
    result: list[dict[str, Any]] = []
    last_flush = 0.0

    def start(_problems: list[str]) -> None:
        nonlocal converting
        converting = True
        step_log.start("convert")
        sink({"phase": "converting", "progress": 0, "total_estimated": False, "speed": None, "eta": None})

    def progress(percent: float) -> None:
        nonlocal last_flush
        now = time.monotonic()
        if now - last_flush >= PROGRESS_THROTTLE_SECONDS:
            last_flush = now
            step_log.progress("convert", percent)
            sink({"phase": "converting", "progress": round(percent, 1), "steps": step_log.snapshot()})

    for entry in files:
        path = resolve_download_file(entry["name"]) if entry["kind"] == "video" else None
        if path is None:
            result.append(entry)
            continue
        try:
            outcome = mediacheck.ensure_mp4(
                path, progress, cancel, start, threads=conversion_threads(), preset=settings.YTMOVIE_X264_PRESET
            )
        except mediacheck.MediaCancelled:
            raise yt_dlp.utils.DownloadCancelled() from None
        except mediacheck.MediaToolMissing as exc:
            notes.append(f"Compatibilité du fichier non vérifiée : {exc}")
            result.append(entry)
            continue
        except mediacheck.MediaError as exc:
            raise AppError(
                "conversion_failed",
                f"{exc} Le fichier téléchargé est resté tel quel dans le dossier de destination : « {entry['name']} ».",
                status=500,
                retryable=True,
                detail=exc.detail,
            ) from exc
        if converting:  # back to the final check
            converting = False
            step_log.start("finalize")
        notes.extend(outcome.notes)
        result.append(file_entry(outcome.path) or entry)
    return result, notes


@dataclass(frozen=True)
class DownloadSpec:
    """Everything needed to download, independent of the database and the UI."""

    url: str
    platform: str
    video_id: str
    title: str
    options: DownloadOptions
    # Account destination folder (web); None: YTMOVIE_DIR itself (CLI).
    directory: Path | None = None


@dataclass
class Execution:
    files: list[dict[str, Any]]
    warnings: list[str] = field(default_factory=list)

    @property
    def total_bytes(self) -> int | None:
        return sum(f["size"] for f in self.files if f["kind"] == "video") or None


def execute_download(
    spec: DownloadSpec,
    sink: Sink,
    cancel: threading.Event | None = None,
    cookie_notes: list[str] | None = None,
) -> Execution:
    """Download, collect files, and ensure MP4 H.264 + AAC when the platform requires it.

    This is the processing shared by the web UI (`run_job`) and the CLI: same yt-dlp arguments, cookies,
    file names, checks and warnings. It does not touch the database: progress goes to `sink` and errors
    are raised (AppError, YTMovieError, yt-dlp errors, DownloadCancelled) for the caller to present.
    `cookie_notes`: list kept by the caller to find ignored cookies, even on failure.
    """
    import yt_dlp.utils

    started = time.time()
    notes = cookie_notes if cookie_notes is not None else []
    options, platform = spec.options, spec.platform
    step_log = steps.StepLog(lambda history: sink({"steps": history}))
    subtitles = ["subtitles"] if options.manual_subtitles or options.auto_subtitles else []
    step_log.add("init", "extract", *subtitles, "finalize")
    step_log.start("init")
    attempts = 0
    download_dir = spec.directory if spec.directory is not None else settings.YTMOVIE_DIR
    destination = DestinationDirectory(download_dir)
    destination.check_writable()
    filename = options.filename
    if filename is None:  # old job without a chosen name: original name, without identifier
        limit = destination.stem_limit()
        filename = destination.free_stem(suggest_stem(spec.title or "video", limit), limit)
    args = DownloadCommand(
        spec.url,
        download_dir,
        options.cap,
        options.audio_language,
        build_subtitle_args(list(options.manual_subtitles), list(options.auto_subtitles)),
        profile=options.profile,
        filename=filename,
        platform_key=platform,
        concurrent_fragments=settings.YTMOVIE_FRAGMENT_THREADS,
    ).arguments()

    def download(source, analysis):
        """One yt-dlp pass. `analysis`: extraction already done (None: query the site)."""
        nonlocal attempts
        opts, logger = build_ydl_opts(args, source)
        if attempts:
            step_log.restart()
        attempts += 1
        step_log.start("extract")
        tracker = ProgressTracker(None, cancel, sink, step_log=step_log)
        opts["progress_hooks"] = [tracker.hook]
        opts["postprocessor_hooks"] = [tracker.postprocessor_hook]
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.add_post_processor(planner_postprocessor(tracker), when="before_dl")
                if analysis is not None:
                    result = ydl.process_ie_result(analysis, download=True)  # without a new extraction
                else:
                    result = ydl.extract_info(spec.url, download=True)
                return ydl.sanitize_info(result), logger
        finally:
            tracker.close()

    reusable = [settings.YTMOVIE_REUSE_ANALYSIS]

    def run(source):
        analysis = None
        if reusable[0]:
            reusable[0] = False  # another cookie source (retry) starts from a fresh extraction
            analysis = info_cache.recall(platform, spec.video_id)
        if analysis is not None:
            try:
                return download(source, analysis)
            except yt_dlp.utils.DownloadCancelled:
                raise
            except (yt_dlp.utils.DownloadError, yt_dlp.utils.ExtractorError) as exc:
                # Rejected or expired address, network: fall back to the normal extraction.
                info_cache.forget(platform, spec.video_id)
                log.info("Analyse mémorisée inutilisable (%s) : nouvelle extraction.", clean_message(exc))
        return download(source, None)

    info, logger = cookies.run_with_cookies(run, notes, platform)
    step_log.done("extract")
    step_log.start("finalize")
    step_log.drop_pending(*steps.FORMAT_STEPS)
    files = collect_files(
        cast("dict[str, Any]", info or {}), spec.video_id, started, filename, directory=Path(download_dir)
    )
    if not files:
        if logger.lines:  # yt-dlp reported the cause without raising
            raise classify_error(" ".join(logger.lines[-3:]), platform)
        raise AppError(
            "no_output",
            "Le téléchargement s'est terminé sans produire de fichier.",
            status=500,
            retryable=True,
            detail="yt-dlp n'a signalé ni fichier ni erreur.",
        )
    conversion_notes: list[str] = []
    if platforms.get(platform).ensure_mp4 and options.profile == "mp4":
        files, conversion_notes = _ensure_mp4(sink, files, cancel, step_log)
    warnings = [*notes, *conversion_notes, *result_warnings(logger, options, files)][:MAX_WARNINGS]
    if missing_subtitles(options, files):
        step_log.fail("subtitles")
    step_log.complete()
    return Execution(files, warnings)


def failure_from(exc: BaseException, platform: str | None, notes: list[str]) -> AppError:
    """Return a presentable error (message, code, detail) for any download exception.
    Same classification in the web UI and the CLI.
    """
    import yt_dlp.utils

    if isinstance(exc, AppError):
        return _annotate(exc, notes)
    if isinstance(exc, YTMovieError):
        return AppError("destination_error", clean_message(exc), 500, True, describe_exception(exc))
    if isinstance(exc, yt_dlp.utils.YoutubeDLError):
        return _annotate(classify_exception(exc, platform), notes)
    log.exception("Échec inattendu du téléchargement", exc_info=exc)
    return _annotate(classify_exception(exc, platform), notes)


def run_job(job_id: Any, cancel: threading.Event | None = None) -> DownloadJob:
    """Run the job to completion (synchronous) and record the result. Never raises."""
    import yt_dlp.utils

    cookie_notes: list[str] = []  # ignored or unreadable cookies: never hidden
    platform = None  # video platform, known once the job is read (for error messages)
    try:
        job = DownloadJob.objects.get(pk=job_id)
        platform = job.platform
        options = DownloadOptions.from_json(job.options)
        DownloadJob.objects.filter(pk=job_id).update(
            status=Status.RUNNING,
            phase="starting",
            started_at=timezone.now(),
            finished_at=None,
            error_code="",
            error_message="",
            error_detail="",
            warnings=[],
            retryable=False,
            steps=[],
        )
        directory = None
        if job.owner_id is not None:
            directory = destination_for(job.owner_id)
            adopt_partials(job.owner_id, options.filename or "")
        spec = DownloadSpec(job.url, job.platform, job.video_id, job.title, options, directory)
        result = execute_download(spec, database_sink(job_id), cancel, cookie_notes)
        total = result.total_bytes
        _finish(
            job_id,
            status=Status.DONE,
            phase="",
            progress=100,
            downloaded_bytes=total or 0,
            total_bytes=total,
            total_estimated=False,
            speed=None,
            eta=None,
            files=result.files,
            warnings=result.warnings,
        )
    except yt_dlp.utils.DownloadCancelled:
        _finish(
            job_id,
            status=Status.CANCELLED,
            phase="",
            speed=None,
            eta=None,
            retryable=True,
            steps=_interrupted_steps(job_id),
        )
    except (Exception, SystemExit) as exc:
        _fail(job_id, failure_from(exc, platform, cookie_notes))
    return DownloadJob.objects.get(pk=job_id)


def _worker(job_id: Any, cancel: threading.Event) -> None:
    try:
        run_job(job_id, cancel)
    except BaseException:  # safety net: the job must never stay "running"
        log.exception("Erreur fatale dans le thread du téléchargement %s", job_id)
        try:
            _fail(job_id, AppError("internal_error", "Erreur interne pendant le téléchargement.", 500, True))
        except Exception:
            # The last resort failed (locked database?): the job will be reported as "interrupted"
            # on the next read, and the cause remains in the logs.
            log.exception("Impossible d'enregistrer l'échec du téléchargement %s", job_id)
    finally:
        with _lock:
            _active.pop(str(job_id), None)
        connections.close_all()  # each thread closes its own connections


def _launch(job: DownloadJob) -> None:
    cancel = threading.Event()
    _active[str(job.id)] = cancel
    threading.Thread(target=_worker, args=(job.id, cancel), name=f"ytmovie-{job.id}", daemon=True).start()


# --------------------------------------------------------------------------
# Job management (called by the views)
# --------------------------------------------------------------------------
def is_alive(job_id: Any) -> bool:
    return str(job_id) in _active


def reconcile_stale(jobs: list[DownloadJob]) -> None:
    """Mark as failed the "running" jobs whose thread no longer exists."""
    for job in jobs:
        if job.is_active and not is_alive(job.id):
            error = AppError(
                "interrupted",
                "Le téléchargement a été interrompu (arrêt du serveur). "
                "Relancez-le : les fichiers partiels sont réutilisés.",
                500,
                True,
            )
            _fail(job.id, error)
            job.refresh_from_db()


def active_jobs() -> list[DownloadJob]:
    with _lock:
        jobs = list(DownloadJob.objects.filter(status__in=DownloadJob.ACTIVE_STATUSES))
        reconcile_stale(jobs)
        return [j for j in jobs if j.is_active]


def _check_capacity(running: list[DownloadJob]) -> None:
    limit = settings.YTMOVIE_MAX_CONCURRENT_DOWNLOADS
    if len(running) >= limit:
        raise AppError(
            "too_many_downloads",
            f"{len(running)} téléchargement(s) déjà en cours (maximum : {limit}). "
            "Attendez qu'il se termine ou annulez-le.",
            status=429,
        )


def _check_name_unused(
    running: list[DownloadJob], filename: str | None, own: Any = None, owner_id: int | None = None
) -> None:
    """Two running downloads must never write to the same file. Each account has its folder, so only
    downloads of the same account are compared.
    """
    if filename and any(
        (j.options or {}).get("filename") == filename and j.pk != own and j.owner_id == owner_id for j in running
    ):
        raise AppError(
            "file_exists",
            "Un téléchargement en cours utilise déjà ce nom de fichier. "
            "Choisissez un autre nom ou attendez qu'il se termine.",
            409,
        )


def create_job_for(
    platform: str,
    video_id: str,
    url: str,
    video: dict[str, Any],
    options: DownloadOptions,
    owner_id: int | None = None,
) -> tuple[DownloadJob, bool]:
    """Create and start a download from its description (platform, identifier, canonical URL, video
    details). Return (job, created); if the same video is already downloading, return that job and False.
    Duplicates are searched only among the same account's (`owner_id`): another account never gets
    someone else's job. Capacity (simultaneous downloads) belongs to the server and is shared.

    This is the only place jobs are created: the download page and the waiting list both use it, with
    the same checks (capacity, duplicates, file name used by a running job).
    """
    with _lock:
        running = active_jobs()
        for job in running:
            if (job.platform, job.video_id, job.owner_id) == (platform, video_id, owner_id):
                return job, False
        _check_capacity(running)  # no point discussing the name if the download cannot start
        _check_name_unused(running, options.filename, owner_id=owner_id)
        job = DownloadJob.objects.create(
            owner_id=owner_id,
            platform=platform,
            video_id=video_id,
            url=url,
            title=video["title"],
            channel=video.get("channel") or "",
            thumbnail=video.get("thumbnail") or "",
            duration=video.get("duration"),
            options=options.to_json(),
        )
        _launch(job)
    return job, True


def create_job(analysis: VideoAnalysis, options: DownloadOptions) -> tuple[DownloadJob, bool]:
    """Create and start the download of an analysed video (see `create_job_for`)."""
    return create_job_for(
        analysis.platform, analysis.video_id, analysis.url, analysis.data["video"], options, analysis.owner_id
    )


def retry_job(job: DownloadJob, filename: str | None = None) -> DownloadJob:
    """Retry a failed or cancelled job; yt-dlp resumes partial files.

    `filename`: new validated name when the failure came from the file name.
    """
    with _lock:
        _reload(job)
        if job.status not in (Status.FAILED, Status.CANCELLED):
            raise AppError("not_retryable", "Ce téléchargement ne peut pas être relancé.", 409)
        running = active_jobs()
        if any((j.platform, j.video_id, j.owner_id) == (job.platform, job.video_id, job.owner_id) for j in running):
            raise AppError("already_running", "Cette vidéo est déjà en cours de téléchargement.", 409)
        _check_name_unused(running, filename, own=job.pk, owner_id=job.owner_id)
        _check_capacity(running)
        options = dict(job.options or {})
        if filename:
            options["filename"] = filename
        DownloadJob.objects.filter(pk=job.pk).update(
            options=options,
            status=Status.PENDING,
            phase="starting",
            progress=0,
            downloaded_bytes=0,
            total_bytes=None,
            total_estimated=False,
            speed=None,
            eta=None,
            error_code="",
            error_message="",
            error_detail="",
            warnings=[],
            retryable=False,
            files=[],
            steps=[],
            attempts=job.attempts + 1,
            finished_at=None,
        )
        job.refresh_from_db()
        _launch(job)
    return job


def update_job_options(job: DownloadJob, options: DownloadOptions) -> DownloadJob:
    """Save new choices for a failed or cancelled job without restarting it."""
    with _lock:
        _reload(job)
        ensure_job_editable(job)
        old, new = job.options or {}, options.to_json()
        # A partial file must not be resumed with another format.
        if any(old.get(k) != new.get(k) for k in ("profile", "resolution", "audio_language")):
            _discard_partials(job.owner_id, str(old.get("filename") or ""))
        job.options = new
        job.save(update_fields=["options"])
    return job


def _reload(job: DownloadJob) -> None:
    """Read the job again; it may have been deleted since the request looked it up."""
    try:
        job.refresh_from_db()
    except DownloadJob.DoesNotExist:
        raise AppError("job_deleted", "Ce téléchargement a été supprimé.", 404) from None


def ensure_job_editable(job: DownloadJob) -> None:
    if job.status not in (Status.FAILED, Status.CANCELLED):
        raise AppError("not_editable", "Seul un téléchargement annulé ou en échec peut être modifié.", 409)


def _discard_partials(owner_id: int | None, stem: str) -> None:
    if owner_id is not None:
        adopt_partials(owner_id, stem)  # those of a former "u<id>" folder are discarded too
    folder = destination_for(owner_id)
    if not stem or not folder.is_dir():
        return
    for path in folder.iterdir():
        name = path.name
        if name.startswith(f"{stem}.") and (name.endswith((".part", ".ytdl")) or ".part-Frag" in name):
            path.unlink(missing_ok=True)


def _delete_job_files(job: DownloadJob) -> None:
    """Delete the files of a failed or cancelled job, never those of another download.

    Downloads of the same account can share a name (the first one failed before writing anything). The
    files then belong to the one that ran last, or to an active one: they are left to it.
    """

    def fold(name: str) -> str:
        return name.casefold() if CASE_INSENSITIVE_FS else name

    stem = str((job.options or {}).get("filename") or "")
    others = list(DownloadJob.objects.filter(owner_id=job.owner_id).exclude(pk=job.pk))
    for other in others:
        same_files = (
            fold(str((other.options or {}).get("filename") or "")) == fold(stem)
            if stem
            else (other.platform, other.video_id) == (job.platform, job.video_id)
        )
        ran_later = (other.started_at or other.created_at) > (job.started_at or job.created_at)
        if same_files and (other.is_active or (other.status != Status.DONE and ran_later)):
            return
    keep = {f["name"] for other in others for f in other.files or []}
    other_stems = {str(name) for other in others if (name := (other.options or {}).get("filename"))}
    try:
        delete_leftovers(job.owner_id, stem, job.video_id, keep, other_stems)
    except OSError as exc:
        raise AppError(
            "delete_failed",
            "Certains fichiers n'ont pas pu être supprimés : le téléchargement reste dans l'historique. "
            "Vérifiez les droits du dossier de destination, puis réessayez.",
            500,
            True,
            describe_exception(exc),
        ) from exc


def delete_job(job: DownloadJob) -> None:
    """Permanently remove a failed or cancelled job: its files, its history entry and the waiting list
    items that started it (they would otherwise come back as "not started").

    Files go first: if one cannot be deleted, the job stays and the deletion can be tried again.
    """
    with _lock:  # no retry can start while the files are being removed
        current = DownloadJob.objects.filter(pk=job.pk).first()
        if current is None:  # already deleted (two requests at once)
            return
        reconcile_stale([current])  # a "running" job without a thread is interrupted, not active
        if current.status not in (Status.FAILED, Status.CANCELLED):
            raise AppError("not_deletable", "Seul un téléchargement annulé ou en échec peut être supprimé.", 409)
        _delete_job_files(current)
        with transaction.atomic():
            WaitingItem.objects.filter(job=current).delete()
            current.delete()


def cancel_job(job: DownloadJob) -> DownloadJob:
    """Request cancellation; it takes effect at the next progress event."""
    with _lock:
        job.refresh_from_db()
        if not job.is_active:
            raise AppError("not_active", "Ce téléchargement n'est plus en cours.", 409)
        event = _active.get(str(job.id))
        if event is None:
            reconcile_stale([job])
        else:
            event.set()
            DownloadJob.objects.filter(pk=job.pk).update(phase="cancelling")
    job.refresh_from_db()
    return job
