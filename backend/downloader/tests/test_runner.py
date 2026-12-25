"""Vrais téléchargements avec yt-dlp, contre un serveur HTTP local (YouTube n'est pas requis)."""

import json
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from typing import Any
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client, TransactionTestCase, override_settings

from downloader.models import DownloadJob, VideoAnalysis
from downloader.services import analysis as analysis_service
from downloader.services import runner
from downloader.services.options import DownloadOptions

from .fixtures import make_info
from .helpers import PAYLOAD, LocalMediaServer, body_of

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
        self.assertEqual(entry["name"], f"{job.title}.mp4")  # nom original, sans identifiant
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
            current = retried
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
        # Connexion par la vraie page (formulaire + protection CSRF), comme un navigateur.
        get_user_model().objects.create_user("alice", "alice@example.org", "un-mot-de-passe-solide")
        token = client.get("/api/auth/session/").json()["csrf"]
        login = client.post("/api/auth/login/", {"username": "alice", "password": "un-mot-de-passe-solide"}, content_type="application/json", headers={"X-CSRFToken": token})
        self.assertEqual(login.status_code, 200)
        token = client.get("/api/auth/session/").json()["csrf"]  # le jeton change à la connexion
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
            job: dict[str, Any] = {}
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
            self.assertEqual(body_of(response), PAYLOAD)
            # 5. historique
            listing = call("get", "/api/downloads/").json()["jobs"]
            self.assertEqual([j["status"] for j in listing], ["done"])


FFMPEG = shutil.which("ffmpeg") and shutil.which("ffprobe")


def make_video(directory: Path, name: str, *video_args: str) -> bytes:
    """Vraie petite vidéo de 2 s (image + son) produite par FFmpeg ; renvoie son contenu."""
    target = directory / name
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=2",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=2", *video_args, str(target)],
        check=True,
    )
    data = target.read_bytes()
    target.unlink()
    return data


def probe_streams(path: Path) -> tuple[str, str, str]:
    from core import mediacheck

    info = mediacheck.probe(path)
    return str(info.video_codec), str(info.pixel_format), str(info.audio_codec)


class FacebookRunJobTests(RunnerTestCase):
    """Téléchargements Facebook : nom original sans identifiant, MP4 H.264 + AAC garanti."""

    FB_ID = "1234567890123456"

    def make_fb_job(self, url, title="Ma vidéo Facebook", options=OPTIONS):
        return DownloadJob.objects.create(
            platform="facebook", video_id=self.FB_ID, url=url, title=title, options=options.to_json()
        )

    def source(self, name, *args):
        return make_video(self.dir, name, *args)

    @unittest.skipUnless(FFMPEG, "FFmpeg requis")
    def test_compliant_mp4_is_kept_untouched_with_the_original_name(self):
        data = self.source("src.mp4", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart")
        with LocalMediaServer(payload=data) as server:
            result = runner.run_job(self.make_fb_job(server.url()).id)
        self.assertEqual(result.status, "done", result.error_message)
        self.assertEqual([f["name"] for f in result.files], ["Ma vidéo Facebook.mp4"])  # pas d'identifiant
        self.assertEqual((self.dir / "Ma vidéo Facebook.mp4").read_bytes(), data)  # octets inchangés
        self.assertEqual(result.warnings, [])

    @unittest.skipUnless(FFMPEG, "FFmpeg requis")
    def test_non_h264_file_is_converted_to_a_universally_playable_mp4(self):
        data = self.source("src.mp4", "-c:v", "libx264", "-pix_fmt", "yuv444p", "-c:a", "libopus", "-strict", "-2")
        with LocalMediaServer(payload=data) as server:
            result = runner.run_job(self.make_fb_job(server.url()).id)
        self.assertEqual(result.status, "done", result.error_message)
        self.assertEqual([f["name"] for f in result.files], ["Ma vidéo Facebook.mp4"])
        self.assertEqual(probe_streams(self.dir / "Ma vidéo Facebook.mp4"), ("h264", "yuv420p", "aac"))
        self.assertTrue(any("Converti en MP4" in w for w in result.warnings), result.warnings)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["Ma vidéo Facebook.mp4"])  # aucun résidu

    @unittest.skipUnless(FFMPEG, "FFmpeg requis")
    def test_vp9_webm_becomes_an_mp4_with_the_same_name(self):
        data = self.source("src.webm", "-c:v", "libvpx-vp9", "-c:a", "libopus")
        with LocalMediaServer(payload=data, content_type="video/webm") as server:
            result = runner.run_job(self.make_fb_job(server.url("/sample.webm")).id)
        self.assertEqual(result.status, "done", result.error_message)
        self.assertEqual([f["name"] for f in result.files], ["Ma vidéo Facebook.mp4"])
        self.assertEqual(probe_streams(self.dir / "Ma vidéo Facebook.mp4"), ("h264", "yuv420p", "aac"))
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["Ma vidéo Facebook.mp4"])

    @unittest.skipUnless(FFMPEG, "FFmpeg requis")
    def test_user_chosen_name_is_kept_and_other_formats_are_not_converted(self):
        data = self.source("src.webm", "-c:v", "libvpx-vp9", "-c:a", "libopus")
        webm = DownloadOptions(profile="webm", resolution="480", cap=480, audio_language=None, filename="Cours partie 1")
        with LocalMediaServer(payload=data, content_type="video/webm") as server:
            result = runner.run_job(self.make_fb_job(server.url("/sample.webm"), options=webm).id)
        self.assertEqual(result.status, "done", result.error_message)
        self.assertEqual([f["name"] for f in result.files], ["Cours partie 1.webm"])  # choix de l'utilisateur respecté
        self.assertEqual(probe_streams(self.dir / "Cours partie 1.webm")[0], "vp9")  # profil WebM : pas de conversion

    @unittest.skipUnless(FFMPEG, "FFmpeg requis")
    def test_unreadable_file_fails_clearly_and_is_left_in_place(self):
        with LocalMediaServer() as server:  # octets aléatoires, pas une vidéo
            result = runner.run_job(self.make_fb_job(server.url()).id)
        self.assertEqual((result.status, result.error_code), ("failed", "conversion_failed"))
        self.assertIn("illisible", result.error_message)
        self.assertTrue((self.dir / "Ma vidéo Facebook.mp4").exists())

    @unittest.skipUnless(FFMPEG, "FFmpeg requis")
    def test_conversion_can_be_cancelled_and_leaves_no_partial_file(self):
        data = self.source("src.webm", "-c:v", "libvpx-vp9", "-c:a", "libopus")
        cancel = threading.Event()
        cancel.set()  # annulée dès le début de la conversion
        with LocalMediaServer(payload=data, content_type="video/webm") as server:
            job = self.make_fb_job(server.url("/sample.webm"))
            with mock.patch.object(runner.ProgressTracker, "hook", lambda tracker, d: None):
                result = runner.run_job(job.id, cancel)
        self.assertEqual(result.status, "cancelled")
        self.assertFalse(any(p.name.endswith(".part") for p in self.dir.iterdir()))

    def test_missing_ffprobe_keeps_the_file_and_says_so(self):
        with LocalMediaServer() as server, mock.patch("shutil.which", return_value=None):
            result = runner.run_job(self.make_fb_job(server.url()).id)
        self.assertEqual(result.status, "done", result.error_message)
        self.assertTrue(any("non vérifiée" in w for w in result.warnings), result.warnings)

    def test_youtube_is_never_checked_or_converted(self):
        with LocalMediaServer() as server, mock.patch.object(runner.mediacheck, "ensure_mp4") as ensure:
            result = runner.run_job(self.make_job(server.url()).id)
        self.assertEqual(result.status, "done", result.error_message)
        ensure.assert_not_called()

    def test_legacy_job_without_a_name_gets_the_original_title_and_a_free_name(self):
        with LocalMediaServer() as server:
            first = runner.run_job(self.make_job(server.url()).id)
            second = runner.run_job(self.make_job(server.url(), video_id="bbbbbbbbbbb").id)
        self.assertEqual(first.files[0]["name"], "Essai.mp4")
        self.assertEqual(second.files[0]["name"], "Essai (2).mp4")  # autre vidéo, même titre : jamais écrasée

    def test_facebook_failure_is_reported_with_facebook_wording(self):
        with LocalMediaServer() as server:
            result = runner.run_job(self.make_fb_job(server.url("/boom.mp4")).id)
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.error_code, "network")
        self.assertIn("Facebook", result.error_message)
        self.assertNotIn("YouTube", result.error_message)


class FakeClock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def make_tracker(clock=None):
    """Suivi branché sur une liste : chaque `flush` enregistre les champs envoyés."""
    sent = []
    tracker = runner.ProgressTracker(None, None, sent.append, clock=clock or FakeClock())
    tracker.flush = lambda force=False, _real=tracker.flush: _real(force=True)  # sans limitation de débit
    return tracker, sent


def event(fmt, status="downloading", done=0, total=None, **extra):
    info = {"format_id": fmt, "vcodec": "avc1" if fmt.startswith("v") else "none",
            "acodec": "none" if fmt.startswith("v") else "mp4a", "ext": "mp4"}
    return {"status": status, "downloaded_bytes": done, "total_bytes": total, "filename": f"x.f{fmt}.mp4",
            "info_dict": info, **extra}


MB = 1_000_000


class ProgressTrackerTests(unittest.TestCase):
    def plan(self, tracker, video=233 * MB, audio=62 * MB, exact=True):
        key = "filesize" if exact else "filesize_approx"
        tracker.plan({"requested_formats": [
            {"format_id": "v1", "vcodec": "avc1", "acodec": "none", key: video},
            {"format_id": "a1", "vcodec": "none", "acodec": "mp4a", key: audio}]})

    def test_total_covers_every_planned_file_so_downloaded_never_exceeds_it(self):
        # Régression : le total restait figé à la taille de la vidéo (« 295 Mo sur 233 Mo »).
        tracker, sent = make_tracker()
        self.plan(tracker)
        tracker.hook(event("v1", done=233 * MB, total=233 * MB))
        tracker.hook(event("v1", "finished", 233 * MB, 233 * MB))
        tracker.hook(event("a1", done=62 * MB, total=62 * MB))
        for fields in sent:
            self.assertEqual(fields["total_bytes"], 295 * MB)
            self.assertLessEqual(fields["downloaded_bytes"], fields["total_bytes"])
            self.assertLessEqual(fields["progress"], 100)
        video_done = next(f for f in sent if f["downloaded_bytes"] == 233 * MB)
        self.assertAlmostEqual(video_done["progress"], 233 / 295 * 100, delta=0.1)  # pas 99,9 ni 100
        self.assertFalse(sent[-1]["total_estimated"])

    def test_progress_is_not_100_while_a_file_remains(self):
        tracker, sent = make_tracker()
        self.plan(tracker)
        tracker.hook(event("v1", "finished", 233 * MB, 233 * MB))
        self.assertLess(sent[-1]["progress"], 100)
        tracker.hook(event("a1", "finished", 62 * MB, 62 * MB))
        self.assertEqual(sent[-1]["progress"], 100)

    def test_approximate_sizes_are_flagged_and_corrected_by_the_real_size(self):
        tracker, sent = make_tracker()
        self.plan(tracker, video=200 * MB, audio=60 * MB, exact=False)
        tracker.hook(event("v1", done=MB))
        self.assertTrue(sent[-1]["total_estimated"])
        self.assertEqual(sent[-1]["total_bytes"], 260 * MB)
        tracker.hook(event("v1", done=2 * MB, total=233 * MB))  # le serveur donne la vraie taille
        self.assertEqual(sent[-1]["total_bytes"], 233 * MB + 60 * MB)

    def test_stale_estimate_below_received_bytes_is_not_used(self):
        tracker, sent = make_tracker()
        # flux sans taille exacte, estimation de yt-dlp dépassée par les octets reçus
        tracker.hook(event("v1", done=300 * MB, total_bytes_estimate=233 * MB))
        self.assertIsNone(sent[-1]["total_bytes"])
        self.assertEqual(sent[-1]["progress"], 0)  # barre indéterminée, pas « 100 % »

    def test_lying_content_length_is_not_trusted(self):
        tracker, sent = make_tracker()
        tracker.hook(event("v1", done=12 * MB, total=10 * MB))
        self.assertIsNone(sent[-1]["total_bytes"])
        self.assertEqual(sent[-1]["progress"], 0)

    def test_unknown_size_of_one_file_makes_total_and_percent_unknown(self):
        tracker, sent = make_tracker()
        tracker.plan({"requested_formats": [
            {"format_id": "v1", "vcodec": "avc1", "acodec": "none", "filesize": 233 * MB},
            {"format_id": "a1", "vcodec": "none", "acodec": "mp4a"}]})
        tracker.hook(event("v1", done=100 * MB, total=233 * MB))
        self.assertIsNone(sent[-1]["total_bytes"])
        self.assertEqual(sent[-1]["progress"], 0)
        self.assertEqual(sent[-1]["downloaded_bytes"], 100 * MB)  # les octets reçus restent affichés

    def test_fragmented_stream_uses_fragment_count_not_a_moving_byte_estimate(self):
        tracker, sent = make_tracker()
        for index, done, estimate in ((1, 10 * MB, 20 * MB), (5, 52 * MB, 30 * MB), (10, 100 * MB, 90 * MB)):
            tracker.hook(event("v1", done=done, total=None, total_bytes_estimate=estimate,
                               fragment_index=index, fragment_count=20))
            self.assertAlmostEqual(sent[-1]["progress"], index / 20 * 100, delta=0.1)
            self.assertGreaterEqual(sent[-1]["total_bytes"], done)
            self.assertTrue(sent[-1]["total_estimated"])
        tracker.hook(event("v1", "finished", 190 * MB, 190 * MB))
        self.assertEqual(sent[-1]["progress"], 100)
        self.assertEqual(sent[-1]["total_bytes"], 190 * MB)
        self.assertFalse(sent[-1]["total_estimated"])

    def test_speed_and_eta_come_from_real_traffic_across_files(self):
        clock = FakeClock()
        tracker, sent = make_tracker(clock)
        self.plan(tracker, video=40 * MB, audio=20 * MB)
        tracker.hook(event("v1", done=MB, total=40 * MB))
        clock.now += 2
        tracker.hook(event("v1", done=11 * MB, total=40 * MB))  # 10 Mo en 2 s
        self.assertAlmostEqual(sent[-1]["speed"], 5 * MB, delta=1)
        # reste = 60 - 11 Mo, y compris l'audio à venir (yt-dlp ne donnerait que la vidéo)
        self.assertEqual(sent[-1]["eta"], int(49 * MB / (5 * MB)))

    def test_stalled_transfer_has_no_eta(self):
        clock = FakeClock()
        tracker, sent = make_tracker(clock)
        self.plan(tracker, video=40 * MB, audio=20 * MB)
        tracker.hook(event("v1", done=MB, total=40 * MB))
        clock.now += 30
        tracker.hook(event("v1", done=MB, total=40 * MB))
        self.assertIsNone(sent[-1]["eta"])

    def test_resumed_partial_file_does_not_count_as_speed(self):
        clock = FakeClock()
        tracker, sent = make_tracker(clock)
        self.plan(tracker, video=40 * MB, audio=20 * MB)
        tracker.hook(event("v1", done=30 * MB, total=40 * MB))  # reprise d'un .part de 30 Mo
        clock.now += 1
        tracker.hook(event("v1", done=31 * MB, total=40 * MB))
        self.assertAlmostEqual(sent[-1]["speed"], MB, delta=1)

    def test_prior_postprocessor_does_not_end_the_download(self):
        # Régression : la conversion des sous-titres (avant téléchargement) forçait « 100 % ».
        tracker, sent = make_tracker()
        self.plan(tracker)
        tracker.postprocessor_hook({"status": "started", "postprocessor": "FFmpegSubtitlesConvertor"})
        tracker.hook(event("v1", done=MB, total=233 * MB))
        self.assertEqual(sent[-1]["phase"], "video")
        self.assertLess(sent[-1]["progress"], 5)

    def test_postprocessing_is_a_separate_phase_after_the_downloads(self):
        tracker, sent = make_tracker()
        self.plan(tracker)
        tracker.hook(event("v1", "finished", 233 * MB, 233 * MB))
        tracker.hook(event("a1", "finished", 62 * MB, 62 * MB))
        tracker.postprocessor_hook({"status": "started", "postprocessor": "Merger"})
        self.assertEqual(sent[-1]["phase"], "merging")
        self.assertEqual(sent[-1]["progress"], 100)
        self.assertIsNone(sent[-1]["speed"])
        self.assertIsNone(sent[-1]["eta"])
        tracker.postprocessor_hook({"status": "started", "postprocessor": "ExtractAudio"})
        self.assertEqual(sent[-1]["phase"], "extracting_audio")
        tracker.postprocessor_hook({"status": "started", "postprocessor": "FormatPlanner"})
        self.assertEqual(sent[-1]["phase"], "extracting_audio")  # notre propre PP est ignoré

    def test_subtitles_are_not_part_of_the_media_total(self):
        tracker, sent = make_tracker()
        self.plan(tracker)
        sub = {"status": "finished", "downloaded_bytes": 5_000, "total_bytes": 5_000, "filename": "x.fr.vtt",
               "info_dict": {"format_id": "fr", "ext": "vtt", "vcodec": "none", "acodec": "none"}}
        tracker.hook(sub)
        self.assertEqual(sent[-1]["total_bytes"], 295 * MB)
        self.assertEqual(sent[-1]["downloaded_bytes"], 0)


class PlannerIntegrationTests(RunnerTestCase):
    def test_real_download_goes_through_the_planner_with_consistent_totals(self):
        sent = []
        original = runner.ProgressTracker.plan

        def spy(tracker, info):
            sent.append(("plan", [f.get("format_id") for f in info.get("requested_formats") or [info]]))
            original(tracker, info)

        with LocalMediaServer(delay=0.02) as server, mock.patch.object(runner.ProgressTracker, "plan", spy):
            result = runner.run_job(self.make_job(server.url()).id)
        self.assertEqual(result.status, "done", result.error_message)
        self.assertEqual(len(sent), 1, "le plan des formats doit être transmis avant le téléchargement")
        self.assertFalse(result.total_estimated)
