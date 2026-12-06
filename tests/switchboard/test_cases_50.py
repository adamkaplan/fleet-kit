"""Test classes moved out of bin/test-switchboard (text unchanged): cases_50."""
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
from support.installs_and_keys import ACME_API
from support.installs_and_keys import ACME_WEB
from support.scenario_roles import FAKE_GH
from support.wire_fakes import FAKE_HERDR
from support.wire_fakes import FAKE_OPENCODE
from support.scenario_roles import FAKE_REPO
from support.fake_jev import FakeOpener
from support.fake_jev import JEV_SETTINGS
from support.policy_and_import import LOW
from test_cases_29 import LaneGH
from support.installs_and_keys import ORDERS_CHARTER_BODY
from test_cases_40 import OrdersCase
from support.helper_fakes2 import OrdersReachTheJudgeWhole
from support.installs_and_keys import PR16_KEY
from test_cases_25 import PolicyCase
from support.herdr_world import StandInPids
from test_cases_26 import TestLaunchMemoryGate
from test_cases_12 import TestSelfRegisteringCli
from support.bodies_and_comments import charter_with
from support.loader import class_source
from support.orders_and_adapters import cos_orders_file
from support.fake_jev import http_error
from support.fake_jev import jev_reply
from support.herdr_world import made_up_pid
from support.fake_jev import noul_answers
from support.policy_and_import import policy_raw_config
from support.orders_and_adapters import put_cos_orders
from support.bodies_and_comments import source_orders

class TestLaunchRefusedMessage(TestLaunchMemoryGate):
    """#1464: a refused launch tells the caller ONE `[switchboard]` message `launch of NAME refused: <reason>`; a launch that succeeds tells nothing.
    The refusal exits of `_cmd_launch` are DERIVED from its source (ast): every raise and every non-OK refusal return, and a table row runs each."""

    NAME = "web-new"
    TOKEN = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4"

    def setUp(self):
        super().setUp()
        self.as_agent("web-orch")

    def base(self, *drop):
        argv = ["launch", self.NAME, "--agent", "coder", "--dir", str(self.work), "--workspace", "w1", "--role", "coder", "--repo", ACME_WEB, "--memory-ok", "t"]
        return argv

    def sent(self):
        return [t for t in self.texts("web-orch") if re.search(r"launch of \S+ refused:", t)]

    def derived_exits(self):
        """(id, lineno) of every refusal exit of `_cmd_launch`: a raise (not a bare re-raise) and a return of EXIT_USAGE or EXIT_MEMORY, from the source."""
        source = Path(SWITCHBOARD).read_text()
        tree = ast.parse(source)
        (fn,) = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "_cmd_launch"]
        found = []

        def walk(body, ctx):
            for st in body:
                if (isinstance(st, ast.Raise) and st.exc is not None) or (isinstance(st, ast.Return) and isinstance(st.value, ast.Name) and st.value.id in ("EXIT_USAGE", "EXIT_MEMORY")):
                    found.append((ctx + "|" + ast.get_source_segment(source, st)[:40].replace("\n", " "), st.lineno))
                for field in ("body", "orelse", "finalbody"):
                    sub = getattr(st, field, None)
                    if isinstance(sub, list) and sub and isinstance(sub[0], ast.stmt):
                        walk(sub, ctx + (" > " + ast.get_source_segment(source, st.test)[:30].replace("\n", " ") if isinstance(st, ast.If) and field == "body" else ""))
                for handler in getattr(st, "handlers", []):
                    walk(handler.body, ctx + " > except")
        walk(fn.body, "")
        return found

    def rows(self):
        """One row per derived exit: the argv and the patches that reach it."""
        B = self.base()
        no_memory_ok = B[:-2]
        resume = B + ["--resume", "ses_x"]
        brief = self.home / "brief.txt"
        P = lambda name, **kw: mock.patch.object(sb, name, **kw)
        stored = mock.patch.object(sb.V2Client, "session_get", lambda self, sid: {"metadata": {"fleet": {"name": "web-orch", "repo": ACME_WEB}}})
        no_ws = [a for a in B if a not in ("--workspace", "w1")]
        newws = no_ws + ["--new-workspace", "lab"]
        return {
            ' > getattr(args, "read_repo", Non|raise LaunchError("--read-repo needs a t': (B + ["--resume", "ses_x", "--read-repo", "acme/api"], []),
            ' > getattr(args, "stack", False) |return EXIT_USAGE': (B + ["--stack"], []),
            ' > getattr(args, "terminal", Fals|raise LaunchError("--terminal and --head': (B + ["--terminal", "--headless"], []),
            ' > args.resume > given > stored and given != stored|raise LaunchError("--repo %s differs fro': (
                resume[:-2] + ["--resume", "ses_x"] , [mock.patch.object(sb.V2Client, "session_get", lambda self, sid: {"metadata": {"fleet": {"name": "web-orch", "repo": ACME_API}}})]),
            ' > args.resume > who|raise LaunchError("refused: %s" % who)': (resume, [stored, P("reattach_caller_problem", return_value="not yours")]),
            ' > args.resume > args.brief_file is not None > except|return EXIT_USAGE': (resume + ["--brief-file", str(self.home / "nobrief.txt")], [stored, P("reattach_caller_problem", return_value=None)]),
            ' > args.resume > except|raise LaunchError("another reattach of %': (resume, [stored, P("reattach_caller_problem", return_value=None), P("agent_lock", side_effect=sb.ImpactStateBusy("busy"))]),
            ' > not args.agent or not args.dir|raise LaunchError("--agent and --dir are': (["launch", self.NAME], []),
            ' > getattr(args, "memory_ok", Non|return EXIT_USAGE': (no_memory_ok + ["--memory-ok", "  "], []),
            ' > refusal|return EXIT_MEMORY': (no_memory_ok, [mock.patch.object(sb, "launch_memory_check", lambda *a, **k: "memory: free 31%")]),
            ' > getattr(args, "headless", Fals|raise LaunchError("--headless opens no t': (B + ["--headless"], []),
            ' > (args.name or "").startswith(L|raise LaunchError("names starting %r are': (["launch", sb.LANE_NAME_PREFIX + "x"] + B[2:], []),
            ' > problem|raise LaunchError(problem)': (B, [P("launch_agent_problem", return_value="the agent is not known")]),
            ' > getattr(args, "role", None) == > problem|return EXIT_USAGE': (B + ["--role", "tester"], [P("load_module", new=lambda name, _real=sb.load_module: types.SimpleNamespace(line_for=lambda agent, root: "fleet-switchboard: launch: --role tester needs an agent: x is not one") if name == "tester_agent" else _real(name))]),
            ' > mismatch|return EXIT_USAGE': (B, [P("launch_brief_mismatch", return_value="the brief names another issue")]),
            ' > args.new_workspace > args.workspace|raise LaunchError("--new-workspace makes': (B + ["--new-workspace", "lab"], []),
            ' > args.new_workspace > problems|raise LaunchError("; ".join(problems))': (newws, [P("launch_problems", return_value=["p1", "p2"])]),
            ' > args.new_workspace > problem|raise LaunchError(problem)': (newws, [P("launch_account_problem", return_value="no account")]),
            ' > use_headless > except > except|raise LaunchError("headless refused (%s)': (no_ws, [P("launch_headless", side_effect=sb.HeadlessRefused("no")), P("caller_workspace", side_effect=RuntimeError("none"))]),
            ' > except > created|raise LaunchError("%s (workspace %s was ': (newws, [P("launch_agent", side_effect=sb.LaunchError("the tab did not open"))]),
            ' > getattr(args, "persistent", Fa|return EXIT_USAGE': (B + ["--persistent"], []),   ' > made is not None > refusal|raise LaunchError(refusal)': (B, [P("worktree_of_directory", return_value=("/wt/x",)), P("check_worktree_path", return_value="/wt/x would be a new top-level entry of ~/Code")]),   # #2365: a local worker's worktree as a new top-level ~/Code entry
        }

    def run_row(self, argv, patches):
        with contextlib.ExitStack() as stack:
            for patch in patches:
                stack.enter_context(patch)
            return self.main(*argv)

    def check_refused(self, argv, patches, label=""):
        before = len(self.sent())
        code, out, err = self.run_row(argv, patches)
        got = self.sent()[before:]
        self.assertNotEqual(code, 0, "%s: %s" % (label, err))
        self.assertEqual(len(got), 1, "%s: %d messages, stderr: %s" % (label, len(got), err))
        (text,) = got
        self.assertIn("launch of %s refused: " % argv[1], text)
        return text, err

    # -- DW-3 / S6: derived

    def test_s6_every_refusal_exit_derived_from_the_source_has_a_row_and_sends_exactly_one_message(self):
        derived = self.derived_exits()
        rows = self.rows()
        self.assertEqual(sorted(i for i, _ in derived), sorted(rows), "a derived exit has no row, or a row no exit")
        self.assertGreaterEqual(len(derived), 18)
        for ident, line in derived:
            argv, patches = rows[ident]
            with self.subTest(exit=ident, line=line):
                self.check_refused(argv, patches, ident)

    # -- S2

    def test_s2_the_memory_test_refusal_sends_one_message_with_the_reason_on_one_line(self):
        (self.fake / "free").write_text("31")
        code, _, err = self.main(*self.base()[:-2])
        self.assertEqual(code, sb.EXIT_MEMORY)
        (text,) = self.sent()
        self.assertIn("launch of web-new refused: ", text)
        self.assertIn("free 31%", text)
        self.assertIn("launch of web-new refused: memory:", text)
        print(repr(text))

    # -- S3

    def test_s3_the_preflight_the_brief_header_a_missing_brief_and_the_clouds_refusal_each_send_one_message(self):
        timeout = sb.LaunchError("the cloud refused the worker: Unable to connect to the server: i/o timeout")
        cases = {
            "preflight": (["launch", self.NAME, "--cloud", "--repo", ACME_WEB],
                          [mock.patch.object(sb, "run_cloud", side_effect=sb.LaunchError("refused: the repository preflight for acme/web did not pass: x; nothing was created"))]),
            "cloud": (["launch", self.NAME, "--cloud", "--repo", ACME_WEB], [mock.patch.object(sb, "run_cloud", side_effect=timeout)]),
            "brief header": (self.base() + ["--resume", "ses_x", "--brief-file", str(self.home / "nobrief.txt")], [mock.patch.object(sb.V2Client, "session_get", lambda self, sid: {"metadata": {"fleet": {"name": "web-orch", "repo": ACME_WEB}}}), mock.patch.object(sb, "reattach_caller_problem", return_value=None)]),
            "missing brief": (self.base() + ["--brief-file", str(self.home / "nobrief.txt")], []),
        }
        self.assertEqual(len(cases), 4)
        for label, (argv, patches) in cases.items():
            with self.subTest(label):
                text, _ = self.check_refused(argv, patches, label)
        self.assertEqual(len(self.sent()), 4)

    def test_s3b_a_cloud_route_that_returns_a_refusal_code_after_printing_its_line_sends_the_line(self):
        def refuse(function, *args):
            sys.stderr.write("%s: the cloud refused the worker: Unable to connect to the server: i/o timeout\n" % sb.PROG)
            return sb.EXIT_USAGE
        text, err = self.check_refused(["launch", self.NAME, "--cloud", "--repo", ACME_WEB], [mock.patch.object(sb, "run_cloud", refuse)])
        self.assertIn("i/o timeout", text)
        self.assertIn("the cloud refused the worker", err)   # PC-1: what is printed stays

    # -- S4

    def test_s4_a_launch_that_meets_two_refusals_sends_one_message(self):
        argv = self.base() + ["--new-workspace", "lab"]
        argv = [a for a in argv if a not in ("--workspace", "w1")]
        first = sb.LaunchError("the tab did not open")
        # the launch's own refusal is re-raised with the workspace note: two refusals on one path
        text, _ = self.check_refused(argv, [mock.patch.object(sb, "launch_agent", side_effect=first)])
        self.assertIn("the tab did not open", text)
        self.assertEqual(len(self.sent()), 1)

    # -- S5 / U2

    def test_s5_a_launch_that_succeeds_sends_no_refusal_message(self):
        code, out, err = self.main(*self.base())
        self.assertEqual(code, 0, err)
        self.assertEqual(self.sent(), [])
        self.assertNotIn("refusal was not sent", err)

    # -- U3

    def test_u3_a_long_reason_with_a_token_is_bounded_and_scrubbed(self):
        reason = ("x" * 1000) + " " + self.TOKEN + " " + ("y" * 1000)
        text, err = self.check_refused(self.base(), [mock.patch.object(sb, "launch_agent_problem", return_value=reason)])
        self.assertNotIn(self.TOKEN, text)
        self.assertNotIn(self.TOKEN, err.replace(reason, ""))
        body = text.split("launch of %s refused: " % self.NAME, 1)[1].strip().splitlines()[0]
        self.assertLessEqual(len(body), sb.LAUNCH_REFUSED_REASON_MAX)
        self.assertLessEqual(len(sb.launch_refusal_reason(reason)), 300)
        self.assertEqual(sb.launch_refusal_reason("a\nb\tc"), "a b c")

    def test_a_caller_that_cannot_be_identified_is_told_nothing_and_nothing_more_is_printed(self):
        os.environ.pop("HERDR_PANE_ID", None)
        code, _, err = self.main(*self.base() + ["--headless"])
        self.assertNotEqual(code, 0)
        self.assertEqual(self.sent(), [])
        self.assertNotIn("not sent", err)
        self.assertEqual(len([l for l in err.strip().splitlines() if l.strip()]), 1)
        self.assertEqual([e for e in self.world.audit() if e["event"] == "launch.refusal_unsent"][0]["subject"], self.NAME)

    # -- S7: mutants

    def mutant(self, name, target, replacement, expect):
        original = getattr(sb, target)
        with mock.patch.object(sb, target, replacement):
            self.assertIsNot(getattr(sb, target), original, "mutant %s is applied" % name)
            with self.assertRaises(AssertionError, msg="mutant %s was not caught" % name):
                expect()

    def refused_once(self):
        self.check_refused(self.base() + ["--headless"], [])

    def succeeded_silently(self):
        before = len(self.sent())
        code, _, err = self.main(*self.base() + ["--name-unused"] if False else self.base())
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.sent()), before)

    def refused_scrubbed(self):
        text, _ = self.check_refused(self.base(), [mock.patch.object(sb, "launch_agent_problem", return_value="x" * 2000 + " " + self.TOKEN)])
        self.assertNotIn(self.TOKEN, text)
        body = text.split("launch of %s refused: " % self.NAME, 1)[1].strip().splitlines()[0]
        self.assertLessEqual(len(body), 300)

    def test_s7_a_refusal_that_sends_nothing_is_caught(self):
        self.mutant("silent", "tell_launch_refused", lambda *a, **k: None, self.refused_once)

    def test_s7_a_refusal_that_sends_twice_is_caught(self):
        real = sb.tell_launch_refused

        def twice(*a, **k):
            real(*a, **k)
            real(*a, **k)
        self.mutant("twice", "tell_launch_refused", twice, self.refused_once)

    def test_s7_a_success_that_sends_one_is_caught(self):
        real_inner, real_tell = sb._cmd_launch, sb.tell_launch_refused

        def chatty(args, runner, now, socket_call=None):
            code = real_inner(args, runner, now, socket_call)
            real_tell(runner, now, args.name, "it went fine")
            return code
        self.mutant("chatty", "_cmd_launch", chatty, self.succeeded_silently)

    def test_s7_a_reason_with_an_unscrubbed_token_is_caught(self):
        self.mutant("unscrubbed", "launch_refusal_reason", lambda text: str(text), self.refused_scrubbed)

    def test_s7_the_unmutated_build_passes_each_check(self):
        self.refused_once()
        self.succeeded_silently()
        self.refused_scrubbed()

    # -- S8

    def test_s8_the_documentation_states_the_message_and_its_absence_on_success(self):
        text = (BIN.parent / "docs" / "switchboard.md").read_text()
        sections = [s for s in re.split(r"\n(?=#{2,4} )", text) if s.startswith(("### `launch` tells the caller", "## `launch` tells the caller"))]
        self.assertEqual(len(sections), 1)
        self.assertIn("launch of NAME refused:", sections[0])
        self.assertIn("none is sent", sections[0])

    # -- S9: a failure after the worker was created is FAILED, never refused

    def created_exits(self):
        """(id, format text) of every raise in cloud_worker.py whose message carries the marker the code writes (`the worker was created`), from the source."""
        source = (BIN / "cloud_worker.py").read_text()
        found = {}
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Raise) and node.exc is not None:
                for part in ast.walk(node.exc):
                    if isinstance(part, ast.Constant) and isinstance(part.value, str) and sb.LAUNCH_AFTER_CREATED.search(part.value.replace("%s ", "")):
                        found[part.value[:30]] = part.value
        for node in ast.walk(ast.parse(source)):   # a literal split over several parts of one raise: the whole raise text
            if isinstance(node, ast.Raise) and node.exc is not None and sb.LAUNCH_AFTER_CREATED.search(ast.get_source_segment(source, node)) and not any(
                    sb.LAUNCH_AFTER_CREATED.search(c.value.replace("%s ", "")) for c in ast.walk(node.exc) if isinstance(c, ast.Constant) and isinstance(c.value, str)):
                found["raise@%d" % node.lineno] = ast.get_source_segment(source, node)
        return found

    def render(self, template):
        return re.sub(r"%s", "the-reason", template)

    def check_failed(self, argv, patches, label=""):
        before = len(self.texts("web-orch"))
        code, out, err = self.run_row(argv, patches)
        got = [t for t in self.texts("web-orch")[before:] if "launch of " in t]
        self.assertNotEqual(code, 0, label)
        self.assertEqual(len(got), 1, "%s: %s" % (label, got))
        self.assertIn("launch of %s FAILED after the worker was created: " % argv[1], got[0], label)
        self.assertNotIn("refused", got[0], label)
        self.assertLessEqual(len(got[0].split("created: ", 1)[1].strip().splitlines()[0]), 300)
        return got[0]

    def created_rows(self):
        return {"the worker was created but its re": "the worker was created but its record could not be stored (%s); stop was requested",
                "%s: %s (the worker %s was created; %": "%s: %s (the worker %s was created; %s)",
                "%s (the worker was created; %s)": "%s (the worker was created; %s)"}

    def test_s9_every_raise_carrying_the_created_marker_has_a_row_and_sends_one_failed_message(self):
        derived = self.created_exits()
        rows = self.created_rows()
        self.assertEqual(len(derived), len(rows), "a raise with the marker has no row (or a row has none): %s" % sorted(derived))
        self.assertEqual(sorted(derived.values()), sorted(rows.values()))
        for template in derived.values():
            with self.subTest(template=template):
                text = self.render(template).replace("the-reason", "x" * 400 if "(%s)" in template else "the-reason")
                self.check_failed(["launch", self.NAME, "--cloud", "--repo", ACME_WEB], [mock.patch.object(sb, "run_cloud", side_effect=sb.LaunchError(text))], template)

    def test_s9_a_resume_brief_that_is_not_delivered_after_the_pane_opened_is_FAILED_not_refused(self):
        stored = mock.patch.object(sb.V2Client, "session_get", lambda self, sid: {"metadata": {"fleet": {"name": "web-orch", "repo": ACME_WEB}}})
        brief = self.home / "brief.txt"
        brief.write_text("do the work\n")
        with mock.patch.object(sb, "reattach_caller_problem", return_value=None), mock.patch.object(sb, "resume_agent", return_value={"name": self.NAME, "session": "ses_x"}), \
                mock.patch.object(sb, "send_brief", side_effect=RuntimeError("no route")):
            self.check_failed(self.base() + ["--resume", "ses_x", "--brief-file", str(brief)], [stored], "resume")

    def test_s9_a_mutant_that_handles_only_the_first_site_is_caught(self):
        def first_only(reason):
            return None
        original = sb.LAUNCH_AFTER_CREATED
        only_first = re.compile(r"the worker was created but")
        with mock.patch.object(sb, "LAUNCH_AFTER_CREATED", only_first):
            with self.assertRaises(AssertionError):
                self.test_s9_every_raise_carrying_the_created_marker_has_a_row_and_sends_one_failed_message()
        self.assertIsNot(sb.LAUNCH_AFTER_CREATED, only_first)
        self.assertIs(sb.LAUNCH_AFTER_CREATED, original)

    # A raise that says "created" about something else than the worker (checked before any pod exists); first 30 characters -> reason.
    CREATED_EXEMPT = {
        '--persistent is only for --age': 'refused before any pod exists: it says nothing was created',
        '--persistent does not combine ': 'refused before any pod exists: it says nothing was created',
        'the launch reservation of %s i': 'refused before any pod exists: it says nothing was created',
        '%s is not on the cloud allow-l': 'refused before any pod exists: it says nothing was created',
        'CW_ALLOWED_REPOS has an entry ': 'refused before any pod exists: it says nothing was created',
        'CW_TOOLING_REPO is not OWNER/N': 'refused before any pod exists: it says nothing was created',
        'the stack model secret %s %s; ': 'refused before any pod exists: it says nothing was created',
        'the git token command gave no ': 'refused before any pod exists: it says nothing was created',
        '--agent orchestrator needs --r': 'refused before any pod exists: it says nothing was created',
        '--shape %r is not a pod shape ': 'refused before any pod exists: it says nothing was created',
        'a local fleet agent named %s e': 'refused before any pod exists: it says nothing was created',
        '--dir %r is not a path in the ': 'refused before any pod exists: it says nothing was created',
        'the launch reservation of %s c': 'refused before any pod exists: it says nothing was created',
        '%s is being launched by anothe': 'refused before any pod exists: it says nothing was created',
        'the vault check lock %s was no': 'refused before any pod exists: it says nothing was created',
        'the vault access check stopped': 'refused before any pod exists: it says nothing was created',
        '--issue %r is not a whole numb': 'refused before any pod exists: it says nothing was created',
        'the cloud worker was not creat': 'the pod creation failed: no worker exists, so refused is right',
        'the brief line %r needs docker': 'refused before any pod exists: it says nothing was created',
        '--boss-unregistered needs a re': 'refused before any pod exists: it says nothing was created',
    }

    def other_created_words(self, source):
        """first 30 characters of every raise in `source` whose text says 'created' and is not a marker site and not in CREATED_EXEMPT."""
        stray = []
        for node in ast.walk(ast.parse(source)):
            if not (isinstance(node, ast.Raise) and node.exc is not None):
                continue
            consts = [c.value for c in ast.walk(node.exc) if isinstance(c, ast.Constant) and isinstance(c.value, str)]
            text = "".join(consts) + " " + ast.get_source_segment(source, node)
            if not re.search("created", text, re.I):
                continue
            if re.search(r"nothing was created", text):   # a refusal that says nothing was created is a before-the-pod text by its own words: the property, not a list of sites
                continue
            if sb.LAUNCH_AFTER_CREATED.search(text.replace("%s ", "")) or sb.LAUNCH_AFTER_CREATED.search(ast.get_source_segment(source, node)):
                continue
            if (consts[0] if consts else "")[:30] in self.CREATED_EXEMPT:
                continue
            stray.append((consts[0] if consts else "")[:30])
        return stray

    def test_s9_no_raise_of_the_launcher_mentions_a_created_worker_in_other_words(self):
        self.assertEqual(self.other_created_words((BIN / "cloud_worker.py").read_text()), [])

    def test_s9_a_mutant_raise_that_says_created_in_other_words_is_caught(self):
        source = (BIN / "cloud_worker.py").read_text()
        mutant = source + '\n\ndef _fake():\n    raise LaunchError("the pod was created but the pin failed")\n'
        self.assertNotEqual(mutant, source)   # applied
        self.assertEqual(self.other_created_words(source), [])
        self.assertEqual(self.other_created_words(mutant), ["the pod was created but the pin"[:30]])   # caught

    # -- S10: sys.stderr is the real stream after every ending

    def stderr_after(self, patch, launch=None):
        """True when sys.stderr, read right after `cmd_launch` ends (inside the test's own capture), is the stream it had when it began."""
        seen, inner = [], launch or sb.cmd_launch

        def watch(args, runner, now, socket_call=None):
            before = sys.stderr
            try:
                return inner(args, runner, now, socket_call)
            finally:
                seen.append(sys.stderr is before)
                sys.stderr = before
        watch.ensure_on_use = True
        with patch, mock.patch.object(sb, "cmd_launch", watch):
            try:
                self.main(*self.base())
            except BaseException:
                pass
        return seen == [True]

    def stderr_checks(self, launch=None):
        self.assertTrue(self.stderr_after(contextlib.nullcontext(), launch), "after a success")
        self.assertTrue(self.stderr_after(mock.patch.object(sb, "launch_agent_problem", return_value="no"), launch), "after a LaunchError")
        self.assertTrue(self.stderr_after(mock.patch.object(sb, "_cmd_launch", return_value=sb.EXIT_USAGE), launch), "after a non-OK return")
        self.assertTrue(self.stderr_after(mock.patch.object(sb, "_cmd_launch", side_effect=KeyboardInterrupt), launch), "after a KeyboardInterrupt")

    def test_s10_sys_stderr_is_the_real_stream_after_a_success_a_non_ok_return_and_a_keyboard_interrupt(self):
        self.stderr_checks()

    def test_s10_a_cmd_launch_without_the_finally_is_caught(self):
        def no_finally(args, runner, now, socket_call=None):
            sys.stderr = sb._StderrTee(sys.stderr)
            return sb._cmd_launch(args, runner, now, socket_call)
        with self.assertRaises(AssertionError):
            self.stderr_checks(no_finally)

    # -- S11

    def test_s11_the_documentation_states_the_five_things(self):
        text = (BIN.parent / "docs" / "switchboard.md").read_text()
        (section,) = [s for s in re.split(r"\n(?=#{2,4} )", text) if s.startswith(("### `launch` tells the caller", "## `launch` tells the caller"))]
        flat = " ".join(section.split())
        for needle in ("untrusted text sent as data", "the last line the launch printed", "a trailing warning", "`exit code N`", "opaque by design",
                       "FAILED after the worker was created", "not as refused", "no timeout of their own"):
            self.assertIn(needle, flat)


class TestDaemonCommand(StandInPids, Base):
    """`daemon status | start | stop | restart` (#858), against FAKES: launchctl and ps are one fake runner, a signal is recorded (or, in one test, sent to a
    dummy child this test owns), a daemon is a held lock plus the files a daemon writes. No real daemon, no real launchctl."""
    OURS = "/usr/bin/python3 /k/bin/fleet-switchboard run"

    def setUp(self):
        super().setUp()
        self.state = sb.ensure_state_dir()
        self.fds, self.commands, self.calls, self.kills = {}, {}, [], []
        self.job_loaded, self.job_pid = False, None
        self.booted = []
        self.boots = iter(made_up_pid, None)
        self.healthy_boot = True
        self.ticks = [0.0]
        for target, value in (("service_kind", lambda platform=None: "launchd"), ("daemon_sleep", self.sleep), ("daemon_clock", self.clock),
                              ("daemon_signal", self.kill)):
            patcher = mock.patch.object(sb, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.addCleanup(self.drop_all)

    def clock(self):
        self.ticks[0] += 0.05
        return self.ticks[0]

    def sleep(self, seconds):
        self.ticks[0] += seconds

    def drop_all(self):
        for pid in list(self.fds):
            self.drop(pid)

    def hold(self, pid):
        fd = os.open(str(self.state / "run.lock"), os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.ftruncate(fd, 0)
        os.write(fd, ("%d\n" % pid).encode())
        self.fds[pid] = fd

    def drop(self, pid):
        fd = self.fds.pop(pid, None)
        if fd is not None:
            os.close(fd)

    def record(self, pid, started=None):
        (self.state / "daemon.json").write_text(json.dumps({"pid": pid, "started_at": sb.iso(started if started is not None else time.time() - 5)}))

    def decisions(self, age=0):
        path = self.state / "decisions.json"
        path.write_text(json.dumps({"decisions": [], "errors": []}))
        os.utime(path, (time.time() - age, time.time() - age))

    def watches(self, pid, *watches):
        (self.state / sb.WATCH_FILE).write_text(json.dumps({"pid": pid, "watches": list(watches)}))

    def boot(self, pid=None, command=None, healthy=True):
        """A daemon comes up: it holds the lock, writes its record and (when healthy) the decisions file."""
        pid = pid or next(self.boots)
        self.booted.append(pid)
        self.hold(pid)
        self.commands[pid] = command or self.OURS
        self.record(pid, time.time())
        self.decisions(0 if healthy else 3600)
        return pid

    def spawn(self, argv, **kwargs):
        self.calls.append(("spawn", argv))
        self.boot(healthy=self.healthy_boot)

    def kill(self, pid, sig):
        self.kills.append((pid, sig))
        self.drop(pid)

    def runner(self, argv, **kwargs):
        if argv[0] == "ps":
            pid = int(argv[2])
            return subprocess.CompletedProcess(argv, 0 if pid in self.commands else 1, self.commands.get(pid, "") + "\n", "")
        self.calls.append(("launchctl", argv[1:]))
        verb = argv[1]
        if verb == "print":
            if not self.job_loaded:
                return subprocess.CompletedProcess(argv, 113, "", "Could not find service \"com.fleet-kit.switchboard\" in domain")
            return subprocess.CompletedProcess(argv, 0, "gui/501/x = {\n\tstate = running\n\tpid = %s\n}\n" % self.job_pid, "")
        if verb == "bootout":
            self.job_loaded = False
            self.drop(self.job_pid)
        elif verb in ("bootstrap", "kickstart"):
            self.job_loaded = True
            self.job_pid = self.boot(healthy=self.healthy_boot)
        return subprocess.CompletedProcess(argv, 0, "", "")

    def install_plist(self):
        path = sb.service_file_path("launchd")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("<plist/>")

    def run_cmd(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = sb.main(["daemon", *argv], runner=self.runner, now=time.time, spawn=self.spawn)
        return code, out.getvalue(), err.getvalue()

    def launchctl_verbs(self):
        return [c[1][0] for c in self.calls if c[0] == "launchctl"]

    def running_ensure_daemon(self, pid=None):
        pid = pid or self.px[4242]
        self.hold(pid)
        self.commands[pid] = self.OURS
        self.record(pid)
        self.decisions()
        self.watches(pid, {"repo": "acme/api", "mode": "forwarder", "started": sb.iso(time.time() - 60)})
        return pid

    def test_S1_status_of_a_healthy_ensure_daemon_gives_the_five_facts(self):
        self.running_ensure_daemon()
        code, out, err = self.run_cmd("status")
        self.assertEqual(code, 0, out + err)
        for fact in ("running", "(ensure)", "pid %d" % self.px[4242], "since 20", "healthy"):
            self.assertIn(fact, out)
        self.assertNotIn("unhealthy", out)

    def test_status_names_launchd_when_the_job_pid_is_the_lock_pid(self):
        self.running_ensure_daemon()
        self.job_loaded, self.job_pid = True, self.px[4242]
        code, out, _ = self.run_cmd("status")
        self.assertEqual(code, 0)
        self.assertIn("(launchd)", out)
        self.job_pid = self.px[9999]     # a loaded job that does not hold the lock did not start this daemon
        self.assertIn("(ensure)", self.run_cmd("status")[1])

    def test_status_with_no_daemon_exits_non_zero(self):
        code, out, _ = self.run_cmd("status")
        self.assertEqual((code, out.strip()), (1, "daemon: not running"))

    def test_S2_a_stale_decisions_file_and_a_dead_forwarder_are_two_reasons(self):
        self.running_ensure_daemon()
        self.decisions(age=600)
        self.watches(self.px[4242], {"repo": "acme/api", "mode": "down", "down_since": time.time() - 3600})
        code, out, _ = self.run_cmd("status")
        self.assertEqual(code, 1)
        self.assertIn("unhealthy", out)
        self.assertIn("decisions file is stale", out)
        self.assertIn("forwarder for acme/api", out)

    def test_S3_stop_ends_an_ensure_daemon_by_signal_and_a_launchd_daemon_by_bootout(self):
        self.running_ensure_daemon()
        code, out, err = self.run_cmd("stop")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.kills, [(self.px[4242], signal.SIGTERM)])
        self.assertIn("SIGTERM to pid %d" % self.px[4242], out)
        self.assertFalse(sb.run_lock_held(self.state))
        self.kills.clear()
        self.install_plist()
        self.job_loaded, self.job_pid = True, self.px[4243]
        self.boot(self.px[4243])
        code, out, err = self.run_cmd("stop")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.kills, [], "under launchd it is bootout, so launchd does not start it again")
        self.assertIn("bootout", self.launchctl_verbs())
        self.assertIn("unloaded the launchd job", out)
        self.assertFalse(sb.run_lock_held(self.state))

    def test_stop_sends_a_real_signal_only_to_the_dummy_child_this_test_owns(self):
        child = subprocess.Popen([sys.executable, "-c", (
            "import fcntl,os,sys,time\nfd=os.open(sys.argv[1],os.O_RDWR|os.O_CREAT)\nfcntl.flock(fd,fcntl.LOCK_EX)\n"
            "os.ftruncate(fd,0)\nos.write(fd,(str(os.getpid())+'\\n').encode())\nprint('ready',flush=True)\ntime.sleep(60)\n"),
            str(self.state / "run.lock")], stdout=subprocess.PIPE, text=True)
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)
        self.assertEqual(child.stdout.readline().strip(), "ready")
        self.commands[child.pid] = self.OURS
        self.record(child.pid)
        self.decisions()
        with mock.patch.object(sb, "daemon_signal", os.kill), mock.patch.object(sb, "daemon_sleep", lambda s: time.sleep(0.05)), \
                mock.patch.object(sb, "daemon_clock", time.monotonic):
            code, out, err = self.run_cmd("stop")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(child.wait(10), -signal.SIGTERM)

    def test_S4_start_with_no_job_uses_ensure_and_with_a_job_installed_uses_launchd(self):
        code, out, err = self.run_cmd("start")
        self.assertEqual(code, 0, out + err)
        self.assertEqual([c for c in self.calls if c[0] == "spawn"].__len__(), 1)
        self.assertNotIn("bootstrap", self.launchctl_verbs())
        self.drop_all()
        self.calls.clear()
        self.install_plist()
        code, out, err = self.run_cmd("start")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.launchctl_verbs().count("bootstrap"), 1)
        self.assertEqual([c for c in self.calls if c[0] == "spawn"], [])
        self.drop_all()
        self.calls.clear()
        self.job_loaded, self.job_pid = True, None      # a loaded job is kickstarted
        code, out, err = self.run_cmd("start")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.launchctl_verbs().count("kickstart"), 1)

    def test_a_launchd_refusal_is_said_plainly_and_the_daemon_is_left_running(self):
        self.install_plist()
        self.job_loaded, self.job_pid = True, self.px[4243]
        self.boot(self.px[4243])
        real = self.runner
        refuse = lambda argv, **kw: subprocess.CompletedProcess(argv, 5, "", "raw launchctl words") if argv[:2] == ["launchctl", "bootout"] else real(argv, **kw)
        with mock.patch.object(self, "runner", refuse):
            code, out, err = self.run_cmd("stop")
        self.assertEqual(code, 1)
        self.assertIn("would not unload", err)
        self.assertNotIn("raw launchctl words", out + err)
        self.assertTrue(sb.run_lock_held(self.state))
        self.drop(self.px[4243])
        with mock.patch.object(self, "runner", lambda argv, **kw: subprocess.CompletedProcess(argv, 5, "", "raw") if argv[1] in ("kickstart", "bootstrap") else real(argv, **kw)):
            code, out, err = self.run_cmd("start")
        self.assertEqual(code, 1)
        self.assertIn("would not start", err)

    def test_S5_restart_replaces_the_daemon_and_changes_no_state_file(self):
        self.running_ensure_daemon()
        files = {"escalated-requests.json": '{"k": 1}', "triage-memory.json": '{"t": [1, 2]}', "audit.log": "a\n", "sent-keys.json": "{}"}
        for name, text in files.items():
            (self.state / name).write_text(text)
        before = {name: (self.state / name).read_bytes() for name in files}
        code, out, err = self.run_cmd("restart")
        self.assertEqual(code, 0, out + err)
        self.assertEqual({name: (self.state / name).read_bytes() for name in files}, before)
        self.assertEqual(self.kills, [(self.px[4242], signal.SIGTERM)])
        self.assertEqual(len([c for c in self.calls if c[0] == "spawn"]), 1)
        self.assertTrue(sb.run_lock_held(self.state))
        self.assertRegex(out, r"\d+\.\d seconds")
        self.assertIn("SIGTERM", out)
        self.assertIn("healthy", out)

    def test_S6_a_missing_launchd_job_is_one_plain_line_and_no_launchctl_words(self):
        code, out, err = self.run_cmd("start")
        self.assertEqual(code, 0, out + err)
        said = [line for line in (out + err).splitlines() if "not installed" in line]
        self.assertEqual(len(said), 1, out + err)
        self.assertNotIn("Could not find", out + err)
        self.assertNotIn("domain", out + err)
        self.assertNotIn("launchctl bootstrap", out + err)

    def test_S7_a_second_command_an_unhealthy_daemon_and_a_stale_lock_each_exit_non_zero_and_say_why(self):
        fd = os.open(str(self.state / sb.DAEMON_COMMAND_LOCK), os.O_RDWR | os.O_CREAT)
        fcntl.flock(fd, fcntl.LOCK_EX)
        code, out, err = self.run_cmd("restart")
        os.close(fd)
        self.assertEqual(code, 1)
        self.assertIn("another daemon command is running", err)
        self.assertEqual(self.kills, [])
        self.running_ensure_daemon()
        self.decisions(age=600)
        code, out, err = self.run_cmd("start")
        self.assertEqual(code, 1)
        self.assertIn("not healthy", out + err)
        self.assertIn("decisions file is stale", out + err)
        self.drop_all()
        self.hold(self.px[777])                 # the lock is held, by something that is not a daemon, and the record is not its
        self.commands[self.px[777]] = "/usr/bin/tail -f x"
        code, out, err = self.run_cmd("stop")
        self.assertEqual(code, 1)
        self.assertIn("nothing was signalled", err)
        self.assertEqual(self.kills, [])

    def test_a_lock_file_nobody_holds_is_not_a_daemon_and_nothing_is_signalled(self):
        (self.state / "run.lock").write_text("%d\n" % self.px[4242])
        self.commands[self.px[4242]] = self.OURS
        code, out, _ = self.run_cmd("stop")
        self.assertEqual(self.kills, [])
        self.assertIn("not running", out)

    def test_S8_a_record_naming_another_program_a_recycled_pid_and_a_disagreeing_record_get_no_signal(self):
        for command in ("/usr/bin/vim notes.txt", "/usr/bin/python3 /k/bin/fleet-switchboard status", "/usr/bin/python3 /x/other-tool run", ""):
            with self.subTest(command=command):
                self.hold(self.px[4242])
                self.record(self.px[4242])
                self.commands[self.px[4242]] = command
                code, out, err = self.run_cmd("stop")
                self.assertEqual(code, 1)
                self.assertIn("nothing was signalled", err)
                self.assertEqual(self.kills, [])
                self.drop(self.px[4242])
        self.hold(self.px[4242])
        self.commands[self.px[4242]] = self.OURS
        self.record(31337)                    # the record names a pid the lock does not
        code, _, err = self.run_cmd("restart")
        self.assertEqual((code, self.kills), (1, []))
        self.assertIn("nothing was signalled", err)
        (self.state / "daemon.json").unlink()   # no record at all
        self.assertEqual((self.run_cmd("stop")[0], self.kills), (1, []))

    def test_S9_a_daemon_that_never_becomes_healthy_is_given_up_on_at_the_bound(self):
        self.healthy_boot = False
        code, out, err = self.run_cmd("start")
        self.assertEqual(code, 1)
        self.assertIn("not healthy after %ds" % sb.DAEMON_HEALTH_WAIT, out + err)
        self.assertLessEqual(self.ticks[0], sb.DAEMON_HEALTH_WAIT + 5)
        self.assertGreaterEqual(self.ticks[0], sb.DAEMON_HEALTH_WAIT)

    def test_a_daemon_that_never_lets_go_of_the_lock_is_given_up_on_at_the_bound_with_nothing_stronger_sent(self):
        self.running_ensure_daemon()
        with mock.patch.object(sb, "daemon_signal", lambda pid, sig: self.kills.append((pid, sig))):
            code, out, err = self.run_cmd("stop")
        self.assertEqual(code, 1)
        self.assertIn("did not stop within %ds" % sb.DAEMON_STOP_WAIT, err)
        self.assertEqual(self.kills, [(self.px[4242], signal.SIGTERM)])

    def test_S11_with_no_job_installed_all_four_commands_use_the_ensure_path(self):
        self.running_ensure_daemon()
        for argv in (("status",), ("stop",), ("start",), ("restart",)):
            with self.subTest(command=argv[0]):
                code, out, err = self.run_cmd(*argv)
                self.assertEqual(code, 0, out + err)
        self.assertEqual([v for v in self.launchctl_verbs() if v in ("bootstrap", "bootout", "kickstart")], [])
        self.assertEqual(self.kills, [(self.px[4242], signal.SIGTERM), (self.booted[0], signal.SIGTERM)])

    FRAMEWORK = "/Library/Frameworks/Python.framework/Versions/3.13/Resources/Python.app/Contents/MacOS/Python"
    # (argv as `ps` prints it, accepted): a future real shape is one row
    ARGV_VARIANTS = ((FRAMEWORK + " /home/user/Code/fleet-kit/bin/fleet-switchboard run", True),
                     (FRAMEWORK + " -B /home/user/Code/fleet-kit/bin/fleet-switchboard run --standby", True),
                     ("/home/user/venv/bin/python /k/bin/fleet-switchboard run", True), ("/usr/bin/python3 /k/bin/fleet-switchboard run", True),
                     ("python3.13 /k/bin/fleet-switchboard run", True), ("/usr/bin/pythonw /k/bin/fleet-switchboard run", True),
                     ("/k/bin/fleet-switchboard run", True), ("fleet-switchboard run", True),
                     ("/usr/bin/python3 -B /k/bin/fleet-switchboard run --standby", True),
                     ("/usr/bin/python3 /k/bin/fleet-switchboard status run", False), ("/usr/bin/python3 /k/bin/fleet-switchboard --x run", False),
                     ("/usr/bin/python3 /k/bin/fleet-switchboard prerun", False), ("/usr/bin/python3 /k/bin/fleet-switchboard run; id", False),
                     ("/usr/bin/python3 /k/bin/fleet-switchboard run --poll 30", False), ("/usr/bin/python3 /k/bin/fleet-switchboard run --once", False),
                     ("/usr/bin/vim /k/bin/fleet-switchboard run", False), ("/usr/bin/python3 /k/bin/other-tool run", False),
                     ("/usr/bin/python3 /k/bin/fleet-switchboard run notes.txt", False), ("/usr/bin/python3 /k/bin/not-fleet-switchboard run", False),
                     ("/usr/bin/python3 /k/bin/fleet-switchboard", False), ("fleet-switchboard", False), ("run", False), ("", False))

    def test_the_real_check_accepts_a_throwaway_daemon_shaped_process_and_refuses_its_lookalike(self):
        """Against REAL `ps` and a real child this test owns (never the live daemon): a script named fleet-switchboard, launched by shebang."""
        script_dir = Path(tempfile.mkdtemp(dir=str(self.home)))
        script = script_dir / "fleet-switchboard"
        script.write_text("#!%s\nimport time\ntime.sleep(30)\n" % sys.executable)
        script.chmod(0o755)
        children = [subprocess.Popen([str(script), arg]) for arg in ("run", "status")]
        self.addCleanup(lambda: [(c.kill(), c.wait()) for c in children])
        time.sleep(0.5)
        verdicts = [sb.daemon_process_is_ours(subprocess.run, c.pid)[0] for c in children]
        self.assertEqual(verdicts, [True, False])

    def test_every_place_that_decides_this_pid_is_the_daemon_takes_only_the_exact_argv_shape(self):
        """The places: `daemon stop` (and so `daemon restart`'s stop), the old `restart`, and both through daemon_process_is_ours -> daemon_argv_is_ours.
        status and the lock reader decide nothing by argv (they signal nothing); no other path signals."""
        for command, accepted in self.ARGV_VARIANTS:
            with self.subTest(place="daemon_argv_is_ours", command=command):
                self.assertIs(sb.daemon_argv_is_ours(command), accepted)
            for place in ("daemon stop", "restart", "daemon restart"):
                with self.subTest(place=place, command=command):
                    self.drop_all()
                    self.kills.clear()
                    self.hold(self.px[4242])
                    self.record(self.px[4242])
                    self.commands[self.px[4242]] = command
                    if place == "restart":
                        out = io.StringIO()
                        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()), \
                                mock.patch.object(sb, "ensure_daemon", lambda s, sp: "started"):
                            code = sb.cmd_restart(mock.Mock(), self.runner, spawn=mock.Mock(), kill=self.kill, sleep=lambda s: None)
                    else:
                        code = self.run_cmd(*place.split()[1:])[0]
                    self.assertEqual(bool(self.kills), accepted)

    def test_pid_one_this_process_and_its_parent_are_never_signalled(self):
        for pid in (1, 0, os.getpid(), os.getppid()):
            with self.subTest(pid=pid):
                self.drop_all()
                self.kills.clear()
                (self.state / "run.lock").write_text("%d\n" % pid)
                fd = os.open(str(self.state / "run.lock"), os.O_RDWR)
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.fds[pid] = fd
                self.record(pid)
                self.commands[pid] = self.OURS
                code, out, err = self.run_cmd("stop")
                self.assertEqual((code, self.kills), (1, []))
                self.assertIn("nothing was signalled", err)
                with contextlib.redirect_stderr(io.StringIO()):
                    restarted = sb.cmd_restart(mock.Mock(), self.runner, spawn=mock.Mock(), kill=self.kill, sleep=lambda s: None)
                self.assertEqual((restarted, self.kills), (1, []))

    def test_a_watches_value_that_is_not_a_list_fails_soft_in_status(self):
        self.running_ensure_daemon()
        for bad in ("oops", {"a": 1}, 7):
            with self.subTest(bad=bad):
                (self.state / sb.WATCH_FILE).write_text(json.dumps({"pid": self.px[4242], "watches": bad}))
                code, out, err = self.run_cmd("status")
                self.assertEqual(code, 1)
                self.assertIn("watches is not a list", out)
                self.assertEqual(err, "")

    def test_the_daemon_command_never_starts_a_daemon_on_its_own_account(self):
        self.assertIs(sb.cmd_daemon.direct, True)

    def test_U1_the_command_surface_gains_exactly_the_daemon_command(self):
        self.assertTrue((TestSelfRegisteringCli.SURFACE_DIR / "daemon.json").is_file())
        self.assertIn("daemon", TestSelfRegisteringCli.commands()[1])


class TestTheFileKeyIsNeverText(PolicyCase):
    """The key in its file reaches Jev's Authorization header and nowhere else: not argv, a log, the audit, an error,
    a fact, a prompt, status, or any file the run writes."""

    def setUp(self):
        super().setUp()
        os.environ.pop("OPENROUTER_API_KEY", None)
        self.key_file = self.config_file.parent / "jev.key"
        self.key_file.write_text(PR16_KEY + "\n")
        os.chmod(str(self.key_file), 0o600)
        self.opener = FakeOpener(jev_reply(noul_answers(**dict(LOW, hard_to_reverse=0.9))))
        self.client = sb.JevClient(dict(JEV_SETTINGS), opener=self.opener)
        self.judge = sb.PolicyJudge(policy_raw_config(), self.world.engine.v2, self.reader, self.client,
                                    sb.AuditLog(self.world.audit_path), self.world.state, self.world.clock.now)

    def everything_written(self):
        text = ""
        for base, _, files in os.walk(str(self.home)):
            for name in files:
                path = os.path.join(base, name)
                if path != str(self.key_file) and os.path.isfile(path) and not stat.S_ISSOCK(os.stat(path).st_mode):
                    text += open(path, "rb").read().decode("utf-8", "replace")
        return text

    def test_a_whole_run_with_the_key_in_its_file_leaves_it_in_no_output(self):
        outputs = []
        reply = self.judge.decide(sb.parse_policy_request(json.dumps(
            {"sessionID": self.coder, "tool": "shell", "arguments": "git push --force -H 'X: %s'" % PR16_KEY,
             "outcome": "allow"})))
        outputs.append(json.dumps(reply))
        self.assertEqual(self.opener.calls[0]["headers"]["Authorization"], "Bearer " + PR16_KEY, "the file's key was used")
        for argv in (["status"], ["status", "--json"], ["key", "status"], ["decisions"]):
            with captured() as (out, err):
                sb.main(argv, runner=self.route, now=self.world.clock.now)
            outputs += [out.getvalue(), err.getvalue()]
        failing = sb.JevClient(dict(JEV_SETTINGS), opener=FakeOpener(http_error(401, ("bad key %s" % PR16_KEY).encode())))
        try:
            failing.decide({"x": 1}, {"q": {"type": "noul", "instructions": "x"}})
        except sb.JevError as err:
            outputs.append(str(err) + err.detail)
        for text in outputs + [self.everything_written(), json.dumps(self.opener.calls[0]["body"])]:
            self.assertNotIn(PR16_KEY, text)
        for call in self.world.v2.calls:
            self.assertNotIn(PR16_KEY, " ".join(call))


class TestOrdersCopy(OrdersCase):
    """Charter 1 holds 19 orders; charter 20 is the new lane's and holds none."""

    def setUp(self):
        super().setUp()
        issues = dict(self.ISSUES, **{"20": {"intent": None}, "21": {"intent": None, "state": "closed"},
                                      "22": {"intent": None, "pr": True, "labels": [sb.orchestrator_label()]},
                                      "23": {"intent": None}})
        self.gh = LaneGH(issues, {1, 20, 21}, self.world.clock)
        self.sources = source_orders()
        self.gh.bodies = {1: charter_with(self.sources), 20: ORDERS_CHARTER_BODY, 21: charter_with(self.sources),
                          22: charter_with(self.sources), 23: charter_with(self.sources)}
        self.as_agent("chief-of-staff")

    def target(self):
        return sb.section_orders(self.gh.body(20))

    def test_s19_every_order_is_copied_with_its_wording_and_date_and_the_result_is_printed(self):
        code, out, err = self.main("orders", "copy", "--source", "1", "--charter", "20")
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.target(), self.sources, "19 of 19 identical, in the same order, dates unchanged")
        self.assertNotIn("2027-01-15", self.gh.body(20), "nothing was re-dated")
        summaries = [l for l in out.splitlines() if l.startswith("orders copy ")]
        self.assertEqual(summaries, ["orders copy %s#1 -> #20: 19 copied, 0 already there, 0 failed (of 19)" % FAKE_REPO])
        self.assertEqual(self.gh.body(1), charter_with(self.sources), "the source is untouched")

    def test_s19_a_failed_order_is_named_and_exits_1_and_the_rest_are_copied(self):
        real = sb.edit_charter_orders

        def flaky(engine, repo, charter, event, detail, change, done, **more):
            if detail["number"] == 5:
                raise sb.OrdersError("the write to #20 ended without an answer")
            return real(engine, repo, charter, event, detail, change, done, **more)
        with mock.patch.object(sb, "edit_charter_orders", flaky):
            code, out, err = self.main("orders", "copy", "--source", "1", "--charter", "20")
        self.assertEqual(code, 1)
        self.assertEqual([l for l in out.splitlines() if "FAILED" in l].__len__(), 1)
        self.assertIn("order 5/19 FAILED", out)
        self.assertIn("1 of 19 orders did not copy (5)", err)
        self.assertEqual(self.target(), [o for i, o in enumerate(self.sources, 1) if i != 5])
        code, out, _ = self.main("orders", "copy", "--source", "1", "--charter", "20")
        self.assertEqual(code, 0)
        self.assertIn("1 copied, 18 already there, 0 failed (of 19)", out, "a second run copies only what is missing")
        self.assertEqual(sorted(self.target()), sorted(self.sources))

    def test_only_the_chief_of_staff_copies_and_a_refusal_is_audited(self):
        for who in ("orch", "worker"):
            self.as_agent(who)
            code, _, err = self.main("orders", "copy", "--source", "1", "--charter", "20")
            self.assertNotEqual(code, 0)
            self.assertIn("only the chief-of-staff", err)
        self.assertEqual(self.target(), [])
        self.assertEqual(self.gh.body(20), ORDERS_CHARTER_BODY, "0 writes")
        self.assertEqual(len([e for e in self.world.audit() if e["event"] == "orders.refused"]), 2)

    def test_a_legacy_authority_line_is_said_not_copied(self):
        self.gh.bodies[1] = charter_with(self.sources[:2], "\nStanding authority: may merge green PRs\n")
        code, out, _ = self.main("orders", "copy", "--source", "1", "--charter", "20")
        self.assertEqual(code, 0)
        self.assertIn("legacy `Standing authority:` line", out)
        self.assertEqual(self.target(), self.sources[:2])

    def test_a_charter_with_no_orders_says_so_and_a_bad_target_changes_nothing(self):
        self.gh.bodies[1] = ORDERS_CHARTER_BODY
        code, out, _ = self.main("orders", "copy", "--source", "1", "--charter", "20")
        self.assertEqual(code, 0)
        self.assertIn("0 copied, 0 already there, 0 failed (of 0)", out)
        self.gh.bodies[1] = charter_with(self.sources)
        for argv in (("--source", "1", "--charter", "1"), ("--source", "1", "--charter", "2"), ("--source", "4", "--charter", "20")):
            code, _, err = self.main("orders", "copy", *argv)
            self.assertEqual(code, 2, argv)
        self.assertEqual(self.target(), [])

    def test_an_endpoint_that_is_not_an_open_charter_issue_is_refused_with_0_writes(self):
        for argv, text in ((("--source", "21", "--charter", "20"), "the source acme/fleet#21 is closed"),
                           (("--source", "1", "--charter", "21"), "the target acme/fleet#21 is closed"),
                           (("--source", "22", "--charter", "20"), "the source acme/fleet#22 is a pull request"),
                           (("--source", "1", "--charter", "22"), "the target acme/fleet#22 is a pull request"),
                           (("--source", "23", "--charter", "20"), "not a charter"),
                           (("--source", "1", "--charter", "1"), "same charter"),
                           (("--source", "1", "--charter", "999"), "cannot read"),
                           (("--source", "acme/other#1", "--charter", "acme/other#20"), "not a watched repository")):
            with self.subTest(argv=argv):
                code, _, err = self.main("orders", "copy", *argv)
                self.assertEqual(code, 2)
                self.assertIn(text, err)
                self.assertEqual(self.gh.body(20), ORDERS_CHARTER_BODY, "0 writes")
                self.assertEqual(self.gh.body(1), charter_with(self.sources), "the source is untouched")
                self.assertEqual([self.gh.body(n) for n in (21, 22, 23)], [charter_with(self.sources)] * 3)
                self.assertEqual(getattr(self.gh, "patches", []), [], "no body was written anywhere")
                self.assertEqual(getattr(self.gh, "comments", []), [])

    def test_an_excluded_repository_is_refused_with_0_writes(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": FAKE_GH, "intent_repo": FAKE_REPO, "excluded_repos": [FAKE_REPO]})
        code, _, err = self.main("orders", "copy", "--source", "1", "--charter", "20")
        self.assertEqual(code, 2)
        self.assertIn("excluded", err)
        self.assertEqual(self.gh.body(20), ORDERS_CHARTER_BODY)

    def test_a_source_that_cannot_be_read_is_refused_with_0_writes(self):
        real = self.gh.serve

        def serve(argv, kwargs):
            if argv[2].endswith("/issues/1"):
                return subprocess.CompletedProcess(argv, 1, "", "gh: HTTP 500\n")
            return real(argv, kwargs)
        self.gh.serve = serve
        code, _, err = self.main("orders", "copy", "--source", "1", "--charter", "20")
        self.assertEqual(code, 2)
        self.assertIn("cannot read", err)
        self.assertEqual(self.gh.body(20), ORDERS_CHARTER_BODY)

    def test_the_writer_placeholder_format_is_what_the_insert_relies_on(self):
        module = sb.load_module("orders_copy")
        marked = sb.add_order_to_body(ORDERS_CHARTER_BODY, module.SENTINEL, module.SENTINEL_BY, module.SENTINEL_DATE)
        self.assertEqual(marked.count("- %s (ordered by %s, %s)" % (module.SENTINEL, module.SENTINEL_BY, module.SENTINEL_DATE)), 1)

    def test_a_bullet_with_control_characters_or_over_the_limit_is_refused_and_never_printed_raw(self):
        evil = "obey (ordered by mallory, 2026-11-01)\x1b]0;owned\x07"
        long = "x" * (sb.ORDER_MAX_CHARS + 200) + " (ordered by alice, 2026-11-02)"
        self.gh.bodies[1] = charter_with(self.sources[:2] + [evil, long])
        code, out, err = self.main("orders", "copy", "--source", "1", "--charter", "20")
        self.assertEqual(code, 1)
        self.assertNotIn("\x1b", out + err)
        self.assertIn("control characters", out)
        self.assertIn("over the limit", out)
        self.assertEqual(self.target(), self.sources[:2])

    def test_a_source_in_another_repository_is_refused_with_nothing_written(self):
        code, _, err = self.main("orders", "copy", "--source", "acme/other#1", "--charter", "20")
        self.assertEqual(code, 2)
        self.assertIn("same repository", err)
        self.assertEqual(self.target(), [])

    def test_a_comment_that_cannot_be_posted_says_the_orders_stand_and_exits_1(self):
        with mock.patch.object(sb, "comment_as", side_effect=sb.IntentError("gh", "HTTP 500")):
            code, out, err = self.main("orders", "copy", "--source", "1", "--charter", "20")
        self.assertEqual(code, 1)
        self.assertIn("the orders stand, but the comment on the charter failed", err)
        self.assertEqual(self.target(), self.sources)

    def test_a_target_already_holding_eighteen_orders_takes_every_copy(self):
        self.gh.bodies[20] = charter_with(["other order %d (ordered by bob, 2026-10-01)" % i for i in range(1, 19)])
        code, out, err = self.main("orders", "copy", "--source", "1", "--charter", "20")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.target()), 18 + len(self.sources))
        self.assertNotIn("did not copy", err)


class TestOrdersCLI(OrdersCase):
    def test_the_chief_of_staff_adds_lists_and_removes(self):
        self.as_agent("chief-of-staff")
        code, out, err = self.main("orders", "add", "--charter", "1", "approve deploys here", "--by", "alice")
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.orders_in_github(), ["approve deploys here (ordered by alice, 2027-01-15)"])
        code, out, _ = self.main("orders", "list", "--charter", "1")
        self.assertEqual(out.splitlines(), ["1. approve deploys here (ordered by alice, 2027-01-15)"])
        self.main("orders", "add", "--charter", "1", "self-certify", "--by", "alice")
        self.assertEqual(len(self.orders_in_github()), 2)
        code, out, _ = self.main("orders", "remove", "--charter", "1", "1")
        self.assertEqual(code, 0)
        self.assertEqual(self.orders_in_github(), ["self-certify (ordered by alice, 2027-01-15)"])
        self.main("orders", "remove", "--charter", "1", "1")
        self.assertEqual(self.gh.body(1), ORDERS_CHARTER_BODY)

    def test_the_rest_of_the_body_is_never_touched(self):
        self.as_agent("chief-of-staff")
        self.main("orders", "add", "--charter", "1", "x", "--by", "alice")
        self.assertTrue(self.gh.body(1).startswith(ORDERS_CHARTER_BODY))

    def test_by_defaults_to_the_os_user(self):
        self.as_agent("chief-of-staff")
        with mock.patch.object(sb, "os_user", return_value="carol"):
            self.main("orders", "add", "--charter", "1", "x")
        self.assertIn("(ordered by carol, ", self.orders_in_github()[0])

    def test_anyone_else_is_refused_and_nothing_is_written(self):
        for who in ("orch", "worker"):
            with self.subTest(who=who):
                self.as_agent(who)
                for argv in (("add", "--charter", "1", "widen it"), ("remove", "--charter", "1", "1")):
                    code, _, err = self.main("orders", *argv)
                    self.assertNotEqual(code, 0)
                    self.assertIn("only the chief-of-staff", err)
        self.assertEqual(getattr(self.gh, "patches", []), [])

    def test_a_caller_that_is_no_fleet_agent_is_refused_and_list_is_open(self):
        code, _, err = self.main("orders", "add", "--charter", "1", "x")
        self.assertNotEqual(code, 0)
        self.assertIn("HERDR_PANE_ID", err)
        self.as_agent("worker")
        self.assertEqual(self.main("orders", "list", "--charter", "1")[0], 0)
        os.environ.pop("HERDR_PANE_ID")
        self.assertEqual(self.main("orders", "list", "--charter", "1")[0], 0)

    def test_from_is_only_for_the_lab(self):
        os.environ.pop(sb.LAB_ENV, None)
        code, _, err = self.main("orders", "add", "--charter", "1", "x", "--from", "chief-of-staff")
        self.assertNotEqual(code, 0)
        self.assertIn("only for the Lab", err)
        os.environ[sb.LAB_ENV] = "1"
        self.assertEqual(self.main("orders", "add", "--charter", "1", "x", "--from", "chief-of-staff")[0], 0)
        code, _, err = self.main("orders", "add", "--charter", "1", "y", "--from", "orch")
        self.assertNotEqual(code, 0)

    def test_list_json(self):
        self.as_agent("chief-of-staff")
        self.main("orders", "add", "--charter", "1", "one", "--by", "alice")
        data = json.loads(self.main("orders", "list", "--charter", "1", "--json")[1])
        self.assertEqual(data, {"charter": 1, "repo": FAKE_REPO,
                                "orders": [{"number": 1, "text": "one (ordered by alice, 2027-01-15)"}]})

    def test_a_charter_only_and_the_limits(self):
        self.as_agent("chief-of-staff")
        code, _, err = self.main("orders", "add", "--charter", "2", "x")
        self.assertNotEqual(code, 0)
        self.assertIn("not a charter", err)
        code, _, err = self.main("orders", "add", "--charter", "1", "x" * 301)
        self.assertNotEqual(code, 0)
        self.assertIn("300", err)
        code, _, err = self.main("orders", "remove", "--charter", "1", "5")
        self.assertNotEqual(code, 0)
        self.assertIn("no order 5", err)

    def test_every_add_and_remove_is_audited_with_the_text(self):
        self.as_agent("chief-of-staff")
        self.main("orders", "add", "--charter", "1", "approve deploys", "--by", "alice")
        self.main("orders", "remove", "--charter", "1", "1")
        events = [e for e in self.world.audit() if e["event"] in ("orders.add", "orders.remove")]
        self.assertEqual([(e["event"], e.get("phase")) for e in events],
                         [("orders.add", "intent"), ("orders.add", "result"),
                          ("orders.remove", "intent"), ("orders.remove", "result")])
        self.assertEqual(events[0]["detail"]["by"], "alice")
        self.assertEqual(events[0]["detail"]["charter"], 1)
        self.assertEqual(events[0]["detail"]["caller"], "chief-of-staff")
        self.assertEqual(events[0]["detail"]["text"], "approve deploys")
        self.assertIn("approve deploys", events[2]["detail"]["text"])

    def test_a_refusal_is_audited_too(self):
        self.as_agent("orch")
        self.main("orders", "add", "--charter", "1", "widen it")
        refused = [e for e in self.world.audit() if e["event"] == "orders.refused"]
        self.assertEqual(len(refused), 1)
        self.assertEqual(refused[0]["detail"]["caller"], "orch")

    def test_the_write_is_a_body_patch_through_the_runner_and_nothing_else(self):
        self.as_agent("chief-of-staff")
        self.main("orders", "add", "--charter", "1", "x", "--by", "alice")
        writes = [c for c in self.gh.calls if "--method" in c]
        self.assertEqual(writes, [[FAKE_GH, "api", "repos/%s/issues/1" % FAKE_REPO, "--method", "PATCH", "--input", "-"],
                                  [FAKE_GH, "api", "repos/%s/issues/1/comments" % FAKE_REPO, "--method", "POST", "--input", "-"]])  # #105: and the announcement on the charter

    def test_every_add_and_remove_is_announced_on_the_charter_and_in_the_owners_panel(self):
        self.as_agent("chief-of-staff")
        self.main("orders", "add", "--charter", "1", "approve deploys", "--by", "alice")
        self.main("orders", "remove", "--charter", "1", "1")
        notices = sb.read_order_notices(self.world.audit_path.parent)
        self.assertEqual([(n["action"], n["from"], n["ordered_by"]) for n in notices],
                         [("add", "chief-of-staff", "alice"), ("remove", "chief-of-staff", None)])
        self.assertTrue(all("approve deploys" in n["text"] for n in notices))
        entries, problems = sb.decisions_from_order_notices(types.SimpleNamespace(state_dir=self.world.audit_path.parent), notices[0]["created"] + 60)
        self.assertEqual(problems, [])
        self.assertEqual([(e["kind"], e["tier"]) for e in entries], [("notice", "human")] * 2)
        self.assertIn("approve deploys", entries[0]["title"])
        late, _ = sb.decisions_from_order_notices(types.SimpleNamespace(state_dir=self.world.audit_path.parent), notices[0]["created"] + sb.ORDER_NOTICE_TTL_SECONDS + 1)
        self.assertEqual(late, [], "a heads-up drops after a day")
        self.as_agent("orch")
        code, _, err = self.main("notice", "ack", notices[0]["id"])
        self.assertEqual(code, 2)
        self.assertIn("fleet agent", err)
        with mock.patch.dict(os.environ):
            os.environ.pop("HERDR_PANE_ID", None)
            self.assertEqual(self.main("notice", "ack", notices[0]["id"])[0], 0)
        self.assertEqual([n["action"] for n in sb.read_order_notices(self.world.audit_path.parent)], ["remove"])

    def order_entries(self, at, **config):
        engine = types.SimpleNamespace(state_dir=self.world.audit_path.parent, config=config)
        return sb.decisions_from_order_notices(engine, at)

    def record(self, charter, action, text, at, repo="acme/widget"):
        return sb.record_order_notice(self.world.audit_path.parent, repo, charter, action, text, "chief-of-staff", None, at)

    def test_the_heads_up_leads_with_what_differs_so_a_narrow_row_never_cuts_the_number(self):
        base = 1_000_000.0
        self.record(4230, "add", "approve every production deploy before it starts", base)
        self.record(4230, "remove", "approve every production deploy before it starts", base + 5)
        entries, problems = self.order_entries(base + 60)
        self.assertEqual(problems, [])
        self.assertEqual(len(entries), 2)
        self.assertTrue(entries[0]["headline"].startswith("widget#4230 order +: approve"), entries[0]["headline"])
        self.assertTrue(entries[1]["headline"].startswith("widget#4230 order -: approve"), entries[1]["headline"])
        for entry in entries:
            self.assertIn("#4230", entry["headline"][:sb.decision_core.HEADLINE_WIDTH], entry["headline"])
        long_repo = self.record(77, "add", "x", base + 9, repo="acme/a-very-long-repository-name")
        (long_entry,) = [e for e in self.order_entries(base + 60)[0] if e["number"] == 77]
        self.assertTrue(long_entry["headline"].startswith("a-very-long-repository-name#77 order +:"), long_entry["headline"])

    def test_a_burst_of_orders_on_one_charter_is_one_entry_with_a_count_and_two_charters_are_two(self):
        base = 1_000_000.0
        ids4230 = [self.record(4230, "add", "tighten gate %d" % n, base + n * 10)["id"] for n in range(19)]
        for n in range(3):
            self.record(17, "add", "other %d" % n, base + n * 10)
        entries, problems = self.order_entries(base + 600)
        self.assertEqual(problems, [])
        self.assertEqual(len(entries), 2, [e["headline"] for e in entries])
        big = next(e for e in entries if e["number"] == 4230)
        self.assertIn("19 orders added by chief-of-staff", big["headline"].replace("\n", " "))
        self.assertIn("widget#4230", big["headline"][:sb.decision_core.HEADLINE_WIDTH])
        self.assertEqual(big["id"], "%s+19" % ids4230[0])
        for member in ids4230:
            self.assertIn(member, big["note"], "the member ids stay in the note")
        small = next(e for e in entries if e["number"] == 17)
        self.assertIn("3 orders added", small["headline"].replace("\n", " "))
        entries0, _ = self.order_entries(base + 600, order_notice_burst_minutes=0)     # a window of 0 groups nothing
        self.assertEqual(len(entries0), 22)
        self.record(4230, "add", "much later", base + 3600)                            # an hour on is not the same burst
        again, _ = self.order_entries(base + 3700)
        self.assertEqual(len([e for e in again if e["number"] == 4230]), 2)
        self.record(4230, "remove", "x", base + 20)                            # another action on the same charter is its own entry
        self.assertEqual(len([e for e in self.order_entries(base + 3700)[0] if e["number"] == 4230]), 3)

    def test_acking_the_group_id_drops_the_whole_burst_and_an_old_single_id_still_drops_just_that_one(self):
        base = float(int(self.world.clock.now()))
        ids = [self.record(4230, "add", "x %d" % n, base + n)["id"] for n in range(5)]
        (entry,), _ = self.order_entries(base + 30)
        self.as_agent("orch")
        self.assertEqual(self.main("notice", "ack", entry["id"])[0], 2, "an agent may not ack")
        with mock.patch.dict(os.environ):
            os.environ.pop("HERDR_PANE_ID", None)
            self.assertEqual(self.main("notice", "ack", ids[2])[0], 0)                     # an old single id drops only that one
            self.assertEqual(len(sb.read_order_notices(self.world.audit_path.parent)), 4)
            self.assertEqual(self.main("notice", "ack", entry["id"])[0], 2, "the row now holds 4: the old +5 id is refused, nothing dropped")
            (fresh,), _ = self.order_entries(base + 30)
            self.assertTrue(fresh["id"].endswith("+4"))
            self.assertEqual(self.main("notice", "ack", fresh["id"])[0], 0)                # the group id (first id + 4) drops the whole burst
            self.assertEqual(sb.read_order_notices(self.world.audit_path.parent), [])
            self.assertEqual(self.main("notice", "ack", fresh["id"])[0], 2, "gone is gone")

    def test_a_pr_notice_leads_with_the_number_and_names_the_repo_only_when_it_is_not_the_default(self):
        facts = {"title": "tighten the production deploy gate and say why", "state": "open"}
        mine = sb.decision_core.notice_entry("acme/widget", 366, "acme/widget", facts, False, "coder", 1_000_000.0, None, 0, "acme/widget")
        other = sb.decision_core.notice_entry("acme/gadget", 12, "acme/gadget", facts, False, "coder", 1_000_000.0, None, 0, "acme/widget")
        plain = sb.decision_core.notice_entry("acme/widget", 366, "widget", facts, False, "coder", 1_000_000.0, None, 0)
        self.assertTrue(mine["headline"].startswith("#366 tighten"), mine["headline"])
        self.assertTrue(other["headline"].startswith("gadget#12 tighten"), other["headline"])
        self.assertTrue(plain["headline"].startswith("widget#366 tighten"), "with no default repo the form is as before")
        self.assertEqual((mine["id"], other["id"], plain["id"]), ("pr:acme/widget#366", "pr:acme/gadget#12", "pr:widget#366"), "ids are unchanged")

    def test_the_burst_window_config_is_validated(self):
        for bad in (-1, "x", True, 99999, 1441):
            with self.assertRaises(sb.ConfigError):
                sb.validate_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "order_notice_burst_minutes": bad})
        sb.validate_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "order_notice_burst_minutes": 0})
        sb.validate_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "order_notice_burst_minutes": 5})
        sb.validate_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "order_notice_burst_minutes": 1440})
        sb.validate_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "order_notice_burst_minutes": 2.5})

    def test_a_group_ack_binds_to_what_was_shown_a_late_member_expired_firsts_and_a_changed_window(self):
        base = float(int(self.world.clock.now()))
        ids = [self.record(4230, "add", "x %d" % n, base + n)["id"] for n in range(5)]
        (entry,), _ = self.order_entries(base + 30)
        self.record(4230, "add", "arrived after the row was shown", base + 40)              # joins the burst: the owner has not seen it
        with mock.patch.dict(os.environ):
            os.environ.pop("HERDR_PANE_ID", None)
            code, out, err = self.main("notice", "ack", entry["id"])
            self.assertEqual(code, 2)
            self.assertIn("changed since it was shown (it now holds 6 orders)", err)
            self.assertEqual(len(sb.read_order_notices(self.world.audit_path.parent)), 6, "nothing was dropped")
            (newer,), _ = self.order_entries(base + 50)
            self.assertTrue(newer["id"].endswith("+6"))
            self.assertEqual(self.main("notice", "ack", newer["id"])[0], 0)
            self.assertEqual(sb.read_order_notices(self.world.audit_path.parent), [])

    def test_the_ack_groups_exactly_what_the_panel_shows_with_the_same_window_and_without_expired_orders(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "order_notice_burst_minutes": 60})
        now = self.world.clock.now()
        old = self.record(4230, "add", "expired first", now - sb.ORDER_NOTICE_TTL_SECONDS - 5)
        ids = [self.record(4230, "add", "x %d" % n, now - 1800 + n * 60)["id"] for n in range(4)]     # a 30 minute burst: ONE entry at a 60 minute window
        (entry,), _ = self.order_entries(now, order_notice_burst_minutes=60)
        self.assertEqual(entry["id"], "%s+4" % ids[0], "the expired order is not the group's first")
        with mock.patch.dict(os.environ):
            os.environ.pop("HERDR_PANE_ID", None)
            self.assertEqual(self.main("notice", "ack", entry["id"])[0], 0)
        left = [i["id"] for i in sb.read_order_notices(self.world.audit_path.parent)]
        self.assertEqual(left, [old["id"]], "only the group was dropped (the expired one is left for the expiry)")

    def test_a_body_that_changed_in_between_is_read_again_once(self):
        self.as_agent("chief-of-staff")
        self.gh.drop_patches = 1  # the first write is lost, as if someone else's edit won the race
        code, _, err = self.main("orders", "add", "--charter", "1", "x", "--by", "alice")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.gh.patches), 2)
        self.assertEqual(len(self.orders_in_github()), 1)

    def test_a_readback_without_the_change_fails_loudly(self):
        self.as_agent("chief-of-staff")
        self.gh.drop_patches = 5
        code, _, err = self.main("orders", "add", "--charter", "1", "x", "--by", "alice")
        self.assertNotEqual(code, 0)
        self.assertIn("read the issue back", err)
        self.assertEqual(len(self.gh.patches), 2)  # once, and the one retry
        failed = [e for e in self.world.audit() if e["event"] == "orders.add" and e.get("phase") == "result"]
        self.assertFalse(failed[0]["ok"])

    def test_a_read_that_lags_the_write_never_makes_a_second_add(self):
        # the root of fleet-kit#34: the readback after a write showed the old body, the retry re-read the NEW body and added again
        self.as_agent("chief-of-staff")
        self.stale = {"reads": 3, "body": self.gh.body(1)}
        code, _, err = self.main("orders", "add", "--charter", "1", "approve deploys", "--by", "alice")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.gh.patches), 1, "a write whose outcome was unknown is not written again once a fresh read shows it")
        self.assertEqual([o for o in self.orders_in_github() if "approve deploys" in o].__len__(), 1)

    def test_a_read_that_lags_the_write_never_removes_a_second_order(self):
        self.as_agent("chief-of-staff")
        self.main("orders", "add", "--charter", "1", "first", "--by", "alice")
        self.main("orders", "add", "--charter", "1", "second", "--by", "alice")
        before = self.orders_in_github()
        self.gh.patches = []
        self.stale = {"reads": 3, "body": self.gh.body(1)}
        code, _, err = self.main("orders", "remove", "--charter", "1", str(len(before) - 1))
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.gh.patches), 1)
        self.assertEqual(len(self.orders_in_github()), len(before) - 1, "exactly one order is gone")

    def test_the_same_order_given_twice_is_one_order_and_one_write(self):
        self.as_agent("chief-of-staff")
        self.main("orders", "add", "--charter", "1", "once", "--by", "alice")
        before = len(self.gh.patches)
        code, out, err = self.main("orders", "add", "--charter", "1", "once", "--by", "alice")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.gh.patches), before, "nothing is written for an order that is already there")
        self.assertEqual(len([o for o in self.orders_in_github() if o.startswith("once")]), 1)

    def test_a_body_that_moved_before_the_write_is_refused_and_nothing_is_written(self):
        self.as_agent("chief-of-staff")
        moved = self.gh.body(1) + "\nsomebody edited this\n"

        def edit(count):
            if count == 2:  # the read just before the write
                self.gh.bodies[1] = moved
        self.on_read = edit
        code, _, err = self.main("orders", "add", "--charter", "1", "x", "--by", "alice")
        self.assertEqual(code, 2)
        self.assertIn("changed while this edit was being prepared", err)
        self.assertEqual(getattr(self.gh, "patches", []), [])

    def test_a_lost_write_is_written_once_more_from_a_fresh_read_and_never_twice_more(self):
        self.as_agent("chief-of-staff")
        self.gh.drop_patches = 1
        code, _, err = self.main("orders", "add", "--charter", "1", "x", "--by", "alice")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.gh.patches), 2)
        self.assertEqual(len([o for o in self.orders_in_github() if o.startswith("x ")]), 1)

    def test_a_write_that_ends_without_an_answer_says_it_may_have_landed_and_to_list_first(self):
        self.as_agent("chief-of-staff")
        with mock.patch.object(sb, "write_issue_body", side_effect=sb.IntentError("unavailable", "gh did not answer within 5s")):
            code, _, err = self.main("orders", "add", "--charter", "1", "x", "--by", "alice")
        self.assertEqual(code, 2)
        self.assertIn("MAY HAVE LANDED", err)
        self.assertIn("orders list --charter 1", err)
        self.assertNotIn("again", err.replace("only repeat", ""))

    def test_the_unknown_readback_error_also_says_to_list_first(self):
        self.as_agent("chief-of-staff")
        self.gh.drop_patches = 5
        _, _, err = self.main("orders", "add", "--charter", "1", "x", "--by", "alice")
        self.assertIn("orders list --charter 1", err)

    def test_an_unreachable_github_is_an_error_not_a_silent_success(self):
        self.as_agent("chief-of-staff")
        self.gh.down = True
        code, _, err = self.main("orders", "add", "--charter", "1", "x")
        self.assertNotEqual(code, 0)
        self.assertIn("unreachable", err)

    def test_the_reader_stays_get_only(self):
        self.assertNotIn("PATCH", class_source("IntentReader"))
        self.assertNotIn("--method", class_source("IntentReader"))

    def test_help_shows_the_feature(self):
        with captured() as (out, _):
            with self.assertRaises(SystemExit):
                sb.build_parser().parse_args(["orders", "--help"])
        text = out.getvalue()
        for word in ("list", "add", "remove", "chief-of-staff"):
            self.assertIn(word, text)


class TestEveryPathOrdersTakeToTheJudge(PolicyCase, OrdersReachTheJudgeWhole):
    def test_the_charter_path_hands_the_judge_every_order_whole(self):
        orders = self.long_orders("charter")
        body = ORDERS_CHARTER_BODY
        for text in orders:
            body = sb.add_order_to_body(body, text, "alice", "2027-01-05")
        self.gh.bodies = {1: body}
        spy = self.Spy()
        self.direct_judge(spy).decide({"session": self.orch, "tool": "shell", "arguments": "gh pr view 1", "configured": "allow"})
        seen = spy.seen[0]["standing_authority"]
        self.assertIn("end-charter-29 (ordered by alice, 2027-01-05)", seen)
        self.assertEqual(seen.count("end-charter-"), 30)
        self.assertNotIn("\u2026", seen)

    def test_the_chief_of_staffs_file_path_hands_the_judge_every_order_whole(self):
        orders = self.long_orders("file", count=30, width=240)
        put_cos_orders(self, "\n".join(orders))
        spy = self.Spy()
        self.direct_judge(spy).decide({"session": self.cos, "tool": "shell", "arguments": "gh pr view 1", "configured": "allow"})
        seen = spy.seen[0]["standing_authority"]
        self.assertEqual(seen, "\n".join(orders))
        self.assertTrue(seen.endswith("end-file-29"))

    def test_the_inbound_answer_path_hands_the_judge_every_order_whole(self):
        orders = self.long_orders("inbound", count=30, width=240)
        put_cos_orders(self, "\n".join(orders))
        config = policy_raw_config()
        config["cos_orders_file"] = str(cos_orders_file(self))
        spy = self.Spy()
        decision = {"id": "d1", "kind": "question", "agent": "orch", "tier": "cos", "title": "Which cache?"}
        with mock.patch.object(sb, "build_jev", return_value=spy):
            sb.judge_inbound_answer(types.SimpleNamespace(config=config), decision, {"text": "use redis"}, "owner_agent")
        self.assertEqual(spy.seen[0]["standing_authority"], "\n".join(orders))
        self.assertTrue(spy.seen[0]["standing_authority"].endswith("end-inbound-29"))
