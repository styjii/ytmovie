"""Connexion de l'administration Django, avec les mêmes limites d'essais que l'API."""
from django.contrib import admin
from django.contrib.auth.decorators import login_not_required
from django.http import HttpResponse

from downloader.errors import AppError

from .throttle import check, login_keys


@login_not_required
def admin_login(request):
    if request.method != "POST":
        return admin.site.login(request)
    keys = login_keys(request, request.POST.get("username", ""))
    try:
        check(keys)
    except AppError as exc:
        return HttpResponse(exc.message, status=429, content_type="text/plain; charset=utf-8")
    response = admin.site.login(request)
    for throttle, parts in keys:
        throttle.reset(*parts) if request.user.is_authenticated else throttle.hit(*parts)
    return response
