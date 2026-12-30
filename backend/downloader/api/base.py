"""Base class of the API views: JSON only, account allowed to download by default, never cached."""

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
from .permissions import CanDownload
from .throttling import AnalysisThrottle

MAX_BODY_BYTES = 64 * 1024


class JSONOnlyNegotiation(BaseContentNegotiation):
    """The response is always JSON, whatever the `Accept` header says. The type of the received body,
    however, must match one of the view parsers (415 otherwise).
    """

    def select_parser(self, request, parsers):
        content_type = request.content_type.split(";")[0].strip().lower()
        return next((p for p in parsers if p.media_type == content_type), None)

    def select_renderer(self, request, renderers, format_suffix=None):
        return renderers[0], renderers[0].media_type


class BaseAPIView(APIView):
    # Declared here, not only in REST_FRAMEWORK: security must not depend on a setting.
    authentication_classes = [AppSessionAuthentication]
    permission_classes = [IsAuthenticated, CanDownload]
    parser_classes = [LimitedJSONParser]
    renderer_classes = [JSONRenderer]
    content_negotiation_class = JSONOnlyNegotiation
    http_method_names = ["get", "post", "patch", "delete"]  # neither OPTIONS nor HEAD
    max_body_bytes = MAX_BODY_BYTES
    csrf_protected = True

    @classmethod
    def as_view(cls, **initkwargs):
        view = super().as_view(**initkwargs)
        # DRF exempts its views from the CSRF middleware: restore it so that anonymous requests
        # are checked too (response from CSRF_FAILURE_VIEW).
        view.csrf_exempt = not cls.csrf_protected
        # The API returns its own JSON 401: no redirect from LoginRequiredMiddleware.
        view.login_required = False
        return view

    def get_exception_handler(self):
        return exception_handler

    def initial(self, request, *args, **kwargs):
        method = request.method.lower()
        if method not in self.http_method_names or not hasattr(self, method):
            raise exceptions.MethodNotAllowed(request.method)  # 405 before the session is even examined
        super().initial(request, *args, **kwargs)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "no-store"
        return response

    def body(self) -> dict:
        """Return the size-limited request body. No body gives an empty object."""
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
        """Validate the body with `serializer_class` and return the validated data."""
        serializer = serializer_class(data=self.body(), context={"request": self.request, **context})
        if not serializer.is_valid():
            raise AppError("invalid_request", "Requête invalide.", 400)
        return serializer.validated_data

    def throttle_analysis(self) -> None:
        throttle = AnalysisThrottle()
        if not throttle.allow_request(self.request, self):
            self.throttled(self.request, throttle.wait())
