"""HerdrClient prefers herdr-core's `hc` when the binary is the default, and falls back to `herdr`."""
import io
import json
import subprocess
import unittest
from types import SimpleNamespace
from unittest import mock

from support.core import Base
from support.loader import sb

HC_AGENT = {"pane_id": "p1", "name": "cos"}
HERDR_AGENT = {"pane_id": "p2", "name": "worker"}


def reply(agents):
    return SimpleNamespace(returncode=0, stdout=json.dumps({"result": {"agents": agents}}), stderr="")


def runner_for(table):
    """table: binary -> list of agents | 'exit' | 'garbage' | 'timeout' | absent (OSError)."""
    calls = []

    def run(argv, **kw):
        calls.append(argv[0])
        what = table.get(argv[0], "missing")
        if what == "missing":
            raise FileNotFoundError(2, "No such file")
        if what == "timeout":
            raise subprocess.TimeoutExpired(argv, 1)
        if what == "exit":
            return SimpleNamespace(returncode=1, stdout="", stderr="boom")
        if what == "garbage":
            return SimpleNamespace(returncode=0, stdout="not json", stderr="")
        return reply(what)
    run.calls = calls
    return run


def client(table, binary="herdr", hc="/usr/bin/hc"):
    with mock.patch.object(sb.shutil, "which", lambda name: hc if name == "hc" else None):
        c = sb.HerdrClient(binary, runner=runner_for(table))
        c._core_binaries()
    return c


class TestHerdrCore(Base):
    def test_only_hc_answers(self):
        c = client({"/usr/bin/hc": [HC_AGENT]})
        self.assertEqual(c.agent_list(), [HC_AGENT])

    def test_hc_missing_uses_herdr(self):
        c = client({"herdr": [HERDR_AGENT]}, hc=None)
        self.assertEqual(c.agent_list(), [HERDR_AGENT])
        self.assertEqual(set(c.runner.calls), {"herdr"})

    def test_hc_failure_falls_back(self):
        for bad in ("exit", "garbage", "timeout", "missing"):
            c = client({"/usr/bin/hc": bad, "herdr": [HERDR_AGENT]})
            err = io.StringIO()
            with mock.patch.object(sb.sys, "stderr", err):
                self.assertEqual(c.agent_list(), [HERDR_AGENT], bad)
            self.assertIn("/usr/bin/hc", err.getvalue(), bad)

    def test_both_merge_without_duplicates(self):
        c = client({"/usr/bin/hc": [HC_AGENT, HERDR_AGENT], "herdr": [HERDR_AGENT, {"pane_id": "p3"}]})
        self.assertEqual([a["pane_id"] for a in c.agent_list()], ["p1", "p2", "p3"])

    def test_neither_raises_herdr_error(self):
        c = client({"/usr/bin/hc": "exit", "herdr": "garbage"})
        with self.assertRaises(sb.HerdrError):
            c.agent_list()
        with self.assertRaises(sb.HerdrError):
            client({}, hc=None).agent_list()

    def test_configured_binary_untouched(self):
        c = client({"/opt/my-herdr": [HERDR_AGENT], "/usr/bin/hc": [HC_AGENT]}, binary="/opt/my-herdr")
        self.assertEqual(c.agent_list(), [HERDR_AGENT])
        self.assertEqual(set(c.runner.calls), {"/opt/my-herdr"})

    def test_single_reads_stop_at_first_good_and_fall_back(self):
        def run(argv, **kw):
            run.calls.append(argv[0])
            if argv[0] == "/usr/bin/hc" and run.hc_bad:
                return SimpleNamespace(returncode=0, stdout=json.dumps({"result": {}}), stderr="")
            return SimpleNamespace(returncode=0, stdout=json.dumps({"result": {
                "tabs": [1], "agent": {"a": 1},
                "process_info": {"foreground_processes": [{"name": "x"}]}}}), stderr="")
        reads = (lambda c: c.tab_list(), lambda c: c.agent_get("p1"), lambda c: c.pane_process_info("p1"))
        for hc_bad in (False, True):
            for read in reads:
                run.calls, run.hc_bad = [], hc_bad
                with mock.patch.object(sb.shutil, "which", lambda n: "/usr/bin/hc"):
                    c = sb.HerdrClient("herdr", runner=run)
                    with mock.patch.object(sb.sys, "stderr", mock.MagicMock()):
                        self.assertTrue(read(c))
                self.assertEqual(run.calls, ["/usr/bin/hc", "herdr"] if hc_bad else ["/usr/bin/hc"])
        run.calls, run.hc_bad = [], True
        with mock.patch.object(sb.shutil, "which", lambda n: None):
            c = sb.HerdrClient("herdr", runner=run)
            self.assertTrue(c.tab_list())
        self.assertEqual(run.calls, ["herdr"])
