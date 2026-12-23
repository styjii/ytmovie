"""Page et API JSON de la liste d'attente.

Chaque liste appartient à un compte : tout passe par `request.user`, et un élément d'un autre compte
est « introuvable » (404). Comme les autres vues, celles-ci ne contiennent pas de logique : elles valident, appellent
`services/waitlist.py` et sérialisent. Lancer, annuler ou relancer le téléchargement d'un élément
passe par l'API des téléchargements existante (`/api/downloads/…`) : un élément lancé y est une
tâche comme une autre, et la liste d'attente n'a donc aucun second chemin de téléchargement.
"""

from __future__ import annotations

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET

from core import platforms

from .errors import AppError
from .models import WaitingItem
from .services import naming, runner, waitlist
from .views import _analysis_record, api, current_user_id, job_payload, read_json, run_analysis


def item_payload(item: WaitingItem, scheduled: set[str]) -> dict:
    site = platforms.get(item.platform)
    video = item.video or {}
    options = item.options or {}
    return {
        "id": str(item.id),
        "platform": {"key": site.key, "label": site.label},
        "url": item.url,
        "video": {
            "id": item.video_id,
            "title": item.title,
            "channel": video.get("channel") or "",
            "duration": video.get("duration"),
            "upload_date": video.get("upload_date"),
            "view_count": video.get("view_count"),
            "thumbnail": video.get("thumbnail") or "",
        },
        "options": {**(item.summary or {}), "filename": options.get("filename")},
        # Planifié : lancé automatiquement dès qu'une place se libère (ne vaut que sans tâche).
        "scheduled": item.job_id is None and str(item.id) in scheduled,
        "start_error": item.start_error or None,
        "job": job_payload(item.job) if item.job is not None else None,
        "created_at": item.created_at.isoformat(),
    }


def waitlist_payload(request: HttpRequest) -> dict:
    """La liste du compte connecté, dans l'ordre, avec l'état de chaque tâche lancée et la place
    disponible (celle du serveur, partagée entre les comptes : un nombre, aucune information sur eux)."""
    items = list(WaitingItem.objects.select_related("job").filter(owner=request.user))
    # Une tâche « en cours » dont le fil n'existe plus (arrêt du serveur) est marquée interrompue.
    runner.reconcile_stale([i.job for i in items if i.job is not None and i.job.is_active])
    scheduled = waitlist.scheduled_ids(current_user_id(request))
    return {
        "items": [item_payload(i, scheduled) for i in items],
        "scheduled_count": sum(1 for i in items if i.job_id is None and str(i.id) in scheduled),
        "capacity": {"running": len(runner.active_jobs()), "max": settings.YTMOVIE_MAX_CONCURRENT_DOWNLOADS},
    }


# --------------------------------------------------------------------------
# Page
# --------------------------------------------------------------------------
@login_required
@require_GET
def page(request: HttpRequest) -> HttpResponse:
    return render(request, "downloader/waitlist.html")


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------
@api("GET", "POST")
def items(request: HttpRequest) -> JsonResponse:
    if request.method == "GET":
        return JsonResponse(waitlist_payload(request))
    return add(request)


def add(request: HttpRequest) -> JsonResponse:
    """Ajoute une vidéo à la fin de la liste, sans rien télécharger.

    Deux façons de la désigner : `analysis_id` (analyse faite sur la page « Télécharger », avec les
    choix de l'utilisateur, au format de `POST /api/downloads/`) ou `url` (la vidéo est analysée ici
    et reçoit les choix par défaut de la page « Télécharger »)."""
    payload = read_json(request)
    if payload.get("analysis_id"):
        record = _analysis_record(request, payload["analysis_id"])
        item, options = waitlist.add_item(
            current_user_id(request), record.platform, record.video_id, record.url, record.data, payload)
    elif payload.get("url"):
        parsed, data = run_analysis(payload["url"], current_user_id(request))
        item, options = waitlist.add_item(
            current_user_id(request),
            parsed.platform,
            data["video"]["id"],  # identifiant réel (celui de yt-dlp pour un lien court Facebook)
            parsed.canonical_url,
            data,
            waitlist.default_choice(data),
            auto_name=True,
        )
    else:
        raise AppError("invalid_request", "Indiquez l'adresse d'une vidéo à ajouter à la liste.", 400)
    return JsonResponse(
        {
            "item": item_payload(item, waitlist.scheduled_ids(current_user_id(request))),
            "filename_notes": list(options.filename_notes),
            **_totals(request),
        },
        status=201,
    )


def _totals(request: HttpRequest) -> dict:
    return {"count": WaitingItem.objects.filter(owner=request.user).count()}


def edit_payload(request: HttpRequest, item: WaitingItem) -> dict:
    """Tout ce qu'il faut pour préremplir le formulaire d'options d'un élément : l'analyse (formats, langues,
    sous-titres proposés, nom proposé et limite de longueur) et les choix actuels."""
    analysis = item.analysis or {}
    scheduled = waitlist.scheduled_ids(current_user_id(request))
    return {
        "item": item_payload(item, scheduled),
        "analysis": {**analysis, "filename": naming.name_info(analysis["video"], current_user_id(request))},
        "values": waitlist.current_choice(item),
    }


@api("GET", "PATCH", "DELETE")
def item_detail(request: HttpRequest, item_id) -> JsonResponse:
    """GET : les choix actuels et l'analyse (pour modifier) ; PATCH : enregistre de nouveaux choix, au format
    de `POST /api/downloads/` ; DELETE : retire l'élément."""
    owner = current_user_id(request)
    if request.method == "DELETE":
        waitlist.remove_item(item_id, owner)
        return JsonResponse(waitlist_payload(request))
    item = waitlist.get_item(item_id, owner)
    waitlist.ensure_editable(item)
    if not item.analysis:
        # Élément ajouté avant que les analyses soient conservées : on relit la vidéo une seule fois.
        _parsed, data = run_analysis(item.url, owner)
        item = waitlist.remember_analysis(item_id, owner, data)
    if request.method == "GET":
        return JsonResponse(edit_payload(request, item))
    item, options = waitlist.update_item(item_id, owner, read_json(request))
    return JsonResponse(
        {"item_id": str(item.id), "filename_notes": list(options.filename_notes), **waitlist_payload(request)}
    )


@api("POST")
def item_start(request: HttpRequest, item_id) -> JsonResponse:
    """Lance un élément tout de suite, ou le planifie s'il n'y a plus de place."""
    item, scheduled = waitlist.start_or_schedule(item_id, current_user_id(request))
    return JsonResponse({"scheduled": scheduled, "item_id": str(item.id), **waitlist_payload(request)})


@api("POST")
def start_all(request: HttpRequest) -> JsonResponse:
    """Planifie toute la liste : les éléments partent dans l'ordre, selon les places libres."""
    count = waitlist.start_all(current_user_id(request))
    return JsonResponse({"planned": count, **waitlist_payload(request)})


@api("POST")
def stop(request: HttpRequest) -> JsonResponse:
    """Annule la planification ; les téléchargements déjà démarrés continuent."""
    count = waitlist.stop_scheduling(current_user_id(request))
    return JsonResponse({"stopped": count, **waitlist_payload(request)})


@api("POST")
def reorder(request: HttpRequest) -> JsonResponse:
    waitlist.reorder(waitlist.parse_ids(read_json(request).get("order")), current_user_id(request))
    return JsonResponse(waitlist_payload(request))


@api("POST")
def clear_finished(request: HttpRequest) -> JsonResponse:
    """Retire de la liste les vidéos dont le téléchargement est terminé."""
    removed = waitlist.clear_finished(current_user_id(request))
    return JsonResponse({"removed": removed, **waitlist_payload(request)})
