"""Garanties de sécurité de la couche DRF."""

import uuid

from django.core.cache import cache
from django.test import Client, TestCase, override_settings
from django.urls import URLPattern, get_resolver

from downloader.api.base import BaseAPIView
from downloader.api.permissions import IsCookieAdmin

from .helpers import login


def api_routes():
    patterns = get_resolver("downloader.urls").url_patterns
    return [p for p in patterns if isinstance(p, URLPattern) and str(p.pattern).startswith("api/")]


def path_of(pattern) -> str:
    route = str(pattern.pattern)
    for name in ("job_id", "item_id", "token_id"):
        route = route.replace(f"<uuid:{name}>", str(uuid.uuid4()))
    return "/" + route.replace("<int:index>", "0")


class ApiSecurityTests(TestCase):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    def test_every_api_route_is_a_protected_drf_view(self):
        self.assertTrue(api_routes())
        for pattern in api_routes():
            view = getattr(pattern.callback, "view_class", None)
            with self.subTest(route=str(pattern.pattern)):
                self.assertTrue(view and issubclass(view, BaseAPIView))
                self.assertTrue(view.permission_classes)
                if "cookies" in str(pattern.pattern) and "agent" not in str(pattern.pattern):
                    self.assertIn(IsCookieAdmin, view.permission_classes)

    def test_anonymous_requests_are_refused_on_every_route(self):
        for pattern in api_routes():
            view = pattern.callback.view_class
            method = next(m for m in view.http_method_names if hasattr(view, m))
            response = getattr(Client(), method)(path_of(pattern))
            with self.subTest(route=str(pattern.pattern)):
                # l'import par jeton refuse le HTTP distant ou l'absence de jeton
                self.assertEqual(response.status_code, 401)

    def test_bodies_must_be_declared_as_json(self):
        login(self.client)
        response = self.client.post("/api/analyze/", data='{"url": "x"}', content_type="text/plain")
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (415, "unsupported_media_type"))

    def test_no_browsable_api(self):
        login(self.client)
        response = self.client.get("/api/platforms/?format=api", HTTP_ACCEPT="text/html")
        self.assertEqual(response["Content-Type"], "application/json")

    @override_settings(YTMOVIE_ANALYZE_MAX_PER_MINUTE=2)
    def test_analyses_are_rate_limited_per_account(self):
        def analyze(client):
            # URL acceptée, analyse simulée en échec : seul le compteur nous intéresse.
            return client.post("/api/analyze/", data='{"url": "https://youtu.be/dQw4w9WgXcQ"}',
                               content_type="application/json")

        from unittest import mock

        from downloader.errors import AppError
        from downloader.services import analysis

        alice, bob = Client(), Client()
        login(alice)
        login(bob, "bob")
        with mock.patch.object(analysis, "extract_video_info", side_effect=AppError("private", "x", 403)):
            self.assertEqual([analyze(alice).status_code for _ in range(3)], [403, 403, 429])
            limited = analyze(alice)
            self.assertEqual(limited.json()["error"]["code"], "too_many_requests")
            self.assertIn("Retry-After", limited.headers)
            self.assertEqual(analyze(bob).status_code, 403)
