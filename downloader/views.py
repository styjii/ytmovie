"""Vues : la page, l'API JSON (analyse, téléchargements) et l'accès aux fichiers.

Les vues ne contiennent pas de logique de téléchargement : elles valident, appellent
les services (`services/`) et sérialisent. Analyse (`/api/analyze/`) et téléchargement
(`/api/downloads/`) sont deux étapes distinctes ; rien ne démarre sans confirmation.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import timedelta
from functools import wraps

from django.core.exceptions import ValidationError
from django.http import FileResponse, Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.views.csrf import csrf_failure as default_csrf_failure
from django.views.decorators.http import require_GET

from core import ytmovie

from .errors import AppError
from .models import DownloadJob, VideoAnalysis
from .services import analysis as analysis_service
from .services import runner
from .services.files import resolve_download_file
from .services.options import DownloadOptions, parse_download_request
from .services.system import system_status
from .validators import parse_youtube_url

log = logging.getLogger("ytmovie")

MAX_BODY_BYTES = 64 * 1024
ANALYSIS_LIFETIME = timedelta(hours=2)
RECENT_JOBS = 12
# Les analyses interrogent YouTube pendant plusieurs secondes : on limite leur nombre simultané.
_analysis_slots = threading.BoundedSemaphore(3)


# --------------------------------------------------------------------------
# Outils
# --------------------------------------------------------------------------
def api(*methods: str):
    """Vue JSON : méthodes autorisées, erreurs en JSON, jamais de cache."""

    def decorator(view):
        @wraps(view)
        def wrapper(request: HttpRequest, *args, **kwargs):
            if request.method not in methods:
                response = JsonResponse(
                    {
                        "error": {
                            "code": "method_not_allowed",
                            "message": "Méthode non autorisée.",
                            "retryable": False,
                        }
                    },
                    status=405,
                )
                response["Allow"] = ", ".join(methods)
            else:
                try:
                    response = view(request, *args, **kwargs)
                except AppError as exc:
                    response = JsonResponse(exc.payload(), status=exc.status)
                except Http404:
                    response = JsonResponse(
                        {"error": {"code": "not_found", "message": "Élément introuvable.", "retryable": False}},
                        status=404,
                    )
                except Exception:
                    log.exception("Erreur inattendue dans %s", view.__name__)
                    response = JsonResponse(
                        {
                            "error": {
                                "code": "internal_error",
                                "message": "Erreur interne. Consultez les journaux du serveur.",
                                "retryable": False,
                            }
                        },
                        status=500,
                    )
            response["Cache-Control"] = "no-store"
            return response

        return wrapper

    return decorator


def read_json(request: HttpRequest) -> dict:
    try:
        length = int(request.META.get("CONTENT_LENGTH") or 0)
    except ValueError:
        length = 0
    if length > MAX_BODY_BYTES:
        raise AppError("payload_too_large", "Requête trop volumineuse.", 413)
    try:
        data = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        raise AppError("invalid_json", "Requête illisible (JSON attendu).", 400) from None
    if not isinstance(data, dict):
        raise AppError("invalid_json", "Requête illisible (objet JSON attendu).", 400)
    return data


def csrf_failure(request: HttpRequest, reason: str = "") -> HttpResponse:
    """Échec CSRF : réponse JSON pour l'API, page standard de Django sinon."""
    if request.path.startswith("/api/"):
        return JsonResponse(
            {
                "error": {
                    "code": "csrf_failed",
                    "message": "Session expirée ou requête refusée. Rechargez la page.",
                    "retryable": False,
                }
            },
            status=403,
        )
    return default_csrf_failure(request, reason)


def job_payload(job: DownloadJob) -> dict:
    options = job.options or {}
    files = [
        {
            "index": index,
            "name": entry["name"].rsplit("/", 1)[-1],
            "size": entry["size"],
            "kind": entry["kind"],
            "url": reverse("downloader:download-file", args=[job.id, index]),
        }
        for index, entry in enumerate(job.files or [])
    ]
    error = None
    if job.status in (DownloadJob.Status.FAILED, DownloadJob.Status.CANCELLED) and job.error_code:
        error = {
            "code": job.error_code,
            "message": job.error_message,
            "retryable": job.retryable,
        }
    return {
        "id": str(job.id),
        "status": job.status,
        "phase": job.phase,
        "active": job.is_active,
        "progress": job.progress,
        "downloaded_bytes": job.downloaded_bytes,
        "total_bytes": job.total_bytes,
        "speed": job.speed,
        "eta": job.eta,
        "video": {
            "id": job.video_id,
            "title": job.title,
            "channel": job.channel,
            "thumbnail": job.thumbnail,
            "duration": job.duration,
        },
        "options": {
            "profile": options.get("profile"),
            "resolution": options.get("resolution"),
            "audio_language": options.get("audio_language"),
            "manual_subtitles": options.get("manual_subtitles", []),
            "auto_subtitles": options.get("auto_subtitles", []),
        },
        "error": error,
        "files": files,
        "attempts": job.attempts,
        "created_at": job.created_at.isoformat(),
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
    }


def purge_old_analyses() -> None:
    VideoAnalysis.objects.filter(created_at__lt=timezone.now() - ANALYSIS_LIFETIME).delete()


# --------------------------------------------------------------------------
# Page
# --------------------------------------------------------------------------
@require_GET
def index(request: HttpRequest) -> HttpResponse:
    return render(request, "downloader/index.html")


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------
@api("GET")
def status(request: HttpRequest) -> JsonResponse:
    """Prérequis du serveur (FFmpeg, moteur JS, dossier) : aucune donnée sensible."""
    return JsonResponse(system_status())


@api("POST")
def analyze(request: HttpRequest) -> JsonResponse:
    """Étape 1 : valider l'URL puis lire les métadonnées, sans rien télécharger."""
    parsed = parse_youtube_url(read_json(request).get("url"))
    if not _analysis_slots.acquire(blocking=False):
        raise AppError(
            "busy", "Plusieurs analyses sont en cours : réessayez dans un instant.", 429, True
        )
    try:
        info = analysis_service.extract_video_info(parsed.canonical_url)
    finally:
        _analysis_slots.release()
    data = analysis_service.build_analysis(info, parsed)
    purge_old_analyses()
    record = VideoAnalysis.objects.create(
        video_id=parsed.video_id,
        url=parsed.canonical_url,
        title=data["video"]["title"],
        data=data,
    )
    return JsonResponse({"analysis_id": str(record.id), **data})


@api("GET", "POST")
def downloads(request: HttpRequest) -> JsonResponse:
    if request.method == "GET":
        jobs = list(DownloadJob.objects.all()[:RECENT_JOBS])
        runner.reconcile_stale(jobs)
        return JsonResponse({"jobs": [job_payload(j) for j in jobs]})
    return start_download(request)


def start_download(request: HttpRequest) -> JsonResponse:
    """Étape 2 : après confirmation, valider les options puis lancer le téléchargement."""
    payload = read_json(request)
    status_info = system_status()
    if not status_info["ffmpeg"]:
        raise AppError(
            "ffmpeg_missing",
            "FFmpeg est introuvable sur le serveur : installez-le puis réessayez.",
            503,
            True,
        )
    analysis_id = payload.get("analysis_id")
    try:
        record = VideoAnalysis.objects.get(pk=analysis_id)
    except (VideoAnalysis.DoesNotExist, ValidationError, ValueError, TypeError):
        raise AppError(
            "analysis_expired",
            "Cette analyse n'existe plus. Relancez l'analyse de l'URL.",
            410,
        ) from None
    if record.created_at < timezone.now() - ANALYSIS_LIFETIME:
        raise AppError(
            "analysis_expired", "Cette analyse a expiré. Relancez l'analyse de l'URL.", 410
        )
    options: DownloadOptions = parse_download_request(record.data, payload)
    job, created = runner.create_job(record, options)
    response = JsonResponse({"job": job_payload(job), "already_running": not created})
    response.status_code = 201 if created else 200
    return response


@api("GET")
def download_detail(request: HttpRequest, job_id) -> JsonResponse:
    job = get_object_or_404(DownloadJob, pk=job_id)
    runner.reconcile_stale([job])
    return JsonResponse({"job": job_payload(job)})


@api("POST")
def download_cancel(request: HttpRequest, job_id) -> JsonResponse:
    job = get_object_or_404(DownloadJob, pk=job_id)
    return JsonResponse({"job": job_payload(runner.cancel_job(job))})


@api("POST")
def download_retry(request: HttpRequest, job_id) -> JsonResponse:
    job = get_object_or_404(DownloadJob, pk=job_id)
    if not system_status()["ffmpeg"]:
        raise AppError(
            "ffmpeg_missing",
            "FFmpeg est introuvable sur le serveur : installez-le puis réessayez.",
            503,
            True,
        )
    return JsonResponse({"job": job_payload(runner.retry_job(job))})


# --------------------------------------------------------------------------
# Fichiers
# --------------------------------------------------------------------------
@require_GET
def download_file(request: HttpRequest, job_id, index: int) -> FileResponse:
    """Envoie un fichier enregistré. Le chemin vient de la base, jamais de la requête."""
    job = get_object_or_404(DownloadJob, pk=job_id, status=DownloadJob.Status.DONE)
    try:
        entry = job.files[index]
    except (IndexError, TypeError):
        raise Http404("Fichier inconnu.") from None
    path = resolve_download_file(entry["name"])
    if path is None:
        raise Http404("Le fichier n'est plus présent dans le dossier de téléchargement.")
    return FileResponse(open(path, "rb"), as_attachment=True, filename=path.name)
