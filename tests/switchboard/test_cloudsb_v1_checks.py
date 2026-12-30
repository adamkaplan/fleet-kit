"""Real-server tests for /v1 caller attribution, header duplicate checks, pre-mutation
permission checks, and one end-to-end test per real laptop command.

Verifies against the real in-cluster-switchboard-server with handle_on_v1_action wired up:
  1. Duplicate header keys differing by leading/trailing whitespace are refused (401).
  2. Non-relay callers always use auth['agent'] (never body['sender']/body['from']);
     older laptop relay (pane-relay) may supply a valid CALLER_RE body sender, while
     invalid body senders fall back to pane-relay.
  3. Universal retire/un-retire rule across both cloud sessions and non-cloud names:
     relay, cos, self, or launching boss allowed; everyone else refused 403 before any
     registry or disk write.
  4. Reminder cancel ownership enforced across memory and reminders.json before mutation.
  5. Decision promote allowed for cos, relay, and Caretakers (under their own name only,
     never overwriting another caller's decision); regular workers refused 403 before
     any write to decisions.json.
  6. Standing orders: reading (list, cos, None / --cos) open to all; writing (add, remove,
     copy) allowed for cos and plain-terminal relay; regular agents refused 403 before
     any mutation.
  7. One dedicated real-server test per real laptop command (send, report, remind, talk,
     retire, orders, decisions, intent, cloud-record/cloud-sync, mode/pane-state/outbox/
     ack/shadow-status/floor-sessions).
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
            "pane_state": {},
            "floor_sessions": {
                "widget-worker": {"work_id": "w-1", "session": "ses_1111222233334444", "seq": 1, "reports_to": "service-ops"},
                "service-ops-ct": {"work_id": "w-2", "session": "ses_2222333344445555", "seq": 1, "mode": "caretaker", "reports_to": "cos"},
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

        self.auth_file = self.state_dir / "switchboard-relay.auth"
        self.auth_file.write_text(_auth_header("pane-relay") + "\n", encoding="utf-8")
        os.chmod(self.auth_file, 0o600)
        self.laptop_env = {
            "CW_SWITCHBOARD_URL": f"http://127.0.0.1:{self.port}",
            "CW_SWITCHBOARD_AUTH_FILE": str(self.auth_file),
            "CW_SWITCHBOARD_AUTHORITY": "cluster",
        }

    def _req(self, method: str, path: str, body: dict | None = None, header: str | None = None, agent: str | None = None, session: str = "ses_0123456789abcdef"):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {"Accept": "application/json"}
        if header is not None:
            headers["X-Switchboard-Auth"] = header
        elif agent is not None:
            headers["X-Switchboard-Auth"] = _auth_header(agent, session=session)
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

    def test_laptop_cmd_send_and_older_relay_body_sender(self):
        # 1. Non-relay body sender is ignored -> authenticated agent used
        st, _ = self._req("POST", "/v1/send", {"sender": "cos", "from": "cos", "to": "cos", "text": "hi"}, agent="worker-one")
        self.assertEqual(st, 200)
        self.assertEqual(self.sent_calls[-1][0], "worker-one")
        # 2. Current laptop CLI relay (_caller_agent rewrites X-Switchboard-Auth)
        ans = self.cf.relay_cli_if_configured("send", {"_caller_agent": "service-ops", "to": "cos", "text": "from local"}, env=self.laptop_env)
        self.assertEqual(ans.get("queued"), "pane")
        self.assertIs(ans.get("sent"), True)
        self.assertIs(ans.get("held"), False)
        self.assertEqual(self.sent_calls[-1][0], "service-ops")
        # 3. Older laptop relay (agent=pane-relay with valid body sender) -> body sender honored
        st_old, _ = self._req("POST", "/v1/send", {"sender": "service-ops", "to": "cos", "text": "legacy"}, agent="pane-relay")
        self.assertEqual(st_old, 200)
        self.assertEqual(self.sent_calls[-1][0], "service-ops")
        # 4. Older laptop relay with INVALID body sender -> falls back to pane-relay
        st_bad, _ = self._req("POST", "/v1/send", {"sender": "../bad name", "to": "cos", "text": "legacy-bad"}, agent="pane-relay")
        self.assertEqual(st_bad, 200)
        self.assertEqual(self.sent_calls[-1][0], "pane-relay")

    def test_laptop_cmd_report_and_older_relay_body_sender(self):
        st, _ = self._req("POST", "/v1/report", {"sender": "cos", "state": "working", "text": "p"}, agent="worker-one")
        self.assertEqual(st, 200)
        self.assertEqual(self.report_calls[-1][0], "worker-one")
        ans = self.cf.relay_cli_if_configured("report", {"_caller_agent": "service-ops", "state": "working", "text": "ok"}, env=self.laptop_env)
        self.assertEqual(ans, {"recorded": True})
        self.assertEqual(self.report_calls[-1][0], "service-ops")
        st_old, _ = self._req("POST", "/v1/report", {"sender": "widget-api", "state": "done", "text": "finished"}, agent="pane-relay")
        self.assertEqual(st_old, 200)
        self.assertEqual(self.report_calls[-1][0], "widget-api")

    def test_laptop_cmd_remind_and_refused_cancel_leaves_disk_unchanged(self):
        # Add via laptop CLI relay
        ans = self.cf.relay_cli_if_configured("remind", {"_caller_agent": "worker-one", "to": "worker-one", "when": time.time() + 600, "text": "check"}, env=self.laptop_env)
        self.assertTrue(ans["recorded"])
        disk_rems = sb.read_reminders(self.state_dir)
        self.assertEqual(len(disk_rems), 1)
        self.assertEqual(disk_rems[0]["from"], "worker-one")
        rid = disk_rems[0]["id"]
        before = (self.state_dir / "reminders.json").read_text(encoding="utf-8")

        # Another agent cannot cancel worker-one's reminder -> 403 and reminders.json untouched
        st, _ = self._req("POST", "/v1/remind", {"action": "cancel", "cancel": rid}, agent="worker-two")
        self.assertEqual(st, 403)
        self.assertEqual((self.state_dir / "reminders.json").read_text(encoding="utf-8"), before)

        # Older laptop relay with valid body sender adds under that sender
        st_old, _ = self._req("POST", "/v1/remind", {"sender": "service-ops", "to": "service-ops", "when": time.time() + 600, "text": "legacy"}, agent="pane-relay")
        self.assertEqual(st_old, 200)
        self.assertTrue(any(r.get("from") == "service-ops" for r in sb.read_reminders(self.state_dir)))

        # Owner cancels its own reminder -> 200 and removed from disk
        st_own, _ = self._req("POST", "/v1/remind", {"action": "cancel", "cancel": rid}, agent="worker-one")
        self.assertEqual(st_own, 200)
        self.assertFalse(any(r.get("id") == rid for r in sb.read_reminders(self.state_dir)))

    def test_laptop_cmd_talk(self):
        ans = self.cf.relay_cli_if_configured("talk", {"_caller_agent": "cos", "to": "local-pane", "text": "hello"}, env=self.laptop_env)
        self.assertEqual(ans, {"queued": "pane", "recorded": True})

    def test_laptop_cmd_retire_universal_rule_for_cloud_and_non_cloud_names(self):
        retired_file = self.state_dir / "retired.json"
        self.assertFalse(retired_file.exists())

        # 1. Stranger refused 403 on BOTH cloud session AND non-cloud local pane name (retire + undo) -> zero disk write!
        for target_name in ("widget-worker", "local-pane-agent"):
            for undo in (False, True):
                st, _ = self._req("POST", "/v1/retire", {"worker": target_name, "reason": "nope", "undo": undo}, agent="stranger")
                self.assertEqual(st, 403, (target_name, undo))
        self.assertFalse(retired_file.exists())
        self.assertEqual(self.sv.V1_STATE.get("retires"), None)

        # 2. Agent may retire itself (non-cloud name)
        st_self, _ = self._req("POST", "/v1/retire", {"worker": "local-pane-agent", "reason": "done"}, agent="local-pane-agent")
        self.assertEqual(st_self, 200)
        self.assertIn("local-pane-agent", json.loads(retired_file.read_text(encoding="utf-8")))

        # 3. Plain-terminal laptop relay (pane-relay) may retire and un-retire any name
        ans_undo = self.cf.relay_cli_if_configured("retire", {"name": "local-pane-agent", "worker": "local-pane-agent", "undo": True}, env=self.laptop_env)
        self.assertEqual(ans_undo, {"retired": True, "worker": "local-pane-agent"})
        self.assertNotIn("local-pane-agent", json.loads(retired_file.read_text(encoding="utf-8")))

        # 4. Worker's own boss may retire its launched Floor session
        fake_transport = mock.Mock()
        fake_transport.cancel.return_value = {"cancelled": True}
        with mock.patch.object(self.cf, "transport", return_value=fake_transport), \
                mock.patch.object(self.cf, "floor_who", return_value="floor-ctl"):
            st_boss, _ = self._req("POST", "/v1/retire", {"worker": "widget-worker", "reason": "done"}, agent="service-ops")
        self.assertEqual(st_boss, 200)
        self.assertIn("widget-worker", json.loads(retired_file.read_text(encoding="utf-8")))

    def test_laptop_cmd_orders_read_open_and_write_for_cos_and_plain_terminal_relay(self):
        # 1. Read-only actions (list, cos, None / orders --cos) stay open to every caller
        for caller in ("worker-one", "pane-relay", "cos"):
            for read_action in ("list", "cos", None):
                st, _ = self._req("POST", "/v1/orders", {"action": read_action}, agent=caller)
                self.assertEqual(st, 200, (caller, read_action))

        # 2. Regular agents (and look-alikes) refused 403 on write actions -> zero audit/mutation
        self.audit_calls.clear()
        orders_before = len(self.sv.V1_STATE["orders"])
        for caller in ("worker-one", "chief-of-testing"):
            for write_action in ("add", "remove", "copy"):
                st, _ = self._req("POST", "/v1/orders", {"action": write_action, "charter": "acme/api#1", "text": "x"}, agent=caller)
                self.assertEqual(st, 403, (caller, write_action))
        self.assertEqual(len(self.sv.V1_STATE["orders"]), orders_before)
        self.assertEqual(self.audit_calls, [])

        # 3. Plain-terminal owner (pane-relay, no _caller_agent) and cos/chief-of-staff can write orders
        ans_relay = self.cf.relay_cli_if_configured("orders", {"action": "add", "charter": "acme/api#1", "text": "owner order"}, env=self.laptop_env)
        self.assertTrue(ans_relay["recorded"])
        for caller in ("cos", "chief-of-staff"):
            st, ans = self._req("POST", "/v1/orders", {"action": "add", "charter": "acme/api#1", "text": "cos order"}, agent=caller)
            self.assertEqual(st, 200, caller)
            self.assertTrue(ans["recorded"])
        self.assertEqual(len(self.audit_calls), 3)

    def test_laptop_cmd_decisions_caretaker_cos_relay_promote_and_worker_refused(self):
        dfile = self.state_dir / "decisions.json"
        initial = {"decisions": [{"id": "d-other", "title": "other", "from": "other-ct"}]}
        dfile.write_text(json.dumps(initial, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        before = dfile.read_text(encoding="utf-8")

        # 1. Regular worker refused 403 -> decisions.json untouched
        st_w, _ = self._req("POST", "/v1/decisions", {"action": "promote", "id": "d1", "title": "spoof"}, agent="worker-one")
        self.assertEqual(st_w, 403)
        self.assertEqual(dfile.read_text(encoding="utf-8"), before)

        # 2. Caretaker (ct-* session) cannot promote under another agent's name or overwrite another caller's decision
        st_spoof, _ = self._req("POST", "/v1/decisions", {"action": "promote", "id": "d2", "title": "t", "from": "other-ct"}, agent="my-ct", session="ct-my-ct")
        self.assertEqual(st_spoof, 403)
        st_over, _ = self._req("POST", "/v1/decisions", {"action": "promote", "id": "d-other", "title": "overwrite"}, agent="my-ct", session="ct-my-ct")
        self.assertEqual(st_over, 403)
        self.assertEqual(dfile.read_text(encoding="utf-8"), before)

        # 3. Caretaker (both ct-* session and mode=caretaker floor_session) promotes under its own name
        st_ct1, _ = self._req("POST", "/v1/decisions", {"action": "promote", "id": "d-ct1", "title": "from ct"}, agent="my-ct", session="ct-my-ct")
        self.assertEqual(st_ct1, 200)
        st_ct2, _ = self._req("POST", "/v1/decisions", {"action": "promote", "id": "d-ct2", "title": "from mode ct"}, agent="service-ops-ct")
        self.assertEqual(st_ct2, 200)

        # 4. Laptop relay (plain terminal) and cos can list, escalate, and promote
        ans_list = self.cf.relay_cli_if_configured("decisions", {"action": "list"}, env=self.laptop_env)
        self.assertIn("decisions", ans_list)
        ans_prom = self.cf.relay_cli_if_configured("decisions", {"action": "promote", "id": "d-relay", "title": "from relay"}, env=self.laptop_env)
        self.assertTrue(ans_prom["recorded"])
        st_cos, _ = self._req("POST", "/v1/decisions", {"action": "promote", "id": "d-cos", "title": "from cos"}, agent="cos")
        self.assertEqual(st_cos, 200)

        after = {d["id"]: d for d in json.loads(dfile.read_text(encoding="utf-8"))["decisions"]}
        self.assertEqual(after["d-ct1"]["from"], "my-ct")
        self.assertEqual(after["d-ct2"]["from"], "service-ops-ct")
        self.assertEqual(after["d-cos"]["from"], "cos")
        self.assertEqual(after["d-relay"]["from"], "pane-relay")

    def test_laptop_cmd_intent(self):
        ans_set = self.cf.relay_cli_if_configured("intent", {"action": "set", "issue": 2589, "text": "ship"}, env=self.laptop_env)
        self.assertTrue(ans_set["recorded"])
        ans_list = self.cf.relay_cli_if_configured("intent", {"action": "list"}, env=self.laptop_env)
        self.assertEqual(len(ans_list["intents"]), 1)

    def test_laptop_cmd_cloud_record_and_cloud_sync(self):
        laptop_state = self.state_dir / "laptop-state"
        (laptop_state / "cloud").mkdir(parents=True, exist_ok=True)
        (laptop_state / "cloud" / "w-1.json").write_text(json.dumps({"worker": "w-1", "backend": "floor"}) + "\n", encoding="utf-8")
        shadow_env = dict(self.laptop_env, CW_SWITCHBOARD_AUTHORITY="shadow")
        self.assertEqual(self.cf.sync_cloud_records_to_cluster(laptop_state, env=shadow_env)["synced"], 1)
        self.assertEqual(self.cf.sync_cloud_records_to_cluster(laptop_state, env=self.laptop_env)["synced"], 0)
        self.assertEqual(self.cf.call_switchboard_v1("/v1/cloud-record", {"worker": "w-2", "record": {"worker": "w-2"}}, env=self.laptop_env), {"recorded": True})
        self.assertEqual(self.cf.call_switchboard_v1("/v1/cloud-record", {"worker": "w-2", "delete": True, "reason": "done"}, env=self.laptop_env), {"deleted": True})

    def test_laptop_cmd_mode_pane_state_outbox_ack_shadow_and_floor_sessions(self):
        self.assertEqual(self.cf.fetch_cluster_mode(env=self.laptop_env), "active")
        self.assertIsInstance(self.cf.push_pane_state({"cos": {"status": "idle"}}, env=self.laptop_env, now=2000), list)
        self.assertEqual(self.cf.call_switchboard_v1("/v1/send", {"to": "pane-relay", "text": "canary:ok", "canary": True}, env=self.laptop_env), {"queued": "pane"})
        drain = self.cf.drain_pane_outbox(mock.Mock(), env=self.laptop_env)
        self.assertIn("canary:ok", drain.get("canaries") or [])
        st_sh, shadow = self._req("GET", "/v1/shadow-status", agent="pane-relay")
        self.assertEqual(st_sh, 200)
        self.assertIn("v1_state", shadow)
        with mock.patch.object(self.sv, "floor_proxy", return_value=(200, {"sessions": []})):
            st_fl, fl = self._req("GET", "/v1/floor/sessions", agent="pane-relay")
            self.assertEqual((st_fl, fl), (200, {"sessions": []}))

    def test_workspec_wrk_session_accepted_on_report_and_send(self):
        good_wrk = "wrk_" + "0123456789abcdef01234567"
        st_rep, body_rep = self._req(
            "POST", "/v1/report",
            {"state": "done", "text": "workspec notice"},
            agent="widget-worker", session=good_wrk,
        )
        self.assertEqual(st_rep, 200)
        self.assertTrue(body_rep.get("recorded"))
        self.assertEqual(self.report_calls[-1], ("widget-worker", "done", "workspec notice"))

        st_send, body_send = self._req(
            "POST", "/v1/send",
            {"to": "cos", "text": "workspec update"},
            agent="widget-worker", session=good_wrk,
        )
        self.assertEqual(st_send, 200)
        self.assertTrue(body_send.get("sent") or body_send.get("queued"))
        self.assertEqual(self.sent_calls[-1], ("widget-worker", "cos", "workspec update"))

    def test_workspec_wrk_session_invalid_shapes_and_wrong_secret_refused(self):
        good_wrk = "wrk_" + "0123456789abcdef01234567"
        bad_sessions = (
            "wrk_",
            "wrk_" + "0123456789abcdef",               # 16 hex (too short)
            "wrk_" + "0123456789abcdef0123456",        # 23 hex (too short)
            "wrk_" + "0123456789abcdef012345678",      # 25 hex (too long)
            "wrk_" + "0123456789ABCDEF01234567",       # uppercase hex
            "WRK_" + "0123456789abcdef01234567",       # uppercase prefix
            "wrk_" + "0123456789abcdef0123456g",       # non-hex
            good_wrk + "-extra",                       # trailing text
            good_wrk + " ",                            # trailing space
            "x" + good_wrk,                            # leading text
        )
        for bad_sid in bad_sessions:
            for route, payload in (
                ("/v1/report", {"state": "done", "text": "should fail"}),
                ("/v1/send", {"to": "cos", "text": "should fail"}),
            ):
                with self.subTest(route=route, session=bad_sid):
                    st, _ = self._req("POST", route, payload, agent="widget-worker", session=bad_sid)
                    self.assertEqual(st, 401)
        for route, payload in (
            ("/v1/report", {"state": "done", "text": "wrong secret"}),
            ("/v1/send", {"to": "cos", "text": "wrong secret"}),
        ):
            with self.subTest(route=route, case="wrong_secret"):
                st, _ = self._req(
                    "POST", route, payload,
                    header=_auth_header("widget-worker", session=good_wrk, secret="wrong-secret-0000"),
                )
                self.assertEqual(st, 401)
        self.assertEqual(self.report_calls, [])
        self.assertEqual(self.sent_calls, [])
