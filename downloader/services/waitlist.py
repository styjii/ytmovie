"""Liste d'attente : des vidéos mises de côté, à télécharger plus tard.

La liste ne télécharge rien par elle-même. Un élément (`WaitingItem`) garde l'URL et les options
déjà validées ; au lancement, il devient un `DownloadJob` ordinaire, créé par
`runner.create_job_for` : progression, annulation, nouvelle tentative, fichiers et erreurs sont
ceux du système de téléchargement existant, sans second chemin de téléchargement.

Lancer « toute la liste » ne démarre pas tout d'un coup : les éléments sont *planifiés* et un
fil unique (le « répartiteur ») les lance dans l'ordre de la liste, au fur et à mesure que des
places se libèrent (`YTMOVIE_MAX_CONCURRENT_DOWNLOADS`). La planification vit dans la mémoire du
processus, comme les tâches en cours (`runner._active`) : si le serveur s'arrête, les éléments
non lancés restent dans la liste, simplement plus planifiés. La liste, elle, est en base et
survit aux redémarrages.

Chaque liste appartient à un compte (`WaitingItem.owner`) : toutes les fonctions publiques reçoivent le
compte (`owner_id`) et ne voient, ne modifient et ne suppriment que ses éléments ; l'élément d'un autre
compte est « introuvable » (404), jamais « interdit », pour ne pas révéler qu'il existe. Seul le
répartiteur travaille sans compte : il ne lance que des éléments déjà planifiés par leur propriétaire, et
les prend dans l'ordre (rang, ancienneté) : le premier de chaque liste passe avant le deuxième de n'importe
quelle liste, ce qui répartit les places libres équitablement entre les comptes.

Prévu pour un seul processus serveur, comme le reste de l'application.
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

MAX_ITEMS = 200  # borne la taille de la liste (et de chaque réponse de l'API)
MAX_NAME_TRIES = 999
POLL_SECONDS = 1.0  # attente du répartiteur quand il n'y a plus de place libre

# Reste sous le verrou de `runner` dans l'ordre d'acquisition : ce module prend `_lock` puis
# (via runner) `runner._lock`, jamais l'inverse.
_lock = threading.RLock()
_scheduled: dict[str, None] = {}  # ids des éléments planifiés, dans l'ordre de planification
_dispatcher: threading.Thread | None = None
_wake = threading.Event()


# --------------------------------------------------------------------------
# Description d'un élément
# --------------------------------------------------------------------------
def default_choice(data: dict[str, Any]) -> dict[str, Any]:
    """Les choix que la page « Télécharger » présélectionne, pour un ajout sans configuration :
    format par défaut, résolution par défaut de ce format, audio français s'il existe, sous-titres
    français manuels s'il y en a, nom proposé."""
    key = data["default_profile"]
    profile = next(p for p in data["profiles"] if p["key"] == key)
    return {
        "profile": key,
        "resolution": profile["default_resolution"],
        "audio_language": data.get("default_audio_language"),
        "subtitles": {"manual": list(data["subtitles"].get("default_manual") or []), "automatic": []},
    }


def summarize(data: dict[str, Any], options: DownloadOptions) -> dict[str, Any]:
    """Résumé des options choisies, prêt à afficher (étiquettes de l'analyse, pas de clés techniques)."""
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
    """L'analyse telle qu'on la garde avec l'élément : sans ce qui se recalcule à chaque lecture (nom proposé,
    qui dépend des fichiers présents) ni l'identifiant temporaire de l'analyse."""
    return {key: value for key, value in data.items() if key not in ("filename", "analysis_id")}


def current_choice(item: WaitingItem) -> dict[str, Any]:
    """Les choix actuels d'un élément, au format de `POST /api/downloads/` (ce que le formulaire préremplit)."""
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
# Nom de fichier : jamais deux éléments en attente pour le même fichier
# --------------------------------------------------------------------------
def _key(stem: str) -> str:
    return stem.casefold() if CASE_INSENSITIVE_FS else stem


def _unused_name(stem: str, video_id: str, taken: set[str], owner_id: int | None = None) -> str:
    """Premier nom libre (« Titre », « Titre (2) »…) à la fois dans le dossier de destination et
    parmi les éléments en attente."""
    limit = naming.name_limit(owner_id)
    candidate = stem
    for number in range(2, MAX_NAME_TRIES + 2):
        if _key(candidate) not in taken and (f"[{video_id}]" in candidate or not naming.existing_files(candidate, owner_id)):
            return candidate
        suffix = f" ({number})"
        candidate = fit_stem(stem, max(1, limit - measure(suffix))) + suffix
    raise AppError(
        "file_exists", f"Trop de fichiers ou d'éléments portent déjà le nom « {stem} ». Choisissez un autre nom.", 409
    )


# --------------------------------------------------------------------------
# Ajouter, retirer, ordonner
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
    """Ajoute une vidéo analysée à la fin de la liste.

    `payload` : les choix, au format de `POST /api/downloads/` (validés contre `data`, l'analyse :
    aucune option que la vidéo ne propose pas). `auto_name` : le nom vient de la proposition du
    serveur, qui est alors décalé (« Titre (2) ») s'il est déjà pris dans la liste ; un nom choisi
    par l'utilisateur, lui, est refusé s'il est pris."""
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
        if stem is None:  # `parse_download_request` choisit toujours un nom ; le type, lui, admet None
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
# Modifier les options d'un élément qui attend encore
# --------------------------------------------------------------------------
def get_item(item_id: Any, owner_id: int) -> WaitingItem:
    """L'élément de ce compte (404 s'il n'existe pas ou appartient à un autre compte)."""
    return _get(item_id, owner_id)


def ensure_editable(item: WaitingItem) -> None:
    """Les réglages ne se modifient que tant que le téléchargement n'est pas lancé : ensuite, ils sont ceux de la tâche."""
    if item.job_id is not None:
        raise AppError(
            "item_started",
            "Le téléchargement de cette vidéo est déjà lancé : ses réglages ne peuvent plus être modifiés.",
            409,
        )


def remember_analysis(item_id: Any, owner_id: int, data: dict[str, Any]) -> WaitingItem:
    """Garde l'analyse d'un élément ajouté avant que les analyses soient conservées (relue sur le site)."""
    with _lock:
        item = _get(item_id, owner_id)
        if item.analysis is None and item.job_id is None:
            item.analysis = storable_analysis(data)
            item.save(update_fields=["analysis"])
    return item


def update_item(item_id: Any, owner_id: int, payload: dict[str, Any]) -> tuple[WaitingItem, DownloadOptions]:
    """Enregistre de nouveaux choix pour un élément qui attend : validés contre l'analyse de la vidéo comme à
    l'ajout (aucune option que la vidéo ne propose pas, même règles de nom), puis appliqués au téléchargement
    futur (`start_item` relit les options en base au lancement). Sans `filename`, le nom actuel est gardé."""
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
        if stem is None:  # `parse_download_request` choisit toujours un nom ; le type, lui, admet None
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
        item.start_error = {}  # l'ancienne raison d'échec concernait d'anciens réglages
        item.save(update_fields=["options", "summary", "start_error"])
    return item, options


def remove_item(item_id: Any, owner_id: int) -> None:
    """Retire un élément. Refusé tant que son téléchargement est en cours : on l'annule d'abord."""
    with _lock:
        item = _get(item_id, owner_id)
        if item.job is not None:
            runner.reconcile_stale([item.job])  # une tâche « en cours » sans fil est interrompue, pas active
            if item.job.is_active:
                raise AppError(
                    "item_active",
                    "Ce téléchargement est en cours : annulez-le avant de retirer la vidéo de la liste.",
                    409,
                )
        _unschedule([str(item.pk)])
        item.delete()


def clear_finished(owner_id: int) -> int:
    """Retire les éléments dont le téléchargement est terminé avec succès. Renvoie leur nombre."""
    with _lock:
        done = WaitingItem.objects.filter(owner_id=owner_id, job__status="done")
        count = done.count()
        done.delete()
    return count


def parse_ids(raw: object) -> list[str]:
    """Liste d'identifiants (UUID, sans doublon) reçue de l'interface ; lève AppError sinon."""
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
    """Applique le nouvel ordre aux éléments indiqués : ils se redistribuent les rangs qu'ils
    occupaient déjà (les autres éléments ne bougent pas). Un identifiant inconnu (élément retiré
    entre-temps, depuis un autre onglet) ou appartenant à un autre compte est ignoré : l'interface relit la liste juste après."""
    with _lock, transaction.atomic():
        found = {str(i.pk): i for i in WaitingItem.objects.filter(owner_id=owner_id, pk__in=ordered_ids)}
        chosen = [found[i] for i in ordered_ids if i in found]
        slots = sorted(i.position for i in chosen)
        for item, slot in zip(chosen, slots):
            if item.position != slot:
                item.position = slot
                item.save(update_fields=["position"])


def _get(item_id: Any, owner_id: int | None = None) -> WaitingItem:
    """L'élément (et sa tâche) ; Http404 s'il n'existe plus ou n'appartient pas à ce compte, ce que les
    vues JSON traduisent en 404. `owner_id` vaut None seulement pour le répartiteur interne."""
    items = WaitingItem.objects.select_related("job")
    if owner_id is not None:
        items = items.filter(owner_id=owner_id)
    return get_object_or_404(items, pk=item_id)


# --------------------------------------------------------------------------
# Lancer
# --------------------------------------------------------------------------
def start_item(item_id: Any, owner_id: int | None = None) -> WaitingItem:
    """Lance le téléchargement d'un élément, tout de suite. Lève AppError : plus de place
    (`too_many_downloads`), FFmpeg absent, nom de fichier pris, etc. Mêmes contrôles que la
    confirmation de la page « Télécharger ». `owner_id` : le compte qui demande (None : le répartiteur)."""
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
        # `_created` faux : la même vidéo était déjà en cours (lancée depuis l'accueil) ; l'élément la suit.
        item.job = job
        item.start_error = {}
        item.save(update_fields=["job", "start_error"])
        _unschedule([str(item.pk)])
    return item


def start_or_schedule(item_id: Any, owner_id: int) -> tuple[WaitingItem, bool]:
    """Lancement individuel : tout de suite s'il y a de la place, sinon l'élément est planifié et
    démarrera dès qu'une place se libère. Renvoie (élément, planifié)."""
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
    """Planifie tous les éléments de ce compte qui attendent, dans l'ordre de sa liste. Renvoie leur nombre."""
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
    """Annule la planification des éléments de ce compte : ils reviennent « en attente ». Les
    téléchargements déjà démarrés continuent, ainsi que la planification des autres comptes.
    Renvoie le nombre d'éléments déplanifiés."""
    with _lock:
        mine = [i for i in scheduled_ids(owner_id)]
        _unschedule(mine)
    return len(mine)


def scheduled_ids(owner_id: int | None = None) -> set[str]:
    """Éléments planifiés (ceux d'un compte, ou de tous si `owner_id` est None)."""
    with _lock:
        ids = set(_scheduled)
    if owner_id is None or not ids:
        return ids
    return {str(pk) for pk in WaitingItem.objects.filter(owner_id=owner_id, pk__in=ids).values_list("pk", flat=True)}


def _schedule(items: Iterable[WaitingItem]) -> None:
    ids = [str(i.pk) for i in items if i.job_id is None]
    if not ids:
        return
    WaitingItem.objects.filter(pk__in=ids).update(start_error={})  # nouvelle tentative : l'ancienne raison est périmée
    with _lock:
        for item_id in ids:
            _scheduled[item_id] = None
        _ensure_dispatcher()


def _unschedule(ids: Iterable[str]) -> None:
    with _lock:
        for item_id in ids:
            _scheduled.pop(str(item_id), None)


# --------------------------------------------------------------------------
# Répartiteur : lance les éléments planifiés, dans l'ordre, quand il y a de la place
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
    """Garde sur l'élément pourquoi il n'a pas pu démarrer : l'interface l'affiche (jamais d'échec muet)."""
    WaitingItem.objects.filter(pk__in=list(item_ids)).update(start_error=error.payload()["error"])


def dispatch_next() -> bool:
    """Essaie de lancer le premier élément planifié. Renvoie True quand il faut continuer sans
    attendre (un élément est parti, ou a été écarté), False quand il faut attendre une place libre."""
    with _lock:
        ids = list(_scheduled)
    if not ids:
        return True
    items = list(WaitingItem.objects.filter(pk__in=ids).order_by("position", "created_at"))
    known = {str(i.pk) for i in items}
    _unschedule(i for i in ids if i not in known)  # retirés de la liste entre-temps
    for item in items:
        if item.job_id is not None:  # lancé par un autre chemin (bouton individuel)
            _unschedule([str(item.pk)])
            continue
        try:
            start_item(item.pk)
        except AppError as exc:
            if exc.code == "too_many_downloads":
                return False  # tous les suivants attendront aussi : on patiente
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
                    _dispatcher = None  # décidé sous le verrou : un ajout simultané relance un fil
                    return
            try:
                proceed = dispatch_next()
            except Exception as exc:
                # Erreur imprévue (base verrouillée, bogue) : on ne boucle pas indéfiniment, et on le dit.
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
