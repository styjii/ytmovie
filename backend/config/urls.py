"""
URL configuration for config project.

Les routes de l'application YTMovie sont définies dans `downloader/urls.py`.
"""

from django.conf import settings
from django.contrib import admin
from django.urls import include, path

from accounts import api
from accounts.views import AdminLoginView

handler404 = "config.errors.page_not_found"

urlpatterns = [
    path(f"{settings.ADMIN_URL}login/", AdminLoginView.as_view(), name="admin-login"),  # avant l'admin : même limitation d'essais
    path(settings.ADMIN_URL, admin.site.urls),
    path("api/auth/session/", api.SessionView.as_view()),
    path("api/auth/login/", api.LoginView.as_view()),
    path("api/auth/signup/", api.SignUpView.as_view()),
    path("api/auth/logout/", api.LogoutView.as_view()),
    path("accounts/", include("accounts.urls")),
    path("", include("downloader.urls")),
]
