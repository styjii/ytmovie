"""API et page de gestion des cookies YouTube.

Protection : toutes les routes (sauf l'import par jeton) exigent un compte « staff » de
l'administration Django avec la permission `manage_cookies`, et la protection CSRF de Django.
Les opérations qui transportent des cookies exigent aussi HTTPS ou un accès depuis le serveur lui-même
(sauf YTMOVIE_ALLOW_INSECURE_COOKIES). Aucune réponse ne contient de valeur de cookie.
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

from django.conf import settings
from django.contrib.auth.views import redirect_to_login
from django.http import HttpRequest, HttpResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_GET
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from .api.authentication import AgentTokenAuthentication
from .api.base import BaseAPIView
from .api.parsers import LimitedJSONParser
from .api.permissions import (
    HasAgentToken,
    IsCookieAdmin,
    SecureTransport,
    is_cookie_admin,
    require_secure_transport,
    transport_ok,
)
from .api.serializers import (
    CookieCheckSerializer,
    CookieConfigSerializer,
    CookieContentSerializer,
    TokenCreateSerializer,
)
from .errors import AppError
from .models import CookieAgentToken
from .services import browsers, cookies

EXTENSION_DIR = Path(__file__).resolve().parent / "extension"
MULTIPART_OVERHEAD = 8192


class CookieAdminView(BaseAPIView):
    permission_classes = [IsCookieAdmin]


class CookieUploadMixin(BaseAPIView):
    """Contenu envoyé : fichier multipart (champ « file ») ou JSON {"cookies": "..."}."""

    parser_classes = [LimitedJSONParser, MultiPartParser]

    @property
    def max_body_bytes(self) -> int:
        return settings.YTMOVIE_COOKIES_MAX_BYTES + MULTIPART_OVERHEAD

    def too_large(self):
        raise AppError(
            "payload_too_large",
            f"Fichier trop volumineux ({settings.YTMOVIE_COOKIES_MAX_BYTES // 1024} Ko maximum).",
            413,
        )

    def cookie_bytes(self) -> bytes:
        if self.request._request.content_type == "multipart/form-data":
            self.body()  # contrôle la taille
            upload = self.request.FILES.get("file")
            if upload is None:
                raise AppError("no_file", "Aucun fichier reçu.", 400)
            return upload.read(settings.YTMOVIE_COOKIES_MAX_BYTES + 1)
        return self.validated(CookieContentSerializer)["cookies"].encode("utf-8")


# ----------------------------------------------------------------------------- API (administrateur)
class CookieOverviewView(CookieAdminView):
    def get(self, request):
        data = cookies.overview()
        data["client"] = {"local": browsers.request_is_local(request), "secure_transport": transport_ok(request)}
        return Response(data)


class BrowsersView(CookieAdminView):
    def get(self, request):
        found = browsers.detect(refresh=request.query_params.get("refresh") == "1")
        return Response({
            "environment": browsers.environment(),
            "browsers": [b.public() for b in found if b.installed or b.error],
            "supported": [{"key": k, "label": browsers.LABELS.get(k, k.title())} for k in browsers.supported_browsers()],
        })


class CookieConfigView(CookieAdminView):
    def post(self, request):
        data = self.validated(CookieConfigSerializer)
        cookies.configure(data["mode"], data["browser"], data["profile"])
        return Response(cookies.overview())


class CookieImportView(CookieUploadMixin, CookieAdminView):
    def post(self, request):
        require_secure_transport(request)  # l'envoi seulement : la suppression reste possible en HTTP
        summary = cookies.import_cookies(self.cookie_bytes(), via=f"interface ({request.user.get_username()})")
        return Response({"summary": summary, "overview": cookies.overview()}, status=201)

    def delete(self, request):
        return Response({"deleted": cookies.delete_imported(), "overview": cookies.overview()})


class CookieCheckView(CookieAdminView):
    def post(self, request):
        return Response({"check": cookies.check(live=self.validated(CookieCheckSerializer)["live"])})


class TokenCreateView(CookieAdminView):
    permission_classes = [IsCookieAdmin, SecureTransport]

    def post(self, request):
        token, row = cookies.create_token(self.validated(TokenCreateSerializer)["label"])
        # Le jeton n'est montré qu'ici, une seule fois : seule son empreinte est conservée.
        return Response({"token": token, "id": str(row.id), "expires_at": row.expires_at.isoformat()}, status=201)


class TokenRevokeView(CookieAdminView):
    def delete(self, request, token_id):
        get_object_or_404(CookieAgentToken, pk=token_id).delete()
        return Response({"revoked": True})


# ----------------------------------------------------------------------------- import par jeton
class AgentImportView(CookieUploadMixin):
    authentication_classes = [AgentTokenAuthentication]
    permission_classes = [HasAgentToken]
    csrf_protected = False  # authentifié par l'en-tête Authorization, jamais par un cookie de session

    def post(self, request):
        summary = cookies.import_cookies(self.cookie_bytes(), via=f"extension ou agent « {request.auth.label} »")
        return Response({"ok": True, "mode": "file", "summary": summary}, status=201)


# ----------------------------------------------------------------------------- pages
def cookies_page(request: HttpRequest) -> HttpResponse:
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())  # page de connexion de l'application
    if not is_cookie_admin(request.user):
        return render(request, "downloader/cookies.html", {"forbidden": True}, status=403)
    return render(request, "downloader/cookies.html", {"forbidden": False})


@require_GET
def extension_zip(request: HttpRequest) -> HttpResponse:
    if not is_cookie_admin(request.user):
        return HttpResponse("Accès refusé.", status=403, content_type="text/plain; charset=utf-8")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(EXTENSION_DIR.rglob("*")):
            if path.is_file():
                archive.write(path, f"ytmovie-cookies/{path.relative_to(EXTENSION_DIR).as_posix()}")
    response = HttpResponse(buffer.getvalue(), content_type="application/zip")
    response["Content-Disposition"] = 'attachment; filename="ytmovie-cookies-extension.zip"'
    return response
