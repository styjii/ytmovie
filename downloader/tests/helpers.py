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

    def log_message(self, *args):  # silence
        pass

    def _send_head(self, size):
        self.send_response(200)
        self.send_header("Content-Type", "video/mp4")
        self.send_header("Content-Length", str(size))
        self.end_headers()

    def do_HEAD(self):
        if self.path.startswith("/sample"):
            self._send_head(len(PAYLOAD))
        else:
            self.send_error(404)

    def do_GET(self):
        if self.path.startswith("/boom"):
            self.send_error(503, "Service Unavailable")
            return
        if not self.path.startswith("/sample"):
            self.send_error(404, "Not Found")
            return
        self._send_head(len(PAYLOAD))
        try:
            for start in range(0, len(PAYLOAD), 64 * 1024):
                self.wfile.write(PAYLOAD[start : start + 64 * 1024])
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
    def __init__(self, delay: float = 0.0):
        handler = type("Handler", (_Handler,), {"delay": delay})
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
