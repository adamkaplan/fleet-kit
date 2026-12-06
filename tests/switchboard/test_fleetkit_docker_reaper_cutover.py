"""Cutover of bin/switchboard/docker_reaper.py to fleetkit.switchboard.docker_reaper (fk-t82): the wrappers, the legacy fallback, the write path."""
from __future__ import annotations

import ast
import io
import json
import re
import subprocess
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

DRC_ROOT = Path(__file__).resolve().parents[2]
DRC_CID = "a" * 64
DRC_NAMES = ("DOCKER_LABEL_OWNER", "DOCKER_LABEL_EXPIRES", "DOCKER_REAP_TIMEOUT", "_DOCKER_LIST_IDS", "_DOCKER_RUNNING_IDS", "_DOCKER_REMOVE", "_DOCKER_ID",
             "DOCKER_EPOCH_MIN", "DOCKER_INSPECT_CHUNK", "_FLEETKIT_DOCKER_REAPER", "_fleetkit_docker_reaper", "_fleetkit_docker_note", "_via_fleetkit_docker",
             "_legacy_docker_run", "_legacy_docker_inspect", "_legacy_docker_labelled", "_legacy_docker_reap",
             "_docker_run", "_docker_inspect", "_docker_labelled", "docker_reap")


class DrcDone:
    def __init__(self, code, out="", err=""):
        self.returncode, self.stdout, self.stderr = code, out, err


def drc_namespace():
    from fleetkit.switchboard import docker_reaper as mine
    text = (DRC_ROOT / "bin" / "switchboard" / "docker_reaper.py").read_text()
    ns = {"re": re, "json": json, "subprocess": subprocess, "_plain": mine._plain, "__file__": str(DRC_ROOT / "bin" / "fleet-switchboard")}
    for node in ast.parse(text).body:
        name = node.name if isinstance(node, ast.FunctionDef) else (
            node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
        if name in DRC_NAMES:
            exec(compile(ast.get_source_segment(text, node), name, "exec"), ns)
    return ns


def drc_runner(calls, fail=False):
    record = {"Id": DRC_CID, "Config": {"Labels": {"fleet.owner": "w1", "fleet.expires": "1000000001"}}}

    def run(argv, **opts):
        calls.append(tuple(argv[1:]))
        key = tuple(argv[1:])
        if fail and key[0] == "rm":
            return DrcDone(1, "", "busy")
        if key[0] == "inspect":
            return DrcDone(0, json.dumps([record]))
        if key[:2] == ("ps", "-a"):
            return DrcDone(0, DRC_CID)
        return DrcDone(0, "")
    return run


class DrcBroken:
    """A fleetkit stand-in whose every function raises a non-daemon error."""
    def __getattr__(self, name):
        def boom(*args, **kwargs):
            raise RuntimeError("boom")
        return boom


class DrcDelegates(unittest.TestCase):
    def setUp(self):
        self.ns = drc_namespace()

    def test_the_real_module_is_used_and_agrees_with_legacy(self):
        self.assertEqual(self.ns["_fleetkit_docker_reaper"]().__name__, "fleetkit.switchboard.docker_reaper")
        for apply in (False, True):
            one, two = [], []
            mine = self.ns["docker_reap"]("docker", drc_runner(one), 2000000000, apply)
            old = self.ns["_legacy_docker_reap"]("docker", drc_runner(two), 2000000000, apply)
            self.assertEqual(mine, old)
            self.assertEqual(one, two)
        self.assertEqual(self.ns["docker_reap"]("docker", drc_runner([], True), 2000000000, True),
                         self.ns["_legacy_docker_reap"]("docker", drc_runner([], True), 2000000000, True))

    def test_labelled_and_inspect_agree_with_legacy(self):
        rec = {"Id": DRC_CID, "Config": {"Labels": {"fleet.owner": "o", "fleet.expires": "1000000009"}}}
        self.assertEqual(self.ns["_docker_labelled"]("container", rec), self.ns["_legacy_docker_labelled"]("container", rec))
        self.assertEqual(self.ns["_docker_labelled"]("container", {}), None)
        self.assertEqual(self.ns["_docker_inspect"]("docker", drc_runner([]), "container", [DRC_CID]),
                         self.ns["_legacy_docker_inspect"]("docker", drc_runner([]), "container", [DRC_CID]))

    def test_run_keeps_the_daemons_error(self):
        runner = lambda argv, **opts: DrcDone(3, "", "nope\x1b[0m")
        for fn in ("_docker_run", "_legacy_docker_run"):
            with self.assertRaises(OSError) as ctx:
                self.ns[fn]("docker", runner, ("ps", "-a"))
            self.assertEqual(str(ctx.exception), "docker ps -a: exit 3: nope [0m")

    def test_the_real_part_keeps_the_legacy_bodies_and_the_wrappers(self):
        text = (DRC_ROOT / "bin" / "switchboard" / "docker_reaper.py").read_text()
        for name in ("_legacy_docker_run", "_legacy_docker_inspect", "_legacy_docker_labelled", "_legacy_docker_reap",
                     "_docker_run", "_docker_inspect", "_docker_labelled", "docker_reap"):
            self.assertEqual(len(re.findall(r"(?m)^def %s\(" % name, text)), 1, name)


class DrcFallsBack(unittest.TestCase):
    def setUp(self):
        self.ns = drc_namespace()

    def test_absent_fleetkit_answers_from_legacy_silently(self):
        self.ns["_FLEETKIT_DOCKER_REAPER"][:] = [None]
        calls, err = [], io.StringIO()
        with redirect_stderr(err):
            got = self.ns["docker_reap"]("docker", drc_runner(calls), 2000000000, True)
        self.assertEqual(err.getvalue(), "")
        self.assertEqual([r[1] for r in got["removed"]], [DRC_CID])

    def test_a_pure_failure_is_said_once_and_legacy_answers(self):
        self.ns["_FLEETKIT_DOCKER_REAPER"][:] = [DrcBroken()]
        err = io.StringIO()
        rec = {"Id": DRC_CID, "Config": {"Labels": {"fleet.owner": "o", "fleet.expires": "1000000009"}}}
        with redirect_stderr(err):
            for _ in range(3):
                self.assertEqual(self.ns["_docker_labelled"]("container", rec), (DRC_CID, "o", 1000000009))
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("_docker_labelled failed", lines[0])
        self.assertIn("boom", lines[0])

    def test_a_failed_dry_run_is_answered_by_legacy(self):
        self.ns["_FLEETKIT_DOCKER_REAPER"][:] = [type("DrcOnlyReap", (), {"docker_reap": staticmethod(DrcBroken().docker_reap)})]
        err = io.StringIO()
        with redirect_stderr(err):
            got = self.ns["docker_reap"]("docker", drc_runner([]), 2000000000, False)
        self.assertEqual([r[1] for r in got["removed"]], [DRC_CID])
        self.assertIn("docker_reap failed", err.getvalue())

    def test_a_failed_applying_run_is_never_repeated(self):
        class Late:
            """Removes through the runner, then fails: the legacy body must not run the removal again."""
            @staticmethod
            def docker_reap(docker, runner, now, apply, audit=None, actor="daemon"):
                runner([docker, "rm", "-f", "--", DRC_CID])
                raise RuntimeError("after the write")
        self.ns["_FLEETKIT_DOCKER_REAPER"][:] = [Late]
        calls, err = [], io.StringIO()
        with redirect_stderr(err):
            got = self.ns["docker_reap"]("docker", drc_runner(calls), 2000000000, True)
        self.assertEqual(calls, [("rm", "-f", "--", DRC_CID)])
        self.assertEqual(got["removed"], [])
        self.assertEqual(len(got["errors"]), 1)
        self.assertIn("after the write", got["errors"][0])
        self.assertEqual(len(err.getvalue().splitlines()), 1)

    def test_a_failed_run_becomes_the_daemons_error_and_runs_once(self):
        class Late:
            @staticmethod
            def _docker_run(docker, runner, argv):
                runner([docker] + list(argv))
                raise RuntimeError("late")
        self.ns["_FLEETKIT_DOCKER_REAPER"][:] = [Late]
        calls, err = [], io.StringIO()
        with redirect_stderr(err), self.assertRaises(OSError):
            self.ns["_docker_run"]("docker", drc_runner(calls), ("rm", "-f", "--", DRC_CID))
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(err.getvalue().splitlines()), 1)

    def test_the_daemons_own_errors_pass_through_unnoted(self):
        class Fails:
            @staticmethod
            def _docker_run(docker, runner, argv):
                raise subprocess.TimeoutExpired("docker", 1)
        self.ns["_FLEETKIT_DOCKER_REAPER"][:] = [Fails]
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(subprocess.TimeoutExpired):
            self.ns["_docker_run"]("docker", drc_runner([]), ("ps",))
        self.assertEqual(err.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
