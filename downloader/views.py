"""Vues : la page, l'API JSON (analyse, téléchargements) et l'accès aux fichiers.

Toutes les pages et routes de l'API exigent un compte connecté (sauf l'import des cookies par jeton) et
ne montrent que les données de ce compte : une analyse, un téléchargement, un fichier d'un autre compte
est « introuvable » (404), jamais « interdit », pour ne pas révéler qu'il existe.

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

from django.contrib import messages
from django.contrib.auth.decorators import login_not_required, login_required
from django.core.exceptions import ValidationError
from django.http import FileResponse, Http404, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.csrf import csrf_failure as default_csrf_failure
from django.views.decorators.http import require_GET

from core import platforms
from core.filenames import name_unit, suggest_stem

from .errors import AppError, describe_exception
from .models import DownloadJob, VideoAnalysis
from .services import analysis as analysis_service
from .services import naming, runner
from .services.files import resolve_download_file
from .services.options import DownloadOptions, parse_download_request, parse_filename
from .services.system import system_status
from .validators import ParsedVideoUrl, parse_media_url

log = logging.getLogger("ytmovie")

MAX_BODY_BYTES = 64 * 1024
ANALYSIS_LIFETIME = timedelta(hours=2)
RECENT_JOBS = 12
# Les analyses interrogent YouTube pendant plusieurs secondes : on limite leur nombre simultané.
_analysis_slots = threading.BoundedSemaphore(3)


# --------------------------------------------------------------------------
# Outils
# --------------------------------------------------------------------------
def api(*methods: str, public: bool = False):
    """Vue JSON : méthodes autorisées, compte connecté, erreurs en JSON, jamais de cache.

    `public=True` : la vue n'exige pas de session (elle fait sa propre authentification : jeton
    d'import des cookies, droits d'administrateur)."""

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
            elif not public and not request.user.is_authenticated:
                response = JsonResponse(
                    {
                        "error": {
                            "code": "auth_required",
                            "message": "Connexion requise : votre session a expiré ou vous n'êtes pas connecté.",
                            "retryable": False,
                        }
                    },
                    status=401,
                )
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
                except Exception as exc:
                    log.exception("Erreur inattendue dans %s", view.__name__)
                    # Jamais d'erreur muette : le type et le message (nettoyé des secrets) sont
                    # transmis à l'interface, en plus du détail complet dans les journaux.
                    error = AppError(
                        "internal_error",
                        "Erreur interne du serveur. La cause technique est indiquée dans les "
                        "détails et dans les journaux du serveur.",
                        500,
                        False,
                        describe_exception(exc),
                    )
                    response = JsonResponse(error.payload(), status=500)
            response["Cache-Control"] = "no-store"
            return response

        # La session est vérifiée ci-dessus (réponse JSON 401) : le middleware de connexion, qui
        # répondrait par une redirection HTML, ne doit pas s'en mêler.
        return login_not_required(wrapper)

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
    if request.path.startswith("/accounts/") or request.path == reverse("admin-login"):
        # Formulaire resté ouvert trop longtemps (ou cookies effacés) : on le réaffiche, avec une explication.
        messages.warning(request, "Le formulaire a expiré. Réessayez, s'il vous plaît.")
        return redirect(request.get_full_path() if request.method == "GET" else request.path)
    return default_csrf_failure(request, reason)


def current_user_id(request: HttpRequest) -> int:
    """Identifiant du compte connecté (les vues qui l'appellent exigent une session ouverte)."""
    return int(request.user.pk or 0)


def own_job(request: HttpRequest, job_id) -> DownloadJob:
    """La tâche, si elle appartient au compte connecté ; 404 sinon (même réponse qu'une tâche inconnue)."""
    return get_object_or_404(DownloadJob, pk=job_id, owner=request.user)


def job_filename(job: DownloadJob) -> dict:
    """Nom du fichier de la tâche (sans extension) et limite de longueur, pour pouvoir le corriger."""
    try:
        limit = naming.name_limit(job.owner_id)
    except AppError:
        return {"stem": (job.options or {}).get("filename"), "limit": None, "unit": name_unit()}
    stem = (job.options or {}).get("filename") or suggest_stem(job.title or "video", limit)
    return {"stem": stem, "limit": limit, "unit": name_unit()}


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
            "detail": job.error_detail,
            "retryable": job.retryable,
        }
    site = platforms.get(job.platform)
    return {
        "id": str(job.id),
        "platform": {"key": site.key, "label": site.label},
        "status": job.status,
        "phase": job.phase,
        "active": job.is_active,
        "progress": job.progress,
        "downloaded_bytes": job.downloaded_bytes,
        "total_bytes": job.total_bytes,
        "total_estimated": job.total_estimated,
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
        "filename": job_filename(job),
        "error": error,
        "warnings": job.warnings or [],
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
@login_required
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


@api("GET")
def supported_platforms(request: HttpRequest) -> JsonResponse:
    """Plateformes prises en charge (nom, hôtes, exemple) : l'interface s'en sert pour reconnaître
    la plateforme au fil de la saisie, sans dupliquer la liste. Le serveur reste seul juge."""
    return JsonResponse({"platforms": platforms.public_list()})


def run_analysis(raw_url: object, owner_id: int | None = None) -> tuple[ParsedVideoUrl, dict]:
    """Valider l'URL (YouTube ou Facebook, détecté d'après l'adresse) puis lire les métadonnées,
    sans rien télécharger. Renvoie l'URL analysée et la description des options disponibles.

    Partagé par `/api/analyze/` et par l'ajout direct à la liste d'attente : même limite
    d'analyses simultanées, mêmes erreurs. `owner_id` : le compte, dont le dossier sert à proposer un nom libre."""
    parsed = parse_media_url(raw_url)
    if not _analysis_slots.acquire(blocking=False):
        raise AppError(
            "busy", "Plusieurs analyses sont en cours : réessayez dans un instant.", 429, True
        )
    try:
        info = analysis_service.extract_video_info(parsed.canonical_url)
    finally:
        _analysis_slots.release()
    data = analysis_service.build_analysis(info, parsed)
    data["filename"] = naming.name_info(data["video"], owner_id)
    return parsed, data


@api("POST")
def analyze(request: HttpRequest) -> JsonResponse:
    """Étape 1 : valider l'URL (YouTube ou Facebook, détecté d'après l'adresse) puis lire les
    métadonnées, sans rien télécharger."""
    parsed, data = run_analysis(read_json(request).get("url"), current_user_id(request))
    purge_old_analyses()
    record = VideoAnalysis.objects.create(
        owner=request.user,
        platform=parsed.platform,
        video_id=data["video"]["id"],  # identifiant réel : celui de yt-dlp pour un lien court Facebook
        url=parsed.canonical_url,
        title=data["video"]["title"],
        data=data,
    )
    return JsonResponse({"analysis_id": str(record.id), **data})


def _analysis_record(request: HttpRequest, analysis_id: object) -> VideoAnalysis:
    """L'analyse de ce compte. Celle d'un autre compte est traitée comme une analyse expirée."""
    try:
        record = VideoAnalysis.objects.get(pk=analysis_id, owner=request.user)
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
    return record


@api("POST")
def check_filename(request: HttpRequest) -> JsonResponse:
    """Valide le nom choisi avant la confirmation : renvoie le nom qui sera réellement utilisé
    (nettoyé, raccourci), ce qui a été modifié, et refuse un nom déjà pris."""
    payload = read_json(request)
    record = _analysis_record(request, payload.get("analysis_id"))
    stem, notes = parse_filename(record.data, payload.get("filename"), current_user_id(request))
    naming.ensure_free(stem, record.video_id, current_user_id(request))
    return JsonResponse({"filename": stem, "notes": notes})


@api("GET", "POST")
def downloads(request: HttpRequest) -> JsonResponse:
    if request.method == "GET":
        jobs = list(DownloadJob.objects.filter(owner=request.user)[:RECENT_JOBS])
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
    record = _analysis_record(request, payload.get("analysis_id"))
    options: DownloadOptions = parse_download_request(record.data, payload, current_user_id(request))
    naming.ensure_free(options.filename, record.video_id, current_user_id(request))
    job, created = runner.create_job(record, options)
    response = JsonResponse(
        {
            "job": job_payload(job),
            "already_running": not created,
            "filename_notes": list(options.filename_notes),
        }
    )
    response.status_code = 201 if created else 200
    return response


@api("GET")
def download_detail(request: HttpRequest, job_id) -> JsonResponse:
    job = own_job(request, job_id)
    runner.reconcile_stale([job])
    return JsonResponse({"job": job_payload(job)})


@api("POST")
def download_cancel(request: HttpRequest, job_id) -> JsonResponse:
    job = own_job(request, job_id)
    return JsonResponse({"job": job_payload(runner.cancel_job(job))})


@api("POST")
def download_retry(request: HttpRequest, job_id) -> JsonResponse:
    job = own_job(request, job_id)
    if not system_status()["ffmpeg"]:
        raise AppError(
            "ffmpeg_missing",
            "FFmpeg est introuvable sur le serveur : installez-le puis réessayez.",
            503,
            True,
        )
    payload = read_json(request)
    filename, notes = None, []
    if payload.get("filename") is not None:  # l'échec venait du nom : on en propose un autre
        stem, notes = naming.normalize(payload["filename"], job.owner_id)
        if stem != (job.options or {}).get("filename"):
            naming.ensure_free(stem, job.video_id, job.owner_id)
            filename = stem
    retried = runner.retry_job(job, filename)
    return JsonResponse({"job": job_payload(retried), "filename_notes": notes})


# --------------------------------------------------------------------------
# Fichiers
# --------------------------------------------------------------------------
@login_required
@require_GET
def download_file(request: HttpRequest, job_id, index: int) -> FileResponse | HttpResponse:
    """Envoie un fichier enregistré. Le chemin vient de la base, jamais de la requête, et la tâche doit
    appartenir au compte connecté."""
    job = get_object_or_404(DownloadJob, pk=job_id, owner=request.user, status=DownloadJob.Status.DONE)
    try:
        entry = job.files[index]
    except (IndexError, TypeError):
        raise Http404("Fichier inconnu.") from None
    path = resolve_download_file(entry["name"], job.owner_id)
    if path is None:
        raise Http404("Le fichier n'est plus présent dans le dossier de téléchargement.")
    try:
        handle = open(path, "rb")
    except OSError as exc:
        log.exception("Lecture impossible de %s", path)
        return HttpResponse(
            f"Le serveur ne peut pas lire ce fichier : {describe_exception(exc)}",
            status=500,
            content_type="text/plain; charset=utf-8",
        )
    return FileResponse(handle, as_attachment=True, filename=path.name)


@api("GET")
def download_file_check(request: HttpRequest, job_id, index: int) -> JsonResponse:
    """Vérifie, avant que le navigateur ne lance le transfert, que le fichier est lisible :
    sinon l'utilisateur verrait un échec muet dans le gestionnaire de téléchargements."""
    job = own_job(request, job_id)
    if job.status != DownloadJob.Status.DONE:
        raise AppError("not_ready", "Ce téléchargement n'est pas terminé.", 409)
    try:
        entry = job.files[index]
    except (IndexError, TypeError):
        raise AppError("file_unknown", "Ce fichier n'existe pas pour ce téléchargement.", 404) from None
    shown = entry["name"].rsplit("/", 1)[-1]
    path = resolve_download_file(entry["name"], job.owner_id)
    if path is None:
        raise AppError(
            "file_missing",
            f"Le fichier « {shown} » n'est plus dans le dossier de destination du serveur "
            "(supprimé ou déplacé).",
            404,
        )
    try:
        with open(path, "rb"):
            size = path.stat().st_size
    except OSError as exc:
        raise AppError(
            "file_unreadable",
            f"Le fichier « {shown} » existe mais le serveur ne peut pas le lire.",
            500,
            True,
            describe_exception(exc),
        ) from exc
    return JsonResponse({"ok": True, "name": path.name, "size": size})
