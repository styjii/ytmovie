"""JSON 404 response, identical whether DJANGO_DEBUG is True or False.

With DEBUG=False Django calls `handler404`. With DEBUG=True it ignores it in favour of its technical
page (which lists every route), so `DebugNotFoundMiddleware` replaces that page.
"""

from django.conf import settings
from django.core.exceptions import MiddlewareNotUsed
from django.http import HttpRequest, HttpResponse, JsonResponse


def page_not_found(request: HttpRequest, exception: Exception | None = None) -> HttpResponse:
    error = {"code": "not_found", "message": "Élément introuvable.", "retryable": False}
    return JsonResponse({"error": error}, status=404)


class DebugNotFoundMiddleware:
    """DEBUG only. Non-HTML 404 responses (API JSON, plain text) are left untouched."""

    def __init__(self, get_response):
        if not settings.DEBUG:
            raise MiddlewareNotUsed
        self.get_response = get_response

    def __call__(self, request: HttpRequest):
        response = self.get_response(request)
        if response.status_code == 404 and response.get("Content-Type", "").startswith("text/html"):
            return page_not_found(request)
        return response
