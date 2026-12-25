"""API des comptes : session, connexion, inscription, limites et réinitialisation."""
import re

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import Client, TestCase

GOOD = "un-mot-de-passe-solide-42"


class AuthCase(TestCase):
    def setUp(self):
        cache.clear()

    def make_user(self, name="alice", email="alice@example.org", **extra):
        return get_user_model().objects.create_user(name, email, GOOD, **extra)

    def post(self, path, data=None, client=None):
        return (client or self.client).post(f"/api/auth/{path}", data or {}, content_type="application/json")


class AuthApiTests(AuthCase):
    def test_signup_login_logout(self):
        data = {"username": "bob", "email": "bob@example.org", "password1": GOOD, "password2": GOOD}
        self.assertEqual(self.post("signup/", data).json()["user"]["username"], "bob")
        self.assertIsNone(self.post("logout/").json()["user"])
        self.assertEqual(self.post("login/", {"username": "bob", "password": GOOD}).status_code, 200)
        self.assertEqual(self.post("signup/", data, Client()).status_code, 400)

    def test_csrf_is_required_even_when_anonymous(self):
        client = Client(enforce_csrf_checks=True)
        self.assertEqual(self.post("login/", client=client).json()["error"]["code"], "csrf_failed")

    def test_repeated_failures_are_blocked(self):
        self.make_user()
        with self.settings(YTMOVIE_LOGIN_MAX_ATTEMPTS=2):
            for expected in (400, 400, 429):
                self.assertEqual(self.post("login/", {"username": "alice", "password": "non"}).status_code, expected)

    def test_closed_signup(self):
        with self.settings(YTMOVIE_ALLOW_SIGNUP=False):
            self.assertEqual(self.post("signup/").status_code, 403)

    def test_password_reset(self):
        self.make_user()
        self.assertEqual(self.post("password-reset/", {"email": "inconnu@example.org"}).status_code, 200)
        self.assertEqual(len(mail.outbox), 0)
        self.post("password-reset/", {"email": "alice@example.org"})
        uid, token = re.search(r"/reset/([^/]+)/(\S+)", mail.outbox[0].body).groups()
        new = "autre-mot-de-passe-57"
        data = {"uid": uid, "token": token, "password1": new, "password2": new}
        self.assertEqual(self.post("password-reset/confirm/", data).status_code, 200)
        self.assertEqual(self.post("password-reset/confirm/", data).status_code, 400)  # lien à usage unique
        self.assertEqual(self.post("login/", {"username": "alice", "password": new}).status_code, 200)
