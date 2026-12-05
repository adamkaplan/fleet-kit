"""Test classes moved out of bin/test-switchboard (text unchanged): cases_16."""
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


class TestFakeV2(Base):
    """The fakes are only worth what their fidelity to the spikes is worth."""

    def setUp(self):
        super().setUp()
        self.world = World(self, agents=("platform",))
        self.client = sb.V2Client(FAKE_OPENCODE, {}, self.world.v2, 5)
        self.sid = self.world.sessions["platform"]

    def synthetic(self, key, resume, delivery):
        return self.client.synthetic(self.sid, "item %s" % key, {"fleet": {"keys": [key], "from": "switchboard"}},
                                     resume, delivery, sb.derive_message_id(self.sid, [key]))

    def test_a_note_on_an_idle_session_starts_nothing_and_rides_the_next_prompt(self):
        self.synthetic("n1", False, "steer")
        self.assertEqual(self.world.model_calls("platform"), [])
        self.assertEqual([_record_keys(i) for i in self.client.inbox_list(self.sid)], [["n1"]])
        self.world.tick(30)
        self.world.you("platform", "hello")
        start = self.world.model_calls("platform")
        self.assertEqual([[i["type"] for i in c["inputs"]] for c in start], [["synthetic", "user"]])
        oldest_first = list(reversed(self.client.message_list(self.sid)))
        self.assertEqual([m["type"] for m in oldest_first[:2]], ["synthetic", "user"])

    def test_a_queued_note_comes_after_the_reply_with_a_model_call_of_its_own(self):
        self.synthetic("q1", False, "queue")
        self.world.you("platform")
        phases = [(c["phase"], [i["keys"] for i in c["inputs"]]) for c in self.world.model_calls("platform")]
        self.assertEqual(phases, [("turn_start", [[]]), ("after_reply", [["q1"]])])

    def test_a_wake_starts_an_idle_session_at_once(self):
        self.synthetic("w1", True, "queue")
        self.assertEqual([c["phase"] for c in self.world.model_calls("platform")], ["turn_start"])
        self.assertEqual(self.client.inbox_list(self.sid), [])

    def test_a_busy_wake_runs_after_the_final_reply_in_one_busy_span(self):
        self.world.v2.start_turn(self.sid, "task", fleet=True, lasts=60, steps=3)
        self.world.tick(5)
        self.synthetic("w2", True, "queue")
        self.world.tick(60)
        calls = [(c["phase"], c["at"] - EPOCH, [i["keys"] for i in c["inputs"]])
                 for c in self.world.model_calls("platform")]
        self.assertEqual(calls, [("turn_start", 0, [[]]), ("between_steps", 20, []), ("between_steps", 40, []),
                                 ("after_reply", 60, [["w2"]])])
        self.assertEqual(self.world.v2.sessions[self.sid]["idle_writes"], [EPOCH + 60])

    def test_steer_on_a_busy_session_is_injected_between_steps(self):
        self.world.v2.start_turn(self.sid, "task", fleet=True, lasts=60, steps=3)
        self.world.tick(5)
        self.synthetic("s1", True, "steer")
        self.world.tick(60)
        between = self.world.model_calls("platform", "between_steps")
        self.assertEqual([[i["keys"] for i in c["inputs"]] for c in between], [[["s1"]], []])

    def test_steer_during_a_one_step_turn_comes_at_the_end_with_another_call(self):
        self.world.v2.start_turn(self.sid, "task", fleet=True, lasts=30)
        self.world.tick(5)
        self.synthetic("s2", False, "steer")
        self.world.tick(30)
        self.assertEqual([c["phase"] for c in self.world.model_calls("platform")], ["turn_start", "after_reply"])

    def test_a_repeated_id_is_admitted_once_and_returns_the_original(self):
        first = self.synthetic("r1", True, "queue")
        again = self.synthetic("r1", True, "queue")
        self.assertEqual(first, again)
        self.assertEqual(len(self.world.admissions("platform")), 1)
        self.assertEqual(len(self.world.model_calls("platform")), 1)

    def test_a_waiting_steer_note_cannot_be_updated_to_steer(self):
        record = self.synthetic("n2", False, "steer")
        with self.assertRaises(sb.V2Error) as caught:
            self.client.inbox_update(self.sid, record["id"], "steer")
        self.assertEqual(caught.exception.status, 409)
        self.client.inbox_update(self.sid, record["id"], "queue")
        self.assertEqual(self.world.model_calls("platform"), [])
        self.client.inbox_update(self.sid, record["id"], "steer")
        self.assertEqual([c["phase"] for c in self.world.model_calls("platform")], ["turn_start"])

    def test_reads_newest_first_with_a_limit_and_metadata_intact(self):
        self.world.you("platform", "one")
        self.world.tick()
        self.world.v2.start_turn(self.sid, "two", fleet=True)
        page = self.client.message_list(self.sid, limit=2)
        self.assertEqual([m["type"] for m in page], ["assistant", "user"])
        self.assertEqual(page[1]["metadata"], {"fleet": {"from": "fleet-task"}})
        info = self.client.session_get(self.sid)
        self.assertEqual(info["metadata"]["fleet"]["name"], "platform")
        self.assertEqual(info["time"]["idle"], self.world.clock.ms())


# ------------------------------------------------------------------ the facts


class TestPrivateDanglingSymlink(Base):
    def test_dangling_symlink_refused_and_existing_parent_tolerated(self):
        with tempfile.TemporaryDirectory() as tmp:
            link = Path(tmp) / "link"
            link.symlink_to(Path(tmp) / "missing")
            for call in (lambda: sb.ensure_state_dir(link), lambda: sb._write_private(link / "f", "x"), lambda: sb._write_private(link, "x")):
                with self.assertRaises(sb.ConfigError):
                    call()
            sb._write_private(Path(tmp) / "a" / "f", "x")
            sb._write_private(Path(tmp) / "a" / "f", "y")
            self.assertEqual((Path(tmp) / "a" / "f").read_text(), "y")


class TestFacts(Base):
    def test_round_trip_and_defaults(self):
        made = sb.Fact.from_json({"key": "lab.fact:1", "recipient": "platform", "kind": "review",
                                  "summary": "s", "created": EPOCH})
        self.assertEqual(made.to_json(), {"key": "lab.fact:1", "recipient": "platform", "kind": "review",
                                          "summary": "s", "created": EPOCH, "issue": None, "batch": True,
                                          "from": None, "rider": False, "orders": False})

    def test_bad_facts_are_refused_with_the_field_named(self):
        good = {"key": "k", "recipient": "platform", "kind": "x", "summary": "s", "created": EPOCH}
        for change, needle in (({"key": ""}, "key"), ({"recipient": None}, "recipient"),
                               ({"created": "now"}, "created"),
                               ({"issue": 0}, "issue"), ({"batch": "yes"}, "batch"), ({"from": 3}, "from"),
                               ({"summary": None}, "summary"), ({"extra": 1}, "extra")):
            with self.subTest(change=change):
                with self.assertRaises(sb.FactError) as caught:
                    sb.Fact.from_json(dict(good, **change))
                self.assertIn(needle, str(caught.exception))
        with self.assertRaises(sb.FactError):
            sb.Fact.from_json({"key": "k"})

    def test_the_lab_source_reads_only_in_the_lab(self):
        world = World(self)
        world.fact("platform", "lab.fact:1")
        source = sb.lab_fact_source(world.state)
        self.assertEqual([f.key for f in source()], ["lab.fact:1"])
        os.environ[sb.LAB_ENV] = "0"
        self.assertEqual(source(), [])
        os.environ.pop(sb.LAB_ENV)
        self.assertEqual(source(), [])

    def test_a_bad_lab_line_fails_the_source_loudly(self):
        world = World(self)
        world.fact("platform", "lab.fact:1")
        with open(str(world.state / sb.LAB_FACTS), "a") as handle:
            handle.write('{"key": "lab.fact:2"}\n')
        with self.assertRaises(sb.FactError) as caught:
            sb.lab_fact_source(world.state)()
        self.assertIn(":2:", str(caught.exception))

    def test_the_registration_point_lists_the_lab_source(self):
        names = [s.__name__ for s in sb.fact_sources(self.home)]
        required = ["lab_facts", "worker_facts", "reminder_facts", "report_rider_facts", "held_send_facts", "foreground_facts",
                          "orders_facts", "sweep_facts", "triage_facts", "plan_wake_facts", "alert_wake_facts", "red_ci_facts", "job_facts", "pane_facts", "pane_exit_facts", "headless_restart_facts", "disk_facts", "cpu_facts", "spotlight_facts", "docker_reap_facts", "temp_janitor_facts", "heavy_orphan_facts", "scratch_bound_facts"]
        self.assertEqual([n for n in required if n not in names], [], "a required fact source is not registered")   # a new source may be added; a required one may not go
        self.assertEqual(len(set(names)), len(names), "a source is registered twice")

    def test_every_fact_source_class_in_the_module_is_registered(self):   # #1030: derived, so a new source cannot be left out
        registered = {type(s).__name__ for s in sb.fact_sources(self.home)}
        classes = {n for n, v in vars(sb).items() if isinstance(v, type) and n.endswith("Facts") and v.__module__ == sb.__name__}
        self.assertEqual(classes - registered, set(), "a *Facts class is not in fact_sources (list it, or rename it)")


# ---------------------------------------------------------------- observing


class TestDiscovery(Base):
    def test_fleet_agents_are_herdr_agents_whose_session_names_them(self):
        world = World(self, agents=("platform",))
        stranger = world.v2.create_session({"other": True})
        world.herdr.add("w9:p1", stranger)
        world.herdr.panes["w9:p2"] = {"session": None, "status": "idle"}
        found = world.engine.discover(world.clock.now())
        self.assertEqual(sorted(found.agents), ["platform"])
        seen = found.agents["platform"]
        self.assertEqual((seen.session_id, seen.pane, seen.status), (world.sessions["platform"], "w1:p1", "idle"))
        self.assertEqual(seen.fleet, {"name": "platform", "role": "coder"})

    def test_inbox_items_carry_their_metadata_under_payload(self):
        # session.inbox.list in v2 2.0.22 (checked in the Lab): no top-level metadata.
        item = {"id": "msg_1", "type": "synthetic", "delivery": "queue",
                "payload": {"text": "t", "metadata": {"fleet": {"keys": ["k1"], "from": "switchboard"}}}}
        self.assertEqual(sb._fleet_keys(item), ["k1"])
        self.assertEqual(sb._fleet_meta(item)["from"], "switchboard")
        self.assertEqual(sb._fleet_keys({"metadata": {"fleet": {"keys": ["k2"]}}}), ["k2"])

    def test_a_wake_waiting_behind_a_busy_turn_is_not_sent_again(self):
        world = World(self, agents=("platform",))
        world.v2.start_turn(world.sessions["platform"], "fleet task", fleet=True, lasts=600, steps=1)
        world.fact("platform", "lab.fact:busy")
        world.tick(100)
        world.engine.run_pass()
        for _ in range(5):
            world.tick(5)
            world.engine.run_pass()
        sends = [argv for argv in world.v2.calls if argv[2:3] == ["session.synthetic"]]
        self.assertEqual(len(sends), 1, "the waiting item's keys are read from v2's inbox, so it is sent once")
        self.assertEqual(len(world.admissions("platform")), 1)

    def test_herdr_names_the_session_as_an_object_or_a_string(self):
        # herdr 0.9.3's `agent list` gives {"kind": "id", "value": "ses_..."} (S6).
        for entry, expected in (({"agent_session": {"kind": "id", "source": "herdr:opencode", "value": "ses_1"}}, "ses_1"),
                                ({"agent_session": {"value": "ses_2"}}, "ses_2"),
                                ({"agent_session": "ses_3"}, "ses_3"),
                                ({"agent_session": {"kind": "path", "value": "/tmp/x"}}, None),
                                ({"agent_session": {"kind": "id", "value": ""}}, None),
                                ({"agent_session": None}, None), ({}, None), ("ses_4", None)):
            with self.subTest(entry=entry):
                self.assertEqual(sb.agent_session(entry), expected)

    def test_status_comes_from_herdr(self):
        world = World(self, agents=())
        for herdr_status, expected in (("working", "working"), ("idle", "idle"), ("done", "idle"),
                                       ("blocked", "blocked"), ("unknown", "unknown"), ("weird", "unknown")):
            world.add_agent("a-" + herdr_status, status=herdr_status)
        found = world.engine.discover(world.clock.now()).agents
        self.assertEqual({name: o.status for name, o in found.items()},
                         {"a-working": "working", "a-idle": "idle", "a-done": "idle", "a-blocked": "blocked",
                          "a-unknown": "unknown", "a-weird": "unknown"})

    def test_idle_at_outcome_and_your_last_prompt(self):
        world = World(self, agents=("platform",))
        sid = world.sessions["platform"]
        world.you("platform", "hi")                       # yours, at 0
        world.tick(30)
        world.v2.start_turn(sid, "fleet task", fleet=True)  # the fleet's, at 30
        world.tick(10)
        seen = world.engine.discover(world.clock.now()).agents["platform"]
        self.assertEqual(seen.last_human_prompt, EPOCH)
        self.assertEqual((seen.idle_at, seen.outcome), (EPOCH + 30, "success"))
        self.assertTrue(seen.engaged(world.clock.now(), 600))

    def test_a_prompt_older_than_the_window_is_not_engagement(self):
        world = World(self, agents=("platform",))
        world.you("platform")
        world.tick(601)
        seen = world.engine.discover(world.clock.now()).agents["platform"]
        self.assertIsNone(seen.last_human_prompt)
        self.assertFalse(seen.engaged(world.clock.now(), 600))
        argv = [a for a in world.v2.calls if a[2] == "session.message.list"][-1]
        self.assertIn("limit=%d" % sb.V2Reads.PROMPT_READ, argv)   # a small read of the newest user messages, not a 200-message page
        self.assertIn("type=user", argv)

    def test_two_sessions_with_one_name_are_a_conflict(self):
        world = World(self, agents=("platform",))
        world.add_agent("platform")
        seen = world.engine.discover(world.clock.now()).agents["platform"]
        self.assertEqual(len(seen.conflict), 1)
        self.assertIn("more than one session", sb.hold_reason(seen))

    def test_herdr_or_v2_down_is_a_reason_not_a_crash(self):
        world = World(self, agents=("platform",))
        world.herdr.down = True
        found = world.engine.discover(world.clock.now())
        self.assertEqual(found.agents, {})
        self.assertIn("herdr unreachable", found.missing("platform"))
        world.herdr.down, world.v2.down = False, True
        self.assertIn("v2 unreachable", world.engine.discover(world.clock.now()).missing("platform"))

    def test_a_session_v2_no_longer_has_is_skipped(self):
        world = World(self, agents=("platform",))
        del world.v2.sessions[world.sessions["platform"]]
        found = world.engine.discover(world.clock.now())
        self.assertEqual((found.agents, found.problems), ({}, []))


# ------------------------------------------------------------------ deriving


class TestDerive(Base):
    def setUp(self):
        super().setUp()
        self.world = World(self, agents=("platform",))
        self.sid = self.world.sessions["platform"]
        self.client = sb.V2Client(FAKE_OPENCODE, {}, self.world.v2, 5)

    def send(self, keys, resume, delivery="queue"):
        self.client.synthetic(self.sid, "x", {"fleet": {"keys": keys, "from": "switchboard"}}, resume, delivery,
                              sb.derive_message_id(self.sid, keys))

    def plan(self, facts):
        engine = self.world.engine
        return engine.plan("platform", facts, engine.discover(self.world.clock.now()), self.world.clock.now())

    def test_keys_in_the_transcript_and_the_inbox_are_delivered(self):
        self.send(["a"], True)            # a wake: in the transcript
        self.send(["b"], False, "steer")  # a note: still in the inbox
        keys, complete = self.world.engine.delivered_keys(self.sid, EPOCH - 60)
        self.assertEqual((keys, complete), ({"a", "b"}, True))
        self.world.tick(200)
        plan = self.plan([fact("a"), fact("b"), fact("c")])
        self.assertEqual([f.key for f in plan.pending], ["c"])

    def test_nothing_pending_means_no_plan(self):
        self.send(["a"], True)
        self.world.tick(200)
        self.assertIsNone(self.plan([fact("a")]))

    def test_the_read_stops_at_the_oldest_fact(self):
        self.send(["old"], True)
        self.world.tick(600)
        keys, complete = self.world.engine.delivered_keys(self.sid, EPOCH + 300)
        self.assertEqual((keys, complete), (set(), True))

    def test_a_read_that_cannot_reach_back_holds(self):
        for n in range(3):
            self.send(["k%d" % n], True)
            self.world.tick(100)
        # PR 8 reads further pages, so the read is bounded to one page here: this test is about
        # the bound (more pages than MAX_READ_PAGES also holds: see TestMessagePaging).
        with mock.patch.object(sb, "SYNTHETIC_PAGE", 2), mock.patch.object(sb, "MAX_READ_PAGES", 1):
            _, complete = self.world.engine.delivered_keys(self.sid, EPOCH - 60)
            self.assertFalse(complete)
            plan = self.plan([fact("new")])
        self.assertEqual(plan.action, "hold")
        self.assertIn("unknown", plan.reason)

    def test_no_dedupe_ignores_what_was_delivered(self):
        self.send(["a"], True)
        self.world.tick(200)
        os.environ[sb.FAULT_ENV] = "no-dedupe"
        self.assertEqual([f.key for f in self.plan([fact("a")]).pending], ["a"])


# ------------------------------------------------------------------ deciding


# ------------------------------------------------------------------ composing


class TestEachThingOnce(Base):
    """#1275: repeats collapse by (kind, subject, state), newest first, one message per wake, a short header, the finding table is complete."""

    def setUp(self):
        super().setUp()
        self.state = tempfile.mkdtemp(dir=os.environ.get("TMPDIR"))
        self.addCleanup(shutil.rmtree, self.state, True)

    def blocked(self, now, state="blocked.repeat|1|0", first=False, answered=None):
        return sb.add_repeat_reminder(self.state, "cos", now, now, "Blocked agent: x", "blocked-agent", "coder", state, first=first, answered_at=answered)

    def test_s2_s3_the_same_state_is_delivered_once_per_six_hours(self):
        self.assertIsNotNone(self.blocked(0))
        self.assertIsNone(self.blocked(3600))
        self.assertIsNone(self.blocked(6 * 3600 - 60))
        self.assertIsNotNone(self.blocked(6 * 3600))
        self.assertIsNotNone(self.blocked(6 * 3600 + 10, state="blocked.repeat|2|0"), "a state change is at once")
        self.assertEqual(len(sb.read_reminders(self.state)), 3)

    def test_s5_an_answered_item_is_not_re_raised_until_its_state_changes(self):
        self.blocked(0)
        self.assertIsNone(self.blocked(3600, answered=100), "answered after the finding: not re-raised")
        self.assertIsNotNone(self.blocked(7 * 3600 + 1, state="blocked.repeat|9|0", answered=100))

    def test_u1_a_first_report_an_owner_wait_and_a_held_pr_are_never_held(self):
        self.blocked(0, state="blocked.report|1|0", first=True)
        self.assertIsNotNone(self.blocked(60, state="blocked.report|1|0", first=True), "a first report of the same state passes")
        self.assertIsNotNone(sb.add_repeat_reminder(self.state, "cos", 0, 0, "owner wait", "owner-wait", "pr1", "s"))
        self.assertIsNotNone(sb.add_repeat_reminder(self.state, "cos", 0, 0, "held pr", "held-pr", "pr2", "s"))
        self.assertIsNotNone(sb.add_repeat_reminder(self.state, "cos", 0, 0, "dead", "dead-agent", "coder", "s"))

    def test_s6_the_newer_result_goes_first_and_the_old_reminder_last(self):
        old = fact("reminder:old", EPOCH, summary="old reminder", kind="reminder")
        new = fact("result:new", EPOCH + 7200, summary="newer result", kind="report")
        text, carried = sb.compose("cos", [old, new])
        lines = text.splitlines()
        self.assertIn("newer result", lines[1])
        self.assertIn("old reminder", lines[2])
        self.assertEqual([f.key for f in carried], ["result:new", "reminder:old"])

    # ---- one message per wake: the REAL delivery path (a fake queue = the fake v2 of the World)

    def wake_world(self, merge=True):
        world = World(self, agents=("platform",))
        for key, kind, text in (("sweep:1", "sweep", "sweep: 2 findings: o/r#1 S5"), ("triage:1", "triage", "triage: 3 due"), ):
            world.fact("platform", key, text, kind=kind)
        sb.add_repeat_reminder(str(world.state), "platform", world.clock.now(), world.clock.now(), "Load alert: orch is overloaded", "load-alert", "orch", "2|stalled",
                               wake_class=sb.WAKE_LOAD)
        world.tick(120)
        world.engine.run_pass()
        return world

    def test_s4_three_finding_kinds_of_one_wake_are_one_queued_message_with_three_lines(self):
        world = self.wake_world()
        (sent,) = world.admissions("platform")
        lines = [l for l in sent["text"].splitlines() if l.startswith("  - ")]
        self.assertEqual(len(lines), 3, sent["text"])
        for part in ("sweep: 2 findings", "triage: 3 due", "Load alert: orch"):
            self.assertIn(part, sent["text"])

    def test_mutant_sending_the_kinds_separately_fails_s4(self):
        with mock.patch.object(sb, "merge_wake_facts", lambda recipient, facts: list(facts)):
            with self.assertRaises(AssertionError):
                self.test_s4_three_finding_kinds_of_one_wake_are_one_queued_message_with_three_lines()

    def test_merge_wake_leaves_a_blocked_report_an_owner_wait_and_a_held_pr_alone_and_strips_escapes(self):
        facts = [fact("a", kind="sweep"), fact("b", kind="triage"), fact("blocked", kind="reminder"), fact("owner", kind="owner.wait"), fact("held", kind="held.pr")]
        merged = sb.merge_wake_facts("platform", facts)
        self.assertEqual(sorted(f.key for f in merged if f.kind != "wake"), ["blocked", "held", "owner"])
        self.assertEqual(len(merged), 4)
        self.assertNotIn("\x1b", sb.merge_wake([("sweep", "bad \x1b[31mred\x1b[0m \x07 line")]))

    def many_world(self):
        world = World(self, agents=("platform",))
        for n in range(20):
            world.fact("platform", "sweep:%d" % n, "sweep finding %02d " % n + "x" * 280, kind="sweep")
        world.tick(120)
        return world

    def test_cap_20_findings_of_300_chars_are_all_delivered_over_successive_messages_none_lost(self):
        world = self.many_world()
        for _ in range(30):
            world.engine.run_pass()
            world.tick(120)
        texts = [m["text"] for m in world.admissions("platform")]
        self.assertGreater(len(texts), 1)
        for text in texts:
            self.assertLessEqual(len(text), sb.MESSAGE_CAP)
            self.assertNotIn("[cut at", text)
        for n in range(20):
            self.assertEqual(sum("sweep finding %02d " % n in t for t in texts), 1, n)

    def test_cap_merge_only_what_fits_and_the_rest_stay_pending(self):
        facts = [fact("s%d" % n, kind="sweep") for n in range(20)]
        for f in facts:
            f.summary = "x" * 300
        merged = sb.merge_wake_facts("platform", facts)
        (wake,) = [f for f in merged if f.kind == "wake"]
        self.assertLess(len(wake.members), 20)
        self.assertEqual(len(wake.members) + len([f for f in merged if f.kind != "wake"]), 20)
        self.assertLessEqual(len(wake.summary), sb.WAKE_MERGE_BUDGET)

    def test_mutant_merging_everything_loses_findings(self):
        with mock.patch.object(sb, "WAKE_MERGE_BUDGET", 10 ** 9):
            with self.assertRaises(AssertionError):
                self.test_cap_20_findings_of_300_chars_are_all_delivered_over_successive_messages_none_lost()

    # ---- #1275 delta: ordering (pass-through first, merged last) and the whole-line membership guard

    def older_send_probe(self):
        sweeps = [fact("s%d" % n, EPOCH + 100 + n, summary="sweep %02d " % n + "x" * 280, kind="sweep") for n in range(20)]
        send = fact("send:old", EPOCH + 50, summary="s" * 3500, kind="send")
        send.sender = "boss"
        return sb.merge_wake_facts("platform", sweeps + [send])

    def test_1275_an_older_send_is_carried_in_the_first_message_not_behind_the_merged_wake(self):
        text, carried = sb.compose("platform", self.older_send_probe())
        self.assertEqual(carried[0].key, "send:old")
        self.assertTrue("s" * 3500 in text)
        self.assertNotIn("[cut at", text)

    def test_1275_pass_through_facts_all_sort_before_the_merged_fact_newest_first(self):
        merged = self.older_send_probe()
        extra = [fact("owner", EPOCH + 10, summary="owner waits", kind="owner.wait"), fact("held", EPOCH + 20, summary="held pr", kind="held.pr")]
        order = [f.key for f in sorted(merged + extra, key=sb.compose.__globals__["compose_order"])]
        self.assertEqual(order[:3], ["send:old", "held", "owner"])
        self.assertTrue(order[3].startswith("wake:"))

    def test_mutant_newest_first_for_everything_fails_the_older_send_probe(self):
        newest = lambda f: (-f.created, f.key)
        with mock.patch.dict(sb.compose.__globals__, {"compose_order": newest}):
            with self.assertRaises(AssertionError):
                self.test_1275_an_older_send_is_carried_in_the_first_message_not_behind_the_merged_wake()
            with self.assertRaises(AssertionError):
                self.test_1275_pass_through_facts_all_sort_before_the_merged_fact_newest_first()

    def cut_world(self, summaries):
        world = World(self, agents=("platform",))
        for n, text in enumerate(summaries):
            world.fact("platform", "s%d" % n, text, kind="sweep", created=world.clock.now() + n)   # s0 oldest = last line of the merged fact
        world.tick(120)
        real = sb.compose
        def cut(*args, **kwargs):
            text, carried = real(*args, **kwargs)
            return "\n".join(text.splitlines()[:-1]), carried   # the oldest member's line (the last) is cut off
        with mock.patch.dict(sb.compose.__globals__, {"compose": cut}):
            world.engine.run_pass()
        (sent,) = world.admissions("platform")
        return sent

    def test_1275_a_cut_member_line_is_not_acknowledged(self):
        sent = self.cut_world(["alpha", "beta", "gamma"])
        self.assertEqual(sorted(sent["keys"]), ["s1", "s2"])

    def test_1302_a_cut_that_leaves_no_member_line_sends_nothing_and_acknowledges_nothing(self):
        world = World(self, agents=("platform",))
        for n, text in enumerate(["alpha", "beta", "gamma"]):
            world.fact("platform", "s%d" % n, text, kind="sweep", created=world.clock.now() + n)
        world.tick(120)
        real = sb.compose
        def cut(*args, **kwargs):
            text, carried = real(*args, **kwargs)
            return text.splitlines()[0], carried   # the header only: every member line is cut off
        acked = []
        with mock.patch.dict(sb.compose.__globals__, {"compose": cut}):
            with mock.patch.object(sb.Switchboard, "_acknowledge", lambda self, keys: acked.append(list(keys))):
                result = world.engine.run_pass()
        (error,) = result["errors"]   # derive_message_id raised: the pass reports it, nothing more
        self.assertEqual((error["step"], error["error"]), ("deliver", "ValueError: keys must be a non-empty list of non-empty strings"))
        self.assertEqual(result["sent"], [])
        self.assertEqual(world.admissions("platform"), [])
        self.assertEqual([key for keys in acked for key in keys], [])   # no key was acknowledged

    def parts_run(self):
        """One over-cap finding through the real deliver, pass after pass; the order of every send and every acknowledgement."""
        world = World(self, agents=("platform",))
        body = "\n".join("item %03d %s" % (n, "z" * 60) for n in range(100))
        world.fact("platform", "review:big", body, kind="review")
        events = []
        real_send, real_ack = world.engine.v2.synthetic, sb.Switchboard._acknowledge
        def send(*args, **kwargs):
            events.append("send")
            return real_send(*args, **kwargs)
        def ack(engine, keys):
            events.append(("ack", list(keys)))
            return real_ack(engine, keys)
        with mock.patch.object(world.engine.v2, "synthetic", send), mock.patch.object(sb.Switchboard, "_acknowledge", ack):
            for _ in range(60):
                world.tick(120)
                world.engine.run_pass()
        return events

    def test_1302_the_key_is_acknowledged_only_after_the_last_part_is_sent(self):
        events = self.parts_run()
        first = next(i for i, e in enumerate(events) if e != "send" and "review:big" in e[1])   # the first acknowledgement of the finding's key
        self.assertEqual(events[first], ("ack", ["review:big"]))   # by the delivery itself
        self.assertEqual(events[:first].count("send"), events.count("send"))   # every part was sent before it, none after
        self.assertGreater(events.count("send"), 1)

    def test_1302_the_continuation_after_the_first_part_is_delivered(self):
        events = self.parts_run()
        self.assertGreater(events.count("send"), 1)   # a dropped continuation sends one part and acknowledges nothing more

    def test_1275_a_member_line_that_is_a_prefix_of_another_line_is_not_acknowledged(self):
        sent = self.cut_world(["aaa", "aaa bbb"])   # "- sweep: aaa" is a prefix of the line that is in the text
        self.assertEqual(sent["keys"], ["s1"])

    def test_mutant_acknowledging_every_member_fails_the_cut_tests(self):
        class Everything(set):
            def __contains__(self, item):
                return True
        for mutant in (lambda text: Everything(), lambda text: text):   # every member / substring match
            with mock.patch.dict(sb.compose.__globals__, {"whole_lines": mutant}):
                with self.assertRaises(AssertionError):
                    self.test_1275_a_cut_member_line_is_not_acknowledged()
                    self.test_1275_a_member_line_that_is_a_prefix_of_another_line_is_not_acknowledged()

    def told_world(self, run=True):
        class Intents:
            repo = "o/r"
            def __init__(self):
                self.pending, self.told = {}, set()
            def header(self, number, repo=None, repos=None):
                self.pending[number] = True
                return number, ["Ask #%d Intent: x" % number], None, []
            def commit_told(self):
                self.told |= set(self.pending)
                self.pending = {}
            def discard_told(self):
                self.pending = {}
        world = World(self, agents=("platform",))
        world.engine.intents = Intents()
        for n in range(1, 9):
            world.fact("platform", "f%d" % n, "y" * 900, issue=n)
        world.tick(120)
        if run:
            world.engine.run_pass()
        return world

    def test_told_only_the_asks_of_the_carried_facts(self):
        world = self.told_world()
        (sent,) = world.admissions("platform")
        carried = {int(k[1:]) for k in sent["keys"]}
        self.assertLess(len(carried), 8)
        self.assertEqual(world.engine.intents.told, carried, "the dropped asks were never shown: they are not told")

    def test_mutant_telling_every_composed_ask_fails_the_told_probe(self):
        world = self.told_world(run=False)
        with mock.patch.object(type(world.engine.intents), "discard_told", lambda self: None):
            world.engine.run_pass()
        (sent,) = world.admissions("platform")
        self.assertGreater(len(world.engine.intents.told), len({int(k[1:]) for k in sent["keys"]}))

    def test_the_delivered_message_acknowledges_every_member_key(self):
        world = self.wake_world()
        (sent,) = world.admissions("platform")
        world.tick(30)
        self.assertEqual(world.engine.run_pass()["sent"], [])

    # ---- the repeat rule: the behavioural tests of the real gate and its senders

    def test_a_failed_add_records_nothing_and_the_next_tick_delivers(self):
        with mock.patch.object(sb, "add_reminder", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.blocked(0)
        self.assertEqual(sb.read_reminders(self.state), [])
        self.assertIsNotNone(self.blocked(60), "the item was never recorded as sent")

    def test_mutant_recording_before_the_add_hides_the_repeat(self):
        def early(state_dir, to, at, created, text, kind, subject, state, first=False, answered_at=None, **more):
            if sb.repeat_held(state_dir, to, kind, subject, state, at, first=first, answered_at=answered_at):
                return None
            sb.repeat_record(state_dir, to, kind, subject, state, at)
            return sb.add_reminder(state_dir, to, at, created, text, **more)
        with mock.patch.object(sb, "add_repeat_reminder", early):
            with self.assertRaises(AssertionError):
                self.test_a_failed_add_records_nothing_and_the_next_tick_delivers()

    def test_answered_is_bounded_by_the_window_and_is_a_send_to_the_item(self):
        self.blocked(0)
        self.assertIsNone(self.blocked(3600, answered=100))
        self.assertIsNotNone(self.blocked(7 * 3600, answered=100), "an answer older than the window silences nothing")
        self.assertIsNone(self.blocked(7 * 3600 + 60, answered=7 * 3600 + 30))
        self.assertEqual(sb.last_send_at(self.state, "cos", "coder"), None)
        sb._write_small(self.state, sb.LAST_REPORT_FILE, {"cos": {"send_to": {"coder": 5.0}}})
        self.assertEqual(sb.last_send_at(self.state, "cos", "coder"), 5.0)

    def test_mutant_an_unbounded_answer_silences_for_ever(self):
        real = sb.repeat_held
        def unbounded(state_dir, to, kind, subject, state, now, first=False, answered_at=None, window=None):
            return real(state_dir, to, kind, subject, state, now, first=first, answered_at=answered_at, window=10 ** 12)
        with mock.patch.object(sb, "repeat_held", unbounded):
            with self.assertRaises(AssertionError):
                self.test_answered_is_bounded_by_the_window_and_is_a_send_to_the_item()

    def test_a_clock_going_backwards_is_due_and_old_keys_are_evicted(self):
        self.blocked(10 * 3600)
        self.assertIsNotNone(self.blocked(3 * 3600), "now before the record is due, not held for skew + 6 h")
        self.blocked(3 * 3600)
        sb.add_repeat_reminder(self.state, "cos", 100 * 3600, 0, "x", "blocked-agent", "other", "s")
        known = json.loads((Path(self.state) / sb.REPEAT_FILE).read_text())
        self.assertEqual(sorted(known), ["blocked-agent|other|cos"], "the key older than twice the window is gone")

    def test_mutant_a_backwards_clock_is_held(self):
        real = sb.repeat_held
        def held(state_dir, to, kind, subject, state, now, **kw):
            before = sb._repeat_read(state_dir).get(sb.repeat_key(kind, subject, to))
            if isinstance(before, dict) and before.get("state") == state and now < before["at"]:
                return True
            return real(state_dir, to, kind, subject, state, now, **kw)
        with mock.patch.object(sb, "repeat_held", held):
            with self.assertRaises(AssertionError):
                self.test_a_clock_going_backwards_is_due_and_old_keys_are_evicted()

    def read_fifo_in_a_thread(self):
        import threading
        path = Path(self.state) / sb.REPEAT_FILE
        os.mkfifo(str(path))
        out = []
        worker = threading.Thread(target=lambda: out.append(sb._repeat_read(self.state)), daemon=True)
        worker.start()
        worker.join(3)
        alive = worker.is_alive()
        if alive:   # let the blocked reader go so the thread ends
            fd = os.open(str(path), os.O_WRONLY | os.O_NONBLOCK)
            os.close(fd)
            worker.join(3)
        self.assertFalse(alive, "a FIFO hung the read")
        self.assertEqual(out, [{}])

    def test_a_fifo_in_the_repeat_file_does_not_hang_the_tick(self):
        self.read_fifo_in_a_thread()

    def test_the_repeat_file_symlink_and_a_big_file_are_not_read(self):
        path = Path(self.state) / sb.REPEAT_FILE
        target = Path(self.state) / "elsewhere.json"
        target.write_text(json.dumps({"blocked-agent|coder|cos": {"state": "s", "at": 0}}))
        os.symlink(str(target), str(path))
        self.assertEqual(sb._repeat_read(self.state), {}, "a symlink is not followed")
        os.unlink(str(path))
        path.write_text(" " * (sb.RECORD_CAP + 1) + "{}")
        self.assertEqual(sb._repeat_read(self.state), {}, "a file over the cap is not read")
        self.assertEqual(sb._read_small(self.state, sb.REPEAT_FILE), {}, "the other state reader uses the same safe reader")

    @staticmethod
    def plain_read(path, cap=1000000):
        try:
            return json.loads(Path(path).read_text())
        except (OSError, ValueError):
            return None

    def test_mutant_a_plain_read_follows_a_symlink_or_a_big_file(self):
        with mock.patch.object(sb, "read_record_file", self.plain_read):
            with self.assertRaises(AssertionError):
                self.test_the_repeat_file_symlink_and_a_big_file_are_not_read()

    def test_mutant_a_read_without_nonblock_hangs_on_a_fifo(self):
        def blocking(path, cap=1000000):
            fd = os.open(str(path), os.O_RDONLY)   # no O_NONBLOCK
            try:
                return json.loads(os.read(fd, cap) or b"null")
            finally:
                os.close(fd)
        with mock.patch.object(sb, "read_record_file", blocking):
            with self.assertRaises(AssertionError):
                self.read_fifo_in_a_thread()

    def test_a_malformed_reminder_wake_class_never_drops_a_reminder(self):
        item = sb.add_reminder(self.state, "cos", 0, 0, "x", wake_class=sb.WAKE_LOAD)
        self.assertEqual(sb.read_reminders(self.state)[0]["wake_class"], "load")
        self.assertEqual(item["to"], "cos")

    def test_newest_first_is_read_from_the_message_structure_not_its_text(self):
        text = "[switchboard] 2 for cos: x [newest first]\n- a\n- b"
        forged = {"type": "synthetic", "metadata": {"fleet": {"keys": ["k"], "from": "someone"}}}
        self.assertEqual([n for n, _ in sb.numbered_lines(text, forged)], [0, 1, 2], "an agent's reply with the same words is numbered as written")
        real = {"type": "synthetic", "metadata": {"fleet": {"keys": ["k"], "from": "switchboard"}}}
        self.assertEqual([n for n, _ in sb.numbered_lines(text, real)], [2, 1, 0])
        self.assertEqual([n for n, _ in sb.numbered_lines(text)], [0, 1, 2])

    def test_a_hostile_summary_cannot_forge_the_newest_first_mark(self):
        real = {"type": "synthetic", "metadata": {"fleet": {"keys": ["k"], "from": "switchboard"}}}
        for tail in (" [newest first]", " [newest first] [newest first]", " [newest first]\x1b[31m", "\x1b[0m [newest first]  "):
            one, _ = sb.compose("platform", [fact("send:1", EPOCH, summary="hello" + tail, kind="send")])
            self.assertEqual([n for n, _l in sb.numbered_lines(one, real)], list(range(len(one.splitlines()))), repr(tail))
            many, _ = sb.compose("platform", [fact("send:2", EPOCH + 1, summary="hello" + tail, kind="send"),
                                              fact("send:3", EPOCH, summary="mid [newest first] x" + tail, kind="send")])
            lines = many.splitlines()
            self.assertEqual([n for n, _l in sb.numbered_lines(many, real)], list(range(len(lines) - 1, -1, -1)), repr(tail))
            self.assertIn("mid [newest first] x", many)

    # ---- the senders: derived from the real call graph, one table, one test per sender

    BASES = ("add_reminder", "add_repeat_reminder")

    @classmethod
    def derive_senders(cls, sources, known=()):
        """The functions that send a reminder: those that REFER to add_reminder / add_repeat_reminder in any spelling (a call, `engine.add_reminder`,
        `functools.partial(add_reminder, ...)`), and, one level out, those that call such a helper. A nested function is its outermost function's."""
        trees = [ast.parse(text) for text in sources]
        outer = {}   # name -> set of names referred to
        def refs(node):
            found = set()
            for sub in ast.walk(node):
                if isinstance(sub, ast.Name):
                    found.add(sub.id)
                elif isinstance(sub, ast.Attribute):
                    found.add(sub.attr)
            return found
        for tree in trees:
            for node in ast.walk(tree):
                if isinstance(node, ast.ClassDef):
                    scopes = [n for n in node.body if isinstance(n, ast.FunctionDef)]
                elif node is tree:
                    scopes = [n for n in node.body if isinstance(n, ast.FunctionDef)]
                else:
                    continue
                for fn in scopes:
                    outer.setdefault(fn.name, set()).update(refs(fn) - {fn.name})
        direct = {name for name, used in outer.items() if used & set(cls.BASES)} - set(cls.BASES)
        helpers = direct - set(known)   # a helper that is not a table row yet: its callers are senders too (the pass drivers of a known sender are not)
        one_level = {name for name, used in outer.items() if used & helpers and name not in cls.BASES}
        return sorted(direct | one_level)

    def sources(self):
        base = Path(SWITCHBOARD).parent
        names = [l.strip() for l in (base / "fleet-switchboard.parts").read_text().splitlines() if l.strip() and not l.startswith("#")]
        return [(base / n).read_text() if n != "fleet-switchboard" else Path(SWITCHBOARD).read_text() for n in names]

    def test_the_derivation_finds_a_differently_spelled_sender(self):
        found = self.derive_senders(["def via_helper():\n    wrap()\ndef wrap():\n    add_reminder(1)\n"
                                     "def via_attr(engine):\n    engine.add_reminder(1)\n"
                                     "def via_partial():\n    functools.partial(add_reminder, 1)()\n"
                                     "def quiet():\n    pass\n"])
        self.assertEqual(found, ["via_attr", "via_helper", "via_partial", "wrap"])
        self.assertEqual(self.derive_senders(["def a():\n    add_reminder(1)\ndef driver():\n    a()\n"], known=("a",)), ["a"])

    def test_every_sender_is_in_the_table_and_the_docs_table_equals_FINDING_TABLE(self):
        found = set(self.derive_senders(self.sources(), known=sb.FINDING_TABLE)) - {"add_repeat_reminder"}
        self.assertEqual(sorted(found - set(sb.FINDING_TABLE)), [], "a sender of a reminder is missing from FINDING_TABLE")
        self.assertEqual(sorted(set(sb.FINDING_TABLE) - found - {"SweepFacts", "TriageFacts"}), [], "FINDING_TABLE names a function that sends nothing")
        docs = (Path(SWITCHBOARD).parent.parent / "docs" / "switchboard.md").read_text()
        rows = {}
        for line in docs.splitlines():
            cells = [c.strip().strip("`") for c in line.strip().strip("|").split("|")]
            if len(cells) == 5 and cells[0] in sb.FINDING_TABLE:
                rows[cells[0]] = tuple(cells[1:])
        self.assertEqual(rows, {k: tuple(v) for k, v in sb.FINDING_TABLE.items()}, "the docs table differs from FINDING_TABLE")
        for name, (_, _, _, test) in sb.FINDING_TABLE.items():
            self.assertTrue(hasattr(type(self), test) or any(hasattr(c, test) for c in globals().values() if isinstance(c, type)), "%s: %s does not exist" % (name, test))

    def test_every_state_file_the_gate_touches_is_in_the_table_and_the_docs(self):
        docs = (Path(SWITCHBOARD).parent.parent / "docs" / "switchboard.md").read_text()
        for name in sb.STATE_FILE_TABLE:
            self.assertIn("`%s`" % name, docs)
        text = "\n".join(self.sources())
        gate = text[text.index("def repeat_held"):text.index("# The table of every finding kind")]
        for used in re.findall(r"[A-Z_]+_FILE\b", gate):
            self.assertIn(getattr(sb, used), sb.STATE_FILE_TABLE, "%s is read or written by the gate but is not in STATE_FILE_TABLE" % used)

    def test_s10_s11_the_header_is_short_after_the_first_delivery_of_the_day(self):
        long_text = "Intent: " + "x" * 1000
        clock = {"t": 1000.0}
        reader = sb.IntentReader.__new__(sb.IntentReader)
        reader.now = lambda: clock["t"]
        reader.repo = "o/r"
        issue = types.SimpleNamespace(charter=False, number=5, intent=long_text, done_when="d" * 500, repo="o/r")
        reader.issue = lambda n, repo=None: issue
        reader.ask_of = lambda n, repo=None: (5, None)
        full = reader.header(5)[1]
        self.assertGreater(sum(len(l) for l in full), 300)
        self.assertGreater(sum(len(l) for l in reader.header(5)[1]), 300, "an undelivered message already used nothing: the day's full header stands until a delivery")
        reader.commit_told()
        short = reader.header(5)[1]
        self.assertEqual(len(short), 1)
        self.assertLessEqual(len(short[0]), 160)
        clock["t"] += 86400
        self.assertGreater(sum(len(l) for l in reader.header(5)[1]), 300, "the next day carries the full text again")
        reader.discard_told()
        self.assertGreater(sum(len(l) for l in reader.header(5)[1]), 300, "a discarded (undelivered) compose records nothing")


# ------------------------------------------------------------------ delivering


class TestConversion(Base):
    def setUp(self):
        super().setUp()
        self.world = World(self, agents=("platform",))
        self.world.you("platform")
        self.world.fact("platform", "lab.fact:1")
        self.world.tick(90)
        self.world.engine.run_pass()
        (self.note,) = self.world.admissions("platform")
        self.assertFalse(self.note["resume"])

    def test_a_note_waits_while_you_are_engaged(self):
        self.world.tick(400)
        self.assertEqual(self.world.engine.run_pass()["converted"], [])
        self.assertIsNone(self.note["delivered_at"])

    def test_a_note_that_outlives_engagement_becomes_a_wake(self):
        self.world.tick(600 - 90)
        report = self.world.engine.run_pass()
        self.assertEqual(report["converted"], [self.note["id"]])
        self.assertIsNotNone(self.note["delivered_at"])
        updates = [w for w in self.world.v2.writes if w["op"] == "session.inbox.update"]
        self.assertEqual(len(updates), 2)
        audited = [(e["detail"]["delivery"], e["phase"]) for e in self.world.audit() if e["event"] == "v2.inbox.update"]
        self.assertEqual(audited, [("queue", "intent"), ("queue", "result"), ("steer", "intent"), ("steer", "result")])
        self.assertEqual(self.world.model_calls("platform", "turn_start")[-1]["inputs"][0]["keys"], ["lab.fact:1"])

    def test_a_blocked_agent_keeps_its_note(self):
        self.world.herdr.panes[self.world.panes["platform"]]["status"] = "blocked"
        self.world.tick(600)
        self.assertEqual(self.world.engine.run_pass()["converted"], [])


# ------------------------------------------------------------------ steer into a working agent


class TestSteerToWorking(Base):
    """A boss's `send` to a working agent is steered into its turn (probe: lands after the in-flight tool call,
    before the next model request); an idle agent is woken; an engaged one gets the note; `send --interrupt`
    is the explicit stop."""

    def setUp(self):
        super().setUp()
        self.build({})

    def build(self, config):
        self.world = World(self, agents=("cos",), config=config)
        self.sid = self.world.add_agent("platform", fleet={"role": "orchestrator", "reports_to": "cos"})
        self.world.add_agent("coder", fleet={"role": "coder", "reports_to": "platform", "issue": 2})
        self.write_config(dict({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR}, **config))

    def work(self, lasts=60, steps=3):
        self.world.v2.start_turn(self.sid, "task", fleet=True, lasts=lasts, steps=steps)
        self.world.tick(5)

    def send(self, sender="cos", to="platform", interrupt=False):
        return self.world.engine.send(sender, to, "answer: use plan B", interrupt=interrupt)

    def admission(self):
        (admitted,) = self.world.admissions("platform")
        return admitted

    def test_a_boss_send_to_a_working_agent_is_steered_and_lands_before_its_turn_ends(self):
        self.work()
        self.assertTrue(self.send()["sent"])
        admitted = self.admission()
        self.assertEqual((admitted["delivery"], admitted["resume"]), ("steer", True))
        self.world.tick(60)
        self.assertEqual(admitted["delivered_at"], EPOCH + 20)  # the next step boundary, not the end (EPOCH + 60)
        between = self.world.model_calls("platform", "between_steps")
        self.assertEqual([[i["keys"] for i in c["inputs"]] for c in between][0], [admitted["keys"]])
        intent = [e for e in self.world.audit() if e["event"] == "v2.synthetic" and e["phase"] == "intent"][0]
        self.assertEqual((intent["detail"]["delivery"], intent["detail"]["busy"]), ("steer", True))
        self.assertEqual(self.world.v2.interrupts, [])  # a steer never interrupts

    def test_an_idle_agent_is_still_woken(self):
        self.assertTrue(self.send()["sent"])
        admitted = self.admission()
        self.assertEqual((admitted["delivery"], admitted["resume"]), ("queue", True))
        self.assertEqual([c["phase"] for c in self.world.model_calls("platform")], ["turn_start"])
        intent = [e for e in self.world.audit() if e["event"] == "v2.synthetic" and e["phase"] == "intent"][0]
        self.assertNotIn("busy", intent["detail"])

    def test_an_engaged_agent_gets_the_note_even_while_working(self):
        self.world.you("platform")
        self.work()
        self.assertTrue(self.send()["sent"])
        admitted = self.admission()
        self.assertEqual((admitted["delivery"], admitted["resume"]), ("steer", False))

    def test_the_queue_setting_restores_the_old_behaviour(self):
        self.build({"send_to_working": "queue"})
        self.work()
        self.assertTrue(self.send()["sent"])
        admitted = self.admission()
        self.assertEqual((admitted["delivery"], admitted["resume"]), ("queue", True))
        self.world.tick(60)
        self.assertEqual(admitted["delivered_at"], EPOCH + 60)  # after the final reply

    def test_only_a_send_from_its_own_boss_is_steered(self):
        self.work()
        self.assertTrue(self.send(sender="coder")["sent"])  # a worker's message to its boss's boss's peer: not a boss
        admitted = self.admission()
        self.assertEqual((admitted["delivery"], admitted["resume"]), ("queue", True))

    def test_a_steer_that_meets_a_finished_turn_wakes_the_agent_and_is_not_lost(self):
        self.work()
        # the turn ends between the engine's fresh look and the write
        self.world.v2.before_synthetic = lambda: (setattr(self.world.clock, "t", EPOCH + 61), self.world.v2.advance())
        self.assertTrue(self.send()["sent"])
        admitted = self.admission()
        self.assertEqual((admitted["delivery"], admitted["resume"]), ("steer", True))
        self.assertIsNotNone(admitted["delivered_at"])
        self.assertEqual(self.world.v2.sessions[self.sid]["inbox"], [])
        self.assertEqual(self.world.model_calls("platform", "turn_start")[-1]["inputs"][-1]["keys"], admitted["keys"])

    def test_the_setting_is_validated(self):
        for bad in ("steer ", "now", True, None, 1):
            with self.assertRaises(sb.ConfigError):
                sb.validate_config({"send_to_working": bad})
        self.assertEqual(sb.validate_config({})["send_to_working"], "steer")
        self.assertEqual(sb.validate_config({"send_to_working": "queue"})["send_to_working"], "queue")

    # -- send --interrupt

    def test_an_interrupt_cuts_the_turn_then_delivers_a_wake_in_that_order(self):
        self.work()
        outcome = self.send(interrupt=True)
        self.assertTrue(outcome["sent"])
        self.assertEqual([w["op"] for w in self.world.v2.writes], ["session.interrupt", "session.synthetic"])
        self.assertEqual(self.world.v2.interrupts, [{"session": self.sid, "resume": False, "was_busy": True,
                                                     "at": EPOCH + 5}])
        admitted = self.admission()
        self.assertEqual((admitted["delivery"], admitted["resume"]), ("queue", True))
        self.assertEqual(self.world.model_calls("platform", "turn_start")[-1]["inputs"][-1]["keys"], admitted["keys"])
        audit = [(e["event"], e["phase"]) for e in self.world.audit() if e["event"] in ("v2.interrupt", "v2.synthetic")]
        self.assertEqual(audit, [("v2.interrupt", "intent"), ("v2.interrupt", "result"),
                                 ("v2.synthetic", "intent"), ("v2.synthetic", "result")])
        result = [e for e in self.world.audit() if e["event"] == "v2.interrupt" and e["phase"] == "result"][0]
        self.assertTrue(result["detail"]["interrupted"])

    def test_an_interrupt_to_an_engaged_agent_is_still_a_wake(self):
        self.world.you("platform")
        self.work()
        self.assertTrue(self.send(interrupt=True)["sent"])
        self.assertEqual((self.admission()["delivery"], self.admission()["resume"]), ("queue", True))

    def test_an_interrupt_is_refused_unless_the_sender_is_the_recipients_boss(self):
        self.work()
        for sender, to in (("coder", "platform"), ("platform", "cos"), ("cos", "coder"), ("cos", "nobody")):
            with self.assertRaises(sb.InterruptRefused):
                self.send(sender=sender, to=to, interrupt=True)
        self.assertEqual(self.world.v2.interrupts, [])
        self.assertEqual(self.world.v2.writes, [])
        refused = [e for e in self.world.audit() if e["event"] == "interrupt.refused"]
        self.assertEqual([(e["subject"], e["detail"]["from"]) for e in refused],
                         [("platform", "coder"), ("cos", "platform"), ("coder", "cos"), ("nobody", "cos")])

    def test_a_held_interrupt_cuts_nothing(self):
        self.work()
        self.world.herdr.panes[self.world.panes["platform"]]["status"] = "blocked"
        self.assertFalse(self.send(interrupt=True)["sent"])
        self.assertEqual(self.world.v2.interrupts, [])

    def test_the_cli_flag_interrupts_and_a_stranger_is_refused(self):
        self.work()

        def main(*argv):
            with captured() as (out, err):
                code = sb.main(list(argv), runner=self.world.route, now=self.world.clock.now,
                               wait=lambda sock, seconds: False, socket_call=self.world.herdr.socket)
            return code, out.getvalue(), err.getvalue()
        code, _, err = main("send", "--interrupt", "--from", "coder", "platform", "stop")
        self.assertEqual(code, sb.EXIT_USAGE)
        self.assertIn("does not report to coder", err)
        self.assertEqual(self.world.v2.interrupts, [])
        code, _, err = main("send", "--interrupt", "--from", "cos", "platform", "stop", "now")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.world.v2.interrupts), 1)
        self.assertIn("stop now", self.admission()["text"])
        self.world.tick(1)
        code, _, err = main("send", "--from", "cos", "platform", "plain")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.world.v2.interrupts), 1)  # a plain send never interrupts

    def test_send_to_the_role_name_reaches_the_one_agent_with_that_role(self):
        self.world = World(self, agents=())
        self.world.add_agent("cos", fleet={"role": "chief-of-staff"})
        self.world.add_agent("platform", fleet={"role": "orchestrator", "reports_to": "chief-of-staff"})
        outcome = self.world.engine.send("platform", "chief-of-staff", "a question")
        self.assertTrue(outcome["sent"], outcome)
        self.assertEqual(len(self.world.admissions("cos")), 1)
        again = self.world.engine.send("platform", "cos", "by name still works")        # the registered name is unchanged
        self.assertIn("sent", again)
        self.world.add_agent("cos2", fleet={"role": "chief-of-staff"})                    # two chiefs: the alias is ambiguous, taken literally
        held = self.world.engine.send("platform", "chief-of-staff", "which one?")
        self.assertFalse(held["sent"])
        self.assertIn("no herdr pane shows a v2 session named chief-of-staff", held["reason"])

    def test_the_alias_with_no_chief_of_staff_is_taken_literally_and_an_interrupt_through_it_is_still_refused_to_a_non_boss(self):
        held = self.send(sender="coder", to="chief-of-staff")
        self.assertEqual(held["sent"], False)
        self.assertIn("named chief-of-staff", held["reason"])
        self.world.add_agent("chief", fleet={"role": "chief-of-staff"})
        with self.assertRaises(sb.InterruptRefused):
            self.world.engine.send("coder", "chief-of-staff", "stop", interrupt=True)
        self.assertEqual(self.world.v2.interrupts, [])

    def cli_send(self, *argv, to="platform"):
        with captured() as (out, err):
            code = sb.main(["send", "--from", "cos", to] + list(argv), runner=self.world.route, now=self.world.clock.now,
                           wait=lambda sock, seconds: False, socket_call=self.world.herdr.socket)
        return code, out.getvalue(), err.getvalue()

    # ---- #1131: the send path asks the registry's route (baseline of the pane route, endpoint route, mutants)
    BASELINE = REPO / "bin" / "send-route-baseline.json"

    def local_send_outcome(self):
        self.work()
        code, out, err = self.cli_send("hello", "there")
        return {"code": code, "stdout": re.sub(r"\S+", "<id>", out.strip()), "stderr": err, "admitted": self.admission()["text"]}

    def test_a_local_agent_with_a_pane_is_routed_exactly_as_before_a_stored_baseline(self):
        got = self.local_send_outcome()
        if os.environ.get("WRITE_SEND_BASELINE"):
            self.BASELINE.write_text(json.dumps(got, indent=1, sort_keys=True) + "\n")
        self.assertEqual(got, json.loads(self.BASELINE.read_text()))

    def endpoint_world(self, state="idle", endpoint="https://pod.example.invalid/channel"):
        self.work()
        self.registry = sb.load_module("registry")
        row = {"session": None, "kind": "orchestrator", "role": "orchestrator", "endpoint": endpoint}
        if state:
            row["state"] = state
        self.registry.upsert(self.world.state, "cloudy", row, now=1)
        self.posts = []

        def fake_deliver(client, url, sender, name, text, post=None, **kw):
            self.posts.append((url, sender, name, text))
            return True, ""
        patch = mock.patch.object(sb.load_module("endpoint_send"), "deliver", fake_deliver)
        patch.start()
        self.addCleanup(patch.stop)

    def test_an_agent_with_an_endpoint_and_no_pane_is_sent_to_its_registry_endpoint(self):
        self.endpoint_world()
        code, out, err = self.cli_send("ping", to="cloudy")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.posts, [("https://pod.example.invalid/channel", "cos", "cloudy", "ping")])   # a send that ignores the endpoint (the old path) never posts
        self.assertEqual(self.world.admissions("platform"), [])

    def test_the_endpoint_route_holds_while_blocked_and_keeps_the_sender_identity(self):
        self.endpoint_world(state="blocked")
        code, _, err = self.cli_send("ping", to="cloudy")
        self.assertEqual(code, 0, err)
        self.assertIn("held for cloudy: cloudy is blocked; it will be delivered when it unblocks", err)
        self.assertEqual(self.posts, [])
        self.registry.upsert(self.world.state, "cloudy", {"session": None, "kind": "orchestrator", "role": "orchestrator",
                                                          "endpoint": "https://pod.example.invalid/channel", "state": "idle"}, now=2)
        code, _, err = self.cli_send("ping", to="cloudy")
        self.assertEqual(self.posts[-1][1], "cos")   # the sender is the caller's identity, as on the pane route
        with captured() as (out, err2):
            os.environ.pop(sb.LAB_ENV, None)
            code = sb.main(["send", "--from", "someone", "cloudy", "x"], runner=self.world.route, now=self.world.clock.now,
                           wait=lambda sock, seconds: False, socket_call=self.world.herdr.socket)
        self.assertEqual(code, sb.EXIT_USAGE)   # --from outside the Lab is refused here as on the pane route

    def test_an_unknown_agent_and_a_half_read_send_nothing_and_say_why(self):
        self.endpoint_world()
        code, _, err = self.cli_send("ping", to="nobody")
        self.assertNotEqual(code, 0)
        self.assertIn("not found", err)
        self.assertEqual(self.posts, [])
        registry = sb.load_module("registry")
        real = registry.read
        half = lambda d: dict(real(d), whole=False)
        with mock.patch.object(registry, "read", half):
            code, _, err = self.cli_send("ping", to="cloudy")
        self.assertEqual(code, sb.EXIT_HELD)
        self.assertIn("only partly read", err)
        self.assertEqual(self.posts, [])

    def known_endpoint_half_send(self):
        registry = sb.load_module("registry")
        real = registry.read
        # a real torn registry.json reads whole False with no agents; this synthetic half read still carries the recipient's endpoint row
        with mock.patch.object(registry, "read", lambda d: dict(real(d), whole=False)):
            return self.cli_send("ping", to="cloudy")

    def test_a_known_endpoint_row_on_a_half_read_is_refused_with_a_named_reason_and_nothing_is_sent(self):
        self.endpoint_world()
        code, _, err = self.known_endpoint_half_send()
        self.assertEqual(code, sb.EXIT_HELD)
        self.assertIn("not sent", err)
        self.assertIn("only partly read", err)
        self.assertEqual(self.posts, [])
        self.assertEqual(self.world.admissions("platform"), [])

    def test_the_mutant_that_always_falls_through_on_a_half_read_fails_the_known_endpoint_test(self):
        self.endpoint_world()
        es = sb.load_module("endpoint_send")
        real_route = es.route

        def mutant(registry, state_dir, name):
            found = real_route(registry, state_dir, name)
            return found[:2] + (False,) if found[0] == "half" else found
        with mock.patch.object(es, "route", mutant):
            code, _, err = self.known_endpoint_half_send()
        self.assertNotEqual((code, "only partly read" in err), (sb.EXIT_HELD, True))   # the mutant no longer refuses: the test above would fail on it

    def test_a_redirect_is_refused_and_the_second_port_gets_no_request(self):
        import threading, http.server
        es, client = sb.load_module("endpoint_send"), sb.load_module("cloud_client")
        hits = {"a": 0, "b": 0}

        class B(http.server.BaseHTTPRequestHandler):
            def do_POST(h):
                hits["b"] += 1
                h.send_response(200); h.end_headers()
            do_GET = do_POST
            def log_message(h, *a): pass
        srv_b = http.server.HTTPServer(("127.0.0.1", 0), B)

        class A(B):
            def do_POST(h):
                hits["a"] += 1
                h.send_response(302)
                h.send_header("Location", "http://127.0.0.1:%d/x" % srv_b.server_address[1])
                h.end_headers()
        srv_a = http.server.HTTPServer(("127.0.0.1", 0), A)
        for srv in (srv_a, srv_b):
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            self.addCleanup(srv.server_close)
            self.addCleanup(srv.shutdown)
        token = self.home / "agent-token"
        token.write_text("tok.en-1")
        post = es.http_post("http://127.0.0.1:%d/" % srv_a.server_address[1])
        ok, line = client.send("cos", "cloudy", "ping", post, token_path=str(token), retries=1)
        self.assertFalse(ok)
        self.assertIn("the endpoint answered with a redirect", line)
        self.assertEqual(hits, {"a": 1, "b": 0})

    def test_a_half_read_still_delivers_to_a_pane_agent_by_the_old_path(self):
        self.work()
        registry = sb.load_module("registry")
        with mock.patch.object(registry, "read", side_effect=OSError("unreadable")):
            code, out, err = self.cli_send("hello", "there")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.world.admissions("platform")), 1)
        real = registry.read
        with mock.patch.object(registry, "read", lambda d: dict(real(d), whole=False)):
            code, out, err = self.cli_send("hello", "again")
        self.assertEqual(code, 0, err)

    def test_the_endpoint_scheme_and_size_rules(self):
        es, client = sb.load_module("endpoint_send"), sb.load_module("cloud_client")
        for url, want in (("https://x.example.com/c", True), ("http://x.example.com/c", False), ("http://hub.cw.svc:80", True),
                          ("http://hub.cw.svc.cluster.local/", True), ("http://hub:8443", True), ("ftp://hub", False), ("http://", False)):
            self.assertEqual(es.endpoint_ok(url), want, url)
        token = self.home / "agent-token"
        token.write_text("tok.en-1")
        seen = []
        post = lambda request: seen.append(request) or {"status": 200}
        ok, line = es.deliver(client, "https://x.example.com", "cos", "c", "x" * (16 * 1024 + 1), post=post, token_path=str(token))
        self.assertFalse(ok)
        self.assertIn("over 16384 bytes", line)
        self.assertEqual(seen, [])
        ok, _ = es.deliver(client, "https://x.example.com", "cos", "c", "x" * 16 * 1024, post=post, token_path=str(token))
        self.assertTrue(ok)

    def test_mutants_that_follow_redirects_or_refuse_the_half_case_are_caught(self):
        import urllib.request
        es = sb.load_module("endpoint_send")
        # a default-redirect handler would follow: the real handler must refuse
        h = es._NoRedirect()
        req = urllib.request.Request("https://a.example.com", data=b"{}", headers={"Authorization": "Bearer t"})
        self.assertIsNone(h.redirect_request(req, None, 302, "Found", {}, "https://b.example.com"))
        self.assertIs(es._NoRedirect.redirect_request is urllib.request.HTTPRedirectHandler.redirect_request, False)
        # the half case for a pane agent must not be refused by the real route
        self.work()
        registry = sb.load_module("registry")
        real = registry.read
        with mock.patch.object(registry, "read", lambda d: dict(real(d), whole=False)):
            found = es.route(registry, self.world.state, "platform")
        self.assertEqual(found[0], "half")
        self.assertFalse(found[2])

    def test_the_endpoint_is_an_address_only_and_the_bearer_comes_from_the_clients_token_file(self):
        es, client = sb.load_module("endpoint_send"), sb.load_module("cloud_client")
        token = self.home / "agent-token"
        token.write_text("tok.en-1")
        seen = []
        post = lambda request: seen.append(request) or {"status": 200}
        ok, line = es.deliver(client, "http://cloud-hub.cw.svc:8443", "cos", "cloudy", "ping", post=post, token_path=str(token))
        self.assertTrue(ok, line)
        self.assertEqual(seen[0]["authorization"], "Bearer tok.en-1")
        self.assertEqual({k: seen[0]["body"][k] for k in ("sender", "recipient", "text")}, {"sender": "cos", "recipient": "cloudy", "text": "ping"})
        self.assertNotIn("tok.en-1", "http://cloud-hub.cw.svc:8443")
        ok, line = es.deliver(client, "file:///etc/passwd", "cos", "cloudy", "ping", post=post)
        self.assertFalse(ok)

    def test_the_docs_say_the_send_path_uses_the_route_function(self):
        text = (REPO / "docs" / "agent-registry.md").read_text()
        self.assertIn("The send path uses it", text)
        self.assertNotIn("not yet used by send", text)

    def test_a_send_that_hangs_ends_with_a_clear_line_not_a_silent_wait(self):
        import threading
        self.work()
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "send_timeout_seconds": 0.05})
        release = threading.Event()
        self.addCleanup(release.set)

        def stuck(args, runner, now):
            release.wait(30)                                  # a delivery that does not finish until the test lets it
            return 0
        with mock.patch.object(sb, "_cmd_send", stuck):
            code, out, err = self.cli_send("hi")
        self.assertEqual(code, sb.EXIT_ERROR)
        self.assertIn("did not finish within 0.05 s", err)
        self.assertIn("state is unknown", err)
        self.assertIn("pending platform", err)
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "send_timeout_seconds": 0.05})
        with mock.patch.object(sb, "_cmd_send", stuck):
            code, out, err = self.cli_send("hi", to="plat\x1b[31mform")
        self.assertNotIn("\x1b", err)

    def test_a_fast_send_is_unchanged_and_the_bound_has_a_default_and_is_validated(self):
        self.work()
        code, out, err = self.cli_send("ok")
        self.assertEqual(code, 0, err)
        self.assertRegex(out.strip(), r"^msg_[0-9a-f]+$")                      # the message id, as before
        self.assertIn("delivered to platform", err)

    def test_the_bound_has_a_default_and_is_validated(self):
        self.assertEqual(sb.DEFAULTS["send_timeout_seconds"], 60)
        for bad in (0, -1, "x"):
            with self.subTest(bad=bad), self.assertRaises(sb.ConfigError):
                sb.validate_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "send_timeout_seconds": bad})

    def test_run_bounded_hands_back_a_result_and_re_raises_the_workers_own_error(self):
        self.assertEqual(sb.run_bounded(lambda: 7, 5), (True, 7))
        with self.assertRaises(sb.InterruptRefused):
            sb.run_bounded(lambda: (_ for _ in ()).throw(sb.InterruptRefused("no")), 5)

    def test_a_broken_config_is_said_and_the_default_bound_applies(self):
        self.work()
        self.config_file.write_text("{not json")
        with mock.patch.object(sb, "_cmd_send", lambda a, r, n: 0):
            code, out, err = self.cli_send("hi")
        self.assertIn("the config could not be read", err)
        self.assertIn("default send bound of 60 s", err)

    def test_a_message_that_would_be_cut_is_refused_with_the_allowed_length_and_nothing_is_delivered(self):
        self.work()
        self.enterContext(mock.patch.dict(os.environ, {"FLEET_STRICT_MESSAGE_TOO_LONG": "1"}))

        def send(*argv):
            with captured() as (out, err):
                code = sb.main(["send", "--from", "cos", "platform"] + list(argv), runner=self.world.route,
                               now=self.world.clock.now, wait=lambda sock, seconds: False, socket_call=self.world.herdr.socket)
            return code, out.getvalue(), err.getvalue()
        before = len(self.world.v2.__dict__.get("sent", [])) if hasattr(self.world.v2, "sent") else 0
        code, out, err = send("x" * 3990)
        self.assertEqual(code, sb.EXIT_USAGE)
        self.assertIn("message is 3990 characters", err)
        self.assertIn("nothing was sent", err)
        self.assertEqual(out, "")
        allowed = int(re.search(r"allowed text for this message is (\d+) characters", err).group(1))
        self.assertTrue(0 < allowed < sb.MESSAGE_CAP)
        self.assertNotIn("xxxx", json.dumps(self.world.v2.__dict__, default=str))   # nothing reached the recipient
        code, _, err = send("x" * (allowed + 1))                                   # one over the stated length is refused
        self.assertEqual(code, sb.EXIT_USAGE)
        self.world.tick(1)
        code, _, err = send("y" * allowed)                                         # exactly the stated length is delivered whole
        self.assertEqual(code, 0, err)
        self.world.tick(1)
        code, _, err = send("short")
        self.assertEqual(code, 0, err)

    def test_1275_the_cut_check_measures_the_carried_send_with_two_facts_pending(self):
        self.work()
        engine = self.world.engine
        now = self.world.clock.now()
        discovery = engine.discover(now)

        def deliver(text):
            older = sb.Fact("send:cos:old", "platform", "send", "short", now - 1, batch=False, sender="cos")
            newer = sb.Fact("send:cos:new", "platform", "send", text, now, batch=False, sender="cos")
            return engine.send_fact(newer, discovery, now, carried=[older])
        with mock.patch.dict(os.environ, {"FLEET_STRICT_MESSAGE_TOO_LONG": "1"}), self.assertRaises(sb.MessageTooLong) as cm:
            deliver("x" * 4500)
        allowed = int(re.search(r"allowed text for this message is (\d+) characters", str(cm.exception)).group(1))
        self.assertTrue(3000 < allowed < 4000, allowed)   # about 3,754, never the 8,444 of the short older fact
        self.assertTrue(deliver("y" * allowed).get("sent"), "the resend of the allowed length is not cut")

    # ---- #1399: `send --file` carries a long message in numbered parts
    def long_file(self, text, name="long.txt"):
        folder = tempfile.mkdtemp(prefix="send-file-")
        self.addCleanup(shutil.rmtree, folder, True)
        path = os.path.join(folder, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        return path

    @staticmethod
    def whole_lines(count=187):
        return "\n".join("line %04d %s" % (n, "w" * 37) for n in range(count))   # about 9,000 characters of whole lines

    def delivered(self):
        return [a["text"] for a in self.world.admissions("platform")]

    def send_file(self, text, *extra):
        return self.cli_send("--file", self.long_file(text), *extra)

    def test_1399_s2_a_9000_character_file_is_queued_as_three_parts_in_order_under_the_cap(self):
        self.work()
        text = self.whole_lines()
        self.assertTrue(8900 < len(text) < 9100)
        code, out, err = self.send_file(text)
        self.assertEqual(code, 0, err)
        texts = self.delivered()
        self.assertEqual(len(texts), 3)
        for n, got in enumerate(texts, 1):
            self.assertIn("part %d of 3" % n, got)
            self.assertNotIn("[cut at", got)
            self.assertLess(len(got), sb.MESSAGE_CAP)
        self.assertEqual(sorted(texts, key=lambda t: re.search(r"part (\d) of 3", t).group(1)), texts)
        for number in range(187):   # every line arrived, once
            self.assertEqual(sum("line %04d " % number in got for got in texts), 1)
        found = [int(n) for got in texts for n in re.findall(r"line (\d{4}) ", got.split("\n- send from", 1)[1])]
        self.assertEqual(found, sorted(found))   # the text itself runs in order across the parts
        self.assertIn("3 parts queued", err)   # S7: the sender is told

    def test_1399_s3_send_and_remind_split_with_the_one_function(self):
        self.assertIs(sb.send_plan.__globals__["text_parts"], sb.finding_parts.__globals__["text_parts"])
        text = self.whole_lines() + "\n" + "L" * 5000   # a long line too
        chunks, _ = sb.text_parts(text, sb.SEND_PART_BUDGET - 40)
        parts, problem = sb.send_plan(argparse.Namespace(text=[], file=self.long_file(text)))
        self.assertIsNone(problem)
        self.assertEqual([p.split("\n", 1)[1] for p in parts], chunks)
        fact = sb.Fact("k", "platform", "reminder", text, 0)
        self.assertEqual(sb.finding_parts(fact, sb.SEND_PART_BUDGET - 40), (chunks, ""))
        calls = []
        real = sb.text_parts
        with mock.patch.dict(sb.send_plan.__globals__, {"text_parts": lambda *a: calls.append(a) or real(*a)}):
            sb.send_plan(argparse.Namespace(text=[], file=self.long_file(text)))
        self.assertEqual(len(calls), 1)

    def test_1399_s4_a_file_under_the_cap_is_one_message_with_no_part_header(self):
        self.work()
        code, out, err = self.send_file("a short message\nfrom a file")
        self.assertEqual(code, 0, err)
        (got,) = self.delivered()
        self.assertNotIn("part 1 of", got)
        self.assertIn("a short message", got)
        self.assertNotIn("parts queued", err)

    def test_1399_s5_command_line_text_over_the_cap_is_stored_and_a_pointer_is_delivered(self):
        self.work()
        code, out, err = self.cli_send("x" * 5000)
        self.assertEqual(code, 0, err)   # never refused whole: stored as a file, a pointer is delivered
        self.assertIn("oversize send (5000 chars) stored at", self.delivered()[0])

    def test_1399_s6_a_file_that_cannot_be_used_is_refused_and_nothing_is_queued(self):
        self.work()
        folder = tempfile.mkdtemp(prefix="send-file-")
        self.addCleanup(shutil.rmtree, folder, True)
        link = os.path.join(folder, "link.txt")
        os.symlink("/etc/hosts", link)
        cases = {"missing": os.path.join(folder, "none.txt"), "oversized": self.long_file("x" * (sb.TEXT_FILE_MAX + 1)),
                 "a directory": folder, "symlink": link}
        for why, path in cases.items():
            with self.subTest(why=why):
                code, out, err = self.cli_send("--file", path)
                self.assertEqual(code, 2, err)
                self.assertIn("nothing sent", err)
        self.assertIn("symlink", err)
        self.assertEqual(self.delivered(), [])
        inside = os.path.join(folder, "inside.txt")   # a symlink that stays in the user's directories is fine
        os.symlink(self.long_file("through a link"), inside)
        code, _, err = self.cli_send("--file", inside)
        self.assertEqual(code, 0, err)
        code, _, err = self.cli_send("--file", self.long_file("a"), "and words")
        self.assertEqual(code, 2)
        code, _, err = self.cli_send()
        self.assertEqual(code, 2)

    def test_1399_s7_a_failed_part_is_named_and_no_later_part_is_sent(self):
        self.work()
        real = sb._send_one
        calls = []

        def fail_second(args, runner, now):
            calls.append(args.text[0])
            return sb.EXIT_HELD if len(calls) == 2 else real(args, runner, now)
        with mock.patch.dict(sb.send_plan.__globals__, {"_send_one": fail_second}):
            code, out, err = self.send_file(self.whole_lines())
        self.assertEqual(code, sb.EXIT_HELD)
        self.assertIn("part 2 of 3", err)
        self.assertEqual(len(calls), 2)   # part 3 was never attempted
        self.assertEqual(len(self.delivered()), 1)
        self.assertNotIn("parts queued", err)

    def test_1399_s8_the_mutants_are_caught(self):
        def cut(text, budget):
            return [text[:budget]], ""

        real = sb.text_parts
        reversed_order = lambda text, budget: (real(text, budget)[0][::-1], "")
        mutants = {"cut at the cap": ("text_parts", cut), "parts out of order": ("text_parts", reversed_order),
                   "no header": ("part_label", lambda n, total: "")}
        tests = (self.test_1399_s2_a_9000_character_file_is_queued_as_three_parts_in_order_under_the_cap,)
        for label, (name, mutant) in mutants.items():
            with self.subTest(mutant=label):
                with mock.patch.dict(sb.send_plan.__globals__, {name: mutant}):
                    with self.assertRaises(AssertionError):
                        for test in tests:
                            test()
                self.setUp()


class TestApprovalFinderCost(Base):
    """#1463: the refusal finder reads a message ONCE (ranges built once, `_sightings` once per `check_approval`), counted, not timed; and it
    agrees with the old per-form algorithm (kept here as the reference) on a table of hostile messages."""
    H = "a" * 64
    G = "b" * 64

    def module(self):
        return sb.load_module("plan_approval")

    # the OLD algorithm, per form, kept as the reference
    def old_refusal(self, text, pos):
        module = self.module()
        def line_of(t, p):
            return t[t.rfind("\n", 0, p) + 1:(t.find("\n", p) if t.find("\n", p) >= 0 else len(t))]
        def code_span(t, p):
            return any(m.start() <= p < m.end() for m in re.finditer(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)", t, re.DOTALL))
        def fenced(t, p):
            fence, offset = None, 0
            for line in t.splitlines(True):
                mark = module.FENCE_RE.match(line)
                inside = fence is not None
                if mark:
                    fence = None if fence == mark.group(1) else (fence or mark.group(1))
                if offset <= p < offset + len(line):
                    return inside and not mark
                offset += len(line)
            return False
        def between(opening, closing):
            def test(t, p):
                line = line_of(t, p)
                col = p - (t.rfind("\n", 0, p) + 1)
                before, after = line[:col], line[col:]
                if opening == closing:
                    return before.count(opening) % 2 == 1 and closing in after
                return before.rfind(opening) > before.rfind(closing) and opening in before and closing in after
            return test
        def negation(word):
            body = r"n['\u2019]t" if word == "n't" else r"\s+".join(re.escape(w) for w in word.split())
            pattern = re.compile((r"(?<![\w'\u2019])" if word != "n't" else r"(?<=\w)") + body + r"(?![\w'\u2019])", re.IGNORECASE)
            return lambda t, p: pattern.search(" ".join(t[t.rfind("\n", 0, p) + 1:p].split()[-5:])) is not None
        tests = [negation(w) for w in module.NEGATION_WORDS] + [lambda t, p: line_of(t, p).lstrip().startswith(">"), code_span, fenced,
                                                                 between('"', '"'), between("\u201c", "\u201d")]
        return any(t(text, pos) for t in tests)

    def old_sightings(self, text):
        module = self.module()
        spans = []
        lead = module.APPROVAL_RE.match(text)
        if lead is not None:
            spans.append((lead.start(1) - len("Approved at sha256:"), module.approval_value(text), None))
        spans += [(m.start(), m.group(1), None) for m in module.ANYWHERE_RE.finditer(text)]
        colon = module.APPROVED_COLON_RE.search(text)
        if colon:
            for m in module.LIST_RE.finditer(text, colon.end()):
                spans.append((m.start(), m.group(3), (m.group(1), int(m.group(2)))))
        clean, refused = [], []
        for span in sorted(spans, key=lambda x: x[0]):
            (refused if self.old_refusal(text, span[0]) else clean).append(span)
        return clean, refused

    def hostile(self):
        A, B = "Approved at sha256:" + self.H, "Approved at sha256:" + self.G
        words = ["not", "no", "never", "don't", "do not", "did not", "cannot", "without", "not yet", "nothing"]
        out = ["%s %s" % (w, A) for w in words]
        out += ["`%s`" % A, "``%s``" % A, "`stray\n%s\n` and %s" % (A, B), "```\n%s\n```\n%s" % (A, B), "~~~\n%s\n```\n%s\n~~~" % (A, B),
                "> %s\n%s" % (A, B), "\"%s\" %s" % (A, B), "\u201c%s\u201d %s" % (A, B), "\"%s %s" % (A, B), "x\" %s \"y" % A,
                "\u200bnot %s" % A, "n\u043ft %s" % A, "%s, not yet" % A, "%s %s" % (A, B), "Approved: #7 at sha256:%s; #8 at sha256:%s" % (self.H, self.G),
                "`Approved: #7 at sha256:%s`; #8 at sha256:%s" % (self.H, self.G), "no\n%s" % A, "a b c d e no f %s" % A, "no a b c d e %s" % A,
                "```\n```\n%s" % A, "  > %s" % A, "`a` %s `b`" % A, "``a` %s `b``" % A, "%s\n" % A * 3, "\u201cx\u201d \u201d%s" % A,
                "Approved at sha256:" + "c" * 10, "", "hello", "%s\n`\n%s\n`" % (A, B), "No issues found. %s" % A]
        return out

    def test_the_new_finder_equals_the_old_per_form_algorithm_on_40_hostile_messages(self):
        module = self.module()
        messages = self.hostile()
        self.assertGreaterEqual(len(messages), 40)
        for text in messages:
            self.assertEqual(module._sightings(text), self.old_sightings(text), repr(text))
            old_clean, old_refused = self.old_sightings(text)
            self.assertEqual(module.refused_forms(text), [v for _, v, _ in old_refused], repr(text))
            self.assertEqual([f["value"] for f in module.find_approvals(text)],
                             list(dict.fromkeys((v.lower() if module.HEX64_RE.match(v) else v) for _, v, _ in old_clean)), repr(text))

    def big_messages(self):
        form = "Approved at sha256:%064x"
        plain = " ".join(form % i for i in range(3000))
        fenced = "```\n" + "\n".join(form % i for i in range(3000)) + "\n```"
        spans = " ".join("`" + form % i + "`" for i in range(3000))
        return {"plain": plain, "fenced": fenced, "spans": spans}

    def count_one_check(self, text):
        module = self.module()
        calls = []
        real = module._sightings
        before = module.Ranges.built
        with mock.patch.object(module, "_sightings", lambda *a, **k: calls.append(1) or real(*a, **k)):
            sb.check_approval({}, None, None, text, "acme/fleet", None)
        return len(calls), module.Ranges.built - before

    def test_3000_forms_are_read_once_per_message_counted_and_a_per_form_rescan_is_caught(self):
        module = self.module()
        for kind, text in self.big_messages().items():
            self.assertEqual(self.count_one_check(text), (1, 1), kind)
            self.assertGreaterEqual(sum(map(len, module._sightings(text))), 3000, kind)

            real = module.refusal_of
            small = "\n".join(text.split("\n")[:30]) if kind == "fenced" else " ".join(text.split(" ")[:90])
            with mock.patch.object(module, "refusal_of", lambda t, pos, ranges=None: real(t, pos, module.Ranges(t))):   # MUTANT: a rescan per form
                self.assertGreater(self.count_one_check(small)[1], 3, kind)
            self.assertEqual(self.count_one_check(small)[1], 1, kind)

    def test_the_documentation_states_the_four_limits_of_the_refusals(self):
        text = (BIN.parent / "docs" / "switchboard.md").read_text()
        section = text[text.index("**An approval is checked when it is sent (#951)"):]
        section = section[:section.index("\n\n")]
        for words in ("zero-width character or a homoglyph", "odd number of quotes", "negation AFTER the form", "stray backtick pairs with a later one across lines"):
            self.assertIn(words, section)
