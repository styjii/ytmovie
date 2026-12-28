"""Configuration checks of `manage.py check`."""

import tempfile
from unittest import mock

from django.test import SimpleTestCase, override_settings

from downloader import checks


@mock.patch.object(checks, "find_js_runtime", return_value="node")
@mock.patch.object(checks, "ffmpeg_available", return_value=True)
class ConfigurationCheckTests(SimpleTestCase):
    def ids(self, **settings):
        with tempfile.TemporaryDirectory() as folder:
            values = {
                "YTMOVIE_DIR": folder,
                "YTMOVIE_DATA_DIR": folder,
                "YTMOVIE_COOKIES_FILE": "",
                "YTMOVIE_COOKIES_FROM_BROWSER": "",
                "YTMOVIE_MODE": "auto",
                "YTMOVIE_ALLOW_INSECURE_COOKIES": False,
                **settings,
            }
            with override_settings(**values):
                return {p.id for p in checks.check_ytmovie(None)}

    def test_sound_configuration_reports_nothing(self, *_):
        self.assertEqual(self.ids(), set())

    def test_missing_tools(self, ffmpeg, js):
        ffmpeg.return_value, js.return_value = False, None
        self.assertEqual(self.ids(), {"downloader.W001", "downloader.W002"})

    def test_each_bad_setting_has_its_own_identifier(self, *_):
        cases = [
            ({"YTMOVIE_COOKIES_FILE": "/absent"}, "downloader.W004"),
            ({"YTMOVIE_COOKIES_FILE": "/a", "YTMOVIE_COOKIES_FROM_BROWSER": "firefox"}, "downloader.E001"),
            ({"YTMOVIE_MODE": "autre"}, "downloader.E002"),
            ({"YTMOVIE_ALLOW_INSECURE_COOKIES": True}, "downloader.W006"),
            ({"YTMOVIE_DIR": __file__}, "downloader.W003"),
        ]
        for settings, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(self.ids(**settings), {expected})
