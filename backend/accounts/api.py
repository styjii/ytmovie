"""API de session du frontend React : mêmes formulaires et mêmes limites d'essais que les pages Django."""
from django.conf import settings
from django.contrib.auth import login, logout
from django.middleware.csrf import get_token
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from downloader.api.base import BaseAPIView
from downloader.api.permissions import is_cookie_admin
from downloader.errors import AppError

from .forms import LoginForm, SignUpForm
from .throttle import Throttle, client_ip, wait_text
from .views import _blocked, _login_throttles


def session(request):
    user = request.user
    return Response({
        "user": {"username": user.get_username(), "cookie_admin": is_cookie_admin(user)}
        if user.is_authenticated else None,
        "signup_open": settings.YTMOVIE_ALLOW_SIGNUP,
        "csrf": get_token(request._request),
    })


def refuse(form):
    raise AppError("invalid_form", " ".join(e for errors in form.errors.values() for e in errors), 400)


class PublicView(BaseAPIView):
    permission_classes = [AllowAny]
    # CSRF : contrôlé par le middleware, y compris pour les anonymes (csrf_protected).


class SessionView(PublicView):
    def get(self, request):
        return session(request)


class LoginView(PublicView):
    def post(self, request):
        data, ip = self.body(), client_ip(request)
        per_user, per_ip = _login_throttles()
        keys = [(per_user, (str(data.get("username", "")).strip(), ip)), (per_ip, (ip,))]
        if wait := _blocked(request, keys):
            raise AppError("too_many_requests", f"Trop de tentatives. Réessayez dans {wait_text(wait)}.", 429)
        form = LoginForm(request._request, data=data)
        if not form.is_valid():
            for throttle, parts in keys:
                throttle.hit(*parts)
            refuse(form)
        for throttle, parts in keys:
            throttle.reset(*parts)
        login(request._request, form.get_user())
        if not form.cleaned_data.get("remember"):
            request._request.session.set_expiry(0)
        request.user = form.get_user()
        return session(request)


class SignUpView(PublicView):
    def post(self, request):
        if not settings.YTMOVIE_ALLOW_SIGNUP:
            raise AppError("signup_closed", "Les inscriptions sont fermées.", 403)
        throttle = Throttle("signup", settings.YTMOVIE_SIGNUP_MAX_PER_HOUR, 3600)
        if wait := throttle.retry_after(client_ip(request)):
            raise AppError("too_many_requests", f"Réessayez dans {wait_text(wait)}.", 429)
        form = SignUpForm(data=self.body())
        if not form.is_valid():
            refuse(form)
        user = form.save()
        throttle.hit(client_ip(request))
        login(request._request, user, backend="django.contrib.auth.backends.ModelBackend")
        request.user = user
        return session(request)


class LogoutView(PublicView):
    def post(self, request):
        logout(request._request)
        return session(request)
