"""Prise en charge de Facebook en plus de YouTube : URL, analyse, options, erreurs, cookies."""

from __future__ import annotations

import importlib.util
import json
import threading
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.test import Client, SimpleTestCase, TestCase, override_settings

from core import platforms
from core.command import DownloadCommand
from downloader.errors import AppError, classify_error
from downloader.models import DownloadJob, VideoAnalysis
from downloader.services import analysis as analysis_service
from downloader.services import cookie_file, runner
from downloader.services.analysis import build_analysis
from downloader.services.options import DownloadOptions, parse_download_request
from downloader.validators import parse_media_url, parse_youtube_url

from .fixtures import make_facebook_info, make_info
from .helpers import login

FB_ID = "1234567890123456"
FB_CANON = f"https://www.facebook.com/watch/?v={FB_ID}"
YT_ID = "dQw4w9WgXcQ"
BASE = Path(__file__).resolve().parents[2]
STATUS_OK = {"ffmpeg": True, "js_runtime": None, "download_dir": "", "download_dir_writable": True,
             "max_concurrent_downloads": 2}


class FacebookUrlTests(SimpleTestCase):
    def test_every_supported_form_is_canonicalised_to_one_url(self):
        for url in (
            f"https://www.facebook.com/watch/?v={FB_ID}",
            f"https://web.facebook.com/watch?v={FB_ID}&ref=search",
            f"https://m.facebook.com/watch/?v={FB_ID}&_rdr",
            f"https://www.facebook.com/watch/live/?v={FB_ID}",
            f"https://www.facebook.com/LaPage/videos/{FB_ID}/",
            f"https://www.facebook.com/LaPage/videos/un-titre-long/{FB_ID}/",
            f"https://www.facebook.com/video.php?v={FB_ID}&fref=nf",
            f"https://www.facebook.com/video/video.php?v={FB_ID}",
            f"  www.facebook.com/watch/?v={FB_ID}  ",
            f"https://WWW.Facebook.com:443/watch/?v={FB_ID}",
        ):
            with self.subTest(url=url):
                parsed = parse_media_url(url)
                self.assertEqual((parsed.platform, parsed.video_id, parsed.canonical_url), ("facebook", FB_ID, FB_CANON))

    def test_reels_shares_short_links_and_posts(self):
        cases = {
            f"https://www.facebook.com/reel/{FB_ID}?s=x": f"https://www.facebook.com/reel/{FB_ID}",
            "https://www.facebook.com/share/v/1AbCdEfGhI/": "https://www.facebook.com/share/v/1AbCdEfGhI/",
            "https://www.facebook.com/share/r/1AbCdEfGhI": "https://www.facebook.com/share/r/1AbCdEfGhI/",
            "https://www.facebook.com/share/1AbCdEfGhI/": "https://www.facebook.com/share/1AbCdEfGhI/",
            "https://fb.watch/AbCd_eFgH-/": "https://fb.watch/AbCd_eFgH-/",
            "fb.watch/AbCd_eFgH-": "https://fb.watch/AbCd_eFgH-/",
            "https://www.facebook.com/LaPage/posts/pfbid02abcdefghijklmnop": "https://www.facebook.com/LaPage/posts/pfbid02abcdefghijklmnop",
            "https://www.facebook.com/groups/mongroupe/permalink/1234567890123/": "https://www.facebook.com/groups/mongroupe/permalink/1234567890123/",
            "https://www.facebook.com/permalink.php?story_fbid=pfbid02abcdefghijklmnop&id=1000123456789&x=1":
                "https://www.facebook.com/permalink.php?story_fbid=pfbid02abcdefghijklmnop&id=1000123456789",
        }
        for url, canonical in cases.items():
            with self.subTest(url=url):
                parsed = parse_media_url(url)
                self.assertEqual((parsed.platform, parsed.canonical_url), ("facebook", canonical))

    def assertRejected(self, url, code=None):
        with self.assertRaises(AppError) as ctx:
            parse_media_url(url)
        self.assertEqual(ctx.exception.status, 400, url)
        if code:
            self.assertEqual(ctx.exception.code, code, url)
        self.assertTrue(ctx.exception.message)

    def test_pages_profiles_lists_and_photos_have_clear_messages(self):
        for url in ("https://www.facebook.com/", "https://www.facebook.com/LaPage", "https://www.facebook.com/LaPage/videos",
                    "https://www.facebook.com/watch/", "https://www.facebook.com/profile.php?id=1000123456789",
                    "https://www.facebook.com/reel/", "https://www.facebook.com/share/v/",
                    "https://www.facebook.com/../posts/1234567890123"):
            self.assertRejected(url, "not_a_video")
        self.assertRejected("https://www.facebook.com/photo.php?fbid=1234567890", "photo_unsupported")
        self.assertRejected("https://www.facebook.com/media/set/?set=a.123", "playlist_unsupported")

    def test_lookalikes_redirectors_and_unsafe_urls(self):
        self.assertRejected("https://l.facebook.com/l.php?u=https%3A%2F%2Fexample.com", "unsupported_host")
        for url in (
            f"https://facebook.com.evil.example/watch/?v={FB_ID}",
            f"https://evilfacebook.com/watch/?v={FB_ID}",
            f"https://facebook.com@evil.example/watch/?v={FB_ID}",
            f"https://www.facebook.com:8080/watch/?v={FB_ID}",
            f"https://user:<REDACTED>@www.facebook.com/watch/?v={FB_ID}",
            "file:///etc/passwd",
            f"https://www.facebook.com/watch/?v={FB_ID}\nHost: evil",
            "https://fb.watch/",
            "https://fb.watch/a/b",
        ):
            self.assertRejected(url)

    def test_unsupported_site_message_names_both_platforms(self):
        with self.assertRaises(AppError) as ctx:
            parse_media_url("https://vimeo.com/1")
        self.assertEqual(ctx.exception.code, "unsupported_host")
        for name in ("YouTube", "Facebook"):
            self.assertIn(name, ctx.exception.message)

    def test_empty_input_message_names_both_platforms(self):
        with self.assertRaises(AppError) as ctx:
            parse_media_url("")
        self.assertIn("YouTube ou Facebook", ctx.exception.message)

    def test_youtube_is_unchanged_and_detected(self):
        parsed = parse_media_url(f"https://youtu.be/{YT_ID}")
        self.assertEqual((parsed.platform, parsed.video_id), ("youtube", YT_ID))
        self.assertEqual(parse_youtube_url(f"https://youtu.be/{YT_ID}"), parsed)
        with self.assertRaises(AppError):  # l'ancienne fonction reste réservée à YouTube
            parse_youtube_url(FB_CANON)


class RegistryTests(SimpleTestCase):
    def test_detect(self):
        youtube, facebook = platforms.detect("youtu.be/x"), platforms.detect("https://m.facebook.com/x")
        assert youtube is not None and facebook is not None
        self.assertEqual((youtube.key, facebook.key), ("youtube", "facebook"))
        self.assertIsNone(platforms.detect("https://evil.example/youtube.com"))
        self.assertIsNone(platforms.detect(""))

    def test_historical_youtube_pacing_is_unchanged_and_facebook_has_its_own(self):
        out = Path("/tmp/dl")
        yt = DownloadCommand("u", out, 480).arguments()
        self.assertEqual(yt, DownloadCommand("u", out, 480, platform_key="youtube").arguments())
        self.assertIn("--sleep-subtitles", yt)
        fb = DownloadCommand("u", out, 480, platform_key="facebook").arguments()
        self.assertNotIn("--sleep-subtitles", fb)
        self.assertEqual(fb[fb.index("--sleep-requests") + 1], "1")

    def test_cookie_domain_lists_stay_in_sync_with_the_registry(self):
        spec = importlib.util.spec_from_file_location("ytmovie_cookie_agent", BASE / "agent" / "ytmovie_cookie_agent.py")
        assert spec is not None and spec.loader is not None
        agent = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(agent)
        self.assertEqual(set(agent.KEPT), set(platforms.cookie_domains()))
        manifest = json.loads((BASE / "downloader/extension/manifest.json").read_text(encoding="utf-8"))
        popup = (BASE / "downloader/extension/popup.js").read_text(encoding="utf-8")
        for domain in ("youtube.com", "google.com", "facebook.com"):
            self.assertIn(f"https://*.{domain}/*", manifest["host_permissions"])
            self.assertIn(f'"{domain}"', popup)

    def test_csp_allows_the_thumbnail_hosts_of_every_platform(self):
        images = settings.SECURE_CSP["img-src"]
        for domain in platforms.thumbnail_domains():
            self.assertIn(f"https://*.{domain}", images)
        self.assertIn("https://*.fbcdn.net", images)
        self.assertIn("https://*.ytimg.com", images)


class FacebookAnalysisTests(SimpleTestCase):
    def build(self, url=FB_CANON, **kwargs):
        return build_analysis(make_facebook_info(**kwargs), parse_media_url(url))

    def test_metadata_and_platform(self):
        data = self.build()
        self.assertEqual(data["platform"], {"key": "facebook", "label": "Facebook"})
        video = data["video"]
        self.assertEqual((video["id"], video["url"], video["channel"]), (FB_ID, FB_CANON, "Page d'exemple"))
        self.assertEqual(video["upload_date"], "2024-06-15")
        self.assertTrue(video["thumbnail"].startswith("https://scontent."))
        self.assertTrue(data["notes"])

    def test_offered_options_come_from_the_dash_formats(self):
        data = self.build()
        by_key = {p["key"]: p for p in data["profiles"]}
        self.assertEqual(list(by_key), ["mp4", "auto"])  # pas de VP9/AV1 : jamais proposés
        self.assertFalse(any("convertie en MP4" in n for n in data["notes"]))  # H.264 natif : rien à convertir
        self.assertEqual([r["value"] for r in by_key["mp4"]["resolutions"]], ["360", "540", "720", "1080"])
        self.assertEqual(data["default_profile"], "mp4")
        self.assertEqual(data["audio_languages"], [])

    def test_options_are_validated_against_the_facebook_analysis(self):
        data = self.build()
        options = parse_download_request(data, {"profile": "mp4", "resolution": "720"})
        self.assertEqual((options.cap, options.profile), (720, "mp4"))
        with self.assertRaises(AppError):
            parse_download_request(data, {"profile": "webm", "resolution": "720"})
        with self.assertRaises(AppError):
            parse_download_request(data, {"profile": "mp4", "resolution": "2160"})

    def test_share_links_use_the_real_id_read_by_yt_dlp(self):
        parsed = parse_media_url("https://www.facebook.com/share/r/1AbCdEfGhI/")
        data = build_analysis(make_facebook_info(share_link=True), parsed)
        self.assertEqual(data["video"]["id"], FB_ID)  # nomme les fichiers « Titre [ID] »
        self.assertEqual(data["video"]["url"], parsed.canonical_url)

    def test_unsafe_id_from_the_extractor_is_ignored(self):
        parsed = parse_media_url("https://fb.watch/AbCd_eFgH-/")
        data = build_analysis(make_facebook_info(id="../../etc"), parsed)
        self.assertEqual(data["video"]["id"], "AbCd_eFgH-")

    def test_progressive_files_without_codec_are_still_offered(self):
        data = self.build(progressive_only=True)
        by_key = {p["key"]: p for p in data["profiles"]}
        self.assertEqual(list(by_key), ["mp4", "auto"])  # MP4 toujours proposé sur Facebook (converti au besoin)
        self.assertEqual(data["default_profile"], "mp4")
        for profile in by_key.values():
            self.assertEqual([r["value"] for r in profile["resolutions"]], ["720"])  # « sd » sans hauteur : écarté
        self.assertTrue(any("convertie en MP4" in n for n in data["notes"]))

    def test_unknown_codec_is_not_accepted_for_youtube(self):
        info = make_info()
        info["formats"] = [{"format_id": "x", "ext": "mp4", "height": 720, "protocol": "https"}]
        with self.assertRaises(AppError) as ctx:
            build_analysis(info, parse_media_url(f"https://youtu.be/{YT_ID}"))
        self.assertEqual(ctx.exception.code, "no_video_format")

    def test_thumbnails_only_from_known_hosts_and_never_invented(self):
        for bad in ("https://evil.example/x.jpg", "http://scontent.fbcdn.net/x.jpg", "https://fbcdn.net.evil.example/x.jpg"):
            data = build_analysis(make_facebook_info(thumbnail=bad), parse_media_url(FB_CANON))
            self.assertEqual(data["video"]["thumbnail"], "", bad)
        # un domaine YouTube n'est pas accepté pour une vidéo Facebook, et inversement
        data = build_analysis(make_facebook_info(thumbnail="https://i.ytimg.com/vi/x/hq.jpg"), parse_media_url(FB_CANON))
        self.assertEqual(data["video"]["thumbnail"], "")
        info = make_info()
        info["thumbnail"] = "https://scontent.fbcdn.net/x.jpg"
        data = build_analysis(info, parse_media_url(f"https://youtu.be/{YT_ID}"))
        self.assertEqual(data["video"]["thumbnail"], f"https://i.ytimg.com/vi/{YT_ID}/hqdefault.jpg")

    def test_multi_video_posts_and_live_are_refused_with_a_clear_message(self):
        with self.assertRaises(AppError) as ctx:
            build_analysis({"_type": "playlist", "entries": []}, parse_media_url(FB_CANON))
        self.assertEqual(ctx.exception.code, "playlist_unsupported")
        self.assertIn("Facebook", ctx.exception.message)
        with self.assertRaises(AppError) as ctx:
            self.build(is_live=True, live_status="is_live")
        self.assertEqual(ctx.exception.code, "live_unsupported")

    def test_youtube_analysis_gains_a_platform_but_nothing_else_changes(self):
        data = build_analysis(make_info(), parse_media_url(f"https://youtu.be/{YT_ID}"))
        self.assertEqual(data["platform"]["key"], "youtube")
        self.assertEqual(data["notes"], [])
        self.assertEqual(data["video"]["id"], YT_ID)


class PlatformErrorTests(SimpleTestCase):
    def test_messages_name_the_right_platform(self):
        for key, label in (("youtube", "YouTube"), ("facebook", "Facebook")):
            for raw in ("HTTP Error 429: Too Many Requests", "Sign in to confirm you're not a bot",
                        "Temporary failure in name resolution", "Unable to extract uploader id",
                        "This video is only available for registered users. Use --cookies"):
                with self.subTest(platform=key, raw=raw):
                    message = classify_error(raw, key).message
                    self.assertIn(label, message)
                    self.assertNotIn("YouTube" if key == "facebook" else "Facebook", message)

    def test_facebook_specific_errors(self):
        cases = {
            "ERROR: [facebook] 1: The video is not available, Facebook said: \"Content not found\"": "unavailable",
            "ERROR: [facebook] 1: This content isn't available right now": "unavailable",
            "ERROR: [facebook] 1: You must log in to continue": "login_required",
            "ERROR: [facebook] 1: This video is age-restricted and requires authentication": "age_restricted",
            "ERROR: [facebook] 1: No video found. Check if this post is accessible in your browser": "no_video_found",
            "WARNING: [facebook] 1: Cannot parse data": "no_video_found",
            "ERROR: Unsupported URL: https://www.facebook.com/someone": "unsupported_url",
            "Impersonate target \"chrome-99\" is not available": "impersonation_missing",
        }
        for raw, code in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(classify_error(raw, "facebook").code, code)



class FacebookAuthHintTests(TestCase):
    def test_hint_points_to_facebook_cookies(self):
        with override_settings(YTMOVIE_COOKIES_FILE=None, YTMOVIE_COOKIES_FROM_BROWSER="", YTMOVIE_MODE="remote"):
            message = classify_error("You must log in to continue", "facebook").message
        self.assertIn("Configurez des cookies Facebook", message)
        self.assertIn("facebook.com", message)

    def test_imported_file_without_facebook_cookies_is_called_out(self):
        from downloader.models import CookieSettings
        from downloader.services import cookie_store

        config = CookieSettings.load()
        config.imported_summary = {"domains": ["youtube.com", "google.com"]}
        config.save()
        with override_settings(YTMOVIE_COOKIES_FILE=None, YTMOVIE_COOKIES_FROM_BROWSER=""), \
                mock.patch.object(cookie_store, "exists", return_value=True):
            message = classify_error("You must log in to continue", "facebook").message
            youtube = classify_error("Sign in to confirm you're not a bot", "youtube").message
        self.assertIn("ne contient aucun cookie Facebook", message)
        self.assertNotIn("ne contient aucun cookie", youtube)


class FacebookCookieFileTests(SimpleTestCase):
    FB = ".facebook.com\tTRUE\t/\tTRUE\t0\t{}\tvalue\n"

    def test_facebook_cookies_are_kept_and_login_is_detected(self):
        text = "# Netscape HTTP Cookie File\n" + self.FB.format("c_user") + self.FB.format("xs") + self.FB.format("datr")
        result = cookie_file.validate(text)
        self.assertEqual((result.analysis.cookies, result.analysis.logins, result.analysis.has_login), (3, ["facebook"], True))
        self.assertIn("facebook.com", result.analysis.domains)

    def test_a_facebook_cookie_never_counts_as_a_youtube_session_and_vice_versa(self):
        self.assertEqual(cookie_file.login_platforms([(".facebook.com", "SID"), (".youtube.com", "c_user")]), [])
        self.assertEqual(cookie_file.login_platforms([(".google.com", "SID")]), ["youtube"])

    def test_facebook_without_session_is_described_as_such(self):
        result = cookie_file.validate("# Netscape HTTP Cookie File\n" + self.FB.format("datr"))
        self.assertFalse(result.analysis.has_login)
        self.assertTrue(result.analysis.warnings)

    def test_other_sites_are_still_dropped(self):
        text = self.FB.format("c_user") + ".example.org\tTRUE\t/\tFALSE\t0\ta\tb\n"
        self.assertEqual(cookie_file.validate(text).analysis.dropped, 1)


class FacebookApiTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.user = login(self.client)
        p = mock.patch.object(analysis_service, "extract_video_info", side_effect=lambda url: make_facebook_info())
        self.extract = p.start()
        self.addCleanup(p.stop)
        launch = mock.patch.object(runner, "_launch", side_effect=lambda job: runner._active.__setitem__(str(job.id), threading.Event()))
        launch.start()
        self.addCleanup(launch.stop)
        self.addCleanup(runner._active.clear)
        status = mock.patch("downloader.views.system_status", return_value=STATUS_OK)
        status.start()
        self.addCleanup(status.stop)

    def post(self, path, payload):
        return self.client.post(path, data=json.dumps(payload), content_type="application/json")

    def test_platforms_endpoint(self):
        data = self.client.get("/api/platforms/").json()["platforms"]
        self.assertEqual([p["key"] for p in data], ["youtube", "facebook"])
        self.assertIn("fb.watch", data[1]["hosts"])

    def test_analyze_detects_facebook_and_sends_the_canonical_url(self):
        response = self.post("/api/analyze/", {"url": f"m.facebook.com/LaPage/videos/titre/{FB_ID}/?mibextid=x"})
        self.assertEqual(response.status_code, 200, response.content)
        self.extract.assert_called_once_with(FB_CANON)
        data = response.json()
        self.assertEqual(data["platform"]["key"], "facebook")
        record = VideoAnalysis.objects.get(pk=data["analysis_id"])
        self.assertEqual((record.platform, record.video_id, record.url), ("facebook", FB_ID, FB_CANON))
        self.assertEqual(data["filename"]["suggested"], "Vidéo Facebook d'exemple")  # titre original, sans ID
        self.assertNotIn(FB_ID, data["filename"]["suggested"])

    def test_unsupported_and_invalid_urls_get_clear_errors_without_network(self):
        for url, code in (("https://vimeo.com/1", "unsupported_host"), ("https://www.facebook.com/LaPage", "not_a_video"),
                          ("https://www.facebook.com/media/set/?set=a.1", "playlist_unsupported"), ("", "invalid_url")):
            response = self.post("/api/analyze/", {"url": url})
            self.assertEqual((response.status_code, response.json()["error"]["code"]), (400, code), url)
            self.assertTrue(response.json()["error"]["message"])
        self.extract.assert_not_called()

    def test_download_job_keeps_the_platform_and_never_collides_with_youtube(self):
        data = self.post("/api/analyze/", {"url": FB_CANON}).json()
        started = self.post("/api/downloads/", {"analysis_id": data["analysis_id"], "profile": "mp4", "resolution": "720"})
        self.assertEqual(started.status_code, 201, started.content)
        job = DownloadJob.objects.get()
        self.assertEqual((job.platform, job.video_id), ("facebook", FB_ID))
        self.assertEqual(started.json()["job"]["platform"], {"key": "facebook", "label": "Facebook"})
        again = self.post("/api/downloads/", {"analysis_id": data["analysis_id"], "profile": "mp4", "resolution": "720"})
        self.assertTrue(again.json()["already_running"])
        # même identifiant, autre plateforme : ce n'est pas la même vidéo
        other = VideoAnalysis.objects.create(platform="youtube", video_id=FB_ID, url="https://www.youtube.com/watch?v=aaaaaaaaaaa",
                                             title="x", data={"video": {"title": "x", "channel": "", "thumbnail": "", "duration": 1}})
        _job, created = runner.create_job(other, DownloadOptions(profile="mp4", resolution="480", cap=480, audio_language=None))
        self.assertTrue(created)

    def test_run_job_uses_the_platform_arguments(self):
        job = DownloadJob.objects.create(platform="facebook", video_id=FB_ID, url=FB_CANON, title="t",
                                         options=DownloadOptions(profile="mp4", resolution="480", cap=480, audio_language=None).to_json())
        seen = {}

        def fake_opts(args, source=None):
            seen["args"] = args
            raise AppError("stop", "arrêt voulu", 500)

        with mock.patch("downloader.services.runner.build_ydl_opts", side_effect=fake_opts), \
                mock.patch("core.filenames.DestinationDirectory.check_writable"):
            runner.run_job(job.id)
        self.assertNotIn("--sleep-subtitles", seen["args"])
        self.assertIn(FB_CANON, seen["args"])
