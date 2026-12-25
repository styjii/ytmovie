from django.contrib import admin

from .models import DownloadJob, VideoAnalysis, WaitingItem


@admin.register(DownloadJob)
class DownloadJobAdmin(admin.ModelAdmin):
    list_display = ("title", "owner", "platform", "video_id", "status", "progress", "created_at", "finished_at")
    list_filter = ("status", "platform")
    search_fields = ("title", "video_id", "channel", "owner__username")
    readonly_fields = [f.name for f in DownloadJob._meta.fields]

    def has_add_permission(self, request):
        return False


@admin.register(VideoAnalysis)
class VideoAnalysisAdmin(admin.ModelAdmin):
    list_display = ("title", "owner", "platform", "video_id", "created_at")
    search_fields = ("title", "video_id", "owner__username")
    readonly_fields = [f.name for f in VideoAnalysis._meta.fields]

    def has_add_permission(self, request):
        return False


@admin.register(WaitingItem)
class WaitingItemAdmin(admin.ModelAdmin):
    list_display = ("title", "owner", "platform", "video_id", "position", "job", "created_at")
    list_filter = ("platform",)
    search_fields = ("title", "video_id", "owner__username")
    readonly_fields = [f.name for f in WaitingItem._meta.fields]

    def has_add_permission(self, request):
        return False
