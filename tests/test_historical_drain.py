"""Runnable offline regression tests for in-memory historical PG receipt drain.

Verifies:
  1. Unavailable binding lookup defers fail-closed (0 disk writes, 0 deliveries).
  2. Absent binding (finished session) delivers historical receipt in-memory to recorded supervisor
     without creating STATE_DIR/cloud/<sender>.json.
  3. Reused worker name across sessions with different supervisors routes the historical receipt
     strictly to its recorded supervisor in-memory while preserving the active binding untouched.
"""
import importlib.machinery
import importlib.util
import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "bin"))


def _load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(name, loader))
    loader.exec_module(mod)
    return mod


class _FakeStore:
    def __init__(self, facts, lookup_map):
        self._facts = facts
        self._lookup_map = lookup_map
        self.acked = []
    def pending_facts(self, supervisor=""):
        return list(self._facts)
    def lookup_binding(self, worker_key):
        val = self._lookup_map[worker_key]
        if isinstance(val, Exception):
            raise val
        return val
    def ack(self, sender, session, rid):
        self.acked.append((sender, session, rid))


class TestHistoricalDrain(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = _load("sb_srv_hd", ROOT / "tools" / "in-cluster-switchboard-server")

    def test_unavailable_absent_and_reused_worker_in_memory_drain(self):
        with tempfile.TemporaryDirectory() as td:
            sdir = Path(td)
            facts = [
                {"sender": "ses_unav", "session": "ses_unav", "id": "r1", "fact_key": "fk1", "supervisor": "cos", "status": "done", "text": "defer me", "issue": "74", "kind": "attention", "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
                {"sender": "ses_abs", "session": "ses_abs", "id": "r2", "fact_key": "fk2", "supervisor": "cos", "status": "done", "text": "absent ok", "issue": "74", "kind": "attention", "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
                {"sender": "ct-reuse-p3ok", "session": "ses_old", "id": "r3", "fact_key": "fk3", "supervisor": "cos", "status": "done", "text": "old for cos", "issue": "74", "kind": "attention", "updated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())},
            ]
            lookup_map = {
                "ses_unav": RuntimeError("503 unavailable"),
                "ses_abs": {"authoritative": True, "found": False},
                "ct-reuse-p3ok": {"authoritative": True, "found": True, "binding": {"worker": "ct-reuse-p3ok", "session_id": "ct-reuse-p3ok", "repo": "org/repo", "reports_to": "boss2"}},
            }
            store = _FakeStore(facts, lookup_map)
            hist_calls = []
            active_calls = []
            v1_st = {"pane_outbox": [], "staged_floor_riders": set()}
            eng = mock.Mock()

            with mock.patch.object(self.srv, "SHADOW_SUMMARY", {"mode": "active"}), \
                 mock.patch.object(self.srv, "_deliver_historical_receipt_in_memory", side_effect=lambda *a: (hist_calls.append(a), {"sent": True, "action": "wake"})[1]), \
                 mock.patch.object(self.srv, "_invoke_report_engine", side_effect=lambda *a, **kw: (active_calls.append(a), {"sent": True, "action": "wake"})[1]):
                self.srv.drain_pending_floor_reports(store, eng, state_dir=sdir, v1_state=v1_st)

            # 1. Unavailable deferred (not delivered, no disk file)
            self.assertFalse((sdir / "cloud" / "ses_unav.json").exists())
            # 2. Absent delivered in-memory to cos, ZERO disk file created
            self.assertFalse((sdir / "cloud" / "ses_abs.json").exists())
            # 3. Reused worker: old receipt routed in-memory to cos (NOT active_calls/boss2!), active binding on disk preserved as boss2
            self.assertEqual(active_calls, [])
            self.assertEqual([(c[1], c[6]) for c in hist_calls], [("ses_abs", "cos"), ("ct-reuse-p3ok", "cos")])
            reused_rec = json.loads((sdir / "cloud" / "ct-reuse-p3ok.json").read_text(encoding="utf-8"))
            self.assertEqual(reused_rec["session"], "ct-reuse-p3ok")
            self.assertEqual(reused_rec["reports_to"], "boss2")


if __name__ == "__main__":
    unittest.main()
