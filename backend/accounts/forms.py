"""Formulaires de compte : champs validés côté serveur, attributs HTML adaptés aux navigateurs et aux
gestionnaires de mots de passe (autocomplete)."""

from __future__ import annotations

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import (
    AuthenticationForm,
    PasswordResetForm,
    SetPasswordForm,
    UserCreationForm,
)

User = get_user_model()

_TEXT = {"autocapitalize": "none", "autocorrect": "off", "spellcheck": "false"}


def _attrs(field: forms.Field, **attrs: str) -> None:
    field.widget.attrs.update(attrs)


class AccessibleMixin(forms.BaseForm):
    """Relie chaque champ à son aide et à ses erreurs pour les lecteurs d'écran (aria-describedby,
    aria-invalid), avec les identifiants que produit `accounts/_field.html`."""

    def full_clean(self):
        super().full_clean()
        for name, field in self.fields.items():
            bound = self[name]
            described = []
            if field.help_text:
                described.append(f"{bound.auto_id}_help")
            if name in self.errors:
                described.append(f"{bound.auto_id}_errors")
                field.widget.attrs["aria-invalid"] = "true"
            else:
                field.widget.attrs.pop("aria-invalid", None)
            if described:
                field.widget.attrs["aria-describedby"] = " ".join(described)


class LoginForm(AccessibleMixin, AuthenticationForm):
    error_messages = {
        **AuthenticationForm.error_messages,
        "invalid_login": "Identifiant ou mot de passe incorrect. Les majuscules comptent dans le mot de passe.",
        "inactive": "Ce compte est désactivé.",
    }
    remember = forms.BooleanField(
        required=False, initial=True, label="Rester connecté sur cet appareil",
        help_text="Sinon, la session se ferme avec le navigateur.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].label = "Identifiant"
        self.fields["password"].label = "Mot de passe"
        _attrs(self.fields["username"], autocomplete="username", autofocus="autofocus", **_TEXT)
        _attrs(self.fields["password"], autocomplete="current-password")


class SignUpForm(AccessibleMixin, UserCreationForm):
    email = forms.EmailField(
        label="Adresse e-mail", max_length=254,
        help_text="Sert uniquement à réinitialiser votre mot de passe.",
    )

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email")
        labels = {"username": "Identifiant"}
        help_texts = {"username": "150 caractères maximum : lettres, chiffres et @ . + - _ uniquement."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["password1"].label = "Mot de passe"
        self.fields["password2"].label = "Confirmation du mot de passe"
        self.fields["password2"].help_text = "Saisissez le même mot de passe."
        _attrs(self.fields["username"], autocomplete="username", autofocus="autofocus", **_TEXT)
        _attrs(self.fields["email"], autocomplete="email", **_TEXT)
        _attrs(self.fields["password1"], autocomplete="new-password")
        _attrs(self.fields["password2"], autocomplete="new-password")

    def clean_username(self) -> str:
        username = super().clean_username()
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError("Cet identifiant est déjà utilisé.", code="duplicate_username")
        return username

    def clean_email(self) -> str:
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Cette adresse e-mail est déjà associée à un compte.", code="duplicate_email")
        return email


class ResetRequestForm(AccessibleMixin, PasswordResetForm):
    email = forms.EmailField(label="Adresse e-mail du compte", max_length=254)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        _attrs(self.fields["email"], autocomplete="email", autofocus="autofocus", **_TEXT)


class NewPasswordForm(AccessibleMixin, SetPasswordForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["new_password1"].label = "Nouveau mot de passe"
        self.fields["new_password2"].label = "Confirmation du mot de passe"
        _attrs(self.fields["new_password1"], autocomplete="new-password", autofocus="autofocus")
        _attrs(self.fields["new_password2"], autocomplete="new-password")
