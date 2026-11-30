"""switchboard_health: stale or missing relay / floor-live files are reported."""
import importlib.util
import os
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("switchboard_health", REPO / "tools" / "switchboard_health.py")
sh = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sh)


class TestSwitchboardHealth(unittest.TestCase):
    def test_fresh(self):
        self.assertEqual(sh.check_freshness(1000, {"relay": 990, "floor-live": 950}), [])

    def test_stale(self):
        got = sh.check_freshness(1000, {"relay": 700, "floor-live": 990})
        self.assertEqual([n for n, _ in got], ["relay"])

    def test_missing(self):
        got = sh.check_freshness(1000, {"relay": 999})
        self.assertEqual([n for n, _ in got], ["floor-live"])

    def test_silent_busy_flagged(self):
        got = sh.check_silent_turns(1000, [{"name": "a", "busy": True, "last_output_at": 800}])
        self.assertEqual([n for n, _ in got], ["a"])

    def test_idle_ignored(self):
        self.assertEqual(sh.check_silent_turns(1000, [{"name": "a", "busy": False, "last_output_at": 1}]), [])

    def test_recent_output_ok(self):
        self.assertEqual(sh.check_silent_turns(1000, [{"name": "a", "busy": True, "last_output_at": 950}]), [])

    def test_missing_last_output_flagged(self):
        got = sh.check_silent_turns(1000, [{"name": "a", "busy": True, "last_output_at": None}])
        self.assertEqual([n for n, _ in got], ["a"])

    def _main_with_live(self, text):
        import io
        from contextlib import redirect_stdout
        with tempfile.TemporaryDirectory() as d:
            Path(d, "relay").write_text("x")
            Path(d, "floor-live.json").write_text(text)
            out = io.StringIO()
            with redirect_stdout(out):
                code = sh.main([d])
            return code, out.getvalue()

    def test_main_reports_silent_session(self):
        old = time.time() - 1000
        code, out = self._main_with_live('{"sessions": [{"name": "w1", "busy": true, "last_output_at": %s}]}' % old)
        self.assertEqual(code, 1)
        self.assertIn("w1: silent", out)

    def test_main_recent_session_healthy(self):
        code, _ = self._main_with_live('{"sessions": [{"name": "w1", "busy": true, "last_output_at": %s}]}' % time.time())
        self.assertEqual(code, 0)

    def test_main_unparseable_live_reported(self):
        for text in ("not json", "[]"):
            code, out = self._main_with_live(text)
            self.assertEqual(code, 1)
            self.assertIn("unparseable", out)

    def test_main_malformed_row_reported(self):
        code, out = self._main_with_live('{"sessions": [{"busy": true}]}')
        self.assertEqual(code, 1)
        self.assertIn("row 0", out)

    def test_main_exit_code(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(sh.main([d]), 1)
            Path(d, "relay").write_text("x")
            Path(d, "floor-live.json").write_text("{}")
            self.assertEqual(sh.main([d]), 0)
            old = time.time() - 1000
            os.utime(Path(d, "relay"), (old, old))
            self.assertEqual(sh.main([d]), 1)

    def test_unreadable_is_not_missing(self):
        import io
        from contextlib import redirect_stdout
        with tempfile.TemporaryDirectory() as d:
            real = os.stat
            def deny(path, *a, **k):
                if str(path).endswith("relay"):
                    raise PermissionError(13, "Permission denied")
                return real(path, *a, **k)
            out = io.StringIO()
            orig = os.stat
            os.stat = deny
            try:
                with redirect_stdout(out):
                    sh.main([d])
            finally:
                os.stat = orig
            self.assertIn("relay: unreadable", out.getvalue())
            self.assertNotIn("relay: missing", out.getvalue())


if __name__ == "__main__":
    unittest.main()
