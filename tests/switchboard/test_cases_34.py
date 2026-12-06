"""Test classes moved out of bin/test-switchboard (text unchanged): cases_34."""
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


from support.bodies_and_comments import converted_body
from support.core import FakeRunner
from support.fake_jev import FakeJev, noul_answers
from support.import_fakes import fake_import_problems
from support.panel_harnesses import HARNESS_CASES
from support.policy_and_doc_tables import CUTOVER_DOC, POLICY_CASES
from support.policy_and_import import FLEET_HOOKS, HARNESS
from support.process_and_ci import SHELL_HOOK_CASES, _alive, parse_plugin_manifest
from support.wire_fakes import SES
from support.bodies_and_comments import sb_form_arg_names, sb_form_args
from support.import_fakes import _fixture_path
from support.loader import _load, sc
from support.offline_fakes import OfflineRun, run_scenario
from support.policy_and_doc_tables import PR4_CATALOG, derived_forms, measured_table
from support.scenario_and_delivery import DELIVERY_FIXTURE, IDLE_CASES, _clock_at, delivery_fixture
from support.scenario_roles import format_scenario_report
from support.wire_fakes import FORBIDDEN_HERDR, FakeHTTP, FakeV2, herdr_typing_violations
from support.herdr_world import made_up_pid
from support.source_scans import _url_tail, urllib_query
from support.scenario_roles import GH_BIN, GH_REPO
from support.loader import class_source, with_http_head
from support.bodies_and_comments import edited_body
from support.orders_and_adapters import pr_view_json
from support.scenario_roles import FAKE_REPO, LEGACY_POLICY
from support.policy_and_import import LOW, policy_raw_config, policy_replay_file
from support.offline_fakes import FakeGH
from support.installs_and_keys import ACME_API, ACME_WEB, DEFAULT_TOKEN, FAKE_TOKENS, ORDERS_CHARTER_BODY, secrets_in
from support.scenario_roles import BRIEF_30_60
from support.scenario_and_delivery import _toasts


from support.fake_hubs import FLOOR_CONFIG, FakeHub, LEDGER_HEAD, LEDGER_NEW_HEAD, LEDGER_PLAN, top_tier_migrations
from support.service_and_merge import FakeMergeGitHub, MG_HEAD, MG_NEWTIP, MG_TIP
from support.fake_jev import SHIM_LOOKUP_SECONDS
from support.source_scans import marker_mutant_source
import datetime
from test_cases_25 import PolicyCase
from test_cases_27 import PR4Base


from support.bodies_and_comments import APPROVAL_DW, APPROVAL_DW, APPROVAL_DW, intent_body, plan_body, plan_body, plan_body
from test_cases_25 import IntentCase, IntentCase
from support.fake_jev import choice_answer, confident
from test_cases_24 import GithubRig, GithubRig
from support.wire_fakes import HERDR_ALLOWED
from support.fake_hubs import write_report_replay
from support.wire_fakes import observation


class ReportBase(PR4Base):
    """A platform (the boss) and a coder (its worker, issue 2), a decision model that replays rules."""

    def make_world(self, **kwargs):
        config = {"jev": {"replay": write_report_replay(self.home)}}
        config.update(kwargs.pop("config", None) or {})
        return super().make_world(config=config, **kwargs)

    def set_reply(self, text, name="coder"):
        session = self.world.v2.sessions[self.world.sessions[name]]
        session["messages"][-1]["text"] = text

    def stop(self, reply="all quiet", lasts=0, name="coder"):
        """The worker is given a task, ends its turn, and says `reply`."""
        self.world.v2.start_turn(self.world.sessions[name], "fleet task", fleet=True, lasts=lasts)
        if lasts:
            self.world.tick(lasts)
        self.set_reply(reply, name)

    def report(self, state="done", text="finished", sender="coder"):
        outcome = self.world.new_engine("cli").report(sender, state, text)
        return outcome

    def kinds(self, facts):
        return sorted((f.kind, f.recipient, f.rider) for f in facts)

    def triage_events(self):
        return [e for e in self.world.audit() if e["event"] == "report.triage"]

    def pass_after(self, seconds):
        self.world.tick(seconds)
        return self.world.engine.run_pass()


class TestBossAlias(ReportBase):
    """#102: a worker whose reports_to is the role name chief-of-staff reaches the registered agent of that role in EVERY boss lookup
    (the stop triage, report, interrupt, the checkpoint reminders, the notice's boss); with no single such agent the literal is kept."""

    def worker(self, reports_to="chief-of-staff", name="worker2"):
        self.world.add_agent(name, fleet={"role": "coder", "reports_to": reports_to, "issue": 2})

    def cos(self, name="cos"):
        self.world.add_agent(name, fleet={"role": "chief-of-staff"})

    def test_a_stop_of_a_worker_reporting_to_the_role_name_runs_the_report_since_assignment_check(self):
        self.cos()
        self.worker()
        self.stop("OWED-ME", name="worker2")
        found = self.derive()
        (event,) = self.triage_events()
        self.assertNotIn("not running", json.dumps(event))
        self.assertEqual((event["detail"]["boss"], event["detail"]["outcome"]), ("cos", "nudge"))
        self.assertEqual(sorted((f.kind, f.recipient) for f in found if f.sender == "worker2" or f.kind == "nudge"),
                         [("nudge", "worker2"), ("worker.idle", "cos")])

    def test_a_report_to_the_role_name_goes_to_cos_and_makes_the_next_stop_only_a_rider(self):
        self.cos()
        self.worker()
        self.stop("OWED-ME", name="worker2")
        self.world.tick(1)
        outcome = self.report(sender="worker2")
        self.assertEqual(outcome.get("recipient", "cos") if isinstance(outcome, dict) else "cos", "cos")
        self.world.tick(5)
        found = self.derive()
        self.assertEqual([f.kind for f in found if f.kind in ("nudge", "worker.stopped")], [])
        self.assertEqual(self.triage_events(), [], "it reported since it was given work: nothing is asked")

    def test_a_second_unreported_stop_tells_cos_not_a_boss_that_is_not_running(self):
        self.cos()
        self.worker()
        self.stop("OWED-ME", name="worker2")
        self.world.tick(1)
        self.world.engine.run_pass()
        self.world.tick(2)
        self.set_reply("OWED-ME again", name="worker2")
        found = self.derive()
        (stopped,) = [f for f in found if f.kind == "worker.stopped"]
        self.assertEqual(stopped.recipient, "cos")
        self.assertEqual(self.triage_events()[-1]["detail"]["outcome"], "stopped")
        self.assertNotIn("is not running", self.triage_events()[-1]["detail"]["reason"])

    def test_with_no_chief_of_staff_registered_the_literal_is_kept_and_the_stop_is_audited(self):
        self.worker()
        self.stop("OWED-ME", name="worker2")
        found = self.derive()
        (event,) = self.triage_events()
        self.assertEqual((event["detail"]["boss"], event["detail"]["outcome"]), ("chief-of-staff", "stopped"))
        self.assertIn("boss chief-of-staff is not running", event["detail"]["reason"])
        self.assertEqual([f.recipient for f in found if f.kind == "worker.stopped"], ["chief-of-staff"])

    def test_with_two_chiefs_of_staff_the_literal_is_kept(self):
        self.cos("cos-a")
        self.cos("cos-b")
        self.worker()
        self.world.engine.discover(self.world.clock.now())
        self.assertEqual(sb.resolve_boss(self.world.engine.discovery, "chief-of-staff"), "chief-of-staff")
        self.stop("OWED-ME", name="worker2")
        self.derive()
        self.assertEqual(self.triage_events()[0]["detail"]["boss"], "chief-of-staff")

    def test_a_quiet_stop_is_still_audited_with_the_resolved_boss(self):
        self.cos()
        self.worker()
        self.stop("nothing to say", name="worker2")
        found = self.derive()
        (event,) = self.triage_events()
        self.assertEqual((event["detail"]["boss"], event["detail"]["outcome"]), ("cos", "silent"))
        self.assertEqual([(f.kind, f.recipient, f.rider) for f in found], [("worker.idle", "cos", True)])

    def test_cos_may_interrupt_a_worker_that_reports_to_the_role_name_and_a_stranger_may_not(self):
        self.cos()
        self.worker()
        engine = self.world.new_engine("cli")
        engine.send("cos", "worker2", "stop and hold", interrupt=True)
        with self.assertRaises(sb.InterruptRefused):
            engine.send("platform", "worker2", "stop", interrupt=True)

    def test_a_chief_of_staff_that_reports_to_the_role_name_is_not_its_own_boss(self):
        self.world.add_agent("cos", fleet={"role": "chief-of-staff", "reports_to": "chief-of-staff"})
        self.worker()
        self.world.engine.discover(self.world.clock.now())
        discovery = self.world.engine.discovery
        self.assertIsNone(sb.boss_name(discovery, discovery.agents["cos"]))
        self.assertEqual(sb.boss_name(discovery, discovery.agents["worker2"]), "cos")
        self.stop("OWED-ME", name="cos")
        self.assertEqual([f for f in self.derive() if f.sender == "cos"], [], "no worker facts for cos about itself")

    def test_every_boss_lookup_goes_through_boss_name(self):
        source = switchboard_source()
        start = source.index("def boss_name(")
        lookups = [i for i in range(len(source)) if source.startswith("_boss_of(", i)]
        offenders = []
        for i in lookups:
            line = source[source.rfind("\n", 0, i) + 1:source.index("\n", i)]
            if "def _boss_of" in line or "boss_name" in line or i >= start and i < start + 400:
                continue
            offenders.append(line.strip())
        # what remains is the literal text on purpose: resolve_boss's own argument, the "above" check and the display list
        self.assertEqual(len(offenders), 4, offenders)  # the reports source line holds two calls, then the above check and the display list
        for marker in ("resolve_boss(discovery, _boss_of(o))", "_boss_of(discovery.agents[report", '"reports_to": _boss_of(obs)'):
            self.assertTrue(any(marker in line for line in offenders), marker)




class TestCloudPodReport(ReportBase):
    """#1478: a cloud pod (an endpoint record, no pane, no session) reports to the boss its record names, through the REAL engine and the relay executor."""
    TOKEN = "tok-secret-1478-xyz"

    def record(self, name="probe-pod", **extra):
        base = self.world.engine.state_dir / "cloud"
        base.mkdir(parents=True, exist_ok=True)
        rec = {"worker": name, "url": "https://pod.example/x", "runtime_id": "r1", "reports_to": "platform", "repo": "acme/api", "auth_ref": "file:/x/" + self.TOKEN}
        rec.update(extra)
        rec = {k: v for k, v in rec.items() if v is not None}
        (base / (name + ".json")).write_text(json.dumps(rec))

    def executor(self):
        sys.path.insert(0, str(Path(sb.__file__).resolve().parent))
        relay = importlib.import_module("cloud_relay_daemon")
        engine = self.world.engine
        backend = relay.SwitchboardBackend(sb, (engine, None, {}), None, lambda: 1)
        backend.pr_issues = lambda pr: {2}   # the real backend.audit stays: the entries are read from the world's audit
        return relay, relay.Executor(str(self.world.engine.state_dir), backend, lambda: 1000), backend

    def call(self, ex, relay, pod="probe-pod", cid="c1", state="done", text="all done"):
        req = {"pod": pod, "repo": "acme/api", "issue": 2, "call": {"call_id": cid, "command": "report", "pr": "acme/api#7", "args": {"state": state, "text": text}}}
        return ex.handle(req)

    def test_s1_s3_s7_a_paneless_pod_reports_to_its_boss_and_the_audit_names_it(self):
        self.record()
        relay, ex, _ = self.executor()
        status, reason, _r = self.call(ex, relay)
        self.assertEqual((status, reason), (200, "reported"))
        (message,) = self.world.admissions("platform")
        self.assertIn("done: all done", message["text"])
        self.assertRegex(message["keys"][0], r"^report:probe-pod:[0-9a-f]{16}$")
        (delivered,) = [e for e in self.world.audit() if e["event"] == "report.delivered"]   # report.claimed is only the replay-of-a-pending-claim line
        self.assertEqual(delivered["detail"]["by"], "probe-pod")
        self.assertEqual(delivered["detail"]["call_id"], "c1")
        self.assertEqual([e for e in self.world.audit() if e["event"] == "relay.failed"], [])
        self.assertEqual([e for e in self.world.audit() if e["event"] == "relay.refused"], [])
        self.assertNotIn(self.TOKEN, json.dumps(message) + json.dumps(self.world.audit()))

    def test_s2_one_call_id_three_times_delivers_once(self):
        self.record()
        relay, ex, _ = self.executor()
        outs = [self.call(ex, relay)[:2] for _ in range(3)]
        self.assertEqual(outs, [(200, "reported"), (200, "replay: already reported"), (200, "replay: already reported")])
        self.assertEqual(len(self.world.admissions("platform")), 1)

    def test_s4_a_progress_state_is_a_rider_and_does_not_wake(self):
        self.record()
        out = self.world.engine.report("probe-pod", "working", "halfway")
        self.assertEqual(out["action"], "rider")
        riders = [f for f in sb.report_rider_facts(self.world.engine) if f.recipient == "platform"]
        self.assertEqual([f.sender for f in riders], ["probe-pod"])
        self.assertEqual(self.world.admissions("platform"), [])

    def test_s5_an_unknown_name_with_no_cloud_record_is_refused_not_found(self):
        self.record("someone-else", worker="another-name")   # a file under the wrong worker name is no record
        for name in ("ghost", "someone-else", "../x"):
            with self.assertRaises(sb.ReportError) as got:
                self.world.engine.report(name, "done", "x")
            self.assertIn("not found", str(got.exception))
        self.assertEqual(self.world.admissions("platform"), [])
        self.assertEqual(sb.report_rider_facts(self.world.engine), [])

    def test_s6_a_record_with_no_boss_reports_to_nobody_and_the_audit_names_the_pod(self):
        self.record(reports_to=None)
        relay, ex, _ = self.executor()
        status, reason, _r = self.call(ex, relay)
        self.assertEqual((status, reason), (400, "the report was refused"))
        (refused,) = [e["detail"] for e in self.world.audit() if e["event"] == "relay.refused"]
        self.assertEqual(refused["by"], "probe-pod")
        self.assertIn("reports to nobody", refused["why"])
        self.assertEqual([e for e in self.world.audit() if e["event"] == "relay.failed"], [])
        with self.assertRaises(sb.ReportError) as got:
            self.world.engine.report("probe-pod", "done", "x")
        self.assertIn("reports to nobody", str(got.exception))
        self.assertEqual(self.world.admissions("platform"), [])

    def test_u1_a_local_agent_still_uses_its_pane_and_an_unknown_local_name_keeps_its_text(self):
        self.record("coder", reports_to="other-boss")   # a stale cloud file of the same name never replaces a pane sender, nor names its boss
        self.report()
        (message,) = self.world.admissions("platform")   # the pane agent's boss, not "other-boss" (which has no session at all)
        self.assertRegex(message["keys"][0], r"^report:coder:[0-9a-f]{16}$")
        with self.assertRaises(sb.ReportError) as got:
            self.world.engine.report("nobody", "done", "x")
        self.assertIn("not found", str(got.exception))

    def test_a_malformed_cloud_record_is_not_found_and_delivers_nothing(self):
        base = self.world.engine.state_dir / "cloud"
        base.mkdir(parents=True, exist_ok=True)
        (base / "bad-json.json").write_text("{not json")
        (base / "num-worker.json").write_text(json.dumps({"worker": 5, "reports_to": "platform"}))
        (base / "real.json").write_text(json.dumps({"worker": "linked", "reports_to": "platform"}))
        os.symlink(base / "real.json", base / "linked.json")
        for name in ("bad-json", "num-worker", "linked"):
            self.assertIsNone(sb.cloud_sender(self.world.engine.state_dir, name), name)
            with self.assertRaises(sb.ReportError) as got:
                self.world.engine.report(name, "done", "x")
            self.assertIn("not found", str(got.exception))
        self.assertEqual(self.world.admissions("platform"), [])
        self.assertEqual(sb.report_rider_facts(self.world.engine), [])

    def test_m2_a_report_that_raises_after_the_claim_is_never_delivered_twice(self):
        self.record()
        relay, ex, backend = self.executor()
        real, calls = backend.report, []
        def flaky(pod, args):
            calls.append(1)
            real(pod, args)          # the delivery happened ...
            if len(calls) == 1:
                raise RuntimeError("killed after delivering")   # ... and the process died before `done`
        backend.report = flaky
        with self.assertRaises(RuntimeError):
            self.call(ex, relay)
        self.assertEqual(len(self.world.admissions("platform")), 1)
        status, reason, _r = self.call(ex, relay)
        self.assertEqual((status, reason), (409, relay.PENDING_REASON))
        self.assertIn("NEW call_id", reason)
        self.assertEqual(len(self.world.admissions("platform")), 1)
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.call(ex, relay, cid="c2")[:2], (200, "reported"))   # a NEW call id is the way to resend

    def test_a_relay_level_progress_report_is_a_rider_and_wakes_nobody(self):
        self.record()
        relay, ex, _ = self.executor()
        status, reason, _r = self.call(ex, relay, state="working", text="halfway")
        self.assertEqual((status, reason), (200, "reported"))
        riders = [f for f in sb.report_rider_facts(self.world.engine) if f.recipient == "platform"]
        self.assertEqual([f.sender for f in riders], ["probe-pod"])
        self.assertEqual(self.world.admissions("platform"), [])
        self.assertEqual(self.world.model_calls("platform"), [])


class TestRiders(ReportBase):
    def test_a_fact_is_not_a_rider_unless_it_says_so_and_the_field_round_trips(self):
        self.assertIn("rider", sb.Fact.FIELDS)
        plain = fact("k")
        self.assertFalse(plain.rider)
        carried = fact("k2", rider=True)
        self.assertTrue(sb.Fact.from_json(carried.to_json()).rider)
        self.assertEqual(sorted(carried.to_json()), sorted(
            ["key", "recipient", "kind", "summary", "created", "issue", "batch", "from", "rider", "orders"]))
        with self.assertRaises(sb.FactError):
            fact("k3", rider="yes")
        self.assertEqual(sorted(set(sb.Fact.FIELDS) - {"sender", "repo"}), sorted(set(carried.to_json()) - {"from"}))
        self.assertEqual(fact("k4", repo="acme/api").to_json()["repo"], "acme/api")  # PR 15: only when it has one

    def test_pending_that_is_all_riders_yields_no_plan(self):
        plan = sb.decide("platform", [fact("a", rider=True), fact("b", rider=True)], observation(), EPOCH + 999,
                         90, 600)
        self.assertIsNone(plan)

    def test_a_plan_with_one_ordinary_fact_carries_every_rider(self):
        rider = fact("r", EPOCH, rider=True)
        plan = sb.decide("platform", [rider, fact("n", EPOCH + 1, batch=False)], observation(), EPOCH + 2, 90, 600)
        self.assertEqual((plan.action, [f.key for f in plan.pending]), ("wake", ["r", "n"]))

    def test_riders_do_not_start_the_batch_clock(self):
        old = fact("r", EPOCH, rider=True)
        new = fact("n", EPOCH + 100)
        plan = sb.decide("platform", [old, new], observation(), EPOCH + 150, 90, 600)
        self.assertEqual(plan.action, "wait")
        plan = sb.decide("platform", [old, new], observation(), EPOCH + 200, 90, 600)
        self.assertEqual(plan.action, "wake")

    def test_the_no_rider_fault_makes_a_rider_wake_again(self):
        os.environ[sb.FAULT_ENV] = "no-rider"
        plan = sb.decide("platform", [fact("r", EPOCH, rider=True, batch=False)], observation(), EPOCH, 90, 600)
        self.assertEqual(plan.action, "wake")

    def test_riders_are_collapsed_to_the_newest_idle_per_sender_and_old_ones_drop(self):
        idle = lambda key, at, sender: fact(key, at, kind="worker.idle", sender=sender, rider=True)
        facts = [idle("i1", EPOCH + 10, "coder"), idle("i2", EPOCH + 20, "coder"), idle("i3", EPOCH + 15, "other"),
                 idle("old", EPOCH - 4000, "third"), fact("n", EPOCH), fact("p", EPOCH + 1, kind="report", rider=True)]
        kept = sb.collapse_riders(facts, EPOCH + 30, 3600)
        self.assertEqual(sorted(f.key for f in kept), ["i2", "i3", "n", "p"])

    def test_the_rider_age_is_a_validated_setting(self):
        self.assertEqual(sb.validate_config({})["rider_max_age_seconds"], 3600)
        self.assertEqual(sb.validate_config({"rider_max_age_seconds": 60})["rider_max_age_seconds"], 60)
        for bad in (0, -1, "1h", True):
            with self.subTest(bad=bad), self.assertRaises(sb.ConfigError):
                sb.validate_config({"rider_max_age_seconds": bad})

    def test_a_bare_idle_after_a_report_is_a_rider_that_keeps_its_text(self):
        self.stop("the work is done")
        self.world.tick(1)
        self.report()
        self.world.tick(5)
        (found,) = [f for f in self.derive() if f.kind == "worker.idle"]
        self.assertTrue(found.rider)
        self.assertIn("coder finished its turn (success): the work is done", found.summary)

    def test_a_rider_alone_is_never_delivered_nor_converted_into_a_wake(self):
        self.stop("the work is done")
        self.world.tick(1)
        self.report()
        self.world.tick(1)
        before = len(self.world.admissions("platform"))
        for _ in range(5):
            self.assertEqual(self.pass_after(200)["sent"], [])
        self.assertEqual(len(self.world.admissions("platform")), before)

    def test_riders_ride_in_the_next_message_and_never_again(self):
        self.stop("the work is done")
        self.world.tick(1)
        self.report("working", "halfway")
        self.world.fact("platform", "lab.fact:real", "something real")
        self.pass_after(100)
        self.assertEqual(len(self.world.admissions("platform")), 1)
        keys = self.world.admissions("platform")[0]["keys"]
        self.assertIn("lab.fact:real", keys)
        self.assertTrue(any(k.startswith("report:coder:") for k in keys), keys)
        self.world.fact("platform", "lab.fact:second", "again")
        self.pass_after(100)
        self.assertEqual(sum(1 for a in self.world.admissions("platform") for k in a["keys"]
                             if k.startswith("report:coder:")), 1)

    def test_pending_and_status_still_show_riders_marked(self):
        self.stop("the work is done")
        self.world.tick(1)
        self.report("working", "halfway")
        engine = self.world.new_engine(writable=False)
        entry = engine.pending("platform")
        self.assertIsNone(entry["plan"])
        self.assertIn("report", [r["kind"] for r in entry["riders"]])
        self.assertTrue(all(r["rider"] for r in entry["riders"]))
        with captured() as (out, err):
            self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
            code = sb.main(["pending", "platform"], runner=self.world.route, now=self.world.clock.now)
        self.assertEqual(code, 0, err.getvalue())
        self.assertIn("rider", out.getvalue())
        self.assertIn("working: halfway", out.getvalue())
        report = sb.collect_status(self.world.route, self.world.clock.now)
        text = sb.format_status(report)
        self.assertIn("rider", text)


class TestReportCommand(ReportBase):
    def cli(self, *argv, **env):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR,
                           "jev": {"replay": write_report_replay(self.home)}})
        os.environ[sb.LAB_ENV] = "1"
        for name, value in env.items():
            os.environ[name] = value
        with captured() as (out, err):
            code = sb.main(list(argv), runner=self.world.route, now=self.world.clock.now)
        return code, out.getvalue(), err.getvalue()

    def test_an_attention_report_is_delivered_at_once_like_send_with_its_state_first(self):
        code, out, err = self.cli("report", "done", "--from", "coder", "PR is up and green")
        self.assertEqual(code, 0, err)
        (message,) = self.world.admissions("platform")
        (key,) = message["keys"]
        self.assertRegex(key, r"^report:coder:[0-9a-f]{16}$")
        self.assertIn("done: PR is up and green", message["text"])
        self.assertIn("(issue #2)", message["text"])  # the caller's own issue by default
        self.assertEqual((message["resume"], message["delivery"]), (True, "queue"))
        self.assertEqual(out.strip(), message["id"])

    def test_the_issue_can_be_named_and_the_text_is_taken_from_the_remaining_words(self):
        code, _, err = self.cli("report", "blocked", "--issue", "9", "--from", "coder", "need", "a", "decision")
        self.assertEqual(code, 0, err)
        (message,) = self.world.admissions("platform")
        self.assertIn("(issue #9)", message["text"])
        self.assertIn("blocked: need a decision", message["text"])

    def test_every_state_is_known_and_nothing_else_is(self):
        self.assertEqual(sb.REPORT_ATTENTION, ("done", "failed", "blocked", "question"))
        self.assertEqual(sb.REPORT_PROGRESS, ("working", "paused", "withdrawn"))
        code, _, err = self.cli("report", "finished", "--from", "coder", "x")
        self.assertEqual(code, 2)
        self.assertEqual(self.world.admissions("platform"), [])

    def test_a_caller_with_no_reports_to_is_refused_clearly(self):
        code, _, err = self.cli("report", "done", "--from", "platform", "all done")
        self.assertEqual(code, 2)
        self.assertIn("reports to nobody", err)
        self.assertEqual(self.world.admissions("platform"), [])

    def test_the_line_is_required_and_is_refused_not_cut_over_300_characters(self):
        code, _, err = self.cli("report", "done", "--from", "coder", "   ")
        self.assertEqual(code, 2)
        self.assertIn("one line", err)
        code, _, err = self.cli("report", "done", "--from", "coder", "x" * 301)
        self.assertEqual(code, 2)
        self.assertIn("300", err)
        self.assertEqual(self.world.admissions("platform"), [])
        code, _, err = self.cli("report", "done", "--from", "coder", "x" * 300)
        self.assertEqual(code, 0, err)
        self.assertIn("x" * 300, self.world.admissions("platform")[0]["text"])

    def test_from_is_for_the_lab_only(self):
        os.environ.pop(sb.LAB_ENV, None)
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        with captured() as (out, err):
            code = sb.main(["report", "done", "--from", "coder", "x"], runner=self.world.route,
                           now=self.world.clock.now)
        self.assertEqual(code, 2)
        self.assertIn("only for the Lab", err.getvalue())

    def test_the_caller_is_identified_by_its_pane(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        os.environ["HERDR_PANE_ID"] = self.world.panes["coder"]
        with captured() as (out, err):
            code = sb.main(["report", "done", "from the pane"], runner=self.world.route, now=self.world.clock.now)
        self.assertEqual(code, 0, err.getvalue())
        self.assertIn("from the pane", self.world.admissions("platform")[0]["text"])

    def test_an_attention_report_is_a_note_when_you_are_engaged_with_the_boss(self):
        self.world.you("platform")
        code, _, err = self.cli("report", "failed", "--from", "coder", "tests red")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.world.admissions("platform")[0]["resume"], False)

    def test_a_report_to_a_boss_that_cannot_be_written_to_is_held_like_send(self):
        self.world.herdr.panes[self.world.panes["platform"]]["status"] = "blocked"
        code, _, err = self.cli("report", "done", "--from", "coder", "done")
        self.assertEqual(code, 0, err)
        self.assertIn("held for platform", err)
        self.assertEqual(self.world.admissions("platform"), [])

    def test_a_progress_report_is_recorded_not_delivered_and_wakes_nobody(self):
        for state in ("working", "paused"):
            code, out, err = self.cli("report", state, "--from", "coder", "step %s" % state)
            self.assertEqual(code, 0, err)
        self.assertEqual(self.world.admissions("platform"), [])
        self.assertEqual(self.world.model_calls("platform"), [])
        self.assertIn("rider", err)
        self.assertEqual(self.pass_after(300)["sent"], [])

    def test_an_attention_report_carries_the_progress_reports_waiting_for_the_boss(self):
        self.cli("report", "working", "--from", "coder", "halfway")
        self.cli("report", "done", "--from", "coder", "finished")
        (message,) = self.world.admissions("platform")
        self.assertEqual(len(message["keys"]), 2)
        self.assertIn("working: halfway", message["text"])
        self.assertIn("done: finished", message["text"])
        self.assertEqual(self.pass_after(100)["sent"], [])

    def test_the_no_rider_fault_makes_a_progress_report_wake(self):
        os.environ[sb.FAULT_ENV] = "no-rider"
        code, _, err = self.cli("report", "working", "--from", "coder", "halfway")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.world.admissions("platform")), 1)

    def test_help_names_the_states(self):
        with captured() as (out, err), self.assertRaises(SystemExit):
            sb.build_parser().parse_args(["report", "--help"])
        text = out.getvalue()
        for word in ("done", "failed", "blocked", "question", "working", "paused", "--issue", "300"):
            self.assertIn(word, text)


class TestReportFold(ReportBase):
    """#352: a report that follows the sender's own send to the same boss on the same issue, within 10 minutes, is a note and wakes nobody twice."""

    def send(self, to="platform", issue=2, text="here is the finding"):
        out = self.world.new_engine("cli").send("coder", to, text, issue, None)
        self.assertTrue(out["sent"], out)
        return out

    def report_on(self, issue=None, state="done", text="finished"):
        return self.world.new_engine("cli").report("coder", state, text, issue)

    def last(self):
        return self.world.admissions("platform")[-1]

    def test_a_report_within_ten_minutes_of_a_send_on_the_same_issue_is_a_note_and_still_delivered(self):
        self.send()
        self.assertTrue(self.last()["resume"], "the send itself woke the boss")
        self.world.tick(240)
        out = self.report_on(2)
        self.assertTrue(out["sent"], out)
        self.assertEqual(out["action"], "note")
        messages = self.world.admissions("platform")
        self.assertEqual(len(messages), 2)
        self.assertFalse(messages[-1]["resume"])
        self.assertIn("done: finished", messages[-1]["text"])

    def test_a_report_with_no_such_send_wakes_as_before(self):
        cases = []
        self.send(issue=2)
        self.world.tick(660)                       # the send is 11 minutes old
        cases.append(self.report_on(2)["action"])
        self.send(issue=5)                         # another issue
        self.world.tick(10)
        cases.append(self.report_on(2)["action"])
        self.world.add_agent("peer")
        self.send(to="peer", issue=2)              # another recipient
        self.world.tick(10)
        cases.append(self.report_on(2)["action"])
        self.assertEqual(cases, ["wake"] * 3)

    def test_a_report_with_no_send_at_all_wakes(self):
        self.assertEqual(self.report_on(2)["action"], "wake")

    def test_a_folded_question_still_reads_as_a_question_and_says_it_follows(self):
        self.send()
        self.world.tick(240)
        self.report_on(2, state="question", text="which branch?")
        text = self.last()["text"]
        self.assertIn("question: which branch?", text)
        self.assertIn("follows", text)

    def test_a_progress_report_stays_a_rider_and_a_later_done_still_carries_it(self):
        self.send()
        out = self.report_on(2, state="working", text="halfway")
        self.assertEqual(out["action"], "rider")
        self.world.tick(60)
        self.report_on(2)
        self.assertIn("working: halfway", self.last()["text"])

    def test_a_send_that_was_held_or_only_a_note_is_not_one_a_report_folds_into(self):
        self.world.you("platform")                 # engaged with the boss: the send is a note, not a wake
        out = self.send()
        self.assertEqual(out["action"], "note")
        self.world.tick(60)
        self.assertTrue(self.report_on(2, state="question", text="which?")["sent"])
        record = json.loads((self.world.state / sb.LAST_REPORT_FILE).read_text())["coder"]
        self.assertNotIn("send_on", {k: v for k, v in record.items() if v})   # nothing recorded for the note
        self.world.herdr.panes[self.world.panes["platform"]]["status"] = "blocked"
        held = self.world.new_engine("cli").send("coder", "platform", "held", 2, None)
        self.assertFalse(held["sent"])
        self.assertNotIn("send_on", json.loads((self.world.state / sb.LAST_REPORT_FILE).read_text())["coder"])

    def test_the_boundaries_of_follows(self):
        fold = sb.load_report_fold()
        entry = fold.record({}, "boss", "acme/api", 2, 1000)
        at = lambda now, repo="acme/api", issue=2: fold.follows(entry, "boss", repo, issue, now)
        self.assertEqual(at(1000), 1000)                       # age 0
        self.assertEqual(at(1000 + fold.WINDOW_SECONDS), 1000)  # exactly 600 s: still folds
        self.assertIsNone(at(1000 + fold.WINDOW_SECONDS + 1))   # 601 s: does not
        self.assertIsNone(at(999))                              # a clock that went backwards folds nothing
        self.assertIsNone(at(1010, repo="acme/web"))            # a different repo, same number
        self.assertEqual(at(1010, repo=None), 1000)             # a repo missing on one side does not exclude
        self.assertIsNone(at(1010, issue=3))
        self.assertIsNone(fold.follows(entry, "other", "acme/api", 2, 1010))
        self.assertEqual(fold.follows(fold.record({}, "boss", None, 2, 1000), "boss", "acme/api", 2, 1010), 1000)

    def test_a_folded_report_stays_a_note_through_the_re_check(self):
        # The delivery re-observes the boss and re-decides: that says "wake", and the folded plan must stay a note
        # (without the demotion in `deliver`, every fold test here would be refused as "not sent").
        self.send()
        self.world.tick(60)
        self.report_on(2, state="blocked", text="stuck")
        self.assertFalse(self.last()["resume"])
        self.assertEqual(len(self.world.admissions("platform")), 2)

    def test_the_report_does_not_forget_the_send_and_the_record_is_bounded(self):
        self.send()
        self.report_on(2, state="blocked", text="stuck")
        record = json.loads((self.world.state / sb.LAST_REPORT_FILE).read_text())["coder"]
        self.assertEqual(record["send_on"]["platform"]["issue"], 2)
        report_fold = sb.load_report_fold()
        entry = {}
        for n in range(20):
            entry = report_fold.record(entry, "r%d" % n, None, 2, 1000 + n)
        self.assertEqual(len(entry["send_on"]), report_fold.KEEP)
        self.assertEqual(report_fold.record({}, "boss", None, None, 5), {})


class TestReportFoldLight(TestReportFold):
    """#352: under v2_light nothing folds (an unread note is not converted to a wake there): the same cases wake."""

    def make_world(self, **kwargs):
        config = dict(kwargs.pop("config", None) or {}, v2_light=True)
        return super().make_world(config=config, **kwargs)

    def test_a_report_within_ten_minutes_of_a_send_on_the_same_issue_is_a_note_and_still_delivered(self):
        self.send()
        self.world.tick(240)
        out = self.report_on(2)
        self.assertEqual(out["action"], "wake")
        self.assertTrue(self.last()["resume"])
        self.assertNotIn("follows", self.last()["text"])

    test_a_folded_question_still_reads_as_a_question_and_says_it_follows = None
    test_a_folded_report_stays_a_note_through_the_re_check = None
    test_a_progress_report_stays_a_rider_and_a_later_done_still_carries_it = None
    test_a_send_that_was_held_or_only_a_note_is_not_one_a_report_folds_into = None
    test_the_report_does_not_forget_the_send_and_the_record_is_bounded = None


class DecisionsBase(ReportBase):
    """A platform (the boss) and a coder (its worker, issue 2); the engine writes into the world's state dir."""

    def decisions(self, world=None):
        world = world or self.world
        world.engine.discover(world.clock.now())
        world.engine.collect_facts()
        return sb.derive_decisions(world.engine, world.clock.now())

    def listed(self, world=None):
        return self.decisions(world)[0]

    def file(self, world=None):
        return json.loads(((world or self.world).state / sb.DECISIONS_FILE).read_text())

    def ask_the_boss(self, text="Which database?", state="question", sender="coder", issue=None):
        self.world.new_engine("cli").report(sender, state, text, issue)
        self.world.tick(1)

    def cli(self, *argv, **env):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        for name, value in env.items():
            os.environ[name] = value
        with captured() as (out, err):
            code = sb.main(list(argv), runner=self.world.route, now=self.world.clock.now)
        return code, out.getvalue(), err.getvalue()


class TestReportChecksItsIssue(ReportBase):
    """#89: a report tagged to an issue that does not exist is refused; an unreadable lookup never blocks one."""

    class Reader:
        repo = "acme/api"

        def __init__(self, answer):
            self.answer, self.asked = answer, []

        def issue(self, number, repo=None):
            self.asked.append((repo, number))
            if isinstance(self.answer, Exception):
                raise self.answer
            if callable(self.answer):
                return self.answer()
            return object()

        def header(self, number, repo=None, repos=None):
            return None

    def send_report(self, answer, issue):
        engine = self.world.new_engine("cli")
        engine.intents = self.Reader(answer)
        return engine, engine.report("coder", "question", "which db?", issue)

    def test_a_missing_issue_is_refused_with_one_clear_line(self):
        engine = self.world.new_engine("cli")
        engine.intents = self.Reader(sb.IntentError("not_found", "HTTP 404"))
        with self.assertRaises(sb.ReportError) as caught:
            engine.report("coder", "question", "which db?", 7)
        self.assertIn("does not exist", str(caught.exception))
        self.assertIn("#7", str(caught.exception))
        self.assertEqual(self.world.admissions("platform"), [], "nothing was sent")

    def test_an_existing_issue_is_accepted(self):
        engine, out = self.send_report(None, 7)
        self.assertTrue(out["sent"] or out["action"], out)

    def test_an_unreadable_lookup_never_blocks_a_report(self):
        for err in (sb.IntentError("unavailable", "gh did not answer"), sb.IntentError("gh", "HTTP 502"),
                    RuntimeError("odd")):
            with self.subTest(err=str(err)):
                self.send_report(err, 7)

    def test_a_slow_lookup_is_accepted_after_the_wait(self):
        started = time.time()
        engine = self.world.new_engine("cli")
        engine.intents = self.Reader(lambda: time.sleep(2))
        with mock.patch.object(sb, "REPORT_LOOKUP_WAIT", 0.2):
            engine.report("coder", "question", "which db?", 7)
        self.assertLess(time.time() - started, 1.5)

    def test_no_reader_and_no_issue_means_no_lookup(self):
        engine = self.world.new_engine("cli")
        engine.intents = None
        engine.report("coder", "question", "which db?", 7)
        reader = self.Reader(sb.IntentError("not_found", "x"))
        engine.intents = reader
        engine.report("coder", "question", "another?")      # the worker's own ask: not looked up
        self.assertEqual(reader.asked, [])


class TestReportsPerBoss(DecisionsBase):
    """#80: the chief-of-staff alias resolves to the registered agent, and one unreadable boss freezes only its own
    reports."""

    def reports_errors(self):
        errors = self.decisions()[1]
        return [e for e in errors if e["source"] == "reports"]

    def test_the_role_name_resolves_to_the_registered_chief_of_staff(self):
        self.world.add_agent("cos", fleet={"role": "chief-of-staff"})
        self.world.add_agent("lead", fleet={"role": "orchestrator", "reports_to": "chief-of-staff"})
        self.assertEqual(self.reports_errors(), [], "no boss named chief-of-staff is looked for")
        self.world.engine.discover(self.world.clock.now())
        self.assertEqual(sb.resolve_boss(self.world.engine.discovery, "chief-of-staff"), "cos")
        self.assertEqual(sb.resolve_boss(self.world.engine.discovery, "platform"), "platform")

    def test_the_alias_stays_literal_with_no_single_chief_of_staff(self):
        self.world.add_agent("lead", fleet={"role": "orchestrator", "reports_to": "chief-of-staff"})
        errors = self.reports_errors()
        self.assertEqual([e.get("boss") for e in errors], ["chief-of-staff"])
        self.assertIn("chief-of-staff", errors[0]["error"])

    def test_an_error_names_its_boss(self):
        self.world.add_agent("lead", fleet={"role": "orchestrator", "reports_to": "ghost"})
        (error,) = self.reports_errors()
        self.assertEqual(error["boss"], "ghost")
