"""Test classes moved out of bin/test-switchboard (text unchanged): cases_14."""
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


class TestJanitorLiveKeeps(Base):
    """Ask #932: the janitor keeps what a live agent owns, uses or touched (the registry, the access time, a file a live process holds open), and every doubt
    keeps. Fixture directories and fakes for the registry, the clock and the open-file check only: the real temp directory is never read. Each entry here is one
    the old rule (modification and change time only) would have removed."""

    def setUp(self):
        super().setUp()
        self.world = World(self, agents=("coder",), config={})
        self.jan = sb.load_disk_janitor()
        self.temp = self.home / "jtmp"
        self.temp.mkdir()
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "temp_janitor": {"dir": str(self.temp)}})
        self.world.clock.t = time.time() + 10 * 86400   # a change time cannot be set back: the clock moves forward instead
        self.now = self.world.clock.now()
        (self.world.state / "state-marker.json").write_text("{}")
        self.open_paths = []
        self.open_timeouts = []
        self.lsof_code = 0
        self.lsof_error = None
        self.world.add_agent("cos", fleet={"role": "chief-of-staff"})
        os.environ["HERDR_PANE_ID"] = self.world.panes["cos"]

    def routed(self, argv, **kwargs):
        if argv[0] == "lsof":
            if "-d" in argv:
                return subprocess.CompletedProcess(argv, 0, "p1\nfcwd\nn/\n", "")
            self.open_timeouts.append(kwargs.get("timeout"))
            if self.lsof_error:
                raise self.lsof_error
            if self.lsof_code:
                return subprocess.CompletedProcess(argv, self.lsof_code, "", "")
            return subprocess.CompletedProcess(argv, 0, "p1\n" + "".join("fx\nn%s\n" % p for p in self.open_paths), "")
        return self.world.route(argv, **kwargs)

    def old(self, name, days=10, directory=False, atime_days=None):
        path = self.temp / name
        if directory:
            path.mkdir()
            (path / "inner.txt").write_text("x")
        else:
            path.write_text("x")
        stamp = self.now - days * 86400
        read = self.now - (days if atime_days is None else atime_days) * 86400
        for p in ([path / "inner.txt"] if directory else []) + [path]:
            os.utime(str(p), (read, stamp))
        return path

    def apply(self):
        with captured() as (out, err):
            code = sb.main(janitor_review(self, ["--apply"]), runner=self.routed, now=self.world.clock.now, socket_call=self.world.herdr.socket)
        self.assertEqual(code, 0, err.getvalue())
        return out.getvalue()

    def registry(self, agents=None, retired=None):
        (self.world.state / sb.PANE_HEALTH_FILE).write_text(json.dumps({"agents": agents or {}, "states": {}, "missing": {}}))
        (self.world.state / sb.RETIRED_FILE).write_text(json.dumps(retired or {}))

    def test_s1_an_entry_a_live_or_recently_retired_agent_owns_is_kept(self):
        tmpdir = self.old("live", directory=True)              # the agent's own TMPDIR
        holds = self.old("holds-a-cwd", directory=True)                # it contains the agent's working directory
        (holds / "work").mkdir()
        recent = self.old("retired-recently", directory=True)          # a retired agent's working directory, retired 2 days ago
        stale = self.old("retired-long-ago", directory=True)           # retired 20 days ago: the registry no longer holds it
        self.registry({"live": {"cwd": str(holds / "work"), "session": "ses_a"}},
                      {"gone": {"at": self.now - 2 * 86400, "session": "ses_b", "record": {"cwd": str(recent)}},
                       "older": {"at": self.now - 20 * 86400, "session": "ses_c", "record": {"cwd": str(stale)}}})
        with mock.patch.object(sb, "agent_tmp_root", lambda config: self.temp):
            out = self.apply()
        for kept in (tmpdir, holds, recent):
            self.assertTrue(kept.exists(), kept.name)
        names = [n for n, _ in sb.janitor_agent_roots(self.world.engine, self.now, 7)]
        self.assertIn("gone", names)
        self.assertNotIn("older", names, "retired past the janitor's own day limit: no longer held by the registry")
        self.assertIn("kept live: it is, holds or sits inside", out)
        # an entry that sits INSIDE an agent's directory
        inside = self.old("sits-inside", directory=True)
        self.registry({"live": {"cwd": str(self.temp), "session": "ses_a"}})
        self.apply()
        self.assertTrue(inside.exists())

    def test_s1_the_one_function_is_the_only_reader_of_the_agent_list(self):
        entry = self.old("owned-by-the-fake", directory=True)
        seen = []

        def fake(engine, now, days):
            seen.append(days)
            return [("fake-agent", str(entry))]
        with mock.patch.object(sb, "janitor_agent_roots", fake):
            self.apply()
        self.assertTrue(entry.exists())
        self.assertEqual(seen[0], 7)

    def test_s2_a_read_keeps_an_entry_and_a_clock_decides(self):
        read = self.old("read-yesterday.log", atime_days=1)
        untouched = self.old("untouched.log")
        self.apply()
        self.assertTrue(read.exists(), "10 days by modification, 1 day by access")
        self.assertFalse(untouched.exists())
        directory = self.old("dir-read-yesterday", directory=True, atime_days=1)
        self.apply()
        self.assertTrue(directory.exists(), "a file read inside a directory keeps the directory")

    def test_s2_a_directorys_own_access_time_is_not_counted(self):
        plain = self.old("listed-only", directory=True)
        os.utime(str(plain), (self.now, self.now - 10 * 86400))   # only the directory's own access time is new (listing it does that)
        (plain / "inner.txt").touch()
        os.utime(str(plain / "inner.txt"), (self.now - 10 * 86400,) * 2)
        self.apply()
        self.assertFalse(plain.exists())

    def test_s3_a_file_a_live_process_has_open_keeps_its_entry(self):
        held = self.old("held-open", directory=True)
        free = self.old("not-open", directory=True)
        self.open_paths = [str(held / "inner.txt"), "/somewhere/else"]
        out = self.apply()
        self.assertTrue(held.exists())
        self.assertFalse(free.exists())
        self.assertIn("kept held-open: a live process has a file of it open", out)

    def test_s7_every_doubt_keeps_and_the_pass_ends_in_time(self):
        unreadable_registry = self.old("registry-doubt", directory=True)
        (self.world.state / sb.PANE_HEALTH_FILE).write_text("{not json")
        out = self.apply()
        self.assertTrue(unreadable_registry.exists())
        self.assertIn("pane-health.json cannot be read", out)
        self.registry()
        atime = self.old("atime-doubt")
        with mock.patch.object(self.jan, "_atime", side_effect=OSError("no atime")):
            self.apply()
        self.assertTrue(atime.exists())
        timeout = self.old("open-check-timeout", directory=True)
        self.lsof_error = subprocess.TimeoutExpired(["lsof"], 30)
        out = self.apply()
        self.assertTrue(timeout.exists())
        self.assertIn("did not finish", out)
        self.lsof_error = None
        self.apply()
        self.assertFalse(timeout.exists(), "with every source readable and nothing holding it, the same entry goes")

    def test_s7_a_registry_that_raises_anything_keeps_the_entry(self):
        entry = self.old("registry-raises", directory=True)
        with mock.patch.object(sb, "janitor_agent_roots", side_effect=RuntimeError("boom")):
            out = self.apply()
        self.assertTrue(entry.exists())
        self.assertIn("agent registry cannot be read", out)

    def test_s7_the_open_file_check_is_bounded_and_every_failure_of_it_keeps(self):
        entry = self.old("open-check-fails", directory=True)
        self.lsof_code = 2
        out = self.apply()
        self.assertTrue(entry.exists())
        self.assertIn("the open-file check failed", out)
        self.assertEqual(set(self.open_timeouts), {sb.JANITOR_OPEN_SECONDS})
        self.lsof_code = 0
        with mock.patch.object(sb, "JANITOR_OPEN_SECONDS", -1):   # the resolving of the list is bounded too
            self.open_paths = ["/x"]
            out = self.apply()
        self.assertTrue(entry.exists())
        self.assertIn("resolving the open-file list took longer", out)

    def test_s7_an_access_time_that_cannot_be_read_inside_a_directory_keeps_it(self):
        entry = self.old("inner-atime-doubt", directory=True)
        real = self.jan._atime
        with mock.patch.object(self.jan, "_atime", lambda info: (_ for _ in ()).throw(OSError("x")) if info.st_size == 1 and info.st_mode & 0o100000 else real(info)):
            self.apply()
        self.assertTrue(entry.exists())

    def test_s7_a_retired_entry_with_a_time_that_cannot_be_read_counts_as_recent(self):
        self.registry({}, {"odd": {"at": "yesterday", "session": "ses_x", "record": {"cwd": str(self.temp / "odd-cwd")}}})
        self.assertIn("odd", [n for n, _ in sb.janitor_agent_roots(self.world.engine, self.now, 7)])

    def test_s4_the_records_in_doubt_are_read_as_doubt(self):
        for text in ("{" , json.dumps({"rule": ["not", "scalar"]}), json.dumps({"rule": "x" * 5000})):
            (self.world.state / sb.TEMP_JANITOR_GATE_FILE).write_text(text)
            self.assertEqual(sb.read_janitor_record(self.world.state, sb.TEMP_JANITOR_GATE_FILE), (False, {}))
        self.assertEqual(sb.janitor_apply_allowed(self.world.state, "r")[1], "unreadable")

    def test_a_links_own_access_time_is_not_a_read(self):
        link = self.temp / "old-link"
        os.symlink(str(self.home), str(link))
        os.utime(str(link), (self.now, self.now - 10 * 86400), follow_symlinks=False)   # only the link's access time is new
        self.apply()
        self.assertFalse(os.path.lexists(str(link)))

    def test_the_fingerprint_covers_every_setting_that_changes_what_is_selected(self):
        keys = set(self.jan.DEFAULTS)
        self.assertEqual(keys, set(self.jan.SELECTION_KEYS) | set(self.jan.OTHER_KEYS), "every setting is classified as selecting or not")
        self.assertFalse(set(self.jan.SELECTION_KEYS) & set(self.jan.OTHER_KEYS))
        base = {"days": 7, "keep": [], "dir": str(self.temp)}
        other = {"days": 8, "keep": ["x"], "dir": str(self.home)}
        for key in self.jan.SELECTION_KEYS:
            with self.subTest(key=key):
                self.assertNotEqual(self.jan.rule_fingerprint(base), self.jan.rule_fingerprint(dict(base, **{key: other[key]})))
        for key in self.jan.OTHER_KEYS:
            with self.subTest(key=key):
                self.assertEqual(self.jan.rule_fingerprint(base), self.jan.rule_fingerprint(dict(base, **{key: 123})))

    def test_each_of_is_contains_and_sits_inside_keeps_on_its_own(self):
        entry = self.old("the-entry", directory=True)
        (entry / "work").mkdir()
        for label, root in (("is", entry), ("contains", entry / "work"), ("sits inside", self.temp)):
            with self.subTest(label), mock.patch.object(sb, "janitor_agent_roots", lambda e, n, d, root=root: [("fake", str(root))]):
                self.assertTrue(sb.janitor_busy_function(self.world.engine, self.routed, self.jan)(str(entry)), label)
        with mock.patch.object(sb, "janitor_agent_roots", lambda e, n, d: [("fake", str(self.home / "elsewhere"))]):
            self.assertIsNone(sb.janitor_busy_function(self.world.engine, self.routed, self.jan)(str(entry)))

    def test_a_process_working_in_an_entry_and_a_file_open_in_it_each_keep_it_on_their_own(self):
        entry = self.old("the-entry", directory=True)
        busy_for = lambda: sb.janitor_busy_function(self.world.engine, self.routed, self.jan)
        with mock.patch.object(sb, "janitor_agent_roots", lambda e, n, d: []):
            self.assertIsNone(busy_for()(str(entry)))
            self.open_paths = [str(entry)]
            self.assertIn("file of it open", busy_for()(str(entry)))
            self.open_paths = [str(entry).upper()]   # a case-insensitive volume may spell it otherwise
            self.assertIn("file of it open", busy_for()(str(entry)))
            self.open_paths = []
            real = self.routed
            cwd = lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "p1\nfcwd\nn%s\n" % entry, "") if "-d" in argv else real(argv, **kw)
            self.assertIn("working directory", sb.janitor_busy_function(self.world.engine, cwd, self.jan)(str(entry)))
            upper = lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "p1\nfcwd\nn%s\n" % str(entry).upper(), "") if "-d" in argv else real(argv, **kw)
            self.assertIn("working directory", sb.janitor_busy_function(self.world.engine, upper, self.jan)(str(entry)))

    def test_s7_a_retired_list_that_cannot_be_read_keeps_everything(self):
        entry = self.old("retired-doubt", directory=True)
        (self.world.state / sb.PANE_HEALTH_FILE).write_text(json.dumps({"agents": {}, "states": {}, "missing": {}}))
        (self.world.state / "registry.json").write_text("[1, 2")   # the registry is the one source of retirements (#929); retired.json is derived and never read
        out = self.apply()
        self.assertTrue(entry.exists())
        self.assertIn("cannot read the agent registry", out)

    def test_u1_an_entry_nothing_owns_uses_or_touched_is_removed_as_before(self):
        gone = [self.old("old-%d.log" % n) for n in range(2)] + [self.old("old-dir", directory=True)]
        self.registry({"live": {"cwd": str(self.home / "elsewhere")}})
        self.apply()
        self.assertEqual([p.exists() for p in gone], [False, False, False])

    def test_the_janitors_own_preview_does_not_keep_the_entries_it_lists(self):
        listed = self.old("listed-in-the-preview.log")
        other = self.old("named-by-another-event.log")
        lines = [{"event": "janitor.would_remove", "detail": {"names": ["listed-in-the-preview.log"]}},
                 {"event": "temp.removed", "subject": "listed-in-the-preview.log"},
                 {"event": "launched", "subject": "coder", "detail": {"note": "see named-by-another-event.log"}}]
        (self.world.state / "audit.jsonl").write_text("".join(json.dumps(l) + "\n" for l in lines))
        self.apply()
        self.assertFalse(listed.exists())
        self.assertTrue(other.exists(), "a record by anything else still names it")

    def test_the_rule_fingerprint_follows_the_rule_and_never_a_name(self):
        base = self.jan.rule_fingerprint({"days": 7, "keep": ["a"]})
        self.assertNotEqual(base, self.jan.rule_fingerprint({"days": 7, "keep": ["a"], "dir": "/x/y"}), "another directory is another rule")
        self.assertNotEqual(base, self.jan.rule_fingerprint({"days": 8, "keep": ["a"]}))
        self.assertNotEqual(base, self.jan.rule_fingerprint({"days": 7, "keep": ["b"]}))
        with mock.patch.object(self.jan, "RULE_VERSION", "3"):
            self.assertNotEqual(base, self.jan.rule_fingerprint({"days": 7, "keep": ["a"]}))
        self.assertNotEqual(self.jan.preview_fingerprint(base, ["a"]), self.jan.preview_fingerprint(base, ["b"]))


class TestDaemonTempJanitor(Base):
    """Ask #762: the daemon applies the weekly temp janitor itself (the Docker reaper's path), on the janitor's own rule, dry until `daemon_apply` is on.
    Fixture directories and fakes only: the real temp directory is never read or written."""

    def setUp(self):
        super().setUp()
        self.world = World(self, agents=("coder",), config={})
        self.jan = sb.load_disk_janitor()
        self.temp = self.home / "jtmp"
        self.temp.mkdir()
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "temp_janitor": {"dir": str(self.temp), "keep": ["keepme-*"]}})
        self.world.clock.t = time.time() + 10 * 86400
        self.now = self.world.clock.now()
        (self.world.state / "state-marker.json").write_text("{}")
        self.calls = []
        self.world.add_agent("cos", fleet={"role": "chief-of-staff"})

    def routed(self, argv, **kwargs):
        self.calls.append(list(argv))
        if argv[0] == "lsof":
            return subprocess.CompletedProcess(argv, 0, "p1\nfcwd\nn/\n", "")
        return self.world.route(argv, **kwargs)

    def old(self, name, days=10, directory=False):
        path = self.temp / name
        if directory:
            path.mkdir()
            (path / "inner.txt").write_text("x")
        else:
            path.write_text("x")
        stamp = self.now - days * 86400
        for p in ([path / "inner.txt"] if directory else []) + [path]:
            os.utime(str(p), (stamp, stamp))
        return path

    def fixture(self):
        gone = self.old("scratch-old-unnamed.log")
        named = self.old("named-by-the-records.txt")
        (self.world.state / "reminders.json").write_text(json.dumps({"r": "see named-by-the-records.txt"}))
        marked = self.old("marked-dir", directory=True)
        (marked / ".fleet-keep").write_text("")
        link = self.temp / "a-link-to-elsewhere"
        elsewhere = self.home / "elsewhere"
        elsewhere.mkdir()
        os.symlink(str(elsewhere), str(link))
        os.utime(str(link), (self.now - 10 * 86400,) * 2, follow_symlinks=False)
        return gone, [named, marked, self.old("recent.txt", days=1), elsewhere]

    def ack(self, cfg):
        """The preview was sent and the yes recorded, for the rule `cfg` makes (the state a daemon that has been cleared is in)."""
        rule = self.jan.rule_fingerprint(self.jan.settings(cfg))
        (self.world.state / sb.TEMP_JANITOR_GATE_FILE).write_text(json.dumps({"rule": rule, "preview": "p" * 16, "sent": True, "count": 0, "nonce": "n1"}))
        (self.world.state / sb.TEMP_JANITOR_ACK_FILE).write_text(json.dumps({"rule": rule, "preview": "p" * 16, "nonce": "n1", "by": "cos", "at": 1}))

    def daemon(self, temp_janitor=None, runner=True, acked=True):
        engine = self.world.engine
        cfg = {"dir": str(self.temp), "keep": ["keepme-*"]}
        cfg.update(temp_janitor or {})
        if acked and cfg.get("daemon_apply"):
            self.ack(cfg)
        engine.config = dict(engine.config, temp_janitor=cfg)
        engine.temp_janitor_runner = self.routed if runner else None
        engine.now = lambda: self.now
        source = [s for s in engine.sources if getattr(s, "__name__", "") == "temp_janitor_facts"][0]
        return engine, source

    def go(self, source):
        source()
        if source.thread:
            source.thread.join(20)

    def events(self, name):
        return [e for e in self.world.audit() if e["event"] == name]

    def test_s1_s2_the_daemon_applies_only_the_dry_runs_selection(self):
        gone, kept = self.fixture()
        engine, source = self.daemon({"daemon_apply": True})
        before = self.jan.scan(self.temp, self.world.state, self.now, self.jan.settings({"keep": ["keepme-*"]}), busy=lambda p: None)
        listed = sorted(r["name"] for r in before if r["action"] == "remove")
        self.assertEqual(listed, ["a-link-to-elsewhere", "scratch-old-unnamed.log"])
        self.go(source)
        self.assertFalse(gone.exists())
        self.assertFalse(os.path.lexists(str(self.temp / "a-link-to-elsewhere")), "a link is removed as a link")
        for path in kept:
            self.assertTrue(path.exists(), path.name)
        self.assertEqual(sorted(e["subject"] for e in self.events("temp.removed")), listed, "the names the daemon removed are the dry run's")

    def test_s5_one_summary_with_count_bytes_names_only_and_the_budget(self):
        self.old("a-old-one.txt")
        self.old("b-old-two.txt")
        engine, source = self.daemon({"daemon_apply": True, "weekly_scan_seconds": 300})
        self.go(source)
        self.assertEqual(len(self.events("temp.removed")), 2)
        summary = self.events("janitor.summary")
        self.assertEqual(len(summary), 1)
        detail = summary[0]["detail"]
        self.assertEqual((detail["count"], detail["bytes"], detail["names"], detail["budget_seconds"]), (2, 2, ["a-old-one.txt", "b-old-two.txt"], 300))
        self.assertIn("used_seconds", detail)
        self.assertNotIn(str(self.temp), json.dumps(detail["names"]))

    def test_s7_the_default_is_a_dry_run_audited_with_the_list_and_nothing_moves(self):
        gone, kept = self.fixture()
        engine, source = self.daemon()
        self.go(source)
        self.assertTrue(gone.exists())
        self.assertEqual(self.events("temp.removed"), [])
        self.assertEqual(self.events("janitor.summary"), [])
        dry = self.events("janitor.would_remove")
        self.assertEqual(len(dry), 1)
        self.assertEqual(dry[0]["detail"]["names"], ["a-link-to-elsewhere", "scratch-old-unnamed.log"])
        self.assertFalse((self.world.state / self.jan.CURSOR_FILE).exists(), "a dry run does not move the cursor")

    def test_s8_the_switch_is_a_boolean(self):
        with self.assertRaises(ValueError):
            self.jan.validate({"daemon_apply": "yes"})
        self.assertIsNone(self.jan.validate({"daemon_apply": True}))
        self.assertIs(self.jan.settings(None)["daemon_apply"], False)

    def test_s3_the_command_line_still_refuses_an_agent_and_an_unknown_caller(self):
        victim = self.old("old-file.txt")
        engine, source = self.daemon({"daemon_apply": True})   # the switch does not open the command line
        for who in ("coder", None):
            if who:
                os.environ["HERDR_PANE_ID"] = self.world.panes[who]
            else:
                os.environ["HERDR_PANE_ID"] = "p_unknown_pane"
            with captured() as (out, err):
                code = sb.main(janitor_review(self, ["--apply"]), runner=self.routed, now=self.world.clock.now, socket_call=self.world.herdr.socket)
            self.assertEqual(code, 1)
            self.assertIn("only the operator or the Chief of Staff may --apply the temp janitor", err.getvalue())
            self.assertTrue(victim.exists())

    def test_s4_an_engine_that_is_not_the_daemon_never_runs_whatever_the_environment_holds(self):
        victim = self.old("old-file.txt")
        engine, source = self.daemon({"daemon_apply": True}, runner=False)
        with mock.patch.dict(os.environ, {"FLEET_TEMP_JANITOR_APPLY": "1", "FLEET_DAEMON": "1", "TEMP_JANITOR_DAEMON_APPLY": "true"}):
            self.go(source)
        self.assertTrue(victim.exists())
        self.assertIsNone(source.thread)
        self.assertEqual([e for e in self.world.audit() if e["event"].startswith(("temp.", "janitor."))], [])
        self.assertEqual(self.calls, [])

    def test_the_kill_switch_runs_nothing(self):
        victim = self.old("old-file.txt")
        engine, source = self.daemon({"daemon_apply": True, "enabled": False})
        self.go(source)
        self.assertTrue(victim.exists())
        self.assertIsNone(source.thread)

    def test_s6_every_doubt_keeps_the_entry_and_says_so(self):
        # an unreadable state file: the janitor judges nothing
        victim = self.old("old-file.txt")
        (self.world.state / "broken.json").write_text("x")
        os.chmod(str(self.world.state / "broken.json"), 0)
        self.addCleanup(os.chmod, str(self.world.state / "broken.json"), 0o600)
        engine, source = self.daemon({"daemon_apply": True})
        self.go(source)
        self.assertTrue(victim.exists())
        self.assertEqual(self.events("temp.removed"), [])
        self.assertTrue(any("not be read" in n or "not judged" in n or "nothing was judged" in n for n in self.events("janitor.summary")[0]["detail"]["notes"]))

    def test_s6_a_scan_over_the_budget_and_an_entry_changed_after_the_scan_are_kept(self):
        a, b = self.old("a-old.txt"), self.old("b-old.txt")
        ticks = [0.0]

        def clock():
            ticks[0] += 100.0
            return ticks[0]
        real_run = self.jan.run
        engine, source = self.daemon({"daemon_apply": True, "weekly_scan_seconds": 150, "scan_seconds": 86400})
        with mock.patch.object(self.jan, "run", lambda *a_, **k: real_run(*a_, clock=clock, **k)):
            self.go(source)
        self.assertEqual([a.exists(), b.exists()].count(False), 1, "exactly one entry was reached; the one the budget did not reach is never removed")
        self.assertTrue(any("not judged" in n for n in self.events("janitor.summary")[0]["detail"]["notes"]))
        # changed between the scan and the removal: the second judgement of the same entry sees a newer file
        for path in self.temp.iterdir():
            path.unlink()
        c = self.old("c-old.txt")
        real, seen = self.jan.judge, [0]

        def judge(path, *args, **kwargs):
            seen[0] += 1
            if seen[0] == 2:
                os.utime(str(c), (self.now, self.now))
            return real(path, *args, **kwargs)
        (self.world.state / sb.TEMP_JANITOR_FILE).unlink()
        before = len(self.events("temp.removed"))
        engine, source = self.daemon({"daemon_apply": True})
        with mock.patch.object(self.jan, "judge", judge):
            self.go(source)
        self.assertGreaterEqual(seen[0], 2)
        self.assertTrue(c.exists())
        self.assertEqual(len(self.events("temp.removed")), before)

    def test_s9_the_weekly_gate(self):
        victim = self.old("old-file.txt")
        stamp = self.world.state / sb.TEMP_JANITOR_FILE
        engine, source = self.daemon({"daemon_apply": False})
        stamp.write_text(json.dumps({"at": self.now - 2 * 86400}))
        self.go(source)
        self.assertEqual(self.events("janitor.would_remove"), [], "2 days ago: not yet")
        stamp.write_text(json.dumps({"at": self.now - 6 * 86400 - 60}))
        self.go(source)
        self.assertEqual(len(self.events("janitor.would_remove")), 1)
        self.assertEqual(json.loads(stamp.read_text())["at"], self.now)
        self.go(source)
        self.assertEqual(len(self.events("janitor.would_remove")), 1, "never twice within 6 days")
        stamp.write_text("{garbage")
        engine.now = lambda: self.now + 30 * 86400
        self.go(source)
        self.assertEqual(len(self.events("janitor.would_remove")), 1, "a stamp that cannot be read means do not run")
        self.assertEqual(len(self.events("janitor.state_unreadable")), 1)
        self.assertTrue(victim.exists())
        stamp.write_text(json.dumps({"at": 0}))   # a stamp that cannot be read (permission) is the same doubt
        os.chmod(str(stamp), 0)
        self.addCleanup(os.chmod, str(stamp), 0o600)
        self.go(source)
        self.assertEqual(len(self.events("janitor.would_remove")), 1)

    # -- ask #932: a changed selection rule makes one preview and applies nothing until the yes to that exact preview is recorded

    def preview_facts(self, engine, source):
        engine.discover(self.now)
        return [f for f in source() if f.kind == "janitor"]

    def week(self, engine):
        self.now += 7 * 86400
        engine.now = lambda: self.now

    def record_ack(self, preview):
        os.environ["HERDR_PANE_ID"] = self.world.panes["cos"]
        with captured() as (out, err):
            code = sb.main(["disk", "janitor-ack", preview], runner=self.routed, now=self.world.clock.now, socket_call=self.world.herdr.socket)
        return code, err.getvalue()

    def test_958_the_commands_fingerprint_equals_the_daemons_preview_for_the_same_rule_and_names(self):
        self.old("scratch-old-unnamed.log")
        engine, source = self.daemon({"daemon_apply": True}, acked=False)
        self.go(source)
        preview = json.loads((self.world.state / sb.TEMP_JANITOR_GATE_FILE).read_text())["preview"]
        os.environ["HERDR_PANE_ID"] = self.world.panes["cos"]
        with captured() as (out, err):
            sb.main(["disk", "janitor", "--weekly"], runner=self.routed, now=self.world.clock.now, socket_call=self.world.herdr.socket)
        self.assertIn("preview fingerprint: %s" % preview, out.getvalue())

    def test_s4_one_preview_then_nothing_is_applied_until_the_yes_to_that_exact_preview(self):
        victim = self.old("scratch-old-unnamed.log")
        engine, source = self.daemon({"daemon_apply": True}, acked=False)
        self.go(source)
        self.assertTrue(victim.exists(), "no yes: nothing is removed")
        self.assertEqual(self.events("temp.removed"), [])
        facts = self.preview_facts(engine, source)
        self.assertEqual(len(facts), 1, "ONE preview message")
        self.assertEqual(facts[0].recipient, "cos")
        preview = json.loads((self.world.state / sb.TEMP_JANITOR_GATE_FILE).read_text())["preview"]
        self.assertIn("scratch-old-unnamed.log", facts[0].summary)
        self.assertIn("janitor-ack %s" % preview, facts[0].summary)
        # a week later: still no yes, still no second message, still nothing removed
        self.week(engine)
        self.go(source)
        self.assertEqual(self.preview_facts(engine, source), [])
        self.assertTrue(victim.exists())
        self.assertEqual(self.events("temp.removed"), [])
        # a yes for an older preview is refused and records nothing
        code, err = self.record_ack("0" * 16)
        self.assertEqual(code, 1)
        self.assertIn("no pending temp janitor preview", err)
        self.assertFalse((self.world.state / sb.TEMP_JANITOR_ACK_FILE).exists())
        self.week(engine)
        self.go(source)
        self.assertTrue(victim.exists())
        # the yes to the exact preview: the next weekly run applies
        code, err = self.record_ack(preview)
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.events("janitor.ack")), 1)
        self.week(engine)
        self.go(source)
        self.assertFalse(victim.exists())
        self.assertEqual([e["subject"] for e in self.events("temp.removed")], ["scratch-old-unnamed.log"])

    def test_s4_a_changed_rule_needs_a_new_preview_and_a_new_yes(self):
        engine, source = self.daemon({"daemon_apply": True}, acked=False)
        self.old("first-old.log")
        self.go(source)
        self.preview_facts(engine, source)
        first = json.loads((self.world.state / sb.TEMP_JANITOR_GATE_FILE).read_text())["preview"]
        self.assertEqual(self.record_ack(first)[0], 0)
        second_victim = self.old("second-old.log")
        engine, source = self.daemon({"daemon_apply": True, "days": 8}, acked=False)   # the rule changed: days 7 -> 8
        self.week(engine)
        self.go(source)
        self.assertTrue(second_victim.exists(), "the yes was for the old rule")
        self.assertEqual(self.events("temp.removed"), [])
        facts = self.preview_facts(engine, source)
        self.assertEqual(len(facts), 1, "a new preview")
        newest = json.loads((self.world.state / sb.TEMP_JANITOR_GATE_FILE).read_text())["preview"]
        self.assertNotEqual(first, newest)
        self.week(engine)
        self.go(source)
        self.assertTrue(second_victim.exists(), "the old yes does not carry over")
        self.assertEqual(self.record_ack(newest)[0], 0)
        self.week(engine)
        self.go(source)
        self.assertFalse(second_victim.exists())

    def test_s4_a_record_in_doubt_applies_nothing(self):
        victim = self.old("scratch-old-unnamed.log")
        engine, source = self.daemon({"daemon_apply": True}, acked=True)
        (self.world.state / sb.TEMP_JANITOR_ACK_FILE).write_text("{broken")
        self.go(source)
        self.assertTrue(victim.exists())
        self.assertEqual(self.events("janitor.would_remove")[0]["detail"]["gate"], "unreadable")

    def test_s4_a_yes_recorded_under_another_rule_applies_nothing(self):
        victim = self.old("scratch-old-unnamed.log")
        engine, source = self.daemon({"daemon_apply": True}, acked=True)
        ack = self.world.state / sb.TEMP_JANITOR_ACK_FILE
        ack.write_text(json.dumps(dict(json.loads(ack.read_text()), rule="another-rule")))
        self.go(source)
        self.assertTrue(victim.exists())

    def test_s4_an_ordinary_agent_and_an_unknown_caller_cannot_record_the_yes(self):
        self.old("scratch-old-unnamed.log")
        engine, source = self.daemon({"daemon_apply": True}, acked=False)
        self.go(source)
        self.preview_facts(engine, source)
        preview = json.loads((self.world.state / sb.TEMP_JANITOR_GATE_FILE).read_text())["preview"]
        for pane in (self.world.panes["coder"], "p_unknown_pane"):
            os.environ["HERDR_PANE_ID"] = pane
            with captured() as (out, err):
                code = sb.main(["disk", "janitor-ack", preview], runner=self.routed, now=self.world.clock.now, socket_call=self.world.herdr.socket)
            self.assertEqual(code, 1)
            self.assertIn("only the operator or the Chief of Staff", err.getvalue())
            self.assertFalse((self.world.state / sb.TEMP_JANITOR_ACK_FILE).exists())

    def test_s4_with_no_chief_of_staff_running_the_preview_waits_and_is_then_sent_once(self):
        self.old("scratch-old-unnamed.log")
        engine, source = self.daemon({"daemon_apply": True}, acked=False)
        self.go(source)
        found = engine.discover(self.now)
        with mock.patch.object(engine, "discovery", type("D", (), {"agents": {}, "problems": []})()):
            self.assertEqual([f for f in source() if f.kind == "janitor"], [])
        self.assertFalse(json.loads((self.world.state / sb.TEMP_JANITOR_GATE_FILE).read_text())["sent"])
        self.assertEqual(len(self.preview_facts(engine, source)), 1)
        self.assertTrue(json.loads((self.world.state / sb.TEMP_JANITOR_GATE_FILE).read_text())["sent"])

    def test_s4_a_gate_that_moved_before_delivery_sends_nothing_stale(self):
        self.old("scratch-old-unnamed.log")
        engine, source = self.daemon({"daemon_apply": True}, acked=False)
        self.go(source)
        gate = self.world.state / sb.TEMP_JANITOR_GATE_FILE
        gate.write_text(json.dumps(dict(json.loads(gate.read_text()), preview="another-preview")))
        self.assertEqual(self.preview_facts(engine, source), [])
        self.assertFalse(json.loads(gate.read_text()).get("sent"))

    def test_s4_a_gate_that_cannot_be_marked_sent_is_retried(self):
        self.old("scratch-old-unnamed.log")
        engine, source = self.daemon({"daemon_apply": True}, acked=False)
        self.go(source)
        with mock.patch.object(sb, "_write_small", side_effect=OSError("full")):
            self.assertEqual(self.preview_facts(engine, source), [])
        self.assertEqual(len(self.preview_facts(engine, source)), 1)

    def test_s4_every_comparison_of_the_gate_is_pinned(self):
        state = self.world.state
        gate = {"rule": "r1", "preview": "p1", "sent": True, "count": 1, "nonce": "n1"}
        ack = {"rule": "r1", "preview": "p1", "nonce": "n1", "by": "cos", "at": 1}

        def allowed(gate_changes=None, ack_changes=None, rule="r1"):
            (state / sb.TEMP_JANITOR_GATE_FILE).write_text(json.dumps(dict(gate, **(gate_changes or {}))))
            (state / sb.TEMP_JANITOR_ACK_FILE).write_text(json.dumps(dict(ack, **(ack_changes or {}))))
            return sb.janitor_apply_allowed(state, rule)[0]
        self.assertTrue(allowed())
        self.assertFalse(allowed(rule="r2"), "another rule")
        self.assertFalse(allowed(ack_changes={"rule": "r2"}), "a yes under another rule")
        self.assertFalse(allowed(ack_changes={"preview": "p0"}), "a yes to another preview")
        self.assertFalse(allowed(gate_changes={"sent": False}), "a preview nobody was told")
        self.assertFalse(allowed(ack_changes={"nonce": "n0"}), "a yes given to an earlier preview")
        self.assertFalse(allowed(gate_changes={"nonce": ""}, ack_changes={"nonce": ""}), "no nonce at all")

    def test_s4_the_daemons_apply_follows_each_comparison_of_the_gate(self):
        cases = {"all match": ({}, {}, True), "ack under another rule": ({}, {"rule": "other"}, False), "ack to another preview": ({}, {"preview": "other"}, False),
                 "preview never sent": ({"sent": False}, {}, False), "ack to an earlier preview (nonce)": ({}, {"nonce": "old"}, False)}
        for label, (gate_changes, ack_changes, applies) in cases.items():
            with self.subTest(label):
                for p in self.temp.iterdir():
                    p.unlink()
                victim = self.old("scratch-old-unnamed.log")
                (self.world.state / sb.TEMP_JANITOR_FILE).unlink(missing_ok=True)
                engine, source = self.daemon({"daemon_apply": True}, acked=True)
                gate_path, ack_path = self.world.state / sb.TEMP_JANITOR_GATE_FILE, self.world.state / sb.TEMP_JANITOR_ACK_FILE
                gate_path.write_text(json.dumps(dict(json.loads(gate_path.read_text()), **gate_changes)))
                ack_path.write_text(json.dumps(dict(json.loads(ack_path.read_text()), **ack_changes)))
                self.go(source)
                self.assertEqual(not victim.exists(), applies, label)
                self.now += 7 * 86400
                engine.now = lambda: self.now

    def test_s4_two_previews_under_one_rule_carry_different_nonces(self):
        self.old("scratch-old-unnamed.log")
        engine, source = self.daemon({"daemon_apply": True}, acked=False)
        gate = self.world.state / sb.TEMP_JANITOR_GATE_FILE
        self.go(source)
        first = json.loads(gate.read_text())
        self.week(engine)
        self.go(source)   # the first preview was never handed over: a second one is made under the same rule
        second = json.loads(gate.read_text())
        self.assertEqual(first["rule"], second["rule"])
        self.assertNotEqual(first["nonce"], second["nonce"])
        self.assertTrue(first["nonce"] and second["nonce"])

    def test_s4_a_yes_cannot_be_recorded_for_a_preview_nobody_was_told_of(self):
        self.old("scratch-old-unnamed.log")
        engine, source = self.daemon({"daemon_apply": True}, acked=False)
        self.go(source)   # the gate exists with sent false: the message was never handed over
        gate = json.loads((self.world.state / sb.TEMP_JANITOR_GATE_FILE).read_text())
        self.assertFalse(gate["sent"])
        code, err = self.record_ack(gate["preview"])
        self.assertEqual(code, 1)
        self.assertFalse((self.world.state / sb.TEMP_JANITOR_ACK_FILE).exists())

    def test_s4_a_rule_that_changes_and_comes_back_needs_a_new_yes(self):
        victim = self.old("scratch-old-unnamed.log")
        engine, source = self.daemon({"daemon_apply": True}, acked=False)
        self.go(source)
        self.preview_facts(engine, source)
        first = json.loads((self.world.state / sb.TEMP_JANITOR_GATE_FILE).read_text())["preview"]
        self.assertEqual(self.record_ack(first)[0], 0)
        engine, source = self.daemon({"daemon_apply": True, "days": 8}, acked=False)   # the rule moves to B
        self.week(engine)
        self.go(source)
        self.assertFalse((self.world.state / sb.TEMP_JANITOR_ACK_FILE).exists(), "a new preview ends the earlier yes")
        self.preview_facts(engine, source)
        engine, source = self.daemon({"daemon_apply": True}, acked=False)   # and back to A, same names
        self.week(engine)
        self.go(source)
        self.preview_facts(engine, source)
        self.week(engine)
        self.go(source)
        self.assertTrue(victim.exists(), "the old yes does not unlock it again")
        self.assertEqual(self.events("temp.removed"), [])

    def test_s8_a_name_is_only_in_the_private_audit_and_the_message(self):
        engine, source = self.daemon({"daemon_apply": True}, acked=False)
        self.old("distinctive-fixture-name.log")
        self.go(source)
        facts = self.preview_facts(engine, source)
        self.assertIn("distinctive-fixture-name.log", facts[0].summary)
        for event in ("janitor.preview",):
            self.assertEqual(len(self.events(event)), 1)
        public = json.dumps([e for e in self.world.audit() if e["event"] in ("janitor.preview", "janitor.ack")])
        public += (self.world.state / sb.TEMP_JANITOR_GATE_FILE).read_text()
        self.assertNotIn("distinctive-fixture-name", public)

    def test_a_failure_inside_the_run_is_one_janitor_error_and_removes_nothing(self):
        victim = self.old("old-file.txt")
        engine, source = self.daemon({"daemon_apply": True})
        with mock.patch.object(self.jan, "run", side_effect=RuntimeError("boom")):
            self.go(source)
        self.assertTrue(victim.exists())
        self.assertEqual(len(self.events("janitor.error")), 1)

    def test_s12_the_janitors_sweep_state_is_its_own_and_never_the_main_threads(self):
        engine, source = self.daemon({"daemon_apply": True})
        inside, leave, seen = threading.Event(), threading.Event(), {}

        def janitor_thread():
            with sb.worktree_sweep(engine):
                seen["own"] = engine._wt_sweep
                inside.set()
                leave.wait(10)
            seen["after"] = engine._wt_sweep
        worker = threading.Thread(target=janitor_thread)
        worker.start()
        self.assertTrue(inside.wait(10))
        try:
            self.assertFalse(engine._wt_sweep, "the main thread is not in a sweep because another thread is")
            self.assertTrue(seen["own"])
            engine._wt_session_index = ({"x": "/elsewhere"}, True)   # the main thread's own state
        finally:
            leave.set()
            worker.join(10)
        self.assertFalse(seen["after"])
        self.assertEqual(engine._wt_session_index, ({"x": "/elsewhere"}, True), "the janitor leaving its sweep did not clear the main thread's cache")
        engine._wt_session_index = None
        with mock.patch.object(sb.V2Client, "session_list_page", wraps=engine.v2.session_list_page) as listed:   # a main-thread check reads the current list
            sb.worktree_session_index(engine)
            sb.worktree_session_index(engine)
        self.assertEqual(listed.call_count, 2)

    def test_s13_a_session_started_in_an_entry_after_the_scan_keeps_it(self):
        victim = self.old("old-file-dir", directory=True)
        engine, source = self.daemon({"daemon_apply": True})
        engine.discover(self.now)
        sid = self.world.sessions["coder"]
        self.world.v2.sessions[sid]["directory"] = str(self.home)
        real, calls = self.jan.judge, [0]

        def judge(path, *args, **kwargs):
            calls[0] += 1
            if calls[0] == 2:   # after the scan judged it, before the removal re-judges it
                self.world.v2.sessions[sid]["directory"] = str(victim)
            return real(path, *args, **kwargs)
        with mock.patch.object(self.jan, "judge", judge):
            self.go(source)
        self.assertGreaterEqual(calls[0], 2)
        self.assertTrue(victim.exists())
        self.assertEqual(self.events("temp.removed"), [])
        self.assertIn("kept old-file-dir: it changed since the scan", self.events("janitor.summary")[0]["detail"]["notes"])

    def test_s10_no_gh_and_no_network(self):
        self.old("old-file.txt")
        engine, source = self.daemon({"daemon_apply": True})
        self.go(source)
        self.assertTrue(self.calls)
        for argv in self.calls:
            self.assertNotIn(os.path.basename(argv[0]), ("gh", "curl", "git", "ssh"))
            self.assertNotIn("api", argv[:2] if os.path.basename(argv[0]) == "gh" else [])

    def test_s11_the_docs_name_the_one_apply_path_and_the_plist_example_has_no_janitor(self):
        text = (Path(sb.__file__).resolve().parent.parent / "docs" / "switchboard.md").read_text()
        self.assertIn("There is one apply path (#958)", text)
        self.assertIn("<string>/home/user/.local/bin/fleet-switchboard disk prune</string></array>", text)


class TestCpuGuard(Base):
    """The CPU guard (P0 CPU item D): one os.getloadavg per pass, a status line, one wake per episode, no process in a normal pass."""

    PS = "  60.0 /usr/local/bin/node\n  25.5 /Applications/Docker.app/Contents/MacOS/com.docker.backend\n  12.0 /usr/bin/python3\n  2.0 /bin/zsh\n  garbage\n"

    def setUp(self):
        super().setUp()
        self.load = [86.0]    # the five-minute average (what the alarm reads)
        self.load1 = [None]   # the one-minute average; None = the same
        self.cores = 14
        self.loads_read = []
        self.world = World(self, agents=("coder",), config={})
        self.world.add_agent("cos", fleet={"role": "chief-of-staff"})
        self.engine = self.world.engine
        self.engine.discover(self.world.clock.now())
        self.cg = sb.load_cpu_guard()
        self.ps_calls = []

        def getloadavg():
            self.loads_read.append(self.load[0])
            return (self.load1[0] if self.load1[0] is not None else self.load[0], self.load[0], self.load[0])
        patcher = mock.patch.object(os, "getloadavg", getloadavg)
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher2 = mock.patch.object(os, "cpu_count", lambda: self.cores)
        patcher2.start()
        self.addCleanup(patcher2.stop)

        def ps(argv, **kwargs):
            self.ps_calls.append(list(argv))
            return subprocess.CompletedProcess(argv, 0, self.PS, "")
        self.engine.cpu_ps_runner = ps

    def settle(self, engine=None):
        """Wait for the ps thread of the engine's CPU source (it runs off the pass)."""
        for source in (engine or self.engine).sources:
            if isinstance(source, sb.CpuFacts) and source.thread is not None:
                source.thread.join(10)

    def facts(self, engine=None):
        engine = engine or self.engine
        found, problems = engine.collect_facts()
        self.assertEqual(problems, [])
        return [f for f in found if f.kind == "cpu"]

    def audits(self, name):
        return [e for e in self.world.audit() if e["event"] == name]

    def run_for(self, minutes, step=30, engine=None):
        """Passes every `step` seconds for `minutes`; returns the facts of the last pass."""
        last = []
        for _ in range(int(minutes * 60 / step)):
            self.world.tick(step)
            last = self.facts(engine)
        return last

    def test_s1_the_status_line_reads_load_cores_and_ratio_marks_high_only_above_the_guard_and_starts_no_process(self):
        cfg = self.cg.settings(None)
        self.load1[0] = None
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("a process was started")), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("a process was started")):
            self.assertEqual(self.cg.status_line(cfg, self.cg.reading()), "load 86 on 14 cores (6.1x) [HIGH]")
            self.load[0] = 4.0
            self.assertEqual(self.cg.status_line(cfg, self.cg.reading()), "load 4 on 14 cores (0.3x)")
            self.load[0] = 42.0
            self.assertEqual(self.cg.status_line(cfg, self.cg.reading()), "load 42 on 14 cores (3.0x)", "exactly at the guard is not above it")
            self.world.tick(60)
            self.facts()   # a daemon pass with a normal load
        self.assertEqual(self.ps_calls, [])

    def test_s1_status_shows_the_cpu_line(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        self.assertIn("cpu        load 86 on 14 cores (6.1x) [HIGH]", sb.format_status(sb.collect_status(self.world.route, self.world.clock.now)))

    def test_s2_one_wake_per_episode_after_the_minutes_and_one_bounded_ps(self):
        self.assertEqual(self.run_for(4), [], "4 minutes above the guard: not yet")
        self.assertEqual(self.ps_calls, [])
        keys = set()
        for _ in range(40):
            for fact in self.run_for(0.5):
                keys.add(fact.key)
        self.assertEqual(len(keys), 1, "the same key on every later pass")
        self.settle()
        (fact,) = self.facts()
        self.assertIn("cpu high: load 86 on 14 cores (6.1x over five minutes", fact.summary)
        self.assertIn("top: node 60%", fact.summary)
        self.assertEqual(len(self.audits("cpu.high")), 1)
        self.assertEqual(self.ps_calls, [self.cg.PS_ARGV], "exactly one ps in the whole episode")
        self.assertNotIn("/Applications", fact.summary, "only base names")

    def test_s3_the_episode_ends_below_two_thirds_of_the_guard_and_a_second_rise_is_a_second_episode(self):
        self.run_for(6)
        self.settle()
        (first,) = self.facts()
        self.load[0] = 35.0   # 2.5x: between the re-arm ratio and the guard
        self.assertEqual([f.key for f in self.run_for(1)], [first.key])
        self.assertEqual(self.audits("cpu.recovered"), [])
        self.load[0] = 20.0   # 1.4x
        self.assertEqual(self.run_for(1), [])
        self.assertEqual(len(self.audits("cpu.recovered")), 1)
        self.load[0] = 90.0
        self.run_for(6)
        self.settle()
        (second,) = self.facts()
        self.assertNotEqual(second.key, first.key)
        self.assertEqual(len(self.audits("cpu.high")), 2)
        self.assertEqual(len(self.ps_calls), 2, "one ps per episode")

    def test_a_dip_below_the_guard_before_the_minutes_resets_the_clock(self):
        self.run_for(4)
        self.load[0] = 10.0
        self.run_for(1)
        self.load[0] = 86.0
        self.assertEqual(self.run_for(4), [])
        self.assertEqual(self.audits("cpu.high"), [])

    def test_s4_a_restart_does_not_begin_a_second_episode(self):
        self.run_for(6)
        self.settle()
        (first,) = self.facts()
        restarted = self.world.new_engine("daemon")
        restarted.discover(self.world.clock.now())
        restarted.cpu_ps_runner = self.engine.cpu_ps_runner
        facts = self.run_for(2, engine=restarted)
        self.assertEqual([f.key for f in facts], [first.key])
        self.assertEqual(len(self.audits("cpu.high")), 1)
        self.assertEqual(len(self.ps_calls), 1)

    def test_s5_false_turns_everything_off_and_the_load_is_not_read(self):
        self.engine.config["cpu_guard"] = False
        self.assertEqual(self.run_for(10), [])
        self.assertEqual(self.loads_read, [])
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "cpu_guard": False})
        self.assertNotIn("cpu        ", sb.format_status(sb.collect_status(self.world.route, self.world.clock.now)))
        self.assertEqual(self.loads_read, [])

    def test_s6_the_line_adds_the_heavy_slots_only_from_a_working_heavy_slots_module(self):
        cfg = self.cg.settings(None)
        read = self.cg.reading()
        plain = "load 86 on 14 cores (6.1x) [HIGH]"
        module = self.home / "heavy_slots.py"
        with mock.patch.object(self.cg, "HEAVY_SLOTS_PATH", str(self.home / "absent.py")):
            self.assertIsNone(self.cg.slots_text({}, self.world.state), "no heavy module yet: no slots text")
        good = ("def settings(raw):\n    return (raw or {}).get('slots', 3)\n"
                "def holders(state_dir, maximum):\n    return [{'slot': 1, 'name': 'coder-live', 'pid': 7, 'command': 'make test', 'since': 1000.0}, "
                "{'slot': 2, 'name': 'coder\\x1b[2J', 'pid': 8, 'command': 'npm', 'since': 'soon'}]\n")
        for label, body, want in (("a good module", good, "heavy slots 2/3 (coder-live make test 6m, coder??2J npm)"),
                                  ("no holders", "def settings(raw):\n    return 3\ndef holders(state_dir, maximum):\n    return []\n", "heavy slots 0/3"),
                                  ("a raising module", "def settings(raw):\n    raise RuntimeError('x')\ndef holders(state_dir, maximum):\n    return []\n", None),
                                  ("bad types", "def settings(raw):\n    return 'three'\ndef holders(state_dir, maximum):\n    return []\n", None),
                                  ("a module that does not parse", "def settings(:\n", None)):
            with self.subTest(label):
                module.write_text(body)
                with mock.patch.object(self.cg, "HEAVY_SLOTS_PATH", str(module)):
                    text = self.cg.slots_text({}, self.world.state, now=1000.0 + 360)
                self.assertEqual(text, want)
                self.assertEqual(self.cg.status_line(cfg, read, text), plain + ("; " + want if want else ""))
        module.write_text(good)
        with mock.patch.object(self.cg, "HEAVY_SLOTS_PATH", str(module)):
            self.assertIn("heavy slots 2/5", self.cg.slots_text({"heavy": {"slots": 5}}, self.world.state, now=1500.0), "the module's own settings read the config's heavy section")

    def test_a_one_minute_spike_never_wakes_anyone_only_the_five_minute_average_does(self):
        self.load[0] = 10.0        # the five-minute average is fine
        self.load1[0] = 200.0      # the one-minute average is a spike
        self.assertEqual(self.run_for(20), [])
        self.assertEqual(self.audits("cpu.high"), [])
        self.assertIn("[HIGH]", self.cg.status_line(self.cg.settings(None), self.cg.reading()), "the displayed one-minute load still shows it")

    def test_the_ps_runs_off_the_pass_so_a_hung_ps_never_delays_it(self):
        release, entered = threading.Event(), threading.Event()

        def hung(argv, **kwargs):
            entered.set()
            release.wait(30)
            return subprocess.CompletedProcess(argv, 0, self.PS, "")
        self.engine.cpu_ps_runner = hung
        self.run_for(6)   # the passes return while the ps is still blocked: if a pass waited for it, this would not come back until `release` (30 s)
        self.assertTrue(entered.wait(10))
        self.assertFalse(release.is_set())
        (fact,) = self.facts()
        self.assertNotIn("top:", fact.summary, "the categories are not there yet")
        release.set()
        self.settle()
        (fact,) = self.facts()
        self.assertIn("top: node 60%", fact.summary)

    def test_a_slow_ps_of_an_earlier_episode_never_overwrites_a_later_ones_text(self):
        self.run_for(6)
        self.settle()
        stale = threading.Event()
        gate = threading.Event()

        def slow(argv, **kwargs):
            gate.wait(30)
            return subprocess.CompletedProcess(argv, 0, "  99.0 /usr/bin/stale\n", "")
        self.engine.cpu_ps_runner = slow
        self.load[0] = 20.0
        self.run_for(1)   # the first episode ends
        self.load[0] = 90.0
        self.run_for(6)   # a second begins; its ps is blocked
        self.engine.cpu_ps_runner = self.engine.cpu_ps_runner
        source = [s for s in self.engine.sources if isinstance(s, sb.CpuFacts)][0]
        old_thread = source.thread
        source.thread = None   # the engine's view of the episode moves on
        gate.set()
        old_thread.join(10)
        self.assertEqual(source.detail, "", "a thread that is no longer the current one wrote nothing")

    def test_no_chief_of_staff_means_no_episode_until_one_is_running(self):
        self.engine.discovery.agents.pop("cos", None)
        self.assertEqual(self.run_for(7), [])
        self.assertEqual(self.audits("cpu.high"), [])
        self.world.add_agent("cos2", fleet={"role": "chief-of-staff"})
        self.engine.discover(self.world.clock.now())
        facts = self.run_for(6)
        self.assertEqual(len({fact.key for fact in facts}), 1, "the episode begins once a Chief of Staff exists, with one key")
        self.assertTrue(facts)
        self.assertEqual(len(self.audits("cpu.high")), 1)

    def test_the_episode_file_is_atomic_0600_bounded_and_a_failed_save_is_said_and_tried_again(self):
        self.run_for(6)
        path = self.world.state / self.cg.STATE_FILE
        self.assertEqual(oct(path.stat().st_mode & 0o777), "0o600")
        self.assertEqual(list(self.world.state.glob(self.cg.STATE_FILE + ".*.tmp")), [])
        for bad in ("not json", "[]", "x" * 10000, json.dumps({"episode": "soon"})):
            path.write_text(bad)
            self.assertIsNone(self.cg.load_episode(self.world.state), bad[:12])
        self.load[0] = 20.0
        with mock.patch.object(self.cg.os, "replace", side_effect=OSError("disk full")):
            self.run_for(1)   # the episode ends but the file cannot be written
        self.assertEqual(len([e for e in self.world.audit() if e["event"] == "cpu.guard_file"]), 1)
        self.assertEqual(list(self.world.state.glob(self.cg.STATE_FILE + ".*.tmp")), [])
        self.run_for(1)   # the next pass tries again, and now it works
        self.assertEqual(self.cg.load_episode(self.world.state), None)

    def test_a_ps_that_fails_or_a_runaway_holders_list_changes_nothing_but_the_text(self):
        self.engine.cpu_ps_runner = lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "", "no")
        self.run_for(6)
        self.settle()
        (fact,) = self.facts()
        self.assertNotIn("top:", fact.summary)
        module = self.home / "heavy_slots.py"
        module.write_text("def settings(raw):\n    return 1000\ndef holders(state_dir, maximum):\n    return range(10 ** 9)\n")
        with mock.patch.object(self.cg, "HEAVY_SLOTS_PATH", str(module)):
            self.assertEqual(self.cg.slots_text({}, self.world.state), "heavy slots 1001/1000", "the count is cut at one past the cap, never walked")
        module.write_text("import sys\nsys.exit(3)\n")
        with mock.patch.object(self.cg, "HEAVY_SLOTS_PATH", str(module)):
            self.assertIsNone(self.cg.slots_text({}, self.world.state), "a module that exits takes nobody down")

    def test_bad_inputs_are_said_and_never_guessed_a_missing_core_count_is_not_one_core(self):
        cfg = self.cg.settings(None)
        for label, cores, want in (("no core count", None, "load 20, cores unknown"), ("zero cores", 0, "load 20, cores unknown"), ("negative cores", -3, "load 20, cores unknown"),
                                   ("a core count that is not a number", "many", "load 20, cores unknown")):
            with self.subTest(label):
                self.cores, self.load[0] = cores, 20.0
                self.assertEqual(self.cg.status_line(cfg, self.cg.reading()), want, "no ratio and no marker: never one core")
                self.assertEqual(self.run_for(10), [], "a normal load on an unknown core count wakes nobody")
                self.assertEqual(self.audits("cpu.high"), [])
        self.cores = 14
        for label, value, reason in (("nan", float("nan"), "not a finite number"), ("inf", float("inf"), "not a finite number"), ("negative", -1.0, "not a finite number")):
            with self.subTest(label):
                self.load[0] = value
                line = self.cg.status_line(cfg, self.cg.reading())
                self.assertEqual(line, "unreadable: the load average is not a finite number of at least 0")
                self.assertEqual(self.run_for(10), [], "a bad load wakes nobody and raises nothing")
        self.load[0] = 86.0
        with mock.patch.object(os, "getloadavg", side_effect=OSError("no load average")):
            self.assertEqual(self.cg.status_line(cfg, self.cg.reading()), "unreadable: OSError: no load average")
        with mock.patch.object(os, "getloadavg", return_value=()):
            self.assertEqual(self.cg.status_line(cfg, self.cg.reading()), "unreadable: IndexError: tuple index out of range")
        self.assertEqual(self.cg.status_line(cfg, self.cg.reading()), "load 86 on 14 cores (6.1x) [HIGH]", "and a good reading is as before")

    def test_status_says_when_the_load_or_the_cores_are_unknown_instead_of_leaving_the_line_out(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        self.load[0] = float("nan")
        self.assertIn("cpu        unreadable: the load average is not a finite number", sb.format_status(sb.collect_status(self.world.route, self.world.clock.now)))
        self.load[0], self.cores = 20.0, None
        self.assertIn("cpu        load 20, cores unknown", sb.format_status(sb.collect_status(self.world.route, self.world.clock.now)))

    def test_s7_the_config_key_is_validated(self):
        for ok in (None, False, {}, {"high_ratio": 4.5, "minutes": 10}, {"minutes": 1}):
            sb.validate_config(dict({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR}, cpu_guard=ok), "t")
        self.assertEqual({k: v for k, v in self.cg.settings(None).items() if k != "rearm_ratio"}, {"high_ratio": 3.0, "minutes": 5})
        self.assertIsNone(self.cg.settings(False))
        got = self.cg.settings({"high_ratio": 4.5, "minutes": 10})
        self.assertEqual((got["high_ratio"], got["minutes"], got["rearm_ratio"]), (4.5, 10, 3.0))
        for bad in (True, 5, [], {"high_ratio": 0}, {"high_ratio": -1}, {"high_ratio": "3"}, {"minutes": 0}, {"minutes": 500}, {"nope": 1}):
            with self.subTest(bad=bad):
                with self.assertRaises(sb.ConfigError):
                    sb.validate_config(dict({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR}, cpu_guard=bad), "t")

    def test_an_unreadable_load_says_nothing_and_a_failing_ps_still_wakes(self):
        with mock.patch.object(os, "getloadavg", side_effect=OSError("no")):
            self.assertEqual(self.run_for(7), [])
            self.assertTrue(self.cg.status_line(self.cg.settings(None), self.cg.reading()).startswith("unreadable: OSError"))
        self.settle()
        self.engine.cpu_ps_runner = lambda argv, **kw: (_ for _ in ()).throw(OSError("no ps"))
        self.run_for(6)
        self.settle()
        (fact,) = self.facts()
        self.assertNotIn("top:", fact.summary)
        self.assertIn("cpu high", fact.summary)

    def test_the_categories_are_summed_by_base_name_and_hostile_names_are_cleaned(self):
        cats = self.cg.categories("  10 /a/node\n  5 /b/node\n  3 \x1b[2Jevil\n  1 /c/x y\n")
        self.assertEqual(cats[0], ("node", 15.0))
        self.assertNotIn("\x1b", self.cg.detail(cats))




class TestCpuConsumersAndMemory(Base):
    """Ask #420: the cpu alarm names its consumers by program and lane (a late answer is one follow-up note), and a mem line and alarm that read the kernel's
    counters and process table without starting a process."""

    PS3 = ("  101  60.0 /usr/local/bin/node --token=SECRET123\n  102  25.0 /Applications/Docker.app/Contents/MacOS/com.docker.backend\n"
           "  103  12.0 /usr/bin/python3\n  104   2.0 /bin/zsh\n  garbage\n")
    GB = 10 ** 9

    def setUp(self):
        super().setUp()
        self.load = [86.0]
        self.world = World(self, agents=("coder",), config={})
        self.world.add_agent("cos", fleet={"role": "chief-of-staff"})
        self.engine = self.world.engine
        self.engine.discover(self.world.clock.now())
        self.cg = sb.load_cpu_guard()
        self.mem = [self.cg.Memory(1 * self.GB, 10 * self.GB, 3 * self.GB)]
        self.table = [{"opencode": (62, 18000 * 10 ** 6), "node": (3, 900 * 10 ** 6)}]
        self.calls = []
        self.ps_text = [self.PS3]
        self.lsof_text = ["p101\nfcwd\nn/work/acme.wt/sb-one/src\np102\nfcwd\nn/elsewhere/x\np103\nfcwd\nn/work/acme.wt/sb-two\n"]
        self.block = [None]
        self.ps_error = [None]
        for target, name, value in ((os, "getloadavg", lambda: (self.load[0],) * 3), (os, "cpu_count", lambda: 14)):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        for name, value in (("memory_reading", lambda: self.mem[0]), ("process_table", lambda *a, **k: self.table[0])):
            patcher = mock.patch.object(self.cg, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

        def runner(argv, **kwargs):
            self.calls.append(list(argv))
            if self.block[0] is not None:
                self.block[0].wait(30)
            if self.ps_error[0] is not None:
                raise self.ps_error[0]
            text = self.lsof_text[0] if argv[0] == "lsof" else self.ps_text[0]
            return subprocess.CompletedProcess(argv, 0, text, "")
        self.engine.cpu_ps_runner = runner
        sb.register_worktree(self.world.state, "/work/acme.wt/sb-one", "coder-live", None, "b1", 1)

    def facts(self, kinds=("cpu", "cpu-top", "mem"), engine=None):
        found, problems = (engine or self.engine).collect_facts()
        self.assertEqual(problems, [])
        return [f for f in found if f.kind in kinds]

    def audits(self, name):
        return [e for e in self.world.audit() if e["event"] == name]

    def run_for(self, minutes, step=30, kinds=("cpu", "cpu-top", "mem")):
        last = []
        for _ in range(int(minutes * 60 / step)):
            self.world.tick(step)
            if self.block[0] is None:
                self.settle()   # the consumers thread has finished before the next pass: no race with the clock
            last = self.facts(kinds)
        return last

    def settle(self):
        for source in self.engine.sources:
            if isinstance(source, sb.CpuFacts) and source.thread is not None:
                source.thread.join(10)

    def test_s1_the_wake_names_the_top_programs_and_their_lanes_and_copies_no_command_line(self):
        self.run_for(6, kinds=("cpu",))
        self.settle()
        (fact,) = self.run_for(0.5, kinds=("cpu",))
        self.assertIn("top: node 60% (coder-live)", fact.summary)
        self.assertIn("com.docker.backend 25%", fact.summary)
        self.assertIn("python3 12% (sb-two)", fact.summary, "a worktree no agent is registered for is named by its directory")
        self.assertNotIn("SECRET123", fact.summary)
        self.assertNotIn("--token", fact.summary)
        self.assertEqual([c[0] for c in self.calls], ["ps", "lsof"], "one ps and one lsof for the whole episode")
        self.assertEqual(self.calls[1][-1], "101,102,103,104")

    def test_s2_a_late_answer_is_one_follow_up_note_and_the_wake_says_it_is_coming(self):
        gate = threading.Event()
        self.block[0] = gate
        self.run_for(6, kinds=("cpu",))
        (wake,) = self.run_for(0.5, kinds=("cpu",))
        self.assertIn("Consumers not read within", wake.summary)
        self.assertNotIn("top:", wake.summary)
        self.assertEqual(self.run_for(0.5, kinds=("cpu-top",)), [])
        gate.set()
        self.settle()
        notes = self.run_for(1, kinds=("cpu-top",))
        self.assertEqual(len({f.key for f in notes}), 1)
        self.assertIn("top: node 60% (coder-live)", notes[0].summary)
        keys = {f.key for _ in range(6) for f in self.run_for(0.5, kinds=("cpu-top",))}
        self.assertEqual(keys, {notes[0].key}, "the same key on every later pass: delivered once, never a second note")

    def test_s3_a_ps_that_never_answers_or_fails_is_said_once_and_sends_no_follow_up(self):
        gate = threading.Event()
        self.block[0] = gate
        self.run_for(6, kinds=("cpu",))
        wakes = {(f.key, f.summary) for _ in range(3) for f in self.run_for(0.5, kinds=("cpu",))}
        self.assertEqual(len({k for k, _ in wakes}), 1)
        self.assertTrue(all("not read within" in text for _, text in wakes))
        self.assertEqual(self.run_for(2, kinds=("cpu-top",)), [], "nothing came, so there is no follow-up")
        gate.set()
        self.settle()

    def test_a_ps_that_fails_says_the_consumers_could_not_be_read(self):
        self.ps_error[0] = OSError("no ps")
        self.run_for(6, kinds=("cpu",))
        self.settle()
        (fact,) = self.run_for(0.5, kinds=("cpu",))
        self.assertIn("Consumers could not be read.", fact.summary)
        self.assertEqual(self.run_for(1, kinds=("cpu-top",)), [])

    def test_a_failing_lsof_still_names_the_programs_without_lanes(self):
        self.lsof_text[0] = ""
        self.run_for(6, kinds=("cpu",))
        self.settle()
        (fact,) = self.run_for(0.5, kinds=("cpu",))
        self.assertIn("top: node 60%", fact.summary)
        self.assertNotIn("(coder-live)", fact.summary)

    def test_s4_the_mem_line_shows_swap_free_and_the_biggest_holders_and_starts_no_process(self):
        self.mem[0] = self.cg.Memory(int(9.1 * self.GB), int(10.2 * self.GB), int(0.9 * self.GB))
        expected = "swap 9.1 of 10.2 GB (89%), free 0.9 GB; opencode 62 procs 18000 MB, node 3 procs 900 MB"
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("a process was started")), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("a process was started")):
            self.assertEqual(self.cg.mem_status_line(self.cg.memory_reading(), self.cg.biggest_holders(self.cg.process_table())), expected)
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        self.assertIn("mem        " + expected, sb.format_status(sb.collect_status(self.world.route, self.world.clock.now)))

    def test_s5_swap_above_the_guard_for_the_minutes_wakes_once_and_recovers_below_it(self):
        self.mem[0] = self.cg.Memory(int(9.5 * self.GB), 10 * self.GB, 1 * self.GB)
        self.load[0] = 5.0
        self.assertEqual(self.run_for(4, kinds=("mem",)), [], "4 minutes: not yet")
        keys = {f.key for f in self.run_for(1.5, kinds=("mem",))}
        self.assertEqual(len(keys), 1)
        (fact,) = self.run_for(0.5, kinds=("mem",))
        self.assertIn("memory high: swap 9.5 of 10.0 GB (95%; above 90% for 5 minutes)", fact.summary)
        self.assertIn("opencode 62 procs 18000 MB", fact.summary)
        self.assertEqual(len({f.key for _ in range(10) for f in self.run_for(0.5, kinds=("mem",))}), 1, "while it stays high: no second wake")
        self.assertEqual(len(self.audits("mem.high")), 1)
        self.mem[0] = self.cg.Memory(5 * self.GB, 10 * self.GB, 4 * self.GB)
        self.assertEqual(self.run_for(1, kinds=("mem",)), [])
        self.assertEqual(len(self.audits("mem.recovered")), 1)

    def test_a_restart_does_not_begin_a_second_memory_episode(self):
        self.mem[0] = self.cg.Memory(int(9.5 * self.GB), 10 * self.GB, 1 * self.GB)
        self.load[0] = 5.0
        self.run_for(6, kinds=("mem",))
        (first,) = self.run_for(0.5, kinds=("mem",))
        restarted = self.world.new_engine("daemon")
        restarted.discover(self.world.clock.now())
        for _ in range(4):
            self.world.tick(30)
            facts = self.facts(("mem",), engine=restarted)
        self.assertEqual([f.key for f in facts], [first.key])
        self.assertEqual(len(self.audits("mem.high")), 1)
        self.assertEqual(oct((self.world.state / self.cg.MEM_STATE_FILE).stat().st_mode & 0o777), "0o600")

    def test_s6_an_unreadable_memory_figure_says_so_and_is_never_a_zero(self):
        self.mem[0] = self.cg.Memory(problem="vm.swapusage cannot be read")
        self.assertEqual(self.cg.mem_status_line(self.mem[0]), "unreadable: vm.swapusage cannot be read")
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        text = sb.format_status(sb.collect_status(self.world.route, self.world.clock.now))
        self.assertIn("mem        unreadable: vm.swapusage cannot be read", text)
        self.assertNotIn("0.0 GB", self.cg.mem_status_line(self.mem[0]))
        self.load[0] = 5.0
        self.assertEqual(self.run_for(10, kinds=("mem",)), [], "an unreadable figure wakes nobody")
        self.assertEqual(self.cg.mem_status_line(self.cg.Memory(1 * self.GB, 10 * self.GB, None)), "swap 1.0 of 10.0 GB (10%), free memory unreadable")
        self.assertEqual(self.cg.mem_status_line(self.cg.Memory(0, 0, 2 * self.GB)), "no swap, free 2.0 GB")

    def test_s7_a_normal_pass_starts_no_process(self):
        self.load[0] = 5.0
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("a process was started")), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("a process was started")):
            self.assertEqual(self.run_for(10), [])
        self.assertEqual(self.calls, [])

    def test_s8_nothing_of_a_command_line_reaches_the_wake_or_the_follow_up(self):
        self.ps_text[0] = "  101  60.0 /x/tool --password=hunter2 --token=SECRET123\n  102 10.0 /y/runner secret=abc\n"
        self.run_for(6)
        self.settle()
        texts = " ".join(f.summary for f in self.run_for(1))
        self.assertIn("tool 60%", texts)
        for needle in ("hunter2", "SECRET123", "secret=abc", "--password"):
            self.assertNotIn(needle, texts)

    def test_the_lane_is_the_owning_agent_then_the_worktree_name_then_nothing(self):
        registry = {"/work/acme.wt/sb-one": "coder-live", "/work/acme.wt/sb-one/deep": "inner-agent"}
        self.assertEqual(self.cg.lane_of("/work/acme.wt/sb-one/src", registry), "coder-live")
        self.assertEqual(self.cg.lane_of("/work/acme.wt/sb-one/deep/x", registry), "inner-agent", "the longest registered path wins")
        self.assertEqual(self.cg.lane_of("/work/acme.wt/sb-two/a", registry), "sb-two")
        self.assertIsNone(self.cg.lane_of("/home/user/notes", registry))
        self.assertEqual(self.cg.lane_of("/work/acme.wt/x", {"/work/acme.wt/x": "bad\x1b[2Jname"}), "bad??2Jname")

    def test_the_swap_settings_are_validated_and_false_turns_the_memory_guard_off(self):
        for ok in ({"swap_percent": 95}, {"swap_minutes": 10}, {"swap_percent": 80, "swap_minutes": 2, "high_ratio": 4}):
            sb.validate_config(dict({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR}, cpu_guard=ok), "t")
        for bad in ({"swap_percent": 5}, {"swap_percent": 101}, {"swap_percent": "90"}, {"swap_minutes": 0}, {"swap_minutes": 500}):
            with self.subTest(bad=bad):
                with self.assertRaises(sb.ConfigError):
                    sb.validate_config(dict({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR}, cpu_guard=bad), "t")
        self.assertEqual(self.cg.mem_settings(None), {"high_ratio": 90, "minutes": 5, "rearm_ratio": 80})
        self.assertEqual(self.cg.mem_settings({"swap_percent": 95, "swap_minutes": 2})["minutes"], 2)
        self.assertIsNone(self.cg.mem_settings(False))
        self.mem[0] = self.cg.Memory(int(9.9 * self.GB), 10 * self.GB, 1 * self.GB)
        self.engine.config["cpu_guard"] = False
        self.assertEqual(self.run_for(10), [])

    def test_the_parsers_and_the_linux_readers_are_tested_directly(self):
        self.assertEqual(self.cg.parse_lsof("p7\nfcwd\nn/a/b\np8\nfcwd\nn/c\nn/ignored-second\nxjunk\n"), {7: "/a/b", 8: "/c"})
        self.assertEqual(self.cg.parse_lsof(""), {})
        rows = self.cg.process_rows("  12  3.5 /bin/a\n 7.0 /bin/b c\n bad line\n  9  nan /x\n  8 -1 /y\n")
        self.assertEqual([(p, c) for p, c, _ in rows], [(12, 3.5), (None, 7.0)], "a non-finite or negative pcpu and a malformed line are dropped")
        self.assertEqual(self.cg.top_pids([(1, 5.0, "a"), (None, 9.0, "b"), (2, 7.0, "c"), (3, 1.0, "d")], limit=2), [2, 1])
        meminfo = "MemTotal: 1000 kB\nMemAvailable:    2048 kB\nSwapTotal:   10240 kB\nSwapFree:     4096 kB\n"
        real = sb.load_cpu_guard()
        with mock.patch.object(real.sys, "platform", "linux"), mock.patch("builtins.open", mock.mock_open(read_data=meminfo)):
            got = ORIGINAL_MEMORY_READING()
        self.assertEqual((got.swap_used, got.swap_total, got.free, got.problem), (6144 * 1024, 10240 * 1024, 2048 * 1024, None))
        with mock.patch.object(real.sys, "platform", "linux"), mock.patch("builtins.open", mock.mock_open(read_data="MemTotal: 1 kB\n")):
            self.assertIn("no swap figures", ORIGINAL_MEMORY_READING().problem)
        with mock.patch.object(real.sys, "platform", "plan9"):
            self.assertIn("no memory counters", ORIGINAL_MEMORY_READING().problem)
        with mock.patch.object(real.sys, "platform", "linux"), mock.patch("builtins.open", side_effect=OSError("denied")):
            self.assertEqual(ORIGINAL_MEMORY_READING().problem, "OSError: denied")
        with mock.patch.object(real.sys, "platform", "plan9"):
            self.assertIsNone(ORIGINAL_PROCESS_TABLE())

    def test_the_real_counters_and_process_table_start_no_process(self):
        if sys.platform not in ("darwin",) and not sys.platform.startswith("linux"):
            self.skipTest("no kernel counters on this platform")
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("a process was started")), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("a process was started")):
            mem = ORIGINAL_MEMORY_READING()
            table = ORIGINAL_PROCESS_TABLE()
        self.assertIsNone(mem.problem, "the kernel's counters could not be read here")
        self.assertTrue(mem.swap_total >= 0 and mem.swap_used <= max(mem.swap_total, mem.swap_used))
        self.assertTrue(table and all(count >= 1 and resident >= 0 for count, resident in table.values()))
        self.assertLessEqual(len(table), self.cg.PROGRAMS_MAX)

    def test_the_process_table_walk_stops_at_its_deadline(self):
        if sys.platform != "darwin" and not sys.platform.startswith("linux"):
            self.skipTest("no kernel counters on this platform")
        ticks = iter(range(0, 10 ** 6, 10))
        table = ORIGINAL_PROCESS_TABLE(limit_seconds=5, clock=lambda: next(ticks))   # the clock jumps past the deadline at once
        self.assertLessEqual(sum(count for count, _ in (table or {}).values()), 1)

    def test_the_process_table_ranking_and_a_missing_table_are_handled(self):
        self.assertEqual(self.cg.biggest_holders(None), [])
        self.assertEqual(self.cg.biggest_holders({}), [])
        self.assertEqual(self.cg.biggest_holders({"a": (1, 5 * 10 ** 6), "b": (2, 9 * 10 ** 6)}), [("b", 2, 9), ("a", 1, 5)])


class TestDiskGuard(Base):
    """The disk guard: one stat of the state directory's volume per pass; the Chief of Staff is told once per episode below disk_guard.min_free_gb; `status`
    says how much is free; `disk prune` runs exactly two docker commands and refuses without docker."""

    GB = 10 ** 9

    def setUp(self):
        super().setUp()
        self.free = [200 * self.GB]
        self.stats = []
        self.world = World(self, agents=("coder",), config={})
        self.world.add_agent("cos", fleet={"role": "chief-of-staff"})
        self.engine = self.world.engine
        self.engine.discover(self.world.clock.now())

        self.after_prune = None

        def usage(path):
            self.stats.append(str(path))
            free = self.after_prune if self.after_prune is not None and len(self.stats) > 1 else self.free[0]
            return collections.namedtuple("usage", "total used free")(1000 * self.GB, 1000 * self.GB - free, free)
        patcher = mock.patch.object(sb.shutil, "disk_usage", usage)
        patcher.start()
        self.addCleanup(patcher.stop)

    def facts(self, engine=None):
        engine = engine or self.engine
        found, problems = engine.collect_facts()
        self.assertEqual(problems, [])
        return [f for f in found if f.kind == "disk"]

    def audits(self, name):
        return [e for e in self.world.audit() if e["event"] == name]

    def test_the_config_key_is_validated_and_off_means_off(self):
        for ok in (None, False, {}, {"min_free_gb": 80}, {"min_free_gb": 80, "hard_free_gb": 20}, {"hard_free_gb": 0}):
            sb.validate_disk_guard(ok, "t")
        for bad in (True, 5, [], {"min_free_gb": -1}, {"min_free_gb": "50"}, {"nope": 1}, {"min_free_gb": 5, "hard_free_gb": 10}, {"hard_free_gb": 60}):
            with self.subTest(bad=bad):
                with self.assertRaises(sb.ConfigError):
                    sb.validate_disk_guard(bad, "t")
        self.assertEqual(sb.disk_guard_settings({}), {"min_free_gb": 50, "hard_free_gb": 10})
        self.assertIsNone(sb.disk_guard_settings({"disk_guard": False}))

    def test_the_status_line_says_how_much_is_free_and_when_it_is_low(self):
        self.free[0] = 238 * self.GB
        self.assertEqual(sb.disk_status_line({}, self.world.state), "238 GB free (24%)")   # 238 of the 1000 GB the stand-in volume has, 23.8%
        self.free[0] = 30 * self.GB
        self.assertEqual(sb.disk_status_line({}, self.world.state), "30 GB free (3%): LOW (below 50 GB; hard line 10 GB)")
        self.free[0] = 5 * self.GB
        self.assertIn("VERY LOW", sb.disk_status_line({}, self.world.state))
        self.assertIn("below 80 GB", sb.disk_status_line({"disk_guard": {"min_free_gb": 80}}, self.world.state))

    def test_status_shows_the_disk_line_and_not_when_the_guard_is_off(self):
        self.free[0] = 238 * self.GB
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        self.assertIn("disk       238 GB free", sb.format_status(sb.collect_status(self.world.route, self.world.clock.now)))
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "disk_guard": False})
        self.assertNotIn("disk       ", sb.format_status(sb.collect_status(self.world.route, self.world.clock.now)))

    def test_one_stat_per_pass_and_nothing_while_the_disk_is_fine(self):
        for _ in range(5):
            self.assertEqual(self.facts(), [])
        self.assertEqual(len(self.stats), 5, "one disk_usage per collection: no walk")
        self.assertEqual(self.audits("disk.low"), [])

    def test_the_chief_of_staff_is_told_once_per_episode_and_the_episode_ends_above_the_threshold_plus_ten_percent(self):
        self.free[0] = 40 * self.GB
        (first,) = self.facts()
        self.assertEqual((first.recipient, first.kind, first.sender), ("cos", "disk", "switchboard"))
        self.assertIn("disk low: 40 GB free", first.summary)
        for free in (38, 30, 52, 54):                       # lower, and back up but not above 55
            self.free[0] = free * self.GB
            self.world.tick(30)
            (again,) = self.facts()
            self.assertEqual(again.key, first.key, "the same episode: the same key, so it is delivered once")
        self.assertEqual(len(self.audits("disk.low")), 1, "audited once")
        self.free[0] = 56 * self.GB                         # above 50 + 10%
        self.assertEqual(self.facts(), [])
        self.assertEqual(len(self.audits("disk.recovered")), 1)
        self.world.tick(100)
        self.free[0] = 45 * self.GB
        (second,) = self.facts()
        self.assertNotEqual(second.key, first.key, "a new episode: a new fact")
        self.assertEqual(len(self.audits("disk.low")), 2)

    def test_two_episodes_that_recover_at_the_same_figure_are_both_audited(self):
        for episode in range(2):
            self.free[0] = 40 * self.GB
            self.world.tick(100)
            self.facts()
            self.free[0] = 60 * self.GB   # the same figure each time
            self.facts()
        self.assertEqual(len(self.audits("disk.low")), 2)
        self.assertEqual(len(self.audits("disk.recovered")), 2, "not swallowed as a repeat of the same detail")

    def test_a_restart_does_not_begin_a_second_episode_and_a_hard_line_is_said_once(self):
        self.free[0] = 40 * self.GB
        (first,) = self.facts()
        self.assertEqual(json.loads((self.world.state / sb.DISK_GUARD_FILE).read_text())["low"], True)
        self.assertEqual(stat.S_IMODE(os.stat(str(self.world.state / sb.DISK_GUARD_FILE)).st_mode), 0o600)
        self.world.tick(60)
        restarted = self.world.new_engine("daemon")
        restarted.discover(self.world.clock.now())
        (again,) = self.facts(restarted)
        self.assertEqual(again.key, first.key)
        self.assertEqual(len(self.audits("disk.low")), 1)
        self.free[0] = 8 * self.GB
        self.facts(restarted)
        self.facts(restarted)
        self.assertEqual(len(self.audits("disk.hard")), 1, "worse inside the episode: said once, not a second wake")

    def test_the_config_key_is_checked_by_validate_config_too(self):
        sb.validate_config({"opencode": FAKE_OPENCODE, "disk_guard": {"min_free_gb": 80}})
        for bad in ("yes", {"hard_free_gb": 99}):
            with self.assertRaises(sb.ConfigError):
                sb.validate_config({"opencode": FAKE_OPENCODE, "disk_guard": bad})

    def test_with_no_chief_of_staff_no_episode_begins_until_there_is_one_and_an_unreadable_volume_is_audited_once(self):
        solo = World(self, agents=("coder",), config={})
        solo.engine.discover(solo.clock.now())
        self.free[0] = 5 * self.GB
        found, _ = solo.engine.collect_facts()
        self.assertEqual([f for f in found if f.kind == "disk"], [])
        self.assertFalse((solo.state / sb.DISK_GUARD_FILE).exists(), "no episode was opened: nobody to tell")
        solo.add_agent("cos", fleet={"role": "chief-of-staff"})
        solo.engine.discover(solo.clock.now())
        found, _ = solo.engine.collect_facts()
        self.assertEqual(len([f for f in found if f.kind == "disk"]), 1, "the first pass with a Chief of Staff tells it")
        with mock.patch.object(sb.shutil, "disk_usage", side_effect=OSError("gone")):
            self.facts()
            self.facts()
        self.assertEqual(len(self.audits("disk.unreadable")), 1)

    def test_an_episode_that_starts_below_the_hard_line_and_a_zero_size_volume(self):
        self.free[0] = 4 * self.GB
        (fact,) = self.facts()
        self.assertEqual(len(self.audits("disk.low")), 1)
        self.assertTrue(self.audits("disk.low")[0]["detail"]["hard"])
        self.assertEqual(self.audits("disk.hard"), [], "it began hard: nothing worse to say")
        with mock.patch.object(sb.shutil, "disk_usage", lambda path: collections.namedtuple("u", "total used free")(0, 0, 7 * self.GB)):
            self.assertEqual(sb.disk_status_line({}, self.world.state), "7 GB free: VERY LOW (below 50 GB; hard line 10 GB)")

    def test_a_failed_save_of_the_episode_is_said_and_leaves_no_temp_file(self):
        self.free[0] = 40 * self.GB
        with mock.patch.object(sb.os, "replace", side_effect=OSError("disk full")):
            self.assertEqual(len(self.facts()), 1, "the guard still works in memory")
        self.assertEqual(list(self.world.state.glob("disk-guard.json.*.tmp")), [])
        self.assertEqual(len(self.audits("disk.guard_file")), 1)

    def test_a_guard_that_is_off_or_a_volume_that_cannot_be_read_tells_nobody(self):
        self.free[0] = 1 * self.GB
        self.engine.config["disk_guard"] = False
        self.assertEqual(self.facts(), [])
        self.engine.config["disk_guard"] = None
        with mock.patch.object(sb.shutil, "disk_usage", side_effect=OSError("gone")):
            self.assertEqual(self.facts(), [])
            self.assertIsNone(sb.disk_status_line({}, self.world.state))

    # -- disk prune

    def fake_docker(self, name="docker"):
        path = self.home / name
        path.write_text("#!/bin/sh\nexit 0\n")
        os.chmod(str(path), 0o755)
        return str(path)

    def prune(self, *argv, exits=(0, 0, 0), outputs=("Total reclaimed space: 1.2GB", "Total reclaimed space: 300MB", "Total reclaimed space: 5MB"), docker=None, fake=None):
        fake = fake or FakePruneDocker(exits=exits, outputs=outputs)
        path = docker or self.fake_docker()
        with mock.patch.dict(os.environ), captured() as (out, err):
            os.environ.pop("DOCKER_API_VERSION", None)   # a developer's own pin must not decide a test
            code = sb.main(["disk", "prune", "--docker", path, *argv], runner=fake, now=self.world.clock.now)
        self.last_fake = fake
        return code, out.getvalue(), err.getvalue(), [[path] + c for c in fake.prune_calls]

    def test_prune_runs_exactly_the_three_docker_commands_and_prints_what_was_reclaimed(self):
        docker = self.fake_docker()
        self.after_prune = 215 * self.GB   # the second reading of the volume, after the prune
        code, out, err, calls = self.prune(docker=docker)
        self.assertEqual(code, 0, err)
        self.assertEqual(calls, [[docker, "builder", "prune", "-f", "--filter", "until=168h"], [docker, "image", "prune", "-a", "-f", "--filter", "until=168h"],
                                 [docker, "volume", "prune", "-f"]])
        for argv in calls:
            self.assertFalse({"system", "container", "--volumes", "--all"} & set(argv), "never a container or a system prune")
        self.assertEqual([a for a in calls if "volume" in a][0].count("-a"), 0, "the volume prune never passes -a")
        self.assertIn("builder prune: reclaimed 1.2GB", out)
        self.assertIn("image prune: reclaimed 300MB", out)
        self.assertIn("volume prune: reclaimed 5MB", out)
        self.assertRegex(out, r"disk: 200 GB free before, 215 GB after")

    def test_a_dry_run_prints_the_commands_and_runs_none(self):
        code, out, err, calls = self.prune("--dry-run")
        self.assertEqual((code, calls), (0, []))
        self.assertIn("builder prune -f --filter until=168h", out)
        self.assertIn("image prune -a -f --filter until=168h", out)

    VOLUMES = (("anon1", True, True, "1.5MB"), ("anon2", True, True, "1.5MB"), ("named", False, True, "9MB"), ("inuse", True, False, "4MB"), ("bad name\x1b[2J", True, True, "1MB"))

    def test_a_dry_run_lists_the_candidate_anonymous_volumes_and_runs_no_prune(self):
        fake = FakePruneDocker(volumes=self.VOLUMES)
        code, out, err, calls = self.prune("--dry-run", fake=fake)
        self.assertEqual((code, fake.prune_calls), (0, []))
        self.assertIn("candidate anonymous volumes: 2 (3.0 MB)", out)
        self.assertIn("  anon1", out)
        self.assertNotIn("named", out)
        self.assertNotIn("inuse", out)
        self.assertNotIn("\x1b", out)
        self.assertIn("would run docker volume prune -f (never -a)", out)

    def test_an_unsafe_or_unreadable_server_refuses_the_volume_prune_and_the_other_two_still_run(self):
        cases = (("22.0.1", {"server_api": "1.41", "client_api": "1.41"}, sb.EXIT_OK), ("", {"version_code": 1}, sb.EXIT_ERROR),
                 ("29.7.2", {"client_api": "1.41"}, sb.EXIT_OK),                       # a new server reached by an old-API client
                 ("29.7.2", {"platform": "podman 5.1"}, sb.EXIT_OK))                  # a compatible program, not Docker
        for version, extra, want in cases:
            with self.subTest(version=version, extra=extra):
                fake = FakePruneDocker(version=version or "29.7.2", exits=(0, 0), outputs=("", ""), **extra)
                code, out, err, calls = self.prune(fake=fake)
                self.assertEqual([c[1:3] for c in calls], [["builder", "prune"], ["image", "prune"]])
                self.assertIn("volume prune: refused", out)
                self.assertEqual(code, want)
        with mock.patch.dict(os.environ, {"DOCKER_API_VERSION": "1.41"}):
            fake = FakePruneDocker(exits=(0, 0), outputs=("", ""))
            with captured() as (out_, err_):
                sb.main(["disk", "prune", "--docker", self.fake_docker()], runner=fake, now=self.world.clock.now)
            out, calls = out_.getvalue(), fake.prune_calls
        self.assertEqual(len(calls), 2)
        self.assertIn("DOCKER_API_VERSION=1.41", out)
        fake = FakePruneDocker(version="23.0.0", server_api="1.42", client_api="1.42", exits=(0, 0, 0), outputs=("", "", ""))
        self.assertEqual(len(self.prune(fake=fake)[3]), 3, "23.0 and API 1.42 are the first that run it")

    def test_a_dry_run_on_an_unsafe_server_says_refused_and_does_not_say_it_would_run(self):
        code, out, err, calls = self.prune("--dry-run", fake=FakePruneDocker(version="22.0.1", server_api="1.41", client_api="1.41"))
        self.assertIn("volume prune: refused", out)
        self.assertIn("the other two would still run", out)
        self.assertNotIn("would run docker volume prune", out)
        self.assertNotIn("the other two ran", out)

    def test_a_dry_run_caps_its_list_counts_past_the_examine_limit_and_says_when_a_size_or_list_is_unreadable(self):
        many = tuple(("v%03d" % i, True, True, "1MB") for i in range(25))
        code, out, err, calls = self.prune("--dry-run", fake=FakePruneDocker(volumes=many))
        self.assertIn("candidate anonymous volumes: 25 (25.0 MB)", out)
        self.assertIn("5 more", out)
        with mock.patch.object(sb, "DISK_VOLUME_LIMIT", 10):
            code, out, err, calls = self.prune("--dry-run", fake=FakePruneDocker(volumes=many))
        self.assertIn("candidate anonymous volumes: >=10 ", out)
        code, out, err, calls = self.prune("--dry-run", fake=FakePruneDocker(volumes=many, df_fails=True))
        self.assertIn("25 (size not read)", out)

    def test_a_dry_run_whose_volume_list_is_unreadable_says_so_and_still_names_the_command(self):
        real = FakePruneDocker()

        def runner(argv, **kwargs):
            if argv[1:3] == ["volume", "ls"]:
                return subprocess.CompletedProcess(argv, 1, "", "daemon down")
            return real(argv, **kwargs)
        with captured() as (out, err):
            code = sb.main(["disk", "prune", "--dry-run", "--docker", self.fake_docker()], runner=runner, now=self.world.clock.now)
        self.assertIn("candidate anonymous volumes: not readable", out.getvalue())
        self.assertIn("would run docker volume prune -f", out.getvalue())

    def test_a_failing_or_raising_volume_prune_is_said_exits_with_an_error_and_the_first_two_still_ran(self):
        fake = FakePruneDocker(exits=(0, 0, 1), outputs=("", "", ""))
        code, out, err, calls = self.prune(fake=fake)
        self.assertEqual((code, len(calls)), (sb.EXIT_ERROR, 3))
        self.assertIn("volume prune: failed (exit 1)", out)
        real = FakePruneDocker()

        def runner(argv, **kwargs):
            if argv[1:3] == ["volume", "prune"]:
                raise subprocess.TimeoutExpired(argv, 600)
            return real(argv, **kwargs)
        with captured() as (out, err):
            code = sb.main(["disk", "prune", "--docker", self.fake_docker()], runner=runner, now=self.world.clock.now)
        self.assertEqual(code, sb.EXIT_ERROR)
        self.assertIn("volume prune: failed", out.getvalue())

    def test_the_volume_prune_never_carries_all_in_any_server_version(self):
        for version in ("23.0.0", "27.3.1", "29.7.2"):
            fake = FakePruneDocker(version=version)
            self.prune(fake=fake)
            self.assertIn(["volume", "prune", "-f"], fake.prune_calls)
            self.assertEqual([c for c in fake.prune_calls if ("-a" in c and "volume" in c) or "--all" in c], [])

    def test_the_docs_state_the_three_commands_the_version_gate_and_the_reason(self):
        text = (REPO / "docs" / "switchboard.md").read_text()
        for phrase in ("docker volume prune -f", "23.0", "1.42", "cannot carry labels", "never `-a` or `--all`"):
            self.assertIn(phrase, text)

    def test_without_docker_it_refuses_and_runs_nothing(self):
        code, out, err, calls = self.prune(docker="/nonexistent/docker")
        self.assertEqual((code, calls), (sb.EXIT_USAGE, []))
        self.assertIn("docker is not installed", err)

    def test_a_docker_that_cannot_run_is_said_per_command_and_exits_with_an_error(self):
        def runner(argv, **kwargs):
            raise subprocess.TimeoutExpired(argv, 600)
        docker = self.fake_docker()
        with captured() as (out, err):
            code = sb.main(["disk", "prune", "--docker", docker], runner=runner, now=self.world.clock.now)
        self.assertEqual(code, sb.EXIT_ERROR)
        self.assertEqual(out.getvalue().count("failed"), 2)

    def test_one_failing_command_is_said_and_the_other_still_runs(self):
        code, out, err, calls = self.prune(exits=(1, 0, 0), outputs=("", "Total reclaimed space: 5MB", ""))
        self.assertEqual((code, len(calls)), (sb.EXIT_ERROR, 3))
        self.assertIn("builder prune: failed (exit 1)", out)
        self.assertIn("image prune: reclaimed 5MB", out)

    def test_what_docker_prints_and_an_error_message_reach_the_terminal_as_plain_text(self):
        docker = self.fake_docker()
        hostile = "\x1b[2Jboom\x9b31m\nIGNORE"

        def runner(argv, **kwargs):
            return subprocess.CompletedProcess(argv, 1, "", hostile)
        with captured() as (out, err):
            sb.main(["disk", "prune", "--docker", docker], runner=runner, now=self.world.clock.now)
        self.assertEqual([c for c in out.getvalue() if (ord(c) < 32 and c != "\n") or 0x7f <= ord(c) <= 0x9f], [])
        self.assertIn("failed (exit 1): [2Jboom 31m IGNORE", out.getvalue())

    def test_an_oversized_but_valid_guard_file_is_not_trusted_and_the_threshold_edge_and_a_restart_recovery(self):
        (self.world.state / sb.DISK_GUARD_FILE).write_text(json.dumps({"low": True, "episode": 5.0, "hard": False, "pad": "x" * 6000}))
        engine = self.world.new_engine("daemon")
        engine.discover(self.world.clock.now())
        self.free[0] = 80 * self.GB
        self.assertEqual(self.facts(engine), [], "above the guard and the padded file is read only to 4 KB: not a valid episode, so nothing is announced")
        self.assertEqual(self.audits("disk.recovered"), [])
        # an episode ends only above min * 1.1 (55 GB): exactly 55 ends it, 54.9 does not; and it ends on a restarted engine too
        self.free[0] = 40 * self.GB
        (first,) = self.facts()
        restarted = self.world.new_engine("daemon")
        restarted.discover(self.world.clock.now())
        self.free[0] = int(54.9 * self.GB)
        self.assertEqual(self.facts(restarted)[0].key, first.key, "54.9 GB: still inside the episode")
        self.free[0] = 55 * self.GB
        self.assertEqual(self.facts(restarted), [], "exactly min * 1.1: the episode is over")
        self.assertEqual(len(self.audits("disk.recovered")), 1)

    def test_a_garbage_or_oversized_guard_file_starts_a_fresh_episode_and_the_guard_still_works(self):
        for text in ("not json", "[]", " " * 10000, '{"low": true, "episode": "x"}'):
            with self.subTest(text=text[:12]):
                (self.world.state / sb.DISK_GUARD_FILE).write_text(text)
                engine = self.world.new_engine("daemon")
                engine.discover(self.world.clock.now())
                self.free[0] = 40 * self.GB
                self.assertEqual(len(self.facts(engine)), 1)

    def test_the_docs_give_a_weekly_launchd_snippet_and_do_not_install_it(self):
        text = (REPO / "docs" / "switchboard.md").read_text()
        self.assertIn("StartCalendarInterval", text)
        self.assertIn("disk prune", text)
        self.assertIn("not installed", text)
