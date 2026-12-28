"""Local cookie agent (standalone script): transport security, filtering and errors."""

import contextlib
import io
import json
import urllib.error
from http.cookiejar import Cookie
from unittest import mock

from django.test import SimpleTestCase

from agent import ytmovie_cookie_agent as agent


def cookie(domain, name, secure=True):
    return Cookie(
        0,
        name,
        "valeur",
        None,
        False,
        domain,
        True,
        domain.startswith("."),
        "/",
        True,
        secure,
        2_000_000_000,
        False,
        None,
        None,
        {},
    )


class AgentTests(SimpleTestCase):
    def run_agent(self, server, *extra, **urlopen):
        out, err = io.StringIO(), io.StringIO()
        argv = ["agent", "--server", server, "--browser", "firefox", "--token", "jeton", *extra]
        with (
            mock.patch("sys.argv", argv),
            mock.patch(
                "yt_dlp.cookies.extract_cookies_from_browser", return_value=[cookie(".youtube.com", "SID")]
            ) as read,
            mock.patch("urllib.request.urlopen", **urlopen) as send,
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = agent.main()
        return code, out.getvalue(), err.getvalue(), read, send

    def test_only_youtube_and_facebook_related_cookies_are_exported(self):
        text = agent.netscape(
            [cookie(".youtube.com", "a"), cookie("banque.example", "b"), cookie("evil-youtube.com", "c")]
        )
        self.assertIn("\ta\t", text)
        self.assertNotIn("banque.example", text)
        self.assertNotIn("evil-youtube.com", text)

    def test_clear_http_to_a_remote_server_is_refused_before_reading_cookies(self):
        code, _, _, read, send = self.run_agent("http://serveur.example")
        self.assertEqual(code, 2)
        read.assert_not_called()
        send.assert_not_called()

    def test_successful_import_sends_the_token_in_the_header(self):
        answer = io.BytesIO(json.dumps({"summary": {"cookies": 1}}).encode())
        code, out, _, _, send = self.run_agent("https://serveur.example", return_value=answer)
        self.assertEqual(code, 0)
        request = send.call_args.args[0]
        self.assertEqual(request.full_url, "https://serveur.example/api/cookies/agent-import/")
        self.assertEqual(request.get_header("Authorization"), "Bearer jeton")
        self.assertNotIn("jeton", out)

    def test_server_refusal_and_unreachable_server_are_explained(self):
        refusal = urllib.error.HTTPError("u", 401, "no", {}, io.BytesIO(b'{"error": {"message": "jeton refuse"}}'))
        for failure, expected in ((refusal, "jeton refuse"), (urllib.error.URLError("hors ligne"), "injoignable")):
            with self.subTest(expected=expected):
                code, _, err, _, _ = self.run_agent("http://localhost:8000", side_effect=failure)
                self.assertEqual(code, 1)
                self.assertIn(expected, err)
