"""Inscription, connexion, déconnexion, réinitialisation du mot de passe, sessions et limites d'essais."""

import re

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import reverse

User = get_user_model()
GOOD = "un-mot-de-passe-solide-42"


class AuthCase(TestCase):
    def setUp(self):
        cache.clear()  # les compteurs d'essais sont dans le cache : un test ne doit pas hériter d'un autre
        self.addCleanup(cache.clear)

    def make_user(self, username="alice", email="alice@example.org", password=GOOD, **extra):
        return User.objects.create_user(username, email, password, **extra)

    def sign_up(self, client=None, **data):
        payload = {"username": "alice", "email": "alice@example.org", "password1": GOOD, "password2": GOOD, **data}
        return (client or self.client).post("/accounts/signup/", payload)

    def log_in(self, client=None, username="alice", password=GOOD, **extra):
        return (client or self.client).post("/accounts/login/", {"username": username, "password": password, **extra})


class SignUpTests(AuthCase):
    def test_signup_creates_the_account_hashes_the_password_and_logs_in(self):
        response = self.sign_up()
        self.assertRedirects(response, "/", fetch_redirect_response=False)
        user = User.objects.get(username="alice")
        self.assertNotEqual(user.password, GOOD)
        self.assertTrue(user.password.startswith(("pbkdf2_", "argon2", "bcrypt", "scrypt")))
        self.assertTrue(user.check_password(GOOD))
        self.assertFalse(user.is_staff or user.is_superuser, "un compte inscrit n'a aucun droit d'administration")
        self.assertEqual(self.client.get("/").status_code, 200, "la session est ouverte")

    def test_page_renders_in_the_app_design(self):
        html = self.client.get("/accounts/signup/").content.decode()
        for needle in ('name="csrfmiddlewaretoken"', 'autocomplete="new-password"', 'data-theme-choice="nord"', "app.css"):
            self.assertIn(needle, html)
        self.assertNotIn('<nav class="nav"', html, "pas de navigation de l'application avant la connexion")
        self.assertNotIn("{%", html)

    def test_username_and_email_must_be_unique_ignoring_case(self):
        self.make_user("Alice", "Alice@Example.org")
        for data in ({"username": "ALICE", "email": "autre@example.org"}, {"username": "bob", "email": "alice@EXAMPLE.org"}):
            response = self.sign_up(**data)
            self.assertEqual(response.status_code, 200, data)
            self.assertFalse(response.context["form"].is_valid())
        self.assertEqual(User.objects.count(), 1)

    def test_weak_or_mismatched_passwords_are_refused(self):
        for password in ("court1", "1234567890123", "qwertyuiop"):  # trop court, numérique, trop courant
            response = self.sign_up(password1=password, password2=password)
            self.assertEqual(response.status_code, 200, password)
            self.assertIn("password2", response.context["form"].errors, password)
        self.assertFalse(User.objects.exists())
        response = self.sign_up(password2=GOOD + "x")
        self.assertEqual(response.status_code, 200)
        self.assertIn("password2", response.context["form"].errors)
        self.assertFalse(User.objects.exists())

    def test_password_similar_to_the_username_is_refused(self):
        response = self.sign_up(username="marguerite92", password1="marguerite92", password2="marguerite92")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(User.objects.exists())

    def test_email_is_required_and_normalised(self):
        self.assertEqual(self.sign_up(email="").status_code, 200)
        self.assertFalse(User.objects.exists())
        self.sign_up(email="  Alice@Example.ORG ")
        self.assertEqual(User.objects.get().email, "alice@example.org")

    @override_settings(YTMOVIE_ALLOW_SIGNUP=False)
    def test_signup_can_be_closed(self):
        self.assertEqual(self.client.get("/accounts/signup/").status_code, 403)
        self.assertEqual(self.sign_up().status_code, 403)
        self.assertFalse(User.objects.exists())
        self.assertNotIn("/accounts/signup/", self.client.get("/accounts/login/").content.decode())

    @override_settings(YTMOVIE_SIGNUP_MAX_PER_HOUR=2)
    def test_signup_is_rate_limited_per_address(self):
        for n in range(2):
            self.sign_up(Client(), username=f"user{n}", email=f"u{n}@example.org")
        self.assertEqual(User.objects.count(), 2)
        response = self.sign_up(Client(), username="user3", email="u3@example.org")
        self.assertEqual(response.status_code, 429)
        self.assertEqual(User.objects.count(), 2)

    def test_a_logged_in_user_is_sent_back_to_the_app(self):
        self.sign_up()
        self.assertRedirects(self.client.get("/accounts/signup/"), "/", fetch_redirect_response=False)
        self.assertRedirects(self.client.get("/accounts/login/"), "/", fetch_redirect_response=False)


class LoginLogoutTests(AuthCase):
    def setUp(self):
        super().setUp()
        self.user = self.make_user()

    def test_login_opens_a_session_and_goes_to_the_app(self):
        response = self.log_in()
        self.assertRedirects(response, "/", fetch_redirect_response=False)
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_anonymous_visitors_are_sent_to_the_login_page_and_back_afterwards(self):
        for path in ("/", "/waitlist/", "/settings/cookies/"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 302, path)
            self.assertEqual(response["Location"], f"/accounts/login/?next={path}")
        response = self.client.post("/accounts/login/", {"username": "alice", "password": GOOD, "next": "/waitlist/"})
        self.assertRedirects(response, "/waitlist/", fetch_redirect_response=False)

    def test_unsafe_next_targets_are_ignored(self):
        for target in ("https://evil.example/", "//evil.example/", "javascript:alert(1)"):
            client = Client()
            response = client.post("/accounts/login/", {"username": "alice", "password": GOOD, "next": target})
            self.assertRedirects(response, "/", fetch_redirect_response=False)

    def test_wrong_credentials_give_the_same_generic_message(self):
        unknown = self.log_in(username="inconnu", password="nimporte-quoi-123")
        wrong = self.log_in(password="mauvais-mot-de-passe")
        self.assertEqual((unknown.status_code, wrong.status_code), (200, 200))
        self.assertEqual(unknown.context["form"].non_field_errors(), wrong.context["form"].non_field_errors())
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_an_inactive_account_cannot_log_in(self):
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.assertEqual(self.log_in().status_code, 200)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_session_cookie_is_hardened_and_renewed_at_login(self):
        before = self.client.get("/accounts/login/")
        response = self.log_in()
        cookie = response.cookies[settings.SESSION_COOKIE_NAME]
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Lax")
        self.assertEqual(settings.SESSION_COOKIE_NAME, "ytmovie_session")
        self.assertNotIn(settings.SESSION_COOKIE_NAME, before.cookies, "pas de session avant la connexion")

    def test_remember_me_unchecked_ends_the_session_with_the_browser(self):
        self.log_in()  # case non cochée : rien dans la requête
        self.assertTrue(self.client.session.get_expire_at_browser_close())
        other = Client()
        self.log_in(other, remember="on")
        self.assertFalse(other.session.get_expire_at_browser_close())
        self.assertEqual(other.session.get_expiry_age(), settings.SESSION_COOKIE_AGE)

    def test_logout_needs_a_post_and_destroys_the_session(self):
        self.log_in()
        self.assertEqual(self.client.get("/accounts/logout/").status_code, 405)
        self.assertEqual(self.client.get("/").status_code, 200, "un simple lien ne déconnecte pas")
        response = self.client.post("/accounts/logout/")
        self.assertRedirects(response, "/accounts/login/", fetch_redirect_response=False)
        self.assertEqual(self.client.get("/").status_code, 302)
        self.assertEqual(self.client.get("/api/downloads/").status_code, 401)

    def test_logout_invalidates_the_old_session_key_server_side(self):
        self.log_in()
        stolen = self.client.cookies[settings.SESSION_COOKIE_NAME].value
        self.client.post("/accounts/logout/")
        thief = Client()
        thief.cookies[settings.SESSION_COOKIE_NAME] = stolen
        self.assertEqual(thief.get("/").status_code, 302)

    def test_the_app_header_shows_the_account_and_a_post_logout_form(self):
        self.log_in()
        html = self.client.get("/").content.decode()
        self.assertIn('id="account-menu"', html)
        self.assertRegex(html, r'<form method="post" action="/accounts/logout/">\s*<input type="hidden" name="csrfmiddlewaretoken"')
        self.assertIn("Se déconnecter", html)
        self.assertNotIn("{%", html)

    def test_cookies_link_is_only_offered_to_administrators(self):
        self.log_in()
        self.assertNotIn('href="/settings/cookies/"', self.client.get("/").content.decode())
        admin = Client()
        admin.force_login(User.objects.create_superuser("root", "root@example.org", GOOD))
        self.assertIn('href="/settings/cookies/"', admin.get("/").content.decode())


@override_settings(YTMOVIE_LOGIN_MAX_ATTEMPTS=3)
class ThrottleTests(AuthCase):
    def setUp(self):
        super().setUp()
        self.make_user()

    def test_repeated_failures_lock_the_login_even_with_the_right_password(self):
        for _ in range(3):
            self.assertEqual(self.log_in(password="faux-faux-faux").status_code, 200)
        response = self.log_in()  # le bon mot de passe est lui aussi refusé pendant le blocage
        self.assertEqual(response.status_code, 429)
        self.assertIn("Trop de tentatives", response.content.decode())
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_a_success_resets_the_counter(self):
        for _ in range(2):
            self.log_in(password="faux-faux-faux")
        self.assertEqual(self.log_in().status_code, 302)
        self.client.post("/accounts/logout/")
        for _ in range(2):
            self.log_in(password="faux-faux-faux")
        self.assertEqual(self.log_in().status_code, 302)

    def test_another_account_is_not_locked_by_failures_on_this_one(self):
        self.make_user("bob", "bob@example.org")
        for _ in range(3):
            self.log_in(password="faux-faux-faux")
        self.assertEqual(self.log_in(username="bob").status_code, 302)


class ThrottleUnitTests(AuthCase):
    def test_the_lock_ends_with_its_window_and_keys_are_independent(self):
        from unittest import mock

        from accounts.throttle import Throttle

        throttle = Throttle("essai", limit=2, window=60)
        with mock.patch("accounts.throttle.time.time", return_value=1000.0):
            throttle.hit("a")
            self.assertEqual(throttle.retry_after("a"), 0)
            throttle.hit("a")
            self.assertGreater(throttle.retry_after("a"), 0)
            self.assertEqual(throttle.retry_after("b"), 0)
        with mock.patch("accounts.throttle.time.time", return_value=1000.0 + 61):
            self.assertEqual(throttle.retry_after("a"), 0)
            throttle.hit("a")  # une nouvelle fenêtre repart de zéro
            self.assertEqual(throttle.retry_after("a"), 0)

    def test_keys_never_hold_the_identifier_in_clear(self):
        from accounts.throttle import Throttle

        key = Throttle("essai", 1, 60)._key("Alice", "10.0.0.7")
        self.assertNotIn("alice", key.lower())
        self.assertNotIn("10.0.0.7", key)


@override_settings(YTMOVIE_RESET_MAX_PER_HOUR=3)
class PasswordResetTests(AuthCase):
    def setUp(self):
        super().setUp()
        self.user = self.make_user()

    def request_reset(self, email="alice@example.org", client=None):
        return (client or self.client).post("/accounts/password-reset/", {"email": email})

    def link(self):
        found = re.search(r"https?://testserver(/accounts/password-reset/[^\s]+)", str(mail.outbox[-1].body))
        assert found is not None, "le message ne contient pas de lien"
        return found.group(1)

    def test_a_known_address_receives_one_message_with_a_link_and_no_secret(self):
        response = self.request_reset()
        self.assertRedirects(response, "/accounts/password-reset/sent/", fetch_redirect_response=False)
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, ["alice@example.org"])
        self.assertIn("YTMovie", message.subject)
        self.assertNotIn(GOOD, message.body)
        self.assertNotIn(self.user.password, message.body)

    def test_an_unknown_address_gets_the_same_answer_and_no_message(self):
        known = self.request_reset()
        unknown = self.request_reset("personne@example.org", Client())
        self.assertEqual((known.status_code, known["Location"]), (unknown.status_code, unknown["Location"]))
        self.assertEqual(len(mail.outbox), 1, "un seul message : celui de l'adresse connue")

    def test_the_link_sets_a_new_password_once_and_closes_other_sessions(self):
        other = Client()
        self.log_in(other)
        self.assertEqual(other.get("/").status_code, 200)
        self.request_reset()
        link = self.link()
        page = self.client.get(link, follow=True)
        self.assertEqual(page.status_code, 200)
        self.assertTrue(page.context["validlink"])
        form_url = page.redirect_chain[-1][0]
        new = "un-tout-nouveau-secret-77"
        done = self.client.post(form_url, {"new_password1": new, "new_password2": new})
        self.assertRedirects(done, "/accounts/password-reset/complete/", fetch_redirect_response=False)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(new))
        self.assertFalse(self.user.check_password(GOOD))
        self.assertEqual(other.get("/").status_code, 302, "l'ancienne session est fermée")
        # le même lien ne sert qu'une fois
        self.assertFalse(Client().get(link, follow=True).context["validlink"])
        self.assertEqual(self.log_in(Client(), password=new).status_code, 302)

    def test_a_weak_new_password_is_refused(self):
        self.request_reset()
        page = self.client.get(self.link(), follow=True)
        response = self.client.post(page.redirect_chain[-1][0], {"new_password1": "court", "new_password2": "court"})
        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(GOOD))

    def test_forged_and_expired_links_are_refused(self):
        forged = self.client.get("/accounts/password-reset/MQ/aaaaaa-" + "b" * 32 + "/", follow=True)
        self.assertFalse(forged.context["validlink"])
        self.assertIn("Lien invalide", forged.content.decode())
        self.request_reset()
        link = self.link()
        with override_settings(PASSWORD_RESET_TIMEOUT=-1):
            self.assertFalse(self.client.get(link, follow=True).context["validlink"])

    def test_requests_are_rate_limited(self):
        for _ in range(3):
            self.assertEqual(self.request_reset().status_code, 302)
        response = self.request_reset()
        self.assertEqual(response.status_code, 429)
        self.assertEqual(len(mail.outbox), 3)

    def test_inactive_accounts_receive_nothing(self):
        User.objects.filter(pk=self.user.pk).update(is_active=False)
        self.request_reset()
        self.assertEqual(len(mail.outbox), 0)

    def test_pages_render_without_template_leaks(self):
        for path in ("/accounts/login/", "/accounts/signup/", "/accounts/password-reset/", "/accounts/password-reset/sent/",
                     "/accounts/password-reset/complete/"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, path)
            html = response.content.decode()
            self.assertNotIn("{%", html, path)
            self.assertNotIn("{{", html, path)
            self.assertIn("no-store", response.headers.get("Cache-Control", ""), path)


@override_settings(YTMOVIE_LOGIN_MAX_ATTEMPTS=2)
class AdminAndCsrfTests(AuthCase):
    def test_the_admin_login_shares_the_login_page_and_its_attempt_limit(self):
        self.make_user("root", "root@example.org", is_staff=True, is_superuser=True)
        page = self.client.get(f"{reverse('admin-login')}?next={reverse('admin:index')}")
        self.assertContains(page, "Connexion")
        for _ in range(2):
            self.assertEqual(self.client.post(reverse("admin-login"), {"username": "root", "password": "faux-faux-faux"}).status_code, 200)
        self.assertEqual(self.client.post(reverse("admin-login"), {"username": "root", "password": GOOD}).status_code, 429)
        # le compteur est commun avec la page de connexion de l'application
        self.assertEqual(self.log_in(username="root").status_code, 429)

    def test_the_admin_still_works_for_a_staff_account_and_never_loops_for_others(self):
        self.make_user("root", "root@example.org", is_staff=True, is_superuser=True)
        response = self.client.post(f"{reverse('admin-login')}?next={reverse('admin:index')}", {"username": "root", "password": GOOD})
        self.assertRedirects(response, reverse("admin:index"), fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse("admin:index")).status_code, 200)
        simple = Client()
        self.make_user("simple", "simple@example.org")
        simple.post("/accounts/login/", {"username": "simple", "password": GOOD})
        self.assertEqual(simple.get(f"{reverse('admin-login')}?next={reverse('admin:index')}").status_code, 200, "pas de boucle de redirections")
        self.assertEqual(simple.get(reverse("admin:index")).status_code, 302)

    def test_an_expired_form_is_shown_again_with_an_explanation_not_a_raw_error_page(self):
        strict = Client(enforce_csrf_checks=True)
        response = strict.post("/accounts/login/", {"username": "alice", "password": GOOD})
        self.assertRedirects(response, "/accounts/login/", fetch_redirect_response=False)
        self.assertContains(strict.get("/accounts/login/"), "Le formulaire a expiré")
