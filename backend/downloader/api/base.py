"""Classe de base des vues de l'API : JSON uniquement, compte connecté par défaut, jamais de cache."""

from __future__ import annotations

from rest_framework import exceptions
from rest_framework.negotiation import BaseContentNegotiation
from rest_framework.permissions import IsAuthenticated
from rest_framework.renderers import JSONRenderer
from rest_framework.views import APIView

from ..errors import AppError
from .authentication import AppSessionAuthentication
from .exceptions import exception_handler
from .parsers import LimitedJSONParser
from .throttling import AnalysisThrottle

MAX_BODY_BYTES = 64 * 1024


class JSONOnlyNegotiation(BaseContentNegotiation):
    """La réponse est toujours en JSON, quel que soit l'en-tête `Accept`. Le type du corps reçu,
    lui, doit correspondre à un parser de la vue (415 sinon)."""

    def select_parser(self, request, parsers):
        content_type = request.content_type.split(";")[0].strip().lower()
        return next((p for p in parsers if p.media_type == content_type), None)

    def select_renderer(self, request, renderers, format_suffix=None):
        return renderers[0], renderers[0].media_type


class BaseAPIView(APIView):
    # Déclarés ici (et pas seulement dans REST_FRAMEWORK) : la sécurité ne dépend pas d'un réglage.
    authentication_classes = [AppSessionAuthentication]
    permission_classes = [IsAuthenticated]
    parser_classes = [LimitedJSONParser]
    renderer_classes = [JSONRenderer]
    content_negotiation_class = JSONOnlyNegotiation
    http_method_names = ["get", "post", "patch", "delete"]  # ni OPTIONS ni HEAD
    max_body_bytes = MAX_BODY_BYTES
    csrf_protected = True

    @classmethod
    def as_view(cls, **initkwargs):
        view = super().as_view(**initkwargs)
        # DRF exempte ses vues du middleware CSRF : on le rétablit, pour contrôler aussi les
        # requêtes anonymes (réponse par CSRF_FAILURE_VIEW).
        view.csrf_exempt = not cls.csrf_protected
        # L'API répond elle-même 401 en JSON : pas de redirection par LoginRequiredMiddleware.
        view.login_required = False
        return view

    def get_exception_handler(self):
        return exception_handler

    def initial(self, request, *args, **kwargs):
        method = request.method.lower()
        if method not in self.http_method_names or not hasattr(self, method):
            raise exceptions.MethodNotAllowed(request.method)  # 405 avant tout examen de la session
        super().initial(request, *args, **kwargs)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        return response

    def body(self) -> dict:
        """Le corps de la requête, borné en taille. Sans corps : objet vide."""
        try:
            length = int(self.request.META.get("CONTENT_LENGTH") or 0)
        except ValueError:
            length = 0
        if length > self.max_body_bytes:
            self.too_large()
        data = self.request.data
        return data if data else {}

    def too_large(self):
        raise AppError("payload_too_large", "Requête trop volumineuse.", 413)

    def validated(self, serializer_class, **context) -> dict:
        """Valide le corps avec `serializer_class` ; renvoie les données validées."""
        serializer = serializer_class(data=self.body(), context={"request": self.request, **context})
        if not serializer.is_valid():
            raise AppError("invalid_request", "Requête invalide.", 400)
        return serializer.validated_data

    def throttle_analysis(self) -> None:
        throttle = AnalysisThrottle()
        if not throttle.allow_request(self.request, self):
            self.throttled(self.request, throttle.wait())
