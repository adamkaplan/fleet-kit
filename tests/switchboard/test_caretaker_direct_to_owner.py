"""Tests for cloud Caretaker direct-to-owner decision, answer-wake, and health reporting.

Covers all 6 requirements:
1. A decision labeled `<user>:awaiting-user` signed by a cloud Caretaker appears in the owner's
   Decisions list (`tier='human'`) under the Caretaker's own name (`agent=ct-widget-api`), without cos.
2. Only an UNSIGNED comment by the owner's account on an open awaiting-user question of that Caretaker
   triggers ONE durable wake via Floor `op=message` (signed agent comments never count; once per question
   even across daemon restarts; failed sends stay pending and retry visibly; never falls back to cos).
3. Dead vs time-over vs done/retired vs unreadable Caretaker states are decided by compiled Lean
   `exec.caretaker_health_step` and surfaced directly (`tier='human'`) with distinct messages.
4. Runs cleanly with a foreign `tools` package on `sys.path[0]`.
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

    def _make_caretaker_record(self, state: Path, name: str = "ct-widget-api", **overrides) -> dict:
        rec = {
            "worker": name,
            "backend": "floor",
            "mode": "orchestrator",
            "agent": "caretaker",
            "work_id": f"wrk_{name}",
            "session": name,
            "runtime_id": f"floor/{name}",
            "url": "https://floor.example.internal",
            "repo": "acme-org/widget-service",
            "branch": "main",
            "issue": 24,
            "seq": 1,
            "floor_state": "sleeping",
            "floor_error": "",
        }
        rec.update(overrides)
        (state / "cloud").mkdir(parents=True, exist_ok=True)
        (state / "cloud" / f"{name}.json").write_text(json.dumps(rec), encoding="utf-8")
        return rec

    def test_01_caretaker_awaiting_user_decision_appears_under_own_name_without_cos(self) -> None:
        sb = self.sb
        with tempfile.TemporaryDirectory() as td:
            state = Path(td)
            cfg = dict(sb.DEFAULTS, awaiting_label="owner:awaiting-user", awaiting_cos_label="owner:awaiting-cos",
                       github_watch=["acme-org/widget-service"])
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
                discovery=sb.Discovery(),  # empty local discovery (no herdr, no cos!)
                audit=sb.AuditLog(state / "audit.jsonl"),
                now=lambda: 2000.0,
            )
            items, problems = sb.decisions_from_github(eng, 2000.0)
            self.assertEqual(problems, [])
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["tier"], "human")
            self.assertEqual(items[0]["agent"], "ct-widget-api")
            self.assertEqual(items[0]["ask"], 77)
            self.assertIsNone(items[0]["raised_by"])  # non-batch: raised_by stays None

    def test_02_owner_unsigned_answer_wakes_caretaker_once_retries_on_failure_and_ignores_signed_comments(self) -> None:
        sb = self.sb
        cf = self.cf
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            state = tmp / "state"
            state.mkdir()
            self._make_caretaker_record(state, "ct-widget-api", floor_state="sleeping")

            # Install a foreign `tools` package at sys.path[0] (reproducing Mac Python 3.13)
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
                    github_watch=["acme-org/widget-service"],
                    gh_users={"acme-org/widget-service": "owner-login"},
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

                # 1) Signed comment from owner's shared GitHub account MUST be ignored by _comment_item
                signed_item = sb._comment_item(
                    "acme-org/widget-service",
                    {
                        "id": 9001,
                        "user": {"login": "owner-login"},
                        "body": "Agent note\n\n<!-- fleet-switchboard:from=cos -->\n",
                    },
                    {"number": 77, "user": {"login": "owner-login"}, "body": "<!-- fleet-switchboard:from=ct-widget-api -->"},
                    2000.0,
                )
                self.assertIsNone(signed_item)

                # 2) Unsigned comment by owner on open awaiting-user question:
                # First delivery fails (503) -> stays pending, NEVER routes to cos!
                calls: list[tuple[str, str, int, str]] = []
                fail_first = [True]

                class _FakeTransport:
                    def message(self, who, work_id, key, seq, text):
                        calls.append((who, work_id, seq, text))
                        if fail_first[0]:
                            raise cf.FloorError("simulated 503", status=503)
                        return {"id": f"msg_{seq}", "ack": "delivered"}

                unsigned_item = sb._comment_item(
                    "acme-org/widget-service",
                    {
                        "id": 9002,
                        "user": {"login": "owner-login"},
                        "body": "Yes, approved for 24h.",
                    },
                    {"number": 77, "user": {"login": "owner-login"}, "body": "<!-- fleet-switchboard:from=ct-widget-api -->"},
                    2001.0,
                )
                self.assertIsNotNone(unsigned_item)

                with mock.patch.object(cf, "transport", return_value=_FakeTransport()), \
                     mock.patch.object(cf, "floor_who", return_value="acme-caller"), \
                     mock.patch.object(cf, "_wait_ack", return_value="delivered"):
                    owner, routed_by, dropped = hub._chief_route(unsigned_item, {}, 2001.0)
                    self.assertIsNone(owner)
                    self.assertIsNone(routed_by)
                    self.assertTrue(dropped)  # handled directly, never falls back to cos
                    self.assertEqual(len(calls), 1)

                    # Pending file MUST still hold the failed wake for retry across restart
                    wdoc = json.loads((state / cf.CARETAKER_ANSWER_WAKES_FILE).read_text(encoding="utf-8"))
                    self.assertEqual(len(wdoc["pending"]), 1)
                    self.assertEqual(len(wdoc["sent"]), 0)

                    # 3) Simulated daemon restart: Floor recovers -> drain delivers EXACTLY ONCE
                    fail_first[0] = False
                    res = cf.drain_caretaker_answer_wakes(state, now=2010.0)
                    self.assertEqual(res, {"delivered": 1, "failed": 0})
                    self.assertEqual(len(calls), 2)
                    self.assertEqual(calls[-1][1], "wrk_ct-widget-api")
                    self.assertIn("Yes, approved for 24h.", calls[-1][3])

                    wdoc2 = json.loads((state / cf.CARETAKER_ANSWER_WAKES_FILE).read_text(encoding="utf-8"))
                    self.assertEqual(len(wdoc2["pending"]), 0)
                    self.assertEqual(len(wdoc2["sent"]), 1)

                    # 4) Second owner comment on the SAME open question -> strictly once per question (no 2nd wake)
                    second_item = sb._comment_item(
                        "acme-org/widget-service",
                        {
                            "id": 9003,
                            "user": {"login": "owner-login"},
                            "body": "Second follow-up comment.",
                        },
                        {"number": 77, "user": {"login": "owner-login"}, "body": "<!-- fleet-switchboard:from=ct-widget-api -->"},
                        2020.0,
                    )
                    hub._chief_route(second_item, {}, 2020.0)
                    self.assertEqual(len(calls), 2)
            finally:
                sys.path[:] = saved_path
                for k in list(sys.modules):
                    if k == "tools" or k.startswith("tools."):
                        sys.modules.pop(k, None)
                sys.modules.update(saved_tools)

    def test_03_caretaker_health_decisions_use_lean_rule_and_separate_dead_time_over_done_retired_unreadable(self) -> None:
        cf = self.cf
        with tempfile.TemporaryDirectory() as td:
            state = Path(td)
            self._make_caretaker_record(state, "ct-active", floor_state="sleeping")
            self._make_caretaker_record(state, "ct-done", floor_state="done")
            self._make_caretaker_record(state, "ct-retired-dead", floor_state="failed", floor_error="crash")
            self._make_caretaker_record(state, "ct-dead", floor_state="failed", floor_error="oom_killed")
            self._make_caretaker_record(state, "ct-time-over", floor_state="expired", floor_error="grant_expired_24h")
            self._make_caretaker_record(state, "ct-unreadable", floor_state="unknown", floor_error="")

            decs = cf.caretaker_health_decisions(state, 3000.0, retired={"ct-retired-dead"})
            by_agent = {d["agent"]: d for d in decs}

            # active, done, and retired on order -> NO alarm
            self.assertNotIn("ct-active", by_agent)
            self.assertNotIn("ct-done", by_agent)
            self.assertNotIn("ct-retired-dead", by_agent)

            # dead -> 'Caretaker is dead'
            self.assertEqual(by_agent["ct-dead"]["tier"], "human")
            self.assertEqual(by_agent["ct-dead"]["kind"], "caretaker-dead")
            self.assertIn("dead", by_agent["ct-dead"]["headline"].lower())

            # time_over -> 'its time is over, renew?' (never 'dead')
            self.assertEqual(by_agent["ct-time-over"]["tier"], "human")
            self.assertEqual(by_agent["ct-time-over"]["kind"], "caretaker-time-over")
            self.assertIn("its time is over, renew?", by_agent["ct-time-over"]["headline"])
            self.assertNotIn("dead", by_agent["ct-time-over"]["headline"].lower())

            # unreadable -> 'cannot tell' (never 'dead', never silent)
            self.assertEqual(by_agent["ct-unreadable"]["tier"], "human")
            self.assertEqual(by_agent["ct-unreadable"]["kind"], "caretaker-unknown")
            self.assertIn("cannot tell", by_agent["ct-unreadable"]["headline"].lower())
            self.assertNotIn("dead", by_agent["ct-unreadable"]["headline"].lower())


if __name__ == "__main__":
    unittest.main()
