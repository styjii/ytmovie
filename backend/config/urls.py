"""The whole application is a DRF API under /api/; only the Django admin renders pages."""

from django.conf import settings
from django.contrib import admin
from django.urls import include, path

from accounts.admin_login import admin_login

handler404 = "config.errors.page_not_found"

urlpatterns = [
    path(f"{settings.ADMIN_URL}login/", admin_login, name="admin-login"),  # must precede the admin
    path(settings.ADMIN_URL, admin.site.urls),
    path("api/auth/", include("accounts.urls")),
    path("", include("downloader.urls")),
]
