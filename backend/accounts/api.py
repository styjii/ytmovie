"""Account API. CSRF is enforced by the middleware, including for anonymous users."""

from django.conf import settings
from django.contrib.auth import login, logout
from django.contrib.auth.forms import PasswordResetForm
from django.middleware.csrf import get_token
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from downloader.api.base import BaseAPIView
from downloader.api.permissions import capabilities
from downloader.errors import AppError

from .roles import roles_of
from .serializers import LoginSerializer, ResetConfirmSerializer, ResetRequestSerializer, SignUpSerializer
from .throttle import Throttle, check, client_ip, login_keys


class PublicView(BaseAPIView):
    permission_classes = [AllowAny]

    def valid(self, serializer_class):
        serializer = serializer_class(data=self.body(), context={"request": self.request})
        if not serializer.is_valid():
            messages = [str(e) for errors in serializer.errors.values() for e in errors]
            raise AppError("invalid_form", " ".join(messages), 400)
        return serializer

    def session(self):
        request, user = self.request, self.request.user
        return Response(
            {
                "user": {"username": user.get_username(), "roles": roles_of(user), "can": capabilities(user)}
                if user.is_authenticated
                else None,
                "signup_open": settings.YTMOVIE_ALLOW_SIGNUP,
                "csrf": get_token(request._request),
            }
        )

    def sign_in(self, user):
        login(self.request._request, user, backend="django.contrib.auth.backends.ModelBackend")
        self.request.user = user


class SessionView(PublicView):
    def get(self, request):
        return self.session()


class LoginView(PublicView):
    def post(self, request):
        keys = login_keys(request, self.body().get("username", ""))
        check(keys)
        try:
            data = self.valid(LoginSerializer).validated_data
        except AppError:
            for throttle, parts in keys:
                throttle.hit(*parts)
            raise
        for throttle, parts in keys:
            throttle.reset(*parts)
        self.sign_in(data["user"])
        if not data["remember"]:
            request._request.session.set_expiry(0)
        return self.session()


class SignUpView(PublicView):
    def post(self, request):
        if not settings.YTMOVIE_ALLOW_SIGNUP:
            raise AppError("signup_closed", "Les inscriptions sont fermées.", 403)
        keys = [(Throttle("signup", settings.YTMOVIE_SIGNUP_MAX_PER_HOUR, 3600), (client_ip(request),))]
        check(keys)
        user = self.valid(SignUpSerializer).save()
        keys[0][0].hit(*keys[0][1])
        self.sign_in(user)
        return self.session()


class LogoutView(PublicView):
    def post(self, request):
        logout(request._request)
        request.user = request._request.user
        return self.session()


class PasswordResetView(PublicView):
    def post(self, request):
        keys = [(Throttle("reset", settings.YTMOVIE_RESET_MAX_PER_HOUR, 3600), (client_ip(request),))]
        check(keys)
        keys[0][0].hit(*keys[0][1])
        form = PasswordResetForm(self.valid(ResetRequestSerializer).validated_data)
        if form.is_valid():
            form.save(
                request=request._request,
                use_https=request.is_secure(),
                email_template_name="accounts/password_reset_email.txt",
                subject_template_name="accounts/password_reset_subject.txt",
            )
        # Same response whether or not the account exists.
        return Response({"message": "Si un compte utilise cette adresse, un e-mail vient d’être envoyé."})


class PasswordResetConfirmView(PublicView):
    def post(self, request):
        data = self.valid(ResetConfirmSerializer).validated_data
        data["user"].set_password(data["password1"])
        data["user"].save(update_fields=["password"])
        return Response({"message": "Mot de passe modifié. Vous pouvez vous connecter."})
