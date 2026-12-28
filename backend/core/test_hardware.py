"""Performance settings derived from the machine resources."""

from __future__ import annotations

import unittest
from unittest import mock

from core import hardware
from core.hardware import Resources


def res(cpus: int, memory_mb: int | None = 8192) -> Resources:
    return Resources(cpus, memory_mb)


class FragmentThreadsTests(unittest.TestCase):
    def test_connection_budget_is_shared_between_concurrent_jobs(self):
        self.assertEqual(hardware.fragment_threads(res(4), jobs=1), 8)
        self.assertEqual(hardware.fragment_threads(res(4), jobs=2), 4)  # application default
        self.assertEqual(hardware.fragment_threads(res(4), jobs=4), 2)
        self.assertEqual(hardware.fragment_threads(res(4), jobs=8), 1)

    def test_never_below_one_nor_above_the_cap(self):
        self.assertEqual(hardware.fragment_threads(res(64), jobs=1), hardware.MAX_FRAGMENT_THREADS)
        self.assertEqual(hardware.fragment_threads(res(1), jobs=100), 1)
        self.assertEqual(hardware.fragment_threads(res(1), jobs=0), hardware.MAX_FRAGMENT_THREADS)

    def test_low_memory_halves_the_budget(self):
        self.assertEqual(hardware.fragment_threads(res(4, 1024), jobs=2), 2)
        self.assertEqual(hardware.fragment_threads(res(4, 1024), jobs=1), 4)

    def test_unknown_memory_is_not_treated_as_low(self):
        self.assertEqual(hardware.fragment_threads(res(4, None), jobs=2), 4)


class FfmpegThreadsTests(unittest.TestCase):
    def test_cores_are_shared_between_active_conversions(self):
        self.assertEqual(hardware.ffmpeg_threads(res(8), active_jobs=1), 8)
        self.assertEqual(hardware.ffmpeg_threads(res(8), active_jobs=2), 4)
        self.assertEqual(hardware.ffmpeg_threads(res(8), active_jobs=4), 2)

    def test_never_more_threads_than_cores_nor_the_cap(self):
        self.assertEqual(hardware.ffmpeg_threads(res(1), active_jobs=1), 1)
        self.assertEqual(hardware.ffmpeg_threads(res(2), active_jobs=1), 2)
        self.assertEqual(hardware.ffmpeg_threads(res(64), active_jobs=1), hardware.MAX_FFMPEG_THREADS)
        self.assertEqual(hardware.ffmpeg_threads(res(4), active_jobs=9), 1)

    def test_low_memory_caps_threads(self):
        self.assertEqual(hardware.ffmpeg_threads(res(16, 1024), active_jobs=1), 2)


class DetectionTests(unittest.TestCase):
    def test_detect_gives_sane_values(self):
        found = hardware.detect()
        self.assertGreaterEqual(found.cpus, 1)
        self.assertTrue(found.memory_mb is None or found.memory_mb > 0)

    def test_container_cpu_quota_lowers_the_core_count(self):
        with (
            mock.patch.object(hardware.os, "sched_getaffinity", return_value=set(range(16)), create=True),
            mock.patch.object(hardware, "_cgroup_cpu_limit", return_value=1.5),
        ):
            self.assertEqual(hardware.cpu_count(), 2)
        with (
            mock.patch.object(hardware.os, "sched_getaffinity", return_value=set(range(16)), create=True),
            mock.patch.object(hardware, "_cgroup_cpu_limit", return_value=0.2),
        ):
            self.assertEqual(hardware.cpu_count(), 1)  # never zero

    def test_without_quota_the_affinity_is_used(self):
        with (
            mock.patch.object(hardware.os, "sched_getaffinity", return_value={0, 1, 2}, create=True),
            mock.patch.object(hardware, "_cgroup_cpu_limit", return_value=None),
        ):
            self.assertEqual(hardware.cpu_count(), 3)

    def test_cgroup_v2_quota_parsing(self):
        with mock.patch.object(hardware, "_read", return_value="200000 100000"):
            self.assertEqual(hardware._cgroup_cpu_limit(), 2.0)
        with mock.patch.object(hardware, "_read", return_value="max 100000"):
            self.assertIsNone(hardware._cgroup_cpu_limit())

    def test_container_memory_limit_wins_over_physical_memory(self):
        def fake_read(path):
            return str(512 * 1024 * 1024) if path.endswith("memory.max") else None

        with (
            mock.patch.object(hardware, "_read", side_effect=fake_read),
            mock.patch.object(hardware.sys, "platform", "linux"),
        ):
            self.assertEqual(hardware.memory_mb(), 512)

    def test_unknown_memory_never_raises(self):
        with (
            mock.patch.object(hardware.os, "sysconf", side_effect=ValueError, create=True),
            mock.patch.object(hardware.sys, "platform", "linux"),
        ):
            self.assertIsNone(hardware.memory_mb())


if __name__ == "__main__":
    unittest.main()
