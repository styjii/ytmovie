"""Inscription, connexion, déconnexion et réinitialisation du mot de passe.

S'appuie sur les vues d'authentification de Django (sessions, jetons de réinitialisation, hachage des
mots de passe, redirection `next` vérifiée) ; ce module n'ajoute que la limitation des tentatives, le
choix « rester connecté » et l'ouverture des inscriptions.
"""

from __future__ import annotations

import logging

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_not_required
from django.contrib.auth.password_validation import password_validators_help_texts
from django.http import HttpRequest, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils.decorators import method_decorator
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.generic import FormView

from .forms import LoginForm, NewPasswordForm, ResetRequestForm, SignUpForm
from .throttle import Throttle, client_ip, wait_text

log = logging.getLogger("ytmovie")

# Sans cache pour toutes les pages de compte : un formulaire ou un jeton ne doit pas être rejoué
# depuis l'historique du navigateur.
_public = [login_not_required, never_cache]


def _login_throttles() -> tuple[Throttle, Throttle]:
    window = settings.YTMOVIE_LOGIN_LOCK_MINUTES * 60
    # Par identifiant + adresse (protège un compte), et par adresse seule (limite le balayage de comptes).
    return (
        Throttle("login-user", settings.YTMOVIE_LOGIN_MAX_ATTEMPTS, window),
        Throttle("login-ip", settings.YTMOVIE_LOGIN_MAX_ATTEMPTS * 4, window),
    )


def _blocked(request: HttpRequest, throttles: list[tuple[Throttle, tuple[str, ...]]]) -> int:
    return max((t.retry_after(*parts) for t, parts in throttles), default=0)


@method_decorator(_public, name="dispatch")
@method_decorator(sensitive_post_parameters("password"), name="dispatch")
class LoginView(auth_views.LoginView):
    template_name = "accounts/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = True

    def get_context_data(self, **kwargs):
        return super().get_context_data(allow_signup=settings.YTMOVIE_ALLOW_SIGNUP, **kwargs)

    def _keys(self, username: str):
        per_user, per_ip = _login_throttles()
        ip = client_ip(self.request)
        return [(per_user, (username.strip(), ip)), (per_ip, (ip,))]

    def post(self, request, *args, **kwargs):
        username = request.POST.get("username", "")
        wait = _blocked(request, self._keys(username))
        if wait:
            form = self.get_form()
            form.add_error(
                None, f"Trop de tentatives de connexion. Réessayez dans {wait_text(wait)}."
            )
            log.warning("Connexion bloquée (trop de tentatives) depuis %s", client_ip(request))
            return self.render_to_response(self.get_context_data(form=form), status=429)
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        for throttle, parts in self._keys(form.cleaned_data["username"]):
            throttle.reset(*parts)
        response = super().form_valid(form)  # nouvelle session (identifiant de session renouvelé)
        if not form.cleaned_data.get("remember"):
            self.request.session.set_expiry(0)  # se ferme avec le navigateur
        return response

    def form_invalid(self, form):
        for throttle, parts in self._keys(self.request.POST.get("username", "")):
            throttle.hit(*parts)
        return super().form_invalid(form)


class AdminLoginView(LoginView):
    """Connexion de l'administration (`/admin/login/`) : même page, mêmes limites d'essais que la
    connexion de l'application, pour que l'administration ne soit pas une porte dérobée."""

    redirect_authenticated_user = False  # un compte connecté sans droits verrait sinon une boucle de redirections


@method_decorator(_public, name="dispatch")
class LogoutView(auth_views.LogoutView):
    """Déconnexion par POST uniquement (un lien GET pourrait être déclenché par un site tiers)."""

    def post(self, request, *args, **kwargs):
        was_logged_in = request.user.is_authenticated
        response = super().post(request, *args, **kwargs)  # session détruite côté serveur
        if was_logged_in:
            messages.success(request, "Vous êtes déconnecté. Vos listes vous attendent à la prochaine connexion.")
        return response


@method_decorator(_public, name="dispatch")
@method_decorator(sensitive_post_parameters("password1", "password2"), name="dispatch")
class SignUpView(FormView):
    template_name = "accounts/signup.html"
    form_class = SignUpForm
    success_url = reverse_lazy("downloader:index")

    def get_context_data(self, **kwargs):
        return super().get_context_data(password_rules=password_validators_help_texts(), **kwargs)

    def _throttle(self) -> Throttle:
        return Throttle("signup", settings.YTMOVIE_SIGNUP_MAX_PER_HOUR, 3600)

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            return redirect(self.success_url)
        if not settings.YTMOVIE_ALLOW_SIGNUP:
            return render(request, "accounts/signup_closed.html", status=403)
        return super().dispatch(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        wait = self._throttle().retry_after(client_ip(request))
        if wait:
            form = self.get_form()
            form.add_error(None, f"Trop de comptes créés depuis cette adresse. Réessayez dans {wait_text(wait)}.")
            return self.render_to_response(self.get_context_data(form=form), status=429)
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        user = form.save()
        self._throttle().hit(client_ip(self.request))
        login(self.request, user, backend="django.contrib.auth.backends.ModelBackend")
        messages.success(self.request, f"Bienvenue, {user.get_username()} ! Votre compte est créé.")
        return super().form_valid(form)


# --------------------------------------------------------------------------
# Réinitialisation du mot de passe
# --------------------------------------------------------------------------
@method_decorator(_public, name="dispatch")
class PasswordResetView(auth_views.PasswordResetView):
    template_name = "accounts/password_reset_form.html"
    email_template_name = "accounts/password_reset_email.txt"
    subject_template_name = "accounts/password_reset_subject.txt"
    form_class = ResetRequestForm
    success_url = reverse_lazy("accounts:password_reset_done")

    def _throttle(self) -> Throttle:
        return Throttle("reset", settings.YTMOVIE_RESET_MAX_PER_HOUR, 3600)

    def post(self, request, *args, **kwargs):
        throttle, ip = self._throttle(), client_ip(request)
        wait = throttle.retry_after(ip)
        if wait:
            form = self.get_form()
            form.add_error(None, f"Trop de demandes. Réessayez dans {wait_text(wait)}.")
            return self.render_to_response(self.get_context_data(form=form), status=429)
        throttle.hit(ip)
        return super().post(request, *args, **kwargs)


@method_decorator(_public, name="dispatch")
class PasswordResetDoneView(auth_views.PasswordResetDoneView):
    template_name = "accounts/password_reset_done.html"


@method_decorator(_public, name="dispatch")
@method_decorator(sensitive_post_parameters("new_password1", "new_password2"), name="dispatch")
class PasswordResetConfirmView(auth_views.PasswordResetConfirmView):
    template_name = "accounts/password_reset_confirm.html"
    form_class = NewPasswordForm
    success_url = reverse_lazy("accounts:password_reset_complete")

    def get_context_data(self, **kwargs):
        return super().get_context_data(password_rules=password_validators_help_texts(), **kwargs)


@method_decorator(_public, name="dispatch")
class PasswordResetCompleteView(auth_views.PasswordResetCompleteView):
    template_name = "accounts/password_reset_complete.html"
