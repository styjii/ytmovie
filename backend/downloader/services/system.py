"""État du système (prérequis), sans aucune donnée sensible."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

from django.conf import settings

from core.tools import ffmpeg_available, find_js_runtime

_CACHE_SECONDS = 30
_lock = threading.Lock()
_cache: tuple[float, dict] | None = None


def _nearest_existing(path: Path) -> Path:
    for candidate in (path, *path.parents):
        if candidate.exists():
            return candidate
    return path


def download_dir_writable(path: Path | None = None) -> bool:
    target = _nearest_existing(path or Path(settings.YTMOVIE_DIR))
    return target.is_dir() and os.access(target, os.W_OK | os.X_OK)


def system_status(force: bool = False) -> dict:
    """FFmpeg, moteur JavaScript et dossier de destination (mis en cache 30 s)."""
    global _cache
    with _lock:
        now = time.monotonic()
        if not force and _cache and now - _cache[0] < _CACHE_SECONDS:
            return _cache[1]
        runtime = find_js_runtime()
        status = {
            "ffmpeg": ffmpeg_available(),
            "js_runtime": runtime.name if runtime else None,
            "download_dir": str(settings.YTMOVIE_DIR),
            "download_dir_writable": download_dir_writable(),
            "max_concurrent_downloads": settings.YTMOVIE_MAX_CONCURRENT_DOWNLOADS,
        }
        _cache = (now, status)
        return status
