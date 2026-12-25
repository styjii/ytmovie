from django.test import SimpleTestCase

from downloader.errors import AppError
from downloader.validators import parse_youtube_url

ID = "dQw4w9WgXcQ"
CANON = f"https://www.youtube.com/watch?v={ID}"


class AcceptedUrlTests(SimpleTestCase):
    def test_accepted_forms_are_canonicalised(self):
        urls = [
            f"https://www.youtube.com/watch?v={ID}",
            f"https://youtube.com/watch?v={ID}&t=42s",
            f"http://m.youtube.com/watch?v={ID}",
            f"https://music.youtube.com/watch?v={ID}&list=RDAMVM{ID}",
            f"https://youtu.be/{ID}",
            f"https://youtu.be/{ID}?si=abcdef",
            f"https://www.youtube.com/shorts/{ID}",
            f"https://www.youtube.com/live/{ID}?feature=share",
            f"https://www.youtube.com/embed/{ID}",
            f"https://www.youtube-nocookie.com/embed/{ID}",
            f"youtu.be/{ID}",
            f"  www.youtube.com/watch?v={ID}  ",
            f"https://WWW.YouTube.com:443/watch?v={ID}",
            f"https://www.youtube.com./watch?v={ID}",
        ]
        for url in urls:
            with self.subTest(url=url):
                parsed = parse_youtube_url(url)
                self.assertEqual(parsed.video_id, ID)
                self.assertEqual(parsed.canonical_url, CANON)

    def test_playlist_parameter_on_a_video_is_ignored(self):
        parsed = parse_youtube_url(f"https://www.youtube.com/watch?v={ID}&list=PLabc&index=3")
        self.assertEqual(parsed.canonical_url, CANON)


class RejectedUrlTests(SimpleTestCase):
    def assertRejected(self, value, code=None):
        with self.assertRaises(AppError) as ctx:
            parse_youtube_url(value)
        self.assertEqual(ctx.exception.status, 400)
        if code:
            self.assertEqual(ctx.exception.code, code)

    def test_empty_and_wrong_types(self):
        for value in ("", "   ", None, 42, ["x"], {"a": 1}):
            with self.subTest(value=value):
                self.assertRejected(value)

    def test_foreign_and_lookalike_hosts(self):
        for url in (
            f"https://vimeo.com/watch?v={ID}",
            f"https://youtube.com.evil.example/watch?v={ID}",
            f"https://evil.example/youtube.com/watch?v={ID}",
            f"https://notyoutube.com/watch?v={ID}",
            f"https://youtube.com@evil.example/watch?v={ID}",
            f"https://evil.example/?u=https://www.youtube.com/watch?v={ID}",
        ):
            with self.subTest(url=url):
                self.assertRejected(url)

    def test_internal_addresses_and_schemes(self):
        for url in (
            "http://localhost/watch?v=" + ID,
            "http://127.0.0.1:8000/",
            "http://169.254.169.254/latest/meta-data/",
            "http://[::1]/",
            "file:///etc/passwd",
            "ftp://youtube.com/watch?v=" + ID,
            "javascript:alert(1)",
            "data:text/html,<script>alert(1)</script>",
        ):
            with self.subTest(url=url):
                self.assertRejected(url)

    def test_credentials_ports_and_control_characters(self):
        self.assertRejected(f"https://user:<REDACTED>@www.youtube.com/watch?v={ID}")
        self.assertRejected(f"https://www.youtube.com:8080/watch?v={ID}")
        self.assertRejected(f"https://www.youtube.com:abc/watch?v={ID}")
        self.assertRejected(f"https://www.youtube.com/watch?v={ID}\nHost: evil")
        self.assertRejected(f"https://www.youtube.com/watch?v={ID} --exec id")
        self.assertRejected("https://www.youtube.com/watch?v=" + ID + "a" * 3000)

    def test_bad_video_ids(self):
        for url in (
            "https://www.youtube.com/watch?v=short",
            f"https://www.youtube.com/watch?v={ID}x",
            "https://www.youtube.com/watch?v=--exec=calc.",
            "https://www.youtube.com/watch",
            "https://www.youtube.com/",
            "https://youtu.be/",
        ):
            with self.subTest(url=url):
                self.assertRejected(url)

    def test_playlists_and_channels_have_their_own_message(self):
        self.assertRejected("https://www.youtube.com/playlist?list=PLabc", "playlist_unsupported")
        self.assertRejected("https://www.youtube.com/watch?list=PLabc", "playlist_unsupported")
        self.assertRejected("https://www.youtube.com/@someone", "channel_unsupported")
        self.assertRejected("https://www.youtube.com/channel/UCabc", "channel_unsupported")
        self.assertRejected("https://vimeo.com/1", "unsupported_host")
