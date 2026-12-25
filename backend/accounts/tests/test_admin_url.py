"""Adresse personnalisée de l'administration (`DJANGO_ADMIN_URL`)."""

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import Client, SimpleTestCase
from django.urls import reverse

from config.admin_url import DEFAULT_ADMIN_URL, clean_admin_url

from .test_auth import GOOD, AuthCase


class CleanAdminUrlTests(SimpleTestCase):
    def test_normalises_and_falls_back_to_the_default(self):
        self.assertEqual(clean_admin_url(" /gestion-x9/ "), "gestion-x9/")
        self.assertEqual(clean_admin_url(""), DEFAULT_ADMIN_URL)

    def test_refuses_obvious_reserved_or_malformed_paths(self):
        for raw in ("admin", "Dashboard/", "x/administrator", "api/x", "accounts", "a b", "a//b", "<int:x>"):
            with self.subTest(raw=raw), self.assertRaises(ImproperlyConfigured):
                clean_admin_url(raw)


class AdminUrlTests(AuthCase):
    def test_old_paths_are_gone_for_everyone(self):
        root = Client()
        root.force_login(self.make_user("root", "root@example.org", is_staff=True, is_superuser=True))
        for client in (self.client, root):
            for path in ("/admin", "/admin/", "/admin/login/", "/admin/auth/user/"):
                with self.subTest(path=path):
                    self.assertEqual(client.get(path, follow=True).status_code, 404)

    def test_admin_pages_work_at_the_configured_path(self):
        self.client.force_login(self.make_user("root", "root@example.org", is_staff=True, is_superuser=True))
        self.assertEqual(reverse("admin:index"), f"/{settings.ADMIN_URL}")
        for name in (
            "admin:index",
            "admin:auth_user_changelist",
            "admin:auth_user_add",
            "admin:password_change",
            "admin:downloader_downloadjob_changelist",
            "admin:downloader_videoanalysis_changelist",
            "admin:downloader_waitingitem_changelist",
            "admin:jsi18n",
        ):
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)
        self.assertEqual(self.client.post(reverse("admin:logout")).status_code, 302)  # LOGOUT_REDIRECT_URL
        response = self.client.post(reverse("admin-login"), {"username": "root", "password": GOOD})
        self.assertEqual(response.status_code, 302)

    def test_public_pages_do_not_reveal_the_admin_path(self):
        for path in ("/accounts/login/", "/static/downloader/js/cookies.js"):
            response = self.client.get(path)
            body = b"".join(response.streaming_content) if response.streaming else response.content
            self.assertNotIn(settings.ADMIN_URL.encode(), body, path)
