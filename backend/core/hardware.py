"""Machine resources and the performance settings derived from them.

No dependency on Django, yt-dlp or third-party packages: CLI and web application rely on it.
Detection is best effort: a missing value is `None` and settings stay cautious, without raising.

Why these caps (measurements in the README, performance section):
- simultaneous connections of a fragmented download (HLS, DASH) are limited by the network, not the
  CPU: a few saturate a home link; beyond that each thread holds a fragment in memory;
- each H.264 encoding thread adds frames in memory (about +25 MB per thread at 1080p): more threads
  than cores is no faster, and more than eight brings little in HD.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

# Targeted fragment connections across all simultaneous jobs, and per-job cap.
CONNECTION_BUDGET = 8
MAX_FRAGMENT_THREADS = 8
# Cap of FFmpeg threads for an H.264 conversion.
MAX_FFMPEG_THREADS = 8
# Below this, budgets are halved: memory takes priority over speed.
LOW_MEMORY_MB = 1536
# Valid x264 presets, fastest to slowest.
X264_PRESETS = ("ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow")
DEFAULT_X264_PRESET = "veryfast"


@dataclass(frozen=True)
class Resources:
    """Usable CPU cores and memory (in MB, or None if unknown)."""

    cpus: int
    memory_mb: int | None

    @property
    def low_memory(self) -> bool:
        return self.memory_mb is not None and self.memory_mb < LOW_MEMORY_MB


def _read(path: str) -> str | None:
    try:
        return Path(path).read_text(encoding="ascii", errors="ignore").strip()
    except OSError:
        return None


def _cgroup_cpu_limit() -> float | None:
    """CPU quota of a container (Docker `--cpus`), else None."""
    raw = _read("/sys/fs/cgroup/cpu.max")  # cgroup v2: "200000 100000" or "max 100000"
    if raw:
        quota, _, period = raw.partition(" ")
        if quota.isdigit() and period.isdigit() and int(period) > 0:
            return int(quota) / int(period)
        return None
    quota, period = _read("/sys/fs/cgroup/cpu/cpu.cfs_quota_us"), _read("/sys/fs/cgroup/cpu/cpu.cfs_period_us")  # v1
    try:
        if quota and period and int(quota) > 0 and int(period) > 0:
            return int(quota) / int(period)
    except ValueError:
        pass
    return None


def cpu_count() -> int:
    """Cores actually usable by this process (affinity and container quota included)."""
    try:
        count = len(os.sched_getaffinity(0))  # Linux: respects taskset and cpusets
    except (AttributeError, OSError):
        count = os.cpu_count() or 1
    limit = _cgroup_cpu_limit()
    if limit is not None:
        count = min(count, max(1, int(limit + 0.5)))
    return max(1, count)


def _windows_memory_mb() -> int | None:
    import ctypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [
            ("length", ctypes.c_ulong),
            ("load", ctypes.c_ulong),
            ("total", ctypes.c_ulonglong),
            ("avail", ctypes.c_ulonglong),
            ("page_total", ctypes.c_ulonglong),
            ("page_avail", ctypes.c_ulonglong),
            ("virt_total", ctypes.c_ulonglong),
            ("virt_avail", ctypes.c_ulonglong),
            ("ext", ctypes.c_ulonglong),
        ]

    status = MemoryStatus()
    status.length = ctypes.sizeof(MemoryStatus)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
        return None
    return int(status.total // (1024 * 1024))


def memory_mb() -> int | None:
    """Memory available to this process, in MB: the container limit if lower."""
    try:
        if sys.platform == "win32":
            return _windows_memory_mb()
        total = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") // (1024 * 1024)
    except (AttributeError, ValueError, OSError):
        return None
    limit = _read("/sys/fs/cgroup/memory.max") or _read("/sys/fs/cgroup/memory/memory.limit_in_bytes")
    if limit and limit.isdigit() and 0 < int(limit) // (1024 * 1024) < total:
        total = int(limit) // (1024 * 1024)
    return int(total) or None


def detect() -> Resources:
    return Resources(cpu_count(), memory_mb())


def fragment_threads(resources: Resources, jobs: int) -> int:
    """Fragments downloaded in parallel per job (`--concurrent-fragments`).

    The connection budget is shared between possible simultaneous jobs: two jobs of 4 fragments equal one
    job of 8, for the site as for memory.
    """
    budget = CONNECTION_BUDGET // 2 if resources.low_memory else CONNECTION_BUDGET
    return max(1, min(MAX_FRAGMENT_THREADS, budget // max(1, jobs)))


def ffmpeg_threads(resources: Resources, active_jobs: int) -> int:
    """Threads of an H.264 conversion: never more than the cores available to each active job."""
    cap = 2 if resources.low_memory else MAX_FFMPEG_THREADS
    return max(1, min(cap, resources.cpus // max(1, active_jobs)))
