"""Roles are Django groups; access is always checked through Django permissions."""

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType

ADMIN, USER, COOKIE_MANAGER = "Admin", "User", "Cookie Manager"

# role -> (app_label, model, codename, name)
ROLES = {
    ADMIN: [
        ("auth", "user", "view_user", "Can view user"),
        ("auth", "user", "change_user", "Can change user"),
    ],
    USER: [("downloader", "downloadjob", "use_downloader", "Peut télécharger des vidéos")],
    COOKIE_MANAGER: [("downloader", "cookiesettings", "manage_cookies", "Peut gérer les cookies YouTube")],
}


def ensure_role(role: str) -> Group:
    """Return the group of `role`; its permissions are set only when the group is created."""
    group, created = Group.objects.get_or_create(name=role)
    if created:
        for app_label, model, codename, name in ROLES[role]:
            content_type, _ = ContentType.objects.get_or_create(app_label=app_label, model=model)
            permission, _ = Permission.objects.get_or_create(
                content_type=content_type, codename=codename, defaults={"name": name}
            )
            group.permissions.add(permission)
    return group


def roles_of(user) -> list[str]:
    names = set(user.groups.values_list("name", flat=True))
    return [role for role in ROLES if role in names]


def set_roles(user, roles) -> None:
    """Replace the application roles of `user`; other groups are kept."""
    user.groups.remove(*Group.objects.filter(name__in=ROLES))
    user.groups.add(*[ensure_role(role) for role in roles])


def assign_default_role(sender, instance, created, raw=False, **kwargs) -> None:
    if created and not raw and sender is get_user_model():
        instance.groups.add(ensure_role(USER))
