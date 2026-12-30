from django.apps import AppConfig


class AccountsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "accounts"
    verbose_name = "Comptes"

    def ready(self):
        from django.conf import settings
        from django.db.models.signals import post_save

        from .roles import assign_default_role

        post_save.connect(assign_default_role, sender=settings.AUTH_USER_MODEL, dispatch_uid="default_role")
