"""Vrais téléchargements avec yt-dlp, contre un serveur HTTP local (YouTube n'est pas requis)."""

import json
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock

from django.test import Client, TransactionTestCase, override_settings

from downloader.models import DownloadJob, VideoAnalysis
from downloader.services import analysis as analysis_service
from downloader.services import runner
from downloader.services.options import DownloadOptions

from .fixtures import make_info
from .helpers import PAYLOAD, LocalMediaServer

OPTIONS = DownloadOptions(profile="mp4", resolution="480", cap=480, audio_language=None)
STATUS_OK = {"ffmpeg": True, "js_runtime": None, "download_dir": "", "download_dir_writable": True,
             "max_concurrent_downloads": 2}


class RunnerTestCase(TransactionTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        override = override_settings(YTMOVIE_DIR=self.dir)
        override.enable()
        self.addCleanup(override.disable)
        self.addCleanup(runner._active.clear)

    def make_job(self, url, video_id="dQw4w9WgXcQ", options=OPTIONS):
        return DownloadJob.objects.create(video_id=video_id, url=url, title="Essai", options=options.to_json())


class RunJobTests(RunnerTestCase):
    def test_successful_download_records_file_and_progress(self):
        seen = []
        original = runner.ProgressTracker.hook

        def spy(tracker, d):
            original(tracker, d)
            seen.append(tracker._progress)

        with LocalMediaServer(delay=0.04) as server, mock.patch.object(runner.ProgressTracker, "hook", spy):
            job = self.make_job(server.url())
            result = runner.run_job(job.id)

        self.assertEqual(result.status, "done", result.error_message)
        self.assertEqual(result.progress, 100)
        self.assertIsNotNone(result.started_at)
        self.assertIsNotNone(result.finished_at)
        self.assertEqual(len(result.files), 1)
        entry = result.files[0]
        self.assertEqual(entry["kind"], "video")
        self.assertEqual(entry["size"], len(PAYLOAD))
        self.assertEqual((self.dir / entry["name"]).read_bytes(), PAYLOAD)
        self.assertRegex(entry["name"], r"^.+ \[.+\]\.mp4$")  # modèle « Titre [ID].ext » de la CLI
        self.assertEqual(result.total_bytes, len(PAYLOAD))
        # progression réelle : valeurs intermédiaires, jamais décroissantes
        self.assertTrue(any(0 < v < 100 for v in seen), seen)
        self.assertEqual(seen, sorted(seen))
        self.assertFalse(list(self.dir.glob("*.part")))

    def test_http_error_is_a_failed_retryable_job(self):
        with LocalMediaServer() as server:
            result = runner.run_job(self.make_job(server.url("/boom.mp4")).id)
        self.assertEqual(result.status, "failed")
        self.assertTrue(result.error_message)
        self.assertTrue(result.retryable)
        self.assertEqual(result.files, [])
        self.assertNotIn("/home/", result.error_message)

    def test_unreachable_server_is_reported_as_network_error(self):
        with LocalMediaServer() as server:
            url = server.url()
        result = runner.run_job(self.make_job(url).id)  # le serveur est arrêté
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.error_code, "network")
        self.assertTrue(result.retryable)

    def test_unwritable_destination_fails_cleanly(self):
        blocker = self.dir / "fichier"
        blocker.write_text("x")
        with override_settings(YTMOVIE_DIR=blocker / "sous"), LocalMediaServer() as server:
            result = runner.run_job(self.make_job(server.url()).id)
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.error_code, "destination_error")

    def test_cancellation_stops_the_download(self):
        cancel = threading.Event()
        with LocalMediaServer(delay=0.2) as server:
            job = self.make_job(server.url())
            threading.Timer(1.6, cancel.set).start()
            result = runner.run_job(job.id, cancel)
        self.assertEqual(result.status, "cancelled")
        self.assertTrue(result.retryable)
        self.assertEqual(result.files, [])

    def test_unexpected_exception_never_leaves_the_job_running(self):
        job = self.make_job("http://127.0.0.1:9/x.mp4")
        with mock.patch("downloader.services.runner.build_ydl_opts", side_effect=SystemExit(2)), \
                self.assertLogs("ytmovie", level="ERROR"):
            result = runner.run_job(job.id)
        self.assertEqual(result.status, "failed")
        self.assertTrue(result.error_message)


class ManagerTests(RunnerTestCase):
    def analysis(self, video_id, url="https://www.youtube.com/watch?v=dQw4w9WgXcQ"):
        data = {"video": {"title": "Essai", "channel": "C", "thumbnail": "", "duration": 10}}
        return VideoAnalysis.objects.create(video_id=video_id, url=url, title="Essai", data=data)

    def test_same_video_is_never_downloaded_twice_at_once(self):
        results = []
        analysis = self.analysis("aaaaaaaaaaa")
        with mock.patch.object(runner, "_launch", side_effect=lambda j: runner._active.__setitem__(str(j.id), threading.Event())):
            threads = [threading.Thread(target=lambda: results.append(runner.create_job(analysis, OPTIONS))) for _ in range(8)]
            [t.start() for t in threads]
            [t.join() for t in threads]
        self.assertEqual(sum(1 for _job, created in results if created), 1)
        self.assertEqual(DownloadJob.objects.count(), 1)

    def test_failed_job_can_be_retried_and_completes(self):
        with LocalMediaServer() as server:
            job = self.make_job(server.url("/boom.mp4"))
            self.assertEqual(runner.run_job(job.id).status, "failed")
            DownloadJob.objects.filter(pk=job.pk).update(url=server.url("/sample.mp4"))
            retried = runner.retry_job(job)
            self.assertEqual(retried.attempts, 2)
            for _ in range(200):
                time.sleep(0.1)
                current = DownloadJob.objects.get(pk=job.pk)
                if not current.is_active:
                    break
        self.assertEqual(current.status, "done", current.error_message)
        self.assertEqual(current.error_message, "")
        self.assertEqual(len(current.files), 1)


@override_settings(YTMOVIE_MAX_CONCURRENT_DOWNLOADS=2)
class FullJourneyTests(RunnerTestCase):
    """URL -> analyse -> choix -> confirmation -> téléchargement -> accès au fichier."""

    def test_journey_through_the_http_api(self):
        client = Client(enforce_csrf_checks=True)
        token = client.get("/").cookies["csrftoken"].value
        headers = {"X-CSRFToken": token}

        def call(method, path, payload=None):
            if method == "get":
                return client.get(path)
            return client.post(path, data=json.dumps(payload or {}), content_type="application/json", headers=headers)

        with LocalMediaServer(delay=0.03) as server, \
                mock.patch.object(analysis_service, "extract_video_info", side_effect=lambda url: make_info()), \
                mock.patch("downloader.views.system_status", return_value=STATUS_OK):
            # 1. analyse : rien n'est téléchargé
            analysis = call("post", "/api/analyze/", {"url": "https://youtu.be/dQw4w9WgXcQ"}).json()
            self.assertEqual(DownloadJob.objects.count(), 0)
            self.assertEqual(list(self.dir.iterdir()), [])
            # (le canal vidéo local remplace YouTube pour l'étape de téléchargement)
            VideoAnalysis.objects.filter(pk=analysis["analysis_id"]).update(url=server.url())
            # 2. choix + confirmation
            started = call("post", "/api/downloads/", {
                "analysis_id": analysis["analysis_id"], "profile": "mp4", "resolution": "480",
                "audio_language": "fr-FR", "subtitles": {"manual": [], "automatic": []}})
            self.assertEqual(started.status_code, 201, started.content)
            job_id = started.json()["job"]["id"]
            # 3. suivi de la progression
            states = []
            for _ in range(300):
                time.sleep(0.1)
                job = call("get", f"/api/downloads/{job_id}/").json()["job"]
                states.append((job["status"], job["progress"]))
                if not job["active"]:
                    break
            self.assertEqual(job["status"], "done", job.get("error"))
            self.assertTrue(any(s == "running" for s, _ in states))
            self.assertEqual(job["progress"], 100)
            # 4. accès au fichier
            link = job["files"][0]["url"]
            response = client.get(link)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(b"".join(response.streaming_content), PAYLOAD)
            # 5. historique
            listing = call("get", "/api/downloads/").json()["jobs"]
            self.assertEqual([j["status"] for j in listing], ["done"])


class FacebookRunJobTests(RunnerTestCase):
    """Un vrai téléchargement yt-dlp d'une tâche Facebook (canal HTTP local à la place de facebook.com)."""

    def test_facebook_job_downloads_with_a_long_numeric_id_and_the_facebook_arguments(self):
        fb_id = "1234567890123456"
        with LocalMediaServer() as server:
            job = DownloadJob.objects.create(
                platform="facebook", video_id=fb_id, url=server.url(), title="Vidéo Facebook",
                options=OPTIONS.to_json(),
            )
            result = runner.run_job(job.id)
        self.assertEqual(result.status, "done", result.error_message)
        self.assertEqual(len(result.files), 1)
        self.assertEqual((self.dir / result.files[0]["name"]).read_bytes(), PAYLOAD)
        self.assertRegex(result.files[0]["name"], r"^.+ \[.+\]\.mp4$")

    def test_facebook_failure_is_reported_with_facebook_wording(self):
        with LocalMediaServer() as server:
            job = DownloadJob.objects.create(
                platform="facebook", video_id="1234567890123456", url=server.url("/boom.mp4"),
                title="Essai", options=OPTIONS.to_json(),
            )
            result = runner.run_job(job.id)
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.error_code, "network")
        self.assertIn("Facebook", result.error_message)
        self.assertNotIn("YouTube", result.error_message)
