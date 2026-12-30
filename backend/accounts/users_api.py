"""User management, reserved to accounts holding the `auth` user permissions."""

from django.contrib.auth import get_user_model
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from downloader.api.base import BaseAPIView
from downloader.api.permissions import CanManageUsers
from downloader.errors import AppError

from . import roles

User = get_user_model()


class UserUpdateSerializer(serializers.Serializer):
    email = serializers.EmailField(max_length=254, allow_blank=True, required=False)
    is_active = serializers.BooleanField(required=False)
    roles = serializers.MultipleChoiceField(choices=list(roles.ROLES), required=False)


def describe(user) -> dict:
    names = {group.name for group in user.groups.all()}
    return {
        "id": user.pk,
        "username": user.get_username(),
        "email": user.email,
        "is_active": user.is_active,
        "is_superuser": user.is_superuser,
        "roles": [role for role in roles.ROLES if role in names],
    }


class UsersView(BaseAPIView):
    permission_classes = [IsAuthenticated, CanManageUsers]


class UserListView(UsersView):
    def get(self, request):
        users = User.objects.order_by("username").prefetch_related("groups")
        return Response({"roles": list(roles.ROLES), "users": [describe(u) for u in users]})


class UserDetailView(UsersView):
    def get(self, request, user_id):
        return Response(describe(get_object_or_404(User, pk=user_id)))

    @transaction.atomic
    def patch(self, request, user_id):
        user = get_object_or_404(User.objects.select_for_update(), pk=user_id)
        if user.is_superuser and not request.user.is_superuser:
            raise AppError("forbidden", "Seul un superutilisateur peut modifier ce compte.", 403)
        data = self.validated(UserUpdateSerializer)
        new_roles = data.get("roles")
        if user.pk == request.user.pk and (
            data.get("is_active") is False or (new_roles is not None and roles.ADMIN not in new_roles)
        ):
            raise AppError("self_lockout", "Vous ne pouvez pas désactiver votre compte ni retirer votre rôle Admin.", 400)
        if email := data.get("email"):
            if User.objects.exclude(pk=user.pk).filter(email__iexact=email).exists():
                raise AppError("email_taken", "Cette adresse e-mail est déjà associée à un compte.", 400)
        fields = [name for name in ("email", "is_active") if name in data]
        for name in fields:
            setattr(user, name, data[name])
        if fields:
            user.save(update_fields=fields)
        if new_roles is not None:
            roles.set_roles(user, new_roles)
        return Response(describe(user))
