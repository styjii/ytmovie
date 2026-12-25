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
from pathlib import Path
from typing import Any, Callable, cast

from django.conf import settings
from django.db import connections
from django.utils import timezone

from core import hardware, mediacheck
from core import platforms
from core.command import DownloadCommand
from core.errors import YTMovieError
from core.filenames import DestinationDirectory, suggest_stem
from core.formats import build_subtitle_args

from ..errors import AppError, classify_error, classify_exception, clean_message, describe_exception
from ..models import DownloadJob, VideoAnalysis
from .files import adopt_partials, collect_files, destination_for, file_entry, resolve_download_file
from .options import DownloadOptions
from . import cookies, info_cache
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


# Phases où des octets sont téléchargés (le reste est du post-traitement ou de l'attente).
DOWNLOAD_PHASES = frozenset({"video", "audio", "media", "subtitles"})
# Post-traitements de yt-dlp, par nom : ils n'ont pas de progression mesurable (fusion, extraction…).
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
SPEED_WINDOW_SECONDS = 5.0
MIN_SPEED_SPAN_SECONDS = 0.5
MERGE_POLL_SECONDS = 0.5


class _Stream:
    """Un fichier téléchargé par yt-dlp (vidéo, audio, flux unique) et ce qu'on en sait."""

    __slots__ = (
        "key", "kind", "downloaded", "hook_total", "hook_estimate", "frag_index", "frag_count",
        "planned", "planned_exact", "finished", "contradicted", "_seen",
    )

    def __init__(self, key: str, kind: str) -> None:
        self.key, self.kind = key, kind
        self.downloaded = 0
        self.hook_total: int | None = None  # taille exacte annoncée par le serveur
        self.hook_estimate: int | None = None  # estimation de yt-dlp (flux sans taille exacte)
        self.frag_index: int | None = None  # fragments terminés
        self.frag_count: int | None = None
        self.planned: int | None = None  # taille annoncée par l'extracteur, avant le transfert
        self.planned_exact = False
        self.finished = False
        self.contradicted = False  # une source de taille s'est révélée inférieure aux octets reçus
        self._seen = False

    def measure(self) -> tuple[float, int, bool] | None:
        """(fraction faite 0-1, taille totale, taille exacte ?) ou None si rien de fiable.

        Chaque source de taille n'est retenue que si elle est compatible avec les octets déjà
        reçus : une taille inférieure est une estimation périmée, pas une vérité à plafonner.
        On passe alors à la source suivante, ou on déclare la taille inconnue."""
        done = self.downloaded
        if self.finished:
            return 1.0, done, True
        if self.hook_total:
            if self.hook_total >= done:
                return done / self.hook_total, self.hook_total, True
            self.contradicted = True
        if self.frag_count and self.frag_index is not None and 0 <= self.frag_index <= self.frag_count:
            fraction = self.frag_index / self.frag_count
            if fraction >= 0.05:  # extrapolation fiable : les fragments ont une durée comparable
                return fraction, max(done, round(done / fraction)), False
            if self.planned and self.planned >= done:  # début : l'annonce vaut mieux qu'une extrapolation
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
    """Transforme les événements de yt-dlp en progression persistée.

    Un téléchargement MP4 se fait en plusieurs fichiers (vidéo, audio…) et chaque fichier a sa
    propre taille, exacte (Content-Length), fragmentée (HLS/DASH : estimation) ou inconnue. La
    progression globale est la somme pondérée par les tailles de chaque fichier : si l'une des
    tailles est inconnue, le pourcentage et le total le sont aussi (barre indéterminée), au lieu
    d'afficher un chiffre faux. La vitesse et le temps restant sont calculés ici, sur le trafic
    réellement reçu, et non repris de yt-dlp (qui les donne par fichier, pas pour l'ensemble).

    Le post-traitement (fusion, extraction audio…) est une phase à part, sans pourcentage."""

    def __init__(
        self, job_id: Any, cancel: threading.Event | None = None, sink: "Sink | None" = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.job_id = job_id
        self.cancel = cancel
        # Où va la progression : la base (interface web) ou le terminal (CLI), au choix de l'appelant.
        self.sink = sink or database_sink(job_id)
        self._clock = clock
        self._streams: dict[str, _Stream] = {}
        self._transferred = 0  # octets réellement reçus (hors reprise d'un fichier partiel)
        self._samples: list[tuple[float, int]] = []
        self._progress = 0.0
        self._last_flush = 0.0
        self.phase = "starting"
        self.speed: float | None = None
        self.eta: int | None = None
        self._estimated_step = False  # fusion : pourcentage estimé d'après la taille écrite
        self._merge_stop = threading.Event()
        self._merge_thread: threading.Thread | None = None

    # -- plan : formats choisis par yt-dlp, connus avant le premier octet ---------
    def plan(self, info: dict[str, Any]) -> None:
        for fmt in info.get("requested_formats") or [info]:
            kind = self._kind(fmt)
            key = str(fmt.get("format_id") or fmt.get("id") or "?")
            stream = self._streams.setdefault(key, _Stream(key, kind))
            exact, approx = fmt.get("filesize"), fmt.get("filesize_approx")
            stream.planned = int(exact or approx or 0) or None
            stream.planned_exact = bool(exact)

    # -- hooks yt-dlp -------------------------------------------------------
    def hook(self, d: dict[str, Any]) -> None:
        if self.cancel is not None and self.cancel.is_set():
            import yt_dlp.utils

            raise yt_dlp.utils.DownloadCancelled()
        info = d.get("info_dict") or {}
        key = str(info.get("format_id") or d.get("filename") or d.get("tmpfilename") or info.get("id") or "?")
        stream = self._streams.get(key)
        if stream is None:
            stream = self._streams[key] = _Stream(key, self._kind(info))
            # Sans plan, `info` décrit ce seul fichier. (Avec plan, `filesize_approx` d'un événement
            # peut être la somme de tous les formats : on ne s'en sert pas.)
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
        self.flush()

    def postprocessor_hook(self, d: dict[str, Any]) -> None:
        name = str(d.get("postprocessor") or "")
        if POST_PHASES.get(name) == "merging" and d.get("status") == "finished":
            self.close()
        if d.get("status") != "started" or name == PLANNER_NAME:
            return
        # Certains post-traitements tournent AVANT le téléchargement (ex. conversion des
        # sous-titres) : ils ne signifient pas que le téléchargement est fini.
        if not self.downloads_complete():
            return
        self.phase = POST_PHASES.get(name, "processing")
        self.speed, self.eta = None, None
        self.flush(force=True)
        if self.phase == "merging":
            self._watch_merge(d.get("info_dict") or {})

    # -- fusion ---------------------------------------------------------------
    def _watch_merge(self, info: dict[str, Any]) -> None:
        """yt-dlp n'annonce aucune progression pendant la fusion. Elle copie les flux sans les
        réencoder : le fichier temporaire approche donc la somme des fichiers d'entrée."""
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
                    except OSError:  # pas encore créé, ou déjà renommé
                        continue
                    # 99 % au plus : FFmpeg finalise encore le fichier après la copie.
                    value = min(99.0, written / expected * 100)
                    if value > self._progress:
                        self._progress = value
                        self.flush(force=True)
            finally:
                connections.close_all()

        self._merge_thread = threading.Thread(target=watch, daemon=True)
        self._merge_thread.start()

    def close(self) -> None:
        """Arrête le suivi de la fusion (terminée, en échec ou interrompue)."""
        self._merge_stop.set()
        if self._merge_thread is not None:
            self._merge_thread.join()
            self._merge_thread = None
        self._estimated_step = False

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

    def _media(self) -> list[_Stream]:
        return [s for s in self._streams.values() if s.kind != "subtitle"]

    def downloads_complete(self) -> bool:
        media = self._media()
        return bool(media) and all(s.finished for s in media)

    def _count_traffic(self, stream: _Stream, downloaded: int) -> None:
        if stream._seen and downloaded > stream.downloaded:
            self._transferred += downloaded - stream.downloaded
        stream._seen = True  # le premier événement fixe la base (reprise d'un .part comprise)

    def totals(self) -> tuple[int, int | None, bool]:
        """(octets reçus, taille totale ou None si inconnue, la taille est-elle une estimation ?).
        Une taille inconnue pour un seul des fichiers rend le total inconnu : jamais de somme partielle."""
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
        # 100 % est réservé au moment où chaque fichier est terminé ; avant, l'estimation
        # (fragments comptés, dernier octet pas encore reçu) reste sous la barre.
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
        else:  # taille inconnue ou transfert arrêté : pas de temps restant plutôt qu'un temps faux
            self.eta = None

    # -- persistance ------------------------------------------------------------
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
            }
        )


def planner_postprocessor(tracker: ProgressTracker):
    """Post-traitement « avant téléchargement » qui transmet au suivi les formats choisis par
    yt-dlp (`requested_formats`), absents des événements de progression."""
    from yt_dlp.postprocessor.common import PostProcessor

    class FormatPlanner(PostProcessor):
        def run(self, information: Any) -> tuple[list[str], Any]:  # nom du paramètre : celui de yt-dlp
            tracker.plan(information)
            return [], information

    return FormatPlanner()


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


def conversion_threads() -> int:
    """Fils FFmpeg d'une conversion : fixés dans .env, sinon les cœurs divisés entre les tâches actives
    (la conversion qui démarre compte déjà parmi elles), pour que plusieurs conversions ne se disputent pas
    le processeur et ne multiplient pas la mémoire."""
    if settings.YTMOVIE_FFMPEG_THREADS:
        return settings.YTMOVIE_FFMPEG_THREADS
    with _lock:
        active = len(_active)
    return hardware.ffmpeg_threads(settings.YTMOVIE_RESOURCES, max(1, active))


def _ensure_mp4(
    sink: Sink, files: list[dict[str, Any]], cancel: threading.Event | None
) -> tuple[list[dict[str, Any]], list[str]]:
    """Vérifie chaque vidéo téléchargée et la convertit en MP4 (H.264 + AAC) si elle ne l'est pas.

    Renvoie les fichiers à jour (le nom change si l'extension change) et les remarques à montrer.
    Sans ffprobe, la vérification est impossible : le fichier est conservé et on le dit."""
    import yt_dlp.utils

    notes: list[str] = []
    result: list[dict[str, Any]] = []
    last_flush = 0.0

    def start(_problems: list[str]) -> None:
        sink({"phase": "converting", "progress": 0, "total_estimated": False, "speed": None, "eta": None})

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
    # Dossier de destination propre au compte (web) ; None : YTMOVIE_DIR lui-même (CLI).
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
    """Télécharge, collecte les fichiers, garantit le MP4 H.264 + AAC si la plateforme l'exige.

    C'est LE traitement commun à l'interface web (`run_job`) et à la CLI : mêmes arguments yt-dlp,
    mêmes cookies, mêmes noms de fichiers, mêmes vérifications, mêmes avertissements. Il ne touche
    pas à la base : la progression part vers `sink`, les erreurs sont levées (AppError, YTMovieError,
    erreurs yt-dlp, DownloadCancelled) pour que l'appelant les présente à sa façon.
    `cookie_notes` : liste que l'appelant garde pour y retrouver les cookies ignorés, même en cas d'échec.
    """
    import yt_dlp.utils

    started = time.time()
    notes = cookie_notes if cookie_notes is not None else []
    options, platform = spec.options, spec.platform
    download_dir = spec.directory if spec.directory is not None else settings.YTMOVIE_DIR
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
        concurrent_fragments=settings.YTMOVIE_FRAGMENT_THREADS,
    ).arguments()

    def download(source, analysis):
        """Un passage de yt-dlp. `analysis` : extraction déjà faite (None : on interroge le site)."""
        opts, logger = build_ydl_opts(args, source)
        tracker = ProgressTracker(None, cancel, sink)
        opts["progress_hooks"] = [tracker.hook]
        opts["postprocessor_hooks"] = [tracker.postprocessor_hook]
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.add_post_processor(planner_postprocessor(tracker), when="before_dl")
                if analysis is not None:
                    result = ydl.process_ie_result(analysis, download=True)  # sans nouvelle extraction
                else:
                    result = ydl.extract_info(spec.url, download=True)
                return ydl.sanitize_info(result), logger
        finally:
            tracker.close()

    reusable = [settings.YTMOVIE_REUSE_ANALYSIS]

    def run(source):
        analysis = None
        if reusable[0]:
            reusable[0] = False  # une autre source de cookies (nouvel essai) repart d'une extraction neuve
            analysis = info_cache.recall(platform, spec.video_id)
        if analysis is not None:
            try:
                return download(source, analysis)
            except yt_dlp.utils.DownloadCancelled:
                raise
            except (yt_dlp.utils.DownloadError, yt_dlp.utils.ExtractorError) as exc:
                # Adresse refusée ou expirée, réseau : l'extraction habituelle reprend la main.
                info_cache.forget(platform, spec.video_id)
                log.info("Analyse mémorisée inutilisable (%s) : nouvelle extraction.", clean_message(exc))
        return download(source, None)

    info, logger = cookies.run_with_cookies(run, notes, platform)
    files = collect_files(cast("dict[str, Any]", info or {}), spec.video_id, started, filename, directory=Path(download_dir))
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
    """Exécute la tâche jusqu'au bout (synchrone) et enregistre le résultat. Ne lève jamais."""
    import yt_dlp.utils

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


def _check_name_unused(
    running: list[DownloadJob], filename: str | None, own: Any = None, owner_id: int | None = None
) -> None:
    """Deux téléchargements en cours ne doivent jamais écrire dans le même fichier. Chaque compte a son
    dossier : seuls les téléchargements du même compte sont comparés."""
    if filename and any(
        (j.options or {}).get("filename") == filename and j.pk != own and j.owner_id == owner_id
        for j in running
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
    """Crée et lance un téléchargement à partir de ce qu'il faut pour le décrire (plateforme,
    identifiant, URL canonique, fiche de la vidéo). Renvoie (tâche, créée) ; si la même vidéo
    (même plateforme, même identifiant) est déjà en cours de téléchargement, renvoie cette tâche
    et False (aucun doublon). Les doublons ne se cherchent que parmi les téléchargements du même
    compte (`owner_id`) : un autre compte n'obtient jamais la tâche de quelqu'un d'autre. La capacité
    (nombre de téléchargements simultanés) est, elle, celle du serveur : elle se partage.

    C'est le seul point de création des tâches : la confirmation de la page « Télécharger » et le
    lancement depuis la liste d'attente y passent, avec les mêmes contrôles (capacité, doublons,
    nom de fichier déjà utilisé par une tâche en cours)."""
    with _lock:
        running = active_jobs()
        for job in running:
            if (job.platform, job.video_id, job.owner_id) == (platform, video_id, owner_id):
                return job, False
        _check_capacity(running)  # inutile de parler du nom si le téléchargement ne peut pas démarrer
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
    """Crée et lance le téléchargement d'une vidéo analysée (voir `create_job_for`)."""
    return create_job_for(
        analysis.platform, analysis.video_id, analysis.url, analysis.data["video"], options, analysis.owner_id
    )


def retry_job(job: DownloadJob, filename: str | None = None) -> DownloadJob:
    """Relance une tâche en échec ou annulée ; yt-dlp reprend les fichiers partiels.

    `filename` : nouveau nom (déjà validé) quand l'échec venait du nom du fichier."""
    with _lock:
        job.refresh_from_db()
        if job.status not in (Status.FAILED, Status.CANCELLED):
            raise AppError("not_retryable", "Ce téléchargement ne peut pas être relancé.", 409)
        running = active_jobs()
        if any((j.platform, j.video_id, j.owner_id) == (job.platform, job.video_id, job.owner_id) for j in running):
            raise AppError(
                "already_running", "Cette vidéo est déjà en cours de téléchargement.", 409
            )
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
            attempts=job.attempts + 1,
            finished_at=None,
        )
        job.refresh_from_db()
        _launch(job)
    return job


def update_job_options(job: DownloadJob, options: DownloadOptions) -> DownloadJob:
    """Enregistre les nouveaux choix d'une tâche en échec ou annulée, sans la relancer."""
    with _lock:
        job.refresh_from_db()
        ensure_job_editable(job)
        old, new = job.options or {}, options.to_json()
        # Un fichier partiel ne doit pas être repris avec un autre format.
        if any(old.get(k) != new.get(k) for k in ("profile", "resolution", "audio_language")):
            _discard_partials(job.owner_id, str(old.get("filename") or ""))
        job.options = new
        job.save(update_fields=["options"])
    return job


def ensure_job_editable(job: DownloadJob) -> None:
    if job.status not in (Status.FAILED, Status.CANCELLED):
        raise AppError("not_editable", "Seul un téléchargement annulé ou en échec peut être modifié.", 409)


def _discard_partials(owner_id: int | None, stem: str) -> None:
    if owner_id is not None:
        adopt_partials(owner_id, stem)  # ceux d'un ancien dossier « u<id> » sont écartés aussi
    folder = destination_for(owner_id)
    if not stem or not folder.is_dir():
        return
    for path in folder.iterdir():
        name = path.name
        if name.startswith(f"{stem}.") and (name.endswith((".part", ".ytdl")) or ".part-Frag" in name):
            path.unlink(missing_ok=True)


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
