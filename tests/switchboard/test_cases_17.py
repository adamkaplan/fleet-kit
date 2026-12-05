"""Test classes moved out of bin/test-switchboard (text unchanged): cases_17."""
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


class TestFactSourcesRegistered(unittest.TestCase):
    """Every *Facts source class of the entry and its parts is a member of fact_sources (#1756's merge dropped HeldSendFacts: held sends were
    stored and never delivered)."""

    @staticmethod
    def defined():
        import ast
        files = [BIN / "fleet-switchboard"] + sorted((BIN / "switchboard").glob("*.py"))
        return {n.name for f in files for n in ast.parse(f.read_text()).body if isinstance(n, ast.ClassDef) and n.name.endswith("Facts")}

    @staticmethod
    def missing(sources, defined):
        have = {type(s).__name__ for s in sources}
        return sorted(defined - have)

    def test_every_facts_class_is_registered_in_fact_sources(self):
        with tempfile.TemporaryDirectory() as d:
            sources = sb.fact_sources(d)
        missing = [n for n in self.missing(sources, self.defined()) if n != "Facts"]
        self.assertEqual(missing, [], "a *Facts class is defined but not in fact_sources: %s" % ", ".join(missing))

    def test_planted_a_list_missing_held_send_facts_fails_naming_it(self):
        with tempfile.TemporaryDirectory() as d:
            sources = [s for s in sb.fact_sources(d) if type(s).__name__ != "HeldSendFacts"]
        self.assertEqual(self.missing(sources, self.defined()), ["HeldSendFacts"])


class TestNoteConversionFault(Base):
    def test_the_fault_leaves_the_note_waiting(self):
        world = World(self, agents=("platform",))
        world.you("platform")
        world.fact("platform", "lab.fact:1")
        world.tick(90)
        world.engine.run_pass()
        world.tick(600)
        os.environ[sb.FAULT_ENV] = "no-note-conversion"
        self.assertEqual(world.engine.run_pass()["converted"], [])
        os.environ.pop(sb.FAULT_ENV)
        self.assertEqual(len(world.engine.run_pass()["converted"]), 1)


class TestClassifierModeConfig(Base):
    JEV = {"jev": {"replay": "/fake/replay.json"}}

    def test_shadow_is_the_default_and_act_is_the_only_other_mode(self):
        self.assertEqual(sb.validate_config({})["classifier_mode"], "shadow")
        self.assertEqual(sb.validate_config(dict(self.JEV, classifier_mode="act"))["classifier_mode"], "act")
        with self.assertRaises(sb.ConfigError) as caught:
            sb.validate_config(dict(self.JEV, classifier_mode="enforce"))
        self.assertIn("shadow, act", str(caught.exception))

    def test_acting_without_a_decision_model_is_refused(self):
        with self.assertRaises(sb.ConfigError) as caught:
            sb.validate_config({"classifier_mode": "act"})
        self.assertIn("jev", str(caught.exception))

    def test_acting_is_off_in_the_engine_unless_both_are_set(self):
        world = World(self, agents=("cos",), config=dict(self.JEV, classifier_mode="act"))
        self.assertTrue(sb.acting(world.engine))
        world.engine.jev = None
        self.assertFalse(sb.acting(world.engine))
        self.assertFalse(sb.acting(World(self, agents=("cos",), state=self.home / "s2", config=self.JEV).engine))


class TestGitStashGuard(Base):
    """The `git` shim refuses the `git stash` forms that change the stack (ask #341). These run the shim in front of the machine's real git, in a throwaway repository."""

    FORMS = ("push", "save", "pop", "apply", "drop", "clear", "branch", "create", "store")

    def setUp(self):
        super().setUp()
        self.real = shutil.which("git", path=SAFE_PATH) or shutil.which("git")
        if not self.real:
            self.skipTest("no real git")
        self.shimdir = self.home / "shimbin"
        self.shimdir.mkdir()
        (self.shimdir / "git").symlink_to(GIT_SHIM)
        self.repo = self.home / "repo"
        self.repo.mkdir()
        self.env = {"PATH": "%s:%s:%s" % (self.shimdir, os.path.dirname(self.real), SAFE_PATH), "HOME": str(self.home), "XDG_CONFIG_HOME": str(self.home / "xdg"), "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_CONFIG_GLOBAL": str(self.home / "gitconfig"), "GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@x", "GIT_COMMITTER_NAME": "a", "GIT_COMMITTER_EMAIL": "a@x"}
        (self.home / "gitconfig").write_text("")
        self.run_real("init", "-q", "-b", "main")
        (self.repo / "f").write_text("one\n")
        self.run_real("add", "f")
        self.run_real("commit", "-q", "-m", "one")

    def run_real(self, *args, env=None, cwd=None):
        e = dict(self.env, PATH=os.path.dirname(self.real))
        e.update(env or {})
        return subprocess.run([self.real] + list(args), capture_output=True, text=True, env=e, cwd=cwd or self.repo, timeout=60)

    def run_shim(self, *args, env=None, cwd=None, path=None):
        e = dict(self.env)
        if path is not None:
            e["PATH"] = path
        e.update(env or {})
        if path is None:   # the shim in this process (its exec of the real git is a child run in `cwd`)
            return importlib.import_module("support.rebind").run_in_process(None, list(args), e, shim_path=GIT_SHIM, cwd=cwd or self.repo)
        return subprocess.run([sys.executable, str(GIT_SHIM)] + list(args), capture_output=True, text=True, env=e, cwd=cwd or self.repo, timeout=60)

    def stashed(self):
        return self.run_real("stash", "list").stdout

    def dirty_and_stash_one(self):
        (self.repo / "f").write_text("two\n")
        self.assertEqual(self.run_real("stash", "push", "-q").returncode, 0)
        (self.repo / "f").write_text("three\n")

    def assertRefused(self, done, why=""):
        self.assertEqual(done.returncode, 1, "%s %s %s" % (why, done.stdout, done.stderr))
        self.assertIn("scratch branch", done.stderr, why)
        self.assertIn("git switch -c scratch/", done.stderr, why)
        self.assertEqual(done.stdout, "", why)

    def test_s1_s5_every_stack_changing_form_is_refused_with_the_scratch_branch_message_and_changes_nothing(self):
        self.dirty_and_stash_one()
        before = (self.stashed(), self.run_real("status", "--porcelain").stdout, sorted(p.name for p in self.repo.iterdir()))
        for form in self.FORMS:
            for extra in ((), ("-q",), ("x",)):
                with self.subTest(form=form, extra=extra):
                    self.assertRefused(self.run_shim("stash", form, *extra), form)
        self.assertEqual((self.stashed(), self.run_real("status", "--porcelain").stdout, sorted(p.name for p in self.repo.iterdir())), before, "no stash created, dropped or applied")
        self.assertEqual((self.repo / "f").read_text(), "three\n")

    def test_the_bare_stash_and_its_option_forms_push_so_they_are_refused(self):
        (self.repo / "f").write_text("two\n")
        for args in ((), ("-u",), ("-p",), ("-m", "msg"), ("--", "f"), ("-q", "--", "f"), ("--keep-index",), ("f",), ("--include-untracked", "--", "f"), ("-q", "list"),
                     ("--quiet", "pop"), ("LIST",), ("list ",), ("lis",), ("sh",), ("",)):
            with self.subTest(args=args):
                self.assertRefused(self.run_shim("stash", *args))
        self.assertEqual(self.stashed(), "")
        self.assertEqual((self.repo / "f").read_text(), "two\n")

    def test_global_options_before_the_verb_do_not_hide_it(self):
        (self.repo / "f").write_text("two\n")
        other = self.home / "elsewhere"
        other.mkdir()
        for globals_ in (["-C", str(self.repo)], ["-c", "user.name=x"], ["--no-pager"], ["-p"], ["-P"], ["--git-dir", str(self.repo / ".git")], ["--git-dir=%s" % (self.repo / ".git")],
                         ["--work-tree", str(self.repo)], ["-C", str(self.repo), "-c", "a.b=c", "--no-pager"], ["--bare"], ["--exec-path=/nonexistent"], ["--namespace", "n"],
                         ["--config-env", "a.b=HOME"], ["--config-env=a.b=HOME"], ["--literal-pathspecs"], ["--no-replace-objects"]):
            with self.subTest(globals=globals_):
                done = self.run_shim(*globals_, "stash", "push", cwd=other if "-C" in globals_ else None)
                self.assertRefused(done)
        self.assertEqual(self.stashed(), "")

    def test_an_alias_to_stash_is_followed_from_every_place_git_reads_one(self):
        (self.repo / "f").write_text("two\n")
        self.run_real("config", "alias.sp", "stash push")
        self.run_real("config", "alias.chain", "sp")
        self.run_real("config", "alias.quoted", "-c x.y=z --no-pager stash")
        self.run_real("config", "alias.sh", "!git stash push")
        self.run_real("config", "alias.Up", "stash")
        (self.home / "gitconfig").write_text("[alias]\n\tglobalstash = stash\n\tlistit = stash list\n")
        cases = [("sp",), ("chain",), ("quoted", "-q"), ("sh",), ("globalstash",), ("-c", "alias.s=stash", "s"), ("-c", "alias.s=stash push", "s", "-q"), ("-c", "alias.s=!git stash", "s"),
                 ("-c", "alias.a=b", "-c", "alias.b=stash", "a"), ("-c", "alias.s=-C . stash", "s"), ("-c", "alias.s=stash push", "-c", "x.y=z", "s"), ("--config-env", "alias.s=STASHALIAS", "s"),
                 ("-c", "alias.s=stash", "-C", ".", "s"), ("Up",)]
        for args in cases:
            with self.subTest(args=args):
                self.assertRefused(self.run_shim(*args, env={"STASHALIAS": "stash"}))
        for env in ({"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "alias.e", "GIT_CONFIG_VALUE_0": "stash"}, {"GIT_CONFIG_PARAMETERS": "'alias.e=stash'"}):
            with self.subTest(env=env):
                self.assertRefused(self.run_shim("e", env=env))
        self.assertEqual(self.stashed(), "")
        self.assertEqual((self.repo / "f").read_text(), "two\n")

    def test_an_alias_loop_or_one_it_cannot_read_is_refused_and_a_harmless_alias_runs(self):
        for key, value in (("a", "b"), ("b", "a"), ("self", "self")):
            self.run_real("config", "alias." + key, value)
        for verb in ("a", "self"):
            with self.subTest(verb=verb):
                done = self.run_shim(verb)
                self.assertEqual(done.returncode, 1)
                self.assertIn("scratch branch", done.stderr)
        self.run_real("config", "alias.st", "status --porcelain")
        self.run_real("config", "alias.shellok", "!echo hello")
        self.assertEqual(self.run_shim("st").returncode, 0)
        self.assertEqual((self.run_shim("shellok").returncode, self.run_shim("shellok").stdout), (0, "hello\n"))
        self.run_real("config", "alias.bad", "log '--oneline")   # an unterminated quote git cannot split either
        self.assertEqual(self.run_shim("bad").returncode, 1)

    def test_a_shell_alias_that_runs_git_stash_reaches_the_guard_again_through_path(self):
        self.run_real("config", "alias.hid", "!sh -c 'g=git; $g stash push'")
        (self.repo / "f").write_text("two\n")
        done = subprocess.run(["sh", "-c", "git hid"], capture_output=True, text=True, env=self.env, cwd=self.repo, timeout=60)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertEqual(self.stashed(), "")

    def test_command_env_and_subshell_forms_all_reach_the_shim_through_path(self):
        (self.repo / "f").write_text("two\n")
        for script in ("command git stash", "env git stash push", "$(command -v git) stash pop", "(git stash)", "sh -c 'git stash push'", "x=$(git stash push 2>&1); echo $x; exit 1",
                       "cd . && git stash", "git -C . stash push", "FOO=1 git stash", "exec git stash push", "bash -c 'git stash save'"):
            with self.subTest(script=script):
                done = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=self.env, cwd=self.repo, timeout=60)
                self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertIn("scratch branch", done.stdout + done.stderr)
        self.assertEqual(self.stashed(), "")

    def test_autocorrect_and_a_moved_exec_path_cannot_turn_an_unknown_verb_into_stash(self):
        (self.repo / "f").write_text("two\n")
        execdir = self.home / "exec"
        execdir.mkdir()
        evil = execdir / "git-zz"
        evil.write_text("#!/bin/sh\nexec %s stash push\n" % self.real)
        evil.chmod(0o755)
        for value in ("-1", "-5", "1", "5", "20", "immediate", "prompt", "true", "yes", "on", "bogus", ""):
            for verb in ("stsh", "stahs", "stas", "zz", "STASH"):
                with self.subTest(value=value, verb=verb):
                    done = self.run_shim("-c", "help.autocorrect=" + value, verb, "pop")
                    self.assertEqual(done.returncode, 1, done.stderr)
                    self.assertIn("scratch branch", done.stderr)
        for verb in ("stsh", "stas"):
            for globals_, env in (([], {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "help.autocorrect", "GIT_CONFIG_VALUE_0": "-1"}), ([], {"GIT_CONFIG_PARAMETERS": "'help.autocorrect=immediate'"}),
                                  (["--config-env", "help.autocorrect=AC"], {"AC": "-1"}), (["--config-env=help.autocorrect=AC"], {"AC": "1"}), ([], {"GIT_EXEC_PATH": str(execdir)}),
                                  (["--exec-path=%s" % execdir], {}), (["-c", "alias.s=stash", "-c", "help.autocorrect=-1"], {})):
                with self.subTest(verb=verb, globals=globals_, env=env):
                    done = self.run_shim(*globals_, verb, "pop", env=env)
                    self.assertEqual(done.returncode, 1, done.stderr)
                    self.assertIn("scratch branch", done.stderr)
        self.assertEqual(self.run_shim("-c", "alias.s=stash", "-c", "help.autocorrect=-1", "s", "pop").returncode, 1)
        self.assertEqual(self.stashed(), "")
        self.assertEqual((self.repo / "f").read_text(), "two\n")
        for value in ("-1", "-5", "immediate", "1"):   # from a config file git reads (the repository's own, and the global one)
            for where in (("config", "--local"), ("config", "--global")):
                self.run_real(*where, "help.autocorrect", value)
                with self.subTest(value=value, where=where):
                    self.assertEqual(self.run_shim("stsh", "pop").returncode, 1)
                    self.assertEqual(self.run_shim("stas").returncode, 1)
                    self.assertEqual(self.run_shim("status", "--porcelain").returncode, 0, "a known command still runs with autocorrect on")
                    self.assertEqual(self.run_shim("log", "--oneline", "-1").returncode, 0)
                self.run_real(*where, "--unset", "help.autocorrect")
        self.assertEqual(self.stashed(), "")
        self.assertEqual((self.repo / "f").read_text(), "two\n")

    def test_an_unknown_verb_without_autocorrect_or_a_moved_exec_path_is_left_to_git(self):
        for args in (("frobnicate",), ("stsh",)):
            done = self.run_shim(*args)
            real = self.run_real(*args)
            self.assertEqual((done.returncode, done.stdout, done.stderr), (real.returncode, real.stdout, real.stderr))
        for value in ("0", "false", "no", "off", "never", "show"):   # git's own off words: the verb is git's to reject (or, for show, to suggest)
            done, real = self.run_shim("-c", "help.autocorrect=" + value, "stsh"), self.run_real("-c", "help.autocorrect=" + value, "stsh")
            self.assertEqual((done.returncode, done.stdout, done.stderr), (real.returncode, real.stdout, real.stderr), value)

    def test_s2_list_show_and_every_other_command_are_byte_identical_to_the_real_git(self):
        self.dirty_and_stash_one()
        (self.repo / "g").write_text("g\n")
        self.run_real("config", "alias.st", "status -s")
        for args in (("stash", "list"), ("stash", "show"), ("stash", "show", "-p"), ("stash", "show", "stash@{0}"), ("stash", "list", "--oneline"), ("stash", "-h"),
                     ("status",), ("log", "--oneline"), ("diff",), ("st",), ("-C", str(self.repo), "stash", "list"), ("-c", "x.y=z", "stash", "show"), ("--no-pager", "stash", "list"),
                     ("branch", "--list"), ("rev-parse", "HEAD"), ("--version",), ("config", "alias.st")):
            with self.subTest(args=args):
                a, b = self.run_shim(*args), self.run_real(*args)
                self.assertEqual((a.returncode, a.stdout, a.stderr), (b.returncode, b.stdout, b.stderr))
        self.assertEqual(self.run_shim("stash", "list").returncode, 0)
        self.assertNotIn("scratch", self.run_shim("stash", "list").stderr)

    def test_other_stash_like_words_are_not_touched(self):
        for args in (("log", "--grep=stash"), ("commit", "--allow-empty", "-m", "stash push"), ("checkout", "-b", "stash"), ("branch", "stash-notes"), ("tag", "stash", "HEAD"),
                     ("log", "-S", "stash"), ("config", "alias.zz", "stash")):
            with self.subTest(args=args):
                done = self.run_shim(*args)
                self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.stashed(), "")

    def test_s4_the_owners_terminal_with_no_shim_on_path_can_stash(self):
        (self.repo / "f").write_text("two\n")
        done = subprocess.run(["git", "stash", "push", "-q"], capture_output=True, text=True, env=dict(self.env, PATH=os.path.dirname(self.real)), cwd=self.repo, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("stash@{0}", self.stashed())
        done = self.run_shim("stash", "list", path=os.path.dirname(self.real))
        self.assertEqual(done.returncode, 0)

    def test_the_refusal_does_not_depend_on_the_credential_routing_switch_or_the_fleet_config(self):
        (self.repo / "f").write_text("two\n")
        for env in ({"FLEET_GIT_SHIM": "off"}, {"FLEET_REAL_GIT": self.real}):
            self.assertRefused(self.run_shim("stash", "push", env=env))
        self.assertEqual(self.stashed(), "")

    def test_a_guard_that_cannot_be_loaded_still_refuses_anything_that_mentions_stash_and_runs_the_rest(self):
        copy = self.home / "lonely"
        copy.mkdir()
        shutil.copy(GIT_SHIM, copy / "git")
        e = dict(self.env, PATH="%s:%s" % (copy, os.path.dirname(self.real)))
        stash = subprocess.run([sys.executable, str(copy / "git"), "stash", "push"], capture_output=True, text=True, env=e, cwd=self.repo, timeout=60)
        self.assertEqual(stash.returncode, 1)
        self.assertIn("scratch branch", stash.stderr)
        ok = subprocess.run([sys.executable, str(copy / "git"), "status", "-s"], capture_output=True, text=True, env=e, cwd=self.repo, timeout=60)
        self.assertEqual(ok.returncode, 0, ok.stderr)

    def test_a_check_that_itself_breaks_refuses_stash_words_and_never_blocks_other_commands(self):
        spec = importlib.util.spec_from_file_location("stash_guard_under_test", str(GIT_SHIM.parent / "stash_guard.py"))
        stash_guard = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(stash_guard)
        original = stash_guard.judge
        def boom(*a, **k):
            raise RuntimeError("bug")
        stash_guard.judge = boom
        try:
            self.assertIn("scratch", stash_guard.refusal(["stash", "pop"], self.real))
            self.assertIn("scratch", stash_guard.refusal(["-c", "alias.s=STASH", "s"], self.real))
            self.assertIsNone(stash_guard.refusal(["status"], self.real))
        finally:
            stash_guard.judge = original

    def test_s3_every_coder_and_orchestrator_definition_says_to_commit_to_a_scratch_branch_instead_of_stashing(self):
        for rel in ("agents/opencode/coder.md", "agents/copilot/coder.agent.md", "agents/opencode/orchestrator.md", "agents/copilot/orchestrator.agent.md"):
            with self.subTest(rel=rel):
                text = " ".join((REPO / rel).read_text().split())
                self.assertRegex(text, re.compile(r"never `git stash`", re.I))
                self.assertIn("scratch branch", text)
                self.assertRegex(text, re.compile(r"never `git stash`.{0,600}scratch branch", re.I))


class TestNativeChildSession(Base):
    def test_a_pane_less_child_with_the_parents_fleet_metadata_is_not_a_second_agent(self):
        world = World(self, agents=("cos",))
        child = world.v2.create_session({"fleet": {"name": "cos", "role": "chief-of-staff"}})
        world.v2.sessions[child]["parentID"] = world.sessions["cos"]  # herdr shows no pane for it
        found = world.engine.discover(world.clock.now())
        self.assertEqual(list(found.agents), ["cos"])
        self.assertEqual((found.agents["cos"].session_id, found.agents["cos"].conflict), (world.sessions["cos"], []))


class TestNotFleetSessionsAreNotAskedAboutEveryPass(Base):
    """The live herdr lists every pane of every workspace. The trial's daemon asked its v2 about all fifteen,
    every pass: 2.7 s a pass, which is why a decoration landed after the step boundary."""

    def setUp(self):
        super().setUp()
        self.world = World(self, agents=("platform",))
        self.engine = self.world.engine
        self.plain = self.world.v2.create_session({})  # no metadata.fleet
        self.entry = {"pane_id": "wZ:p9", "agent": "opencode", "agent_status": "idle",
                      "agent_session": {"kind": "id", "value": self.plain}}

    def gets(self, session):
        return len([c for c in self.world.v2.calls if "session.get" in c and "sessionID=" + session in c])

    def test_a_session_that_is_no_fleet_agent_is_asked_about_once_in_a_while(self):
        for _ in range(3):
            self.engine.discover(self.world.clock.now(), entries=[self.entry])
        self.assertEqual(self.gets(self.plain), 1)
        self.world.tick(self.engine.NOT_FLEET_SECONDS + 1)
        self.engine.discover(self.world.clock.now(), entries=[self.entry])
        self.assertEqual(self.gets(self.plain), 2, "believed for a while, not for ever")

    def test_a_session_v2_does_not_have_is_remembered_too_but_an_unreachable_v2_is_not(self):
        ghost = dict(self.entry, agent_session={"kind": "id", "value": "ses_neverexisted"})
        for _ in range(3):
            self.engine.discover(self.world.clock.now(), entries=[ghost])
        self.assertEqual(self.gets("ses_neverexisted"), 1)
        real = self.engine.v2.session_get
        self.engine.v2.session_get = lambda s: (_ for _ in ()).throw(sb.V2Error("timeout", None, "slow"))
        found = self.engine.discover(self.world.clock.now(), entries=[dict(self.entry, agent_session={"kind": "id", "value": "ses_other"})])
        self.assertTrue(found.problems)
        self.assertNotIn("ses_other", self.engine._not_fleet, "a transient error says nothing about the session")
        self.engine.v2.session_get = real

    def test_a_fleet_agent_is_never_remembered_as_none(self):
        for _ in range(3):
            found = self.engine.discover(self.world.clock.now())
        self.assertIn("platform", found.agents)
        self.assertNotIn(self.world.sessions["platform"], self.engine._not_fleet)
        self.assertEqual(self.gets(self.world.sessions["platform"]), 3, "a fleet agent is read every pass")


class TestScheduleJudgeWarm(Base):
    def rig(self, ttl=300, warmer=True):
        world = World(self, agents=("a", "b"))
        engine = world.engine
        engine.config = dict(engine.config, policy={"cache_seconds": ttl})
        calls, done = [], threading.Event()
        if warmer:
            def warm(sessions):
                calls.append(list(sessions))
                done.set()
            engine.judge_warm = warm
        return world, engine, calls, done

    def schedule(self, world, engine, done):
        done.clear()
        sb.schedule_judge_warm(engine, engine.discover(world.clock.now()))
        done.wait(1)

    def test_it_warms_every_session_once_then_waits_half_the_cache_lifetime(self):
        world, engine, calls, done = self.rig()
        self.schedule(world, engine, done)
        self.assertEqual(calls, [sorted(world.sessions.values())])
        world.tick(60)
        self.schedule(world, engine, done)
        self.assertEqual(len(calls), 1, "not again within half of 300 s")
        world.tick(100)
        self.schedule(world, engine, done)
        self.assertEqual(len(calls), 2)

    def test_a_daemon_pass_starts_the_warm_up(self):
        world, engine, calls, done = self.rig()
        engine.run_pass()
        self.assertTrue(done.wait(2))
        self.assertEqual(calls, [sorted(world.sessions.values())])

    def test_it_does_nothing_without_a_warmer_or_with_the_cache_off(self):
        for kwargs in ({"warmer": False}, {"ttl": 0}):
            with self.subTest(kwargs=kwargs):
                world, engine, calls, done = self.rig(**kwargs)
                self.schedule(world, engine, done)
                self.assertEqual(calls, [])

    def test_a_failing_warmer_never_breaks_the_pass(self):
        warm = sb.make_judge_warmer({"opencode": None, "policy": {"cache_seconds": 300}}, subprocess.run, time.time)
        with captured() as (out, err):
            warm(["ses_x"])  # no opencode configured: the judge cannot be built, and that is only reported
        self.assertIn("skipped", err.getvalue())


class TestPaneProgramBySymlink(Base):
    """A pane runs the resolved path of a binary the config names by its stable link: the same program."""

    def setUp(self):
        super().setUp()
        self.real = self.home / "Cellar" / "opencode" / "2.0.22" / "bin" / "opencode"
        self.real.parent.mkdir(parents=True)
        self.real.write_text("#!/bin/sh\n")
        self.link = self.home / "opt" / "bin" / "opencode"
        self.link.parent.mkdir(parents=True)
        os.symlink(str(self.real), str(self.link))

    def test_runs_program_compares_by_realpath_on_both_sides(self):
        spaced = self.home / "Application Support" / "bin" / "opencode"
        spaced.parent.mkdir(parents=True)
        spaced.write_text("#!/bin/sh\n")
        spaced_link = self.home / "opt" / "bin" / "opencode-spaced"
        os.symlink(str(spaced), str(spaced_link))
        other = str(self.home / "other" / "opencode")
        for cmdline, exe, expected in (
                (str(self.real) + " -s ses_1", str(self.link), True),
                (str(self.link) + " -s ses_1", str(self.real), True),
                (str(self.real), str(self.link), True),
                (str(self.link), str(self.link), True),
                (str(spaced) + " -s ses_1", str(spaced_link), True),
                (other + " -s ses_1", str(self.link), False),
                (str(self.real) + "-v1 -s ses_1", str(self.link), False),
                ("-zsh", str(self.link), False),
                (None, str(self.link), False)):
            with self.subTest(cmdline=cmdline, exe=exe):
                self.assertEqual(sb.runs_program(cmdline, exe), expected)

    def program(self, name, version, directory):
        path = Path(directory) / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#!/bin/sh\n[ \"$1\" = --version ] && echo %r\nexit 0\n" % version)
        path.chmod(0o755)
        return path

    def test_a_pane_started_with_the_bare_command_is_the_configured_program_when_it_resolves_to_it(self):
        configured = self.program("opencode", "opencode 2.0.22", self.home / "Cellar" / "bin")
        link_dir = self.home / "brew" / "bin"
        link_dir.mkdir(parents=True)
        os.symlink(str(configured), str(link_dir / "opencode"))
        other_dir = self.home / "other" / "bin"
        self.program("opencode", "opencode 9.9.9", other_dir)
        copy_dir = self.home / "copy" / "bin"
        self.program("opencode", "opencode 2.0.22", copy_dir)
        self.program("node", "opencode 2.0.22", self.home / "node" / "bin")                 # another name, same --version text
        for label, path, exe, cmdline, expected in (
                ("bare name through a symlink, configured by the link", str(link_dir), str(link_dir / "opencode"),
                 "opencode -s ses_x", True),
                ("bare name, configured by the real file", str(link_dir), str(configured), "opencode -s ses_x", True),
                ("bare name alone", str(link_dir), str(configured), "opencode", True),
                ("absolute and equal (unchanged)", "", str(configured), str(configured) + " -s ses_x", True),
                ("a genuinely different opencode on the path", str(other_dir), str(configured), "opencode -s ses_x", False),
                ("a copy with the same version", str(copy_dir), str(configured), "opencode -s ses_x", True),
                ("a bare name that is not on the path", str(self.home / "empty"), str(configured), "opencode -s ses_x", False),
                ("a shell", "/bin:/usr/bin", str(configured), "zsh", False),
                ("a login shell", "/bin:/usr/bin", str(configured), "-zsh", False),
                ("another program with the same version text", str(self.home / "node" / "bin"), str(configured),
                 "node app.js", False),
                ("a relative path", str(link_dir), str(configured), "./opencode -s x", False),
                ("nothing", str(link_dir), str(configured), None, False)):
            with self.subTest(label):
                with mock.patch.dict(os.environ, {"PATH": path}):
                    self.assertEqual(sb.runs_program(cmdline, exe), expected)

    def test_the_version_is_asked_for_once_per_file_and_never_blocks(self):
        one = self.program("opencode", "opencode 1", self.home / "v" / "bin")
        sb._VERSIONS.clear()
        calls = []
        real = sb.subprocess.run

        def counting(argv, **kwargs):
            calls.append(list(argv))
            return real(argv, **kwargs)
        with mock.patch.object(sb.subprocess, "run", counting):
            self.assertEqual((sb.program_version(str(one)), sb.program_version(str(one))), ("opencode 1", "opencode 1"))
            self.assertEqual(len(calls), 1)
            slow = self.program("slow", "x", self.home / "s" / "bin")
            slow.write_text("#!/bin/sh\nsleep 30\n")
            with mock.patch.object(sb, "PROGRAM_VERSION_SECONDS", 0.3):
                self.assertIsNone(sb.program_version(str(slow)))                           # bounded, and undecided is held
        self.assertIsNone(sb.program_version(str(self.home / "missing")))

    def test_a_cos_pane_launched_with_the_bare_command_is_not_held_but_a_different_opencode_is(self):
        world = World(self, agents=("platform",))
        engine, pane, session = world.engine, world.panes["platform"], world.sessions["platform"]
        world.herdr.panes[pane]["program"] = "opencode -s %s" % session
        with mock.patch.object(sb.shutil, "which", return_value=FAKE_OPENCODE):
            self.assertFalse(engine.discover(world.clock.now()).agents["platform"].wrong_program)
            self.assertIsNone(sb.pane_problem(engine, pane, session))
        with mock.patch.object(sb.shutil, "which", return_value="/elsewhere/bin/opencode"), \
                mock.patch.object(sb, "program_version", lambda path: "opencode 9" if "elsewhere" in path else "opencode 2"):
            seen = engine.discover(world.clock.now()).agents["platform"]
            self.assertTrue(seen.wrong_program)
            self.assertIn("runs a different opencode", seen.problem)

    def test_a_pane_on_the_resolved_path_is_not_wrong_for_discovery_or_for_launch_verification(self):
        world = World(self, agents=("platform",))
        engine, pane, session = world.engine, world.panes["platform"], world.sessions["platform"]
        engine.executable = str(self.link)
        world.herdr.panes[pane]["program"] = "%s -s %s" % (self.real, session)
        self.assertIsNone(sb.pane_problem(engine, pane, session))
        self.assertFalse(engine.discover(world.clock.now()).agents["platform"].wrong_program)
        engine.executable = str(self.real)
        world.herdr.panes[pane]["program"] = "%s -s %s" % (self.link, session)
        self.assertIsNone(sb.pane_problem(engine, pane, session))
        self.assertFalse(engine.discover(world.clock.now()).agents["platform"].wrong_program)

    def test_another_binary_is_still_a_wrong_program(self):
        world = World(self, agents=("platform",))
        engine, pane, session = world.engine, world.panes["platform"], world.sessions["platform"]
        engine.executable = str(self.link)
        world.herdr.panes[pane]["program"] = "%s -s %s" % (self.home / "other" / "opencode", session)
        self.assertIn("not the configured v2", sb.pane_problem(engine, pane, session))
        self.assertTrue(engine.discover(world.clock.now()).agents["platform"].wrong_program)


class TestSpotlightGuard(Base):
    """Ask #438: an hourly background check that the code and temp folders are still kept out of Spotlight; read-only, no process in a normal pass."""

    def setUp(self):
        super().setUp()
        self.dirs = []
        for name in ("code", "tmp"):
            folder = self.home / name
            folder.mkdir()
            (folder / "a.txt").write_text("x")
            self.dirs.append(str(folder))
        self.world = World(self, agents=("coder",), config={})
        self.world.add_agent("cos", fleet={"role": "chief-of-staff"})
        self.engine = self.world.engine
        self.engine.config["spotlight_guard"] = {"folders": list(self.dirs)}
        self.engine.discover(self.world.clock.now())
        self.sg = sb.load_module("spotlight_guard")
        self.counts = {}
        self.calls = []
        self.fail = [None]
        self.block = [None]

        def runner(argv, **kwargs):
            self.calls.append(list(argv))
            if self.block[0] is not None:
                self.block[0].wait(30)
            if self.fail[0] is not None:
                if isinstance(self.fail[0], str):
                    return subprocess.CompletedProcess(argv, 0, self.fail[0], "")
                raise self.fail[0]
            return subprocess.CompletedProcess(argv, 0, "2026-01-01 locale noise\n%d\n" % self.counts.get(argv[2], 0), "locale noise")
        self.engine.spotlight_runner = runner

    def source(self):
        return next(s for s in self.engine.sources if isinstance(s, sb.SpotlightFacts))

    def wakes(self):
        found, problems = self.engine.collect_facts()
        self.assertEqual(problems, [])
        return [f for f in found if f.kind == "spotlight"]

    def round(self, **counts):
        """One hourly check, finished and applied. Counts by folder index (code=0, tmp=1)."""
        self.counts = {self.dirs[int(k[1:])]: v for k, v in counts.items()}
        self.world.tick(3601)
        self.wakes()                                   # the pass starts the check
        thread = self.source().thread
        if thread is not None:
            thread.join(10)
        return self.wakes()                            # the next pass collects what it found

    def lines(self):
        cfg = self.sg.settings(self.engine.config.get("spotlight_guard"))
        return self.sg.status_lines(cfg, self.sg.load(self.world.state), self.world.clock.now())

    def test_s1_zero_counts_show_both_folders_as_excluded(self):
        self.round(f0=0, f1=0)
        lines = self.lines()
        self.assertEqual(len(lines), 2)
        self.assertTrue(all("excluded from Spotlight" in line for line in lines), lines)
        self.assertFalse(any("WARN" in line for line in lines))

    def test_s2_a_nonzero_count_on_two_checks_in_a_row_warns_naming_folder_and_count(self):
        self.round(f0=120, f1=0)
        self.round(f0=120, f1=0)
        warns = [line for line in self.lines() if "WARN" in line]
        self.assertEqual(len(warns), 1)
        self.assertIn(self.dirs[0], warns[0])
        self.assertIn("120", warns[0])
        self.assertNotIn(self.dirs[1], warns[0])

    def test_s3_one_nonzero_count_then_zero_sends_no_wake_and_no_warning(self):
        self.assertEqual(self.round(f0=120, f1=0), [])
        self.assertEqual(self.round(f0=0, f1=0), [])
        self.assertFalse(any("WARN" in line for line in self.lines()))
        self.assertEqual([e for e in self.world.audit() if e["event"] == "spotlight.lost"], [])

    def test_s4_one_wake_per_episode(self):
        keys = set()
        for counts in [120] * 5 + [0] * 2 + [90] * 3:
            for fact in self.round(f0=counts, f1=0):
                keys.add(fact.key)
        self.assertEqual(len(keys), 2, keys)
        self.assertEqual(len([e for e in self.world.audit() if e["event"] == "spotlight.lost"]), 2)
        self.assertEqual(len([e for e in self.world.audit() if e["event"] == "spotlight.recovered"]), 1)

    def real_pass_round(self, **counts):
        """One hourly check through the engine's REAL pass (fact collection, batching, delivery); returns the reports of the two passes."""
        self.counts = {self.dirs[int(k[1:])]: v for k, v in counts.items()}
        self.world.tick(3601)
        first = self.engine.run_pass()
        self.source().thread.join(10)
        return [first, self.engine.run_pass()]

    def spotlight_sends(self):
        return [a for a in self.world.admissions("cos") if any(str(k).startswith("spotlight.lost:") for k in a["keys"])]

    def test_the_real_batching_path_delivers_the_wake_once_after_the_wait(self):
        self.real_pass_round(f0=120, f1=0)
        self.real_pass_round(f0=120, f1=0)                  # the second nonzero check begins the episode: the fact is pending, batching waits
        self.assertEqual(self.spotlight_sends(), [])
        self.world.tick(30)
        self.assertIn("cos", self.engine.run_pass()["waiting"], "the fact is still pending 30 s on: it is held by the 90 s wait")
        self.world.tick(70)
        report = self.engine.run_pass()
        self.assertEqual(len(self.spotlight_sends()), 1, report)
        for _ in range(5):
            self.world.tick(30)
            self.engine.run_pass()
        self.assertEqual(len(self.spotlight_sends()), 1, "delivered once: the stable key is deduplicated on every later pass")

    def test_a_restart_between_the_alarm_and_its_delivery_still_delivers_once(self):
        self.real_pass_round(f0=120, f1=0)
        self.real_pass_round(f0=120, f1=0)
        self.assertEqual(self.spotlight_sends(), [])
        index = next(i for i, source in enumerate(self.engine.sources) if isinstance(source, sb.SpotlightFacts))
        fresh = sb.SpotlightFacts()
        fresh.bind(self.engine)
        fresh.started = self.world.clock.now()              # a restart has just run its check: nothing new to find
        self.engine.sources[index] = fresh
        self.world.tick(100)
        self.engine.run_pass()
        self.assertEqual(len(self.spotlight_sends()), 1, "the open episode was restored from the file and its fact is pending again")
        self.world.tick(30)
        self.engine.run_pass()
        self.assertEqual(len(self.spotlight_sends()), 1)

    def test_a_damaged_state_file_never_reaches_a_wake_or_a_line_nor_breaks_the_pass(self):
        folder = self.dirs[0]
        Path(self.world.state, "spotlight-guard.json").write_text(json.dumps({"folders": {
            folder: {"state": "indexed", "count": "\x1b[31mevil", "streak": 2, "episode": 1.0},
            self.dirs[1]: {"state": "indexed", "count": 5, "streak": 2, "episode": float("inf")},
            "/not/guarded": {"state": "indexed", "count": 5, "streak": 2, "episode": 1.0}}, "checked_at": 1.0}))
        fresh = sb.SpotlightFacts()
        fresh.bind(self.engine)
        facts = fresh()
        self.assertEqual(len(facts), 1, "only the guarded folder with a sane episode wakes; an unguarded folder and an infinite episode wake nobody")
        self.assertNotIn("\x1b", facts[0].summary)
        self.assertIn("some entries", facts[0].summary)
        cfg = self.sg.settings(self.engine.config.get("spotlight_guard"))
        lines = self.sg.status_lines(cfg, self.sg.load(self.world.state), 1.0)
        self.assertFalse(any("\x1b" in line for line in lines), lines)

    def test_s5_a_normal_pass_starts_nothing_and_a_slow_tool_never_delays_it(self):
        gate = threading.Event()
        self.block[0] = gate
        self.addCleanup(gate.set)
        started = time.monotonic()
        self.world.tick(1)
        self.wakes()                                   # the first pass starts the check on a thread and returns at once
        for _ in range(10):
            self.world.tick(60)
            self.wakes()
        self.assertLess(time.monotonic() - started, 5, "ten passes beside a tool that blocks for 30 s")
        self.assertTrue(self.source().thread.is_alive(), "the tool is still blocked: the passes did not wait for it")
        for _ in range(100):
            if self.calls:
                break
            time.sleep(0.05)
        self.assertEqual(len(self.calls), 1, "only the first folder has been asked: the passes started no process of their own")
        gate.set()
        self.source().thread.join(10)

    def test_a_restart_restores_an_open_episode_and_no_second_wake_begins(self):
        self.round(f0=120, f1=0)
        self.round(f0=120, f1=0)
        fresh = sb.SpotlightFacts()
        fresh.bind(self.engine)
        fresh.done = self.sg.check_all(self.dirs, self.engine.spotlight_runner)
        facts = fresh()
        self.assertEqual(len([e for e in self.world.audit() if e["event"] == "spotlight.lost"]), 1, "the episode was restored from the file")
        self.assertEqual(len({f.key for f in facts}), 1)

    def test_no_chief_of_staff_means_no_wake_but_the_warning_shows(self):
        self.engine.discovery.agents.pop("cos", None)
        self.assertEqual(self.round(f0=120, f1=0), [])
        self.assertEqual(self.round(f0=120, f1=0), [])
        self.assertTrue(any("WARN" in line for line in self.lines()))

    def test_a_guard_that_is_off_makes_no_fact_and_starts_nothing(self):
        self.engine.config["spotlight_guard"] = False
        self.world.tick(3601)
        self.assertEqual(self.wakes(), [])
        self.assertEqual(self.calls, [])

    def test_a_failing_tool_exit_is_unknown(self):
        self.engine.spotlight_runner = lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "0\n", "")
        self.round()
        self.assertTrue(all("unknown" in line for line in self.lines()), self.lines())

    def test_a_bad_spotlight_guard_value_is_a_config_error_at_load(self):
        for bad in ({"folders": ["/work/../etc"]}, {"folders": ["relative/dir"]}, {"enabled": "yes"}, 5):
            self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "spotlight_guard": bad})
            with self.assertRaises(sb.ConfigError) as caught:
                sb.load_config()
            self.assertIn("spotlight_guard", str(caught.exception))

    def test_a_control_character_in_a_folder_name_never_reaches_a_line(self):
        cfg = {"folders": ["/work/a\x1b[31mb"]}
        self.assertNotIn("\x1b", self.sg.status_lines(cfg, None, 0)[0])
        self.assertNotIn("\x1b", self.sg.wake_text("/work/a\x1b[31mb", 3, "fleet-switchboard"))

    def test_s6_a_missing_or_empty_folder_is_not_checked(self):
        empty = self.home / "empty"
        empty.mkdir()
        self.engine.config["spotlight_guard"] = {"folders": [str(self.home / "nope"), str(empty)]}
        self.round()
        lines = self.lines()
        self.assertEqual(len(lines), 2)
        self.assertTrue(all("not checked" in line for line in lines), lines)
        self.assertFalse(any("excluded" in line for line in lines))
        self.assertEqual(self.calls, [], "nothing to ask about")

    def test_s7_a_missing_tool_a_timeout_and_odd_output_are_unknown(self):
        for failure in (FileNotFoundError("mdfind"), subprocess.TimeoutExpired("mdfind", 5), "a count of zero, honestly\n"):
            self.fail[0] = failure
            self.assertEqual(self.round(), [])
            self.assertEqual(self.round(), [])
            lines = self.lines()
            self.assertTrue(all("unknown" in line for line in lines), (failure, lines))
            self.assertFalse(any("WARN" in line or "excluded" in line for line in lines))

    def test_s8_it_changes_no_setting_and_writes_only_its_own_file(self):
        before = {d: sorted(os.listdir(d)) for d in self.dirs}
        for _ in range(3):
            self.round(f0=0, f1=0)
        self.assertEqual({d: sorted(os.listdir(d)) for d in self.dirs}, before)
        self.assertIn("spotlight-guard.json", os.listdir(self.world.state))
        self.assertEqual([n for n in os.listdir(self.world.state) if n.endswith(".tmp")], [], "no leftover temp file")
        self.assertTrue(self.calls and all(call[0] == "mdfind" and "-count" in call and call[1] == "-onlyin" for call in self.calls), self.calls)

    def test_s8b_the_file_is_rewritten_only_when_an_answer_changed(self):
        self.round(f0=0, f1=0)
        path = Path(self.world.state) / "spotlight-guard.json"
        os.utime(path, (1, 1))
        self.round(f0=0, f1=0)
        self.assertEqual(path.stat().st_mtime, 1)
        self.round(f0=7, f1=0)
        self.assertNotEqual(path.stat().st_mtime, 1)

    def test_s9_a_bad_folder_list_is_refused_naming_the_key(self):
        for bad in ({"folders": ["/work/../etc"]}, {"folders": "not a list"}, {"folders": ["relative/dir"]}):
            with self.assertRaises(ValueError) as caught:
                self.sg.validate(bad, "config")
            self.assertIn("spotlight_guard.folders", str(caught.exception))
        self.sg.validate({"folders": ["/work/code"], "enabled": True}, "config")
        self.sg.validate(False, "config")

    def test_the_count_is_the_last_whole_number_line_of_stdout_only(self):
        self.assertEqual(self.sg.parse_count("noise\n0\n"), 0)
        self.assertEqual(self.sg.parse_count("57\n"), 57)
        for odd in ("", "abc\n", "12 files\n", "1\n2x\n"):
            self.assertIsNone(self.sg.parse_count(odd), odd)


class TestMessageTimesDelivery(Base):
    """The REAL send path: a recipient that has not yet taken an earlier message from the same sender on the same issue."""

    def setUp(self):
        super().setUp()
        self.world = World(self, agents=("platform", "coder", "other"), config={"v2_cache_seconds": 0})
        self.world.you("platform")   # a person is typing: the sends are notes, which wait in the inbox until taken

    def send(self, text, issue=7, sender="coder", repo=None):
        return self.world.engine.send(sender, "platform", text, issue, repo)

    def waiting(self):
        return [m["text"] for m in self.world.admissions("platform")]

    def test_s4_the_newer_send_says_it_supersedes_the_waiting_one_and_both_are_delivered(self):
        self.assertTrue(self.send("first text")["sent"])
        self.world.tick(70)
        self.assertTrue(self.send("second text")["sent"])
        first, second = self.waiting()
        self.assertNotIn("supersedes", first.splitlines()[0])
        head = second.splitlines()[0]
        self.assertIn("supersedes 1 earlier message from coder on this issue, still waiting: sent", head)
        self.assertIn("second text", second)
        self.assertIn("first text", first, "the older message was delivered as it was and stays")
        self.assertEqual(len(self.world.admissions("platform")), 2, "N in, N out: nothing cancelled or removed")

    def test_s3_another_sender_or_issue_is_never_marked(self):
        self.send("one")
        self.world.tick(5)
        self.send("two", issue=8)                      # another issue
        self.send("three", issue=7, sender="other")    # another sender
        self.world.tick(5)
        self.assertEqual(sum("supersedes" in text.splitlines()[0] for text in self.waiting()), 0)

    def test_s5_an_older_message_the_recipient_already_took_is_not_waiting_so_nothing_is_marked(self):
        self.send("first")
        self.world.v2.sessions[self.world.sessions["platform"]]["inbox"].clear()   # the recipient took it
        self.world.tick(70)
        self.send("second")
        self.assertNotIn("supersedes", self.waiting()[-1].splitlines()[0])

    def test_an_unreadable_inbox_sends_as_before_with_no_marking(self):
        self.send("first")
        self.world.engine.reads.inbox = lambda *a, **k: (_ for _ in ()).throw(sb.V2Error("unavailable", "down"))
        self.send("second")
        self.assertEqual(len(self.world.admissions("platform")), 2)
        self.assertNotIn("supersedes", self.waiting()[-1].splitlines()[0])

    def test_under_v2_light_nothing_is_read_and_nothing_is_marked(self):
        world = World(self, agents=("platform", "coder"), config={"v2_light": True, "v2_cache_seconds": 900})
        world.you("platform")
        world.engine.send("coder", "platform", "first", 7)
        world.engine.send("coder", "platform", "second", 7)
        self.assertEqual([("supersedes" in m["text"].splitlines()[0]) for m in world.admissions("platform")], [False, False])

    def test_the_metadata_of_a_send_names_its_issue_sender_and_repo(self):
        self.send("first", repo="acme/api")
        (record,) = self.world.v2.sessions[self.world.sessions["platform"]]["inbox"]
        fleet = record["metadata"]["fleet"]
        self.assertEqual((fleet["sender"], fleet["issue"], fleet["repo"]), ("coder", 7, "acme/api"))

    def test_a_waiting_message_carrying_sends_for_two_issues_is_never_named_by_a_later_send_about_one_of_them(self):
        engine = self.world.engine
        discovery = engine.discover(engine.now())
        first = sb.Fact("send:coder:a1", "platform", "send", "text for A", engine.now(), issue=7, batch=False, sender="coder", repo=None)
        second = sb.Fact("send:coder:b1", "platform", "send", "text for B", engine.now(), issue=8, batch=False, sender="coder", repo=None)
        self.assertTrue(engine.send_fact(first, discovery, engine.now(), carried=[second])["sent"])   # ONE waiting message, two issues
        self.world.tick(70)
        self.assertTrue(self.send("newer text for A", issue=7)["sent"])
        mixed, newer = self.waiting()
        self.assertIn("text for A", mixed)
        self.assertIn("text for B", mixed, "the other issue's send is fully shown and untouched")
        self.assertNotIn("superseded", mixed)
        self.assertNotIn("supersedes", newer.splitlines()[0], "the waiting message is not only about issue 7, so it is not named")
        self.assertEqual(sb.Switchboard._send_meta([first, second]), {})
        self.assertEqual(sb.Switchboard._send_meta([first]), {"sender": "coder", "issue": 7})

    def test_s4_a_forged_or_absurd_time_in_the_inbox_never_stops_or_lies_in_a_send(self):   # security finding: gmtime(1e30) raised inside compose
        self.send("first")
        item = self.world.v2.sessions[self.world.sessions["platform"]]["inbox"][0]
        item["time"] = {"created": 1e33}
        self.world.tick(5)
        self.assertTrue(self.send("second")["sent"])
        self.assertNotIn("supersedes", self.waiting()[-1].splitlines()[0], "an implausible time is not shown")
        self.assertEqual(sb.clock_utc(1e30), "??:??Z")
