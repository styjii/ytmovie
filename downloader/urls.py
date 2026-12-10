from django.urls import path

from . import views

app_name = "downloader"

urlpatterns = [
    path("", views.index, name="index"),
    path("api/status/", views.status, name="status"),
    path("api/analyze/", views.analyze, name="analyze"),
    path("api/filename/", views.check_filename, name="check-filename"),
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
