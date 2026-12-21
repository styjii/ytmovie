"""Isolation entre comptes : chacun ne voit, ne modifie et ne supprime que ses propres données."""

import json
import uuid
from pathlib import Path
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import Client, override_settings

from downloader.models import DownloadJob, VideoAnalysis, WaitingItem
from downloader.services import files, naming, runner, waitlist

from .helpers import login
from .test_waitlist import STATUS_OK, WaitlistTestCase, post, watch

User = get_user_model()
A, B = "aaaaaaaaaaa", "bbbbbbbbbbb"


class TwoUsersCase(WaitlistTestCase):
    """Alice (`self.client`) et Bob (`self.bob_client`), sur le même serveur."""

    def setUp(self):
        super().setUp()
        cache.clear()
        self.bob_client = Client()
        self.bob = login(self.bob_client, "bob")
        patcher = mock.patch("downloader.views.system_status", return_value=STATUS_OK)
        patcher.start()
        self.addCleanup(patcher.stop)

    def add_as(self, client, video_id, **extra):
        response = post(client, "/api/waitlist/", {"url": watch(video_id), **extra})
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["item"]

    def listing_of(self, client):
        return client.get("/api/waitlist/").json()

    def start_download(self, client, video_id, **extra):
        analysis = post(client, "/api/analyze/", {"url": watch(video_id)}).json()
        payload = {"analysis_id": analysis["analysis_id"], "profile": "mp4", "resolution": "720", "audio_language": None,
                   "subtitles": {"manual": [], "automatic": []}, **extra}
        response = post(client, "/api/downloads/", payload)
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["job"]


class AnonymousTests(TwoUsersCase):
    def test_every_page_and_api_route_refuses_anonymous_visitors(self):
        anon = Client()
        item, job = uuid.uuid4(), uuid.uuid4()
        pages = ["/", "/waitlist/", "/settings/cookies/", "/settings/cookies/extension.zip", f"/downloads/{job}/files/0/"]
        for path in pages:
            response = anon.get(path)
            self.assertEqual(response.status_code, 302, path)
            self.assertTrue(response["Location"].startswith("/accounts/login/?next="), path)
        gets = ["/api/status/", "/api/platforms/", "/api/waitlist/", "/api/downloads/", f"/api/downloads/{job}/",
                f"/api/downloads/{job}/files/0/check/", "/api/cookies/", "/api/cookies/browsers/"]
        posts = ["/api/analyze/", "/api/filename/", "/api/waitlist/", "/api/waitlist/reorder/", "/api/waitlist/start-all/",
                 "/api/waitlist/stop/", "/api/waitlist/clear-finished/", f"/api/waitlist/{item}/start/", "/api/downloads/",
                 f"/api/downloads/{job}/cancel/", f"/api/downloads/{job}/retry/"]
        for path in gets:
            response = anon.get(path)
            self.assertEqual(response.status_code, 401, path)
            self.assertEqual(response.json()["error"]["code"], "auth_required", path)
        for path in posts:
            response = post(anon, path, {})
            self.assertEqual(response.status_code, 401, path)
            self.assertEqual(response.json()["error"]["code"], "auth_required", path)
        self.assertEqual(anon.delete(f"/api/waitlist/{item}/").status_code, 401)
        self.assertFalse(DownloadJob.objects.exists() or WaitingItem.objects.exists())

    def test_the_cookie_agent_keeps_its_own_token_authentication(self):
        response = post(Client(), "/api/cookies/agent-import/", {"cookies": "x"})
        self.assertEqual(response.status_code, 401)
        self.assertNotEqual(response.json()["error"]["code"], "auth_required")


class WaitlistIsolationTests(TwoUsersCase):
    def test_each_account_only_sees_its_own_list(self):
        a = self.add_as(self.client, A)
        b = self.add_as(self.bob_client, B)
        self.assertEqual([i["id"] for i in self.listing_of(self.client)["items"]], [a["id"]])
        self.assertEqual([i["id"] for i in self.listing_of(self.bob_client)["items"]], [b["id"]])

    def test_ranks_are_per_list(self):
        self.add_as(self.client, A)
        self.add_as(self.client, "ccccccccccc")
        first_of_bob = self.add_as(self.bob_client, B)
        self.assertEqual(WaitingItem.objects.get(pk=first_of_bob["id"]).position, 0)
        self.assertEqual(list(WaitingItem.objects.filter(owner=self.user).values_list("position", flat=True).order_by("position")), [0, 1])

    def test_another_account_cannot_read_remove_or_start_an_item(self):
        a = self.add_as(self.client, A)["id"]
        for response in (
            self.bob_client.delete(f"/api/waitlist/{a}/"),
            post(self.bob_client, f"/api/waitlist/{a}/start/"),
        ):
            self.assertEqual(response.status_code, 404, response.content)
            self.assertEqual(response.json()["error"]["code"], "not_found")
        item = WaitingItem.objects.get(pk=a)
        self.assertEqual((item.owner_id, item.job_id), (self.user.pk, None))
        self.assertFalse(DownloadJob.objects.exists())
        self.assertEqual(waitlist.scheduled_ids(), set())

    def test_the_answer_for_a_foreign_item_is_the_same_as_for_a_missing_one(self):
        a = self.add_as(self.client, A)["id"]
        foreign = self.bob_client.delete(f"/api/waitlist/{a}/")
        missing = self.bob_client.delete(f"/api/waitlist/{uuid.uuid4()}/")
        self.assertEqual((foreign.status_code, foreign.json()), (missing.status_code, missing.json()))

    def test_reordering_ignores_the_items_of_other_accounts(self):
        a1, a2 = self.add_as(self.client, A)["id"], self.add_as(self.client, "ccccccccccc")["id"]
        b1 = self.add_as(self.bob_client, B)["id"]
        response = post(self.bob_client, "/api/waitlist/reorder/", {"order": [a2, a1, b1]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual([i["id"] for i in self.listing_of(self.client)["items"]], [a1, a2], "la liste d'Alice n'a pas bougé")
        self.assertEqual([i["id"] for i in self.listing_of(self.bob_client)["items"]], [b1])

    def test_planning_and_stopping_only_concern_the_caller(self):
        a = self.add_as(self.client, A)["id"]
        b = self.add_as(self.bob_client, B)["id"]
        self.assertEqual(post(self.client, "/api/waitlist/start-all/").json()["planned"], 1)
        self.assertEqual(waitlist.scheduled_ids(self.user.pk), {a})
        self.assertEqual(waitlist.scheduled_ids(self.bob.pk), set())
        self.assertEqual(post(self.bob_client, "/api/waitlist/start-all/").json()["planned"], 1)
        self.assertEqual(post(self.bob_client, "/api/waitlist/stop/").json()["stopped"], 1)
        self.assertEqual(waitlist.scheduled_ids(), {a}, "Bob n'a arrêté que sa propre planification")
        items = {i["id"]: i for i in self.listing_of(self.client)["items"]}
        self.assertTrue(items[a]["scheduled"])
        self.assertNotIn(b, items)

    def test_clearing_finished_items_only_touches_the_caller(self):
        a = self.add_as(self.client, A)["id"]
        b = self.add_as(self.bob_client, B)["id"]
        for client, item in ((self.client, a), (self.bob_client, b)):
            post(client, f"/api/waitlist/{item}/start/")
            self.finish(item)
        self.assertEqual(post(self.bob_client, "/api/waitlist/clear-finished/").json()["removed"], 1)
        self.assertTrue(WaitingItem.objects.filter(pk=a).exists())
        self.assertFalse(WaitingItem.objects.filter(pk=b).exists())

    def test_the_dispatcher_starts_items_of_every_account_for_their_owner(self):
        a = self.add_as(self.client, A)["id"]
        b = self.add_as(self.bob_client, B)["id"]
        post(self.client, "/api/waitlist/start-all/")
        post(self.bob_client, "/api/waitlist/start-all/")
        self.assertTrue(waitlist.dispatch_next())
        self.assertTrue(waitlist.dispatch_next())
        self.assertEqual(DownloadJob.objects.get(video_id=A).owner_id, self.user.pk)
        self.assertEqual(DownloadJob.objects.get(video_id=B).owner_id, self.bob.pk)
        self.assertEqual(WaitingItem.objects.get(pk=a).job.owner_id, self.user.pk)
        self.assertEqual(WaitingItem.objects.get(pk=b).job.owner_id, self.bob.pk)

    def test_the_free_places_are_shared_fairly_between_lists(self):
        for video in ("a1aaaaaaaaa", "a2aaaaaaaaa"):
            self.add_as(self.client, video)
        self.add_as(self.bob_client, B)
        post(self.client, "/api/waitlist/start-all/")
        post(self.bob_client, "/api/waitlist/start-all/")
        self.assertTrue(waitlist.dispatch_next())
        self.assertTrue(waitlist.dispatch_next())  # deux places : un téléchargement chacun, pas deux pour Alice
        self.assertEqual(sorted(DownloadJob.objects.values_list("owner_id", flat=True)), sorted([self.user.pk, self.bob.pk]))

    def test_the_same_video_in_two_lists_is_independent(self):
        a = self.add_as(self.client, A)
        b = self.add_as(self.bob_client, A)
        self.assertNotEqual(a["id"], b["id"])
        self.assertEqual(WaitingItem.objects.filter(video_id=A).count(), 2)
        # même titre proposé aux deux : chacun a son dossier, aucun nom n'est « déjà pris » par l'autre
        self.assertEqual(a["options"]["filename"], b["options"]["filename"])

    def test_the_limit_of_items_is_per_account(self):
        with mock.patch.object(waitlist, "MAX_ITEMS", 1):
            self.add_as(self.client, A)
            self.add_as(self.bob_client, B)
            refused = post(self.client, "/api/waitlist/", {"url": watch("ccccccccccc")})
            self.assertEqual(refused.json()["error"]["code"], "waitlist_full")


class AnalysisAndDownloadIsolationTests(TwoUsersCase):
    def test_an_analysis_cannot_be_used_by_another_account(self):
        analysis = post(self.client, "/api/analyze/", {"url": watch(A)}).json()
        payload = {"analysis_id": analysis["analysis_id"], "profile": "mp4", "resolution": "720", "audio_language": None,
                   "subtitles": {"manual": [], "automatic": []}}
        for path, body in (("/api/downloads/", payload), ("/api/filename/", {"analysis_id": analysis["analysis_id"], "filename": "x"}),
                           ("/api/waitlist/", {"analysis_id": analysis["analysis_id"], **payload})):
            response = post(self.bob_client, path, body)
            self.assertEqual(response.status_code, 410, (path, response.content))
            self.assertEqual(response.json()["error"]["code"], "analysis_expired", path)
        self.assertFalse(DownloadJob.objects.exists() or WaitingItem.objects.exists())
        self.assertEqual(VideoAnalysis.objects.get().owner_id, self.user.pk)

    def test_jobs_are_private(self):
        job = self.start_download(self.client, A)
        self.assertEqual(self.bob_client.get("/api/downloads/").json()["jobs"], [])
        self.assertEqual([j["id"] for j in self.client.get("/api/downloads/").json()["jobs"]], [job["id"]])
        for response in (
            self.bob_client.get(f"/api/downloads/{job['id']}/"),
            post(self.bob_client, f"/api/downloads/{job['id']}/cancel/"),
            post(self.bob_client, f"/api/downloads/{job['id']}/retry/"),
            self.bob_client.get(f"/api/downloads/{job['id']}/files/0/check/"),
        ):
            self.assertEqual(response.status_code, 404, response.content)
        self.assertEqual(DownloadJob.objects.get().status, "pending", "rien n'a été annulé par Bob")

    def test_bob_does_not_get_alices_running_job_for_the_same_video(self):
        alice = self.start_download(self.client, A)
        bob = self.start_download(self.bob_client, A)
        self.assertNotEqual(alice["id"], bob["id"], "chaque compte a sa propre tâche, même pour la même vidéo")
        self.assertEqual({j.owner_id for j in DownloadJob.objects.all()}, {self.user.pk, self.bob.pk})

    @override_settings(YTMOVIE_MAX_CONCURRENT_DOWNLOADS=6)
    def test_each_account_downloads_into_its_own_folder_so_names_never_collide(self):
        alice = self.start_download(self.client, A, filename="Même nom")
        bob = self.start_download(self.bob_client, A, filename="Même nom")  # pas de conflit « fichier déjà présent »
        self.assertEqual(alice["filename"]["stem"], bob["filename"]["stem"])
        self.udir.mkdir(exist_ok=True)
        (self.dir / files.user_dir_name(self.user.pk)).mkdir(exist_ok=True)
        (self.dir / files.user_dir_name(self.user.pk) / "Pris.mp4").write_bytes(b"x")
        # le fichier d'Alice ne bloque ni ne révèle rien à Bob
        self.assertEqual(naming.existing_files("Pris", self.bob.pk), [])
        self.assertEqual(naming.existing_files("Pris", self.user.pk), ["Pris.mp4"])
        refused = post(self.client, "/api/downloads/", {"analysis_id": post(self.client, "/api/analyze/", {"url": watch("ccccccccccc")}).json()["analysis_id"],
                                                         "profile": "mp4", "resolution": "720", "audio_language": None,
                                                         "subtitles": {"manual": [], "automatic": []}, "filename": "Pris"})
        self.assertEqual(refused.status_code, 409)
        allowed = post(self.bob_client, "/api/downloads/", {"analysis_id": post(self.bob_client, "/api/analyze/", {"url": watch("ddddddddddd")}).json()["analysis_id"],
                                                            "profile": "mp4", "resolution": "720", "audio_language": None,
                                                            "subtitles": {"manual": [], "automatic": []}, "filename": "Pris"})
        self.assertEqual(allowed.status_code, 201, allowed.content)

    def test_the_conflict_message_of_one_account_never_names_the_files_of_another(self):
        (self.dir / files.user_dir_name(self.bob.pk)).mkdir()
        (self.dir / files.user_dir_name(self.bob.pk) / "Secret de Bob.mp4").write_bytes(b"x")
        analysis = post(self.client, "/api/analyze/", {"url": watch(A)}).json()
        response = post(self.client, "/api/filename/", {"analysis_id": analysis["analysis_id"], "filename": "Secret de Bob"})
        self.assertEqual(response.status_code, 200, "ce nom est libre pour Alice")
        self.assertNotIn("Secret de Bob.mp4", json.dumps(self.client.get("/api/downloads/").json()))


class FileIsolationTests(TwoUsersCase):
    def make_finished_job(self, owner, name):
        folder = self.dir / files.user_dir_name(owner.pk)
        folder.mkdir(exist_ok=True)
        (folder / name).write_bytes(b"CONTENU-" + name.encode())
        return DownloadJob.objects.create(
            owner=owner, video_id=A, url=watch(A), status="done", options={},
            files=[{"name": f"{files.user_dir_name(owner.pk)}/{name}", "size": 10, "kind": "video"}],
        )

    def test_the_owner_downloads_the_file_and_others_get_a_404(self):
        job = self.make_finished_job(self.user, "alice.mp4")
        url = f"/downloads/{job.id}/files/0/"
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), b"CONTENU-alice.mp4")
        self.assertEqual(self.bob_client.get(url).status_code, 404)
        self.assertEqual(self.bob_client.get(f"/api/downloads/{job.id}/files/0/check/").status_code, 404)

    def test_a_job_can_never_point_into_another_accounts_folder(self):
        bob_job = self.make_finished_job(self.bob, "bob.mp4")
        # une tâche d'Alice (base corrompue ou bug) dont le chemin vise le dossier de Bob
        evil = DownloadJob.objects.create(
            owner=self.user, video_id=A, url=watch(A), status="done", options={},
            files=[{"name": bob_job.files[0]["name"], "size": 10, "kind": "video"}],
        )
        self.assertEqual(self.client.get(f"/downloads/{evil.id}/files/0/").status_code, 404)
        self.assertIsNone(files.resolve_download_file(bob_job.files[0]["name"], self.user.pk))
        self.assertIsNotNone(files.resolve_download_file(bob_job.files[0]["name"], self.bob.pk))

    def test_legacy_files_at_the_root_still_open_for_their_owner(self):
        (self.dir / "ancien.mp4").write_bytes(b"ANCIEN")
        job = DownloadJob.objects.create(owner=self.user, video_id=A, url=watch(A), status="done", options={},
                                         files=[{"name": "ancien.mp4", "size": 6, "kind": "video"}])
        self.assertEqual(b"".join(self.client.get(f"/downloads/{job.id}/files/0/").streaming_content), b"ANCIEN")
        self.assertEqual(self.bob_client.get(f"/downloads/{job.id}/files/0/").status_code, 404)


class PersistenceTests(TwoUsersCase):
    def test_lists_survive_logout_and_login(self):
        self.user.set_password("un-mot-de-passe-solide-42")
        self.user.save()
        self.client.force_login(self.user)  # (changer le mot de passe ferme les sessions ouvertes)
        a = self.add_as(self.client, A)["id"]
        job = self.start_download(self.client, "ccccccccccc")
        self.assertEqual(self.client.post("/accounts/logout/").status_code, 302)
        self.assertEqual(self.client.get("/api/waitlist/").status_code, 401)
        response = self.client.post("/accounts/login/", {"username": self.user.username, "password": "un-mot-de-passe-solide-42"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual([i["id"] for i in self.listing_of(self.client)["items"]], [a])
        self.assertEqual([j["id"] for j in self.client.get("/api/downloads/").json()["jobs"]], [job["id"]])

    def test_deleting_an_account_removes_its_data_and_only_its_data(self):
        self.add_as(self.client, A)
        b = self.add_as(self.bob_client, B)["id"]
        self.start_download(self.client, "ccccccccccc")
        self.user.delete()
        self.assertEqual([str(i.pk) for i in WaitingItem.objects.all()], [b])
        self.assertFalse(DownloadJob.objects.exists())


class UpgradeTests(TwoUsersCase):
    """Données créées avant l'authentification (propriétaire vide)."""

    def make_orphans(self):
        item = WaitingItem.objects.create(
            owner=None, position=0, platform="youtube", video_id=A, url=watch(A), title="Ancien",
            video={"title": "Ancien", "channel": "", "thumbnail": "", "duration": None},
            options={"profile": "mp4", "resolution": "720", "cap": 720, "audio_language": None, "filename": "Ancien"},
            summary={},
        )
        job = DownloadJob.objects.create(owner=None, video_id=B, url=watch(B), status="done", options={})
        return item, job

    def test_orphans_are_invisible_to_everyone(self):
        item, job = self.make_orphans()
        for client in (self.client, self.bob_client):
            self.assertEqual(self.listing_of(client)["items"], [])
            self.assertEqual(client.get("/api/downloads/").json()["jobs"], [])
            self.assertEqual(client.get(f"/api/downloads/{job.id}/").status_code, 404)
            self.assertEqual(client.delete(f"/api/waitlist/{item.id}/").status_code, 404)

    def test_the_command_attaches_them_to_the_chosen_account(self):
        from io import StringIO

        from django.core.management import call_command

        item, job = self.make_orphans()
        self.add_as(self.client, "ccccccccccc")
        out = StringIO()
        call_command("claim_legacy_data", "alice", stdout=out)
        item.refresh_from_db(), job.refresh_from_db()
        self.assertEqual((item.owner_id, job.owner_id), (self.user.pk, self.user.pk))
        self.assertEqual(item.position, 1, "après les éléments déjà présents dans la liste d'Alice")
        self.assertEqual(self.listing_of(self.bob_client)["items"], [])
        self.assertEqual(len(self.listing_of(self.client)["items"]), 2)
        from django.core.management.base import CommandError

        with self.assertRaises(CommandError):
            call_command("claim_legacy_data", "inconnu", stdout=out)
