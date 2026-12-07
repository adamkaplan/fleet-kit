"""Test classes moved unchanged."""
import ast
import contextlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest import mock
from support.fake_hubs import LEDGER_HEAD, LEDGER_NEW_HEAD
from support.helper_fakes import ReaperOnlyFakes
from support.installer_tables import INSTALLER_FILE_MODES, INSTALLER_READERS, INSTALLER_STARTERS, INSTALLER_WRITERS, REAPER_ONLY_LEAVE_ALONE, REAPER_ONLY_STEPS, REAPER_ONLY_WRITERS
from support.installs_and_keys import InstallCase, tree_of
from support.loader import sb, switchboard_source
from support.paths import BIN, REPO
from support.scenario_roles import FAKE_GH, is_floor_view
from test_cases_191 import TestImpactHold
from test_cases_28 import LedgerBase


class TestRecordingCommands(LedgerBase):
    """#1049: every recording command (the set is read from the code: the functions marked `@recording`) ends with ONE line, `recorded #<id>`, `already recorded #<id>` or
    `not recorded: <reason>`, within ONE bound (`RECORD_WAIT_SECONDS`), and the same record again writes nothing. One row per member; one mutant per member."""

    WAIT, PROGRESS = 0.3, 0.1   # the bound and the first word, shortened for the tests (the real values are the module's constants)
    EXEMPT = {   # commands that reach a ledger append and are NOT recording commands of this contract (the plan's out-of-scope list); a new one is a failure until it is placed
        "gates": "reads; its `ci-record` form is the daemon's recorder", "gates_ci_record": "the built-in `ci` recorder",
        "item_prove": "a work item, not a pull request", "item_verdict": "a work item, not a pull request", "item_ci_record": "a work item, not a pull request",
        "waive": "a waiver, not a proof or a verdict", "launch": "registers a tester; not a record of a judgement",
        "merge_gate": "records the claim line as a side effect of gating; its own output is the gate result",
    }

    def setUp(self):
        super().setUp()
        self.ledger_module = sb.load_plan_ledger()
        for name, value in (("RECORD_WAIT_SECONDS", self.WAIT), ("RECORD_PROGRESS_SECONDS", self.PROGRESS)):
            patcher = mock.patch.object(self.ledger_module, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.slow_read = 0
        self.assertEqual(self.prove("coder", "S1")[0], 0)   # a known writer of the PR, so a verdict can be judged
        self.holders = []
        self.addCleanup(self.release)

    def release(self):
        while self.holders:
            holder = self.holders.pop()
            holder.kill()
            holder.wait()
            holder.stdout.close()

    def route(self, argv, **kwargs):
        if self.slow_read and argv[0] == FAKE_GH and argv[1:3] == ["pr", "view"]:
            time.sleep(self.slow_read)
        return super().route(argv, **kwargs)

    def hold_the_lock(self):
        path = self.world.state / "plan-ledger.jsonl"
        code = "import fcntl,os,sys,time\nfd=os.open(sys.argv[1],os.O_RDWR|os.O_CREAT)\nfcntl.flock(fd,fcntl.LOCK_EX)\nprint('held',flush=True)\ntime.sleep(60)\n"
        self.release()   # one holder at a time: a second would wait for the first
        holder = subprocess.Popen([sys.executable, "-c", code, str(path)], stdout=subprocess.PIPE, text=True)
        self.holders.append(holder)
        self.assertEqual(holder.stdout.readline().strip(), "held")

    def invoke(self, name, head=None):
        """One real run of the recording command `name`: (code, out, err). `head` is a wrong head for a refusal."""
        if name == "prove":
            return self.run_as("coder", "prove", "U1", "--pr", self.PR, "--evidence", "ran it: 3 passed", "--result", "pass", *(("--head", head) if head else ()))
        if name == "verdict":
            return self.run_as("tst", "verdict", "S2", "--pr", self.PR, "--as", "tester", "--result", "pass", "--evidence", "judged it", *(("--head", head) if head else ()))
        if name == "review":
            return self.run_as("coder", "review", "record", self.PR, "--reviewer", self.ledger_module.REVIEWERS[0], "--verdict", "approve", "--head", head or LEDGER_HEAD)
        raise AssertionError("no way to run the recording command %r: add it to invoke()" % name)

    KIND = {"prove": "proof", "verdict": "verdict", "review": "review_record"}

    def rows(self, name):
        return [e for e in self.ledger() if e["kind"] == self.KIND[name]]

    def members(self):
        return sorted(sb.recording_commands())

    @staticmethod
    def last(text):
        lines = text.strip().splitlines()
        return lines[-1] if lines else ""

    # -- the checks (each is also run against a mutant below: it must fail there)

    def check_success(self, name):
        before = len(self.rows(name))
        code, out, err = self.invoke(name)
        self.assertEqual(code, 0, err)
        found = re.match(r"^recorded #(\d+) ", self.last(out))
        self.assertTrue(found, (name, out))
        self.assertEqual(len(self.rows(name)), before + 1)
        self.assertEqual(int(found.group(1)), self.rows(name)[-1]["seq"])

    def check_refusal(self, name):
        before = len(self.ledger())
        code, out, err = self.invoke(name, head="f" * 40)
        self.assertNotEqual(code, 0, (name, out, err))
        self.assertRegex(self.last(err), r"^not recorded: .*head", name)
        self.assertEqual(len(self.ledger()), before)

    def check_retry(self, name):
        first = self.invoke(name)
        self.assertEqual(first[0], 0, first[2])
        first_id = self.rows(name)[-1]["seq"]
        count = len(self.ledger())
        code, out, err = self.invoke(name)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.last(out).split(" (")[0], "already recorded #%d" % first_id, (name, out))
        self.assertEqual(len(self.ledger()), count, "a retry wrote a row")

    def check_timeout(self, name, hold=True):
        before = self.ledger()
        if hold:
            self.hold_the_lock()
        else:
            self.slow_read = self.WAIT + 0.6
        started = time.monotonic()
        code, out, err = self.invoke(name)
        elapsed = time.monotonic() - started
        self.assertNotEqual(code, 0, (name, err))
        self.assertLess(elapsed, self.WAIT + 1 + (0 if hold else 0.5), "waited past the bound")
        self.assertRegex(self.last(err), r"^not recorded: timed out after %ds, check the ledger before retrying" % self.WAIT, (name, err))
        self.assertIn("fleet-switchboard gates %s" % self.PR, self.last(err))
        self.assertEqual(len(re.findall(r"waiting for (the ledger lock|a GitHub read)", err)), 2, err)   # said once while waiting, once in the last line
        self.assertEqual(self.ledger(), before)
        return err

    # -- the rows

    def test_the_members_are_the_marked_functions_and_every_kind_is_covered(self):
        self.assertEqual(self.members(), ["prove", "review", "verdict"])
        self.assertEqual(sorted(self.KIND), self.members())
        self.assertEqual(sorted(sb.recording_commands().values()), sorted(self.ledger_module.RECORDED_KINDS))
        self.assertEqual(sorted(self.KIND.values()), sorted(self.ledger_module.JUDGED_FIELDS))

    def test_a_command_that_reaches_a_ledger_append_is_a_recording_command_or_named_exempt(self):
        """Derived from the code: every `cmd_*` function that reaches a `plan_ledger.append_*` call, through the module's own functions, is marked or exempt."""
        cache = TestImpactHold._daemon_cache   # the daemon's tree, parsed once for the process and only read
        tree = cache["tree"] if cache else ast.parse(switchboard_source())   # the whole daemon: the entry and every part
        funcs = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
        def called(node):
            names = set()
            for call in (c for c in ast.walk(node) if isinstance(c, ast.Call)):
                f = call.func
                if isinstance(f, ast.Name):
                    names.add(f.id)
                elif isinstance(f, ast.Attribute):
                    names.add("plan_ledger." + f.attr if isinstance(f.value, ast.Name) and f.value.id == "plan_ledger" else f.attr)
            return names
        reach = {k for k, n in funcs.items() if any(c.startswith("plan_ledger.append") for c in called(n))}
        changed = True
        while changed:
            changed = False
            for name, node in funcs.items():
                if name not in reach and called(node) & reach:
                    reach.add(name)
                    changed = True
        commands = {n[4:] for n in reach if n.startswith("cmd_")}
        marked = {n.replace("-", "_") for n in sb.recording_commands()}
        self.assertEqual(sorted(commands - marked - set(self.EXEMPT)), [], "a command writes the ledger and is neither a recording command (@recording) nor exempt")
        self.assertEqual(sorted(marked - commands), [])
        self.assertEqual(sorted(set(self.EXEMPT) - commands), [], "an exempt command no longer writes the ledger: remove it from EXEMPT")

    def test_success_prints_the_id_and_exits_zero(self):
        for name in self.members():
            with self.subTest(command=name):
                self.check_success(name)

    def test_a_refusal_prints_the_reason_last_and_exits_non_zero(self):
        for name in self.members():
            with self.subTest(command=name):
                self.check_refusal(name)

    def test_a_scenario_that_does_not_exist_is_refused_the_same_way(self):
        code, out, err = self.run_as("coder", "prove", "S99", "--pr", self.PR, "--evidence", "x", "--result", "pass")
        self.assertNotEqual(code, 0)
        self.assertRegex(self.last(err), r"^not recorded: ")
        code, out, err = self.run_as("tst", "verdict", "S99", "--pr", self.PR, "--as", "tester", "--result", "pass", "--evidence", "x")
        self.assertNotEqual(code, 0)
        self.assertRegex(self.last(err), r"^not recorded: .*S99")

    def test_the_same_record_again_writes_nothing_and_says_so_with_the_first_id(self):
        for name in self.members():
            with self.subTest(command=name):
                self.check_retry(name)

    def test_a_new_head_scenario_kind_or_reviewer_is_a_new_record(self):
        base = len(self.ledger())
        self.assertEqual(self.prove("coder", "U1")[0], 0)                                   # a new scenario
        self.pr["headRefOid"] = "b" * 40
        self.assertEqual(self.prove("coder", "S1")[0], 0)                                   # the same scenario at a new head
        self.assertEqual(self.verdict("cibot", "S1", "ci")[0], 0)                          # another kind of the same scenario and head
        for reviewer in self.ledger_module.REVIEWERS[:2]:                                   # another reviewer at the same head
            code, out, err = self.run_as("coder", "review", "record", self.PR, "--reviewer", reviewer, "--verdict", "approve", "--head", "b" * 40)
            self.assertEqual(code, 0, err)
            self.assertRegex(self.last(out), r"^recorded #")
        self.assertEqual(len(self.ledger()) - base, 5)

    def test_a_pass_after_a_fail_at_one_head_is_a_new_record_and_a_retry_of_the_newest_is_not(self):
        self.assertEqual(self.prove("coder", "U1", result="fail")[0], 0)
        code, out, err = self.prove("coder", "U1", result="pass")
        self.assertEqual(code, 0, err)
        self.assertRegex(self.last(out), r"^recorded #3 ")                                  # the newest was the fail, no pass before it: the latest reader must see the pass
        code, out, err = self.prove("coder", "U1", result="pass")
        self.assertRegex(self.last(out), r"^already recorded #3 ")
        # #1049 M1: pass, fail, pass at one key is a stale retry; it is refused (S8 in the verdict test) and the fail stays the newest
        self.assertEqual(self.prove("coder", "U1", result="fail")[0], 0)
        code, out, err = self.prove("coder", "U1", result="pass")
        self.assertNotEqual(code, 0)
        self.assertIn("not recorded: U1: a newer fail is recorded at this head", err)

    def test_two_testers_identical_verdicts_are_two_records(self):
        self.assertEqual(self.verdict("tst", "S2", "tester")[0], 0)
        code, out, err = self.run_as("tst", "verdict", "S2", "--pr", self.PR, "--as", "tester", "--result", "pass", "--evidence", "again")
        self.assertRegex(self.last(out), r"^already recorded #")
        self.configure(evaluators={"reviewer": ["rev"], "tester": ["tst", "other"], "owner": ["own"], "ci": ["cibot"]})
        code, out, err = self.run_as("other", "verdict", "S2", "--pr", self.PR, "--as", "tester", "--result", "pass", "--evidence", "judged it too")
        self.assertEqual(code, 0, err)
        self.assertRegex(self.last(out), r"^recorded #")

    def test_a_lock_held_past_the_bound_prints_the_timeout_line_and_says_what_it_waits_for(self):
        for name in self.members():
            with self.subTest(command=name):
                err = self.check_timeout(name)
                self.assertEqual(len(re.findall(r"waiting for the ledger lock", err.split("not recorded:")[0])), 1)

    def test_a_slow_github_read_is_bounded_by_the_same_constant(self):
        for name in self.members():
            with self.subTest(command=name):
                err = self.check_timeout(name, hold=False)
                self.assertIn("a GitHub read", err.split("not recorded:")[0])
                self.assertIn("waiting for a GitHub read", err.split("not recorded:")[1])

    def test_an_alarm_that_arrives_while_an_entry_is_written_does_not_hide_the_record(self):
        original = self.ledger_module._write_head
        def late(state_dir, entry):
            time.sleep(self.WAIT + 0.5)   # the bound passes inside the critical section
            return original(state_dir, entry)
        before = len(self.rows("prove"))
        with mock.patch.object(self.ledger_module, "_write_head", late):
            code, out, err = self.invoke("prove")
        self.assertEqual(code, 0, err)
        self.assertRegex(self.last(out), r"^recorded #\d+ ")
        self.assertEqual(len(self.rows("prove")), before + 1)

    def test_every_wait_reads_its_bound_from_the_one_constant(self):
        """No flock outside the bounded helper, no literal or missing timeout in the recording path, and the helper reads the constant."""
        ledger_text = (BIN / "plan_ledger.py").read_text(encoding="utf-8")
        tree = ast.parse(ledger_text)
        helper = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_lock_exclusive")
        self.assertIn("RECORD_WAIT_SECONDS", {n.id for n in ast.walk(helper) if isinstance(n, ast.Name)})
        flocks_outside = [n.lineno for n in ast.walk(tree) if isinstance(n, ast.Attribute) and n.attr == "flock"
                          and not (helper.lineno <= n.lineno <= helper.end_lineno)]
        self.assertEqual(flocks_outside, [], "a ledger wait outside `_lock_exclusive` has no bound")
        text = switchboard_source()   # the whole daemon: the entry and every part
        functions = {n.name: n for n in ast.parse(text).body if isinstance(n, ast.FunctionDef)}
        bad = []
        for name in ("run_recording", "cmd_prove", "cmd_verdict", "cmd_review", "_ledger_context", "_record", "_head_of"):
            for call in (c for c in ast.walk(functions[name]) if isinstance(c, ast.Call)):
                for kw in call.keywords:
                    if kw.arg in ("timeout", "patience") and isinstance(kw.value, ast.Constant):
                        bad.append((name, call.lineno))
        self.assertEqual(bad, [], "a wait in the recording path with its own literal timeout")

    # -- the mutants: each must fail at least one of the checks above, for every member

    def test_a_mutant_that_prints_nothing_on_a_timeout_is_caught(self):
        for name in self.members():
            with self.subTest(command=name), mock.patch.object(sb, "not_recorded_timeout", lambda pr, step: ""):
                with self.assertRaises(AssertionError):
                    self.check_timeout(name)

    def test_a_mutant_that_records_on_retry_is_caught(self):
        for name in self.members():
            with self.subTest(command=name), mock.patch.object(self.ledger_module, "already_recorded", lambda entries, entry: None):
                with self.assertRaises(AssertionError):
                    self.check_retry(name)

    def test_a_mutant_that_exits_zero_on_a_refusal_is_caught(self):
        for name in self.members():
            with self.subTest(command=name), mock.patch.object(sb, "EXIT_USAGE", 0):
                with self.assertRaises(AssertionError):
                    self.check_refusal(name)

    # -- #1049 S8 / S9: a stale pass never flips a fail back; `by` is in the key for a verdict and a review, not for a prove

    REFUSAL = "a newer fail is recorded at this head: re-test at a new head or waive"

    def check_stale_pass(self):
        self.assertEqual(self.run_as("tst", "verdict", "S2", "--pr", self.PR, "--as", "tester", "--result", "pass", "--evidence", "judged it")[0], 0)
        self.assertEqual(self.run_as("tst", "verdict", "S2", "--pr", self.PR, "--as", "tester", "--result", "fail", "--evidence", "broke")[0], 0)
        before = len(self.rows("verdict"))
        code, out, err = self.run_as("tst", "verdict", "S2", "--pr", self.PR, "--as", "tester", "--result", "pass", "--evidence", "judged it")
        self.assertNotEqual(code, 0, out)
        self.assertEqual(self.last(err), "not recorded: " + self.REFUSAL)
        self.assertEqual(len(self.rows("verdict")), before, "the stale pass wrote a row")
        self.assertEqual(self.rows("verdict")[-1]["result"], "fail")

    def test_s8_a_pass_retry_after_a_newer_fail_is_refused_and_writes_nothing(self):
        self.check_stale_pass()

    def test_s8_a_fail_after_a_pass_still_records(self):
        self.assertEqual(self.run_as("tst", "verdict", "S2", "--pr", self.PR, "--as", "tester", "--result", "pass", "--evidence", "x")[0], 0)
        code, out, err = self.run_as("tst", "verdict", "S2", "--pr", self.PR, "--as", "tester", "--result", "fail", "--evidence", "y")
        self.assertEqual(code, 0, err)
        self.assertRegex(self.last(out), r"^recorded #\d+ ")

    def test_s8_a_mutant_that_writes_the_third_row_is_caught(self):
        with mock.patch.object(self.ledger_module, "stale_pass", lambda entries, entry: False):
            with self.assertRaises(AssertionError):
                self.check_stale_pass()

    def check_prove_key(self):
        self.assertEqual(self.prove("coder", "S1")[0], 0)   # (setUp proved S1 by the coder already)
        before = len(self.rows("prove"))
        code, out, err = self.prove("tst", "S1")
        self.assertEqual(code, 0, err)
        self.assertRegex(self.last(out), r"^already recorded #\d+ ")
        self.assertEqual(len(self.rows("prove")), before, "a prove by another agent wrote a row")

    def test_s9_a_prove_by_another_agent_is_already_recorded(self):
        self.check_prove_key()

    def test_s9_a_verdict_by_another_agent_is_a_second_row(self):
        self.configure({"reviewer": ["rev"], "tester": ["tst", "other"], "owner": ["own"], "ci": ["cibot"]})
        self.assertEqual(self.run_as("tst", "verdict", "S2", "--pr", self.PR, "--as", "tester", "--result", "pass", "--evidence", "a")[0], 0)
        n = len(self.rows("verdict"))
        code, out, err = self.run_as("other", "verdict", "S2", "--pr", self.PR, "--as", "tester", "--result", "pass", "--evidence", "b")
        self.assertEqual(code, 0, err)
        self.assertRegex(self.last(out), r"^recorded #")
        self.assertEqual(len(self.rows("verdict")), n + 1)

    def test_s9_a_mutant_with_by_in_the_prove_key_is_caught(self):
        real = self.ledger_module.record_identity
        def mutant(entry):
            return real(entry) + (entry.get("by"),)
        with mock.patch.object(self.ledger_module, "record_identity", mutant):
            with self.assertRaises(AssertionError):
                self.check_prove_key()

    def test_the_documentation_states_the_three_outcomes_and_the_check_before_a_retry(self):
        text = (BIN.parent / "docs" / "switchboard.md").read_text(encoding="utf-8")
        found = re.search(r"(?ms)^#+ What a recording command ends with \(#1049\)\n(.*?)(?=^#+ |\Z)", text)
        self.assertTrue(found, "docs/switchboard.md has no section 'What a recording command ends with (#1049)'")
        for phrase in ("recorded #", "already recorded #", "not recorded:", "timed out after", "fleet-switchboard gates"):
            self.assertIn(phrase, found.group(1))


class TestClearLine(TestImpactHold):
    """#946: the daemon's hold pass posts ONE line on a held pull request at its first ready head: who can clear it, from the clear's own rule (`clear_who`). Once per head, again only when the content changes,
    read back from a hidden marker on the pull request. A fake gh records every write; the reads (files, comments) are a fixture."""

    def setUp(self):
        super().setUp()
        self.comments, self.gets, self.fail_on = [], [], None
        self.floor_reads = []
        self.mapped = []
        self.set_files("migrations/0002.sql", "bin/impact_hold.py")
        for target, value in (("impact_carry_get", self.api), ("delegated_clear_map", lambda engine, runner, repo, item, base_sha, rule: self.mapped)):
            patcher = mock.patch.object(sb, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def set_files(self, *paths, head=LEDGER_HEAD, status="modified"):
        self.paths = list(paths)
        self.listing = [{"filename": p, "patch": "@@ -1 +1 @@\n-a\n+b", "status": status, "sha": "e" * 40} for p in paths]
        self.pr.update({"headRefOid": head, "changedFiles": len(paths), "files": [{"path": p} for p in paths]})

    def api(self, engine, runner, repo):
        def get(path):
            self.gets.append(path)
            if self.fail_on and self.fail_on in path:
                raise ValueError("the read failed")
            if "/files" in path:
                return self.listing if "page=1" in path else []
            if "/comments" in path:
                number = re.search(r"/issues/(\d+)/", path).group(1)
                return [c for c in self.comments if c.get("n", "9") == number] if "page=1" in path else []
            return {"head": {"sha": self.pr["headRefOid"]}, "base": {"sha": "b" * 40}, "changed_files": len(self.listing)}
        return get

    def route(self, argv, **kwargs):
        if argv[0] == FAKE_GH and argv[1:3] == ["pr", "view"] and is_floor_view(argv):
            self.floor_reads.append(int(argv[3]))
        done = super().route(argv, **kwargs)
        if argv[0] == FAKE_GH and "--method" in argv and argv[argv.index("--method") + 1] == "POST" and argv[2].endswith("/comments"):
            self.comments.append({"body": json.loads(kwargs["input"])["body"], "n": re.search(r"/issues/(\d+)/", argv[2]).group(1)})
        return done

    def posts(self):
        return [w for w in self.writes if w[0] == "POST" and w[1].endswith("/comments")]

    def markers(self):
        return [sb.CLEAR_LINE_MARKER.search(w[2]["body"]).groups() for w in self.posts()]

    def delegation(self, level="Serious"):
        self.extra_config["delegated_clear"] = {"orders": [dict(self.bound(17), max_level=level)], "charter": 40}
        self.configure()
        if hasattr(self, "engine_cached"):
            del self.engine_cached

    def test_s3_a_held_pull_request_gets_one_comment_with_the_line_and_a_draft_gets_none(self):
        self.passes(records=[self.listed(draft=True)])
        self.assertEqual(self.posts(), [], "a draft is never commented")
        self.passes(records=[self.listed()], advance=400)
        (post,) = self.posts()
        self.assertEqual(post[1], "repos/acme/app/issues/9/comments")
        self.assertIn("floor-authority", post[2]["body"])
        self.assertIn("owner only", post[2]["body"])
        self.assertIn("fleet-switchboard:from=switchboard", post[2]["body"], "signed, so it never comes back as an event")

    def test_the_line_reuses_the_floor_read_the_pass_made_and_adds_no_read_of_its_own(self):
        self.passes()
        self.assertEqual(len(self.posts()), 1, "the line was posted: the path under test ran")
        self.assertEqual(self.floor_reads, [9], "one floor read for the pull request: the line is given the report the pass judged")

    def test_s5_the_same_content_at_the_same_head_is_posted_once(self):
        for n in range(3):
            self.passes(advance=n * 400)
        self.assertEqual(len(self.posts()), 1)

    def test_s6_a_changed_content_at_the_same_head_posts_a_new_line_and_a_repeat_posts_nothing(self):
        self.set_files("migrations/0002.sql")
        self.passes()
        self.delegation()
        self.passes(advance=400)
        self.passes(advance=800)
        self.assertEqual(len(self.posts()), 2)
        (a, b), (c, d) = self.markers()
        self.assertEqual(a, c)
        self.assertNotEqual(b, d)
        self.assertIn("the owner (delegation is off here)", self.posts()[0][2]["body"])
        self.assertIn("at least Serious", self.posts()[1][2]["body"])

    def test_s7_a_new_head_with_the_same_content_gets_its_own_line(self):
        self.passes()
        self.set_files("migrations/0002.sql", "bin/impact_hold.py", head=LEDGER_NEW_HEAD)
        self.passes(records=[self.listed(head=LEDGER_NEW_HEAD)], advance=2000)
        self.assertEqual(len(self.posts()), 2)
        (a, b), (c, d) = self.markers()
        self.assertEqual((a, b == d, c), (LEDGER_HEAD[:12], True, LEDGER_NEW_HEAD[:12]))

    def test_s8_a_restart_posts_nothing_a_failed_comment_read_posts_nothing_and_the_retry_posts_once(self):
        self.passes()
        del self.engine_cached   # a new engine with no memory
        self.passes(advance=2000)
        self.assertEqual(len(self.posts()), 1, "the line is read back from the pull request's own comments")
        self.comments.clear()
        self.writes.clear()
        del self.engine_cached
        self.fail_on = "/comments"
        self.passes(advance=4000)
        self.assertEqual(self.posts(), [])
        self.assertEqual(len(self.events("clear_line.error")), 1)
        self.fail_on = None
        self.passes(advance=4000 + sb.IMPACT_RETRY_SECONDS + 1)
        self.assertEqual(len(self.posts()), 1, "retried later, and only the one")
        self.passes(advance=9000)
        self.assertEqual(len(self.posts()), 1)

    def test_s8_a_line_another_author_wrote_with_a_marker_is_not_the_daemons_own(self):
        self.comments.append({"body": sb.clear_line_marker(LEDGER_HEAD, "x") + "\nnot signed"})
        self.passes()
        self.assertEqual(len(self.posts()), 1)

    def test_s9_a_planted_token_and_home_path_in_a_file_name_or_a_reason_do_not_reach_the_posted_body(self):
        token = "gh" + "p_" + "A1b2C3d4" * 5
        home = "/".join(["", "Us" + "ers", "alex", ".config", "fleet"])
        self.mapped = ["it changes %s at %s" % (token, home)]
        self.set_files("migrations/0002.sql", ".github/workflows/" + token + ".yml", "bin/" + "/".join(["", "Us" + "ers", "alex", ".config", "fleet"]), "bin/fleet-switchboard")
        self.passes()
        (post,) = self.posts()
        self.assertNotIn(token, post[2]["body"])
        self.assertNotIn(home, post[2]["body"])
        self.assertNotIn("alex", post[2]["body"])

    def test_s11_the_dry_run_calls_no_writer_and_the_pass_makes_exactly_one_comment_post_and_no_label_call(self):
        import contextlib
        self.hold_config = {"enabled": True, "dry_run": True}
        self.reconfigure()
        self.passes()
        engine, methods, sent = self.engine_cached, [], []
        real_write, real_gh = sb._gh_write, engine.gh_runner
        engine.gh_runner = lambda argv, **kw: (methods.append(argv[argv.index("--method") + 1] if "--method" in argv else "?"), real_gh(argv, **kw))[1]
        engine.send = lambda *a, **k: sent.append(a)
        audit_before = len(self.world.audit())
        with contextlib.ExitStack() as stack:
            for target in ("change_issue_labels", "write_impact_state", "comment_as", "post_ask_comment", "_write_small", "ensure_labels"):
                stack.enter_context(mock.patch.object(sb, target, side_effect=AssertionError("a writer was called: " + target)))
            stack.enter_context(mock.patch.object(sb, "_gh_write", lambda engine, runner, repo, path, method, data=None, tolerate_missing=False: (methods.append(method), real_write(engine, runner, repo, path, method, data, tolerate_missing))[1]))
            got = sb.clear_who(engine, engine.gh_runner, "acme/app", 9)
        self.assertEqual((got["who"], got["hold"]), ("owner only", True))
        self.assertTrue(methods and set(methods) <= {"GET", "?"}, "the dry run only read (`?` is a `gh pr view`): %s" % sorted(set(methods)))
        self.assertEqual((sent, len(self.world.audit()) - audit_before, self.writes), ([], 0, []))
        self.hold_config = {"enabled": True}
        self.reconfigure()
        self.writes.clear()
        self.passes(records=[self.listed(labels=self.labelled())])
        self.assertEqual((len(self.posts()), len(self.label_writes())), (1, 0))
        self.assertEqual([w for w in self.writes if w not in self.posts()], [], "nothing else was written")

    def test_the_line_and_the_clear_read_a_changed_daemon_file_once_and_a_mutant_that_reads_again_is_seen(self):
        self.set_files("migrations/0002.sql", "bin/fleet-switchboard")
        reads = []
        counted = lambda engine, runner, repo, item, base_sha, rule: (reads.append(base_sha), ["it changes f, part of the clear (head file)"])[1]
        with mock.patch.object(sb, "delegated_clear_map", counted):
            self.passes()
            engine = self.engine_cached
            self.assertEqual(len(self.posts()), 1)
            self.assertIn("reachable from the clear", self.posts()[0][2]["body"])
            sb.delegated_clear_pr_checks(engine, engine.gh_runner, "acme/app", 9)
            self.assertEqual(len(reads), 1, "the clear uses what the line read")
            sb.delegated_clear_pr_checks(engine, engine.gh_runner, "acme/app", 9)
            self.assertEqual(len(reads), 2, "handed over once: a later clear reads for itself")
            sb.clear_who(engine, engine.gh_runner, "acme/app", 9)
            sb.load_module("delegated_clear").MAP_CACHE.clear()   # the mutant: no shared cache
            sb.delegated_clear_pr_checks(engine, engine.gh_runner, "acme/app", 9)
            self.assertEqual(len(reads), 4, "without the hand-over the clear reads again")

    def test_u2_a_pull_request_that_holds_nothing_gets_no_comment_and_the_labels_are_unchanged(self):
        self.set_files("src/app.py")
        self.passes()
        self.assertEqual(self.writes, [])
        self.assertEqual(self.events("clear_line.error"), [])

    def test_u3_a_floor_or_file_list_that_cannot_be_read_posts_no_line_notes_once_and_still_holds(self):
        self.fail_on = "/files"
        self.passes()
        self.passes(advance=sb.IMPACT_RETRY_SECONDS + 1)
        self.assertEqual(self.posts(), [])
        self.assertEqual(len(self.events("clear_line.error")), 1)
        self.assertEqual(len(self.label_writes()), 1, "the hold is applied as before")
        self.assertEqual(sorted(self.label_writes()[0][2]["labels"]), sorted(self.labelled()))

    def test_the_owner_clear_at_this_head_stops_the_line_and_a_matrix_change_is_judged_again(self):
        self.passes()
        self.assertEqual(self.run_as(None, "impact", "clear", self.PR, "--reason", "a false hold: the file is a fixture")[0], 0)
        self.comments.clear()
        self.writes.clear()
        self.passes(advance=4000)
        self.assertEqual(self.posts(), [])

    def capture(self, records=None):
        """The arguments the hold pass hands `clear_line_pass` (and nothing posted): the engine, now, rule, heads, reports."""
        for attr in ("engine_cached",):
            if hasattr(self, attr):
                delattr(self, attr)
        self.comments.clear(); self.writes.clear(); self.gets.clear()
        got = []
        with mock.patch.object(sb, "clear_line_pass", lambda *a: got.append(a)):
            self.passes(records=records)
        self.writes.clear(); self.gets.clear()
        return got[-1]

    @staticmethod
    def mutated(edits):
        """The daemon's functions with `edits` ([(function, old, new)]) applied: {name: function}. An edit whose `old` is not in the source fails the test (a stale mutant)."""
        source, made = switchboard_source(), {}
        for name in sorted({e[0] for e in edits}):
            start = source.index("def %s(" % name)
            body = source[start:source.index("\ndef ", start + 5)]
            for fn, old, new in edits:
                if fn == name:
                    assert old in body, (name, old)
                    body = body.replace(old, new, 1)
            scope = dict(sb.__dict__)
            exec(compile(body, "mutant-" + name, "exec"), scope)
            made[name] = scope[name]
        for one in made.values():
            one.__globals__.update(made)   # the mutants call each other
        return made

    def run_pass(self, args, edits=()):
        made = self.mutated(edits)
        with contextlib.ExitStack() as stack:
            for name, fn in made.items():
                stack.enter_context(mock.patch.object(sb, name, fn))
            (made.get("clear_line_pass") or sb.clear_line_pass)(*args)

    # every guard of `clear_line_pass` that stops a read or a post: (what it stops, its source line, the edit that removes it). The completeness test derives the guards from the code.
    GUARDS = {
        "memo": ("clear_line_pass", "done.get((repo, number)) == signature or ", ""),
        "budget": ("clear_line_pass", "            if spent >= CLEAR_LINE_PASS_MAX:\n                break\n", ""),
        "cleared": ("clear_line_pass", '== head:\n                continue', '== head:\n                pass'),
    }

    def test_the_guards_of_the_pass_are_each_pinned_by_a_counting_test_and_a_mutant_each(self):
        import ast
        # 1. memo: three passes at an unchanged head read once (the first) and post once
        for name, edits, want_ok in (("real", [], True), ("no memo", [self.GUARDS["memo"]], False)):
            with self.subTest(guard="memo", build=name):
                args = self.capture()
                self.run_pass(args, edits)
                after_first = len(self.gets)
                self.run_pass(args, edits)
                self.run_pass(args, edits)
                held = (len(self.gets) == after_first and len(self.posts()) == 1)
                self.assertEqual(held, want_ok, (len(self.gets), after_first, len(self.posts())))
        # 2. budget: three held pull requests, two read and posted in the first pass
        for name, edits, want_ok in (("real", [], True), ("no budget", [self.GUARDS["budget"]], False)):
            with self.subTest(guard="budget", build=name):
                args = list(self.capture())
                one = next(iter(args[3].items()))
                args[3] = {("acme/app", n): one[1] for n in (9, 10, 11)}
                args[4] = {("acme/app", n): dict(next(iter(args[4].values())), pr="acme/app#%d" % n) for n in (9, 10, 11)}
                self.run_pass(args, edits)
                read = {m.group(1) for g in self.gets for m in [re.search(r"/(?:issues|pulls)/(\d+)/", g)] if m}
                self.assertEqual(sb.CLEAR_LINE_PASS_MAX, 2, "the documented budget")
                self.assertEqual((len(read) <= sb.CLEAR_LINE_PASS_MAX and len(self.posts()) == sb.CLEAR_LINE_PASS_MAX), want_ok, (read, len(self.posts())))
        # 3. a head the head moved off between the report and the line posts nothing (either head check alone is an equivalent mutant: the other catches it)
        both = [("clear_line_pass", 'or report.get("head") != head', ""), ("clear_line_post", 'if who["head"] != head:', "if False:")]
        for name, edits, want_ok in (("real", [], True), ("only the pass check removed", both[:1], True), ("only the post check removed", both[1:], True), ("both removed", both, False)):
            with self.subTest(guard="head moved", build=name):
                args = list(self.capture())
                args[3] = {k: LEDGER_NEW_HEAD for k in args[3]}
                self.run_pass(args, edits)
                self.assertEqual(self.posts() == [], want_ok, (self.posts(), self.events("clear_line.error")))
        # 4. a head the owner cleared gets no line (the clear is run last: it stays)
        for name, edits, want_ok in (("real", [], True), ("no cleared check", [self.GUARDS["cleared"]], False)):
            with self.subTest(guard="cleared", build=name):
                args = self.capture()
                if not hasattr(self, "cleared_once"):
                    self.assertEqual(self.run_as(None, "impact", "clear", self.PR, "--reason", "a false hold: the file is a fixture")[0], 0)
                    self.cleared_once = True
                self.run_pass(args, edits)
                self.assertEqual(self.posts() == [], want_ok, self.posts())
        # completeness: a new guard (continue, break or raise before the post) is a new row above
        tree = ast.parse(switchboard_source())
        fn = lambda name: next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)
        stops = [n for n in ast.walk(fn("clear_line_pass")) if isinstance(n, (ast.Continue, ast.Break))]
        self.assertEqual(len(stops), 4, "continue/break guards of the pass: gate (hold, enforce, head, rule), memo/retry, cleared, budget: one row each above")
        raises = [n for n in ast.walk(fn("clear_line_post")) if isinstance(n, ast.Raise)]
        self.assertEqual(len(raises), 4, "raises of the post: unreadable, head moved (row above), comments not a list and too many pages (a failed read: test_s8, test_u3)")

    def three_held(self):
        return [self.listed(number=n) for n in (9, 10, 11)]

    def test_the_line_for_a_pull_request_that_holds_nothing_is_none_and_the_guard_is_pinned(self):
        module = sb.load_module("delegated_clear")
        quiet = {"floor_ids": [], "threshold": None, "owner_only": [], "min_rating": None}
        for who in ("no hold", "unknown", None):
            self.assertIsNone(module.clear_line(dict(quiet, who=who)))
        self.assertIsNone(module.clear_line(None))
        self.assertIsNone(module.clear_line("owner only"))
        self.assertIsNotNone(module.clear_line(dict(quiet, who="owner or chief of staff")))
        self.assertIn("at most Serious", module.clear_line(dict(quiet, who="owner or chief of staff", threshold="Serious")), "several orders: the line says at most")


class TheReaperOnlyInstall(ReaperOnlyFakes):
    """Ask #982: `install --cloud-reaper-only` installs and loads the reaper's service and nothing else."""

    def test_it_writes_the_service_file_and_the_state_directory_and_nothing_else(self):
        self.fresh_state_dir()
        self.ensure_cloud_env()
        before = tree_of(self.home)
        out, error = self.reaper_only()
        self.assertIsNone(error, error)
        self.assertEqual(self.leaves(before), sorted([str(self.reaper_path()), str(sb.state_dir_path()) + "/"]))
        self.assertEqual(self.statuses(out)["cloud reaper"], ["will run", "done"])
        self.assertEqual(stat.S_IMODE(sb.state_dir_path().stat().st_mode), 0o700)
        # and none of the things the full install writes
        self.assertFalse(sb.config_path().exists())
        self.assertFalse((self.profile).exists())
        self.assertFalse((self.home / ".local" / "bin" / "fleet-switchboard").exists())
        self.assertFalse(self.service_path().exists())
        self.assertEqual(self.daemons.spawned, [])

    def test_the_service_manager_saw_one_load_and_only_read_only_queries(self):
        self.reaper_only()
        loads = self.reaper_load_calls()
        self.assertEqual(len(loads), 1)
        for call in self.machine.calls:
            if call[0] not in ("launchctl", "systemctl") or call in loads:
                continue
            self.assertTrue(any(word in call for word in ("print", "is-enabled", "daemon-reload")), call)

    def test_the_opencode_binary_is_never_run(self):
        self.reaper_only()
        self.assertEqual([c for c in self.machine.calls if c[0] == self.machine.binary], [])

    def test_only_the_reapers_own_file_is_written(self):
        """Every writer of the installer, spied: only the reaper's own service file is written."""
        written, called = [], []
        real = {name: getattr(sb, name) for name in INSTALLER_WRITERS}

        def spy(name):
            def wrapper(*args, **kwargs):
                called.append(name)
                if name == "write_if_changed":
                    written.append(str(args[0]))
                return real[name](*args, **kwargs)
            return wrapper

        with mock.patch.multiple(sb, **{name: spy(name) for name in INSTALLER_WRITERS}), \
                mock.patch.object(sb, "ensure_daemon", side_effect=AssertionError("the daemon must not start")):
            out, error = self.reaper_only()
        self.assertIsNone(error, error)
        self.assertEqual(sorted(set(called)), sorted(REAPER_ONLY_WRITERS))
        self.assertEqual(written, [str(self.reaper_path())])

    def test_every_function_the_installer_calls_is_classified(self):
        called = set(self.installer_functions())
        self.assertEqual(called - set(INSTALLER_READERS) - set(INSTALLER_WRITERS) - set(INSTALLER_STARTERS), set(),
                         "a function the installer calls has no row: classify it as a reader, a writer or a starter")

    def test_no_step_of_the_full_install_is_reached(self):
        called = []

        def hook(installer):
            for name in self.step_names():
                if name == "step_reaper":
                    continue
                setattr(installer, name, (lambda n: lambda *a, **k: called.append(n))(name))

        out, error = self.reaper_only(hook=hook)
        self.assertIsNone(error, error)
        self.assertEqual(called, [])

    def test_every_step_of_the_installer_is_classified(self):
        steps = set(self.step_names())
        self.assertEqual(steps - set(REAPER_ONLY_STEPS), set(), "a step of the installer has no row here")
        self.assertEqual([name for name, why in REAPER_ONLY_STEPS.items() if why.startswith("called")], ["step_reaper"])

    def test_each_contradicting_option_is_refused_before_anything_is_written(self):
        cases = (("--with-cloud-reaper", None), ("--no-service", None), ("--no-herdr-link", None),
                 ("--shared-profile", None), ("--profile", "/home/user/profile"), ("--opencode", "/home/user/opencode"),
                 ("--gh-user", "someone"))
        self.assertEqual(sorted(option for option, _ in cases), sorted(sb.REAPER_ONLY_REFUSALS))
        for option, value in cases:
            with self.subTest(option=option):
                self.setUp()
                self.ensure_cloud_env()
                before = tree_of(self.home)
                code, out, err = self.run_install("--cloud-reaper-only", option, *([value] if value else []))
                self.assertEqual(code, 2)
                self.assertIn("--cloud-reaper-only", err)
                self.assertIn(option, err)
                self.assertEqual(tree_of(self.home), before)
                self.assertEqual(self.machine.calls, [])

    def test_every_option_of_the_install_parser_is_classified(self):
        parser = sb.build_parser()
        (action,) = [a for a in parser._actions if a.__class__.__name__ == "_SubParsersAction"]
        options = set()
        for entry in action.choices["install"]._actions:
            options.update(entry.option_strings)
        allowed = {"--cloud-reaper-only", "--dry-run", "--uninstall", "-h", "--help"}
        self.assertEqual(options - set(sb.REAPER_ONLY_REFUSALS) - allowed, set(),
                         "an option of the install parser has no row: refuse it with --cloud-reaper-only, or allow it")

    def test_the_parser_itself_refuses_the_combination(self):
        err = io.StringIO()
        with mock.patch.object(sys, "stderr", err):
            code = sb.main(["install", "--cloud-reaper-only", "--with-cloud-reaper"], runner=self.machine, now=time.time,
                           spawn=self.daemons)
        self.assertEqual(code, 2)
        self.assertIn("--cloud-reaper-only", err.getvalue())
        self.assertIn("--with-cloud-reaper", err.getvalue())
        self.assertEqual(self.machine.calls, [])

    def test_the_existing_removal_undoes_it_and_leaves_the_switchboards_own_service_alone(self):
        out, error = self.install("--opencode", self.machine.binary)
        self.assertIsNone(error, error)
        before = self.service_path().read_bytes()
        out, error = self.reaper_only()
        self.assertIsNone(error, error)
        self.assertTrue(self.reaper_path().is_file())
        out, error = self.install("--uninstall", "--no-service")
        self.assertIsNone(error, error)
        self.assertFalse(self.reaper_path().exists())
        unloads = [c for c in self.machine.calls if any(word in ("bootout", "disable") for word in c)]
        self.assertEqual(len(unloads), 1, unloads)
        self.assertIn("cloud-reaper", " ".join(unloads[0]))
        self.assertEqual([c for c in unloads if "com.fleet-kit.switchboard" in " ".join(c)], [])
        self.assertEqual(self.service_path().read_bytes(), before)
        self.assertTrue(self.machine.loaded)   # the switchboard's own job is still loaded

    def test_the_service_file_is_private_in_every_case(self):
        for path in ("full", "reaper"):
            for umask in (0o000, 0o022):
                for state in ("missing", "identical", "different", "private"):
                    with self.subTest(path=path, umask=oct(umask), state=state):
                        self.setUp()
                        if state != "missing":
                            self.install_path(path, umask)
                            if state == "identical":
                                os.chmod(str(self.reaper_path()), 0o644)
                            else:
                                self.reaper_path().write_text("a file someone else wrote\n")
                                os.chmod(str(self.reaper_path()), 0o644 if state == "different" else 0o600)
                        out, error = self.install_path(path, umask)
                        self.assertIsNone(error, error)
                        self.assertEqual(stat.S_IMODE(self.reaper_path().stat().st_mode), 0o600)

    def install_path(self, path, umask):
        """One install path under one umask: `full` is the install with the reaper, `reaper` the reaper alone."""
        old = os.umask(umask)
        try:
            if path == "full":
                return self.install("--opencode", self.machine.binary, "--with-cloud-reaper")
            return self.reaper_only()
        finally:
            os.umask(old)

    def test_the_service_carries_no_key_the_settings_file_holds(self):
        self.ensure_cloud_env()
        with mock.patch.dict(os.environ, {"CW_CLOUD_NAMESPACE": "other-ns"}):
            out, error = self.reaper_only()
        self.assertIsNone(error, error)
        text = self.reaper_path().read_text()
        for name in sb.CLOUD_ENV_SETTING_NAMES:
            self.assertNotIn(name, text)

    def test_the_settings_the_file_does_not_hold_are_still_carried(self):
        self.ensure_cloud_env()
        with mock.patch.dict(os.environ, {"CW_CLOUD_NAMESPACE": "acme-cw", "CW_CLOUD_TOKEN_FILE": "/home/user/.cw/token"}):
            out, error = self.reaper_only()
        self.assertIsNone(error, error)
        text = self.reaper_path().read_text()
        self.assertNotIn("CW_CLOUD_NAMESPACE", text)
        self.assertIn("CW_CLOUD_TOKEN_FILE", text)

    def test_without_the_settings_file_the_reaper_only_install_refuses_and_writes_nothing(self):
        self.assertFalse(sb.cloud_settings_path().exists())
        before = tree_of(self.home)
        with mock.patch.dict(os.environ, {"CW_CLOUD_NAMESPACE": "acme-cw"}):
            code, out, err = self.run_install("--cloud-reaper-only")
        self.assertEqual(code, 1)
        self.assertIn("cloud reaper not installed: ", err)
        self.assertEqual(tree_of(self.home), before)

    REAPER_OWN_NAMES = ("CW_CLOUD_AUDIT", "CW_CLOUD_RECORD_DIR", "CW_CLOUD_TOKEN_FILE", "CW_KUBECONFIG", "CW_KUBE_CONTEXT")

    def settings_problems(self, table, installer_list, reaper_names):
        """The three checks on the settings table; returns a list of problems (empty when all hold)."""
        problems = []
        # one direction on purpose: a launcher setting the reaper does not use cannot change what the installer does; the
        # reaper-intersection check below catches any drift that matters
        missing = sorted(n for n in installer_list if n not in table)
        if missing:
            problems.append("the installer lists names the launcher's table lacks: %s" % ", ".join(missing))
        for name in reaper_names:
            if name in self.REAPER_OWN_NAMES:
                if name in table:
                    problems.append("a reaper-own name is in the table: %s" % name)
            elif name not in table:
                problems.append("a reaper name is not in the table: %s" % name)
        reaper = set(reaper_names)
        if sorted(n for n in installer_list if n in reaper) != sorted(n for n in table if n in reaper):
            problems.append("the installer's list and the table differ on the reaper's names")
        return problems

    def test_the_settings_table_of_the_launcher_is_the_one_the_installer_knows(self):
        """The launcher owns the table (cloud/launcher/cloud_worker.py); the installer must know the same reaper names."""
        table = self.launcher_settings()
        self.assertEqual(self.settings_problems(table, list(sb.CLOUD_ENV_SETTING_NAMES), list(sb.REAPER_SETTING_NAMES)), [])

    def mutant_inputs(self):
        table = list(self.launcher_settings())
        return table, list(sb.CLOUD_ENV_SETTING_NAMES), list(sb.REAPER_SETTING_NAMES)

    def test_mutant_an_installer_name_missing_from_the_table_fails(self):
        table, installer, reaper = self.mutant_inputs()
        table.remove(installer[0])
        self.assertNotIn(installer[0], table)
        self.assertTrue(self.settings_problems(table, installer, reaper))

    def test_mutant_a_reaper_name_missing_from_the_installer_list_fails(self):
        table, installer, reaper = self.mutant_inputs()
        name = next(n for n in reaper if n in table and n in installer)
        installer.remove(name)
        self.assertNotIn(name, installer)
        self.assertTrue(self.settings_problems(table, installer, reaper))

    def test_mutant_a_reaper_own_name_in_the_table_fails(self):
        table, installer, reaper = self.mutant_inputs()
        table.append("CW_KUBECONFIG")
        self.assertIn("CW_KUBECONFIG", table)
        self.assertTrue(self.settings_problems(table, installer, reaper))

    def test_extra_table_names_the_reaper_does_not_use_pass(self):
        table, installer, reaper = self.mutant_inputs()
        self.assertNotIn("CW_STACK_PULL_CLIENT_ID", reaper)
        table.append("CW_STACK_PULL_CLIENT_ID")
        self.assertEqual(self.settings_problems(table, installer, reaper), [])

    def test_the_settings_the_file_does_not_hold_are_the_ones_the_service_must_carry(self):
        table = set(self.launcher_settings())
        self.assertEqual(sorted(set(sb.REAPER_SETTING_NAMES) - table),
                         ["CW_CLOUD_AUDIT", "CW_CLOUD_RECORD_DIR", "CW_CLOUD_TOKEN_FILE", "CW_KUBECONFIG", "CW_KUBE_CONTEXT"])

    def launcher_settings(self):
        """The names of the launcher's own settings table, from its code."""
        tree = ast.parse((REPO / "cloud" / "launcher" / "cloud_worker.py").read_text())
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "SETTINGS" for t in node.targets):
                return [row.elts[0].value for row in node.value.elts]
        raise AssertionError("the launcher has no SETTINGS table")

    def test_a_pasted_token_is_refused_by_name_and_nothing_is_written(self):
        token = "".join(chr(97 + (i * 11) % 26) for i in range(48))   # built at run time: not a literal
        self.ensure_cloud_env()
        before = tree_of(self.home)
        with mock.patch.dict(os.environ, {"CW_CLOUD_TOKEN_FILE": token}):
            code, out, err = self.run_install("--cloud-reaper-only")
        self.assertEqual(code, 1)
        self.assertIn("CW_CLOUD_TOKEN_FILE", err)
        self.assertNotIn(token, out + err)
        self.assertEqual(tree_of(self.home), before)
        self.assertEqual(self.machine.calls, [])

    def test_the_full_install_with_no_service_never_reaches_the_reaper(self):
        out, error = self.install("--opencode", self.machine.binary, "--with-cloud-reaper", "--no-service")
        self.assertIsNone(error, error)
        self.assertNotIn("cloud reaper", out)
        self.assertFalse(self.reaper_path().exists())
        self.assertEqual([c for c in self.machine.calls if "cloud-reaper" in " ".join(c)], [])
        self.assertTrue(sb.config_path().exists())                     # the config file IS written
        self.assertTrue((self.profile / "agents" / "coder.md").exists())   # the profile pieces ARE written

    def test_the_help_and_the_quickstart_name_the_option_and_what_it_leaves_alone(self):
        parser = sb.build_parser()
        (action,) = [a for a in parser._actions if a.__class__.__name__ == "_SubParsersAction"]
        texts = {"help": " ".join(action.choices["install"].format_help().split()),
                 "quickstart": " ".join((REPO / "docs" / "cloud-operator-quickstart.md").read_text().split())}
        for name, text in texts.items():
            with self.subTest(text=name):
                self.assertIn("--cloud-reaper-only", text)
                found = [pattern for pattern in REAPER_ONLY_LEAVE_ALONE if re.search(pattern, text)]
                self.assertEqual(len(found), 6, "%s names %d of the 6 things left alone" % (name, len(found)))

    def test_the_other_written_files_keep_their_mode(self):
        old = os.umask(0o022)
        try:
            out, error = self.install("--opencode", self.machine.binary)
        finally:
            os.umask(old)
        self.assertIsNone(error, error)
        for relative, mode in INSTALLER_FILE_MODES.items():
            with self.subTest(file=relative):
                path = self.home / relative
                self.assertTrue(path.is_file(), "%s was not written" % relative)
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), mode)

    def test_a_dry_run_writes_nothing(self):
        self.ensure_cloud_env()
        before = tree_of(self.home)
        out, error = self.reaper_only("--dry-run")
        self.assertIsNone(error, error)
        self.assertEqual(self.statuses(out)["cloud reaper"], ["would run", "would be done"])
        self.assertEqual(tree_of(self.home), before)
        self.assertEqual(self.reaper_load_calls(), [])


    # ---- the way back, and the settings check (the review of ask #982)

    def full_install_fixture(self):
        out, error = self.install("--opencode", self.machine.binary, "--with-cloud-reaper")
        self.assertIsNone(error, error)
        self.assertTrue(self.reaper_path().is_file())

    def removal_diff(self, *flags):
        """Run `install --uninstall --cloud-reaper-only` on a full install: (code, out, the paths that changed or went)."""
        self.full_install_fixture()
        before = tree_of(self.home)
        code, out, err = self.run_install("--uninstall", "--cloud-reaper-only", *flags)
        after = tree_of(self.home)
        changed = {path for path in set(before) | set(after) if before.get(path, "gone") != after.get(path, "gone")}
        return code, out, changed

    def test_the_reaper_only_removal_removes_only_the_reapers_file(self):
        code, out, changed = self.removal_diff()
        self.assertEqual(code, 0, out)
        self.assertEqual(changed, {str(self.reaper_path())})
        self.assertFalse(self.reaper_path().exists())
        unloads = [c for c in self.machine.calls if any(word in ("bootout", "disable") for word in c)]
        self.assertEqual(len(unloads), 1, unloads)
        self.assertIn("cloud-reaper", " ".join(unloads[0]))
        self.assertTrue(self.machine.loaded)   # the switchboard's own job is untouched

    def test_a_second_reaper_only_removal_is_one_line_and_changes_nothing(self):
        self.removal_diff()
        before, calls = tree_of(self.home), len(self.machine.calls)
        code, out, err = self.run_install("--uninstall", "--cloud-reaper-only")
        self.assertEqual((code, out), (0, "cloud reaper: not installed\n"))
        self.assertEqual(tree_of(self.home), before)
        self.assertEqual([c for c in self.machine.calls[calls:] if any(w in ("bootout", "disable", "bootstrap", "enable") for w in c)], [])

    def test_a_reaper_only_removal_dry_run_changes_nothing_and_says_what_it_would_do(self):
        self.full_install_fixture()
        before, calls = tree_of(self.home), len(self.machine.calls)
        code, out, err = self.run_install("--uninstall", "--cloud-reaper-only", "--dry-run")
        self.assertEqual(code, 0, err)
        self.assertEqual(tree_of(self.home), before)
        self.assertTrue(self.reaper_path().exists())
        self.assertEqual([c for c in self.machine.calls[calls:] if any(w in ("bootout", "disable") for w in c)], [])
        self.assertIn("would run", out)
        self.assertIn("would be removed", out)

    def test_a_removal_that_also_removes_the_plugin_link_is_caught(self):
        real = sb.Installer.uninstall_cloud_reaper_only
        extra = []

        def mutant(installer):
            real(installer)
            for plugin in sorted(self.profile.rglob("fleet-hooks.js")):
                plugin.unlink()
                extra.append(plugin)

        with mock.patch.object(sb.Installer, "uninstall_cloud_reaper_only", mutant):
            code, out, changed = self.removal_diff()
        self.assertTrue(extra, "the fixture holds a plugin piece for the mutant to remove")
        self.assertNotEqual(changed, {str(self.reaper_path())}, "the check above must see the extra removal")

    def test_the_loaded_job_with_no_file_is_one_clear_line_in_the_full_removal(self):
        self.machine.reaper_loaded = True
        code, out, err = self.run_install("--uninstall", "--no-service", "--no-herdr-link")
        lines = [line for line in out.splitlines() if "cloud reaper" in line]
        self.assertEqual(len(lines), 1, out)
        self.assertIn("no file to remove", lines[0])
        self.assertNotIn("already done", lines[0])

    def test_a_dry_run_of_an_installed_reaper_says_already_installed_in_both_places(self):
        out, error = self.reaper_only()
        self.assertIsNone(error, error)
        out, error = self.reaper_only("--dry-run")
        self.assertIsNone(error, error)
        self.assertEqual(self.statuses(out)["cloud reaper"], ["already done"])
        self.assertIn("is already installed", out)
        self.assertNotIn("would be installed", out)

    def refusal_cases(self):
        def drop(name):
            return lambda path: path.write_text("".join(l + "\n" for l in self.CLOUD_ENV_GOOD.split("\n") if l and not l.startswith(name + "=")))

        def replace(old, new):
            def run(path):
                text = path.read_text()
                self.assertIn(old, text)
                path.write_text(text.replace(old, new))
            return run

        def stranger(path):
            return mock.patch.object(os, "geteuid", lambda: os.lstat(str(path)).st_uid + 1)

        def symlink(path):
            target = path.parent.parent / "elsewhere.env"
            target.write_text(self.CLOUD_ENV_GOOD)
            os.chmod(str(target), 0o600)
            path.unlink()
            os.symlink(str(target), str(path))

        def directory(path):
            path.unlink()
            path.mkdir()

        def hardlink(path):
            os.link(str(path), str(path.parent / "second-name.env"))

        def group_writable_parent(path):
            os.chmod(str(path.parent), 0o770)

        def not_text(path):
            path.write_bytes(b"\xff\xfe\x00")
            os.chmod(str(path), 0o600)

        return [
            ("missing", "is missing: create it", lambda path: path.unlink(), None),
            ("mode 0644", "has mode 0644", lambda path: os.chmod(str(path), 0o644), None),
            ("mode 0620", "has mode 0620", lambda path: os.chmod(str(path), 0o620), None),
            ("not text", "is not UTF-8 text", not_text, None),
            ("not the user's", "is owned by another user", None, stranger),
            ("a symlink", "is a symlink or cannot be opened", symlink, None),
            ("a directory", "is not a regular file", directory, None),
            ("a hard link", "has more than one hard link", hardlink, None),
            ("a group-writable parent", "is in a directory that is group- or world-writable", group_writable_parent, None),
            ("no cluster server", "lacks the required setting CW_CLOUD_SERVER", drop("CW_CLOUD_SERVER"), None),
            ("no namespace", "lacks the required setting CW_CLOUD_NAMESPACE", drop("CW_CLOUD_NAMESPACE"), None),
            ("no vault name", "lacks the required setting CW_VAULT_NAME", drop("CW_VAULT_NAME"), None),
            ("no vault subscription", "lacks the required setting CW_VAULT_SUBSCRIPTION", drop("CW_VAULT_SUBSCRIPTION"), None),
            ("no allowed repos", "lacks the required setting CW_ALLOWED_REPOS", drop("CW_ALLOWED_REPOS"), None),
            ("no image", "lacks the required setting CW_CLOUD_IMAGE", drop("CW_CLOUD_IMAGE"), None),
            ("invalid allowed repos", "CW_ALLOWED_REPOS must be a comma-separated list", replace("acme-org/widget-service", "*"), None),
            ("a tag, not a digest", "CW_CLOUD_IMAGE must be an image by digest", replace("@sha256:" + "ab" * 32, ":latest"), None),
            ("a quoted value", "CW_VAULT_NAME is quoted", replace("CW_VAULT_NAME=acme-vault", 'CW_VAULT_NAME="acme-vault"'), None),
            ("an export line", "is not KEY=VALUE", replace("CW_VAULT_NAME=", "export CW_VAULT_NAME="), None),
            ("an unknown key", "is not a setting this launcher knows", replace("CW_VAULT_NAME=", "CW_NOT_A_SETTING=1\nCW_VAULT_NAME="), None),
            ("a bad server", "CW_CLOUD_SERVER must be an https URL", replace("https://api.acme.example:6443", "api.acme.example:6443"), None),
            ("a non-GUID subscription", "CW_VAULT_SUBSCRIPTION must be a subscription GUID", replace("00000000-0000-4000-8000-000000000001", "acme-sub"), None),
            ("a bad namespace", "CW_CLOUD_NAMESPACE must be a DNS label", replace("acme-cw", "default"), None),
            ("a bad vault name", "CW_VAULT_NAME must be a vault name", replace("acme-vault", "1x"), None),
        ]

    def refusal_failures(self):
        """Each bad settings file: exit 1, ONE named line on stderr, nothing written, no service manager call.
        The labels of the cases that did not hold."""
        failed = []
        for label, expected, prepare, patch_factory in self.refusal_cases():
            try:
                self.setUp()
                path = self.ensure_cloud_env()
                if prepare is not None:
                    prepare(path)
                before = tree_of(self.home)
                if patch_factory is None:
                    code, out, err = self.run_install("--cloud-reaper-only")
                else:
                    with patch_factory(path):
                        code, out, err = self.run_install("--cloud-reaper-only")
                self.assertEqual(code, 1, label)
                self.assertIn("cloud reaper not installed: ", err, label)
                self.assertIn(expected, err, label)
                self.assertEqual(len([line for line in err.splitlines() if line.strip()]), 1, label)
                self.assertNotIn("acme-", out + err, label)
                self.assertEqual(tree_of(self.home), before, label)
                self.assertEqual(self.machine.calls, [], label)
                self.assertFalse(self.reaper_path().exists(), label)
            except Exception as err:   # an AssertionError, or a crash a broken check lets through
                failed.append("%s: %s" % (label, err))
        return failed

    def test_each_bad_settings_file_is_refused_by_name_and_nothing_is_written(self):
        self.assertEqual(self.refusal_failures(), [])

    def test_a_good_settings_file_passes_and_no_value_is_ever_printed(self):
        out, error = self.reaper_only()
        self.assertIsNone(error, error)
        self.assertTrue(self.reaper_path().exists())
        self.assertIsNone(sb.reaper_settings_problem(env={"CW_CLOUD_TOKEN_FILE": "/home/user/.cw/token"}))
        self.assertNotIn("acme-vault", out)

    def test_the_good_file_is_one_the_launchers_own_reader_accepts(self):
        path = self.ensure_cloud_env()
        launcher = sb.launcher_module()
        values = launcher.parse_settings(launcher._read_settings_file(str(path)), str(path))
        self.assertEqual(sorted(values), sorted(name for name, required, _ in launcher.SETTINGS if required))

    def test_the_refusal_carries_the_launchers_own_wording_and_no_value(self):
        path = self.ensure_cloud_env()
        path.write_text(path.read_text().replace("acme-vault", '"acme-vault"'))
        problem = sb.reaper_settings_problem(env={"CW_CLOUD_TOKEN_FILE": "/home/user/.cw/token"})
        self.assertTrue(problem.startswith("cloud reaper not installed: the settings file "), problem)
        self.assertIn("CW_VAULT_NAME is quoted", problem)
        self.assertNotIn("acme-vault", problem)
        self.assertNotIn("\n", problem)

    def test_a_check_by_name_presence_only_is_caught(self):
        """The old rule: a name is held when a line `NAME=something` is there. It passes what the launcher refuses."""
        def by_name(path=None, env=None):
            held = set()
            for line in sb.cloud_settings_path().read_text().split("\n"):
                key, sign, value = line.strip().partition("=")
                if sign and value.strip():
                    held.add(key.strip())
            return None if set(sb.REAPER_CLUSTER_NAMES[:2] + sb.REAPER_VAULT_NAMES) <= held else "cloud reaper not installed: a name is missing"
        with mock.patch.object(sb, "reaper_settings_problem", by_name):
            failed = self.refusal_failures()
        labels = [f.split(":")[0] for f in failed]
        for label in ("a quoted value", "an export line", "a bad server", "a non-GUID subscription", "a bad namespace",
                      "no allowed repos", "no image", "a hard link", "a group-writable parent", "a symlink"):
            self.assertNotIn(label, [l for l in [c[0] for c in self.refusal_cases()] if l not in labels], label)

    def test_a_check_that_skips_the_regular_file_guard_is_caught_for_a_directory(self):
        with mock.patch.object(stat, "S_ISREG", lambda mode: True):
            failed = self.refusal_failures()
        self.assertTrue([f for f in failed if f.startswith("a directory")], failed)

    def test_an_install_with_no_settings_check_is_caught(self):
        with mock.patch.object(sb, "reaper_settings_problem", lambda *a, **k: None):
            failed = self.refusal_failures()
        self.assertEqual(len(failed), len(self.refusal_cases()), "the mutant must break every case: %s" % failed)

    # -- the login file's default (ask #982, decision A): the install stays one command
    def default_login(self):
        return self.home / ".local" / "state" / "fleet-switchboard" / "cloud-reaper-token"

    def reaper_only_with_default(self, *flags):
        """The install as the owner runs it: CW_CLOUD_TOKEN_FILE is in neither the environment nor cloud.env."""
        self.ensure_cloud_env()
        os.environ.pop("CW_CLOUD_TOKEN_FILE", None)   # the patcher of ensure_cloud_env puts the variable back at the test's end
        return self.reaper_only_no_token(*flags)

    def reaper_only_no_token(self, *flags):
        out = io.StringIO()
        args = sb.build_parser().parse_args(["install", "--cloud-reaper-only"] + list(flags))
        installer = sb.Installer(self.machine, self.daemons, time.time, self.PLATFORM, REPO, dry_run=args.dry_run, out=out,
                                 shared_profile=args.shared_profile, profile=args.profile, gh_user=args.gh_user)
        try:
            installer.install_cloud_reaper_only()
        except sb.InstallError as err:
            return out.getvalue(), str(err)
        return out.getvalue(), None

    def login_failures(self):
        """The default's whole behaviour in one run; the labels of what did not hold (a mutant must make this non-empty)."""
        failed = []

        def check(label, test):
            try:
                test()
            except Exception as err:
                failed.append("%s: %s" % (label, err))

        self.setUp()
        path = self.ensure_cloud_env()
        settings_before = {str(p): (p.read_bytes() if p.is_file() else None) for p in path.parent.rglob("*")}
        out, error = self.reaper_only_with_default()
        state = self.default_login()
        check("one command", lambda: self.assertIsNone(error, error))
        check("printed", lambda: self.assertIn("cloud reaper: login file %s (default; set CW_CLOUD_TOKEN_FILE to change it)\n" % state, out))
        check("directory 0700", lambda: self.assertEqual(stat.S_IMODE(os.stat(str(state.parent)).st_mode), 0o700))
        check("no group or world access", lambda: self.assertEqual(stat.S_IMODE(os.stat(str(state.parent)).st_mode) & 0o077, 0))
        check("the file is not made by the installer", lambda: self.assertFalse(state.exists()))
        check("in the service environment", lambda: self.assertIn(str(state), self.reaper_path().read_text()))
        check("cloud.env byte-identical", lambda: self.assertEqual(
            {str(p): (p.read_bytes() if p.is_file() else None) for p in path.parent.rglob("*")}, settings_before))
        check("not in cloud.env", lambda: self.assertNotIn("CW_CLOUD_TOKEN_FILE", path.read_text()))
        return failed

    def test_the_install_is_one_command_and_the_default_is_chosen_and_printed(self):
        out, error = self.reaper_only_with_default()
        self.assertIsNone(error, error)
        self.assertIn("cloud reaper: login file %s (default; set CW_CLOUD_TOKEN_FILE to change it)" % self.default_login(), out)
        self.assertTrue(self.default_login().is_absolute())
        self.assertIn(str(self.default_login()), self.reaper_path().read_text())

    def test_the_default_directory_is_0700_and_the_file_is_not_made_by_the_installer(self):
        old = os.umask(0)
        try:
            out, error = self.reaper_only_with_default()
        finally:
            os.umask(old)
        self.assertIsNone(error, error)
        self.assertEqual(stat.S_IMODE(os.stat(str(self.default_login().parent)).st_mode), 0o700)
        self.assertFalse(self.default_login().exists())
        self.assertEqual(stat.S_IMODE(os.stat(str(self.default_login().parent)).st_mode) & 0o077, 0)

    def test_an_existing_directory_others_can_reach_is_refused_and_never_loosened_or_tightened(self):
        for mode in (0o755, 0o770, 0o707):
            self.setUp()
            self.ensure_cloud_env()
            state = self.default_login().parent
            state.mkdir(parents=True)
            os.chmod(str(state), mode)
            before = tree_of(self.home)
            out, error = self.reaper_only_with_default()
            self.assertIsNotNone(error, "%04o" % mode)
            self.assertIn("cloud reaper not installed: the login file's directory", error)
            self.assertEqual(len(error.splitlines()), 1)
            self.assertEqual(stat.S_IMODE(os.stat(str(state)).st_mode), mode)
            self.assertEqual(tree_of(self.home), before)
            self.assertEqual(self.machine.calls, [])
            self.assertFalse(self.reaper_path().exists())

    def test_the_plist_or_unit_carries_the_default_and_cloud_env_is_byte_identical(self):
        self.assertEqual(self.login_failures(), [])

    def test_a_dry_run_makes_no_directory_but_prints_the_default(self):
        self.ensure_cloud_env()
        os.environ.pop("CW_CLOUD_TOKEN_FILE", None)
        before = tree_of(self.home)
        out, error = self.reaper_only_no_token("--dry-run")
        self.assertIsNone(error, error)
        self.assertIn("login file %s (default;" % self.default_login(), out)
        self.assertEqual(tree_of(self.home), before)
        self.assertFalse(self.default_login().parent.exists())

    def test_a_set_token_file_wins_and_no_default_is_made(self):
        out, error = self.reaper_only()   # the fixture sets CW_CLOUD_TOKEN_FILE=/home/user/.cw/token
        self.assertIsNone(error, error)
        self.assertNotIn("login file", out)
        self.assertIn("/home/user/.cw/token", self.reaper_path().read_text())
        self.assertNotIn(str(self.default_login()), self.reaper_path().read_text())
        self.assertFalse(self.default_login().parent.exists())

    def test_a_relative_token_file_is_refused_by_name(self):
        self.ensure_cloud_env()
        before = tree_of(self.home)
        with mock.patch.dict(os.environ, {"CW_CLOUD_TOKEN_FILE": "state/token"}):
            code, out, err = self.run_install("--cloud-reaper-only")
        self.assertEqual(code, 1)
        self.assertIn("cloud reaper not installed: CW_CLOUD_TOKEN_FILE must be an absolute path", err)
        self.assertEqual(tree_of(self.home), before)
        self.assertEqual(self.machine.calls, [])

    def test_a_build_that_writes_the_default_into_cloud_env_is_caught(self):
        real = sb.make_reaper_login_directory

        def mutant(path):
            real(path)
            with open(str(sb.cloud_settings_path()), "a") as handle:
                handle.write("CW_CLOUD_TOKEN_FILE=%s\n" % path)
        with mock.patch.object(sb, "make_reaper_login_directory", mutant):
            failed = self.login_failures()
        self.assertTrue([f for f in failed if "byte-identical" in f or "not in cloud.env" in f], failed)

    def test_a_build_that_makes_the_directory_0755_is_caught(self):
        def mutant(path):
            os.makedirs(str(Path(path).parent))
            os.chmod(str(Path(path).parent), 0o755)
        with mock.patch.object(sb, "make_reaper_login_directory", mutant):
            failed = self.login_failures()
        self.assertTrue([f for f in failed if "directory 0700" in f], failed)

    def test_a_build_without_the_default_fails_the_one_command_test(self):
        def mutant(env):
            value = (env.get("CW_CLOUD_TOKEN_FILE") or "").strip()
            if value:
                return value, False, None
            return None, False, "cloud reaper not installed: the settings file is missing the cluster login name CW_CLOUD_TOKEN_FILE"
        with mock.patch.object(sb, "reaper_login_file", mutant):
            failed = self.login_failures()
        self.assertTrue([f for f in failed if f.startswith("one command")], failed)

    # -- the leftover login file and XDG_STATE_HOME (review round)
    def test_the_uninstall_says_the_login_file_and_its_directory_are_left_and_how_to_remove_them(self):
        self.reaper_only()
        self.machine.calls.clear()
        out = io.StringIO()
        installer = sb.Installer(self.machine, self.daemons, time.time, self.PLATFORM, REPO, out=out)
        installer.uninstall_cloud_reaper_only()
        text = out.getvalue()
        login = str(sb.reaper_default_login_file())
        self.assertIn("the login file %s and its directory were left in place (a leftover token file" % login, text)
        self.assertIn("`rm %s`" % login, text)
        self.assertIn("`rmdir %s`" % str(Path(login).parent), text)

    def test_the_quickstart_says_the_login_file_is_left(self):
        text = (REPO / "docs" / "cloud-operator-quickstart.md").read_text()
        self.assertIn("It leaves the login file and its directory in place (a leftover token file", text)

    def test_the_default_login_file_ignores_xdg_state_home_and_the_docs_say_so(self):
        state = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, str(state), True)
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(state)}):
            self.assertEqual(sb.reaper_login_file({})[0], str(self.default_login()))
        text = (REPO / "docs" / "cloud-operator-quickstart.md").read_text()
        self.assertIn("it does not follow `XDG_STATE_HOME`", text)

    # -- the launcher module cannot be loaded (review round: a named refusal, never a traceback)
    LOADER_LINE = "cloud reaper not installed: the launcher module cloud/launcher/cloud_worker.py could not be loaded (%s)"

    def kit_with_launcher(self, content=None, make=None):
        kit = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, str(kit), True)
        (kit / "cloud" / "launcher").mkdir(parents=True)
        target = kit / "cloud" / "launcher" / "cloud_worker.py"
        if make is not None:
            make(target)
        elif content is not None:
            target.write_text(content)
        return kit

    def loader_cases(self):
        def unreadable(target):
            target.write_text("x = 1\n")
            os.chmod(str(target), 0)
        return [("a missing file", None, None, "FileNotFoundError"),
                ("a directory in its place", None, lambda t: t.mkdir(), "IsADirectoryError"),
                ("a syntax error", "def (:\n", None, "SyntaxError"),
                ("an error on import", "raise RuntimeError('boom-secret-text')\n", None, "RuntimeError"),
                ("an unreadable file", None, unreadable, None)]

    def loader_failures(self):
        failed = []
        for label, content, make, name in self.loader_cases():
            kit = self.kit_with_launcher(content, make)
            if label == "an unreadable file" and os.access(str(kit / "cloud" / "launcher" / "cloud_worker.py"), os.R_OK):
                continue   # a privileged user reads a mode 0 file: the case cannot be made
            self.ensure_cloud_env()
            before = tree_of(self.home)
            with mock.patch.object(sb, "KIT_ROOT", kit):
                try:
                    out, error = self.reaper_only()
                except Exception as err:   # a raw traceback is the failure
                    failed.append("%s: raised %s" % (label, type(err).__name__))
                    continue
            if label == "an unreadable file":
                ok = error is not None and error.startswith(self.LOADER_LINE.split("(%s)")[0])
            else:
                ok = error == self.LOADER_LINE % name
            if not ok:
                failed.append("%s: %r" % (label, error))
            elif tree_of(self.home) != before or "boom-secret-text" in error:
                failed.append("%s: wrote something or showed the error text" % label)
        return failed

    def test_a_launcher_module_that_cannot_be_loaded_is_one_named_refusal_and_nothing_is_written(self):
        self.assertEqual(self.loader_failures(), [])
        self.assertEqual(self.machine.calls, [])

    def test_the_unguarded_loader_is_caught(self):
        def raw():
            return sb.launcher_module(), None
        with mock.patch.object(sb, "load_launcher_module", raw):
            failed = self.loader_failures()
        self.assertTrue(failed, "the mutant must be caught")
        self.assertTrue([f for f in failed if "raised" in f], failed)

    # -- the login file is checked as a file (review round)
    def login_state_cases(self):
        def link(path):
            victim = self.home / "victim"
            victim.write_text("x")
            os.symlink(str(victim), str(path))

        def folder(path):
            path.mkdir()

        def loose(path):
            path.write_text("x")
            os.chmod(str(path), 0o644)
        return [("a symlink", link, "is a symlink"), ("a directory", folder, "is not a regular file"),
                ("mode 0644", loose, "is accessible by others")]

    def login_state_failures(self, explicit):
        failed = []
        for label, make, words in self.login_state_cases():
            home = Path(tempfile.mkdtemp())
            self.addCleanup(shutil.rmtree, str(home), True)
            path = home / "cloud-reaper-token"
            make(path)
            if explicit:
                env = {"CW_CLOUD_TOKEN_FILE": str(path)}
            else:
                self.default_login().parent.mkdir(parents=True, exist_ok=True)
                os.chmod(str(self.default_login().parent), 0o700)
                os.rename(str(path), str(self.default_login()))
                path = self.default_login()
                env = {}
            problem = sb.reaper_login_file(env)[2]
            if not (problem and problem.startswith("cloud reaper not installed: ") and " already exists and %s:" % words in problem
                    and problem.endswith("remove it or set CW_CLOUD_TOKEN_FILE") and "\n" not in problem):
                failed.append("%s: %r" % (label, problem))
            if not explicit:
                shutil.rmtree(str(self.default_login()), True) if path.is_dir() and not path.is_symlink() else os.unlink(str(path))
        return failed

    def test_a_login_file_that_is_a_symlink_a_directory_or_loose_is_refused_by_name_default_and_explicit(self):
        self.assertEqual(self.login_state_failures(True), [])
        self.assertEqual(self.login_state_failures(False), [])

    def test_the_default_login_path_as_a_symlink_stops_the_install_and_writes_nothing(self):
        self.ensure_cloud_env()
        os.environ.pop("CW_CLOUD_TOKEN_FILE", None)
        self.default_login().parent.mkdir(parents=True)
        os.chmod(str(self.default_login().parent), 0o700)
        victim = self.home / "victim"
        victim.write_text("x")
        os.symlink(str(victim), str(self.default_login()))
        before = tree_of(self.home)
        code, out, err = self.run_install("--cloud-reaper-only")
        self.assertEqual(code, 1)
        self.assertIn("already exists and is a symlink: remove it or set CW_CLOUD_TOKEN_FILE", err)
        self.assertEqual(tree_of(self.home), before)
        self.assertEqual(self.machine.calls, [])

    def test_a_login_file_of_another_owner_is_refused_through_the_stat_seam(self):
        path = self.home / "tok"
        path.write_text("x")
        os.chmod(str(path), 0o600)
        real = os.lstat(str(path))
        other = os.stat_result((real.st_mode, real.st_ino, real.st_dev, 1, real.st_uid + 1, real.st_gid, 1, 0, 0, 0))
        with mock.patch.object(sb, "login_file_stat", lambda p: other):
            problem = sb.reaper_login_file({"CW_CLOUD_TOKEN_FILE": str(path)})[2]
        self.assertIn("already exists and is not yours: remove it or set CW_CLOUD_TOKEN_FILE", problem)

    def test_a_regular_file_of_your_own_mode_0600_or_an_absent_file_is_fine(self):
        path = self.home / "tok"
        self.assertIsNone(sb.reaper_login_file({"CW_CLOUD_TOKEN_FILE": str(path)})[2])
        path.write_text("x")
        os.chmod(str(path), 0o600)
        self.assertIsNone(sb.reaper_login_file({"CW_CLOUD_TOKEN_FILE": str(path)})[2])

    def test_a_build_that_does_not_check_the_login_file_is_caught(self):
        with mock.patch.object(sb, "login_file_problem", lambda path: None):
            self.assertTrue(self.login_state_failures(True))
            self.assertTrue(self.login_state_failures(False))

    def test_the_full_install_does_not_check_the_settings_file(self):
        self.assertFalse(sb.cloud_settings_path().exists())
        out, error = self.install("--opencode", self.machine.binary, "--with-cloud-reaper")
        self.assertIsNone(error, error)
        self.assertTrue(self.reaper_path().exists())


class TestTheReaperOnlyInstallOnMacOS(TheReaperOnlyInstall, InstallCase):
    PLATFORM = "darwin"


class TestTheReaperOnlyInstallOnLinux(TheReaperOnlyInstall, InstallCase):
    PLATFORM = "linux"
