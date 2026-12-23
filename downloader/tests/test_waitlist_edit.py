"""Liste d'attente : ajouter une vidéo avec ses options, puis modifier ses réglages avant le téléchargement."""

import re
from unittest import mock

from django.test import Client

from downloader.models import DownloadJob, WaitingItem
from downloader.services import analysis as analysis_service
from downloader.services import files, waitlist

from .test_isolation import A, B, TwoUsersCase
from .test_waitlist import info_for, post, watch

CHOICE = {
    "profile": "webm", "resolution": "720", "audio_language": "en-US",
    "subtitles": {"manual": ["fr", "en"], "automatic": ["de"]}, "filename": "Mon choix",
}


def patch(client, path, payload=None):
    import json

    return client.patch(path, data=json.dumps(payload or {}), content_type="application/json")


class EditCase(TwoUsersCase):
    def add_configured(self, client=None, video_id=A, **choice):
        """Ajout « avec options » : analyse, puis enregistrement des choix (comme la fenêtre de la page)."""
        client = client or self.client
        analysis = post(client, "/api/analyze/", {"url": watch(video_id)}).json()
        response = post(client, "/api/waitlist/", {"analysis_id": analysis["analysis_id"], **(choice or CHOICE)})
        self.assertEqual(response.status_code, 201, response.content)
        return response.json()["item"]

    def item_url(self, item_id):
        return f"/api/waitlist/{item_id}/"


class AddWithOptionsTests(EditCase):
    def test_the_chosen_options_are_saved_and_shown(self):
        item = self.add_configured()
        row = WaitingItem.objects.get(pk=item["id"])
        self.assertEqual(
            (row.options["profile"], row.options["resolution"], row.options["audio_language"], row.options["filename"]),
            ("webm", "720", "en-US", "Mon choix"),
        )
        self.assertEqual((row.options["manual_subtitles"], row.options["auto_subtitles"]), (["fr", "en"], ["de"]))
        self.assertEqual(item["options"]["filename"], "Mon choix")
        self.assertEqual(item["options"]["audio"], "en-US")
        self.assertEqual(item["options"]["manual_subtitles"], ["fr", "en"])

    def test_the_analysis_is_kept_with_the_item_without_what_is_recomputed(self):
        for item in (self.add_configured(), self.add_as(self.client, "ccccccccccc")):  # avec options, et ajout rapide
            stored = WaitingItem.objects.get(pk=item["id"]).analysis
            assert stored is not None
            self.assertTrue(stored["profiles"] and stored["subtitles"] and stored["audio_languages"])
            self.assertNotIn("filename", stored)
            self.assertNotIn("analysis_id", stored)


class ReadForEditTests(EditCase):
    def test_get_returns_the_analysis_and_the_current_choices(self):
        item = self.add_configured()
        response = self.client.get(self.item_url(item["id"]))
        self.assertEqual(response.status_code, 200, response.content)
        data = response.json()
        self.assertEqual(data["values"], CHOICE)
        self.assertEqual({p["key"] for p in data["analysis"]["profiles"]}, {"mp4", "webm", "mkv", "auto"})
        info = data["analysis"]["filename"]
        self.assertTrue(info["suggested"] and info["limit"] and info["unit"])
        self.assertEqual(data["item"]["id"], item["id"])
        self.assertNotIn("analysis_id", data["analysis"])

    def test_quick_added_items_are_editable_too(self):
        item = self.add_as(self.client, A)
        values = self.client.get(self.item_url(item["id"])).json()["values"]
        self.assertEqual((values["profile"], values["resolution"], values["audio_language"]), ("mp4", "480", "fr-FR"))
        self.assertEqual(values["subtitles"], {"manual": ["fr"], "automatic": []})


class UpdateTests(EditCase):
    def test_patch_saves_the_new_choices_in_the_database(self):
        item = self.add_configured()
        change = {"profile": "mkv", "resolution": "1080", "audio_language": None,
                  "subtitles": {"manual": [], "automatic": ["de", "fr"]}, "filename": "Autre nom"}
        response = patch(self.client, self.item_url(item["id"]), change)
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(body["item_id"], item["id"])
        listed = next(i for i in body["items"] if i["id"] == item["id"])
        self.assertEqual((listed["options"]["format"], listed["options"]["resolution"]), ("MKV (AV1 + Opus)", "1080p"))
        row = WaitingItem.objects.get(pk=item["id"])
        self.assertEqual(
            (row.options["profile"], row.options["resolution"], row.options["cap"], row.options["audio_language"]),
            ("mkv", "1080", 1080, None),
        )
        self.assertEqual((row.options["manual_subtitles"], row.options["auto_subtitles"], row.options["filename"]),
                         ([], ["de", "fr"], "Autre nom"))
        self.assertEqual(row.summary["container"], "mkv")
        self.assertEqual(self.client.get(self.item_url(item["id"])).json()["values"]["profile"], "mkv")

    def test_position_and_other_items_are_untouched(self):
        first, second = self.add_as(self.client, A)["id"], self.add_as(self.client, "ccccccccccc")["id"]
        patch(self.client, self.item_url(first), {**CHOICE, "filename": "Premier"})
        self.assertEqual([i["id"] for i in self.listing_of(self.client)["items"]], [first, second])
        self.assertEqual(WaitingItem.objects.get(pk=second).options["profile"], "mp4")

    def test_the_name_is_kept_when_the_request_has_none(self):
        item = self.add_configured()
        patch(self.client, self.item_url(item["id"]), {"profile": "mp4", "resolution": "480"})
        self.assertEqual(WaitingItem.objects.get(pk=item["id"]).options["filename"], "Mon choix")

    def test_the_same_name_can_be_saved_again(self):
        item = self.add_configured()
        response = patch(self.client, self.item_url(item["id"]), CHOICE)
        self.assertEqual(response.status_code, 200, response.content)

    def test_the_new_choices_apply_to_the_future_download(self):
        item = self.add_configured()
        patch(self.client, self.item_url(item["id"]), {**CHOICE, "profile": "mkv", "resolution": "1080", "filename": "Final"})
        self.assertEqual(post(self.client, f"/api/waitlist/{item['id']}/start/").status_code, 200)
        job = DownloadJob.objects.get()
        self.assertEqual((job.options["profile"], job.options["cap"], job.options["filename"]), ("mkv", 1080, "Final"))
        self.assertEqual((job.options["audio_language"], job.options["manual_subtitles"], job.options["auto_subtitles"]),
                         ("en-US", ["fr", "en"], ["de"]))

    def test_a_scheduled_item_uses_the_choices_saved_before_it_starts(self):
        item = self.add_configured()
        post(self.client, "/api/waitlist/start-all/")
        self.assertTrue(self.listing_of(self.client)["items"][0]["scheduled"])
        patch(self.client, self.item_url(item["id"]), {**CHOICE, "resolution": "1080", "filename": "Planifiée"})
        self.assertTrue(waitlist.dispatch_next())
        job = DownloadJob.objects.get()
        self.assertEqual((job.options["resolution"], job.options["filename"]), ("1080", "Planifiée"))

    def test_an_old_failure_reason_is_cleared(self):
        item = self.add_configured()
        WaitingItem.objects.filter(pk=item["id"]).update(start_error={"code": "x", "message": "échec"})
        patch(self.client, self.item_url(item["id"]), CHOICE)
        self.assertEqual(WaitingItem.objects.get(pk=item["id"]).start_error, {})


class ValidationTests(EditCase):
    def setUp(self):
        super().setUp()
        self.item = self.add_configured()
        self.before = WaitingItem.objects.values().get(pk=self.item["id"])

    def refused(self, payload, status=400, code=None):
        response = patch(self.client, self.item_url(self.item["id"]), payload)
        self.assertEqual(response.status_code, status, response.content)
        if code:
            self.assertEqual(response.json()["error"]["code"], code)
        self.assertEqual(WaitingItem.objects.values().get(pk=self.item["id"]), self.before, "rien n'est enregistré")

    def test_options_the_video_does_not_offer_are_refused(self):
        self.refused({**CHOICE, "profile": "avi"}, code="invalid_options")
        self.refused({**CHOICE, "resolution": "4320"}, code="invalid_options")
        self.refused({**CHOICE, "profile": "mp4", "resolution": "2160"}, code="invalid_options")
        self.refused({**CHOICE, "audio_language": "es-ES"}, code="invalid_options")
        self.refused({**CHOICE, "subtitles": {"manual": ["zz"], "automatic": []}}, code="invalid_options")
        self.refused({**CHOICE, "subtitles": "tout"}, code="invalid_options")

    def test_a_name_used_by_another_waiting_video_is_refused(self):
        self.add_configured(video_id="ccccccccccc", **{**CHOICE, "filename": "Déjà pris"})
        self.refused({**CHOICE, "filename": "Déjà pris"}, status=409, code="file_exists")

    def test_a_name_of_an_existing_file_is_refused(self):
        (self.udir / "Sur le disque.mp4").write_bytes(b"x")
        self.refused({**CHOICE, "filename": "Sur le disque"}, status=409, code="file_exists")

    def test_an_invalid_name_is_refused(self):
        self.refused({**CHOICE, "filename": ""}, code="invalid_filename")

    def test_malformed_requests_are_refused(self):
        response = self.client.patch(self.item_url(self.item["id"]), data="pas du json", content_type="application/json")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error"]["code"], "invalid_json")


class StartedItemTests(EditCase):
    def test_a_launched_item_can_no_longer_be_modified(self):
        item = self.add_configured()
        post(self.client, f"/api/waitlist/{item['id']}/start/")
        before = dict(WaitingItem.objects.get(pk=item["id"]).options)
        for response in (self.client.get(self.item_url(item["id"])), patch(self.client, self.item_url(item["id"]), CHOICE)):
            self.assertEqual(response.status_code, 409, response.content)
            self.assertEqual(response.json()["error"]["code"], "item_started")
        self.assertEqual(WaitingItem.objects.get(pk=item["id"]).options, before)


class LegacyItemTests(EditCase):
    """Éléments ajoutés avant que l'analyse soit conservée : elle est relue sur le site, une seule fois."""

    def legacy_item(self):
        item = self.add_as(self.client, A)
        WaitingItem.objects.filter(pk=item["id"]).update(analysis=None)
        return item

    def test_the_analysis_is_read_again_once_then_kept(self):
        item = self.legacy_item()
        with mock.patch.object(analysis_service, "extract_video_info", side_effect=info_for) as extract:
            first = self.client.get(self.item_url(item["id"]))
            second = self.client.get(self.item_url(item["id"]))
        self.assertEqual((first.status_code, second.status_code), (200, 200))
        self.assertEqual(extract.call_count, 1)
        kept = WaitingItem.objects.get(pk=item["id"]).analysis
        assert kept is not None
        self.assertTrue(kept["profiles"])
        self.assertEqual(first.json()["values"]["profile"], "mp4", "les choix déjà enregistrés sont conservés")

    def test_patch_works_without_a_previous_read(self):
        item = self.legacy_item()
        response = patch(self.client, self.item_url(item["id"]), {**CHOICE, "filename": "Ancien élément"})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(WaitingItem.objects.get(pk=item["id"]).options["profile"], "webm")

    def test_a_video_that_is_gone_gives_a_clear_error_and_changes_nothing(self):
        from downloader.errors import AppError

        item = self.legacy_item()
        before = WaitingItem.objects.values().get(pk=item["id"])
        gone = AppError("video_unavailable", "Cette vidéo n'est plus disponible.", 404)
        with mock.patch.object(analysis_service, "extract_video_info", side_effect=gone):
            response = patch(self.client, self.item_url(item["id"]), CHOICE)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["error"]["code"], "video_unavailable")
        self.assertEqual(WaitingItem.objects.values().get(pk=item["id"]), before)


class IsolationTests(EditCase):
    def test_another_account_can_neither_read_nor_modify_an_item(self):
        item = self.add_configured()
        before = WaitingItem.objects.values().get(pk=item["id"])
        for response in (self.bob_client.get(self.item_url(item["id"])), patch(self.bob_client, self.item_url(item["id"]), CHOICE)):
            self.assertEqual(response.status_code, 404, response.content)
            self.assertEqual(response.json()["error"]["code"], "not_found")
        self.assertEqual(WaitingItem.objects.values().get(pk=item["id"]), before)

    def test_the_answer_is_the_same_as_for_a_missing_item(self):
        item = self.add_configured()
        import uuid

        foreign = self.bob_client.get(self.item_url(item["id"]))
        missing = self.bob_client.get(self.item_url(uuid.uuid4()))
        self.assertEqual((foreign.status_code, foreign.json()), (missing.status_code, missing.json()))

    def test_anonymous_visitors_get_a_401(self):
        item = self.add_configured()
        for response in (Client().get(self.item_url(item["id"])), patch(Client(), self.item_url(item["id"]), CHOICE)):
            self.assertEqual(response.status_code, 401)

    def test_each_account_edits_its_own_copy_of_the_same_video(self):
        mine, his = self.add_configured(), self.add_configured(self.bob_client)
        patch(self.client, self.item_url(mine["id"]), {**CHOICE, "resolution": "1080", "filename": "Alice"})
        self.assertEqual(WaitingItem.objects.get(pk=his["id"]).options["resolution"], "720")
        self.assertEqual(WaitingItem.objects.get(pk=his["id"]).options["filename"], "Mon choix")

    def test_the_name_check_ignores_other_accounts_items_and_files(self):
        """Pas de conflit de nom avec la liste ou les fichiers d'un autre compte (et rien n'en est révélé)."""
        self.add_configured(self.bob_client, video_id=B, **{**CHOICE, "filename": "Nom de Bob"})
        folder = self.dir / files.user_dir_name(self.bob.pk)
        folder.mkdir(exist_ok=True)
        (folder / "Fichier de Bob.mp4").write_bytes(b"x")
        mine = self.add_configured()
        for name in ("Nom de Bob", "Fichier de Bob"):
            response = patch(self.client, self.item_url(mine["id"]), {**CHOICE, "filename": name})
            self.assertEqual(response.status_code, 200, (name, response.content))


class ContractTests(EditCase):
    def test_pages_include_the_shared_options_form(self):
        index = self.client.get("/").content.decode()
        waitlist_page = self.client.get("/waitlist/").content.decode()
        for html in (index, waitlist_page):
            for element in ("profile-choices", "resolution-choices", "audio-language", "subs-mode", "file-name", "form-error"):
                self.assertEqual(len(re.findall(rf'id="{element}"', html)), 1, element)
        self.assertIn('id="wl-options-dialog"', waitlist_page)
        self.assertIn('id="wl-quick-btn"', waitlist_page)
        self.assertNotIn("{%", waitlist_page)

    def test_static_scripts_are_served(self):
        for name in ("options-form.js", "options-logic.js"):
            self.assertEqual(self.client.get(f"/static/downloader/js/{name}").status_code, 200, name)
