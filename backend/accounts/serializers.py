"""Validation des comptes (connexion, inscription, réinitialisation du mot de passe)."""
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.password_validation import validate_password
from django.contrib.auth.tokens import default_token_generator
from django.contrib.auth.validators import UnicodeUsernameValidator
from django.core.exceptions import ValidationError
from django.utils.http import urlsafe_base64_decode
from rest_framework import serializers

User = get_user_model()
Password = lambda: serializers.CharField(trim_whitespace=False, max_length=4096)  # noqa: E731


def _check_password(password, confirmation, user):
    if password != confirmation:
        raise serializers.ValidationError("Les deux mots de passe ne correspondent pas.")
    try:
        validate_password(password, user)
    except ValidationError as exc:
        raise serializers.ValidationError(exc.messages) from None


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = Password()
    remember = serializers.BooleanField(default=False)

    def validate(self, attrs):
        attrs["user"] = authenticate(self.context["request"]._request,
                                     username=attrs["username"], password=attrs["password"])
        if attrs["user"] is None:
            raise serializers.ValidationError(
                "Identifiant ou mot de passe incorrect. Les majuscules comptent dans le mot de passe.")
        return attrs


class SignUpSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150, validators=[UnicodeUsernameValidator()])
    email = serializers.EmailField(max_length=254)
    password1 = Password()
    password2 = Password()

    def validate_username(self, value):
        if User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError("Cet identifiant est déjà utilisé.")
        return value

    def validate_email(self, value):
        value = value.lower()
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError("Cette adresse e-mail est déjà associée à un compte.")
        return value

    def validate(self, attrs):
        _check_password(attrs["password1"], attrs["password2"],
                        User(username=attrs["username"], email=attrs["email"]))
        return attrs

    def create(self, data):
        return User.objects.create_user(data["username"], data["email"], data["password1"])


class ResetRequestSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254)


class ResetConfirmSerializer(serializers.Serializer):
    uid = serializers.CharField()
    token = serializers.CharField()
    password1 = Password()
    password2 = Password()

    def validate(self, attrs):
        try:
            user = User.objects.get(pk=urlsafe_base64_decode(attrs["uid"]).decode(), is_active=True)
        except (ValueError, OverflowError, User.DoesNotExist):
            user = None
        if user is None or not default_token_generator.check_token(user, attrs["token"]):
            raise serializers.ValidationError("Lien invalide ou expiré. Demandez un nouveau lien.")
        _check_password(attrs["password1"], attrs["password2"], user)
        attrs["user"] = user
        return attrs
