"""Gestion des cookies : validation, chiffrement, détection, sélection de source, API protégée."""

import io
import json
import logging
import os
import shutil
import subprocess
import tempfile
from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest import mock, skipUnless

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from downloader.errors import AppError, classify_error
from downloader.models import CookieAgentToken, CookieSettings, DownloadJob
from downloader.services import browsers, cookie_file, cookie_store, cookies, runner
from downloader.services.options import DownloadOptions

from .helpers import LocalMediaServer

SECRET = "SUPERSECRETVALUE123"
FAR = 4102444800  # 2100
VALID = (
    "# Netscape HTTP Cookie File\n"
    f".youtube.com\tTRUE\t/\tTRUE\t{FAR}\tSID\t{SECRET}\n"
    f"#HttpOnly_.youtube.com\tTRUE\t/\tTRUE\t{FAR}\t__Secure-1PSID\t{SECRET}b\n"
    ".example.org\tTRUE\t/\tFALSE\t0\ttracker\tother\n"
)


def raw(text=VALID):
    return text.encode("utf-8")


class IsolatedMixin(TestCase):
    """Dossier de données, cache et base propres à chaque test."""

    def setUp(self):
        super().setUp()
        self.data = tempfile.TemporaryDirectory()
        self.addCleanup(self.data.cleanup)
        patch = override_settings(YTMOVIE_DATA_DIR=Path(self.data.name), YTMOVIE_COOKIES_KEY="")
        patch.enable()
        self.addCleanup(patch.disable)
        cache.clear()
        browsers._cache.update(at=0.0, value=None)


# ----------------------------------------------------------------------------- fichier cookies.txt
class CookieFileTests(TestCase):
    def test_valid_file_is_normalised_and_minimised(self):
        result = cookie_file.validate(VALID)
        self.assertEqual((result.analysis.cookies, result.analysis.dropped), (2, 1))
        self.assertTrue(result.analysis.has_login)
        self.assertNotIn("example.org", result.text)
        self.assertTrue(result.text.startswith("# Netscape HTTP Cookie File"))
        self.assertNotIn(SECRET, json.dumps(result.analysis.public()))

    def test_invalid_files_are_rejected_without_echoing_content(self):
        cases = {
            "": "empty", "   \n": "empty", "# juste un commentaire\n": "empty", '[{"name": "SID"}]': "format",
            f"pas un cookie {SECRET}\n": "format",
            f".youtube.com\tMAYBE\t/\tTRUE\t0\tSID\t{SECRET}\n": "format",
            ".example.org\tTRUE\t/\tFALSE\t0\ta\tb\n": "no_youtube",
            f".youtube.com\tTRUE\t/\tTRUE\t1000\tSID\t{SECRET}\n": "expired",
        }
        for text, code in cases.items():
            with self.assertRaises(cookie_file.CookieFileError, msg=text) as ctx:
                cookie_file.validate(text)
            self.assertEqual(ctx.exception.code, code, text)
            self.assertNotIn(SECRET, ctx.exception.message)

    def test_binary_non_utf8_and_oversized_are_rejected(self):
        for blob, code in ((b"\x00\x01\x02", "format"), (b"\xff\xfe\xfa", "encoding"), (b"x" * 600, "too_large")):
            with self.assertRaises(cookie_file.CookieFileError) as ctx:
                cookie_file.validate_bytes(blob, 500)
            self.assertEqual(ctx.exception.code, code)

    def test_logged_out_file_is_accepted_with_a_warning_not_a_claim_of_validity(self):
        result = cookie_file.validate(f".youtube.com\tTRUE\t/\tTRUE\t{FAR}\tVISITOR_INFO1_LIVE\tv\n")
        self.assertFalse(result.analysis.has_login)
        self.assertTrue(any("non connecté" in w for w in result.analysis.warnings))


# ----------------------------------------------------------------------------- stockage chiffré
class CookieStoreTests(IsolatedMixin, TestCase):
    def test_round_trip_and_nothing_in_clear_on_disk(self):
        cookie_store.save(VALID)
        self.assertEqual(cookie_store.load(), VALID)
        for path in Path(self.data.name).rglob("*"):
            if path.is_file():
                self.assertNotIn(SECRET.encode(), path.read_bytes(), path)
        if os.name != "nt":
            self.assertEqual(cookie_store.store_path().stat().st_mode & 0o777, 0o600)
            self.assertEqual((Path(self.data.name) / "cookies.key").stat().st_mode & 0o777, 0o600)

    def test_wrong_key_and_tampering_are_detected(self):
        cookie_store.save(VALID)
        with override_settings(YTMOVIE_COOKIES_KEY="A" * 43):
            with self.assertRaises(cookie_store.CookieStoreError) as ctx:
                cookie_store.load()
        self.assertEqual(ctx.exception.code, "wrong_key")
        blob = bytearray(cookie_store.store_path().read_bytes())
        blob[-1] ^= 1
        cookie_store.store_path().write_bytes(bytes(blob))
        with self.assertRaises(cookie_store.CookieStoreError):
            cookie_store.load()

    def test_invalid_configured_key_is_refused_not_ignored(self):
        with override_settings(YTMOVIE_COOKIES_KEY="trop-court"):
            with self.assertRaises(cookie_store.CookieStoreError) as ctx:
                cookie_store.save(VALID)
        self.assertEqual(ctx.exception.code, "bad_key")

    def test_secure_delete_removes_the_file(self):
        cookie_store.save(VALID)
        self.assertTrue(cookie_store.delete())
        self.assertFalse(cookie_store.exists())
        self.assertFalse(cookie_store.delete())

    def test_plaintext_copy_is_private_and_destroyed(self):
        cookie_store.save(VALID)
        with cookie_store.plaintext_copy() as (path, original):
            self.assertEqual(path.read_text(), VALID)
            self.assertEqual(original, VALID)
            if os.name != "nt":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertFalse(path.exists())
        self.assertFalse(path.parent.exists())

    def test_plaintext_copy_is_destroyed_even_on_error(self):
        cookie_store.save(VALID)
        with self.assertRaises(RuntimeError), cookie_store.plaintext_copy() as (path, _):
            raise RuntimeError("boum")
        self.assertFalse(path.exists())


# ----------------------------------------------------------------------------- environnement et navigateurs
class EnvironmentTests(TestCase):
    def test_forced_mode(self):
        for mode in ("local", "remote"):
            with override_settings(YTMOVIE_MODE=mode):
                self.assertEqual(browsers.environment()["mode"], mode)

    def test_ssh_container_and_headless_are_remote(self):
        with override_settings(YTMOVIE_MODE="auto"), mock.patch.dict(os.environ, {"SSH_CONNECTION": "1 2 3 4"}):
            self.assertEqual(browsers.environment()["mode"], "remote")
        with override_settings(YTMOVIE_MODE="auto"), mock.patch.dict(os.environ, {"DISPLAY": ":0"}, clear=True), \
                mock.patch("os.path.exists", return_value=False), mock.patch("sys.platform", "linux"):
            self.assertEqual(browsers.environment()["mode"], "local")
        with override_settings(YTMOVIE_MODE="auto"), mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch("os.path.exists", return_value=False), mock.patch("sys.platform", "linux"):
            self.assertEqual(browsers.environment()["mode"], "remote")

    def test_request_locality_ignores_forwarded_headers(self):
        request = mock.Mock(META={"REMOTE_ADDR": "192.168.1.5", "HTTP_X_FORWARDED_FOR": "127.0.0.1"})
        self.assertFalse(browsers.request_is_local(request))
        self.assertTrue(browsers.request_is_local(mock.Mock(META={"REMOTE_ADDR": "::1"})))


class DetectionTests(IsolatedMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.home = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.home, True)
        ff = self.home / ".mozilla/firefox/abc.default-release"
        ff.mkdir(parents=True)
        (ff / "cookies.sqlite").write_bytes(b"x")
        (ff.parent / "profiles.ini").write_text("[Profile0]\nName=perso\nPath=abc.default-release\nDefault=1\n")
        chrome = self.home / ".config/google-chrome"
        (chrome / "Default/Network").mkdir(parents=True)
        (chrome / "Default/Network/Cookies").write_bytes(b"x")
        (chrome / "Local State").write_text(json.dumps({"profile": {"info_cache": {"Default": {"name": "Travail"}}}}))
        patch = mock.patch.dict(os.environ, {"HOME": str(self.home), "XDG_CONFIG_HOME": str(self.home / ".config")})
        patch.start()
        self.addCleanup(patch.stop)

    @skipUnless(os.name == "posix", "chemins Linux")
    def test_profiles_are_found_with_display_names_and_no_cookie_is_read(self):
        found = {b.key: b for b in browsers.detect(refresh=True) if b.installed}
        self.assertEqual(set(found), {"firefox", "chrome"})
        self.assertEqual(found["firefox"].profiles[0].name, "perso")
        self.assertTrue(found["firefox"].profiles[0].default)
        self.assertEqual(found["chrome"].profiles[0].name, "Travail")
        self.assertEqual([k for k, _ in browsers.auto_candidates()], ["firefox", "chrome"])
        self.assertNotIn(str(self.home), json.dumps([b.public() for b in found.values()]))  # pas de chemin exposé

    @skipUnless(os.name == "posix" and os.geteuid() != 0, "droits de fichiers POSIX")
    def test_unreadable_database_is_reported_not_assumed(self):
        db = self.home / ".mozilla/firefox/abc.default-release/cookies.sqlite"
        os.chmod(db, 0)
        firefox = next(b for b in browsers.detect(refresh=True) if b.key == "firefox")
        self.assertFalse(firefox.usable)
        self.assertIn("illisible", firefox.profiles[0].notes[0])

    def test_unknown_internal_failure_does_not_break_detection(self):
        with mock.patch.object(browsers, "_firefox", side_effect=AttributeError("api interne")):
            firefox = next(b for b in browsers.detect(refresh=True) if b.key == "firefox")
        self.assertIn("Détection impossible", firefox.error)


# ----------------------------------------------------------------------------- choix de la source
class SourceSelectionTests(IsolatedMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.detect = mock.patch.object(browsers, "auto_candidates", return_value=[
            ("firefox", browsers.Profile("p1", "perso", True, Path("/x/p1"), True)),
            ("chrome", browsers.Profile("Default", "Travail", True, Path("/x/c"), True))])
        self.detect.start()
        self.addCleanup(self.detect.stop)

    def kinds(self, **settings_):
        with override_settings(YTMOVIE_COOKIES_FILE=None, YTMOVIE_COOKIES_FROM_BROWSER="", **settings_):
            return [c.kind for c in cookies.resolve_candidates()]

    def test_remote_mode_never_guesses_a_browser(self):
        self.assertEqual(self.kinds(YTMOVIE_MODE="remote"), ["none"])

    def test_local_mode_order_detect_then_imported_then_none(self):
        cookies.import_cookies(raw(), "test")
        CookieSettings.objects.update(mode="auto")
        self.assertEqual(self.kinds(YTMOVIE_MODE="local"), ["auto_browser", "auto_browser", "imported", "none"])

    def test_env_file_wins_over_everything_then_env_browser(self):
        with override_settings(YTMOVIE_MODE="local", YTMOVIE_COOKIES_FILE=Path("/tmp/c.txt"), YTMOVIE_COOKIES_FROM_BROWSER=""):
            first = cookies.resolve_candidates()[0]
        self.assertEqual((first.kind, first.file_path), ("env_file", Path("/tmp/c.txt")))
        with override_settings(YTMOVIE_MODE="local", YTMOVIE_COOKIES_FILE=None, YTMOVIE_COOKIES_FROM_BROWSER="firefox:perso"):
            first = cookies.resolve_candidates()[0]
        self.assertEqual((first.kind, first.browser_spec), ("env_browser", "firefox:perso"))

    def test_explicit_choices_override_env_and_detection(self):
        cookies.import_cookies(raw(), "test")  # passe en mode « file »
        with override_settings(YTMOVIE_MODE="local", YTMOVIE_COOKIES_FILE=Path("/tmp/c.txt")):
            self.assertEqual([c.kind for c in cookies.resolve_candidates()], ["imported"])
        cookies.configure("none")
        self.assertEqual(self.kinds(YTMOVIE_MODE="local"), ["none"])

    def test_missing_imported_file_is_an_error_not_a_silent_fallback(self):
        cookies.import_cookies(raw(), "test")
        cookie_store.delete()
        with self.assertRaises(AppError) as ctx:
            cookies.resolve_candidates()
        self.assertEqual(ctx.exception.code, "cookies_missing")

    def test_configure_validates_input(self):
        for args in (("nimporte",), ("browser", "netscape"), ("browser", "firefox", "../../etc"), ("file",)):
            with self.assertRaises(AppError, msg=args):
                cookies.configure(*args)
        with mock.patch.object(browsers, "find", return_value=(None, None)):  # indépendant des profils de la machine
            cookies.configure("browser", "firefox", "perso")
        self.assertEqual((CookieSettings.load().browser, CookieSettings.load().profile), ("firefox", "perso"))


class RunWithCookiesTests(IsolatedMixin, TestCase):
    def setUp(self):
        super().setUp()
        profile = lambda n: browsers.Profile(n, n, True, Path(f"/x/{n}"), True)  # noqa: E731
        patch = mock.patch.object(browsers, "auto_candidates", return_value=[("firefox", profile("a")), ("chrome", profile("b"))])
        patch.start()
        self.addCleanup(patch.stop)
        local = override_settings(YTMOVIE_MODE="local", YTMOVIE_COOKIES_FILE=None, YTMOVIE_COOKIES_FROM_BROWSER="")
        local.enable()
        self.addCleanup(local.disable)

    def test_unreadable_detected_browsers_fall_back_then_succeed_without_cookies(self):
        tried, notes = [], []

        def action(source):
            tried.append(source.kind)
            if source.kind == "auto_browser":
                raise RuntimeError("could not copy Chrome cookie database")
            return "ok"

        self.assertEqual(cookies.run_with_cookies(action, notes), "ok")
        self.assertEqual(tried, ["auto_browser", "auto_browser", "none"])  # borné : jamais de boucle
        self.assertEqual(len(notes), 2)  # et rien n'est passé sous silence
        self.assertTrue(all("verrouillée" in n for n in notes))

    def test_non_cookie_errors_are_not_retried_with_other_sources(self):
        tried = []

        def action(source):
            tried.append(source.kind)
            raise RuntimeError("Sign in to confirm you're not a bot")

        with self.assertRaises(RuntimeError):
            cookies.run_with_cookies(action)
        self.assertEqual(tried, ["auto_browser"])
        self.assertEqual(CookieSettings.load().last_error["code"], "bot_check")

    def test_configured_sources_are_never_skipped(self):
        with mock.patch.object(browsers, "find", return_value=(None, None)):
            cookies.configure("browser", "firefox", "perso")
        tried = []

        def action(source):
            tried.append(source.kind)
            raise RuntimeError("Failed to decrypt with DPAPI")

        with self.assertRaises(RuntimeError):
            cookies.run_with_cookies(action)
        self.assertEqual(tried, ["browser"])


# ----------------------------------------------------------------------------- messages d'erreur
class ErrorMessageTests(IsolatedMixin, TestCase):
    def test_cookie_loading_errors_are_actionable(self):
        cases = {
            "could not find firefox cookies database in /home/x": "cookies_browser_not_found",
            "Could not copy Chrome cookie database. See https://github.com/yt-dlp/yt-dlp/issues/7271": "cookies_browser_locked",
            "Failed to decrypt with DPAPI": "cookies_decrypt",
            "unsupported browser specified for cookies: foo": "cookies_browser_unsupported",
            "foo.txt does not look like a Netscape format cookies file": "cookies_file_invalid",
        }
        for text, code in cases.items():
            error = classify_error(text)
            self.assertEqual(error.code, code, text)
            self.assertGreater(len(error.message), 60)

    def test_auth_failure_message_follows_the_active_source(self):
        none = classify_error("Sign in to confirm you're not a bot")
        self.assertIn("Configurez des cookies", none.message)
        cookies.import_cookies(raw(), "test")
        used = classify_error("Sign in to confirm you're not a bot")
        self.assertIn("expirés", used.message)
        self.assertIn("importé", used.message)
        self.assertEqual(classify_error("Sign in to view this").code, "login_required")


# ----------------------------------------------------------------------------- API
@override_settings(YTMOVIE_MODE="remote")
class CookieApiTests(IsolatedMixin, TestCase):
    def setUp(self):
        super().setUp()
        User = get_user_model()
        self.admin = User.objects.create_superuser("root", "r@x.fr", "pw")
        self.client = Client(enforce_csrf_checks=False)
        self.client.force_login(self.admin)
        self.logs = []
        handler = logging.Handler()
        handler.emit = lambda record: self.logs.append(record.getMessage())
        logging.getLogger().addHandler(handler)
        self.addCleanup(logging.getLogger().removeHandler, handler)

    def upload(self, content=VALID, client=None, **extra):
        return (client or self.client).post("/api/cookies/import/", {"file": _file(content)}, **extra)

    def test_anonymous_and_unprivileged_users_are_refused(self):
        anon = Client()
        for method, path in (("get", "/api/cookies/"), ("get", "/api/cookies/browsers/"), ("post", "/api/cookies/import/"),
                             ("post", "/api/cookies/tokens/"), ("post", "/api/cookies/config/"), ("post", "/api/cookies/check/")):
            response = getattr(anon, method)(path)
            self.assertEqual((response.status_code, response.json()["error"]["code"]), (401, "auth_required"), path)
        staff = get_user_model().objects.create_user("simple", password="pw", is_staff=True)
        client = Client()
        client.force_login(staff)
        self.assertEqual(client.get("/api/cookies/").json()["error"]["code"], "forbidden")
        self.assertEqual(client.get("/settings/cookies/").status_code, 403)
        self.assertEqual(client.get("/settings/cookies/extension.zip").status_code, 403)
        from django.contrib.auth.models import Permission
        staff.user_permissions.add(Permission.objects.get(codename="manage_cookies"))
        client = Client()
        client.force_login(staff)
        self.assertEqual(client.get("/api/cookies/").status_code, 200)

    def test_page_redirects_anonymous_users_to_the_login_page(self):
        response = Client().get("/settings/cookies/")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response["Location"].startswith("/accounts/login/?next=/settings/cookies/"))
        self.assertEqual(self.client.get("/settings/cookies/").status_code, 200)

    def test_csrf_is_enforced(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        response = client.post("/api/cookies/import/", {"file": _file(VALID)})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(client.post("/api/cookies/config/", data="{}", content_type="application/json").status_code, 403)

    def test_import_stores_encrypted_activates_and_never_leaks_a_value(self):
        response = self.upload()
        self.assertEqual(response.status_code, 201, response.content)
        body = response.content.decode()
        self.assertNotIn(SECRET, body)
        self.assertEqual(response.json()["overview"]["mode"], "file")
        self.assertEqual(response.json()["overview"]["active"]["kind"], "imported")
        for path in ("/api/cookies/", "/api/cookies/browsers/"):
            self.assertNotIn(SECRET, self.client.get(path).content.decode())
        self.assertNotIn(SECRET, "\n".join(self.logs))
        self.assertTrue(cookie_store.exists())

    def test_json_import_and_replacement(self):
        r = self.client.post("/api/cookies/import/", data=json.dumps({"cookies": VALID}), content_type="application/json")
        self.assertEqual(r.status_code, 201)
        newer = VALID.replace("SID", "HSID")
        self.assertEqual(self.upload(newer).status_code, 201)
        self.assertIn("HSID", cookie_store.load() or "")

    def test_invalid_uploads_are_rejected_and_save_nothing(self):
        for content, code in (("", "cookies_file_empty"), ("n'importe quoi", "cookies_file_format"),
                              (".example.org\tTRUE\t/\tFALSE\t0\ta\tb\n", "cookies_file_no_youtube")):
            response = self.upload(content)
            self.assertEqual((response.status_code, response.json()["error"]["code"]), (400, code), content)
        self.assertFalse(cookie_store.exists())
        self.assertEqual(self.client.post("/api/cookies/import/", {}).json()["error"]["code"], "no_file")

    def test_upload_size_limit(self):
        with override_settings(YTMOVIE_COOKIES_MAX_BYTES=1000):
            response = self.upload(VALID + "# " + "x" * 20000)
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (413, "payload_too_large"))
        self.assertFalse(cookie_store.exists())

    def test_insecure_remote_transport_is_refused_unless_allowed(self):
        response = self.upload(REMOTE_ADDR="192.168.1.20")
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (403, "insecure_transport"))
        self.assertFalse(cookie_store.exists())
        with override_settings(YTMOVIE_ALLOW_INSECURE_COOKIES=True):
            self.assertEqual(self.upload(REMOTE_ADDR="192.168.1.20").status_code, 201)
        cookie_store.delete()
        self.assertEqual(self.upload(REMOTE_ADDR="192.168.1.20", secure=True).status_code, 201)

    def test_delete_is_complete_and_falls_back_to_auto(self):
        self.upload()
        response = self.client.delete("/api/cookies/import/")
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()["deleted"])
        self.assertFalse(cookie_store.exists())
        config = CookieSettings.load()
        self.assertEqual((config.mode, config.imported_summary, config.imported_at), ("auto", {}, None))

    def test_config_endpoint(self):
        post = lambda body: self.client.post("/api/cookies/config/", data=json.dumps(body), content_type="application/json")  # noqa: E731
        self.assertEqual(post({"mode": "none"}).json()["mode"], "none")
        self.assertEqual(post({"mode": "bogus"}).json()["error"]["code"], "invalid_cookie_mode")
        self.assertEqual(post({"mode": "browser", "browser": "x"}).json()["error"]["code"], "invalid_browser")
        self.assertEqual(post({"mode": "file"}).json()["error"]["code"], "cookies_missing")

    def test_check_reports_content_without_claiming_validity(self):
        self.upload()
        check = self.client.post("/api/cookies/check/", data="{}", content_type="application/json").json()["check"]
        self.assertEqual(check["status"], "unverified")
        self.assertIn("pas vérifiée", check["message"])
        self.assertTrue(check["content"]["has_login"])
        self.assertNotIn(SECRET, json.dumps(check))

    def test_live_check_interprets_youtube_answers(self):
        self.upload()
        for answer, status in ((True, "logged_in"), (False, "anonymous"), (None, "unverified")):
            with mock.patch.object(cookies, "_probe_login", return_value=answer):
                check = self.client.post("/api/cookies/check/", data='{"live": true}', content_type="application/json").json()["check"]
            self.assertEqual(check["status"], status)

    def test_live_check_network_error_is_reported(self):
        self.upload()
        with mock.patch.object(cookies, "_probe_login", side_effect=OSError("Network is unreachable")):
            check = self.client.post("/api/cookies/check/", data='{"live": true}', content_type="application/json").json()["check"]
        self.assertEqual(check["status"], "error")
        self.assertTrue(check["message"])

    def test_check_without_cookies(self):
        check = self.client.post("/api/cookies/check/", data="{}", content_type="application/json").json()["check"]
        self.assertEqual(check["status"], "no_cookies")


def _file(text):
    from django.core.files.uploadedfile import SimpleUploadedFile

    return SimpleUploadedFile("cookies.txt", raw(text), content_type="text/plain")


# ----------------------------------------------------------------------------- import par jeton
@override_settings(YTMOVIE_MODE="remote")
class AgentTokenTests(IsolatedMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.admin = get_user_model().objects.create_superuser("root", "r@x.fr", "pw")
        self.client = Client()
        self.client.force_login(self.admin)

    def make_token(self):
        response = self.client.post("/api/cookies/tokens/", data='{"label": "Firefox portable"}', content_type="application/json")
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["token"]

    def push(self, token, content=VALID, **extra):
        headers = {"HTTP_AUTHORIZATION": f"Bearer {token}"} if token is not None else {}
        return Client().post("/api/cookies/agent-import/", data=json.dumps({"cookies": content}),
                             content_type="application/json", **headers, **extra)

    def test_token_is_shown_once_and_only_its_hash_is_stored(self):
        token = self.make_token()
        row = CookieAgentToken.objects.get()
        self.assertNotIn(token, (row.token_hash, row.label))
        self.assertEqual(len(row.token_hash), 64)
        self.assertNotIn(token, json.dumps(self.client.get("/api/cookies/").json()))

    def test_import_with_a_valid_token_needs_no_session_and_no_csrf(self):
        token = self.make_token()
        response = Client(enforce_csrf_checks=True).post(
            "/api/cookies/agent-import/", data=json.dumps({"cookies": VALID}), content_type="application/json",
            HTTP_AUTHORIZATION=f"Bearer {token}")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertNotIn(SECRET, response.content.decode())
        self.assertEqual(CookieSettings.load().mode, "file")
        self.assertIsNotNone(CookieAgentToken.objects.get().last_used_at)

    def test_invalid_expired_missing_and_revoked_tokens_are_refused(self):
        token = self.make_token()
        for bad in (None, "", "ytm_faux", token + "x"):
            r = self.push(bad)
            self.assertEqual((r.status_code, r.json()["error"]["code"]), (401, "invalid_token"), bad)
        CookieAgentToken.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.push(token).status_code, 401)
        CookieAgentToken.objects.update(expires_at=timezone.now() + timedelta(days=1))
        self.assertEqual(self.push(token).status_code, 201)
        token_id = CookieAgentToken.objects.get().id
        self.assertEqual(self.client.delete(f"/api/cookies/tokens/{token_id}/").status_code, 200)
        self.assertEqual(self.push(token).status_code, 401)

    def test_token_cannot_be_used_on_admin_endpoints(self):
        token = self.make_token()
        r = Client().get("/api/cookies/", HTTP_AUTHORIZATION=f"Bearer {token}")
        self.assertEqual(r.status_code, 401)

    def test_repeated_failures_are_throttled(self):
        token = self.make_token()
        for _ in range(10):
            self.push("ytm_faux")
        r = self.push(token)  # même le bon jeton est bloqué pendant la fenêtre
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (429, "too_many_attempts"))

    def test_invalid_content_and_plain_http_are_refused(self):
        token = self.make_token()
        self.assertEqual(self.push(token, "rien").json()["error"]["code"], "cookies_file_format")
        r = self.push(token, REMOTE_ADDR="10.0.0.9")
        self.assertEqual(r.json()["error"]["code"], "insecure_transport")
        self.assertFalse(cookie_store.exists())

    def test_label_is_validated(self):
        r = self.client.post("/api/cookies/tokens/", data='{"label": "<script>"}', content_type="application/json")
        self.assertEqual(r.json()["error"]["code"], "invalid_label")

    def test_extension_download_contains_the_extension_only(self):
        import zipfile

        response = self.client.get("/settings/cookies/extension.zip")
        names = zipfile.ZipFile(io.BytesIO(response.content)).namelist()
        self.assertIn("ytmovie-cookies/manifest.json", names)
        self.assertTrue(all(n.startswith("ytmovie-cookies/") for n in names))
        manifest = json.loads(zipfile.ZipFile(io.BytesIO(response.content)).read("ytmovie-cookies/manifest.json"))
        self.assertEqual(manifest["manifest_version"], 3)
        self.assertIn("cookies", manifest["permissions"])


@skipUnless(shutil.which("node"), "Node.js absent")
class ExtensionScriptTests(TestCase):
    def test_netscape_export_and_https_rule_with_node(self):
        folder = Path(__file__).resolve().parent.parent / "extension"
        script = f"""
        import {{ toNetscape, checkServerUrl }} from {json.dumps((folder / 'netscape.js').as_uri())};
        const text = toNetscape([
          {{domain: ".youtube.com", path: "/", secure: true, httpOnly: true, expirationDate: 4102444800.7, name: "SID", value: "v"}},
          {{domain: "youtube.com", path: "/", secure: false, session: true, name: "A", value: "b"}},
          {{domain: ".youtube.com", path: "/", name: "bad", value: "x\\ty"}}]);
        const out = {{text}};
        for (const [u, ok] of [["https://srv:8100", true], ["http://localhost:8100", true], ["http://192.168.1.2:8100", false]]) {{
          try {{ checkServerUrl(u, false); out[u] = true; }} catch (e) {{ out[u] = false; }}
        }}
        out.insecureAllowed = checkServerUrl("http://192.168.1.2:8100", true);
        console.log(JSON.stringify(out));
        """
        result = subprocess.run(["node", "--input-type=module", "-e", script], capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(result.stdout)
        lines = data["text"].splitlines()
        self.assertEqual(lines[1], "#HttpOnly_.youtube.com\tTRUE\t/\tTRUE\t4102444800\tSID\tv")
        self.assertEqual(lines[2], "youtube.com\tFALSE\t/\tFALSE\t0\tA\tb")
        self.assertEqual(len(lines), 3)  # la ligne corrompue est écartée
        self.assertEqual((data["https://srv:8100"], data["http://localhost:8100"], data["http://192.168.1.2:8100"]), (True, True, False))
        cookie_file.validate(data["text"])  # le serveur accepte ce que l'extension produit


# ----------------------------------------------------------------------------- intégration yt-dlp
class ImportedCookiesDownloadTests(IsolatedMixin, TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.out = tempfile.TemporaryDirectory()
        self.addCleanup(self.out.cleanup)
        override = override_settings(YTMOVIE_DIR=Path(self.out.name), YTMOVIE_MODE="remote")
        override.enable()
        self.addCleanup(override.disable)
        self.addCleanup(runner._active.clear)

    def test_real_download_uses_the_imported_file_then_destroys_the_copy(self):
        cookies.import_cookies(raw(), "test")
        seen = []
        real = runner.build_ydl_opts

        def spy(args, source: Any = None):
            opts, logger = real(args, source)
            seen.append((source.kind, opts.get("cookiefile"), Path(opts["cookiefile"]).read_text()))
            return opts, logger

        options = DownloadOptions(profile="mp4", resolution="480", cap=480, audio_language=None)
        with LocalMediaServer() as server, mock.patch.object(runner, "build_ydl_opts", spy):
            job = DownloadJob.objects.create(video_id="dQw4w9WgXcQ", url=server.url(), title="t", options=options.to_json())
            result = runner.run_job(job.id)
        self.assertEqual(result.status, "done", result.error_message)
        kind, path, content = seen[0]
        self.assertEqual(kind, "imported")
        self.assertIn(SECRET, content)  # yt-dlp a bien lu les cookies
        self.assertFalse(Path(path).exists())  # et la copie en clair a disparu
        self.assertEqual(list((Path(self.data.name) / "tmp").iterdir()), [])
        self.assertNotIn(SECRET, json.dumps([result.error_message, result.error_detail, result.warnings]))

    def test_renewed_cookies_written_by_yt_dlp_are_kept_when_valid(self):
        cookies.import_cookies(raw(), "test")
        with cookie_store.plaintext_copy() as (path, original):
            path.write_text(original + f".youtube.com\tTRUE\t/\tTRUE\t{FAR}\tVISITOR_INFO1_LIVE\tnew\n")
            cookies._write_back(path, original)
        self.assertIn("VISITOR_INFO1_LIVE", cookie_store.load() or "")
        with cookie_store.plaintext_copy() as (path, original), self.assertLogs("ytmovie", "WARNING"):
            path.write_text("fichier corrompu par une panne")
            cookies._write_back(path, original)
        self.assertIn("VISITOR_INFO1_LIVE", cookie_store.load() or "")  # jamais écrasé par un fichier invalide

    def test_missing_env_file_still_reports_the_historical_config_error(self):
        with override_settings(YTMOVIE_COOKIES_FILE=Path("/nonexistent/cookies.txt"), YTMOVIE_COOKIES_FROM_BROWSER=""):
            with self.assertRaises(AppError) as ctx:
                cookies.run_with_cookies(lambda s: "x")
        self.assertEqual(ctx.exception.code, "config_error")


class YtDlpIntegrationTests(TestCase):
    def test_yt_dlp_internals_used_for_detection_still_exist(self):
        """Si une mise à jour de yt-dlp change ces fonctions internes, ce test le signale."""
        from yt_dlp.cookies import SUPPORTED_BROWSERS
        from yt_dlp.cookies import _firefox_browser_dirs  # pyright: ignore[reportAttributeAccessIssue]
        from yt_dlp.cookies import _get_chromium_based_browser_settings  # pyright: ignore[reportAttributeAccessIssue]
        # (aides internes de yt-dlp : c'est justement ce que ce test surveille)

        self.assertIn("firefox", SUPPORTED_BROWSERS)
        self.assertIsInstance(list(_firefox_browser_dirs()), list)
        self.assertIn("browser_dir", _get_chromium_based_browser_settings("chrome"))
        self.assertIn("chrome", browsers.supported_browsers())


class BrowserInspectionTests(TestCase):
    """La vérification d'un navigateur appelle yt-dlp avec une signature qui lui convient."""

    def inspect(self, spec):
        import inspect as pyinspect
        from yt_dlp.cookies import YoutubeDLCookieJar, extract_cookies_from_browser

        calls = []

        def fake(*args, **kwargs):
            pyinspect.signature(extract_cookies_from_browser).bind(*args, **kwargs)  # signature réelle de yt-dlp
            calls.append((args, kwargs))
            jar = YoutubeDLCookieJar()
            return jar

        with mock.patch("yt_dlp.cookies.extract_cookies_from_browser", fake):
            result = cookies._inspect(cookies.CookieSource("browser", "Test", browser_spec=spec))
        return result, calls

    def test_four_field_specification_does_not_break_the_call(self):
        # « navigateur+trousseau:profil::conteneur » : yt-dlp en tire un n-uplet à 4 éléments
        result, calls = self.inspect("firefox+gnomekeyring:default::mon-conteneur")
        self.assertEqual(calls[0][0], ("firefox", "default"))
        self.assertEqual(calls[0][1], {"keyring": "GNOMEKEYRING", "container": "mon-conteneur"})
        self.assertEqual(result["cookies"], 0)

    def test_plain_browser_name(self):
        _result, calls = self.inspect("firefox")
        self.assertEqual(calls[0][0], ("firefox", None))
