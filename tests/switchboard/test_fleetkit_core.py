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
from fleetkit.core.config import ConfigError, Settings  # noqa: E402
from fleetkit.core.state import StateStore  # noqa: E402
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

    # Settings
    def test_defaults(self):
        s = Settings.from_env({})
        self.assertEqual(s.state_dir, Path("~/.local/state/fleet-switchboard").expanduser())
        self.assertIsNone(s.floor_url)
        self.assertIsNone(s.floor_acp_token)
        self.assertGreater(s.timeout_s, 0)

    def test_each_variable(self):
        s = Settings.from_env({"FLEET_STATE_DIR": "/tmp/x", "FLOOR_HTTP_URL": "http://h:1/a",
                               "FLOOR_ACP_URL": "https://acp.example/b", "FLOOR_ACP_TOKEN": "tok", "FLEET_TIMEOUT_S": "2.5"})
        self.assertEqual((str(s.state_dir), s.floor_url, s.floor_acp_url, s.floor_acp_token, s.timeout_s),
                         ("/tmp/x", "http://h:1/a", "https://acp.example/b", "tok", 2.5))

    def test_bad_urls(self):
        for bad in ("ftp://h/a", "file:///etc", "h:1/a", "http://u:p@h/a", "http://u@h/", "http://h/a?x=1", "http://h/a#f", "http://h:abc/", "http://h:99999/", "http://"):
            with self.assertRaises(ConfigError, msg=bad) as ctx:
                Settings.from_env({"FLOOR_HTTP_URL": bad})
            self.assertNotIn("\n", str(ctx.exception))
        for bad in ("abc", "0", "-1", "nan", "inf"):
            with self.assertRaises(ConfigError):
                Settings.from_env({"FLEET_TIMEOUT_S": bad})

    def test_token_never_printed(self):
        secret = "s3cret-token-value"
        s = Settings.from_env({"FLOOR_ACP_TOKEN": secret})
        self.assertNotIn(secret, repr(s))
        self.assertNotIn(secret, str(s))
        with self.assertRaises(ConfigError) as ctx:
            Settings.from_env({"FLOOR_ACP_TOKEN": secret, "FLOOR_ACP_URL": "ftp://x"})
        self.assertNotIn(secret, str(ctx.exception))

    # StateStore
    @property
    def sdir(self):
        return self.dir / "state"

    def store(self):
        return StateStore(self.sdir)


    def test_bad_names(self):
        for bad in ("", "a/b", "../x", "..", ".", "a b", "x" * 65, "a\x00b", "a\n", "\u00e9"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                self.store().path(bad)

    def test_tolerant_reads(self):
        self.sdir.mkdir()
        (self.sdir / "bad.json").write_text("{nope")
        (self.sdir / "list.json").write_text("[1]")
        self.assertEqual(self.store().read_json("missing.json", {"d": 1}), {"d": 1})
        self.assertEqual(self.store().read_json("bad.json", {}), {})
        self.assertEqual(self.store().read_json("list.json", {}), {})
        self.assertIsNone(self.store().read_json("bad.json"))
        self.assertFalse(self.store().exists("missing.json"))

    def test_round_trip_private(self):
        self.store().write_json("s.json", {"a": [1, 2]})
        self.assertTrue(self.store().exists("s.json"))
        self.assertEqual(self.store().read_json("s.json", {}), {"a": [1, 2]})
        self.assertEqual(stat.S_IMODE(self.store().path("s.json").stat().st_mode), 0o600)
        self.store().write_json("s.json", {"b": 1})
        self.assertEqual(self.store().read_json("s.json", {}), {"b": 1})
        self.assertEqual([p.name for p in self.sdir.iterdir()], ["s.json"])

    def test_wrong_type_scalar_and_corrupt_file_kept(self):
        self.sdir.mkdir()
        (self.sdir / "t.json").write_text('"text"')
        self.assertEqual(self.store().read_json("t.json", {}), {})
        (self.sdir / "c.json").write_text("{nope")
        self.store().write_json("c.json", {"ok": 1})
        self.assertEqual((self.sdir / "c.json.corrupt").read_text(), "{nope")
        self.assertEqual(self.store().read_json("c.json", {}), {"ok": 1})
        (self.sdir / "c.json").write_text("[broken")
        self.store().write_json("c.json", {"ok": 2})
        self.assertEqual((self.sdir / "c.json.corrupt").read_text(), "{nope")
        self.assertEqual((self.sdir / "c.json.corrupt.1").read_text(), "[broken")

    def test_unreadable_existing_file_is_not_overwritten(self):
        self.sdir.mkdir()
        (self.sdir / "u.json").mkdir()
        with self.assertRaises(OSError):
            self.store().write_json("u.json", {})


if __name__ == "__main__":
    unittest.main()
