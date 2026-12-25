"""Parcours dans un vrai navigateur (Playwright). Désactivés par défaut (YTMOVIE_E2E=1 pour les lancer) : sous proot, Chromium peut bloquer
indéfiniment au lieu de signaler une erreur.

yt-dlp et le lancement du téléchargement sont simulés : le téléchargement réel est couvert par
`test_runner.py`."""

import os
import threading
from unittest import mock, skipUnless

from django.contrib.auth import get_user_model
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.test import tag

from downloader.models import DownloadJob
from downloader.services import analysis, runner

from .fixtures import make_info

try:
    from playwright.sync_api import Error as PlaywrightError, expect, sync_playwright
except ImportError:
    sync_playwright = None


@tag("e2e")
@skipUnless(os.environ.get("YTMOVIE_E2E") == "1", "bout en bout désactivé : définir YTMOVIE_E2E=1")
@skipUnless(sync_playwright, "Playwright n'est pas installé")
class BrowserTests(StaticLiveServerTestCase):
    @classmethod
    def setUpClass(cls):
        # Playwright garde une boucle asyncio dans ce fil : Django refuserait sinon l'ORM.
        environment = mock.patch.dict(os.environ, {"DJANGO_ALLOW_ASYNC_UNSAFE": "true"})
        environment.start()
        cls.addClassCleanup(environment.stop)
        super().setUpClass()
        playwright = sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        try:
            cls.browser = playwright.chromium.launch()
        except PlaywrightError as exc:
            raise cls.skipException(f"Chromium indisponible : {exc}")
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        for patcher in (
            mock.patch.object(analysis, "extract_video_info", side_effect=lambda url: make_info()),
            mock.patch.object(runner, "_launch",
                              side_effect=lambda job: runner._active.__setitem__(str(job.id), threading.Event())),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(runner._active.clear)
        get_user_model().objects.create_user("alice", "alice@example.org", "mot-de-passe-de-test-42")
        context = self.browser.new_context(base_url=self.live_server_url)
        self.addCleanup(context.close)
        context.route(lambda url: not url.startswith(self.live_server_url), lambda route: route.abort())
        self.page = context.new_page()
        self.errors = []
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))

    def log_in(self):
        self.page.goto("/")
        self.page.fill("input[name=username]", "alice")
        self.page.fill("input[name=password]", "mot-de-passe-de-test-42")
        self.page.click("button[type=submit]")
        expect(self.page.locator("#url")).to_be_visible()

    def analyze(self):
        self.page.fill("#url", "https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        self.page.click("#analyze-btn")
        expect(self.page.locator("#review-btn")).to_be_visible()

    def test_log_in_analyse_confirm_and_start_a_download(self):
        self.log_in()
        self.analyze()
        self.page.click("#review-btn")
        self.assertFalse(DownloadJob.objects.exists(), "rien avant la confirmation")
        with self.page.expect_response(lambda r: r.url.endswith("/api/downloads/") and r.request.method == "POST"):
            self.page.click("#confirm-ok")
        self.assertEqual(DownloadJob.objects.count(), 1)
        self.assertEqual(self.errors, [])

    def test_add_to_the_waiting_list_and_browse_the_pages(self):
        self.log_in()
        self.analyze()
        with self.page.expect_response(lambda r: r.url.endswith("/api/waitlist/") and r.request.method == "POST"):
            self.page.click("#waitlist-btn")
        self.page.goto("/waitlist/")
        expect(self.page.get_by_text(make_info()["title"]).first).to_be_visible()
        self.page.goto("/settings/cookies/")
        self.page.wait_for_load_state("networkidle")
        self.assertEqual(self.errors, [])

    def test_only_the_clicked_add_button_shows_loading(self):
        self.log_in()
        self.page.goto("/waitlist/")
        for clicked, other, path in (("#wl-quick-btn", "#wl-add-btn", "/api/waitlist/"),
                                     ("#wl-add-btn", "#wl-quick-btn", "/api/analyze/")):
            held = []

            def hold(route):
                if route.request.method == "POST":
                    held.append(route)  # la requête reste en attente : on observe le chargement
                else:
                    route.continue_()

            self.page.route(f"**{path}", hold)
            self.page.fill("#wl-url", "https://www.youtube.com/watch?v=dQw4w9WgXcQ")
            with self.page.expect_request(lambda r: r.url.endswith(path) and r.method == "POST"):
                self.page.click(clicked)
            expect(self.page.locator(clicked)).to_have_attribute("aria-busy", "true")
            expect(self.page.locator(other)).not_to_have_attribute("aria-busy", "true")
            expect(self.page.locator(other)).to_be_enabled()
            self.page.click(other)  # ignoré : pas de second ajout en parallèle
            expect(self.page.locator(other)).not_to_have_attribute("aria-busy", "true")
            self.assertEqual(len(held), 1)
            held[0].continue_()
            expect(self.page.locator(clicked)).to_be_enabled()
            self.page.unroute(f"**{path}")
        self.assertEqual(self.errors, [])

    def test_an_unsupported_address_shows_an_error(self):
        self.log_in()
        self.page.fill("#url", "https://example.org/video")
        self.page.click("#analyze-btn")
        expect(self.page.locator("#url-error")).to_be_visible()
        self.assertEqual(self.errors, [])
