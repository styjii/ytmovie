"""Authentification de l'API : session Django (interface) ou jeton d'import (extension, agent)."""

from __future__ import annotations

from django.contrib.auth.models import AnonymousUser
from rest_framework.authentication import BaseAuthentication, SessionAuthentication

from ..errors import AppError
from ..services import cookies
from .exceptions import ApiException
from .permissions import require_secure_transport


class AppSessionAuthentication(SessionAuthentication):
    """Session Django, avec contrôle CSRF ; l'absence de session donne 401 (et non 403)."""

    def authenticate_header(self, request) -> str:
        return "Session"

    def enforce_csrf(self, request) -> None:
        # Sur la requête Django : le contrôle CSRF ne doit pas déclencher la lecture du corps par DRF
        # avant les permissions.
        super().enforce_csrf(request._request)


class AgentTokenAuthentication(BaseAuthentication):
    """`Authorization: Bearer <jeton>`. Aucun cookie de session n'est lu : pas de CSRF possible.

    Le jeton n'ouvre aucune session et n'identifie aucun compte : `request.auth` porte le jeton."""

    def authenticate(self, request):
        header = request.META.get("HTTP_AUTHORIZATION", "")
        token = header[7:].strip() if header.lower().startswith("bearer ") else ""
        try:
            require_secure_transport(request)  # avant tout examen du jeton
            row = cookies.authenticate_token(token, request.META.get("REMOTE_ADDR", ""))
        except AppError as exc:
            raise ApiException(exc) from None
        return AnonymousUser(), row

    def authenticate_header(self, request) -> str:
        return "Bearer"
