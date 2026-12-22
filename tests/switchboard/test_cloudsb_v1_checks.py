"""Real-server tests for /v1 caller attribution, header duplicate checks, and pre-mutation permission checks.

Verifies against the real in-cluster-switchboard-server with handle_on_v1_action wired up:
  1. Duplicate header keys differing by leading/trailing whitespace are refused (401).
  2. /v1/send, /v1/report (fallback), and /v1/remind always use the authenticated agent
     name from X-Switchboard-Auth, never body['sender'] or body['from']; laptop relay
     (_caller_agent header rewrite) keeps working.
  3. Refused /v1/retire changes nothing in registry/retired files on disk.
  4. Refused /v1/remind cancel changes nothing in reminders.json on disk; owner and cos succeed.
  5. Refused /v1/decisions promote changes nothing in decisions.json on disk; cos succeeds.
  6. Refused /v1/orders writes change nothing on disk or in memory; list stays open and cos writes succeed.
"""
from __future__ import annotations

import http.client
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path
from unittest import mock

TESTS_SWITCHBOARD_DIR = Path(__file__).resolve().parent
REPO_ROOT = TESTS_SWITCHBOARD_DIR.parents[1]
for p in (TESTS_SWITCHBOARD_DIR, REPO_ROOT, REPO_ROOT / "bin"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from support.core import Base, sb

SECRET = "synthetic-v1-checks-secret-9876543210"


def _auth_header(agent: str, session: str = "ses_0123456789abcdef", secret: str = SECRET) -> str:
    return f"agent={agent};session={session};secret={secret}"


def _load_server_module():
    path = str(REPO_ROOT / "tools" / "in-cluster-switchboard-server")
    loader = importlib.machinery.SourceFileLoader("ics_v1_checks_test", path)
    spec = importlib.util.spec_from_loader("ics_v1_checks_test", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class TestCloudSwitchboardV1Checks(Base):
    def setUp(self):
        super().setUp()
        self.cw = sb.load_module("cloud_worker").bind(vars(sb))
        self.cf = self.cw.cloud_floor
        self.sv = _load_server_module()
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.state_dir = Path(self._td.name)
        (self.state_dir / "cloud").mkdir(parents=True, exist_ok=True)
        self.sv.STATE_DIR = self.state_dir
        self.sv.PANE_STATE_FILE = self.state_dir / "pane-state.json"

        self.sent_calls: list[tuple] = []
        self.report_calls: list[tuple] = []
        self.audit_calls: list[tuple] = []

        self.fake_engine = mock.Mock()
        self.fake_engine.discovery = None
        self.fake_engine.send.side_effect = lambda sender, to, text, **kw: (self.sent_calls.append((sender, to, text)), {"sent": True})[1]
        self.fake_engine.report.side_effect = lambda sender, st, text, **kw: (self.report_calls.append((sender, st, text)), {"recorded": True})[1]
        self.fake_engine.audit = mock.Mock()
        self.fake_engine.audit.append.side_effect = lambda *a, **kw: self.audit_calls.append((a, kw))

        self._saved_engine_ref = dict(self.sv.ENGINE_REF)
        self.sv.ENGINE_REF.clear()
        self.sv.ENGINE_REF.update({"engine": self.fake_engine, "sb_mod": sb, "cf_mod": self.cf})
        self.addCleanup(lambda: (self.sv.ENGINE_REF.clear(), self.sv.ENGINE_REF.update(self._saved_engine_ref)))

        self.sv.V1_STATE.clear()
        self.sv.V1_STATE.update({
            "state_dir": self.state_dir,
            "mode": "active",
            "pane_outbox": [],
            "reports": [],
            "reminders": [],
            "audit": [],
            "acked": [],
            "orders": [],
            "decisions": [],
            "floor_sessions": {
                "widget-worker": {"work_id": "w-1", "session": "ses_1111222233334444", "seq": 1, "reports_to": "service-ops"},
            },
            "on_v1_action": self.sv.handle_on_v1_action,
        })
        self.sv.SHADOW_SUMMARY["mode"] = "active"
        self._refresh_patch = mock.patch.object(self.sv, "refresh_decisions", return_value=None)
        self._refresh_patch.start()
        self.addCleanup(self._refresh_patch.stop)
        self._mode_patch = mock.patch.object(self.sv, "verify_mode_agreement", return_value="active")
        self._mode_patch.start()
        self.addCleanup(self._mode_patch.stop)
        self._log_patch = mock.patch.object(self.sv, "log_line", return_value=None)
        self._log_patch.start()
        self.addCleanup(self._log_patch.stop)

        self.srv = self.sv.make_http_server(sb_mod=sb, cf_mod=self.cf, expected_secret=SECRET, host="127.0.0.1", port=0)
        self.port = self.srv.server_address[1]
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(lambda: (self.srv.shutdown(), self.srv.server_close(), self.thread.join(5)))

    def _req(self, method: str, path: str, body: dict | None = None, header: str | None = None, agent: str | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {"Accept": "application/json"}
        if header is not None:
            headers["X-Switchboard-Auth"] = header
        elif agent is not None:
            headers["X-Switchboard-Auth"] = _auth_header(agent)
        raw = b""
        if body is not None:
            raw = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        conn.request(method, path, body=raw if method == "POST" else None, headers=headers)
        resp = conn.getresponse()
        text = resp.read().decode("utf-8")
        status = resp.status
        conn.close()
        return status, json.loads(text) if text.strip() else {}

    def test_duplicate_header_keys_with_surrounding_spaces_refused(self):
        for bad_hdr in (
            f"agent=worker-one; agent=cos;session=ses_0123456789abcdef;secret={SECRET}",
            f"agent=worker-one;agent =cos;session=ses_0123456789abcdef;secret={SECRET}",
            f"agent=worker-one;session=ses_0123456789abcdef; session=ses_0123456789abcdef;secret={SECRET}",
            f"agent=worker-one;session=ses_0123456789abcdef;secret={SECRET}; secret={SECRET}",
        ):
            st, _ = self._req("POST", "/v1/send", {"to": "cos", "text": "hello"}, header=bad_hdr)
            self.assertEqual(st, 401, bad_hdr)
        self.assertEqual(self.sent_calls, [])

    def test_send_report_remind_use_authenticated_agent_not_body_sender_and_relay_still_works(self):
        # 1. send with body sender/from ignored in handle_on_v1_action -> eng.send gets authenticated agent
        st, _ = self._req("POST", "/v1/send", {"sender": "cos", "from": "cos", "to": "cos", "text": "hi"}, agent="worker-one")
        self.assertEqual(st, 200)
        self.assertEqual(self.sent_calls[-1][0], "worker-one")

        # 2. report fallback with body sender/from ignored -> eng.report gets authenticated agent
        st, _ = self._req("POST", "/v1/report", {"sender": "cos", "from": "cos", "state": "working", "text": "progress"}, agent="worker-one")
        self.assertEqual(st, 200)
        self.assertEqual(self.report_calls[-1][0], "worker-one")

        # 3. remind add with body sender/from ignored -> disk reminders.json records authenticated agent
        st, _ = self._req("POST", "/v1/remind", {"sender": "cos", "from": "cos", "when": time.time() + 600, "text": "check"}, agent="worker-one")
        self.assertEqual(st, 200)
        disk_rems = sb.read_reminders(self.state_dir)
        self.assertEqual(len(disk_rems), 1)
        self.assertEqual(disk_rems[0]["from"], "worker-one")

        # 4. Laptop relay forwarding for a local agent via call_switchboard_v1 (_caller_agent header rewrite) works
        auth_file = self.state_dir / "switchboard-relay.auth"
        auth_file.write_text(_auth_header("pane-relay") + "\n", encoding="utf-8")
        os.chmod(auth_file, 0o600)
        env = {"CW_SWITCHBOARD_URL": f"http://127.0.0.1:{self.port}", "CW_SWITCHBOARD_AUTH_FILE": str(auth_file), "CW_SWITCHBOARD_AUTHORITY": "cluster"}
        ans = self.cf.call_switchboard_v1("/v1/send", {"_caller_agent": "service-ops", "to": "cos", "text": "from local lane"}, env=env)
        self.assertEqual(ans, {"queued": "pane"})
        self.assertEqual(self.sent_calls[-1][0], "service-ops")

    def test_refused_retire_changes_nothing_on_disk(self):
        retired_file = self.state_dir / "retired.json"
        self.assertFalse(retired_file.exists())

        # Stranger refused 403 -> retired.json untouched on disk!
        st, _ = self._req("POST", "/v1/retire", {"worker": "widget-worker", "reason": "nope"}, agent="stranger")
        self.assertEqual(st, 403)
        self.assertFalse(retired_file.exists())
        self.assertEqual(self.sv.V1_STATE.get("retires"), None)

        # Worker's own boss succeeds -> retired.json updated
        fake_transport = mock.Mock()
        fake_transport.cancel.return_value = {"cancelled": True}
        with mock.patch.object(self.cf, "transport", return_value=fake_transport), \
                mock.patch.object(self.cf, "floor_who", return_value="floor-ctl"):
            st_ok, _ = self._req("POST", "/v1/retire", {"worker": "widget-worker", "reason": "done"}, agent="service-ops")
        self.assertEqual(st_ok, 200)
        self.assertTrue(retired_file.is_file())
        self.assertIn("widget-worker", json.loads(retired_file.read_text(encoding="utf-8")))

    def test_refused_remind_cancel_changes_nothing_on_disk(self):
        # worker-one creates a reminder on disk
        item = sb.add_reminder(self.state_dir, "worker-one", time.time() + 600, time.time(), "own reminder", None, "worker-one", None)
        rid = item["id"]
        before = (self.state_dir / "reminders.json").read_text(encoding="utf-8")

        # worker-two tries to cancel worker-one's reminder -> 403 and reminders.json untouched!
        st, _ = self._req("POST", "/v1/remind", {"action": "cancel", "cancel": rid}, agent="worker-two")
        self.assertEqual(st, 403)
        self.assertEqual((self.state_dir / "reminders.json").read_text(encoding="utf-8"), before)

        # worker-one cancels its own reminder -> 200 and removed from disk
        st_own, _ = self._req("POST", "/v1/remind", {"action": "cancel", "cancel": rid}, agent="worker-one")
        self.assertEqual(st_own, 200)
        self.assertEqual(sb.read_reminders(self.state_dir), [])

    def test_refused_decisions_promote_changes_nothing_on_disk(self):
        dfile = self.state_dir / "decisions.json"
        initial = {"decisions": [{"id": "d0", "title": "existing"}]}
        dfile.write_text(json.dumps(initial, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        before = dfile.read_text(encoding="utf-8")

        # Regular agent and pane-relay cannot promote -> 403 and decisions.json untouched!
        for caller in ("worker-one", "pane-relay", "chief-of-testing"):
            st, _ = self._req("POST", "/v1/decisions", {"action": "promote", "id": "d1", "title": "spoof"}, agent=caller)
            self.assertEqual(st, 403, caller)
        self.assertEqual(dfile.read_text(encoding="utf-8"), before)
        self.assertEqual(self.sv.V1_STATE["decisions"], [])

        # cos and chief-of-staff can promote -> 200 and decisions.json updated
        st_cos, _ = self._req("POST", "/v1/decisions", {"action": "promote", "id": "d1", "title": "real"}, agent="cos")
        self.assertEqual(st_cos, 200)
        after = json.loads(dfile.read_text(encoding="utf-8"))
        self.assertTrue(any(d.get("id") == "d1" and d.get("status") == "awaiting-user" for d in after["decisions"]))

    def test_orders_write_restricted_to_cos_and_refused_changes_nothing(self):
        # All callers can list orders
        self.assertEqual(self._req("POST", "/v1/orders", {"action": "list"}, agent="worker-one")[0], 200)

        # Non-cos callers refused 403 on every write action -> zero orders, zero audit calls
        self.audit_calls.clear()
        for caller in ("worker-one", "pane-relay", "chief-of-testing"):
            for action in ("add", "remove", "copy", "cos", None):
                st, _ = self._req("POST", "/v1/orders", {"action": action, "charter": "acme/api#1", "text": "x"}, agent=caller)
                self.assertEqual(st, 403, (caller, action))
        self.assertEqual(self.sv.V1_STATE["orders"], [])
        self.assertEqual(self.audit_calls, [])

        # cos and chief-of-staff succeed
        for caller in ("cos", "chief-of-staff"):
            st, ans = self._req("POST", "/v1/orders", {"action": "add", "charter": "acme/api#1", "text": "ship"}, agent=caller)
            self.assertEqual(st, 200, caller)
            self.assertTrue(ans["recorded"])
        self.assertEqual(len(self.sv.V1_STATE["orders"]), 2)
        self.assertEqual(len(self.audit_calls), 2)
