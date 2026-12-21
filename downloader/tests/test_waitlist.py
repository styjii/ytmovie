"""Liste d'attente : API, ordre, lancement individuel et groupé, persistance."""

import json
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock
from urllib.parse import parse_qs, urlparse

from django.test import Client, TestCase, TransactionTestCase, override_settings

from downloader.errors import AppError
from downloader.models import DownloadJob, WaitingItem
from downloader.services import analysis as analysis_service
from downloader.services import runner, waitlist
from downloader.services.options import DownloadOptions

from .fixtures import make_info
from .helpers import PAYLOAD, LocalMediaServer, login

STATUS_OK = {"ffmpeg": True, "js_runtime": "node", "download_dir": "/tmp/x", "download_dir_writable": True,
             "max_concurrent_downloads": 2}
STATUS_NO_FFMPEG = {**STATUS_OK, "ffmpeg": False}


def watch(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def info_for(url: str):
    video_id = parse_qs(urlparse(url).query)["v"][0]
    info = make_info()
    info["id"] = video_id
    info["title"] = f"Vidéo {video_id}"
    return info


def post(client, path, payload=None):
    return client.post(path, data=json.dumps(payload or {}), content_type="application/json")


class WaitlistTestCase(TestCase):
    """Aucun fil réel : le répartiteur est piloté à la main avec `waitlist.dispatch_next()`."""

    def setUp(self):
        self.client = Client()
        self.user = login(self.client)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        for patcher in (
            override_settings(YTMOVIE_DIR=self.dir, YTMOVIE_MAX_CONCURRENT_DOWNLOADS=2),
            mock.patch.object(analysis_service, "extract_video_info", side_effect=info_for),
            mock.patch.object(waitlist, "system_status", return_value=STATUS_OK),
            mock.patch.object(waitlist, "_ensure_dispatcher"),
            mock.patch.object(
                runner, "_launch",
                side_effect=lambda job: runner._active.__setitem__(str(job.id), threading.Event()),
            ),
        ):
            patcher.start() if hasattr(patcher, "start") else patcher.enable()
            self.addCleanup(patcher.stop if hasattr(patcher, "stop") else patcher.disable)
        self.addCleanup(runner._active.clear)
        self.addCleanup(waitlist._scheduled.clear)

    # -- aides ---------------------------------------------------------------
    @property
    def udir(self) -> Path:
        """Dossier de téléchargement du compte de test (un sous-dossier par compte)."""
        path = self.dir / f"u{self.user.pk}"
        path.mkdir(exist_ok=True)
        return path

    def add(self, video_id: str):
        response = post(self.client, "/api/waitlist/", {"url": watch(video_id)})
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["item"]

    def listing(self) -> dict:
        response = self.client.get("/api/waitlist/")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def ids(self) -> list[str]:
        return [i["id"] for i in self.listing()["items"]]

    def again(self) -> Client:
        """Nouveau navigateur du même compte (après un redémarrage du serveur, par exemple)."""
        client = Client()
        client.force_login(self.user)
        return client

    def finish(self, item_id: str, status: str = "done") -> DownloadJob:
        """Termine la tâche d'un élément comme le ferait le fil de téléchargement."""
        job = WaitingItem.objects.get(pk=item_id).job
        runner._active.pop(str(job.id), None)
        DownloadJob.objects.filter(pk=job.pk).update(status=status)
        return job


class AddTests(WaitlistTestCase):
    def test_add_by_url_uses_the_defaults_of_the_download_page_and_downloads_nothing(self):
        item = self.add("dQw4w9WgXcQ")
        self.assertEqual(item["video"]["title"], "Vidéo dQw4w9WgXcQ")
        self.assertEqual(item["platform"]["key"], "youtube")
        self.assertIsNone(item["job"])
        self.assertFalse(item["scheduled"])
        options = item["options"]
        self.assertEqual(options["format"], "MP4 (H.264 + AAC)")
        self.assertEqual(options["resolution"], "480p")
        self.assertEqual(options["audio"], "fr-FR")  # le français est prioritaire, comme à l'accueil
        self.assertEqual(options["manual_subtitles"], ["fr"])
        self.assertEqual(options["filename"], "Vidéo dQw4w9WgXcQ")
        self.assertEqual(DownloadJob.objects.count(), 0)
        self.assertEqual(runner._active, {})

    def test_add_from_analysis_keeps_the_choices_made_on_the_download_page(self):
        analysis = post(self.client, "/api/analyze/", {"url": watch("dQw4w9WgXcQ")}).json()
        response = post(self.client, "/api/waitlist/", {
            "analysis_id": analysis["analysis_id"], "profile": "mp4", "resolution": "720",
            "audio_language": "en-US", "subtitles": {"manual": ["en"], "automatic": ["de"]}, "filename": "Mon nom",
        })
        self.assertEqual(response.status_code, 201, response.content)
        options = response.json()["item"]["options"]
        self.assertEqual((options["resolution"], options["audio"], options["filename"]), ("720p", "en-US", "Mon nom"))
        self.assertEqual((options["manual_subtitles"], options["auto_subtitles"]), (["en"], ["de"]))
        stored = WaitingItem.objects.get()
        self.assertEqual(stored.options["cap"], 720)

    def test_options_the_video_does_not_offer_are_refused(self):
        analysis = post(self.client, "/api/analyze/", {"url": watch("dQw4w9WgXcQ")}).json()
        response = post(self.client, "/api/waitlist/", {
            "analysis_id": analysis["analysis_id"], "profile": "mp4", "resolution": "4320", "filename": "x",
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "invalid_options")
        self.assertEqual(WaitingItem.objects.count(), 0)

    def test_same_video_twice_is_refused_not_duplicated(self):
        self.add("dQw4w9WgXcQ")
        response = post(self.client, "/api/waitlist/", {"url": watch("dQw4w9WgXcQ")})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "already_waiting")
        self.assertEqual(WaitingItem.objects.count(), 1)

    def test_a_chosen_file_name_already_used_in_the_list_is_refused(self):
        self.add("aaaaaaaaaaa")
        analysis = post(self.client, "/api/analyze/", {"url": watch("bbbbbbbbbbb")}).json()
        response = post(self.client, "/api/waitlist/", {
            "analysis_id": analysis["analysis_id"], "profile": "mp4", "resolution": "480", "filename": "Vidéo aaaaaaaaaaa",
        })
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "file_exists")

    def test_the_proposed_name_is_shifted_when_it_is_taken_in_the_list(self):
        # Deux vidéos différentes qui portent le même titre.
        with mock.patch.object(analysis_service, "extract_video_info", side_effect=lambda url: {**info_for(url), "title": "Même titre"}):
            first, second = self.add("aaaaaaaaaaa"), self.add("bbbbbbbbbbb")
        self.assertEqual(first["options"]["filename"], "Même titre")
        self.assertEqual(second["options"]["filename"], "Même titre (2)")

    def test_a_file_name_already_on_disk_is_refused_for_a_chosen_name(self):
        (self.udir / "Pris.mp4").write_bytes(b"x")
        analysis = post(self.client, "/api/analyze/", {"url": watch("dQw4w9WgXcQ")}).json()
        response = post(self.client, "/api/waitlist/", {
            "analysis_id": analysis["analysis_id"], "profile": "mp4", "resolution": "480", "filename": "Pris",
        })
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "file_exists")

    def test_request_without_url_or_analysis_and_bad_url_are_explained(self):
        for payload, code in (({}, "invalid_request"), ({"url": "https://example.com/x"}, None)):
            response = post(self.client, "/api/waitlist/", payload)
            self.assertEqual(response.status_code, 400)
            self.assertTrue(response.json()["error"]["message"])
            if code:
                self.assertEqual(response.json()["error"]["code"], code)

    def test_an_expired_analysis_is_reported(self):
        response = post(self.client, "/api/waitlist/", {"analysis_id": "00000000-0000-0000-0000-000000000000"})
        self.assertEqual(response.status_code, 410)
        self.assertEqual(response.json()["error"]["code"], "analysis_expired")

    def test_the_list_is_bounded(self):
        with mock.patch.object(waitlist, "MAX_ITEMS", 2):
            self.add("aaaaaaaaaaa"), self.add("bbbbbbbbbbb")
            response = post(self.client, "/api/waitlist/", {"url": watch("ccccccccccc")})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "waitlist_full")

    def test_items_keep_the_order_in_which_they_were_added(self):
        a, b, c = (self.add(v)["id"] for v in ("aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc"))
        self.assertEqual(self.ids(), [a, b, c])


class RemoveAndOrderTests(WaitlistTestCase):
    def test_remove_an_item(self):
        a, b = self.add("aaaaaaaaaaa")["id"], self.add("bbbbbbbbbbb")["id"]
        response = self.client.delete(f"/api/waitlist/{a}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([i["id"] for i in response.json()["items"]], [b])
        self.assertEqual(self.client.delete(f"/api/waitlist/{a}/").status_code, 404)

    def test_a_removed_video_can_be_added_again(self):
        item = self.add("aaaaaaaaaaa")["id"]
        self.client.delete(f"/api/waitlist/{item}/")
        self.add("aaaaaaaaaaa")

    def test_an_item_whose_download_is_running_cannot_be_removed(self):
        item = self.add("aaaaaaaaaaa")["id"]
        self.assertEqual(post(self.client, f"/api/waitlist/{item}/start/").status_code, 200)
        response = self.client.delete(f"/api/waitlist/{item}/")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "item_active")
        self.finish(item, "failed")
        self.assertEqual(self.client.delete(f"/api/waitlist/{item}/").status_code, 200)
        self.assertEqual(DownloadJob.objects.count(), 1, "retirer l'élément ne supprime pas la tâche")

    def test_reorder(self):
        a, b, c = (self.add(v)["id"] for v in ("aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc"))
        response = post(self.client, "/api/waitlist/reorder/", {"order": [c, a, b]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([i["id"] for i in response.json()["items"]], [c, a, b])
        self.assertEqual(self.ids(), [c, a, b], "l'ordre est enregistré")
        post(self.client, "/api/waitlist/reorder/", {"order": [b, c, a]})
        self.assertEqual(self.ids(), [b, c, a])

    def test_reorder_only_moves_the_items_listed_and_ignores_unknown_ones(self):
        a, b, c = (self.add(v)["id"] for v in ("aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc"))
        post(self.client, "/api/waitlist/reorder/", {"order": [c, "11111111-1111-1111-1111-111111111111", a]})
        self.assertEqual(self.ids(), [c, b, a], "a et c échangent leurs rangs, b reste au sien")

    def test_reorder_rejects_malformed_requests(self):
        a = self.add("aaaaaaaaaaa")["id"]
        for order in ("abc", [a, a], ["pas-un-uuid"], None, 3):
            response = post(self.client, "/api/waitlist/reorder/", {"order": order})
            self.assertEqual(response.status_code, 400, order)
            self.assertEqual(response.json()["error"]["code"], "invalid_order")

    def test_launched_items_do_not_lose_their_rank_when_the_queue_is_reordered(self):
        a, b, c = (self.add(v)["id"] for v in ("aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc"))
        post(self.client, f"/api/waitlist/{b}/start/")
        post(self.client, "/api/waitlist/reorder/", {"order": [c, a]})
        self.assertEqual(self.ids(), [c, b, a])

    def test_clear_finished_only_removes_successful_downloads(self):
        a, b, c = (self.add(v)["id"] for v in ("aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc"))
        for item in (a, b):
            post(self.client, f"/api/waitlist/{item}/start/")
        self.finish(a, "done")
        self.finish(b, "failed")
        data = post(self.client, "/api/waitlist/clear-finished/").json()
        self.assertEqual(data["removed"], 1)
        self.assertEqual([i["id"] for i in data["items"]], [b, c])


class StartTests(WaitlistTestCase):
    def test_start_one_creates_a_regular_job_linked_to_the_item(self):
        item = self.add("aaaaaaaaaaa")["id"]
        data = post(self.client, f"/api/waitlist/{item}/start/").json()
        self.assertFalse(data["scheduled"])
        entry = data["items"][0]
        self.assertEqual(entry["job"]["status"], "pending")
        self.assertTrue(entry["job"]["active"])
        job = DownloadJob.objects.get()
        self.assertEqual((job.platform, job.video_id, job.url), ("youtube", "aaaaaaaaaaa", watch("aaaaaaaaaaa")))
        self.assertEqual(job.options["filename"], "Vidéo aaaaaaaaaaa")
        self.assertEqual(job.options["cap"], 480)
        self.assertEqual(job.title, "Vidéo aaaaaaaaaaa")
        # la tâche est visible dans l'API des téléchargements existante, comme n'importe quelle autre
        listed = self.client.get("/api/downloads/").json()["jobs"]
        self.assertEqual([j["id"] for j in listed], [str(job.id)])

    def test_an_item_cannot_be_started_twice(self):
        item = self.add("aaaaaaaaaaa")["id"]
        post(self.client, f"/api/waitlist/{item}/start/")
        response = post(self.client, f"/api/waitlist/{item}/start/")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["error"]["code"], "already_started")
        self.assertEqual(DownloadJob.objects.count(), 1)

    def test_start_without_ffmpeg_is_refused_with_a_message(self):
        item = self.add("aaaaaaaaaaa")["id"]
        with mock.patch.object(waitlist, "system_status", return_value=STATUS_NO_FFMPEG):
            response = post(self.client, f"/api/waitlist/{item}/start/")
            all_response = post(self.client, "/api/waitlist/start-all/")
        for r in (response, all_response):
            self.assertEqual(r.status_code, 503)
            self.assertEqual(r.json()["error"]["code"], "ffmpeg_missing")
        self.assertEqual(DownloadJob.objects.count(), 0)

    def test_start_when_every_place_is_taken_schedules_the_item(self):
        ids = [self.add(v)["id"] for v in ("aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc")]
        for item in ids[:2]:
            self.assertFalse(post(self.client, f"/api/waitlist/{item}/start/").json()["scheduled"])
        data = post(self.client, f"/api/waitlist/{ids[2]}/start/").json()
        self.assertTrue(data["scheduled"])
        self.assertEqual(data["scheduled_count"], 1)
        self.assertTrue(data["items"][2]["scheduled"])
        self.assertIsNone(data["items"][2]["job"])
        self.assertEqual(data["capacity"], {"running": 2, "max": 2})
        self.assertEqual(DownloadJob.objects.count(), 2)

    def test_start_an_unknown_item_is_a_404(self):
        self.assertEqual(post(self.client, "/api/waitlist/11111111-1111-1111-1111-111111111111/start/").status_code, 404)

    def test_the_item_follows_the_job_when_the_same_video_is_already_downloading(self):
        item = self.add("aaaaaaaaaaa")["id"]
        existing = DownloadJob.objects.create(
            owner=self.user, platform="youtube", video_id="aaaaaaaaaaa", url=watch("aaaaaaaaaaa"), title="Lancée à l'accueil",
            options=DownloadOptions(profile="mp4", resolution="480", cap=480, audio_language=None).to_json(),
        )
        runner._active[str(existing.id)] = threading.Event()
        post(self.client, f"/api/waitlist/{item}/start/")
        self.assertEqual(DownloadJob.objects.count(), 1, "aucun doublon")
        self.assertEqual(WaitingItem.objects.get().job_id, existing.id)

    def test_an_interrupted_job_is_reported_as_failed_in_the_list(self):
        item = self.add("aaaaaaaaaaa")["id"]
        post(self.client, f"/api/waitlist/{item}/start/")
        runner._active.clear()  # le serveur a redémarré : plus aucun fil
        entry = self.listing()["items"][0]
        self.assertEqual(entry["job"]["status"], "failed")
        self.assertEqual(entry["job"]["error"]["code"], "interrupted")
        self.assertTrue(entry["job"]["error"]["retryable"])


class ScheduleTests(WaitlistTestCase):
    def test_start_all_plans_the_waiting_items_and_starts_them_in_list_order(self):
        a, b, c = (self.add(v)["id"] for v in ("aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc"))
        post(self.client, "/api/waitlist/reorder/", {"order": [c, b, a]})
        data = post(self.client, "/api/waitlist/start-all/").json()
        self.assertEqual(data["planned"], 3)
        self.assertEqual(data["scheduled_count"], 3)
        self.assertEqual(DownloadJob.objects.count(), 0, "rien ne part avant le répartiteur")

        self.assertTrue(waitlist.dispatch_next())
        self.assertTrue(waitlist.dispatch_next())
        self.assertEqual([j.video_id for j in DownloadJob.objects.order_by("created_at")], ["ccccccccccc", "bbbbbbbbbbb"])
        self.assertFalse(waitlist.dispatch_next(), "plus de place : on attend")
        self.assertEqual(DownloadJob.objects.count(), 2)
        self.assertEqual(waitlist.scheduled_ids(), {a})

        self.finish(c)  # une place se libère
        self.assertTrue(waitlist.dispatch_next())
        self.assertEqual(DownloadJob.objects.count(), 3)
        self.assertEqual(waitlist.scheduled_ids(), set())
        self.assertEqual(self.listing()["scheduled_count"], 0)

    def test_the_order_can_still_change_while_items_are_scheduled(self):
        for _ in range(2):  # remplit les deux places
            post(self.client, f"/api/waitlist/{self.add(f'{_}' * 11)['id']}/start/")
        b, c = self.add("bbbbbbbbbbb")["id"], self.add("ccccccccccc")["id"]
        post(self.client, "/api/waitlist/start-all/")
        post(self.client, "/api/waitlist/reorder/", {"order": [c, b]})
        job = self.finish(WaitingItem.objects.order_by("position").first().pk)
        self.assertTrue(waitlist.dispatch_next())
        self.assertEqual(DownloadJob.objects.exclude(pk=job.pk).latest("created_at").video_id, "ccccccccccc")

    def test_stop_unschedules_without_touching_running_downloads(self):
        a, b, c = (self.add(v)["id"] for v in ("aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc"))
        post(self.client, f"/api/waitlist/{a}/start/")
        post(self.client, "/api/waitlist/start-all/")
        data = post(self.client, "/api/waitlist/stop/").json()
        self.assertEqual(data["stopped"], 2)
        self.assertEqual(data["scheduled_count"], 0)
        self.assertEqual(DownloadJob.objects.count(), 1)
        self.assertEqual(WaitingItem.objects.filter(job__isnull=True).count(), 2, "ils restent dans la liste")
        self.assertTrue(waitlist.dispatch_next())
        self.assertEqual(DownloadJob.objects.count(), 1)

    def test_removing_a_scheduled_item_unschedules_it(self):
        a = self.add("aaaaaaaaaaa")["id"]
        post(self.client, "/api/waitlist/start-all/")
        self.client.delete(f"/api/waitlist/{a}/")
        self.assertEqual(waitlist.scheduled_ids(), set())

    def test_a_start_that_fails_is_recorded_on_the_item_and_does_not_block_the_others(self):
        a = self.add("aaaaaaaaaaa")["id"]
        self.add("bbbbbbbbbbb")
        post(self.client, "/api/waitlist/start-all/")
        (self.udir / "Vidéo aaaaaaaaaaa.mp4").write_bytes(b"x")  # un fichier de ce nom apparaît entre-temps
        self.assertTrue(waitlist.dispatch_next())
        entries = {i["id"]: i for i in self.listing()["items"]}
        self.assertEqual(entries[a]["start_error"]["code"], "file_exists")
        self.assertIn("Vidéo aaaaaaaaaaa", entries[a]["start_error"]["message"])
        self.assertFalse(entries[a]["scheduled"])
        self.assertTrue(waitlist.dispatch_next())
        self.assertEqual(DownloadJob.objects.get().video_id, "bbbbbbbbbbb")
        self.assertIsNotNone(self.listing()["items"][1]["job"])
        # une nouvelle tentative efface l'ancienne raison
        post(self.client, "/api/waitlist/start-all/")
        self.assertIsNone(self.listing()["items"][0]["start_error"])

    def test_an_unexpected_error_in_the_dispatcher_is_reported_not_swallowed(self):
        a = self.add("aaaaaaaaaaa")["id"]
        post(self.client, "/api/waitlist/start-all/")
        with mock.patch.object(waitlist, "dispatch_next", side_effect=RuntimeError("base verrouillée")), \
                mock.patch.object(waitlist, "connections"), mock.patch.object(waitlist, "_wake") as wake:
            waitlist._ensure_dispatcher.reset_mock()
            # un tour de boucle, exécuté directement
            with mock.patch.object(waitlist, "_dispatcher", None), self.assertLogs("ytmovie", "ERROR"):
                waitlist._dispatch_loop()
            wake.wait.assert_not_called()
        entry = self.listing()["items"][0]
        self.assertEqual(entry["id"], a)
        self.assertEqual(entry["start_error"]["code"], "internal_error")
        self.assertIn("base verrouillée", entry["start_error"]["detail"])
        self.assertEqual(waitlist.scheduled_ids(), set())


class PersistenceTests(WaitlistTestCase):
    def test_the_list_survives_a_server_restart_but_not_the_scheduling(self):
        a, b = self.add("aaaaaaaaaaa")["id"], self.add("bbbbbbbbbbb")["id"]
        post(self.client, "/api/waitlist/reorder/", {"order": [b, a]})
        post(self.client, "/api/waitlist/start-all/")
        # Redémarrage : la mémoire du processus est perdue, la base reste.
        waitlist._scheduled.clear()
        runner._active.clear()
        data = self.again().get("/api/waitlist/").json()
        self.assertEqual([i["id"] for i in data["items"]], [b, a])
        self.assertEqual(data["scheduled_count"], 0)
        self.assertTrue(all(i["job"] is None and not i["scheduled"] for i in data["items"]))
        first = data["items"][0]
        self.assertEqual(first["video"]["title"], "Vidéo bbbbbbbbbbb")
        self.assertEqual(first["options"]["resolution"], "480p")
        # et on peut relancer sans nouvelle analyse
        self.assertEqual(post(self.again(), f"/api/waitlist/{b}/start/").status_code, 200)

    def test_a_job_that_was_running_during_a_restart_stays_visible_and_retryable(self):
        a = self.add("aaaaaaaaaaa")["id"]
        post(self.client, f"/api/waitlist/{a}/start/")
        runner._active.clear()
        entry = self.again().get("/api/waitlist/").json()["items"][0]
        self.assertEqual(entry["job"]["status"], "failed")
        retried = post(self.client, f"/api/downloads/{entry['job']['id']}/retry/")
        self.assertEqual(retried.status_code, 200, retried.content)
        self.assertTrue(self.listing()["items"][0]["job"]["active"])


class PageTests(WaitlistTestCase):
    def test_page_and_navigation(self):
        for path in ("/waitlist/", "/"):
            html = self.client.get(path).content.decode()
            self.assertIn('href="/waitlist/"', html, path)
        html = self.client.get("/waitlist/").content.decode()
        self.assertIn('id="wl-queue"', html)
        self.assertRegex(html, r'href="/waitlist/"[^>]*aria-current="page"')
        self.assertIn("Content-Security-Policy", self.client.get("/waitlist/").headers)
        self.assertEqual(self.client.post("/waitlist/").status_code, 405)

    def test_download_page_offers_the_add_to_waitlist_button(self):
        self.assertIn('id="waitlist-btn"', self.client.get("/").content.decode())

    def test_static_assets_are_served(self):
        for name in ("waitlist.js", "waitlist-logic.js", "files.js"):
            self.assertEqual(self.client.get(f"/static/downloader/js/{name}").status_code, 200, name)

    def test_api_refuses_unknown_methods(self):
        self.assertEqual(self.client.put("/api/waitlist/").status_code, 405)
        self.assertEqual(self.client.get("/api/waitlist/start-all/").status_code, 405)


class ServiceUnitTests(WaitlistTestCase):
    def test_default_choice_matches_the_download_page(self):
        data = analysis_service.build_analysis(
            info_for(watch("aaaaaaaaaaa")), mock.Mock(platform="youtube", video_id="aaaaaaaaaaa", canonical_url=watch("aaaaaaaaaaa"))
        )
        choice = waitlist.default_choice(data)
        self.assertEqual(choice["profile"], data["default_profile"])
        self.assertEqual(choice["audio_language"], data["default_audio_language"])
        self.assertEqual(choice["subtitles"], {"manual": data["subtitles"]["default_manual"], "automatic": []})

    def test_parse_ids(self):
        good = "11111111-1111-1111-1111-111111111111"
        self.assertEqual(waitlist.parse_ids([good.upper()]), [good])
        with self.assertRaises(AppError):
            waitlist.parse_ids([good, good])


class RealDownloadTests(TransactionTestCase):
    """De bout en bout : vrais fils, vrai téléchargement (yt-dlp contre un serveur HTTP local)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        for override in (
            override_settings(YTMOVIE_DIR=self.dir, YTMOVIE_MAX_CONCURRENT_DOWNLOADS=1),
            mock.patch.object(waitlist, "system_status", return_value=STATUS_OK),
            mock.patch.object(waitlist, "POLL_SECONDS", 0.05),
        ):
            override.enable() if hasattr(override, "enable") else override.start()
            self.addCleanup(override.disable if hasattr(override, "disable") else override.stop)
        self.addCleanup(runner._active.clear)
        self.addCleanup(waitlist._scheduled.clear)
        self.client = Client()
        self.user = login(self.client)

    @property
    def udir(self) -> Path:
        """Dossier de téléchargement du compte de test (un sous-dossier par compte)."""
        path = self.dir / f"u{self.user.pk}"
        path.mkdir(exist_ok=True)
        return path

    def make_item(self, url: str, video_id: str, position: int) -> WaitingItem:
        options = DownloadOptions(profile="mp4", resolution="480", cap=480, audio_language=None, filename=f"Essai {video_id}")
        return WaitingItem.objects.create(
            owner=self.user, position=position, platform="youtube", video_id=video_id, url=url, title=f"Essai {video_id}",
            video={"title": f"Essai {video_id}", "channel": "", "thumbnail": "", "duration": None},
            options=options.to_json(), summary={"format": "MP4", "resolution": "480p"},
        )

    def wait_for(self, predicate, timeout=60):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(0.05)
        self.fail("délai dépassé")

    def test_start_one_downloads_the_file_through_the_regular_runner(self):
        with LocalMediaServer(delay=0.01) as server:
            item = self.make_item(server.url(), "aaaaaaaaaaa", 0)
            self.assertEqual(post(self.client, f"/api/waitlist/{item.pk}/start/").status_code, 200)
            self.wait_for(lambda: not self.client.get("/api/waitlist/").json()["items"][0]["job"]["active"])
        entry = self.client.get("/api/waitlist/").json()["items"][0]
        self.assertEqual(entry["job"]["status"], "done", entry["job"].get("error"))
        self.assertEqual(entry["job"]["files"][0]["name"], "Essai aaaaaaaaaaa.mp4")
        self.assertEqual((self.udir / "Essai aaaaaaaaaaa.mp4").read_bytes(), PAYLOAD)

    def test_start_all_runs_the_list_in_order_one_download_at_a_time(self):
        with LocalMediaServer(delay=0.01) as server:
            first = self.make_item(server.url(), "aaaaaaaaaaa", 0)
            second = self.make_item(server.url(), "bbbbbbbbbbb", 1)
            third = self.make_item(server.url(), "ccccccccccc", 2)
            self.assertEqual(post(self.client, "/api/waitlist/start-all/").json()["planned"], 3)
            peak = 0

            def finished():
                nonlocal peak
                items = self.client.get("/api/waitlist/").json()["items"]
                peak = max(peak, sum(1 for i in items if i["job"] and i["job"]["active"]))
                return all(i["job"] and i["job"]["status"] == "done" for i in items)

            self.wait_for(finished, timeout=120)
        self.assertEqual(peak, 1, "une seule place : jamais deux téléchargements en même temps")
        order = [j.video_id for j in DownloadJob.objects.order_by("created_at")]
        self.assertEqual(order, ["aaaaaaaaaaa", "bbbbbbbbbbb", "ccccccccccc"])
        for item in (first, second, third):
            self.assertTrue((self.udir / f"Essai {item.video_id}.mp4").exists())
        self.wait_for(lambda: not waitlist.dispatcher_alive())
        self.assertEqual(waitlist.scheduled_ids(), set())
