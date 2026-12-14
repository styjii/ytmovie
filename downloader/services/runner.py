"""Exécution des téléchargements en arrière-plan.

Chaque téléchargement tourne dans un thread, hors du cycle requête/réponse. L'état
(progression, erreur, fichiers) est écrit en base : la page peut être rechargée ou
rouverte sans rien perdre. Le registre `_active` ne contient que les tâches vivantes
de ce processus ; une tâche « en cours » en base qui n'y figure pas a été interrompue
(redémarrage du serveur) et est marquée en échec, avec possibilité de la reprendre.

Prévu pour un seul processus serveur (runserver, ou gunicorn avec un worker et des
threads) : c'est le cas d'usage d'un outil personnel.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from django.conf import settings
from django.db import connections
from django.utils import timezone

from core import mediacheck
from core import platforms
from core.command import DownloadCommand
from core.errors import YTMovieError
from core.filenames import DestinationDirectory, suggest_stem
from core.formats import build_subtitle_args

from ..errors import AppError, classify_error, classify_exception, clean_message, describe_exception
from ..models import DownloadJob, VideoAnalysis
from .files import collect_files, file_entry, resolve_download_file
from .options import DownloadOptions
from . import cookies
from .ytdlp import build_ydl_opts

log = logging.getLogger("ytmovie")

_lock = threading.RLock()
_active: dict[str, threading.Event] = {}  # id de la tâche -> demande d'annulation

MAX_WARNINGS = 20
PROGRESS_THROTTLE_SECONDS = 0.5
SUBTITLE_EXT = {"vtt", "srt", "ass", "lrc", "ttml", "srv1", "srv2", "srv3", "json3", "sbv"}
Status = DownloadJob.Status


# --------------------------------------------------------------------------
# Suivi de progression
# --------------------------------------------------------------------------
# Un « sink » reçoit les champs de progression (phase, progress, downloaded_bytes, total_bytes,
# speed, eta) à chaque mise à jour.
Sink = Callable[[dict[str, Any]], None]


def database_sink(job_id: Any) -> Sink:
    """Enregistre la progression dans la tâche (tant qu'elle est « en cours »)."""

    def write(fields: dict[str, Any]) -> None:
        DownloadJob.objects.filter(pk=job_id, status=Status.RUNNING).update(**fields)

    return write


class ProgressTracker:
    """Transforme les événements de yt-dlp en progression globale persistée.

    Une vidéo MP4 + AAC se télécharge en deux fichiers (vidéo puis audio) : la
    progression est calculée sur l'ensemble, et ne recule jamais.
    """

    def __init__(
        self, job_id: Any, cancel: threading.Event | None = None, sink: "Sink | None" = None
    ) -> None:
        self.job_id = job_id
        self.cancel = cancel
        # Où va la progression : la base (interface web) ou le terminal (CLI), au choix de l'appelant.
        self.sink = sink or database_sink(job_id)
        self._files: dict[str, dict[str, Any]] = {}
        self._expected: int | None = None
        self._progress = 0.0
        self._last_flush = 0.0
        self.phase = "starting"
        self.speed: float | None = None
        self.eta: int | None = None

    # -- hooks yt-dlp -------------------------------------------------------
    def hook(self, d: dict[str, Any]) -> None:
        if self.cancel is not None and self.cancel.is_set():
            import yt_dlp

            raise yt_dlp.utils.DownloadCancelled()
        info = d.get("info_dict") or {}
        key = str(d.get("filename") or d.get("tmpfilename") or info.get("id") or "?")
        kind = self._kind(info)
        entry = self._files.setdefault(key, {"kind": kind, "downloaded": 0, "total": None})
        self._expected = self._expected or self._expected_total(info)

        status = d.get("status")
        if status == "downloading":
            entry["downloaded"] = int(d.get("downloaded_bytes") or 0)
            entry["total"] = d.get("total_bytes") or d.get("total_bytes_estimate") or entry["total"]
            self.speed = d.get("speed")
            self.eta = d.get("eta")
        elif status == "finished":
            size = d.get("total_bytes") or d.get("downloaded_bytes") or entry["downloaded"]
            entry["downloaded"] = entry["total"] = int(size or 0)
            self.speed, self.eta = None, None
        self.phase = {"video": "video", "audio": "audio", "subtitle": "subtitles"}.get(kind, "media")
        self._update_progress()
        self.flush()

    def postprocessor_hook(self, d: dict[str, Any]) -> None:
        if d.get("status") == "started":
            self.phase = "processing"
            self._progress = 100.0
            self.speed, self.eta = None, None
            self.flush(force=True)

    # -- calculs --------------------------------------------------------------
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

    @staticmethod
    def _expected_total(info: dict[str, Any]) -> int | None:
        formats = info.get("requested_formats") or [info]
        sizes = [f.get("filesize") or f.get("filesize_approx") for f in formats]
        return int(sum(sizes)) if sizes and all(sizes) else None

    def _media(self) -> list[dict[str, Any]]:
        return [f for f in self._files.values() if f["kind"] != "subtitle"]

    def totals(self) -> tuple[int, int | None]:
        media = self._media()
        downloaded = sum(f["downloaded"] for f in media)
        seen = sum(f["total"] or 0 for f in media)
        return downloaded, (self._expected or seen or None)

    def _update_progress(self) -> None:
        downloaded, total = self.totals()
        if total:
            self._progress = max(self._progress, min(99.9, downloaded / total * 100))

    # -- persistance ------------------------------------------------------------
    def flush(self, force: bool = False) -> None:
        now = time.monotonic()
        if not force and now - self._last_flush < PROGRESS_THROTTLE_SECONDS:
            return
        self._last_flush = now
        downloaded, total = self.totals()
        self.sink(
            {
                "phase": self.phase,
                "progress": round(self._progress, 1),
                "downloaded_bytes": downloaded,
                "total_bytes": total,
                "speed": self.speed,
                "eta": int(self.eta) if self.eta is not None else None,
            }
        )




# --------------------------------------------------------------------------
# Exécution d'une tâche
# --------------------------------------------------------------------------
def _finish(job_id: Any, **fields: Any) -> None:
    DownloadJob.objects.filter(pk=job_id).update(finished_at=timezone.now(), **fields)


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
    )


def _annotate(error: AppError, notes: list[str]) -> AppError:
    if notes:
        error.detail = "\n".join(filter(None, [error.detail, *notes]))
    return error


def missing_subtitles(options: DownloadOptions, files: list[dict[str, Any]]) -> list[str]:
    """Langues de sous-titres demandées pour lesquelles aucun fichier n'a été produit."""
    names = [f["name"] for f in files if f["kind"] == "subtitle"]
    requested = dict.fromkeys([*options.manual_subtitles, *options.auto_subtitles])
    return [
        code
        for code in requested
        if not any(re.search(rf"\.{re.escape(code)}\.[^.]+$", name) for name in names)
    ]


def result_warnings(logger: Any, options: DownloadOptions, files: list[dict[str, Any]]) -> list[str]:
    """Tout ce qui s'est mal passé sans faire échouer le téléchargement. yt-dlp traite par
    exemple un sous-titre introuvable comme un simple avertissement : on le transmet quand même."""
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


def _ensure_mp4(
    sink: Sink, files: list[dict[str, Any]], cancel: threading.Event | None
) -> tuple[list[dict[str, Any]], list[str]]:
    """Vérifie chaque vidéo téléchargée et la convertit en MP4 (H.264 + AAC) si elle ne l'est pas.

    Renvoie les fichiers à jour (le nom change si l'extension change) et les remarques à montrer.
    Sans ffprobe, la vérification est impossible : le fichier est conservé et on le dit."""
    import yt_dlp

    notes: list[str] = []
    result: list[dict[str, Any]] = []
    last_flush = 0.0

    def start(_problems: list[str]) -> None:
        sink({"phase": "converting", "progress": 0, "speed": None, "eta": None})

    def progress(percent: float) -> None:
        nonlocal last_flush
        now = time.monotonic()
        if now - last_flush >= PROGRESS_THROTTLE_SECONDS:
            last_flush = now
            sink({"phase": "converting", "progress": round(percent, 1)})

    for entry in files:
        path = resolve_download_file(entry["name"]) if entry["kind"] == "video" else None
        if path is None:
            result.append(entry)
            continue
        try:
            outcome = mediacheck.ensure_mp4(path, progress, cancel, start)
        except mediacheck.MediaCancelled:
            raise yt_dlp.utils.DownloadCancelled() from None
        except mediacheck.MediaToolMissing as exc:
            notes.append(f"Compatibilité du fichier non vérifiée : {exc}")
            result.append(entry)
            continue
        except mediacheck.MediaError as exc:
            raise AppError(
                "conversion_failed",
                f"{exc} Le fichier téléchargé est resté tel quel dans le dossier de destination : "
                f"« {entry['name']} ».",
                status=500,
                retryable=True,
                detail=exc.detail,
            ) from exc
        notes.extend(outcome.notes)
        result.append(file_entry(outcome.path) or entry)
    return result, notes


@dataclass(frozen=True)
class DownloadSpec:
    """Tout ce qu'il faut pour télécharger : indépendant de la base et de l'interface."""

    url: str
    platform: str
    video_id: str
    title: str
    options: DownloadOptions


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
    """Télécharge, collecte les fichiers, garantit le MP4 H.264 + AAC si la plateforme l'exige.

    C'est LE traitement commun à l'interface web (`run_job`) et à la CLI : mêmes arguments yt-dlp,
    mêmes cookies, mêmes noms de fichiers, mêmes vérifications, mêmes avertissements. Il ne touche
    pas à la base : la progression part vers `sink`, les erreurs sont levées (AppError, YTMovieError,
    erreurs yt-dlp, DownloadCancelled) pour que l'appelant les présente à sa façon.
    `cookie_notes` : liste que l'appelant garde pour y retrouver les cookies ignorés, même en cas d'échec.
    """
    import yt_dlp

    started = time.time()
    notes = cookie_notes if cookie_notes is not None else []
    options, platform = spec.options, spec.platform
    download_dir = settings.YTMOVIE_DIR
    destination = DestinationDirectory(download_dir)
    destination.check_writable()
    filename = options.filename
    if filename is None:  # tâche ancienne, sans nom choisi : nom original, sans identifiant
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
    ).arguments()

    def run(source):
        opts, logger = build_ydl_opts(args, source)
        tracker = ProgressTracker(None, cancel, sink)
        opts["progress_hooks"] = [tracker.hook]
        opts["postprocessor_hooks"] = [tracker.postprocessor_hook]
        with yt_dlp.YoutubeDL(opts) as ydl:
            return ydl.sanitize_info(ydl.extract_info(spec.url, download=True)), logger

    info, logger = cookies.run_with_cookies(run, notes, platform)
    files = collect_files(info or {}, spec.video_id, started, filename)
    if not files:
        if logger.lines:  # yt-dlp a signalé la cause sans lever d'exception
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
        files, conversion_notes = _ensure_mp4(sink, files, cancel)
    warnings = [*notes, *conversion_notes, *result_warnings(logger, options, files)][:MAX_WARNINGS]
    return Execution(files, warnings)


def failure_from(exc: BaseException, platform: str | None, notes: list[str]) -> AppError:
    """Erreur présentable (message, code, détail) pour n'importe quelle exception d'un téléchargement.
    Même classification dans l'interface web et dans la CLI."""
    import yt_dlp

    if isinstance(exc, AppError):
        return _annotate(exc, notes)
    if isinstance(exc, YTMovieError):
        return AppError("destination_error", clean_message(exc), 500, True, describe_exception(exc))
    if isinstance(exc, yt_dlp.utils.YoutubeDLError):
        return _annotate(classify_exception(exc, platform), notes)
    log.exception("Échec inattendu du téléchargement", exc_info=exc)
    return _annotate(classify_exception(exc, platform), notes)


def run_job(job_id: Any, cancel: threading.Event | None = None) -> DownloadJob:
    """Exécute la tâche jusqu'au bout (synchrone) et enregistre le résultat. Ne lève jamais."""
    import yt_dlp

    cookie_notes: list[str] = []  # cookies ignorés ou illisibles : jamais passés sous silence
    platform = None  # plateforme de la vidéo, connue dès que la tâche est lue (messages d'erreur)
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
        )
        spec = DownloadSpec(job.url, job.platform, job.video_id, job.title, options)
        result = execute_download(spec, database_sink(job_id), cancel, cookie_notes)
        total = result.total_bytes
        _finish(
            job_id,
            status=Status.DONE,
            phase="",
            progress=100,
            downloaded_bytes=total or 0,
            total_bytes=total,
            speed=None,
            eta=None,
            files=result.files,
            warnings=result.warnings,
        )
    except yt_dlp.utils.DownloadCancelled:
        _finish(job_id, status=Status.CANCELLED, phase="", speed=None, eta=None, retryable=True)
    except (Exception, SystemExit) as exc:
        _fail(job_id, failure_from(exc, platform, cookie_notes))
    return DownloadJob.objects.get(pk=job_id)


def _worker(job_id: Any, cancel: threading.Event) -> None:
    try:
        run_job(job_id, cancel)
    except BaseException:  # filet de sécurité : la tâche ne doit jamais rester « en cours »
        log.exception("Erreur fatale dans le thread du téléchargement %s", job_id)
        try:
            _fail(job_id, AppError("internal_error", "Erreur interne pendant le téléchargement.", 500, True))
        except Exception:
            # Le dernier recours a échoué (base verrouillée ?) : la tâche sera signalée
            # « interrompue » à la prochaine lecture, et la cause reste dans les journaux.
            log.exception("Impossible d'enregistrer l'échec du téléchargement %s", job_id)
    finally:
        with _lock:
            _active.pop(str(job_id), None)
        connections.close_all()  # chaque thread ferme ses propres connexions


def _launch(job: DownloadJob) -> None:
    cancel = threading.Event()
    _active[str(job.id)] = cancel
    threading.Thread(
        target=_worker, args=(job.id, cancel), name=f"ytmovie-{job.id}", daemon=True
    ).start()


# --------------------------------------------------------------------------
# Gestion des tâches (appelée par les vues)
# --------------------------------------------------------------------------
def is_alive(job_id: Any) -> bool:
    return str(job_id) in _active


def reconcile_stale(jobs: list[DownloadJob]) -> None:
    """Marque en échec les tâches « en cours » dont le thread n'existe plus."""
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


def _check_name_unused(running: list[DownloadJob], filename: str | None, own: Any = None) -> None:
    """Deux téléchargements en cours ne doivent jamais écrire dans le même fichier."""
    if filename and any(
        (j.options or {}).get("filename") == filename and j.pk != own for j in running
    ):
        raise AppError(
            "file_exists",
            "Un téléchargement en cours utilise déjà ce nom de fichier. "
            "Choisissez un autre nom ou attendez qu'il se termine.",
            409,
        )


def create_job(analysis: VideoAnalysis, options: DownloadOptions) -> tuple[DownloadJob, bool]:
    """Crée et lance un téléchargement. Renvoie (tâche, créée) ; si la même vidéo (même plateforme,
    même identifiant) est déjà en cours de téléchargement, renvoie cette tâche et False (aucun doublon)."""
    video = analysis.data["video"]
    with _lock:
        running = active_jobs()
        for job in running:
            if (job.platform, job.video_id) == (analysis.platform, analysis.video_id):
                return job, False
        _check_capacity(running)  # inutile de parler du nom si le téléchargement ne peut pas démarrer
        _check_name_unused(running, options.filename)
        job = DownloadJob.objects.create(
            platform=analysis.platform,
            video_id=analysis.video_id,
            url=analysis.url,
            title=video["title"],
            channel=video.get("channel") or "",
            thumbnail=video.get("thumbnail") or "",
            duration=video.get("duration"),
            options=options.to_json(),
        )
        _launch(job)
    return job, True


def retry_job(job: DownloadJob, filename: str | None = None) -> DownloadJob:
    """Relance une tâche en échec ou annulée ; yt-dlp reprend les fichiers partiels.

    `filename` : nouveau nom (déjà validé) quand l'échec venait du nom du fichier."""
    with _lock:
        job.refresh_from_db()
        if job.status not in (Status.FAILED, Status.CANCELLED):
            raise AppError("not_retryable", "Ce téléchargement ne peut pas être relancé.", 409)
        running = active_jobs()
        if any((j.platform, j.video_id) == (job.platform, job.video_id) for j in running):
            raise AppError(
                "already_running", "Cette vidéo est déjà en cours de téléchargement.", 409
            )
        _check_name_unused(running, filename, own=job.pk)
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
            speed=None,
            eta=None,
            error_code="",
            error_message="",
            error_detail="",
            warnings=[],
            retryable=False,
            files=[],
            attempts=job.attempts + 1,
            finished_at=None,
        )
        job.refresh_from_db()
        _launch(job)
    return job


def cancel_job(job: DownloadJob) -> DownloadJob:
    """Demande l'annulation ; elle prend effet au prochain événement de progression."""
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
