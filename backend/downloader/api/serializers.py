"""API serializers.

Input: they describe the accepted fields (any other field is ignored) and delegate business rules
to the services, the only judges (they also serve the waiting list). Fields are `JSONField` where an
implicit conversion (`CharField` converts numbers and strips spaces) would change behaviour: the
services check types strictly. Services raise `AppError`, which keeps its code and HTTP status.

Output: the JSON shape expected by the web UI.
"""

from __future__ import annotations

from django.urls import reverse
from rest_framework import serializers

from core import platforms
from core.filenames import name_unit, suggest_stem

from ..errors import AppError
from ..models import DownloadJob, WaitingItem
from ..services import naming, runner
from ..services.analysis_records import get_analysis_record
from ..services.options import parse_download_request
from ..validators import parse_media_url


def _optional(**kwargs) -> serializers.JSONField:
    return serializers.JSONField(required=False, allow_null=True, **kwargs)


# --------------------------------------------------------------------------
# Input
# --------------------------------------------------------------------------
class UrlSerializer(serializers.Serializer):
    url = _optional(default=None)

    def validate(self, attrs):
        parse_media_url(attrs["url"])  # rejected before any network request
        return attrs


class AnalysisReferenceSerializer(serializers.Serializer):
    """`analysis_id`: the analysis must exist, belong to the account and not be expired (410)."""

    analysis_id = _optional(default=None)

    def validate(self, attrs):
        attrs["analysis"] = get_analysis_record(attrs["analysis_id"], self.context["request"].user)
        return attrs


class ChoiceSerializer(serializers.Serializer):
    """Download choices (format of `POST /api/downloads/`)."""

    profile = _optional()
    resolution = _optional()
    audio_language = _optional()
    subtitles = _optional()
    filename = _optional()


class DownloadRequestSerializer(AnalysisReferenceSerializer, ChoiceSerializer):
    def validate(self, attrs):
        attrs = super().validate(attrs)
        attrs["options"] = parse_download_request(attrs["analysis"].data, attrs, self.context["request"].user.pk)
        return attrs


class FilenameCheckSerializer(AnalysisReferenceSerializer):
    filename = _optional(default=None)


class RetrySerializer(serializers.Serializer):
    filename = _optional(default=None)


class WaitlistAddSerializer(ChoiceSerializer):
    analysis_id = _optional()
    url = _optional()

    def validate(self, attrs):
        if not attrs.get("analysis_id") and not attrs.get("url"):
            raise AppError("invalid_request", "Indiquez l'adresse d'une vidéo à ajouter à la liste.", 400)
        return attrs


class ReorderSerializer(serializers.Serializer):
    order = _optional(default=None)


class CookieConfigSerializer(serializers.Serializer):
    mode = _optional(default=None)
    browser = _optional(default="")
    profile = _optional(default="")


class CookieCheckSerializer(serializers.Serializer):
    live = _optional(default=False)

    def validate_live(self, value) -> bool:
        return value is True  # a network check requires a real boolean


class CookieContentSerializer(serializers.Serializer):
    cookies = _optional(default=None)

    def validate_cookies(self, value) -> str:
        if not isinstance(value, str):
            raise AppError("no_file", "Aucun contenu de cookies reçu.", 400)
        return value

    def validate(self, attrs):
        self.validate_cookies(attrs["cookies"])  # also when the field is missing or null
        return attrs


class TokenCreateSerializer(serializers.Serializer):
    label = _optional(default=None)


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------
class PlatformField(serializers.ReadOnlyField):
    def to_representation(self, value):
        site = platforms.get(value)
        return {"key": site.key, "label": site.label}


class IsoDateTimeField(serializers.ReadOnlyField):
    """`isoformat()` ("+00:00"), the historical format of the API."""

    def to_representation(self, value):
        return value.isoformat()


def job_filename(job: DownloadJob) -> dict:
    """File name of the job (without extension) and length limit, so that it can be corrected."""
    try:
        limit = naming.name_limit(job.owner_id)
    except AppError:
        return {"stem": (job.options or {}).get("filename"), "limit": None, "unit": name_unit()}
    stem = (job.options or {}).get("filename") or suggest_stem(job.title or "video", limit)
    return {"stem": stem, "limit": limit, "unit": name_unit()}


class DownloadJobSerializer(serializers.ModelSerializer):
    """Explicit field list: no owner, no source URL, no server paths."""

    id = serializers.UUIDField(read_only=True)
    platform = PlatformField()
    status = serializers.ReadOnlyField()
    phase = serializers.ReadOnlyField()
    active = serializers.ReadOnlyField(source="is_active")
    streams = serializers.SerializerMethodField()
    progress = serializers.ReadOnlyField()
    downloaded_bytes = serializers.ReadOnlyField()
    total_bytes = serializers.ReadOnlyField()
    total_estimated = serializers.ReadOnlyField()
    speed = serializers.ReadOnlyField()
    eta = serializers.ReadOnlyField()
    video = serializers.SerializerMethodField()
    options = serializers.SerializerMethodField()
    filename = serializers.SerializerMethodField()
    error = serializers.SerializerMethodField()
    warnings = serializers.SerializerMethodField()
    files = serializers.SerializerMethodField()
    attempts = serializers.ReadOnlyField()
    created_at = IsoDateTimeField()
    finished_at = IsoDateTimeField()

    class Meta:
        model = DownloadJob
        fields = [
            "id",
            "platform",
            "status",
            "phase",
            "active",
            "streams",
            "progress",
            "downloaded_bytes",
            "total_bytes",
            "total_estimated",
            "speed",
            "eta",
            "video",
            "options",
            "filename",
            "error",
            "warnings",
            "files",
            "attempts",
            "created_at",
            "finished_at",
        ]

    def get_streams(self, job):
        return runner.stream_kinds(job.id)

    def get_video(self, job):
        return {
            "id": job.video_id,
            "title": job.title,
            "channel": job.channel,
            "thumbnail": job.thumbnail,
            "duration": job.duration,
        }

    def get_options(self, job):
        options = job.options or {}
        return {
            "profile": options.get("profile"),
            "resolution": options.get("resolution"),
            "audio_language": options.get("audio_language"),
            "manual_subtitles": options.get("manual_subtitles", []),
            "auto_subtitles": options.get("auto_subtitles", []),
        }

    def get_filename(self, job):
        return job_filename(job)

    def get_error(self, job):
        if job.status not in (DownloadJob.Status.FAILED, DownloadJob.Status.CANCELLED) or not job.error_code:
            return None
        return {
            "code": job.error_code,
            "message": job.error_message,
            "detail": job.error_detail,
            "retryable": job.retryable,
        }

    def get_warnings(self, job):
        return job.warnings or []

    def get_files(self, job):
        return [
            {
                "index": index,
                "name": entry["name"].rsplit("/", 1)[-1],
                "size": entry["size"],
                "kind": entry["kind"],
                "url": reverse("downloader:download-file", args=[job.id, index]),
            }
            for index, entry in enumerate(job.files or [])
        ]


class WaitingItemSerializer(serializers.ModelSerializer):
    """`context["scheduled"]`: identifiers of the scheduled items."""

    id = serializers.UUIDField(read_only=True)
    platform = PlatformField()
    url = serializers.ReadOnlyField()
    video = serializers.SerializerMethodField()
    options = serializers.SerializerMethodField()
    scheduled = serializers.SerializerMethodField()
    start_error = serializers.SerializerMethodField()
    job = serializers.SerializerMethodField()
    created_at = IsoDateTimeField()

    class Meta:
        model = WaitingItem
        fields = ["id", "platform", "url", "video", "options", "scheduled", "start_error", "job", "created_at"]

    def get_video(self, item):
        video = item.video or {}
        return {
            "id": item.video_id,
            "title": item.title,
            "channel": video.get("channel") or "",
            "duration": video.get("duration"),
            "upload_date": video.get("upload_date"),
            "view_count": video.get("view_count"),
            "thumbnail": video.get("thumbnail") or "",
        }

    def get_options(self, item):
        return {**(item.summary or {}), "filename": (item.options or {}).get("filename")}

    def get_scheduled(self, item):
        return item.job_id is None and str(item.id) in self.context["scheduled"]

    def get_start_error(self, item):
        return item.start_error or None

    def get_job(self, item):
        return DownloadJobSerializer(item.job).data if item.job is not None else None
