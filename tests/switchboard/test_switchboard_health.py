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

    def test_churn_flagged_at_threshold(self):
        rows = [{"name": "w", "state": "done", "started_at": 900 + i} for i in range(3)]
        self.assertEqual([n for n, _ in sh.check_churn(1000, rows)], ["w"])

    def test_churn_below_threshold_ok(self):
        rows = [{"name": "w", "state": "failed", "started_at": 900 + i} for i in range(2)]
        self.assertEqual(sh.check_churn(1000, rows), [])

    def test_churn_old_rows_ignored(self):
        rows = [{"name": "w", "state": "failed", "started_at": 1 + i} for i in range(5)]
        rows.append({"name": "w", "state": "failed", "started_at": None})
        self.assertEqual(sh.check_churn(5000, rows), [])

    def test_churn_suffix_stripping_groups(self):
        rows = [{"name": n, "state": "done", "started_at": 990} for n in ("w", "w-v2", "w-r3")]
        self.assertEqual([n for n, _ in sh.check_churn(1000, rows)], ["w"])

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

    def test_main_reports_churn(self):
        now = time.time()
        rows = ",".join('{"name": "w-v%d", "busy": false, "started_at": %s}' % (i, now - 10) for i in range(3))
        code, out = self._main_with_live('{"sessions": [%s]}' % rows)
        self.assertEqual(code, 1)
        self.assertIn("w: churn", out)

    def test_main_bad_started_at_reported(self):
        code, out = self._main_with_live('{"sessions": [{"name": "w", "busy": false, "started_at": "x"}]}')
        self.assertEqual(code, 1)
        self.assertIn("row 0", out)

    def test_churn_failed_rows_flagged(self):
        rows = [{"name": "w", "state": "failed", "started_at": 900 + i} for i in range(4)]
        self.assertIn("failed", sh.check_churn(1000, rows)[0][1])

    def test_churn_custom_base_name_pattern(self):
        rows = [{"name": "w.%d" % i, "state": "done", "started_at": 990} for i in range(3)]
        self.assertEqual(sh.check_churn(1000, rows), [])
        self.assertEqual([n for n, _ in sh.check_churn(1000, rows, base_name_re=r"\.\d+$")], ["w"])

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


class TestIdleCaretaker(unittest.TestCase):
    CT = {"name": "ct-a", "mode": "caretaker", "state": "working", "open_work": 2, "last_worker_at": 0, "issue": 7}

    def test_idle_flagged_after_30m(self):
        got = sh.check_idle_caretakers(1900, [self.CT], [])
        self.assertEqual(got, [("ct-a", "IDLE_CARETAKER: no active worker for 31m")])

    def test_below_threshold_ok(self):
        self.assertEqual(sh.check_idle_caretakers(1800, [self.CT], []), [])

    def test_parked_and_awaiting_user_ignored(self):
        for st in ("parked", "awaiting-user"):
            self.assertEqual(sh.check_idle_caretakers(9000, [dict(self.CT, state=st)], []), [])
        self.assertEqual(sh.check_idle_caretakers(9000, [dict(self.CT, open_work=0)], []), [])

    def test_active_worker_clears(self):
        self.assertEqual(sh.check_idle_caretakers(9000, [self.CT], [{"name": "w", "caretaker": "ct-a", "state": "running"}]), [])
        self.assertEqual(sh.check_idle_caretakers(9000, [self.CT], [{"name": "w", "issue": 7, "state": "running"}]), [])
        self.assertEqual(len(sh.check_idle_caretakers(9000, [self.CT], [{"name": "w", "issue": 8}, {"bad": 1}])), 1)

    def test_json_shape(self):
        import io
        import json
        from contextlib import redirect_stdout
        with tempfile.TemporaryDirectory() as d:
            Path(d, "relay").write_text("x")
            rows = [dict(self.CT, last_worker_at=time.time() - 4000, busy=False)]
            Path(d, "floor-live.json").write_text(json.dumps({"sessions": rows}))
            out = io.StringIO()
            with redirect_stdout(out):
                rc = sh.main([d, "--json"])
            data = json.loads(out.getvalue())
            self.assertEqual(rc, 1)
            self.assertEqual(data["idle_caretakers"], ["ct-a"])
            self.assertEqual(set(data["problems"][0]), {"check", "name", "reason"})


if __name__ == "__main__":
    unittest.main()
