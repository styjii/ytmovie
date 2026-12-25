from django.urls import path

from . import api

app_name = "accounts"

urlpatterns = [
    path("session/", api.SessionView.as_view(), name="session"),
    path("login/", api.LoginView.as_view(), name="login"),
    path("signup/", api.SignUpView.as_view(), name="signup"),
    path("logout/", api.LogoutView.as_view(), name="logout"),
    path("password-reset/", api.PasswordResetView.as_view(), name="password_reset"),
    path("password-reset/confirm/", api.PasswordResetConfirmView.as_view(), name="password_reset_confirm"),
]
