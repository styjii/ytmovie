"""Deleting failed or cancelled downloads: history, files on disk and waiting list."""

import tempfile
import threading
from datetime import timedelta
from pathlib import Path
from unittest import mock

from django.test import Client, TestCase, override_settings
from django.utils import timezone

from downloader.models import DownloadJob, WaitingItem
from downloader.services import runner
from downloader.services.files import destination_for

from .helpers import login, start_patches

VIDEO_ID = "dQw4w9WgXcQ"
LEFTOVERS = [
    "Film.mp4.part",
    "Film.mp4.ytdl",
    "Film.f137.mp4",
    "Film.f251.webm.part-Frag3",
    "Film.temp.mp4",
    "Film.mp4.convert.part",
    "Film.fr.vtt",
]


class DeleteDownloadTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        start_patches(self, override_settings(YTMOVIE_DIR=Path(self.tmp.name)))
        self.client = Client()
        self.user = login(self.client)
        self.folder = destination_for(self.user.pk)
        self.folder.mkdir(parents=True)

    def job(self, status="failed", name="Film", ran=0, **fields):
        return DownloadJob.objects.create(
            owner=fields.pop("owner", self.user),
            video_id=VIDEO_ID,
            url=f"https://www.youtube.com/watch?v={VIDEO_ID}",
            status=status,
            options={"filename": name},
            started_at=timezone.now() + timedelta(seconds=ran),
            **fields,
        )

    def write(self, *names):
        for name in names:
            (self.folder / name).write_bytes(b"x")

    def files(self):
        return sorted(p.name for p in self.folder.iterdir())

    def delete(self, job):
        return self.client.delete(f"/api/downloads/{job.pk}/")

    def test_failed_and_cancelled_downloads_are_removed_with_their_files(self):
        for status in ("failed", "cancelled"):
            job = self.job(status)
            self.write(*LEFTOVERS, "Autre.mp4", "Film notes.txt", "Film.txt")
            self.assertEqual(self.delete(job).status_code, 200)
            self.assertEqual(self.files(), ["Autre.mp4", "Film notes.txt", "Film.txt"])
            self.assertFalse(DownloadJob.objects.filter(pk=job.pk).exists())

    def test_done_and_active_downloads_are_refused(self):
        self.write("Film.mp4.part")
        for status in ("done", "pending", "running"):
            job = self.job(status)
            with mock.patch.dict(runner._active, {str(job.pk): threading.Event()}):
                response = self.delete(job)
            self.assertEqual((response.status_code, response.json()["error"]["code"]), (409, "not_deletable"))
        self.assertEqual(self.files(), ["Film.mp4.part"])

    def test_another_accounts_download_is_not_found(self):
        job = self.job()
        self.write("Film.mp4.part")
        other = Client()
        login(other, "bob")
        self.assertEqual(other.delete(f"/api/downloads/{job.pk}/").status_code, 404)
        self.assertEqual(self.files(), ["Film.mp4.part"])

    def test_files_of_a_finished_download_with_the_same_name_are_kept(self):
        job = self.job()
        self.job("done", ran=60, files=[{"name": f"{self.folder.name}/Film.mp4", "size": 1, "kind": "video"}])
        self.write("Film.mp4", "Film.mp4.part")
        self.assertEqual(self.delete(job).status_code, 200)
        self.assertEqual(self.files(), ["Film.mp4"])

    def test_shared_partial_files_go_with_the_download_that_ran_last(self):
        first, last = self.job(), self.job("cancelled", ran=60)
        self.write("Film.mp4.part")
        self.delete(first)
        self.assertEqual(self.files(), ["Film.mp4.part"])
        self.delete(last)
        self.assertEqual(self.files(), [])

    def test_files_of_a_longer_name_are_kept(self):
        job = self.job()
        self.job(name="Film.fr", ran=60)
        self.write("Film.mp4.part", "Film.fr.mp4.part")
        self.delete(job)
        self.assertEqual(self.files(), ["Film.fr.mp4.part"])

    def test_linked_waiting_item_is_removed(self):
        job = self.job()
        WaitingItem.objects.create(owner=self.user, position=0, video_id=VIDEO_ID, url=job.url, job=job)
        self.delete(job)
        self.assertFalse(WaitingItem.objects.exists())

    def test_download_stays_when_a_file_cannot_be_deleted(self):
        job = self.job()
        self.write("Film.mp4.part")
        with mock.patch.object(Path, "unlink", side_effect=PermissionError("refusé")), self.assertLogs("ytmovie"):
            response = self.delete(job)
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (500, "delete_failed"))
        self.assertTrue(DownloadJob.objects.filter(pk=job.pk).exists())
