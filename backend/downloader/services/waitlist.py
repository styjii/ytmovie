"""Waiting list: videos set aside to be downloaded later.

The list downloads nothing by itself. An item (`WaitingItem`) keeps the URL and validated options;
when started it becomes an ordinary `DownloadJob` created by `runner.create_job_for`, so progress,
cancellation, retry, files and errors are those of the existing download system.

Starting the whole list does not start everything at once: items are *scheduled* and a single thread
(the dispatcher) starts them in list order as slots become free (`YTMOVIE_MAX_CONCURRENT_DOWNLOADS`).
The schedule lives in process memory, like running jobs (`runner._active`): if the server stops,
items not yet started stay in the list, no longer scheduled. The list itself is in the database.

Each list belongs to an account (`WaitingItem.owner`): public functions receive `owner_id` and only
see, change and delete its items; another account's item is "not found" (404), never "forbidden".
Only the dispatcher works without an account: it starts items already scheduled by their owner, in
(position, age) order, so every list's first item goes before any list's second one, which shares
free slots fairly.

Designed for a single server process, like the rest of the application.
"""

from __future__ import annotations

import dataclasses
import logging
import threading
import uuid
from typing import Any, Iterable

from django.db import connections, transaction
from django.db.models import Max
from django.http import Http404
from django.shortcuts import get_object_or_404

from core.filenames import CASE_INSENSITIVE_FS, fit_stem, measure

from ..errors import AppError, describe_exception
from ..models import WaitingItem
from . import naming, runner
from .options import DownloadOptions, parse_download_request
from .system import system_status

log = logging.getLogger("ytmovie")

MAX_ITEMS = 200  # bounds the list size (and each API response)
MAX_NAME_TRIES = 999
POLL_SECONDS = 1.0  # dispatcher wait when no slot is free

# Lock acquisition order: this module takes `_lock` then
# (through runner) `runner._lock`, never the reverse.
_lock = threading.RLock()
_scheduled: dict[str, None] = {}  # ids of scheduled items, in scheduling order
_dispatcher: threading.Thread | None = None
_wake = threading.Event()


# --------------------------------------------------------------------------
# Item description
# --------------------------------------------------------------------------
def default_choice(data: dict[str, Any]) -> dict[str, Any]:
    """Return the choices preselected by the download page, for adding without configuration: default
    format and its default resolution, French audio if any, manual French subtitles if any, suggested name.
    """
    key = data["default_profile"]
    profile = next(p for p in data["profiles"] if p["key"] == key)
    return {
        "profile": key,
        "resolution": profile["default_resolution"],
        "audio_language": data.get("default_audio_language"),
        "subtitles": {"manual": list(data["subtitles"].get("default_manual") or []), "automatic": []},
    }


def summarize(data: dict[str, Any], options: DownloadOptions) -> dict[str, Any]:
    """Return a display-ready summary of the chosen options (analysis labels, no technical keys)."""
    profile = next(p for p in data["profiles"] if p["key"] == options.profile)
    resolution = next(r for r in profile["resolutions"] if r["value"] == options.resolution)
    languages = data.get("audio_languages") or []
    audio = options.audio_language or (languages[0] if len(languages) == 1 else None)
    return {
        "format": profile["label"],
        "container": profile.get("container"),
        "resolution": resolution["label"],
        "audio": audio,
        "manual_subtitles": list(options.manual_subtitles),
        "auto_subtitles": list(options.auto_subtitles),
        "size": resolution.get("size"),
        "notes": list(data.get("notes") or []),
    }


def storable_analysis(data: dict[str, Any]) -> dict[str, Any]:
    """Return the analysis as stored with the item: without what is recomputed on each read (suggested name,
    which depends on existing files) or the temporary analysis identifier.
    """
    return {key: value for key, value in data.items() if key not in ("filename", "analysis_id")}


def current_choice(item: WaitingItem) -> dict[str, Any]:
    """Return the current choices of an item in the `POST /api/downloads/` format (used to prefill the form)."""
    options = item.options or {}
    return {
        "profile": options.get("profile"),
        "resolution": options.get("resolution"),
        "audio_language": options.get("audio_language"),
        "subtitles": {
            "manual": list(options.get("manual_subtitles") or []),
            "automatic": list(options.get("auto_subtitles") or []),
        },
        "filename": options.get("filename"),
    }


# --------------------------------------------------------------------------
# File name: never two pending items for the same file
# --------------------------------------------------------------------------
def _key(stem: str) -> str:
    return stem.casefold() if CASE_INSENSITIVE_FS else stem


def _unused_name(stem: str, video_id: str, taken: set[str], owner_id: int | None = None) -> str:
    """Return the first free name ("Title", "Title (2)", etc.) in both the destination folder and the
    waiting items.
    """
    limit = naming.name_limit(owner_id)
    candidate = stem
    for number in range(2, MAX_NAME_TRIES + 2):
        if _key(candidate) not in taken and (
            f"[{video_id}]" in candidate or not naming.existing_files(candidate, owner_id)
        ):
            return candidate
        suffix = f" ({number})"
        candidate = fit_stem(stem, max(1, limit - measure(suffix))) + suffix
    raise AppError(
        "file_exists", f"Trop de fichiers ou d'éléments portent déjà le nom « {stem} ». Choisissez un autre nom.", 409
    )


# --------------------------------------------------------------------------
# Add, remove, reorder
# --------------------------------------------------------------------------
def add_item(
    owner_id: int,
    platform: str,
    video_id: str,
    url: str,
    data: dict[str, Any],
    payload: dict[str, Any],
    *,
    auto_name: bool = False,
) -> tuple[WaitingItem, DownloadOptions]:
    """Add an analysed video to the end of the list.

    `payload`: the choices, in the `POST /api/downloads/` format (validated against `data`, the analysis).
    `auto_name`: the name comes from the server suggestion, which is then shifted ("Title (2)") if taken
    in the list; a name chosen by the user is rejected if taken.
    """
    options = parse_download_request(data, payload, owner_id)
    with _lock:
        pending = list(WaitingItem.objects.filter(owner_id=owner_id, job__isnull=True))
        if any((i.platform, i.video_id) == (platform, video_id) for i in pending):
            raise AppError("already_waiting", "Cette vidéo est déjà dans la liste d'attente.", 409)
        if WaitingItem.objects.filter(owner_id=owner_id).count() >= MAX_ITEMS:
            raise AppError(
                "waitlist_full",
                f"La liste d'attente est pleine ({MAX_ITEMS} éléments) : retirez les vidéos terminées ou inutiles.",
                409,
            )
        taken = {_key(s) for s in ((i.options or {}).get("filename") for i in pending) if s}
        stem = options.filename
        if stem is None:  # `parse_download_request` always picks a name; its type allows None
            raise AppError("invalid_filename", "Le nom de fichier est manquant.", 400)
        if auto_name:
            options = dataclasses.replace(options, filename=_unused_name(stem, video_id, taken, owner_id))
        elif _key(stem) in taken:
            raise AppError(
                "file_exists",
                "Un autre élément de la liste d'attente utilise déjà ce nom de fichier. Choisissez un autre nom.",
                409,
            )
        naming.ensure_free(options.filename, video_id, owner_id)
        last = WaitingItem.objects.filter(owner_id=owner_id).aggregate(last=Max("position"))["last"]
        item = WaitingItem.objects.create(
            owner_id=owner_id,
            position=0 if last is None else last + 1,
            platform=platform,
            video_id=video_id,
            url=url,
            title=data["video"]["title"],
            video=data["video"],
            options=options.to_json(),
            summary=summarize(data, options),
            analysis=storable_analysis(data),
        )
    return item, options


# --------------------------------------------------------------------------
# Edit the options of a pending item
# --------------------------------------------------------------------------
def get_item(item_id: Any, owner_id: int) -> WaitingItem:
    """Return this account's item (404 if missing or owned by another account)."""
    return _get(item_id, owner_id)


def ensure_editable(item: WaitingItem) -> None:
    """Settings can change only before the download starts; afterwards they belong to the job."""
    if item.job_id is not None:
        raise AppError(
            "item_started",
            "Le téléchargement de cette vidéo est déjà lancé : ses réglages ne peuvent plus être modifiés.",
            409,
        )


def remember_analysis(item_id: Any, owner_id: int, data: dict[str, Any]) -> WaitingItem:
    """Store the analysis of an item added before analyses were kept (read again from the site)."""
    with _lock:
        item = _get(item_id, owner_id)
        if item.analysis is None and item.job_id is None:
            item.analysis = storable_analysis(data)
            item.save(update_fields=["analysis"])
    return item


def update_item(item_id: Any, owner_id: int, payload: dict[str, Any]) -> tuple[WaitingItem, DownloadOptions]:
    """Save new choices for a pending item: validated against the video analysis as when adding, then
    applied to the future download (`start_item` reads them from the database). Without `filename`, the
    current name is kept.
    """
    with _lock:
        item = _get(item_id, owner_id)
        ensure_editable(item)
        if not item.analysis:
            raise AppError(
                "analysis_missing",
                "Les choix proposés pour cette vidéo ne sont pas chargés : rouvrez la fenêtre de modification.",
                409,
                True,
            )
        choice = dict(payload)
        if "filename" not in choice:
            choice["filename"] = (item.options or {}).get("filename")
        options = parse_download_request(item.analysis, choice, owner_id)
        stem = options.filename
        if stem is None:  # `parse_download_request` always picks a name; its type allows None
            raise AppError("invalid_filename", "Le nom de fichier est manquant.", 400)
        others = WaitingItem.objects.filter(owner_id=owner_id, job__isnull=True).exclude(pk=item.pk)
        if _key(stem) in {_key(s) for s in ((i.options or {}).get("filename") for i in others) if s}:
            raise AppError(
                "file_exists",
                "Un autre élément de la liste d'attente utilise déjà ce nom de fichier. Choisissez un autre nom.",
                409,
            )
        naming.ensure_free(stem, item.video_id, owner_id)
        item.options = options.to_json()
        item.summary = summarize(item.analysis, options)
        item.start_error = {}  # the old failure reason applied to old settings
        item.save(update_fields=["options", "summary", "start_error"])
    return item, options


def remove_item(item_id: Any, owner_id: int) -> None:
    """Remove an item. Refused while its download is running: cancel it first."""
    with _lock:
        item = _get(item_id, owner_id)
        if item.job is not None:
            runner.reconcile_stale([item.job])  # a "running" job without a thread is interrupted, not active
            if item.job.is_active:
                raise AppError(
                    "item_active",
                    "Ce téléchargement est en cours : annulez-le avant de retirer la vidéo de la liste.",
                    409,
                )
        _unschedule([str(item.pk)])
        item.delete()


def clear_finished(owner_id: int) -> int:
    """Remove the items whose download succeeded. Return their number."""
    with _lock:
        done = WaitingItem.objects.filter(owner_id=owner_id, job__status="done")
        count = done.count()
        done.delete()
    return count


def parse_ids(raw: object) -> list[str]:
    """Return the list of unique UUIDs received from the web UI; raise AppError otherwise."""
    if not isinstance(raw, list) or len(raw) > MAX_ITEMS:
        raise AppError("invalid_order", "L'ordre demandé est invalide (liste d'identifiants attendue).", 400)
    ids: list[str] = []
    for value in raw:
        try:
            ids.append(str(uuid.UUID(str(value))))
        except ValueError:
            raise AppError("invalid_order", "L'ordre demandé contient un identifiant invalide.", 400) from None
    if len(set(ids)) != len(ids):
        raise AppError("invalid_order", "L'ordre demandé contient des doublons.", 400)
    return ids


def reorder(ordered_ids: list[str], owner_id: int) -> None:
    """Apply the new order to the given items: they redistribute the positions they already held (others do
    not move). Unknown identifiers or another account's are ignored: the web UI reloads the list right after.
    """
    with _lock, transaction.atomic():
        found = {str(i.pk): i for i in WaitingItem.objects.filter(owner_id=owner_id, pk__in=ordered_ids)}
        chosen = [found[i] for i in ordered_ids if i in found]
        slots = sorted(i.position for i in chosen)
        for item, slot in zip(chosen, slots):
            if item.position != slot:
                item.position = slot
                item.save(update_fields=["position"])


def _get(item_id: Any, owner_id: int | None = None) -> WaitingItem:
    """Return the item (and its job); Http404 if gone or not owned by this account, which the JSON views
    turn into 404. `owner_id` is None only for the internal dispatcher.
    """
    items = WaitingItem.objects.select_related("job")
    if owner_id is not None:
        items = items.filter(owner_id=owner_id)
    return get_object_or_404(items, pk=item_id)


# --------------------------------------------------------------------------
# Start
# --------------------------------------------------------------------------
def start_item(item_id: Any, owner_id: int | None = None) -> WaitingItem:
    """Start an item's download now. Raise AppError: no free slot (`too_many_downloads`), FFmpeg missing,
    file name taken, etc. Same checks as confirming on the download page. `owner_id`: the requesting
    account (None: the dispatcher).
    """
    with _lock:
        item = _get(item_id, owner_id)
        if item.job_id is not None:
            raise AppError("already_started", "Le téléchargement de cette vidéo est déjà lancé.", 409)
        if not system_status()["ffmpeg"]:
            raise AppError(
                "ffmpeg_missing",
                "FFmpeg est introuvable sur le serveur : installez-le puis réessayez.",
                503,
                True,
            )
        options = DownloadOptions.from_json(item.options)
        naming.ensure_free(options.filename, item.video_id, item.owner_id)
        job, _created = runner.create_job_for(
            item.platform, item.video_id, item.url, item.video, options, item.owner_id
        )
        # `_created` is False: the same video was already running; the item follows it.
        item.job = job
        item.start_error = {}
        item.save(update_fields=["job", "start_error"])
        _unschedule([str(item.pk)])
    return item


def start_or_schedule(item_id: Any, owner_id: int) -> tuple[WaitingItem, bool]:
    """Start one item: now if a slot is free, otherwise schedule it. Return (item, scheduled)."""
    try:
        return start_item(item_id, owner_id), False
    except AppError as exc:
        if exc.code != "too_many_downloads":
            raise
    with _lock:
        item = _get(item_id, owner_id)
        _schedule([item])
    return item, True


def start_all(owner_id: int) -> int:
    """Schedule all pending items of this account, in list order. Return their number."""
    if not system_status()["ffmpeg"]:
        raise AppError(
            "ffmpeg_missing", "FFmpeg est introuvable sur le serveur : installez-le puis réessayez.", 503, True
        )
    with _lock:
        waiting = list(
            WaitingItem.objects.filter(owner_id=owner_id, job__isnull=True).order_by("position", "created_at")
        )
        _schedule(waiting)
    return len(waiting)


def stop_scheduling(owner_id: int) -> int:
    """Cancel the schedule of this account's items: they become pending again. Started downloads and other
    accounts' schedules continue. Return the number of unscheduled items.
    """
    with _lock:
        mine = [i for i in scheduled_ids(owner_id)]
        _unschedule(mine)
    return len(mine)


def scheduled_ids(owner_id: int | None = None) -> set[str]:
    """Return the scheduled items (of one account, or all if `owner_id` is None)."""
    with _lock:
        ids = set(_scheduled)
    if owner_id is None or not ids:
        return ids
    return {str(pk) for pk in WaitingItem.objects.filter(owner_id=owner_id, pk__in=ids).values_list("pk", flat=True)}


def _schedule(items: Iterable[WaitingItem]) -> None:
    ids = [str(i.pk) for i in items if i.job_id is None]
    if not ids:
        return
    WaitingItem.objects.filter(pk__in=ids).update(start_error={})  # retry: the old reason is stale
    with _lock:
        for item_id in ids:
            _scheduled[item_id] = None
        _ensure_dispatcher()


def _unschedule(ids: Iterable[str]) -> None:
    with _lock:
        for item_id in ids:
            _scheduled.pop(str(item_id), None)


# --------------------------------------------------------------------------
# Dispatcher: starts scheduled items in order when a slot is free
# --------------------------------------------------------------------------
def _ensure_dispatcher() -> None:
    global _dispatcher
    with _lock:
        _wake.set()
        if _dispatcher is not None and _dispatcher.is_alive():
            return
        _dispatcher = threading.Thread(target=_dispatch_loop, name="ytmovie-waitlist", daemon=True)
        _dispatcher.start()


def _record_failure(item_ids: Iterable[Any], error: AppError) -> None:
    """Record on the item why it could not start, so the web UI shows it (no silent failure)."""
    WaitingItem.objects.filter(pk__in=list(item_ids)).update(start_error=error.payload()["error"])


def dispatch_next() -> bool:
    """Try to start the first scheduled item. Return True to continue without waiting (an item started or
    was discarded), False to wait for a free slot.
    """
    with _lock:
        ids = list(_scheduled)
    if not ids:
        return True
    items = list(WaitingItem.objects.filter(pk__in=ids).order_by("position", "created_at"))
    known = {str(i.pk) for i in items}
    _unschedule(i for i in ids if i not in known)  # removed from the list meanwhile
    for item in items:
        if item.job_id is not None:  # started another way (single-item button)
            _unschedule([str(item.pk)])
            continue
        try:
            start_item(item.pk)
        except AppError as exc:
            if exc.code == "too_many_downloads":
                return False  # all following ones will wait too
            _record_failure([item.pk], exc)
            _unschedule([str(item.pk)])
            return True
        except Http404:
            _unschedule([str(item.pk)])
            return True
        return True
    return True


def _dispatch_loop() -> None:
    global _dispatcher
    try:
        while True:
            with _lock:
                if not _scheduled:
                    _dispatcher = None  # decided under the lock: a concurrent add restarts a thread
                    return
            try:
                proceed = dispatch_next()
            except Exception as exc:
                # Unexpected error (locked database, bug): do not loop forever, and report it.
                log.exception("Erreur dans le répartiteur de la liste d'attente")
                with _lock:
                    stuck = list(_scheduled)
                    _unschedule(stuck)
                try:
                    _record_failure(
                        stuck,
                        AppError(
                            "internal_error",
                            "La planification a été interrompue par une erreur interne. "
                            "Relancez la liste ; la cause technique est dans les détails.",
                            500,
                            True,
                            describe_exception(exc),
                        ),
                    )
                except Exception:
                    log.exception("Impossible d'enregistrer l'échec de la planification")
                continue
            if not proceed:
                _wake.wait(POLL_SECONDS)
                _wake.clear()
    finally:
        with _lock:
            if _dispatcher is threading.current_thread():
                _dispatcher = None
        connections.close_all()


def dispatcher_alive() -> bool:
    with _lock:
        return _dispatcher is not None and _dispatcher.is_alive()
