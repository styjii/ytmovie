"""Ressources de la machine et réglages de performance qui en découlent.

Sans dépendance à Django, à yt-dlp ni à un paquet tiers : la CLI et l'application web s'appuient
dessus. La détection est « au mieux » : si une information manque (système exotique, droits), elle
vaut `None` et les réglages restent prudents, sans jamais lever d'erreur.

Pourquoi ces plafonds (mesures dans le README, section « Performances ») :
- les connexions simultanées d'un téléchargement fragmenté (HLS, DASH) sont limitées par le
  réseau, pas par le processeur : quelques-unes suffisent à saturer un débit domestique, au-delà
  chaque fil retient un fragment en mémoire et alourdit les requêtes envoyées au site ;
- chaque fil d'encodage H.264 ajoute des images en mémoire (≈ +25 Mo par fil en 1080p) : plus de
  fils que de cœurs ne va pas plus vite, et plus de huit fils apporte peu en HD.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

# Connexions de fragments visées, toutes tâches simultanées confondues, et plafond par tâche.
CONNECTION_BUDGET = 8
MAX_FRAGMENT_THREADS = 8
# Plafond de fils FFmpeg pour une conversion H.264.
MAX_FFMPEG_THREADS = 8
# En dessous, on divise les budgets par deux : la mémoire est prioritaire sur la vitesse.
LOW_MEMORY_MB = 1536
# Réglages valides de l'encodeur x264, du plus rapide au plus lent.
X264_PRESETS = ("ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow", "slower", "veryslow")
DEFAULT_X264_PRESET = "veryfast"


@dataclass(frozen=True)
class Resources:
    """Cœurs de processeur utilisables et mémoire (en Mo, ou None si inconnue)."""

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
    """Quota de processeur d'un conteneur (Docker `--cpus`), sinon None."""
    raw = _read("/sys/fs/cgroup/cpu.max")  # cgroup v2 : « 200000 100000 » ou « max 100000 »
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
    """Cœurs réellement utilisables par ce processus (affinité et quota de conteneur compris)."""
    try:
        count = len(os.sched_getaffinity(0))  # Linux : respecte taskset et les cpusets
    except (AttributeError, OSError):
        count = os.cpu_count() or 1
    limit = _cgroup_cpu_limit()
    if limit is not None:
        count = min(count, max(1, int(limit + 0.5)))
    return max(1, count)


def _windows_memory_mb() -> int | None:
    import ctypes

    class MemoryStatus(ctypes.Structure):
        _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                    ("avail", ctypes.c_ulonglong), ("page_total", ctypes.c_ulonglong), ("page_avail", ctypes.c_ulonglong),
                    ("virt_total", ctypes.c_ulonglong), ("virt_avail", ctypes.c_ulonglong), ("ext", ctypes.c_ulonglong)]

    status = MemoryStatus()
    status.length = ctypes.sizeof(MemoryStatus)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
        return None
    return int(status.total // (1024 * 1024))


def memory_mb() -> int | None:
    """Mémoire disponible pour ce processus, en Mo : la limite du conteneur si elle est plus basse."""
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
    """Fragments téléchargés en parallèle par tâche (`--concurrent-fragments`).

    Le budget de connexions est partagé entre les tâches simultanées possibles : deux tâches de
    4 fragments valent une tâche de 8, pour le site comme pour la mémoire."""
    budget = CONNECTION_BUDGET // 2 if resources.low_memory else CONNECTION_BUDGET
    return max(1, min(MAX_FRAGMENT_THREADS, budget // max(1, jobs)))


def ffmpeg_threads(resources: Resources, active_jobs: int) -> int:
    """Fils d'une conversion H.264 : jamais plus que les cœurs revenant à chaque tâche active."""
    cap = 2 if resources.low_memory else MAX_FFMPEG_THREADS
    return max(1, min(cap, resources.cpus // max(1, active_jobs)))
