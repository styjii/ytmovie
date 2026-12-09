"""
URL configuration for config project.

Les routes de l'application YTMovie sont définies dans `downloader/urls.py`.
"""

from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("downloader.urls")),
]
