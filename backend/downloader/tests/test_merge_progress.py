"""Estimated percentage during the merge."""

import subprocess
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase
from yt_dlp import YoutubeDL
from yt_dlp.postprocessor.ffmpeg import FFmpegMergerPP

from core.tools import ffmpeg_available

from downloader.services import runner


class MergeProgressTests(SimpleTestCase):
    def test_progress_follows_temporary_file(self):
        sent = []
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(runner, "MERGE_POLL_SECONDS", 0.01):
            video, audio = Path(folder, "v.mp4"), Path(folder, "a.m4a")
            video.write_bytes(b"x" * 800)
            audio.write_bytes(b"x" * 200)
            tracker = runner.ProgressTracker(None, None, sent.append)
            tracker.hook(
                {"status": "finished", "downloaded_bytes": 800, "info_dict": {"format_id": "1", "vcodec": "h264"}}
            )
            info = {"filepath": str(Path(folder, "out.mp4")), "__files_to_merge": [str(video), str(audio)]}
            tracker.postprocessor_hook({"status": "started", "postprocessor": "Merger", "info_dict": info})
            Path(folder, "out.temp.mp4").write_bytes(b"x" * 500)
            limit = time.monotonic() + 3
            while sent[-1]["progress"] != 50.0 and time.monotonic() < limit:
                time.sleep(0.01)
            tracker.close()
        self.assertEqual((sent[-1]["phase"], sent[-1]["progress"]), ("merging", 50.0))
        self.assertTrue(sent[-1]["total_estimated"])

    def test_closing_after_a_failed_merge_stops_the_watcher(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder, "v.mp4")
            source.write_bytes(b"x")
            tracker = runner.ProgressTracker(None, None, lambda state: None)
            before = threading.active_count()
            tracker.postprocessor_hook(
                {
                    "status": "started",
                    "postprocessor": "Merger",
                    "info_dict": {"filepath": str(Path(folder, "out.mp4")), "__files_to_merge": [str(source)]},
                }
            )
            tracker.close()
        self.assertEqual(threading.active_count(), before)

    def test_real_yt_dlp_merger_hands_the_tracker_what_it_needs(self):
        """Contract with yt-dlp: an update renaming these keys would make the percentage disappear."""
        if not ffmpeg_available():
            self.skipTest("FFmpeg introuvable")
        seen = []
        with tempfile.TemporaryDirectory() as folder:
            video, audio, output = (str(Path(folder, n)) for n in ("v.mp4", "a.m4a", "out.mp4"))
            for target, source in ((video, "color=s=64x64:d=1"), (audio, "sine=d=1")):
                subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", source, target], check=True)
            with YoutubeDL({"quiet": True, "postprocessor_hooks": [seen.append]}) as ydl:
                ydl.run_pp(
                    FFmpegMergerPP(ydl),
                    {
                        "filepath": output,
                        "ext": "mp4",
                        "__files_to_merge": [video, audio],
                        "requested_formats": [
                            {"vcodec": "h264", "acodec": "none", "protocol": "https", "filepath": video},
                            {"vcodec": "none", "acodec": "aac", "protocol": "https", "filepath": audio},
                        ],
                    },
                )
            self.assertTrue(Path(output).is_file())
        started = next(d for d in seen if d["status"] == "started")
        self.assertEqual(started["info_dict"]["filepath"], output)
        self.assertEqual(started["info_dict"]["__files_to_merge"], [video, audio])


class StreamKindsTests(SimpleTestCase):
    """Stream kinds published for the step list of the web UI."""

    def test_plan_publishes_the_chosen_stream_kinds(self):
        tracker = runner.ProgressTracker("steps-job", sink=lambda fields: None)
        self.addCleanup(runner._stream_kinds.pop, "steps-job", None)
        self.assertEqual(runner.stream_kinds("steps-job"), [])
        tracker.plan(
            {
                "requested_formats": [
                    {"format_id": "137", "vcodec": "avc1", "acodec": "none"},
                    {"format_id": "140", "vcodec": "none", "acodec": "mp4a"},
                ]
            }
        )
        self.assertEqual(runner.stream_kinds("steps-job"), ["audio", "video"])
