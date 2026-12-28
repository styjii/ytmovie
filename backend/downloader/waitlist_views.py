"""Waiting list JSON API.

Each list belongs to an account: everything goes through `request.user`, and another account's item
is "not found" (404). Like the other views, these hold no logic: they validate, call
`services/waitlist.py` and serialize. Starting, cancelling or retrying an item's download goes
through the existing download API (`/api/downloads/...`): a started item is an ordinary job there,
so the waiting list has no second download path.
"""

from __future__ import annotations

from django.conf import settings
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
    """Return the account's list, in order, with the state of each started job and the free slots
    (server-wide, shared between accounts: a number, no information about them).
    """
    items = list(WaitingItem.objects.select_related("job").filter(owner=user))
    # A "running" job whose thread no longer exists (server stopped) is marked interrupted.
    runner.reconcile_stale([i.job for i in items if i.job is not None and i.job.is_active])
    scheduled = waitlist.scheduled_ids(user.pk)
    return {
        "items": WaitingItemSerializer(items, many=True, context={"scheduled": scheduled}).data,
        "scheduled_count": sum(1 for i in items if i.job_id is None and str(i.id) in scheduled),
        "capacity": {"running": len(runner.active_jobs()), "max": settings.YTMOVIE_MAX_CONCURRENT_DOWNLOADS},
    }


# --------------------------------------------------------------------------
# API
# --------------------------------------------------------------------------
class WaitlistView(BaseAPIView):
    def get(self, request):
        return Response(waitlist_payload(request.user))

    def post(self, request):
        """Add a video to the end of the list without downloading anything.

        Two ways to designate it: `analysis_id` (analysis made on the download page, with the user's
        choices) or `url` (the video is analysed here and gets the default choices).
        """
        data = self.validated(WaitlistAddSerializer)
        owner = request.user.pk
        if data.get("analysis_id"):
            reference = AnalysisReferenceSerializer(data=self.body(), context={"request": request})
            reference.is_valid(raise_exception=True)
            record = reference.validated_data["analysis"]
            item, options = waitlist.add_item(owner, record.platform, record.video_id, record.url, record.data, data)
        else:
            self.throttle_analysis()
            parsed, analysis = run_analysis(data["url"], owner)
            item, options = waitlist.add_item(
                owner,
                parsed.platform,
                analysis["video"]["id"],  # real identifier (from yt-dlp for a Facebook short link)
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
    """GET: current choices and analysis (for editing); PATCH: save new choices, in the format of
    `POST /api/downloads/`; DELETE: remove the item.
    """

    def _editable_item(self, item_id) -> WaitingItem:
        owner = self.request.user.pk
        item = waitlist.get_item(item_id, owner)
        waitlist.ensure_editable(item)
        if not item.analysis:
            # Item added before analyses were stored: read the video once again.
            _parsed, data = run_analysis(item.url, owner)
            item = waitlist.remember_analysis(item_id, owner, data)
        return item

    def get(self, request, item_id):
        """Return everything needed to prefill the options form of an item."""
        item = self._editable_item(item_id)
        analysis = item.analysis or {}
        return Response(
            {
                "item": item_payload(item, waitlist.scheduled_ids(request.user.pk)),
                "analysis": {**analysis, "filename": naming.name_info(analysis["video"], request.user.pk)},
                "values": waitlist.current_choice(item),
            }
        )

    def patch(self, request, item_id):
        self._editable_item(item_id)
        choice = self.validated(ChoiceSerializer)  # sent fields only: without "filename", the name is kept
        item, options = waitlist.update_item(item_id, request.user.pk, choice)
        return Response(
            {"item_id": str(item.id), "filename_notes": list(options.filename_notes), **waitlist_payload(request.user)}
        )

    def delete(self, request, item_id):
        waitlist.remove_item(item_id, request.user.pk)
        return Response(waitlist_payload(request.user))


class WaitlistItemStartView(BaseAPIView):
    """Start an item now, or schedule it when no slot is free."""

    def post(self, request, item_id):
        item, scheduled = waitlist.start_or_schedule(item_id, request.user.pk)
        return Response({"scheduled": scheduled, "item_id": str(item.id), **waitlist_payload(request.user)})


class WaitlistStartAllView(BaseAPIView):
    """Schedule the whole list: items start in order as slots become free."""

    def post(self, request):
        count = waitlist.start_all(request.user.pk)
        return Response({"planned": count, **waitlist_payload(request.user)})


class WaitlistStopView(BaseAPIView):
    """Cancel the schedule; downloads already started continue."""

    def post(self, request):
        count = waitlist.stop_scheduling(request.user.pk)
        return Response({"stopped": count, **waitlist_payload(request.user)})


class WaitlistReorderView(BaseAPIView):
    def post(self, request):
        order = self.validated(ReorderSerializer)["order"]
        waitlist.reorder(waitlist.parse_ids(order), request.user.pk)
        return Response(waitlist_payload(request.user))


class WaitlistClearFinishedView(BaseAPIView):
    """Remove the videos whose download is finished."""

    def post(self, request):
        removed = waitlist.clear_finished(request.user.pk)
        return Response({"removed": removed, **waitlist_payload(request.user)})
