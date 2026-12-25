"""Permissions de l'API. La propriété des objets est assurée par le filtrage `owner=request.user`
(un objet d'un autre compte est « introuvable », jamais « interdit »)."""

from __future__ import annotations

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from rest_framework.permissions import BasePermission

from ..errors import AppError
from ..models import CookieAgentToken
from ..services import browsers
from .exceptions import ApiException

COOKIES_PERMISSION = "downloader.manage_cookies"


def is_cookie_admin(user) -> bool:
    if not isinstance(user, AbstractUser):  # anonyme
        return False
    return bool(user.is_authenticated and user.is_staff and user.has_perm(COOKIES_PERMISSION))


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
    """Compte « staff » avec la permission `manage_cookies`."""

    def has_permission(self, request, view) -> bool:
        if not request.user.is_authenticated:
            raise ApiException(AppError(
                "auth_required", "Connexion requise : connectez-vous avec un compte administrateur, puis revenez ici.", 401))
        if not is_cookie_admin(request.user):
            raise ApiException(AppError(
                "forbidden", "Ce compte n'a pas le droit de gérer les cookies (permission « manage_cookies »).", 403))
        return True


class SecureTransport(BasePermission):
    """Pour les opérations qui transportent des secrets : HTTPS ou accès local."""

    def has_permission(self, request, view) -> bool:
        try:
            require_secure_transport(request)
        except AppError as exc:
            raise ApiException(exc) from None
        return True


class HasAgentToken(BasePermission):
    def has_permission(self, request, view) -> bool:
        return isinstance(request.auth, CookieAgentToken)
