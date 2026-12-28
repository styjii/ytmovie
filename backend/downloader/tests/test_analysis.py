from typing import Any

from django.test import SimpleTestCase

from downloader.errors import AppError
from downloader.services.analysis import build_analysis
from downloader.services.options import parse_download_request
from downloader.validators import parse_youtube_url

from .fixtures import _video, make_formats, make_info

PARSED = parse_youtube_url("https://youtu.be/dQw4w9WgXcQ")


def analysis(**kwargs):
    return build_analysis(make_info(**kwargs), PARSED)


class BuildAnalysisTests(SimpleTestCase):
    def test_video_metadata(self):
        data = analysis()
        video = data["video"]
        self.assertEqual(video["id"], "dQw4w9WgXcQ")
        self.assertEqual(video["duration"], 213)
        self.assertEqual(video["upload_date"], "2024-05-02")
        self.assertEqual(video["url"], "https://www.youtube.com/watch?v=dQw4w9WgXcQ")
        self.assertEqual(video["channel"], "Chaîne d'exemple")
        self.assertIn("<b>test</b>", video["title"])  # texte brut : l'interface l'affiche via textContent

    def test_profiles_reflect_available_codecs(self):
        data = analysis()
        keys = [p["key"] for p in data["profiles"]]
        self.assertEqual(keys, ["mp4", "webm", "mkv", "auto"])
        by_key = {p["key"]: p for p in data["profiles"]}
        self.assertEqual(by_key["mp4"]["label"], "MP4 (H.264 + AAC)")
        self.assertEqual([r["label"] for r in by_key["mp4"]["resolutions"]][-1], "1080p")
        self.assertEqual([r["label"] for r in by_key["webm"]["resolutions"]][-1], "2160p")
        self.assertEqual(data["default_profile"], "mp4")
        self.assertEqual(data["available"]["max_resolution"], 2160)

    def test_unavailable_codecs_and_resolutions_are_never_offered(self):
        data = analysis(h264_up_to=360, vp9_up_to=720, av1_up_to=0)
        by_key = {p["key"]: p for p in data["profiles"]}
        self.assertNotIn("mkv", by_key)
        self.assertEqual([r["value"] for r in by_key["mp4"]["resolutions"]], ["144", "240", "360"])
        self.assertEqual(by_key["webm"]["resolutions"][-1]["value"], "720")
        self.assertEqual(by_key["auto"]["resolutions"][-1]["value"], "720")

    def test_only_vp9_falls_back_to_auto_profile(self):
        data = analysis(h264_up_to=0, av1_up_to=0)
        self.assertEqual([p["key"] for p in data["profiles"]], ["webm", "auto"])
        self.assertEqual(data["default_profile"], "auto")

    def test_default_resolution_follows_the_cli_default(self):
        data = analysis()
        self.assertEqual({p["key"]: p["default_resolution"] for p in data["profiles"]}["mp4"], "480")

    def test_default_resolution_when_480_is_not_available(self):
        small = {p["key"]: p for p in analysis(h264_up_to=240)["profiles"]}["mp4"]
        self.assertEqual(small["default_resolution"], "240")
        info = make_info()
        info["formats"] = [f for f in info["formats"] if f["vcodec"] == "none" or f["height"] >= 720]
        large = {p["key"]: p for p in build_analysis(info, PARSED)["profiles"]}["mp4"]
        self.assertEqual(large["default_resolution"], "720")

    def test_size_estimates_add_the_audio_track(self):
        mp4 = {p["key"]: p for p in analysis()["profiles"]}["mp4"]
        r480 = next(r for r in mp4["resolutions"] if r["value"] == "480")
        self.assertEqual(r480["size"], int(480 * 0.06 * 1024 * 1024) + 3 * 1024 * 1024)

    def test_audio_languages_french_first_and_default(self):
        data = analysis()
        self.assertEqual(data["audio_languages"], ["fr-FR", "en-US"])
        self.assertEqual(data["default_audio_language"], "fr-FR")

    def test_no_french_audio_means_automatic(self):
        data = analysis(langs=("en-US", "es-ES"))
        self.assertEqual(data["audio_languages"], ["en-US", "es-ES"])
        self.assertIsNone(data["default_audio_language"])

    def test_single_or_unknown_audio_language(self):
        self.assertIsNone(analysis(langs=("fr-FR",))["default_audio_language"])
        info = make_info()
        for f in info["formats"]:
            f.pop("language", None)
        data = build_analysis(info, PARSED)
        self.assertEqual(data["audio_languages"], [])

    def test_subtitles(self):
        subs = analysis()["subtitles"]
        self.assertEqual([e["code"] for e in subs["manual"]], ["fr", "en"])
        self.assertEqual([e["code"] for e in subs["automatic"]], ["fr", "fr-orig", "af", "de", "en"])
        self.assertEqual(subs["default_manual"], ["fr"])
        self.assertEqual(subs["manual"][0]["name"], "French")

    def test_video_without_subtitles(self):
        info = make_info()
        info["subtitles"], info["automatic_captions"] = {}, None
        subs = build_analysis(info, PARSED)["subtitles"]
        self.assertEqual((subs["manual"], subs["automatic"], subs["default_manual"]), ([], [], []))

    def test_thumbnail_is_restricted_to_youtube_image_hosts(self):
        info = make_info()
        info["thumbnail"] = "https://evil.example/x.jpg"
        info["thumbnails"] = [{"url": "javascript:alert(1)"}, {"url": "http://i.ytimg.com/insecure.jpg"}]
        thumbnails: list[dict[str, Any]] = info["thumbnails"]
        self.assertEqual(
            build_analysis(info, PARSED)["video"]["thumbnail"], "https://i.ytimg.com/vi/dQw4w9WgXcQ/hqdefault.jpg"
        )
        thumbnails.append({"url": "https://i.ytimg.com/vi/x/hq720.jpg", "width": 1280})
        self.assertEqual(build_analysis(info, PARSED)["video"]["thumbnail"], "https://i.ytimg.com/vi/x/hq720.jpg")

    def test_vertical_video_is_labelled_by_its_short_side(self):
        info = make_info()
        info["formats"] = [
            _video(1, "mp4", "avc1.4d401f", 1080, 1920, 5_000_000),
            _video(2, "mp4", "avc1.4d401f", 720, 1280, 3_000_000),
        ]
        info["formats"] += [f for f in make_formats() if f.get("vcodec") == "none" and f["format_id"].startswith("140")]
        mp4 = {p["key"]: p for p in build_analysis(info, PARSED)["profiles"]}["mp4"]
        self.assertEqual([(r["label"], r["cap"]) for r in mp4["resolutions"]], [("720p", 1280), ("1080p", 1920)])

    def test_unsupported_videos_are_refused(self):
        for patch in ({"is_live": True}, {"live_status": "is_upcoming"}, {"live_status": "post_live"}):
            info = {**make_info(), **patch}
            with self.assertRaises(AppError) as ctx:
                build_analysis(info, PARSED)
            self.assertEqual(ctx.exception.code, "live_unsupported")
        with self.assertRaises(AppError):
            build_analysis({"_type": "playlist"}, PARSED)
        info = make_info()
        info["formats"] = [f for f in info["formats"] if f["vcodec"] == "none"]
        with self.assertRaises(AppError) as ctx:
            build_analysis(info, PARSED)
        self.assertEqual(ctx.exception.code, "no_video_format")

    def test_drm_formats_are_ignored(self):
        info = make_info()
        for f in info["formats"]:
            if f["vcodec"].startswith("avc1"):
                f["has_drm"] = True
        self.assertNotIn("mp4", [p["key"] for p in build_analysis(info, PARSED)["profiles"]])

    def test_analysis_is_json_serialisable(self):
        import json

        json.dumps(analysis())


class DownloadRequestTests(SimpleTestCase):
    def setUp(self):
        self.data = analysis()
        self.ok = {
            "profile": "mp4",
            "resolution": "720",
            "audio_language": "fr-FR",
            "subtitles": {"manual": ["fr"], "automatic": ["en"]},
        }

    def parse(self, **changes):
        return parse_download_request(self.data, {**self.ok, **changes})

    def assertInvalid(self, **changes):
        with self.assertRaises(AppError) as ctx:
            self.parse(**changes)
        self.assertEqual((ctx.exception.status, ctx.exception.code), (400, "invalid_options"))

    def test_valid_request(self):
        options = self.parse()
        self.assertEqual((options.profile, options.resolution, options.cap), ("mp4", "720", 720))
        self.assertEqual(
            (options.audio_language, options.manual_subtitles, options.auto_subtitles), ("fr-FR", ("fr",), ("en",))
        )

    def test_json_round_trip(self):
        from downloader.services.options import DownloadOptions

        options = self.parse()
        self.assertEqual(DownloadOptions.from_json(options.to_json()), options)

    def test_numeric_resolution_is_accepted(self):
        self.assertEqual(self.parse(resolution=720).resolution, "720")

    def test_options_the_video_does_not_have_are_refused(self):
        self.assertInvalid(profile="avi")
        self.assertInvalid(profile=None)
        self.assertInvalid(resolution="2160")  # H.264 stops at 1080p
        self.assertInvalid(resolution="9999")
        self.assertInvalid(resolution=None)
        self.assertInvalid(audio_language="ja-JP")
        self.assertInvalid(subtitles={"manual": ["de"]})  # "de" exists only as automatic
        self.assertInvalid(subtitles={"automatic": ["xx"]})
        self.assertInvalid(subtitles={"manual": ["all"]})
        self.assertInvalid(subtitles={"manual": [["fr"]]})
        self.assertInvalid(subtitles={"manual": "fr"})
        self.assertInvalid(subtitles="fr")

    def test_defaults_and_normalisation(self):
        options = self.parse(audio_language=None, subtitles=None)
        self.assertEqual((options.audio_language, options.manual_subtitles), (None, ()))
        self.assertEqual(self.parse(subtitles={"manual": ["fr", "fr", "en"]}).manual_subtitles, ("fr", "en"))
        single = build_analysis(make_info(langs=("en-US",)), PARSED)
        self.assertIsNone(parse_download_request(single, {**self.ok, "audio_language": "en-US"}).audio_language)
