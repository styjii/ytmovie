from django.urls import path

from . import cookie_views, views, waitlist_views

app_name = "downloader"

urlpatterns = [
    path("", views.index, name="index"),
    path("api/status/", views.status, name="status"),
    path("api/platforms/", views.supported_platforms, name="platforms"),
    path("api/analyze/", views.analyze, name="analyze"),
    path("api/filename/", views.check_filename, name="check-filename"),
    path("settings/cookies/", cookie_views.cookies_page, name="cookies"),
    path("settings/cookies/extension.zip", cookie_views.extension_zip, name="cookies-extension"),
    path("api/cookies/", cookie_views.overview, name="cookies-overview"),
    path("api/cookies/browsers/", cookie_views.detected_browsers, name="cookies-browsers"),
    path("api/cookies/config/", cookie_views.configure, name="cookies-config"),
    path("api/cookies/import/", cookie_views.import_file, name="cookies-import"),
    path("api/cookies/check/", cookie_views.check, name="cookies-check"),
    path("api/cookies/tokens/", cookie_views.create_token, name="cookies-token-create"),
    path("api/cookies/tokens/<uuid:token_id>/", cookie_views.revoke_token, name="cookies-token-revoke"),
    path("api/cookies/agent-import/", cookie_views.agent_import, name="cookies-agent-import"),
    path("waitlist/", waitlist_views.page, name="waitlist"),
    path("api/waitlist/", waitlist_views.items, name="waitlist-items"),
    path("api/waitlist/reorder/", waitlist_views.reorder, name="waitlist-reorder"),
    path("api/waitlist/start-all/", waitlist_views.start_all, name="waitlist-start-all"),
    path("api/waitlist/stop/", waitlist_views.stop, name="waitlist-stop"),
    path("api/waitlist/clear-finished/", waitlist_views.clear_finished, name="waitlist-clear-finished"),
    path("api/waitlist/<uuid:item_id>/", waitlist_views.item_detail, name="waitlist-item"),
    path("api/waitlist/<uuid:item_id>/start/", waitlist_views.item_start, name="waitlist-item-start"),
    path("api/downloads/", views.downloads, name="downloads"),
    path("api/downloads/<uuid:job_id>/", views.download_detail, name="download-detail"),
    path("api/downloads/<uuid:job_id>/cancel/", views.download_cancel, name="download-cancel"),
    path("api/downloads/<uuid:job_id>/retry/", views.download_retry, name="download-retry"),
    path(
        "api/downloads/<uuid:job_id>/files/<int:index>/check/",
        views.download_file_check,
        name="download-file-check",
    ),
    path(
        "downloads/<uuid:job_id>/files/<int:index>/",
        views.download_file,
        name="download-file",
    ),
]
