"""Test classes moved out of bin/test-switchboard (text unchanged): cases_51."""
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

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
__file__ = str(BIN / "test-switchboard")   # the moved text finds the repository through the runner's own path
from support.policy_and_doc_tables import CHANGE_KINDS
from support.scenario_roles import FAKE_GH
from support.fake_hubs import FLOOR_CONFIG
from support.fake_hubs import FakeHub
from support.fake_hubs import LEDGER_HEAD
from support.fake_hubs import LEDGER_NEW_HEAD
from test_cases_28 import LedgerBase
from support.herdr_world import daemon_text
from support.scenario_roles import is_floor_view

class TestImpactRejudge(LedgerBase):
    """#451 slice 3: the daemon's hold labels follow the OWNER-HOLD rule; a hold it applied that no longer holds is taken off (only the labels it added);
    the list is posted once for each version of the rule; an unreadable matrix file changes nothing and says so once. A fake gh records every write."""

    def setUp(self):
        super().setUp()
        self.writes, self.view_reads, self.prs = [], [], {}
        self.t = 100000.0
        self.extra_config = dict(FLOOR_CONFIG, plan_gates={"repos": {"acme/app": {"mode": "shadow"}}}, impact_hold={"enabled": True})
        self.configure()
        self.names = sb.label_names(sb.load_config())
        self.cos = mock.patch.object(sb, "_impact_cos", lambda engine: "boss")
        self.cos.start()
        self.addCleanup(self.cos.stop)

    def route(self, argv, **kwargs):
        if argv[0] == FAKE_GH and argv[1:3] == ["pr", "view"]:
            number = int(argv[3])
            if is_floor_view(argv):
                self.view_reads.append(number)   # the floor's own read (the ci recorder and `review record`, which reads the files for a whole-read check #1047, are not counted)
            return subprocess.CompletedProcess(argv, 0, json.dumps(dict(self.pr, **self.prs.get(number, {}))), "")
        if argv[0] == FAKE_GH and "--method" in argv:
            method = argv[argv.index("--method") + 1]
            if method == "GET" and "/issues?state=open" in argv[2]:   # the open list, for the dry run
                items = [{"number": n, "pull_request": {"url": "x"}, "body": "PLAN: acme/app#7", "labels": [dict(l) for l in self.prs.get(n, {}).get("labels", [])],
                          "user": {"login": "shared"}} for n in sorted(self.prs)]
                return subprocess.CompletedProcess(argv, 0, json.dumps(items if "page=1" in argv[2] else []), "")
            if method == "GET":
                return subprocess.CompletedProcess(argv, 0, "{}", "")
            self.writes.append((method, argv[2], json.loads(kwargs["input"]) if kwargs.get("input") else None))
            return subprocess.CompletedProcess(argv, 0, "{}", "")
        return super().route(argv, **kwargs)

    def files(self, number, path, head=LEDGER_HEAD):
        self.prs[number] = {"headRefOid": head, "changedFiles": 1, "files": [{"path": path}]}

    def listed(self, number, labels=(), head=LEDGER_HEAD, draft=False):
        return {"number": number, "head": {"sha": head}, "body": "PLAN: acme/app#7", "draft": draft, "labels": [{"name": l} for l in labels]}

    def seed_applied(self, numbers, merge_label_added=True, head=LEDGER_HEAD, legacy=False, added=None, at=1):
        """impact-hold.json as the daemon wrote it: the labels it added are listed (`added`); `legacy` is the older record with `merge_label_added` only."""
        path = self.world.state / "impact-hold.json"
        names = [self.names["merge-captain"], self.names["hold-impact"]]
        listed = added if added is not None else (names if merge_label_added else [self.names["hold-impact"]])
        record = {"head": head, "merge_label_added": merge_label_added}
        if not legacy:
            record.update(added=listed, at=at)
        path.write_text(json.dumps({"clears": {}, "applied": {"acme/app#%d" % n: dict(record) for n in numbers}}))

    def passes(self, records, advance=0, live=None):
        self.t += advance
        for item in records:   # the pull request's labels as the live read sees them
            self.prs.setdefault(item["number"], {})["labels"] = [dict(l) for l in item["labels"]]
        for number, names in (live or {}).items():   # ... unless somebody changed them since the list was read
            self.prs.setdefault(number, {})["labels"] = [{"name": n} if isinstance(n, str) else n for n in names]   # a non-name entry is a cut read
        if not hasattr(self, "engine"):
            self.hub = FakeHub({"acme/app": records})
            self.engine = self.world.new_engine("daemon")
            self.engine.hub, self.engine.gh_runner = self.hub, self.route
            self.engine.config, self.engine.state_dir = sb.load_config(), self.world.state
        else:
            self.hub.prs["acme/app"] = records
        sb.ci_record_pass(self.engine, self.t)
        sb.impact_would_hold_pass(self.engine, self.t)

    def posts(self, number=None):
        return [w for w in self.writes if w[0] == "POST" and w[1].endswith("/labels") and (number is None or "/issues/%d/" % number in w[1])]

    def removals(self, number=None):
        return [w for w in self.writes if w[0] == "DELETE" and (number is None or "/issues/%d/" % number in w[1])]

    def events(self, name):
        return [e for e in self.world.audit() if e["event"] == name]

    def both(self):
        return [self.names["merge-captain"], self.names["hold-impact"]]

    # -- S1: the labels follow the owner decision

    def test_s1_only_a_pull_request_that_holds_for_the_owner_is_labelled(self):
        self.files(9, "migrations/0002.sql")   # a floor path that is not a top tier path
        self.files(10, "shims/gh")             # a top tier path
        self.passes([self.listed(9), self.listed(10)])
        self.assertEqual([(w[1], w[2]["labels"]) for w in self.posts()], [("repos/acme/app/issues/10/labels", self.both())])

    # -- S2, S3: the release

    def test_s2_a_hold_that_no_longer_applies_comes_off_and_one_that_still_applies_stays(self):
        self.files(9, "migrations/0002.sql")
        self.files(10, "shims/gh")
        self.seed_applied([9, 10])
        self.passes([self.listed(9, self.both()), self.listed(10, self.both())])
        self.assertEqual(sorted(w[1].rsplit("/", 1)[-1] for w in self.removals(9)), sorted(urllib.parse.quote(n, safe="") for n in self.both()))
        self.assertEqual((self.removals(10), self.posts(10)), ([], []), "the one that still holds keeps both labels and gets none again")
        (released,) = self.events("gate.hold_released")
        self.assertEqual((released["subject"], sorted(released["detail"]["removed"])), ("acme/app#9", sorted(self.both())))
        applied = json.loads((self.world.state / "impact-hold.json").read_text())["applied"]
        self.assertEqual(sorted(applied), ["acme/app#10"], "the record of the released one is gone")

    def test_s3_a_label_a_person_added_is_never_removed(self):
        self.files(9, "migrations/0002.sql")
        self.seed_applied([9], merge_label_added=False)   # the merge label was there before the daemon: only the hold label is ours
        self.passes([self.listed(9, self.both())])
        self.assertEqual([w[1].rsplit("/", 1)[-1] for w in self.removals(9)], [urllib.parse.quote(self.names["hold-impact"], safe="")])

    def test_a_pull_request_with_no_record_of_ours_or_a_corrupt_record_loses_nothing(self):
        self.files(9, "migrations/0002.sql")
        self.passes([self.listed(9, self.both())])                       # no record: the labels are a person's
        self.assertEqual(self.removals(), [])
        (self.world.state / "impact-hold.json").write_text("{not json")
        del self.engine
        self.view_reads.clear()
        self.passes([self.listed(9, self.both())])
        self.assertEqual(self.removals(), [], "a state file nobody can read removes nothing")

    def test_a_hold_label_a_person_added_first_is_not_removed_when_the_record_lists_only_the_merge_label(self):
        self.files(9, "migrations/0002.sql")
        self.seed_applied([9], added=[self.names["merge-captain"]])
        self.passes([self.listed(9, self.both())])
        self.assertEqual([w[1].rsplit("/", 1)[-1] for w in self.removals(9)], [urllib.parse.quote(self.names["merge-captain"], safe="")])

    def test_a_record_written_before_the_list_existed_is_read_as_both_labels_ours(self):
        self.files(9, "migrations/0002.sql")
        self.seed_applied([9], legacy=True)
        self.passes([self.listed(9, self.both())])
        self.assertEqual(len(self.removals(9)), 2)

    def test_after_the_owners_clear_a_record_of_ours_releases_nothing(self):
        self.files(9, "migrations/0002.sql")
        (self.world.state / "impact-hold.json").write_text(json.dumps({
            "clears": {"acme/app#9": {"head": LEDGER_HEAD, "reason": "a false hold", "by": "own", "at": 50}},
            "applied": {"acme/app#9": {"head": LEDGER_HEAD, "merge_label_added": True, "added": self.both(), "at": 10}}}))
        self.passes([self.listed(9, self.both())])   # a person put the labels back after the clear: they are not ours
        self.assertEqual(self.removals(), [])

    def test_the_live_labels_decide_not_the_listed_copy(self):
        self.files(9, "migrations/0002.sql")
        self.seed_applied([9])
        live = {"labels": [{"name": self.names["merge-captain"]}], "headRefOid": LEDGER_HEAD, "files": [{"path": "migrations/0002.sql"}], "changedFiles": 1}
        with mock.patch.object(sb, "read_pr_json", lambda engine, repo, number, extra="": dict(live)):   # the hold label was already taken off by somebody
            self.passes([self.listed(9, self.both())])
        self.assertEqual([w[1].rsplit("/", 1)[-1] for w in self.removals(9)], [urllib.parse.quote(self.names["merge-captain"], safe="")])

    def test_an_independent_hold_that_arrives_before_the_release_keeps_the_hold(self):
        self.files(9, "migrations/0002.sql")
        self.seed_applied([9])
        code, out, err = self.run_as("coder", "review", "record", "acme/app#9", "--reviewer", "impact", "--verdict", "approve", "--impact-action", "hold", "--impact-class", "credentials")
        self.assertEqual(code, 0, err)
        self.passes([self.listed(9, self.both())])
        self.assertEqual(self.removals(), [])

    def test_a_re_apply_adds_to_what_an_earlier_apply_recorded(self):
        self.files(10, "shims/gh")
        self.seed_applied([10], added=[self.names["hold-impact"]])
        self.passes([self.listed(10, [self.names["hold-impact"]])])   # the merge label is missing: the daemon adds only that one
        recorded = json.loads((self.world.state / "impact-hold.json").read_text())["applied"]["acme/app#10"]
        self.assertEqual(sorted(recorded["added"]), sorted(self.both()))

    def test_a_failed_write_backs_off_and_is_tried_again_after_the_wait(self):
        self.files(9, "docs/a.md")
        self.passes([self.listed(9)])
        code, out, err = self.run_as("coder", "review", "record", "acme/app#9", "--reviewer", "impact", "--verdict", "approve", "--impact-action", "hold", "--impact-class", "credentials")
        self.assertEqual(code, 0, err)
        calls = []
        boom = lambda *a, **k: calls.append(1) or (_ for _ in ()).throw(RuntimeError("gh is down"))
        with mock.patch.object(sb, "apply_impact_hold", boom):
            self.passes([self.listed(9)], advance=10)
            self.passes([self.listed(9)], advance=10)
            self.assertEqual(len(calls), 1, "inside the wait: not tried again")
            self.passes([self.listed(9)], advance=sb.IMPACT_RETRY_SECONDS + 10)
        self.assertEqual(len(calls), 2, "after the wait: tried again")

    def test_a_release_spends_its_removals_and_its_read_from_the_pass_budget(self):
        self.extra_config = dict(self.extra_config, impact_hold={"enabled": True, "calls_per_pass": 3})
        self.configure()
        self.files(9, "migrations/0002.sql")
        self.files(10, "migrations/0003.sql")
        self.seed_applied([9, 10])
        records = [self.listed(9, self.both()), self.listed(10, self.both())]
        self.passes(records)
        self.assertEqual(self.view_reads, [9], "1 read + 3 for the release (2 removals and its read) used the budget: the second waits")
        self.passes(records, advance=400)
        self.assertEqual(self.view_reads, [9, 10])

    def test_a_release_decided_a_moment_ago_does_not_outlive_a_hold_that_arrived_since(self):
        self.files(9, "migrations/0002.sql")
        self.seed_applied([9])
        engine = self.world.new_engine("daemon")
        engine.gh_runner, engine.config, engine.state_dir = self.route, sb.load_config(), self.world.state
        report = sb.pr_floor_report(engine, "acme/app", 9)
        self.assertEqual(report["owner_decision"], "second-review")
        code, out, err = self.run_as("coder", "review", "record", "acme/app#9", "--reviewer", "impact", "--verdict", "approve", "--impact-action", "hold", "--impact-class", "credentials")
        self.assertEqual(code, 0, err)
        self.assertEqual(sb.release_impact_hold(engine, "acme/app", 9, report, {"labels": [{"name": n} for n in self.both()]}), 0)
        self.assertEqual(self.removals(), [])

    def released_engine(self):
        self.files(9, "migrations/0002.sql")
        self.seed_applied([9])
        engine = self.world.new_engine("daemon")
        engine.gh_runner, engine.config, engine.state_dir = self.route, sb.load_config(), self.world.state
        return engine, sb.pr_floor_report(engine, "acme/app", 9)

    def test_a_push_since_the_decision_releases_nothing_and_the_same_head_does(self):
        engine, report = self.released_engine()
        self.prs[9]["labels"] = [{"name": n} for n in self.both()]   # the live labels
        self.prs[9]["headRefOid"] = LEDGER_NEW_HEAD          # a push since the decision (no independent hold is recorded)
        self.assertEqual((sb.release_impact_hold(engine, "acme/app", 9, report, {"labels": []}), self.removals()), (0, []))
        self.prs[9]["headRefOid"] = LEDGER_HEAD              # the control: the same call at the judged head removes the labels
        self.assertEqual(sb.release_impact_hold(engine, "acme/app", 9, report, {"labels": []}), 2)
        self.assertEqual(len(self.removals(9)), 2)

    def test_a_live_read_that_fails_inside_the_release_removes_nothing(self):
        engine, report = self.released_engine()
        with mock.patch.object(sb, "read_pr_json", side_effect=sb.NoticeError("gh is down")):
            with self.assertRaises(sb.NoticeError):
                sb.release_impact_hold(engine, "acme/app", 9, report, {"labels": []})
        self.assertEqual(self.removals(), [])
        self.assertIn("acme/app#9", json.loads((self.world.state / "impact-hold.json").read_text())["applied"], "the record stays: the release is tried again")

    def test_the_record_of_ours_is_read_strictly(self):
        names = self.names
        hold, merge = names["hold-impact"], names["merge-captain"]
        state = lambda **applied: {"clears": {}, "applied": {"p": applied}}
        self.assertEqual(sb._labels_ours(names, state(added=["x", hold, "bug"], at=1, head="h"), "p"), [hold], "only the two labels of ours are ever named")
        self.assertEqual(sb._labels_ours(names, state(added="oops", merge_label_added=True), "p"), [hold, merge], "a corrupt list falls back to the older form")
        self.assertEqual(sb._labels_ours(names, state(added="oops"), "p"), [hold])
        self.assertEqual(sb._labels_ours(names, {"clears": {}, "applied": {"p": "x"}}, "p"), [])
        late = {"clears": {"p": {"at": "soon"}}, "applied": {"p": {"added": [hold], "at": 1}}}
        self.assertEqual(sb._labels_ours(names, late, "p"), [], "a clear whose time cannot be read counts as after the record")

    def test_a_label_a_person_added_after_the_list_was_read_is_adopted_because_the_rule_holds_the_pull_request(self):   # #891: this was "never claimed" before adoption
        self.files(10, "shims/gh")
        self.passes([self.listed(10)], live={10: [self.names["merge-captain"]]})   # the list said no labels; by the write the person's merge label is there
        self.assertEqual([w[2]["labels"] for w in self.posts(10)], [[self.names["hold-impact"]]], "only the missing label is added")
        recorded = json.loads((self.world.state / "impact-hold.json").read_text())["applied"]["acme/app#10"]
        self.assertEqual((recorded["added"], recorded["merge_label_added"]), (sorted(self.both()), True), "the person's label is adopted: the rule holds this head")
        self.assertEqual([e["detail"]["label"] for e in self.events("gate.label_adopted")], [self.names["merge-captain"]])
        self.files(10, "docs/a.md")   # the pull request stops holding: the release takes off the daemon's labels, adopted ones included
        self.writes.clear()
        with mock.patch.object(sb.impact_floor, "rule_fingerprint", lambda: "version-two"):
            self.passes([self.listed(10, [self.names["hold-impact"], self.names["merge-captain"]])], advance=400,
                        live={10: [self.names["hold-impact"], self.names["merge-captain"]]})
        self.assertEqual(sorted(w[1].rsplit("/", 1)[-1] for w in self.removals(10)), sorted(urllib.parse.quote(n, safe="") for n in self.both()))

    def test_the_dry_run_and_the_daemon_make_the_same_decisions_over_the_same_pull_requests(self):
        names = self.names
        self.files(9, "migrations/0002.sql")        # no longer holds, labels are ours: released
        self.files(10, "shims/gh")                  # holds, no labels: both added
        self.files(11, "shims/gh")                  # holds, already labelled: nothing
        self.files(12, "migrations/0004.sql")       # a person's merge label, no record of ours: nothing
        self.files(13, "shims/gh")                  # holds but the owner cleared this head: nothing
        self.files(14, "shims/gh")                  # holds but it is a draft: the daemon never judges a draft, so neither does the dry run
        self.prs[14]["isDraft"] = True
        self.prs[9]["labels"] = [{"name": n} for n in self.both()]
        self.prs[11]["labels"] = [{"name": n} for n in self.both()]
        self.prs[12]["labels"] = [{"name": names["merge-captain"]}]
        self.prs[13]["labels"] = []
        path = self.world.state / "impact-hold.json"
        path.write_text(json.dumps({"clears": {"acme/app#13": {"head": LEDGER_HEAD, "reason": "x", "by": "own", "at": 5}},
                                    "applied": {"acme/app#9": {"head": LEDGER_HEAD, "merge_label_added": True, "added": self.both(), "at": 1},
                                                "acme/app#11": {"head": LEDGER_HEAD, "merge_label_added": True, "added": self.both(), "at": 1}}}))
        code, out, err = self.run_as("coder", "impact", "hold", "--dry-run", "--repo", "acme/app")
        self.assertEqual(code, 0, err)
        planned_add, planned_remove = {}, {}
        for line in out.splitlines():
            found = re.match(r"acme/app#(\d+)  would (add|remove) (.+?)(?: \(| {2}|$)", line)
            if found and found.group(2) == "add":
                planned_add[int(found.group(1))] = sorted(x.strip() for x in found.group(3).split(","))
            elif found:
                planned_remove[int(found.group(1))] = sorted(x.strip() for x in found.group(3).split(","))
        self.assertEqual(self.writes, [], "a dry run writes nothing")
        self.passes([self.listed(n, [l["name"] for l in self.prs[n].get("labels", [])], draft=n == 14) for n in (9, 10, 11, 12, 13, 14)])
        done_add = {int(re.search(r"/issues/(\d+)/", w[1]).group(1)): sorted(w[2]["labels"]) for w in self.posts()}
        done_remove = {}
        for w in self.removals():
            done_remove.setdefault(int(re.search(r"/issues/(\d+)/", w[1]).group(1)), []).append(urllib.parse.unquote(w[1].rsplit("/", 1)[-1]))
        done_remove = {k: sorted(v) for k, v in done_remove.items()}
        self.assertEqual((planned_add, planned_remove), (done_add, done_remove), "the dry run says exactly what the daemon did")
        self.assertEqual(sorted(done_add), [10])
        self.assertEqual(sorted(done_remove), [9])
        self.assertIn("1 PR(s) would have a hold released", out)

    def test_a_clear_carried_over_a_pure_merge_of_main_is_cleared_for_the_dry_run_and_the_daemon_alike(self):
        self.extra_config = dict(self.extra_config, impact_hold={"enabled": True, "carry_clear": True})
        self.configure()
        self.files(10, "shims/gh")
        (self.world.state / "impact-hold.json").write_text(json.dumps({
            "clears": {"acme/app#10": {"head": LEDGER_NEW_HEAD, "reason": "x", "by": "own", "at": 5}},
            "carried": {"acme/app#10": {"head": LEDGER_HEAD, "from": LEDGER_NEW_HEAD, "fingerprint": "f", "at": 6}}, "applied": {}}))
        code, out, err = self.run_as("coder", "impact", "hold", "--dry-run", "--repo", "acme/app")
        self.assertEqual(code, 0, err)
        self.assertIn("acme/app#10  cleared by the owner for this head: no label", out)
        self.passes([self.listed(10)])
        self.assertEqual(self.posts(10), [], "the daemon does not label a carried clear either")

    def revoke(self, number):
        code, out, err = self.run_as(None, "impact", "clear", "acme/app#%d" % number, "--revoke", "--reason", "taking the clear back: it was a mistake")
        self.assertEqual(code, 0, err)

    def seed_clear(self, number, clear_at, applied_at=10, legacy=False, applied=True):
        record = {"head": LEDGER_HEAD, "merge_label_added": True}
        if not legacy:
            record.update(added=self.both(), at=applied_at)
        (self.world.state / "impact-hold.json").write_text(json.dumps({
            "clears": {"acme/app#%d" % number: {"head": LEDGER_HEAD, "reason": "x", "by": "own", "at": clear_at}},
            "applied": {"acme/app#%d" % number: record} if applied else {}}))

    def test_a_revoked_clear_leaves_no_stale_record_that_a_release_could_read_as_ours(self):
        self.files(9, "migrations/0002.sql")          # the rule does not hold it: a release pass would run
        self.seed_clear(9, clear_at=50)                # the daemon's record (at 10) is older than the clear (at 50)
        self.revoke(9)
        state = json.loads((self.world.state / "impact-hold.json").read_text())
        self.assertEqual((state["clears"], state["applied"]), ({}, {}), "the stale record went with the revoke, in the same write")
        self.passes([self.listed(9, [self.names["hold-impact"]])])   # a person put the hold label on after the revoke
        self.assertEqual(self.removals(), [], "a person's label is never stripped on the strength of an old record")

    def test_a_legacy_record_and_a_revoke_release_nothing(self):
        self.files(9, "migrations/0002.sql")
        self.seed_clear(9, clear_at=50, legacy=True)
        self.revoke(9)
        self.passes([self.listed(9, self.both())])
        self.assertEqual(self.removals(), [])

    def test_after_a_revoke_the_daemons_own_new_record_releases_only_its_labels(self):
        self.files(9, "shims/gh")                      # holds again after the revoke
        self.seed_clear(9, clear_at=50)
        self.revoke(9)
        self.passes([self.listed(9)])                  # the daemon re-applies: a new record
        self.assertEqual(len(self.posts(9)), 1)
        recorded = json.loads((self.world.state / "impact-hold.json").read_text())["applied"]["acme/app#9"]
        self.assertEqual(sorted(recorded["added"]), sorted(self.both()))
        self.files(9, "docs/a.md")                     # and later it stops holding
        self.writes.clear()
        with mock.patch.object(sb.impact_floor, "rule_fingerprint", lambda: "version-two"):
            self.passes([self.listed(9, self.both() + ["bug"])], advance=400)
        self.assertEqual(sorted(urllib.parse.unquote(w[1].rsplit("/", 1)[-1]) for w in self.removals(9)), sorted(self.both()), "only the daemon's labels, not the person's `bug`")

    def test_the_record_is_consumed_by_a_new_clear_and_kept_when_it_is_newer_than_the_clear(self):
        state = {"clears": {}, "applied": {"p": {"added": ["x"], "at": 10, "head": "h"}}}
        sb._consume_record(state, "p", {"at": 5})
        self.assertIn("p", state["applied"], "applied after the clear: the daemon's")
        sb._consume_record(state, "p", {"at": 10})
        self.assertNotIn("p", state["applied"], "not newer than the clear: consumed")
        state["applied"]["p"] = {"added": ["x"], "at": 99}
        sb._consume_record(state, "p")
        self.assertNotIn("p", state["applied"], "a new clear always consumes it")
        sb._consume_record(state, "gone")

    # -- S4: when it judges again

    def test_s4_a_pull_request_is_judged_again_only_when_its_head_the_rule_or_its_record_changes(self):
        self.files(9, "migrations/0002.sql")
        self.passes([self.listed(9)])
        self.passes([self.listed(9)], advance=400)
        self.assertEqual(self.view_reads, [9], "unchanged: one read")
        with mock.patch.object(sb.impact_floor, "rule_fingerprint", lambda: "another-rule"):
            self.passes([self.listed(9)], advance=400)
        self.assertEqual(self.view_reads, [9, 9], "the rule changed: judged again")

    # -- S5: the posted list

    def test_s5_the_list_is_posted_once_for_a_version_of_the_rule(self):
        self.files(9, "migrations/0002.sql")
        self.files(10, "shims/gh")
        self.files(11, "plugins/fleet-hooks/a.js")
        self.seed_applied([9, 10, 11])
        records = [self.listed(n, self.both()) for n in (9, 10, 11)]
        self.passes(records)
        self.passes(records, advance=400)
        (line,) = self.events("impact.rejudged")
        self.assertEqual((line["detail"]["held"], line["detail"]["released"]), (["acme/app#10", "acme/app#11"], ["acme/app#9"]))
        notes = [r for r in sb.read_reminders(self.world.state) if r["to"] == "boss"]
        self.assertEqual(len(notes), 1)
        self.assertEqual([n for n in ("acme/app#9", "acme/app#10", "acme/app#11") if n in notes[0]["text"]], ["acme/app#9", "acme/app#10", "acme/app#11"])
        with mock.patch.object(sb.impact_floor, "rule_fingerprint", lambda: "version-two"):
            self.passes(records, advance=400)
        self.assertEqual(len(self.events("impact.rejudged")), 2, "a new version of the rule is posted again")

    # -- S6, S6b: an unreadable matrix file

    def test_s6_an_unreadable_matrix_changes_nothing_and_says_so_once_for_the_episode(self):
        self.files(9, "migrations/0002.sql")
        self.files(10, "shims/gh")
        self.seed_applied([9])
        broken = mock.patch.object(sb.impact_floor, "rule_fingerprint", side_effect=sb.impact_floor.MatrixError("the impact matrix file cannot be read (OSError: gone)"))
        wakes = lambda: [r for r in sb.read_reminders(self.world.state) if r["to"] == "boss" and "cannot be read" in r["text"]]
        with broken:
            for _ in range(3):
                self.passes([self.listed(9, self.both()), self.listed(10)], advance=400)
        self.assertEqual((self.writes, len(self.events("impact.error")), len(wakes())), ([], 1, 1))
        self.passes([self.listed(9, self.both()), self.listed(10)], advance=400)   # readable again
        self.assertEqual(len(self.events("impact.recovered")), 1)
        self.writes.clear()
        with broken:
            self.passes([self.listed(9, self.both()), self.listed(10)], advance=400)
        self.assertEqual((len(self.events("impact.error")), len(wakes())), (2, 2), "a new episode: said again")

    def test_s6b_an_unreadable_matrix_removes_no_label_that_the_rule_would_release(self):
        self.files(9, "migrations/0002.sql")
        self.seed_applied([9])
        with mock.patch.object(sb.impact_floor, "rule_fingerprint", side_effect=sb.impact_floor.MatrixError("gone")):
            self.passes([self.listed(9, self.both())])
        self.assertEqual(self.removals(), [])

    def test_a_floor_that_cannot_be_read_in_the_loop_is_the_same_episode(self):
        self.files(9, "migrations/0002.sql")
        with mock.patch.object(sb.impact_floor, "floor_for", side_effect=sb.impact_floor.MatrixError("gone")):
            self.passes([self.listed(9)])
            self.passes([self.listed(9)], advance=400)
        self.assertEqual((self.writes, len(self.events("impact.error"))), ([], 1))

    # -- S7: the class of an independent hold record

    def test_s7_an_independent_hold_labels_only_when_its_class_is_top_tier_or_missing(self):
        for number in (9, 10, 11):
            self.files(number, "docs/a.md")
        self.passes([self.listed(n) for n in (9, 10, 11)])
        self.assertEqual(self.posts(), [])
        reads = len(self.view_reads)
        for number, more in ((9, ("--impact-class", "performance")), (10, ("--impact-class", "credentials")), (11, None)):
            if more is None:   # a record already in the ledger without a class
                sb.plan_ledger.append_entry(self.world.state, {"kind": "review_record", "pr": "acme/app#%d" % number, "head": LEDGER_HEAD, "reviewer": "impact", "verdict": "approve",
                                                               "blocks": 0, "notes": 0, "by": "rev", "impact_action": "hold", "summary": "x"}, 1)
                continue
            code, out, err = self.run_as("coder", "review", "record", "acme/app#%d" % number, "--reviewer", "impact", "--verdict", "approve", "--impact-action", "hold", *more)
            self.assertEqual(code, 0, err)
        self.passes([self.listed(n) for n in (9, 10, 11)], advance=400)
        self.assertEqual(sorted(w[1] for w in self.posts()), ["repos/acme/app/issues/10/labels", "repos/acme/app/issues/11/labels"])
        self.assertEqual(len(self.view_reads), reads, "the record needed no new read")

    # -- S8: the owner's clear

    def test_s8_the_owners_clear_is_for_its_head_only_and_the_rule_does_not_override_it(self):
        self.files(10, "shims/gh")
        (self.world.state / "impact-hold.json").write_text(json.dumps({"clears": {"acme/app#10": {"head": LEDGER_HEAD, "reason": "a false hold", "by": "own", "at": 1}}, "applied": {}}))
        self.passes([self.listed(10)])
        self.assertEqual(self.posts(10), [], "cleared at this head: not labelled again")
        self.files(10, "shims/gh", head=LEDGER_NEW_HEAD)
        self.passes([self.listed(10, head=LEDGER_NEW_HEAD)], advance=400)
        self.assertEqual(len(self.posts(10)), 1, "a new head is held again")

    # -- #891: a hold label put on by hand is the daemon's own once the rule holds the pull request at its head

    ADOPT_HEAD_OTHER = "c" * 40
    ADOPT_ORDER = {"number": 5, "text": "the owner's standing order"}

    def adopt_labels(self):
        """Every hold label the daemon can add or clear, DERIVED from the code: the captain marker and each `hold-*` class (the key sets the clear and the label pass use)."""
        keys = ("merge-captain",) + tuple(sb.CAPTAIN_HOLD_LABELS)
        return [(key, self.names[key]) for key in keys]

    def adopt_state(self, **parts):
        state = {"clears": {}, "applied": {}}
        state.update(parts)
        (self.world.state / "impact-hold.json").write_text(json.dumps(state))

    def fresh_pass(self, records, live=None):
        """One more pass of the REAL daemon that re-judges every pull request (the rule's fingerprint is new, so the pass's own memory of a judged head does not skip it)."""
        self.fresh = getattr(self, "fresh", 0) + 1
        with mock.patch.object(sb.impact_floor, "rule_fingerprint", lambda k=self.fresh: "fresh-%d" % k):
            self.passes(records, advance=400, live=live)

    def adopted(self, number=10):
        return [e["detail"] for e in self.events("gate.label_adopted") if e["subject"] == "acme/app#%d" % number]

    def recorded(self, number=10):
        return sb.read_impact_state(self.world.state)[0]["applied"].get("acme/app#%d" % number)

    def rated_here(self, number=10, head=LEDGER_HEAD):
        sb.plan_ledger.append_entry(self.world.state, {"kind": "review_record", "pr": "acme/app#%d" % number, "head": head, "reviewer": "impact", "verdict": "approve",
                                                       "blocks": 0, "notes": 0, "by": "rev", "by_role": "reviewer", "impact_action": "second-review", "summary": "x"}, 1)

    def run_adopt_case(self, label, case):
        """One (label, case) cell of the table: drive the REAL pass (or the real re-hold function) and return nothing; the assertions are in the cell."""
        n = 10
        captain, impact = self.names["merge-captain"], self.names["hold-impact"]
        wanted_by_floor = label in (captain, impact)
        if case in ("hand_floor_holds", "daemon_present", "absent", "cleared_this_head", "cleared_other_head_floor_holds"):
            self.files(n, "shims/gh")
        else:
            self.files(n, "docs/a.md")
        on_pr = [] if case == "absent" else [label]
        if case == "daemon_present":
            self.adopt_state(applied={"acme/app#%d" % n: {"head": LEDGER_HEAD, "merge_label_added": label == captain, "added": [label], "at": 5}})
        elif case == "cleared_this_head":
            self.adopt_state(clears={"acme/app#%d" % n: {"head": LEDGER_HEAD, "reason": "x", "by": "own", "at": 1, "removed": [label]}})
        elif case in ("cleared_other_head_floor_holds", "hand_rehold_wants_it", "cleared_other_head_rated_here"):
            self.adopt_state(clears={"acme/app#%d" % n: {"head": self.ADOPT_HEAD_OTHER, "reason": "x", "by": "own", "at": 1, "removed": [label]}})
        if case == "cleared_other_head_rated_here":
            self.rated_here(n)
        if case == "hand_rehold_wants_it":
            self.passes([])   # the engine
            self.prs[n]["labels"] = [{"name": l} for l in on_pr]
            report = sb.pr_floor_report(self.engine, "acme/app", n)
            self.assertTrue(sb._impact_rehold_now(self.engine, "acme/app", n, "acme/app#%d" % n, report, {"labels": []}), "the re-hold path holds it again")
        else:
            self.passes([self.listed(n, on_pr)], live={n: on_pr})
        return wanted_by_floor

    def assert_adopt_cell(self, label, case):
        wanted_by_floor = self.run_adopt_case(label, case)
        got, record = self.adopted(), self.recorded()
        if case in ("hand_floor_holds", "cleared_other_head_floor_holds"):
            expected = [label] if wanted_by_floor else []   # `hold-owner` is not a label the rule writes: never adopted
        elif case == "hand_rehold_wants_it":
            expected = [] if label == self.names[sb.OWNER_HOLD_KEY] else [label]   # the owner's own hold is never the daemon's, a re-hold does not restore it
        else:
            expected = []
        self.assertEqual([d["label"] for d in got], expected, "%s / %s" % (label, case))
        self.assertTrue(all(d["head"] == (LEDGER_HEAD) for d in got))
        if expected:
            self.assertIn(label, record["added"], "an adopted label is in the record a daemon-added label is kept in")
            self.assertEqual(record["merge_label_added"], self.names["merge-captain"] in record["added"])
            rehold = case == "hand_rehold_wants_it"   # (#815) the record carries `rehold: True` ONLY when the pass was a re-hold (the sweep reads it); an adoption of any other case does not
            self.assertEqual(sorted(record), ["added", "at", "head", "merge_label_added"] + (["rehold"] if rehold else []), "the record keeps its shape")
            self.assertEqual(record.get("rehold"), True if rehold else None, "the re-hold mark is written for a re-hold and for nothing else")
        elif case in ("not_holds_by_hand", "cleared_this_head", "cleared_other_head_rated_here"):
            self.assertIsNone(record if case != "cleared_this_head" else None, "nothing was written")
        if case in ("hand_floor_holds", "cleared_other_head_floor_holds") and not wanted_by_floor:
            self.assertNotIn(label, [l for w in self.posts(10) for l in w[2]["labels"]], "a class the rule does not write is never written by it")

    def test_a_pull_request_that_moved_since_it_was_judged_gets_nothing_adopted_added_or_restored(self):   # #891 M1: every write below the fresh read is for the judged head only
        n = 10
        self.files(n, "shims/gh")
        self.passes([])
        report = sb.pr_floor_report(self.engine, "acme/app", n)   # judged at LEDGER_HEAD: the rule holds it
        self.assertEqual(report["head"], LEDGER_HEAD)
        cases = {"adopt": (self.both(), None), "add": ([], None), "restore": ([self.names["hold-credential"]], "re-hold")}
        for name, (labels, rehold) in cases.items():
            self.prs[n] = {"headRefOid": LEDGER_NEW_HEAD, "changedFiles": 1, "files": [{"path": "docs/a.md"}], "labels": [{"name": l} for l in labels]}   # moved: the rule no longer holds it
            self.adopt_state(clears={"acme/app#10": {"head": self.ADOPT_HEAD_OTHER, "reason": "x", "by": "own", "at": 1, "removed": [self.names["hold-credential"]]}} if rehold else {})
            self.writes.clear()
            spent = sb.apply_impact_hold(self.engine, "acme/app", n, dict(report, reasons=["x"], **({"rehold": "held again"} if rehold else {})), {})
            self.assertEqual((spent, self.writes, self.recorded(n), self.adopted(n)), (0, [], None, []), name)

    def test_every_consumer_of_the_hold_label_family_is_listed_with_what_it_does_with_the_owners_own_hold(self):   # #891 M2: derived from the code
        import glob
        refs = ("CAPTAIN_HOLD_LABELS", "OWNER_HOLD_KEY", "OTHER_HOLD_KEYS")
        found, uses_owner = {}, {}
        for path in sorted(glob.glob(str(Path(sb.KIT_ROOT) / "bin" / "*.py")) + [str(Path(sb.KIT_ROOT) / "bin" / "fleet-switchboard")]):
            tree = ast.parse(daemon_text(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef):
                    inside = list(ast.walk(node))
                    names_in = {x.id for x in inside if isinstance(x, ast.Name)} | {x.attr for x in inside if isinstance(x, ast.Attribute)}
                    if names_in & {"CAPTAIN_HOLD_LABELS", "OWNER_HOLD_KEY"} or any(isinstance(x, ast.Constant) and x.value == "hold-" for x in inside):
                        found[node.name] = Path(path).name
                        uses_owner[node.name] = "OWNER_HOLD_KEY" in names_in
        # name: does its code name the owner's hold key (an exclusion or a refusal)? and the reason
        table = {"fleet_labels": (True, "a remover: the merged cleanup never removes it"),
                 "run_pass": (True, "the merged cleanup audits that it merged against it"),
                 "_labels_ours": (True, "the record never lists it as ours"),
                 "_apply_impact_hold_locked": (True, "the rule never writes, restores or adopts it"),
                 "authors_hold_labels": (False, "the owner's plain clear lifts every fleet hold label, it included"),
                 "impact_clear_core": (True, "the delegated clear refuses it; the plain clear lifts it"),
                 "captain_escalation_leaves": (False, "a reader: a pull request carrying it is still held"),
                 "pr_hold_reasons": (False, "a reader: it is a hold reason"),
                 "label_hold_entries": (False, "a reader: it is a decision row"),
                 "sweep_read_repo": (False, "a reader: it is a held pull request"),
                 "sweep_verify": (False, "a reader: a closed unmerged pull request that carries it is still a finding")}
        self.assertEqual(set(found), set(table), "a new consumer of the hold label family must be added to this table with a decision about hold-owner")
        self.assertEqual({k: uses_owner[k] for k in table}, {k: v[0] for k, v in table.items()}, "a remover or an actor names the owner's key; a reader never filters it out")
        self.assertEqual(sb.pr_hold_reasons([{"name": self.names["hold-owner"]}]), ["owner"])
        self.assertIn(self.names["hold-owner"], sb.authors_hold_labels(self.names, {"labels": [self.names["hold-owner"]]}, []))

    ADOPT_CASES = ("hand_floor_holds", "hand_rehold_wants_it", "daemon_present", "absent", "not_holds_by_hand", "cleared_this_head",
                   "cleared_other_head_rated_here", "cleared_other_head_floor_holds")

    def test_the_adoption_table_is_the_labels_the_code_names_by_the_cases_and_every_cell_has_its_test(self):
        labels = [name for _, name in self.adopt_labels()]
        self.assertIn(self.names["hold-owner"], labels, "hold-owner is a member (no count is pinned: a later class is a new row by derivation)")
        from_specs = {self.names[key] for key, _, _ in sb.LABEL_SPECS if key.startswith("hold-")}
        self.assertEqual({n for k, n in self.adopt_labels() if k != "merge-captain"}, from_specs, "the label bootstrap creates exactly the hold classes the table names")
        cc = sb.load_module("chat_clear")
        self.assertEqual(set(cc.HOLD_KEYS + cc.OTHER_HOLD_KEYS), {k for k, _ in self.adopt_labels() if k != "merge-captain"}, "the chat clear names every hold class, offered or not")
        self.assertFalse(cc.is_offerable(self.names, [self.names["hold-impact"], self.names["hold-owner"]]), "a chat clear never offers the owner's own hold")
        self.assertEqual(sorted(labels), sorted(sb.authors_hold_labels(self.names, {"labels": list(self.names.values())}, [])),
                         "the table's labels are the labels the clear classes as the fleet's own holds (one derivation)")
        made = {name[len("test_adoption_cell_"):] for name in dir(type(self)) if name.startswith("test_adoption_cell_")}
        want = {"%s__%s" % (key.replace("-", "_"), case) for key, _ in self.adopt_labels() for case in self.ADOPT_CASES}
        self.assertEqual(made, want, "one test per label and case: a new class or case without one fails here")

    def test_a_hand_label_adopted_is_recorded_audited_once_and_the_delegated_clear_lifts_it(self):
        n = 10
        self.files(n, "shims/gh")
        self.passes([self.listed(n, self.both())], live={n: self.both()})
        self.assertEqual(sorted(d["label"] for d in self.adopted()), sorted(self.both()))
        self.assertEqual(self.posts(n), [], "nothing was written to GitHub: the labels were there")
        self.assertEqual((self.recorded()["added"], self.recorded()["merge_label_added"]), (sorted(self.both()), True))
        lines = sb.impact_clear_core(self.engine, self.route, "acme/app", n, "boss", "a judged false hold", head=LEDGER_HEAD, via="order:5", under_order=self.ADOPT_ORDER)
        self.assertTrue(lines[0].startswith("cleared the impact hold"), lines)
        self.assertEqual(sorted(w[1].rsplit("/", 1)[-1] for w in self.removals(n)), sorted(urllib.parse.quote(l, safe="") for l in self.both()))

    def test_the_owners_own_hold_is_refused_by_the_delegated_clear_whatever_the_score_with_its_own_reason_and_lifted_by_the_owners_plain_clear(self):
        n, owner = 10, self.names["hold-owner"]
        self.files(n, "shims/gh")
        everything = self.both() + [owner]
        self.passes([self.listed(n, everything)], live={n: everything})
        self.assertEqual(sorted(d["label"] for d in self.adopted()), sorted(self.both()), "adopted: the rule's labels, never the owner's own hold")
        self.assertNotIn(owner, self.recorded()["added"])
        for order in (dict(self.ADOPT_ORDER), dict(self.ADOPT_ORDER, threshold="High", score="Low")):
            with self.assertRaises(sb.NoticeError) as raised:
                sb.impact_clear_core(self.engine, self.route, "acme/app", n, "boss", "r", head=LEDGER_HEAD, via="order:5", under_order=order)
            self.assertIn("owner's own hold", str(raised.exception))
        self.assertEqual((self.removals(n), self.events("gate.hold_cleared")), ([], []))
        refused = [e for e in self.events("gate.hold_clear_refused")]
        self.assertEqual([(e["detail"]["owner_hold"], "owner's own hold" in e["detail"]["why"]) for e in refused], [(True, True)] * 2, "its own audited reason")
        sb.impact_clear_core(self.engine, self.route, "acme/app", n, "owner", "r", head=LEDGER_HEAD)   # the owner's PLAIN clear
        self.assertIn(urllib.parse.quote(owner, safe=""), [w[1].rsplit("/", 1)[-1] for w in self.removals(n)])

    def test_a_re_hold_never_puts_the_owners_own_hold_back_and_a_record_that_lists_it_does_not_make_it_ours(self):
        n, owner = 10, self.names["hold-owner"]
        self.files(n, "docs/a.md")
        self.adopt_state(clears={"acme/app#10": {"head": self.ADOPT_HEAD_OTHER, "reason": "x", "by": "own", "at": 1, "removed": [owner, self.names["hold-impact"]]}})
        self.passes([self.listed(n)], live={n: []})
        self.assertEqual([l for w in self.posts(n) for l in w[2]["labels"] if l == owner], [], "not restored")
        names = self.names
        listed = {"clears": {}, "applied": {"p": {"added": [owner, names["hold-impact"]], "at": 1, "head": "h", "merge_label_added": False}}}
        self.assertEqual(sb._labels_ours(names, listed, "p", wide=True), [names["hold-impact"]])

    def test_without_adoption_the_same_hand_label_is_refused_and_a_label_on_a_pull_request_the_rule_does_not_hold_stays_a_persons(self):
        n = 10
        self.files(n, "docs/a.md")   # the rule does not hold this one
        self.passes([self.listed(n, self.both())], live={n: self.both()})
        self.assertEqual((self.adopted(), self.recorded()), ([], None))
        with self.assertRaises(sb.NoticeError) as raised:
            sb.impact_clear_core(self.engine, self.route, "acme/app", n, "boss", "r", head=LEDGER_HEAD, via="order:5", under_order=self.ADOPT_ORDER)
        self.assertIn("a person's own hold", str(raised.exception))
        self.assertEqual(self.removals(n), [])
        self.assertEqual(self.events("gate.hold_cleared"), [])

    def test_adoption_is_once_across_passes_and_a_restart_and_a_clear_and_a_new_head_treat_it_as_the_daemons_own(self):
        n = 10
        self.files(n, "shims/gh")
        for _ in range(3):
            self.fresh_pass([self.listed(n, self.both())], live={n: self.both()})
        self.assertEqual(len(self.adopted()), 2, "2 labels, each audited once over 3 passes")
        del self.engine   # a restart: the engine is new, the state file is all that is left
        self.fresh_pass([self.listed(n, self.both())], live={n: self.both()})
        self.assertEqual(len(self.adopted()), 2, "a restart adopts and audits nothing more")
        sb.impact_clear_core(self.engine, self.route, "acme/app", n, "boss", "r", head=LEDGER_HEAD, via="order:5", under_order=self.ADOPT_ORDER)
        self.assertIsNone(self.recorded(), "a clear consumes the record exactly as for a daemon label")
        self.files(n, "shims/gh", head=LEDGER_NEW_HEAD)
        self.writes.clear()
        self.fresh_pass([self.listed(n, head=LEDGER_NEW_HEAD)], live={n: []})
        self.assertEqual(sorted(l for w in self.posts(n) for l in w[2]["labels"]), sorted(self.both()), "re-applied at the new head")
        self.assertEqual(self.recorded()["head"], LEDGER_NEW_HEAD)
        self.assertEqual(len(self.adopted()), 2, "re-applied labels are the daemon's, never adopted")

    def test_a_cut_label_read_or_a_state_noted_unreadable_adopts_nothing(self):
        n, captain = 10, self.names["merge-captain"]
        self.files(n, "shims/gh")
        self.passes([self.listed(n)], live={n: []})
        for cut in ([{"name": captain}, {"name": None}], [{"name": captain}, {}], [captain, 7]):
            self.adopt_state()
            self.prs[n]["labels"] = cut
            self.fresh_pass([self.listed(n)], live={n: cut})
            self.assertEqual(self.adopted(), [], repr(cut))
            self.assertNotIn(captain, (self.recorded(n) or {}).get("added", []), repr(cut))
        self.prs[n]["labels"] = [{"name": captain}]
        (self.world.state / "impact-hold.json").write_text("{not json")
        self.fresh_pass([self.listed(n)], live={n: [captain]})
        self.assertEqual(self.adopted(), [], "a state noted unreadable in this pass adopts nothing in it")
        report = sb.pr_floor_report(self.engine, "acme/app", n)
        self.adopt_state()
        self.prs[n]["labels"] = None   # the labels field is not a list at all: the apply raises, as before, and nothing is recorded
        with self.assertRaises(Exception):
            sb.apply_impact_hold(self.engine, "acme/app", n, dict(report, reasons=["x"]), {})
        self.assertEqual(self.adopted(), [])

    def test_a_pull_request_of_a_repository_the_daemon_does_not_watch_is_never_adopted_or_written(self):
        self.files(10, "shims/gh")
        self.passes([])
        other = self.listed(11, self.both())
        self.prs[11] = dict(self.prs.get(10), labels=[{"name": l} for l in self.both()])
        self.hub.prs["acme/other"] = [other]   # listed by the hub, but the repository is under neither plan_gates nor impact_floor
        before = len(self.writes)
        sb.ci_record_pass(self.engine, self.t + 400)
        sb.impact_would_hold_pass(self.engine, self.t + 400)
        self.assertEqual((self.adopted(11), len(self.writes) - before), ([], 0))
        self.assertIsNone(sb.read_impact_state(self.world.state)[0]["applied"].get("acme/other#11"))
        self.assertEqual([e for e in self.events("gate.label_adopted") if e["subject"].startswith("acme/other")], [])

    def test_an_adopting_pass_makes_no_extra_gh_call_and_the_dry_run_names_the_adoption(self):
        n = 10
        self.files(n, "shims/gh")
        self.passes([self.listed(n, self.both())], live={n: self.both()})
        self.assertEqual(self.view_reads, [n], "one floor read, as for any judged pull request")
        code, out, err = self.run_as("coder", "impact", "hold", "--dry-run", "--repo", "acme/app")
        self.assertEqual(code, 0, err)
        self.assertIn("already labelled", out, "after the adoption it is recorded: nothing more to adopt")
        del self.engine
        self.adopt_state()
        before = len(self.adopted())
        code, out, err = self.run_as("coder", "impact", "hold", "--dry-run", "--repo", "acme/app")
        self.assertIn("would adopt", out)
        self.assertEqual(len(self.adopted()), before, "the dry run writes and audits nothing")


def _adoption_cells():
    for _key in ("merge-captain",) + tuple(sb.CAPTAIN_HOLD_LABELS):
        for _case in TestImpactRejudge.ADOPT_CASES:
            def cell(self, _key=_key, _case=_case):
                self.assert_adopt_cell(self.names[_key], _case)
            setattr(TestImpactRejudge, "test_adoption_cell_%s__%s" % (_key.replace("-", "_"), _case), cell)


_adoption_cells()


class TestImpactReleaseEveryPass(TestImpactRejudge):
    """#999: the daemon judges every pull request that carries labels it added at EVERY pass, so a hold the rule no longer makes is released whatever changed
    (the base branch, a record, the matrix, a rating) with the head unchanged. The REAL pass over a fake GitHub that answers only what `gh pr view` answers
    (the fields asked, the files of the current base); one table of change kinds x (the rule still holds / no longer holds); a mutant per row."""

    HEAD = LEDGER_NEW_HEAD
    PRN = "acme/app#9"

    def setUp(self):
        super().setUp()
        self.fingerprint = "m1"
        self.migrations_top = False
        real = sb.impact_floor.load_matrix

        def loaded(path=None):
            matrix = real(path)
            if self.migrations_top:
                matrix["owner_hold"]["top_tier_paths"]["authority"] = list(matrix["owner_hold"]["top_tier_paths"]["authority"]) + ["migrations/**"]
            return matrix
        for patcher in (mock.patch.object(sb.impact_floor, "load_matrix", loaded), mock.patch.object(sb.impact_floor, "rule_fingerprint", lambda: self.fingerprint)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def view(self, path, base="1" * 40, ref=None):
        """The fake world's pull request: the files of its CURRENT base. A retarget is a new base branch (`ref`); a moved tip of the same branch is a new `baseRefOid`."""
        self.prs[9] = {"headRefOid": self.HEAD, "changedFiles": 1, "files": [{"path": path}], "baseRefOid": base, "baseRef": ref or ("main" if base == "1" * 40 else "base-" + base[0]), "labels": self.prs.get(9, {}).get("labels", [])}

    def record(self, **fields):
        entry = {"kind": "review_record", "pr": self.PRN, "head": self.HEAD, "reviewer": "impact", "verdict": "approve", "blocks": 0, "notes": 0, "by": "rev", "summary": "x"}
        sb.plan_ledger.append_entry(self.world.state, dict(entry, **fields), 1)

    list_has_base = True   # a mutant turns it off: the list the pass reads then carries no base, as if the memo key had none

    def listed(self, number, labels=(), head=LEDGER_HEAD, draft=False):
        """The REST list entry, with the base the pull request has NOW (`base.ref`, `base.sha`): the one list the pass already reads. The memo keys on the ref only (#999)."""
        entry = super().listed(number, labels, head=head, draft=draft)
        if self.list_has_base and number in self.prs:
            entry["base"] = {"ref": self.prs[number].get("baseRef", "main"), "sha": self.prs[number].get("baseRefOid")}
        return entry

    def step(self, advance=1000):
        self.passes([self.listed(9, self.live_labels, head=self.HEAD)], advance=advance)

    def held_world(self, kind):
        """A pull request this daemon holds at HEAD: the first pass puts the labels on, the second sees them."""
        self.live_labels = []
        if kind in ("base", "head"):
            self.view("shims/gh")
        elif kind == "record":
            self.view("docs/a.md")
            self.record(impact_action="hold", impact_class="credentials")
        elif kind == "matrix":
            self.migrations_top = True
            self.view("migrations/0002.sql")
        elif kind == "rating":
            self.view("docs/a.md")
            (self.world.state / "impact-hold.json").write_text(json.dumps({"clears": {self.PRN: {"head": LEDGER_HEAD, "reason": "a false hold", "by": "own", "at": 1}}, "applied": {}}))
        else:
            self.view("shims/gh")
        self.step(0)
        self.assertEqual(len(self.posts(9)), 1, "the daemon held it (%s)" % kind)
        self.live_labels = self.both()
        self.step()
        self.writes.clear()

    def change(self, kind, holds):
        if kind == "base":
            self.view("shims/gh" if holds else "docs/a.md", base="2" * 40, ref="release")   # a retarget: another base branch
        elif kind == "record":
            self.record(impact_action="hold", impact_class="authority") if holds else self.record(impact_action="second-review")
        elif kind == "head":
            self.HEAD = "c" * 40   # a push: the new head, on the same base
            self.view("shims/gh" if holds else "docs/a.md")
        elif kind == "matrix":
            self.fingerprint = "m2"
            self.migrations_top = holds
        elif kind == "rating":
            self.record(impact_action="second-review") if not holds else self.record()   # a record with no action rates nothing: the hold stands
        else:
            pass   # "none": the rule's answer and every input are as they were

    def run_row(self, kind, holds, mutant=None):
        mutant = dict(mutant or {})
        self.list_has_base = mutant.pop("list_has_base", True)
        with contextlib.ExitStack() as stack:
            for target, replacement in mutant.items():
                owner, _, name = target.rpartition(".")
                stack.enter_context(mock.patch.object(getattr(sb, owner) if owner else sb, name, replacement))
            self.held_world(kind)
            self.change(kind, holds)
            self.step()
            self.step()   # the pass after: nothing more is written
            return [w for w in self.removals(9)], self.events("gate.hold_released")

    def check_row(self, kind, holds, mutant=None):
        removed, released = self.run_row(kind, holds, mutant)
        if holds:
            self.assertEqual((removed, released, self.posts(9)), ([], [], []), "%s: the rule still holds: kept, no write, no audit line" % kind)
        else:
            self.assertEqual(sorted(w[1].rsplit("/", 1)[-1] for w in removed), sorted(urllib.parse.quote(n, safe="") for n in self.both()), "%s: released" % kind)
            (line,) = released
            self.assertEqual(line["detail"]["reason"], self.REASONS[kind])

    REASONS = {"base": "base changed", "record": "record changed", "matrix": "rule changed", "rating": "record changed", "head": "head changed"}
    # a row where the rule no longer holds after the change; "none" never releases (it cannot change what the rule says)
    RELEASING = tuple(k for k in CHANGE_KINDS if k != "none")

    def test_the_table_is_complete_and_every_kind_has_a_row_and_a_mutant(self):
        self.assertEqual(set(CHANGE_KINDS), set(self.REASONS) | {"none"}, "a kind with no reason, or a reason with no kind")
        self.assertEqual(set(self.REASONS), set(self.RELEASING), "a releasing kind with no reason")
        self.assertEqual(set(self.MUTANTS), set(self.RELEASING), "a releasing kind with no mutant")
        for kind in CHANGE_KINDS:   # every kind has both a still-held row and (but "none") a released row: both are driven by the table tests below
            self.assertTrue(hasattr(self, "test_row_%s_still_held" % kind), kind)
        for kind in self.RELEASING:
            self.assertTrue(hasattr(self, "test_row_%s_released" % kind), kind)

    def test_row_base_released(self):
        self.check_row("base", False)

    def test_row_base_still_held(self):
        self.check_row("base", True)

    def test_row_record_released(self):
        self.check_row("record", False)

    def test_row_record_still_held(self):
        self.check_row("record", True)

    def test_row_matrix_released(self):
        self.check_row("matrix", False)

    def test_row_matrix_still_held(self):
        self.check_row("matrix", True)

    def test_row_rating_released(self):
        self.check_row("rating", False)

    def test_row_rating_still_held(self):
        self.check_row("rating", True)

    def test_row_head_released(self):
        self.check_row("head", False)

    def test_row_head_still_held(self):
        self.check_row("head", True)

    def test_row_none_still_held(self):
        self.check_row("none", True)

    # The pre-fix daemon: the head-only memo, blind to one input each. Each releasing row must FAIL under its mutant.
    NO_BASE = {"list_has_base": False}   # the memo key without the base (the bug)
    NO_RECORDS = {"impact_records": lambda state_dir: ({}, None)}
    FROZEN_RULE = {"impact_floor.rule_fingerprint": lambda: "frozen"}
    MUTANTS = {
        "base": dict(NO_BASE),                                    # the memo as it was: head, rule and record, never the base (the bug)
        "record": dict(NO_RECORDS),                               # ... blind to the record
        "matrix": dict(FROZEN_RULE),                              # ... blind to the rule's version
        "rating": dict(NO_RECORDS),                               # ... blind to the rating
        "head": {"_impact_release_reason": lambda *a: "rule no longer holds"},   # a release that cannot say what changed
    }
    REASON_BLIND = {"_impact_release_reason": lambda *a: "rule no longer holds"}
    NEW_HEAD_ONLY = dict(NO_BASE, **dict(NO_RECORDS, **FROZEN_RULE))   # releases only when the head changes

    def mutant_fails(self, kind, mutant):
        with self.assertRaises(AssertionError):
            self.check_row(kind, False, mutant)

    def test_the_base_row_fails_under_the_head_only_memo(self):
        self.mutant_fails("base", self.MUTANTS["base"])

    def test_the_record_row_fails_under_a_memo_blind_to_the_record(self):
        self.mutant_fails("record", self.MUTANTS["record"])

    def test_the_matrix_row_fails_under_a_memo_blind_to_the_rule(self):
        self.mutant_fails("matrix", self.MUTANTS["matrix"])

    def test_the_rating_row_fails_under_a_memo_blind_to_the_rating(self):
        self.mutant_fails("rating", self.MUTANTS["rating"])

    def test_a_daemon_that_releases_only_on_a_new_head_fails_the_base_row_and_releases_on_the_new_head(self):
        self.mutant_fails("base", self.NEW_HEAD_ONLY)

    def test_the_head_row_fails_under_a_release_that_never_names_the_head(self):
        self.mutant_fails("head", self.MUTANTS["head"])

    # -- the cost: a held pull request costs nothing between changes (a RATE, not a per-pass count)
    HELD, PASS_SECONDS, HOUR_PASSES = 30, 25, 16   # 30 held pull requests, a pass every 25 seconds across the 180 s list TTL (the retarget half way, quiet passes before and after)
    HOUR_CALLS = 1   # the stated bound: one `gh pr view` for the ONE retarget of the hour (plus its 2 label removals, counted apart); nothing for the 29 unchanged

    def hour_of_passes(self, mutant=None):
        """30 held pull requests, an hour of passes with the counting fake; one is retargeted half way and no longer holds. (view reads, writes after the hold settled)."""
        mutant = dict(mutant or {})
        self.list_has_base = mutant.pop("list_has_base", True)
        numbers = list(range(100, 100 + self.HELD))
        for n in numbers:
            self.prs[n] = {"headRefOid": self.HEAD, "changedFiles": 1, "files": [{"path": "shims/gh"}], "baseRefOid": "1" * 40, "labels": []}
        held = set()

        def one(advance):
            self.passes([self.listed(n, self.both() if n in held else [], head=self.HEAD) for n in numbers], advance=advance)
        with contextlib.ExitStack() as stack:
            for target, replacement in mutant.items():
                owner, _, name = target.rpartition(".")
                stack.enter_context(mock.patch.object(getattr(sb, owner) if owner else sb, name, replacement))
            for _ in range(20):   # settle: each pass may spend its own call budget, so the labels go on over a few passes
                one(self.PASS_SECONDS)
                held |= {int(w[1].split("/issues/")[1].split("/")[0]) for w in self.posts()}
            self.assertEqual(held, set(numbers), "all 30 are held")
            one(1000)   # the list is re-read once: every label seen
            self.view_reads.clear()
            self.writes.clear()
            for i in range(self.HOUR_PASSES):
                if i == self.HOUR_PASSES // 2:   # retargeted: a new base, and the rule no longer holds it
                    self.prs[100].update(baseRefOid="2" * 40, baseRef="release", files=[{"path": "docs/a.md"}])
                one(self.PASS_SECONDS)
            return list(self.view_reads), list(self.writes)

    def test_an_hour_of_passes_over_30_held_pull_requests_costs_one_read_for_the_one_that_changed(self):
        reads, writes = self.hour_of_passes()
        self.assertEqual(reads, [100], "one read, for the retargeted pull request: %d reads against %d passes x 30 held" % (len(reads), self.HOUR_PASSES))
        self.assertLessEqual(len(reads), self.HOUR_CALLS)
        self.assertEqual(sorted(w[1].rsplit("/", 1)[-1] for w in writes if w[0] == "DELETE"), sorted(urllib.parse.quote(n, safe="") for n in self.both()), "it was released")
        self.assertEqual([w for w in writes if w[0] != "DELETE"], [], "nothing else was written")

    def test_a_base_tip_that_moves_with_the_same_base_branch_costs_no_extra_read(self):
        """(#999, rev-2) every merge into the base moves `base.sha` of every open pull request aimed at it: the memo keys on the ref, so 30 held pull requests cost nothing."""
        numbers = list(range(100, 100 + self.HELD))
        for n in numbers:
            self.prs[n] = {"headRefOid": self.HEAD, "changedFiles": 1, "files": [{"path": "shims/gh"}], "baseRefOid": "1" * 40, "labels": []}
        held = set()

        def one(advance):
            self.passes([self.listed(n, self.both() if n in held else [], head=self.HEAD) for n in numbers], advance=advance)
        for _ in range(20):
            one(self.PASS_SECONDS)
            held |= {int(w[1].split("/issues/")[1].split("/")[0]) for w in self.posts()}
        self.assertEqual(held, set(numbers), "all 30 are held")
        one(1000)
        self.view_reads.clear()
        self.writes.clear()
        for i in range(10):   # the base's tip moves at every pass: the same branch, the same three-dot diff
            for n in numbers:
                self.prs[n]["baseRefOid"] = ("%040x" % (i + 2))
            one(self.PASS_SECONDS)
        self.assertEqual((self.view_reads, self.writes), ([], []), "a moving tip of the same base costs no read and writes nothing")

    def test_a_changed_base_branch_re_judges_once_and_then_stays_quiet(self):
        self.held_world("base")
        self.view_reads.clear()
        self.view("docs/a.md", base="2" * 40, ref="release")
        self.step()
        self.assertEqual(len(self.view_reads), 1, "the retarget: one read")
        self.step()
        self.step()
        self.assertEqual(len(self.view_reads), 1, "and no more at the next passes")

    def test_the_hour_fails_under_a_memo_with_no_base_and_under_a_daemon_that_judges_every_pass(self):
        with self.assertRaises(AssertionError):   # no base in the key: the retarget is never seen, the release never comes
            self.assert_hour(self.NO_BASE)
        every = [0]

        def fresh():
            every[0] += 1
            return "m%d" % every[0]
        with self.assertRaises(AssertionError):   # the pre-memo daemon: every held pull request judged at every pass (a rule that is new at every pass)
            self.assert_hour({"impact_floor.rule_fingerprint": fresh})

    def assert_hour(self, mutant):
        reads, writes = self.hour_of_passes(mutant)
        self.assertEqual(reads, [100])
        self.assertEqual(len([w for w in writes if w[0] == "DELETE"]), 2)

    def test_every_releasing_kind_has_a_mutant_test(self):
        for kind in self.RELEASING:
            self.assertTrue(any(name.startswith("test_the_%s_row_fails" % kind) for name in dir(self)), kind)

    # -- the person's label, the owner's clear, an unreadable input

    def test_a_label_a_person_put_on_is_kept_when_the_base_changes(self):
        self.held_world("base")
        self.live_labels = self.both() + ["needs-docs"]
        self.view("docs/a.md", base="2" * 40)
        self.step()
        self.assertEqual(sorted(w[1].rsplit("/", 1)[-1] for w in self.removals(9)), sorted(urllib.parse.quote(n, safe="") for n in self.both()))   # only the two labels it added
        self.assertEqual([w for w in self.removals(9) if "needs-docs" in w[1]], [])

    def test_an_owners_clear_is_not_undone_by_a_release_pass(self):
        self.held_world("base")
        cleared = {"head": self.HEAD, "reason": "a false hold", "by": "own", "at": 5}
        state = json.loads((self.world.state / "impact-hold.json").read_text())
        state["clears"][self.PRN] = cleared
        (self.world.state / "impact-hold.json").write_text(json.dumps(state))
        self.view("docs/a.md", base="2" * 40)
        self.step()
        self.assertEqual(json.loads((self.world.state / "impact-hold.json").read_text())["clears"][self.PRN], cleared)

    def unreadable(self, patch, noted, passes=3):
        self.held_world("base")
        self.view("docs/a.md", base="2" * 40)   # the rule no longer holds, but the input that says so cannot be read
        with patch:
            for _ in range(passes):
                self.step(500)
        self.assertEqual(self.removals(9), [], "nothing released")
        said = [e["event"] for e in self.world.audit() if e["event"] in noted]
        self.assertTrue(said and len(said) == len(set(said)), "each said once, not at every pass: %s" % said)

    def test_an_unreadable_matrix_keeps_every_label_and_says_so_once(self):
        self.unreadable(mock.patch.object(sb.impact_floor, "rule_fingerprint", side_effect=sb.impact_floor.MatrixError("gone")), ("impact.error",))

    def test_an_unreadable_record_ledger_keeps_every_label_and_says_not_checked_once(self):
        self.unreadable(mock.patch.object(sb, "impact_records", lambda state_dir: ({}, "ledger unreadable")), ("impact.not_checked",))

    def test_an_unreadable_hold_state_keeps_every_label_and_says_not_checked_once(self):
        self.unreadable(mock.patch.object(sb, "read_impact_state", lambda state_dir: ({"clears": {}, "applied": {}}, "state unreadable")), ("impact.not_checked", "impact.state_unreadable"))

    def test_the_documentation_says_when_a_hold_is_released(self):
        text = (Path(__file__).resolve().parent.parent / "docs" / "switchboard.md").read_text()
        start = text.index("When a hold is released:")
        paragraph = text[text.rindex("\n", 0, start):text.index("\n", start)]
        for word in ("base branch", "matrix file", "impact review record", "rating", "draft", "gate.hold_released", "base changed", "rule changed", "record changed",
                     "a person", "owner", "impact.not_checked", "head changed", "call budget"):
            self.assertIn(word, paragraph)

    def test_not_checked_is_said_once_for_an_episode_and_again_for_the_next(self):
        self.held_world("base")
        self.view("docs/a.md", base="2" * 40)
        count = lambda: len(self.events("impact.not_checked"))
        broken = mock.patch.object(sb, "impact_records", lambda state_dir: ({}, "ledger unreadable"))
        with broken:
            for _ in range(3):
                self.step(500)
        self.assertEqual((count(), self.removals(9)), (1, []))
        self.step(500)   # the ledger reads again: the rule no longer holds, so it is released (the episode is over)
        self.assertEqual(len(self.removals(9)), 2)
        self.held_world_again()
        with broken:
            for _ in range(3):
                self.step(500)
        self.assertEqual(count(), 2, "a second episode says it once more")

    def held_world_again(self):
        """The same pull request held again at a new head, so a second episode can begin."""
        self.HEAD = "d" * 40
        self.view("shims/gh")
        self.live_labels = []
        self.step(500)
        self.live_labels = self.both()
        self.step(500)
        self.view("docs/a.md", base="3" * 40)

    def test_a_hold_that_still_holds_gets_no_write_and_no_audit_line_at_later_passes(self):
        self.held_world("base")
        before = (len(self.events("gate.would_hold")), len(self.events("gate.hold_applied")), len(self.writes))
        for _ in range(4):
            self.step(500)
        self.assertEqual((len(self.events("gate.would_hold")), len(self.events("gate.hold_applied")), len(self.writes)), before, "head, rule and record unchanged: judged, kept, silent")
        self.assertEqual((self.removals(9), self.posts(9)), ([], []))

    def test_the_quiet_keep_is_what_makes_a_holding_pull_request_silent(self):
        applied = []
        self.held_world("base")
        with mock.patch.object(sb, "apply_impact_hold", lambda engine, repo, number, report, record: applied.append(number) or 0):
            for _ in range(3):
                self.step(500)
        self.assertEqual(applied, [], "a hold that still holds is not re-applied at a pass")

    # -- the dry run reads a draft the way the pass does

    def test_the_dry_run_plans_a_release_for_a_draft_that_no_longer_holds_and_nothing_for_one_that_does(self):
        self.held_world("base")
        self.view("docs/a.md", base="2" * 40)
        self.prs[9]["isDraft"] = True
        code, out, err = self.run_as("coder", "impact", "hold", "--dry-run", "--repo", "acme/app")
        self.assertEqual(code, 0, err)
        self.assertIn("acme/app#9  would remove", out)
        self.view("shims/gh")
        self.prs[9]["isDraft"] = True
        code, out, err = self.run_as("coder", "impact", "hold", "--dry-run", "--repo", "acme/app")
        self.assertEqual(code, 0, err)
        self.assertNotIn("acme/app#9", out, "a draft that holds is planned nothing")

    # -- the rest of the family

    def test_a_repo_whose_floor_is_now_empty_still_releases_what_it_held(self):
        self.held_world("base")
        self.view("docs/a.md", base="2" * 40)
        with mock.patch.object(sb.impact_floor, "floor_for", lambda repo, config=None: ([], [], [])):
            self.step()
        self.assertEqual(len(self.removals(9)), 2)

    NO_FLOOR = staticmethod(lambda repo, config=None: ([], [], []))

    def test_the_dry_run_on_a_repo_with_no_floor_and_a_record_of_ours_plans_the_release(self):
        self.held_world("base")
        self.view("docs/a.md", base="2" * 40)
        with mock.patch.object(sb.impact_floor, "floor_for", self.NO_FLOOR):
            code, out, err = self.run_as("coder", "impact", "hold", "--dry-run", "--repo", "acme/app")
        self.assertEqual(code, 0, err)
        self.assertIn("acme/app#9  would remove", out)

    def test_the_dry_run_on_a_repo_with_no_floor_and_no_record_skips_it(self):
        self.view("shims/gh")
        self.live_labels = []
        self.step(0)   # listed and judged once; labels are then ours only if a record says so
        (self.world.state / "impact-hold.json").write_text(json.dumps({"clears": {}, "applied": {}}))
        self.live_labels = self.both()
        self.prs[9]["labels"] = [{"name": n} for n in self.both()]
        before = len(self.view_reads)
        with mock.patch.object(sb.impact_floor, "floor_for", self.NO_FLOOR):
            code, out, err = self.run_as("coder", "impact", "hold", "--dry-run", "--repo", "acme/app")
        self.assertEqual(code, 0, err)
        self.assertNotIn("acme/app#9", out)
        self.assertEqual(len(self.view_reads), before, "a repo with no floor and no record of ours is not read")

    # (#999) ONE match, `applied_for_repo`, read by the pass and the dry run: a floorless repo is judged only for a well-formed record of exactly its own pull requests
    OWN_RECORD = {"head": "a" * 40, "merge_label_added": True, "added": [], "at": 1}
    APPLIED_ROWS = (   # (what the record is keyed by, its value or None for the real one, whether the floorless repo is judged and released)
        ("acme/app#9", None, True),
        ("acme/app2#9", None, False),   # the `#` ends the name: a longer repo name sharing the prefix is not ours
        ("other/app#9", None, False),
        ("acme/app#9", "not an object", False),   # a malformed record counts as none
        ("acme/app#9", ["a list"], False),
        (None, None, False),   # no record at all
    )

    def test_applied_for_repo_is_the_one_match_and_every_row_of_it_is_pinned(self):
        for key, value, judged in self.APPLIED_ROWS:
            applied = {} if key is None else {key: dict(self.OWN_RECORD) if value is None else value}
            self.assertEqual(bool(sb.applied_for_repo(applied, "acme/app")), judged, (key, value))
        self.assertEqual(sb.applied_for_repo(None, "acme/app"), set())
        self.assertEqual(sb.applied_for_repo({"acme/app#9": {}, "acme/app#10": {}, "acme/app2#1": {}}, "acme/app"), {"acme/app#9", "acme/app#10"})

    def floorless_row(self, key, value):
        """The held world with its record replaced by the row's, and the repo's floor empty."""
        self.held_world("base")
        self.view("docs/a.md", base="2" * 40)
        state = json.loads((self.world.state / "impact-hold.json").read_text())
        real = next(iter(state["applied"].values()))
        state["applied"] = {} if key is None else {key: real if value is None else value}
        (self.world.state / "impact-hold.json").write_text(json.dumps(state))

    def dry_run_row(self, key, value, judged):
        self.floorless_row(key, value)
        before = len(self.view_reads)
        with mock.patch.object(sb.impact_floor, "floor_for", self.NO_FLOOR):
            code, out, err = self.run_as("coder", "impact", "hold", "--dry-run", "--repo", "acme/app")
        self.assertEqual(code, 0, err)
        self.assertEqual("acme/app#9  would remove" in out, judged, out)
        if not judged:
            self.assertEqual(len(self.view_reads), before, "a repo that is not judged is not read")

    def pass_row(self, key, value, judged):
        self.floorless_row(key, value)
        before = len(self.view_reads)
        with mock.patch.object(sb.impact_floor, "floor_for", self.NO_FLOOR):
            self.step()
        self.assertEqual(len(self.removals(9)), 2 if judged else 0)
        self.assertEqual(len(self.view_reads) > before, judged, "a pull request of a repo that is not judged is not read")

    # one test per row of APPLIED_ROWS (a held world is built once per test), through the dry run AND through the pass
    for _i, _row in enumerate(APPLIED_ROWS):
        locals()["test_the_dry_run_floorless_row_%d" % _i] = lambda self, _row=_row: self.dry_run_row(*_row)
        locals()["test_the_pass_floorless_row_%d" % _i] = lambda self, _row=_row: self.pass_row(*_row)
    del _i, _row

    def test_a_pull_request_no_longer_open_leaves_no_memo(self):
        self.held_world("base")
        self.assertIn(("acme/app", 9), self.engine.impact_basis)
        self.assertIn(("acme/app", 9), self.engine.impact_judged_at)
        self.passes([], advance=1000)
        self.assertEqual((self.engine.impact_basis, self.engine.impact_judged_at), ({}, {}))

    def test_the_kept_pass_refreshes_the_basis_so_a_later_release_names_the_last_base(self):
        self.held_world("base")
        self.view("shims/gh", base="2" * 40)   # still holds on a new base: kept
        self.step()
        self.assertEqual(self.removals(9), [])
        self.view("docs/a.md", base="1" * 40)   # released on the first base again: the base DID change since the last judgement
        self.step()
        (line,) = self.events("gate.hold_released")
        self.assertEqual(line["detail"]["reason"], "base changed")

    def test_a_pull_request_that_went_draft_is_released_when_the_rule_no_longer_holds_it(self):
        self.held_world("base")
        self.view("docs/a.md", base="2" * 40)
        self.passes([self.listed(9, self.both(), head=self.HEAD, draft=True)], advance=1000)
        self.assertEqual(len(self.removals(9)), 2)

    def test_a_draft_that_still_holds_keeps_its_labels(self):
        self.held_world("base")
        self.passes([self.listed(9, self.both(), head=self.HEAD, draft=True)], advance=1000)
        self.assertEqual((self.removals(9), self.posts(9)), ([], []))

    def test_the_dry_run_and_the_pass_decide_the_same_after_a_base_change(self):
        self.held_world("base")
        self.view("docs/a.md", base="2" * 40)
        code, out, err = self.run_as("coder", "impact", "hold", "--dry-run", "--repo", "acme/app")
        self.assertEqual(code, 0, err)
        self.assertIn("acme/app#9  would remove", out)
        self.step()
        self.assertEqual(len(self.removals(9)), 2)

    def retarget(self, number, path):
        """A new base and the diff of it: the head is unchanged, so only the base in the list tells the pass (#999)."""
        self.prs[number] = dict(self.prs[number], files=[{"path": path}], baseRefOid="2" * 40, baseRef="release")

    def test_fresh_judgement_stays_inside_the_pass_budget_and_the_oldest_judged_goes_first(self):
        self.extra_config = dict(self.extra_config, impact_hold={"enabled": True, "calls_per_pass": 3})
        self.configure()
        for n in range(9, 14):
            self.files(n, "shims/gh")
        self.live_labels = {}
        records = [self.listed(n) for n in range(9, 14)]
        self.passes(records)
        self.passes([self.listed(n, self.both()) for n in range(9, 14)], advance=1000)
        self.passes([self.listed(n, self.both()) for n in range(9, 14)], advance=1000)
        before = len(self.view_reads)
        self.passes([self.listed(n, self.both()) for n in range(9, 14)], advance=1000)
        self.assertLessEqual(len(self.view_reads) - before, 3)
        for n in range(9, 14):
            self.retarget(n, "docs/a.md")
        for _ in range(6):   # a release spends its read and its removals, so one a pass: every one of the five is reached
            reads, deletes = len(self.view_reads), len(self.removals())
            self.passes([self.listed(n, self.both()) for n in range(9, 14)], advance=1000)
            # THE BOUND: a release is allowed PAST the pass's budget (calls_per_pass 3), but only by its own 1 read and 2 removals, and no second one starts: so one
            # judgement read and at most 2 DELETEs a pass, never more
            self.assertLessEqual(len(self.view_reads) - reads, 1)
            self.assertLessEqual(len(self.removals()) - deletes, 2)
        self.assertEqual(len({w[1].split("/")[4] for w in self.removals()}), 5)
        self.assertEqual(len(self.removals()), 10, "two labels each, none twice")


    def test_a_due_release_not_reached_waits_and_the_one_judged_longest_ago_goes_first(self):
        self.extra_config = dict(self.extra_config, impact_hold={"enabled": True, "calls_per_pass": 1})
        self.configure()
        for n in (9, 10, 11):
            self.files(n, "shims/gh")
        forward = lambda: [self.listed(n, self.both()) for n in (9, 10, 11)]
        backward = lambda: [self.listed(n, self.both()) for n in (11, 10, 9)]
        self.seed_applied([9, 10, 11])
        for _ in range(3):   # a budget of one read a pass: 9, then 10, then 11 is judged (all still hold: kept)
            self.passes(forward(), advance=1000)
        self.assertEqual((self.posts(), self.removals()), ([], []))
        for n in (9, 10, 11):
            self.retarget(n, "docs/a.md")
        order = []
        for _ in range(3):   # all three are due; the list now comes back in the other order, and a release is one a pass
            before = len(self.removals())
            self.passes(backward(), advance=1000)
            order += sorted({w[1].split("/")[4] for w in self.removals()[before:]})
        self.assertEqual(order, ["9", "10", "11"], "one release a pass, the one judged longest ago first (not the list's order)")


    # -- a release whose write FAILS part way (every step of the release): the record is kept, no `gate.hold_released` line, the next pass removes only what remains
    fault = None   # (step, the failing call's ordinal among the DELETEs) set by a test

    def route(self, argv, **kwargs):
        step = self.fault
        if step and argv[0] == FAKE_GH:
            failed = subprocess.CompletedProcess(argv, 1, "", "HTTP 500: server error")
            if step == "read" and argv[1:3] == ["pr", "view"] and "files" not in argv[-1] and int(argv[3]) == 9:
                return failed   # the release's own read of the labels (the floor read asks for the files)
            if "--method" in argv and argv[argv.index("--method") + 1] == "DELETE":
                self.deletes_tried = getattr(self, "deletes_tried", 0) + 1
                if (step, self.deletes_tried) in (("delete1", 1), ("delete2", 2)):
                    return failed
        return super().route(argv, **kwargs)

    RELEASE_STEPS = ("read", "delete1", "delete2", "state")   # every step of `release_impact_hold` that can fail: the one table the rows and the mutants derive from

    def failed_release(self, step, mutate=False, extra=None):
        extra = dict(extra or {})
        self.list_has_base = True
        with contextlib.ExitStack() as stack:
            self.held_world("base")
            self.live_labels = self.both() + ["needs-docs"]   # a label of a person: never in the record, never touched
            self.view("docs/a.md", base="2" * 40)
            self.deletes_tried = 0
            self.fault = step
            if step == "state":
                stack.enter_context(mock.patch.object(sb, "write_impact_state", mock.Mock(side_effect=OSError("disk full"))))
            for target, replacement in dict(self.release_mutant(step) if mutate else {}, **extra).items():   # after the fault: a mutant wraps the failing call
                stack.enter_context(mock.patch.object(sb, target, replacement))
            self.step()
            self.fault = None
            kept = json.loads((self.world.state / "impact-hold.json").read_text())["applied"]
            self.assertIn(self.PRN, kept, "%s failed: the record is KEPT" % step)
            self.assertEqual(self.events("gate.hold_released"), [], "%s failed: nothing is audited as released" % step)
            done = sorted(w[1].rsplit("/", 1)[-1] for w in self.removals(9))
            gone = {"read": [], "delete1": [], "delete2": [urllib.parse.quote(self.names["hold-impact"], safe="")], "state": sorted(urllib.parse.quote(n, safe="") for n in self.both())}[step]
            self.assertEqual(done, gone, "%s failed: only what was removed before it" % step)
            self.writes.clear()
            self.live_labels = [n for n in self.both() + ["needs-docs"] if urllib.parse.quote(n, safe="") not in gone]   # what is left on the pull request now
            stack.close()   # the failure is over: no mutant, no patched write
        self.view("docs/a.md", base="2" * 40)
        self.step(1000)   # past the retry backoff
        left = sorted(w[1].rsplit("/", 1)[-1] for w in self.removals(9))
        self.assertEqual(left, sorted(urllib.parse.quote(n, safe="") for n in self.both() if urllib.parse.quote(n, safe="") not in gone), "the next pass removes only what REMAINS, and never the person's label")
        (line,) = self.events("gate.hold_released")
        self.assertEqual(self.PRN in json.loads((self.world.state / "impact-hold.json").read_text())["applied"], False, "now the record is gone")

    def release_mutant(self, step):
        """One mutant a step: the release that goes on as if the step had worked, so it drops the record and audits the release anyway."""
        def swallow(real):
            def wrapper(*args, **kwargs):
                try:
                    return real(*args, **kwargs)
                except Exception:
                    return None
            return wrapper
        if step == "read":
            real = sb.read_pr_json

            def read(engine, repo, number, extra_fields=""):
                try:
                    return real(engine, repo, number, extra_fields)
                except Exception:   # a failed read taken as "both labels are still there, at the head judged"
                    return {"headRefOid": self.HEAD, "labels": [{"name": n} for n in self.both()]}
            return {"read_pr_json": read}
        if step == "state":
            return {"write_impact_state": swallow(sb.write_impact_state)}
        return {"change_issue_labels": swallow(sb.change_issue_labels)}   # delete1 and delete2: the first or the second DELETE failed, and the release went on

    def test_a_release_that_removes_a_label_outside_its_record_fails_the_failure_rows(self):
        everything = {"_labels_ours": lambda names, state, pr: self.both() + ["needs-docs"]}
        with self.assertRaises(AssertionError):
            self.failed_release("state", extra=everything)   # every DELETE goes through here, so a label outside the record would show


def _failed_release_rows():
    for step in TestImpactReleaseEveryPass.RELEASE_STEPS:
        def row(self, step=step):
            self.failed_release(step)

        def mutant(self, step=step):
            with self.assertRaises(AssertionError):
                self.failed_release(step, mutate=True)
        setattr(TestImpactReleaseEveryPass, "test_a_release_that_fails_at_%s_keeps_the_record_and_the_next_pass_finishes_it" % step, row)
        setattr(TestImpactReleaseEveryPass, "test_the_%s_failure_row_fails_when_the_release_goes_on_after_it" % step, mutant)


_failed_release_rows()


def _reason_mutant_test(kind):
    def test(self):
        self.mutant_fails(kind, self.REASON_BLIND)
    test.__name__ = "test_the_%s_row_fails_when_the_release_never_says_what_changed" % kind
    return test


for _kind in TestImpactReleaseEveryPass.RELEASING:
    _t = _reason_mutant_test(_kind)
    setattr(TestImpactReleaseEveryPass, _t.__name__, _t)


for _name in list(vars(TestImpactRejudge)):   # the subclass reuses the harness, not the tests
    if _name.startswith("test") and _name not in vars(TestImpactReleaseEveryPass):
        setattr(TestImpactReleaseEveryPass, _name, None)
