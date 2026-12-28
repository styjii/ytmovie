"""Folders by username: assignment, isolation, former "u<id>" folders."""

import io
import tempfile
from pathlib import Path

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, override_settings

from downloader.models import DownloadJob
from downloader.services import files


class UserFolderTests(TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        override = override_settings(YTMOVIE_DIR=self.root)
        override.enable()
        self.addCleanup(override.disable)
        self.alice = User.objects.create_user("alice")

    def make(self, name):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
        return path

    def test_folder_uses_username_and_survives_renaming(self):
        self.assertEqual(files.destination_for(self.alice.pk), self.root / "alice")
        self.alice.username = "autre"
        self.alice.save()
        self.assertEqual(files.user_dir_name(self.alice.pk), "alice")

    def test_folder_names_are_never_shared(self):
        files.user_dir_name(self.alice.pk)
        self.assertEqual(files.user_dir_name(User.objects.create_user("Alice").pk), "Alice-2")
        self.alice.delete()
        self.assertEqual(files.user_dir_name(User.objects.create_user("alice").pk), "alice-3")

    def test_existing_content_and_reserved_names_are_not_taken_over(self):
        self.make("bob/x.mp4")
        self.assertEqual(files.user_dir_name(User.objects.create_user("bob").pk), "bob-2")
        self.assertEqual(files.user_dir_name(User.objects.create_user("u1").pk), "u1-2")
        self.assertEqual(files.safe_dir_name(".."), "compte")
        self.assertEqual(files.safe_dir_name("CON"), "CON_")

    def test_access_is_limited_to_own_folders(self):
        legacy = files.legacy_dir_name(self.alice.pk)
        files.user_dir_name(self.alice.pk)
        for name in ("alice/a.mp4", f"{legacy}/b.mp4", "carol/c.mp4"):
            self.make(name)
        self.assertIsNotNone(files.resolve_download_file("alice/a.mp4", self.alice.pk))
        self.assertIsNotNone(files.resolve_download_file(f"{legacy}/b.mp4", self.alice.pk))
        self.assertIsNone(files.resolve_download_file("carol/c.mp4", self.alice.pk))

    def test_partial_files_follow_a_retry(self):
        legacy = files.legacy_dir_name(self.alice.pk)
        self.make(f"{legacy}/Film.mp4.part")
        self.make(f"{legacy}/Film.mp4")
        files.adopt_partials(self.alice.pk, "Film")
        self.assertTrue((self.root / "alice/Film.mp4.part").is_file())
        self.assertTrue((self.root / legacy / "Film.mp4").is_file())

    def test_migration_is_a_dry_run_unless_applied(self):
        legacy = files.legacy_dir_name(self.alice.pk)
        self.make(f"{legacy}/a.mp4")
        job = DownloadJob.objects.create(
            owner=self.alice,
            video_id="abc",
            url="https://youtu.be/abc",
            options={},
            status="done",
            files=[{"name": f"{legacy}/a.mp4", "size": 1, "kind": "video"}],
        )
        call_command("migrate_user_folders", verbosity=0, stdout=io.StringIO())
        self.assertTrue((self.root / legacy / "a.mp4").is_file())
        call_command("migrate_user_folders", apply=True, stdout=io.StringIO())
        job.refresh_from_db()
        self.assertEqual(job.files[0]["name"], "alice/a.mp4")
        self.assertFalse((self.root / legacy).exists())
