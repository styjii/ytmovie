"""Non-régression de core/ytmovie.py : la CLI doit se comporter comme avant le refactoring."""

import copy
import tempfile
from pathlib import Path
from unittest import TestCase, mock

import yt_dlp

from core import ytmovie
from downloader.tests.fixtures import make_info


class FormatSelectorTests(TestCase):
    def test_default_selector_is_the_historical_cli_selector(self):
        expected = (
            "bv*[height<=720][ext=mp4][vcodec^=avc1]+ba[language^=fr][ext=m4a][acodec^=mp4a]/"
            "bv*[height<=720][ext=mp4][vcodec^=avc1]+ba[ext=m4a][acodec^=mp4a]/"
            "bv*[height<=720][ext=mp4][vcodec^=avc1]+ba/"
            "bv*[height<=720][vcodec^=avc1]+ba/"
            "b[height<=720][ext=mp4][vcodec^=avc1]/"
            "bv*[height<=?720]+ba/"
            "b[height<=?720]"
        )
        self.assertEqual(ytmovie.format_selector("720", "fr"), expected)

    def test_selector_without_language_has_no_language_clause(self):
        self.assertNotIn("language", ytmovie.format_selector("480", None))

    def _pick(self, selector, info=None):
        ydl = yt_dlp.YoutubeDL({"format": selector, "quiet": True, "no_warnings": True})
        result = ydl.process_video_result(copy.deepcopy(info or make_info()), download=False)
        return result["requested_formats"]

    def test_each_profile_selects_its_own_codec_and_language(self):
        expectations = {"mp4": ("avc1", "mp4a"), "webm": ("vp09", "opus"), "mkv": ("av01", "opus")}
        for key, (vcodec, acodec) in expectations.items():
            video, audio = self._pick(ytmovie.format_selector(720, "fr-FR", key))
            self.assertTrue(video["vcodec"].startswith(vcodec), key)
            self.assertTrue(audio["acodec"].startswith(acodec), key)
            self.assertEqual(audio["language"], "fr-FR", key)
            self.assertEqual(video["height"], 720, key)

    def test_auto_profile_honours_audio_language(self):
        _video, audio = self._pick(ytmovie.format_selector(720, "fr-FR", "auto"))
        self.assertEqual(audio["language"], "fr-FR")

    def test_cap_is_never_exceeded_when_a_lower_format_exists(self):
        video, _audio = self._pick(ytmovie.format_selector(500, None, "mp4"))
        self.assertEqual(video["height"], 480)


class CommandTests(TestCase):
    def test_download_arguments_match_the_historical_command(self):
        out = Path("/tmp/dl")
        cmd = ytmovie.download_arguments("https://youtu.be/x", out, "720", "fr", [], newline=True)
        self.assertEqual(
            cmd,
            [
                "--no-playlist", "--windows-filenames", "-f", ytmovie.format_selector("720", "fr"),
                "--merge-output-format", "mp4", "-o", str(out / "%(title)s [%(id)s].%(ext)s"),
                "--sleep-requests", "2", "--sleep-subtitles", "5", "--retries", "10",
                "--fragment-retries", "10", "--newline", "https://youtu.be/x",
            ],
        )

    def test_auto_profile_does_not_force_a_container(self):
        cmd = ytmovie.download_arguments("u", Path("/tmp"), 480, None, [], profile="auto")
        self.assertNotIn("--merge-output-format", cmd)

    def test_subtitle_arguments(self):
        self.assertEqual(ytmovie.build_subtitle_args([], []), [])
        self.assertEqual(
            ytmovie.build_subtitle_args(["fr"], []),
            ["--sub-langs", "fr", "--convert-subs", "srt", "--write-subs"],
        )
        self.assertEqual(
            ytmovie.build_subtitle_args(["fr"], ["fr", "en"]),
            ["--sub-langs", "fr,en", "--convert-subs", "srt", "--write-subs", "--write-auto-subs"],
        )

    def test_languages_put_french_first_and_skip_live_chat(self):
        manual, auto = ytmovie.subtitle_languages(make_info())
        self.assertEqual(manual, ["fr", "en"])
        self.assertEqual(auto[0], "fr")
        self.assertNotIn("live_chat", manual)
        self.assertEqual(ytmovie.audio_languages(make_info()), ["fr-FR", "en-US"])

    def test_arguments_are_understood_by_yt_dlp(self):
        args = ytmovie.download_arguments(
            "https://youtu.be/x", Path("/tmp/dl"), 720, "fr-FR",
            ytmovie.build_subtitle_args(["fr"], ["en"]),
        )
        opts = yt_dlp.parse_options(["--ignore-config", *args]).ydl_opts
        self.assertTrue(opts["noplaylist"])
        self.assertTrue(opts["writesubtitles"])
        self.assertTrue(opts["writeautomaticsub"])
        self.assertEqual(opts["subtitleslangs"], ["fr", "en"])
        self.assertEqual(opts["merge_output_format"], "mp4")


class EnvironmentTests(TestCase):
    def test_destination_error_is_an_exception_not_a_system_exit(self):
        with tempfile.NamedTemporaryFile() as f:  # un fichier à la place d'un dossier
            with self.assertRaises(ytmovie.YTMovieError):
                ytmovie.check_destination(Path(f.name) / "sous-dossier")

    def test_missing_cookies_file_is_reported(self):
        with self.assertRaises(ytmovie.YTMovieError):
            ytmovie.common_args(cookies="/chemin/inexistant/cookies.txt", warn_no_js=False)

    def test_cookies_from_browser_takes_precedence(self):
        args = ytmovie.common_args(cookies_from_browser="firefox", cookies="/nope", warn_no_js=False)
        self.assertIn("--cookies-from-browser", args)
        self.assertNotIn("--cookies", args)

    def test_js_runtime_detection(self):
        with mock.patch("shutil.which", side_effect=lambda n: "/bin/node" if n == "node" else None):
            self.assertEqual(ytmovie.find_js_runtime(), ("node", "/bin/node"))
            self.assertEqual(ytmovie.js_runtime_args(warn=False), ["--js-runtimes", "node:/bin/node"])
        with mock.patch("shutil.which", return_value=None):
            self.assertIsNone(ytmovie.find_js_runtime())
            self.assertEqual(ytmovie.js_runtime_args(warn=False), [])

    def test_download_dir_follows_ytmovie_dir(self):
        with mock.patch.dict("os.environ", {"YTMOVIE_DIR": "~/Cours"}):
            self.assertEqual(ytmovie.default_download_dir(), Path("~/Cours").expanduser())
