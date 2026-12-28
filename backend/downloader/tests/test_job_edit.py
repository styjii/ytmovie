from django.test import Client

from downloader.services import files
from downloader.models import DownloadJob
from downloader.services import runner

from .helpers import login
from .test_waitlist import WaitlistTestCase, post


class JobEditTests(WaitlistTestCase):
    def setUp(self):
        super().setUp()
        item = self.add("aaaaaaaaaaa")
        post(self.client, f"/api/waitlist/{item['id']}/start/")
        self.job = DownloadJob.objects.get()
        self.url = f"/api/downloads/{self.job.pk}/edit/"

    def set_status(self, status):
        DownloadJob.objects.filter(pk=self.job.pk).update(status=status)
        runner._active.clear()

    def patch(self, client, body):
        return client.patch(self.url, body, content_type="application/json")

    def test_edit_saves_without_starting_and_drops_old_partials(self):
        self.set_status("failed")
        data = self.client.get(self.url).json()
        folder = self.dir / files.user_dir_name(self.user.pk)
        folder.mkdir(exist_ok=True)
        partial = folder / f"{data['values']['filename']}.mp4.part"
        partial.touch()
        profile = next(p for p in data["analysis"]["profiles"] if p["key"] != data["values"]["profile"])
        response = self.patch(
            self.client,
            {
                "analysis_id": data["analysis"]["analysis_id"],
                "profile": profile["key"],
                "resolution": profile["resolutions"][0]["value"],
                "filename": "Nouveau nom",
            },
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.job.refresh_from_db()
        self.assertEqual((self.job.status, self.job.options["filename"]), ("failed", "Nouveau nom"))
        self.assertEqual(self.job.options["profile"], profile["key"])
        self.assertFalse(partial.exists())

    def test_only_cancelled_or_failed_jobs_of_the_owner(self):
        self.assertEqual(self.client.get(self.url).status_code, 409)
        self.set_status("cancelled")
        other = Client()
        login(other, "bob")
        self.assertEqual(other.get(self.url).status_code, 404)
        self.assertEqual(self.patch(other, {}).status_code, 404)
        self.assertIn(Client().get(self.url).status_code, (401, 403))
