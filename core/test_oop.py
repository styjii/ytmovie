"""Tests des classes de `core/` : profils (abstraction, polymorphisme) et dossier de destination."""

from __future__ import annotations

from pathlib import Path
from unittest import TestCase

from core.filenames import DestinationDirectory
from core.formats import PROFILES, AutoProfile, CodecProfile, Profile


class ProfileTests(TestCase):
    def test_profile_is_abstract(self):
        with self.assertRaises(TypeError):
            Profile("k", "l", None)  # pyright: ignore[reportAbstractUsage]  (c'est justement ce que le test vérifie)

    def test_each_profile_builds_its_own_selector_and_merge_args(self):
        mp4, auto = PROFILES["mp4"], PROFILES["auto"]
        self.assertIsInstance(mp4, CodecProfile)
        self.assertIsInstance(auto, AutoProfile)
        self.assertIn("avc1", mp4.format_selector(720, None))
        self.assertNotIn("avc1", auto.format_selector(720, None))
        self.assertEqual(mp4.merge_args(), ["--merge-output-format", "mp4"])
        self.assertEqual(auto.merge_args(), [])


class DestinationDirectoryTests(TestCase):
    def test_path_and_string_form(self):
        directory = DestinationDirectory("/tmp/x")
        self.assertEqual(directory.path, Path("/tmp/x"))
        self.assertEqual(str(directory), "/tmp/x")
