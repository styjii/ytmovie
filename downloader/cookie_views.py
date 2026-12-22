"""API et page de gestion des cookies YouTube.

Protection : toutes les routes (sauf l'import par jeton) exigent un compte « staff » de
l'administration Django avec la permission `manage_cookies`, et la protection CSRF de Django.
Les opérations qui transportent des cookies exigent aussi HTTPS ou un accès depuis le serveur lui-même
(sauf YTMOVIE_ALLOW_INSECURE_COOKIES). Aucune réponse ne contient de valeur de cookie.
"""

from __future__ import annotations

import io
import json
import logging
import zipfile
from functools import wraps
from pathlib import Path

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.contrib.auth.views import redirect_to_login
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET

from .errors import AppError
from .models import CookieAgentToken
from .services import browsers, cookies
from .views import api, read_json

log = logging.getLogger("ytmovie")
PERMISSION = "downloader.manage_cookies"
EXTENSION_DIR = Path(__file__).resolve().parent / "extension"
MULTIPART_OVERHEAD = 8192


def _is_admin(request: HttpRequest) -> bool:
    user = request.user
    if not isinstance(user, AbstractUser):  # anonyme
        return False
    return bool(user.is_authenticated and user.is_staff and user.has_perm(PERMISSION))


def require_admin(request: HttpRequest) -> None:
    if not request.user.is_authenticated:
        raise AppError("auth_required", "Connexion requise : connectez-vous avec un compte administrateur, puis revenez ici.", 401)
    if not _is_admin(request):
        raise AppError("forbidden", "Ce compte n'a pas le droit de gérer les cookies (permission « manage_cookies »).", 403)


def transport_ok(request: HttpRequest) -> bool:
    return bool(settings.YTMOVIE_ALLOW_INSECURE_COOKIES or request.is_secure() or browsers.request_is_local(request))


def require_secure(request: HttpRequest) -> None:
    if not transport_ok(request):
        raise AppError(
            "insecure_transport",
            "Des cookies de session ne doivent pas transiter en clair. Accédez à l'application en HTTPS (proxy inverse), "
            "via un tunnel SSH vers localhost, ou, sur un réseau de confiance, définissez YTMOVIE_ALLOW_INSECURE_COOKIES=True dans .env.",
            403,
        )


def admin_api(*methods: str, secure: bool = False):
    def decorator(view):
        @wraps(view)
        def inner(request, *args, **kwargs):
            require_admin(request)
            if secure:
                require_secure(request)
            return view(request, *args, **kwargs)

        return api(*methods, public=True)(inner)  # connexion et droits vérifiés par require_admin

    return decorator


def _limit_body(request: HttpRequest) -> None:
    try:
        length = int(request.META.get("CONTENT_LENGTH") or 0)
    except ValueError:
        length = 0
    if length > settings.YTMOVIE_COOKIES_MAX_BYTES + MULTIPART_OVERHEAD:
        raise AppError("payload_too_large", f"Fichier trop volumineux ({settings.YTMOVIE_COOKIES_MAX_BYTES // 1024} Ko maximum).", 413)


def _cookie_bytes(request: HttpRequest) -> bytes:
    """Contenu envoyé : fichier multipart (champ « file ») ou JSON {"cookies": "..."}."""
    _limit_body(request)
    if request.content_type == "multipart/form-data":
        upload = request.FILES.get("file")
        if upload is None:
            raise AppError("no_file", "Aucun fichier reçu.", 400)
        return upload.read(settings.YTMOVIE_COOKIES_MAX_BYTES + 1)
    text = read_cookie_json(request).get("cookies")
    if not isinstance(text, str):
        raise AppError("no_file", "Aucun contenu de cookies reçu.", 400)
    return text.encode("utf-8")


def read_cookie_json(request: HttpRequest) -> dict:
    try:
        data = json.loads(request.body or b"{}")
    except (ValueError, UnicodeDecodeError):
        raise AppError("invalid_json", "Requête illisible (JSON attendu).", 400) from None
    if not isinstance(data, dict):
        raise AppError("invalid_json", "Requête illisible (objet JSON attendu).", 400)
    return data


# ----------------------------------------------------------------------------- API (administrateur)
@admin_api("GET")
def overview(request: HttpRequest) -> JsonResponse:
    data = cookies.overview()
    data["client"] = {"local": browsers.request_is_local(request), "secure_transport": transport_ok(request)}
    return JsonResponse(data)


@admin_api("GET")
def detected_browsers(request: HttpRequest) -> JsonResponse:
    found = browsers.detect(refresh=request.GET.get("refresh") == "1")
    return JsonResponse({
        "environment": browsers.environment(),
        "browsers": [b.public() for b in found if b.installed or b.error],
        "supported": [{"key": k, "label": browsers.LABELS.get(k, k.title())} for k in browsers.supported_browsers()],
    })


@admin_api("POST")
def configure(request: HttpRequest) -> JsonResponse:
    payload = read_json(request)
    cookies.configure(payload.get("mode"), payload.get("browser", ""), payload.get("profile", ""))
    return JsonResponse(cookies.overview())


@admin_api("POST", "DELETE")
def import_file(request: HttpRequest) -> JsonResponse:
    if request.method == "DELETE":
        return JsonResponse({"deleted": cookies.delete_imported(), "overview": cookies.overview()})
    require_secure(request)
    summary = cookies.import_cookies(_cookie_bytes(request), via=f"interface ({request.user.get_username()})")
    return JsonResponse({"summary": summary, "overview": cookies.overview()}, status=201)


@admin_api("POST")
def check(request: HttpRequest) -> JsonResponse:
    payload = read_json(request)
    return JsonResponse({"check": cookies.check(live=payload.get("live") is True)})


@admin_api("POST", secure=True)
def create_token(request: HttpRequest) -> JsonResponse:
    token, row = cookies.create_token(read_json(request).get("label"))
    # Le jeton n'est montré qu'ici, une seule fois : seule son empreinte est conservée.
    return JsonResponse({"token": token, "id": str(row.id), "expires_at": row.expires_at.isoformat()}, status=201)


@admin_api("DELETE")
def revoke_token(request: HttpRequest, token_id) -> JsonResponse:
    get_object_or_404(CookieAgentToken, pk=token_id).delete()
    return JsonResponse({"revoked": True})


# ----------------------------------------------------------------------------- import par jeton
@csrf_exempt  # authentifié par jeton (en-tête Authorization), pas par cookie de session : pas de CSRF possible
@api("POST", public=True)
def agent_import(request: HttpRequest) -> JsonResponse:
    require_secure(request)
    header = request.META.get("HTTP_AUTHORIZATION", "")
    token = header[7:].strip() if header.lower().startswith("bearer ") else ""
    row = cookies.authenticate_token(token, request.META.get("REMOTE_ADDR", ""))
    summary = cookies.import_cookies(_cookie_bytes(request), via=f"extension ou agent « {row.label} »")
    return JsonResponse({"ok": True, "mode": "file", "summary": summary}, status=201)


# ----------------------------------------------------------------------------- pages
def cookies_page(request: HttpRequest) -> HttpResponse:
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())  # page de connexion de l'application
    if not _is_admin(request):
        return render(request, "downloader/cookies.html", {"forbidden": True}, status=403)
    return render(request, "downloader/cookies.html", {"forbidden": False})


@require_GET
def extension_zip(request: HttpRequest) -> HttpResponse:
    if not _is_admin(request):
        return HttpResponse("Accès refusé.", status=403, content_type="text/plain; charset=utf-8")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(EXTENSION_DIR.rglob("*")):
            if path.is_file():
                archive.write(path, f"ytmovie-cookies/{path.relative_to(EXTENSION_DIR).as_posix()}")
    response = HttpResponse(buffer.getvalue(), content_type="application/zip")
    response["Content-Disposition"] = 'attachment; filename="ytmovie-cookies-extension.zip"'
    return response
