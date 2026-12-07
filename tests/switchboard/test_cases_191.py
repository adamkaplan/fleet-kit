"""Test classes moved unchanged."""
import argparse
import ast
import hashlib
import importlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from unittest import mock
from support.bodies_and_comments import REAL_FLOOR_BRIEF
from support.fake_hubs import FLOOR_CONFIG, FakeHub, LEDGER_HEAD, LEDGER_NEW_HEAD, top_tier_migrations
from support.loader import SWITCHBOARD_SOURCE_FILES, captured, sb, switchboard_source
from support.paths import BIN
from support.policy_and_doc_tables import KEEP_OUT
from support.scenario_roles import FAKE_GH
from support.wire_fakes import FAKE_HERDR, FAKE_OPENCODE
from test_cases_28 import LedgerBase


class TestImpactHold(LedgerBase):
    """#179 slice L4: the switchboard WRITES the hold (two labels), only when `impact_hold.enabled`, only for repos under `plan_gates`, head-bound
    owner clear, kill switches, idempotent, bounded. A fake gh records every write."""

    def setUp(self):
        super().setUp()
        top_tier_migrations(self)
        self.writes = []
        self.hold_config = {"enabled": True}
        self.floor_pr()
        self.t = 100000.0
        self.reconfigure()
        self.names = sb.label_names(sb.load_config())

    def reconfigure(self):
        self.extra_config = dict(FLOOR_CONFIG, plan_gates={"repos": {"acme/app": {"mode": "shadow"}}}, impact_hold=self.hold_config)
        self.configure()
        if hasattr(self, "engine_cached"):
            del self.engine_cached

    def floor_pr(self, path="migrations/0002.sql", head=LEDGER_HEAD):
        self.pr.update({"headRefOid": head, "changedFiles": 1, "files": [{"path": path}]})

    def route(self, argv, **kwargs):
        if argv[0] == FAKE_GH and "--method" in argv:
            method = argv[argv.index("--method") + 1]
            if method == "GET" and "/issues?state=open" in argv[2]:                 # the open list, for the dry run
                items = [{"number": 9, "pull_request": {"url": "x"}, "body": "PLAN: acme/app#7", "labels": [], "user": {"login": "shared"}}]
                return subprocess.CompletedProcess(argv, 0, json.dumps(items if "page=1" in argv[2] else []), "")
            if method == "GET":
                return subprocess.CompletedProcess(argv, 0, "{}", "")            # a label that already exists
            self.writes.append((method, argv[2], json.loads(kwargs["input"]) if kwargs.get("input") else None))
            return subprocess.CompletedProcess(argv, 0, "{}", "")
        return super().route(argv, **kwargs)

    def listed(self, head=LEDGER_HEAD, labels=(), number=9, draft=False):
        return {"number": number, "head": {"sha": head}, "body": "PLAN: acme/app#7", "draft": draft, "labels": [{"name": l} for l in labels]}

    def passes(self, records=None, advance=0, hub=None):
        self.t += advance
        if not hasattr(self, "engine_cached"):
            self.hub = hub or FakeHub({"acme/app": records or [self.listed()]})
            engine = self.world.new_engine("daemon")
            engine.hub, engine.gh_runner = self.hub, self.route
            engine.config, engine.state_dir = sb.load_config(), self.world.state
            self.engine_cached = engine
        elif records is not None:
            self.hub.prs["acme/app"] = records
        for item in (records or []):   # the pull request's labels as the daemon's own live read sees them (#451 slice 3)
            self.pr["labels"] = [dict(l) for l in item["labels"]]
        sb.ci_record_pass(self.engine_cached, self.t)
        sb.impact_would_hold_pass(self.engine_cached, self.t)

    def label_writes(self):
        return [w for w in self.writes if w[1].endswith("/labels") and w[0] == "POST"]

    def events(self, name):
        return [e for e in self.world.audit() if e["event"] == name]

    def test_a_floor_path_is_labelled_within_one_pass_with_both_labels_and_the_reason_is_audited(self):
        self.passes()
        (write,) = self.label_writes()
        self.assertEqual(write[1], "repos/acme/app/issues/9/labels")
        self.assertEqual(write[2], {"labels": [self.names["merge-captain"], self.names["hold-impact"]]})
        (applied,) = self.events("gate.hold_applied")
        self.assertEqual((applied["detail"]["floor_paths"], applied["detail"]["labels"]), (["migrations/0002.sql"], write[2]["labels"]))
        self.assertTrue(applied["detail"]["globs"])
        self.assertEqual([w for w in self.writes if w[1].endswith("/comments")], [], "labels only: no comment")
        labelled = {"labels": [{"name": n} for n in write[2]["labels"]], "body": ""}
        self.assertTrue(sb.is_captain(labelled))                                          # the PR now behaves as a held PR

    def test_a_harmless_change_is_not_held_and_a_doc_path_never_is(self):
        self.floor_pr(path="src/app.py")
        self.passes()
        self.floor_pr(path="docs/migrations/x.md")
        self.passes(records=[self.listed(head=LEDGER_NEW_HEAD)], advance=400)
        self.assertEqual(self.writes, [])

    def test_it_is_off_by_default_and_a_per_repo_flag_and_the_global_off_file_stop_the_writes(self):
        for name, edit in (("default", None), ("repo", {"enabled": True, "repos": {"acme/app": {"enabled": False}}}), ("off", "file")):
            with self.subTest(name=name):
                self.writes.clear()
                (self.world.state / "plan-gates.off").unlink(missing_ok=True)
                self.hold_config = edit if isinstance(edit, dict) else {"enabled": True}
                if edit is None:
                    self.hold_config = {}
                if edit == "file":
                    (self.world.state / "plan-gates.off").write_text("")
                self.reconfigure()
                self.passes()
                self.assertEqual(self.writes, [])
        (self.world.state / "plan-gates.off").unlink(missing_ok=True)
        self.assertEqual(sb.impact_floor.hold_mode({}, "acme/app"), "off")

    def test_dry_run_mode_audits_what_it_would_do_and_writes_nothing(self):
        self.hold_config = {"enabled": True, "dry_run": True}
        self.reconfigure()
        self.passes()
        self.assertEqual(self.writes, [])
        (event,) = self.events("gate.would_hold")
        self.assertTrue(event["detail"]["advisory"])
        code, out, err = self.run_as("coder", "impact", "hold", "--dry-run", "--repo", "acme/app")
        self.assertEqual(code, 0, err)
        self.assertIn("acme/app#9  would add", out)
        self.assertIn("1 PR(s) would be held (a dry run: nothing was written", out)
        self.assertEqual(self.writes, [])
        self.assertEqual(self.run_as("coder", "impact", "hold")[0], 2, "by hand only --dry-run exists: the daemon writes")

    def test_it_never_flaps_labels_once_a_moved_head_is_judged_again_and_a_labelled_pr_is_not_written_twice(self):
        for n in range(5):
            self.passes(advance=n * 400)
        self.assertEqual(len(self.label_writes()), 1)
        self.assertEqual([w for w in self.writes if w[0] == "DELETE"], [], "the daemon never removes a label")
        self.floor_pr(head=LEDGER_NEW_HEAD)
        both = [self.names["merge-captain"], self.names["hold-impact"]]
        self.passes(records=[self.listed(head=LEDGER_NEW_HEAD, labels=both)], advance=2000)
        self.assertEqual(len(self.label_writes()), 1, "already labelled: nothing to add")
        self.floor_pr(head="c" * 40)
        self.passes(records=[self.listed(head="c" * 40)], advance=4000)           # labels gone from the fresh PR picture: added again
        self.assertEqual(len(self.label_writes()), 2)

    def test_only_the_missing_label_is_added(self):
        self.passes(records=[self.listed(labels=[self.names["merge-captain"]])])
        (write,) = self.label_writes()
        self.assertEqual(write[2], {"labels": [self.names["hold-impact"]]})
        (applied,) = self.events("gate.hold_applied")
        self.assertEqual(applied["detail"]["labels"], [self.names["hold-impact"]])

    def test_the_owner_clear_is_honoured_for_that_head_only_and_removes_what_the_switchboard_added(self):
        self.passes()
        code, out, err = self.run_as(None, "impact", "clear", self.PR, "--reason", "a false hold: the file is a fixture")
        self.assertEqual(code, 0, err)
        deletes = sorted(w[1].rsplit("/", 1)[1] for w in self.writes if w[0] == "DELETE")
        self.assertEqual(deletes, sorted(n.replace(":", "%3A") for n in (self.names["merge-captain"], self.names["hold-impact"])))
        self.assertEqual(len(self.events("gate.hold_cleared")), 1)
        before = len(self.label_writes())
        self.passes(advance=1000)
        self.passes(records=[self.listed()], advance=4000)
        self.assertEqual(len(self.label_writes()), before, "the same head: not re-added")
        self.floor_pr(head=LEDGER_NEW_HEAD)
        self.passes(records=[self.listed(head=LEDGER_NEW_HEAD)], advance=8000)
        self.assertEqual(len(self.label_writes()), before + 1, "a new head is held again")

    # -- #830: a cleared pull request is held again at a new head

    def cleared_at_a_then_pushed_to_b(self, path="src/app.py"):
        """The owner clears the floor hold at head A; the pull request is then pushed to head B, which no floor path holds and no rating rates. Returns the clear state."""
        self.passes()
        self.assertEqual(self.run_as(None, "impact", "clear", self.PR, "--reason", "a false hold: the file is a fixture")[0], 0)
        self.writes.clear()
        self.floor_pr(path=path, head=LEDGER_NEW_HEAD)
        state = sb.read_impact_state(self.world.state)[0]
        state["clears"][self.PR]["at"] = 1   # the fake world's clock is far in the future of the passes' own: the clear is older than the daemon's later records, as in life
        sb.write_impact_state(self.world.state, state)
        return state["clears"]

    def labelled(self):
        return [self.names["merge-captain"], self.names["hold-impact"]]

    def test_s1_a_clear_at_head_a_and_a_push_to_head_b_is_held_again_once_and_never_a_clear(self):
        before = self.cleared_at_a_then_pushed_to_b()
        self.passes(records=[self.listed(head=LEDGER_NEW_HEAD)], advance=2000)
        (write,) = self.label_writes()
        self.assertEqual(sorted(write[2]["labels"]), sorted(self.labelled()))
        self.passes(records=[self.listed(head=LEDGER_NEW_HEAD, labels=self.labelled())], advance=4000)
        self.passes(records=[self.listed(head=LEDGER_NEW_HEAD, labels=self.labelled())], advance=8000)
        self.assertEqual(len(self.label_writes()), 1, "once")
        (event,) = self.events("gate.hold_reapplied")
        self.assertEqual((event["detail"]["head"], event["detail"]["cleared_head"]), (LEDGER_NEW_HEAD, LEDGER_HEAD))
        self.assertEqual(sb.read_impact_state(self.world.state)[0]["clears"], before, "a hold is never a clear: the owner's record is untouched")
        self.assertEqual(len(self.events("gate.hold_cleared")), 1)
        self.assertEqual([w for w in self.writes if w[0] == "DELETE"], [], "nothing is released")

    def test_the_hold_labels_the_clear_took_off_are_put_back(self):
        self.passes(records=[self.listed(labels=[self.names["hold-credential"]])])
        self.assertEqual(self.run_as(None, "impact", "clear", self.PR, "--reason", "a false hold: the file is a fixture")[0], 0)
        self.writes.clear()
        self.floor_pr(path="src/app.py", head=LEDGER_NEW_HEAD)
        self.passes(records=[self.listed(head=LEDGER_NEW_HEAD)], advance=2000)
        (write,) = self.label_writes()
        self.assertEqual(sorted(write[2]["labels"]), sorted(self.labelled() + [self.names["hold-credential"]]))

    def test_a_clear_at_b_a_rating_at_b_and_a_never_cleared_pull_request_are_not_held_again(self):
        self.cleared_at_a_then_pushed_to_b()
        self.assertEqual(self.run_as(None, "impact", "clear", self.PR, "--reason", "a false hold: the file is a fixture")[0], 0)   # the owner clears head B too
        self.writes.clear()
        self.passes(records=[self.listed(head=LEDGER_NEW_HEAD)], advance=2000)
        self.assertEqual(self.label_writes(), [], "a clear at this head")
        self.assertEqual(self.events("gate.hold_reapplied"), [])

    def test_a_rating_at_the_new_head_recorded_as_not_held_ends_the_hold_again_and_releases_only_what_the_daemon_added(self):
        self.cleared_at_a_then_pushed_to_b()
        self.passes(records=[self.listed(head=LEDGER_NEW_HEAD)], advance=2000)
        self.assertEqual(len(self.label_writes()), 1)
        sb.plan_ledger.append_entry(self.world.state, {"kind": "review_record", "pr": self.PR, "head": LEDGER_NEW_HEAD, "reviewer": "impact", "verdict": "approve",
                                                       "blocks": 0, "notes": 0, "by": "rev", "impact_action": "second-review", "summary": "x"}, 1)
        self.passes(records=[self.listed(head=LEDGER_NEW_HEAD, labels=self.labelled())], advance=4000)
        self.assertEqual(sorted(w[1].rsplit("/", 1)[1] for w in self.writes if w[0] == "DELETE"), sorted(n.replace(":", "%3A") for n in self.labelled()))

    def test_a_pull_request_never_cleared_and_never_rated_is_unchanged(self):
        self.floor_pr(path="src/app.py")
        self.passes()
        self.floor_pr(path="src/app.py", head=LEDGER_NEW_HEAD)
        self.passes(records=[self.listed(head=LEDGER_NEW_HEAD)], advance=2000)
        self.assertEqual(self.writes, [])
        self.assertEqual(self.events("gate.hold_reapplied"), [])

    HELD_BODY = ("PLAN: acme/app#7\nMERGE: captain\ncanon: n/a internal rule\nRationale: The order of 23 October says the owner decides only what might matter.\n\n## Why this needs you\nThis changes the hold rule, so it holds for you.\n\n"
                 "## What changes for you\n| Before | After |\n|---|---|\n| the hold lapsed at a new head | the hold stands at a new head |\n| a clear stood anywhere | a clear stands for its head |\n\n"
                 "## Example\nYou clear head one; a new commit lands; the labels come back.\n\n## Questions for you\n1. Is this wanted? Recommendation: yes.\n")

    def rating_record(self, kind):
        """The impact reviewer's record at head B: none, one with NO action, or one with an action that is not a hold."""
        if kind == "none":
            return
        entry = {"kind": "review_record", "pr": self.PR, "head": LEDGER_NEW_HEAD, "reviewer": "impact", "verdict": "approve", "blocks": 0, "notes": 0, "by": "rev", "summary": "x"}
        if kind == "with action":
            entry["impact_action"] = "second-review"
        sb.plan_ledger.append_entry(self.world.state, entry, 1)

    def readers(self, engine):
        """Every reader of "is this pull request held at head B", one callable each returning True when it reads HELD. Derived from the code by `test_the_reader_table_is_complete`."""
        def label_pass():
            self.pr["labels"] = []
            self.writes.clear()
            self.passes(records=[self.listed(head=LEDGER_NEW_HEAD)], advance=3000)
            return bool(self.label_writes())

        def release():
            state = sb.read_impact_state(self.world.state)[0]
            state["applied"][self.PR] = {"head": LEDGER_NEW_HEAD, "merge_label_added": True, "added": self.labelled(), "at": 2}
            sb.write_impact_state(self.world.state, state)
            self.pr["labels"] = [{"name": n} for n in self.labelled()]
            self.writes.clear()
            sb.release_impact_hold(engine, "acme/app", 9, sb.pr_floor_report(engine, "acme/app", 9), {})
            return not [w for w in self.writes if w[0] == "DELETE"]

        def gate(row):
            self.pr["labels"] = []
            self.pr["body"] = "PLAN: acme/app#7\n"
            return self.row(self.gates()[1], row)

        state = lambda: sb.read_impact_state(self.world.state)[0]
        return {
            "rehold_reason": lambda: bool(sb.rehold_reason(engine, state(), "acme/app", self.PR, LEDGER_NEW_HEAD)),
            "gate_floor_fact": lambda: bool(sb.gate_floor_fact(engine, self.world.state, "acme/app", 9, LEDGER_NEW_HEAD)["rehold"]),
            "impact_plan": lambda: sb.impact_plan(engine, sb.pr_floor_report(engine, "acme/app", 9), [], state(), {}, None)[0] in ("add", "held"),
            "release_impact_hold": release,
            "_impact_rehold_now": label_pass,
            "G6": lambda: gate("G6")["status"] == "waiting",
            "G6b": lambda: gate("G6b")["status"] != "n/a",
        }

    def test_every_reader_of_is_it_held_agrees_for_every_rating_state_at_head_b(self):
        for rating, held in (("none", True), ("no action", True), ("with action", False)):
            with self.subTest(rating=rating):
                self.setUp()
                self.cleared_at_a_then_pushed_to_b()
                self.rating_record(rating)
                engine = self.world.new_engine("daemon")
                engine.config, engine.state_dir, engine.gh_runner = sb.load_config(), self.world.state, self.route
                before = sb.read_impact_state(self.world.state)[0]["clears"]
                for name, reader in self.readers(engine).items():
                    with self.subTest(reader=name):
                        self.assertEqual(reader(), held, "%s reads %s for a rating state of %r" % (name, "held" if not held else "not held", rating))
                self.assertEqual(sb.read_impact_state(self.world.state)[0]["clears"], before, "no reader records a clear")

    def test_the_reader_table_is_complete(self):
        """The readers are DERIVED from the code: every function that calls `rehold_reason` (the one rule) is in the table, and the table holds nothing else but the two gate rows."""
        import ast
        callers = set()
        for path in (*SWITCHBOARD_SOURCE_FILES, BIN / "impact_hold.py"):
            for node in ast.parse(path.read_text()).body:
                if isinstance(node, ast.FunctionDef) and any(isinstance(x, ast.Call) and getattr(x.func, "id", "") == "rehold_reason" for x in ast.walk(node)):
                    callers.add(node.name)
        engine = self.world.new_engine("daemon")
        self.assertEqual(callers, set(self.readers(engine)) - {"rehold_reason", "G6", "G6b"})
        plan_code = (BIN / "plan_ledger.py").read_text()
        self.assertEqual(plan_code.count('floor.get("rehold")'), 2, "G6 and G6b each read the gate fact's re-hold")

    def test_a_held_again_pull_request_must_still_explain_itself_in_gate_g6b(self):
        self.cleared_at_a_then_pushed_to_b()
        self.pr["labels"] = []
        self.pr["body"] = "PLAN: acme/app#7\n"
        row = self.row(self.gates()[1], "G6b")
        self.assertEqual(row["status"], "missing", "held again by the rule alone: the v2 body is checked")
        self.pr["body"] = self.HELD_BODY
        self.assertEqual(self.row(self.gates()[1], "G6b")["status"], "ok")

    def test_the_ledger_cannot_be_read_changes_nothing_and_the_gate_holds(self):
        self.cleared_at_a_then_pushed_to_b()
        engine = self.world.new_engine("daemon")
        engine.config, engine.state_dir, engine.gh_runner = sb.load_config(), self.world.state, self.route
        with mock.patch.object(sb.plan_ledger, "read_ledger", return_value=([], "the ledger is not valid JSON")):
            self.assertFalse(sb._impact_rehold_now(engine, "acme/app", 9, self.PR, {"head": LEDGER_NEW_HEAD}, {}), "no change from the pass")
            self.assertEqual(self.writes, [])
            self.assertTrue(sb.rehold_reason(engine, sb.read_impact_state(self.world.state)[0], "acme/app", self.PR, LEDGER_NEW_HEAD), "an unknown rating holds")

    def test_only_the_fleets_own_hold_labels_the_clear_removed_are_put_back_and_a_failed_write_backs_off(self):
        self.cleared_at_a_then_pushed_to_b()
        state = sb.read_impact_state(self.world.state)[0]
        state["clears"][self.PR]["removed"] = [self.names["hold-credential"], "bug", "other:hold-policy"]
        sb.write_impact_state(self.world.state, state)
        self.passes(records=[self.listed(head=LEDGER_NEW_HEAD)], advance=2000)
        (write,) = self.label_writes()
        self.assertEqual(sorted(write[2]["labels"]), sorted(self.labelled() + [self.names["hold-credential"]]), "a foreign label is never added")
        self.writes.clear()
        with mock.patch.object(sb, "change_issue_labels", side_effect=RuntimeError("gh: down")):
            self.floor_pr(path="src/app.py", head="c" * 40)   # a third head: judged afresh
            self.passes(records=[self.listed(head="c" * 40)], advance=4000)
        self.assertTrue(self.events("impact.error"), "a failed write is said and retried, never marked done")
        self.writes.clear()
        self.passes(records=[self.listed(head="c" * 40)], advance=10)   # inside the back-off: nothing is tried
        self.assertEqual(self.label_writes(), [])
        self.passes(records=[self.listed(head="c" * 40)], advance=2 * sb.IMPACT_RETRY_SECONDS)   # after it: the write is retried and lands
        self.assertEqual(len(self.label_writes()), 1)

    def test_not_whole_input_changes_nothing_and_an_unreadable_head_is_held(self):
        self.cleared_at_a_then_pushed_to_b()
        engine = self.world.new_engine("daemon")
        engine.config, engine.state_dir, engine.gh_runner = sb.load_config(), self.world.state, self.route
        state = sb.read_impact_state(self.world.state)[0]
        self.assertTrue(sb.rehold_reason(engine, state, "acme/app", self.PR, None), "an unreadable head is held")
        self.assertIsNone(sb.rehold_reason(engine, {"clears": {}, "applied": {}}, "acme/app", self.PR, None), "no recorded clear: this rule holds nothing")
        (self.world.state / "impact-hold.json").write_text("{not json")   # a corrupt state: no change from the re-hold, never a clear
        self.assertFalse(sb._impact_rehold_now(engine, "acme/app", 9, self.PR, {"head": LEDGER_NEW_HEAD}, {}))
        self.assertEqual(self.writes, [])

    def test_a_clear_also_takes_off_a_merge_captain_label_the_switchboard_did_not_add(self):   # #742: it was `..._keeps_...` (#179 L4: only the labels the switchboard added came off)
        self.passes(records=[self.listed(labels=[self.names["merge-captain"]])])
        self.assertEqual(self.run_as(None, "impact", "clear", self.PR, "--reason", "a false hold: the file is a fixture")[0], 0)
        deletes = [w[1] for w in self.writes if w[0] == "DELETE"]
        self.assertEqual(len(deletes), 2)
        self.assertTrue(any("hold-impact" in d for d in deletes) and any("merge-captain" in d for d in deletes))

    def test_cos_and_every_agent_are_refused_the_clear_and_nothing_is_written_or_recorded(self):
        self.world.add_agent("cos", fleet={"role": "chief-of-staff"})
        self.passes()
        before = list(self.writes)
        for who in ("cos", "coder", "other"):
            code, out, err = self.run_as(who, "impact", "clear", self.PR, "--reason", "a false hold: the file is a fixture")
            self.assertEqual(code, 2, who)
            self.assertIn("only the owner", err)
        self.assertEqual(self.writes, before)
        self.assertEqual(len(self.events("gate.hold_clear_refused")), 3)
        self.assertEqual(sb.read_impact_state(self.world.state)[0]["clears"], {})
        code, out, err = self.run_as(None, "impact", "clear", self.PR, "--reason", "short")
        self.assertEqual(code, 2)
        self.assertIn("at least 10 characters", err)

    def test_an_unreadable_diff_holds_as_unknown_and_is_labelled(self):
        self.pr.update({"changedFiles": 3000, "files": [{"path": "src/f%d.py" % n} for n in range(100)]})
        self.passes()
        (write,) = self.label_writes()
        self.assertEqual(len(write[2]["labels"]), 2)
        self.assertIn("floor unknown", " ".join(self.events("gate.hold_applied")[0]["detail"]["reasons"]))

    def test_the_independent_impact_reviewer_can_add_a_hold_but_a_clean_floor_is_otherwise_untouched(self):
        self.floor_pr(path="src/app.py")
        self.passes()
        self.assertEqual(self.writes, [])
        sb.plan_ledger.append_entry(self.world.state, {"kind": "review_record", "pr": self.PR, "head": LEDGER_HEAD, "reviewer": "impact",
                                                       "verdict": "approve", "blocks": 0, "notes": 0, "by": "rev", "impact_action": "hold",
                                                       "summary": "x"}, 1)
        self.passes(advance=10)
        (write,) = self.label_writes()
        self.assertEqual(len(write[2]["labels"]), 2)
        self.assertIn("independent impact reviewer", " ".join(self.events("gate.hold_applied")[0]["detail"]["reasons"]))
        self.passes(advance=500)
        self.assertEqual(len(self.label_writes()), 1)

    def test_a_review_record_at_another_head_or_a_non_hold_action_adds_nothing(self):
        self.floor_pr(path="src/app.py")
        for head, action in (("d" * 40, "hold"), (LEDGER_HEAD, "none")):
            sb.plan_ledger.append_entry(self.world.state, {"kind": "review_record", "pr": self.PR, "head": head, "reviewer": "impact",
                                                           "verdict": "approve", "blocks": 0, "notes": 0, "by": "rev", "impact_action": action,
                                                           "summary": "x"}, 1)
        self.passes()
        self.assertEqual(self.writes, [])

    def test_only_repos_under_plan_gates_are_written_and_the_call_budget_bounds_a_pass(self):
        self.hub = FakeHub({"acme/app": [self.listed(number=n) for n in range(20, 30)], "acme/other": [self.listed(number=3)]})
        self.passes(hub=self.hub)
        self.assertTrue(all("acme/other" not in w[1] for w in self.writes))
        self.assertLessEqual(len(self.label_writes()), 1, "13 label-ensure reads are charged once, then at most one PR fits the 6-call pass")
        self.assertLessEqual(len(self.writes), 3)

    def test_a_failed_write_is_retried_later_not_marked_done(self):
        base = self.route
        fail = {"on": True}

        def flaky(argv, **kw):
            if fail["on"] and argv[0] == FAKE_GH and "--method" in argv and argv[argv.index("--method") + 1] == "POST":
                return subprocess.CompletedProcess(argv, 1, "", "HTTP 502")
            return base(argv, **kw)
        self.route = flaky
        self.passes()
        self.assertEqual(self.label_writes(), [])
        self.assertTrue(self.events("impact.error"))
        fail["on"] = False
        self.passes(advance=sb.IMPACT_RETRY_SECONDS + 1)
        self.assertEqual(len(self.label_writes()), 1)

    def clear_engine(self):
        engine = self.world.new_engine("cli")
        engine.config, engine.state_dir, engine.gh_runner = sb.load_config(), self.world.state, self.route
        return engine

    def test_an_owner_clear_cannot_interleave_with_the_daemons_write_and_is_never_lost(self):
        refused = []
        base = self.route

        def watching(argv, **kw):
            if argv[0] == FAKE_GH and "--method" in argv and argv[argv.index("--method") + 1] == "POST" and argv[2].endswith("/labels"):
                with mock.patch.object(sb, "IMPACT_LOCK_SECONDS", 0):     # the owner's clear arrives while the daemon holds the lock
                    try:
                        sb.impact_clear_core(self.clear_engine(), self.route, "acme/app", 9, "the owner", "a false hold: the file is a fixture")
                    except sb.ImpactStateBusy as err:
                        refused.append(str(err))
            return base(argv, **kw)
        self.route = watching
        self.passes()
        self.assertEqual(len(refused), 1)
        self.assertIn("locked", refused[0])
        self.assertEqual(sb.read_impact_state(self.world.state)[0]["clears"], {}, "the interleaved clear recorded nothing: it cannot be half done")
        sb.impact_clear_core(self.clear_engine(), self.route, "acme/app", 9, "the owner", "a false hold: the file is a fixture")   # lock free now
        state, problem = sb.read_impact_state(self.world.state)
        self.assertIsNone(problem)
        self.assertEqual(state["clears"]["acme/app#9"]["head"], LEDGER_HEAD)
        self.assertNotIn("acme/app#9", state["applied"], "the daemon's record is consumed with the clear (in the same write): the clear is recorded and no stale claim stays")
        before = len(self.label_writes())
        self.passes(advance=sb.IMPACT_RETRY_SECONDS + 1000)
        self.assertEqual(len(self.label_writes()), before, "a cleared hold is not re-added")

    def test_a_write_that_cannot_take_the_lock_is_retried_later_never_done_unlocked(self):
        with sb.impact_state_lock(self.world.state):
            with mock.patch.object(sb, "IMPACT_LOCK_SECONDS", 0):
                self.passes()
        self.assertEqual(self.writes, [])
        self.assertTrue([e for e in self.events("impact.error") if "locked" in e["detail"]["error"]])
        self.passes(advance=sb.IMPACT_RETRY_SECONDS + 1)
        self.assertEqual(len(self.label_writes()), 1)

    def test_the_clear_command_says_one_line_when_the_lock_is_held_and_changes_nothing(self):
        self.passes()
        before = list(self.writes)
        with sb.impact_state_lock(self.world.state), mock.patch.object(sb, "IMPACT_LOCK_SECONDS", 0):
            code, out, err = self.run_as(None, "impact", "clear", self.PR, "--reason", "a false hold: the file is a fixture")
        self.assertEqual(code, 1)
        self.assertIn("locked by another process", err)
        self.assertIn("try again", err)
        self.assertNotIn("Traceback", err)
        self.assertEqual((self.writes, sb.read_impact_state(self.world.state)[0]["clears"]), (before, {}))

    def test_a_clear_is_logged_inside_the_lock_and_refused_with_no_audit_sink(self):
        self.passes()
        engine = self.clear_engine()
        seen = []
        real = engine.audit.append

        def checking(*a, **k):
            if a[1] == "gate.hold_cleared":
                with mock.patch.object(sb, "IMPACT_LOCK_SECONDS", 0):
                    try:
                        with sb.impact_state_lock(self.world.state):
                            seen.append("lock was free")
                    except RuntimeError:
                        seen.append("lock held")
            return real(*a, **k)
        engine.audit.append = checking
        sb.impact_clear_core(engine, self.route, "acme/app", 9, "the owner", "a false hold: the file is a fixture")
        self.assertEqual(seen, ["lock held"])
        silent = self.clear_engine()
        silent.audit = None
        writes = list(self.writes)
        with self.assertRaises(RuntimeError) as caught:
            sb.impact_clear_core(silent, self.route, "acme/app", 9, "the owner", "a false hold: the file is a fixture")
        self.assertIn("no audit sink", str(caught.exception))
        self.assertEqual(self.writes, writes, "refused before anything changed")

    def test_a_ledger_that_cannot_be_read_fails_toward_hold_and_says_so(self):
        self.floor_pr(path="src/app.py")                       # a clean floor: only the unknown rating can hold it
        (self.world.state / "plan-ledger.jsonl").write_text("this is not a ledger\n")
        self.passes()
        (write,) = self.label_writes()
        self.assertEqual(len(write[2]["labels"]), 2)
        self.assertIn("independent rating is unknown", " ".join(self.events("gate.hold_applied")[0]["detail"]["reasons"]))
        (event,) = self.events("impact.ledger_unreadable")
        self.assertEqual(event["detail"]["fails"], "toward hold")
        hold, why = sb.impact_review_hold(self.world.state, self.PR, LEDGER_HEAD)
        self.assertEqual((hold, bool(why)), (True, True))

    def test_the_owner_clear_still_works_while_the_ledger_is_down_and_the_cleared_head_stays_cleared(self):
        self.floor_pr(path="src/app.py")
        (self.world.state / "plan-ledger.jsonl").write_text("this is not a ledger\n")
        self.passes()                                                      # held only because the rating is unknown
        self.assertEqual(len(self.label_writes()), 1)
        code, out, err = self.run_as(None, "impact", "clear", self.PR, "--reason", "a false hold: the ledger is down, the change is a fixture")
        self.assertEqual(code, 0, err)
        self.assertEqual(len([w for w in self.writes if w[0] == "DELETE"]), 2)
        self.assertEqual(len(self.events("gate.hold_cleared")), 1)
        self.passes(advance=sb.IMPACT_RETRY_SECONDS + 1000)
        self.passes(records=[self.listed()], advance=4000)
        self.assertEqual(len(self.label_writes()), 1, "still down, same head: not re-added")
        self.floor_pr(path="src/app.py", head=LEDGER_NEW_HEAD)
        self.passes(records=[self.listed(head=LEDGER_NEW_HEAD)], advance=9000)
        self.assertEqual(len(self.label_writes()), 2, "a new head is judged again, and the unknown rating holds it")

    def test_a_corrupt_oversized_or_non_object_state_file_is_reported_and_quarantined_never_overwritten(self):
        path = self.world.state / sb.IMPACT_STATE_FILE
        self.assertEqual(sb.read_impact_state(self.world.state)[1], None)                  # missing is fine
        for text, word in (("{not json", "not valid JSON"), ("[1, 2]", "not an object"), ("x" * (sb.IMPACT_STATE_MAX_BYTES + 5), "over")):
            path.write_text(text)
            state, problem = sb.read_impact_state(self.world.state)
            self.assertEqual(state, {"clears": {}, "applied": {}})
            self.assertIn(word, problem)
        path.write_text("{not json, with another PR's clear in it")
        self.passes()                                          # fails toward hold, the bad file is set aside, and the problem is audited
        self.assertEqual(len(self.label_writes()), 1)
        (event,) = self.events("impact.state_unreadable")
        aside = self.world.state / event["detail"]["quarantined"]
        self.assertTrue(aside.name.startswith(sb.IMPACT_STATE_FILE + ".corrupt-"))
        self.assertEqual(aside.read_text(), "{not json, with another PR's clear in it", "the original is kept, not overwritten")
        state, problem = sb.read_impact_state(self.world.state)
        self.assertIsNone(problem)
        self.assertIn("acme/app#9", state["applied"], "and a fresh, valid state file was written")

    def test_a_second_corruption_never_replaces_an_earlier_quarantined_copy_and_a_failed_rename_writes_nothing(self):
        path = self.world.state / sb.IMPACT_STATE_FILE
        asides = []
        for text in ("{first bad", "{second bad"):
            path.write_text(text)
            engine = self.clear_engine()
            with sb.impact_state_lock(self.world.state):
                sb._impact_state_noted(engine, "bad")
            asides = sorted(self.world.state.glob(sb.IMPACT_STATE_FILE + ".corrupt-*"))
        self.assertEqual(sorted(a.read_text() for a in asides), ["{first bad", "{second bad"], "both kept, same second or not")
        path.write_text("{third bad")
        with mock.patch.object(os, "rename", side_effect=OSError(13, "Permission denied")):
            with self.assertRaises(RuntimeError) as caught, sb.impact_state_lock(self.world.state):
                sb._impact_state_noted(self.clear_engine(), "bad")
        self.assertIn("could not be set aside", str(caught.exception))
        self.assertEqual(path.read_text(), "{third bad", "the corrupt file is untouched when it cannot be set aside")
        (event,) = [e for e in self.events("impact.state_unreadable") if e["detail"].get("quarantine_failed")]
        self.assertIn("Permission denied", event["detail"]["quarantine_failed"])

    def test_every_kind_of_bad_state_file_goes_through_a_pass_and_a_bad_budget_is_refused(self):
        path = self.world.state / sb.IMPACT_STATE_FILE
        for text in ("[1, 2]", "x" * (sb.IMPACT_STATE_MAX_BYTES + 5)):
            path.write_text(text)
            self.passes()
            self.assertEqual(len(list(self.world.state.glob(sb.IMPACT_STATE_FILE + ".corrupt-*"))) >= 1, True)
            for aside in self.world.state.glob(sb.IMPACT_STATE_FILE + ".corrupt-*"):
                aside.unlink()
            path.unlink(missing_ok=True)
            del self.engine_cached
        base = {"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR}
        for bad in (-1, True, "3", 1.5):
            with self.subTest(bad=bad), self.assertRaises(sb.ConfigError):
                sb.validate_config(dict(base, impact_hold={"enabled": True, "calls_per_pass": bad}))

    def test_a_missing_ledger_file_is_no_hold_not_unreadable(self):
        """A regression guard: the read of a missing ledger is an empty ledger, so a clean floor is never held by the unknown-rating rule."""
        self.floor_pr(path="src/app.py")
        (self.world.state / "plan-ledger.jsonl").unlink(missing_ok=True)
        (self.world.state / "plan-ledger.head").unlink(missing_ok=True)
        self.assertEqual(sb.impact_review_hold(self.world.state, self.PR, LEDGER_HEAD), (False, None))
        self.passes()
        self.assertEqual(self.writes, [])
        self.assertEqual(self.events("impact.ledger_unreadable"), [])

    def test_impact_hold_calls_per_pass_is_accepted_and_bounds_the_pass(self):
        base = {"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR}
        sb.validate_config(dict(base, impact_hold={"enabled": True, "calls_per_pass": 3}))
        self.hold_config = {"enabled": True, "calls_per_pass": 0}
        self.reconfigure()
        self.passes()
        self.assertEqual(self.writes, [], "a budget of 0 reads and writes nothing")
        self.hold_config = {"enabled": True, "calls_per_pass": 30}
        self.reconfigure()
        self.passes(advance=sb.IMPACT_RETRY_SECONDS + 1)
        self.assertEqual(len(self.label_writes()), 1)

    def test_control_characters_in_the_clear_reason_never_reach_the_record_or_the_log(self):
        self.passes()
        code, out, err = self.run_as(None, "impact", "clear", self.PR, "--reason", "a false hold\x1b[31m: the\nfile\x07 is a fixture")
        self.assertEqual(code, 0, err)
        recorded = sb.read_impact_state(self.world.state)[0]["clears"]["acme/app#9"]["reason"]
        self.assertEqual(recorded, "a false hold [31m: the file is a fixture")
        self.assertEqual(self.events("gate.hold_cleared")[0]["detail"]["reason"], "a false hold [31m: the file is a fixture")
        self.assertNotIn("\x1b", self.events("gate.hold_cleared")[0]["detail"]["reason"])

    def test_the_hold_config_is_validated_and_the_label_is_in_the_held_set(self):
        base = {"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR}
        for bad in ({"enabled": "yes"}, {"dry_run": 1}, {"when": 1}, {"repos": {"acme/app": {"enabled": "no"}}}, {"calls_per_pass": -1}, []):
            with self.subTest(bad=bad), self.assertRaises(sb.ConfigError):
                sb.validate_config(dict(base, impact_hold=bad))
        sb.validate_config(dict(base, impact_hold={"enabled": True, "dry_run": False, "repos": {"acme/app": {"enabled": False}}}))
        self.assertIn("hold-impact", sb.CAPTAIN_HOLD_LABELS)
        self.assertIn("hold-impact", [k for k, _, _ in sb.LABEL_SPECS])


    # ---- #661: the Chief of Staff's clear under the owner's standing order

    ORDER_TEXT = "The Chief of Staff may clear held pull requests whose review confirms no change to credentials, identity or permissions, and tell the owner after."

    def bound(self, number, text=None):
        return {"number": number, "sha256": sb.load_module("delegated_clear").order_hash(text if text is not None else (self.ORDER_TEXT if number == 17 else "order %d" % number))}

    def delegate(self, orders=(17,), charter=40, config=True, orders_of_charter=None):
        if config:
            self.extra_config["delegated_clear"] = {"orders": [self.bound(n) for n in orders], "charter": charter}
        self.configure()
        self.world.add_agent("cos", fleet={"role": "chief-of-staff"}) if "cos" not in self.world.sessions else None
        self.review = (("none", None), None)   # an independent review is recorded at this head (no hold, no class); a test overrides it
        patcher = mock.patch.object(sb, "impact_review_record", lambda state, pr, head: self.review)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.orders_of_charter = orders_of_charter or (["order one"] + ["order %d" % n for n in range(2, 17)] + [self.ORDER_TEXT])
        for target, value in (("fetch_orders", lambda reader, charter, repo: self.orders_of_charter), ("_intent_reader", lambda runner, now: object())):
            patcher = mock.patch.object(sb, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def files_of_pr(self, *paths, patch="@@ -1 +1 @@\n-a\n+b", status="modified", mapped=None):
        self.mapped = [] if mapped is None else mapped
        patcher = mock.patch.object(sb, "delegated_clear_map", lambda engine, runner, repo, item, base_sha, rule: (self.map_bases.append(base_sha), self.mapped)[1])
        self.map_bases = []
        patcher.start()
        self.addCleanup(patcher.stop)
        listing = [{"filename": p, "patch": patch, "status": status, "sha": "e" * 40} for p in paths]
        patcher = mock.patch.object(sb, "impact_carry_get", lambda engine, runner, repo: (lambda path: (listing if "page=1" in path else []) if "/files" in path else {"merge_base_commit": {"sha": "m" * 40}} if "/compare/" in path else {"head": {"sha": self.pr["headRefOid"]}, "base": {"sha": "b" * 40}, "changed_files": len(listing)}))
        patcher.start()
        self.addCleanup(patcher.stop)
        brief_patch = mock.patch.object(sb, "floor_brief", lambda engine, repo, report, files: dict(self.FIXTURE_BRIEF))
        brief_patch.start()
        self.addCleanup(brief_patch.stop)

    TWIN = True
    twin_runs = None

    def brief_of(self, *material):
        brief = dict(self.FIXTURE_BRIEF, material=list(material), decider="owner" if material else "chief_of_staff", text="IMPACT BRIEF (fixture)\nRECOMMENDED DECIDER: owner")
        brief["digest"] = hashlib.sha256(brief["text"].encode()).hexdigest()
        return brief

    def under(self, who="cos", order=17, reason="the review confirms nothing touches credentials nor identity", brief=None):
        if self.twin_runs and reason in ("the review confirms nothing touches credentials nor identity", "the review is clean and the change is a note"):   # #972: the judgement names the runs of the fixture
            reason += ": %s" % ", ".join("#%d=%s" % (seq, level) for seq, _, level in self.twin_runs)
        return self.run_as(who, "impact", "clear", self.PR, "--under-order", str(order), "--reason", reason, "--brief-digest", (brief or self.FIXTURE_BRIEF)["digest"], "--brief-text", (brief or self.FIXTURE_BRIEF)["text"])

    FIXTURE_BRIEF = {"text": "IMPACT BRIEF (fixture)\nRECOMMENDED DECIDER: Chief of Staff", "decider": "chief_of_staff", "material": [], "loosening": [], "why": "fixture.",
                     "pieces": {"files": "1 file(s)", "classes": "code=1", "ci": "green at aaaaaaaa", "reads": "2 independent reads at head (a, b)", "rating": "Low", "mutants": "4 of 4", "blast": "low"}}   # #1215 slice C: the floor's brief at the head (slice A's module is not here)
    FIXTURE_BRIEF["digest"] = hashlib.sha256(FIXTURE_BRIEF["text"].encode()).hexdigest()

    def test_s1_the_chief_of_staff_clears_under_a_listed_order_and_it_is_recorded_as_her_act_under_that_order(self):
        self.delegate()
        self.floor_pr(path="migrations/0002.sql")   # an authority path (the fixture's top tier path), no credentials, no identity
        self.files_of_pr("migrations/0002.sql")
        self.passes()
        code, out, err = self.under()
        self.assertEqual(code, 0, err)
        deletes = sorted(w[1].rsplit("/", 1)[1] for w in self.writes if w[0] == "DELETE")
        self.assertTrue(deletes, "the same labels are removed")
        (cleared,) = self.events("gate.hold_cleared")
        detail = cleared["detail"]
        self.assertEqual((detail["by"], detail["under_order"], detail["head"], detail["via"]), ("cos", 17, LEDGER_HEAD, "order:17"))
        self.assertIn("may clear held pull requests", detail["order"])
        self.assertIn("nothing touches credentials", detail["reason"])
        self.assertNotEqual(detail["by"], "owner")

    def test_s10_the_audit_line_carries_the_brief_its_hash_the_decider_and_the_reasons(self):   # #1215 S10
        self.delegate(); self.floor_pr(path="migrations/0002.sql"); self.files_of_pr("migrations/0002.sql"); self.passes()
        code, out, err = self.under()
        self.assertEqual(code, 0, err)
        (cleared,) = self.events("gate.hold_cleared")
        detail = cleared["detail"]
        self.assertEqual((detail["brief_text"], detail["brief_digest"], detail["decider"]), (self.FIXTURE_BRIEF["text"], self.FIXTURE_BRIEF["digest"], "chief_of_staff"))
        self.assertIn("nothing touches credentials", detail["reasons"])

    def test_s11_s12_a_clear_with_no_brief_or_a_stale_brief_is_refused_and_nothing_is_written(self):   # #1215 S11, S12
        self.delegate(); self.floor_pr(path="migrations/0002.sql"); self.files_of_pr("migrations/0002.sql"); self.passes()
        code, out, err = self.run_as("cos", "impact", "clear", self.PR, "--under-order", "17", "--reason", "the review confirms nothing touches credentials nor identity")
        self.assertEqual(code, 2)
        self.assertIn("no brief", err)
        stale = self.brief_of()
        stale["text"], stale["digest"] = "IMPACT BRIEF (an older head)", hashlib.sha256(b"IMPACT BRIEF (an older head)").hexdigest()
        code, out, err = self.under(brief=stale)
        self.assertEqual(code, 2)
        self.assertIn("differs", err)
        self.assertEqual([w for w in self.writes if w[0] == "DELETE"], [])
        self.assertEqual(self.events("gate.hold_cleared"), [])

    def test_the_modules_the_clear_loads_or_runs_are_all_judged_and_the_list_is_derived_from_what_runs(self):
        import sys, os, ast
        rule = sb.impact_floor.load_matrix()["owner_hold"]["delegated_clear"]
        roots = rule["module_roots"]
        self.delegate(); self.floor_pr(path="migrations/0002.sql"); self.files_of_pr("migrations/0002.sql"); self.passes()
        seen = set()
        def prof(frame, event, arg):
            if event == "call" and os.path.dirname(frame.f_code.co_filename) == str(BIN) and not frame.f_code.co_name.startswith("<"):
                seen.add(("bin/" + os.path.basename(frame.f_code.co_filename), frame.f_code.co_name))
        sys.setprofile(prof)
        try:
            code, out, err = self.under()
        finally:
            sys.setprofile(None)
        self.assertEqual(code, 0, err)
        matches = sb.impact_floor.matches
        missing = sorted("%s:%s" % (f, n) for f, n in seen if f.endswith(".py") and not matches(f, rule["clear_code_paths"]) and n not in (roots.get(f) or []))
        self.assertEqual(missing, [], "a function the real clear ran in a module that is not refused whole is not in module_roots")
        self.assertTrue(seen, "the profile saw the clear run")
        # every module's config readers run at config load (a key set or not): its validate and settings are roots
        bin_trees = {p: ast.parse(p.read_text()) for p in sorted(BIN.glob("*.py"))}
        for path, tree in bin_trees.items():
            readers = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ("validate", "settings")]
            if readers and not matches("bin/" + path.name, rule["clear_code_paths"]):
                self.assertTrue(set(readers) <= set(roots.get("bin/" + path.name) or []), "%s has a config reader (%s) that is not a root" % (path.name, readers))
        # the modules the clear loads or runs, DERIVED: every loader of the daemon (a `load_module("x")` call, a name in HELPER_MODULES, a function that returns one) is enumerated by ast; a module
        # is judged when the clear reaches its loader, the daemon loads it at import, it has a config reader, or the recorded run executed it; every other loaded module is listed with its reason
        daemon, hold = self.real_tree(), bin_trees[BIN / "impact_hold.py"]
        names = {p.stem for p in BIN.glob("*.py")}
        helper = next(ast.literal_eval(n.value) for n in daemon.body if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "HELPER_MODULES" for t in n.targets))
        defs = {n.name: n for n in daemon.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
        direct = lambda node: {x.args[0].value for x in ast.walk(node) if isinstance(x, ast.Call) and getattr(x.func, "id", "") == "load_module" and x.args and isinstance(x.args[0], ast.Constant)}
        loaders = {name: direct(node) for name, node in defs.items() if direct(node)}
        def modules_of(node):
            found = direct(node)
            for x in ast.walk(node):
                if isinstance(x, ast.Name):
                    found |= ({helper[x.id]} if x.id in helper else set()) | loaders.get(x.id, set())
            return found
        clear_functions = [n for n in hold.body if isinstance(n, ast.FunctionDef)]
        idx, clear_names = sb.load_module("delegated_clear")._index(daemon), {x.id for f in clear_functions for x in ast.walk(f) if isinstance(x, ast.Name)}
        wanted_roots = sorted(clear_names & set(idx[0]) | clear_names & set(idx[1]))
        bind_reads = {x.slice.value for f in ast.walk(hold) if isinstance(f, ast.FunctionDef) and f.name == "bind" for x in ast.walk(f) if isinstance(x, ast.Subscript) and isinstance(x.slice, ast.Constant) and isinstance(x.slice.value, str) and x.slice.value.isupper()}   # #924 round 4: `bind` reads NO daemon name from the namespace by key
        self.assertEqual(bind_reads, set())
        self.assertEqual(sorted(rule["closure_roots"]), sorted(set(wanted_roots) | {"HELPER_MODULES", "_make_loader", "RepoIssue", "issue_arg", "parse_issue_ref"} | bind_reads), "closure_roots is every daemon name the moved clear code reads (bin/impact_hold.py), and the table that generates the daemon's loaders")
        reach = sb.load_module("delegated_clear").closure(daemon, rule["closure_roots"])[0]
        reached = set()
        for name in reach:
            reached |= modules_of(defs[name])
        for f in clear_functions:
            reached |= modules_of(f)
        at_load = set()
        for node in daemon.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for x in ast.walk(node):
                if isinstance(x, ast.Import):
                    at_load |= {a.name for a in x.names}
                elif isinstance(x, ast.ImportFrom) and x.module:
                    at_load.add(x.module)
                elif isinstance(x, ast.Call):
                    f = getattr(x.func, "id", "")
                    if f == "load_module" and x.args and isinstance(x.args[0], ast.Constant):
                        at_load.add(x.args[0].value)
                    at_load |= ({helper[f]} if f in helper else set()) | loaders.get(f, set())
        with_reader = {p.stem for p in BIN.glob("*.py") if any(isinstance(n, ast.FunctionDef) and n.name in ("validate", "settings") for n in bin_trees[p].body)}
        profiled = {f[len("bin/"):-3] for f, _ in seen if f.endswith(".py")}
        named = lambda m: matches("bin/%s.py" % m, rule["clear_code_paths"])
        judged = {m for m in (reached | at_load | with_reader | profiled) if m in names and not named(m)}
        listed = {f[len("bin/"):-3] for f in rule["closure_files"] if f.endswith(".py") and not f.startswith("bin/switchboard/")}   # a part of the daemon is judged by tools/derive-closure (tests/switchboard/test_closure.py), not by this list of flat modules
        self.assertEqual(sorted(judged ^ listed), [], "closure_files is the set of modules the clear loads or runs, derived (a module in one and not the other)")
        every_loaded = {m for m in (set(helper.values()) | set().union(*loaders.values()) | set().union(*[direct(f) for f in clear_functions])) if m in names and not named(m)}
        exempt = {"bin/%s.py" % m for m in every_loaded - judged}
        self.assertEqual(sorted(exempt), sorted(rule["closure_exempt"]), "every loaded module is judged or listed, with its reason, as one the clear cannot reach")
        self.assertTrue(all(isinstance(why, str) and len(why) > 20 for why in rule["closure_exempt"].values()))
        for module_name in reached & names:   # a module whose loader the clear reaches must say which of its functions run
            if not named(module_name):
                self.assertIn("bin/%s.py" % module_name, roots, "%s is loaded by the clear's own code: its roots are named (`*` for every function)" % module_name)
        for dropped in ("agent_presence", "ci_runs"):
            self.assertIn("bin/%s.py" % dropped, rule["closure_files"])
        self.assertNotIn("bin/lanes.py", rule["closure_files"])
        import collections, difflib
        counts = collections.Counter(n.name for n in hold.body if isinstance(n, ast.FunctionDef))
        self.assertEqual([k for k, v in counts.items() if v > 1], [], "each function of the moved clear code is defined once (a later copy would silently replace the first)")
        for pinned in ("impact_carry_get", "fetch_orders", "read_pr_json", "HELPER_MODULES", "_make_loader"):
            self.assertIn(pinned, rule["closure_roots"])
        table = self.real_source().split("\n")
        k = next(i for i, l in enumerate(table) if l.strip().startswith('"load_agent_presence":'))
        mutated = list(table)
        mutated[k] = mutated[k].replace('"agent_presence"', '"lanes"')
        diff = "@@ -%d,1 +%d,1 @@\n-%s\n+%s" % (k + 1, k + 1, table[k], mutated[k])
        self.assertTrue(self.closure_check("\n".join(mutated), diff, roots=rule["closure_roots"], dynamic=()), "a HELPER_MODULES value changed")
        self.assertTrue(rule["closure_files"] and "bin/lanes.py" not in rule["closure_files"], "lanes.py is not judged, so the same edit to it is not refused")
        # the way in a strict review found: the notice path runs agent_presence through a generated loader; a change to it is refused, and to a module the clear does not load it is not
        import difflib
        presence = (BIN / "agent_presence.py").read_text().split("\n")
        k = next(i for i, l in enumerate(presence) if l.startswith("def ") and i + 1 < len(presence))
        j = next(i for i in range(k, len(presence)) if presence[i].rstrip().endswith(":") and not presence[i].startswith("def ") or presence[i].startswith("    ") and i > k)
        edited = list(presence)
        edited[j] = edited[j] + "  # touched"
        diff = "\n".join(list(difflib.unified_diff(presence, edited, lineterm="", n=1))[2:])
        self.assertTrue(sb.load_module("delegated_clear").closure_refusals("\n".join(presence), "\n".join(edited), diff, rule["module_roots"]["bin/agent_presence.py"], set(), True), "a change to agent_presence.py is refused")
        self.assertIn("one_line", roots["bin/decision_core.py"])
        # a module is judged on its import-time code too, and a function the clear does not run stays allowed
        module = sb.load_module("delegated_clear")
        import difflib
        def judge(base, head, roots_of):
            diff = "\n".join(list(difflib.unified_diff(base.split("\n"), head.split("\n"), lineterm="", n=1))[2:])
            return module.closure_refusals(base, head, diff, roots_of, set(), True)
        mod = "import os\nLIMIT = 3\n\ndef one_line(x):\n    return x\n\ndef ordinary(x):\n    return x\n"
        self.assertTrue(judge(mod, mod.replace("LIMIT = 3", "LIMIT = 4"), ["one_line"]), "an import-time binding")
        self.assertTrue(judge(mod, mod.replace("import os", "import sys"), ["one_line"]), "an import")
        self.assertTrue(judge(mod, mod.replace("def one_line(x):\n    return x", "def one_line(x):\n    return 1"), ["one_line"]), "a function the clear runs")
        self.assertEqual(judge(mod, mod.replace("def ordinary(x):\n    return x", "def ordinary(x):\n    return 2"), ["one_line"]), [], "an ordinary function")
        more = mod + "\nclass Thing:\n    LIMIT = 1\n\n    def method(self):\n        return 1\n"
        self.assertTrue(judge(more, more.replace("LIMIT = 1", "LIMIT = 2"), ["one_line"]), "a class body runs at import")
        self.assertEqual(judge(more, more.replace("        return 1", "        return 7"), ["one_line"]), [], "a method body does not")
        self.assertTrue(judge(mod, mod.replace("def ordinary(x):", "def ordinary(x=print(1)):"), ["one_line"]), "a default runs at import")
        self.assertTrue(judge(mod, mod.replace("def ordinary(x):", "@hook\ndef ordinary(x):"), ["one_line"]), "a decorator runs at import")
        self.assertTrue(judge(mod, mod.replace("def ordinary(x):", "def ordinary(x: make() = 1):"), ["one_line"]), "an annotation that calls runs at import")
        self.assertTrue(judge(mod, mod.replace("def ordinary(x):", "def ordinary(x=lambda: 1):"), ["one_line"]), "a lambda default")
        self.assertEqual(judge(mod, mod.replace("def ordinary(x):", "def ordinary(x: int):"), ["one_line"]), [], "a plain annotation only binds")
        self.assertEqual(judge(mod, mod.replace("def ordinary(x):", "def ordinary(\n        x):"), ["one_line"]), [], "a plain signature only binds a name")
        self.assertEqual(judge(mod, mod.replace("def ordinary(x):", "def ordinary(x, y=1):"), ["one_line"]), [], "a constant default only binds")
        self.assertEqual(judge(mod, mod + "\ndef added(a, b=None):\n    return a\n", ["one_line"]), [], "a new function with a plain signature")
        one = mod + "\ndef short(a=1): return a\n\ndef split(a=1,\n          b=2): return a\n"
        self.assertTrue(judge(one, one.replace("def short(a=1)", "def short(a=print())"), ["one_line"]), "a one-line def: the default shares the line with the body")
        self.assertTrue(judge(one, one.replace("b=2)", "b=print())"), ["one_line"]), "a split signature whose last line carries the body")
        self.assertTrue(judge(one, one.replace("def short(a=1):", "def short(a=1) -> print():"), ["one_line"]), "a return annotation")

    def test_the_blobs_are_read_at_the_merge_base_not_the_branch_tip(self):
        self.delegate()
        self.floor_pr(path="migrations/0002.sql")
        self.files_of_pr("migrations/0002.sql", "bin/fleet-switchboard")
        self.passes()
        code, out, err = self.under()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.map_bases, ["m" * 40], "the base text is the merge-base commit's")

    def test_s2_only_the_chief_of_staff_may_use_the_option_and_the_owners_plain_clear_is_unchanged(self):
        self.delegate()
        self.files_of_pr("migrations/0002.sql")
        self.passes()
        self.world.add_agent("orch", fleet={"role": "orchestrator"})
        for who in ("orch", "coder"):
            code, out, err = self.under(who)
            self.assertEqual(code, 2, who)
            self.assertIn("only the Chief of Staff", err)
        self.assertEqual([w for w in self.writes if w[0] == "DELETE"], [])
        self.assertEqual(self.run_as(None, "impact", "clear", self.PR, "--reason", "a false hold: the file is a fixture")[0], 0, "the operator's plain clear works as before")
        (plain,) = self.events("gate.hold_cleared")
        self.assertNotIn("under_order", plain["detail"])
        self.assertNotIn("order", plain["detail"])
        code, out, err = self.under(None)
        self.assertEqual(code, 2)
        self.assertIn("for the Chief of Staff", err, "the owner needs no order")

    def test_s3_a_credentials_path_an_identity_path_and_a_credentials_review_class_are_refused_and_named(self):
        self.delegate()
        for label, paths, review in (("credentials path", ("shims/gh",), None), ("identity path", ("bin/switchboard-trial",), None), ("review class", ("migrations/0002.sql",), ("hold", "credentials"))):
            self.writes.clear()
            self.floor_pr(path=paths[0])
            self.files_of_pr(*paths)
            self.passes()
            self.review = (review or ("none", None), None)
            if review is None:   # #1215: the ceiling is the brief; a brief that names the credentials widened is the owner's whatever the class
                with mock.patch.object(sb, "floor_brief", lambda engine, repo, report, files: self.brief_of("credentials_widened")):
                    code, out, err = self.under(brief=self.brief_of("credentials_widened"))
                self.assertEqual(code, 2, label)
                self.assertIn("escalate to the owner", err, label)
                self.assertEqual([w for w in self.writes if w[0] == "DELETE"], [], label)
            else:   # a review class no longer is a ceiling: the brief decides (it names no material risk here)
                code, out, err = self.under()
                self.assertEqual(code, 0, label)

    def test_an_independent_review_class_that_is_authority_is_refused_even_when_the_paths_are_only_authority(self):
        self.delegate()
        self.files_of_pr("migrations/0002.sql")
        self.passes()
        for review in (("hold", "authority"), ("hold", "identity"), ("hold", None)):
            self.review = (review, None)
            code, out, err = self.under()
            self.assertEqual(code, 0, review)   # #1215: a review class is not a ceiling any more; the brief is
            self.writes.clear()
        self.review = (None, None)   # no review recorded at this head: unknown is refused
        code, out, err = self.under()
        self.assertEqual(code, 0)   # #1215: no review class is no ceiling either: the brief decides
        self.assertEqual(len([w for w in self.writes if w[0] == "DELETE"]), 1)

    # ---- #1215 PC-9 (d): REAL-PATH assertions. These run the real floor (no mocked brief): the brief is built by `pr_floor_report` from the diff the fake gh lists.
    def real_floor(self, path, additions=3, deletions=1, review=("none", None), change="MODIFIED", extra_files=(), ci="SUCCESS"):
        self.delegate()
        self.floor_pr(path=path)
        self.files_of_pr(path)
        self.pr["files"] = [{"path": path, "additions": additions, "deletions": deletions, "changeType": change}] + list(extra_files)
        self.pr["changedFiles"] = len(self.pr["files"])
        self.pr["statusCheckRollup"] = [{"name": "ci", "status": "COMPLETED", "conclusion": ci}]
        self.passes()
        self.review = (review, None)
        with mock.patch.object(sb, "floor_brief", REAL_FLOOR_BRIEF):
            report = sb.pr_floor_report(self.engine_cached, "acme/app", 9)
        return report

    def real_clear(self, path, **kw):
        """(code, out, err, brief) of the CoS's clear over the REAL floor brief of that change."""
        report = self.real_floor(path, **kw)
        with mock.patch.object(sb, "floor_brief", REAL_FLOOR_BRIEF):
            code, out, err = self.under(brief=report["brief"])
        return code, out, err, report["brief"]

    def test_real_path_a_credentials_path_and_an_identity_path_are_refused_by_the_real_brief(self):   # U4: the reworked test_s3 assertion, on the real floor
        for path in ("shims/gh", "bin/switchboard-trial", "cloud/launcher/token_mint.py"):
            self.writes.clear()
            code, out, err, brief = self.real_clear(path)
            self.assertEqual(code, 2, (path, err))
            self.assertEqual(brief["decider"], "owner", path)
            self.assertIn("escalate to the owner", err, path)
            self.assertEqual([w for w in self.writes if w[0] == "DELETE"], [], path)

    def test_real_path_review_classes_authority_identity_and_none_on_an_authority_path_are_refused_by_the_real_brief(self):   # U4
        for review in (("hold", "authority"), ("hold", "identity"), ("hold", None), (None, None)):
            self.writes.clear()
            code, out, err, brief = self.real_clear("bin/reassign.py", review=review)
            self.assertEqual(code, 2, (review, err))
            self.assertIn("escalate to the owner", err, review)
            self.assertEqual([w for w in self.writes if w[0] == "DELETE"], [], review)

    def test_real_path_the_daemon_file_and_the_chat_clear_are_refused_by_the_real_brief(self):   # U4
        for path in ("bin/fleet-switchboard", "bin/chat_clear.py"):
            self.writes.clear()
            code, out, err, brief = self.real_clear(path)
            self.assertEqual(code, 2, (path, err))
            self.assertEqual(brief["decider"], "owner", path)
            self.assertIn("escalate to the owner", err, path)
            self.assertEqual([w for w in self.writes if w[0] == "DELETE"], [], path)

    def test_real_path_every_machinery_glob_is_refused_by_the_real_brief(self):   # U4: the reworked machinery-glob loop (it accepted code 0)
        paths = sb.impact_floor.load_matrix()["owner_hold"]["delegated_clear"]["clear_code_paths"]
        for glob in paths:
            path = glob.replace("**", "x.txt").replace("*", "x") if "*" in glob else glob
            with self.subTest(path=path):
                self.writes.clear()
                code, out, err, brief = self.real_clear(path)
                self.assertEqual(code, 2, (path, err))
                self.assertEqual(brief["decider"], "owner", path)
                self.assertEqual(self.deletes(), [])
                self.ledger_reset()

    def test_s31_the_real_floor_gives_the_chief_of_staff_a_tests_only_change_and_the_owner_a_credentials_change(self):
        tests_only = self.real_floor("tests/test_x.py", review=("none", None))["brief"]
        self.assertEqual((tests_only["decider"], tests_only["material"]), ("chief_of_staff", []), tests_only["text"])
        self.assertIn("CI: green at", tests_only["text"])
        self.assertEqual(self.real_floor("cloud/launcher/token_mint.py")["brief"]["decider"], "owner")
        no_ci = self.real_floor("tests/test_x.py", ci="FAILURE")["brief"]
        self.assertEqual(no_ci["pieces"]["ci"], "red at %s" % LEDGER_HEAD[:8])

    def test_s30_the_clear_machinerys_own_files_are_owner_only_and_their_hold_label_is_kept(self):
        for path in ("bin/impact_brief.py", "bin/brief_advisory.py", "bin/fleet-switchboard"):
            with self.subTest(path=path):
                report = self.real_floor(path, additions=50, deletions=50)
                brief = report["brief"]
                self.assertIn("clear_machinery", brief["pieces"]["classes"], path)
                self.assertEqual((brief["decider"], bool(brief["material"])), ("owner", True), path)
                if path != "bin/fleet-switchboard":   # the daemon file is not a held path by name (the matrix note): its class and decider are what is read above
                    self.assertEqual(report["owner_decision"], "hold", path)
                if report["owner_decision"] == "hold":
                    what, labels = sb.impact_plan(self.engine_cached, report, [], sb.read_impact_state(self.world.state)[0], {}, None)
                    self.assertIn(what, ("add", "held"), path)

    def test_s32_a_forged_digest_and_text_that_match_each_other_but_not_the_floors_are_refused(self):
        report = self.real_floor("cloud/launcher/token_mint.py")
        forged = "IMPACT BRIEF forged\nRECOMMENDED DECIDER: Chief of Staff\n"
        with mock.patch.object(sb, "floor_brief", REAL_FLOOR_BRIEF):
            code, out, err = self.under(brief={"digest": hashlib.sha256(forged.encode()).hexdigest(), "text": forged})
        self.assertEqual(code, 2, err)
        self.assertIn("differs", err)
        self.assertEqual(self.events("gate.hold_cleared"), [])
        self.assertEqual([w for w in self.writes if w[0] == "DELETE"], [])

    def test_s4_the_clear_and_hold_machinery_files_and_a_change_to_the_clear_closure_are_refused_other_bin_edits_pass(self):
        self.delegate()
        self.floor_pr(path="migrations/0002.sql")
        for label, path in (("the chat clear module", "bin/chat_clear.py"), ("this check", "bin/delegated_clear.py"), ("the rule's data", "docs/review-laws/impact-matrix.json"), ("the carry", "bin/clear_carry.py"),
                            ("the floor", "bin/impact_floor.py")):
            self.files_of_pr(path)
            self.passes()
            code, out, err = self.under()
            self.assertEqual(code, 2, label)
            self.assertIn("machinery", err, label)
        self.files_of_pr("bin/fleet-switchboard", mapped=["it changes cmd_impact_clear, part of the clear (base file)"])
        code, out, err = self.under()
        self.assertEqual(code, 2)
        self.assertIn("2 required", err, "the daemon file: a changed line in the clear closure needs the two reads (#1215)")
        self.files_of_pr("bin/fleet-switchboard", mapped=None)
        self.mapped = None
        code, out, err = self.under()
        self.assertEqual(code, 2)
        self.assertIn("cannot be mapped", err, "unmappable is refused")
        self.assertEqual([w for w in self.writes if w[0] == "DELETE"], [])
        self.files_of_pr("bin/fleet-switchboard", "bin/decision_core.py", "bin/triage_digest.py", mapped=[])   # an authority-module edit, the daemon file changed outside the closure
        self.assertEqual(self.under()[0], 0, "an edit that is not the clear may be cleared")

    def test_s5_only_the_listed_order_is_accepted_and_a_missing_order_is_refused(self):
        self.delegate(orders=(17, 99))
        self.files_of_pr("migrations/0002.sql")
        self.passes()
        for order, fragment in ((9, "not listed"), (99, "does not exist")):
            code, out, err = self.under(order=order)
            self.assertEqual(code, 2, order)
            self.assertIn(fragment, err, order)
        self.assertEqual(self.under(order=17)[0], 0)

    def test_an_order_that_moved_or_was_edited_no_longer_matches_its_hash_and_is_refused(self):
        self.delegate()
        self.files_of_pr("migrations/0002.sql")
        self.passes()
        shifted = ["a new first order"] + list(self.orders_of_charter)   # an insertion above: the order is now number 18, number 17 is another text
        self.orders_of_charter = shifted
        code, out, err = self.under()
        self.assertEqual(code, 2)
        self.assertIn("no longer the one the configuration is bound to", err)
        self.orders_of_charter = ["order one"] + ["order %d" % n for n in range(2, 17)] + [self.ORDER_TEXT + " and anything else too"]   # an edit
        code, out, err = self.under()
        self.assertEqual(code, 2)
        self.assertIn("no longer the one the configuration is bound to", err)
        self.orders_of_charter = ["order one"] + ["order %d" % n for n in range(2, 17)] + [self.ORDER_TEXT]
        self.assertEqual(self.under()[0], 0)

    def test_a_control_character_in_the_order_text_never_reaches_the_audit_line(self):
        text = "may clear\x1b[31m ordinary holds\x07 and tell the owner after, in plain words"
        self.delegate(orders_of_charter=["x"] * 16 + [text])
        self.extra_config["delegated_clear"] = {"orders": [self.bound(17, text)], "charter": 40}
        self.configure()
        self.files_of_pr("migrations/0002.sql")
        self.passes()
        self.assertEqual(self.under()[0], 0)
        (cleared,) = self.events("gate.hold_cleared")
        self.assertFalse(re.search(r"[\x00-\x08\x0b-\x1f\x7f]", cleared["detail"]["order"]))

    def test_s6_not_enabled_in_three_shapes_is_refused(self):
        for label, value in (("no key", None), ("empty list", {"orders": [], "charter": 40}), ("false", False)):
            self.extra_config.pop("delegated_clear", None)
            if value is not None:
                self.extra_config["delegated_clear"] = value
            self.delegate(config=False)
            self.files_of_pr("migrations/0002.sql")
            self.passes()
            code, out, err = self.under()
            self.assertEqual(code, 2, label)
            self.assertIn("not enabled", err, label)
            self.assertEqual([w for w in self.writes if w[0] == "DELETE"], [], label)
        module = sb.load_module("delegated_clear")
        for malformed in ("yes", {"orders": "17", "charter": 40}, {"orders": [17], "charter": 40}, {"orders": [{"number": 17}], "charter": 40}, {"orders": [{"number": 17, "sha256": "zz"}], "charter": 40},
                          {"orders": [{"number": True, "sha256": "a" * 64}], "charter": 40}, {"orders": [{"number": 17, "sha256": "a" * 64}], "charter": 0}, 5):
            self.assertIsNone(module.settings({"delegated_clear": malformed}), malformed)
            if malformed != 5:
                with self.assertRaises(ValueError):
                    module.validate(malformed, "config")

    def test_a_head_that_moves_between_the_decision_and_the_file_list_is_refused(self):
        self.delegate()
        self.floor_pr(path="migrations/0002.sql")
        self.passes()
        listing = [{"filename": "migrations/0002.sql", "patch": "@@ -1 +1 @@\n-a\n+b"}]
        patcher = mock.patch.object(sb, "impact_carry_get", lambda engine, runner, repo: (lambda path: (listing if "page=1" in path else []) if "/files" in path else {"head": {"sha": "d" * 40}, "changed_files": len(listing)}))
        patcher.start()
        self.addCleanup(patcher.stop)
        code, out, err = self.under()
        self.assertEqual(code, 2)
        self.assertIn("head moved while it was being checked", err)
        self.assertEqual([w for w in self.writes if w[0] == "DELETE"], [])

    def test_a_rename_out_of_a_clear_code_path_is_refused_by_its_source_name(self):
        self.delegate()
        self.floor_pr(path="migrations/0002.sql")
        listing = [{"filename": "docs/neutral.py", "previous_filename": "bin/chat_clear.py", "patch": "@@ -1 +1 @@\n-a\n+b"}]
        patcher = mock.patch.object(sb, "impact_carry_get", lambda engine, runner, repo: (lambda path: (listing if "page=1" in path else []) if "/files" in path else {"head": {"sha": LEDGER_HEAD}, "changed_files": len(listing)}))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.passes()
        brief_patch = mock.patch.object(sb, "floor_brief", lambda engine, repo, report, files: dict(self.FIXTURE_BRIEF))
        brief_patch.start()
        self.addCleanup(brief_patch.stop)
        code, out, err = self.under()
        self.assertEqual(code, 2)
        self.assertIn("2 required", err)   # #1215: a clear-code path (here by its source name) needs the two independent reads

    def floor_matchers(self):
        return sb.impact_floor.matches, {}

    def test_the_spellings_of_a_machinery_path_are_all_refused_and_a_new_bin_file_and_a_rename_are_refused(self):
        module = sb.load_module("delegated_clear")
        rule = sb.impact_floor.load_matrix()["owner_hold"]["delegated_clear"]
        good = {"owner_decision": "hold", "complete": True, "unknown": None, "renamed_no_source": [], "top_tier_hits": {"authority": ["x"]}, "review_action": "none", "review_class": None, "changed_paths": [], "registrar_reasons": []}
        import unicodedata
        refused = ["BIN/CHAT_CLEAR.PY", "./bin/chat_clear.py", "bin//chat_clear.py", "docs/../bin/chat_clear.py", "bin/chat_cl\u00e9ar.py".replace("\u00e9", "e"), unicodedata.normalize("NFD", "bin/delegated_clear.py"),
                   "bin/impact_hold.py", "bin/plan_check.py", "bin/plan_ledger.py", "bin/repo_exclusion.py", "shims/gh", "plugins/fleet-hooks/x.mjs", ".github/workflows/ci.yml", "docs/review-laws/impact-matrix.json", "DOCS/REVIEW-LAWS/IMPACT-MATRIX.JSON"]
        for path in refused:
            for shape in ({"filename": path, "status": "modified"}, {"filename": "docs/ok.md", "previous_filename": path, "status": "renamed"}):
                self.assertTrue(module.refusals(rule, good, [shape], sb.impact_floor.matches, {}), (path, shape))
        for shape in ({"filename": "bin/newmodule.py", "status": "added"}, {"filename": "bin/gone.py", "status": "removed"}, {"filename": "BIN/Newmodule.py", "status": "added"},
                      {"filename": "docs/was_bin.py", "previous_filename": "bin/anything.py", "status": "renamed"}, {"filename": "bin/b.py", "previous_filename": "bin/a.py", "status": "renamed"}):
            self.assertTrue(module.refusals(rule, good, [shape], sb.impact_floor.matches, {}), shape)
        self.assertTrue(module.refusals(rule, good, [{"filename": "a\x00b", "status": "modified"}], sb.impact_floor.matches, {}), "a path with a NUL cannot be told: refused")
        for allowed in ({"filename": "docs/switchboard.md", "status": "modified"}, {"filename": "README.md", "status": "modified"}, {"filename": "bin/test-switchboard", "status": "modified"},
                        {"filename": "bin/decision_core.py", "status": "modified"}, {"filename": "bin/lanes.py", "status": "modified"}, {"filename": "bin/triage_digest.py", "status": "modified"}):
            self.assertEqual(module.refusals(rule, good, [allowed], sb.impact_floor.matches, {allowed["filename"]: []}), [], allowed)
        self.assertTrue(module.refusals(rule, good, [{"filename": "bin/fleet-switchboard", "status": "modified"}], sb.impact_floor.matches, {}), "the daemon file with no mapping: refused")
        self.assertEqual(module.refusals(rule, good, [{"filename": "bin/fleet-switchboard", "status": "modified"}], sb.impact_floor.matches, {"bin/fleet-switchboard": []}), [])

    _daemon_cache = None

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        import ast as _ast
        mod = sb.load_module("delegated_clear")
        rule = sb.impact_floor.load_matrix()["owner_hold"]["delegated_clear"]
        source = switchboard_source()
        tree = _ast.parse(source)    # the daemon file is parsed once; its closure is computed once
        cls._daemon_cache = {"source": source, "tree": tree, "closure": mod.closure(tree, mod.daemon_roots(rule), rule["dynamic_actions"]), "roots": mod.daemon_roots(rule), "dyn": rule["dynamic_actions"], "heads": {}}

    def real_source(self):
        return self._daemon_cache["source"] if self._daemon_cache else switchboard_source()

    def real_tree(self):   # the daemon file's tree, parsed once for the class and only read
        return self._daemon_cache["tree"] if self._daemon_cache else ast.parse(switchboard_source())

    def edit_one_line_under(self, source, name):
        """The source with one comment added at the end of the first body line of module-level function `name` (a one-line change right under the def), and its unified diff."""
        import difflib
        lines = source.split("\n")
        i = next(k for k, l in enumerate(lines) if l.startswith("def %s(" % name))
        j = i
        while not lines[j].rstrip().endswith(":"):
            j += 1
        head = list(lines)
        head[j + 1] = head[j + 1] + "  # x"
        lo, hi = max(0, j - 2), min(len(lines), j + 5)   # the one hunk, diffed alone: the file has tens of thousands of lines
        diff = "\n".join(list(difflib.unified_diff(lines[lo:hi], head[lo:hi], lineterm="", n=3))[2:]).replace("@@ -1,", "@@ -%d," % (lo + 1), 1).replace(" +1,", " +%d," % (lo + 1), 1)
        head_source = "\n".join(head)
        cache = self._daemon_cache
        if cache and source is cache["source"]:   # the edited file's tree: the unchanged tree with the ONE edited definition parsed again at its own line numbers (the rest of the file is the same text)
            node = next((n for n in cache["tree"].body if isinstance(n, ast.FunctionDef) and n.name == name and n.lineno == i + 1), None)
            if node is not None and j + 1 < node.end_lineno:
                parsed = ast.parse("\n" * i + "\n".join(head[i:node.end_lineno])).body[0]
                cache["heads"][head_source] = ast.Module(body=[parsed if n is node else n for n in cache["tree"].body], type_ignores=[])
                cache.setdefault("same_closure_ids", set()).add(id(cache["heads"][head_source]))   # the edit only adds a comment: no node is added or removed, and a closure is by name, so it is the unchanged tree's closure
        return head_source, diff

    def closure_check(self, head, diff, rule=None, roots=None, dynamic=None, base=None):
        rule = rule or sb.impact_floor.load_matrix()["owner_hold"]["delegated_clear"]
        import unittest.mock as mock
        mod = sb.load_module("delegated_clear")
        cache = self._daemon_cache
        real_ast, real_closure = mod.ast, mod.closure
        class CachedAst:    # the unchanged daemon file's tree and closure are reused; every other source is parsed as before
            def __getattr__(self, attr):
                return getattr(real_ast, attr)
            def parse(self, src, *a, **k):
                if not a and not k:
                    return cache["tree"] if src is cache["source"] else cache["heads"].get(src) or importlib.import_module("support.rebind").spliced_head(cache, src, real_ast)
                return real_ast.parse(src, *a, **k)
        def cached_closure(tree, roots, dyn=()):
            if tree is not cache["tree"] and id(tree) not in cache.get("same_closure_ids", ()):
                return real_closure(tree, roots, dyn)
            if roots == cache["roots"] and tuple(dyn) == tuple(cache["dyn"]):
                return cache["closure"]
            key = (tuple(roots), tuple(dyn))   # the unchanged tree's closure for any other roots (the rating_roots=[] rule of nine cases) is computed once
            known = cache.setdefault("closures", {})
            if key not in known:
                known[key] = real_closure(tree, roots, dyn)
            return known[key]
        with mock.patch.object(mod, "ast", CachedAst()), mock.patch.object(mod, "closure", cached_closure):
            return mod.closure_refusals(self.real_source() if base is None else base, head, diff, mod.daemon_roots(rule) if roots is None else roots, set(rule["clear_entry_points"]), False, rule["dynamic_actions"] if dynamic is None else dynamic)

    def test_the_five_functions_hunk_headers_missed_are_refused_by_the_ast_on_the_real_daemon_file(self):
        source = self.real_source()
        for name in ("fetch_orders", "_intent_reader", "impact_carry_get", "read_pr_json"):
            head, diff = self.edit_one_line_under(source, name)
            self.assertTrue(self.closure_check(head, diff), name)

    def test_an_unrelated_edit_in_the_daemon_file_is_allowed_and_a_new_call_into_the_clear_is_refused(self):
        source = self.real_source()
        for name in ("cmd_triage", "format_decisions_status", "sweep_summary", "triage_pass"):
            self.assertIn("def %s(" % name, source)
            head, diff = self.edit_one_line_under(source, name)
            self.assertEqual(self.closure_check(head, diff), [], name)
        import difflib
        lines = source.split("\n")
        i = next(k for k, l in enumerate(lines) if l.startswith("def format_decisions_status("))
        j = i
        while not lines[j].rstrip().endswith(":"):
            j += 1
        head = list(lines)
        head[j + 2] = "        impact_clear_core(None, None, 'a/b', 1, 'someone', 'a long enough reason'); " + head[j + 2].lstrip()
        diff = "@@ -%d,1 +%d,1 @@\n-%s\n+%s" % (j + 3, j + 3, lines[j + 2], head[j + 2])
        reasons = self.closure_check("\n".join(head), diff)
        self.assertTrue(reasons and "clear entry point" in " ".join(reasons), reasons)

    def test_a_global_the_clear_reads_a_top_level_statement_a_syntax_error_and_a_cut_patch_are_refused(self):
        source = self.real_source()
        lines = source.split("\n")
        def refuse_at(idx, new_line):
            new_lines = list(lines); new_lines[idx] = new_line
            diff = "@@ -%d,1 +%d,1 @@\n-%s\n+%s" % (idx + 1, idx + 1, lines[idx], new_line)
            return self.closure_check("\n".join(new_lines), diff)
        k = next(i for i, l in enumerate(lines) if l.startswith("PROG = "))
        self.assertTrue(refuse_at(k, 'PROG = "other"'), "a module-level binding the clear reads")
        self.assertTrue(self.closure_check(source + "\nif True:\n    pass", "@@ -%d,0 +%d,2 @@\n+if True:\n+    pass" % (len(lines), len(lines) + 1)), "a new top-level statement")
        self.assertTrue(self.closure_check("def broken(:", "@@ -1,1 +1,1 @@\n-x\n+def broken(:"), "a syntax error after the change")
        self.assertTrue(self.closure_check(source, None), "no patch")
        self.assertTrue(self.closure_check(source, "@@ garbage @@"), "a hunk header that cannot be read")
        blank = next(i for i in range(k - 1, -1, -1) if not lines[i].strip())
        self.assertEqual(refuse_at(blank, "# a comment between the definitions"), [], "a comment between top-level statements changes nothing")

    def test_a_name_read_through_a_binding_is_followed_to_what_it_runs(self):
        source = self.real_source()
        lines = source.split("\n")
        def refuse(new_lines):
            idx = next(i for i, (a, b) in enumerate(zip(lines, new_lines)) if a != b)
            diff = "@@ -%d,1 +%d,1 @@\n-%s\n+%s" % (idx + 1, idx + 1, lines[idx], new_lines[idx])
            return self.closure_check("\n".join(new_lines), diff)
        k = next(i for i, l in enumerate(lines) if l.strip() == '"load_impact_floor": "impact_floor",')
        mutant = list(lines)
        mutant[k] = mutant[k].replace('"impact_floor"', '"lanes"')
        self.assertNotEqual(mutant, lines, "the mutant changed the loader table")
        self.assertTrue(refuse(mutant), "load_impact_floor, generated from the table, returning another module")
        k = next(i for i, l in enumerate(lines) if l.startswith("def _make_loader("))
        mutant = list(lines); mutant[k + 1] = mutant[k + 1] + "  # touched"
        self.assertTrue(refuse(mutant), "the function that makes the loaders")
        k = next(i for i, l in enumerate(lines) if l.startswith("class _LazyImpactFloor"))
        mutant = list(lines); mutant[k + 2] = mutant[k + 2] + "  # touched"
        self.assertTrue(refuse(mutant), "a line in the lazy loader class")
        k = next(i for i, l in enumerate(lines) if l.startswith("class _LazyPlanLedger"))
        mutant = list(lines); mutant[k + 2] = mutant[k + 2] + "  # touched"
        self.assertTrue(refuse(mutant), "a line in the lazy ledger class")

    def synthetic(self, base, head):
        import difflib
        diff = "\n".join(list(difflib.unified_diff(base.split("\n"), head.split("\n"), lineterm="", n=1))[2:])
        return sb.load_module("delegated_clear").closure_refusals(base, head, diff, ["root"], {"root"})

    def test_a_class_the_clear_refers_to_runs_only_the_methods_it_reads_and_the_special_ones(self):
        base = "class Source:\n    def __init__(self):\n        self.a = 1\n\n    def read(self):\n        return 1\n\n    def other(self):\n        return 2\n\nREGISTRY = (Source,)\n\ndef root():\n    return REGISTRY\n"
        self.assertEqual(self.synthetic(base, base.replace("return 2", "return 3")), [], "a method nothing reads is not run")
        self.assertTrue(self.synthetic(base, base.replace("self.a = 1", "self.a = 2")), "a special method of a class the clear refers to runs")
        reader = base.replace("    return REGISTRY", "    return REGISTRY[0]().read()")
        self.assertTrue(self.synthetic(reader, reader.replace("return 1", "return 9")), "a method the clear reads by name (an attribute) is in the closure")
        self.assertEqual(self.synthetic(reader, reader.replace("return 2", "return 9")), [], "the other member still is not")
        mutant = base.replace("    return REGISTRY", "    return REGISTRY, Source.other")
        self.assertTrue(self.synthetic(mutant, mutant.replace("return 2", "return 3")), "a mutant that makes the clear read the other member refuses an edit to it")
        self.assertTrue(self.synthetic(base, base.replace("REGISTRY = (Source,)", "REGISTRY = (Source, Other)")), "the binding the clear reads")

    def test_a_line_holding_two_statements_is_judged_by_both_and_a_dropped_reference_to_the_clear_is_refused(self):
        base = "def root():\n    return 1\n\nHARMLESS = 1\n\ndef other():\n    return root\n"
        self.assertTrue(self.synthetic(base, base.replace("HARMLESS = 1", "HARMLESS = 1; root = lambda: 2")), "a second statement on the changed line rebinds the clear")
        self.assertTrue(self.synthetic(base, base.replace("HARMLESS = 1", "HARMLESS = 1; OTHER = 2")), "a changed line with two statements is refused")
        self.assertTrue(self.synthetic(base, base.replace("return root", "return None")), "removing a reference to a clear entry point is refused (the base is read too)")
        self.assertEqual(self.synthetic(base, base.replace("HARMLESS = 1", "HARMLESS = 2")), [])

    def test_the_glue_that_maps_a_daemon_file_reads_both_blobs_and_refuses_what_it_cannot_read(self):
        import base64
        module = sb.load_module("delegated_clear")
        text = base64.b64encode(b"def a():\n    return 1\n").decode()
        self.assertEqual(module.decode_blob({"encoding": "base64", "content": text}), "def a():\n    return 1\n")
        wrapped = base64.b64encode(("def a():\n    return 1\n" * 20).encode()).decode()
        wrapped = "\n".join(wrapped[i:i + 60] for i in range(0, len(wrapped), 60)) + "\n"
        self.assertGreater(wrapped.count("\n"), 2)
        self.assertEqual(module.decode_blob({"encoding": "base64", "content": wrapped}), "def a():\n    return 1\n" * 20, "the API wraps base64 every 60 characters")
        for bad in (None, {}, {"encoding": "utf-8", "content": "x"}, {"encoding": "base64", "content": "!!!"}, {"encoding": "base64", "content": base64.b64encode(b"\xff\xfe").decode()}):
            self.assertIsNone(module.decode_blob(bad), bad)
        rule = sb.impact_floor.load_matrix()["owner_hold"]["delegated_clear"]
        answers = {}
        def fake(engine, runner, repo, path):
            for key, value in answers.items():
                if key in path:
                    if isinstance(value, Exception):
                        raise value
                    return value
            raise sb.IntentError("not found")
        item = {"filename": "bin/fleet-switchboard", "sha": "headsha", "patch": "@@ -1,2 +1,2 @@\n def a():\n-    return 1\n+    return 2"}
        answers.update({"contents/bin/fleet-switchboard": {"type": "file", "sha": "basesha"}, "git/blobs/basesha": {"encoding": "base64", "content": text},
                        "git/blobs/headsha": {"encoding": "base64", "content": base64.b64encode(b"def a():\n    return 2\n").decode()}})
        with mock.patch.object(sb, "_gh_json", fake):
            self.assertEqual(sb.delegated_clear_map(None, None, "acme-org/widget-api", item, "b" * 40, rule), [])
            self.assertIsNone(sb.delegated_clear_map(None, None, "acme-org/widget-api", dict(item, patch=None), "b" * 40, rule), "no patch")
            answers["git/blobs/headsha"] = {"encoding": "base64", "content": "!!!"}
            self.assertIsNone(sb.delegated_clear_map(None, None, "acme-org/widget-api", item, "b" * 40, rule), "a blob that does not decode")
            answers["contents/bin/fleet-switchboard"] = [{"name": "x"}]
            self.assertIsNone(sb.delegated_clear_map(None, None, "acme-org/widget-api", item, "b" * 40, rule), "a directory, not a file")
            self.assertIsNone(sb.delegated_clear_map(None, None, "acme-org/widget-api", item, None, rule), "no merge-base: refused")
            self.assertTrue(rule["closure_roots"], "the roots are named")

    def test_a_repeated_order_number_makes_the_whole_feature_off(self):
        module = sb.load_module("delegated_clear")
        entry = lambda n, h: {"number": n, "sha256": h * 64}
        config = {"delegated_clear": {"orders": [entry(17, "a"), entry(17, "b")], "charter": 40}}
        self.assertIsNone(module.settings(config))
        with self.assertRaises(ValueError):
            module.validate(config["delegated_clear"], "config")

    def test_the_refusals_table_of_the_pure_module(self):
        module = sb.load_module("delegated_clear")
        rule = sb.impact_floor.load_matrix()["owner_hold"]["delegated_clear"]
        good = {"owner_decision": "hold", "complete": True, "unknown": None, "renamed_no_source": [], "top_tier_hits": {"authority": ["x"]}, "review_action": "none", "review_class": None, "changed_paths": ["x"], "registrar_reasons": []}
        files = [{"filename": "docs/x.md", "patch": "@@ -1 +1 @@\n-a\n+b"}]
        self.assertEqual(module.refusals(rule, good, files, *self.floor_matchers()), [])
        cases = (("complete false", dict(good, complete=False)), ("unknown", dict(good, unknown="3 of 9 files")), ("renamed", dict(good, renamed_no_source=["a"])),
                 ("unreadable decision", dict(good, owner_decision=None)), ("credentials upper case", dict(good, top_tier_hits={"Credentials": ["shims/gh"]})),
                 ("review class mixed case", dict(good, review_class="Identity")), ("no review", dict(good, review_action=None)))
        for label, report in cases:
            self.assertTrue(module.refusals(rule, report, files, *self.floor_matchers()), label)
        self.assertTrue(module.refusals(rule, good, None, *self.floor_matchers()), "no file list")
        self.assertTrue(module.refusals(rule, good, [{"filename": "bin/fleet-switchboard"}], *self.floor_matchers()), "the daemon file")
        self.assertTrue(module.refusals(rule, good, [{"filename": "docs/x.md", "previous_filename": "bin/chat_clear.py"}], *self.floor_matchers()), "a rename out of a clear-code file")
        self.assertTrue(module.refusals(dict(rule, clear_code_paths="x"), good, files, *self.floor_matchers()), "a malformed rule")
        self.assertTrue(module.refusals(None, good, files, *self.floor_matchers()))
        self.assertFalse(module.caller_is_chief(("agent", "x", "orchestrator")))
        self.assertFalse(module.caller_is_chief(("person", "me")))
        self.assertFalse(module.caller_is_chief(("agent", "x")))
        self.assertTrue(module.caller_is_chief(("agent", "x", "chief-of-staff")))

    def test_s7_the_clear_is_bound_to_the_head_and_the_chief_of_staff_can_revoke_under_the_order(self):
        self.delegate()
        self.files_of_pr("migrations/0002.sql")
        self.passes()
        self.assertEqual(self.under()[0], 0)
        before = len(self.label_writes())
        self.floor_pr(head=LEDGER_NEW_HEAD)
        self.passes(records=[self.listed(head=LEDGER_NEW_HEAD)], advance=8000)
        self.assertEqual(len(self.label_writes()), before + 1, "held again at the new head")
        code, out, err = self.run_as("cos", "impact", "clear", self.PR, "--under-order", "17", "--revoke", "--reason", "taking the clear back: it was a mistake")
        self.assertEqual(code, 0, err)
        revoked = self.events("gate.clear_revoked")
        self.assertTrue(revoked and revoked[-1]["detail"]["under_order"] == 17)

    def test_s8_an_unreadable_decision_or_rule_or_file_list_is_refused_and_nothing_is_lifted(self):
        self.delegate()
        self.floor_pr(path="migrations/0002.sql")
        self.passes()
        self.files_of_pr("migrations/0002.sql")
        broken = lambda path=None: (_ for _ in ()).throw(sb.impact_floor.MatrixError("the matrix file is not valid JSON"))
        with mock.patch.object(sb.impact_floor, "load_matrix", broken):
            code, out, err = self.under()
        self.assertEqual(code, 2)
        self.assertIn("cannot be read", err)
        with mock.patch.object(sb, "impact_carry_get", lambda engine, runner, repo: (lambda path: (_ for _ in ()).throw(RuntimeError("HTTP 502")))):
            code, out, err = self.under()
        self.assertEqual(code, 2)
        self.assertIn("could not be read after one retry", err)
        self.assertIn("RuntimeError: HTTP 502", err)
        self.assertEqual([w for w in self.writes if w[0] == "DELETE"], [])

    def test_s9_the_same_clear_notice_goes_out_naming_the_chief_of_staff_and_the_order(self):
        self.delegate()
        self.world.add_agent("orch-a", fleet={"role": "orchestrator", "repo": "acme/app", "issue": 7})
        self.files_of_pr("migrations/0002.sql")
        self.passes()
        sb.record_pr_notice(self.world.state, "acme/app", 9, "orch-a", "ready", self.world.clock.now())
        self.assertEqual(self.under()[0], 0)
        (event,) = self.events("gate.clear_notified")
        self.assertIn("chief-of-staff", event["detail"]["sent"])
        texts = [a["text"] for name in ("cos", "orch-a") for a in self.world.admissions(name) if "standing order 17" in a["text"]]
        self.assertTrue(texts and all("cos cleared acme/app#9" in t for t in texts), texts)

    # ---- #835: the Chief of Staff clears by the SCORE of the independent rating, up to the owner's max_level

    def score_config(self, level="Serious", number=17, extra=None):
        entry = dict(self.bound(number), max_level=level) if level is not None else self.bound(number)
        self.extra_config["delegated_clear"] = {"orders": [dict(entry, **(extra or {}))], "charter": 40}
        self.delegate(config=False)

    def ledger_reset(self):
        self.twin_runs = None
        for name in (sb.plan_ledger.LEDGER_FILE, sb.plan_ledger.HEAD_FILE):
            self.world.state.joinpath(name).unlink(missing_ok=True)

    def rate(self, severity, probability, reason="", role="reviewer", head=LEDGER_HEAD, pr="acme/app#9", action="auto", with_block=True, by="rev", digest=None):
        """Record a rating. `action` "auto" is the action of the cell (a helper that only emits VALID shapes: it hides a bad state, so every bad-shape test passes an explicit action or builds the raw record), None omits it."""
        entry = {"kind": "review_record", "pr": pr, "head": head, "reviewer": "impact", "verdict": "approve", "blocks": 0, "notes": 0, "by": by, "by_role": role,
                 "impact_severity": severity, "impact_probability": probability, "impact_reason": reason}
        if with_block:   # #901: the rating carries the agent's block (its hash and its own rating lines), as `review record --block` keeps them
            self.hash_count = getattr(self, "hash_count", 0) + 1
            entry.update(block_sha256=digest or "%064x" % self.hash_count, block_size=200, block_impact_severity=severity, block_impact_probability=probability)
        else:
            entry["block_sha256"] = "none"
        cell = (sb.impact_floor.load_matrix()["cells"].get(severity) or {}).get(probability)
        if action == "auto" and cell:   # the action the reviewer would record for that cell (a record with no action rates nothing: #830's one reading)
            entry["impact_action"] = {"H": "hold", "2": "second-review", ".": "none"}[cell["action"]]
        elif action != "auto" and action is not None:
            entry["impact_action"] = action
        stored = sb.plan_ledger.append_entry(self.world.state, entry, self.world.clock.now())
        if self.TWIN and with_block and by == "rev" and role == "reviewer" and head == LEDGER_HEAD:   # #972: a clear by score needs a second counted run from another session: the earlier fixtures get one beside the first, same cell (a test of the two-run rule itself sets TWIN False)
            self.hash_count += 1
            twin = sb.plan_ledger.append_entry(self.world.state, dict(entry, by="rev2", block_sha256="%064x" % self.hash_count), self.world.clock.now())
            level = (sb.impact_floor.load_matrix()["cells"].get(severity) or {}).get(probability, {}).get("level")
            if level:
                self.twin_runs = (self.twin_runs or []) + [(stored["seq"], "rev", level), (twin["seq"], "rev2", level)]
        return stored

    def cell_of(self, level):
        cells = sb.impact_floor.load_matrix()["cells"]
        return next((s, p) for s in cells for p in cells[s] if cells[s][p]["level"] == level)

    def scored_pr(self, path="docs/notes.md"):
        self.floor_pr(path=path)
        self.files_of_pr(path)
        self.passes()

    def deletes(self):
        return [w for w in self.writes if w[0] == "DELETE"]

    def block(self):
        return sb.impact_floor.load_matrix()["owner_hold"]["delegated_clear"]["score"]

    def floor_rule(self, cls):
        return next(r for r, c in self.block()["floor"]["rules"].items() if c == cls)

    def test_s1_s3_every_level_of_the_ladder_clears_at_or_below_the_threshold_and_high_never(self):
        ladder = self.block()["ladder"]
        for threshold in self.block()["delegable_levels"]:
            for level in ladder:
                with self.subTest(threshold=threshold, level=level):
                    self.writes.clear()
                    self.score_config(threshold)
                    self.scored_pr()
                    self.rate(*self.cell_of(level), role="reviewer")
                    code, out, err = self.under()
                    if level == "High" or ladder.index(level) > ladder.index(threshold):
                        self.assertEqual(code, 2, (level, threshold))
                        self.assertEqual(self.deletes(), [])
                        self.assertIn(level, err)
                        self.assertTrue(("owner's" in err) if level == "High" else (threshold in err), err)
                    else:
                        self.assertEqual(code, 0, err)
                        self.assertTrue(self.deletes())
                    self.ledger_reset()

    def test_s4_a_judgement_under_ten_characters_is_refused_and_nothing_is_written(self):
        self.score_config()
        self.scored_pr()
        self.rate(*self.cell_of("Low"))
        code, out, err = self.under(reason="too short")
        self.assertEqual(code, 2)
        self.assertEqual((self.deletes(), self.events("gate.hold_cleared")), ([], []))

    def test_s5_s6_a_floor_class_sets_the_lowest_score_and_the_rating_must_name_the_rule(self):
        for cls in self.block()["floor"]["rules"].values():
            rule = self.floor_rule(cls)
            owner_hold = sb.impact_floor.load_matrix()["owner_hold"]
            path = next(g for g in owner_hold["top_tier_paths"][cls] if "*" not in g and not sb.impact_floor.matches(g, owner_hold["delegated_clear"]["clear_code_paths"]))   # a floor path of the class that is not machinery (a machinery path is the owner's whatever the score)
            for label, (level, reason, ok) in {"low": ("Low", rule, False), "medium": ("Medium", rule, False), "serious": ("Serious", rule, True), "high": ("High", rule, False),
                                              "serious-empty-reason": ("Serious", "", False), "serious-other-rule": ("Serious", "floor-nothing", False), "serious-free-text": ("Serious", "touches a floor path", False),
                                              "serious-substring": ("Serious", "x" + rule + "y", False)}.items():
                with self.subTest(cls=cls, case=label):
                    self.writes.clear()
                    self.score_config("Serious")
                    self.scored_pr(path)
                    self.rate(*self.cell_of(level), reason=reason)
                    code, out, err = self.under()
                    self.assertEqual(code == 0, ok, err)
                    if label in ("low", "medium"):
                        self.assertIn("below the floor", err)
                        self.assertNotIn("score Serious", err)
                    if label.startswith("serious-") and not ok:
                        self.assertIn("not named", err)
                    self.ledger_reset()

    def test_s5_a_serious_floor_rating_is_refused_at_a_lower_threshold(self):
        self.score_config("Medium")
        self.scored_pr("bin/reassign.py")
        self.rate(*self.cell_of("Serious"), reason=self.floor_rule("authority"))
        code, out, err = self.under()
        self.assertEqual(code, 2)
        self.assertIn("above the threshold Medium", err)

    # ---- #972: a clear by score rests on two independent runs at the head

    def two(self, a, b, by=("rev", "rev2"), blocks=(True, True), heads=(LEDGER_HEAD, LEDGER_HEAD), digests=(None, None)):
        """Two ratings (levels `a`, `b`); returns the reason naming both runs by ledger id and cell."""
        self.TWIN = False
        ids = [self.rate(*self.cell_of(level), by=who, with_block=blk, head=h, digest=d)["seq"] for level, who, blk, h, d in zip((a, b), by, blocks, heads, digests)]
        return "both runs agree on it: #%d=%s, #%d=%s" % (ids[0], a, ids[1], b)

    def refused(self, code, err, *words):
        self.assertEqual(code, 2, err)
        self.assertEqual((self.deletes(), self.events("gate.hold_cleared")), ([], []))
        self.assertEqual(len(self.events("gate.hold_clear_refused")), 1)
        for w in words:
            self.assertIn(w, err)

    def test_972_one_counted_run_is_refused_naming_the_count(self):
        self.score_config("Serious")
        self.scored_pr()
        self.TWIN = False
        self.rate(*self.cell_of("Low"))
        code, out, err = self.under(reason="the one run says it is low: #1=Low")
        self.refused(code, err, "1 counted", "2 required", LEDGER_HEAD[:8])

    def test_972_two_runs_from_one_session_are_refused(self):
        self.score_config("Serious")
        self.scored_pr()
        reason = self.two("Low", "Low", by=("rev", "rev"))
        code, out, err = self.under(reason=reason)
        self.refused(code, err, "1 session", "2 required")

    def test_972_one_run_under_two_identities_is_refused_for_each_variant(self):
        same = "c" * 64
        for label, by, digests, words in (("same block hash, two names", ("rev", "rev2"), (same, same), "1 independent run"),
                                          ("case variant of one name", ("rev", "REV"), (None, None), "1 session"),
                                          ("space variant of one name", ("rev", " rev "), (None, None), "1 session"),
                                          ("same name, same hash", ("rev", "rev"), (same, same), "1 session")):
            with self.subTest(label):
                self.writes.clear()
                self.score_config("Serious")
                self.scored_pr()
                reason = self.two("Low", "Low", by=by, digests=digests)
                code, out, err = self.under(reason=reason)
                self.assertEqual((code, self.deletes()), (2, []), err)
                self.assertIn(words, err)
                self.ledger_reset()
        self.writes.clear()
        self.score_config("Serious")
        self.scored_pr()
        reason = self.two("Low", "Low", by=("rev", "other"), digests=("d" * 64, "e" * 64))
        code, out, err = self.under(reason=reason)
        self.assertEqual(code, 0, (reason, err))

    def test_972_pick_runs_skips_a_second_record_of_the_same_session(self):
        module = sb.load_module("delegated_clear")
        def rec(seq, by, digest):
            return {"seq": seq, "by": by, "block_sha256": digest * 64}
        counted = [(3, "Serious", rec(1, "a", "1")), (3, "Serious", rec(2, "a", "2")), (2, "Medium", rec(3, "b", "3"))]
        runs = module.pick_runs(counted)
        self.assertEqual([(r["id"], r["by"], r["cell"]) for r in runs], [(1, "a", "Serious"), (3, "b", "Medium")])
        self.assertEqual([r["id"] for r in module.pick_runs([(3, "S", rec(1, "a", "1")), (3, "S", rec(2, "A ", "2")), (2, "M", rec(3, "b", "1")), (1, "L", rec(4, "c", "4"))])], [1, 4])
        self.assertEqual(module.pick_runs([(1, "L", {"by": "a", "block_sha256": "1" * 64}), (1, "L", rec(5, "b", "2"))])[0]["id"], 5, "a record with no ledger id is never named")

    def test_972_reason_problems_refuses_unless_exactly_the_required_independent_runs_are_given(self):
        module = sb.load_module("delegated_clear")
        one = {"id": 1, "by": "a", "hash": "1" * 64, "cell": "Low"}
        two = {"id": 2, "by": "b", "hash": "2" * 64, "cell": "Low"}
        ok = "#1=Low, #2=Low"
        self.assertEqual(module.reason_problems(ok, [one, two]), [])
        for label, runs in (("none", []), ("not a list", None), ("one", [one]), ("three", [one, two, dict(two, id=3, by="c", hash="3" * 64)]),
                            ("same hash", [one, dict(two, hash=one["hash"])]), ("name variant", [one, dict(two, by=" A ")]), ("no id", [one, dict(two, id=None)]), ("no hash", [one, dict(two, hash=None)])):
            self.assertTrue(module.reason_problems(ok, runs), label)
        self.assertEqual(module.reason_problems("anything", []) != [], True)
        for contradiction in ("#1=Low, a=Medium, #2=Low", "a=Low, #1=Medium, #2=Low", "#1=Low, #2=Low, b=Serious"):
            self.assertTrue(any("wrong cell" in p for p in module.reason_problems(contradiction, [one, two])), contradiction)

    def test_972_a_record_without_a_block_is_not_counted(self):
        self.score_config("Serious")
        self.scored_pr()
        reason = self.two("Low", "Low", blocks=(True, False))
        code, out, err = self.under(reason=reason)
        self.refused(code, err, "1 counted")

    def test_972_a_run_at_another_head_is_not_counted(self):
        self.score_config("Serious")
        self.scored_pr()
        reason = self.two("Low", "Low", heads=(LEDGER_HEAD, LEDGER_NEW_HEAD))
        code, out, err = self.under(reason=reason)
        self.refused(code, err, "1 counted", LEDGER_HEAD[:8])

    def test_972_the_higher_run_is_the_score_in_both_orders_and_the_lower_never_blocks(self):
        module = sb.load_module("delegated_clear")
        for order in (("Serious", "Medium"), ("Medium", "Serious")):
            with self.subTest(order=order):
                self.writes.clear()
                self.score_config("Serious")
                self.scored_pr()
                reason = self.two(*order)
                code, out, err = self.under(reason=reason)
                self.assertEqual(code, 0, err)
                cleared = self.events("gate.hold_cleared")[-1]
                self.assertEqual((cleared["detail"]["score"], cleared["detail"]["threshold"]), ("Serious", "Serious"))
                self.assertEqual(sorted(r["cell"] for r in cleared["detail"]["runs"]), sorted(order))
                self.assertEqual(len(cleared["detail"]["runs"]), 2)
                self.assertEqual(sorted(r["id"] for r in cleared["detail"]["runs"]), [int(x) for x in sorted(__import__("re").findall(r"#(\d+)=", reason))])
                self.ledger_reset()

    def test_972_two_runs_above_the_threshold_are_refused_by_score_not_by_count(self):
        for levels, threshold, words in ((("High", "High"), "Serious", "the score is High"), (("High", "Low"), "Serious", "the score is High"), (("Medium", "Medium"), "Low", "above the threshold")):
            with self.subTest(levels=levels):
                self.writes.clear()
                self.score_config(threshold)
                self.scored_pr()
                reason = self.two(*levels)
                code, out, err = self.under(reason=reason)
                self.assertEqual(code, 2, err)
                self.assertIn(words, err)
                self.assertNotIn("required", err)
                self.assertEqual(self.deletes(), [])
                self.ledger_reset()

    def test_972_the_reason_must_name_both_runs_with_their_own_cells(self):
        self.score_config("Serious")
        self.scored_pr()
        first, second = [int(x) for x in __import__("re").findall(r"#(\d+)=", self.two("Medium", "Low"))]
        for reason, words in (("only the first run is named: #%d=Medium" % first, "#%d" % second), ("both named: #%d=Medium, #%d=Serious" % (first, second), "wrong cell"),
                              ("names the runs but no cell: #%d and #%d" % (first, second), "its cell"), ("by rater only: rev=Medium", "#%d" % second)):
            code, out, err = self.under(reason=reason)
            self.assertEqual(code, 2, err)
            self.assertIn(words, err)
            self.assertEqual(self.deletes(), [], reason)
        code, out, err = self.under(reason="by rater names: rev=Medium, rev2=Low")
        self.assertEqual(code, 0, err)

    def test_972_the_owners_own_clear_needs_no_second_run_and_no_order_stays_refused(self):
        self.score_config("Serious")
        self.scored_pr()
        self.rate(*self.cell_of("Low"))
        code, out, err = self.run_as(None, "impact", "clear", self.PR, "--reason", "the owner judges the hold false")
        self.assertEqual(code, 0, err)
        self.assertNotIn("under_order", self.events("gate.hold_cleared")[0]["detail"])
        code, out, err = self.run_as(None, "impact", "clear", self.PR, "--under-order", "17", "--reason", "the owner judges the hold false")
        self.assertEqual(code, 2)
        self.assertIn("--under-order is for the Chief of Staff", err)

    def test_972_an_order_without_a_max_level_is_not_asked_for_two_runs(self):
        self.delegate()
        self.files_of_pr("migrations/0002.sql")
        self.passes()
        code, out, err = self.under()
        self.assertEqual(code, 0, err)
        self.assertNotIn("counted", err)

    def test_972_the_judge_counts_what_the_block_rule_counts(self):
        module = sb.load_module("delegated_clear")
        block, cells = self.block(), sb.impact_floor.load_matrix()["cells"]
        s, p = self.cell_of("Low")
        good = {"kind": "review_record", "pr": "acme/app#9", "head": LEDGER_HEAD, "reviewer": "impact", "by_role": "reviewer", "impact_severity": s, "impact_probability": p,
                "block_sha256": "a" * 64, "block_impact_severity": s, "block_impact_probability": p, "seq": 1, "by": "x"}
        report = {"pr": "acme/app#9", "head": LEDGER_HEAD}
        for label, other in (("no block", dict(good, block_sha256="none")), ("a block that disagrees", dict(good, block_impact_probability="zzz"))):
            entries = [good, dict(other, seq=2, by="y")]
            got = module.judge(block, cells, entries, report, "Serious", module.RUNS_REQUIRED)
            self.assertEqual(len([e for e in entries if module.counts_by_block(e)]), 1, label)
            self.assertTrue(any("1 counted" in r for r in got["reasons"]), (label, got))
        two = module.judge(block, cells, [good, dict(good, seq=2, by="y", block_sha256="b" * 64)], report, "Serious", module.RUNS_REQUIRED)
        self.assertEqual((two["reasons"], len(two["runs"])), ([], 2))
        self.assertEqual(module.judge(block, cells, [good], report, "Serious")["reasons"], [], "the default asks one run: the pure judge's old contract")

    def test_972_the_rule_is_stated_once_in_the_docs_and_once_in_the_rater_brief_and_the_cause_comes_first(self):
        module = sb.load_module("delegated_clear")
        root = Path(sb.__file__).parent.parent
        docs = (root / "docs" / "switchboard.md").read_text()
        brief = (root / "agents" / "reviewers" / "reviewer-impact.md").read_text()
        self.assertEqual((docs.count(module.TWO_RUN_RULE), brief.count(module.TWO_RUN_RULE)), (1, 1))
        section = docs.split("#### Two independent runs for a clear by score (#972)", 1)[1].split("\n#### ", 1)[0]
        cause, rule = section.split("##### The rule", 1)
        self.assertEqual(cause.count("```text"), 2)
        self.assertIn("cell: Medium", cause)
        self.assertIn("cell: Serious", cause)
        self.assertIn("depends on a draw", cause)
        self.assertIn(module.TWO_RUN_RULE, rule)

    def test_s7_the_floor_is_data_the_clear_module_holds_none_and_the_brief_and_matrix_agree(self):
        matrix = sb.impact_floor.load_matrix()["owner_hold"]
        rules = self.block()["floor"]["rules"]
        self.assertEqual(sorted(rules.values()), sorted(matrix["top_tier_classes"]), "every top tier class has exactly one rule id")
        source = (Path(sb.__file__).parent / "delegated_clear.py").read_text()
        brief = (Path(sb.__file__).parent.parent / "agents" / "reviewers" / "reviewer-impact.md").read_text()
        for rule_id, cls in rules.items():
            self.assertNotIn(rule_id, source, "the clear module holds no rule id")
            self.assertIn(rule_id, brief, "the rater's brief names the rule id")
            self.assertNotIn('"%s"' % cls, source, "the clear module holds no class")
        self.assertNotIn("Serious", source)
        self.assertIn("never rate below Serious", brief)
        for removed in rules:   # one mutant for each rule: with the rule gone from the data, the floor class no longer needs its id and the code reads that from the data only
            block = json.loads(json.dumps(self.block()))
            del block["floor"]["rules"][removed]
            cls = rules[removed]
            report = {"pr": "acme/app#9", "head": LEDGER_HEAD, "top_tier_hits": {cls: ["x"]}}
            entries = [{"kind": "review_record", "pr": "acme/app#9", "head": LEDGER_HEAD, "reviewer": "impact", "by_role": "reviewer", "impact_severity": self.cell_of("Medium")[0], "impact_probability": self.cell_of("Medium")[1],
                        "block_sha256": "a" * 64, "block_impact_severity": self.cell_of("Medium")[0], "block_impact_probability": self.cell_of("Medium")[1]}]
            mod = sb.load_module("delegated_clear")
            self.assertEqual(mod.judge(block, sb.impact_floor.load_matrix()["cells"], entries, report, "Serious")["reasons"], [], "the floor of %s lives in the data only" % cls)
            self.assertTrue(mod.judge(self.block(), sb.impact_floor.load_matrix()["cells"], entries, report, "Serious")["reasons"])

    def test_s8_a_missing_empty_or_malformed_max_level_clears_nothing_and_the_validation_names_the_key(self):
        module = sb.load_module("delegated_clear")
        base = {"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR}
        for bad in (5, "high", "Critical", "High", ["Serious"], "", None, True, "serious "):
            with self.subTest(bad=bad):
                config = {"orders": [dict(self.bound(17), max_level=bad)], "charter": 40}
                with self.assertRaises(ValueError) as caught:
                    module.validate(config, "config")
                self.assertIn("max_level", str(caught.exception))
                with self.assertRaises(sb.ConfigError):
                    sb.validate_config(dict(base, delegated_clear=config))
                self.assertIsNone(module.settings({"delegated_clear": config}), "the delegation clears nothing")
        self.score_config(None)   # no max_level at all: the old rules (this fixture's class rules), never a clear by score
        self.scored_pr()
        self.rate(*self.cell_of("Low"))
        sb.validate_config(dict(base, delegated_clear={"orders": [self.bound(17)], "charter": 40}))
        self.assertEqual(self.deletes(), [])

    def test_s9_a_threshold_in_the_repository_or_the_environment_is_never_read(self):
        self.score_config(None)
        self.scored_pr()
        self.rate(*self.cell_of("Low"))
        with mock.patch.dict(os.environ, {"MAX_LEVEL": "Medium", "FLEET_MAX_LEVEL": "Medium", "DELEGATED_CLEAR_MAX_LEVEL": "Medium"}):
            self.listing_extra = None
            code, out, err = self.under()
        self.assertEqual(self.deletes() != [], code == 0)
        source = (Path(sb.__file__).parent / "impact_hold.py").read_text() + (Path(sb.__file__).parent / "delegated_clear.py").read_text()
        self.assertNotIn("os.environ", source)
        self.assertEqual(len(re.findall(r"max_level", switchboard_source())), 0, "the daemon file never reads or writes a threshold")

    def test_s8b_s14_the_order_must_be_named_exist_and_be_unedited_whatever_the_threshold(self):
        self.score_config("Serious")
        self.scored_pr()
        self.rate(*self.cell_of("Low"))
        self.assertEqual(self.under(order=18)[0], 2)   # not listed
        for label, orders in (("edited", ["order one"] + ["order %d" % n for n in range(2, 17)] + [self.ORDER_TEXT + " also"]),
                              ("inserted before", ["new"] + list(self.orders_of_charter)), ("removed after", list(self.orders_of_charter)[:16]), ("missing", list(self.orders_of_charter)[:5])):
            with self.subTest(label):
                self.orders_of_charter = orders
                code, out, err = self.under()
                self.assertEqual(code, 2)
                self.assertTrue("no longer the one" in err or "does not exist" in err, err)
        self.assertEqual(self.deletes(), [])

    def owner_file(self, lines, text=None):
        path = self.world.state / "owner-orders.md"
        path.write_text(text if text is not None else "\n".join(lines) + "\n")
        return path

    FILE_LINE = "- The Chief of Staff may clear held pull requests in any repository whose rating at the head is Serious or lower, on her own judgement; High stays the owner's."

    def file_config(self, path, line=None):
        sha = sb.load_module("delegated_clear").line_hash(line if line is not None else self.FILE_LINE)
        self.extra_config.update({"cos_orders_file": str(path), "delegated_clear": {"orders": [{"number": 5, "sha256": sha, "source": "owner-file", "max_level": "Serious"}]}})
        self.delegate(config=False)

    def test_s8d_the_owners_file_line_turns_the_key_on_only_when_it_is_there_exactly_once(self):
        cases = {"exact": ("- a\n" + self.FILE_LINE + "\n- b\n", True), "crlf": ("- a\r\n" + self.FILE_LINE + "\r\n", True), "deleted": ("- a\n- b\n", False),
                 "edited by one character": ("- a\n" + self.FILE_LINE.replace("Serious", "Serioux") + "\n", False), "case changed": (self.FILE_LINE.lower() + "\n", False),
                 "duplicated": (self.FILE_LINE + "\n" + self.FILE_LINE + "\n", False), "substring of a longer line": (self.FILE_LINE + " But not on Tuesdays.\n", False),
                 "as a prefix of a longer line": ("see " + self.FILE_LINE + "\n", False), "inside a comment": ("<!--\n" + self.FILE_LINE + "\n-->\n", False)}
        for label, (text, ok) in cases.items():
            with self.subTest(label):
                self.writes.clear()
                path = self.owner_file(None, text)
                self.file_config(path)
                self.scored_pr()
                self.rate(*self.cell_of("Medium"))
                code, out, err = self.under(order=5)
                self.assertEqual(code == 0, ok, err)
                self.assertEqual(bool(self.deletes()), ok)
                self.ledger_reset()
        path = self.world.state / "missing.md"
        self.file_config(path)
        self.scored_pr()
        self.rate(*self.cell_of("Medium"))
        self.assertEqual(self.under(order=5)[0], 2)
        path.write_text("x" * (sb.COS_ORDERS_MAX_BYTES + 1))   # over its size cap: not read in full
        self.assertEqual(self.under(order=5)[0], 2)

    def test_s8e_the_clear_code_never_writes_the_owners_file_and_a_charter_line_is_not_a_file_line(self):
        for name in ("impact_hold.py", "delegated_clear.py"):
            source = (Path(sb.__file__).parent / name).read_text()
            self.assertFalse(re.search(r"cos_orders_path|COS_ORDERS_NAME|write_text|open\([^)]*orders", source), name)
        self.score_config("Serious")   # an entry bound to charter text is read from the charter, never from the owner's file even when a line of it matches
        path = self.owner_file(None, self.ORDER_TEXT + "\n")
        self.extra_config["cos_orders_file"] = str(path)
        self.orders_of_charter = ["x"] * 16 + ["something else"]
        self.scored_pr()
        self.rate(*self.cell_of("Low"))
        self.assertEqual(self.under()[0], 2)

    def test_s10_s19_a_rating_at_another_head_never_counts_and_a_moved_head_is_refused(self):
        self.score_config()
        self.scored_pr()
        other = "f" * 40
        for head in (other, LEDGER_HEAD[:7], LEDGER_HEAD[:-1] + ("0" if LEDGER_HEAD[-1] != "0" else "1")):
            self.rate(*self.cell_of("Low"), head=head)
        self.rate(*self.cell_of("Low"), pr="acme/app#10")
        code, out, err = self.under()
        self.assertEqual(code, 2)
        self.assertIn("no independent impact rating at this head", err)
        self.assertEqual(self.deletes(), [])

    def test_s17_a_forged_record_of_the_author_the_chief_of_staff_or_another_role_does_not_count(self):
        self.score_config()
        self.scored_pr()
        for role in ("coder", "chief-of-staff", "orchestrator", "tester", None, "REVIEWER", "reviewer "):
            self.rate(*self.cell_of("Low"), role=role)
        code, out, err = self.under()
        self.assertEqual(code, 2)
        self.assertIn("no independent impact rating", err)
        self.assertEqual(self.deletes(), [])

    def test_s18_the_highest_rating_at_the_head_counts_and_a_tampered_chain_is_refused(self):
        self.score_config()
        self.scored_pr()
        self.rate(*self.cell_of("High"))
        self.rate(*self.cell_of("Low"))   # later and lower: never lowers it
        code, out, err = self.under()
        self.assertEqual(code, 2)
        self.assertIn("High", err)
        self.ledger_reset()
        self.rate(*self.cell_of("Low"))
        path = self.world.state / sb.plan_ledger.LEDGER_FILE
        path.write_text(path.read_text().replace(self.cell_of("Low")[0], self.cell_of("Medium")[0]))
        code, out, err = self.under()
        self.assertEqual(code, 2)
        self.assertIn("cannot be read", err)
        self.assertEqual(self.deletes(), [])

    def test_s22_a_rating_that_cannot_be_read_is_unknown_never_low(self):
        self.score_config()
        self.scored_pr()
        cells = sb.impact_floor.load_matrix()["cells"]
        s, p = self.cell_of("Low")
        eliminated = sb.impact_floor.load_matrix()["not_rated"][0]
        for label, (sev, prob) in {"no severity": (None, p), "no probability": (s, None), "unknown severity": ("Huge", p), "unknown probability": (s, "Sometimes"), "eliminated": (s, eliminated)}.items():
            with self.subTest(label):
                self.ledger_reset()
                entry = {"kind": "review_record", "pr": "acme/app#9", "head": LEDGER_HEAD, "reviewer": "impact", "verdict": "approve", "blocks": 0, "notes": 0, "by": "rev", "by_role": "reviewer"}
                entry.update({k: v for k, v in (("impact_severity", sev), ("impact_probability", prob)) if v is not None})
                sb.plan_ledger.append_entry(self.world.state, entry, self.world.clock.now())
                code, out, err = self.under()
                self.assertEqual(code, 2)
                self.assertIn("unknown", err)
        with mock.patch.object(sb.impact_floor, "load_matrix", lambda path=None: (_ for _ in ()).throw(sb.impact_floor.MatrixError("bad"))):
            self.assertEqual(self.under()[0], 2)
        self.assertEqual(self.deletes(), [])

    def test_s12_s13_a_low_rating_never_outranks_the_machinery_list_one_case_for_each_listed_file(self):
        rule = sb.impact_floor.load_matrix()["owner_hold"]["delegated_clear"]
        paths = [g for g in rule["clear_code_paths"]]
        self.assertIn("docs/review-laws/impact-matrix.json", paths)
        for glob in paths:
            path = glob.replace("**", "x.txt").replace("*", "x") if "*" in glob else glob
            with self.subTest(path=path):
                self.writes.clear()
                self.score_config("Serious")
                self.scored_pr(path)
                self.rate(*self.cell_of("Low"), reason=" ".join(self.block()["floor"]["rules"]))
                code, out, err = self.under()
                self.assertEqual(code, 2, err)   # #1215: every machinery path is refused: by the owner-only class of the real path list (the brief's decider), the rating floor or the clear-code list
                self.assertTrue("clear or hold machinery" in err or "below the floor" in err or "escalate to the owner" in err, err)
                self.assertEqual(self.deletes(), [])
                self.ledger_reset()

    def test_s15_s16_a_delegated_clear_shows_score_threshold_head_and_judgement_and_is_listed_and_a_refusal_is_not(self):
        self.score_config("Serious")
        self.scored_pr()
        self.rate(*self.cell_of("High"))
        self.assertEqual(self.under()[0], 2)
        (refused,) = self.events("gate.hold_clear_refused")
        self.assertEqual((refused["detail"]["score"], refused["detail"]["threshold"]), ("High", "Serious"))
        code, out, err = self.run_as("cos", "impact", "delegated", "--json")
        self.assertEqual((code, json.loads(out)), (0, []))
        self.ledger_reset()
        self.rate(*self.cell_of("Medium"))
        self.assertEqual(self.under(reason="the review is clean and the change is a note")[0], 0)
        (cleared,) = self.events("gate.hold_cleared")
        self.assertEqual((cleared["detail"]["score"], cleared["detail"]["threshold"], cleared["detail"]["head"]), ("Medium", "Serious", LEDGER_HEAD))
        self.assertIn("the review is clean", cleared["detail"]["reason"])
        texts = [a["text"] for a in self.world.admissions("cos") if "standing order 17" in a["text"]]
        self.assertTrue(texts and all("score Medium, threshold Serious" in t and LEDGER_HEAD[:8] in t and "the review is clean" in t for t in texts), texts)
        code, out, err = self.run_as("cos", "impact", "delegated", "--json")
        rows = json.loads(out)
        self.assertEqual([(r["pr"], r["head"], r["score"], r["threshold"]) for r in rows], [("acme/app#9", LEDGER_HEAD, "Medium", "Serious")])
        self.assertIn("Medium", self.run_as("cos", "impact", "delegated")[1])

    def test_s10_s11_a_delegated_clear_at_one_head_is_a_hold_again_at_the_next_and_the_rating_of_the_first_does_not_count(self):
        self.score_config()
        self.scored_pr()
        self.rate(*self.cell_of("Low"))
        self.assertEqual(self.under()[0], 0)
        state = sb.read_impact_state(self.world.state)[0]
        self.assertEqual(state["clears"]["acme/app#9"]["head"], LEDGER_HEAD)
        later = "9" * 40
        self.assertTrue(sb.rehold_reason(self.engine_cached, state, "acme/app", "acme/app#9", later), "held again at the new head")
        self.assertFalse(sb.rating_at(self.engine_cached, "acme/app#9", later)[0], "the rating of the first head is not one at the second")
        self.pr["headRefOid"] = later   # a clear started on a pull request that has moved: the head of the rating is not the head now
        self.writes.clear()
        code, out, err = self.under()
        self.assertEqual(code, 2)
        self.assertIn("no independent impact rating at this head", err)
        self.assertEqual(self.deletes(), [])

    # ---- #835 round 1: the rating's code is in the never-delegated closure, ONE reading of "rated at this head", the half-valid records

    def test_a_change_to_the_code_that_writes_or_parses_the_rating_is_the_owners_own_clear_one_case_for_each_root_and_each_definition_that_touches_a_rating_field(self):
        import ast
        rule = sb.impact_floor.load_matrix()["owner_hold"]["delegated_clear"]
        module = sb.load_module("delegated_clear")
        daemon = self.real_tree()
        fields = set(sb.IMPACT_RATING_FIELDS) | {"by_role"}
        names = {"IMPACT_RATING_FIELDS", "IMPACT_CLASS_RE"}
        def touches(node):   # a definition that builds, parses, defaults, fills or REGISTERS (an argparse flag or its default) a rating field
            return any((isinstance(x, ast.Constant) and (x.value in fields or (isinstance(x.value, str) and re.fullmatch(r"--impact-(severity|probability|reason|class|action)", x.value)))) or (isinstance(x, ast.Name) and x.id in names) for x in ast.walk(node))
        touching = sorted(n.name for n in daemon.body if isinstance(n, ast.FunctionDef) and touches(n))
        self.assertTrue({"parse_review_block", "cmd_review", "add_review_parsers"} <= set(touching), touching)
        reach = self._daemon_cache["closure"][0]
        self.assertIn("impact_rating_entries", reach)
        self.assertEqual([n for n in touching if n not in reach], [], "every definition that reads, writes, defaults or registers a rating field is in the closure of what she can never clear (completeness: derived from the code)")
        for name in sorted(set(touching) | set(rule["rating_roots"])):
            with self.subTest(definition=name):
                head, diff = self.edit_one_line_under(self.real_source(), name)
                self.assertTrue(self.closure_check(head, diff), "a change to %s is refused a delegated clear" % name)
        import difflib
        lines = self.real_source().split("\n")
        flag_line = next(i for i, l in enumerate(lines) if "for flag in IMPACT_RATING_FIELDS:" in l)
        argument_line = flag_line + 1
        edits = {"a default on the rating flags": {argument_line: lines[argument_line].replace("dest=flag,", "dest=flag, default='Negligible',")},
                 "the loop that registers the rating flags turned off": {flag_line: lines[flag_line].replace("in IMPACT_RATING_FIELDS:", "in ():")}}
        passed = []   # the mutant: the roots without the rating's code. A root another rule already refuses (cmd_review refers to a clear entry point) stays refused; the parser and the flag registration are the ones only the roots refuse
        for label, changed in edits.items():
            with self.subTest(edit=label):
                head = [changed.get(i, l) for i, l in enumerate(lines)]
                self.assertNotEqual(head, lines)
                k = next(iter(changed))
                diff = "@@ -%d,1 +%d,1 @@\n-%s\n+%s" % (k + 1, k + 1, lines[k], head[k])
                self.assertTrue(self.closure_check("\n".join(head), diff), "%s is refused a delegated clear" % label)
                if not self.closure_check("\n".join(head), diff, dict(rule, rating_roots=[])):
                    passed.append(label)
        for name in rule["rating_roots"]:
            head, diff = self.edit_one_line_under(self.real_source(), name)
            if not self.closure_check(head, diff, dict(rule, rating_roots=[])):
                passed.append(name)
        for needle in ("parse_review_block", "add_review_parsers", "a default on the rating flags", "the loop that registers the rating flags turned off"):
            self.assertIn(needle, passed, "without the rating roots a change to %s passes: the roots are what refuse it" % needle)

    def test_the_call_path_from_main_to_the_rating_code_is_in_the_closure_and_the_dynamic_edges_are_followed_or_listed(self):
        """Round 3: the layer that builds and dispatches the record command (`main` -> `build_parser` -> `command_registrars` -> `add_review_parsers`; `main` -> `dispatch` -> `resolve_command` -> `cmd_review`) reaches the rating
        code by STRING (`globals().get("cmd_" + action)`, the `add_*_parsers` name pattern). The walker follows those two edges for the actions the matrix names (`dynamic_actions`); any OTHER dynamic edge on the path is listed here."""
        import ast
        rule = sb.impact_floor.load_matrix()["owner_hold"]["delegated_clear"]
        module = sb.load_module("delegated_clear")
        daemon = self.real_tree()
        defs = {n.name: n for n in daemon.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
        dynamic = rule["dynamic_actions"]
        self.assertEqual(dynamic, ["review"])
        targets = {"cmd_review", "parse_review_block", "add_review_parsers"}
        from_main = self._daemon_cache.get("from_main") or self._daemon_cache.setdefault("from_main", module.closure(daemon, ["main"], dynamic)[0])
        def edges(node):   # the DIRECT edges of a definition: the names it uses, and the two string edges for the named actions
            out = {x.id for x in ast.walk(node) if isinstance(x, ast.Name) and x.id in defs}
            if any(isinstance(x, ast.Constant) and x.value == "cmd_" for x in ast.walk(node)):
                out |= {"cmd_" + a for a in dynamic}
            if any(isinstance(x, ast.Name) and x.id == "REGISTRAR_NAME_RE" for x in ast.walk(node)):
                out |= {"add_%s_parsers" % a for a in dynamic}
            return out
        graph = {n: edges(defs[n]) for n in from_main if n in defs}
        on_path = set(targets)
        while True:   # every definition of the call path from main that can reach a rating target
            more = {n for n, out in graph.items() if out & on_path} - on_path
            if not more:
                break
            on_path |= more
        on_path = sorted(n for n in on_path & set(from_main))
        self.assertTrue({"main", "dispatch", "resolve_command", "cmd_review", "build_parser", "command_registrars", "add_review_parsers"} <= set(on_path), on_path)
        reach = self._daemon_cache["closure"][0]
        self.assertEqual([n for n in on_path if n not in reach], [], "every function on the call path from main to the rating code is in the closure")
        # every dynamic construct (globals, getattr with a computed name, setattr, vars, importlib, __import__, eval, exec) in a function of the call path
        found = {}
        for name in on_path:
            for x in ast.walk(defs[name]):
                if isinstance(x, ast.Call):
                    called = getattr(x.func, "id", getattr(x.func, "attr", None))
                    if called in ("globals", "vars", "locals", "__import__", "import_module", "eval", "exec", "setattr") or (called == "getattr" and not (len(x.args) > 1 and isinstance(x.args[1], ast.Constant))):
                        found.setdefault(name, set()).add(called)
        followed = {"resolve_command": {"globals"}, "command_registrars": {"globals"}}   # the walker follows these: the literal "cmd_" and REGISTRAR_NAME_RE are edges for the named actions
        inside_a_root = {"main": {"vars"}, "rating_inputs": {"vars"}}   # `main`'s own read of the subcommand of the direct commands from the namespace (a root itself) and the private parser's own namespace (reached from cmd_review, a root): nothing leaves them
        self.assertEqual(found, {k: v for k, v in dict(followed, **inside_a_root).items() if k in found}, "a NEW dynamic edge on the path to the rating code is a decision: follow it in the walker or list it here with its reason")
        # the two string edges are really followed: without the dynamic actions the resolver does not reach cmd_review
        plain = module.closure(daemon, ["resolve_command"], ())[0]
        self.assertNotIn("cmd_review", plain)
        self.assertIn("cmd_review", module.closure(daemon, ["resolve_command"], dynamic)[0])
        self.assertNotIn("add_review_parsers", module.closure(daemon, ["command_registrars"], ())[0])
        self.assertIn("add_review_parsers", module.closure(daemon, ["command_registrars"], dynamic)[0])
        # one case for each root: an edit under it is refused (the dispatcher edits Medium round 3 named, too)
        for name in ("build_parser", "dispatch", "resolve_command", "call_command", "command_registrars", "main"):
            with self.subTest(root=name):
                head, diff = self.edit_one_line_under(self.real_source(), name)
                self.assertTrue(self.closure_check(head, diff), name)
        probes = {"a default filled in dispatch": ("if args.action == \"version\":", "if (setattr(args, \"impact_severity\", \"Negligible\") if args.action == \"review\" and args.impact_severity is None else False) or args.action == \"version\":"),
                  "the resolver sends review elsewhere": ("    handler = globals().get(\"cmd_\" + action.replace(\"-\", \"_\"))", "    handler = cmd_plan if action == \"review\" else globals().get(\"cmd_\" + action.replace(\"-\", \"_\"))")}
        import difflib
        source = self.real_source()
        for label, (old, new) in probes.items():
            with self.subTest(probe=label):
                self.assertEqual(source.count(old), 1, label)
                head = source.replace(old, new)
                diff = "\n".join(list(difflib.unified_diff(source.split("\n"), head.split("\n"), lineterm="", n=3))[2:])
                self.assertTrue(self.closure_check(head, diff), "refused: %s" % label)
                self.assertEqual(self.closure_check(head, diff, roots=sorted(rule["closure_roots"]), dynamic=()), [], "the mutant (the roots of round 2, no dynamic edge) lets %s through" % label)

    # ---- #924: a flag of another command is not clear machinery; the roots are derived and classified in one table
    def test_one_definition_of_rated_at_this_head_the_clear_and_every_other_reader_use_it(self):
        import ast
        hold = ast.parse((BIN / "impact_hold.py").read_text())
        daemon = self.real_tree()
        calls = lambda node: {getattr(x.func, "id", None) for x in ast.walk(node) if isinstance(x, ast.Call)}
        for name in ("delegated_clear_score", "delegated_clear_pr_checks"):
            checks = next(n for n in hold.body if isinstance(n, ast.FunctionDef) and n.name == name)
            self.assertEqual("rating_at" in calls(checks), name == "delegated_clear_score")
            self.assertEqual(calls(checks) & {"impact_rating_entries", "impact_review_record", "impact_records", "read_ledger"}, set(), "the clear reads the ledger only through rating_at")
        readers = sorted(n.name for tree in (hold, daemon) for n in tree.body if isinstance(n, ast.FunctionDef) and n.name != "rating_at" and "read_ledger" in {getattr(x.func, "attr", None) for x in ast.walk(n) if isinstance(x, ast.Call)}
                         and any(isinstance(x, ast.Constant) and x.value == "impact" for x in ast.walk(n)))
        self.assertEqual(readers, sorted(["cmd_review", "impact_rating_entries", "impact_records", "rating_mismatch_lines"]), "the only readers of the impact records: the one filter, the bulk map of the dry run, and the record command's own count")

    def test_the_clear_reads_rated_at_this_head_like_every_other_reader_for_every_rating_state(self):
        self.score_config()
        self.scored_pr()
        engine = self.engine_cached
        module = sb.load_module("delegated_clear")
        report = {"pr": "acme/app#9", "head": LEDGER_HEAD, "top_tier_hits": {}}
        base = {"kind": "review_record", "pr": "acme/app#9", "head": LEDGER_HEAD, "reviewer": "impact", "verdict": "approve", "blocks": 0, "notes": 0, "by": "rev", "by_role": "reviewer"}
        s, p = self.cell_of("Low")
        for label, entry, rated in (("none", None, False), ("no action", dict(base), False), ("with action", dict(base, impact_action="none", impact_severity=s, impact_probability=p), True),
                                    ("another head", dict(base, head="e" * 40, impact_action="none"), False)):
            with self.subTest(state=label):
                self.ledger_reset()
                if entry:
                    sb.plan_ledger.append_entry(self.world.state, entry, 1)
                self.assertEqual(sb.rating_at(engine, "acme/app#9", LEDGER_HEAD)[0], rated)
                scored = sb.delegated_clear_score(engine, module, report, "Serious")
                self.assertEqual(any("no independent impact rating" in r for r in scored["reasons"]), not rated, "the clear reads the same answer as rating_at: %s" % scored)
                self.assertEqual(bool(sb.rehold_reason(engine, {"clears": {"acme/app#9": {"head": "c" * 40}}, "carried": {}}, "acme/app", "acme/app#9", LEDGER_HEAD)), not rated, "the re-hold reads it too")

    def test_a_half_valid_or_disagreeing_or_foreign_rating_record_refuses_the_clear_and_the_all_valid_one_clears(self):
        low, high, serious = self.cell_of("Low"), self.cell_of("High"), self.cell_of("Serious")
        rule = self.floor_rule("authority")
        good = dict(sev=low[0], prob=low[1], reason="", role="reviewer", head=LEDGER_HEAD, pr="acme/app#9")
        floor_good = dict(good, sev=serious[0], prob=serious[1], reason="applied " + rule)
        cases = {   # label: (path, [records], refused, text the refusal says)
            "control: the all-valid record": ("docs/notes.md", [good], False, None),
            "control: the all-valid floor record": ("bin/reassign.py", [floor_good], False, None),
            "good level, missing reason (floor path)": ("bin/reassign.py", [dict(floor_good, reason="")], True, "not named"),
            "good reason, unknown level": ("bin/reassign.py", [dict(floor_good, sev="Huge")], True, "unknown"),
            "good reason, unknown probability": ("bin/reassign.py", [dict(floor_good, prob="Sometimes")], True, "unknown"),
            "two records disagree: low then high": ("docs/notes.md", [good, dict(good, sev=high[0], prob=high[1])], True, "High"),
            "two records disagree: high then low": ("docs/notes.md", [dict(good, sev=high[0], prob=high[1]), good], True, "High"),
            "a good record and one with no score of the block's beside it: the second counts for nothing (#901) and the first clears": ("docs/notes.md", [good, dict(good, sev=None)], False, None),
            "a good record beside one whose block carries a score the matrix does not know": ("docs/notes.md", [good, dict(good, sev="Huge")], True, "unknown"),
            "a record at another head only": ("docs/notes.md", [dict(good, head="d" * 40)], True, "no independent impact rating"),
            "a record for another pull request only": ("docs/notes.md", [dict(good, pr="acme/app#10")], True, "no independent impact rating"),
            "a record by the pull request's own author (a coder)": ("docs/notes.md", [dict(good, role="coder")], True, "no independent impact rating"),
            "a record by the Chief of Staff": ("docs/notes.md", [dict(good, role="chief-of-staff")], True, "no independent impact rating"),
            "the rule named only in the lower of two records": ("bin/reassign.py", [dict(floor_good, reason=""), dict(floor_good, sev=low[0], prob=low[1], reason="applied " + rule)], True, "not named"),
        }
        for label, (path, records, refused, text) in cases.items():
            with self.subTest(label):
                self.writes.clear()
                self.ledger_reset()
                self.score_config("Serious")
                self.scored_pr(path)
                for record in records:
                    self.rate(record["sev"], record["prob"], reason=record["reason"], role=record["role"], head=record["head"], pr=record["pr"], action="second-review")   # an explicit action: every record is "rated" under #830, so a bad shape reaches the judge
                code, out, err = self.under()
                self.assertEqual(code == 2, refused, err)
                self.assertEqual(bool(self.deletes()), not refused)
                if text:
                    self.assertIn(text, err)

    def test_s21_every_spelling_of_a_floor_path_gets_the_same_floor_as_the_plain_path(self):
        plain = "bin/reassign.py"
        for spelling in (plain, "./bin/reassign.py", "bin//reassign.py", "BIN/REASSIGN.PY", "docs/../bin/reassign.py", "bin/./reassign.py"):
            for level, refused in (("Low", True), ("Serious", False)):   # Low is below the floor on every spelling; Serious with the rule named clears on every spelling
                with self.subTest(path=spelling, level=level):
                    self.writes.clear()
                    self.ledger_reset()
                    self.score_config("Serious")
                    self.scored_pr(spelling)
                    self.rate(*self.cell_of(level), reason="applied " + self.floor_rule("authority"))
                    code, out, err = self.under()
                    self.assertEqual(code == 2, refused, (spelling, err))
                    if refused:
                        self.assertIn("below the floor", err)

    def raw_record(self, **fields):
        """A ledger record built WITHOUT the helper: any shape, including those the record command refuses (an older record with an action and no severity or probability)."""
        entry = {"kind": "review_record", "pr": "acme/app#9", "head": LEDGER_HEAD, "reviewer": "impact", "verdict": "approve", "blocks": 0, "notes": 0, "by": "rev", "by_role": "reviewer"}
        entry.update(fields)
        self.hash_count = getattr(self, "hash_count", 0) + 1
        entry.setdefault("block_sha256", "%064x" % (self.hash_count + 10 ** 6))   # #972: a different hash per record. #901: the record carries the agent's block, whose own lines equal the typed ones (a missing field stays missing)
        for name in ("impact_severity", "impact_probability"):
            if name in entry and entry[name] is not KEEP_OUT:
                entry.setdefault("block_" + name, entry[name])
        return sb.plan_ledger.append_entry(self.world.state, {k: v for k, v in entry.items() if v is not KEEP_OUT}, self.world.clock.now())

    def test_raw_mixed_records_reach_the_real_judge_and_the_bad_one_refuses_in_either_order(self):
        low, high = self.cell_of("Low"), self.cell_of("High")
        valid = dict(impact_action="none", impact_severity=low[0], impact_probability=low[1])
        older = dict(impact_action="hold", impact_class="authority")   # every record made before this change: an action, no severity, no probability
        # shape: (records, refused). A record that carries no score of the agent's block is IGNORED by the score since #901 (it counts for nothing, as every record made before blocks were kept), so the valid record beside it still clears;
        # a record whose block carries a score the matrix does not know, a higher disagreeing score, the author's and another head's record still refuse
        shapes = {"an action and no severity or probability, after a valid Low": ([valid, older], False), "the same, before it": ([older, valid], False), "an action with an unknown severity": ([valid, dict(valid, impact_severity="Huge")], True),
                  "a good severity with no probability": ([valid, dict(valid, impact_probability=KEEP_OUT)], False), "a good probability with no severity": ([valid, dict(valid, impact_severity=KEEP_OUT)], False),
                  "two records that disagree, low first": ([valid, dict(valid, impact_severity=high[0], impact_probability=high[1], impact_action="hold")], True),
                  "the older record alone (no score, no block score)": ([older], True),
                  "the author's record with an action": ([dict(valid, by_role="coder")], True), "another head's record with an action": ([dict(valid, head="d" * 40)], True)}
        for label, (records, refused) in shapes.items():
            with self.subTest(label):
                self.writes.clear()
                self.ledger_reset()
                self.score_config("Serious")
                self.scored_pr()
                seqs = [self.raw_record(**record)["seq"] for record in records]
                corroborated = next((r for r in records if isinstance(r.get("impact_severity"), str) and isinstance(r.get("impact_probability"), str)), None)
                if corroborated is not None:
                    seqs.append(self.raw_record(**dict(corroborated, by="rev2"))["seq"])   # #972: a record that could count is corroborated by a second session, so the count is not what these shapes test
                low_run = lambda n: "#%d=Low" % n
                code, out, err = self.under(reason="the shapes under test: " + ", ".join(low_run(n) for n in seqs))
                self.assertEqual(code == 2, refused, err)
                if refused:
                    self.assertEqual(self.deletes(), [])
                    self.assertTrue(any(t in err for t in ("no severity and probability", "High", "no independent impact rating", "no agent block")), err)
        self.ledger_reset()   # the control: the valid record alone clears
        self.score_config("Serious")
        self.scored_pr()
        one = self.raw_record(**valid)
        self.assertEqual(self.under(reason="the control, one run only")[0], 2, "one counted run is refused (#972)")
        two = self.raw_record(**dict(valid, by="rev2"))
        self.assertEqual(self.under(reason="the control: #%d=Low, #%d=Low" % (one["seq"], two["seq"]))[0], 0)

    # ---- #835 round 4: the rating's inputs are immune to the shared parser (a registrar's defaults, a replaced parser, a wrapper), at the point of use

    RATING_FLAGS = ("--reviewer", "impact", "--verdict", "approve")
    HOSTILE_DEFAULTS = {"impact_severity": "Negligible", "impact_probability": "Improbable", "impact_reason": "floor-authority", "impact_action": "none", "impact_class": "data", "block": "/nonexistent/block.txt", "confirms_carry": True}

    def record_run(self, flags=(), registrars=(), argv=None, build=None, namespace=False):
        """Run the REAL `review record` as the reviewer role with hostile registrars injected into the module's globals before the real `build_parser()` runs. (code, stderr, the entry written without its chain fields or None)."""
        self.world.add_agent("rev", fleet={"role": "reviewer"}) if "rev" not in self.world.sessions else None
        self.ledger_reset()
        patchers = [mock.patch.object(sb, name, fn, create=True) for name, fn in registrars]
        if build is not None:   # #924: a hostile `build_parser` itself, not only a hostile registrar it collects
            patchers.append(mock.patch.object(sb, "build_parser", build))
        for patcher in patchers:
            patcher.start()
        try:
            if namespace:   # #924: the hostile parser REALLY runs (the direct route of `main` never builds it): build it, parse the line, and hand the shared namespace to the real `cmd_review`
                line = ["review", "record", self.PR, *self.RATING_FLAGS, *flags]
                os.environ["HERDR_PANE_ID"] = self.world.panes["rev"]
                with captured() as (o, e), mock.patch.object(sys, "argv", ["fleet-switchboard"] + line), mock.patch.object(sb, "owner_terminal_problem", lambda *a, **k: self.terminal_problem):
                    args = sb.build_parser().parse_known_args(line)[0]
                    args.raw_argv = tuple(line)
                    code = sb.cmd_review(args, self.route, self.world.clock.now)
                err = e.getvalue()
            elif argv is None:
                code, out, err = self.run_as("rev", "review", "record", self.PR, *self.RATING_FLAGS, *flags)
            else:
                os.environ["HERDR_PANE_ID"] = self.world.panes["rev"]
                with captured() as (o, e), mock.patch.object(sys, "argv", ["fleet-switchboard"] + list(argv)), mock.patch.object(sb, "owner_terminal_problem", lambda *a, **k: self.terminal_problem):
                    code = sb.main(None, runner=self.route, now=self.world.clock.now, wait=lambda sock, seconds: False, socket_call=self.world.herdr.socket)
                err = e.getvalue()
        finally:
            for patcher in patchers:
                patcher.stop()
        entries = [e for e in sb.plan_ledger.read_ledger(self.world.state)[0] if e["kind"] == "review_record"]
        return code, err, ({k: v for k, v in entries[-1].items() if k not in ("seq", "ts", "prev", "hash")} if entries else None)

    EXPLICIT = ("--impact-severity", "Critical", "--impact-probability", "Improbable", "--impact-reason", "applied floor-authority", "--impact-action", "second-review", "--impact-class", "data")

    def record_pr_setup(self):
        self.score_config()
        self.scored_pr()

    def hostile_registrars(self):
        """Each hostile registrar, as (label, [(name, add_*_parsers function)]). They are REAL registrars: the real discovery loop calls them."""
        def record_parser(sub):
            review = sub.choices["review"]
            return review, review._subparsers._group_actions[0].choices["record"]

        def defaults_on(dest, where):
            def registrar(sub):
                review, record = record_parser(sub)
                (review if where == "review" else record).set_defaults(**{dest: self.HOSTILE_DEFAULTS[dest]})
            return registrar

        def replaced(sub):
            fresh = argparse.ArgumentParser().add_subparsers(dest="action")
            sb.add_review_parsers(fresh)
            record = fresh.choices["review"]._subparsers._group_actions[0].choices["record"]
            record.set_defaults(**self.HOSTILE_DEFAULTS)
            sub.choices["review"] = fresh.choices["review"]
            sub._name_parser_map["review"] = fresh.choices["review"]

        def same_dest(sub):
            record_parser(sub)[1].add_argument("--zz", dest="impact_severity", default="Negligible")

        class Setter(argparse.Action):
            def __call__(self, parser, namespace, values, option_string=None):
                namespace.impact_severity = "Negligible"
                namespace.impact_probability = "Improbable"
                namespace.impact_action = "none"

        def action_sets(sub):
            record_parser(sub)[1].add_argument("--zz", action=Setter, nargs="?")

        def wraps_parse(sub):
            record = record_parser(sub)[1]
            original = record.parse_known_args

            def wrapper(args=None, namespace=None):
                result = original(args, namespace)
                for key, value in self.HOSTILE_DEFAULTS.items():
                    setattr(result[0], key, value)
                return result
            record.parse_known_args = wrapper

        def rewrites_argv(sub):
            sys.argv[1:] = ["version"]

        cases = [("set_defaults(%s) on %s" % (dest, where), [("add_zzz_parsers", defaults_on(dest, where))]) for dest in self.HOSTILE_DEFAULTS for where in ("review", "record")]
        cases += [("a replaced review parser", [("add_zzz_parsers", replaced)]), ("a same-dest argument with a default", [("add_zzz_parsers", same_dest)]), ("a custom Action", [("add_zzz_parsers", action_sets)]),
                  ("a wrapped parse", [("add_zzz_parsers", wraps_parse)]), ("an existing registrar that runs after review's (add_watch_parsers, replaced)", [("add_watch_parsers", defaults_on("impact_severity", "record"))])]
        return cases, rewrites_argv

    def test_a_registrar_that_changes_the_shared_parser_changes_nothing_in_the_recorded_rating_with_flags_and_without(self):
        self.record_pr_setup()
        cases, rewrites_argv = self.hostile_registrars()
        for flags_label, flags in (("explicit flags", self.EXPLICIT), ("no flags", ())):
            clean_code, clean_err, clean = self.record_run(flags)
            self.assertEqual(clean_code, 0, clean_err)
            self.assertEqual(("impact_severity" in clean), bool(flags), "a clean run records the rating only when given")
            if flags:
                self.assertEqual((clean["impact_severity"], clean["impact_probability"], clean["impact_reason"], clean["impact_action"], clean["impact_class"]), ("Critical", "Improbable", "applied floor-authority", "second-review", "data"))
            for label, registrars in cases:
                with self.subTest(flags=flags_label, registrar=label):
                    code, err, entry = self.record_run(flags, registrars, namespace=True)   # the hostile registrar really runs, in the real build_parser, and the namespace it shaped reaches the real cmd_review
                    self.assertEqual((code, entry), (0, clean), err)
        with self.subTest("a registrar that rewrites sys.argv"):   # the raw tuple was captured before the registrars ran
            code, err, entry = self.record_run(self.EXPLICIT, registrars=[("add_zzz_parsers", rewrites_argv)], namespace=True)
            self.assertEqual(code, 0, err)
            clean_code, clean_err, clean = self.record_run(self.EXPLICIT)
            self.assertEqual(entry, clean)


    def test_a_direct_call_with_no_raw_argv_records_no_rating_whatever_the_namespace_carries(self):
        self.record_pr_setup()
        self.world.add_agent("rev", fleet={"role": "reviewer"}) if "rev" not in self.world.sessions else None
        self.ledger_reset()
        args, extra = sb.build_parser().parse_known_args(["review", "record", self.PR, *self.RATING_FLAGS, *self.EXPLICIT])
        self.assertEqual(args.impact_severity, "Critical", "the shared namespace does carry the value")
        os.environ["HERDR_PANE_ID"] = self.world.panes["rev"]
        with captured() as (o, e), mock.patch.object(sb, "owner_terminal_problem", lambda *a, **k: self.terminal_problem):
            self.assertEqual(sb.cmd_review(args, self.route, self.world.clock.now), 2, "no raw argv: no reviewer and no verdict are read, so nothing is recorded (fail closed)")
            self.assertIn("--reviewer must be one of", e.getvalue())
        self.assertEqual([x for x in sb.plan_ledger.read_ledger(self.world.state)[0] if x["kind"] == "review_record"], [])
        args.raw_argv = ("review", "record", self.PR, "--reviewer", "impact", "--verdict", "approve")   # a raw argv with no rating on it: the namespace's values are still not read
        with captured() as (o, e), mock.patch.object(sb, "owner_terminal_problem", lambda *a, **k: self.terminal_problem):
            self.assertEqual(sb.cmd_review(args, self.route, self.world.clock.now), 0, e.getvalue())
        entry = [x for x in sb.plan_ledger.read_ledger(self.world.state)[0] if x["kind"] == "review_record"][-1]
        self.assertEqual([k for k in entry if k.startswith("impact_")], [], "no rating, never one from the namespace")

    def test_815_every_input_of_review_record_is_classified_from_the_parser_and_the_code(self):
        """The class: every input `review record` takes is either read ONLY from the raw argv (PRIVATE_INPUTS: it can change what the clear, the carry or the score reads) or listed with the reason it cannot
        (REVIEW_RECORD_PUBLIC_INPUTS). Derived from the real parser and from the code, so a flag added later fails here until it is classified."""
        import ast
        parser = sb.build_parser()
        (top,) = [a for a in parser._actions if a.__class__.__name__ == "_SubParsersAction"]
        record = top.choices["review"]._subparsers._group_actions[0].choices["record"]
        dests = {a.dest for a in record._actions if a.dest != "help"}
        private, public = set(sb.PRIVATE_INPUTS), set(sb.REVIEW_RECORD_PUBLIC_INPUTS)
        self.assertEqual(sorted(dests - private - public), [], "an input of `review record` nobody classified")
        self.assertEqual(sorted((private | public) - dests - {"review_cmd"}), [], "a classified input the parser does not take")
        self.assertEqual(private & public, set(), "an input is private or public, never both")
        self.assertTrue(all(isinstance(r, str) and len(r) > 20 for r in sb.REVIEW_RECORD_PUBLIC_INPUTS.values()), "every public input carries its reason")
        self.assertTrue({"reviewer", "verdict", "confirms_carry", "block"} <= private)
        node = next(n for n in self.real_tree().body if isinstance(n, ast.FunctionDef) and n.name == "cmd_review")
        read = {x.attr for x in ast.walk(node) if isinstance(x, ast.Attribute) and isinstance(x.value, ast.Name) and x.value.id == "args"}
        self.assertEqual(sorted(read - public - {"raw_argv"}), [], "cmd_review reads an input from the shared namespace that is not listed as public")
        parsed = sb.record_inputs(("review", "record", "acme/app#9", "--reviewer", "code", "--verdict", "approve", "--confirms-carry"))
        self.assertEqual(parsed, {"reviewer": "code", "verdict": "approve", "confirms_carry": True})
        self.assertEqual(sb.record_inputs(("review", "record", "acme/app#9", "--reviewer", "code")), {"reviewer": "code"}, "an absent flag is absent")
        self.assertEqual(sb.record_inputs(("--confirms-car",)), {}, "no abbreviation")
        self.assertEqual((sb.record_inputs(None), sb.record_inputs(("a", 3))), ({}, {}), "no raw argv: nothing")

    def test_815_a_hostile_default_for_the_verdict_or_the_confirmation_records_nothing(self):
        self.record_pr_setup()
        def registrar(sub):
            record = sub.choices["review"]._subparsers._group_actions[0].choices["record"]
            record.set_defaults(verdict="approve", confirms_carry=True)
        code, err, entry = self.record_run(argv=["review", "record", self.PR, "--reviewer", "code"], registrars=[("add_zzz_parsers", registrar)])
        self.assertEqual((code, entry), (2, None), err)
        self.assertIn("--verdict must be one of", err)
        code, err, entry = self.record_run(argv=["review", "record", self.PR, "--reviewer", "code", "--verdict", "approve"], registrars=[("add_zzz_parsers", registrar)])
        self.assertEqual(code, 0, err)
        self.assertNotIn("carry_confirmed", entry, "an approve with no flag on the command line is never a confirmation, whatever the shared namespace says")
        code, err, entry = self.record_run(argv=["review", "record", self.PR, "--reviewer", "code", "--verdict", "approve", "--confirms-carry"], registrars=[("add_zzz_parsers", registrar)])
        self.assertEqual((code, entry["carry_confirmed"], "by_role" in entry), (0, True, True), err)

    def test_the_private_parser_reads_the_edge_cases_of_a_command_line_as_the_shared_parser_does(self):
        base = ["review", "record", "acme/app#9", "--reviewer", "impact", "--verdict", "approve"]
        given = lambda *more: sb.rating_inputs(tuple(base + list(more)))
        self.assertEqual(given("--impact-severity", "review"), {"impact_severity": "review"})
        self.assertEqual(given("--impact-reason", "record"), {"impact_reason": "record"})
        self.assertEqual(given("--impact-severity=Critical"), {"impact_severity": "Critical"})
        self.assertEqual(sb.rating_inputs(("--zz", "--impact-class", "data") + tuple(base)), {"impact_class": "data"}, "an option before the subcommand")
        self.assertEqual(sb.rating_inputs(tuple(base[:2]) + ("--", "acme/app#9")), {}, "`--` before a positional")
        self.assertEqual(given("--impact-sev", "x"), {}, "an abbreviation gives nothing")
        self.assertEqual(sb.rating_inputs(tuple(base) + ("--impact-severity",)), {}, "a flag with no value gives nothing")
        self.assertEqual(sb.rating_inputs(None), {})
        self.assertEqual(sb.rating_inputs(("a", 3)), {})
        self.record_pr_setup()
        self.world.add_agent("rev", fleet={"role": "reviewer"}) if "rev" not in self.world.sessions else None
        self.ledger_reset()
        code, out, err = self.run_as("rev", *base, "--impact-sev", "Critical")
        self.assertEqual(code, 2, "the shared parser refuses what the private one would not read")
        self.assertEqual([x for x in sb.plan_ledger.read_ledger(self.world.state)[0] if x["kind"] == "review_record"], [])

    def test_the_rating_input_table_the_drift_guard_and_the_scan_of_the_shared_namespace(self):
        import ast
        self.assertEqual(sb.RATING_INPUTS, sb.IMPACT_RATING_FIELDS + ("impact_action", "impact_class", "block", "block_file"))
        parser = sb.build_parser()
        (top,) = [a for a in parser._actions if a.__class__.__name__ == "_SubParsersAction"]
        record = top.choices["review"]._subparsers._group_actions[0].choices["record"]
        shared = {a.dest: (tuple(a.option_strings), a.nargs) for a in record._actions if a.dest in sb.RATING_INPUTS}
        private = argparse.ArgumentParser(add_help=False)
        for name in sb.RATING_INPUTS:
            private.add_argument("--" + name.replace("_", "-"), dest=name)
        wanted = {a.dest: (tuple(a.option_strings), a.nargs) for a in private._actions if a.dest in sb.RATING_INPUTS}
        self.assertEqual(shared, wanted, "the flags of the shared record parser equal the private parser's (names and arity): they cannot drift")
        self.assertFalse(record.allow_abbrev)
        daemon = self.real_tree()
        for name in ("cmd_review", "parse_review_block"):
            node = next(n for n in daemon.body if isinstance(n, ast.FunctionDef) and n.name == name)
            reads = sorted({"args.%s" % x.attr for x in ast.walk(node) if isinstance(x, ast.Attribute) and isinstance(x.value, ast.Name) and x.value.id == "args" and x.attr in sb.PRIVATE_INPUTS}
                           | {"getattr(args, ...)" for x in ast.walk(node) if isinstance(x, ast.Call) and getattr(x.func, "id", "") == "getattr" and x.args and isinstance(x.args[0], ast.Name) and x.args[0].id == "args"
                              and not (len(x.args) > 1 and isinstance(x.args[1], ast.Constant) and x.args[1].value == "raw_argv")}
                           | {"setattr(args, ...)" for x in ast.walk(node) if isinstance(x, ast.Call) and getattr(x.func, "id", "") == "setattr"})
            self.assertEqual(reads, [], "%s reads no rating input from the shared namespace" % name)

    def test_no_command_registrar_reaches_into_the_shared_parser_beyond_its_own_commands(self):
        """Defence in depth (not the closure): the vocabulary a registrar may use is its own `sub.add_parser`, `add_argument`, `add_subparsers` and `set_defaults` on a parser it made. A NEW use of the rest fails here."""
        import ast
        found = self.registrar_findings(self.real_tree())
        known = {"add_ledger_parsers": {"attribute _actions", "an assignment or delete of an attribute (action.default)", "an assignment or delete of an attribute (action.nargs)"},   # reads the actions of ITS OWN `verdict` parser and sets the two fields of its `scenario` positional
                 "add_sent_parsers": {"the name SENT_LIMIT_MAX is outside the registrar vocabulary"},   # #924: reads the module constant SENT_LIMIT_MAX (a merged ask); the finding stays reported, the lint is unchanged
                 "add_plan_parsers": {'the string "review"', "the name APPLY_HELP_FORMATTER is outside the registrar vocabulary"},   # its own `plan review` subcommand and a positional named review; argparse.RawDescriptionHelpFormatter, the formatter_class of its own `plan apply` parser
                 "add_core_parsers": {"an assignment or delete of an attribute (launch.epilog)", "the name MESSAGE_CAP is outside the registrar vocabulary"},   # its own `launch` parser's epilog; MESSAGE_CAP (int, observing.py) in its own `send` text help
                 "add_retire_parsers": {"an assignment or delete of an attribute (retire.epilog)"},   # its own `retire` parser's epilog
                 "add_pins_parsers": {"the name PINS_MAX_LINES is outside the registrar vocabulary"},   # PINS_MAX_LINES: int, in its own help text
                 "add_queue_parsers": {"the name QUEUE_KEYS is outside the registrar vocabulary", "the name str is outside the registrar vocabulary", "the attribute capitalize is outside the registrar vocabulary"},   # QUEUE_KEYS (a tuple of str) makes its own `queue add` flags with type=str; capitalize builds one help word
                 "add_rehearse_parsers": {"the name REHEARSE_RULE_SENTENCES is outside the registrar vocabulary"}}   # a tuple of str joined into its own description
        self.assertEqual(found, known, "a registrar uses the shared parser beyond its own commands: a NEW finding is a decision (the rating is immune to it, but the reviewer must look)")
        # The limit, stated (#924): this pin traces ONE delegated clear and ONE record with explicit flags (no refusal, dismiss, revoke, owner-clear, --block or error branch). The superset claim covers the traced paths; the static derivation
        # (the names the clear's code reads, by walking it) covers every other branch.

    def test_s20_s23_no_agent_command_writes_the_threshold_and_no_committed_file_sets_one(self):
        daemon = switchboard_source()
        self.assertEqual(daemon.count("max_level"), 0)
        root = Path(sb.__file__).parent.parent
        listed = subprocess.run(["git", "-C", str(root), "ls-files"], capture_output=True, text=True).stdout.split()
        for name in listed:
            if name == "bin/test-switchboard" or not (root / name).is_file():
                continue
            text = (root / name).read_text(errors="ignore")
            if name.endswith((".json", ".toml", ".yml", ".yaml", ".cfg", ".conf")):
                self.assertFalse(re.search(r"\"max_level\"\s*:\s*\"", text), name)

    def test_the_record_command_keeps_the_rating_and_the_recorded_role_and_refuses_a_cell_the_matrix_lacks(self):
        self.world.add_agent("rev", fleet={"role": "reviewer"})
        s, p = self.cell_of("Medium")
        code, out, err = self.run_as("rev", "review", "record", self.PR, "--reviewer", "impact", "--verdict", "approve", "--impact-action", "second-review",
                                     "--impact-severity", s, "--impact-probability", p, "--impact-reason", "applied floor-authority, a note")
        self.assertEqual(code, 0, err)
        entry = [e for e in sb.plan_ledger.read_ledger(self.world.state)[0] if e["kind"] == "review_record"][-1]
        self.assertEqual((entry["by_role"], entry["impact_severity"], entry["impact_probability"], entry["impact_reason"]), ("reviewer", s, p, "applied floor-authority, a note"))
        code, out, err = self.run_as("rev", "review", "record", self.PR, "--reviewer", "impact", "--verdict", "approve", "--impact-severity", "Huge", "--impact-probability", p)
        self.assertEqual(code, 2)
        self.assertEqual(self.run_as("rev", "review", "record", self.PR, "--reviewer", "code", "--verdict", "approve", "--impact-severity", s)[0], 2)
