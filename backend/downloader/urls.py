from django.urls import path

from . import cookie_views, views, waitlist_views

app_name = "downloader"

urlpatterns = [
    path("", views.index, name="index"),
    path("api/status/", views.StatusView.as_view(), name="status"),
    path("api/platforms/", views.PlatformsView.as_view(), name="platforms"),
    path("api/analyze/", views.AnalyzeView.as_view(), name="analyze"),
    path("api/filename/", views.FilenameCheckView.as_view(), name="check-filename"),
    path("settings/cookies/", cookie_views.cookies_page, name="cookies"),
    path("settings/cookies/extension.zip", cookie_views.extension_zip, name="cookies-extension"),
    path("api/cookies/", cookie_views.CookieOverviewView.as_view(), name="cookies-overview"),
    path("api/cookies/browsers/", cookie_views.BrowsersView.as_view(), name="cookies-browsers"),
    path("api/cookies/config/", cookie_views.CookieConfigView.as_view(), name="cookies-config"),
    path("api/cookies/import/", cookie_views.CookieImportView.as_view(), name="cookies-import"),
    path("api/cookies/check/", cookie_views.CookieCheckView.as_view(), name="cookies-check"),
    path("api/cookies/tokens/", cookie_views.TokenCreateView.as_view(), name="cookies-token-create"),
    path("api/cookies/tokens/<uuid:token_id>/", cookie_views.TokenRevokeView.as_view(), name="cookies-token-revoke"),
    path("api/cookies/agent-import/", cookie_views.AgentImportView.as_view(), name="cookies-agent-import"),
    path("waitlist/", waitlist_views.page, name="waitlist"),
    path("api/waitlist/", waitlist_views.WaitlistView.as_view(), name="waitlist-items"),
    path("api/waitlist/reorder/", waitlist_views.WaitlistReorderView.as_view(), name="waitlist-reorder"),
    path("api/waitlist/start-all/", waitlist_views.WaitlistStartAllView.as_view(), name="waitlist-start-all"),
    path("api/waitlist/stop/", waitlist_views.WaitlistStopView.as_view(), name="waitlist-stop"),
    path("api/waitlist/clear-finished/", waitlist_views.WaitlistClearFinishedView.as_view(), name="waitlist-clear-finished"),
    path("api/waitlist/<uuid:item_id>/", waitlist_views.WaitlistItemView.as_view(), name="waitlist-item"),
    path("api/waitlist/<uuid:item_id>/start/", waitlist_views.WaitlistItemStartView.as_view(), name="waitlist-item-start"),
    path("api/downloads/", views.DownloadListView.as_view(), name="downloads"),
    path("api/downloads/<uuid:job_id>/", views.DownloadDetailView.as_view(), name="download-detail"),
    path("api/downloads/<uuid:job_id>/cancel/", views.DownloadCancelView.as_view(), name="download-cancel"),
    path("api/downloads/<uuid:job_id>/retry/", views.DownloadRetryView.as_view(), name="download-retry"),
    path(
        "api/downloads/<uuid:job_id>/files/<int:index>/check/",
        views.DownloadFileCheckView.as_view(),
        name="download-file-check",
    ),
    path(
        "downloads/<uuid:job_id>/files/<int:index>/",
        views.download_file,
        name="download-file",
    ),
]
