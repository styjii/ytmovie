"""MP4 (H.264 + AAC) check and conversion, tried on real videos produced by FFmpeg."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from core import mediacheck

FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


@unittest.skipUnless(FFMPEG, "FFmpeg requis")
class MediaCheckTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)

    def make(self, name, *args):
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
                "sine=frequency=440:duration=2",
                *args,
                str(self.dir / name),
            ],
            check=True,
        )
        return self.dir / name

    def streams(self, path):
        info = mediacheck.probe(path)
        return info.video_codec, info.pixel_format, info.audio_codec

    def test_verdicts(self):
        cases = {
            "ok.mp4": (("-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac"), True, []),
            "yuv444.mp4": (("-c:v", "libx264", "-pix_fmt", "yuv444p", "-c:a", "aac"), False, ["vidéo h264 yuv444p"]),
            "opus.mp4": (
                ("-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "libopus", "-strict", "-2"),
                False,
                ["audio opus"],
            ),
            "vp9.webm": (
                ("-c:v", "libvpx-vp9", "-c:a", "libopus"),
                False,
                ["conteneur autre que MP4", "vidéo vp9", "audio opus"],
            ),
            "silent.mp4": (("-an", "-c:v", "libx264", "-pix_fmt", "yuv420p"), True, []),  # pas d'audio : conforme
        }
        for name, (args, compatible, problems) in cases.items():
            with self.subTest(name=name):
                verdict = mediacheck.check(self.make(name, *args))
                self.assertEqual((verdict.compatible, verdict.problems), (compatible, problems))

    def test_compliant_file_is_not_touched(self):
        path = self.make("ok.mp4", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart")
        before = path.read_bytes()
        outcome = mediacheck.ensure_mp4(path)
        self.assertEqual((outcome.path, outcome.changed, outcome.notes), (path, False, []))
        self.assertEqual(path.read_bytes(), before)

    def test_video_is_copied_and_only_the_audio_is_converted_when_that_is_enough(self):
        path = self.make("a.mp4", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "libopus", "-strict", "-2")
        with mock.patch.object(mediacheck, "_command", wraps=mediacheck._command) as command:
            outcome = mediacheck.ensure_mp4(path)
        args = command.call_args.args
        built = mediacheck._command(*args)
        self.assertEqual(built[built.index("-c:v") + 1], "copy")  # image intacte
        self.assertEqual(built[built.index("-c:a") + 1], "aac")
        self.assertEqual(self.streams(outcome.path), ("h264", "yuv420p", "aac"))

    def build(self, name, *args, **kwargs):
        path = self.make(name, *args)
        info = mediacheck.probe(path)
        return mediacheck._command(path, self.dir / "out.mp4", info, mediacheck.check(path, info), **kwargs)

    def test_threads_and_preset_apply_to_the_video_encoder_only(self):
        reencode = self.build("v.webm", "-c:v", "libvpx-vp9", "-c:a", "libopus", threads=3, preset="veryfast")
        self.assertEqual(reencode[reencode.index("-preset") + 1], "veryfast")
        positions = [i for i, a in enumerate(reencode) if a == "-threads"]
        self.assertEqual(len(positions), 2)  # decoder (before -i) and encoder (after)
        self.assertLess(positions[0], reencode.index("-i"))
        self.assertGreater(positions[1], reencode.index("-i"))
        self.assertTrue(all(reencode[i + 1] == "3" for i in positions))
        # a plain stream copy has no encoder or threads to tune
        copy = self.build(
            "c.mp4", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "libopus", "-strict", "-2", threads=3
        )
        self.assertNotIn("-threads", copy)

    def test_default_command_is_unchanged_apart_from_the_faster_preset(self):
        default = self.build("v.webm", "-c:v", "libvpx-vp9", "-c:a", "libopus")
        self.assertNotIn("-threads", default)  # FFmpeg decides, as before
        self.assertEqual(default[default.index("-preset") + 1], mediacheck.DEFAULT_PRESET)
        self.assertEqual(default[default.index("-crf") + 1], "20")  # quality: unchanged

    def test_conversion_with_limited_threads_gives_a_compliant_mp4(self):
        path = self.make("t.webm", "-c:v", "libvpx-vp9", "-c:a", "libopus")
        outcome = mediacheck.ensure_mp4(path, threads=2, preset="veryfast")
        self.assertEqual(self.streams(outcome.path), ("h264", "yuv420p", "aac"))
        self.assertTrue(mediacheck.has_faststart(outcome.path))

    def test_conversion_reports_progress_and_replaces_the_source(self):
        path = self.make("v.webm", "-c:v", "libvpx-vp9", "-c:a", "libopus")
        seen, started = [], []
        outcome = mediacheck.ensure_mp4(path, progress=seen.append, on_conversion=started.append)
        self.assertEqual(outcome.path, self.dir / "v.mp4")
        self.assertFalse(path.exists())
        self.assertEqual(self.streams(outcome.path), ("h264", "yuv420p", "aac"))
        self.assertEqual(started, [["conteneur autre que MP4", "vidéo vp9", "audio opus"]])
        self.assertTrue(all(0 <= v < 100 for v in seen), seen)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["v.mp4"])

    def test_odd_dimensions_are_made_even_for_h264(self):
        path = self.dir / "odd.webm"
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "testsrc=size=321x241:rate=25:duration=1",
                "-c:v",
                "libvpx-vp9",
                str(path),
            ],
            check=True,
        )
        outcome = mediacheck.ensure_mp4(path)
        self.assertEqual(self.streams(outcome.path), ("h264", "yuv420p", None))

    def test_unreadable_and_empty_files(self):
        junk = self.dir / "junk.mp4"
        junk.write_bytes(b"pas une video" * 100)
        with self.assertRaises(mediacheck.MediaError):
            mediacheck.ensure_mp4(junk)
        self.assertTrue(junk.exists())  # never deleted on failure

    def test_cancellation_kills_ffmpeg_and_removes_the_partial_file(self):
        path = self.make("v.webm", "-c:v", "libvpx-vp9", "-c:a", "libopus")
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(mediacheck.MediaCancelled):
            mediacheck.ensure_mp4(path, cancel=cancel)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["v.webm"])

    def test_missing_tools_are_reported_distinctly(self):
        path = self.make("ok.mp4", "-c:v", "libx264", "-pix_fmt", "yuv420p")
        with mock.patch("shutil.which", return_value=None), self.assertRaises(mediacheck.MediaToolMissing):
            mediacheck.ensure_mp4(path)

    def test_faststart_detection(self):
        path = self.dir / "boxes.mp4"

        def box(kind, size):
            return size.to_bytes(4, "big") + kind + b"\0" * (size - 8)

        path.write_bytes(box(b"ftyp", 24) + box(b"moov", 40) + box(b"mdat", 64))
        self.assertTrue(mediacheck.has_faststart(path))
        path.write_bytes(box(b"ftyp", 24) + box(b"mdat", 64) + box(b"moov", 40))
        self.assertFalse(mediacheck.has_faststart(path))
