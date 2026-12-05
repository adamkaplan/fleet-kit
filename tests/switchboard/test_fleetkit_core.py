"""fleetkit.core: FakeClock, safe_io, and parity of atomic_write with the existing bin/ private-file writer."""
from __future__ import annotations

import importlib.util
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.core import safe_io  # noqa: E402
from fleetkit.core.clock import FakeClock, SystemClock  # noqa: E402

REPO = Path(__file__).resolve().parents[2]


class TestFleetkitCore(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_fake_clock_sleep_advances_without_sleeping(self):
        clock = FakeClock(start=10.0)
        clock.sleep(5)
        self.assertEqual(clock.now(), 15.0)
        self.assertIsInstance(SystemClock().now(), float)

    def test_write_then_read_round_trip_with_mode_0600_and_no_temp_left(self):
        target = self.dir / "a.txt"
        safe_io.atomic_write(target, "hello")
        self.assertEqual(safe_io.read_text(target), "hello")
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)
        self.assertEqual(os.listdir(str(self.dir)), ["a.txt"])

    def test_write_refuses_a_symlink_destination(self):
        real = self.dir / "real"
        real.write_text("keep")
        link = self.dir / "link"
        link.symlink_to(real)
        with self.assertRaises(safe_io.SafeIOError):
            safe_io.atomic_write(link, "x")
        self.assertEqual(real.read_text(), "keep")

    def test_read_refuses_symlink_fifo_and_directory(self):
        real = self.dir / "real"
        real.write_text("x")
        (self.dir / "link").symlink_to(real)
        os.mkfifo(str(self.dir / "fifo"))
        for name in ("link", "fifo"):
            with self.assertRaises(safe_io.SafeIOError):
                safe_io.read_bytes(self.dir / name, 10)
        with self.assertRaises(safe_io.SafeIOError):
            safe_io.read_bytes(self.dir, 10)

    def test_read_enforces_the_size_limit(self):
        path = self.dir / "big"
        path.write_bytes(b"x" * 11)
        with self.assertRaises(safe_io.SafeIOError):
            safe_io.read_bytes(path, 10)
        self.assertEqual(safe_io.read_bytes(path, 11), b"x" * 11)

    def test_a_failed_write_leaves_no_temp_file(self):
        with self.assertRaises(TypeError):
            safe_io.atomic_write(self.dir / "a", 12345.5)
        self.assertEqual(os.listdir(str(self.dir)), [])

    def test_parity_with_the_bin_private_writer(self):
        spec = importlib.util.spec_from_file_location("parity_cloud_worker", str(REPO / "bin" / "cloud_worker.py"))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)   # an import failure must fail this test, never skip the proof
        old = module._write_private
        text = "same input\nline two\n"
        theirs, ours = self.dir / "old.txt", self.dir / "new.txt"
        old(theirs, text)
        safe_io.atomic_write(ours, text)
        self.assertEqual(ours.read_text(), theirs.read_text())
        self.assertEqual(stat.S_IMODE(ours.stat().st_mode), stat.S_IMODE(theirs.stat().st_mode))
        self.assertEqual(stat.S_IMODE(ours.stat().st_mode), 0o600)


if __name__ == "__main__":
    unittest.main()
