"""Page 404 personnalisée, avec DEBUG=False comme avec DEBUG=True."""

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings


class NotFoundTests(TestCase):
    def check(self):
        user = get_user_model().objects.create_user("alice", "a@example.org", "un-mot-de-passe-solide-42")
        for logged_in in (False, True):
            if logged_in:
                self.client.force_login(user)
            for path in ("/nimporte/quoi/", "/admin/", "/accounts/inconnu/", "/static/absent.css"):
                with self.subTest(path=path, logged_in=logged_in):
                    response = self.client.get(path)
                    self.assertContains(response, "Page introuvable", status_code=404)
                    self.assertContains(response, 'href="/"', status_code=404)
                    self.assertTemplateUsed(response, "downloader/404.html")
        api = self.client.get("/api/inconnu/")
        self.assertEqual((api.status_code, api.json()["error"]["code"]), (404, "not_found"))
        # Les routes existantes et la redirection APPEND_SLASH ne changent pas.
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertRedirects(self.client.get("/waitlist"), "/waitlist/", status_code=301)

    @override_settings(DEBUG=False)
    def test_in_production(self):
        self.check()

    @override_settings(DEBUG=True)
    def test_in_development(self):
        self.check()
