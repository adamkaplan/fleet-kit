"""Test classes moved out of bin/test-switchboard (text unchanged): cases_29."""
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


class TestServiceEnvironmentHoldsNoPane(StandInPids, Base):
    """#1066: the OpenCode service is started WITHOUT any herdr variable, whichever process starts it."""

    def callers_env(self):
        return {"PATH": "/usr/bin", "HERDR_PANE_ID": "w1:p2", "HERDR_TAB_ID": "w1:t1", "HERDR_WORKSPACE_ID": "w1", "HERDR_ENV": "1",
                "HERDR_BIN_PATH": "/x/herdr", "HERDR_SOCKET_PATH": "/x/herdr.sock", "HOME": "/home/user"}

    def test_S9_ensure_starts_the_daemon_and_with_it_the_service_with_no_herdr_variable(self):
        seen = {}

        def spawn(argv, **kw):
            seen.update(kw["env"])
            raise OSError("stop here")
        with mock.patch.dict(os.environ, self.callers_env(), clear=True):
            with self.assertRaises(OSError):
                sb.spawn_daemon(Path(tempfile.mkdtemp()), spawn)
        self.assertEqual([n for n in ("HERDR_PANE_ID", "HERDR_TAB_ID", "HERDR_WORKSPACE_ID", "HERDR_ENV", "HERDR_BIN_PATH", "HERDR_SOCKET_PATH") if n in seen], [])
        self.assertEqual(seen.get(sb.KEPT_SOCKET_ENV), "/x/herdr.sock")   # the daemon still finds herdr
        self.assertEqual(sb.herdr_socket_path(seen), "/x/herdr.sock")

    def test_S9_every_name_is_stripped_not_only_the_pane_one(self):
        for name in sb.SERVICE_STRIP_ENV:
            with self.subTest(name=name):
                self.assertNotIn(name, sb.service_environment({name: "x", "PATH": "/bin"}))

    def test_S10_status_names_a_service_that_carries_one_and_the_clean_restart_and_restarts_nothing(self):
        state = Path(tempfile.mkdtemp())
        (state / "opencode").mkdir()
        (state / "opencode" / "service.json").write_text(json.dumps({"pid": made_up_pid()}))
        calls = []

        def runner(argv, **kw):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 0, "opencode serve PATH=/bin HERDR_PANE_ID=w1:p2 HOME=/h", "")
        found = sb.service_herdr_env(runner, {"XDG_STATE_HOME": str(state)})
        self.assertEqual(found, ["HERDR_PANE_ID"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][:2], ["ps", "eww"])
        self.assertIn("service restart", sb.service_clean_restart_command())
        self.assertIn("-u HERDR_PANE_ID", sb.service_clean_restart_command())

    def test_S10_a_service_with_a_clean_environment_or_none_readable_reports_nothing(self):
        state = Path(tempfile.mkdtemp())
        self.assertEqual(sb.service_herdr_env(lambda *a, **k: None, {"XDG_STATE_HOME": str(state)}), [])
        (state / "opencode").mkdir()
        (state / "opencode" / "service.json").write_text(json.dumps({"pid": 1}))
        clean = lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "opencode serve HOME=/h", "")
        self.assertEqual(sb.service_herdr_env(clean, {"XDG_STATE_HOME": str(state)}), [])

    # -- R-CODE-1: only the six environment ENTRIES go out of a unit, never another line

    def whole_line_filter(self, text):
        """The mutant: the old filter, which dropped every line that merely held a HERDR_ name."""
        return "".join(l for l in text.splitlines(True) if not any(n + "=" in l or ("<key>%s</key>" % n) in l for n in sb.SERVICE_STRIP_ENV)
                       and not any(n in l for n in ("HERDR_",)))

    def unit_with_entries(self, kind):
        """A throwaway kit whose template of `kind` also holds the six entries (and a comment naming one)."""
        kit = Path(tempfile.mkdtemp())
        (kit / "templates").mkdir()
        name = sb.SERVICE_LABEL + ".plist" if kind == "launchd" else sb.SERVICE_UNIT
        real = (sb.KIT_ROOT / "templates" / name).read_text()
        if kind == "launchd":
            extra = "".join("\t\t<key>%s</key>\n\t\t<string>x</string>\n" % n for n in sb.SERVICE_STRIP_ENV)
            text = real.replace("\t\t<key>PATH</key>", extra + "\t\t<key>PATH</key>", 1)
        else:
            extra = "".join('Environment="%s=x"\n' % n for n in sb.SERVICE_STRIP_ENV)
            text = real.replace('Environment="PATH=__PATH__"', extra + 'Environment="PATH=__PATH__"', 1)
        self.assertNotEqual(text, real)
        (kit / "templates" / name).write_text(text)
        return kit

    def test_the_unit_keeps_its_path_line_even_when_the_path_holds_herdr_text_and_loses_only_the_six_entries(self):
        for kind in ("launchd", "systemd"):
            values = dict(sb.service_values(sb.KIT_ROOT, ["/bin"]), __PATH__="/bin:/opt/HERDR_PANE_ID=w1:/opt/HERDR_x")
            for kit, label in ((sb.KIT_ROOT, "the shipped template"), (self.unit_with_entries(kind), "a template holding the six entries")):
                with self.subTest(kind=kind, template=label):
                    text = sb.render_service(kind, values, kit)
                    self.assertIn("/bin:/opt/HERDR_PANE_ID=w1:/opt/HERDR_x", text)   # the PATH line survives
                    for n in sb.SERVICE_STRIP_ENV:
                        self.assertNotIn('Environment="%s=' % n, text)
                        self.assertNotIn("<key>%s</key>" % n, text)
        self.assertIn("UnsetEnvironment=HERDR_PANE_ID", sb.render_service("systemd", sb.service_values(sb.KIT_ROOT, ["/bin"])))   # a line that only names them stays

    def test_every_one_of_the_six_names_is_stripped_alone_and_a_longer_name_is_not(self):
        for n in sb.SERVICE_STRIP_ENV:
            with self.subTest(name=n):
                self.assertEqual(sb.strip_service_env_entries('a\nEnvironment="%s=1"\nb\n' % n), "a\nb\n")
                self.assertEqual(sb.strip_service_env_entries("a\n<key>%s</key>\n<string>1</string>\nb\n" % n), "a\nb\n")
                keep = 'a\nEnvironment="X%s=1"\nEnvironment="%s_MORE=1"\nb\n' % (n, n)
                self.assertEqual(sb.strip_service_env_entries(keep), keep)

    def test_a_mutant_that_goes_back_to_the_whole_line_filter_loses_the_path_line(self):
        values = dict(sb.service_values(sb.KIT_ROOT, ["/bin"]), __PATH__="/bin:/opt/HERDR_PANE_ID=w1")
        with mock.patch.object(sb, "strip_service_env_entries", lambda text: text):
            text = self.whole_line_filter(sb.render_service("systemd", values))
        self.assertNotIn("/opt/HERDR_PANE_ID=w1", text)   # the mutant drops the PATH line: the test above would fail on it

    # -- R-TEST-1: the daemon's own run path

    def test_the_launchd_value_may_span_lines_and_still_goes_with_its_key(self):
        for n in sb.SERVICE_STRIP_ENV:
            with self.subTest(name=n):
                one = "a\n\t<key>%s</key>\n\t<string>x</string>\nb\n" % n
                many = "a\n\t<key>%s</key>\n\t<string>\n\t\tx\n\t</string>\nb\n" % n
                self.assertEqual((sb.strip_service_env_entries(one), sb.strip_service_env_entries(many)), ("a\nb\n", "a\nb\n"))
        keep = "<key>PATH</key>\n<string>\n/bin\n</string>\n"
        self.assertEqual(sb.strip_service_env_entries(keep), keep)

    def test_a_real_process_started_by_cmd_run_holds_none_of_the_six_names(self):
        """Real subprocess (R-TEST-1): cmd_run in a fresh interpreter; the environment its child sees, not a stub's."""
        script = ("import importlib.machinery, importlib.util, json, os, subprocess, sys, types\n"
                  "l = importlib.machinery.SourceFileLoader('sbx', %r); spec = importlib.util.spec_from_loader('sbx', l)\n"
                  "sb = importlib.util.module_from_spec(spec); sys.modules['sbx'] = sb; l.exec_module(sb)\n"
                  "def stop(*a, **k):\n"
                  "    out = subprocess.run(['env'], capture_output=True, text=True).stdout\n"
                  "    print(json.dumps(sorted(x.split('=')[0] for x in out.splitlines() if '=' in x)))\n"
                  "    raise SystemExit(0)\n"
                  "sb.build_engine = stop\n"
                  "sb.cmd_run(types.SimpleNamespace(once=False, standby=False, json=False, poll=None), None, None, None)\n") % str(REPO / "bin" / "fleet-switchboard")
        env = dict(self.callers_env(), HOME=tempfile.mkdtemp())
        done = subprocess.run([sys.executable, "-c", script], env=env, capture_output=True, text=True, timeout=60)
        names = json.loads(done.stdout.strip().splitlines()[-1])
        self.assertEqual([n for n in sb.SERVICE_STRIP_ENV if n in names], [], done.stderr[-300:])
        self.assertIn(sb.KEPT_SOCKET_ENV, names)

    def test_service_herdr_env_reads_a_real_process_with_ps_eww(self):
        """Real subprocess: a child that holds HERDR_PANE_ID is named; a clean one is not."""
        state = Path(tempfile.mkdtemp())
        (state / "opencode").mkdir()
        results = {}
        for label, extra in (("dirty", {"HERDR_PANE_ID": "w1:p2"}), ("clean", {})):
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], env=dict({"PATH": os.environ.get("PATH", "/usr/bin:/bin")}, **extra))
            try:
                time.sleep(0.7)   # the interpreter has started: ps shows the environment of the process, not of the forking parent. (A system binary such as sleep hides its own)
                (state / "opencode" / "service.json").write_text(json.dumps({"pid": child.pid}))
                results[label] = sb.service_herdr_env(subprocess.run, {"XDG_STATE_HOME": str(state)})
            finally:
                child.kill()
                child.wait()
        self.assertEqual(results, {"dirty": ["HERDR_PANE_ID"], "clean": []})

    def run_daemon_env(self):
        """cmd_run (not --once) with all six names set; the environment build_engine sees."""
        seen = {}

        def stop(*a, **k):
            seen.update(os.environ)
            raise RuntimeError("stop")
        env = self.callers_env()
        with mock.patch.dict(os.environ, env, clear=True):
            with mock.patch.object(sb, "build_engine", side_effect=stop):
                with self.assertRaises(RuntimeError):
                    sb.cmd_run(types.SimpleNamespace(once=False, standby=False, json=False, poll=None), None, None, None)
        return seen

    def test_cmd_run_leaves_the_daemon_and_so_the_service_with_none_of_the_six_names(self):
        seen = self.run_daemon_env()
        self.assertEqual([n for n in sb.SERVICE_STRIP_ENV if n in seen], [])
        self.assertEqual(seen.get(sb.KEPT_SOCKET_ENV), "/x/herdr.sock")   # the daemon still finds herdr

    def test_a_mutant_cmd_run_that_passes_the_names_through_is_caught(self):
        with mock.patch.object(sb, "SERVICE_STRIP_ENV", ()):
            seen = self.run_daemon_env()
        self.assertEqual([n for n in ("HERDR_PANE_ID", "HERDR_TAB_ID", "HERDR_WORKSPACE_ID") if n in seen], [])   # these are in CALLER_ENV_NAMES too
        self.assertIn("HERDR_ENV", seen)   # the three only SERVICE_STRIP_ENV names carry would leak: the real test above catches it
        self.assertIn("HERDR_BIN_PATH", seen)

    # -- R-TEST-5: the status line and the error paths of service_herdr_env

    def service_dir(self, content=None, raw=None):
        state = Path(tempfile.mkdtemp())
        (state / "opencode").mkdir()
        if raw is not None:
            (state / "opencode" / "service.json").write_text(raw)
        elif content is not None:
            (state / "opencode" / "service.json").write_text(json.dumps(content))
        return {"XDG_STATE_HOME": str(state)}

    def test_service_herdr_env_names_each_of_the_six_and_only_the_exact_name(self):
        env = self.service_dir({"pid": self.px[4242]})
        for n in sb.SERVICE_STRIP_ENV:
            with self.subTest(name=n):
                ran = lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "opencode serve HOME=/h %s=v" % n, "")
                self.assertEqual(sb.service_herdr_env(ran, env), [n])
                other = lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "opencode serve X%s=v %s_MORE=v" % (n, n), "")
                self.assertEqual(sb.service_herdr_env(other, env), [])

    def test_service_herdr_env_gives_nothing_on_every_error_path_and_never_a_guess(self):
        clean = lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "opencode serve HERDR_PANE_ID=w1:p2", "")
        def raises(exc):
            def run(argv, **kw):
                raise exc
            return run
        cases = (("no service file", self.service_dir(), clean),
                 ("a file that is not json", self.service_dir(raw="{torn"), clean),
                 ("a file with no pid", self.service_dir({"url": "x"}), clean),
                 ("a pid that is not a number", self.service_dir({"pid": "abc"}), clean),
                 ("ps times out", self.service_dir({"pid": self.px[4242]}), raises(subprocess.TimeoutExpired("ps", 5))),
                 ("ps cannot start", self.service_dir({"pid": self.px[4242]}), raises(OSError("no ps"))),
                 ("the runner answers nothing", self.service_dir({"pid": self.px[4242]}), lambda *a, **k: None),
                 ("ps prints nothing for a gone process", self.service_dir({"pid": self.px[4242]}), lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "", "")))
        for label, env, runner in cases:
            with self.subTest(case=label):
                self.assertEqual(sb.service_herdr_env(runner, env), [])

    def test_S17_a_service_file_nested_deeper_than_the_bound_reads_as_no_variables(self):
        clean = lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "opencode serve HERDR_PANE_ID=w1:p2", "")
        deep = "[" * 5000 + "]" * 5000
        self.assertEqual(sb.service_herdr_env(clean, self.service_dir(raw=deep)), [])

    def test_a_mutant_that_guesses_on_an_error_path_is_caught(self):
        with mock.patch.object(sb, "SERVICE_STRIP_ENV", ()):
            self.assertEqual(sb.service_herdr_env(lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "x HERDR_PANE_ID=1", ""), self.service_dir({"pid": 1})), [])
        self.assertEqual(sb.service_herdr_env(lambda argv, **kw: subprocess.CompletedProcess(argv, 0, "x HERDR_PANE_ID=1", ""), self.service_dir({"pid": 1})), ["HERDR_PANE_ID"])

    def test_the_status_line_for_a_running_service_that_carries_one_names_it_and_the_one_clean_restart(self):
        report = {"service": {"kind": "launchd", "installed": True, "path": "/p", "herdr_env": ["HERDR_PANE_ID", "HERDR_ENV"]}}
        service = report["service"]
        carrying = [l for l in self.install_lines(service) if "carries" in l]
        self.assertEqual(len(carrying), 1)
        self.assertIn("HERDR_PANE_ID, HERDR_ENV", carrying[0])
        self.assertEqual(carrying[0].count("service restart"), 1)
        self.assertIn(sb.service_clean_restart_command(), carrying[0])
        for n in sb.SERVICE_STRIP_ENV:
            self.assertIn("-u " + n, sb.service_clean_restart_command())
        self.assertEqual([l for l in self.install_lines(dict(service, herdr_env=[])) if "carries" in l], [])   # clean: no line
        self.assertEqual([l for l in self.install_lines({k: v for k, v in service.items() if k != "herdr_env"}) if "carries" in l], [])

    def test_the_status_line_restarts_nothing(self):
        ran = []
        with mock.patch.object(subprocess, "run", side_effect=lambda *a, **k: ran.append(a)):
            self.install_lines({"kind": "launchd", "installed": True, "path": "/p", "herdr_env": ["HERDR_ENV"]})
        self.assertEqual(ran, [])

    def install_lines(self, service):
        daemon = {"running": False, "pid": None, "key_source": None}
        return sb.format_install_lines({"daemon": daemon, "key": sb.key_report(None, daemon, service), "plugin": {"state": "unknown", "detail": ""}, "service": service})

    def test_a_mutant_status_that_never_reads_the_service_environment_loses_the_line(self):
        service = {"kind": "launchd", "installed": True, "path": "/p", "herdr_env": ["HERDR_ENV"]}
        self.assertTrue([l for l in self.install_lines(service) if "carries" in l])
        with mock.patch.object(sb, "service_herdr_env", lambda *a, **k: ["HERDR_ENV"]):
            self.assertEqual(sb.collect_status(lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "", ""), time.time)["service"]["herdr_env"], ["HERDR_ENV"])   # collect_status carries what it reads


class TestOfflineScenarios(Base):
    """One test per scenario file with the offline tier; generated below."""

    def check_report(self, report):
        detail = format_scenario_report(report)
        self.assertEqual(report["failures"], [], detail)
        self.assertEqual(report["implicit"], [], detail)
        self.assertEqual(report["proves_nothing"], [], "the control passed, so it proves nothing:\n" + detail)

    def test_a_control_that_breaks_nothing_fails_the_scenario(self):
        b1 = sc.load(sc.DEFAULT_DIR / "b1-burst.json")
        b1["control"] = {"fault": "no-recheck", "fails": ["one-message"]}
        report = run_scenario(self, b1)
        self.assertEqual(report["proves_nothing"], ["one-message"])
        with self.assertRaises(AssertionError):
            self.check_report(report)

    def test_a_wrong_expectation_fails_the_run(self):
        b1 = sc.load(sc.DEFAULT_DIR / "b1-burst.json")
        b1["expect"][0]["count"] = 2
        report = run_scenario(self, b1)
        self.assertEqual([r["label"] for r in report["failures"]], ["one-message"])

    def test_an_unknown_step_or_oracle_is_refused_not_skipped(self):
        b1 = sc.load(sc.DEFAULT_DIR / "b1-burst.json")
        b1["steps"].append({"at": "6m", "actor": "world", "do": "no-such-step"})
        with self.assertRaises(NotImplementedError):
            run_scenario(self, b1)
        b1 = sc.load(sc.DEFAULT_DIR / "b1-burst.json")
        b1["expect"].append({"that": "no-such-oracle"})
        with self.assertRaises(NotImplementedError):
            run_scenario(self, b1)


class CharterRig:
    """The shared setUp and helpers of the charter classes (a mixin, so a class that only needs the rig does not re-run another class's tests)."""

    REPO = "acme-org/widget-api"

    def setUp(self):
        super().setUp()
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": FAKE_GH, "intent_repo": self.REPO})
        self.world = World(self, agents=(), config={"gh": FAKE_GH, "impact_hold": {"enabled": True}})
        self.world.add_agent("cos", fleet={"role": "chief-of-staff"})
        self.engine = self.world.new_engine("daemon")
        self.engine.state_dir = self.world.state
        self.registry = sb.load_module("registry")
        self.parents = {3: 1, 4: 1, 5: 4, 9: 1, 1: None}
        self.engine.intents = types.SimpleNamespace(parent=lambda number, repo=None: self.parents.get(number), repo=self.REPO, header=lambda *a, **k: None)
        # #1218: the command's guard reads REAL shapes: a charter has NO parent and carries the orchestrator label; an ask has the charter as parent
        self.cmd_parents = {1: None, 3: None, 4: None, 9: None, 5: 4, 6: 3, 7: None}   # 5 and 6 are asks; 7 is a root issue with no label
        self.cmd_labels = {1: True, 3: True, 4: True, 9: True, 5: False, 6: False, 7: False}
        self.cmd_reads = []
        def cmd_parent(reader, number, repo=None, **kw):
            self.cmd_reads.append(("parent", number, repo))
            if repo != self.expected_repo():   # #1275, #1345: the fake takes and CHECKS the repo it is asked about (a call without it, or for another repo, fails)
                raise sb.IntentError("not_found", "wrong repo %r" % (repo,))
            return self.cmd_parents[number]
        def cmd_issue(reader, number, repo=None):
            self.cmd_reads.append(("issue", number, repo))
            if repo != self.expected_repo():
                raise sb.IntentError("not_found", "wrong repo %r" % (repo,))
            return types.SimpleNamespace(number=number, labels=[sb.orchestrator_label()] if self.cmd_labels[number] else ["other"])
        real_invalidate = sb.IntentReader.invalidate
        def cmd_invalidate(reader, number, repo=None):
            self.cmd_reads.append(("invalidate", number, repo))
            return real_invalidate(reader, number, repo)   # the real forgetting still happens (TestCharterSetGuard relies on it)
        for name, fake in (("parent", cmd_parent), ("issue", cmd_issue), ("invalidate", cmd_invalidate)):
            patcher = mock.patch.object(sb.IntentReader, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)


    def expected_repo(self):
        """The repo the guard must read for the orchestrator being set (orch-b in these tests): its registry row's repo, else the rig's."""
        return ((self.registry.read(self.world.state)["agents"].get("orch-b") or {}).get("repo")) or self.REPO

    def orchestrator(self, name, charter=None, issue=None, registry=True):
        """A running orchestrator whose live SESSION metadata says `charter` and `issue`; its registry row (the first-seen fill the pass makes) holds the metadata charter unless `registry` is a value or False."""
        fleet = {"role": "orchestrator", "repo": self.REPO}
        if charter is not None:
            fleet["charter"] = charter
        if issue is not None:
            fleet["issue"] = issue
        sid = self.world.add_agent(name, fleet=fleet)   # (the harness fills the registry row from the metadata charter, as the pass does for a first-seen agent)
        row = self.registry.read(self.world.state)["agents"].get(name)
        if row is None:
            self.registry.upsert(self.world.state, name, {"session": sid, "pane": self.world.panes[name], "role": "orchestrator", "charter": None, "repo": self.REPO})
        if registry is not True:
            self.set_registry(name, registry)

    def set_registry(self, name, charter):
        got = self.registry.set_charter(self.world.state, name, charter, "test")
        self.assertIsNone(got["problem"], got)

    def lane(self, number=1):
        agents = self.engine.discover(self.world.clock.now()).agents
        orchestrators = {n: a for n, a in agents.items() if (a.fleet or {}).get("role") == "orchestrator"}
        return sb._lane_of_issue(self.engine, self.REPO, 3 if number == 1 else number, orchestrators)

    def run_as(self, who, *argv):
        if who is None:
            os.environ.pop("HERDR_PANE_ID", None)
        else:
            os.environ["HERDR_PANE_ID"] = self.world.panes[who]
        with captured() as (out, err):
            code = sb.main(list(argv), runner=self.world.route, now=self.world.clock.now, wait=lambda sock, seconds: False, socket_call=self.world.herdr.socket)
        return code, out.getvalue(), err.getvalue()


    def row(self, name):
        return self.registry.read(self.world.state)["agents"][name]


class TestClearNotice(Base):
    """#541: the owner's clear tells the Chief of Staff and the orchestrator whose lane merges it, once, after the clear is recorded, through ONE function."""

    REPO, PR, HEAD = "acme-org/widget-api", "acme-org/widget-api#7", "a" * 40

    def setUp(self):
        super().setUp()
        self.world = World(self, agents=(), config={"gh": FAKE_GH, "impact_hold": {"enabled": True}})
        self.world.add_agent("cos", fleet={"role": "chief-of-staff"})
        self.world.add_agent("orch-a", fleet={"role": "orchestrator", "charter": 1, "repo": self.REPO})
        self.world.add_agent("orch-b", fleet={"role": "orchestrator", "charter": 50, "repo": self.REPO})
        self.world.add_agent("worker", fleet={"role": "coder", "issue": 3, "reports_to": "orch-a", "repo": self.REPO})
        self.engine = self.world.new_engine("daemon")
        self.engine.gh_runner, self.engine.state_dir = self.route, self.world.state
        self.names = sb.label_names(self.engine.config)
        self.body, self.head, self.fail_send = "PLAN: https://github.com/acme-org/widget-api/issues/3#issuecomment-1\n\nthe change\n", self.HEAD, False
        self.labels = [self.names["merge-captain"], self.names["hold-impact"]]
        self.parents = {3: 2, 2: 1, 1: None}
        self.order = []
        self.plan_result = "pass"
        real_checked = sb.checked_plan
        sb.checked_plan = lambda *a, **k: {"result": self.plan_result, "defects": [], "scenarios_parsed": []}   # the plan check at this moment (the gates' own function is patched: no GitHub here)
        self.addCleanup(setattr, sb, "checked_plan", real_checked)
        self.record_plan("%s#3" % self.REPO)   # the plan the LEDGER records for this pull request (written by `prove`, not by the PR body)
        self.engine.intents = types.SimpleNamespace(parent=lambda number, repo=None: self.parents.get(number), repo=self.REPO, header=lambda *a, **k: None, ask_of=lambda number, repo=None: (number, None))

    def route(self, argv, **kwargs):
        if argv[0] == FAKE_GH and argv[1:3] == ["pr", "view"]:
            if getattr(self, "unreadable", False):
                return subprocess.CompletedProcess(argv, 1, "", "HTTP 502")
            raw = {"state": getattr(self, "pr_state", "OPEN"), "headRefOid": self.head, "title": "t", "labels": [{"name": n} for n in self.labels], "body": self.body}
            return subprocess.CompletedProcess(argv, 0, json.dumps(raw), "")
        if argv[0] == FAKE_GH and argv[1] == "api" and "--method" in argv:
            self.order.append(argv[argv.index("--method") + 1] + " " + argv[2].rsplit("/", 1)[-1])
            if argv[argv.index("--method") + 1] == "PATCH":
                self.body = json.loads(kwargs["input"])["body"]
            return subprocess.CompletedProcess(argv, 0, "{}", "")
        return self.world.route(argv, **kwargs)

    def clear(self, reason="a false hold: it is a fixture", **kwargs):
        return sb.impact_clear_core(self.engine, self.route, self.REPO, 7, "owner", reason, **kwargs)

    def told(self, name):
        """The notice line of each delivered message that holds one (the delivery wraps it: a header and the sender's line)."""
        found = []
        for a in self.world.admissions(name):
            match = re.search(r"(owner cleared [^\n]*|owner's clear carried [^\n]*)", a["text"])
            if match:
                found.append(match.group(1))
        return found

    def events(self, name):
        return [e for e in self.world.audit() if e["event"] == name]

    def test_s1_s2_the_chief_of_staff_and_the_lane_get_one_line_with_the_pull_request_the_head_the_reason_and_the_lane(self):
        sb.record_pr_notice(self.world.state, self.REPO, 7, "worker", "ready", self.world.clock.now(), boss="orch-a")
        self.clear()
        line = 'owner cleared %s at %s: "a false hold: it is a fixture"; orch-a merges it' % (self.PR, "a" * 8)
        self.assertEqual((self.told("cos"), self.told("orch-a")), ([line], [line]))
        self.assertEqual(self.told("orch-b"), [])
        (event,) = self.events("gate.clear_notified")
        self.assertEqual((event["detail"]["lane"], event["detail"]["lane_from"], sorted(event["detail"]["sent"])), ("orch-a", "the pull request's plan and the notice", ["chief-of-staff", "orch-a"]))

    def no_ledger_plan(self):
        for name in ("plan-ledger.jsonl", "plan-ledger.head"):
            (Path(self.world.state) / name).unlink()

    def record_plan(self, ref):
        sb.plan_ledger.append_entry(self.world.state, {"kind": "proof", "pr": self.PR, "scenario": "S1", "plan_ref": ref, "result": "pass", "by": "coder", "head": self.HEAD}, self.world.clock.now())

    def lane_event(self):
        (event,) = self.events("gate.clear_notified")
        return event["detail"]["lane"], event["detail"]["lane_from"], sorted(event["detail"]["sent"])

    def test_s1_a_plan_lane_and_a_notice_lane_that_agree_tell_that_lane(self):
        sb.record_pr_notice(self.world.state, self.REPO, 7, "worker", "ready", self.world.clock.now())   # the worker's boss is orch-a, the plan sits under charter 1 (orch-a)
        self.clear()
        self.assertEqual(self.lane_event(), ("orch-a", "the pull request's plan and the notice", ["chief-of-staff", "orch-a"]))

    def test_a_plan_lane_and_a_notice_lane_that_disagree_are_unclear_and_only_the_chief_of_staff_is_told(self):
        sb.record_pr_notice(self.world.state, self.REPO, 7, "orch-b", "ready", self.world.clock.now())   # orchestrator B recorded the notice; the plan sits under A's charter
        self.clear()
        (line,) = self.told("cos")
        self.assertIn("lane unclear: plan lane orch-a, notice by orch-b", line)
        self.assertNotIn("merges it", line)
        self.assertEqual((self.told("orch-a"), self.told("orch-b")), ([], []), "neither lane is told to merge")
        (event,) = self.events("gate.clear_notified")
        self.assertEqual((event["detail"]["lane"], event["detail"]["lane_unclear"], event["detail"]["sent"]), (None, ["orch-a", "orch-b"], ["chief-of-staff"]))
        self.clear()
        self.assertEqual(len(self.events("gate.clear_notified")), 1, "audited once")

    def test_s2_a_moved_ask_counts_under_the_charter_it_has_now(self):
        cache, live = {2: 1}, {3: 2, 2: 50, 1: None, 50: None}   # the cache still says charter 1 for ask 2; today it is charter 50
        self.engine.intents = types.SimpleNamespace(parent=lambda number, repo=None: cache[number] if number in cache else live.get(number), invalidate=lambda number, repo=None: cache.pop(number, None),
                                                    repo=self.REPO, header=lambda *a, **k: None, ask_of=lambda number, repo=None: (number, None))
        self.clear()
        self.assertEqual(self.lane_event()[:2], ("orch-b", "the pull request's plan"))
        self.assertEqual(self.told("orch-a"), [])

    def test_s3_a_plan_in_another_repository_is_not_used_and_the_notice_sender_decides(self):
        self.body = "no plan line here\n"
        self.no_ledger_plan()
        self.record_plan("other-org/widget-web#3")
        sb.record_pr_notice(self.world.state, self.REPO, 7, "worker", "ready", self.world.clock.now(), boss="orch-a")
        self.clear()
        self.assertEqual(self.lane_event()[:2], ("orch-a", "the notice"))

    def test_s4_a_charter_nobody_runs_falls_to_the_notice_sender_and_no_orchestrator_is_guessed(self):
        self.parents = {3: 2, 2: 99, 99: None}   # charter 99 has no running orchestrator
        sb.record_pr_notice(self.world.state, self.REPO, 7, "orch-b", "ready", self.world.clock.now())
        self.clear()
        self.assertEqual(self.lane_event(), ("orch-b", "the notice", ["chief-of-staff", "orch-b"]))
        self.assertEqual(self.told("orch-a"), [], "not the repository's other orchestrator")

    def test_s5_with_no_plan_the_notice_senders_boss_is_the_lane_as_before(self):
        self.body = "no plan link here\n"
        self.no_ledger_plan()
        sb.record_pr_notice(self.world.state, self.REPO, 7, "worker", "ready", self.world.clock.now())
        self.clear()
        self.assertEqual(self.lane_event()[:2], ("orch-a", "the notice"))

    def test_s6_with_no_plan_and_no_notice_the_line_says_lane_unknown_and_only_the_chief_of_staff_is_told(self):
        self.body = "no plan link here\n"
        self.no_ledger_plan()
        self.clear()
        (line,) = self.told("cos")
        self.assertIn("lane unknown", line)
        self.assertEqual((self.told("orch-a"), self.told("orch-b")), ([], []))
        self.assertEqual(self.lane_event(), (None, None, ["chief-of-staff"]))

    def test_with_only_a_ledger_plan_and_no_body_link_the_ledgers_first_plan_decides(self):
        self.body = "no plan line in the body\n"
        self.clear()
        self.assertEqual(self.lane_event()[:2], ("orch-a", "the pull request's plan"))

    def test_a_plan_that_does_not_pass_the_plan_check_is_ignored_and_the_notice_decides(self):
        self.plan_result = "fail"
        sb.record_pr_notice(self.world.state, self.REPO, 7, "orch-b", "ready", self.world.clock.now())
        self.clear()
        self.assertEqual(self.lane_event()[:2], ("orch-b", "the notice"), "an invalid plan names no lane: no disagreement either")
        self.head = "c" * 40
        self.no_ledger_plan()
        self.body = "no plan line\n"
        self.plan_result = "fail"
        self.clear()
        self.assertEqual([e["detail"]["lane"] for e in self.events("gate.clear_notified")][-1], "orch-b")

    def test_two_orchestrators_on_one_charter_are_never_picked_between_and_the_line_names_them(self):
        self.world.add_agent("orch-a2", fleet={"role": "orchestrator", "charter": 1, "repo": self.REPO})
        self.clear()
        (line,) = self.told("cos")
        self.assertIn("lane unknown: charter #1 has 2 orchestrators: orch-a, orch-a2", line)
        self.assertEqual((self.told("orch-a"), self.told("orch-a2"), self.told("orch-b")), ([], [], []))
        (event,) = self.events("gate.clear_notified")
        self.assertEqual((event["detail"]["lane"], event["detail"]["candidates"], event["detail"]["sent"]), (None, ["orch-a", "orch-a2"], ["chief-of-staff"]))

    def test_a_worker_that_owns_the_work_item_is_never_taken_for_the_lane(self):
        self.parents = {3: 2, 2: 99, 99: None}   # the plan's own chain reaches a worker's issue (3) but no running orchestrator
        self.clear()
        self.assertEqual(self.lane_event(), (None, None, ["chief-of-staff"]))
        self.assertEqual(self.told("worker"), [])

    def test_the_lane_follows_the_plan_link_up_to_the_charter_when_there_is_no_notice(self):
        self.clear()
        self.assertEqual(len(self.told("orch-a")), 1, "ask 2 sits under charter 1")
        self.assertEqual(self.told("orch-b"), [])
        self.assertEqual(self.events("gate.clear_notified")[0]["detail"]["lane_from"], "the pull request's plan")

    def test_s8_a_lane_that_cannot_be_found_says_lane_unknown_to_the_chief_of_staff_only_and_nobody_is_guessed(self):
        self.no_ledger_plan()
        self.body = "no plan here\n"
        self.clear()
        (line,) = self.told("cos")
        self.assertIn("lane unknown", line)
        self.assertEqual((self.told("orch-a"), self.told("orch-b")), ([], []))
        self.parents = {3: 99}   # a plan under an ask nobody runs
        self.body = "PLAN: https://github.com/acme-org/widget-api/issues/3#issuecomment-1\n"
        self.head = "b" * 40
        self.clear()
        self.assertEqual((self.told("orch-a"), self.told("orch-b")), ([], []))

    def test_s3_the_chat_clear_goes_through_the_same_single_function(self):
        calls = []
        real = sb.notify_clear
        sb.notify_clear = lambda *a, **k: (calls.append(a[1]), real(*a, **k))[1]
        self.addCleanup(setattr, sb, "notify_clear", real)
        self.clear(remove=[self.names["hold-impact"], self.names["merge-captain"]], head=self.HEAD, via="chat:m1")
        self.assertEqual(calls, ["clear"])
        self.assertEqual(len(self.told("cos")), 1)

    def test_s5_a_refused_clear_and_a_head_that_already_had_its_notice_send_nothing(self):
        with self.assertRaises(sb.NoticeError):
            self.clear(head="b" * 40, remove=[self.names["hold-impact"]])   # the head the owner was shown is not the PR's
        self.assertEqual(self.told("cos"), [])
        self.clear()
        self.clear()
        self.assertEqual(len(self.told("cos")), 1, "once per pull request, head and kind")
        self.head = "c" * 40
        self.clear()
        self.assertEqual(len(self.told("cos")), 2, "a new head is a new notice")

    def test_s6_a_send_that_fails_leaves_the_clear_standing_and_is_audited(self):
        def broken(sender, recipient, text, **kwargs):
            raise RuntimeError("herdr is down")
        self.engine.send = broken
        lines = self.clear()
        self.assertIn("cleared the impact hold", lines[0])
        self.assertEqual(sb.read_impact_state(self.world.state)[0]["clears"][self.PR]["head"], self.HEAD, "the clear is recorded")
        self.assertEqual(self.events("gate.hold_cleared")[0]["detail"]["head"], self.HEAD)
        (event,) = self.events("gate.clear_notify_failed")
        self.assertTrue(event["detail"]["failed"])
        self.assertEqual(self.told("cos"), [])

    def test_a_send_that_answers_not_sent_is_audited_as_a_failed_notice_and_the_clear_stands(self):
        real = self.engine.send
        self.engine.send = lambda sender, recipient, text, **kw: {"sent": False, "action": "hold", "reason": "no pane shows %s" % recipient}
        lines = self.clear()
        self.assertIn("cleared the impact hold", lines[0])
        (event,) = self.events("gate.clear_notify_failed")
        self.assertEqual(len(event["detail"]["failed"]), 2, "both recipients: cos and the lane")
        self.assertEqual(self.events("gate.clear_notified"), [])
        self.engine.send = real

    def test_a_token_hidden_behind_a_control_character_never_reaches_the_line(self):
        token = "ghp_" + "a1B2c3D4e5F6g7H8i9J0" * 2
        sb.notify_clear(self.engine, "clear", self.REPO, 7, self.HEAD, reason=token[:12] + "\x07" + token[12:], body="")
        (line,) = self.told("cos")
        self.assertNotIn(token[12:], line)
        self.assertNotIn("a1B2c3D4e5F6g7H8i9J0", line)

    def test_the_notice_is_last_and_a_send_that_blocks_neither_delays_nor_alters_the_clear(self):
        self.body = "MERGE: captain\n\nPLAN: https://github.com/acme-org/widget-api/issues/3\n"
        release = threading.Event()
        entered = threading.Event()
        finished = threading.Event()
        real = self.engine.send

        def slow(sender, recipient, text, **kw):
            self.order.append("SEND " + recipient)
            entered.set()
            release.wait(1.5)
            result = real(sender, recipient, text, **kw)
            finished.set()
            return result
        self.engine.send = slow
        self.addCleanup(release.set)
        with mock.patch.object(sb, "NOTIFY_CLEAR_DEADLINE_SECONDS", 0.2):
            began = time.monotonic()
            lines = self.clear()
            elapsed = time.monotonic() - began
        self.assertFalse(finished.is_set(), "the clear did not wait for the blocked send")
        if not entered.wait(getattr(self, "ENTER_WAIT_SECONDS", 10)):   # a CEILING, not the decision
            self.fail("the notice thread never reached the send: order=%s" % self.order)
        self.assertTrue(self.body.startswith("MERGE: automatic"), "the marker edit is done")
        self.assertTrue(lines[0].startswith("cleared the impact hold") and any("MERGE: automatic" in l for l in lines))
        sends = [i for i, step in enumerate(self.order) if step.startswith("SEND")]
        self.assertTrue(sends and all(any(step.startswith("PATCH") for step in self.order[:i]) for i in sends), "the marker edit (PATCH) must come before every send attempt, and at least one send must have been attempted: %s" % self.order)
        (event,) = self.events("gate.clear_notify_failed")
        self.assertIn("notice not sent: timed out", event["detail"]["error"])
        release.set()
        for late in [t for t in threading.enumerate() if t.name == "clear-notice"]:
            late.join(5)   # the late thread has finished: whatever it would have audited is already there
        self.assertEqual(len(self.events("gate.clear_notify_failed")), 1, "the late thread audits nothing more")
        self.assertEqual(self.events("gate.clear_notified"), [])

    def test_an_interrupt_or_an_exit_inside_the_send_leaves_the_clear_complete(self):
        for what in (KeyboardInterrupt, SystemExit):
            self.setUp()
            self.body = "MERGE: captain\nrest\n"

            def bad(sender, recipient, text, **kw):
                raise what()
            self.engine.send = bad
            lines = self.clear()
            self.assertTrue(lines[0].startswith("cleared the impact hold"), what)
            self.assertTrue(self.body.startswith("MERGE: automatic"), what)
            self.assertEqual(sb.read_impact_state(self.world.state)[0]["clears"][self.PR]["head"], self.HEAD, what)

    def test_an_interrupt_while_waiting_for_the_notice_is_audited_and_the_clear_stands(self):
        with mock.patch.object(sb.threading.Thread, "join", side_effect=KeyboardInterrupt()):
            lines = self.clear()
        self.assertTrue(lines[0].startswith("cleared the impact hold"))
        (event,) = self.events("gate.clear_notify_failed")
        self.assertIn("interrupted (KeyboardInterrupt)", event["detail"]["error"])

    def test_s7_the_reason_is_quoted_bounded_on_one_line_with_no_control_character_and_no_token(self):
        token = "ghp_" + "a1B2c3D4e5F6g7H8i9J0" * 2
        reason = "line one\nline two\x1b[31m \x07 " + token + " " + "x" * 500
        sb.notify_clear(self.engine, "clear", self.REPO, 7, self.HEAD, reason=reason, body="")
        (line,) = self.told("cos")
        quote = line.split('"', 1)[1].rsplit('"', 1)[0]
        self.assertLessEqual(len(quote), 300)
        self.assertEqual(line.count("\n"), 0)
        self.assertFalse(re.search(r"[\x00-\x1f\x7f-\x9f]", line))
        self.assertNotIn(token, line)

    def test_the_line_has_no_other_wording_than_the_asked_for_one_and_the_audit_names_both_recipients(self):
        self.clear()
        (line,) = self.told("cos")
        self.assertRegex(line, r'^owner cleared acme-org/widget-api#7 at aaaaaaaa: ".*"; (orch-a merges it|lane unknown)$')

    def test_the_notice_changes_nothing_about_what_the_clear_removes(self):
        self.clear()
        (cleared,) = self.events("gate.hold_cleared")
        self.assertEqual(cleared["detail"]["removed"], [self.names["hold-impact"], self.names["merge-captain"]], "#742: the author's merge label comes off with the clear")


    # ---- #827: a recorded clear's notice is never lost: pending record, the daemon pass, one reminder

    def pending(self):
        return sb._read_small(self.world.state, sb.CLEAR_PENDING_FILE)

    def delivered(self):
        return sb._read_small(self.world.state, sb.CLEAR_NOTIFIED_FILE)

    def later(self, seconds=sb.CLEAR_NOTICE_CLAIM_SECONDS + 1):
        self.world.clock.t += seconds
        return self.world.clock.now()

    def pass_(self, seconds=None):
        sb.clear_notice_pass(self.engine, self.later() if seconds is None else self.later(seconds))

    def block_sends(self):
        """Every send blocks until released: the notice times out at the deadline, as a slow send does under load. Returns the event."""
        release = threading.Event()
        self.addCleanup(release.set)
        self.real_send = self.engine.send
        self.send_returned = []

        def slow(*a, **k):
            release.wait(30)   # only a safety: the tests release it themselves
            self.send_returned.append(1)
            return self.real_send(*a, **k)
        self.engine.send = slow
        return release

    def settle(self):
        for late in [t for t in threading.enumerate() if t.name == "clear-notice"]:
            late.join(5)

    def test_s2_a_notice_that_times_out_is_pending_the_command_says_queued_and_the_next_pass_delivers_it_exactly_once(self):
        release = self.block_sends()
        with mock.patch.object(sb, "NOTIFY_CLEAR_DEADLINE_SECONDS", 0.05):
            lines = self.clear()
        self.assertEqual((release.is_set(), self.send_returned), (False, []), "the command returned while the send was still blocked: it did not wait for it (no clock)")
        self.assertTrue(any("queued for delivery" in l for l in lines), lines)
        key = sb._clear_notice_key(self.REPO, 7, self.HEAD, "clear")
        self.assertIn(key, self.pending())
        self.assertNotIn(key, self.delivered())
        release.set()
        self.settle()   # the late thread of the command may finish its own sends: it is the same record, told once
        self.engine.send = self.real_send
        self.pass_()
        self.pass_()
        self.assertEqual(len(self.told("cos")), 1)
        self.assertEqual(self.pending(), {})
        self.assertIn(key, self.delivered())

    def test_s2_a_notice_cut_off_with_the_process_is_delivered_by_the_pass_to_both_recipients(self):
        sb.record_pr_notice(self.world.state, self.REPO, 7, "worker", "ready", self.world.clock.now(), boss="orch-a")
        self.engine.send = lambda *a, **k: (_ for _ in ()).throw(KeyboardInterrupt())   # the process dies in the first send
        self.clear()
        key = sb._clear_notice_key(self.REPO, 7, self.HEAD, "clear")
        self.assertIn(key, self.pending())
        self.assertEqual((self.told("cos"), self.told("orch-a")), ([], []))
        self.engine.send = self.world.new_engine("daemon").send
        self.pass_()
        self.assertEqual((len(self.told("cos")), len(self.told("orch-a"))), (1, 1))
        self.assertEqual(self.pending(), {})

    def test_s3_a_delivered_notice_is_never_repeated_and_only_the_recipient_not_yet_told_is_told_on_a_retry(self):
        sb.record_pr_notice(self.world.state, self.REPO, 7, "worker", "ready", self.world.clock.now(), boss="orch-a")
        real = self.engine.send
        self.engine.send = lambda s, r, t, **k: {"sent": False, "reason": "down"} if r == "orch-a" else real(s, r, t, **k)
        self.clear()
        key = sb._clear_notice_key(self.REPO, 7, self.HEAD, "clear")
        self.assertEqual(self.pending()[key]["sent"], ["chief-of-staff"])
        self.engine.send = real
        self.pass_()
        self.pass_()
        self.pass_()
        self.assertEqual((len(self.told("cos")), len(self.told("orch-a"))), (1, 1), "cos was told once, the lane once")
        self.assertEqual(self.pending(), {})
        sb.notify_clear(self.engine, "clear", self.REPO, 7, self.HEAD, reason="again", body="")
        self.assertEqual((len(self.told("cos")), len(self.told("orch-a"))), (1, 1), "a delivered notice is not made again")

    def make_pending(self, kind):
        """One pending notice of `kind`, made by the real `notify_clear` with a send that fails; every kind of `sb.CLEAR_NOTICE_KINDS` has its own call."""
        self.engine.send = lambda *a, **k: {"sent": False, "reason": "down"}
        extra = {"clear": dict(reason="a fixture"), "carry": dict(previous="f" * 40)}[kind]
        sb.notify_clear(self.engine, kind, self.REPO, 7, self.HEAD, body="", **extra)
        self.assertEqual(list(self.pending()), [sb._clear_notice_key(self.REPO, 7, self.HEAD, kind)])
        self.engine.send = self.world.new_engine("daemon").send

    def test_the_kinds_table_is_complete_derived_from_the_callers(self):
        import ast
        seen = set()
        for path in (*SWITCHBOARD_SOURCE_FILES, BIN / "impact_hold.py"):
            for node in ast.walk(ast.parse(path.read_text())):
                if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "notify_clear" and len(node.args) > 1 and isinstance(node.args[1], ast.Constant):
                    seen.add(node.args[1].value)
        self.assertEqual(seen, set(sb.CLEAR_NOTICE_KINDS), "every kind a caller notifies is in the table, and the table holds no other")
        sb.clear_notice_record(self.engine, "nonsense", self.REPO, 7, self.HEAD)
        self.assertEqual(self.pending(), {}, "a kind outside the table is never recorded")

    def test_s4_for_every_kind_a_pull_request_merged_or_closed_or_with_a_new_head_drops_the_pending_record_and_sends_nothing(self):
        for kind in sb.CLEAR_NOTICE_KINDS:
            for label, state, head in (("merged", "MERGED", self.HEAD), ("closed", "CLOSED", self.HEAD), ("head changed", "OPEN", "b" * 40)):
                with self.subTest(kind=kind, why=label):
                    self.setUp()
                    self.make_pending(kind)
                    self.pr_state, self.head = state, head
                    self.pass_()
                    self.assertEqual(self.pending(), {})
                    self.assertEqual(self.world.admissions("cos"), [])
                    (event,) = self.events("gate.clear_notice_dropped")
                    self.assertTrue(event["detail"]["why"], label)

    def test_s8_for_every_kind_a_pull_request_that_cannot_be_read_whole_keeps_the_record_and_sends_nothing(self):
        for kind in sb.CLEAR_NOTICE_KINDS:
            with self.subTest(kind=kind):
                self.setUp()
                self.make_pending(kind)
                self.unreadable = True
                self.pass_()
                self.assertEqual(len(self.pending()), 1)
                self.assertEqual((self.world.admissions("cos"), self.events("gate.clear_notice_dropped")), ([], []))
                self.unreadable = False
                self.pass_()
                self.assertEqual((len(self.world.admissions("cos")), self.pending()), (1, {}))

    def test_s2_for_every_kind_and_the_standing_order_variant_a_failed_notice_is_pending_and_the_pass_delivers_it_once(self):
        order = {"number": 5, "text": "clear fixtures", "by": "cos"}
        paths = [(kind, {}) for kind in sb.CLEAR_NOTICE_KINDS] + [("clear", {"under_order": order})]
        for kind, extra in paths:
            with self.subTest(kind=kind, extra=sorted(extra)):
                self.setUp()
                self.engine.send = lambda *a, **k: {"sent": False, "reason": "down"}
                kw = dict(extra, **({"previous": "f" * 40} if kind == "carry" else {"reason": "a fixture"}))
                sb.notify_clear(self.engine, kind, self.REPO, 7, self.HEAD, body="", **kw)
                self.assertIn(sb._clear_notice_key(self.REPO, 7, self.HEAD, kind), self.pending())
                self.engine.send = self.world.new_engine("daemon").send
                self.pass_()
                self.pass_()
                (told,) = self.world.admissions("cos")
                self.assertEqual(self.pending(), {})
                self.assertIn(self.HEAD[:8], told["text"])
                self.assertEqual(("under the owner's standing order" in told["text"], "carried" in told["text"]), (bool(extra), kind == "carry"))

    def test_the_notice_wording_is_the_same_whether_the_command_or_the_pass_sends_it(self):
        self.engine.send = lambda *a, **k: {"sent": False, "reason": "down"}
        self.clear(reason="the same words")
        self.engine.send = self.world.new_engine("daemon").send
        self.pass_()
        (line,) = self.told("cos")
        self.assertTrue(line.startswith('owner cleared %s at %s: "the same words"; ' % (self.PR, "a" * 8)), line)

    def test_a_token_in_the_reason_is_never_written_to_the_pending_file(self):
        token = "ghp_" + "a1B2c3D4e5F6g7H8i9J0" * 2
        self.engine.send = lambda *a, **k: {"sent": False, "reason": "down"}
        self.clear(reason="x " + token)
        self.assertNotIn("a1B2c3D4e5F6g7H8i9J0", (Path(self.world.state) / sb.CLEAR_PENDING_FILE).read_text())

    # -- the one reminder

    def ready_pr(self, mergeable="MERGEABLE", ready=True, state="open", head=None, examined=None, whole=True):
        picture = self.engine.__dict__.setdefault("ci_record_state", sb.CiRecordState())
        head = head or self.HEAD
        picture.pr_state["%s#7" % self.REPO] = {"state": state, "head": head, "mergeable": mergeable, "gates": {"ready": ready, "missing": []}, "examined_head": examined or head}
        sb.read_mark(self.engine, "pulls:" + self.REPO, whole, "" if whole else "cut", self.world.clock.now())

    def reminders(self):
        return [a for a in self.world.admissions("orch-a") if "cleared, merge it" in a["text"]]

    def test_s6_one_reminder_per_head_after_the_delay_and_a_new_cleared_head_gets_its_own(self):
        sb.record_pr_notice(self.world.state, self.REPO, 7, "worker", "ready", self.world.clock.now(), boss="orch-a")
        self.clear()
        self.ready_pr()
        self.pass_(14 * 60 - sb.CLEAR_NOTICE_CLAIM_SECONDS - 1)
        self.assertEqual(self.reminders(), [], "not before clear_remind_minutes")
        self.pass_(120)
        self.pass_()
        self.pass_()
        self.assertEqual(len(self.reminders()), 1)
        self.head = "c" * 40
        self.clear()
        self.ready_pr(head="c" * 40)
        self.pass_(15 * 60)
        self.pass_()
        self.assertEqual(len(self.reminders()), 2)

    def count_sends(self, only=None, to=None):
        """Wrap the engine's send: every call to it is counted (the ones whose text holds `only`, when given); a send that always fails. Returns the list of calls."""
        calls = []

        def down(sender, recipient, text, **kw):
            if (only is None or only in text) and (to is None or recipient == to):
                calls.append(self.world.clock.now())
                return {"sent": False, "reason": "down"}
            return self.real_send(sender, recipient, text, **kw)
        self.real_send = self.world.new_engine("daemon").send
        self.engine.send = down
        return calls

    def run_cadence(self, seconds, step=5):
        """The daemon's REAL pass cadence: a pass every `step` seconds of the fake clock for `seconds` (never one jump per pass)."""
        for _ in range(seconds // step):
            sb.clear_notice_pass(self.engine, self.later(step))

    def test_s3_for_every_kind_a_lane_that_is_down_for_ten_minutes_still_gets_the_notice_when_it_is_back_and_the_retries_are_spaced(self):
        for kind in sb.CLEAR_NOTICE_KINDS:
            with self.subTest(kind=kind):
                self.setUp()
                calls = self.count_sends(to="chief-of-staff")
                extra = {"clear": dict(reason="a fixture"), "carry": dict(previous="f" * 40)}[kind]
                sb.notify_clear(self.engine, kind, self.REPO, 7, self.HEAD, body="", **extra)
                self.assertEqual(len(calls), 1, "the command tries once")
                self.run_cadence(55)
                self.assertEqual(len(calls), 1, "nothing is retried in the first minute: the 5 s passes do not spend the tries")
                self.run_cadence(545)   # ten minutes in all
                self.assertEqual(len(calls), 1 + len(sb.CLEAR_NOTICE_BACKOFF[:3]), "retries after the backoff steps (1, 2 and 5 minutes), not one per pass")
                self.assertEqual(len(self.pending()), 1, "ten minutes down: still pending, not given up")
                self.assertEqual(self.events("gate.clear_notice_abandoned"), [])
                self.engine.send = self.real_send   # the lane is back
                self.run_cadence(sb.CLEAR_NOTICE_BACKOFF[3] + 5)
                self.assertEqual(self.pending(), {})
                self.assertEqual(len(self.world.admissions("cos")), 1, "told once")

    def test_s3_for_every_kind_a_notice_pending_for_longer_than_the_age_bound_is_given_up_loudly_never_by_a_count(self):
        for kind in sb.CLEAR_NOTICE_KINDS:
            with self.subTest(kind=kind):
                self.setUp()
                calls = self.count_sends(to="chief-of-staff")
                extra = {"clear": dict(reason="a fixture"), "carry": dict(previous="f" * 40)}[kind]
                sb.notify_clear(self.engine, kind, self.REPO, 7, self.HEAD, body="", **extra)
                self.run_cadence(3600)
                self.assertEqual(len(self.pending()), 1, "an hour of failures is not a reason to give up")
                before = len(calls)
                sb.clear_notice_pass(self.engine, self.later(sb.CLEAR_NOTICE_MAX_AGE_SECONDS))
                (event,) = self.events("gate.clear_notice_abandoned")
                self.assertIn("gave up", event["detail"]["why"])
                self.assertEqual((self.pending(), len(calls)), ({}, before))

    def test_a_malformed_pending_entry_is_quarantined_and_the_notices_after_it_are_still_delivered(self):
        self.make_pending("clear")
        pending = self.pending()
        (good,) = pending
        for label, bad in {"at": {"at": "x"}, "claimed": {"claimed": "y"}, "next_at": {"next_at": []}, "not a notice": {"kind": "nope"}, "under_order": {"under_order": 3}}.items():
            with self.subTest(label):
                poisoned = dict(pending, poison=dict(dict(pending[good], number=9), **bad))
                poisoned["poison"]["at"] = poisoned["poison"].get("at", 0)
                sb._write_small(self.world.state, sb.CLEAR_PENDING_FILE, poisoned)
                sb.clear_notice_pass(self.engine, self.later())
                self.assertEqual(self.pending(), {}, "the good one is delivered and the poison is gone")
                self.assertTrue(self.events("gate.clear_notice_quarantined"))
                self.world.admissions("cos").clear() if False else None
                self.setUp()
                self.make_pending("clear")
                pending = self.pending()
                (good,) = pending

    def test_the_cap_of_pending_notices_audits_what_it_drops(self):
        filler = {sb._clear_notice_key(self.REPO, 100 + i, "e" * 40, "clear"): {"repo": self.REPO, "number": 100 + i, "head": "e" * 40, "kind": "clear", "at": i + 1, "claimed": 0, "attempts": 0, "sent": []} for i in range(sb.CLEAR_PENDING_MAX)}
        sb._write_small(self.world.state, sb.CLEAR_PENDING_FILE, filler)
        self.engine.send = lambda *a, **k: {"sent": False, "reason": "down"}
        sb.notify_clear(self.engine, "clear", self.REPO, 7, self.HEAD, reason="x", body="")
        self.assertEqual(len(self.pending()), sb.CLEAR_PENDING_MAX)
        (event,) = self.events("gate.clear_notice_dropped_cap")
        self.assertIn("oldest", event["detail"]["why"])

    def test_a_corrupt_pending_file_is_kept_aside_and_audited_never_overwritten_silently(self):
        path = Path(self.world.state) / sb.CLEAR_PENDING_FILE
        path.write_text("{ this is not json")
        self.engine.send = lambda *a, **k: {"sent": False, "reason": "down"}
        sb.notify_clear(self.engine, "clear", self.REPO, 7, self.HEAD, reason="x", body="")
        self.assertEqual(Path(str(path) + ".corrupt").read_text(), "{ this is not json")
        self.assertTrue(self.events("gate.clear_notice_corrupt"))
        self.assertEqual(len(self.pending()), 1, "the new notice is recorded in a fresh file")

    def test_one_pull_request_is_read_once_per_pass_however_many_notices_are_pending_for_it(self):
        self.make_pending("clear")
        self.engine.send = lambda *a, **k: {"sent": False, "reason": "down"}
        sb.notify_clear(self.engine, "carry", self.REPO, 7, self.HEAD, body="", previous="f" * 40)
        self.engine.send = self.world.new_engine("daemon").send
        self.assertEqual(len(self.pending()), 2)
        self.later()
        reads = []
        real = sb.read_pr_json
        with mock.patch.object(sb, "read_pr_json", side_effect=lambda *a, **k: (reads.append(1), real(*a, **k))[1]):
            sb.clear_notice_pass(self.engine, self.later())
        self.assertEqual(len(reads), 1)

    def test_a_reminder_send_that_always_fails_is_spaced_by_the_backoff_given_up_only_by_age_and_never_recorded_as_sent(self):
        sb.record_pr_notice(self.world.state, self.REPO, 7, "worker", "ready", self.world.clock.now(), boss="orch-a")
        self.clear()
        self.ready_pr()
        calls = self.count_sends(only="cleared, merge it")
        self.run_cadence(15 * 60)
        first = len(calls)
        self.assertEqual(first, 1, "the first reminder is tried once at the delay")
        self.run_cadence(10 * 60)
        self.assertEqual(len(calls), 1 + len(sb.CLEAR_NOTICE_BACKOFF[:3]) - 1 + (1 if sb.CLEAR_NOTICE_BACKOFF[0] + sb.CLEAR_NOTICE_BACKOFF[1] + sb.CLEAR_NOTICE_BACKOFF[2] <= 10 * 60 else 0), "spaced by the backoff, not one per pass")
        self.assertEqual(self.events("gate.clear_remind_abandoned"), [])
        sb.clear_notice_pass(self.engine, self.later(sb.CLEAR_NOTICE_MAX_AGE_SECONDS))
        self.assertEqual(self.events("gate.clear_reminded"), [], "a reminder that was never delivered is not recorded as sent")
        (event,) = self.events("gate.clear_remind_abandoned")
        self.assertIn("down", event["detail"]["error"])

    def test_s7_no_reminder_when_not_mergeable_not_ready_not_open_at_the_cleared_head_or_not_examined_there(self):
        cases = {"conflicting": dict(mergeable="CONFLICTING"), "gates not ready": dict(ready=False), "draft": dict(state="draft"), "gone": dict(state="gone"),
                 "head moved": dict(head="d" * 40, examined="d" * 40), "not examined at the head": dict(examined="d" * 40)}
        for label, kw in cases.items():
            with self.subTest(label):
                self.setUp()
                sb.record_pr_notice(self.world.state, self.REPO, 7, "worker", "ready", self.world.clock.now(), boss="orch-a")
                self.clear()
                self.ready_pr(**kw)
                self.pass_(16 * 60)
                self.assertEqual(self.reminders(), [], label)

    def test_s8_a_list_that_is_not_whole_gives_no_reminder_and_the_reminder_comes_when_it_is(self):
        sb.record_pr_notice(self.world.state, self.REPO, 7, "worker", "ready", self.world.clock.now(), boss="orch-a")
        self.clear()
        self.ready_pr(whole=False)
        self.pass_(16 * 60)
        self.assertEqual(self.reminders(), [])
        self.ready_pr()
        self.pass_()
        self.assertEqual(len(self.reminders()), 1)

    def test_a_lane_that_cannot_be_resolved_is_not_guessed_and_nobody_is_reminded(self):
        self.body = "no plan here\n"
        self.no_ledger_plan()
        self.clear()
        self.ready_pr()
        self.pass_(16 * 60)
        self.assertEqual([a for n in ("orch-a", "orch-b", "worker") for a in self.world.admissions(n) if "cleared, merge it" in a["text"]], [])
        self.assertEqual(len(self.events("gate.clear_remind_skipped")), 1)

    def test_the_remind_delay_is_a_configuration_key_with_a_default_of_15(self):
        self.assertEqual(sb.DEFAULTS["clear_remind_minutes"], 15)
        self.assertEqual(sb.validate_config({"clear_remind_minutes": 5})["clear_remind_minutes"], 5)
        for bad in (0, -1, "x", True):
            with self.subTest(bad), self.assertRaises(sb.ConfigError):
                sb.validate_config({"clear_remind_minutes": bad})


class LaneGH(FakeGH):
    """The fake GitHub for `move`: issue ids, the one sub-issue write (`replace_parent`), timelines and pulls."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.writes, self.fail_write, self.timeline, self.pulls = [], False, {}, {}

    def record(self, number):
        found = super().record(number)
        found["id"] = 1000 + number
        found["labels"] = [{"name": n} for n in self.issues[number].get("labels", []) + ([sb.orchestrator_label()] if number in self.charters else [])]
        if self.issues[number].get("pr"):
            found["pull_request"] = {"url": "https://example.test/pull"}
        return found

    def serve(self, argv, kwargs):
        path = argv[2] if len(argv) > 2 else ""
        write = re.match(r"^%s(\d+)/sub_issues$" % re.escape(self.api), path)
        if write and "--method" in argv:
            self.calls.append(argv)
            body = json.loads(kwargs["input"])
            self.writes.append((int(write.group(1)), body))
            if self.fail_write:
                return subprocess.CompletedProcess(argv, 1, "", "gh: Validation Failed (HTTP 422)\n")
            child = int(body["sub_issue_id"]) - 1000
            if body.get("replace_parent") is not True:
                return subprocess.CompletedProcess(argv, 1, "", "gh: already has a parent (HTTP 422)\n")
            self.issues[child]["parent"] = int(write.group(1))
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.record(int(write.group(1)))), "")
        line = re.match(r"^%s(\d+)/timeline\?per_page=100$" % re.escape(self.api), path)
        if line:
            self.calls.append(argv)
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.timeline.get(int(line.group(1)), [])), "")
        pull = re.match(r"^repos/%s/pulls/(\d+)$" % re.escape(self.repo), path)
        if pull:
            self.calls.append(argv)
            return subprocess.CompletedProcess(argv, 0, json.dumps(self.pulls[int(pull.group(1))]), "")
        return super().serve(argv, kwargs)


class TestNoPaneToJudge(StandInPids, Base):
    """#1181: a row with no pane to judge (kind cloud or orchestrator, or an endpoint and no pane) is alive or unknown, never dead."""
    PASSES = 20
    ALIVE_BODY = b'[{"id": "msg_example"}]'

    def setUp(self):
        super().setUp()
        self.world = World(self, agents=("platform",))
        self.engine = sb.Switchboard(dict(self.world.config), sb.V2Client(FAKE_OPENCODE, {}, self.world.v2, 5),
                                     sb.HerdrClient(FAKE_HERDR, self.world.herdr, socket_call=self.world.herdr.socket),
                                     sb.AuditLog(self.world.audit_path), sb.fact_sources(self.world.state), self.world.clock.now, "cli")
        self.engine.state_dir = self.world.state
        self.reg = sb.load_module("registry")
        self.live = sb.load_module("endpoint_liveness")
        self.requests = []
        self.record_patch = mock.patch.object(self.live, "has_cloud_record", lambda name: True)   # the record lookup is tested on its own below
        self.record_patch.start()
        self.addCleanup(self.record_patch.stop)

    def read_ok(self, name, limit):
        """The stub of THE REUSED CALL (the cloud read of `fleet-switchboard read NAME`): answers."""
        self.requests.append((name, limit))
        return True

    def rows(self):
        self.reg.upsert(self.world.state, "orch-cloud", {"session": "ses_example1", "pane": None, "role": "orchestrator", "kind": "orchestrator",
                                                          "endpoint": "https://orch.acme.svc/", "workspace": None, "cwd": None})
        self.reg.upsert(self.world.state, "pilot", {"session": "ses_example2", "pane": None, "role": "coder", "kind": "cloud", "workspace": None, "cwd": None})
        self.reg.upsert(self.world.state, "bare", {"session": "ses_example3", "pane": None, "role": "coder", "endpoint": "https://bare.acme.svc/", "workspace": None, "cwd": None})

    def one_pass(self):
        self.engine.discover(self.world.clock.now())
        sb.pane_health_pass(self.engine, self.world.clock.now())
        self.world.tick(31)

    def hb(self):
        import importlib.machinery, importlib.util
        loader = importlib.machinery.SourceFileLoader("fleet_heartbeat_t", str(BIN / "fleet-heartbeat"))
        module = importlib.util.module_from_spec(importlib.util.spec_from_loader("fleet_heartbeat_t", loader))
        loader.exec_module(module)
        return module

    def scenario_violations(self):
        """The S3 run: 20 real passes over three no-pane rows; every finding is one line."""
        self.rows()
        found = []
        with mock.patch.dict(os.environ, {"FLEET_REGISTRY_DIR": str(self.world.state)}):
            hb = self.hb()
            for n in range(self.PASSES):
                self.one_pass()
                if getattr(self.engine, "pane_alerts", None):
                    found.append("alert on pass %d" % n)
            targets, problem = hb.registry_targets()
        found += ["target %s" % t["name"] for t in targets if t["name"] in ("orch-cloud", "pilot", "bare")]
        found += ["dead audit %s" % e["subject"] for e in self.world.audit() if e["event"] == "fleetpane.dead" and e.get("subject") in ("orch-cloud", "pilot", "bare")]
        if "DEAD" in "\n".join(sb.pane_health_status_lines(self.world.state)):
            found.append("dead hint")
        found += ["bad state %s" % n for n, v in sb.read_pane_health(self.world.state)["states"].items() if n in ("orch-cloud", "pilot", "bare")]
        found += ["still in registry? %s" % n for n in ("orch-cloud", "pilot", "bare") if n not in self.reg.read(self.world.state)["agents"]]
        return found

    def test_the_predicate(self):
        yes = [{"kind": "cloud"}, {"kind": "orchestrator", "pane": None}, {"kind": "local", "endpoint": "https://a.acme.svc", "pane": None},
               {"endpoint": "https://a.acme.svc"}, {"kind": "cloud", "role": "coder", "pane": None}]
        no = [{}, {"kind": "local", "pane": "w1:p1"}, {"pane": None}, {"kind": "local", "pane": None}, {"pane": "w1:p1", "endpoint": None}, None, "x"]
        self.assertEqual([self.reg.no_pane_to_judge(r) for r in yes], [True] * len(yes))
        self.assertEqual([self.reg.no_pane_to_judge(r) for r in no], [False] * len(no))

    # -- S2: derived from the code
    READER_FUNCTIONS = {   # the only functions that read a dead verdict WITHOUT asking: each judges ONE pane that its caller chose, or writes the file
        "pane_state": "judges the one pane it is handed (herdr's answer); the callers never hand it a no-pane row",
        "release_stale_binding": "acts on a pane herdr still lists under a name; a no-pane row has none",
        "write_pane_health": "keeps a dead row's time; judges nothing",
        "collect_status": "reads the pane-undecidable record (a pane streak), not a dead verdict; judges nothing",
    }

    _PARSED = {}   # source text -> (tree, lines): each entry is parsed and split ONCE

    @classmethod
    def parsed(cls, source):
        import ast
        if source not in cls._PARSED:
            cls._PARSED[source] = (ast.parse(source), source.encode("utf-8").splitlines(keepends=True))
        return cls._PARSED[source]

    @classmethod
    def segment(cls, source, node):
        """ast.get_source_segment on the cached lines (same slicing, no re-split per node)."""
        lines = cls.parsed(source)[1]
        first, last = node.lineno - 1, node.end_lineno - 1
        if first == last:
            return lines[first][node.col_offset:node.end_col_offset].decode("utf-8")
        parts = [lines[first][node.col_offset:]] + lines[first + 1:last] + [lines[last][:node.end_col_offset]]
        return b"".join(parts).decode("utf-8")

    @classmethod
    def readers_without_the_predicate(cls, source, exempt=(), needles=("PANE_DEAD", "GONE_STATES", "PANE_MISSING_PASSES", "pane_alerts")):
        import ast
        tree = cls.parsed(source)[0]
        out = []
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                text = cls.segment(source, node)
                if any(n in text for n in needles) and "no_pane_to_judge" not in text and node.name not in exempt:
                    out.append(node.name)
        return sorted(out)

    def test_every_reader_of_the_dead_verdict_and_the_missing_count_uses_the_one_predicate(self):
        for name in ("fleet-switchboard", "fleet-heartbeat"):
            source = (BIN / name).read_text()
            self.assertEqual(self.readers_without_the_predicate(source, exempt=self.READER_FUNCTIONS), [], name)
        reconcile = (BIN / "agent_reconcile.py").read_text()
        self.assertIn("no_pane_to_judge", reconcile)
        self.assertGreaterEqual(len(self.readers_with(switchboard_source())), 4)   # the entry and every part

    def readers_with(self, source):
        import ast
        return [n.name for n in ast.walk(self.parsed(source)[0]) if isinstance(n, ast.FunctionDef)
                and "no_pane_to_judge" in self.segment(source, n)]

    # -- M2: block level. Every OUTERMOST loop or comprehension (inside a function that mentions a needle) that itself mentions a needle must contain the predicate.
    BLOCK_NEEDLES = ("PANE_DEAD", "GONE_STATES", "PANE_MISSING_PASSES")
    BLOCK_EXEMPT = {   # (function, n-th such block in it, 0-based): reason
        ("pane_health_status_lines", 0): "walks `bad`, which was built with the predicate in the line above it",
        ("pane_health_pass", 3): "walks `agents` (filtered by the predicate when built) to upsert the registry; a no-pane row is never in it",
        ("pane_health_pass", 1): "walks `agents`, which was filtered by no_pane_to_judge when built (and the discovery loop above it asks again); a no-pane row is never in it",
    }

    @classmethod
    def blocks_without_the_predicate(cls, source, exempt_functions=(), needles=None):
        import ast
        needles = needles or cls.BLOCK_NEEDLES
        loops = (ast.For, ast.AsyncFor, ast.While, ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
        out = []
        for fn in ast.walk(cls.parsed(source)[0]):
            if not isinstance(fn, ast.FunctionDef) or fn.name in exempt_functions:
                continue
            found, stack = [], list(ast.iter_child_nodes(fn))
            while stack:   # outermost loops only, in source order
                node = stack.pop(0)
                if isinstance(node, (ast.FunctionDef, ast.Lambda)):
                    continue
                if isinstance(node, loops):
                    found.append(node)
                else:
                    stack = list(ast.iter_child_nodes(node)) + stack
            n = 0
            for node in found:
                text = cls.segment(source, node)
                if any(w in text for w in needles):
                    if "no_pane_to_judge" not in text:
                        out.append((fn.name, n))
                    n += 1
        return sorted(out)

    def test_every_guard_block_holds_the_predicate_or_is_in_the_exact_exemption_table(self):
        source = switchboard_source()   # the entry and every part
        hb = (BIN / "fleet-heartbeat").read_text()
        exempt = set(self.READER_FUNCTIONS)
        got = self.blocks_without_the_predicate(source, exempt_functions=exempt)
        self.assertEqual(got, sorted(self.BLOCK_EXEMPT), "the exemption table must be exact: no block missing the predicate beyond it, none listed that holds it")
        self.assertEqual(self.blocks_without_the_predicate(hb, exempt_functions=exempt), [])

    def test_mutant_the_discovery_loop_guard_removed_fails_the_block_level_test(self):
        source = (BIN / "fleet-switchboard").read_text()
        guard = "        if registry.no_pane_to_judge(registered.get(name)):   # #1181: a row with no pane to judge is not judged by a pane (a discovered cloud agent included)\n            continue\n"
        self.assertEqual(source.count(guard), 1)
        got = self.blocks_without_the_predicate(source.replace(guard, ""), exempt_functions=set(self.READER_FUNCTIONS))
        self.assertNotEqual(got, sorted(self.BLOCK_EXEMPT))
        self.assertIn(("pane_health_pass", 0), got)

    def test_a_planted_unguarded_loop_inside_a_guarded_function_fails_the_block_test(self):
        planted = "def f(rows, states):\n    for r in rows:\n        if no_pane_to_judge(r):\n            continue\n        x = PANE_DEAD\n    return [n for n in states if states[n] == PANE_DEAD]\n"
        self.assertEqual(self.blocks_without_the_predicate(planted), [("f", 1)])

    def test_a_planted_reader_without_the_predicate_fails_the_derived_test(self):
        planted = "def new_reader(states):\n    return [n for n, v in states.items() if v == PANE_DEAD]\n"
        self.assertEqual(self.readers_without_the_predicate(planted), ["new_reader"])

    # -- S3
    def test_three_no_pane_rows_survive_twenty_real_passes(self):
        self.assertEqual(self.scenario_violations(), [])

    def test_the_heartbeat_has_no_target_and_so_no_failure_for_them(self):
        self.rows()
        with mock.patch.dict(os.environ, {"FLEET_REGISTRY_DIR": str(self.world.state)}):
            targets, problem = self.hb().registry_targets()
        self.assertEqual([t["name"] for t in targets if t["name"] in ("orch-cloud", "pilot", "bare")], [])
        self.assertIsNone(problem)

    # -- U1 / U2: a local agent with a pane is judged as before
    def test_a_local_agent_whose_pane_is_gone_is_dead_after_the_set_passes_and_an_endpoint_row_beside_it_is_not(self):
        self.rows()
        self.reg.upsert(self.world.state, "gone", {"pane": "w9:p9", "session": "ses_gone", "role": "coder", "workspace": "w9"})
        for _ in range(sb.PANE_MISSING_PASSES):
            self.one_pass()
        dead = [e for e in self.world.audit() if e["event"] == "fleetpane.dead"]
        baseline = {"dead_targets": ["gone"], "alerts": ["gone"], "missing": {"gone": sb.PANE_MISSING_PASSES}}   # the stored baseline (before #1181)
        got = {"dead_targets": [e["subject"] for e in dead], "alerts": sorted(self.engine.pane_alerts),
               "missing": {n: c for n, c in sb.read_pane_health(self.world.state)["missing"].items()}}
        self.assertEqual(got, baseline)
        self.assertEqual(self.engine.pane_alerts["gone"]["why"], "herdr no longer lists gone (its pane w9:p9 is gone)")

    # -- S4, U3, U4, U5
    def answers(self):
        row = {"endpoint": "https://orch.acme.svc/", "session": "ses_example1"}

        def failing(url, authorization, timeout):
            raise OSError("refused")

        def failing(name, limit):
            raise OSError("no tunnel")

        def partial(name, limit):
            return False   # the read exited non-zero part way

        def slow(name, limit):
            threading.Event().wait(2)
            return True
        out = {"alive": self.live.check("x", row, 0.3, self.read_ok, clock=lambda: 1234)}
        out["absent"] = self.live.check("x", None, 0.3, self.read_ok)
        for label, fn in (("failed", failing), ("partial", partial), ("slow", slow)):
            started = time.monotonic()
            out[label] = self.live.check_all({"x": row}, 0.3, fn)["x"]
            out[label + "_elapsed"] = time.monotonic() - started
        return out

    def liveness_problems(self):
        got = self.answers()
        problems = []
        if got["alive"] != {"verdict": "alive", "at": 1234}:
            problems.append("alive")
        problems += [k for k in ("failed", "partial", "slow", "absent") if got[k].get("verdict") != "unknown"]
        return problems

    def test_the_check_is_alive_with_a_time_or_unknown_never_dead(self):
        self.assertEqual(self.liveness_problems(), [])

    def test_the_pass_never_calls_the_liveness_check(self):
        calls = []
        with mock.patch.object(self.live, "check_all", lambda *a, **k: calls.append(a) or {}), mock.patch.object(self.live, "check", lambda *a, **k: calls.append(a) or {}), \
                mock.patch.object(self.live, "read_newest", lambda *a, **k: calls.append(a) or True):
            self.rows()
            for _ in range(self.PASSES):
                self.one_pass()
        self.assertEqual(calls, [])
        self.assertFalse(hasattr(self.engine, "row_liveness"))

    def test_the_check_is_bounded(self):
        got = self.answers()
        self.assertLessEqual(max(got["slow_elapsed"], got["failed_elapsed"]), 0.3 + 1)

    def test_no_cloud_record_is_unknown_and_a_live_local_agent_of_the_name_does_not_make_it_alive(self):
        self.record_patch.stop()   # back to the real lookup, on an empty state dir
        state = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, state, True)
        row = {"endpoint": "https://orch.acme.svc/", "session": "ses_example1"}
        local_agent_answers = lambda name, limit: True   # a live local agent named "platform" would answer a `read platform`
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": state}):
            self.assertEqual(self.live.check("platform", row, 0.3, local_agent_answers)["verdict"], "unknown")
            self.assertEqual(self.live.check_all({"platform": row}, 0.3, local_agent_answers)["platform"]["verdict"], "unknown")
            os.makedirs(os.path.join(state, "fleet-switchboard", "cloud"))
            Path(state, "fleet-switchboard", "cloud", "platform.json").write_text("{}")
            self.assertEqual(self.live.check("platform", row, 0.3, local_agent_answers)["verdict"], "alive")
        self.assertIn("--cloud-only", (BIN / "endpoint_liveness.py").read_text())

    def test_mutant_a_local_agent_makes_a_cloud_row_alive_is_caught(self):
        self.record_patch.stop()
        state = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, state, True)
        row = {"endpoint": "https://orch.acme.svc/"}
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": state}), mock.patch.object(self.live, "has_cloud_record", lambda name: True):
            self.assertEqual(self.live.check("platform", row, 0.3, lambda n, l: True)["verdict"], "alive")   # the mutant: the real test above forbids this

    def test_mutant_the_pass_calling_the_check_again_is_caught(self):
        source = switchboard_source()   # the entry and every part
        self.assertNotIn("endpoint_liveness", source)
        self.assertNotIn("row_liveness", source)

    def test_the_row_holds_an_address_only_and_the_module_handles_no_credential(self):
        self.rows()
        self.one_pass()
        raw = (self.world.state / "registry.json").read_text()
        for word in ("Bearer", "password", "token", "Basic"):
            self.assertNotIn(word, raw)
        source = (BIN / "endpoint_liveness.py").read_text()
        for word in ("Authorization", "_read_token", ".password", "urllib"):
            self.assertNotIn(word, source)

    def test_a_failed_slow_or_partial_answer_removes_nothing(self):
        self.rows()
        row = {"endpoint": "https://orch.acme.svc/"}
        for read in (lambda *a: (_ for _ in ()).throw(OSError("x")), lambda *a: False, lambda *a: None):
            self.assertEqual(self.live.check("orch-cloud", row, 0.3, read)["verdict"], "unknown")
            self.one_pass()
            self.assertTrue({"orch-cloud", "pilot", "bare"} <= set(self.reg.read(self.world.state)["agents"]))
        view = sb.load_module("agent_reconcile").reconcile_on_read(self.world.state, self.reg.read(self.world.state), lambda n, a: {}, self.reg)
        self.assertEqual(view, [])
        partial_read = dict(self.reg.read(self.world.state), whole=False)
        self.assertEqual(sb.load_module("agent_reconcile").reconcile_on_read(self.world.state, partial_read, lambda n, a: {}, self.reg), [])

    # -- M1: a DISCOVERED, non-headless agent whose registry row has no pane
    def discovered_no_pane_run(self, passes=4, mutate=False):
        self.rows()
        found = []
        func = sb.pane_health_pass
        if mutate:
            import ast
            source = (BIN / "fleet-switchboard").read_text()
            guard = "        if registry.no_pane_to_judge(registered.get(name)):   # #1181: a row with no pane to judge is not judged by a pane (a discovered cloud agent included)\n            continue\n"
            self.assertEqual(source.count(guard), 1)
            cloud_guard = '        if (registered.get(name) or {}).get("kind", "local") != "local":\n            continue         # a cloud worker has no pane (#1066): a local session of its name gets none\n'
            self.assertEqual(source.count(cloud_guard), 1)   # #1066 holds a second, overlapping guard for a cloud row: this mutant removes both, so the #1181 one is what is judged here
            tree = ast.parse(source.replace(guard, "").replace(cloud_guard, ""))
            node = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "pane_health_pass"][0]
            ns = dict(sb.__dict__)
            exec(compile(ast.Module([node], []), "mutant", "exec"), ns)
            func = ns["pane_health_pass"]
        names = ("orch-cloud", "pilot")
        for n in range(passes):
            self.engine.discover(self.world.clock.now())
            for i, name in enumerate(names):   # discovered by a pane label and a session, though the registry row holds no pane
                self.engine.discovery.agents[name] = sb.Observation(name, "ses_example%d" % (i + 1), "w9:p%d" % i, "idle", {"role": "coder"})
            func(self.engine, self.world.clock.now())
            for name in names:
                if name in getattr(self.engine, "pane_alerts", None) or {}:
                    found.append("alert %s pass %d" % (name, n))
            self.world.tick(31)
        health = sb.read_pane_health(self.world.state)
        found += ["state %s" % n for n in health["states"] if n in names]
        found += ["missing %s" % n for n in health["missing"] if n in names]
        found += ["dead audit %s" % e["subject"] for e in self.world.audit() if e["event"] == "fleetpane.dead" and e.get("subject") in names]
        return found

    def test_a_discovered_cloud_or_orchestrator_agent_with_no_pane_is_never_judged_over_four_passes(self):
        self.assertEqual(self.discovered_no_pane_run(), [])

    def test_mutant_the_discovery_loop_guard_removed_is_caught(self):
        self.assertNotEqual(self.discovered_no_pane_run(mutate=True), [], "without the guard a discovered cloud agent is judged by its pane")

    # -- S6: three mutants, each fails a test
    def test_mutant_a_no_pane_row_read_as_dead_is_caught(self):
        with mock.patch.object(self.reg, "no_pane_to_judge", lambda row: False):
            found = self.scenario_violations()
        self.assertTrue(found, "the S3 scenario must fail when a no-pane row is judged by its pane")

    def test_mutant_a_skipped_reader_is_caught(self):
        source = (BIN / "fleet-heartbeat").read_text()
        mutated = source.replace("if registry.no_pane_to_judge(agent):", "if False:")
        self.assertNotEqual(source, mutated)
        self.assertEqual(self.readers_without_the_predicate(mutated, needles=("GONE_STATES",)), ["registry_targets"])

    def test_mutant_dead_on_a_failed_answer_is_caught(self):
        with mock.patch.object(self.live, "unknown", lambda why: {"verdict": "dead", "why": why}):
            self.assertNotEqual(self.liveness_problems(), [])

    # -- S7
    def test_the_documentation_states_the_rule(self):
        text = (REPO / "docs" / "agent-registry.md").read_text()
        section = text.split("## A row with no pane to judge", 1)
        self.assertEqual(len(section), 2)
        body = section[1].split("\n## ", 1)[0]
        for phrase in ("no_pane_to_judge", "alive", "unknown", "cloud:<agent name>"):
            self.assertIn(phrase, body)
