"""Offline regression tests for in-memory historical PG receipt drain.

Verifies:
  1. Unavailable binding lookup defers fail-closed (0 disk writes, 0 deliveries, 0 acks).
  2. Absent binding (finished session) delivers historical receipt in-memory to recorded supervisor
     without creating STATE_DIR/cloud/<sender>.json and acks only after delivery.
  3. Reused worker name across sessions with different supervisors routes the historical receipt
     strictly to its recorded supervisor in-memory while preserving the active binding untouched.
"""
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock

from support.core import Base

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "bin") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "bin"))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

_SB_LOADER = importlib.machinery.SourceFileLoader("sb_hd", str(REPO_ROOT / "bin" / "fleet-switchboard"))
sb_mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("sb_hd", _SB_LOADER))
_SB_LOADER.exec_module(sb_mod)

_SV_LOADER = importlib.machinery.SourceFileLoader("sv_hd", str(REPO_ROOT / "tools" / "in-cluster-switchboard-server"))
sv_mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("sv_hd", _SV_LOADER))
_SV_LOADER.exec_module(sv_mod)

_REAL_BIN = REPO_ROOT / "fsm" / "receiver-kernel" / ".lake" / "build" / "bin" / "fleet-receiver-kernel"
_FAKE_BIN = REPO_ROOT / "tests" / "fixtures" / "fake_receiver_kernel.py"


def _kernel_bin_for_test():
    env_bin = os.environ.get("FLEET_KERNEL_BIN")
    if env_bin and os.path.isfile(env_bin) and os.access(env_bin, os.X_OK):
        return env_bin
    if _REAL_BIN.is_file() and os.access(str(_REAL_BIN), os.X_OK):
        return str(_REAL_BIN)
    return str(_FAKE_BIN)


class _DummyDiscovery:
    def __init__(self, agents):
        self.agents = agents
        self.problems = []


class _DummyObs:
    def __init__(self, name, session_id, fleet):
        self.name = name
        self.session_id = session_id
        self.fleet = fleet


class TestHistoricalDrain(Base):
    def setUp(self):
        super().setUp()
        self._kpatch = mock.patch.dict(os.environ, {"FLEET_KERNEL_BIN": _kernel_bin_for_test()})
        self._kpatch.start()
        self.addCleanup(self._kpatch.stop)

    def test_unavailable_absent_and_reused_worker_in_memory_drain(self):
        fixed_now = 1700100000.0
        now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(fixed_now))
        with tempfile.TemporaryDirectory() as td:
            sdir = Path(td)
            (sdir / "cloud").mkdir()
            (sdir / "cloud" / "ct-reuse-p3ok.json").write_text(json.dumps({
                "agent": "ct-reuse-p3ok", "session": "ses_new", "reports_to": "boss2",
            }))

            class _Store:
                def __init__(self):
                    self.acked = []

                def pending_facts(self, sup):
                    return [
                        {"id": "r1", "sender": "ses_unav", "session": "ses_unav", "supervisor": "cos", "status": "done", "text": "unav", "updated_at": now_iso, "fact_key": "fk1"},
                        {"id": "r2", "sender": "ses_abs", "session": "ses_abs", "supervisor": "cos", "status": "done", "text": "abs", "updated_at": now_iso, "fact_key": "fk2"},
                        {"id": "r3", "sender": "ct-reuse-p3ok", "session": "ses_old", "supervisor": "cos", "status": "done", "text": "old", "updated_at": now_iso, "fact_key": "fk3"},
                    ]

                def lookup_binding(self, sender):
                    if sender == "ses_unav":
                        return {"authoritative": False, "found": False}
                    if sender == "ses_abs":
                        return {"authoritative": True, "found": False}
                    return {"authoritative": True, "found": True, "binding": {"worker": "ct-reuse-p3ok", "session_id": "ses_new", "work_id": "ses_new", "reports_to": "boss2"}}

                def ack(self, sender, session, rid):
                    self.acked.append((sender, session, rid))
                    return True

            sent_facts = []

            class _Eng:
                def now(self):
                    return fixed_now

                def discover(self, moment):
                    return _DummyDiscovery({
                        "cos": _DummyObs("cos", "ses_cos", {"name": "cos", "role": "chief-of-staff"}),
                        "boss2": _DummyObs("boss2", "ses_boss2", {"name": "boss2", "role": "orchestrator"}),
                    })

                def delivered_keys(self, sid, since):
                    return (set(), True)

                def send_fact(self, fact, disc, now):
                    sent_facts.append((fact.sender, fact.recipient, fact.summary))
                    return {"sent": True, "action": "wake", "key": fact.key, "recipient": fact.recipient}

            store = _Store()
            eng = _Eng()
            with mock.patch.dict(sv_mod.ENGINE_REF, {"sb_mod": sb_mod}), \
                 mock.patch.object(sv_mod, "SHADOW_SUMMARY", {"mode": "active"}), \
                 mock.patch.object(sv_mod.time, "time", return_value=fixed_now):
                res = sv_mod.drain_pending_floor_reports(store, eng, state_dir=sdir, v1_state={"pane_outbox": []})

            # Unavailable receipt deferred (0 deliveries, 0 acks); absent & reused delivered strictly to cos and acked.
            self.assertEqual(res["drained"], 2)
            self.assertEqual(res["acked"], 2)
            self.assertEqual(store.acked, [
                ("ses_abs", "ses_abs", "r2"),
                ("ct-reuse-p3ok", "ses_old", "r3"),
            ])
            self.assertEqual(sent_facts, [
                ("ses_abs", "cos", "done: abs"),
                ("ct-reuse-p3ok", "cos", "done: old"),
            ])
            self.assertFalse((sdir / "cloud" / "ses_unav.json").exists())
            self.assertFalse((sdir / "cloud" / "ses_abs.json").exists())
            active_rec = json.loads((sdir / "cloud" / "ct-reuse-p3ok.json").read_text())
            self.assertEqual(active_rec["session"], "ses_new")
            self.assertEqual(active_rec["reports_to"], "boss2")
