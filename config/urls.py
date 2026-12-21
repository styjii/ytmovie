"""
URL configuration for config project.

Les routes de l'application YTMovie sont définies dans `downloader/urls.py`.
"""

from django.contrib import admin
from django.urls import include, path

from accounts.views import AdminLoginView

urlpatterns = [
    path("admin/login/", AdminLoginView.as_view(), name="admin-login"),  # avant l'admin : même limitation d'essais
    path("admin/", admin.site.urls),
    path("accounts/", include("accounts.urls")),
    path("", include("downloader.urls")),
]
