"""API authentication: Django session (web UI) or import token (extension, agent)."""

from __future__ import annotations

from django.contrib.auth.models import AnonymousUser
from rest_framework.authentication import BaseAuthentication, SessionAuthentication

from ..errors import AppError
from ..services import cookies
from .exceptions import ApiException
from .permissions import require_secure_transport


class AppSessionAuthentication(SessionAuthentication):
    """Django session with CSRF check; a missing session gives 401 (not 403)."""

    def authenticate_header(self, request) -> str:
        return "Session"

    def enforce_csrf(self, request) -> None:
        # Use the Django request: the CSRF check must not make DRF read the body
        # before permissions run.
        super().enforce_csrf(request._request)


class AgentTokenAuthentication(BaseAuthentication):
    """`Authorization: Bearer <token>`. No session cookie is read, so CSRF is impossible.

    The token opens no session and identifies no account: `request.auth` holds the token.
    """

    def authenticate(self, request):
        header = request.META.get("HTTP_AUTHORIZATION", "")
        token = header[7:].strip() if header.lower().startswith("bearer ") else ""
        try:
            require_secure_transport(request)  # before the token is even examined
            row = cookies.authenticate_token(token, request.META.get("REMOTE_ADDR", ""))
        except AppError as exc:
            raise ApiException(exc) from None
        return AnonymousUser(), row

    def authenticate_header(self, request) -> str:
        return "Bearer"
