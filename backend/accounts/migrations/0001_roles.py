"""Create the three groups and give existing accounts the role matching their current access."""

from django.conf import settings
from django.db import migrations

from accounts import roles


def forwards(apps, schema_editor):
    from django.contrib.auth import get_user_model
    from django.db.models import Q

    groups = {name: roles.ensure_role(name) for name in roles.ROLES}
    User = get_user_model()
    for user in User.objects.only("pk", "is_superuser").iterator():
        user.groups.add(groups[roles.USER])
        if user.is_superuser:
            user.groups.add(groups[roles.ADMIN])
    direct = Q(user_permissions__codename="manage_cookies", is_staff=True)
    for user in User.objects.filter(direct).only("pk").iterator():
        user.groups.add(groups[roles.COOKIE_MANAGER])


class Migration(migrations.Migration):
    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("auth", "__latest__"),
        ("contenttypes", "__latest__"),
        ("downloader", "0011_use_downloader_permission"),
    ]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
