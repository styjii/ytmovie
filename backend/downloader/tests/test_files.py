"""Produced files: collection and access control."""

import os
import tempfile
import time
from pathlib import Path

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, override_settings

from downloader.services import files


class FileTestCase(SimpleTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = Path(folder.name).resolve()
        self.root = self.base / "videos"
        self.root.mkdir()
        override = override_settings(YTMOVIE_DIR=str(self.root))
        override.enable()
        self.addCleanup(override.disable)

    def make(self, name, content=b"x"):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path


class CollectFilesTests(FileTestCase):
    def names(self, info, **kwargs):
        return [e["name"] for e in files.collect_files(info, "abc", kwargs.pop("since", time.time()), **kwargs)]

    def test_video_comes_before_subtitles_and_partial_files_are_ignored(self):
        video, sub, part = self.make("b.mp4"), self.make("a.fr.srt"), self.make("c.mp4.part")
        info = {
            "requested_downloads": [
                {"filepath": str(video), "requested_subtitles": {"fr": {"filepath": str(sub)}}},
                {"filepath": str(part)},
            ]
        }
        self.assertEqual(self.names(info), ["b.mp4", "a.fr.srt"])

    def test_fallback_finds_recent_files_with_the_chosen_name(self):
        self.make("Film.mp4")
        self.make("Filmographie.mp4")
        old = self.make("Film.webm")
        os.utime(old, (time.time() - 3600,) * 2)
        self.assertEqual(self.names({}, stem="Film"), ["Film.mp4"])

    def test_fallback_without_name_uses_the_video_id(self):
        self.make("Titre [abc].mp4")
        self.make("Autre [zzz].mp4")
        self.assertEqual(self.names({}), ["Titre [abc].mp4"])

    def test_files_outside_the_download_folder_are_never_listed(self):
        outside = self.base / "secret.mp4"
        outside.write_bytes(b"x")
        self.assertEqual(self.names({"requested_downloads": [{"filepath": str(outside)}]}), [])


class ResolveDownloadFileTests(FileTestCase, TestCase):
    def setUp(self):
        super().setUp()
        User.objects.create_user("moi", pk=1)

    def test_owner_and_root_files_are_accessible(self):
        mine, legacy = self.make("u1/a.mp4"), self.make("old.mp4")
        self.assertEqual(files.resolve_download_file("u1/a.mp4", 1), mine)
        self.assertEqual(files.resolve_download_file("old.mp4", 1), legacy)

    def test_traversal_other_account_and_missing_files_are_refused(self):
        self.make("u2/b.mp4")
        (self.base / "secret").write_bytes(b"x")
        for name in ("../secret", str(self.base / "secret"), "u2/b.mp4", "u1/../u2/b.mp4", "absent.mp4", "a\0b"):
            with self.subTest(name=name):
                self.assertIsNone(files.resolve_download_file(name, 1))
