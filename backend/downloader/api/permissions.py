"""API permissions. Object ownership is enforced by filtering on `owner=request.user`
(another account's object is "not found", never "forbidden").
"""

from __future__ import annotations

from django.conf import settings
from rest_framework.permissions import BasePermission

from ..errors import AppError
from ..models import CookieAgentToken
from ..services import browsers
from .exceptions import ApiException

COOKIES_PERMISSION = "downloader.manage_cookies"


DOWNLOAD_PERMISSION = "downloader.use_downloader"
USER_PERMISSIONS = ("auth.view_user", "auth.change_user")


def capabilities(user) -> dict:
    """What the account may do (inactive accounts have no permission)."""
    return {
        "download": user.has_perm(DOWNLOAD_PERMISSION),
        "cookies": user.has_perm(COOKIES_PERMISSION),
        "users": user.has_perms(USER_PERMISSIONS),
    }


def _forbidden(message: str) -> ApiException:
    return ApiException(AppError("forbidden", message, 403))


class CanDownload(BasePermission):
    def has_permission(self, request, view) -> bool:
        if not request.user.has_perm(DOWNLOAD_PERMISSION):
            raise _forbidden("Votre rôle ne permet pas d'utiliser le téléchargement.")
        return True


class CanManageUsers(BasePermission):
    """`view_user` to read, `view_user` and `change_user` to write."""

    def has_permission(self, request, view) -> bool:
        needed = USER_PERMISSIONS[:1] if request.method == "GET" else USER_PERMISSIONS
        if not request.user.has_perms(needed):
            raise _forbidden("La gestion des utilisateurs est réservée aux administrateurs.")
        return True


def transport_ok(request) -> bool:
    return bool(settings.YTMOVIE_ALLOW_INSECURE_COOKIES or request.is_secure() or browsers.request_is_local(request))


def require_secure_transport(request) -> None:
    if not transport_ok(request):
        raise AppError(
            "insecure_transport",
            "Des cookies de session ne doivent pas transiter en clair. Accédez à l'application en HTTPS (proxy inverse), "
            "via un tunnel SSH vers localhost, ou, sur un réseau de confiance, définissez YTMOVIE_ALLOW_INSECURE_COOKIES=True dans .env.",
            403,
        )


class IsCookieAdmin(BasePermission):
    """Account with the `manage_cookies` permission."""

    def has_permission(self, request, view) -> bool:
        if not request.user.is_authenticated:
            raise ApiException(
                AppError(
                    "auth_required",
                    "Connexion requise : connectez-vous avec un compte autorisé, puis revenez ici.",
                    401,
                )
            )
        if not request.user.has_perm(COOKIES_PERMISSION):
            raise ApiException(
                AppError(
                    "forbidden", "Ce compte n'a pas le droit de gérer les cookies (permission « manage_cookies »).", 403
                )
            )
        return True


class SecureTransport(BasePermission):
    """For operations that carry secrets: HTTPS or local access."""

    def has_permission(self, request, view) -> bool:
        try:
            require_secure_transport(request)
        except AppError as exc:
            raise ApiException(exc) from None
        return True


class HasAgentToken(BasePermission):
    def has_permission(self, request, view) -> bool:
        return isinstance(request.auth, CookieAgentToken)
