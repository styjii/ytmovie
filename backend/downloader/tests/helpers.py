"""Petit serveur HTTP local : permet de tester le vrai téléchargement avec yt-dlp sans YouTube."""

from __future__ import annotations

import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAYLOAD = os.urandom(900 * 1024)  # contenu quelconque servi comme « vidéo MP4 »


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    delay = 0.0  # pause entre deux blocs, pour observer la progression
    payload = PAYLOAD
    content_type = "video/mp4"

    def log_message(self, format, *args):  # silence
        pass

    def _send_head(self, size):
        self.send_response(200)
        self.send_header("Content-Type", self.content_type)
        self.send_header("Content-Length", str(size))
        self.end_headers()

    def do_HEAD(self):
        if self.path.startswith("/sample"):
            self._send_head(len(self.payload))
        else:
            self.send_error(404)

    def do_GET(self):
        if self.path.startswith("/boom"):
            self.send_error(503, "Service Unavailable")
            return
        if not self.path.startswith("/sample"):
            self.send_error(404, "Not Found")
            return
        self._send_head(len(self.payload))
        try:
            for start in range(0, len(self.payload), 64 * 1024):
                self.wfile.write(self.payload[start : start + 64 * 1024])
                self.wfile.flush()
                if self.delay:
                    time.sleep(self.delay)
        except (BrokenPipeError, ConnectionResetError):
            pass


class _QuietServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):  # clients qui coupent (annulation)
        pass


class LocalMediaServer:
    def __init__(self, delay: float = 0.0, payload: bytes = PAYLOAD, content_type: str = "video/mp4"):
        handler = type("Handler", (_Handler,), {"delay": delay, "payload": payload, "content_type": content_type})
        self.httpd = _QuietServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()

    def url(self, path: str = "/sample.mp4") -> str:
        return f"http://127.0.0.1:{self.httpd.server_address[1]}{path}"


def login(client, username: str = "alice"):
    """Compte de test connecté sur `client` (les pages et l'API exigent une session). Renvoie le compte."""
    from django.contrib.auth import get_user_model

    user = get_user_model().objects.get_or_create(username=username, defaults={"email": f"{username}@example.org"})[0]
    client.force_login(user)
    return user


def start_patches(case, *patchers) -> None:
    """Démarre chaque `mock.patch` ou `override_settings` et le défait à la fin du test `case`."""
    for patcher in patchers:
        if hasattr(patcher, "enable"):  # override_settings
            patcher.enable()
            case.addCleanup(patcher.disable)
        else:  # mock.patch
            patcher.start()
            case.addCleanup(patcher.stop)


def body_of(response) -> bytes:
    """Contenu d'une réponse de fichier (`FileResponse`, lue en flux)."""
    from django.http import FileResponse

    assert isinstance(response, FileResponse), type(response)
    return b"".join(response.streaming_content)  # type: ignore[arg-type]
