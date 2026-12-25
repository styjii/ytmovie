"""Vues : la page, l'API JSON (analyse, téléchargements) et l'accès aux fichiers.

Toutes les pages et routes de l'API exigent un compte connecté (sauf l'import des cookies par jeton) et
ne montrent que les données de ce compte : une analyse, un téléchargement, un fichier d'un autre compte
est « introuvable » (404), jamais « interdit », pour ne pas révéler qu'il existe.

L'API repose sur Django REST Framework (voir `api/`). Les vues ne contiennent pas de logique de
téléchargement : elles valident (serializers), appellent les services (`services/`) et sérialisent. Analyse (`/api/analyze/`) et téléchargement
(`/api/downloads/`) sont deux étapes distinctes ; rien ne démarre sans confirmation.
"""

from __future__ import annotations

import logging

from django.http import FileResponse, HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from rest_framework.response import Response

from core import platforms

from .api.base import BaseAPIView
from .api.serializers import (
    DownloadJobSerializer,
    DownloadRequestSerializer,
    FilenameCheckSerializer,
    RetrySerializer,
    UrlSerializer,
)
from .errors import AppError, describe_exception
from .models import DownloadJob
from .services import naming, runner
from .services.analysis_records import run_analysis, save_analysis
from .services.files import destination_for, resolve_download_file
from .services.options import parse_filename
from .services.system import download_dir_writable, system_status
from .services.waitlist import current_choice

log = logging.getLogger("ytmovie")

RECENT_JOBS = 12


def csrf_failure(request: HttpRequest, reason: str = "") -> HttpResponse:
    error = {"code": "csrf_failed", "message": "Session expirée ou requête refusée. Rechargez la page.", "retryable": False}
    return JsonResponse({"error": error}, status=403)


def require_ffmpeg() -> None:
    if not system_status()["ffmpeg"]:
        raise AppError(
            "ffmpeg_missing", "FFmpeg est introuvable sur le serveur : installez-le puis réessayez.", 503, True
        )


class JobAPIView(BaseAPIView):
    def get_job(self) -> DownloadJob:
        """La tâche, si elle appartient au compte connecté ; 404 sinon (comme une tâche inconnue)."""
        return get_object_or_404(DownloadJob, pk=self.kwargs["job_id"], owner=self.request.user)

    def job_response(self, job: DownloadJob, **extra) -> Response:
        return Response({"job": DownloadJobSerializer(job).data, **extra})


class StatusView(BaseAPIView):
    """Prérequis du serveur (FFmpeg, moteur JS, dossier) : aucune donnée sensible."""

    def get(self, request):
        folder = destination_for(request.user.pk)
        return Response(
            {**system_status(), "download_dir": str(folder), "download_dir_writable": download_dir_writable(folder)}
        )


class PlatformsView(BaseAPIView):
    """Plateformes prises en charge : l'interface n'en garde aucune copie."""

    def get(self, request):
        return Response({"platforms": platforms.public_list()})


class AnalyzeView(BaseAPIView):
    """Étape 1 : valider l'URL puis lire les métadonnées, sans rien télécharger."""

    def post(self, request):
        url = self.validated(UrlSerializer)["url"]
        self.throttle_analysis()
        parsed, data = run_analysis(url, request.user.pk)
        record = save_analysis(request.user, parsed, data)
        return Response({"analysis_id": str(record.id), **data})


class FilenameCheckView(BaseAPIView):
    """Renvoie le nom qui sera réellement utilisé (nettoyé, raccourci) et refuse un nom déjà pris."""

    def post(self, request):
        data = self.validated(FilenameCheckSerializer)
        record = data["analysis"]
        stem, notes = parse_filename(record.data, data["filename"], request.user.pk)
        naming.ensure_free(stem, record.video_id, request.user.pk)
        return Response({"filename": stem, "notes": notes})


class DownloadListView(JobAPIView):
    def get(self, request):
        jobs = list(DownloadJob.objects.filter(owner=request.user)[:RECENT_JOBS])
        runner.reconcile_stale(jobs)
        return Response({"jobs": DownloadJobSerializer(jobs, many=True).data})

    def post(self, request):
        """Étape 2 : après confirmation, valider les options puis lancer le téléchargement."""
        self.body()  # erreurs de lecture (JSON, taille) avant le contrôle de FFmpeg
        require_ffmpeg()
        data = self.validated(DownloadRequestSerializer)
        options = data["options"]
        naming.ensure_free(options.filename, data["analysis"].video_id, request.user.pk)
        job, created = runner.create_job(data["analysis"], options)
        response = self.job_response(job, already_running=not created, filename_notes=list(options.filename_notes))
        response.status_code = 201 if created else 200
        return response


class DownloadDetailView(JobAPIView):
    def get(self, request, job_id):
        job = self.get_job()
        runner.reconcile_stale([job])
        return self.job_response(job)


class DownloadEditView(JobAPIView):
    """GET : analyse fraîche et choix actuels ; PATCH : enregistre de nouveaux choix, sans relancer."""

    def get(self, request, job_id):
        job = self.get_job()
        runner.ensure_job_editable(job)
        self.throttle_analysis()
        parsed, data = run_analysis(job.url, request.user.pk)
        record = save_analysis(request.user, parsed, data)
        return Response({"analysis": {"analysis_id": str(record.id), **data}, "values": current_choice(job)})

    def patch(self, request, job_id):
        job = self.get_job()
        runner.ensure_job_editable(job)
        current = (job.options or {}).get("filename")
        payload = {"filename": current, **self.body()}
        serializer = DownloadRequestSerializer(data=payload, context={"request": request})
        serializer.is_valid(raise_exception=True)
        record, options = serializer.validated_data["analysis"], serializer.validated_data["options"]
        if (record.platform, record.video_id) != (job.platform, job.video_id):
            raise AppError("video_mismatch", "Cette analyse concerne une autre vidéo.", 400)
        if options.filename != current:
            naming.ensure_free(options.filename, job.video_id, request.user.pk)
        return self.job_response(runner.update_job_options(job, options))


class DownloadCancelView(JobAPIView):
    def post(self, request, job_id):
        return self.job_response(runner.cancel_job(self.get_job()))


class DownloadRetryView(JobAPIView):
    def post(self, request, job_id):
        job = self.get_job()
        require_ffmpeg()
        raw = self.validated(RetrySerializer)["filename"]
        filename, notes = None, []
        if raw is not None:  # l'échec venait du nom : on en propose un autre
            stem, notes = naming.normalize(raw, job.owner_id)
            if stem != (job.options or {}).get("filename"):
                naming.ensure_free(stem, job.video_id, job.owner_id)
                filename = stem
        return self.job_response(runner.retry_job(job, filename), filename_notes=notes)


class DownloadFileCheckView(JobAPIView):
    """Vérifie, avant le transfert, que le fichier est lisible (sinon l'échec serait muet)."""

    def get(self, request, job_id, index: int):
        job = self.get_job()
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
        return Response({"ok": True, "name": path.name, "size": size})


class DownloadFileView(JobAPIView):
    """Transfert binaire. Le chemin vient de la base, et la tâche appartient au compte connecté."""

    def get(self, request, job_id, index: int):
        job = self.get_job()
        if job.status != DownloadJob.Status.DONE or index >= len(job.files or []):
            raise AppError("file_unknown", "Fichier inconnu.", 404)
        path = resolve_download_file(job.files[index]["name"], job.owner_id)
        if path is None:
            raise AppError("file_missing", "Le fichier n'est plus dans le dossier de destination.", 404)
        return FileResponse(open(path, "rb"), as_attachment=True, filename=path.name)
