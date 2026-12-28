"""Non-regression of `core/`: the CLI must behave as before the refactoring."""

import copy
import tempfile
from pathlib import Path
from unittest import TestCase, mock

from typing import Any, cast

import yt_dlp

from core import command, filenames, formats, tools
from core.command import DownloadCommand
from core.errors import FilenameError, YTMovieError
from core.filenames import DestinationDirectory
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
        self.assertEqual(formats.PROFILES["mp4"].format_selector("720", "fr"), expected)

    def test_selector_without_language_has_no_language_clause(self):
        self.assertNotIn("language", formats.PROFILES["mp4"].format_selector("480", None))

    def _pick(self, selector, info=None):
        ydl = yt_dlp.YoutubeDL({"format": selector, "quiet": True, "no_warnings": True})
        result: Any = ydl.process_video_result(cast(Any, copy.deepcopy(info or make_info())), download=False)
        return result["requested_formats"]

    def test_each_profile_selects_its_own_codec_and_language(self):
        expectations = {"mp4": ("avc1", "mp4a"), "webm": ("vp09", "opus"), "mkv": ("av01", "opus")}
        for key, (vcodec, acodec) in expectations.items():
            video, audio = self._pick(formats.PROFILES[key].format_selector(720, "fr-FR"))
            self.assertTrue(video["vcodec"].startswith(vcodec), key)
            self.assertTrue(audio["acodec"].startswith(acodec), key)
            self.assertEqual(audio["language"], "fr-FR", key)
            self.assertEqual(video["height"], 720, key)

    def test_auto_profile_honours_audio_language(self):
        _video, audio = self._pick(formats.PROFILES["auto"].format_selector(720, "fr-FR"))
        self.assertEqual(audio["language"], "fr-FR")

    def test_cap_is_never_exceeded_when_a_lower_format_exists(self):
        video, _audio = self._pick(formats.PROFILES["mp4"].format_selector(500, None))
        self.assertEqual(video["height"], 480)


class CommandTests(TestCase):
    def test_download_arguments_match_the_historical_command(self):
        out = Path("/tmp/dl")
        cmd = DownloadCommand("https://youtu.be/x", out, "720", "fr", newline=True).arguments()
        self.assertEqual(
            cmd,
            [
                "--no-playlist",
                "--windows-filenames",
                "-f",
                formats.PROFILES["mp4"].format_selector("720", "fr"),
                "--merge-output-format",
                "mp4",
                "-o",
                str(out / "%(title)s.%(ext)s"),
                "--sleep-requests",
                "2",
                "--sleep-subtitles",
                "5",
                "--retries",
                "10",
                "--fragment-retries",
                "10",
                "--newline",
                "https://youtu.be/x",
            ],
        )

    def test_parallel_fragments_are_requested_only_above_one(self):
        base = DownloadCommand("u", Path("/tmp"), 480).arguments()
        self.assertNotIn("--concurrent-fragments", base)
        self.assertNotIn(
            "--concurrent-fragments", DownloadCommand("u", Path("/tmp"), 480, concurrent_fragments=1).arguments()
        )
        cmd = DownloadCommand("u", Path("/tmp"), 480, concurrent_fragments=4).arguments()
        self.assertEqual(cmd[cmd.index("--concurrent-fragments") + 1], "4")
        # the rest of the command is unchanged: only the option is added
        self.assertEqual([a for i, a in enumerate(cmd) if a not in ("--concurrent-fragments", "4") or i < 0], base)

    def test_auto_profile_does_not_force_a_container(self):
        cmd = DownloadCommand("u", Path("/tmp"), 480, profile="auto").arguments()
        self.assertNotIn("--merge-output-format", cmd)

    def test_subtitle_arguments(self):
        self.assertEqual(formats.build_subtitle_args([], []), [])
        self.assertEqual(
            formats.build_subtitle_args(["fr"], []),
            ["--sub-langs", "fr", "--convert-subs", "srt", "--write-subs"],
        )
        self.assertEqual(
            formats.build_subtitle_args(["fr"], ["fr", "en"]),
            ["--sub-langs", "fr,en", "--convert-subs", "srt", "--write-subs", "--write-auto-subs"],
        )

    def test_languages_put_french_first_and_skip_live_chat(self):
        manual, auto = formats.subtitle_languages(make_info())
        self.assertEqual(manual, ["fr", "en"])
        self.assertEqual(auto[0], "fr")
        self.assertNotIn("live_chat", manual)
        self.assertEqual(formats.audio_languages(make_info()), ["fr-FR", "en-US"])

    def test_arguments_are_understood_by_yt_dlp(self):
        args = DownloadCommand(
            "https://youtu.be/x",
            Path("/tmp/dl"),
            720,
            "fr-FR",
            formats.build_subtitle_args(["fr"], ["en"]),
        ).arguments()
        opts = cast("dict[str, Any]", yt_dlp.parse_options(["--ignore-config", *args]).ydl_opts)
        self.assertTrue(opts["noplaylist"])
        self.assertTrue(opts["writesubtitles"])
        self.assertTrue(opts["writeautomaticsub"])
        self.assertEqual(opts["subtitleslangs"], ["fr", "en"])
        self.assertEqual(opts["merge_output_format"], "mp4")


class EnvironmentTests(TestCase):
    def test_destination_error_is_an_exception_not_a_system_exit(self):
        with tempfile.NamedTemporaryFile() as f:  # a file in place of a folder
            with self.assertRaises(YTMovieError):
                DestinationDirectory(Path(f.name) / "sous-dossier").check_writable()

    def test_missing_cookies_file_is_reported(self):
        with self.assertRaises(YTMovieError):
            command.common_args(cookies="/chemin/inexistant/cookies.txt", warn_no_js=False)

    def test_cookies_from_browser_takes_precedence(self):
        args = command.common_args(cookies_from_browser="firefox", cookies="/nope", warn_no_js=False)
        self.assertIn("--cookies-from-browser", args)
        self.assertNotIn("--cookies", args)

    def test_js_runtime_detection(self):
        with mock.patch("shutil.which", side_effect=lambda n: "/bin/node" if n == "node" else None):
            self.assertEqual(tools.find_js_runtime(), tools.JavaScriptRuntime("node", "/bin/node"))
            self.assertEqual(tools.js_runtime_args(warn=False), ["--js-runtimes", "node:/bin/node"])
        with mock.patch("shutil.which", return_value=None):
            self.assertIsNone(tools.find_js_runtime())
            self.assertEqual(tools.js_runtime_args(warn=False), [])

    def test_download_dir_follows_ytmovie_dir(self):
        with mock.patch.dict("os.environ", {"YTMOVIE_DIR": "~/Cours"}):
            self.assertEqual(DestinationDirectory.default().path, Path("~/Cours").expanduser())


class FilenameTests(TestCase):
    def test_default_template_has_no_id_and_percent_in_dir_is_escaped(self):
        cmd = DownloadCommand("u", Path("/tmp/100%"), 480).arguments()
        self.assertEqual(cmd[cmd.index("-o") + 1], "/tmp/100%%/%(title)s.%(ext)s")

    def test_chosen_name_keeps_the_extension_placeholder_and_escapes_percent(self):
        cmd = DownloadCommand("u", Path("/tmp/dl"), 480, filename="50% %(title)s").arguments()
        self.assertEqual(cmd[cmd.index("-o") + 1], "/tmp/dl/50%% %%(title)s.%(ext)s")
        opts = cast("dict[str, Any]", yt_dlp.parse_options(["--ignore-config", *cmd]).ydl_opts)
        ydl = yt_dlp.YoutubeDL({"outtmpl": opts["outtmpl"], "quiet": True})
        self.assertEqual(ydl.prepare_filename({"id": "x", "title": "T", "ext": "mp4"}), "/tmp/dl/50% %(title)s.mp4")

    def test_normalize_reports_every_change(self):
        result = filenames.normalize_stem('A/B: "C"?.mp4', 100)
        self.assertEqual((result.stem, result.changes), ("A-B - 'C'", ("characters", "extension")))
        self.assertEqual(filenames.normalize_stem("Mon film", 100).changes, ())
        self.assertEqual(filenames.normalize_stem("CON", 100).stem, "_CON")
        self.assertEqual(filenames.normalize_stem("..cache..", 100).stem, "cache")

    def test_empty_or_non_text_names_raise(self):
        for bad in ("", "  ", "...", "///x"[:0], "\x00", None, 3):
            with self.assertRaises(FilenameError, msg=repr(bad)):
                filenames.normalize_stem(bad, 100)

    def test_truncation_counts_bytes_and_never_splits_a_character(self):
        for text in ("é" * 300, "名" * 300, "😀" * 300, "a" * 300):
            result = filenames.normalize_stem(text, 207)
            self.assertLessEqual(len(result.stem.encode("utf-8")), 207)
            self.assertIn("truncated", result.changes)
            result.stem.encode("utf-8")  # never half a character
        self.assertEqual(filenames.fit_stem("abc def.x", 8), "abc def")  # pas de point ni d'espace final

    def test_suggestion_is_the_original_title_without_id_and_fits(self):
        stem = filenames.suggest_stem("T" * 900, 143 - filenames.NAME_OVERHEAD)
        self.assertEqual(stem, "T" * (143 - filenames.NAME_OVERHEAD))
        self.assertEqual(filenames.suggest_stem("Court", 200), "Court")
        self.assertEqual(filenames.suggest_stem("Mon: film?", 200), "Mon - film")
        self.assertEqual(filenames.suggest_stem("", 200), "video")

    def test_limit_follows_the_filesystem(self):
        with mock.patch("os.pathconf", return_value=143):  # eCryptfs
            self.assertEqual(DestinationDirectory(Path("/tmp")).stem_limit(), 143 - filenames.NAME_OVERHEAD)
        with mock.patch("os.pathconf", side_effect=OSError):
            self.assertEqual(DestinationDirectory(Path("/tmp")).stem_limit(), 255 - filenames.NAME_OVERHEAD)
        with mock.patch("os.pathconf", return_value=50), self.assertRaises(FilenameError):
            DestinationDirectory(Path("/tmp")).stem_limit()


class FreeNameTests(TestCase):
    def setUp(self):
        import tempfile

        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(__import__("shutil").rmtree, self.tmp, True)

    def test_files_with_stem_matches_only_its_own_files(self):
        for name in ("Film.mp4", "Film.fr.srt", "Film.f137.mp4.part", "Film 2.mp4", "Films.mp4", "Autre.mp4"):
            (self.tmp / name).write_bytes(b"x")
        self.assertEqual(
            DestinationDirectory(self.tmp).files_with_stem("Film"), ["Film.f137.mp4.part", "Film.fr.srt", "Film.mp4"]
        )
        self.assertEqual(DestinationDirectory(self.tmp / "absent").files_with_stem("Film"), [])

    def test_free_stem_numbers_duplicates_instead_of_overwriting(self):
        self.assertEqual(DestinationDirectory(self.tmp).free_stem("Film", 200), "Film")
        (self.tmp / "Film.mp4").write_bytes(b"x")
        self.assertEqual(DestinationDirectory(self.tmp).free_stem("Film", 200), "Film (2)")
        (self.tmp / "Film (2).webm").write_bytes(b"x")
        self.assertEqual(DestinationDirectory(self.tmp).free_stem("Film", 200), "Film (3)")

    def test_free_stem_stays_within_the_limit(self):
        (self.tmp / ("T" * 20 + ".mp4")).write_bytes(b"x")
        stem = DestinationDirectory(self.tmp).free_stem("T" * 20, 20)
        self.assertEqual(stem, "T" * 16 + " (2)")
        self.assertLessEqual(len(stem), 20)
