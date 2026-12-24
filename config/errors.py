"""Page « 404 – introuvable » de YTMovie, identique avec DJANGO_DEBUG=True ou False.

Avec DEBUG=False, Django appelle `handler404`. Avec DEBUG=True, il l'ignore au profit de sa page
technique (qui liste toutes les routes) : `DebugNotFoundMiddleware` la remplace.
"""

from django.conf import settings
from django.core.exceptions import MiddlewareNotUsed
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import render


def page_not_found(request: HttpRequest, exception: Exception | None = None) -> HttpResponse:
    # L'API répond toujours en JSON, au même format que ses autres erreurs.
    if request.path.startswith("/api/"):
        error = {"code": "not_found", "message": "Élément introuvable.", "retryable": False}
        return JsonResponse({"error": error}, status=404)
    return render(request, "downloader/404.html", status=404)


class DebugNotFoundMiddleware:
    """En mode DEBUG seulement. Les réponses 404 non HTML (JSON de l'API, texte) restent intactes."""

    def __init__(self, get_response):
        if not settings.DEBUG:
            raise MiddlewareNotUsed
        self.get_response = get_response

    def __call__(self, request: HttpRequest):
        response = self.get_response(request)
        if response.status_code == 404 and response.get("Content-Type", "").startswith("text/html"):
            return page_not_found(request)
        return response
