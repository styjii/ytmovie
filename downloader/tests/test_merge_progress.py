"""Pourcentage estimé pendant la fusion."""

import tempfile
import time
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase

from downloader.services import runner


class MergeProgressTests(SimpleTestCase):
    def test_progress_follows_temporary_file(self):
        sent = []
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(runner, "MERGE_POLL_SECONDS", 0.01):
            video, audio = Path(folder, "v.mp4"), Path(folder, "a.m4a")
            video.write_bytes(b"x" * 800)
            audio.write_bytes(b"x" * 200)
            tracker = runner.ProgressTracker(None, None, sent.append)
            tracker.hook({"status": "finished", "downloaded_bytes": 800, "info_dict": {"format_id": "1", "vcodec": "h264"}})
            info = {"filepath": str(Path(folder, "out.mp4")), "__files_to_merge": [str(video), str(audio)]}
            tracker.postprocessor_hook({"status": "started", "postprocessor": "Merger", "info_dict": info})
            Path(folder, "out.temp.mp4").write_bytes(b"x" * 500)
            limit = time.monotonic() + 3
            while sent[-1]["progress"] != 50.0 and time.monotonic() < limit:
                time.sleep(0.01)
            tracker.close()
        self.assertEqual((sent[-1]["phase"], sent[-1]["progress"]), ("merging", 50.0))
        self.assertTrue(sent[-1]["total_estimated"])
