"""In-memory cache of recent analyses, to avoid querying the site twice.

Without it, each download repeats the full extraction the analysis just did, including the pauses
between requests that protect against blocking (`--sleep-requests`).

The yt-dlp response (`extract_info`) is kept a few minutes in process memory, never on disk or in
the database: it holds signed stream addresses. When missing or expired (restart, other server
process, timeout), the download extracts as usual: this cache is only a speed-up.
"""

from __future__ import annotations

import copy
import threading
import time
from collections import OrderedDict
from typing import Any

# YouTube and Facebook stream addresses stay valid for hours; ten minutes is far more than
# the time needed to choose options and confirm.
TTL_SECONDS = 600
MAX_ENTRIES = 8  # an analysis size depends on the video (formats, subtitle languages): the cache is bounded

_lock = threading.Lock()
_entries: OrderedDict[tuple[str, str], tuple[float, dict[str, Any]]] = OrderedDict()


def _key(platform: str | None, video_id: object) -> tuple[str, str]:
    return str(platform or ""), str(video_id or "")


def remember(platform: str | None, video_id: object, info: dict[str, Any]) -> None:
    """Keep the analysis of a video. Playlists and responses without formats are not kept."""
    if not video_id or info.get("_type", "video") != "video" or not info.get("formats"):
        return
    with _lock:
        _entries[_key(platform, video_id)] = (time.monotonic(), info)
        _entries.move_to_end(_key(platform, video_id))
        while len(_entries) > MAX_ENTRIES:
            _entries.popitem(last=False)


def recall(platform: str | None, video_id: object) -> dict[str, Any] | None:
    """Return the analysis of a video if recent, otherwise None.

    Returns a COPY: yt-dlp modifies the dictionary it receives (chosen formats, file names), and the
    original must stay intact for a retry.
    """
    key = _key(platform, video_id)
    with _lock:
        entry = _entries.get(key)
        if entry is None:
            return None
        stored_at, info = entry
        if time.monotonic() - stored_at > TTL_SECONDS:
            del _entries[key]
            return None
    return copy.deepcopy(info)


def forget(platform: str | None, video_id: object) -> None:
    with _lock:
        _entries.pop(_key(platform, video_id), None)


def clear() -> None:
    with _lock:
        _entries.clear()
