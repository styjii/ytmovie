import json
import tempfile
import threading
import uuid
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.test import Client, TestCase, override_settings

from downloader.errors import AppError, classify_error, clean_message
from downloader.models import DownloadJob, VideoAnalysis
from downloader.services import analysis as analysis_service
from downloader.services import runner

from .fixtures import make_info
from .helpers import body_of, login

URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
STATUS_OK = {"ffmpeg": True, "js_runtime": "node", "download_dir": "/tmp/x", "download_dir_writable": True,
             "max_concurrent_downloads": 2}


def post(client, path, payload):
    return client.post(path, data=json.dumps(payload), content_type="application/json")


@mock.patch("downloader.views.system_status", return_value=STATUS_OK)
class ApiTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = login(self.client)
        patcher = mock.patch.object(analysis_service, "extract_video_info", side_effect=lambda url: make_info())
        self.extract = patcher.start()
        self.addCleanup(patcher.stop)
        # Aucun thread : on teste les vues seules. La tâche est tout de même
        # enregistrée comme « vivante », comme le ferait le vrai lancement.
        launch = mock.patch.object(
            runner, "_launch",
            side_effect=lambda job: runner._active.__setitem__(str(job.id), threading.Event()),
        )
        self.launch = launch.start()
        self.addCleanup(launch.stop)
        self.addCleanup(runner._active.clear)

    # -- page ----------------------------------------------------------------
    def test_index_page(self, _status):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        html = response.content.decode()
        for needle in ('data-theme-choice="dark"', 'data-theme-choice="light"', 'data-theme-choice="nord"', 'name="csrf-token"'):
            self.assertIn(needle, html)
        self.assertIn("Content-Security-Policy", response.headers)
        self.assertEqual(self.client.post("/").status_code, 405)

    def test_static_assets_are_served(self, _status):
        root = Path(__file__).resolve().parent.parent / "static"
        assets = [p for p in root.rglob("*") if p.suffix in (".css", ".js", ".woff2")]
        for path in (f"/static/{p.relative_to(root).as_posix()}" for p in assets):
            self.assertEqual(self.client.get(path).status_code, 200, path)

    # -- analyse ---------------------------------------------------------------
    def test_analyze_returns_available_options_and_stores_the_analysis(self, _status):
        response = post(self.client, "/api/analyze/", {"url": URL + "&list=PLx"})
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.extract.assert_called_once_with(URL)  # l'URL transmise à yt-dlp est canonique
        self.assertEqual(data["video"]["title"], make_info()["title"])
        self.assertTrue(VideoAnalysis.objects.filter(pk=data["analysis_id"]).exists())
        self.assertEqual(response["Cache-Control"], "no-store")
        self.assertFalse(DownloadJob.objects.exists())  # analyser ne télécharge rien

    def test_analyze_validates_the_url_before_any_network_call(self, _status):
        for payload in ({"url": "https://evil.example/x"}, {"url": ""}, {}, {"url": 3}, {"url": "file:///etc/passwd"}):
            response = post(self.client, "/api/analyze/", payload)
            self.assertEqual(response.status_code, 400, payload)
            self.assertIn("message", response.json()["error"])
        self.extract.assert_not_called()

    def test_analyze_error_is_reported_as_json(self, _status):
        self.extract.side_effect = AppError("private", "Cette vidéo est privée.", 403)
        response = post(self.client, "/api/analyze/", {"url": URL})
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (403, "private"))

    def test_unexpected_error_is_reported_with_its_cause_but_without_secrets(self, _status):
        self.extract.side_effect = RuntimeError("boom /home/moi/cookies-yt.txt")
        with override_settings(YTMOVIE_COOKIES_FILE=Path("/home/moi/cookies-yt.txt")), \
                self.assertLogs("ytmovie", level="ERROR"):
            response = post(self.client, "/api/analyze/", {"url": URL})
        error = response.json()["error"]
        self.assertEqual((response.status_code, error["code"]), (500, "internal_error"))
        self.assertIn("RuntimeError: boom", error["detail"])  # la cause arrive au navigateur
        self.assertNotIn("cookies-yt", response.content.decode())  # mais pas les chemins secrets

    def test_bad_requests(self, _status):
        self.assertEqual(self.client.get("/api/analyze/").status_code, 405)
        self.assertEqual(self.client.get("/api/analyze/")["Allow"], "POST")
        self.assertEqual(self.client.post("/api/analyze/", data="{pas du json", content_type="application/json").status_code, 400)
        self.assertEqual(self.client.post("/api/analyze/", data="[1]", content_type="application/json").status_code, 400)
        big = json.dumps({"url": "x" * 70000})
        self.assertEqual(self.client.post("/api/analyze/", data=big, content_type="application/json").status_code, 413)

    def test_csrf_is_enforced_with_a_json_answer(self, _status):
        strict = Client(enforce_csrf_checks=True)
        strict.force_login(self.user)
        for path in ("/api/analyze/", "/api/downloads/"):
            response = strict.post(path, data="{}", content_type="application/json")
            self.assertEqual(response.status_code, 403, path)
            self.assertEqual(response.json()["error"]["code"], "csrf_failed")
        job = DownloadJob.objects.create(owner=self.user, video_id="aaaaaaaaaaa", url=URL, options={})
        self.assertEqual(strict.post(f"/api/downloads/{job.id}/cancel/", data="{}", content_type="application/json").status_code, 403)
        self.assertEqual(strict.post(f"/api/downloads/{job.id}/retry/", data="{}", content_type="application/json").status_code, 403)
        token = strict.get("/").cookies[settings.CSRF_COOKIE_NAME].value
        ok = strict.post("/api/analyze/", data=json.dumps({"url": URL}), content_type="application/json",
                         headers={"X-CSRFToken": token})
        self.assertEqual(ok.status_code, 200)

    # -- confirmation et téléchargement -------------------------------------------
    def analyze(self):
        return post(self.client, "/api/analyze/", {"url": URL}).json()["analysis_id"]

    def payload(self, analysis_id, **changes):
        return {"analysis_id": analysis_id, "profile": "mp4", "resolution": "720", "audio_language": "fr-FR",
                "subtitles": {"manual": ["fr"], "automatic": []}, **changes}

    def test_download_starts_only_after_confirmation_with_valid_options(self, _status):
        analysis_id = self.analyze()
        self.launch.assert_not_called()
        response = post(self.client, "/api/downloads/", self.payload(analysis_id))
        self.assertEqual(response.status_code, 201)
        job = response.json()["job"]
        self.assertEqual((job["status"], job["video"]["id"]), ("pending", "dQw4w9WgXcQ"))
        self.assertEqual(job["options"]["audio_language"], "fr-FR")
        self.launch.assert_called_once()
        stored = DownloadJob.objects.get()
        self.assertEqual(stored.options["cap"], 720)
        self.assertEqual(stored.url, URL)

    def test_options_not_offered_by_the_analysis_are_refused(self, _status):
        analysis_id = self.analyze()
        for changes in ({"profile": "avi"}, {"resolution": "4320"}, {"resolution": "2160"}, {"audio_language": "ja"},
                        {"subtitles": {"manual": ["zz"]}}, {"subtitles": {"manual": ["de"]}}):
            response = post(self.client, "/api/downloads/", self.payload(analysis_id, **changes))
            self.assertEqual((response.status_code, response.json()["error"]["code"]), (400, "invalid_options"), changes)
        self.assertFalse(DownloadJob.objects.exists())

    def test_unknown_or_expired_analysis(self, _status):
        for value in (str(uuid.uuid4()), "pas-un-uuid", None, 12):
            response = post(self.client, "/api/downloads/", self.payload(value))
            self.assertEqual((response.status_code, response.json()["error"]["code"]), (410, "analysis_expired"))
        analysis_id = self.analyze()
        VideoAnalysis.objects.update(created_at="2000-01-01T00:00:00Z")
        self.assertEqual(post(self.client, "/api/downloads/", self.payload(analysis_id)).status_code, 410)

    def test_ffmpeg_missing_blocks_the_download(self, status):
        analysis_id = self.analyze()
        status.return_value = {**STATUS_OK, "ffmpeg": False}
        response = post(self.client, "/api/downloads/", self.payload(analysis_id))
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (503, "ffmpeg_missing"))

    def test_double_submit_does_not_start_two_downloads(self, _status):
        analysis_id = self.analyze()
        first = post(self.client, "/api/downloads/", self.payload(analysis_id))
        second = post(self.client, "/api/downloads/", self.payload(analysis_id, resolution="480"))
        self.assertEqual((first.status_code, second.status_code), (201, 200))
        self.assertTrue(second.json()["already_running"])
        self.assertEqual(first.json()["job"]["id"], second.json()["job"]["id"])
        self.assertEqual(DownloadJob.objects.count(), 1)
        self.assertEqual(self.launch.call_count, 1)

    def test_concurrent_download_limit(self, _status):
        def fake_extract(url):
            info = make_info()
            info["id"] = url[-11:]
            return info

        self.extract.side_effect = fake_extract
        with override_settings(YTMOVIE_MAX_CONCURRENT_DOWNLOADS=1):
            ids = [post(self.client, "/api/analyze/", {"url": f"https://youtu.be/{vid}"}).json()["analysis_id"]
                   for vid in ("aaaaaaaaaaa", "bbbbbbbbbbb")]
            with mock.patch.object(runner, "is_alive", return_value=True):
                self.assertEqual(post(self.client, "/api/downloads/", self.payload(ids[0])).status_code, 201)
                response = post(self.client, "/api/downloads/", self.payload(ids[1]))
        self.assertEqual((response.status_code, response.json()["error"]["code"]), (429, "too_many_downloads"))

    # -- état, annulation, reprise -------------------------------------------------
    def test_list_and_detail(self, _status):
        job = DownloadJob.objects.create(owner=self.user, video_id="aaaaaaaaaaa", url=URL, title="T", status="done", options={})
        listing = self.client.get("/api/downloads/").json()["jobs"]
        self.assertEqual([j["id"] for j in listing], [str(job.id)])
        self.assertEqual(self.client.get(f"/api/downloads/{job.id}/").json()["job"]["status"], "done")
        self.assertEqual(self.client.get(f"/api/downloads/{uuid.uuid4()}/").status_code, 404)

    def test_stale_running_job_is_marked_interrupted_and_can_be_retried(self, _status):
        job = DownloadJob.objects.create(owner=self.user, video_id="aaaaaaaaaaa", url=URL, status="running", options={})
        data = self.client.get(f"/api/downloads/{job.id}/").json()["job"]
        self.assertEqual((data["status"], data["error"]["code"], data["error"]["retryable"]), ("failed", "interrupted", True))
        response = post(self.client, f"/api/downloads/{job.id}/retry/", {})
        self.assertEqual(response.status_code, 200)
        retried = response.json()["job"]
        self.assertEqual((retried["status"], retried["attempts"], retried["error"]), ("pending", 2, None))
        self.launch.assert_called_once()

    def test_cannot_retry_or_cancel_in_the_wrong_state(self, _status):
        done = DownloadJob.objects.create(owner=self.user, video_id="aaaaaaaaaaa", url=URL, status="done", options={})
        self.assertEqual(post(self.client, f"/api/downloads/{done.id}/retry/", {}).status_code, 409)
        self.assertEqual(post(self.client, f"/api/downloads/{done.id}/cancel/", {}).status_code, 409)

    def test_cancel_signals_the_running_thread(self, _status):
        job = DownloadJob.objects.create(owner=self.user, video_id="aaaaaaaaaaa", url=URL, status="running", options={})
        event = threading.Event()
        runner._active[str(job.id)] = event
        self.addCleanup(runner._active.pop, str(job.id), None)
        data = post(self.client, f"/api/downloads/{job.id}/cancel/", {}).json()["job"]
        self.assertTrue(event.is_set())
        self.assertEqual(data["phase"], "cancelling")

    def test_status_endpoint_exposes_no_secret(self, _status):
        with override_settings(YTMOVIE_COOKIES_FILE=Path("/home/moi/secret-cookies.txt"), YTMOVIE_COOKIES_FROM_BROWSER="firefox"):
            body = self.client.get("/api/status/").content.decode()
        self.assertNotIn("secret-cookies", body)
        self.assertNotIn("firefox", body)
        self.assertEqual(set(json.loads(body)), {"ffmpeg", "js_runtime", "download_dir", "download_dir_writable", "max_concurrent_downloads"})


@mock.patch("downloader.views.system_status", return_value=STATUS_OK)
class FileServingTests(TestCase):
    def setUp(self):
        self.user = login(self.client)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        override = override_settings(YTMOVIE_DIR=Path(self.tmp.name))
        override.enable()
        self.addCleanup(override.disable)
        (Path(self.tmp.name) / "Titre [abc].mp4").write_bytes(b"VIDEO")
        outside = Path(self.tmp.name).parent / "ytmovie_outside.txt"
        outside.write_text("hors dossier")
        self.addCleanup(outside.unlink, missing_ok=True)
        self.job = DownloadJob.objects.create(
            owner=self.user, video_id="aaaaaaaaaaa", url=URL, status="done", options={},
            files=[{"name": "Titre [abc].mp4", "size": 5, "kind": "video"},
                   {"name": "../ytmovie_outside.txt", "size": 11, "kind": "video"},
                   {"name": "/etc/passwd", "size": 1, "kind": "video"},
                   {"name": "absent.mp4", "size": 1, "kind": "video"}])

    def get(self, index, job=None):
        return self.client.get(f"/downloads/{(job or self.job).id}/files/{index}/")

    def test_file_is_served_as_attachment(self, _status):
        response = self.get(0)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(body_of(response), b"VIDEO")
        self.assertIn("attachment", response["Content-Disposition"])
        self.assertIn("Titre", response["Content-Disposition"])

    def test_paths_outside_the_download_dir_and_missing_files_are_refused(self, _status):
        for index in (1, 2, 3, 4, 99):
            self.assertEqual(self.get(index).status_code, 404, index)

    def test_only_finished_jobs_serve_files(self, _status):
        DownloadJob.objects.filter(pk=self.job.pk).update(status="running")
        self.assertEqual(self.get(0).status_code, 404)

    def test_api_exposes_links_not_server_paths(self, _status):
        data = self.client.get(f"/api/downloads/{self.job.id}/").json()["job"]
        self.assertEqual(data["files"][0]["name"], "Titre [abc].mp4")
        self.assertTrue(data["files"][0]["url"].endswith("/files/0/"))
        self.assertNotIn(self.tmp.name, json.dumps(data))


class ErrorHandlingTests(TestCase):
    def test_messages_are_cleaned_of_secrets_and_ansi(self):
        with override_settings(YTMOVIE_COOKIES_FILE=Path("/home/moi/cookies-yt.txt")):
            text = clean_message("\x1b[0;31mERROR:\x1b[0m cannot read /home/moi/cookies-yt.txt now")
        self.assertEqual(text, "cannot read [masqué] now")

    def test_classification(self):
        cases = {
            "ERROR: [youtube] x: Sign in to confirm you’re not a bot. Use --cookies": ("bot_check", True),
            "ERROR: [youtube] x: Video unavailable": ("unavailable", False),
            "Private video. Sign in if you've been granted access": ("private", False),
            "This video is not available in your country": ("geo_blocked", False),
            "Sign in to confirm your age. This video may be inappropriate for some users.": ("age_restricted", True),
            "Requested format is not available. Use --list-formats": ("format_unavailable", False),
            "<urlopen error [Errno -3] Temporary failure in name resolution>": ("network", True),
            "HTTP Error 429: Too Many Requests": ("rate_limited", True),
            "unable to download video data: HTTP Error 503": ("network", True),
            "ffprobe and ffmpeg not found": ("ffmpeg_missing", True),
            "[Errno 28] No space left on device": ("disk_full", True),
            "[Errno 13] Permission denied: '/data'": ("disk_permission", True),
            "Unable to extract uploader id": ("extractor_outdated", True),
            "quelque chose d'inattendu": ("download_failed", True),
        }
        for raw, (code, retryable) in cases.items():
            with self.subTest(raw=raw):
                error = classify_error(raw)
                self.assertEqual((error.code, error.retryable), (code, retryable))
                self.assertTrue(error.message)

    def test_bot_check_message_depends_on_cookie_configuration(self):
        with override_settings(YTMOVIE_COOKIES_FILE=None, YTMOVIE_COOKIES_FROM_BROWSER=""):
            self.assertIn("Configurez", classify_error("not a bot").message)
        with override_settings(YTMOVIE_COOKIES_FROM_BROWSER="firefox"):
            self.assertIn("expirés", classify_error("not a bot").message)
