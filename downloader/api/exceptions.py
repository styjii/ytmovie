"""Gestion centralisée des erreurs de l'API.

Toute erreur sort au format attendu par l'interface, l'extension et l'agent :
`{"error": {"code", "message", "retryable", "detail"?}}`.
"""

from __future__ import annotations

import logging

from django.core.exceptions import PermissionDenied
from django.http import Http404
from rest_framework import exceptions
from rest_framework.response import Response

from ..errors import AppError, describe_exception

log = logging.getLogger("ytmovie")


class ApiException(exceptions.APIException):
    """Une `AppError` vue par DRF : à lever depuis l'authentification et les permissions."""

    def __init__(self, error: AppError) -> None:
        self.error = error
        self.status_code = error.status
        super().__init__(error.message, error.code)


def _to_app_error(exc: Exception, view) -> AppError:
    if isinstance(exc, ApiException):
        return exc.error
    if isinstance(exc, AppError):
        return exc
    if isinstance(exc, (Http404, exceptions.NotFound)):
        return AppError("not_found", "Élément introuvable.", 404)
    if isinstance(exc, exceptions.NotAuthenticated):
        return AppError(
            "auth_required", "Connexion requise : votre session a expiré ou vous n'êtes pas connecté.", 401
        )
    if isinstance(exc, (PermissionDenied, exceptions.PermissionDenied)):
        return AppError("forbidden", "Action non autorisée.", 403)
    if isinstance(exc, exceptions.MethodNotAllowed):
        return AppError("method_not_allowed", "Méthode non autorisée.", 405)
    if isinstance(exc, exceptions.UnsupportedMediaType):
        return AppError("unsupported_media_type", "Type de contenu non pris en charge (JSON attendu).", 415)
    if isinstance(exc, exceptions.Throttled):
        return AppError("too_many_requests", "Trop de demandes : réessayez dans un instant.", 429, True)
    if isinstance(exc, exceptions.APIException):
        return AppError("invalid_request", "Requête invalide.", exc.status_code)
    log.error("Erreur inattendue dans %s", type(view).__name__, exc_info=exc)
    # Jamais d'erreur muette : le type et le message (nettoyé des secrets) sont transmis à l'interface.
    return AppError(
        "internal_error",
        "Erreur interne du serveur. La cause technique est indiquée dans les "
        "détails et dans les journaux du serveur.",
        500,
        False,
        describe_exception(exc),
    )


def exception_handler(exc: Exception, context: dict) -> Response:
    error = _to_app_error(exc, context.get("view"))
    headers = {}
    if getattr(exc, "auth_header", None):
        headers["WWW-Authenticate"] = exc.auth_header  # type: ignore[attr-defined]
    if getattr(exc, "wait", None):
        headers["Retry-After"] = str(int(exc.wait) + 1)  # type: ignore[attr-defined]
    return Response(error.payload(), status=error.status, headers=headers)
