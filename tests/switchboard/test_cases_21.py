"""Test classes moved out of bin/test-switchboard (text unchanged): cases_21."""
import argparse
import ast
import traceback
import base64
import calendar
import collections
import concurrent.futures
import multiprocessing
import contextlib
import errno
import copy
import datetime as _dt
import fcntl
import gzip
import fnmatch
import hashlib
import hmac
import importlib.machinery
import importlib.util
import inspect
import http.client
import io
import itertools
import select
import json
import os
from pathlib import Path
import re
from urllib.parse import unquote
import shlex
import shutil
import textwrap
import zipfile
import signal
import socket
import stat
import tarfile
import subprocess
import sys
import sysconfig
import tempfile
import threading
import time
import types
import unittest
import uuid
import urllib.parse
from unittest import mock
from support.core import Base, SAFE_PATH
from support.fake_jev import GIT_SHIM, SHIM
from support.installs_and_keys import GOOD_DONE_WHEN, GOOD_PLAN
from support.loader import SWITCHBOARD, SWITCHBOARD_SOURCE_FILES, captured, sb, switchboard_source
from support.paths import BIN, REPO
from support.installer_tables import ORIGINAL_MEMORY_READING, ORIGINAL_PROCESS_TABLE
from support.orders_and_adapters import FakePruneDocker, janitor_review
from support.wire_fakes import FAKE_HERDR, FAKE_OPENCODE
from support.herdr_world import World
from support.wire_fakes import EPOCH, _record_keys, fact
from support.baseline_adapters import baseline_assign_ids
from support.fake_hubs import FakeTriageHub, tri_issue
from support.import_fakes import load_judge_eval
from support.installs_and_keys import DECISIONS_PLUGIN
from support.orders_and_adapters import baseline_golden
from support.panel_harnesses import CAPTAIN_ROW_HARNESS, LAYOUT_HARNESS, LINK_HARNESS, NOTICE_HARNESS, ORDER_PANEL_HARNESS, STYLED_UNIT_HARNESS
from support.policy_and_import import FORBIDDEN_IN_PUBLIC_TEXT, NODE
from support.scenario_and_delivery import VIEW_HARNESS
from support.orders_and_adapters import BoundedOut
from support.orders_and_adapters import BoundedList
from support.herdr_world import StandInPids
from support.orders_and_adapters import report
from support.wire_fakes import SimClock
from support.process_and_ci import EXEC_CHILD
from support.service_and_merge import V2TransportBase
from support.service_and_merge import feed_line
from support.helper_fakes2 import StubHub
from support.import_fakes import ALERT_BAD_SHAPES
from support.installs_and_keys import FakeDaemons
from support.policy_and_doc_tables import CRED_CRITERIA, CRED_DOC_PATH, CRED_TOKEN_PATTERNS, IMPACT_TABLE, cred_doc_sections
from support.process_and_ci import USE_COMMANDS, ci_run
from support.scenario_and_delivery import DECISIONS_HARNESS
from support.scenario_roles import FAKE_GH
from support.service_and_merge import FakeMergedGh
from support.source_scans import load_check_public_names


class TestAlertConfig(unittest.TestCase):
    def test_the_table_of_bad_shapes_and_its_samples_are_complete(self):
        self.assertEqual(sorted(code for code, _ in sb.ALERT_SHAPE_CHECKS), sorted(ALERT_BAD_SHAPES))

    def test_the_default_is_empty_and_a_good_shape_is_accepted(self):
        self.assertEqual(sb.TRIAGE_DEFAULTS["alert_labels"], {})
        sb.validate_triage_config({}, "cfg")
        sb.validate_triage_config({"triage": {"alert_labels": {}}}, "cfg")
        sb.validate_triage_config({"triage": {"repos": ["acme-org/widget-service"], "alert_labels": {"acme-org/widget-service": ["ops-alert", "ops-page"]}}}, "cfg")

    def test_each_bad_shape_is_a_named_error(self):
        for code, section in ALERT_BAD_SHAPES.items():
            with self.subTest(code=code):
                with self.assertRaises(sb.ConfigError) as caught:
                    sb.validate_triage_config({"triage": section}, "cfg")
                self.assertIn("alert_labels' " + code, str(caught.exception))

    def test_each_row_is_the_only_thing_that_rejects_its_sample(self):
        for code, _ in list(sb.ALERT_SHAPE_CHECKS):   # the mutant of each member: that row never fires, so its sample goes through
            with self.subTest(code=code):
                section = dict(sb.TRIAGE_DEFAULTS, **ALERT_BAD_SHAPES[code])
                fired = [c for c, f in sb.ALERT_SHAPE_CHECKS if f(section["alert_labels"], section["repos"])]
                self.assertEqual(fired, [code])   # no other row rejects this sample
                mutant = [(c, (lambda *a: None) if c == code else f) for c, f in sb.ALERT_SHAPE_CHECKS]
                with mock.patch.object(sb, "ALERT_SHAPE_CHECKS", mutant):
                    sb.validate_triage_config({"triage": ALERT_BAD_SHAPES[code]}, "cfg")


class TestCheckPublicNames(Base):
    """The public-repo guard, on a synthetic tree and a synthetic list (never a real name)."""

    def setUp(self):
        super().setUp()
        self.cpn = load_check_public_names()
        self.tree = self.home / "tree"
        (self.tree / "docs").mkdir(parents=True)
        (self.tree / "docs" / "a.md").write_text("clean line\nthe widgetcorp project is here\nMixedCase Zork appears\n")
        (self.tree / "code.py").write_text("x = 1  # zork lowercase\n")
        (self.tree / "LICENSE").write_text("Copyright widgetcorp\n")
        (self.tree / "blob.bin").write_bytes(b"\0widgetcorp")
        self.names = self.home / "names.txt"
        self.names.write_text("# a comment\n\nignore:LICENSE\nwidgetcorp\ncase:Zork\n")

    def run_cli(self, *argv, env=None, stdin=None):
        environ = {k: v for k, v in os.environ.items() if not k.startswith("FLEET_PRIVATE")}
        environ.update(env or {})
        with mock.patch.dict(os.environ, environ, clear=True), mock.patch.object(sys, "stdin", io.StringIO(stdin or "")), \
                captured() as (out, err):
            code = self.cpn.main(["--root", str(self.tree), *argv])
        return code, out.getvalue(), err.getvalue()

    def test_a_hit_prints_path_line_and_the_term_index_never_the_term(self):
        code, out, err = self.run_cli("--names-file", str(self.names))
        self.assertEqual(code, 1)
        self.assertIn("docs/a.md:2: term #1", out)
        self.assertIn("docs/a.md:3: term #2", out)
        self.assertNotIn("widgetcorp", out + err)
        self.assertNotIn("Zork", out + err)
        self.assertIn("2 hit(s)", out)

    def test_case_sensitive_entries_ignore_globs_and_binary_files(self):
        code, out, _ = self.run_cli("--names-file", str(self.names))
        self.assertNotIn("code.py", out, "`case:Zork` does not match lowercase zork")
        self.assertNotIn("LICENSE", out, "ignored by glob")
        self.assertNotIn("blob.bin", out, "binary files are not read")

    def test_a_clean_tree_exits_0(self):
        self.names.write_text("nosuchthing\n")
        code, out, _ = self.run_cli("--names-file", str(self.names))
        self.assertEqual(code, 0)
        self.assertIn("0 hit(s)", out)

    def test_without_a_list_it_says_skipped_and_passes(self):
        code, out, _ = self.run_cli(env={"HOME": str(self.home), "XDG_CONFIG_HOME": str(self.home / "none")})
        self.assertEqual((code, "skipped" in out), (0, True))
        code, out, _ = self.run_cli(env={"FLEET_PRIVATE_NAMES": "  \n"})
        self.assertEqual((code, "skipped" in out), (0, True), "an empty secret is no list")

    def test_the_list_may_come_from_the_environment_as_text_for_ci(self):
        code, out, _ = self.run_cli(env={"FLEET_PRIVATE_NAMES": "widgetcorp\n"})
        self.assertEqual(code, 1)
        self.assertIn("docs/a.md:2: term #1", out)

    def test_the_file_named_by_the_variable_is_used(self):
        code, out, _ = self.run_cli(env={"FLEET_PRIVATE_NAMES_FILE": str(self.names)})
        self.assertEqual(code, 1)

    def test_a_bad_entry_is_named_by_number_not_text(self):
        self.names.write_text("fine\n(broken-secret-term\n")
        code, out, err = self.run_cli("--names-file", str(self.names))
        self.assertEqual(code, 2)
        self.assertIn("entry #2", err)
        self.assertNotIn("broken-secret-term", out + err)

    def test_a_path_that_matches_is_masked(self):
        (self.tree / "widgetcorp-notes.md").write_text("widgetcorp here\n")
        code, out, _ = self.run_cli("--names-file", str(self.names))
        self.assertIn("<path masked>:1: term #1", out)
        self.assertNotIn("widgetcorp-notes", out)

    def test_pr_text_on_stdin_is_checked_the_same_way(self):
        code, out, _ = self.run_cli("--names-file", str(self.names), "--stdin", "PR body", stdin="a\nthe widgetcorp thing\n")
        self.assertEqual(code, 1)
        self.assertIn("PR body:2: term #1", out)
        code, out, _ = self.run_cli("--names-file", str(self.names), "--stdin", "PR body", stdin="all clean\n")
        self.assertEqual(code, 0)

    def test_it_scans_tracked_files_of_a_git_tree(self):
        subprocess.run(["git", "init", "-q", str(self.tree)], check=True)
        subprocess.run(["git", "-C", str(self.tree), "add", "docs/a.md"], check=True)
        code, out, _ = self.run_cli("--names-file", str(self.names))
        self.assertEqual(code, 1)
        self.assertIn("1 file(s) checked", out.replace("hit(s) in 1 file", "1 file(s) checked") if "in 1 file" in out else out)

    def test_the_workflow_runs_it_with_the_secret_and_the_agents_file_describes_it(self):
        workflow = (REPO / ".github" / "workflows" / "test.yml").read_text()
        self.assertIn("secrets.PRIVATE_NAMES", workflow)
        self.assertIn("bin/check-public-names", workflow)
        agents = (REPO / "AGENTS.md").read_text()
        for needle in ("public", "neutral", "check-public-names", "the owner"):
            self.assertIn(needle, agents)

    def test_the_script_is_executable_and_stdlib_only(self):
        self.assertTrue(os.access(str(BIN / "check-public-names"), os.X_OK))
        self.assertEqual((BIN / "check-public-names").read_text().splitlines()[0], "#!/usr/bin/env python3")


class TestImpactFloorPure(unittest.TestCase):
    """#179 slice L3: the hold table, the rating's categories and the path-glob floor. Pure; synthetic paths."""

    def setUp(self):
        self.f = sb.load_impact_floor()
        self.matrix = self.f.load_matrix()

    MATRIX_REL = "docs/review-laws/impact-matrix.json"

    def _meaning_of(self, data):
        return data["owner_hold"]["delegated_clear"]["meaning"]

    def test_899_s1_the_meaning_says_which_refusal_applies_when_in_separate_sentences(self):
        m = self._meaning_of(self.matrix)
        sentences = [s.strip() for s in m.split(". ")]
        self.assertEqual(len([s for s in sentences if "`never_path_classes`" in s]), 1)
        self.assertEqual(len([s for s in sentences if "`top_tier_review_classes`" in s]), 1)
        self.assertEqual(len([s for s in sentences if "WITHOUT a `max_level`" in s]), 1)
        replaces = [s for s in sentences if "replaces" in s]
        self.assertEqual(len(replaces), 1)
        self.assertIn("WITH a `max_level`", replaces[0])
        self.assertIn("`score`", replaces[0])
        self.assertEqual(len([s for s in sentences if "either way" in s]), 1)
        either = [i for i, s in enumerate(sentences) if "either way" in s][0]
        self.assertIn("The refusals below apply either way", sentences[either])      # names the later group, not the replaced two
        self.assertGreater(either, max(i for i, s in enumerate(sentences) if "`top_tier_review_classes`" in s))
        self.assertLess(either, min(i for i, s in enumerate(sentences) if "`clear_code_paths`" in s))
        self.assertTrue(m.rstrip().endswith("."))

    def test_899_s2_every_key_the_meaning_names_exists_and_the_doc_says_the_same(self):
        m = self._meaning_of(self.matrix)
        keys = set(re.findall(r"`([a-z_]+)`", m))
        block = self.matrix["owner_hold"]["delegated_clear"]
        self.assertTrue({"never_path_classes", "top_tier_review_classes", "clear_code_paths", "new_file_globs", "closure_files",
                         "module_roots", "closure_roots", "clear_entry_points", "score", "max_level"} <= keys)
        for k in keys - {"max_level"}:                      # max_level is the owner's configuration key, not a matrix key
            self.assertIn(k, block, k)
        self.assertEqual((REPO / "docs/switchboard.md").read_text().count(m), 1)

    def test_the_twenty_cells_return_the_stored_actions_and_the_review_laws_table_equals_the_matrix(self):
        got = {sev: {pr: self.f.cell_action(self.matrix, sev, pr)[1] for pr in IMPACT_TABLE[sev]} for sev in IMPACT_TABLE}
        self.assertEqual(got, IMPACT_TABLE)                      # byte-identical to the fixture: 20 of 20
        text = (REPO / "docs" / "review-laws" / "REVIEW_LAWS.md").read_text()
        for sev, row in IMPACT_TABLE.items():
            line = [l for l in text.splitlines() if l.startswith("| %s |" % sev)][-1]   # the action table is the last one
            cells = [c.strip() for c in line.strip("|").split("|")][1:]
            self.assertEqual([c[-2] for c in cells], list(row.values()), sev)

    def test_the_rating_uses_the_standards_categories_and_an_eliminated_impact_is_not_rated(self):
        pairs = [(s, p) for s in IMPACT_TABLE for p in IMPACT_TABLE[s]]
        self.assertEqual(len(self.f.rate(self.matrix, pairs)), 20)                 # 4 of 4 severities x 5 of 5 probabilities
        self.assertEqual(self.f.rate(self.matrix, [("Catastrophic", "Eliminated")]), [])
        self.assertEqual(len(self.f.rate(self.matrix, [("Catastrophic", "Eliminated"), ("Marginal", "Remote")])), 1)

    def test_the_rating_can_add_a_hold_but_never_lower_the_floor(self):
        negligible = self.f.rate(self.matrix, [("Negligible", "Improbable")])
        self.assertEqual(self.f.decide(["migrations/1.sql"], negligible)[0], "hold")        # floor holds, rating negligible
        self.assertEqual(self.f.decide(["migrations/1.sql"], [])[0], "hold")                # floor holds, no rating at all
        self.assertEqual(self.f.decide([], self.f.rate(self.matrix, [("Critical", "Remote")]))[0], "hold")   # only the rating is serious
        self.assertEqual(self.f.decide([], self.f.rate(self.matrix, [("Marginal", "Remote")]))[0], "second-review")
        self.assertEqual(self.f.decide([], negligible)[0], "none")

    def test_the_floor_is_paths_only_a_deletion_inside_holds_outside_never_and_excluded_paths_never(self):
        globs, exclude = ["migrations/**", "api/routes/**", "config/secrets*"], ["docs/**"]
        hit = self.f.floor_paths(["migrations/0001.sql", "api/routes/a/b.py", "config/secrets.env", "tests/t.py", "docs/migrations/x.md",
                                  "src/app.py", "generated/api.json"], globs, exclude)
        self.assertEqual(hit, ["api/routes/a/b.py", "config/secrets.env", "migrations/0001.sql"])
        self.assertEqual(self.f.floor_paths(["tests/old_test.py", "docs/old.md"], globs, exclude), [])   # a deletion outside: no hold
        self.assertEqual(self.f.decide([], [])[0], "none")                                               # size is not an input at all

    def test_matching_is_case_insensitive_and_a_rename_counts_through_its_old_path(self):
        self.assertEqual(self.f.floor_paths(["SHIMS/x", "bin/Plan_ledger.py", "other/x"], ["shims/**", "bin/plan_ledger.py"]), ["SHIMS/x", "bin/Plan_ledger.py"])
        self.assertEqual(self.f.floor_paths(["other/x", "shims/x"], ["shims/**"]), ["shims/x"])   # new path other/x, old path shims/x

    def test_config_is_validated_a_string_where_a_list_belongs_fails_loudly(self):
        self.f.validate_config({"repos": {"acme/app": {"globs": ["bin/**"], "exclude": []}}, "enabled": True})
        for bad in ({"repos": {"acme/app": {"globs": "bin/**"}}}, {"repos": {"acme/app": {"globs": []}}}, {"repos": {"acme/app": {"globs": [1]}}},
                    {"repos": []}, {"enabled": "yes"}, {"when": 1}, {"repos": {"acme/app": {"globs": ["a"], "x": 1}}}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.f.validate_config(bad)
        with self.assertRaises(sb.ConfigError):
            sb.validate_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "impact_floor": {"repos": {"acme/app": {"globs": "bin/**"}}}})

    def test_an_unknown_floor_holds(self):
        decision, reasons = self.f.decide([], [], unknown="GitHub listed 100 of 3000 changed files")
        self.assertEqual(decision, "hold")
        self.assertIn("floor unknown", reasons[0])

    def test_the_built_in_floor_for_this_repo_names_the_proposed_globs_and_excludes_definitions_and_docs(self):
        globs, exclude, force = self.f.floor_for("adamkaplan/fleet-kit")
        hit = self.f.floor_paths(["shims/gh", "plugins/fleet-hooks/a.js", "templates/u.service", "tools/cos-permissions-proof/x.py",
                                  "bin/plan_ledger.py", "agents/opencode/coder.md", "skills/x/SKILL.md", "docs/a.md", "AGENTS.md",
                                  "bin/fleet-switchboard", "bin/impact_floor.py", "docs/review-laws/impact-matrix.json", "docs/review-laws/REVIEW_LAWS.md"], globs, exclude, force)
        self.assertEqual(hit, ["bin/impact_floor.py", "bin/plan_ledger.py", "docs/review-laws/impact-matrix.json", "plugins/fleet-hooks/a.js", "shims/gh",
                               "templates/u.service", "tools/cos-permissions-proof/x.py"])
        self.assertEqual(self.f.floor_for("someone/else"), ([], [], []))


@unittest.skipUnless(NODE, "node is not installed: the decisions plugin tests need it (skipped, not passed)")
class TestDecisionsPlugin(Base):
    def setUp(self):
        super().setUp()
        script = self.home / "decisions-harness.mjs"
        script.write_text(DECISIONS_HARNESS % {"url": (DECISIONS_PLUGIN / "decisions.mjs").resolve().as_uri(),
                                               "tmp": json.dumps(str(self.home))})
        done = subprocess.run([NODE, str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.r = json.loads(done.stdout.strip().splitlines()[-1])

    def test_the_state_directory_comes_from_the_environment_alone(self):
        self.assertEqual(self.r["unset"], [None, None, "/s"])
        self.assertEqual(self.r["noDir"], "unset")

    def test_with_nothing_set_the_state_directory_is_the_one_the_daemon_writes_to(self):
        # The first real install: nothing exports FLEET_SWITCHBOARD_STATE to a TUI, so the panel could only
        # ever say "daemon not updating". The daemon writes to the XDG state directory (a relative
        # XDG_STATE_HOME is ignored, as the CLI ignores it), and the plugin now looks there too.
        self.assertEqual(self.r["stateDefaults"], [
            "/x/fleet-switchboard",                    # XDG_STATE_HOME
            "/h/.local/state/fleet-switchboard",       # HOME only
            "/s",                                      # an explicit variable still wins
            "/h/.local/state/fleet-switchboard",       # a relative XDG_STATE_HOME is ignored
            None,                                      # no HOME either: honestly unset
        ])

    def test_a_missing_or_unreadable_file_is_never_a_list(self):
        self.assertEqual((self.r["missing"], self.r["garbage"], self.r["wrongShape"]),
                         ("missing", "unreadable", "unreadable"))

    def test_a_current_file_is_listed_by_repo_with_id_and_age_then_the_whole_wrapped_title(self):
        self.assertEqual(self.r["ok"], {"status": "ok", "n": 2})
        view = self.r["view"]
        self.assertEqual(view["title"], "Decisions (2) for you")
        self.assertEqual(view["rows"], [])
        (group,) = view["groups"]  # these two carry no repo: one group
        first, second = group["entries"]
        self.assertEqual((first["head"], first["lines"]), ("❔ #2ab 12m", ["Close #2? and a second deploy run?"]))
        self.assertEqual(second["head"], "❔ platform-481 45s")
        self.assertEqual(len(second["lines"]), 2)  # at most two lines, whatever the title
        self.assertTrue(second["lines"][-1].endswith("\u2026"))
        self.assertTrue("".join(second["lines"]).replace(" ", "").startswith("permission:shellxxxx"))
        for entry in (first, second):
            for line in entry["lines"] + [entry["head"]]:
                self.assertLessEqual(len(line), 34)

    def test_the_cos_header_counts_what_has_waited_over_an_hour_and_the_threshold_is_the_clis(self):
        self.assertEqual(self.r["overTitles"], ["Waits on you (0)", "Waits on cos (5, 2 over 1h)"])
        self.assertEqual(self.r["longWait"], sb.DECISION_LONG_WAIT)
        self.assertEqual(sb.DECISION_LONG_WAIT, 3600)

    def test_a_batch_is_one_entry_the_headline_then_a_line_per_row_then_the_id_and_age(self):
        lines = self.r["batchLines"]
        start = lines.index("Cleanup of stale issues (2 rows)")
        self.assertEqual(lines[start:start + 5], ["Cleanup of stale issues (2 rows)", "web#7: close it",
                                                  "web#9: close as duplicate of web#7", "and also label the other issue",
                                                  "❔ api#101 2h"])
        self.assertTrue(all(len(line) <= 34 for line in lines))

    def test_wrapping_keeps_every_word_and_breaks_an_over_long_word_hard(self):
        w = self.r["wrap"]
        self.assertEqual(w["words"], ["aaa bbb", "ccc", "dddd"])
        self.assertEqual(w["long"], ["xyyyyyyy", "yyyyyyyy", "yyyyy z"])
        self.assertEqual(" ".join(w["whole"]), " ".join(["word"] * 60))
        self.assertTrue(all(len(x) <= 34 for x in w["whole"]))
        self.assertEqual(w["empty"], [])

    def test_only_a_safety_cap_far_above_any_real_title_ever_cuts_a_title(self):
        self.assertEqual(len(self.r["wrap"]["capped"]), 5)
        self.assertTrue(self.r["wrap"]["capped"][-1].endswith("\u2026"))
        self.assertGreaterEqual(self.r["constants"][5], 20)

    def test_two_repos_are_two_groups_by_name_oldest_first_with_a_rule_between(self):
        g = self.r["grouped"]["groups"]
        self.assertEqual([x["repo"] for x in g], ["acme/api", "acme/web"])
        self.assertEqual([e["key"] for e in g[1]["entries"]], ["web#2", "web#9"])
        lines = self.r["groupedLines"]
        self.assertEqual(lines[0], "Decisions (3) for you")
        heavy = "\u2501" * 34
        self.assertEqual(lines.count(heavy), 2)  # above the section and between the repos
        self.assertEqual(lines[1:7], [heavy, "Waits on you (3)", "acme/api", "api only", "❔ api#1 3m", heavy])
        self.assertEqual(lines[7:9], ["acme/web", "older web"])
        self.assertEqual(lines[9], "q" * 33 + "\u2026")  # two lines, then an ellipsis
        self.assertEqual(lines[10:13], ["❔ web#2 50m", "\u2504" * 34, "newer web"])  # a thin rule between entries
        self.assertEqual(lines[13], "❔ web#9 5m")

    def test_a_file_older_than_the_stale_bound_is_not_current_and_says_so(self):
        self.assertEqual((self.r["staleStatus"], self.r["edge"]), ("stale", "ok"))
        self.assertEqual(self.r["staleView"], {"title": "Decisions (?)", "groups": [], "rows": [{"key": "state", "text": "daemon not updating"}]})

    def test_an_empty_list_shows_none_and_the_section_is_never_empty(self):
        self.assertEqual(self.r["emptyView"], {"title": "Decisions (0) for you", "groups": [], "rows": [{"key": "none", "text": "none"}],
                                          "sections": [{"key": "human", "title": "Waits on you (0)", "count": 0, "groups": []}]})
        for key in ("view", "staleView", "emptyView", "errorsView", "junkView"):
            self.assertTrue(self.r[key]["rows"] or self.r[key]["groups"], key)

    def test_unreadable_sources_are_said_and_junk_entries_are_skipped(self):
        self.assertEqual(self.r["errorsView"]["rows"][-1]["text"], "1 source(s) unreadable")
        (group,) = self.r["junkView"]["groups"]
        self.assertEqual([(e["head"], e["lines"]) for e in group["entries"]], [("❔ #1 ?", ["fine"])])

    def test_ages_read_the_same_as_the_command_prints_them(self):
        self.assertEqual(self.r["ages"], ["0s", "59s", "1m", "11m", "59m", "1h", "1h05m", "2h", "23h59m", "1d", "3d", "0s"])
        self.assertEqual([sb.format_age(s) for s in (0, 59, 60, 719, 3599, 3600, 3900, 7200, 86399, 86400, 259200, -5)],
                         self.r["ages"])

    def test_the_stale_timer_and_the_event_filter(self):
        self.assertEqual(self.r["until"], [sb.DECISIONS_STALE_SECONDS * 1000 - 99000, sb.DECISIONS_STALE_SECONDS * 1000 + 1000, None])
        self.assertEqual(self.r["concerns"], [True, True, False, True, True])
        self.assertEqual(self.r["oneLine"], ["a b c", "xxxxxxxxx\u2026", ""])

    def test_the_constants_match_the_daemon_side(self):
        self.assertEqual(self.r["constants"], [sb.DECISIONS_STALE_SECONDS * 1000, 60000, "FLEET_SWITCHBOARD_STATE",
                                               sb.DECISIONS_FILE, "daemon not updating", 40])


class TestEnsureOnUse(Base):
    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(sb, "ENSURE_ON_USE", True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.world = World(self, agents=())
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        self.daemons = FakeDaemons(self, sb.ensure_state_dir())
        self.slept = []   # the daemon wait runs on a fake clock: ensure_on_use binds time.sleep as a default, so the default is swapped, not time.sleep
        defaults = mock.patch.object(sb.ensure_on_use, "__defaults__", (subprocess.Popen, None, self.slept.append, None))
        defaults.start()
        self.addCleanup(defaults.stop)

    def use(self, argv, spawn=None):
        with mock.patch.object(sys, "stdin", io.StringIO("text\n")), captured() as (out, err):
            code = sb.main(argv, runner=self.world.route, now=self.world.clock.now, spawn=spawn or self.daemons,
                           socket_call=self.world.herdr.socket)
        return code, out.getvalue(), err.getvalue()

    def test_every_command_that_needs_the_daemon_starts_it_first(self):
        self.assertEqual(set(USE_COMMANDS), set(sb.ENSURE_ON_USE_COMMANDS))
        for name, argv in sorted(USE_COMMANDS.items()):
            with self.subTest(command=name):
                self.daemons.close()
                self.daemons.spawned.clear()
                self.use(argv)
                self.assertEqual(len(self.daemons.spawned), 1, "%s did not start the daemon" % name)

    def test_a_running_daemon_is_not_started_again(self):
        self.daemons.spawned.clear()
        self.daemons(["x"])
        self.daemons.spawned.clear()
        self.use(["decisions"])
        self.assertEqual(self.daemons.spawned, [])

    def test_the_hot_path_and_the_cheap_commands_never_start_a_daemon(self):
        for argv in (["judge-tool"], ["status"], ["poke"], ["version"], ["whoami"], ["pending", "x"], ["intents"]):
            with self.subTest(argv=argv):
                self.daemons.spawned.clear()
                self.use(argv)
                self.assertEqual(self.daemons.spawned, [])
        self.assertNotIn("ensure", inspect.getsource(sb.cmd_judge_tool))

    def test_a_daemon_that_cannot_start_is_one_warning_and_the_command_still_runs(self):
        code, out, err = self.use(["decisions"], spawn=lambda argv, **kw: None)
        warnings = [line for line in err.splitlines() if "daemon" in line]
        self.assertEqual(len(warnings), 1, err)
        self.assertIn("daemon.log", warnings[0])
        self.assertIn(str(sb.state_dir_path()), warnings[0])
        self.assertIn("Decisions unavailable", out + err, "the command did its work")

    def test_the_wait_is_bounded_to_a_couple_of_seconds(self):
        self.assertLessEqual(sb.USE_ENSURE_PATIENCE, 2)
        self.use(["decisions"], spawn=lambda argv, **kw: None)
        self.assertLessEqual(sum(self.slept), sb.USE_ENSURE_PATIENCE + 0.5)

    def test_the_fault_skips_it_and_only_in_the_lab(self):
        os.environ[sb.FAULT_ENV] = "no-ensure-on-use"
        os.environ.pop(sb.LAB_ENV, None)
        self.use(["decisions"])
        self.assertEqual(len(self.daemons.spawned), 1, "outside the Lab a fault does nothing")
        self.daemons.close()
        self.daemons.spawned.clear()
        os.environ[sb.LAB_ENV] = "1"
        self.use(["decisions"])
        self.assertEqual(self.daemons.spawned, [])
        self.assertIn("no-ensure-on-use", sb.KNOWN_FAULTS)

    def test_a_bad_config_is_the_command_s_error_not_a_second_warning(self):
        self.write_config("{not json")
        code, out, err = self.use(["remind", "other", "1h", "later"])
        self.assertEqual(len([l for l in err.splitlines() if "not valid JSON" in l]), 1, err)


class TestInstallStatusUsesTheInstalledPlatform(Base):
    def test_service_report_takes_the_platform(self):
        self.assertEqual(sb.service_report("darwin")["kind"], "launchd")
        self.assertEqual(sb.service_report("linux")["kind"], "systemd")
        self.assertIsNone(sb.service_report("plan9")["kind"])
        self.assertEqual(sb.service_report()["kind"], sb.service_kind())

    def test_collect_status_passes_it_on(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        world = World(self, agents=())
        report = sb.collect_status(world.route, world.clock.now, platform="linux")
        self.assertEqual(report["service"]["kind"], "systemd")


class TestWriteOnlyOnChange(Base):
    """The per-pass state files are written only when their content changed (an mtime moves only on a write, and every write is a rename the file
    watchers see): state_write, and each file that used to be rewritten at every pass. A status whose own timestamp is read as liveness is
    rewritten on a heartbeat; decisions.json, whose mtime IS the signal, is untouched."""

    def setUp(self):
        super().setUp()
        self.dir = Path(tempfile.mkdtemp(prefix="wc-"))
        self.addCleanup(shutil.rmtree, str(self.dir), True)
        sb._STATE_LAST.clear()
        self.old = time.time() - 3600
        self.clock = [1000.0]
        patcher = mock.patch.object(sb.time, "monotonic", lambda: self.clock[0])
        patcher.start()
        self.addCleanup(patcher.stop)

    def age(self, path):
        """Make the file look old, so a rewrite shows as a newer mtime."""
        os.utime(str(path), (self.old, self.old))

    def rewritten(self, path):
        return os.stat(str(path)).st_mtime > self.old + 1

    def test_unchanged_content_is_not_rewritten_and_changed_content_is(self):
        path = self.dir / "a.json"
        self.assertTrue(sb.state_write(path, '{"n": 1}'))
        self.age(path)
        self.assertFalse(sb.state_write(path, '{"n": 1}'))
        self.assertFalse(self.rewritten(path), "same content: the mtime did not move")
        self.assertTrue(sb.state_write(path, '{"n": 2}'))
        self.assertTrue(self.rewritten(path))
        self.assertEqual(stat.S_IMODE(os.stat(str(path)).st_mode), 0o600)
        self.assertEqual(path.read_text(), '{"n": 2}')

    def test_a_file_that_is_there_with_the_same_content_is_left_alone_after_a_restart_and_a_missing_one_is_written(self):
        path = self.dir / "a.json"
        path.write_text("same")
        self.age(path)
        sb._STATE_LAST.clear()   # a new process
        self.assertFalse(sb.state_write(path, "same"))
        self.assertFalse(self.rewritten(path))
        path.unlink()
        self.assertTrue(sb.state_write(path, "same"), "missing: written")

    def test_a_volatile_field_does_not_count_but_a_heartbeat_rewrites_it(self):
        path = self.dir / "s.json"
        first = {"at": 1, "n": 5}
        self.assertTrue(sb.state_write(path, json.dumps(first), sb._without(first, "at"), 90))
        self.age(path)
        second = {"at": 2, "n": 5}
        self.assertFalse(sb.state_write(path, json.dumps(second), sb._without(second, "at"), 90))
        self.assertFalse(self.rewritten(path), "only the timestamp moved")
        self.clock[0] += 91
        self.assertTrue(sb.state_write(path, json.dumps(second), sb._without(second, "at"), 90), "the heartbeat keeps the liveness timestamp fresh")
        self.assertEqual(json.loads(path.read_text())["at"], 2)
        third = {"at": 3, "n": 6}
        self.age(path)
        self.assertTrue(sb.state_write(path, json.dumps(third), sb._without(third, "at"), 90), "a real change is written at once")

    def test_a_failed_write_leaves_no_temp_file_and_raises(self):
        path = self.dir / "a.json"
        with mock.patch.object(sb.os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                sb.state_write(path, "x")
        self.assertEqual(list(self.dir.glob("*.tmp")), [])
        self.assertFalse(path.exists())

    def test_pane_health_is_not_rewritten_when_only_the_times_moved(self):
        data = {"agents": {"a": {"pane": "p1", "session": "s", "seen": 100}}, "states": {"a": {"state": "attached", "at": 100}}, "missing": {}, "at": 100}
        sb.write_pane_health(self.dir, data)
        path = self.dir / sb.PANE_HEALTH_FILE
        self.age(path)
        later = json.loads(json.dumps(data))
        later["at"], later["agents"]["a"]["seen"], later["states"]["a"]["at"] = 160, 160, 160
        sb.write_pane_health(self.dir, later)
        self.assertFalse(self.rewritten(path))
        later["states"]["a"] = {"state": "dead", "at": 170}
        sb.write_pane_health(self.dir, later)
        self.assertTrue(self.rewritten(path), "a pane that died is a change")
        self.age(path)
        dead_later = json.loads(json.dumps(later))
        dead_later["states"]["a"]["at"] = 400   # a dead pane's `at` is read (when to forget it): it counts
        sb.write_pane_health(self.dir, dead_later)
        self.assertTrue(self.rewritten(path))

    def test_the_daemons_idle_passes_rewrite_the_per_pass_files_once_not_every_pass(self):
        world = World(self, agents=tuple("a%d" % n for n in range(6)), config={"v2_cache_seconds": 120})
        seen = collections.Counter()
        real_replace, real_rename = os.replace, os.rename

        def count(real):
            def wrapper(a, b):
                seen[os.path.basename(str(b))] += 1
                return real(a, b)
            return wrapper
        with mock.patch.object(os, "replace", count(real_replace)), mock.patch.object(os, "rename", count(real_rename)):
            for _ in range(40):
                world.engine.run_pass()
                world.tick(30)
                self.clock[0] += 30   # the process clock the heartbeats read moves with the passes (20 minutes in all)
        self.assertLessEqual(seen["pane-health.json"], 1 + 1200 // sb.HEARTBEAT_HEALTH, dict(seen))   # once, plus a heartbeat per HEARTBEAT_HEALTH
        self.assertLessEqual(seen["sweep.json"], 1 + 1200 // sb.HEARTBEAT_SWEEP, dict(seen))          # once, plus a heartbeat per HEARTBEAT_SWEEP
        self.assertGreaterEqual(seen["v2-calls.json"], 1)
        self.assertLessEqual(seen["decisions.json"], 2, "decisions.json keeps its touch: its mtime is the signal, and a touch is not a rewrite")
        self.assertGreaterEqual(seen["cockpit.json"], 1, dict(seen))
        self.assertLessEqual(seen["cockpit.json"], 1 + 1200 // sb.COCKPIT_HEARTBEAT, dict(seen))   # the feed: once, plus a heartbeat per COCKPIT_HEARTBEAT, never between
        self.assertLess(sum(seen.values()) - seen["cockpit.json"], 3 * 40 // 2, dict(seen))   # three files alone used to be written 40 times each

    def test_the_status_files_of_the_pass_keep_a_heartbeat(self):
        world = World(self, agents=("a0",), config={})
        engine = world.engine
        sb.record_v2_calls(engine)
        path = world.state / sb.V2_CALLS_FILE
        self.age(path)
        sb.record_v2_calls(engine)
        self.assertFalse(self.rewritten(path), "nothing changed")
        self.clock[0] += sb.STATE_HEARTBEAT_SECONDS + 1
        sb.record_v2_calls(engine)
        self.assertTrue(self.rewritten(path), "past the heartbeat the status says it is alive")

    def test_pr_state_is_rewritten_when_the_picture_changes_not_when_only_the_clock_does(self):
        world = World(self, agents=("a0",), config={})
        engine = world.engine
        state = sb.CiRecordState()
        state.pr_state = {"acme/app#1": {"state": "open", "head": "a" * 40, "labels": [], "at": 100.0}}
        sb.write_pr_state(engine, state, 1000)
        path = world.state / sb.PR_STATE_FILE
        self.age(path)
        state.pr_state_written = 0
        sb.write_pr_state(engine, state, 1100)   # only written_at would differ
        self.assertFalse(self.rewritten(path))
        state.pr_state["acme/app#1"]["state"] = "merged"
        state.pr_state_written = 0
        sb.write_pr_state(engine, state, 1200)
        self.assertTrue(self.rewritten(path))

    def test_every_status_file_with_a_timestamp_keeps_its_heartbeat_and_none_waits_past_what_status_tolerates(self):
        """`status` calls the v2 record stale past 120 s: the heartbeat of every file whose `at` is read as liveness is shorter than that with a 30 s pass to spare.
        Each case changes ONLY the timestamp between the first and second write, then lets the heartbeat pass with the timestamp fixed."""
        self.assertLessEqual(sb.STATE_HEARTBEAT_SECONDS + 30, 120)
        world = World(self, agents=("a0",), config={})
        engine, state = world.engine, sb.CiRecordState()
        at = [100]

        def sweep():
            sb.sweep_write(engine, types.SimpleNamespace(current={"counts": {}, "at": "t%d" % at[0]}))

        def triage():
            sb.triage_write(engine, types.SimpleNamespace(current={"counts": {}, "at": "t%d" % at[0]}))

        def ci_record():
            sb.write_ci_record_status(engine, types.SimpleNamespace(written=0, last_record=None, recorded=0), at[0], 1)
        for name, write, heartbeat in (("sweep.json", sweep, sb.HEARTBEAT_SWEEP), ("triage.json", triage, sb.HEARTBEAT_SWEEP),
                                       ("ci-record-status.json", ci_record, sb.STATE_HEARTBEAT_SECONDS)):
            with self.subTest(file=name):
                write()
                path = world.state / name
                self.assertTrue(path.exists())
                self.age(path)
                at[0] += 50                      # only the timestamp moved
                write()
                self.assertFalse(self.rewritten(path), "only the time moved: not written")
                self.clock[0] += heartbeat + 1   # the heartbeat passes (the timestamp stays what it is)
                write()
                self.assertTrue(self.rewritten(path), "the heartbeat rewrites it, with the newer time")
                self.assertIn(str(at[0]), path.read_text())

    def test_the_pane_health_and_pr_state_heartbeats(self):
        data = {"agents": {"a": {"pane": "p1", "seen": 1}}, "states": {}, "missing": {}, "at": 1}
        sb.write_pane_health(self.dir, data)
        path = self.dir / sb.PANE_HEALTH_FILE
        self.age(path)
        self.clock[0] += sb.HEARTBEAT_HEALTH - 1
        sb.write_pane_health(self.dir, dict(data, at=2))
        self.assertFalse(self.rewritten(path))
        self.clock[0] += 2
        sb.write_pane_health(self.dir, dict(data, at=3))
        self.assertTrue(self.rewritten(path), "past the pane-health heartbeat")
        world = World(self, agents=("a0",), config={})
        state = sb.CiRecordState()
        state.pr_state = {"acme/app#1": {"state": "open", "head": "a" * 40, "labels": [], "at": 1.0}}
        sb.write_pr_state(world.engine, state, 1000)
        prs = world.state / sb.PR_STATE_FILE
        self.age(prs)
        state.pr_state_written = 0
        self.clock[0] += sb.HEARTBEAT_PR_STATE - 1
        sb.write_pr_state(world.engine, state, 1100)
        self.assertFalse(self.rewritten(prs))
        state.pr_state_written = 0
        self.clock[0] += 2
        sb.write_pr_state(world.engine, state, 1200)
        self.assertTrue(self.rewritten(prs), "past the pr-state heartbeat")

    def test_the_link_status_keeps_a_heartbeat_and_a_symlink_is_refused_where_nofollow_is_asked(self):
        link = self.dir / "v2-link.json"
        body = {"at": 1, "transport": "http"}
        sb.state_write(link, json.dumps(body), sb._without(body, "at"), sb.STATE_HEARTBEAT_SECONDS)
        self.age(link)
        sb.state_write(link, json.dumps(dict(body, at=2)), sb._without(body, "at"), sb.STATE_HEARTBEAT_SECONDS)
        self.assertFalse(self.rewritten(link))
        self.clock[0] += sb.STATE_HEARTBEAT_SECONDS + 1
        sb.state_write(link, json.dumps(dict(body, at=3)), sb._without(body, "at"), sb.STATE_HEARTBEAT_SECONDS)
        self.assertTrue(self.rewritten(link))
        target = self.dir / "secret"
        target.write_text("keep")
        os.symlink(str(target), str(self.dir / ("p.json.%d.tmp" % os.getpid())))   # a planted symlink where the temp file goes
        with self.assertRaises(OSError):
            sb.state_write(self.dir / "p.json", "x", nofollow=True)
        self.assertEqual(target.read_text(), "keep", "the link was not followed")

    def test_an_outside_rewrite_is_repaired_at_the_next_call_and_a_touch_is_not_a_rewrite(self):
        path = self.dir / "s.json"
        sb.state_write(path, "aaaa", None, 90)
        self.age(path)
        self.assertFalse(sb.state_write(path, "aaaa", None, 90), "unchanged")
        inode = os.stat(str(path)).st_ino
        os.utime(str(path), (self.old + 5, self.old + 5))          # touched: the mtime moved, the content did not
        self.assertFalse(sb.state_write(path, "aaaa", None, 90))
        self.assertEqual(os.stat(str(path)).st_ino, inode, "a touch is not a rewrite: the file was not replaced")
        path.write_text("bbbb")                                      # an outside writer (retire --undo): the same size, other bytes
        self.age(path)
        self.assertTrue(sb.state_write(path, "aaaa", None, 90), "repaired at the next call, not at the heartbeat")
        self.assertEqual(path.read_text(), "aaaa")
        path.write_text("a much longer outside rewrite")             # another size
        self.assertTrue(sb.state_write(path, "aaaa", None, 90))
        self.assertEqual(path.read_text(), "aaaa")
        path.unlink()
        self.assertTrue(sb.state_write(path, "aaaa", None, 90), "deleted: written again")

    def test_pane_health_is_repaired_after_an_outside_rewrite_at_the_next_pass(self):
        world = World(self, agents=("a0", "a1"), config={"v2_cache_seconds": 120})
        world.engine.run_pass()
        path = world.state / sb.PANE_HEALTH_FILE
        good = path.read_text()
        self.assertTrue(json.loads(good)["states"])
        path.write_text(json.dumps({"agents": {}, "states": {}, "missing": {}, "at": 1}))   # what `retire --undo` style rewrites do
        world.tick(30)
        world.engine.run_pass()
        repaired = json.loads(path.read_text())
        self.assertEqual(sorted(repaired["states"]), ["a0", "a1"], "the next pass wrote the picture again")

    def test_the_pane_recheck_cadence_is_unchanged_now_that_the_file_is_not_rewritten_every_pass(self):
        world = World(self, agents=("a0", "a1", "a2"), config={"v2_cache_seconds": 120})
        checks = collections.Counter()
        real = sb.pane_state

        def counting(engine, name, *args, **kwargs):
            checks[name] += 1
            return real(engine, name, *args, **kwargs)
        with mock.patch.object(sb, "pane_state", counting):
            for _ in range(40):                 # 20 minutes of 30 s passes
                world.engine.run_pass()
                world.tick(30)
        for name in ("a0", "a1", "a2"):
            self.assertLessEqual(checks[name], 1200 // sb.PANE_CHECK_SECONDS + 2, "%s: one look per PANE_CHECK_SECONDS, not one per pass: %s" % (name, dict(checks)))
            self.assertGreaterEqual(checks[name], 1200 // sb.PANE_CHECK_SECONDS - 1)
        self.assertLessEqual(len((world.state / sb.PANE_HEALTH_FILE).read_text()), 10000)

    def test_a_policy_cache_entry_with_the_same_value_is_not_rewritten_while_young(self):
        clock = SimClock()
        cache = sb.BoundedFileCache(self.dir / "c.json", clock.now, 100, 5)
        cache.put("k", {"v": 1})
        self.age(self.dir / "c.json")
        clock.t += 10
        self.assertTrue(cache.put("k", {"v": 1}))
        self.assertFalse(self.rewritten(self.dir / "c.json"), "same value, young: no write")
        clock.t += 60
        cache.put("k", {"v": 1})
        self.assertTrue(self.rewritten(self.dir / "c.json"), "older than half the ttl: refreshed so it does not expire")
        self.age(self.dir / "c.json")
        cache.put("k", {"v": 2})
        self.assertTrue(self.rewritten(self.dir / "c.json"), "a new value is written")

    def test_the_link_tables_of_the_decision_sync_are_not_rewritten_unchanged(self):
        path = str(self.dir / "links.json")
        body = {"version": 1, "links": {"k": {"id": 1}}}
        sb.decision_sync._write_json(path, body)
        self.age(path)
        sb.decision_sync._write_json(path, dict(body))
        self.assertFalse(self.rewritten(path))
        sb.decision_sync._write_json(path, {"version": 1, "links": {}})
        self.assertTrue(self.rewritten(path))


class TestNewestCiRuns(unittest.TestCase):
    """Ask #534: the NEWEST run of each check decides the CI verdict, in pr_ci_of and pr_checks_of alike."""

    RERUN = [ci_run("ci", "test (macos)", "FAILURE", "2026-10-15T15:53:00Z"),
             ci_run("ci", "test (macos)", "SUCCESS", "2026-10-15T16:16:00Z"),
             ci_run("ci", "test (ubuntu)", "SUCCESS", "2026-10-15T15:50:00Z"),
             ci_run("ci", "test (ubuntu)", "SUCCESS", "2026-10-15T16:10:00Z")]

    def test_s1_a_green_rerun_supersedes_the_red_run_it_replaced(self):
        self.assertEqual(sb.pr_ci_of(self.RERUN), "green")
        self.assertEqual(sb.pr_ci_of(list(reversed(self.RERUN))), "green", "the order of the list does not matter")

    def test_s2_a_failed_run_newer_than_a_successful_one_is_failing(self):
        rollup = [ci_run("ci", "test", "SUCCESS", "2026-10-15T15:00:00Z"), ci_run("ci", "test", "FAILURE", "2026-10-15T16:00:00Z")]
        self.assertEqual(sb.pr_ci_of(rollup), "failing")
        self.assertEqual(sb.pr_ci_of(list(reversed(rollup))), "failing")

    def test_s3_a_newest_run_in_progress_is_pending_over_an_older_green(self):
        running = ci_run("ci", "test", "", None, "2026-10-15T16:30:00Z", status="IN_PROGRESS")
        self.assertEqual(sb.pr_ci_of([ci_run("ci", "test", "SUCCESS", "2026-10-15T16:00:00Z"), running]), "pending")
        untimed = {"workflowName": "ci", "name": "test", "status": "IN_PROGRESS", "conclusion": ""}
        self.assertEqual(sb.pr_ci_of([ci_run("ci", "test", "SUCCESS", "2026-10-15T16:00:00Z"), untimed]), "pending", "a run with no time at all that is unfinished is never hidden")

    def test_s4_the_checks_list_shows_each_check_once_with_its_newest_conclusion(self):
        listed = sb.pr_checks_of(self.RERUN)
        self.assertEqual(listed, [{"name": "test (macos)", "conclusion": "success"}, {"name": "test (ubuntu)", "conclusion": "success"}])
        self.assertEqual(len(sb.pr_checks_of(self.RERUN + [ci_run("ci", "lint", "SUCCESS", "2026-10-15T16:00:00Z")])), 3, "3 entries for 3 checks")

    def test_s5_an_untimed_or_unreadable_entry_never_makes_the_verdict_green(self):
        untimed = [{"workflowName": "ci", "name": "test", "status": "COMPLETED", "conclusion": "FAILURE"},
                   {"workflowName": "ci", "name": "test", "status": "COMPLETED", "conclusion": "SUCCESS"}]
        self.assertEqual(sb.pr_ci_of(untimed), "failing", "entries tied for newest are all kept: a failing one still fails")
        self.assertNotEqual(sb.pr_ci_of(untimed + [{"workflowName": "ci", "name": "lint", "status": "COMPLETED", "conclusion": "SUCCESS"}]), "green")
        unreadable = [ci_run("ci", "test", "SUCCESS", "2026-10-15T16:00:00Z"), {"name": "lint", "completedAt": "not a time"}, "junk", None]
        self.assertEqual(sb.pr_ci_of(unreadable), "pending", "an entry with no readable conclusion keeps the old cautious reading")
        self.assertEqual(sb.pr_ci_of([{"conclusion": "FAILURE"}, {"conclusion": "SUCCESS"}]), "failing", "entries that name no check are each their own check")

    def test_s6_two_workflows_with_a_check_of_the_same_name_are_separate_checks(self):
        rollup = [ci_run("build", "test", "FAILURE", "2026-10-15T15:00:00Z"), ci_run("lint", "test", "SUCCESS", "2026-10-15T16:00:00Z")]
        self.assertEqual(sb.pr_ci_of(rollup), "failing", "a red check is not hidden by the other workflow's green")
        self.assertEqual(len(sb.pr_checks_of(rollup)), 2)

    CLOUD_SPLIT = ("test (ubuntu-latest)", "test (macos-latest)", "test-cloud (ubuntu-latest)", "test-cloud (macos-latest)")

    def test_s4_a_red_or_pending_check_of_the_split_cloud_job_decides_the_verdict_with_no_list_of_names(self):
        """Ask #868: the launcher and worker suites run as their own job; the verdict reads every check of the head, so each member of the
        four-name family is checked in turn: red reads failing, pending reads pending, all green reads green."""
        for odd in self.CLOUD_SPLIT:
            red = [ci_run("test", n, "FAILURE" if n == odd else "SUCCESS", "2026-10-15T16:00:00Z") for n in self.CLOUD_SPLIT]
            self.assertEqual(sb.pr_ci_of(red), "failing", odd)
            self.assertEqual(sb.pr_ci_of(list(reversed(red))), "failing", odd)
            pending = [ci_run("test", n, "" if n == odd else "SUCCESS", "2026-10-15T16:00:00Z", status="IN_PROGRESS" if n == odd else "COMPLETED")
                       for n in self.CLOUD_SPLIT]
            self.assertEqual(sb.pr_ci_of(pending), "pending", odd)
        green = [ci_run("test", n, "SUCCESS", "2026-10-15T16:00:00Z") for n in self.CLOUD_SPLIT]
        self.assertEqual(sb.pr_ci_of(green), "green")

    def test_an_older_run_that_finishes_after_a_newer_one_started_does_not_hide_the_running_one(self):
        older = ci_run("ci", "test", "SUCCESS", "2026-10-15T10:30:00Z", "2026-10-15T10:00:00Z")   # started 10:00, finished 10:30
        newer = ci_run("ci", "test", "", None, "2026-10-15T10:20:00Z", status="IN_PROGRESS")        # started 10:20, still running
        for rollup in ([older, newer], [newer, older]):
            self.assertEqual(sb.pr_ci_of(rollup), "pending")
            self.assertEqual(sb.pr_checks_of(rollup), [{"name": "test", "conclusion": "in_progress"}], "listed once, as running")

    def test_any_unfinished_run_of_a_check_makes_it_pending_even_under_a_newer_completed_one(self):
        stuck = ci_run("ci", "test", "", None, "2026-10-15T09:00:00Z", status="IN_PROGRESS")
        newer = ci_run("ci", "test", "SUCCESS", "2026-10-15T10:30:00Z", "2026-10-15T10:00:00Z")
        self.assertEqual(sb.pr_ci_of([stuck, newer]), "pending")

    def test_the_newest_started_completed_run_decides_even_when_an_older_attempt_finishes_later_red(self):
        newer_green = ci_run("ci", "test", "SUCCESS", "2026-10-15T10:25:00Z", "2026-10-15T10:20:00Z")
        older_red = ci_run("ci", "test", "FAILURE", "2026-10-15T10:40:00Z", "2026-10-15T10:00:00Z")   # an old attempt that failed late
        self.assertEqual(sb.pr_ci_of([older_red, newer_green]), "green", "the run that started later decides")
        self.assertEqual(sb.pr_ci_of([newer_green, older_red]), "green")
        newer_red = ci_run("ci", "test", "FAILURE", "2026-10-15T10:25:00Z", "2026-10-15T10:20:00Z")
        older_green = ci_run("ci", "test", "SUCCESS", "2026-10-15T10:40:00Z", "2026-10-15T10:00:00Z")
        self.assertEqual(sb.pr_ci_of([older_green, newer_red]), "failing")

    def test_runs_that_started_together_are_ordered_by_completion_and_a_full_tie_keeps_both(self):
        red_late = ci_run("ci", "test", "FAILURE", "2026-10-15T10:40:00Z", "2026-10-15T10:00:00Z")
        green_early = ci_run("ci", "test", "SUCCESS", "2026-10-15T10:30:00Z", "2026-10-15T10:00:00Z")
        self.assertEqual(sb.pr_ci_of([green_early, red_late]), "failing", "the one completing later decides")
        same = ci_run("ci", "test", "SUCCESS", "2026-10-15T10:40:00Z", "2026-10-15T10:00:00Z")
        self.assertEqual(sb.pr_ci_of([same, dict(red_late)]), "failing", "a full tie keeps both: failure beats success")

    def test_status_contexts_without_a_workflow_keep_working(self):
        contexts = [{"context": "ci/legacy", "state": "FAILURE"}, {"context": "ci/other", "state": "SUCCESS"}]
        self.assertEqual(sb.pr_ci_of(contexts), "failing")
        self.assertEqual(sb.pr_ci_of([{"context": "ci/legacy", "state": "SUCCESS"}, {"context": "ci/other", "state": "SUCCESS"}]), "green")
        self.assertEqual(sb.pr_checks_of(contexts), [{"name": "ci/legacy", "conclusion": "failure"}, {"name": "ci/other", "conclusion": "success"}])

    def test_the_helper_is_pure_and_handles_what_is_not_a_list(self):
        ci_runs = sb.load_module("ci_runs")
        self.assertEqual((ci_runs.newest(None), ci_runs.newest("x"), ci_runs.newest([])), ([], [], []))
        before = json.dumps(self.RERUN)
        ci_runs.newest(self.RERUN)
        self.assertEqual(json.dumps(self.RERUN), before, "the rollup is not changed")


class TestMergedLabels(Base):
    """Ask #559: the merge-captain and hold-* labels of a MERGED pull request come off, once, and only those; nothing else is touched."""

    def setUp(self):
        super().setUp()
        self.world = World(self, agents=(), config={"gh": FAKE_GH, "github_repos": ["acme/api"], "excluded_repos": ["acme/secret"]})
        self.names = sb.label_names(self.world.config)
        self.fleet = [self.names["merge-captain"], self.names["hold-security"], self.names["hold-impact"]]
        self.engine = self.world.new_engine()

    def merged_entry(self, labels=None, state="merged"):
        return {"state": state, "head": "a" * 40, "labels": sorted(labels if labels is not None else self.fleet + ["bug"]), "at": 1, "via": "event"}

    def view(self, state="MERGED", labels=None):
        names = labels if labels is not None else self.fleet + ["bug"]
        return (0, json.dumps({"state": state, "labels": [{"name": n} for n in names], "headRefOid": "a" * 40}), "")

    def go(self, entries, gh):
        self.engine.hub, self.engine.gh_runner = StubHub(entries), gh
        merged_labels = sb.load_module("merged_labels")
        ns = types.SimpleNamespace(**{n: getattr(sb, n) for n in merged_labels.NEEDS})
        return merged_labels.run_pass(ns, self.engine, self.world.clock.now(), sb.IMPACT_PASS_CALLS)

    def audit(self, event):
        return [e for e in self.world.audit() if e["event"] == event]

    def test_s1_the_three_fleet_labels_come_off_and_the_other_label_stays(self):
        gh = FakeMergedGh({7: self.view()})
        self.go({"acme/api#7": self.merged_entry()}, gh)
        self.assertEqual(sorted(gh.removed), sorted(self.fleet), "3 labels removed, the bug label is not among them")
        (line,) = self.audit("merged.labels_removed")
        self.assertEqual((line["subject"], sorted(line["detail"]["labels"])), ("acme/api#7", sorted(self.fleet)), "1 audit line names the pull request and the 3 labels")

    def test_the_owners_own_hold_stays_on_a_merged_pull_request_and_the_audit_says_it_merged_against_it(self):   # #891
        owner = self.names["hold-owner"]
        gh = FakeMergedGh({7: self.view(labels=self.fleet + [owner, "bug"])})
        self.go({"acme/api#7": self.merged_entry(labels=self.fleet + [owner])}, gh)
        self.assertEqual(sorted(gh.removed), sorted(self.fleet), "the 3 other labels come off; hold-owner is not among the removals")
        self.assertNotIn(owner, sb.load_module("merged_labels").fleet_labels(sb, self.world.config))
        (kept,) = self.audit("merged.owner_hold_kept")
        self.assertEqual((kept["subject"], kept["detail"]["label"]), ("acme/api#7", owner))
        gh = FakeMergedGh({8: self.view(labels=[owner])})
        self.go({"acme/api#8": self.merged_entry(labels=[owner])}, gh)
        self.assertEqual(gh.removed, [], "a pull request that carries only the owner's hold loses nothing")
        self.assertEqual(len(self.audit("merged.owner_hold_kept")), 2)

    def test_s2_an_open_or_closed_unmerged_pull_request_loses_nothing(self):
        for state in ("open", "closed"):
            gh = FakeMergedGh({8: self.view("OPEN" if state == "open" else "CLOSED")})
            self.go({"acme/api#8": self.merged_entry(state=state)}, gh)
            self.assertEqual((gh.reads, gh.removed), ([], []), "an event that does not say merged is not even read: %s" % state)

    def test_s3_an_event_that_says_merged_while_the_fresh_read_says_open_removes_nothing(self):
        for number, fresh in ((9, "OPEN"), (19, "CLOSED")):
            gh = FakeMergedGh({number: self.view(fresh)})
            self.go({"acme/api#%d" % number: self.merged_entry()}, gh)
            self.assertEqual((len(gh.reads), gh.removed), (1, []))
        self.assertEqual(len(self.audit("merged.labels_skipped")), 2)

    def test_s4_a_failed_read_removes_nothing_audits_once_and_is_tried_again_later(self):
        gh = FakeMergedGh({10: (1, "", "gh: HTTP 502")})
        entries = {"acme/api#10": self.merged_entry()}
        self.go(entries, gh)
        self.go(entries, gh)   # inside the back-off: no second read, no second audit
        self.assertEqual((len(gh.reads), gh.removed, len(self.audit("merged.labels_read_failed"))), (1, [], 1))
        self.world.tick(sb.load_module("merged_labels").RETRY_SECONDS + 1)
        gh.answers[10] = self.view()
        self.go(entries, gh)
        self.assertEqual(sorted(gh.removed), sorted(self.fleet), "after the back-off the read works and the labels come off")
        self.assertEqual(len(self.audit("merged.labels_read_failed")), 1, "said once")

    def test_s5_an_excluded_or_unwatched_repository_is_never_read_or_written(self):
        gh = FakeMergedGh({1: self.view(), 2: self.view()})
        self.go({"acme/secret#1": self.merged_entry(), "other/repo#2": self.merged_entry()}, gh)
        self.assertEqual((gh.reads, gh.removed), ([], []), "0 reads and 0 writes in 2 of 2 cases")

    def test_a_merge_event_that_carried_no_fleet_label_costs_no_read(self):
        gh = FakeMergedGh({11: self.view()})
        self.go({"acme/api#11": self.merged_entry(labels=["bug", "docs"])}, gh)
        self.assertEqual((gh.reads, gh.removed), ([], []))

    def test_a_pull_request_is_handled_once_and_a_label_by_another_prefix_is_never_removed(self):
        other = ["someone-else:merge-captain", "someone-else:hold-impact"]
        gh = FakeMergedGh({12: self.view(labels=self.fleet + other)})
        entries = {"acme/api#12": self.merged_entry(labels=self.fleet + other)}
        self.go(entries, gh)
        self.go(entries, gh)
        self.assertEqual((sorted(gh.removed), len(gh.reads)), (sorted(self.fleet), 1), "only this fleet's prefix, and not twice")

    def test_the_reads_are_bounded_by_the_pass_limit(self):
        entries = {"acme/api#%d" % n: self.merged_entry() for n in range(100, 100 + sb.IMPACT_PASS_CALLS + 4)}
        gh = FakeMergedGh({n: (0, json.dumps({"state": "OPEN", "labels": []}), "") for n in range(100, 100 + sb.IMPACT_PASS_CALLS + 4)})
        self.go(entries, gh)
        self.assertLessEqual(len(gh.reads), sb.IMPACT_PASS_CALLS)
        self.go(entries, gh)
        self.assertGreater(len(gh.reads), sb.IMPACT_PASS_CALLS, "the rest are read on the next pass")

    def test_a_failed_label_write_is_not_marked_done_audits_no_removal_and_is_retried(self):
        gh = FakeMergedGh({30: self.view()})
        entries = {"acme/api#30": self.merged_entry()}
        with mock.patch.object(sb, "change_issue_labels", side_effect=sb.IntentError("gh", "HTTP 502")):
            self.go(entries, gh)
        self.assertEqual((self.audit("merged.labels_removed"), [e["event"] for e in self.world.audit() if e["event"] == "merged_labels.error"]), ([], ["merged_labels.error"]))
        self.go(entries, gh)   # inside the back-off: nothing yet
        self.assertEqual(gh.removed, [])
        self.world.tick(sb.load_module("merged_labels").RETRY_SECONDS + 1)
        self.go(entries, gh)
        self.assertEqual(sorted(gh.removed), sorted(self.fleet), "retried after the back-off")
        self.assertEqual(len(self.audit("merged.labels_removed")), 1)

    def test_a_read_that_raises_is_audited_once_and_a_merged_pr_with_no_fleet_label_left_is_done(self):
        gh = FakeMergedGh({31: RuntimeError("socket closed"), 32: self.view(labels=["bug"])})
        entries = {"acme/api#31": self.merged_entry(), "acme/api#32": self.merged_entry()}
        self.go(entries, gh)
        self.assertEqual([e["subject"] for e in self.audit("merged.labels_read_failed")], ["acme/api#31"])
        self.assertEqual(gh.removed, [], "nothing to remove on #32: its labels were taken off already")
        self.assertEqual(len(self.audit("merged.labels_removed")), 0)
        reads = len(gh.reads)
        self.go(entries, gh)
        self.assertEqual(len(gh.reads), reads, "#32 is done: not read again; #31 waits for its back-off")

    def test_the_daemons_pass_runs_it_and_a_failure_never_stops_the_pass(self):
        self.engine.hub = StubHub({"acme/api#13": self.merged_entry()})
        self.engine.gh_runner = FakeMergedGh({13: self.view()})
        sb.publish_decisions(self.engine)
        self.assertEqual(sorted(self.engine.gh_runner.removed), sorted(self.fleet), "publish_decisions (the pass) removes them")
        with mock.patch.object(sb.load_module("merged_labels"), "run_pass", side_effect=RuntimeError("boom")):
            sb.publish_decisions(self.engine)   # never raises
        self.assertTrue([e for e in self.world.audit() if e["event"] == "merged_labels.error"])

    def test_s6_the_sweep_side_is_driven_through_the_sweep_in_TestSweep(self):
        """S6 is exercised through `sweep_read_repo` and `sweep_verify` by TestSweep.test_s9_a_merged_pr_is_no_finding_and_a_closed_unmerged_one_still_is
        and test_s9_a_fresh_read_that_shows_the_pr_merged_drops_the_finding; here only the helper both paths share is pinned."""
        self.assertTrue(sb._issue_pr_merged({"pull_request": {"merged_at": "2026-10-15T10:00:00Z"}}))
        for record in ({"pull_request": {"merged_at": None}}, {"pull_request": {}}, {}, None, {"pull_request": "x"}):
            self.assertFalse(sb._issue_pr_merged(record), record)


class TestAgentCredentialsDoc(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(CRED_DOC_PATH, encoding="utf-8") as handle:
            cls.text = handle.read()
        cls.sections = cred_doc_sections(cls.text)

    def test_inventory_has_at_least_four_paths_with_scope_and_admin(self):
        body = self.sections["Inventory of credential paths"]
        rows = [r for r in body.splitlines() if re.match(r"\|\s*\d+\s*\|", r)]
        self.assertGreaterEqual(len(rows), 4)
        for row in rows:
            self.assertEqual(len(row.strip().strip("|").split("|")), 5, row[:60])
        low = body.lower()
        for word in ("gh_users", "git", "keyring", "mint"):
            self.assertIn(word, low)

    def test_three_options_on_four_criteria(self):
        body = self.sections["Design: three options"]
        options = re.findall(r"(?m)^### (Option [A-C]):", body)
        self.assertEqual(options, ["Option A", "Option B", "Option C"])
        for chunk in re.split(r"(?m)^### ", body)[1:]:
            rows = [r.split("|")[1].strip() for r in chunk.splitlines() if r.startswith("| ") and not r.startswith("| Criterion")]
            self.assertEqual([r for r in rows if r in CRED_CRITERIA], list(CRED_CRITERIA), chunk[:30])

    def test_exactly_one_recommendation(self):
        self.assertEqual(len([h for h in self.sections if h.startswith("Recommendation")]), 1)
        self.assertEqual(len(re.findall(r"(?m)^Recommended option:", self.text)), 1)

    def test_migration_rollback_owner_sections(self):
        for name in ("Migration", "Rollback", "The owner's own steps"):
            self.assertIn(name, self.sections)
            self.assertRegex(self.sections[name], r"(?m)^\d+\. ", name)

    def test_scope_and_cloud_rule_stated_once_each(self):
        rule = "Cloud workers serve the organisation's repositories only; no task, test or demo of the tooling that runs the workers runs in a cloud worker."
        self.assertEqual(self.text.count(rule), 1)
        with open(str(REPO / "cloud" / "README.md"), encoding="utf-8") as handle:
            self.assertEqual(handle.read().count(rule), 1)
        self.assertIn("Recommended option: Option C", self.text)
        self.assertIn("No second App and no machine user is created for them", self.text)
        for opt in ("Option A", "Option B"):
            self.assertRegex(self.text, r"(?m)^### %s:.*\(rejected\)" % opt)

    def test_agents_create_no_credential(self):
        low = self.text.lower()
        self.assertIn("agents run none of them", low)
        for cmd in ("gh auth login --with-token", "gh auth token <", "gh api -x post", "-x patch"):
            self.assertNotIn(cmd, low)

    # #850: what #616 built and what stays the owner's, each stated exactly once (fails on 0 and on 2).
    PINS = {
        "built": "shim mint is built and merged (#616)",
        "one repository": "mint an App installation token for one repository",
        "short-lived": "short-lived (one hour at most)",
        "fail closed": "and fail closed (a mint failure",
        "role": "the Chief of Staff's recorded role (`whoami` carries the role",
        "refusal": "a worker that names another mapped repository is refused",
        "permissions": "`issues: write`, `checks: read`, `metadata: read`, and no Administration. The owner adds `issues: write` and `checks: read`.",
        "owner key": "- The App's private key, kept only where the shim process reads it",
        "owner map": "- The repository-to-installation map beside `gh_users`, with the installation ids",
        "owner migration": "- The migration steps that take the owner's broad login out of the agents' reach",
        "live proof": "Clause (4) of the ask, the live proof, is not done",
        "status not done": "the owner's steps that put it to use are not done",
    }

    def test_each_built_statement_is_stated_exactly_once(self):
        for name, phrase in self.PINS.items():
            self.assertEqual(self.text.count(phrase), 1, name)

    def test_status_and_what_c_needs_no_longer_call_the_mint_future(self):
        status = self.text[self.text.index("Status:"):].split("\n\n")[0]
        needs = [b for h, b in self.sections.items() if h.startswith("Recommendation")][0]
        for old in ("separate top-tier work item", "A local mint in the", "until the shim work lands", "Until the shim work lands", "Needs shim code"):
            self.assertNotIn(old, self.text)
        self.assertNotIn("future", status.lower())
        self.assertNotIn("future", needs.lower())

    def test_545_is_stated_merged_and_live_never_open_or_conditional(self):
        self.assertEqual(self.text.count("the permission check is in the launcher: #545, merged"), 1)
        self.assertEqual(self.text.count("exact-permission check is merged and live (#545"), 1)
        self.assertEqual(self.text.count("makes the cloud mint refuse every cloud token today"), 1)
        for line in self.text.splitlines():
            if "#545" in line:
                self.assertIn("merged", line)
        for old in ("open pull request #545", "if #545 is merged", "If and when it is merged", "is being added", "once #545 is merged", "is not on the main branch yet"):
            self.assertNotIn(old, self.text)

    def test_nothing_says_the_migration_or_live_proof_is_done(self):
        low = self.text.lower()
        for claim in ("migration is complete", "migration is done", "has been migrated", "live proof passed", "live proof is done", "live-proven", "is live"):
            self.assertNotIn(claim, low)

    def test_no_installation_id_or_key_value(self):
        self.assertIsNone(re.search(r"(?i)installation[_ ]id\W{0,4}\d{3,}", self.text))
        self.assertIsNone(re.search(r"(?i)app[_ ]id\W{0,4}\d{3,}", self.text))

    def test_no_token_like_string(self):
        for pattern in CRED_TOKEN_PATTERNS:
            self.assertIsNone(re.search(pattern, self.text), "token-like text matched pattern #%d" % CRED_TOKEN_PATTERNS.index(pattern))

    def test_every_pattern_fires_on_a_planted_sample(self):
        samples = ["ghp_" + "a" * 36, "github_pat_" + "a" * 30, "-----BEGIN RSA PRIVATE KEY-----", "AKIA" + "A" * 16, "xoxb-" + "1" * 12,
                   "eyJ" + "a" * 12 + "." + "b" * 12, "token = " + "a" * 30]
        self.assertEqual(len(samples), len(CRED_TOKEN_PATTERNS))
        for pattern, sample in zip(CRED_TOKEN_PATTERNS, samples):
            self.assertIsNotNone(re.search(pattern, sample), pattern)
