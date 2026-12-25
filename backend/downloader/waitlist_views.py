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
from django.http import HttpRequest, HttpResponse
from django.shortcuts import render
from django.views.decorators.http import require_GET
from rest_framework.response import Response

from .api.base import BaseAPIView
from .api.serializers import (
    AnalysisReferenceSerializer,
    ChoiceSerializer,
    ReorderSerializer,
    WaitingItemSerializer,
    WaitlistAddSerializer,
)
from .models import WaitingItem
from .services import naming, runner, waitlist
from .services.analysis_records import run_analysis


def item_payload(item: WaitingItem, scheduled: set[str]) -> dict:
    return WaitingItemSerializer(item, context={"scheduled": scheduled}).data


def waitlist_payload(user) -> dict:
    """La liste du compte connecté, dans l'ordre, avec l'état de chaque tâche lancée et la place
    disponible (celle du serveur, partagée entre les comptes : un nombre, aucune information sur eux)."""
    items = list(WaitingItem.objects.select_related("job").filter(owner=user))
    # Une tâche « en cours » dont le fil n'existe plus (arrêt du serveur) est marquée interrompue.
    runner.reconcile_stale([i.job for i in items if i.job is not None and i.job.is_active])
    scheduled = waitlist.scheduled_ids(user.pk)
    return {
        "items": WaitingItemSerializer(items, many=True, context={"scheduled": scheduled}).data,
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
class WaitlistView(BaseAPIView):
    def get(self, request):
        return Response(waitlist_payload(request.user))

    def post(self, request):
        """Ajoute une vidéo à la fin de la liste, sans rien télécharger.

        Deux façons de la désigner : `analysis_id` (analyse faite sur la page « Télécharger », avec les
        choix de l'utilisateur) ou `url` (la vidéo est analysée ici et reçoit les choix par défaut)."""
        data = self.validated(WaitlistAddSerializer)
        owner = request.user.pk
        if data.get("analysis_id"):
            reference = AnalysisReferenceSerializer(data=self.body(), context={"request": request})
            reference.is_valid(raise_exception=True)
            record = reference.validated_data["analysis"]
            item, options = waitlist.add_item(
                owner, record.platform, record.video_id, record.url, record.data, data)
        else:
            self.throttle_analysis()
            parsed, analysis = run_analysis(data["url"], owner)
            item, options = waitlist.add_item(
                owner,
                parsed.platform,
                analysis["video"]["id"],  # identifiant réel (celui de yt-dlp pour un lien court Facebook)
                parsed.canonical_url,
                analysis,
                waitlist.default_choice(analysis),
                auto_name=True,
            )
        return Response(
            {
                "item": item_payload(item, waitlist.scheduled_ids(owner)),
                "filename_notes": list(options.filename_notes),
                "count": WaitingItem.objects.filter(owner=request.user).count(),
            },
            status=201,
        )


class WaitlistItemView(BaseAPIView):
    """GET : les choix actuels et l'analyse (pour modifier) ; PATCH : enregistre de nouveaux choix, au
    format de `POST /api/downloads/` ; DELETE : retire l'élément."""

    def _editable_item(self, item_id) -> WaitingItem:
        owner = self.request.user.pk
        item = waitlist.get_item(item_id, owner)
        waitlist.ensure_editable(item)
        if not item.analysis:
            # Élément ajouté avant que les analyses soient conservées : on relit la vidéo une seule fois.
            _parsed, data = run_analysis(item.url, owner)
            item = waitlist.remember_analysis(item_id, owner, data)
        return item

    def get(self, request, item_id):
        """Tout ce qu'il faut pour préremplir le formulaire d'options d'un élément."""
        item = self._editable_item(item_id)
        analysis = item.analysis or {}
        return Response({
            "item": item_payload(item, waitlist.scheduled_ids(request.user.pk)),
            "analysis": {**analysis, "filename": naming.name_info(analysis["video"], request.user.pk)},
            "values": waitlist.current_choice(item),
        })

    def patch(self, request, item_id):
        self._editable_item(item_id)
        choice = self.validated(ChoiceSerializer)  # seuls les champs envoyés : sans « filename », le nom est gardé
        item, options = waitlist.update_item(item_id, request.user.pk, choice)
        return Response(
            {"item_id": str(item.id), "filename_notes": list(options.filename_notes), **waitlist_payload(request.user)}
        )

    def delete(self, request, item_id):
        waitlist.remove_item(item_id, request.user.pk)
        return Response(waitlist_payload(request.user))


class WaitlistItemStartView(BaseAPIView):
    """Lance un élément tout de suite, ou le planifie s'il n'y a plus de place."""

    def post(self, request, item_id):
        item, scheduled = waitlist.start_or_schedule(item_id, request.user.pk)
        return Response({"scheduled": scheduled, "item_id": str(item.id), **waitlist_payload(request.user)})


class WaitlistStartAllView(BaseAPIView):
    """Planifie toute la liste : les éléments partent dans l'ordre, selon les places libres."""

    def post(self, request):
        count = waitlist.start_all(request.user.pk)
        return Response({"planned": count, **waitlist_payload(request.user)})


class WaitlistStopView(BaseAPIView):
    """Annule la planification ; les téléchargements déjà démarrés continuent."""

    def post(self, request):
        count = waitlist.stop_scheduling(request.user.pk)
        return Response({"stopped": count, **waitlist_payload(request.user)})


class WaitlistReorderView(BaseAPIView):
    def post(self, request):
        order = self.validated(ReorderSerializer)["order"]
        waitlist.reorder(waitlist.parse_ids(order), request.user.pk)
        return Response(waitlist_payload(request.user))


class WaitlistClearFinishedView(BaseAPIView):
    """Retire de la liste les vidéos dont le téléchargement est terminé."""

    def post(self, request):
        removed = waitlist.clear_finished(request.user.pk)
        return Response({"removed": removed, **waitlist_payload(request.user)})
