"""The whole application is a DRF API under /api/; only the Django admin renders pages."""

from django.conf import settings
from django.contrib import admin
from django.urls import include, path

from accounts import users_api
from accounts.admin_login import admin_login

handler404 = "config.errors.page_not_found"

urlpatterns = [
    path(f"{settings.ADMIN_URL}login/", admin_login, name="admin-login"),  # must precede the admin
    path(settings.ADMIN_URL, admin.site.urls),
    path("api/auth/", include("accounts.urls")),
    path("api/users/", users_api.UserListView.as_view(), name="users"),
    path("api/users/<int:user_id>/", users_api.UserDetailView.as_view(), name="user-detail"),
    path("", include("downloader.urls")),
]
