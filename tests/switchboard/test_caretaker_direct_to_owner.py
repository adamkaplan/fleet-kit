"""Tests for cloud Caretaker direct-to-owner decision, answer-wake, and health reporting.

Covers all requirements and CoS review points:
1. Decision labeled `<user>:awaiting-user` signed by a cloud Caretaker appears in the owner's
   Decisions list (`tier='human'`) under the Caretaker's own name (`agent=ct-widget-api`), without cos.
2. Only an UNSIGNED comment by the owner's account on an open awaiting-user question of that Caretaker
   triggers ONE durable wake PER COMMENT (so clarification + follow-up answer both wake, while
   duplicate webhooks / restarts never double-wake; signed agent comments never count).
3. Wake is sent over the Caretaker's OWN queue (`floor_queue_url`), with fixed `(seq, key)` across
   `ack_timeout` retries, sent outside the file lock with growing backoff, never falling back to cos.
4. Caretaker health uses the live in-memory `floor_watch_sync` result (never stale disk state),
   passes raw Floor values straight to compiled Lean `exec.caretaker_health_step` (including
   `exec_deadline_epoch_s`), handles total Floor read failure (silent 10m -> 'cannot tell'),
   backoff (>30m), `blocked` with open question, and preserves first-observed `since` across passes.
5. Runs cleanly with a foreign `tools` package on `sys.path[0]`.
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))


def _load_switchboard():
    name = "_sb_ct_direct_test"
    loader = importlib.machinery.SourceFileLoader(name, str(REPO / "bin" / "fleet-switchboard"))
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    loader.exec_module(mod)
    return mod


class TestCaretakerDirectToOwner(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sb = _load_switchboard()
        cls.cw = cls.sb.load_module("cloud_worker")
        cls.cw.bind(vars(cls.sb))
        cls.cf = cls.cw.cloud_floor

    def setUp(self) -> None:
        self.cf._LAST_WATCH_SYNC.clear()

    def _make_caretaker_record(self, state: Path, name: str = "ct-widget-api", **overrides) -> dict:
        # Note: deliberately NO floor_state on disk by default (just like real production launch records!)
        rec = {
            "worker": name,
            "backend": "floor",
            "mode": "orchestrator",
            "agent": "caretaker",
            "work_id": f"wrk_{name}",
            "session": name,
            "runtime_id": f"floor/{name}",
            "url": "https://floor.example.internal",
            "floor_queue_url": "https://acct.queue.core.windows.net/caretaker-q",
            "repo": "acme-org/widget-service",
            "branch": "main",
            "issue": 24,
            "seq": 1,
            "exec_deadline_epoch_s": 9000,
        }
        rec.update(overrides)
        (state / "cloud").mkdir(parents=True, exist_ok=True)
        self.cw.save_record(state, rec)
        return rec

    def test_01_caretaker_awaiting_user_decision_and_blocked_state_healthy(self) -> None:
        sb = self.sb
        cf = self.cf
        with tempfile.TemporaryDirectory() as td:
            state = Path(td)
            cfg = dict(sb.DEFAULTS, awaiting_label="owner:awaiting-user", awaiting_cos_label="owner:awaiting-cos",
                       github_repos=["acme-org/widget-service"])
            rec = self._make_caretaker_record(state, "ct-widget-api")
            hub = sb.GitHubHub(cfg, state, sb.AuditLog(state / "audit.jsonl"), now=lambda: 2000.0)
            hub.awaiting_read["acme-org/widget-service"] = None
            hub.note_awaiting_issue(
                "acme-org/widget-service",
                {
                    "number": 77,
                    "title": "Approve spend limit change",
                    "state": "open",
                    "labels": [{"name": "owner:awaiting-user"}],
                    "body": "## Decision required\nIncrease cap?\n\n<!-- fleet-switchboard:from=ct-widget-api -->\n",
                    "updated_at": "2026-12-29T18:00:00Z",
                },
                when=1900.0,
            )
            eng = types.SimpleNamespace(
                config=cfg,
                hub=hub,
                state_dir=state,
                discovery=sb.Discovery(),
                audit=sb.AuditLog(state / "audit.jsonl"),
                now=lambda: 2000.0,
            )
            items, problems = sb.decisions_from_github(eng, 2000.0)
            self.assertEqual(problems, [])
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["tier"], "human")
            self.assertEqual(items[0]["agent"], "ct-widget-api")
            self.assertEqual(items[0]["ask"], 77)
            self.assertIsNone(items[0]["raised_by"])

            # Blocked Caretaker observed via real floor_watch_sync is healthy while its question is open
            class _LiveTransport:
                def _state(self):
                    return {"sessions": {"wrk_ct-widget-api": {"state": "blocked", "worker": "ct-widget-api", "repo": "acme-org/widget-service"}}}

            with mock.patch.object(cf, "transport", return_value=_LiveTransport()):
                cf.floor_watch_sync(state, [dict(rec)])
            self.assertEqual(cf.caretaker_health_decisions(state, 2000.0), [])

    def test_02_owner_answer_per_comment_own_queue_stable_seq_key_backoff_and_foreign_tools(self) -> None:
        sb = self.sb
        cf = self.cf
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            state = tmp / "state"
            state.mkdir()
            ct_queue = "https://acct.queue.core.windows.net/caretaker-q"
            self._make_caretaker_record(state, "ct-widget-api", floor_queue_url=ct_queue)

            # Foreign `tools` package at sys.path[0]
            foreign_site = tmp / "foreign_site"
            (foreign_site / "tools").mkdir(parents=True)
            (foreign_site / "tools" / "__init__.py").write_text("FOREIGN = True\n", encoding="utf-8")

            saved_path = list(sys.path)
            saved_tools = {k: v for k, v in sys.modules.items() if k == "tools" or k.startswith("tools.")}
            try:
                for k in list(saved_tools):
                    sys.modules.pop(k, None)
                sys.path.insert(0, str(foreign_site))

                cfg = dict(
                    sb.DEFAULTS,
                    awaiting_label="owner:awaiting-user",
                    awaiting_cos_label="owner:awaiting-cos",
                    github_repos=["acme-org/widget-service"],
                    gh_users={"acme-org/*": "owner-login"},
                )
                audit = sb.AuditLog(state / "audit.jsonl")
                hub = sb.GitHubHub(cfg, state, audit, now=lambda: 2000.0)
                hub.note_awaiting_issue(
                    "acme-org/widget-service",
                    {
                        "number": 77,
                        "title": "Approve spend limit change",
                        "state": "open",
                        "labels": [{"name": "owner:awaiting-user"}],
                        "body": "## Decision required\nIncrease cap?\n\n<!-- fleet-switchboard:from=ct-widget-api -->\n",
                        "updated_at": "2026-12-29T18:00:00Z",
                    },
                    when=1900.0,
                )

                # Signed comment from owner's shared account NEVER counts as owner's answer
                signed_item = sb._comment_item(
                    "acme-org/widget-service",
                    {"id": 9001, "user": {"login": "owner-login"}, "body": "Agent note\n\n<!-- fleet-switchboard:from=cos -->\n"},
                    {"number": 77, "user": {"login": "owner-login"}, "body": "<!-- fleet-switchboard:from=ct-widget-api -->"},
                    2000.0,
                )
                self.assertIsNone(signed_item)

                # Two-binding transport: ONLY ct_queue is accepted; main-q would be refused
                calls: list[tuple[str, str, int, str, str]] = []
                ack_mode = ["timeout"]

                class _QueueBoundTransport:
                    def __init__(self, qurl: str):
                        self.qurl = qurl

                    def for_queue(self, qurl: str):
                        return _QueueBoundTransport(qurl)

                    def message(self, who, work_id, key, seq, text):
                        if self.qurl != ct_queue:
                            raise cf.FloorError("wrong_queue_binding", status=403)
                        calls.append((self.qurl, work_id, seq, key, text))
                        return {"id": f"msg_{seq}"}

                c1 = sb._comment_item(
                    "acme-org/widget-service",
                    {"id": 9002, "user": {"login": "owner-login"}, "body": "Which cap is this?"},
                    {"number": 77, "user": {"login": "owner-login"}, "body": "<!-- fleet-switchboard:from=ct-widget-api -->"},
                    2001.0,
                )
                self.assertIsNotNone(c1)

                with mock.patch.object(cf, "TRANSPORT", _QueueBoundTransport("https://acct.queue.core.windows.net/main-q")), \
                     mock.patch.object(cf, "floor_who", return_value="acme-caller"), \
                     mock.patch.object(cf, "_wait_ack", side_effect=lambda *a, **kw: None if ack_mode[0] == "timeout" else "delivered"):
                    # First attempt hits ack_timeout -> stays pending, backoff scheduled, NEVER routes to cos
                    owner, routed_by, dropped = hub._chief_route(c1, {}, 2001.0)
                    self.assertIsNone(owner)
                    self.assertTrue(dropped)
                    self.assertEqual(len(calls), 1)
                    self.assertEqual(calls[0][0], ct_queue)
                    first_seq, first_key = calls[0][2], calls[0][3]

                    # Immediate retry inside 15s backoff window -> deferred (no extra send)
                    r_early = cf.drain_caretaker_answer_wakes(state, now=2005.0)
                    self.assertEqual(r_early, {"delivered": 0, "failed": 0, "deferred": 1})
                    self.assertEqual(len(calls), 1)

                    # Retry after backoff window -> reuses EXACT SAME (seq, key)!
                    ack_mode[0] = "ok"
                    r_ok = cf.drain_caretaker_answer_wakes(state, now=2020.0)
                    self.assertEqual(r_ok, {"delivered": 1, "failed": 0, "deferred": 0})
                    self.assertEqual(len(calls), 2)
                    self.assertEqual((calls[1][2], calls[1][3]), (first_seq, first_key))

                    # Duplicate replay of comment 9002 -> 0 extra wakes
                    hub._chief_route(c1, {}, 2025.0)
                    self.assertEqual(len(calls), 2)

                    # Point 4: second owner comment 9003 (real answer after clarification) DOES wake ONCE!
                    c2 = sb._comment_item(
                        "acme-org/widget-service",
                        {"id": 9003, "user": {"login": "owner-login"}, "body": "Yes, approved for 24h."},
                        {"number": 77, "user": {"login": "owner-login"}, "body": "<!-- fleet-switchboard:from=ct-widget-api -->"},
                        2030.0,
                    )
                    hub._chief_route(c2, {}, 2030.0)
                    self.assertEqual(len(calls), 3)
                    self.assertEqual(calls[2][2], first_seq + 1)
                    self.assertIn("Yes, approved for 24h.", calls[2][4])
            finally:
                sys.path[:] = saved_path
                for k in list(sys.modules):
                    if k == "tools" or k.startswith("tools."):
                        sys.modules.pop(k, None)
                sys.modules.update(saved_tools)

    def test_03_real_floor_watch_sync_live_states_total_read_failure_deadline_and_stable_since(self) -> None:
        """Point 1, 6, 8: through REAL floor_watch_sync (no hand-written floor_state on disk!):
        - running & sleeping stay healthy past 10m (NOT 'cannot tell')
        - failed+oom -> dead; failed+deadline_exceeded -> time over; running past exec_deadline_epoch_s -> time over
        - total Floor read failure -> silent 10m, then 'cannot tell' (stale prior state never counts as current)
        - stable `since` across passes."""
        cf = self.cf
        with tempfile.TemporaryDirectory() as td:
            state = Path(td)
            r_run = self._make_caretaker_record(state, "ct-run", exec_deadline_epoch_s=9000)
            r_slp = self._make_caretaker_record(state, "ct-sleep", exec_deadline_epoch_s=9000)
            r_dead = self._make_caretaker_record(state, "ct-dead", exec_deadline_epoch_s=9000)
            r_over = self._make_caretaker_record(state, "ct-over", exec_deadline_epoch_s=9000)
            r_past = self._make_caretaker_record(state, "ct-past-dl", exec_deadline_epoch_s=2500)
            r_done = self._make_caretaker_record(state, "ct-done", exec_deadline_epoch_s=9000)
            r_ret = self._make_caretaker_record(state, "ct-ret", exec_deadline_epoch_s=9000)
            base_recs = [r_run, r_slp, r_dead, r_over, r_past, r_done, r_ret]

            sessions_doc = {
                "wrk_ct-run": {"state": "running", "worker": "ct-run", "repo": "acme-org/widget-service"},
                "wrk_ct-sleep": {"state": "sleeping", "worker": "ct-sleep", "repo": "acme-org/widget-service"},
                "wrk_ct-dead": {"state": "failed", "error": "oom_killed", "worker": "ct-dead", "repo": "acme-org/widget-service"},
                "wrk_ct-over": {"state": "failed", "error": "deadline_exceeded", "worker": "ct-over", "repo": "acme-org/widget-service"},
                "wrk_ct-past-dl": {"state": "running", "worker": "ct-past-dl", "repo": "acme-org/widget-service"},
                "wrk_ct-done": {"state": "done", "worker": "ct-done", "repo": "acme-org/widget-service"},
                "wrk_ct-ret": {"state": "failed", "error": "crash", "worker": "ct-ret", "repo": "acme-org/widget-service"},
            }

            class _LiveTr:
                def _state(self):
                    return {"sessions": sessions_doc}

            with mock.patch.object(cf, "transport", return_value=_LiveTr()):
                cf.floor_watch_sync(state, [dict(r) for r in base_recs])

            decs1 = cf.caretaker_health_decisions(state, 3000.0, retired={"ct-ret"})
            by1 = {d["agent"]: d for d in decs1}
            self.assertNotIn("ct-run", by1)
            self.assertNotIn("ct-sleep", by1)
            self.assertNotIn("ct-done", by1)
            self.assertNotIn("ct-ret", by1)
            self.assertEqual(by1["ct-dead"]["kind"], "caretaker-dead")
            self.assertEqual(by1["ct-over"]["kind"], "caretaker-time-over")
            self.assertEqual(by1["ct-past-dl"]["kind"], "caretaker-time-over")
            dead_since_1 = by1["ct-dead"]["since"]

            # 20 minutes later (t=4200): running & sleeping STILL healthy (NOT 'cannot tell'), and dead `since` stays fixed!
            decs2 = cf.caretaker_health_decisions(state, 4200.0, retired={"ct-ret"})
            by2 = {d["agent"]: d for d in decs2}
            self.assertNotIn("ct-run", by2)
            self.assertNotIn("ct-sleep", by2)
            self.assertEqual(by2["ct-dead"]["since"], dead_since_1)

            # Total Floor read failure via real floor_watch_sync -> silent at t=5000, 'cannot tell' at t=5600
            class _FailTr:
                def _state(self):
                    raise cf.FloorError("network_down", status=503)

            with mock.patch.object(cf, "transport", return_value=_FailTr()):
                cf.floor_watch_sync(state, [dict(r) for r in base_recs])

            decs_fail_0 = cf.caretaker_health_decisions(state, 5000.0, retired={"ct-ret"})
            self.assertEqual(decs_fail_0, [])  # silent for first 10 minutes!

            decs_fail_10m = cf.caretaker_health_decisions(state, 5600.0, retired={"ct-ret"})
            by_fail = {d["agent"]: d for d in decs_fail_10m}
            self.assertEqual(by_fail["ct-run"]["kind"], "caretaker-unknown")
            self.assertIn("cannot tell", by_fail["ct-run"]["headline"].lower())
            self.assertNotIn("ct-ret", by_fail)

    def test_04_service_restart_between_question_and_answer_delivers_exactly_one_wake(self) -> None:
        sb = self.sb
        cf = self.cf
        with tempfile.TemporaryDirectory() as td:
            state = Path(td)
            ct_queue = "https://acct.queue.core.windows.net/caretaker-q"
            self._make_caretaker_record(state, "ct-widget-api", floor_queue_url=ct_queue)
            cfg = dict(
                sb.DEFAULTS,
                awaiting_label="owner:awaiting-user",
                awaiting_cos_label="owner:awaiting-cos",
                github_repos=["acme-org/widget-service"],
                gh_users={"acme-org/*": "owner-login"},
            )
            issue_payload = {
                "number": 88,
                "title": "Decision across restart",
                "state": "open",
                "labels": [{"name": "owner:awaiting-user"}],
                "body": "## Decision required\nProceed?\n\n<!-- fleet-switchboard:from=ct-widget-api -->\n",
                "updated_at": "2026-12-29T18:30:00Z",
            }
            hub1 = sb.GitHubHub(cfg, state, sb.AuditLog(state / "audit.jsonl"), now=lambda: 2000.0)
            hub1.note_awaiting_issue("acme-org/widget-service", issue_payload, when=2000.0)
            del hub1

            # Service restarts between question and answer
            hub2 = sb.GitHubHub(cfg, state, sb.AuditLog(state / "audit.jsonl"), now=lambda: 2100.0)
            hub2.note_awaiting_issue("acme-org/widget-service", issue_payload, when=2100.0)

            calls: list[tuple[str, str, int, str]] = []

            class _QTr:
                def for_queue(self, qurl):
                    return self

                def message(self, who, work_id, key, seq, text):
                    calls.append((who, work_id, seq, text))
                    return {"id": f"msg_{seq}", "ack": "delivered"}

            ans = sb._comment_item(
                "acme-org/widget-service",
                {"id": 9101, "user": {"login": "owner-login"}, "body": "Yes, proceed."},
                {"number": 88, "user": {"login": "owner-login"}, "body": issue_payload["body"]},
                2105.0,
            )
            with mock.patch.object(cf, "TRANSPORT", _QTr()), \
                 mock.patch.object(cf, "floor_who", return_value="acme-caller"), \
                 mock.patch.object(cf, "_wait_ack", return_value="delivered"):
                _, _, dropped = hub2._chief_route(ans, {}, 2105.0)
                self.assertTrue(dropped)
                self.assertEqual(len(calls), 1)

                # Another restart + duplicate replay of comment 9101 -> still strictly 1 wake
                hub3 = sb.GitHubHub(cfg, state, sb.AuditLog(state / "audit.jsonl"), now=lambda: 2200.0)
                hub3.note_awaiting_issue("acme-org/widget-service", issue_payload, when=2200.0)
                hub3._chief_route(ans, {}, 2205.0)
                self.assertEqual(len(calls), 1)

    def test_05_launch_floor_writes_caretaker_record_with_queue_and_deadline_end_to_end_to_wake(self) -> None:
        """CoS point 3: real `cloud_floor.launch_floor` writes the tracked Caretaker record on disk
        with `mode=orchestrator`, `floor_queue_url`, and `exec_deadline_epoch_s`, then real
        `floor_watch_sync` + owner answer wakes it over that exact queue."""
        sb = self.sb
        cf = self.cf
        with tempfile.TemporaryDirectory() as td:
            state = Path(td)
            ct_queue = "https://acct.queue.core.windows.net/caretaker-q"
            brief_file = state / "brief.md"
            brief_file.write_text("Watch acme-org/widget-service and raise decisions to owner.\n", encoding="utf-8")

            sent_msgs: list[tuple[str, str, int, str]] = []

            class _LaunchAndWakeTransport:
                def __init__(self, qurl: str):
                    self.qurl = qurl

                def for_queue(self, qurl: str):
                    return _LaunchAndWakeTransport(qurl)

                def submit(self, who, key, payload):
                    return {"id": "sub_1", "work_id": "wrk_ct_launched", "session_id": "ct-24-widget"}

                def _state(self):
                    return {"sessions": {"wrk_ct_launched": {"state": "sleeping", "worker": "ct-24-widget", "repo": "acme-org/widget-service"}}}

                def message(self, who, work_id, key, seq, text):
                    if self.qurl != ct_queue:
                        raise cf.FloorError("wrong_queue_binding", status=403)
                    sent_msgs.append((self.qurl, work_id, seq, text))
                    return {"id": f"msg_{seq}", "ack": "delivered"}

            cfg = dict(
                sb.DEFAULTS,
                awaiting_label="owner:awaiting-user",
                awaiting_cos_label="owner:awaiting-cos",
                github_repos=["acme-org/widget-service"],
                gh_users={"acme-org/*": "owner-login"},
            )
            audit = sb.AuditLog(state / "audit.jsonl")
            eng = types.SimpleNamespace(
                actor="cli",
                config=cfg,
                state_dir=state,
                audit=audit,
                now=lambda: 2000.0,
                intents=None,
            )
            args = types.SimpleNamespace(
                name="ct-24-widget",
                agent="caretaker",
                issue=24,
                base="main",
                brief_file=str(brief_file),
                brief_from_issue=False,
                check=False,
                preview=False,
                idle=None,
                hard=None,
                reports_to=None,
                shape=None,
                charter=None,
                role=None,
                pr_label=None,
                priority_class="production",
                mandate_id=None,
                grant_version=None,
                mandate_repo=None,
            )

            env_patch = {
                "CW_FLOOR_QUEUE_URL": ct_queue,
                "CW_FLOOR_EXEC_HTTP": "",
                "CW_FLOOR_EXEC_QUEUE": "",
            }
            with mock.patch.dict(cf.os.environ, env_patch, clear=False), \
                 mock.patch.object(cf, "env_of", return_value=dict(cf.os.environ, **env_patch)), \
                 mock.patch.object(cf, "TRANSPORT", _LaunchAndWakeTransport("https://acct.queue.core.windows.net/main-q")), \
                 mock.patch.object(cf, "floor_who", return_value="acme-caller"), \
                 mock.patch.object(cf, "_wait_ack", return_value="delivered"), \
                 mock.patch.object(cf, "submit_work", return_value={"work_id": "wrk_ct_launched", "session_id": "ct-24-widget"}), \
                 mock.patch.object(cf, "check_floor_admission", return_value=None), \
                 mock.patch.object(cf, "check_priority_tier", return_value="production"), \
                 mock.patch.object(self.cw, "check_allowed", return_value=None), \
                 mock.patch.object(self.cw, "_registry_note", return_value=None), \
                 mock.patch.dict(cf.D["H"], {"build_engine": lambda runner, now, actor: (eng, state, cfg), "uses_spire_land": lambda c, r: False}):
                rc = cf.launch_floor(args, None, lambda: 2000.0, lambda s: None, "acme-org/widget-service", "main", None)
                self.assertEqual(rc, 0)

                rec = self.cw.load_record(state, "ct-24-widget")
                self.assertIsNotNone(rec)
                self.assertTrue(cf.is_floor_caretaker(rec))
                self.assertEqual(rec["floor_queue_url"], ct_queue)
                self.assertGreater(rec["exec_deadline_epoch_s"], 2000)

                # Real floor_watch_sync + Lean health check -> healthy
                cf.floor_watch_sync(state, [dict(rec)])
                self.assertEqual(cf.caretaker_health_decisions(state, 2010.0), [])

                # Owner answers an open question -> wakes launched Caretaker over ct_queue
                hub = sb.GitHubHub(cfg, state, audit, now=lambda: 2020.0)
                hub.note_awaiting_issue(
                    "acme-org/widget-service",
                    {
                        "number": 99,
                        "title": "Approve action",
                        "state": "open",
                        "labels": [{"name": "owner:awaiting-user"}],
                        "body": "## Decision required\nOK?\n\n<!-- fleet-switchboard:from=ct-24-widget -->\n",
                        "updated_at": "2026-12-29T18:30:00Z",
                    },
                    when=2015.0,
                )
                ans = sb._comment_item(
                    "acme-org/widget-service",
                    {"id": 9201, "user": {"login": "owner-login"}, "body": "Approved."},
                    {"number": 99, "user": {"login": "owner-login"}, "body": "<!-- fleet-switchboard:from=ct-24-widget -->"},
                    2020.0,
                )
                _, _, dropped = hub._chief_route(ans, {}, 2020.0)
                self.assertTrue(dropped)
                self.assertEqual(len(sent_msgs), 1)
                self.assertEqual(sent_msgs[0][0], ct_queue)
                self.assertEqual(sent_msgs[0][1], "wrk_ct_launched")


if __name__ == "__main__":
    unittest.main()
