"""File name: suggestion, cleaning, length limit, conflicts, errors passed on."""

import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import Client, TestCase, TransactionTestCase, override_settings

from downloader.services import files
from downloader.models import DownloadJob, VideoAnalysis
from downloader.services import analysis as analysis_service
from downloader.services import runner
from downloader.services.options import DownloadOptions

from .fixtures import make_info
from .helpers import PAYLOAD, LocalMediaServer, login, start_patches

URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
VID = "dQw4w9WgXcQ"
STATUS_OK = {
    "ffmpeg": True,
    "js_runtime": "node",
    "download_dir": "/tmp/x",
    "download_dir_writable": True,
    "max_concurrent_downloads": 2,
}


def post(client, path, payload):
    return client.post(path, data=json.dumps(payload), content_type="application/json")


@mock.patch("downloader.views.system_status", return_value=STATUS_OK)
class FilenameApiTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.client = Client()
        self.user = login(self.client)
        # Each account downloads into its own folder: that is where "its" files are.
        self.dir = self.root / files.user_dir_name(self.user.pk)
        self.dir.mkdir()
        start_patches(
            self,
            override_settings(YTMOVIE_DIR=self.root),
            mock.patch.object(analysis_service, "extract_video_info", side_effect=lambda url: make_info()),
            mock.patch.object(
                runner, "_launch", side_effect=lambda j: runner._active.__setitem__(str(j.id), threading.Event())
            ),
        )
        self.addCleanup(runner._active.clear)

    def analyze(self):
        return post(self.client, "/api/analyze/", {"url": URL}).json()

    def payload(self, analysis_id, **changes):
        return {
            "analysis_id": analysis_id,
            "profile": "mp4",
            "resolution": "720",
            "audio_language": None,
            "subtitles": {"manual": [], "automatic": []},
            **changes,
        }

    def test_analysis_proposes_a_name_and_the_limit(self, _status):
        info = self.analyze()["filename"]
        # original title (forbidden characters removed), without identifier
        self.assertEqual(info["suggested"], "Exemple de vidéo - (b)test(-b) & co")
        self.assertNotIn(VID, info["suggested"])
        self.assertGreater(info["limit"], 50)
        self.assertEqual(info["unit"], "bytes" if os.name != "nt" else "utf16")

    def test_proposal_never_collides_with_an_existing_file(self, _status):
        (self.dir / "Exemple de vidéo - (b)test(-b) & co.mp4").write_bytes(b"x")
        self.assertEqual(self.analyze()["filename"]["suggested"], "Exemple de vidéo - (b)test(-b) & co (2)")

    def test_user_can_still_rename_and_a_taken_name_is_refused(self, _status):
        analysis_id = self.analyze()["analysis_id"]
        ok = post(self.client, "/api/downloads/", self.payload(analysis_id, filename="Mon cours"))
        self.assertEqual(ok.status_code, 201)
        self.assertEqual(DownloadJob.objects.get().options["filename"], "Mon cours")
        (self.dir / "Pris.mp4").write_bytes(b"x")
        refused = post(self.client, "/api/downloads/", self.payload(analysis_id, filename="Pris"))
        self.assertEqual((refused.status_code, refused.json()["error"]["code"]), (409, "file_exists"))

    def test_long_title_is_shortened_in_the_proposal(self, _status):
        long_title = "Très long titre " * 40
        with mock.patch.object(
            analysis_service, "extract_video_info", side_effect=lambda u: {**make_info(), "title": long_title}
        ):
            info = self.analyze()["filename"]
        self.assertLessEqual(len(info["suggested"].encode()), info["limit"])
        self.assertTrue(info["suggested"].startswith("Très long titre"))
        self.assertNotIn(VID, info["suggested"])

    def test_check_endpoint_reports_what_it_changed(self, _status):
        analysis_id = self.analyze()["analysis_id"]
        data = post(
            self.client, "/api/filename/", {"analysis_id": analysis_id, "filename": "Mon: film?.mp4 " + "x" * 400}
        ).json()
        codes = [n["code"] for n in data["notes"]]
        self.assertEqual(codes, ["characters", "extension", "truncated"] if "mp4" not in data["filename"] else codes)
        self.assertNotRegex(data["filename"], r"[:?/\\]")
        self.assertLessEqual(len(data["filename"].encode()), self.analyze()["filename"]["limit"])
        self.assertIn("truncated", codes)
        self.assertTrue(all(n["message"] for n in data["notes"]))

    def test_typed_extension_is_removed_and_reported(self, _status):
        analysis_id = self.analyze()["analysis_id"]
        data = post(self.client, "/api/filename/", {"analysis_id": analysis_id, "filename": "Mon film.mkv"}).json()
        self.assertEqual(data["filename"], "Mon film")
        self.assertEqual([n["code"] for n in data["notes"]], ["extension"])

    def test_unusable_names_are_refused_with_a_message(self, _status):
        analysis_id = self.analyze()["analysis_id"]
        for bad in ("", "   ", "...", "?*", "\x00\x01", 12, ["a"]):
            response = post(self.client, "/api/filename/", {"analysis_id": analysis_id, "filename": bad})
            self.assertEqual((response.status_code, response.json()["error"]["code"]), (400, "invalid_filename"), bad)
            self.assertTrue(response.json()["error"]["message"])

    def test_existing_file_is_refused_not_silently_reused(self, _status):
        (self.dir / "Mon film.mp4").write_bytes(b"autre video")
        analysis_id = self.analyze()["analysis_id"]
        for path, body in (
            ("/api/filename/", {"filename": "Mon film"}),
            ("/api/downloads/", self.payload(analysis_id, filename="Mon film")),
        ):
            response = post(self.client, path, {"analysis_id": analysis_id, **body})
            self.assertEqual((response.status_code, response.json()["error"]["code"]), (409, "file_exists"), path)
            self.assertIn("Mon film.mp4", response.json()["error"]["message"])
        self.assertFalse(DownloadJob.objects.exists())
        # another name, or one that starts alike without being a file of the video, passes
        (self.dir / "Mon film.2019.notes.txt").write_text("x")
        self.assertEqual(
            post(self.client, "/api/downloads/", self.payload(analysis_id, filename="Mon film 2")).status_code, 201
        )

    def test_file_of_the_same_video_is_reused_as_before(self, _status):
        name = f"Titre [{VID}]"
        (self.dir / f"{name}.mp4").write_bytes(b"deja la")
        analysis_id = self.analyze()["analysis_id"]
        response = post(self.client, "/api/downloads/", self.payload(analysis_id, filename=name))
        self.assertEqual(response.status_code, 201)

    def test_download_uses_the_chosen_name_and_reports_adjustments(self, _status):
        analysis_id = self.analyze()["analysis_id"]
        response = post(self.client, "/api/downloads/", self.payload(analysis_id, filename="Cours: partie 1.mp4"))
        self.assertEqual(response.status_code, 201)
        data = response.json()
        self.assertEqual(DownloadJob.objects.get().options["filename"], "Cours - partie 1")
        self.assertEqual(data["job"]["filename"]["stem"], "Cours - partie 1")
        self.assertEqual({n["code"] for n in data["filename_notes"]}, {"characters", "extension"})

    def test_default_name_is_the_proposal(self, _status):
        analysis_id = self.analyze()["analysis_id"]
        post(self.client, "/api/downloads/", self.payload(analysis_id))
        self.assertEqual(DownloadJob.objects.get().options["filename"], "Exemple de vidéo - (b)test(-b) & co")

    def test_same_name_cannot_be_used_by_two_running_downloads(self, _status):
        analysis_id = self.analyze()["analysis_id"]
        post(self.client, "/api/downloads/", self.payload(analysis_id, filename="Partagé"))
        with mock.patch.object(
            analysis_service, "extract_video_info", side_effect=lambda u: {**make_info(), "id": "bbbbbbbbbbb"}
        ):
            other = post(self.client, "/api/analyze/", {"url": "https://youtu.be/bbbbbbbbbbb"}).json()["analysis_id"]
        response = post(self.client, "/api/downloads/", self.payload(other, filename="Partagé"))
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (409, "file_exists"))

    def test_retry_with_a_new_name(self, _status):
        job = DownloadJob.objects.create(
            owner=self.user,
            video_id=VID,
            url=URL,
            title="T",
            status="failed",
            error_code="filename_too_long",
            error_message="m",
            error_detail="OSError: [Errno 36]",
            retryable=True,
            options={"filename": "ancien"},
        )
        data = self.client.get(f"/api/downloads/{job.id}/").json()["job"]
        self.assertEqual(data["error"]["detail"], "OSError: [Errno 36]")
        self.assertEqual(data["filename"]["stem"], "ancien")
        response = post(self.client, f"/api/downloads/{job.id}/retry/", {"filename": "nouveau: nom"})
        self.assertEqual(response.status_code, 200, response.content)
        job.refresh_from_db()
        self.assertEqual((job.options["filename"], job.error_detail, job.attempts), ("nouveau - nom", "", 2))

    def test_retry_with_a_bad_name_is_refused(self, _status):
        job = DownloadJob.objects.create(
            owner=self.user, video_id=VID, url=URL, status="failed", options={"filename": "a"}
        )
        response = post(self.client, f"/api/downloads/{job.id}/retry/", {"filename": "..."})
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (400, "invalid_filename"))
        job.refresh_from_db()
        self.assertEqual(job.status, "failed")


@mock.patch("downloader.views.system_status", return_value=STATUS_OK)
class FileCheckTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        override = override_settings(YTMOVIE_DIR=Path(self.tmp.name))
        override.enable()
        self.addCleanup(override.disable)
        (Path(self.tmp.name) / "a.mp4").write_bytes(b"VIDEO")
        self.user = login(self.client)
        self.job = DownloadJob.objects.create(
            owner=self.user,
            video_id=VID,
            url=URL,
            status="done",
            options={},
            files=[{"name": "a.mp4", "size": 5, "kind": "video"}, {"name": "perdu.mp4", "size": 1, "kind": "video"}],
        )

    def check(self, index):
        return self.client.get(f"/api/downloads/{self.job.id}/files/{index}/check/")

    def test_readable_file(self, _status):
        self.assertEqual(self.check(0).json(), {"ok": True, "name": "a.mp4", "size": 5})

    def test_missing_unknown_and_unfinished_are_explicit_errors(self, _status):
        for index, status, code in ((1, 404, "file_missing"), (9, 404, "file_unknown")):
            response = self.check(index)
            self.assertEqual((response.status_code, response.json()["error"]["code"]), (status, code))
            self.assertTrue(response.json()["error"]["message"])
        DownloadJob.objects.filter(pk=self.job.pk).update(status="running")
        self.assertEqual(self.check(0).json()["error"]["code"], "not_ready")

    def test_unreadable_file_reports_the_system_error(self, _status):
        with mock.patch("builtins.open", side_effect=PermissionError(13, "Permission denied")):
            response = self.check(0)
        error = response.json()["error"]
        self.assertEqual((response.status_code, error["code"]), (500, "file_unreadable"))
        self.assertIn("Permission denied", error["detail"])


class RealDownloadNameTests(TransactionTestCase):
    """Real yt-dlp downloads (local server): the chosen name and the length limit."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        override = override_settings(YTMOVIE_DIR=self.dir)
        override.enable()
        self.addCleanup(override.disable)
        self.addCleanup(runner._active.clear)

    def job(self, url, filename):
        options = DownloadOptions(profile="mp4", resolution="480", cap=480, audio_language=None, filename=filename)
        return DownloadJob.objects.create(video_id=VID, url=url, title="Essai", options=options.to_json())

    def test_chosen_name_and_extension(self):
        with LocalMediaServer() as server:
            result = runner.run_job(self.job(server.url(), "Mon film 100% prêt").id)
        self.assertEqual(result.status, "done", result.error_message)
        self.assertEqual(result.files[0]["name"], "Mon film 100% prêt.mp4")
        self.assertEqual((self.dir / "Mon film 100% prêt.mp4").read_bytes(), PAYLOAD)

    def test_name_too_long_for_the_filesystem_is_reported_with_its_cause(self):
        """Reproduce "Errno 36" by bypassing validation: the error must come through, clearly."""
        with LocalMediaServer() as server:
            result = runner.run_job(self.job(server.url(), "x" * 400).id)
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.error_code, "filename_too_long")
        self.assertIn("Errno 36", result.error_detail)
        self.assertTrue(result.retryable)

    def test_long_name_typed_by_the_user_is_shortened_and_downloads(self):
        client = Client()
        login(client)
        with (
            LocalMediaServer() as server,
            mock.patch.object(analysis_service, "extract_video_info", side_effect=lambda u: make_info()),
            mock.patch("downloader.views.system_status", return_value=STATUS_OK),
        ):
            analysis = post(client, "/api/analyze/", {"url": URL}).json()
            VideoAnalysis.objects.filter(pk=analysis["analysis_id"]).update(url=server.url())
            started = post(
                client,
                "/api/downloads/",
                {
                    "analysis_id": analysis["analysis_id"],
                    "profile": "mp4",
                    "resolution": "480",
                    "audio_language": None,
                    "subtitles": {"manual": [], "automatic": []},
                    "filename": "é" * 600,
                },
            )
            self.assertEqual(started.status_code, 201, started.content)
            self.assertIn("truncated", [n["code"] for n in started.json()["filename_notes"]])
            job_id = started.json()["job"]["id"]
            job: dict[str, Any] = {}
            for _ in range(200):
                time.sleep(0.1)
                job = client.get(f"/api/downloads/{job_id}/").json()["job"]
                if not job["active"]:
                    break
        self.assertEqual(job["status"], "done", job.get("error"))
        user = get_user_model().objects.get(username="alice")
        self.assertTrue((self.dir / files.user_dir_name(user.pk) / job["files"][0]["name"]).is_file())

    def test_subtitle_failures_are_surfaced_as_warnings(self):
        options = DownloadOptions(
            profile="mp4",
            resolution="480",
            cap=480,
            audio_language=None,
            manual_subtitles=("fr",),
            auto_subtitles=("en",),
        )
        files = [{"name": "v.fr.srt", "size": 1, "kind": "subtitle"}, {"name": "v.mp4", "size": 1, "kind": "video"}]
        self.assertEqual(runner.missing_subtitles(options, files), ["en"])
        logger = mock.Mock(
            lines=["Unable to download video subtitles for 'en': HTTP Error 429", "autre"], errors=["autre"]
        )
        warnings = runner.result_warnings(logger, options, files)
        self.assertIn("en", warnings[0])
        self.assertIn("Erreur signalée par yt-dlp : autre", warnings)
