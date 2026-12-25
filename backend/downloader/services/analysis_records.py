"""Cycle de vie des analyses : lancement (borné), conservation, expiration, lecture par leur propriétaire."""

from __future__ import annotations

import threading
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.utils import timezone

from ..errors import AppError
from ..models import VideoAnalysis
from ..validators import ParsedVideoUrl, parse_media_url
from . import analysis as analysis_service
from . import naming

ANALYSIS_LIFETIME = timedelta(hours=2)
# Les analyses interrogent le site pendant plusieurs secondes : on limite leur nombre simultané.
_analysis_slots = threading.BoundedSemaphore(3)


def run_analysis(raw_url: object, owner_id: int | None = None) -> tuple[ParsedVideoUrl, dict]:
    """Valider l'URL puis lire les métadonnées, sans rien télécharger. Renvoie l'URL analysée et
    la description des options disponibles. `owner_id` : le compte, dont le dossier sert à proposer un nom libre."""
    parsed = parse_media_url(raw_url)
    if not _analysis_slots.acquire(blocking=False):
        raise AppError("busy", "Plusieurs analyses sont en cours : réessayez dans un instant.", 429, True)
    try:
        info = analysis_service.extract_video_info(parsed.canonical_url)
    finally:
        _analysis_slots.release()
    data = analysis_service.build_analysis(info, parsed)
    data["filename"] = naming.name_info(data["video"], owner_id)
    return parsed, data


def save_analysis(owner, parsed: ParsedVideoUrl, data: dict) -> VideoAnalysis:
    VideoAnalysis.objects.filter(created_at__lt=timezone.now() - ANALYSIS_LIFETIME).delete()
    return VideoAnalysis.objects.create(
        owner=owner,
        platform=parsed.platform,
        video_id=data["video"]["id"],  # identifiant réel : celui de yt-dlp pour un lien court Facebook
        url=parsed.canonical_url,
        title=data["video"]["title"],
        data=data,
    )


def get_analysis_record(analysis_id: object, owner) -> VideoAnalysis:
    """L'analyse de ce compte. Celle d'un autre compte est traitée comme une analyse expirée."""
    try:
        record = VideoAnalysis.objects.get(pk=analysis_id, owner=owner)
    except (VideoAnalysis.DoesNotExist, ValidationError, ValueError, TypeError):
        raise AppError("analysis_expired", "Cette analyse n'existe plus. Relancez l'analyse de l'URL.", 410) from None
    if record.created_at < timezone.now() - ANALYSIS_LIFETIME:
        raise AppError("analysis_expired", "Cette analyse a expiré. Relancez l'analyse de l'URL.", 410)
    return record
