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

from downloader.services import runner, steps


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


class StepHistoryTests(SimpleTestCase):
    """Step history published to the web UI."""

    FORMATS = {
        "requested_formats": [
            {"format_id": "137", "vcodec": "avc1", "acodec": "none"},
            {"format_id": "140", "vcodec": "none", "acodec": "mp4a"},
        ]
    }

    @staticmethod
    def statuses(history):
        return [(step["key"], step["status"]) for step in history]

    def test_only_the_needed_steps_are_planned(self):
        tracker = runner.ProgressTracker(None, sink=lambda fields: None)
        tracker.plan(self.FORMATS)
        self.assertEqual([s["key"] for s in tracker.steps.snapshot()], ["video", "audio", "merge"])
        single = runner.ProgressTracker(None, sink=lambda fields: None)
        single.plan({"format_id": "18", "vcodec": "avc1", "acodec": "mp4a"})
        self.assertEqual([s["key"] for s in single.steps.snapshot()], ["video"])

    def test_each_stream_has_its_own_measured_percentage(self):
        sent = []
        tracker = runner.ProgressTracker(None, sink=sent.append)
        tracker.plan(self.FORMATS)
        tracker.hook(
            {"status": "downloading", "downloaded_bytes": 25, "total_bytes": 100, "info_dict": {"format_id": "137"}}
        )
        self.assertEqual(sent[-1]["steps"][0], {"key": "video", "status": "active", "progress": 25.0})

    def test_conversion_sends_the_final_check_back_to_waiting(self):
        log = steps.StepLog()
        log.add("init", "finalize")
        log.start("finalize")
        log.start("convert")
        self.assertEqual(self.statuses(log.snapshot())[1:], [("convert", "active"), ("finalize", "pending")])

    def test_interruption_marks_the_running_step_as_failed(self):
        log = steps.StepLog()
        log.add("init", "extract", "finalize")
        log.start("extract")
        self.assertEqual(
            self.statuses(steps.interrupted(log.snapshot())),
            [("init", "pending"), ("extract", "failed"), ("finalize", "pending")],
        )
