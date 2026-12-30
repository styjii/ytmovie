"""Step history of a download, persisted with the job and displayed by the web UI.

A step changes status only on a real event (yt-dlp hook, post-processor, FFmpeg). The whole history is
stored, so a step shorter than the polling interval of the page is never missed. Only the steps this
download needs are listed: most are added once yt-dlp has chosen the formats.
"""

from __future__ import annotations

from typing import Any, Callable

PENDING, ACTIVE, DONE, FAILED = "pending", "active", "done", "failed"
# Order in which the steps run, and are shown.
ORDER = ("init", "extract", "subtitles", "video", "audio", "media", "merge", "convert", "finalize")
# Steps that depend on the chosen formats: planned again by each yt-dlp pass.
FORMAT_STEPS = ("video", "audio", "media", "merge", "convert")

Steps = list[dict[str, Any]]


class StepLog:
    def __init__(self, on_change: Callable[[Steps], None] | None = None) -> None:
        self._steps: dict[str, dict[str, Any]] = {}
        self._on_change = on_change

    def snapshot(self) -> Steps:
        return [dict(self._steps[key]) for key in ORDER if key in self._steps]

    def _changed(self) -> None:
        if self._on_change is not None:
            self._on_change(self.snapshot())

    def _insert(self, key: str) -> dict[str, Any]:
        return self._steps.setdefault(key, {"key": key, "status": PENDING, "progress": None})

    def add(self, *keys: str) -> None:
        for key in keys:
            self._insert(key)
        self._changed()

    def start(self, key: str) -> None:
        """Make `key` the running step. An earlier running step is over; a later one (e.g. the final
        check interrupted by a conversion) goes back to waiting.
        """
        step = self._insert(key)
        if step["status"] == ACTIVE:
            return
        for other in self._steps.values():
            if other["status"] == ACTIVE:
                over = ORDER.index(other["key"]) < ORDER.index(key)
                other.update(status=DONE if over else PENDING, progress=None)
        step.update(status=ACTIVE, progress=None)
        self._changed()

    def done(self, key: str) -> None:
        step = self._steps.get(key)
        if step is not None and step["status"] != DONE:
            step.update(status=DONE, progress=None)
            self._changed()

    def fail(self, key: str) -> None:
        self._insert(key).update(status=FAILED, progress=None)
        self._changed()

    def progress(self, key: str, value: float | None) -> None:
        """Record a measured percentage (None: unknown). Saved with the next progress flush."""
        step = self._steps.get(key)
        if step is not None and step["status"] == ACTIVE:
            step["progress"] = None if value is None else round(value, 1)

    def drop_pending(self, *keys: str) -> None:
        """Remove planned steps that turned out to be unnecessary."""
        for key in keys:
            if self._steps.get(key, {}).get("status") == PENDING:
                del self._steps[key]
        self._changed()

    def restart(self) -> None:
        """New yt-dlp pass (other cookie source, expired analysis): everything after the start is redone."""
        for key in FORMAT_STEPS:
            self._steps.pop(key, None)
        for key, step in self._steps.items():
            if key != "init":
                step.update(status=PENDING, progress=None)
        self._changed()

    def complete(self) -> None:
        for step in self._steps.values():
            if step["status"] == ACTIVE:
                step.update(status=DONE, progress=None)
        self.drop_pending(*ORDER)


def interrupted(steps: Steps) -> Steps:
    """Return the history of a failed or cancelled download: the step where it stopped is marked failed
    (the running one, else the next one to run).
    """
    result = [dict(step) for step in steps]
    if any(step["status"] == FAILED and step["key"] != "subtitles" for step in result):
        return result
    for status in (ACTIVE, PENDING):
        for step in result:
            if step["status"] == status:
                step["status"] = FAILED
                return result
    return result
