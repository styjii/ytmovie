"""CLI: same services, options, cookies and errors as the web UI."""

from __future__ import annotations

import io
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Any
from unittest import mock

import yt_dlp
import yt_dlp.utils
from django.core import checks
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings

from config import settings as config_settings
from core import mediacheck
from core.errors import YTMovieError
from downloader import cli
from downloader.errors import AppError
from downloader.management.commands.ytmovie import Command
from downloader.models import CookieSettings
from downloader.services import analysis as analysis_service
from downloader.services import cookie_store, runner
from downloader.services.options import parse_download_request
from downloader.validators import parse_media_url

from .fixtures import make_facebook_info, make_info
from .helpers import PAYLOAD, LocalMediaServer

YT = "https://youtu.be/dQw4w9WgXcQ"
FB = "https://www.facebook.com/watch/?v=1234567890123456"
YT_TITLE = "Exemple de vidéo - (b)test(-b) & co"  # fixture title, forbidden characters removed
FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
FAR = 4102444800
COOKIES = (
    "# Netscape HTTP Cookie File\n"
    f".facebook.com\tTRUE\t/\tTRUE\t{FAR}\tc_user\tVALEURSECRETE\n"
    f".facebook.com\tTRUE\t/\tTRUE\t{FAR}\txs\tVALEURSECRETE2\n"
)


def run_cli(*argv, info=None, local_url=None):
    """Run the CLI; return (code, stdout, stderr). `local_url`: the real download is redirected to a small
    local server (no access to YouTube or Facebook).
    """
    original = analysis_service.build_analysis

    def build(info_, parsed):
        data = original(info_, parsed)
        if local_url:
            data["video"]["url"] = local_url
        return data

    out, err = io.StringIO(), io.StringIO()
    with (
        mock.patch.object(analysis_service, "extract_video_info", side_effect=lambda url: info or make_info()),
        mock.patch.object(analysis_service, "build_analysis", side_effect=build),
        redirect_stdout(out),
        redirect_stderr(err),
    ):
        code = cli.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class CliBase(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name) / "videos"
        self.data = Path(self.tmp.name) / "data"
        patch = override_settings(
            YTMOVIE_DIR=self.dir,
            YTMOVIE_DATA_DIR=self.data,
            YTMOVIE_COOKIES_KEY="",
            YTMOVIE_COOKIES_FILE=None,
            YTMOVIE_COOKIES_FROM_BROWSER="",
        )
        patch.enable()
        self.addCleanup(patch.disable)
        cache.clear()

    def names(self):
        return sorted(p.name for p in self.dir.iterdir()) if self.dir.exists() else []


class CliDownloadTests(CliBase):
    def test_youtube_defaults_download_with_the_original_name(self):
        with LocalMediaServer() as server:
            code, out, err = run_cli(YT, "-y", local_url=server.url())
        self.assertEqual(code, 0, err)
        self.assertEqual(self.names(), [f"{YT_TITLE}.mp4"])  # titre original, sans identifiant
        self.assertEqual((self.dir / f"{YT_TITLE}.mp4").read_bytes(), PAYLOAD)
        self.assertIn("Plateforme détectée : YouTube", out)
        self.assertIn("Terminé", out)

    def test_custom_name_and_extension_handling_like_the_web(self):
        with LocalMediaServer() as server:
            code, out, err = run_cli(YT, "-y", "-n", "Cours: partie 1.mp4", local_url=server.url())
        self.assertEqual(code, 0, err)
        self.assertEqual(self.names(), ["Cours - partie 1.mp4"])
        self.assertIn("ajoutée automatiquement", out)  # same note as the web UI

    def test_taken_name_is_refused_never_overwritten(self):
        self.dir.mkdir(parents=True)
        (self.dir / "Pris.mp4").write_bytes(b"autre video")
        code, out, err = run_cli(YT, "-y", "-n", "Pris")
        self.assertEqual(code, 1)
        self.assertIn("existe déjà", err)
        self.assertEqual((self.dir / "Pris.mp4").read_bytes(), b"autre video")

    def test_same_title_gets_a_numbered_default_name(self):
        with LocalMediaServer() as server:
            self.assertEqual(run_cli(YT, "-y", local_url=server.url())[0], 0)
            self.assertEqual(run_cli(YT, "-y", local_url=server.url())[0], 0)
        self.assertEqual(self.names(), [f"{YT_TITLE} (2).mp4", f"{YT_TITLE}.mp4"])

    @unittest.skipUnless(FFMPEG, "FFmpeg requis")
    def test_facebook_is_converted_to_mp4_h264_aac_exactly_like_the_web(self):
        src = self.dir.parent / "src.webm"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "testsrc=size=320x240:rate=25:duration=2",
                "-f",
                "lavfi",
                "-i",
                "sine=duration=2",
                "-c:v",
                "libvpx-vp9",
                "-c:a",
                "libopus",
                str(src),
            ],
            check=True,
        )
        with LocalMediaServer(payload=src.read_bytes(), content_type="video/webm") as server:
            code, out, err = run_cli(FB, "-y", info=make_facebook_info(), local_url=server.url("/sample.webm"))
        self.assertEqual(code, 0, err)
        self.assertIn("Plateforme détectée : Facebook", out)
        self.assertEqual(self.names(), ["Vidéo Facebook d'exemple.mp4"])
        info = mediacheck.probe(self.dir / "Vidéo Facebook d'exemple.mp4")
        self.assertEqual((info.video_codec, info.pixel_format, info.audio_codec), ("h264", "yuv420p", "aac"))
        self.assertIn("Converti en MP4", err)  # the warning is shown, as on the web page
        self.assertIn("Conversion en MP4", out)

    def test_output_folder_option_overrides_ytmovie_dir(self):
        other = Path(self.tmp.name) / "ailleurs"
        with LocalMediaServer() as server:
            code, _out, err = run_cli(YT, "-y", "-o", str(other), local_url=server.url())
        self.assertEqual(code, 0, err)
        self.assertEqual([p.name for p in other.iterdir()], [f"{YT_TITLE}.mp4"])


class CliOptionsTests(CliBase):
    """The options are those the analysis allows, validated by the same code as the web."""

    def captured_spec(self, *argv, info=None) -> tuple[int, Any, str, str]:
        seen: dict[str, Any] = {}

        def fake(spec, sink, cancel=None, notes=None):
            seen["spec"] = spec
            return runner.Execution([{"name": "x.mp4", "size": 3, "kind": "video"}], [])

        with mock.patch.object(cli, "execute_download", side_effect=fake):
            code, out, err = run_cli(*argv, info=info)
        return code, seen.get("spec"), out, err

    def test_defaults_equal_what_the_web_page_sends(self):
        code, spec, _out, err = self.captured_spec(YT, "-y")
        self.assertEqual(code, 0, err)
        data = analysis_service.build_analysis(make_info(), parse_media_url(YT))
        profile = next(p for p in data["profiles"] if p["key"] == data["default_profile"])
        expected = parse_download_request(
            data,
            {
                "profile": profile["key"],
                "resolution": profile["default_resolution"],
                "audio_language": data["default_audio_language"],
                "subtitles": {"manual": data["subtitles"]["default_manual"], "automatic": []},
            },
        )
        got = spec.options
        self.assertEqual(
            (got.profile, got.resolution, got.cap, got.audio_language, got.manual_subtitles, got.auto_subtitles),
            (
                expected.profile,
                expected.resolution,
                expected.cap,
                expected.audio_language,
                expected.manual_subtitles,
                expected.auto_subtitles,
            ),
        )
        self.assertEqual((spec.platform, spec.video_id), ("youtube", "dQw4w9WgXcQ"))

    def test_explicit_options(self):
        code, spec, _out, err = self.captured_spec(
            YT, "-y", "--profile", "webm", "-q", "720", "--audio-lang", "en-us", "--subs", "fr,en", "--auto-subs", "fr"
        )
        self.assertEqual(code, 0, err)
        o = spec.options
        self.assertEqual((o.profile, o.resolution, o.audio_language), ("webm", "720", "en-US"))
        self.assertEqual((o.manual_subtitles, o.auto_subtitles), (("fr", "en"), ("fr",)))
        code, spec, *_ = self.captured_spec(YT, "-y", "--subs", "none")
        self.assertEqual(spec.options.manual_subtitles, ())

    def test_quality_takes_the_highest_resolution_under_the_cap(self):
        _code, spec, out, _err = self.captured_spec(YT, "-y", "-q", "900")
        self.assertEqual(spec.options.resolution, "720")
        _code, spec, out, _err = self.captured_spec(YT, "-y", "-q", "100")
        lowest = analysis_service.build_analysis(make_info(), parse_media_url(YT))["profiles"][0]["resolutions"][0][
            "value"
        ]
        self.assertEqual(spec.options.resolution, lowest)
        self.assertIn("non disponible", out)
        _code, spec, *_ = self.captured_spec(YT, "-y", "-q", "max")
        self.assertEqual(
            int(spec.options.resolution),
            max(
                int(r["value"])
                for p in analysis_service.build_analysis(make_info(), parse_media_url(YT))["profiles"][:1]
                for r in p["resolutions"]
            ),
        )

    def test_unavailable_choices_are_refused_with_the_web_wording(self):
        code, spec, _out, err = self.captured_spec(FB, "-y", "--profile", "webm", info=make_facebook_info())
        self.assertEqual((code, spec), (2, None))
        self.assertIn("pas disponible", err)
        code, spec, _out, err = self.captured_spec(YT, "-y", "--audio-lang", "de")
        self.assertEqual(code, 2)
        self.assertIn("fr-FR", err)
        code, spec, _out, err = self.captured_spec(YT, "-y", "-q", "abc")
        self.assertEqual(code, 2)
        code, spec, _out, err = self.captured_spec(YT, "-y", "--subs", "xx")
        self.assertEqual(code, 2)

    def test_facebook_defaults_to_mp4_with_no_audio_language(self):
        code, spec, out, err = self.captured_spec(FB, "-y", info=make_facebook_info())
        self.assertEqual(code, 0, err)
        o = spec.options
        self.assertEqual((spec.platform, o.profile, o.audio_language), ("facebook", "mp4", None))
        self.assertEqual(spec.video_id, "1234567890123456")
        self.assertIn("Langue audio non indiquée par Facebook", out)
        self.assertIn("Facebook ne précise pas", out)  # platform note, as on the page

    def test_invalid_and_unsupported_urls_use_the_web_messages(self):
        for url, text in (
            ("https://vimeo.com/1", "YouTube (youtube.com, youtu.be) et Facebook"),
            ("https://www.facebook.com/LaPage", "ne désigne pas une vidéo précise"),
            ("pasuneurl", "Seules"),
        ):
            code, _out, err = run_cli(url, "-y")
            self.assertEqual(code, 2, url)
            self.assertIn(text, err)

    def test_interactive_questions_offer_the_analysis_choices(self):
        answers = iter(
            ["", "5", "", "", "1", "Mon film", ""]
        )  # format, resolution, audio, subtitle type, language, name, confirm
        seen = []

        def fake_input(prompt=""):
            seen.append(prompt)
            return next(answers)

        with mock.patch.object(cli, "_is_interactive", return_value=True), mock.patch("builtins.input", fake_input):
            code, spec, out, err = self.captured_spec(YT)
        self.assertEqual(code, 0, err)
        o = spec.options
        self.assertEqual(
            (o.profile, o.resolution, o.audio_language, o.manual_subtitles, o.filename),
            ("mp4", "720", "fr-FR", ("fr",), "Mon film"),
        )
        self.assertIn("MP4 (H.264 + AAC)", out)
        self.assertIn("720p", out)
        self.assertIn("fr - French (défaut)", out)

    def test_interactive_name_is_asked_again_when_taken(self):
        self.dir.mkdir(parents=True)
        (self.dir / "Pris.mp4").write_bytes(b"x")
        answers = iter(["", "", "", "", "", "Pris", "Libre", ""])  # ..., name rejected then accepted, confirm
        with (
            mock.patch.object(cli, "_is_interactive", return_value=True),
            mock.patch("builtins.input", lambda p="": next(answers)),
        ):
            code, spec, out, err = self.captured_spec(YT)
        self.assertEqual((code, spec.options.filename), (0, "Libre"))
        self.assertIn("existe déjà", out)


class CliErrorTests(CliBase):
    def failing(self, exc, url=FB, info=None):
        with mock.patch.object(cli, "execute_download", side_effect=exc):
            return run_cli(url, "-y", info=info or make_facebook_info())

    def test_yt_dlp_errors_are_classified_like_the_web(self):
        code, _out, err = self.failing(yt_dlp.utils.DownloadError("ERROR: [facebook] 1: You must log in to continue"))
        self.assertEqual(code, 1)
        self.assertIn("Facebook exige une connexion", err)
        self.assertIn("Configurez des cookies Facebook", err)
        self.assertNotIn("YouTube", err)

    def test_technical_detail_and_retry_hint_are_printed(self):
        code, _out, err = self.failing(
            yt_dlp.utils.DownloadError("ERROR: HTTP Error 429: Too Many Requests"), YT, make_info()
        )
        self.assertIn("limite temporairement", err)
        self.assertIn("Détails techniques", err)
        self.assertIn("réessayer", err)

    def test_app_errors_keep_their_message(self):
        code, _out, err = self.failing(
            AppError("conversion_failed", "La conversion a échoué.", 500, True, "ffmpeg: boum")
        )
        self.assertEqual(code, 1)
        self.assertIn("La conversion a échoué.", err)
        self.assertIn("ffmpeg: boum", err)

    def test_interrupt_exits_130_and_keeps_partial_files(self):
        code, _out, err = self.failing(KeyboardInterrupt, YT, make_info())
        self.assertEqual(code, 130)
        self.assertIn("reprendre", err)

    def test_unexpected_failure_never_shows_a_traceback(self):
        code, _out, err = self.failing(RuntimeError("boum"), YT, make_info())
        self.assertEqual(code, 1)
        self.assertNotIn("Traceback", err)
        self.assertIn("Erreur", err)


class CliCookieTests(CliBase):
    """The CLI uses the same (encrypted) cookies.txt and the same selection as the web UI."""

    def capture_source(self, *argv, info=None, url=FB):
        seen: dict[str, Any] = {}

        def fake_opts(args, source: Any = None):
            seen["source"] = source
            seen["content"] = Path(source.file_path).read_text() if getattr(source, "file_path", None) else None
            raise AppError("stop", "arrêt voulu", 500)

        with mock.patch("downloader.services.runner.build_ydl_opts", side_effect=fake_opts):
            code, out, err = run_cli(url, "-y", *argv, info=info or make_facebook_info())
        return seen, code, err

    def test_cookies_imported_in_the_web_interface_are_used(self):
        cookie_store.save(COOKIES)  # exactly what the web page import does
        CookieSettings.objects.update_or_create(pk=1, defaults={"mode": CookieSettings.Mode.FILE})
        seen, _code, _err = self.capture_source()
        self.assertEqual(seen["source"].kind, "imported")
        self.assertEqual(seen["content"], COOKIES)  # decrypted copy, identical to the imported file

    def test_auto_mode_picks_the_imported_file_too(self):
        cookie_store.save(COOKIES)
        with mock.patch("downloader.services.browsers.is_local", return_value=False):
            seen, *_ = self.capture_source()
        self.assertEqual(seen["source"].kind, "imported")

    def test_web_choice_of_no_cookies_is_respected(self):
        cookie_store.save(COOKIES)
        CookieSettings.objects.update_or_create(pk=1, defaults={"mode": CookieSettings.Mode.NONE})
        seen, *_ = self.capture_source()
        self.assertEqual(seen["source"].kind, "none")

    def test_env_file_setting_is_the_same_as_the_web(self):
        path = Path(self.tmp.name) / "env-cookies.txt"
        path.write_text(COOKIES)
        with override_settings(YTMOVIE_COOKIES_FILE=path):
            seen, *_ = self.capture_source()
        self.assertEqual((seen["source"].kind, seen["content"]), ("env_file", COOKIES))

    def test_cookies_option_replaces_the_configuration_for_one_command(self):
        cookie_store.save(COOKIES)
        mine = Path(self.tmp.name) / "mes-cookies.txt"
        mine.write_text(COOKIES.replace("VALEURSECRETE2", "AUTRE"))
        seen, *_ = self.capture_source("--cookies", str(mine))
        self.assertEqual(seen["source"].kind, "cli_file")
        self.assertIn("AUTRE", seen["content"])
        seen, *_ = self.capture_source("--cookies-from-browser", "firefox")
        self.assertEqual((seen["source"].kind, seen["source"].browser_spec), ("cli_browser", "firefox"))
        # a CLI failure neither changes nor pollutes the web UI configuration
        self.assertEqual(CookieSettings.load().last_error, {})

    def test_missing_cookies_file_is_reported(self):
        code, _out, err = run_cli(FB, "-y", "--cookies", "/chemin/inexistant.txt", info=make_facebook_info())
        self.assertEqual(code, 1)
        self.assertIn("introuvable", err)

    def test_override_does_not_leak_into_later_commands(self):
        mine = Path(self.tmp.name) / "c.txt"
        mine.write_text(COOKIES)
        self.capture_source("--cookies", str(mine))
        seen, *_ = self.capture_source()
        self.assertNotEqual(seen["source"].kind, "cli_file")

    def test_login_hint_names_the_cookie_source_actually_used(self):
        cookie_store.save(COOKIES.replace("facebook.com", "youtube.com").replace("c_user", "SID"))
        CookieSettings.objects.update_or_create(
            pk=1, defaults={"mode": CookieSettings.Mode.FILE, "imported_summary": {"domains": ["youtube.com"]}}
        )
        with mock.patch.object(
            cli, "execute_download", side_effect=yt_dlp.utils.DownloadError("ERROR: You must log in to continue")
        ):
            code, _out, err = run_cli(FB, "-y", info=make_facebook_info())
        self.assertIn("ne contient aucun cookie Facebook", err)


class CliProgressTests(TestCase):
    def test_non_terminal_output_prints_one_line_per_ten_percent(self):
        out = io.StringIO()
        progress = cli.TerminalProgress(out)
        for percent in (0, 3, 9, 11, 12, 25, 99.9):
            progress(
                {
                    "phase": "video",
                    "progress": percent,
                    "downloaded_bytes": int(percent * 1e6),
                    "total_bytes": 100e6,
                    "speed": 2e6,
                    "eta": 12,
                }
            )
        progress({"phase": "converting", "progress": 0})
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 5)
        self.assertIn("Vidéo", lines[0])
        self.assertIn("Conversion en MP4 (H.264 + AAC)", lines[-1])
        self.assertIn("Mo/s", lines[1])

    def test_terminal_output_rewrites_the_same_line(self):
        class Tty(io.StringIO):
            def isatty(self):
                return True

        out = Tty()
        progress = cli.TerminalProgress(out)
        progress({"phase": "video", "progress": 5})
        progress({"phase": "video", "progress": 50})
        progress.finish()
        self.assertEqual(out.getvalue().count("\r"), 2)
        self.assertTrue(out.getvalue().endswith("\n"))


class CliProgressAccuracyTests(TestCase):
    def line(self, **fields):
        out = io.StringIO()
        cli.TerminalProgress(out)(fields)
        return out.getvalue().strip()

    def test_estimated_total_is_marked_with_a_tilde(self):
        line = self.line(
            phase="audio",
            progress=40.0,
            downloaded_bytes=40_000_000,
            total_bytes=100_000_000,
            total_estimated=True,
            speed=2e6,
            eta=30,
        )
        self.assertIn("~ 40.0 %", line)
        self.assertIn("/ ~100,0 Mo", line)
        self.assertIn("reste ~0:30", line)

    def test_unknown_total_shows_bytes_without_percent_or_eta(self):
        line = self.line(phase="video", progress=0, downloaded_bytes=40_000_000, total_bytes=None, speed=2e6, eta=None)
        self.assertNotIn("%", line)
        self.assertNotIn("reste", line)
        self.assertIn("40,0 Mo", line)

    def test_merge_phase_has_no_percentage_speed_or_bytes(self):
        line = self.line(
            phase="merging", progress=100.0, downloaded_bytes=295_000_000, total_bytes=295_000_000, speed=None, eta=None
        )
        self.assertIn("Fusion", line)
        self.assertNotIn("%", line)
        self.assertNotIn("Mo", line)


class ManagementCommandTests(CliBase):
    def test_manage_py_ytmovie_runs_the_same_cli(self):
        with (
            mock.patch.object(analysis_service, "extract_video_info") as extract,
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()) as err,
        ):
            with self.assertRaises(SystemExit) as ctx:
                call_command("ytmovie", "https://vimeo.com/1", "-y")
        self.assertEqual(ctx.exception.code, 2)
        extract.assert_not_called()
        self.assertIn("Facebook", err.getvalue())


class CliPrerequisiteTests(CliBase):
    """Prerequisites and errors common to all entry points (launcher and manage.py ytmovie)."""

    def test_invalid_configuration_is_reported_like_check_would(self):
        problem = checks.Error("Deux sources de cookies.", hint="Gardez-en une.", id="downloader.E001")
        with mock.patch.object(cli, "check_ytmovie", return_value=[problem]):
            code, out, err = run_cli(YT, "-y", info=make_info())
        self.assertEqual(code, 1)
        self.assertIn("Configuration invalide", err)
        self.assertIn("Deux sources de cookies.", err)
        self.assertIn("Gardez-en une.", err)
        self.assertNotIn("Traceback", err)

    def test_warnings_do_not_block(self):
        warning = checks.Warning("Pas de moteur JavaScript.", id="downloader.W002")
        with mock.patch.object(cli, "check_ytmovie", return_value=[warning]):
            code, _out, err = run_cli("https://vimeo.com/1", "-y")
        self.assertEqual(code, 2)  # it reaches the rejected address: the warning blocked nothing
        self.assertNotIn("Configuration invalide", err)

    def test_missing_ffmpeg_is_explained_on_stderr(self):
        with mock.patch("core.tools.ffmpeg_available", return_value=False):
            code, out, err = run_cli(YT, "-y", info=make_info())
        self.assertEqual(code, 1)
        self.assertIn("FFmpeg est requis", err)
        self.assertIn("apt install ffmpeg", err)
        self.assertEqual(out, "")

    def test_core_errors_are_presented_without_a_traceback(self):
        with mock.patch.object(cli, "prepare_application", side_effect=YTMovieError("Dossier inutilisable.")):
            code, _out, err = run_cli(YT, "-y", info=make_info())
        self.assertEqual(code, 1)
        self.assertIn("Erreur : Dossier inutilisable.", err)
        self.assertNotIn("Traceback", err)

    def test_unexpected_errors_are_short_unless_debugging(self):
        with mock.patch.object(cli, "prepare_application", side_effect=RuntimeError("boum")):
            code, _out, err = run_cli(YT, "-y", info=make_info())
            self.assertEqual(code, 1)
            self.assertIn("Erreur inattendue : RuntimeError : boum", err)
            self.assertIn("YTMOVIE_DEBUG", err)
            self.assertNotIn("Traceback", err)
            with mock.patch.dict("os.environ", {"YTMOVIE_DEBUG": "1"}), self.assertRaises(RuntimeError):
                run_cli(YT, "-y", info=make_info())

    def test_database_is_created_when_migrations_are_pending(self):
        executor = mock.Mock()
        executor.migration_plan.return_value = [("downloader.0001", False)]
        with (
            mock.patch.object(cli, "MigrationExecutor", return_value=executor),
            mock.patch.object(cli, "call_command") as migrate,
            redirect_stdout(io.StringIO()) as out,
        ):
            cli.ensure_database()
        migrate.assert_called_once_with("migrate", interactive=False, verbosity=0)
        self.assertIn("Initialisation de la base de données", out.getvalue())

    def test_database_is_left_alone_when_up_to_date(self):
        executor = mock.Mock()
        executor.migration_plan.return_value = []
        with (
            mock.patch.object(cli, "MigrationExecutor", return_value=executor),
            mock.patch.object(cli, "call_command") as migrate,
            redirect_stdout(io.StringIO()) as out,
        ):
            cli.ensure_database()
        migrate.assert_not_called()
        self.assertEqual(out.getvalue(), "")


class EntryPointParityTests(TestCase):
    """`manage.py ytmovie` and the launcher expose the same options, described the same way."""

    def django_parser(self):
        return Command().create_parser("manage.py", "ytmovie")

    @staticmethod
    def signature(parser):
        return sorted(
            (
                tuple(a.option_strings),
                a.dest,
                a.help,
                tuple(a.choices or ()),
                a.metavar,
                repr(a.default),
                a.nargs,
                a.required,
            )
            for a in parser._actions
            if a.dest in cli.ARGUMENT_NAMES
        )

    def test_same_arguments_with_the_same_help_and_defaults(self):
        self.assertEqual(self.signature(cli.build_parser()), self.signature(self.django_parser()))
        self.assertGreaterEqual(len(self.signature(cli.build_parser())), len(cli.ARGUMENT_NAMES))

    def test_same_description_and_exit_codes_text(self):
        launcher, django = cli.build_parser(), self.django_parser()
        self.assertEqual(launcher.description, django.description)
        self.assertIn(cli.EPILOG, launcher.epilog or "")
        self.assertEqual(django.epilog, cli.EPILOG)

    def test_launcher_tools_are_only_in_the_launcher_help(self):
        launcher_help = cli.build_parser("  --update   à jour").format_help()
        self.assertIn("--update", launcher_help)
        self.assertNotIn("--update", self.django_parser().format_help())

    def test_django_system_checks_are_replaced_by_the_cli_prerequisites(self):
        self.assertEqual(Command.requires_system_checks, [])

    def test_manage_py_ytmovie_is_detected_as_the_cli_by_the_settings(self):
        for argv, expected in (
            (["manage.py", "ytmovie", YT], True),
            (["manage.py", "--settings=config.settings", "ytmovie"], True),
            (["manage.py", "runserver"], False),
            (["manage.py", "help", "ytmovie"], False),
            (["manage.py"], False),
        ):
            with self.subTest(argv=argv), mock.patch.object(sys, "argv", argv):
                self.assertIs(config_settings._is_cli_command(), expected)
