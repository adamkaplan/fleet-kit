"""Test classes moved out of bin/test-switchboard (text unchanged): cases_141 (one path expression, now REPO)."""
from pathlib import Path
from unittest import mock
import ast
import fcntl
import inspect
import io
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
import types
import unittest
from support.fake_hubs import FLOOR_CONFIG, LEDGER_HEAD
from support.herdr_world import StandInPids, daemon_text
from support.loader import sb, switchboard_source
from support.orders_and_adapters import BoundedList, BoundedOut
from support.paths import REPO
from support.process_and_ci import watch_parent
from test_cases_07 import TestHeavySlots
from test_cases_20 import TestHeavyQueueLogic
from test_cases_28 import LedgerBase
from support.source_scans import fast_segment_reader


class TestWholeRead(LedgerBase):
    """#1047: a rating is recorded only from a whole read of the pull request's changed files (read from GitHub), and a verdict is recorded exactly as given."""

    FILES = ("src/a.py", "docs/long.md", "docs/b.md")
    HEAD2 = "e" * 40

    def setUp(self):
        super().setUp()
        self.extra_config = dict(FLOOR_CONFIG, plan_gates={"repos": {"acme/app": {"mode": "shadow"}}})
        self.configure()
        self.pr = dict(self.pr, baseRefOid="c" * 40, changedFiles=3, files=[{"path": p, "additions": 1, "deletions": 0} for p in self.FILES])

    def records(self):
        return [e for e in self.ledger() if e["kind"] == "review_record"]

    def block(self, rows, verdict="approve", findings="", head=None, reviewer="impact"):
        path = self.world.state / "block.txt"
        head_line = "head: %s\n" % (head or LEDGER_HEAD)
        scored = "impact-action: none\nimpact-severity: Marginal\nimpact-probability: Remote\nimpact-reason: a reason\n" if reviewer == "impact" else ""
        path.write_text("verdict: %s\n%s%sfiles-read:\n%s\nfindings:\n%s" % (verdict, head_line, scored, "\n".join("- %s | %d | %d" % r for r in rows), findings))
        return str(path)

    def record(self, rows, reviewer="impact", **kw):
        return self.run_as("coder", "review", "record", self.PR, "--reviewer", reviewer, "--block", self.block(rows, reviewer=reviewer, **kw))

    WHOLE = (("src/a.py", 30, 30), ("docs/long.md", 900, 900), ("docs/b.md", 12, 12))

    def check_behaviour(self):
        """Every claim about the whole-read rule, as assertions over the real command (a mutant of the rule must fail at least one)."""
        before = len(self.records())
        code, out, err = self.record(self.WHOLE)
        self.assertEqual((code, len(self.records()) - before), (0, 1), err)
        self.assertEqual((self.records()[-1]["files_read"], self.records()[-1]["files_total"]), (3, 3))
        before = len(self.records())
        code, out, err = self.record((("src/a.py", 30, 30), ("docs/long.md", 280, 900), ("docs/b.md", 12, 12)))
        self.assertEqual((code, len(self.records()) - before), (2, 0))
        self.assertIn("docs/long.md", err)
        self.assertIn("line 281", err)
        code, out, err = self.record(self.WHOLE[:2])   # omits one changed file
        self.assertEqual((code, len(self.records()) - before), (2, 0))
        self.assertIn("docs/b.md", err)
        code, out, err = self.record(self.WHOLE[:2] + (("docs/other.md", 12, 12),))   # the right length, one wrong name
        self.assertEqual((code, len(self.records()) - before), (2, 0))
        self.assertIn("docs/b.md", err)
        self.pr = dict(self.pr, changedFiles=4, files=self.pr["files"] + [{"path": "src/only-github.py"}])   # GitHub lists a file the block omits
        code, out, err = self.record(self.WHOLE)
        self.assertEqual((code, len(self.records()) - before), (2, 0))
        self.assertIn("src/only-github.py", err)
        self.pr = dict(self.pr, changedFiles=9)   # GitHub's own list is cut
        code, out, err = self.record(self.WHOLE)
        self.assertEqual((code, len(self.records()) - before), (2, 0))
        self.assertIn("GitHub listed 4 of 9", err)

    def test_s3_s5_s7_s8_s9_the_whole_read_is_recorded_and_a_short_one_refused_naming_the_file_and_the_line(self):
        self.check_behaviour()

    def bound_rows(self, a, b):
        return (("src/a.py", a, b), ("docs/long.md", 900, 900), ("docs/b.md", 12, 12))

    def set_counts(self, counts):
        self.pr = dict(self.pr, files=[{"path": p, "additions": counts.get(p, 1), "deletions": 0} for p in self.FILES])

    def check_bound(self):
        """The bound: a row below GitHub's additions + deletions is refused (total and lines read both), met exactly is recorded, 0 | 0 only where the bound is 0."""
        self.set_counts({"src/a.py": 280})
        before = len(self.records())
        for rows in ((("src/a.py", 279, 279),) + self.WHOLE[1:], (("src/a.py", 0, 0),) + self.WHOLE[1:], (("src/a.py", 100, 100),) + self.WHOLE[1:], (("src/a.py", 100, 280),) + self.WHOLE[1:]):
            code, out, err = self.record(rows)
            self.assertEqual((code, len(self.records()) - before), (2, 0), rows)
            self.assertIn("src/a.py", err)
            self.assertIn("280", err)
        code, out, err = self.record((("src/a.py", 280, 279),) + self.WHOLE[1:])   # read below the bound while claiming a lower total
        self.assertEqual(code, 2)
        code, out, err = self.record(self.bound_rows(280, 280))   # met exactly
        self.assertEqual((code, len(self.records()) - before), (0, 1), err)
        self.set_counts({"src/a.py": 0})   # binary or renamed: 0 | 0 is honest
        code, out, err = self.record(self.bound_rows(0, 0))
        self.assertEqual(code, 0, err)
        self.set_counts({"src/a.py": 3})   # additions and deletions both count
        self.pr["files"][0]["deletions"] = 4
        code, out, err = self.record(self.bound_rows(6, 6))
        self.assertEqual(code, 2)
        code, out, err = self.record(self.bound_rows(7, 7))
        self.assertEqual(code, 0, err)

    def record_file_rows(self, rows):
        return self.run_as("coder", "review", "record", self.PR, "--reviewer", "impact", "--block-file", self.block(rows))

    def check_block_file_bound(self):
        """S9 (#1126): --block-file goes through the same whole-read check as --block."""
        self.set_counts({"src/a.py": 280})
        before = len(self.records())
        code, out, err = self.record_file_rows((("src/a.py", 279, 279),) + self.WHOLE[1:])
        self.assertEqual((code, len(self.records()) - before), (2, 0), err)
        self.assertIn("src/a.py", err)
        self.assertIn("280", err)
        code, out, err = self.record_file_rows(self.bound_rows(280, 280))
        self.assertEqual((code, len(self.records()) - before), (0, 1), err)

    def test_s9_block_file_is_refused_below_the_whole_read_bound_and_recorded_when_met(self):
        self.check_block_file_bound()

    def test_s9_a_mutant_that_bypasses_the_bound_for_block_file_fails(self):
        real = sb.whole_read_problem
        for name, mutant in (("no bound at all", lambda rows, listed, bounds=None: real(rows, listed, None)),
                             ("no check", lambda rows, listed, bounds=None: None)):
            with self.subTest(name), mock.patch.object(sb, "whole_read_problem", mutant):
                with self.assertRaises(AssertionError):
                    self.check_block_file_bound()
        self.assertEqual(sb.whole_read_problem, real)

    def test_the_bound_refuses_a_total_below_githubs_count_and_accepts_it_met_exactly(self):
        self.check_bound()

    def test_a_mutant_that_trusts_the_blocks_total_fails_the_bound_check(self):
        real = sb.whole_read_problem
        def trusts_total(rows, listed, bounds=None):
            return real(rows, listed, None)
        def ignores_read(rows, listed, bounds=None):   # checks the total only
            return real([(p, t, t) for p, r, t in rows], listed, bounds)
        def ignores_total(rows, listed, bounds=None):   # checks the lines read only
            return real([(p, r, r) for p, r, t in rows], listed, bounds)
        for name, mutant in (("trusts the block's total", trusts_total), ("ignores the lines read", ignores_read), ("ignores the total", ignores_total)):
            with self.subTest(name), mock.patch.object(sb, "whole_read_problem", mutant):
                with self.assertRaises(AssertionError):
                    self.check_bound()
        self.assertEqual(sb.whole_read_problem, real)

    def test_s10_each_mutant_of_the_rule_fails_the_behaviour_check(self):
        real_problem, real_paths = sb.whole_read_problem, sb.pr_changed_paths
        def accepts_short(rows, listed, bounds=None):
            return None
        def count_only(rows, listed, bounds=None):
            return None if len(rows) >= len(listed) else real_problem(rows, listed, bounds)
        def trusts_block(rows, listed, bounds=None):
            return real_problem(rows, [r[0] for r in rows], bounds)
        for name, mutant in (("accepts a short list", accepts_short), ("compares only the count", count_only), ("trusts the block's own list", trusts_block)):
            with self.subTest(name), mock.patch.object(sb, "whole_read_problem", mutant):
                with self.assertRaises(AssertionError):
                    self.check_behaviour()
        self.assertEqual(sb.whole_read_problem, real_problem)
        self.assertEqual(sb.pr_changed_paths, real_paths)

    def test_s4_an_incomplete_block_is_recorded_with_a_short_list_and_counts_for_nothing(self):
        code, out, err = self.record(self.WHOLE[:1], verdict="incomplete")
        self.assertEqual(code, 0, err)
        (entry,) = self.records()
        self.assertEqual((entry["verdict"], entry["files_read"], entry["files_total"]), ("incomplete", 1, 3))
        self.assertEqual(sb.plan_ledger.review_records_at(self.ledger(), self.PR, LEDGER_HEAD)["recorded"]["impact"], "incomplete")

    def test_1047_a_malformed_or_duplicate_files_read_row(self):
        path = self.world.state / "block.txt"
        for verdict, expect in (("approve", 2), ("incomplete", 0)):
            path.write_text("verdict: %s\nhead: %s\nimpact-action: none\nfiles-read:\n- src/a.py | many | 30\nfindings:\n" % (verdict, LEDGER_HEAD))
            code, out, err = self.run_as("coder", "review", "record", self.PR, "--reviewer", "impact", "--block", str(path))
            self.assertEqual(code, expect, err)
            if expect == 2:
                self.assertIn("is not `- <path>", err)
        self.assertIsNone(sb.whole_read_problem([("a", 5, 5), ("a", 3, 5)], ["a"]))   # the fuller of two rows for one path counts
        self.assertIn("line 4", sb.whole_read_problem([("a", 3, 5), ("a", 3, 5)], ["a"]))

    def test_1458_the_short_files_read_refusal_names_the_repo_path_form(self):
        why = sb.whole_read_problem([("app.py", 5, 5)], ["bin/widget-api/app.py", "docs/notes.md"])
        for part in ("not read: bin/widget-api/app.py", "repo path", "files.txt", "e.g. bin/widget-api/app.py"):
            self.assertIn(part, why)
        self.assertEqual(why.count("\n"), 0)
        self.assertIsNone(sb.whole_read_problem([("a", 5, 5)], ["a"]))

    def test_1522_s1_the_definition_says_lines_in_its_diff_is_the_line_count_of_that_files_diff(self):
        text = (REPO / "agents" / "reviewers" / "reviewer-impact.md").read_text()
        self.assertEqual(self.diff_count_sentences(text), 1)
        self.assertEqual(self.diff_count_sentences(text.replace("never the length of the changed file", "")), 0)   # mutant: the sentence removed

    @staticmethod
    def diff_count_sentences(text):
        return len([s for s in re.split(r"(?<=\.) ", text.replace("\n", " ")) if "lines in its diff" in s and "line count of that file's own diff" in s and "never the length of the changed file" in s])

    def test_1522_s2_a_block_built_by_the_instructions_method_for_a_14000_line_diff_is_recorded_unedited(self):
        diff = self.world.state / "big.diff"
        diff.write_text("".join("+line %d\n" % i for i in range(13990)) + "\n" * 10)
        counted = int(subprocess.run(["wc", "-l", str(diff)], capture_output=True, text=True).stdout.split()[0])
        self.assertEqual(counted, 14000)
        self.set_counts({"src/a.py": 13990})
        before = len(self.records())
        code, out, err = self.record((("src/a.py", counted, counted),) + self.WHOLE[1:])
        self.assertEqual((code, len(self.records()) - before), (0, 1), err)

    def test_1522_s3_the_refusal_for_678_of_14000_names_the_row_form_and_what_the_third_field_counts(self):
        why = sb.whole_read_problem([("src/a.py", 678, 14000)], ["src/a.py"])
        for part in ("- <path> | <lines read> | <lines in its diff>", "line count of that file's diff", "read to line 678 of 14000"):
            self.assertIn(part, why)
        self.set_counts({"src/a.py": 1})
        code, out, err = self.record((("src/a.py", 678, 14000),) + self.WHOLE[1:])
        self.assertIn("line count of that file's diff", err)
        self.assertEqual(code, 2)
        old = "src/a.py was read to line 678 of 14000: the first unread line is line 679 (chunks of 200 lines; read every file to its last line)"
        self.assertNotIn("line count of that file's diff", old)   # mutant: the old message lacks the words

    def test_1047_an_uncited_mark_is_replaced_by_a_later_record_and_shown_in_the_state_line(self):
        uncited = "- no rule here | block | src/a.py:4 | vague | fix it\n"
        self.assertEqual(self.record(self.WHOLE, verdict="request-changes", findings=uncited, reviewer="code")[0], 0)
        self.assertEqual(self.record(self.WHOLE, verdict="request-changes", findings=uncited, reviewer="code")[0], 0)
        self.assertEqual(sb.plan_ledger.review_records_at(self.ledger(), self.PR, LEDGER_HEAD)["uncited"], ["code"])
        view = {"pr": self.PR, "known": True, "state": "OPEN", "head": LEDGER_HEAD, "reviews": [{"reviewer": "code", "verdict": "request-changes", "uncited": True}], "checks": None,
                "gates": None, "labels": [], "age_seconds": 1, "examined_head": None, "examined_age_seconds": None}
        self.assertIn("code request-changes (names no rule, does not block)", sb.pr_state_line(view))
        self.assertEqual(self.record(self.WHOLE, verdict="approve", reviewer="code")[0], 0)
        self.assertEqual(sb.plan_ledger.review_records_at(self.ledger(), self.PR, LEDGER_HEAD)["uncited"], [])

    def test_s12_a_head_that_is_not_the_pull_requests_is_refused_naming_both_full_heads(self):
        for given in (self.HEAD2, LEDGER_HEAD[:7] + "f" * 33):
            code, out, err = self.record(self.WHOLE, head=given)
            self.assertEqual(code, 2)
            self.assertIn(given, err)
            self.assertIn(LEDGER_HEAD, err)
        self.assertEqual(self.records(), [])
        self.assertEqual(self.record(self.WHOLE, head=LEDGER_HEAD[:12])[0], 0)
        self.assertEqual(self.records()[-1]["head"], LEDGER_HEAD)

    def test_s13_u2_u5_a_verdict_is_recorded_as_given_and_an_uncited_request_changes_is_marked_and_does_not_block(self):
        cited = "- R-CODE-3 | block | src/a.py:4 | torn write | temp file\n"
        uncited = "- no rule here | block | src/a.py:4 | vague | fix it\n"
        for verdict, findings, mark in (("request-changes", cited, None), ("request-changes", uncited, True), ("approve", "", None), ("comment", uncited, None), ("incomplete", "", None)):
            with self.subTest(verdict=verdict, mark=mark):
                code, out, err = self.record(self.WHOLE, verdict=verdict, findings=findings, reviewer="code")
                self.assertEqual(code, 0, err)
                last = self.records()[-1]
                self.assertEqual((last["verdict"], last.get("uncited")), (verdict, mark))
        self.assertEqual(self.record(self.WHOLE, verdict="request-changes", findings=uncited, reviewer="code")[0], 0)
        code, out, err = self.run_as("coder", "gates", self.PR)
        self.assertIn("code request-changes (names no rule, does not block)", out)
        self.assertNotIn("blocking review(s)", out)
        code, out, err = self.run_as("coder", "review", "blockers", self.PR)
        self.assertIn("names no rule and does not block", out)

    def test_1047_the_blocking_decision_is_one_function_and_each_place_follows_it(self):
        cited = "- R-CODE-3 | block | src/a.py:4 | torn write | temp file\n"
        uncited = "- no rule here | block | src/a.py:4 | vague | fix it\n"
        plan_ledger = sb.plan_ledger
        with self.subTest("record says it does not block"):
            code, out, err = self.record(self.WHOLE, verdict="request-changes", findings=uncited, reviewer="code")
            self.assertEqual(code, 0, err)
            self.assertIn("does not block", out)
        with self.subTest("review_records_at"):
            got = plan_ledger.review_records_at(self.ledger(), self.PR, LEDGER_HEAD)
            self.assertEqual((got["uncited"], got["blocking"]), (["code"], []))
        with self.subTest("gates"):
            out = self.run_as("coder", "gates", self.PR)[1]
            self.assertIn("1 request-changes names no rule and does not block", out)
            self.assertNotIn("blocking review(s)", out)
        with self.subTest("review blockers lists it as not a blocker"):
            out = self.run_as("coder", "review", "blockers", self.PR)[1]
            self.assertIn("does not block (not a blocker)", out)
            self.assertNotIn("blocking finding(s)", out)
        with self.subTest("pr-state line"):
            view = {"pr": self.PR, "known": True, "state": "OPEN", "head": LEDGER_HEAD, "reviews": [{"reviewer": "code", "verdict": "request-changes", "uncited": True}], "checks": None,
                    "gates": None, "labels": [], "age_seconds": 1, "examined_head": None, "examined_age_seconds": None}
            self.assertIn("(names no rule, does not block)", sb.pr_state_line(view))
        with self.subTest("a cited request-changes still blocks everywhere"):
            self.assertEqual(self.record(self.WHOLE, verdict="request-changes", findings=cited, reviewer="code")[0], 0)
            got = plan_ledger.review_records_at(self.ledger(), self.PR, LEDGER_HEAD)
            self.assertEqual((got["uncited"], got["blocking"]), ([], ["code"]))
            self.assertIn("1 blocking review(s)", self.run_as("coder", "gates", self.PR)[1])
            self.assertIn("1 blocking finding(s)", self.run_as("coder", "review", "blockers", self.PR)[1])

    def test_1047_every_function_that_reads_the_uncited_mark_is_in_the_table(self):
        import ast
        found = set()
        for name in ("plan_ledger.py", "fleet-switchboard"):
            text = daemon_text(REPO / "bin" / name)
            segment = fast_segment_reader(text)
            for node in ast.walk(ast.parse(text)):
                if isinstance(node, ast.FunctionDef):
                    inner = [n for n in ast.walk(node) if isinstance(n, ast.FunctionDef) and n is not node]
                    own = segment(node)
                    if "uncited" in own and not any("uncited" in (segment(n) or "") for n in inner):
                        found.add((name, node.name))
        self.assertEqual(found, set(sb.plan_ledger.UNCITED_CONSUMERS), "a reader of the uncited mark is not in plan_ledger.UNCITED_CONSUMERS (or one in it no longer reads it)")

    def test_s14_each_mutant_of_the_uncited_rule_fails_the_check(self):
        def check():
            count = len(self.records())
            self.run_as("coder", "review", "record", self.PR, "--reviewer", "code", "--block", self.block((), verdict="request-changes", findings="- no rule | block | a:1 | x | y\n", reviewer="code"))
            self.assertEqual(len(self.records()), count + 1, "recorded, not refused")
            last = self.records()[-1]
            self.assertEqual((last["verdict"], last.get("uncited")), ("request-changes", True))
            self.assertNotIn("blocking review(s)", self.run_as("coder", "gates", self.PR)[1], "an uncited request-changes does not block")
            self.assertNotIn("blocking finding(s)", self.run_as("coder", "review", "blockers", self.PR)[1])
        check()
        real = sb.parse_review_block
        def softened(text):
            fields, why = real(text)
            if fields and fields["verdict"] == "request-changes" and not fields["blocks"]:
                fields["verdict"] = "comment"
            return fields, why
        real_append = sb.plan_ledger.append_entry
        def refused(text):
            fields, why = real(text)
            return (None, "refused: needs a rule") if fields and fields["verdict"] == "request-changes" and not fields["blocks"] else (fields, why)
        for name, mutant in (("records it as a comment", softened), ("refuses it", refused)):
            with self.subTest(name), mock.patch.object(sb, "parse_review_block", mutant):
                with self.assertRaises(AssertionError):
                    check()
        with self.subTest("gates it as blocking"), mock.patch.object(sb.plan_ledger, "review_blocks", lambda entry: entry.get("verdict") == "request-changes"):
            with self.assertRaises(AssertionError):
                check()
        with self.subTest("drops the mark"), mock.patch.object(sb.plan_ledger, "append_entry", lambda state, entry, now: real_append(state, {k: v for k, v in entry.items() if k != "uncited"}, now)):
            with self.assertRaises(AssertionError):
                check()

    def test_u1_u3_a_refusal_writes_nothing_and_an_old_record_keeps_its_meaning(self):
        old = {"kind": "review_record", "pr": self.PR, "head": LEDGER_HEAD, "reviewer": "code", "verdict": "request-changes", "blocks": 1, "notes": 0, "by": "coder", "summary": ""}
        plan_ledger = sb.plan_ledger
        plan_ledger.append_entry(self.world.state, old, 1700000000)
        before = (self.world.state / "plan-ledger.jsonl").read_bytes() if (self.world.state / "plan-ledger.jsonl").exists() else None
        floor = self.run_as("coder", "impact", "floor", self.PR, "--json")[1]
        self.assertEqual(self.record(self.WHOLE[:1])[0], 2)
        self.assertEqual(self.run_as("coder", "impact", "floor", self.PR, "--json")[1], floor)
        if before is not None:
            self.assertEqual((self.world.state / "plan-ledger.jsonl").read_bytes(), before)
        self.assertIsNone(plan_ledger.read_ledger(self.world.state)[1])
        self.assertEqual(len(self.records()), 1)
        self.assertNotIn("uncited", self.records()[0])
        self.assertEqual(plan_ledger.review_records_at(self.ledger(), self.PR, LEDGER_HEAD)["uncited"], [])

    def test_s2_u4_the_chunk_size_is_one_constant_said_once_in_the_definition(self):
        text = (REPO / "agents" / "reviewers" / "reviewer-impact.md").read_text()
        region = text.split("<!-- chunk:begin -->", 1)[1].split("<!-- chunk:end -->", 1)[0]
        self.assertEqual(region, "RATER_CHUNK_LINES = %d" % sb.RATER_CHUNK_LINES)
        self.assertEqual(text.count("RATER_CHUNK_LINES"), 1)
        self.assertEqual(text.count(str(sb.RATER_CHUNK_LINES)), 1)
        self.assertEqual(switchboard_source().count("RATER_CHUNK_LINES = "), 1)
        self.assertIn("one changed file at a time", text)
        self.assertIn("in the changed-file order", text.replace("one each, in the changed-file order", "in the changed-file order"))

    def test_s15_the_rule_is_documented_in_the_docs_and_the_skill(self):
        for path in (REPO / "docs" / "switchboard.md", REPO / "skills" / "fleet-review" / "SKILL.md"):
            self.assertEqual(path.read_text().count("is recorded exactly as given"), 1, path.name)

    def test_s11_the_matrix_words_name_every_floor_rule_and_the_checkout_writes_them(self):
        words = "\n".join(sb.impact_matrix_lines(sb.impact_matrix_words()))
        file = sb.load_impact_floor().load_matrix(REPO / "docs" / "review-laws" / "impact-matrix.json")
        rules = file["owner_hold"]["delegated_clear"]["score"]["floor"]["rules"]
        self.assertEqual(sum(1 for line in words.splitlines() if line.startswith("floor rule ")), len(rules), "one line per rule the matrix file holds")
        for rule in ("floor-credentials", "floor-identity", "floor-authority"):
            self.assertIn("floor rule %s:" % rule, words)
        self.assertEqual(sb.impact_matrix_lines(sb.impact_matrix_words())[1].count(","), len(file["severities"]) - 1)
        self.assertEqual(sb.impact_matrix_lines(sb.impact_matrix_words())[2].count(","), len(file["probabilities"]) - 1)


class TestHeavyWatchdog(StandInPids, unittest.TestCase):
    """The runaway guard of the heavy wrapper (ask #598): a memory and a time ceiling on the command it started, stopping only what it started. The process table, the
    clock, the pauses and the signals are injected, so nothing here is timed by the machine; every loop is bounded."""

    def setUp(self):
        self.hs = sb.load_heavy_slots()
        self.out, self.signals, self.table_reads, self.started = BoundedOut(), BoundedList(), BoundedList(), BoundedList()
        self.exited = threading.Event()
        self.now = [1000.0]

    def run_watched(self, rows_for, environ_extra=None, status=0, ignore_term=True, rounds=20, step=0.0, lives=True, grace=0.001):
        """run() of `sh -c true` whose command is a fake that lives until it is sent a KILL (or, if `ignore_term` is false, any signal); the watchdog is driven by
        `rows_for(read number)` and a clock that moves `step` seconds per read. Returns the wrapper's exit status."""
        test = self

        def clock():
            test.now[0] += step
            return test.now[0]

        class FakeChild:
            pid = self.px[4242]

            def __init__(child, argv, **kwargs):
                test.started.append(argv)

            def wait(child):
                if not lives:
                    return status   # the command just ends
                if not test.exited.wait(30):
                    raise AssertionError("the fake command was never stopped")
                return -9

        def read_table():
            test.table_reads.append(1)
            if len(test.table_reads) > rounds:
                test.exited.set()   # the bound: a watchdog that never decides ends the test, which then fails its assertions
            return [] if test.exited.is_set() else rows_for(len(test.table_reads))   # what was stopped is gone from the table

        def record(number, sig):
            self.signals.append((number, sig))
            if sig == signal.SIGKILL or not ignore_term:
                self.exited.set()

        environ = {"PATH": os.environ["PATH"], "FLEET_HEAVY": "off"}
        environ.update(environ_extra or {})
        dog = {"read_table": read_table, "pause": lambda seconds: self.stopping.wait(0.001), "killpg": record, "kill": record, "every": 0.001, "grace": grace, "sweep_pause": lambda seconds: None}
        with mock.patch.object(self.hs.subprocess, "Popen", FakeChild):
            return self.hs.run(["sh", "-c", "sleep 1000"], None, 3, 1, "who", environ=environ, out=self.out, clock=clock, sleep=lambda s: None, watchdog=dog)

    def test_s1_a_tree_past_the_memory_ceiling_is_stopped_politely_then_forced_with_137(self):
        rows = lambda n: [(self.px[4242], 1, self.px[4242], 20000 * 1024)]
        self.stopping = threading.Event()
        code = self.run_watched(rows)
        self.assertEqual(code, 137)
        self.assertEqual([sig for _p, sig in self.signals], [signal.SIGTERM, signal.SIGKILL])
        text = self.out.getvalue()
        self.assertEqual(text.count("memory ceiling of 16384 MB"), 1, text)
        self.assertEqual(text.count("peak 20000 MB"), 1, text)
        self.assertIn("sh -c sleep 1000", text)

    def test_s1_a_child_of_the_command_that_grows_is_counted_and_stopped_with_the_command(self):
        """rev-wake's run: the command itself is small, its CHILD is the one that grows."""
        rows = lambda n: [(self.px[4242], self.px[100], self.px[4242], 2 * 1024), (self.px[4300], self.px[4242], self.px[4242], 9000 * 1024), (self.px[4301], self.px[4300], self.px[4242], 9000 * 1024), (self.px[999], 1, self.px[999], 1024)]
        self.stopping = threading.Event()
        code = self.run_watched(rows)
        self.assertEqual(code, 137)
        self.assertIn("peak 18002 MB", self.out.getvalue())
        self.assertEqual({p for p, _s in self.signals}, {self.px[4242]}, "its own group, once: the child is in it")

    def test_s2_a_small_command_is_left_alone_and_keeps_its_own_status(self):
        for status in (0, 7):
            with self.subTest(status=status):
                self.signals, self.table_reads = BoundedList(), BoundedList()
                self.stopping = threading.Event()
                self.assertEqual(self.run_watched(lambda n: [(self.px[4242], 1, self.px[4242], 3000 * 1024)], status=status, lives=False), status)
                self.assertEqual(list(self.signals), [])

    def test_s3_past_the_time_ceiling_by_the_clock_it_is_stopped_with_124(self):
        self.stopping = threading.Event()
        code = self.run_watched(lambda n: [(self.px[4242], 1, self.px[4242], 1024)], {"FLEET_HEAVY_MAX_SECONDS": "100"}, step=60.0)
        self.assertEqual(code, 124)
        self.assertEqual(self.out.getvalue().count("time ceiling of 100 s"), 1, self.out.getvalue())
        self.assertEqual(len(self.signals), 2)

    def test_s3_the_time_stop_covers_the_tree_even_with_the_memory_ceiling_off(self):
        self.stopping = threading.Event()
        rows = lambda n: [(self.px[4242], 1, os.getpgrp(), 1), (self.px[4243], self.px[4242], os.getpgrp(), 1), (self.px[777], 1, self.px[777], 1)]
        code = self.run_watched(rows, {"FLEET_HEAVY_MAX_SECONDS": "100", "FLEET_HEAVY_MEM_MB": "0"}, step=60.0)
        self.assertEqual(code, 124)
        self.assertEqual({p for p, _s in self.signals}, {self.px[4242], self.px[4243]}, "the child goes too, the stranger does not")

    def test_s1_a_command_that_ends_on_the_polite_stop_gets_no_forced_one(self):
        self.stopping = threading.Event()
        code = self.run_watched(lambda n: [(self.px[4242], 1, self.px[4242], 20000 * 1024)], ignore_term=False, grace=5)
        self.assertEqual(code, 137)
        self.assertEqual([sig for _p, sig in self.signals], [signal.SIGTERM])

    def test_s11_a_process_that_survives_every_round_is_named_in_the_survivors_line(self):
        rows = [(self.px[4242], 1, self.px[4242], 10, "t0")]
        sent = BoundedList()
        record = lambda target, number: sent.append((target, number))
        dog = self.hs.Watchdog(self.px[4242], ["x"], 16384, 0, self.out, 0.0, read_table=lambda: rows, killpg=record, kill=record, rounds=3, sweep_pause=lambda s: None,
                               me=(self.px[9001], self.px[9002], self.px[9003]))
        dog.sample()
        dog.sweep()
        self.assertEqual(dog.survivors, [self.px[4242]])
        self.assertEqual(self.out.getvalue().count("survivors after the stop: %d" % self.px[4242]), 1, self.out.getvalue())
        self.assertEqual(sum(1 for _t, n in sent if n == signal.SIGKILL), 3, "each of 3 rounds: the group once, no member twice")

    def test_s11_an_unreadable_table_at_the_sweep_still_kills_the_command_itself(self):
        sent = BoundedList()
        record = lambda target, number: sent.append((target, number))

        def unreadable():
            raise OSError("ps failed")
        dog = self.hs.Watchdog(self.px[4242], ["x"], 16384, 0, self.out, 0.0, read_table=unreadable, killpg=record, kill=record, me=(self.px[9001], self.px[9002], self.px[9003]))
        dog.sweep()
        self.assertEqual(list(sent), [(self.px[4242], signal.SIGKILL)])

    def test_s4_an_unreadable_process_table_stops_nothing_and_says_so_once(self):
        def unreadable():
            raise OSError("ps failed")
        self.stopping = threading.Event()
        self.stopping.set()
        dog = self.hs.Watchdog(self.px[4242], ["x"], 16384, 0, self.out, 0.0, read_table=unreadable, killpg=self.signals.append, kill=self.signals.append)
        for _ in range(5):
            self.assertEqual(dog.sample()[0], None)
        self.assertEqual(list(self.signals), [])
        self.assertEqual(self.out.getvalue().count("cannot read the process table"), 1, self.out.getvalue())

    def test_s5_the_ceilings_read_the_defaults_a_value_and_off(self):
        self.assertEqual(self.hs.ceilings({}), (16384, 7200))
        self.assertEqual(self.hs.ceilings({"FLEET_HEAVY_MEM_MB": "8192", "FLEET_HEAVY_MAX_SECONDS": "60"}), (8192, 60))
        self.assertEqual(self.hs.ceilings({"FLEET_HEAVY_MEM_MB": "0", "FLEET_HEAVY_MAX_SECONDS": "0"}), (0, 0))
        self.assertEqual(self.hs.ceilings({"FLEET_HEAVY_MEM_MB": "lots", "FLEET_HEAVY_MAX_SECONDS": "-5"}), (16384, 7200), "a typo never turns the guard off")

    def test_s10_only_the_group_or_tree_the_wrapper_started_is_signalled_never_another_process(self):
        # (a) the command has its own group: one killpg to that group
        rows = lambda n: [(self.px[4242], 1, self.px[4242], 20000 * 1024), (self.px[777], 1, self.px[777], 30000 * 1024)]
        self.stopping = threading.Event()
        self.assertEqual(self.run_watched(rows), 137)
        self.assertEqual({p for p, _s in self.signals}, {self.px[4242]})
        # (b) it shares the wrapper's group: its descendants one by one, never the group, never the 30000 MB stranger
        self.signals, self.table_reads, self.stopping = BoundedList(), BoundedList(), threading.Event()
        self.exited = threading.Event()
        rows = lambda n: [(self.px[4242], 1, os.getpgrp(), 20000 * 1024), (self.px[4243], self.px[4242], os.getpgrp(), 1), (self.px[777], 1, self.px[777], 30000 * 1024), (self.px[778], 1, os.getpgrp(), 1)]
        self.assertEqual(self.run_watched(rows), 137)
        self.assertEqual({p for p, _s in self.signals}, {self.px[4242], self.px[4243]})

    PROBE = (
        "import os,sys,time,signal\n"
        "mode,d=sys.argv[1],sys.argv[2]\n"
        "def note(n): open(os.path.join(d,n),'w').write(str(os.getpid()))\n"
        "def grow():\n"
        "    x=bytearray(120*1024*1024)\n"
        "    for i in range(0,len(x),4096): x[i]=1\n"
        "    time.sleep(60)\n"
        "if os.fork()==0:\n"
        "    if mode=='early':\n"
        "        if os.fork()==0:\n"
        "            note('b'); time.sleep(2.0); grow(); os._exit(0)\n"
        "        os._exit(0)\n"
        "    if mode=='orphan':\n"
        "        if os.fork()==0:\n"
        "            note('b'); time.sleep(4.0); grow(); os._exit(0)\n"
        "        time.sleep(3.0); os._exit(0)\n"
        "    if mode=='ignore': signal.signal(signal.SIGTERM, signal.SIG_IGN)\n"
        "    if mode=='setsid': os.setsid()\n"
        "    note('b'); time.sleep(0.5); grow(); os._exit(0)\n"
        "time.sleep(60)\n")

    def real_probe(self, mode, slot=False):
        """Real small processes: a 120 MB child under a 60 MB ceiling. Returns (status, output, pid of the child); the child is always killed at the end of the test."""
        directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, str(directory), True)
        probe = directory / "probe.py"
        probe.write_text(self.PROBE)

        def reap():
            for name in ("b",):
                try:
                    os.kill(int((directory / name).read_text()), signal.SIGKILL)
                except (OSError, ValueError):
                    pass
        self.addCleanup(reap)
        out = io.StringIO()
        environ = {"PATH": os.environ["PATH"], "FLEET_HEAVY_MEM_MB": "60", "FLEET_HEAVY_MAX_SECONDS": "40"}
        if not slot:
            environ["FLEET_HEAVY"] = "off"
        status = self.hs.run(["python3", str(probe), mode, str(directory)], str(directory) if slot else None, 3, 1, "who", out=out, environ=environ,
                             watchdog={"every": 0.1, "grace": 1, "sweep_every": 0.2})
        try:
            pid = int((directory / "b").read_text())
        except (OSError, ValueError):
            self.fail("the child never started: %s" % out.getvalue())
        return status, out.getvalue(), pid

    def dead_within(self, pid, seconds=5):
        end = time.time() + seconds
        while time.time() < end:
            state = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
            if not state or state.startswith("Z"):
                return True
            time.sleep(0.1)
        return False

    def test_s11_a_double_forked_orphan_that_grows_is_stopped_too(self):
        status, text, pid = self.real_probe("orphan")
        self.assertEqual(status, 137, text)
        self.assertTrue(self.dead_within(pid), "the orphan %d is still alive: %s" % (pid, text))

    def test_s15_a_double_fork_whose_parent_exits_at_once_is_found_by_the_slot_lock_it_holds(self):
        if not shutil.which("lsof"):
            self.skipTest("lsof is not installed here")
        status, text, pid = self.real_probe("early", slot=True)
        self.assertEqual(status, 137, text)
        self.assertTrue(self.dead_within(pid), "the grandchild %d is still alive: %s" % (pid, text))

    def test_s15_a_process_that_only_touched_the_lock_file_once_is_never_stopped_and_a_holder_seen_twice_is(self):
        sent = BoundedList()
        record = lambda target, number: sent.append((target, number))
        rows = [(self.px[4242], 1, self.px[4242], 10, "c"), (self.px[5000], 1, self.px[5000], 10, "orphan"), (self.px[5001], 1, self.px[5001], 10, "prober")]
        holders = iter([{self.px[5000], self.px[5001]}, {self.px[5000]}, {self.px[5000]}])   # 5001 had the file open at one look only
        dog = self.hs.Watchdog(self.px[4242], ["x"], 16384, 0, self.out, 0.0, read_table=lambda: rows, killpg=record, kill=record, me=(self.px[9001], self.px[9002], self.px[9003]),
                               lock_path="/state/heavy-slot-0.lock", lsof=lambda path: next(holders))
        dog.sample()
        dog.sample()
        live = dog.look()
        dog.signal(signal.SIGKILL, live)
        self.assertEqual(sorted({target for target, _n in sent}), sorted([self.px[4242], self.px[5000]]), "the orphan that holds the lock goes; the one-look prober does not")

    def test_s15_a_holder_seen_at_two_looks_with_a_gap_between_is_not_stopped(self):
        sent = BoundedList()
        record = lambda target, number: sent.append((target, number))
        rows = [(self.px[4242], 1, self.px[4242], 10, "c"), (self.px[5000], 1, self.px[5000], 10, "a waiting wrapper")]
        holders = iter([{self.px[5000]}, set(), {self.px[5000]}, set()])   # there at the 1st and 3rd look, not in between: never two in a row
        dog = self.hs.Watchdog(self.px[4242], ["x"], 16384, 0, self.out, 0.0, read_table=lambda: rows, killpg=record, kill=record, me=(self.px[9001], self.px[9002], self.px[9003]),
                               lock_path="/state/heavy-slot-0.lock", lsof=lambda path: next(holders))
        dog.sample()
        dog.sample()
        dog.sample()
        dog.signal(signal.SIGKILL, dog.look())
        self.assertEqual(sorted(set(target for target, _n in sent)), [self.px[4242]])
        self.assertLessEqual(len(dog.candidates), 1)

    def test_s15_two_concurrent_runs_never_signal_each_others_lock_holders(self):
        sent_a, sent_b = BoundedList(), BoundedList()
        rows = [(self.px[4242], 1, self.px[4242], 10, "a"), (self.px[4343], 1, self.px[4343], 10, "b"), (self.px[5000], 1, self.px[5000], 10, "holds a's lock"), (self.px[6000], 1, self.px[6000], 10, "holds b's lock")]
        who = {"/state/heavy-slot-0.lock": {self.px[5000]}, "/state/heavy-slot-1.lock": {self.px[6000]}}
        make = lambda pid, lock, sent: self.hs.Watchdog(pid, ["x"], 16384, 0, self.out, 0.0, read_table=lambda: rows, me=(self.px[9001], self.px[9002], self.px[9003]), lock_path=lock,
                                                        lsof=lambda path: who[path], killpg=lambda t, n: sent.append(t), kill=lambda t, n: sent.append(t))
        a, b = make(self.px[4242], "/state/heavy-slot-0.lock", sent_a), make(self.px[4343], "/state/heavy-slot-1.lock", sent_b)
        for dog in (a, b):
            dog.sample()
            dog.signal(signal.SIGKILL, dog.look())
        self.assertEqual(sorted(set(sent_a)), sorted([self.px[4242], self.px[5000]]))
        self.assertEqual(sorted(set(sent_b)), sorted([self.px[4343], self.px[6000]]))

    def test_the_lock_holder_list_is_for_the_same_user_only(self):
        self.assertIn("os.getuid()", inspect.getsource(self.hs.read_lock_holders))

    def test_s15_a_lsof_that_cannot_run_changes_nothing_and_is_said_once(self):
        def broken(path):
            raise OSError("lsof missing")
        dog = self.hs.Watchdog(self.px[4242], ["x"], 16384, 0, self.out, 0.0, read_table=lambda: [(self.px[4242], 1, self.px[4242], 10, "c")], killpg=lambda *a: None, kill=lambda *a: None,
                               me=(self.px[9001], self.px[9002], self.px[9003]), lock_path="/state/x.lock", lsof=broken)
        for _ in range(3):
            dog.sample()
        self.assertEqual(self.out.getvalue().count("cannot list who holds the slot lock"), 1, self.out.getvalue())

    def test_the_documents_do_not_claim_that_every_orphan_is_stopped_and_name_the_hole(self):
        text = (REPO / "docs" / "switchboard.md").read_text()
        self.assertNotIn("an orphan, a child that ignores", text)
        self.assertIn("closes the slot lock", text)
        self.assertIn("FLEET_HEAVY=off", text.split("A runaway is stopped (#598)")[1].split("\n\n")[0], "the no-lock case is named")

    def test_s12_a_child_that_ignores_the_polite_stop_is_killed_by_the_forced_stop_and_sweep(self):
        status, text, pid = self.real_probe("ignore")
        self.assertEqual(status, 137, text)
        self.assertTrue(self.dead_within(pid), "the child %d is still alive: %s" % (pid, text))

    def test_s13_a_child_that_started_its_own_session_is_stopped_too(self):
        status, text, pid = self.real_probe("setsid")
        self.assertEqual(status, 137, text)
        self.assertTrue(self.dead_within(pid), "the session leader %d is still alive: %s" % (pid, text))

    def test_s14_a_reused_pid_the_wrapper_its_parent_and_its_group_are_never_signalled(self):
        sent = BoundedList()
        record = lambda target, number: sent.append((target, number))
        first = [(self.px[4242], 1, self.px[4242], 10, "t0"), (self.px[4300], self.px[4242], self.px[4242], 10, "A")]
        tables = iter([first, [(self.px[4300], 1, self.px[4300], 10, "B")]])   # the second: pid 4300 now belongs to another process (different start time)
        dog = self.hs.Watchdog(self.px[4242], ["x"], 16384, 0, self.out, 0.0, read_table=lambda: next(tables), killpg=record, kill=record, me=(self.px[9001], self.px[9002], self.px[9003]))
        self.assertEqual(dog.sample()[0], None)
        live = dog.look()
        self.assertEqual(live, set(), "the process that now holds pid %d is not the one that was seen" % self.px[4300])
        dog.signal(signal.SIGKILL, live)
        self.assertEqual(list(sent), [], "nothing signalled for a pid with another start time")
        # the wrapper (9001), its parent (9002) and its group (9003) as members of the tree or of the command's group
        rows = [(self.px[4242], 1, self.px[9003], 10, "t0"), (self.px[9001], self.px[4242], self.px[9003], 10, "w"), (self.px[9002], self.px[9001], self.px[9003], 10, "p"), (self.px[4300], self.px[4242], self.px[9003], 10, "A")]
        dog = self.hs.Watchdog(self.px[4242], ["x"], 16384, 0, self.out, 0.0, read_table=lambda: rows, killpg=record, kill=record, me=(self.px[9001], self.px[9002], self.px[9003]))
        dog.signal(signal.SIGKILL, dog.look())
        self.assertEqual(sorted(target for target, _n in sent), sorted([self.px[4242], self.px[4300]]), "never the wrapper, its parent, nor its group")

    def test_s6_a_run_whose_parent_is_gone_exits_with_143(self):
        parents = iter([500, 500, 1])
        exits = BoundedList()
        thread = watch_parent(getppid=lambda: next(parents, 1), exit_fn=exits.append, pause=lambda s: None, rounds=10)
        thread.join(5)
        self.assertEqual(list(exits), [143])

    def test_s6_a_parent_that_stays_does_not_end_the_run_and_init_as_parent_is_not_watched(self):
        exits = BoundedList()
        thread = watch_parent(getppid=lambda: 500, exit_fn=exits.append, pause=lambda s: None, rounds=50)
        thread.join(5)
        self.assertEqual(list(exits), [])
        self.assertIsNone(watch_parent(getppid=lambda: 1, exit_fn=exits.append))

    def test_s7_a_mutant_loop_that_never_ends_fails_at_the_call_bound(self):
        logic = TestHeavyQueueLogic("test_s1_a_busy_queue_waits_says_so_once_and_takes_the_freed_slot")
        logic.setUp()
        self.addCleanup(logic.doCleanups)   # stops the patches the queue fakes start (a leaked Popen fake breaks later tests)
        logic.attempts = BoundedList()
        with self.assertRaises(AssertionError) as caught:
            logic.run_heavy(lambda state, slots: (None, None), 0.001, wait_max=10 ** 12)
        self.assertIn("call bound", str(caught.exception))
        for recorded in (logic.attempts, logic.sleeps, logic.clock_calls):
            self.assertLessEqual(len(recorded), 10000)
        with self.assertRaises(AssertionError) as caught:   # the output the loop fills is capped too (1 MB)
            for _ in range(2000):
                logic.out.write("y" * 1000)
        self.assertIn("call bound", str(caught.exception))
        self.assertLessEqual(logic.out.tell(), BoundedOut.LIMIT)


class TestHeavyCeilings(StandInPids, unittest.TestCase):
    """Ask #930: a time ceiling per KIND of heavy run, read from the command. The clock, the process table, the signals, the sender and the audit are injected, so nothing
    waits for a real hour; the one real-process case (a wrapper killed with SIGKILL) is in TestHeavySlots."""

    # THE family table of the test: the kind, a command of that kind, the default ceiling. Derived completeness: a kind in the code with no row here fails.
    FAMILY = (
        ("full", ["bin/test-switchboard"], 5400),
        ("focused", ["bin/test-switchboard", "-k", "x"], 1800),
        ("e2e", ["playwright", "test"], 3600),
        ("other", ["ls"], 3600),
    )
    RUNNABLE = {"full": ["python3", "/nowhere/test-fake"], "focused": ["python3", "/nowhere/test-fake", "-k", "x"], "e2e": ["sh", "-c", "true", "e2e"], "other": ["sh", "-c", "true"]}   # commands that exist, for run()
    NAMED = {"quick": 600}   # kinds classify() never returns: run_quick takes the row by name (#1045); the quick slot's own 10 min ceiling is why it is below the 1800 floor of FAMILY
    CLASSIFY = (
        (["bin/test-switchboard"], "full"), (["bin/test-switchboard", "-k", "x"], "focused"), (["tests/test_a.py"], "focused"),
        (["python3", "-m", "unittest", "a.b"], "focused"), (["playwright", "test"], "e2e"), (["bin/run-e2e.sh"], "e2e"),
        (["timeout", "60", "bin/test-switchboard"], "full"), (["ls"], "other"), (["sh", "x"], "other"),
    )

    def setUp(self):
        self.hs = sb.load_heavy_slots()
        self.now = [1000.0]
        self.signals, self.out = BoundedList(), BoundedOut()
        self.exited = threading.Event()
        self.reads = BoundedList()

    def drive(self, command, schedule, environ_extra=None, ceiling=None, config=None, short=False, on_stop=None, name="holder"):
        """run() of `command` whose child is fake; the watchdog's reads move the clock to start + schedule[n] (seconds); returns (exit status, signals seen at each read)."""
        test, seen = self, []
        base = test.now[0]

        class FakeChild:
            pid = self.px[4242]

            def __init__(child, argv, **kwargs):
                pass

            def wait(child):
                if not test.exited.wait(30):
                    raise AssertionError("the fake command was never stopped")
                return -9

        def read_table():
            seen.append(len(test.signals))
            if test.exited.is_set() or len(seen) > len(schedule):
                test.exited.set()
                return []
            test.now[0] = base + schedule[len(seen) - 1]
            return [(self.px[4242], 1, os.getpgrp(), 1), (self.px[4243], self.px[4242], os.getpgrp(), 1), (self.px[777], 1, self.px[777], 1)]   # a child and a grandchild of the run, and a stranger

        def record(number, sig):
            test.signals.append((number, sig))
            if sig == signal.SIGKILL:
                test.exited.set()

        environ = {"PATH": os.environ["PATH"], "FLEET_HEAVY": "off"}
        environ.update(environ_extra or {})
        dog = {"read_table": read_table, "pause": lambda seconds: False, "killpg": record, "kill": record, "every": 0.0, "grace": 0.001, "sweep_pause": lambda s: None}
        with mock.patch.object(self.hs.subprocess, "Popen", FakeChild):
            code = self.hs.run(command, None, 3, 1, name, environ=environ, out=self.out, clock=lambda: test.now[0], sleep=lambda s: None, watchdog=dog,
                               short=short, ceiling=ceiling, ceiling_config=config, on_stop=on_stop)
        return code, seen

    def test_s2_every_command_reads_as_its_kind_and_every_kind_has_a_row(self):
        for command, kind in self.CLASSIFY:
            with self.subTest(command=command):
                self.assertEqual(self.hs.classify(command), kind)
        self.assertEqual(self.hs.classify(["bin/test-switchboard"], short=True), "focused", "--short declares a short run")
        every = {kind for kind, _s, _m in self.hs.KINDS}
        self.assertEqual({row[0] for row in self.FAMILY} | set(self.NAMED), every, "a kind with no row here, or a row with no kind")
        self.assertEqual({kind for _c, kind in self.CLASSIFY} | set(self.NAMED), every, "a kind no command above reads as (or takes by name)")
        for kind, seconds in self.NAMED.items():
            self.assertEqual(self.hs.KIND_DEFAULTS[kind], seconds, "the named kind's ceiling")
            self.assertNotIn(kind, {self.hs.classify(command) for command, _k in self.CLASSIFY}, "a named kind is never read from a command")
        for kind, command, _default in self.FAMILY:
            self.assertEqual(self.hs.classify(command), kind)
            self.assertEqual(self.hs.classify(self.RUNNABLE[kind]), kind)

    def test_m2_a_word_that_only_contains_a_kind_name_never_changes_the_kind(self):
        """One case per matcher: a path, a filter value and a shell string that contain each kind's word; the kind stays that of the PROGRAM and its whole option words."""
        words = [w for w in self.hs.E2E_WORDS if not w.startswith("-")]
        self.assertTrue(words)
        for word in words:
            with self.subTest(word=word):
                self.assertEqual(self.hs.classify(["bin/test-switchboard", "-k", "test_%s_tabs" % word]), "focused")
                self.assertEqual(self.hs.classify(["bin/test-switchboard", "-k", word]), "focused", "a filter VALUE is not read")
                self.assertEqual(self.hs.classify(["bin/test-switchboard", "/work/repo-%s/file" % word]), "full", "a path argument")
                self.assertEqual(self.hs.classify(["sh", "-c", "cd /x/%s-app && bin/test-switchboard" % word]), "other", "a shell string is not read")
                self.assertEqual(self.hs.classify(["cat", "/tmp/%s.txt" % word]), "other")
                self.assertEqual(self.hs.classify(["python3", "/home/user/%s-notes/run.py" % word]), "other")
                self.assertEqual(self.hs.classify(["bin/test-switchboard", "--name", word]), "full", "the VALUE of an option the table does not list")
                self.assertEqual(self.hs.classify(["bin/test-switchboard", "--name=%s" % word]), "full")
                self.assertEqual(self.hs.classify(["bin/test-switchboard", "-v", "tests/test_x.py"]), "focused", "a test file after a flag still counts")
                self.assertEqual(self.hs.classify(["bin/test-switchboard", "tests/test_%s.py" % word]), "focused", "a test file argument is a focused run, whatever its name")
                self.assertEqual(self.hs.classify(["python3", "-m", word]), "e2e", "the program itself, or a whole word, is read")
                self.assertEqual(self.hs.classify(["npx", word, "test"]), "e2e")
                self.assertEqual(self.hs.classify(["timeout", "60", "bin/%s-runner" % word]), "e2e", "the program's own name")
        self.assertEqual(self.hs.classify(["bin/test-switchboard", "--browser"]), "e2e", "a whole option word")
        self.assertEqual(self.hs.classify(["python3", "-m", "unittest", "discover"]), "full", "a whole suite")
        self.assertEqual(self.hs.classify(["python3", "-m", "unittest"]), "full")
        self.assertEqual(self.hs.classify(["python3", "-m", "unittest", "-v", "a.b"]), "focused")
        self.assertEqual(self.hs.classify(["pytest", "a/b.py::t"]), "focused")
        self.assertEqual(self.hs.classify(["pytest"]), "full")
        for command in (["make", "test"], ["npm", "test"], ["go", "test"]):
            self.assertEqual(self.hs.classify(command), "full")
        self.assertEqual(self.hs.classify([]), "other")

    def test_the_configured_ceilings_never_pass_the_hard_maximum(self):
        for key in ("full", "focused", "e2e", "other", "max"):
            with self.subTest(key=key), self.assertRaises(self.hs.HeavyError):
                self.hs.settings({"ceilings": {key: 14401}})
        table = self.hs.ceiling_table({"ceilings": {"full": 99999999, "max": 99999999}})   # a config that was not validated reads as the default, never above the maximum
        self.assertEqual(table["max"], 14400)
        self.assertLessEqual(max(table.values()), 14400)
        self.assertEqual(self.hs.resolve_ceiling("full", {}, "99999", {"ceilings": {"full": 14401}}), 14400)

    def test_s3_each_kind_has_its_default_and_a_configured_value_replaces_only_its_own(self):
        for kind, command, default in self.FAMILY:
            with self.subTest(kind=kind):
                self.assertEqual(self.hs.resolve_ceiling(kind, {}), default)
                other = {"ceilings": {kind: 900}}
                self.assertEqual(self.hs.resolve_ceiling(kind, {}, config=other), 900)
                for rest, _c, rest_default in self.FAMILY:
                    if rest != kind:
                        self.assertEqual(self.hs.resolve_ceiling(rest, {}, config=other), rest_default)
        self.assertEqual(self.hs.ceiling_table(None)["max"], 14400)
        self.assertEqual(self.hs.resolve_ceiling("full", {}, "99999", {"ceilings": {"max": 7000}}), 7000, "the maximum is configurable")
        self.assertGreaterEqual(min(d for _k, _c, d in self.FAMILY), 1800, "no default is below the repository's longest CI step limit")

    def test_s4_an_unreadable_value_is_the_default_or_the_maximum_never_off(self):
        for kind, _command, default in self.FAMILY:
            for bad in ("lots", "-5", "1e3", "", " ", "5 s", None):
                with self.subTest(kind=kind, value=bad):
                    for got in (self.hs.resolve_ceiling(kind, {"FLEET_HEAVY_MAX_SECONDS": bad} if bad is not None else {}), self.hs.resolve_ceiling(kind, {}, bad)):
                        self.assertEqual(got, default)
            self.assertEqual(self.hs.resolve_ceiling(kind, {"FLEET_HEAVY_MAX_SECONDS": "99999999999999"}), 14400)
            for bad in ("lots", 0, -1, True, 1.5, None):   # an unreadable configured value is the default
                self.assertEqual(self.hs.resolve_ceiling(kind, {}, config={"ceilings": {kind: bad}}), default)

    def test_s5_a_higher_request_is_honoured_up_to_the_maximum_and_zero_is_the_maximum(self):
        for kind, _command, _default in self.FAMILY:
            with self.subTest(kind=kind):
                self.assertEqual(self.hs.resolve_ceiling(kind, {"FLEET_HEAVY_MAX_SECONDS": "10800"}), 10800)
                self.assertEqual(self.hs.resolve_ceiling(kind, {}, "10800"), 10800)
                self.assertEqual(self.hs.resolve_ceiling(kind, {}, "10800", None), 10800)
                for big in ("16200", "99999999"):
                    self.assertEqual(self.hs.resolve_ceiling(kind, {"FLEET_HEAVY_MAX_SECONDS": big}), 14400)
                self.assertEqual(self.hs.resolve_ceiling(kind, {"FLEET_HEAVY_MAX_SECONDS": "0"}), 14400)
                self.assertEqual(self.hs.resolve_ceiling(kind, {}, "0"), 14400)
                self.assertEqual(self.hs.resolve_ceiling(kind, {"FLEET_HEAVY_MAX_SECONDS": "60"}), 60, "a request may be lower (preflight-pr)")
                self.assertEqual(self.hs.resolve_ceiling(kind, {"FLEET_HEAVY_MAX_SECONDS": "60"}, "120"), 120, "--ceiling wins over the environment")

    def test_s6_each_kind_runs_on_one_second_before_its_ceiling_and_is_stopped_past_it_with_124(self):
        for kind, command, default in self.FAMILY:
            with self.subTest(kind=kind, at="ceiling-1"):
                self.signals, self.exited, self.out = BoundedList(), threading.Event(), BoundedOut()
                code, seen = self.drive(self.RUNNABLE[kind], [default - 1, default + 1])
                self.assertEqual(seen[:2], [0, 0], "before the ceiling nothing is signalled (the second read is the one at ceiling-1)")
                self.assertEqual(code, 124)
                self.assertEqual({p for p, _s in self.signals}, {self.px[4242], self.px[4243]}, "the child and the grandchild go, the stranger does not")
                self.assertIn("time ceiling of %d s" % default, self.out.getvalue())
            with self.subTest(kind=kind, at="exactly the ceiling"):
                self.signals, self.exited, self.out = BoundedList(), threading.Event(), BoundedOut()
                code, seen = self.drive(self.RUNNABLE[kind], [default, default + 1])
                self.assertEqual(seen[1], 0, "at the ceiling itself the run still goes on (stopped past it)")
                self.assertEqual(code, 124)

    def test_u1_a_run_under_its_ceiling_prints_nothing_new_and_keeps_its_exit_status(self):
        for status in (0, 3):
            with self.subTest(status=status):
                code = self.hs.run(["sh", "-c", "exit %d" % status], None, 3, 1, "who", environ={"PATH": os.environ["PATH"], "FLEET_HEAVY": "off"}, out=(out := BoundedOut()))
                self.assertEqual((code, out.getvalue()), (status, ""))
        out = BoundedOut()
        self.assertEqual(self.hs.run(["no-such-command-930"], None, 3, 1, "who", environ={"PATH": os.environ["PATH"]}, out=out), 127)
        self.assertEqual(out.getvalue(), "heavy: no-such-command-930: command not found\n")

    def test_u2_the_old_configuration_stays_valid_and_unknown_keys_are_refused(self):
        self.assertEqual(self.hs.settings(None), 3)
        self.assertEqual(self.hs.settings({"slots": 2}), 2)
        self.assertEqual(self.hs.settings({"slots": 2, "ceilings": {"full": 3600, "max": 7200}}), 2)
        for bad in ({"slotz": 2}, {"ceilings": {"huge": 5}}, {"ceilings": {"full": 0}}, {"ceilings": {"full": "x"}}, {"ceilings": 5}):
            with self.subTest(bad=bad), self.assertRaises(self.hs.HeavyError):
                self.hs.settings(bad)

    def canary(self):
        return "".join(["sk", "-", "canary", "-", "930", "-", "abcdef"])   # built at run time: no secret-shaped literal in the file

    def hooks(self, sent, audited, answer="sent", audit_fails=False, order=None):
        """The two-phase on_stop of the product, built from the REAL record_stop and tell_lane with a recording sender and audit."""
        def send(lane, text):
            sent.append((lane, text))
            if isinstance(answer, Exception):
                raise answer
            return answer

        def audit(*a):
            if order is not None:
                order.append(("audit", len(self.signals)))   # how many signals had been sent when the line was written
            if audit_fails:
                raise OSError("the audit sink is full")
            audited.append(a)
        note = self.out.write

        def on_stop(phase, info, holder, lane):
            if phase == "decided":
                self.hs.record_stop(info, holder, audit, note)
            else:
                self.hs.tell_lane(info, holder, lane, send, audit, 14400, note)
        return on_stop

    def reported(self, command, **kw):
        """A time stop through the real hooks; returns (exit status, sent, audited, secret, order)."""
        sent, audited, order = BoundedList(), BoundedList(), BoundedList()
        stop = self.hooks(sent, audited, kw.pop("answer", "sent"), kw.pop("audit_fails", False), order)
        secret = self.canary()
        code, _seen = self.drive(command + [secret], [5401], environ_extra={"FLEET_HEAVY_SECRET_930": secret, "FLEET_HEAVY_NAME": "lane-x"}, on_stop=stop, name="holder-x", **kw)
        return code, sent, audited, secret, order

    def test_s7_the_audit_lines_have_exactly_their_fields_and_no_argument_or_environment(self):
        for kind, command, default in self.FAMILY:
            with self.subTest(kind=kind):
                self.signals, self.exited, self.out = BoundedList(), threading.Event(), BoundedOut()
                code, sent, audited, secret, order = self.reported(self.RUNNABLE[kind], ceiling=str(default))
                self.assertEqual(code, 124)
                self.assertEqual([a[0] for a in audited], ["heavy.stopped", "heavy.lane_told"], "the stop is audited first, the message after")
                (event, subject, detail), (_e2, _s2, told) = audited
                self.assertEqual(subject, "holder-x")
                self.assertEqual(set(detail), {"kind", "ran_seconds", "ceiling_seconds", "pid", "reason", "source"})
                self.assertEqual((detail["kind"], detail["ceiling_seconds"], detail["pid"], detail["source"], detail["reason"]), (kind, default, self.px[4242], "wrapper", "time"))
                self.assertGreater(detail["ran_seconds"], default)
                self.assertEqual(told, {"pid": self.px[4242], "source": "wrapper", "lane_told": "sent"})
                self.assertEqual(order[0], ("audit", 0), "the heavy.stopped line is written before the first signal")
                line = json.dumps(list(audited))
                for text in (secret, "FLEET_HEAVY_SECRET_930", "PATH"):
                    self.assertNotIn(text, line)

    def test_s8_the_lane_is_told_once_with_fixed_words_and_an_unknown_name_is_said_in_the_audit(self):
        for answer in ("sent", "unknown name", "failed", KeyError("the sender is broken")):
            with self.subTest(answer=answer):
                self.signals, self.exited, self.out = BoundedList(), threading.Event(), BoundedOut()
                code, sent, audited, secret, order = self.reported(self.RUNNABLE["full"], answer=answer)
                self.assertEqual(code, 124, "a message that fails never changes the exit status")
                self.assertEqual(len(sent), 1, "told once, no retry")
                self.assertEqual(sent[0][0], "lane-x", "the recorded lane, not the holder's name")
                self.assertEqual(audited[1][2]["lane_told"], answer if isinstance(answer, str) else "failed")
                self.assertRegex(sent[0][1], r"^heavy: your full run \(pid %d\) was stopped after \d+ s; its ceiling was 5400 s \(FLEET_HEAVY_MAX_SECONDS or heavy --ceiling asks for more, up to 14400\)$" % self.px[4242])

    def test_m3_an_audit_sink_that_fails_never_prevents_the_stop_and_the_failure_is_on_the_record(self):
        self.signals, self.exited, self.out = BoundedList(), threading.Event(), BoundedOut()
        code, sent, audited, secret, order = self.reported(self.RUNNABLE["full"], audit_fails=True)
        self.assertEqual(code, 124)
        self.assertTrue(self.signals, "the run was stopped")
        self.assertEqual(list(audited), [])
        self.assertIn("could not write the audit line heavy.stopped (OSError: the audit sink is full): the run is stopped all the same", self.out.getvalue())
        self.assertEqual(len(sent), 1, "the lane is still told")

    @staticmethod
    def broken_sender(lane, text):
        raise KeyError("the sender is broken")

    def test_the_express_slot_keeps_its_120_s_ceiling_whatever_the_kind(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        for index in range(3):   # the three ordinary slots are busy: a --short run takes the express one
            fd = os.open(os.path.join(tmp, "heavy-slot-%d.lock" % index), os.O_RDWR | os.O_CREAT, 0o600)
            self.addCleanup(os.close, fd)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        test = self

        class FakeChild:
            pid = self.px[4242]

            def __init__(child, argv, **kwargs):
                pass

            def wait(child):
                test.exited.wait(30)
                return -9
        reads = BoundedList()

        def table():
            reads.append(1)
            if len(reads) > 2 or self.exited.is_set():
                self.exited.set()
                return []
            self.now[0] += 121
            return [(self.px[4242], 1, os.getpgrp(), 1)]
        dog = {"read_table": table, "pause": lambda s: False, "killpg": lambda n, g: self.exited.set(), "kill": lambda n, g: self.exited.set(), "lsof": lambda path: set(), "every": 0.0, "grace": 0.001, "sweep_pause": lambda s: None}
        with mock.patch.object(self.hs.subprocess, "Popen", FakeChild):
            code = self.hs.run(self.RUNNABLE["full"], tmp, 3, 5, "w", environ={"PATH": os.environ["PATH"]}, out=self.out, clock=lambda: self.now[0], sleep=lambda s: None,
                               watchdog=dog, short=True, ceiling="99999", line={"start_of": lambda pid: "t0", "alive": lambda pid, start: True})
        self.assertEqual(code, 124)
        self.assertIn("time ceiling of 120 s", self.out.getvalue())

    def test_s13_neither_the_message_nor_the_line_carries_a_canary_in_any_of_three_forms(self):
        secret = self.canary()
        for form, command, environ in (("argument", self.RUNNABLE["full"] + [secret], {}), ("environment", self.RUNNABLE["full"], {"FLEET_HEAVY_SECRET_930": secret}),
                                       ("both", self.RUNNABLE["full"] + [secret], {"FLEET_HEAVY_SECRET_930": secret})):
            with self.subTest(form=form):
                self.signals, self.exited = BoundedList(), threading.Event()
                sent, audited = BoundedList(), BoundedList()
                self.signals, self.exited, self.out = BoundedList(), threading.Event(), BoundedOut()
                self.drive(command, [5401], environ_extra=environ, on_stop=self.hooks(sent, audited))
                blob = json.dumps(list(sent) + list(audited))
                for forbidden in (secret, "FLEET_HEAVY_SECRET_930", "PATH", "nowhere"):
                    self.assertNotIn(forbidden, blob)

    def test_the_switchboard_sends_only_to_a_known_agent_and_says_so_for_an_unknown_name(self):
        calls = []
        engine = types.SimpleNamespace(now=lambda: 1.0, discover=lambda now: types.SimpleNamespace(agents={"coder-a": object()}), send=lambda *a, **k: calls.append(a) or {"sent": True})
        self.assertEqual(sb.heavy_stop_send(engine, "coder-a", "text"), "sent")
        self.assertEqual(sb.heavy_stop_send(engine, "nobody", "text"), "unknown name")
        self.assertEqual(len(calls), 1, "nothing is sent for an unknown name")
        engine.send = lambda *a, **k: {"sent": False}
        self.assertEqual(sb.heavy_stop_send(engine, "coder-a", "text"), "failed")

    # ---- the orphan: the slot is really locked, the clock, the table, the signals and the lock listing are injected

    def orphan_rig(self, record, rows=None, alive=lambda pid, start: False, held_by=None, survivor=False):
        held_by = held_by or (self.px[4242], self.px[4243])
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        path = os.path.join(tmp, "heavy-slot-0.lock")
        fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        os.write(fd, json.dumps(record).encode())
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)   # the "run" holds the slot
        gone = threading.Event()
        signals = BoundedList()

        def record_signal(number, sig):
            signals.append((number, sig))
            if sig == signal.SIGKILL and not survivor:
                gone.set()
        table = rows or [(self.px[4242], 1, self.px[4242], 1, "t"), (self.px[4243], self.px[4242], self.px[4242], 1, "t"), (self.px[999], 1, self.px[999], 1, "t"), (self.px[555], 1, self.px[555], 1, "t")]
        dog = {"read_table": lambda: [] if gone.is_set() else table, "kill": record_signal, "killpg": record_signal, "lsof": lambda p: set(held_by), "grace": 0.001,
               "sweep_pause": lambda s: None, "pause": lambda s: False, "me": (os.getpid(), os.getppid(), os.getpgrp()), "rounds": 1}
        return tmp, dog, signals, alive

    @property
    def RECORD(self):
        return {"name": "h", "pid": self.px[4242], "wrapper": self.px[31337], "command": "x", "since": 1000, "kind": "full", "ceiling": 5400, "lane": "lane-x", "wstart": "w0", "cstart": "c0"}

    def orphan(self, ran, record=None, start_of=lambda pid: "c0", **rig):
        record = record or dict(self.RECORD)
        tmp, dog, signals, alive = self.orphan_rig(record, **rig)
        told = BoundedList()

        def on_stop(phase, info, holder, lane):
            told.append((phase, info, holder, lane, len(signals)))
        stopped = self.hs.check_orphans(tmp, 3, None, lambda: 1000.0 + ran, on_stop, BoundedOut(), alive=alive, watchdog=dog, start_of=start_of)
        self.orphan_args = (tmp, dog, alive, on_stop, start_of)
        return stopped, told, signals

    def test_s9_an_orphan_is_left_alone_at_its_ceiling_and_stopped_past_it_measured_from_the_slot_start(self):
        stopped, told, signals = self.orphan(5400)
        self.assertEqual((stopped, list(signals)), ([], []), "at the ceiling nothing is signalled")
        stopped, told, signals = self.orphan(5401)
        self.assertTrue({self.px[4242]} <= {p for p, _s in signals} <= {self.px[4242], self.px[4243]}, "the run's group or tree, nothing else (self.px[999] and self.px[555] are strangers)")
        self.assertEqual(len(stopped), 1)
        self.assertEqual([(t[0], t[4] == 0) for t in told[:1]], [("decided", True)], "the audit phase runs before the first signal")
        self.assertEqual([t[0] for t in told], ["decided", "told"])
        phase, info, holder, lane, _n = told[1]
        self.assertEqual((info["source"], info["kind"], info["ceiling_seconds"], info["pid"], info["ran_seconds"], holder, lane), ("orphan", "full", 5400, self.px[4242], 5401, "h", "lane-x"))
        stopped, told, signals = self.orphan(99999, alive=lambda pid, start: True)
        self.assertEqual((stopped, list(signals)), ([], []), "a live wrapper's run is never touched by the orphan check")

    def test_s10_an_old_record_reads_as_other_and_a_reused_wrapper_pid_is_an_orphan(self):
        old = {"name": "h", "pid": self.px[4242], "wrapper": self.px[31337], "command": "x", "since": 1000}
        self.assertEqual(self.orphan(3600, old)[0], [])
        stopped, told, signals = self.orphan(3601, old)
        self.assertEqual((stopped[0]["kind"], stopped[0]["ceiling_seconds"]), ("other", 3600))
        seen = []
        stopped, told, signals = self.orphan(6000, alive=lambda pid, start: seen.append((pid, start)) or False)   # the start time recorded is the one asked for
        self.assertEqual(seen, [(self.px[31337], "w0")])
        self.assertEqual(len(stopped), 1, "a pid reused by another process (another start time) is judged gone")

    def test_u3_an_orphan_stop_signals_only_the_runs_own_processes(self):
        stopped, told, signals = self.orphan(9000, held_by=(self.px[4242], os.getpid(), os.getppid(), 1))
        self.assertTrue({p for p, _s in signals} <= {self.px[4242], self.px[4243]}, signals)
        self.assertFalse({os.getpid(), os.getppid(), 1, self.px[999], self.px[555]} & {p for p, _s in signals})

    def test_m1_a_pid_from_the_record_is_a_root_only_with_its_recorded_start_time(self):
        """The run's command has exited, a descendant (self.px[4300]) keeps the lock, and the recorded command pid self.px[4242] now belongs to a bystander."""
        rows = [(self.px[4242], 1, self.px[4242], 1, "bystander"), (self.px[4300], 1, self.px[4300], 1, "t"), (self.px[555], 1, self.px[555], 1, "t")]
        base = dict(self.RECORD)
        cases = (("another process has the pid", base, lambda pid: "someone-else"),
                 ("an older record without the start time", {k: v for k, v in base.items() if k != "cstart"}, lambda pid: "c0"),
                 ("an empty start time", dict(base, cstart=""), lambda pid: "c0"),
                 ("the start time cannot be read", base, lambda pid: ""))
        for name, record, start_of in cases:
            with self.subTest(name):
                stopped, told, signals = self.orphan(9000, record, start_of=start_of, rows=rows, held_by=(self.px[4300],))
                self.assertEqual(len(stopped), 1)
                self.assertEqual({p for p, _s in signals}, {self.px[4300]}, "only the lock holder is signalled: not the pid of the record, not a stranger")
        for pid in (1, 0, os.getpid(), os.getppid()):
            with self.subTest(pid=pid):
                stopped, told, signals = self.orphan(9000, dict(base, pid=pid), start_of=lambda p: "c0", rows=rows + [(pid, 1, pid, 1, "t")] if pid > 1 else rows, held_by=(self.px[4300],))
                self.assertFalse({1, os.getpid(), os.getppid(), os.getpgrp()} & {p for p, _s in signals}, "pid 1, the checker, its parent and its group are never signalled")

    def test_m1_with_the_matching_start_time_the_recorded_pid_is_still_stopped(self):
        stopped, told, signals = self.orphan(9000, start_of=lambda pid: "c0")
        self.assertIn(self.px[4242], {p for p, _s in signals})

    def test_m3_a_report_hook_that_fails_before_the_stop_is_said_and_the_run_is_stopped_all_the_same(self):
        self.signals, self.exited, self.out = BoundedList(), threading.Event(), BoundedOut()

        def broken(phase, info, holder, lane):
            raise RuntimeError("the hook is broken")
        code, _seen = self.drive(self.RUNNABLE["full"], [5401], on_stop=broken)
        self.assertEqual(code, 124)
        self.assertTrue(self.signals)
        self.assertEqual(self.out.getvalue().count("the stop report failed (RuntimeError: the hook is broken)"), 2, "said for the decided phase and for the told phase")

    def test_a_tick_that_does_not_stop_marks_nothing_and_the_next_stop_audits_and_tells_once(self):
        """The two checkers (the daemon and a waiting wrapper) meet: a tick whose stop does not happen must leave the run unreported."""
        for case in ("the orphan lock is busy", "the holders are not seen twice", "the slot changed hands"):
            with self.subTest(case):
                holders = [self.px[4242], self.px[4243]]
                base = {k: v for k, v in self.RECORD.items() if k != "cstart" or case != "the holders are not seen twice"}   # no recorded start: only lock holders are roots
                tmp, dog, signals, alive = self.orphan_rig(dict(base), held_by=holders)
                gate = os.open(os.path.join(tmp, self.hs.ORPHAN_LOCK), os.O_RDWR | os.O_CREAT, 0o600)
                self.addCleanup(os.close, gate)
                slot = os.path.join(tmp, "heavy-slot-0.lock")
                real = dict(base)
                told = BoundedList()
                on_stop = lambda phase, info, holder, lane: told.append(phase)
                state = {"swap": False}

                def lsof(path):
                    if state["swap"]:   # the slot is taken by a newer run while the look is made
                        with open(path, "r+b") as handle:
                            handle.truncate(0)
                            handle.write(json.dumps(dict(real, since=5000)).encode())
                    return set(holders)
                dog["lsof"] = lsof
                if case == "the orphan lock is busy":
                    fcntl.flock(gate, fcntl.LOCK_EX | fcntl.LOCK_NB)
                elif case == "the holders are not seen twice":
                    holders[:] = []
                else:
                    state["swap"] = True
                check = lambda: self.hs.check_orphans(tmp, 3, None, lambda: 1000.0 + 9000, on_stop, BoundedOut(), alive=alive, watchdog=dog, start_of=lambda p: "c0")
                self.assertEqual((check(), list(told), list(signals)), ([], [], []), "tick 1: no stop, nothing reported")
                self.assertFalse(os.path.exists(os.path.join(tmp, "heavy-told-0.json")), "tick 1 marks nothing")
                if case == "the orphan lock is busy":
                    fcntl.flock(gate, fcntl.LOCK_UN)
                elif case == "the holders are not seen twice":
                    holders[:] = [self.px[4242], self.px[4243]]
                else:
                    state["swap"] = False
                    with open(slot, "r+b") as handle:
                        handle.truncate(0)
                        handle.write(json.dumps(real).encode())
                self.assertEqual(len(check()), 1, "tick 2 stops the run")
                self.assertEqual(list(told), ["decided", "told"], "audited once and told once")
                self.assertTrue(os.path.exists(os.path.join(tmp, "heavy-told-0.json")))

    def test_the_lane_is_told_once_for_a_run_that_survives_the_stop_and_is_stopped_again(self):
        stopped, told, signals = self.orphan(9000, survivor=True)
        tmp, dog, alive, on_stop, start_of = self.orphan_args
        first = len(signals)
        again = self.hs.check_orphans(tmp, 3, None, lambda: 1000.0 + 9100, on_stop, BoundedOut(), alive=alive, watchdog=dog, start_of=start_of)
        self.assertEqual(len(again), 1, "the survivor is stopped again")
        self.assertGreater(len(signals), first)
        self.assertEqual([t[0] for t in told], ["decided", "told"], "reported once for the same run")

    def test_a_slot_that_changed_hands_during_the_stop_is_not_stopped(self):
        tmp, dog, signals, alive = self.orphan_rig({"name": "h", "pid": self.px[4242], "wrapper": self.px[31337], "command": "x", "since": 1000})
        newer = [0]

        def lsof(path):   # the look finds the holders, and the slot is then taken by a newer run: its record has another start
            with open(path, "r+b") as handle:
                handle.truncate(0)
                handle.write(json.dumps({"name": "n", "pid": self.px[4242], "wrapper": self.px[31337], "since": 5000}).encode())
            return {self.px[4242]}
        dog["lsof"] = lsof
        stopped = self.hs.check_orphans(tmp, 3, None, lambda: 20000.0, None, BoundedOut(), alive=alive, watchdog=dog, start_of=lambda p: "c0")
        self.assertEqual((stopped, list(signals)), ([], []))

    def test_two_checkers_never_stop_and_report_the_same_orphan(self):
        tmp, dog, signals, alive = self.orphan_rig({"name": "h", "pid": self.px[4242], "wrapper": self.px[31337], "command": "x", "since": 1000})
        gate = os.open(os.path.join(tmp, self.hs.ORPHAN_LOCK), os.O_RDWR | os.O_CREAT, 0o600)   # another checker is at it
        self.addCleanup(os.close, gate)
        fcntl.flock(gate, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.assertEqual(self.hs.check_orphans(tmp, 3, None, lambda: 20000.0, None, BoundedOut(), alive=alive, watchdog=dog), [])
        self.assertEqual(list(signals), [])

    def test_the_orphan_check_reports_nothing_and_stops_nothing_for_a_free_slot(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        with open(os.path.join(tmp, "heavy-slot-0.lock"), "w") as handle:
            handle.write(json.dumps({"name": "h", "pid": self.px[4242], "wrapper": self.px[31337], "since": 1}))
        self.assertEqual(self.hs.check_orphans(tmp, 3, None, lambda: 10 ** 9, None, BoundedOut(), alive=lambda p, s: False), [])

    def test_s11_every_case_named_in_the_ask_has_a_test(self):
        names = {n for n in dir(type(self)) if n.startswith("test_")}
        for case in ("test_s2_", "test_s3_", "test_s4_", "test_s5_", "test_s6_", "test_s7_", "test_s8_", "test_s9_", "test_s10_", "test_s13_", "test_u1_", "test_u2_", "test_u3_", "test_m1_", "test_m2_", "test_m3_"):
            self.assertTrue(any(n.startswith(case) for n in names), "no test for %s" % case)
        slots_tests = {n for n in dir(TestHeavySlots) if n.startswith("test_")}
        self.assertIn("test_s9_a_wrapper_killed_with_sigkill_leaves_a_run_that_the_orphan_bound_stops_and_audits", slots_tests)

    def test_s1_s12_the_docs_state_the_cause_the_measured_table_the_ceilings_and_how_to_raise_one(self):
        text = (REPO / "docs" / "switchboard.md").read_text()
        start = text.index("### `heavy`: CPU slots")
        section = text[start:text.index("\n### ", start + 10)]
        for needle in ("measured from the slot start", "7200", "heavy.stopped", "--ceiling", "FLEET_HEAVY_MAX_SECONDS", "0 no longer means off", "is read afresh by every `heavy` run"):
            self.assertIn(needle, section)
        for kind, _c, default in self.FAMILY:
            self.assertRegex(section, r"\| *%s *\|[^\n]*\b%d\b" % (kind, default), "a table row for the kind %s with its default" % kind)
            self.assertRegex(section, r"\| *%s *\|[^\n]*\| *[0-9]+ (runs|jobs|samples|holders)?" % kind)
        self.assertIn("14400", section)
        self.assertNotIn("default 7200", section)
