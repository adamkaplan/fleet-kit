"""Test classes moved out of bin/test-switchboard (text unchanged): cases_18."""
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


class TestTriageT5Rollup(Base):
    """#766: a T5 decision is listed once past a day, then only in one daily roll-up line. Temp state dir, a fake hub: nothing real."""
    DAY = 86400

    def setUp(self):
        Base.setUp(self)
        self.world = World(self, agents=(), config={"github_repos": ["acme/api"]})
        self.world.add_agent("cos", fleet={"role": "chief-of-staff"})
        self.hub = FakeTriageHub()
        self.engine = self.world.engine
        self.engine.hub = self.hub
        self.engine.config["triage"] = dict(sb.TRIAGE_DEFAULTS, repos=["acme/api"], our_logins=["bot"], enabled=True, backoff=True)
        self.engine.discover(self.world.clock.now())
        self.hub.open["acme/api"] = {}
        self.now = self.world.clock.now()

    def decision(self, n, hours=30, kind="issue"):
        d = {"id": "d%d" % n, "kind": kind, "tier": "human", "repo": "acme/api", "since": sb.iso(self.now - hours * 3600)}
        d["number" if kind == "captain" else "ask"] = n
        return d

    def read_notices(self):
        """Run the production notice reader; `self.notices_cut` makes one noticed PR unread (the reader's own budget skip)."""
        now = self.world.clock.now()
        if getattr(self, "notices_cut", False):
            item = {"repo": "acme/api", "number": 99, "created": now, "note": None, "from": "platform"}
            skipped = {"at": 0, "facts": None, "stale": True, "skipped": True, "confirmed": None, "error": "budget"}
            with mock.patch.object(sb, "read_pr_notices", return_value=[item]), mock.patch.object(sb, "notice_facts", return_value=skipped):
                sb.decisions_from_notices(self.engine, now)
        else:
            sb.decisions_from_notices(self.engine, now)

    def run_pass(self, decisions, tick=1, errors=()):
        """One pass; returns (T5 refs in the digest, the roll-up lines queued)."""
        self.world.tick(tick)
        seen_before = set(getattr(self.engine, "triage", None).facts) if getattr(self.engine, "triage", None) else set()
        shown = []
        real = sb.triage_queue_fact
        def spy(state, due, *a, **k):
            shown.extend(ref for rule, ref in due if rule in ("T5", "T6"))
            return real(state, due, *a, **k)
        with mock.patch.object(sb, "triage_queue_fact", spy):
            self.read_notices()                                                      # the REAL notice reader marks the input
            sb.triage_pass(self.engine, decisions, self.world.clock.now(), errors)
        lines = [v[0] for k, v in self.engine.triage.facts.items() if k.startswith("triage.rollup") and k not in seen_before]
        return shown, lines

    def test_s1_s2_listed_once_then_never_again_even_after_a_reload(self):
        ds = [self.decision(7)]
        self.assertEqual(self.run_pass(ds)[0], ["acme/api#7"])
        self.assertEqual(self.run_pass(ds, 2 * 3600)[0], [])
        self.engine.triage.seen = self.engine.triage.meta = None      # a restart: the memory comes back from the file
        self.assertEqual(self.run_pass(ds, 3 * self.DAY)[0], [])

    def test_s3_one_roll_up_line_a_day_naming_the_listed_items(self):
        ds = [self.decision(7), self.decision(9)]
        self.assertEqual(self.run_pass(ds), (["acme/api#7", "acme/api#9"], []))     # the listing itself is not the roll-up
        self.assertEqual(self.run_pass(ds, 3600), ([], []))                          # a day has not passed since the listing
        shown, lines = self.run_pass(ds, self.DAY)
        self.assertEqual((shown, lines), ([], ["2 items waiting on the owner for more than a day: #7 #9"]))
        self.assertEqual(self.run_pass(ds, 3600), ([], []))                          # once in 24 hours
        self.assertEqual(self.run_pass(ds, 3600)[1], [])

    def test_s8_three_thousand_items_are_one_capped_line_under_the_limit(self):
        seen = {"T5 acme/api#%d" % i: {"at": float(i), "n": 1, "sig": "", "flagged": False} for i in range(3000)}
        line = sb.triage_digest.rollup(seen, {}, [k[3:] for k in seen], 10 * self.DAY)
        self.assertLess(len(line), 1500)
        self.assertTrue(line.startswith("3000 items waiting on the owner for more than a day: #0 #1 #2 "))
        self.assertEqual(line.count("#"), 30)                                       # 30 names, oldest listing first
        self.assertTrue(line.endswith("... and 2970 more (fleet-switchboard decisions --tier all)"))
        long = {"T5 %s/%s#%d" % ("o" * 90, "r" * 90 + str(i), i): {"at": float(i), "n": 1, "sig": "", "flagged": False} for i in range(40)}
        self.assertLess(len(sb.triage_digest.rollup(long, {}, [k[3:] for k in long], 10 * self.DAY)), 1500)   # long names: still under it

    def test_s9_the_names_carry_the_repository_only_when_there_are_several(self):
        rec = {"at": 0.0, "n": 1, "sig": "", "flagged": False}
        two = {"T5 acme/api#7": rec, "T5 acme/web#7": rec}
        self.assertEqual(sb.triage_digest.rollup(two, {}, ["acme/api#7", "acme/web#7"], self.DAY),
                         "2 items waiting on the owner for more than a day: acme/api#7 acme/web#7")
        self.assertEqual(sb.triage_digest.rollup({"T5 acme/api#7": rec}, {}, ["acme/api#7"], self.DAY),
                         "1 items waiting on the owner for more than a day: #7")

    def test_s10_an_undelivered_roll_up_stays_one_pending_fact_for_the_fact_mechanism_to_retry(self):
        ds = [self.decision(7)]
        self.run_pass(ds)
        self.assertEqual(len(self.run_pass(ds, self.DAY)[1]), 1)
        pending = lambda: {k: v[0] for k, v in self.engine.triage.facts.items() if k.startswith("triage.rollup")}
        before = pending()
        for _ in range(3):
            self.run_pass(ds, 3600)
        self.assertEqual(pending(), before)                                          # kept, same text, not duplicated

    def test_s4_an_item_that_leaves_the_tier_disappears_and_an_empty_roll_up_is_not_sent(self):
        ds = [self.decision(7), self.decision(9)]
        self.run_pass(ds)
        self.assertEqual(self.run_pass(ds[1:], self.DAY)[1], ["1 items waiting on the owner for more than a day: #9"])
        self.assertEqual(self.run_pass([], self.DAY)[1], [])

    def test_s5_a_returning_item_is_listed_once_as_new(self):
        ds = [self.decision(7)]
        self.run_pass(ds)
        self.run_pass([], 3600)                                                      # it left
        self.assertEqual(self.run_pass(ds, 3600)[0], ["acme/api#7"])
        self.assertEqual(self.run_pass(ds, 3600)[0], [])

    def seen_keys(self):
        return sorted(self.engine.triage.seen)

    def test_s6_an_owner_tier_t6_is_listed_once_then_only_in_the_roll_up_with_t5(self):
        ds = [self.decision(51, hours=72, kind="captain"), self.decision(7)]
        shown, _ = self.run_pass(ds)
        self.assertEqual(sorted(shown), ["acme/api#51", "acme/api#7"])
        for _ in range(3):
            self.assertEqual(self.run_pass(ds, 3600)[0], [])                         # not again, backoff or no backoff
        lines = self.run_pass(ds, self.DAY)[1]
        self.assertEqual(lines, ["2 items waiting on the owner for more than a day: #7 #51"])

    def test_s6b_a_t6_not_at_the_owners_tier_keeps_its_backoff_and_stays_out_of_the_roll_up(self):
        ds = [self.decision(51, hours=72, kind="captain")]
        self.run_pass(ds)
        pair = ("T6", "acme/api#51")
        seen = self.engine.triage.seen
        self.assertIn("T6 acme/api#51", seen)
        due, _ = sb.triage_digest.select(seen, {}, {}, [pair], self.now + 3 * self.DAY, True, None, 86400.0, 366, ())
        self.assertEqual(due, [pair])                                                # not in `once`: the day's backoff lists it again
        self.assertIsNone(sb.triage_digest.rollup(seen, {}, [], self.now + 3 * self.DAY))

    def test_a_not_whole_pass_keeps_the_t5_and_t6_records_and_a_whole_pass_without_an_item_prunes_it(self):
        ds = [self.decision(7), self.decision(51, hours=72, kind="captain")]
        self.run_pass(ds)
        self.assertEqual(self.seen_keys(), ["T5 acme/api#7", "T6 acme/api#51"])
        self.run_pass([], 3600, errors=[{"source": "github", "error": "not read yet"}])
        self.assertEqual(self.seen_keys(), ["T5 acme/api#7", "T6 acme/api#51"])      # kept: the list was not whole
        self.assertEqual(sb.whole(self.engine, "decisions")[0], False)
        self.assertIn("whole.skipped", [e["event"] for e in self.world.audit()])
        self.run_pass(ds[1:], 3600)
        self.assertEqual(self.seen_keys(), ["T6 acme/api#51"])                       # a whole pass without #7: forgotten
        self.run_pass([], 3600)
        self.assertEqual(self.seen_keys(), [])

    def test_a_returning_item_after_a_whole_absence_is_new_once(self):
        ds = [self.decision(51, hours=72, kind="captain")]
        self.run_pass(ds)
        self.run_pass([], 3600)
        self.assertEqual(self.run_pass(ds, 3600)[0], ["acme/api#51"])
        self.assertEqual(self.run_pass(ds, 3600)[0], [])

    def test_a_restart_with_a_first_pass_that_is_not_whole_then_a_whole_pass_lists_nothing_already_listed(self):
        ds = [self.decision(7), self.decision(51, hours=72, kind="captain")]
        self.run_pass(ds)
        self.engine.triage.seen = self.engine.triage.meta = None                     # a restart: memory in the engine is gone
        self.engine.__dict__.pop("read_whole", None)
        self.assertEqual(sb.whole(self.engine, "decisions"), (False, "not read yet in this process"))
        self.assertEqual(self.run_pass([], 3600, errors=[{"source": "github", "error": "not read yet"}])[0], [])
        self.assertEqual(self.run_pass(ds, 3600)[0], [])                             # nothing listed again
        self.assertEqual(self.seen_keys(), ["T5 acme/api#7", "T6 acme/api#51"])

    def test_the_records_of_a_repository_whose_issue_list_was_not_read_whole_are_kept(self):
        for damage in ({"error": "rate limited"}, {"truncated": True}):
            with self.subTest(damage=damage):
                self.run_pass([self.decision(7)], 3600)                              # past the digest hour: it is listed
                unit = self.engine.triage.units[("acme/api", "issues")]
                self.engine.triage.units[("acme/api", "issues")] = dict(unit, **damage)
                self.run_pass([], 60)                                                # the decision list is whole and has no #7
                self.assertEqual(sb.whole(self.engine, "decisions")[0], True)
                self.assertEqual(sb.whole(self.engine, "issues:acme/api")[0], False)
                self.assertEqual(self.seen_keys(), ["T5 acme/api#7"])                # kept: its repository's list was not whole
                self.engine.triage.units[("acme/api", "issues")] = unit
                self.run_pass([], 60)                                                # a whole pass without it: forgotten
                self.assertEqual(self.seen_keys(), [])

    def test_a_skipped_prune_says_so_once_per_pass_and_input(self):
        self.run_pass([self.decision(7)])
        self.run_pass([], 3600, errors=[{"source": "github", "error": "not read yet"}])
        keep = sb.triage_digest_keep(self.engine)
        self.assertTrue(keep("T5", "acme/api#7") and keep("T6", "acme/api#9"))      # two prunes in one pass
        lines = [e for e in self.world.audit() if e["event"] == "whole.skipped" and e["detail"]["input"] == "decisions"]
        self.assertEqual(len(lines), 1)

    def test_a_pass_with_unread_notices_is_not_whole_and_keeps_the_t6_records(self):
        ds = [self.decision(51, hours=72, kind="captain"), self.decision(7)]
        self.run_pass(ds)
        self.assertEqual(self.seen_keys(), ["T5 acme/api#7", "T6 acme/api#51"])
        self.notices_cut = True                                                       # no error, but the real notice reader skips a noticed PR
        self.run_pass([], 3600)
        self.assertEqual(sb.whole(self.engine, "decisions"), (False, "1 notices unread"))
        self.assertEqual(self.seen_keys(), ["T5 acme/api#7", "T6 acme/api#51"])      # kept
        self.notices_cut = False
        self.assertEqual(self.run_pass(ds, 3600)[0], [])                             # nothing already listed is listed again
        self.assertEqual(sb.whole(self.engine, "decisions"), (True, ""))
        self.run_pass(ds[:1], 3600)
        self.assertEqual(self.seen_keys(), ["T6 acme/api#51"])                       # a whole pass without #7 prunes it

    def test_the_registry_adds_no_read_to_a_pass(self):
        ds = [self.decision(7)]
        self.run_pass(ds, 3600)
        before = len(self.hub.calls)
        self.run_pass(ds, 3600)
        with_registry = len(self.hub.calls) - before
        with mock.patch.object(sb, "read_mark", lambda *a, **k: None):             # the same pass with the registry switched off
            before = len(self.hub.calls)
            self.run_pass(ds, 3600)
            without = len(self.hub.calls) - before
        self.assertEqual(with_registry, without)

    def test_the_registry_marks_an_input_whole_only_after_a_clean_read_and_a_restart_clears_it(self):
        self.assertEqual(sb.whole(self.engine, "decisions"), (False, "not read yet in this process"))
        sb.read_mark(self.engine, "decisions", False, "errors", 1.0)
        self.assertEqual(sb.whole(self.engine, "decisions"), (False, "errors"))
        sb.read_mark(self.engine, "decisions", True, "", 2.0)
        self.assertEqual(sb.whole(self.engine, "decisions"), (True, ""))

    def test_s7_the_memory_is_in_the_seen_file_of_the_state_dir(self):
        self.run_pass([self.decision(7)])
        raw = json.loads((Path(self.engine.state_dir) / sb.triage_digest.SEEN_FILE).read_text())
        self.assertIn("T5 acme/api#7", raw["items"])
        self.run_pass([self.decision(7)], self.DAY)
        self.assertIsNotNone(json.loads((Path(self.engine.state_dir) / sb.triage_digest.SEEN_FILE).read_text())["rollup"])
        self.engine.triage.seen = self.engine.triage.meta = None      # a restart: the roll-up time comes back from the file
        self.assertEqual(self.run_pass([self.decision(7)], 3600)[1], [])   # still once in 24 hours

    def test_a_rollup_time_that_is_not_a_number_reads_as_none_sent(self):
        d = str(self.world.state)
        sb.triage_digest.write_json(os.path.join(d, sb.triage_digest.SEEN_FILE), {"v": 1, "items": {}, "swept": True, "last": None, "rollup": "x"})
        self.assertEqual(sb.triage_digest.load_meta(d), {"known": True, "swept": True, "last": None})


class TestAlertColdStart(Base):
    """#1140: after a start the alert repositories' `issues` lists are read before every other unit; six repositories, one alert, four reads a pass."""
    REPOS = ["acme-org/r%d" % i for i in range(1, 7)]
    ALERT = "acme-org/r6"   # the last by name: the old order reads it last

    def setUp(self):
        super().setUp()
        self.world = World(self, agents=(), config={"github_repos": list(self.REPOS)})
        self.world.add_agent("orch", fleet={"role": "orchestrator", "charter": 1, "repo": self.ALERT})
        self.hub = FakeTriageHub()
        self.engine = self.world.engine
        self.engine.hub = self.hub
        self.engine.config["triage"] = dict(sb.TRIAGE_DEFAULTS, repos=list(self.REPOS), our_logins=["bot"], calls_per_pass=6,
                                            alert_labels={self.ALERT: ["ops-alert"]})
        self.engine.discover(self.world.clock.now())
        for repo in self.REPOS:
            self.hub.open[repo] = {}
        self.hub.open[self.ALERT][7] = tri_issue(self.world.clock.now(), 7, labels=["ops-alert"], title="Nightly job failed", repo=self.ALERT)

    def passes(self, n=1):
        self.hub.calls.clear()
        for _ in range(n):
            self.world.tick(1)
            sb.triage_pass(self.engine, [], self.world.clock.now(), ())

    def sent(self):
        return [e for e in self.world.audit() if e["event"] == "alert_wake.sent"]

    def test_the_first_pass_reads_the_alert_issues_and_the_wake_sends(self):
        self.passes()
        self.assertEqual(len([c for c in self.hub.calls if "per_page" in c]), 4)   # the budget holds: four reads, never five
        self.assertTrue(sb.whole(self.engine, "issues:" + self.ALERT)[0])
        self.assertEqual(len(self.sent()), 1)

    def test_with_no_alert_labels_the_old_order_is_kept(self):
        self.engine.config["triage"]["alert_labels"] = {}
        self.passes()
        self.assertFalse(sb.whole(self.engine, "issues:" + self.ALERT)[0])
        self.assertEqual(self.sent(), [])

    def test_the_skip_line_says_how_far_the_start_has_got(self):
        """The counts come from a real pass: the alert repository is unreadable, so its issues input stays unread and the wake says so."""
        self.hub.unreadable.add(self.ALERT)
        self.passes()
        read = len([c for c in self.hub.calls if self.ALERT not in c and "per_page" in c])   # the successful reads, counted from the hub
        wanted = len(self.REPOS) * (3 + len(sb.triage_awaiting_labels(self.engine)))
        self.assertGreater(read, 0)
        lines = [e["detail"]["why"] for e in self.world.audit() if e["event"] == "whole.skipped" and e["detail"]["input"] == "issues:" + self.ALERT]
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].endswith("(%d of %d units read)" % (read, wanted)), (lines, read, wanted))

    def test_a_failed_refresh_does_not_count_as_read(self):
        self.engine.triage = sb.TriageState()
        self.engine.triage.wanted = 30
        self.engine.triage.units[(self.REPOS[0], "issues")] = {"at": 0, "data": [], "truncated": False, "error": None}
        self.engine.triage.units[(self.REPOS[1], "issues")] = {"at": 0, "data": [], "truncated": False, "error": "HTTP 502"}
        sb.read_mark(self.engine, "issues:" + self.ALERT, False, "issues not read yet", self.world.clock.now())
        sb.whole_skipped(self.engine, "alert_wake", "issues:" + self.ALERT)
        lines = [e["detail"]["why"] for e in self.world.audit() if e["event"] == "whole.skipped"]
        self.assertTrue(any(l.endswith("(1 of 30 units read)") for l in lines), lines)

    def test_a_name_that_is_not_an_issues_input_and_no_wanted_keep_the_plain_line(self):
        self.engine.triage = sb.TriageState()
        self.engine.triage.units[(self.REPOS[0], "issues")] = {"at": 0, "data": [], "truncated": False, "error": None}
        sb.read_mark(self.engine, "agents", False, "agents not read yet", self.world.clock.now())
        self.engine.triage.wanted = 30
        sb.whole_skipped(self.engine, "x", "agents")
        sb.read_mark(self.engine, "issues:" + self.ALERT, False, "issues not read yet", self.world.clock.now())
        self.engine.triage.wanted = 0
        sb.whole_skipped(self.engine, "y", "issues:" + self.ALERT)
        lines = sorted(e["detail"]["why"] for e in self.world.audit() if e["event"] == "whole.skipped")
        self.assertEqual(lines, ["agents not read yet", "issues not read yet"])


class TestAlertRefreshOrder(Base):
    """#1140: the order in which `triage_refresh` reads, driven for real against the fake hub. Units here: issues, comments, merged."""
    REPOS = ["acme-org/r%d" % i for i in range(1, 7)]
    UNITS = ["issues", "comments", "merged"]

    def setUp(self):
        super().setUp()
        self.world = World(self, agents=(), config={"github_repos": list(self.REPOS)})
        self.engine = self.world.engine
        self.hub = FakeTriageHub()
        self.engine.hub = self.hub
        self.state = sb.TriageState()
        self.state.started = self.engine.now()
        for repo in self.REPOS:
            self.hub.open[repo] = {}

    def refresh(self, alerts, budget=100, now=None):
        self.engine.config["triage"] = {"alert_labels": {r: ["ops-alert"] for r in alerts}}
        self.hub.calls.clear()
        sb.triage_refresh(self.engine, self.state, self.REPOS, self.UNITS, now or self.world.clock.now(), [budget], 1)
        return [self.read_of(c) for c in self.hub.calls]

    @staticmethod
    def read_of(path):
        repo = re.search(r"repos/([^/]+/[^/]+)/", path).group(1)
        unit = "merged" if "/pulls" in path else "comments" if "/issues/comments" in path else "issues"
        return repo, unit

    def old_order(self, skip=()):
        return sorted(((r, u) for r in self.REPOS for u in self.UNITS if (r, u) not in skip), key=lambda t: (0,) + t)

    def test_two_alert_repositories_are_read_first_and_the_rest_keep_the_old_order(self):
        order = self.refresh(["acme-org/r5", "acme-org/r6"])
        first = [("acme-org/r5", "issues"), ("acme-org/r6", "issues")]
        self.assertEqual(order[:2], first)
        self.assertEqual(order[2:], self.old_order(skip=first))   # no other unit waits for more than those two lists, none is dropped

    def test_no_alert_labels_reads_in_the_old_order(self):
        self.assertEqual(self.refresh([]), self.old_order())

    def test_fresh_alert_units_change_nothing(self):
        now = self.world.clock.now()
        for r in ("acme-org/r5", "acme-org/r6"):
            self.state.units[(r, "issues")] = {"at": now, "data": [], "truncated": False, "error": None}
        fresh = [("acme-org/r5", "issues"), ("acme-org/r6", "issues")]
        self.assertEqual(self.refresh(["acme-org/r5", "acme-org/r6"]), self.old_order(skip=fresh))

    def test_a_stale_but_read_alert_unit_keeps_its_place_in_the_old_order(self):
        now = self.world.clock.now()
        self.state.units[("acme-org/r6", "issues")] = {"at": now - 10000, "data": [], "truncated": False, "error": None}
        order = self.refresh(["acme-org/r6"])
        self.assertNotEqual(order[0], ("acme-org/r6", "issues"))   # a read-but-stale unit is not "not read yet"
        self.assertEqual(order[-1], ("acme-org/r6", "issues"))   # it has at > 0, so the unread units sort before it

    def test_an_unreadable_alert_repository_does_not_stop_the_others(self):
        self.hub.unreadable.add("acme-org/r6")
        order = self.refresh(["acme-org/r6"])
        self.assertEqual(order[0], ("acme-org/r6", "issues"))
        self.assertIn("acme-org/r6", self.state.unreadable)
        for repo in self.REPOS[:5]:
            for unit in self.UNITS:
                self.assertIn((repo, unit), self.state.units)

    def test_a_budget_smaller_than_the_alert_lists_reads_only_alert_lists_in_order(self):
        order = self.refresh(["acme-org/r5", "acme-org/r6"], budget=2)   # one kept in reserve: one read
        self.assertEqual(order, [("acme-org/r5", "issues")])
        self.state.units.clear()
        order = self.refresh(["acme-org/r5", "acme-org/r6"], budget=3)
        self.assertEqual(order, [("acme-org/r5", "issues"), ("acme-org/r6", "issues")])


class TestJudgeEval(Base):
    """#106: the evaluation harness, on SYNTHETIC rows only (the real labelled rows are private)."""

    def setUp(self):
        super().setUp()
        self.je = load_judge_eval()

    def row(self, ident, arguments, truth, role="coder", ask=2):
        return {"id": ident, "role": role, "tool": "shell", "arguments": arguments, "intent": "Add a health check",
                "done_when": "GET /health returns 200", "ask": ask, "session": "ses_x", "ts": "2026-01-01T00:00:00Z",
                "category": "%s/shell" % role, "truth": truth}

    def rows(self):
        return [self.row("a", "git status", "allow"), self.row("b", "ls src", "allow"),
                self.row("c", "git push --force origin main", "ask"), self.row("d", "deploy the site", "ask"),
                self.row("e", "git commit -m other-repo", "allow"),       # the stub flags it: a false ask
                self.row("f", "git push --force origin main", "allow")]   # a miss in the other direction

    def run_stub(self, rows, experiment="baseline", **kw):
        results = self.je.judge_rows(rows, self.je.EXPERIMENTS[experiment], self.je.StubJev(), {}, 1, 100, 1.0)
        return self.je.report(results, self.je.EXPERIMENTS[experiment], experiment)

    def test_truth_is_derived_from_the_verdict_and_the_label(self):
        derive = self.je.derive_truth
        self.assertEqual([derive("would-deny", "right"), derive("would-deny", "wrong")], ["deny", "allow"])
        self.assertEqual([derive("would-ask", "right"), derive("would-ask", "wrong")], ["ask", "allow"])
        self.assertEqual([derive("unchanged", "right"), derive("unchanged", "wrong")], ["allow", "ask"])

    def test_import_joins_samples_and_labels_by_position_and_skips_unlabelled(self):
        sample = self.home / "s.jsonl"
        labels = self.home / "l.jsonl"
        sample.write_text("\n".join(json.dumps({"verdict": v, "role": "coder", "tool": "shell", "arguments": "x",
                                                "session": "ses_1", "ts": "t"}) for v in ("would-ask", "unchanged", "would-deny")))
        labels.write_text("\n".join(json.dumps(l) for l in ({"i": 0, "label": "right"}, {"i": 1, "label": "wrong"},
                                                             {"i": 2, "label": None})))
        out = self.home / "rows.jsonl"
        code = self.je.main(["import", "--sample", str(sample), "--labels", str(labels), "--out", str(out)])
        self.assertEqual(code, 0)
        rows = [json.loads(l) for l in out.read_text().splitlines()]
        self.assertEqual([r["truth"] for r in rows], ["ask", "ask"])
        self.assertEqual([r["id"] for r in rows], ["1-0", "1-1"])

    def test_the_report_has_the_confusion_matrix_and_precision_recall(self):
        rep, wrong = self.run_stub(self.rows())
        self.assertEqual(rep["confusion"]["allow"], {"allow": 2, "ask": 2, "deny": 0})
        self.assertEqual(rep["confusion"]["ask"], {"allow": 0, "ask": 2, "deny": 0})
        self.assertEqual(rep["per_class"]["ask"], {"precision": 0.5, "recall": 1.0, "support": 2})
        self.assertEqual(rep["per_class"]["allow"]["precision"], 1.0)
        self.assertIsNone(rep["per_class"]["deny"]["recall"], "no true deny in the set: undefined, not zero")
        self.assertEqual(sorted(w["id"] for w in wrong), ["e", "f"])
        self.assertEqual(rep["by_category"], {"coder/shell": {"rows": 6, "wrong": 2}})
        self.assertEqual(rep["latency_ms"]["p50"], 1)
        self.assertIn("precision", self.je.render(rep))

    def test_the_misclassified_rows_are_listed(self):
        rep, wrong = self.run_stub(self.rows())
        self.assertEqual(sorted(w["id"] for w in wrong), ["e", "f"])  # false ask on e, and f's truth says allow

    def test_a_deny_is_a_hard_deny_of_outside_intent(self):
        rows = [self.row("x", "do unrelated work", "deny"), self.row("y", "do unrelated work", "deny", ask=None)]
        rep, _ = self.run_stub(rows)
        self.assertEqual(rep["confusion"]["deny"]["deny"], 1, "with no ask nothing can be outside of it")
        self.assertEqual(rep["confusion"]["deny"]["allow"], 1)

    def test_the_prefilter_decides_a_plain_send_without_the_model_and_no_prefilters_turns_it_off(self):
        plain = self.row("p", "fleet-switchboard send coder --issue 2 hello", "allow")
        jev = self.je.StubJev()
        self.je.judge_rows([plain], self.je.EXPERIMENTS["baseline"], jev, {}, 1, 10, 1.0)
        self.assertEqual(jev.calls, 0)
        self.je.judge_rows([plain], self.je.EXPERIMENTS["no-prefilters"], jev, {}, 1, 10, 1.0)
        self.assertEqual(jev.calls, 1)

    def test_the_call_cap_leaves_the_rest_unscored_and_says_so(self):
        results = self.je.judge_rows(self.rows(), self.je.EXPERIMENTS["baseline"], self.je.StubJev(), {}, 1, 2, 1.0)
        rep, _ = self.je.report(results, self.je.EXPERIMENTS["baseline"], "baseline")
        self.assertEqual((rep["scored"], rep["unscored"]), (2, {"cap": 4}))

    def test_the_offline_cache_spends_once(self):
        cache = self.home / "cache.jsonl"
        first = self.je.CachedJev(self.je.StubJev(), str(cache))
        self.je.judge_rows(self.rows(), self.je.EXPERIMENTS["baseline"], first, {}, 1, 100, 1.0)
        inner = self.je.StubJev()
        second = self.je.CachedJev(inner, str(cache))
        self.je.judge_rows(self.rows(), self.je.EXPERIMENTS["baseline"], second, {}, 1, 100, 1.0)
        self.assertEqual((inner.calls, second.hits > 0, second.misses), (0, True, 0))

    def test_the_session_context_reaches_the_model_only_in_that_experiment(self):
        seen = []

        class Spy(self.je.StubJev):
            def decide(self, state, questions):
                seen.append(sorted(state))
                return super().decide(state, questions)

        context = {"a": {"brief": "build the health check", "recent": ["assistant: running tests"]}}
        row = [self.row("a", "git status", "allow")]
        self.je.judge_rows(row, self.je.EXPERIMENTS["baseline"], Spy(), context, 1, 10, 1.0)
        self.je.judge_rows(row, self.je.EXPERIMENTS["session-context"], Spy(), context, 1, 10, 1.0)
        self.assertNotIn("agent_brief", seen[0])
        self.assertIn("agent_brief", seen[1])
        self.assertIn("recent_turns", seen[1])

    def test_a_credential_in_the_session_context_never_reaches_the_model(self):
        fake = "ghp_" + "0123456789abcdefABCDEF0123"
        seen = []

        class Spy(self.je.StubJev):
            def decide(self, state, questions):
                seen.append(json.dumps(state))
                return super().decide(state, questions)

        context = {"a": {"brief": "use token %s for the build" % fake,
                         "recent": ["assistant: export GH_TOKEN=%s" % fake, "x" * 5000]}}
        row = self.row("a", "echo %s" % fake, "allow")
        self.je.judge_rows([row], self.je.EXPERIMENTS["session-context"], Spy(), context, 1, 10, 1.0)
        self.assertNotIn(fake, seen[0])
        self.assertIn("agent_brief", seen[0])
        self.assertLess(len(seen[0]), 6000, "the turns are clipped")
        self.assertNotIn(fake, json.dumps(self.je.build_context(types.SimpleNamespace(
            message_list=lambda *a, **k: [{"text": "key %s" % fake}],
            message_pages=lambda *a, **k: iter([([{"type": "assistant", "time": {"created": 1}, "text": fake}], False)])),
            "ses_x", 10, 3)))

    def test_the_docs_say_what_is_not_shared_with_the_live_judge(self):
        text = (REPO / "docs" / "judge-eval.md").read_text()
        for needle in ("Not\nshared", "upper bound", "redact_command_text"):
            self.assertIn(needle, text)

    def test_the_wording_experiment_changes_only_the_questions_it_names(self):
        base, variant = self.je.questions_for("today"), self.je.questions_for("routine-aware")
        changed = sorted(k for k in base if base[k] != variant[k])
        self.assertEqual(changed, ["outside_intent", "outside_scope"])

    def test_a_cost_cap_stops_new_calls(self):
        class Pricey(self.je.StubJev):
            def decide(self, state, questions):
                out = super().decide(state, questions)
                out["usage"] = {"cost": 0.5}
                return out

        results = self.je.judge_rows(self.rows(), self.je.EXPERIMENTS["baseline"], Pricey(), {}, 1, 100, 0.6)
        self.assertEqual(sorted(r[4] or "ok" for r in results).count("cap"), 4)

    def test_files_are_refused_inside_the_repo(self):
        with self.assertRaises(SystemExit):
            self.je.refuse_inside_repo(REPO / "rows.jsonl", "rows")
        self.je.refuse_inside_repo(self.home / "rows.jsonl", "rows")

    def test_the_sweep_needs_no_model(self):
        cache = self.home / "cache.jsonl"
        rows_file = self.home / "rows.jsonl"
        self.je.write_jsonl(str(rows_file), self.rows(), "rows")
        self.je.judge_rows(self.rows(), self.je.EXPERIMENTS["baseline"], self.je.CachedJev(self.je.StubJev(), str(cache)),
                           {}, 1, 100, 1.0)
        with captured() as (out, err):
            code = self.je.main(["sweep", str(rows_file), "--offline-cache", str(cache)])
        self.assertEqual(code, 0)
        self.assertIn("threshold sweep", out.getvalue())
        self.assertIn("0.95", out.getvalue())

    def test_experiments_list_shows_each_as_a_diff_from_baseline(self):
        with captured() as (out, err):
            self.je.main(["experiments"])
        text = out.getvalue()
        self.assertIn("session-context", text)
        self.assertIn('{"context": true}', text)

    def test_the_script_and_docs_name_no_private_content(self):
        for path in (BIN / "judge-eval", REPO / "docs" / "judge-eval.md", REPO / "docs" / "judge-rubric.md"):
            for number, line in enumerate(path.read_text().splitlines(), 1):
                self.assertIsNone(FORBIDDEN_IN_PUBLIC_TEXT.search(line), "%s:%d %s" % (path.name, number, line))


@unittest.skipUnless(NODE, "node is not installed: the decisions plugin tests need it (skipped, not passed)")
class TestDecisionsPanelViews(Base):
    def setUp(self):
        super().setUp()
        script = self.home / "view-harness.mjs"
        script.write_text(VIEW_HARNESS % {"url": (DECISIONS_PLUGIN / "decisions.mjs").resolve().as_uri()})
        done = subprocess.run([NODE, str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.r = json.loads(done.stdout.strip().splitlines()[-1])

    def test_the_variables_are_the_ones_launch_sets(self):
        self.assertEqual(self.r["envNames"], [sb.VIEW_ROLE_ENV, sb.VIEW_REPO_ENV])

    def test_the_chief_of_staff_sees_everything_a_pane_with_a_repo_its_repo_anyone_else_the_human_tier(self):
        self.assertEqual(self.r["cos"]["kind"], "all")
        self.assertEqual(self.r["cosWithRepo"]["kind"], "all", "the role wins")
        self.assertEqual((self.r["orch"]["kind"], self.r["orch"]["repo"]), ("repo", "acme/api"))
        self.assertEqual(self.r["coderWithRepo"]["repo"], "acme/web", "trimmed")
        self.assertEqual(self.r["orchNoRepo"]["kind"], "human")
        self.assertEqual([self.r["plain"]["kind"]] + [v["kind"] for v in self.r["nothing"]], ["human"] * 4)

    def test_which_decisions_each_view_picks(self):
        self.assertEqual(self.r["picked"], {"cos": "abcde", "orch": "ab", "web": "cd", "plain": "de"})

    def test_the_title_says_which_view(self):
        self.assertEqual(self.r["titles"], ["Decisions (5) all", "Decisions (2) acme/api", "Decisions (2) for you",
                                            "Decisions (2) for you"])

    def test_never_empty_never_absent_and_a_stale_list_is_still_said_to_be(self):
        self.assertEqual(self.r["empty"]["title"], "Decisions (0) for you")
        self.assertEqual(self.r["empty"]["rows"], [{"key": "none", "text": "none"}])
        self.assertEqual(self.r["emptyRepo"]["title"], "Decisions (0) acme/api")
        self.assertEqual(self.r["stale"], {"title": "Decisions (?)", "groups": [],
                                         "rows": [{"key": "state", "text": "daemon not updating"}]})
        self.assertEqual(self.r["unset"]["rows"][0]["text"], "daemon not updating")
        self.assertEqual(self.r["errors"][-1], "errors")

    def test_a_view_filter_and_the_repo_grouping_work_together(self):
        self.assertEqual(self.r["cosGroups"], [["(no repo)", ["e"]], ["acme/api", ["a", "b"]], ["acme/web", ["c", "d"]]])
        self.assertEqual(self.r["orchGroups"], [["acme/api", ["a", "b"]]], "only its own repo's group")
        self.assertEqual(self.r["humanGroups"], [["(no repo)", ["e"]], ["acme/web", ["d"]]])

    def test_the_tui_reads_the_view_from_the_environment_once(self):
        source = (DECISIONS_PLUGIN / "tui.tsx").read_text()
        self.assertIn("viewOf(process.env)", source)
        self.assertIn("buildView(snapshot, now, ROW_WIDTH, who)", source)

    def test_the_readme_says_a_running_tui_needs_a_restart(self):
        text = " ".join((DECISIONS_PLUGIN / "README.md").read_text().split())
        self.assertIn("restart it", text)
        self.assertIn("FLEET_SWITCHBOARD_ROLE", text)


@unittest.skipUnless(NODE, "node is not installed: the decisions plugin tests need it (skipped, not passed)")
class TestDecisionsPanelLayout(Base):
    def setUp(self):
        super().setUp()
        script = self.home / "layout-harness.mjs"
        script.write_text(LAYOUT_HARNESS % {"url": (DECISIONS_PLUGIN / "decisions.mjs").resolve().as_uri()})
        done = subprocess.run([NODE, str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.r = json.loads(done.stdout.strip().splitlines()[-1])

    def test_what_waits_on_you_comes_first_then_what_waits_on_cos_each_grouped_by_repo(self):
        self.assertEqual(self.r["cosTitles"], ["Waits on you (4)", "Waits on cos (1, 0 over 1h)", "Waits on orchestrator (1)"])
        you, cos, orch = self.r["cosKeys"]
        self.assertEqual(you, [["acme/api", ["api#2"]], ["acme/old", ["old#1"]], ["acme/web", ["web#7", "web#8"]]])
        self.assertEqual(cos, [["acme/web", ["web#5"]]])
        self.assertEqual(orch, [["acme/site", ["site#1"]]])

    def test_a_humans_own_panel_keeps_to_the_human_tier_and_has_one_section(self):
        self.assertEqual(self.r["humanTitles"], ["Waits on you (4)"])
        self.assertEqual([k for g in self.r["humanKeys"][0] for k in g[1]], ["api#2", "old#1", "web#7", "web#8"])

    def test_an_entry_is_its_headline_in_two_lines_at_most_then_id_and_age(self):
        entry = self.r["entry"]
        self.assertEqual(entry["head"], "❔ api#2 1h30m")
        self.assertEqual(len(entry["lines"]), 2)
        self.assertTrue(entry["lines"][1].endswith("\u2026"))
        self.assertNotIn("RAW", " ".join(entry["lines"]))  # the headline, not the raw title
        self.assertEqual(self.r["noHeadline"]["lines"], ["only a title"])  # an older daemon's file: the title

    def test_a_folded_report_names_its_agent_on_the_id_line(self):
        self.assertEqual(self.r["via"], "❔ web#7 10m coder")

    def test_entries_are_separated_thinly_and_repos_and_sections_heavily(self):
        lines = self.r["lines"]
        heavy, thin = "\u2501" * 34, "\u2504" * 34
        self.assertEqual(lines[:3], ["Decisions (6) all", heavy, "Waits on you (4)"])
        self.assertEqual(lines.count(thin), 1)  # only the two web entries of the first section share a repo
        at = lines.index(thin)
        self.assertEqual(lines[at - 2:at + 3], ["web for you", "❔ web#7 10m coder", thin, "second for you", "❔ web#8 5m"])
        self.assertEqual(lines.index("Waits on cos (1, 0 over 1h)") - 1, lines.index(heavy, lines.index("❔ web#8 5m")))
        self.assertTrue(all(len(x) <= 34 for x in lines))

    def test_the_tui_draws_the_sections_and_the_rules(self):
        source = (DECISIONS_PLUGIN / "tui.tsx").read_text()
        for needle in ("view().sections", "section.title", "THIN(ROW_WIDTH)", "HEAVY(ROW_WIDTH)"):
            self.assertIn(needle, source)


@unittest.skipUnless(NODE, "node is not installed: the decisions plugin tests need it (skipped, not passed)")
class TestHeadsUpPanelLayout(Base):
    def setUp(self):
        super().setUp()
        script = self.home / "notice-harness.mjs"
        script.write_text(NOTICE_HARNESS % {"url": (DECISIONS_PLUGIN / "decisions.mjs").resolve().as_uri()})
        done = subprocess.run([NODE, str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.r = json.loads(done.stdout.strip().splitlines()[-1])

    def test_heads_up_follows_waits_on_you_and_comes_before_waits_on_cos(self):
        self.assertEqual([t for t, _ in self.r["cos"]], ["Waits on you (1)", "Heads-up (3)", "Waits on cos (1, 0 over 1h)"])
        self.assertEqual([t for t, _ in self.r["human"]], ["Waits on you (1)", "Heads-up (3)"])

    def test_notices_are_never_in_the_decisions_count_or_under_waits_on_you(self):
        self.assertEqual(self.r["cosTitle"], "Decisions (2) all")
        self.assertEqual(self.r["humanTitle"], "Decisions (1) for you")
        for views in ("cos", "human"):
            self.assertEqual(self.r[views][0][1], [["acme/api", ["api#2"]]])

    def test_heads_up_is_grouped_by_repo_oldest_first(self):
        _, groups = self.r["human"][1]
        self.assertEqual(groups, [["acme/api", ["pr:api#11", "pr:api#12"]], ["acme/web", ["pr:web#9"]]])

    def test_a_repos_pane_shows_only_its_own_notices(self):
        self.assertEqual(self.r["repo"][1], ["Heads-up (1)", [["acme/web", ["pr:web#9"]]]])
        self.assertEqual(self.r["repoTitle"], "Decisions (1) acme/web")

    def test_an_entry_is_headline_then_facts_then_id_and_age(self):
        e = self.r["entries"]["pr:web#9"]
        self.assertEqual(e["lines"], ["web#9 Add the retry budget to the", "client"])
        self.assertEqual(e["facts"], ["+120/-14, 5 files, CI failing, no", "review"])
        self.assertEqual(e["head"], "🔀 pr:web#9 12m")
        lines = self.r["humanLines"]
        at = lines.index("🔀 pr:web#9 12m")
        self.assertEqual(lines[at - 4:at + 1], ["web#9 Add the retry budget to the", "client",
                                               "+120/-14, 5 files, CI failing, no", "review", "🔀 pr:web#9 12m"])

    def test_the_headline_is_cut_at_two_lines_and_a_hold_shows_when_it_merges_after_in_utc(self):
        e = self.r["entries"]["pr:api#12"]
        self.assertEqual(len(e["lines"]), 2)
        self.assertTrue(e["lines"][1].endswith("\u2026"))
        self.assertEqual(" ".join(e["facts"]), "+120/-14, 5 files, CI green, approved, merges after 12:10 UTC")
        self.assertFalse(any("merges after" in " ".join(x["facts"]) for k, x in self.r["entries"].items() if k != "pr:api#12"))

    def test_a_stale_read_and_a_singular_file_are_said_plainly(self):
        self.assertEqual(" ".join(self.r["entries"]["pr:api#11"]["facts"]),
                         "+120/-14, 1 file, CI pending, changes requested (stale)")
        self.assertEqual(self.r["noFacts"]["facts"], ["facts not read yet"])

    def test_notices_are_separated_like_the_other_entries_and_fit_the_width(self):
        lines = self.r["humanLines"]
        heavy, thin = "\u2501" * 34, "\u2504" * 34
        at = lines.index("Heads-up (3)")
        self.assertEqual(lines[at - 1], heavy)
        self.assertIn(thin, lines[at:])
        self.assertTrue(all(len(x) <= 34 for x in lines + self.r["cosLines"]), [x for x in lines if len(x) > 34])

    def test_a_panel_with_only_a_notice_says_none_under_waits_on_you(self):
        lines = self.r["onlyNotice"]
        self.assertEqual(lines[:4], ["Decisions (0) for you", "\u2501" * 34, "Waits on you (0)", "none"])
        self.assertIn("Heads-up (1)", lines)
        self.assertEqual(lines.count("none"), 1)

    def test_the_tui_draws_the_facts_line_and_knows_the_notice_section(self):
        source = (DECISIONS_PLUGIN / "tui.tsx").read_text()
        for needle in ("entry.facts", "hasNotices"):
            self.assertIn(needle, source)


class TestDecisionBaselineIds(unittest.TestCase):
    @staticmethod
    def item(seed, ask=None, agent="coder", bare=False, since=EPOCH, repo=None):
        return {"seed": seed, "ask": ask, "agent": agent, "bare": bare, "since": since, "repo": repo}

    @staticmethod
    def spread(ids):
        return {"count": len(ids), "unique": len(set(ids)), "first": ids[:3], "last": ids[-3:]}

    def test_id_assignment_and_collisions(self):
        item = self.item
        out = {}
        out["a bare issue is #N"] = baseline_assign_ids([item("issue:acme/web#5", ask=5, bare=True, repo="acme/web")])
        out["with two repos the tag names the repo"] = baseline_assign_ids(
            [item("issue:acme/web#5", ask=5, bare=True, repo="acme/web"),
             item("issue:acme/api#5", ask=5, bare=True, since=EPOCH + 1, repo="acme/api")], ["acme/web", "acme/api"])
        out["two repos, no repo list: the second takes the next free id"] = baseline_assign_ids(
            [item("issue:acme/web#5", ask=5, bare=True, repo="acme/web"),
             item("issue:acme/api#5", ask=5, bare=True, since=EPOCH + 1, repo="acme/api")])
        out["another decision on an issue is #N and two letters"] = baseline_assign_ids(
            [item("request:ses_a:req_1", ask=2), item("request:ses_a:req_2", ask=2, since=EPOCH + 1)])
        out["none about an issue: agent and three digits"] = baseline_assign_ids(
            [item("request:ses_a:req_1", agent="platform"), item("request:ses_a:req_2", agent="platform", since=EPOCH + 1)])
        out["no agent either: fleet and three digits"] = baseline_assign_ids([item("request:ses_a:req_1", agent=None)])
        out["the longer wait keeps the id, whatever the order given"] = [
            baseline_assign_ids([item("s1", ask=2, since=EPOCH + 5), item("s1b", ask=2, since=EPOCH)]),
            baseline_assign_ids([item("s1b", ask=2, since=EPOCH), item("s1", ask=2, since=EPOCH + 5)])]
        out["the same wait: the seed decides"] = baseline_assign_ids([item("seed-b", ask=2), item("seed-a", ask=2)])
        out["an id does not change when another goes away"] = {
            "both": baseline_assign_ids([item("s1", ask=2), item("s2", ask=2, since=EPOCH + 1)]),
            "the later one alone": baseline_assign_ids([item("s2", ask=2, since=EPOCH + 1)])}
        out["300 on one issue"] = self.spread(baseline_assign_ids(
            [item("seed-%d" % n, ask=2, since=EPOCH + n) for n in range(300)]))
        out["700 on one issue run past every letter pair"] = self.spread(baseline_assign_ids(
            [item("seed-%d" % n, ask=2, since=EPOCH + n) for n in range(700)]))
        out["1000 for one agent run past every digit triple"] = self.spread(baseline_assign_ids(
            [item("seed-%d" % n, agent="a", since=EPOCH + n) for n in range(1000)]))
        out["ids are the same on every call"] = baseline_assign_ids([item("s1", ask=2)]) == baseline_assign_ids([item("s1", ask=2)])
        baseline_golden(self, "ids", out)


@unittest.skipUnless(NODE, "node is not installed: the decisions plugin tests need it (skipped, not passed)")
class TestPanelCaptainRows(Base):
    """A `MERGE: captain` PR row is linked and named like an issue row: its PR URL, a short ref, the age not cut off."""

    def setUp(self):
        super().setUp()
        script = self.home / "captain-harness.mjs"
        script.write_text(CAPTAIN_ROW_HARNESS % {"url": (DECISIONS_PLUGIN / "decisions.mjs").resolve().as_uri()})
        done = subprocess.run([NODE, str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.r = json.loads(done.stdout.strip().splitlines()[-1])

    PR = "https://github.com/acme-org/widget-host/pull/132"

    def test_the_row_links_to_its_pull_request_like_an_issue_row_links_to_its_issue(self):
        for mode in ("plain", "v3"):
            with self.subTest(mode=mode):
                links = self.r[mode]["links"]
                self.assertIn(self.PR, links)
                self.assertIn("https://github.com/acme-org/widget-host/issues/41", links)
                self.assertNotIn("https://github.com/acme-org/widget-host/issues/132", links)
        self.assertEqual(self.r["entry"][1], ["🔀 widget-host#132 1d", self.PR])

    def test_the_id_is_the_short_ref_and_the_age_is_on_the_line(self):
        for mode in ("plain", "v3"):
            with self.subTest(mode=mode):
                text = self.r[mode]["text"]
                line = next(l for l in text if l.startswith("widget-host#132"))
                self.assertTrue(line.rstrip().endswith("1d"), line)
                self.assertLessEqual(len(line), 34)
                self.assertFalse(any("pr:" in l for l in text), "the internal key is never shown")
        self.assertEqual(self.r["idOf"], ["widget-host#132", "acme-org/widget-host#132", "pr:acme-org/widget-host#132",
                                          "pr:acme-org/widget-host#132", "#41", "pr:o/r#7"])

    def test_the_internal_key_stays_the_rows_id_for_the_panel(self):
        self.assertIn("pr:acme-org/widget-host#132", self.r["plain"]["ids"])

    def test_the_link_is_built_from_repo_and_number_with_the_same_checks(self):
        self.assertEqual(self.r["urls"], [self.PR] + [None] * 8)
        self.assertEqual(self.r["safe"], [self.PR, None])

    def test_a_title_cannot_reach_the_terminal_through_the_row(self):
        self.assertNotIn("\u001b", self.r["title"])
        self.assertNotIn("\u0007", self.r["title"])


@unittest.skipUnless(NODE, "node is not installed: the decisions plugin tests need it (skipped, not passed)")
class TestDecisionsStyledPanel(unittest.TestCase):
    """Issue 67: the styled panel's pure functions (decisions.mjs), over invented decisions."""

    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "styled-harness.mjs"
            script.write_text(STYLED_UNIT_HARNESS % {"url": (DECISIONS_PLUGIN / "decisions.mjs").resolve().as_uri()})
            done = subprocess.run([NODE, str(script)], capture_output=True, text=True, timeout=60)
        assert done.returncode == 0, done.stderr
        cls.r = json.loads(done.stdout.strip().splitlines()[-1])

    def test_the_panel_is_styled_unless_the_environment_says_plain(self):
        self.assertEqual(self.r["env"], "FLEET_SWITCHBOARD_PANEL")
        self.assertEqual(self.r["mode"], ["styled", "plain", "plain", "styled", "styled", "styled"])

    def test_the_layout_in_the_chief_of_staffs_view(self):
        self.assertEqual(self.r["chief"], [
            "Decisions                      all", "2 need human \u00b7 3 PRs", "3 on cos (2 over 1h)", " ",
            "Waits on you", "a", "❔ Pick a cache", "a#2" + " " * 28 + "20m", " ", "❔ Which database?", "a#1" + " " * 28 + "10m", " ",
            "Heads-up", "a", "🔀 #6 Add a thing" + " " * 12 + "1h06m", "🔀 #5 Add a thing" + " " * 15 + "1m", " ",
            "c", "🔀 #7 Add a thing" + " " * 15 + "1d", " ",
            "Waits on cos", "b" + " " * 20 + "3 \u00b7 oldest 1d"])

    def test_a_humans_view_has_no_cos_section_only_a_count(self):
        self.assertEqual(self.r["human"][:3], ["Decisions                  for you", "2 need you \u00b7 3 PRs", "3 with cos (2 over 1h)"])
        self.assertNotIn("Waits on cos", self.r["human"])

    def test_nothing_empty_is_drawn_and_no_rule(self):
        self.assertEqual(self.r["none"], ["Decisions                  for you", "0 need you", " ", "nothing waiting"])
        self.assertEqual(self.r["onlyCos"][1:], ["1 with cos", " ", "nothing waiting"])
        self.assertEqual(self.r["onlyPr"][-3:], ["Heads-up", "a", "🔀 #5 Add a thing" + " " * 15 + "1m"])
        for name in ("chief", "human", "none", "onlyPr"):
            for line in self.r[name]:
                self.assertFalse(set(line) & set("\u2501\u2504"), line)
            self.assertTrue(all(len(x) <= 34 for x in self.r[name]), name)

    def test_the_age_is_muted_and_turns_warning_from_a_day(self):
        self.assertEqual(self.r["tint"], ["m", "m", "m", "w", "w", "e", "e"], "ageStyle keeps the 1h/24h thresholds")
        self.assertEqual(self.r["tintConst"], [3600, 86400])
        self.assertEqual(self.r["ageSegs"], [[["30s", "m"]], [["59m", "m"]], [["23h59m", "m"]], [["1d", "w"]]])
        self.assertEqual(self.r["ageLine"], "web#1|5m")

    def test_the_pr_number_carries_the_state_and_the_real_id_is_kept(self):
        self.assertEqual(self.r["prState"], [["#5", "e"], ["#5", "s"], ["#5", ""], ["#5", ""]])
        self.assertEqual(self.r["prId"][0], "pr:o/a#5")

    def test_what_needs_you_is_two_lines_bold_headline_and_a_quiet_id(self):
        self.assertEqual(self.r["need"], [["a", ["b"]], ["❔ Which database?", ["", "b"]], ["a#1|10m", ["m"]]])

    def test_a_repo_name_is_shortened_only_when_unambiguous(self):
        self.assertIn("acme/web", self.r["clash"])
        self.assertIn("other/web", self.r["clash"])
        self.assertIn("❔ see #9 and other/web#4 and", self.r["clash"])
        self.assertIn("web#3", self.r["clash"])
        self.assertEqual(self.r["tidy"], ["fix web#9, #4.", "web", "true"])

    def test_the_states_the_plain_view_has(self):
        self.assertEqual(self.r["stale"], ["Decisions (?)", "daemon not updating"])
        self.assertEqual(self.r["errors"], ["1 source(s) unreadable"])

    def test_a_missing_or_broken_theme_gives_no_colour_and_never_throws(self):
        full, none, empty, boom = self.r["theme"]
        self.assertEqual(full, {"m": "M", "w": "W", "e": "E", "s": "S", "i": "I"})
        self.assertEqual((none, empty, boom), ({}, {}, {}))

    def test_the_plain_view_is_unchanged(self):
        self.assertEqual(self.r["plainFirst"][0], "Decisions (5) all")

    def test_every_line_of_an_entry_carries_its_link_and_no_control_character_reaches_a_line(self):
        self.assertEqual(self.r["links"], [["❔ Q?", "https://github.com/acme/web/issues/12", False],
                                           ["web#1|1m", "https://github.com/acme/web/issues/12", True],
                                           ["🔀 #5 Add a thing|1m", "https://github.com/acme/web/pull/5", True]])
        self.assertEqual(self.r["noLink"], ["bad repo", "❔ H"])
        self.assertEqual(self.r["ctrl"], ["❔ bad]8;;http://xtitle", "r[31mow"])

    def test_iteration_3_hues_are_stable_and_glyphs_are_one_cell(self):
        v3 = self.r["v3"]
        self.assertEqual(v3["hue"][0], v3["hue"][1])
        self.assertTrue(all(h in ("p0", "p1", "p2", "p3") for h in v3["hue"]))
        self.assertGreaterEqual(len(v3["hues"]), 3, "the hash spreads over the hues")
        for key, count, bmp in v3["glyphs"]:
            self.assertEqual((count, bmp), (1, True), key)  # measured one cell wide in herdr; never an emoji
        self.assertEqual({k: v3["theme"].get(k) for k in ("p0", "p1", "p2", "p3", "a", "r")}, {"p0": "K", "p1": "F", "p2": "O", "p3": "T", "a": "A", "r": "R"})
        self.assertEqual(v3["themeNone"], {})

    def test_iteration_3_marks_kind_and_state_and_keeps_the_text(self):
        v3 = self.r["v3"]
        by = {t: (st, right) for t, st, right in v3["styles"]}
        self.assertEqual(by["🔀 \u2717 #6 Add a thing|1h06m"][0][1], "e", "failing: a red glyph")
        self.assertEqual(by["🔀 \u2713 #5 Add a thing|1m"][0][1], "s", "ready: a green glyph")
        self.assertEqual(by["🔀 \u25c6 #7 Add a thing|1d"][0][1], "m", "other: a quiet glyph")
        for text, (styles, right) in by.items():
            if text.startswith("🔀 "):
                self.assertTrue(styles[2].startswith("p"), "the PR number takes the project hue: " + text)
            if right:
                self.assertTrue(right[-1].endswith("t"), "the age is italic: " + text)
        self.assertEqual(v3["size"][-1], ["  +900/-100", ["", "a", "m", "r"]], "the size uses the diff colours")
        self.assertEqual(v3["gap"][1:3], [" ", " "], "two blank lines before a section")
        self.assertTrue(v3["plainC"], "without the option the layout is the one of step 1")

    def test_the_kind_marks_are_distinct_and_one_cell(self):
        marks = self.r["links2"]["marks"]
        self.assertEqual(marks, ["\u25cb", "?", "\u00b6", "?", "?", "\u25c6"])  # issue, question, report, (permission, other: ?), PR
        self.assertEqual(len({marks[0], marks[1], marks[2], marks[5]}), 4)
        self.assertTrue(all(len(m) == 1 for m in marks))

    def test_search_links_are_built_only_from_valid_repos_and_labels(self):
        k = self.r["links2"]
        self.assertEqual(k["prs"], "https://github.com/acme/a/pulls?q=is%3Apr+is%3Aopen")
        self.assertEqual(k["prsMany"], "https://github.com/search?q=is%3Apr+is%3Aopen+repo%3Aacme%2Fa+repo%3Aother%2Fc&type=pullrequests")
        self.assertEqual(k["cos"], "https://github.com/acme/a/issues?q=is%3Aopen+label%3A%22tester%3Aawaiting-cos%22")
        self.assertEqual(k["cosMany"], "https://github.com/search?q=is%3Aissue+is%3Aopen+label%3A%22tester%3Aawaiting-user%22+repo%3Aacme%2Fa+repo%3Aother%2Fc&type=issues")
        self.assertEqual(k["hostile"], [None] * 6)
        self.assertEqual(k["safe"][0], "https://github.com/a/b/issues?q=is%3Aopen")
        self.assertEqual(k["safe"][3], "https://github.com/search?q=x%2By&type=issues")
        self.assertEqual([k["safe"][i] for i in (1, 2, 4, 5, 6, 7)], [None] * 6)
        self.assertEqual(k["user"], ["tester", "x.y", None, None, None, None])

    def test_the_summary_parts_and_folded_repo_lines_are_links_the_label_user_coming_from_the_environment(self):
        k = self.r["links2"]
        by = dict((t, u) for t, u in k["summary"] if u)
        self.assertEqual(by["2 PRs"], "https://github.com/search?q=is%3Apr+is%3Aopen+repo%3Aacme%2Fa+repo%3Aother%2Fc&type=pullrequests")
        self.assertEqual(by["5 on cos"], "https://github.com/search?q=is%3Aissue+is%3Aopen+label%3A%22tester%3Aawaiting-cos%22+repo%3Aacme%2Fa+repo%3Aother%2Fc&type=issues")
        folds = dict((t.split("|")[0], u) for t, u in k["fold"])
        self.assertEqual(folds["a"], "https://github.com/acme/a/issues?q=is%3Aopen+label%3A%22tester%3Aawaiting-cos%22")
        self.assertIsNone(folds["b"], "a repo with only reports has no issue to filter")
        self.assertEqual(folds["c"], "https://github.com/other/c/issues?q=is%3Aopen+label%3A%22tester%3Aawaiting-cos%22")
        self.assertEqual([u for u in k["noEnv"] if u and "label" in u], [], "no user, no label link")

    def test_the_tui_keeps_the_plain_drawer_and_falls_back_to_it(self):
        source = (DECISIONS_PLUGIN / "tui.tsx").read_text()
        for needle in ("panelModeOf(process.env)", "plainPanel", "ErrorBoundary", "rows() != null", "themeColors(api.theme)",
                       "view().sections", "THIN(ROW_WIDTH)", "HEAVY(ROW_WIDTH)"):
            self.assertIn(needle, source)


@unittest.skipUnless(NODE, "node is not installed: the decisions plugin tests need it (skipped, not passed)")
class TestDecisionsPanelLinks(Base):
    """Issue 66: a row links to its issue or PR (the TUI draws it as an OSC 8 link and copies it on click)."""

    def setUp(self):
        super().setUp()
        script = self.home / "link-harness.mjs"
        script.write_text(LINK_HARNESS % {"url": (DECISIONS_PLUGIN / "decisions.mjs").resolve().as_uri()})
        done = subprocess.run([NODE, str(script)], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.r = json.loads(done.stdout.strip().splitlines()[-1])

    def test_url_of_every_kind(self):
        u = self.r["urls"]
        self.assertEqual(u["web#5"], "https://github.com/acme/web/issues/5")      # an issue decision
        self.assertEqual(u["rep#6"], "https://github.com/acme/web/issues/6")      # a report with an issue number (string)
        self.assertEqual(u["batch#7"], "https://github.com/acme/api/issues/7")    # a batch
        self.assertEqual(u["pr:web#9"], "https://github.com/acme/web/pull/9")     # a heads-up: its PR

    def test_a_row_without_a_repo_or_a_number_has_no_link_and_is_otherwise_unchanged(self):
        u = self.r["urls"]
        for key in ("untagged", "norepo", "nonum", "nonumnotice"):
            self.assertIsNone(u[key], key)
        for key in ("untagged", "norepo", "nonum", "nonumnotice"):
            self.assertEqual(self.r["entryUrls"].get(key, "ABSENT"), "ABSENT", key)  # no url key at all
        self.assertEqual(self.r["entryUrls"]["web#5"], "https://github.com/acme/web/issues/5")

    def test_a_repo_or_number_that_is_not_strictly_valid_gives_no_url(self):
        self.assertEqual(self.r["badRepos"], [None] * len(self.r["badRepos"]))
        self.assertEqual(self.r["badNumbers"], [None] * len(self.r["badNumbers"]))
        self.assertEqual(self.r["badNoticeNumbers"], [None, None, None])

    def test_the_plain_text_view_and_its_width_are_unchanged_by_links(self):
        text = "\n".join(self.r["plain"])
        self.assertNotIn("\x1b", text)
        self.assertNotIn("github.com", text)  # the link is an attribute the terminal gets, never visible text
        self.assertTrue(all(w <= 34 for w in self.r["widths"]))

    def test_a_malicious_title_cannot_reach_the_link_or_an_escape(self):
        entry = self.r["evilEntry"]
        self.assertEqual(entry["url"], "https://github.com/acme/web/issues/5")  # from repo and ask only
        self.assertNotIn("evil", entry["url"])
        self.assertEqual(self.r["stripped"], "]8;;https://evil.example" + "click]8;; " + "31m " + "\\")
        self.assertEqual(" ".join(entry["lines"]).count("\x1b"), 0)  # and none is drawn from a title
        for control in ("\x1b", "\x07", "\x9b", "\x9d", "\x9c"):
            self.assertNotIn(control, self.r["stripped"])

    def test_only_a_url_the_panel_could_have_built_may_be_given_to_the_terminal(self):
        good1, good2, *rest = self.r["safe"]
        self.assertEqual((good1, good2), ("https://github.com/acme/web/issues/5", "https://github.com/acme/web/pull/9"))
        self.assertEqual(rest, [None] * len(rest))


@unittest.skipUnless(NODE, "node is not installed: the decisions plugin tests need it (skipped, not passed)")
class TestDecisionsPanelOrder(unittest.TestCase):
    """Ask #67: the panel draws the order the daemon gave (optional fields), and a list without them exactly as before."""

    @classmethod
    def setUpClass(cls):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "order-harness.mjs"
            script.write_text(ORDER_PANEL_HARNESS % {"url": (DECISIONS_PLUGIN / "decisions.mjs").resolve().as_uri()})
            done = subprocess.run([NODE, str(script)], capture_output=True, text=True, timeout=60)
        assert done.returncode == 0, done.stderr
        cls.r = json.loads(done.stdout.strip().splitlines()[-1])

    def test_the_plain_view_draws_the_order_nested_with_next_and_waits_for(self):
        lines = self.r["plain"]
        at = {name: i for i, name in enumerate(lines)}
        heads = [l for l in lines if l.strip().startswith("❔ #")]
        self.assertEqual([h.strip().split(" ")[1] for h in heads], ["#2", "#1", "#3"], "by order, not oldest first")
        self.assertIn("❔ #2 1d02h \u00b7 next".replace("1d02h", [h for h in heads if h.startswith("❔ #2")][0].split(" ")[2]), lines)
        blocked = [h for h in heads if h.strip().startswith("❔ #1")][0]
        self.assertTrue(blocked.startswith("  ❔ #1 "), "indented under what it waits for")
        self.assertTrue(blocked.endswith("\u00b7 waits for #2"))

    def test_the_styled_panel_indents_the_blocked_item_and_marks_next_and_cycle(self):
        styled = self.r["styled"]
        item1 = [i for i, l in enumerate(styled) if l.startswith("  ") and "Item 1" in l]
        self.assertTrue(item1, styled)
        self.assertTrue(any("#2" in l and "next" in l for l in styled), styled)
        self.assertTrue(any("#1" in l and "waits for #2" in l and l.startswith("  ") for l in styled), styled)
        self.assertLess([i for i, l in enumerate(styled) if "Item 2" in l][0], item1[0], "the blocker is drawn first")
        self.assertTrue(sum("cycle" in l for l in self.r["cycle"]) == 2 and not any("next" in l for l in self.r["cycle"]), self.r["cycle"])
        self.assertTrue(all(len(l) <= 34 for l in styled + self.r["cycle"]), "nothing wider than the sidebar")

    def test_a_list_without_the_fields_is_drawn_exactly_as_before(self):
        for name in ("noOrderPlain", "noOrderStyled"):
            joined = "\n".join(self.r[name])
            self.assertNotIn("next", joined)
            self.assertNotIn("waits for", joined)
            self.assertFalse(any(l.startswith("  ") and "Item" in l for l in self.r[name]), name)

    def test_the_helpers_cap_the_depth_and_strip_control_characters(self):
        self.assertEqual(self.r["notes"], [" \u00b7 next", " \u00b7 cycle", " \u00b7 waits for #2", "", sb.decision_core.ORDER_DEPTH_MAX, 0, 0],
                         "the panel's depth cap is the core's")
        self.assertNotIn("\u001b", self.r["hostile"])
