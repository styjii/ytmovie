"""Performance optimisations: analysis reuse, parallel fragments, FFmpeg threads.

Real yt-dlp downloads and real FFmpeg merge against local HTTP servers.
"""

import copy
import shutil
import subprocess
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

import yt_dlp
from django.test import TestCase, TransactionTestCase, override_settings

from core import mediacheck
from core.hardware import Resources
from downloader.models import DownloadJob
from downloader.services import analysis as analysis_service
from downloader.services import info_cache, runner
from downloader.services.options import DownloadOptions

from .fixtures import make_info
from .helpers import LocalMediaServer

VIDEO_ID = "dQw4w9WgXcQ"
OPTIONS = DownloadOptions(profile="mp4", resolution="480", cap=480, audio_language=None)
FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def make_streams(directory: Path) -> tuple[bytes, bytes]:
    """A video-only H.264 stream and an audio-only AAC stream, as YouTube serves them."""
    video, audio = directory / "v.mp4", directory / "a.m4a"
    base = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi"]
    subprocess.run(
        [
            *base,
            "-i",
            "testsrc=size=320x240:rate=25:duration=2",
            "-an",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            str(video),
        ],
        check=True,
    )
    subprocess.run([*base, "-i", "sine=frequency=440:duration=2", "-c:a", "aac", str(audio)], check=True)
    return video.read_bytes(), audio.read_bytes()


def analysis_for(video_url: str, audio_url: str) -> dict:
    """The extraction of a YouTube video (two separate streams to merge), pointing to our servers."""
    return {
        "id": VIDEO_ID,
        "title": "Essai",
        "extractor": "youtube",
        "extractor_key": "Youtube",
        "webpage_url": f"https://www.youtube.com/watch?v={VIDEO_ID}",
        "duration": 2,
        "formats": [
            {
                "format_id": "134",
                "url": video_url,
                "ext": "mp4",
                "vcodec": "avc1.4d401e",
                "acodec": "none",
                "height": 240,
                "width": 320,
                "protocol": "https",
                "fps": 25,
            },
            {
                "format_id": "140",
                "url": audio_url,
                "ext": "m4a",
                "vcodec": "none",
                "acodec": "mp4a.40.2",
                "protocol": "https",
                "abr": 128,
            },
        ],
    }


class RunnerPerformanceCase(TransactionTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        for override in (override_settings(YTMOVIE_DIR=self.dir), override_settings(YTMOVIE_REUSE_ANALYSIS=True)):
            override.enable()
            self.addCleanup(override.disable)
        info_cache.clear()
        self.addCleanup(info_cache.clear)
        self.addCleanup(runner._active.clear)

    def make_job(self, url=f"https://www.youtube.com/watch?v={VIDEO_ID}"):
        return DownloadJob.objects.create(video_id=VIDEO_ID, url=url, title="Essai", options=OPTIONS.to_json())


@unittest.skipUnless(FFMPEG, "FFmpeg requis")
class AnalysisReuseTests(RunnerPerformanceCase):
    def setUp(self):
        super().setUp()
        media = tempfile.TemporaryDirectory()
        self.addCleanup(media.cleanup)
        self.video, self.audio = make_streams(Path(media.name))

    @contextmanager
    def servers(self):
        with (
            LocalMediaServer(payload=self.video) as video,
            LocalMediaServer(payload=self.audio, content_type="audio/mp4") as audio,
        ):
            yield video, audio

    def fresh_extraction(self, info):
        """What yt-dlp would do by querying the site: the same result, processed from scratch."""

        def extract(ydl, url, download=True, **kwargs):
            return ydl.process_ie_result(copy.deepcopy(info), download=download)

        return mock.patch.object(yt_dlp.YoutubeDL, "extract_info", autospec=True, side_effect=extract)

    def assert_merged_mp4(self, result):
        self.assertEqual(result.status, "done", result.error_message)
        self.assertEqual(len(result.files), 1)
        path = self.dir / result.files[0]["name"]
        info = mediacheck.probe(path)
        self.assertEqual(
            (info.video_codec, info.audio_codec), ("h264", "aac")
        )  # video and audio streams properly merged
        self.assertTrue(mediacheck.has_faststart(path))
        self.assertFalse(list(self.dir.glob("*.part")))
        return path

    def test_download_reuses_the_analysis_without_extracting_again(self):
        with self.servers() as (video_server, audio_server):
            info_cache.remember(
                "youtube", VIDEO_ID, analysis_for(video_server.url("/sample.mp4"), audio_server.url("/sample.m4a"))
            )
            with mock.patch.object(
                yt_dlp.YoutubeDL, "extract_info", side_effect=AssertionError("nouvelle extraction")
            ) as extract:
                result = runner.run_job(self.make_job().id)
        extract.assert_not_called()
        self.assert_merged_mp4(result)

    def test_reused_analysis_gives_the_same_files_as_a_fresh_extraction(self):
        outcomes = []
        for reuse in (True, False):
            for old in self.dir.glob("*"):
                old.unlink()
            with self.servers() as (video_server, audio_server):
                info = analysis_for(video_server.url("/sample.mp4"), audio_server.url("/sample.m4a"))
                info_cache.clear()
                with override_settings(YTMOVIE_REUSE_ANALYSIS=reuse), self.fresh_extraction(info):
                    if reuse:
                        info_cache.remember("youtube", VIDEO_ID, info)
                    result = runner.run_job(self.make_job().id)
            path = self.assert_merged_mp4(result)
            outcomes.append((result.files[0]["name"], result.files[0]["kind"], result.total_bytes, path.stat().st_size))
        self.assertEqual(outcomes[0], outcomes[1])

    def test_a_refused_cached_analysis_falls_back_to_a_normal_extraction(self):
        with self.servers() as (video_server, audio_server):
            good = analysis_for(video_server.url("/sample.mp4"), audio_server.url("/sample.m4a"))
            stale = copy.deepcopy(good)
            stale["formats"][0]["url"] = video_server.url("/boom.mp4")  # expired address: the server refuses
            info_cache.remember("youtube", VIDEO_ID, stale)
            with self.fresh_extraction(good) as extract:
                result = runner.run_job(self.make_job().id)
        extract.assert_called_once()
        self.assert_merged_mp4(result)
        self.assertIsNone(info_cache.recall("youtube", VIDEO_ID), "l'analyse refusée ne doit pas être réutilisée")

    def test_setting_off_always_extracts(self):
        with self.servers() as (video_server, audio_server):
            info = analysis_for(video_server.url("/sample.mp4"), audio_server.url("/sample.m4a"))
            info_cache.remember("youtube", VIDEO_ID, info)
            with override_settings(YTMOVIE_REUSE_ANALYSIS=False), self.fresh_extraction(info) as extract:
                result = runner.run_job(self.make_job().id)
        extract.assert_called_once()
        self.assert_merged_mp4(result)

    def test_cancellation_is_not_swallowed_by_the_fallback(self):
        import threading

        cancel = threading.Event()
        cancel.set()
        with self.servers() as (video_server, audio_server):
            info_cache.remember(
                "youtube", VIDEO_ID, analysis_for(video_server.url("/sample.mp4"), audio_server.url("/sample.m4a"))
            )
            with mock.patch.object(
                yt_dlp.YoutubeDL, "extract_info", side_effect=AssertionError("nouvelle extraction")
            ) as extract:
                result = runner.run_job(self.make_job().id, cancel)
        extract.assert_not_called()
        self.assertEqual(result.status, "cancelled")


class CommandSettingsTests(RunnerPerformanceCase):
    def captured_args(self, **settings_kwargs):
        seen = []
        original = runner.build_ydl_opts

        def spy(args, source=None):
            seen.append(list(args))
            return original(args, source)

        with (
            override_settings(YTMOVIE_REUSE_ANALYSIS=False, **settings_kwargs),
            LocalMediaServer() as server,
            mock.patch.object(runner, "build_ydl_opts", side_effect=spy),
        ):
            result = runner.run_job(self.make_job(server.url()).id)
        self.assertEqual(result.status, "done", result.error_message)
        return seen[0]

    def test_parallel_fragments_follow_the_setting(self):
        args = self.captured_args(YTMOVIE_FRAGMENT_THREADS=3)
        self.assertEqual(args[args.index("--concurrent-fragments") + 1], "3")

    def test_one_fragment_keeps_the_historical_command(self):
        self.assertNotIn("--concurrent-fragments", self.captured_args(YTMOVIE_FRAGMENT_THREADS=1))


class ConversionSettingsTests(TestCase):
    def test_threads_fixed_in_settings_win(self):
        with override_settings(YTMOVIE_FFMPEG_THREADS=3):
            self.assertEqual(runner.conversion_threads(), 3)

    def test_cores_are_shared_between_active_jobs(self):
        with override_settings(YTMOVIE_FFMPEG_THREADS=None, YTMOVIE_RESOURCES=Resources(8, 8192)):
            with mock.patch.dict(runner._active, {"a": object(), "b": object()}, clear=True):
                self.assertEqual(runner.conversion_threads(), 4)
            with mock.patch.dict(runner._active, {}, clear=True):  # call outside a job (CLI): the whole machine
                self.assertEqual(runner.conversion_threads(), 8)

    def test_single_core_machine_uses_one_thread(self):
        with override_settings(YTMOVIE_FFMPEG_THREADS=None, YTMOVIE_RESOURCES=Resources(1, 4096)):
            with mock.patch.dict(runner._active, {"a": object(), "b": object()}, clear=True):
                self.assertEqual(runner.conversion_threads(), 1)

    def test_conversion_receives_threads_and_preset(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            override_settings(YTMOVIE_DIR=Path(tmp), YTMOVIE_FFMPEG_THREADS=2, YTMOVIE_X264_PRESET="fast"),
        ):
            path = Path(tmp) / "x.mp4"
            path.write_bytes(b"0" * 100)
            outcome = mediacheck.Outcome(path, False, [])
            with mock.patch.object(mediacheck, "ensure_mp4", return_value=outcome) as ensure:
                runner._ensure_mp4(lambda _fields: None, [{"name": "x.mp4", "kind": "video", "size": 100}], None)
        self.assertEqual((ensure.call_args.kwargs["threads"], ensure.call_args.kwargs["preset"]), (2, "fast"))


class InfoCacheTests(TestCase):
    def setUp(self):
        info_cache.clear()
        self.addCleanup(info_cache.clear)

    def test_recall_returns_an_independent_copy(self):
        info_cache.remember("youtube", "a", make_info())
        first = info_cache.recall("youtube", "a")
        assert first is not None
        first["formats"].clear()
        first["title"] = "modifié"
        second = info_cache.recall("youtube", "a")
        assert second is not None
        self.assertTrue(second["formats"])
        self.assertNotEqual(second["title"], "modifié")

    def test_entries_expire(self):
        info_cache.remember("youtube", "a", make_info())
        with mock.patch.object(
            info_cache.time, "monotonic", return_value=info_cache.time.monotonic() + info_cache.TTL_SECONDS + 1
        ):
            self.assertIsNone(info_cache.recall("youtube", "a"))
        self.assertIsNone(info_cache.recall("youtube", "a"))  # and are forgotten

    def test_memory_is_bounded_and_oldest_goes_first(self):
        for n in range(info_cache.MAX_ENTRIES + 3):
            info_cache.remember("youtube", f"id{n}", make_info())
        self.assertIsNone(info_cache.recall("youtube", "id0"))
        self.assertIsNotNone(info_cache.recall("youtube", f"id{info_cache.MAX_ENTRIES + 2}"))
        self.assertEqual(len(info_cache._entries), info_cache.MAX_ENTRIES)

    def test_platforms_do_not_mix(self):
        info_cache.remember("youtube", "a", make_info())
        self.assertIsNone(info_cache.recall("facebook", "a"))

    def test_playlists_and_formatless_answers_are_not_kept(self):
        info_cache.remember("youtube", "p", {**make_info(), "_type": "playlist"})
        info_cache.remember("youtube", "n", {"id": "n", "formats": []})
        info_cache.remember("youtube", None, make_info())
        self.assertEqual(len(info_cache._entries), 0)

    def test_forget(self):
        info_cache.remember("youtube", "a", make_info())
        info_cache.forget("youtube", "a")
        self.assertIsNone(info_cache.recall("youtube", "a"))


class AnalysisRemembersTests(TestCase):
    def setUp(self):
        info_cache.clear()
        self.addCleanup(info_cache.clear)

    def extract(self):
        url = f"https://www.youtube.com/watch?v={VIDEO_ID}"
        with (
            mock.patch.object(yt_dlp.YoutubeDL, "extract_info", return_value=make_info()),
            mock.patch("downloader.services.cookies.run_with_cookies", side_effect=lambda run, *a, **k: run(None)),
        ):
            return analysis_service.extract_video_info(url)

    @override_settings(YTMOVIE_REUSE_ANALYSIS=True)
    def test_analysis_is_kept_for_the_download(self):
        info = self.extract()
        kept = info_cache.recall("youtube", VIDEO_ID)
        assert kept is not None
        self.assertEqual(kept["id"], VIDEO_ID)
        self.assertEqual(len(kept["formats"]), len(info["formats"]))

    @override_settings(YTMOVIE_REUSE_ANALYSIS=False)
    def test_nothing_is_kept_when_disabled(self):
        self.extract()
        self.assertIsNone(info_cache.recall("youtube", VIDEO_ID))
