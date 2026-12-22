"""Failing-first tests for single-table /v1 caller authorization in the cloud switchboard.

Verifies:
  1. Single authoritative SWITCHBOARD_V1_ROUTE_POLICY table + authorize_switchboard_v1_route
     gate enforced before any handler runs; unknown routes refused.
  2. Operator-only routes (GET/POST /v1/mode, POST /v1/cloud-sync, POST /v1/cloud-record,
     POST /v1/pane-state, POST /v1/pane-command) allow only laptop relay (pane-relay) and
     cos / chief-of-staff; regular agents are refused 403 with zero state mutation.
  3. GET /v1/shadow-status returns full state to relay and cos, and counts-only (no contents)
     to regular agents.
  4. Agents retain send, report, remind, own pane-outbox/pane-ack, intent, decisions, orders,
     talk, and waiting-on/event.
  5. Refusals are logged with caller and route, never request body contents.
  6. A full normal pass of the laptop daemon (pane-relay) succeeds end-to-end against the
     real in-cluster-switchboard-server.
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
import unittest
from pathlib import Path
from unittest import mock

TESTS_SWITCHBOARD_DIR = Path(__file__).resolve().parent
REPO_ROOT = TESTS_SWITCHBOARD_DIR.parents[1]
if str(TESTS_SWITCHBOARD_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_SWITCHBOARD_DIR))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(REPO_ROOT / "bin") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "bin"))

from support.core import Base, sb

SECRET = "synthetic-route-authz-secret-0123456789"


def _auth_header(agent: str, session: str = "ses_0123456789abcdef", secret: str = SECRET) -> str:
    return f"agent={agent};session={session};secret={secret}"


def _load_server_module():
    path = str(REPO_ROOT / "tools" / "in-cluster-switchboard-server")
    loader = importlib.machinery.SourceFileLoader("ics_route_authz_test", path)
    spec = importlib.util.spec_from_loader("ics_route_authz_test", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class TestCloudSwitchboardRouteAuthz(Base):
    def setUp(self):
        super().setUp()
        self.cw = sb.load_module("cloud_worker").bind(vars(sb))
        self.cf = self.cw.cloud_floor
        self.sv = _load_server_module()
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.state_dir = Path(self._td.name)
        (self.state_dir / "cloud").mkdir(parents=True, exist_ok=True)
        (self.state_dir / "held-sends.json").write_text(json.dumps({"secret_held": "PRIVATE_HELD_BODY"}), encoding="utf-8")
        (self.state_dir / "blocked-alert.json").write_text(json.dumps({"alert": "PRIVATE_ALERT_BODY"}), encoding="utf-8")
        self.sv.STATE_DIR = self.state_dir
        self.sv.V1_STATE.clear()
        self.sv.V1_STATE.update({
            "state_dir": self.state_dir,
            "mode": "shadow",
            "pane_outbox": [{"id": 1, "from": "cos", "to": "worker-one", "text": "PRIVATE_OUTBOX_MSG"}],
            "reports": [{"from": "worker-one", "status": "working", "text": "PRIVATE_REPORT_TEXT"}],
            "reminders": [{"id": "rem1", "from": "worker-one", "to": "worker-one", "text": "PRIVATE_REMINDER_TEXT"}],
            "audit": [{"ts": "2026-12-22T00:00:00Z", "route": "/v1/send", "agent": "cos"}],
            "acked": [],
            "pane_commands": [],
            "pane_state": {"worker-one": {"status": "idle"}},
            "pane_state_at": 1000,
            "orders": [],
            "intents": [{"action": "set", "issue": 2589, "text": "intent text", "from": "cos"}],
            "decisions": [{"action": "batch", "title": "decision title", "from": "cos"}],
            "relayed_actions": [{"route": "/v1/send", "agent": "cos"}],
        })
        self.sv.SHADOW_SUMMARY["mode"] = "shadow"
        self.sv.SHADOW_SUMMARY["passes"] = 3
        self.logs: list[dict] = []
        self._log_patch = mock.patch.object(
            self.sv,
            "log_line",
            side_effect=lambda event, **fields: self.logs.append({"event": event, **fields}),
        )
        self._log_patch.start()
        self.addCleanup(self._log_patch.stop)
        self._mode_patch = mock.patch.object(self.sv, "verify_mode_agreement", side_effect=lambda: self.sv.V1_STATE.get("mode", "shadow"))
        self._mode_patch.start()
        self.addCleanup(self._mode_patch.stop)
        self.srv = self.sv.make_http_server(
            sb_mod=sb,
            cf_mod=self.cf,
            expected_secret=SECRET,
            host="127.0.0.1",
            port=0,
        )
        self.port = self.srv.server_address[1]
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(lambda: (self.srv.shutdown(), self.srv.server_close(), self.thread.join(5)))

    def _req(self, method: str, path: str, body: dict | None = None, agent: str | None = None, secret: str = SECRET):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {"Accept": "application/json"}
        if agent is not None:
            headers["X-Switchboard-Auth"] = _auth_header(agent, secret=secret)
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

    def test_single_policy_table_exists_and_unknown_route_refused(self):
        self.assertTrue(hasattr(self.cf, "SWITCHBOARD_V1_ROUTE_POLICY"))
        self.assertTrue(callable(getattr(self.cf, "authorize_switchboard_v1_route", None)))
        # Unknown route refused 404 for every caller kind; unauth refused 401
        self.assertEqual(self._req("GET", "/v1/does-not-exist", agent=None)[0], 401)
        for caller in ("pane-relay", "cos", "worker-one"):
            self.assertEqual(self._req("GET", "/v1/does-not-exist", agent=caller)[0], 404, caller)
            self.assertEqual(self._req("POST", "/v1/does-not-exist", {"x": 1}, agent=caller)[0], 404, caller)

    def test_operator_only_routes_allow_relay_and_cos_and_refuse_agents_without_mutation(self):
        sentinel = "BODY_CONTENT_NEVER_LOG_98765"
        operator_cases = [
            ("GET", "/v1/mode", None),
            ("POST", "/v1/mode", {"mode": "active", "note": sentinel}),
            ("POST", "/v1/cloud-sync", {"records": {"w-agent-spoof": {"note": sentinel}}}),
            ("POST", "/v1/cloud-record", {"worker": "w-agent-spoof", "record": {"note": sentinel}}),
            ("POST", "/v1/pane-state", {"agents": {"worker-one": {"status": "idle"}}, "note": sentinel}),
            ("POST", "/v1/pane-command", {"action": "resume", "agent": "worker-one", "reason": sentinel}),
        ]
        # 1. Unauthenticated -> 401 on every operator route
        for method, path, body in operator_cases:
            st, _ = self._req(method, path, body, agent=None)
            self.assertEqual(st, 401, (method, path))

        # 2. Regular agent -> 403 on every operator route, with ZERO state mutation & safe refusal log
        self.logs.clear()
        for method, path, body in operator_cases:
            st, _ = self._req(method, path, body, agent="worker-one")
            self.assertEqual(st, 403, (method, path))

        # Verify ZERO state mutation from refused agent calls
        self.assertEqual(self.sv.V1_STATE["mode"], "shadow")
        self.assertFalse((self.state_dir / "cloud" / "w-agent-spoof.json").exists())
        self.assertEqual(self.sv.V1_STATE["pane_commands"], [])

        # Verify refusal logs carry caller and route, and NEVER body contents!
        refusal_logs = [e for e in self.logs if e.get("event") == "v1_route_refused"]
        self.assertEqual(len(refusal_logs), len(operator_cases))
        for entry, (method, path, _) in zip(refusal_logs, operator_cases):
            self.assertEqual(entry.get("caller"), "worker-one")
            self.assertEqual(entry.get("route"), path)
            self.assertEqual(entry.get("method"), method)
            self.assertNotIn(sentinel, json.dumps(entry))

        # 3. Relay (pane-relay) and cos (cos, chief-of-staff) -> 200 on every operator route
        for caller in ("pane-relay", "cos", "chief-of-staff"):
            for method, path, body in operator_cases:
                st, _ = self._req(method, path, body, agent=caller)
                self.assertEqual(st, 200, (caller, method, path))

    def test_shadow_status_full_for_relay_and_cos_counts_only_for_agents(self):
        # Relay & cos get full shadow-status
        for caller in ("pane-relay", "cos"):
            st, data = self._req("GET", "/v1/shadow-status", agent=caller)
            self.assertEqual(st, 200, caller)
            self.assertIn("v1_state", data)
            self.assertIn("pane_outbox", data["v1_state"])
            self.assertIn("held_sends_disk", data)

        # Regular agent gets counts ONLY — zero contents!
        st_a, data_a = self._req("GET", "/v1/shadow-status", agent="worker-one")
        self.assertEqual(st_a, 200)
        self.assertIn("mode", data_a)
        self.assertIn("v1_counts", data_a)
        self.assertEqual(data_a["v1_counts"]["pane_outbox_len"], 1)
        self.assertEqual(data_a["v1_counts"]["reports_len"], 1)
        dumped = json.dumps(data_a)
        for secret_content in (
            "PRIVATE_HELD_BODY",
            "PRIVATE_ALERT_BODY",
            "PRIVATE_OUTBOX_MSG",
            "PRIVATE_REPORT_TEXT",
            "PRIVATE_REMINDER_TEXT",
            "worker-one",
            "held_sends_disk",
            "blocked_alert_disk",
            "relayed_actions",
            '"pane_state_agents"',
        ):
            self.assertNotIn(secret_content, dumped)

    def test_every_policy_route_tested_across_all_caller_kinds(self):
        """Every route in SWITCHBOARD_V1_ROUTE_POLICY is enforced for unauth, agent, cos, and relay."""
        route_requests = {
            ("GET", "/v1/mode"): None,
            ("POST", "/v1/mode"): {"mode": "shadow"},
            ("POST", "/v1/cloud-sync"): {"records": {}},
            ("POST", "/v1/cloud-record"): {"worker": "w-matrix", "record": {"worker": "w-matrix"}},
            ("POST", "/v1/pane-state"): {"agents": {}, "at": 1},
            ("POST", "/v1/pane-command"): {"action": "resume", "agent": "worker-one", "reason": "ok"},
            ("GET", "/v1/shadow-status"): None,
            ("GET", "/v1/pane-outbox"): None,
            ("POST", "/v1/pane-ack"): {"ids": []},
            ("POST", "/v1/send"): {"to": "cos", "text": "ping"},
            ("POST", "/v1/report"): {"state": "working", "text": "ok"},
            ("POST", "/v1/remind"): {"when": "5m", "text": "ping"},
            ("POST", "/v1/talk"): {"to": "cos", "text": "hi"},
            ("POST", "/v1/retire"): {"worker": "worker-two", "reason": "done"},
            ("GET", "/v1/intent"): None,
            ("POST", "/v1/intent"): {"action": "list"},
            ("GET", "/v1/decisions"): None,
            ("POST", "/v1/decisions"): {"action": "list"},
            ("POST", "/v1/orders"): {"action": "list"},
            ("POST", "/v1/artifact"): {"name": "a.txt", "data_b64": "aGk="},
            ("POST", "/v1/waiting-on/event"): {"kind": "issue-closed", "target": "issue:acme/api#1"},
            ("GET", "/v1/floor/sessions"): None,
            ("GET", "/v1/floor/sessions/<id>/findings"): None,
            ("GET", "/v1/floor/sessions/<id>/console"): None,
        }
        # Every route in the single table is covered
        self.assertEqual(set(route_requests.keys()), set(self.cf.SWITCHBOARD_V1_ROUTE_POLICY.keys()))
        # Wrong method on a known route -> 405 before handler
        self.assertEqual(self._req("POST", "/v1/shadow-status", {}, agent="pane-relay")[0], 405)
        self.assertEqual(self._req("GET", "/v1/cloud-sync", None, agent="pane-relay")[0], 405)
        self.assertEqual(self._req("POST", "/v1/floor/sessions", {}, agent="pane-relay")[0], 405)

        with mock.patch.object(self.sv, "floor_proxy", return_value=(200, {"sessions": []})), \
                mock.patch.object(self.sv, "waiting_on_event", return_value=(200, {"matched": 0})):
            for (method, canonical), allowed_kinds in self.cf.SWITCHBOARD_V1_ROUTE_POLICY.items():
                path = canonical.replace("<id>", "ses_example1")
                body = route_requests[(method, canonical)]
                # Unauthenticated -> 401
                self.assertEqual(self._req(method, path, body, agent=None)[0], 401, (method, path))
                # Authenticated caller kinds
                for caller, kind in (("pane-relay", "relay"), ("cos", "cos"), ("worker-one", "agent")):
                    st, _ = self._req(method, path, body, agent=caller)
                    if kind in allowed_kinds:
                        self.assertNotIn(st, (401, 403, 404, 405), (caller, method, path, st))
                    else:
                        self.assertEqual(st, 403, (caller, method, path, st))

    def test_agents_keep_send_report_remind_own_outbox_ack_and_reads(self):
        self.assertEqual(self._req("POST", "/v1/send", {"to": "cos", "text": "hello"}, agent="worker-one")[0], 200)
        self.assertEqual(self._req("POST", "/v1/report", {"state": "working", "text": "progress"}, agent="worker-one")[0], 200)
        self.assertEqual(self._req("POST", "/v1/remind", {"when": "10m", "text": "check"}, agent="worker-one")[0], 200)
        st_out, out = self._req("GET", "/v1/pane-outbox", agent="worker-one")
        self.assertEqual(st_out, 200)
        self.assertTrue(all(m.get("to") == "worker-one" for m in out["messages"]))
        self.assertEqual(self._req("POST", "/v1/pane-ack", {"ids": [1]}, agent="worker-one")[0], 200)
        self.assertEqual(self._req("GET", "/v1/intent", agent="worker-one")[0], 200)
        self.assertEqual(self._req("GET", "/v1/decisions", agent="worker-one")[0], 200)
        self.assertEqual(self._req("POST", "/v1/orders", {"action": "list"}, agent="worker-one")[0], 200)
        self.assertEqual(self._req("POST", "/v1/talk", {"to": "cos", "text": "hi"}, agent="worker-one")[0], 200)

    def test_full_normal_laptop_daemon_pass_over_real_http(self):
        """Full normal laptop daemon (pane-relay) pass against the real server succeeds end-to-end."""
        auth_file = self.state_dir / "switchboard-relay.auth"
        auth_file.write_text(_auth_header("pane-relay") + "\n", encoding="utf-8")
        os.chmod(auth_file, 0o600)
        laptop_state = self.state_dir / "laptop-state"
        (laptop_state / "cloud").mkdir(parents=True, exist_ok=True)
        (laptop_state / "cloud" / "w-daemon-1.json").write_text(
            json.dumps({"worker": "w-daemon-1", "backend": "floor"}) + "\n", encoding="utf-8"
        )
        env = {
            "CW_SWITCHBOARD_URL": f"http://127.0.0.1:{self.port}",
            "CW_SWITCHBOARD_AUTH_FILE": str(auth_file),
            "CW_SWITCHBOARD_AUTHORITY": "cluster",
        }
        # 1. Laptop daemon fetches cluster mode
        self.assertEqual(self.cf.fetch_cluster_mode(env=env), "shadow")
        # 2. Laptop daemon syncs cloud records to cluster (both shadow full sync and cluster mirror_only)
        shadow_env = dict(env, CW_SWITCHBOARD_AUTHORITY="shadow")
        sync_ans = self.cf.sync_cloud_records_to_cluster(laptop_state, env=shadow_env)
        self.assertEqual(sync_ans["synced"], 1)
        mirror_ans = self.cf.sync_cloud_records_to_cluster(laptop_state, env=env)
        self.assertEqual(mirror_ans["synced"], 0)
        # 3. Laptop CLI upserts and deletes a single cloud record
        self.assertEqual(self.cf.call_switchboard_v1("/v1/cloud-record", {"worker": "w-daemon-2", "record": {"worker": "w-daemon-2"}}, env=env), {"recorded": True})
        self.assertEqual(self.cf.call_switchboard_v1("/v1/cloud-record", {"worker": "w-daemon-2", "delete": True, "reason": "done"}, env=env), {"deleted": True})
        # 4. Laptop daemon pushes pane state
        ps_ans = self.cf.push_pane_state({"cos": {"status": "idle"}}, env=env, now=2000)
        self.assertIsInstance(ps_ans, list)
        self.assertEqual(self.sv.V1_STATE["pane_state"], {"cos": {"status": "idle"}})
        # 5. Send canary + laptop daemon drains pane-outbox & acks
        self.assertEqual(self.cf.call_switchboard_v1("/v1/send", {"to": "pane-relay", "text": "canary:ping", "canary": True}, env=env), {"queued": "pane"})
        drain_ans = self.cf.drain_pane_outbox(mock.Mock(), env=env)
        self.assertIn("canary:ping", drain_ans.get("canaries") or [])
        self.assertGreaterEqual(drain_ans["acked"], 1)
        # 6. Full shadow-status for relay
        st, shadow = self._req("GET", "/v1/shadow-status", agent="pane-relay")
        self.assertEqual(st, 200)
        self.assertIn("v1_state", shadow)
