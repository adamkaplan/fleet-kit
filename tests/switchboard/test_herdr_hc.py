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
            if argv[0] == "/usr/bin/hc":
                return SimpleNamespace(returncode=0, stdout=json.dumps([{"id": "p1", "cmdline": "x"}]), stderr="")
            return SimpleNamespace(returncode=0, stdout=json.dumps({"result": {
                "tabs": [1], "agent": {"a": 1},
                "process_info": {"foreground_processes": [{"name": "x"}]}}}), stderr="")
        reads = ((lambda c: c.tab_list(), False), (lambda c: c.agent_get("p1"), True), (lambda c: c.pane_process_info("p1"), True))
        for hc_bad in (False, True):
            for read, via_hc in reads:
                run.calls, run.hc_bad = [], hc_bad
                with mock.patch.object(sb.shutil, "which", lambda n: "/usr/bin/hc"):
                    c = sb.HerdrClient("herdr", runner=run)
                    with mock.patch.object(sb.sys, "stderr", mock.MagicMock()):
                        self.assertTrue(read(c))
                want = ["/usr/bin/hc"] if via_hc and not hc_bad else (["/usr/bin/hc", "herdr"] if via_hc else ["herdr"])
                self.assertEqual(run.calls, want)
        run.calls, run.hc_bad = [], True
        with mock.patch.object(sb.shutil, "which", lambda n: None):
            c = sb.HerdrClient("herdr", runner=run)
            self.assertTrue(c.tab_list())
        self.assertEqual(run.calls, ["herdr"])


HC = "/usr/bin/hc"


def hc_client(out, socket_exists=False, hc_rc=0, **kw):
    """A client whose hc prints `out` (any text) for every call; herdr never answers."""
    seen = []

    def run(argv, **k):
        seen.append((argv, k.get("env")))
        if argv[0] != HC:
            raise FileNotFoundError(2, "no herdr")
        return SimpleNamespace(returncode=hc_rc, stdout=out if isinstance(out, str) else json.dumps(out), stderr="boom" if hc_rc else "")
    calls = []
    with mock.patch.object(sb.shutil, "which", lambda n: HC if n == "hc" else None):
        c = sb.HerdrClient("herdr", runner=run, socket_path="/nonexistent/herdr.sock",
                           socket_call=lambda *a: calls.append(a) or {"result": {"layout": {"tab_id": "w:1", "root": {"pane_id": "w:1.1"}}}}, **kw)
        c._core_binaries()
    c.seen, c.socket_calls = seen, calls
    return c


class TestHerdrCoreNative(Base):
    def test_launch_via_hc_run_argv_exactly(self):
        c = hc_client({"id": "t3"})
        argv = ["opencode", "-s", "ses_example"]
        self.assertEqual(c.open_tab_running("w", "cos", "/home/user/w", argv, {"K": "secret"}), {"tab_id": "t3", "pane_id": "t3"})
        sent, env = c.seen[0]
        self.assertEqual(sent, [HC, "run", "--json", "--cwd", "/home/user/w", "--label", "name=cos", "--", *argv])
        self.assertNotIn("secret", " ".join(sent))
        self.assertEqual(env["K"], "secret")
        self.assertEqual(c.socket_calls, [])

    def test_launch_falls_back_to_socket(self):
        c = hc_client("", hc_rc=1)
        with mock.patch.object(sb.os.path, "exists", lambda p: True):
            self.assertEqual(c.open_tab_running("w", "cos", "/d", ["x"], {}), {"tab_id": "w:1", "pane_id": "w:1.1"})
        self.assertEqual(len(c.socket_calls), 1)

    def test_launch_both_fail_one_line(self):
        c = hc_client("", hc_rc=1)
        with self.assertRaises(sb.HerdrError) as ctx:
            c.open_tab_running("w", "cos", "/d", ["x"], {})
        msg = str(ctx.exception)
        self.assertNotIn("\n", msg)
        self.assertIn("hc run: boom", msg)
        self.assertIn("legacy socket /nonexistent/herdr.sock: not found", msg)

    def test_ls_list_and_dict_shapes(self):
        row = {"id": "t1", "folder": "/d", "labels": ["k=v"], "argv": ["opencode", "-s", "s1"]}
        for out in ([row], {"terminals": [row]}, {"result": {"items": [row]}}):
            got = hc_client(out).agent_list()
            self.assertEqual((got[0]["pane_id"], got[0]["cwd"], got[0]["labels"]), ("t1", "/d", {"k": "v"}))
            self.assertEqual(hc_client(out).pane_process_info("t1")[0]["cmdline"], "opencode -s s1")
            self.assertEqual(hc_client(out).agent_get("t1")["pane_id"], "t1")

    def test_garbage_names_first_120_chars(self):
        text = "x" * 300
        with self.assertRaises(sb.HerdrError) as ctx:
            hc_client(text).agent_list()
        self.assertIn("x" * 100, str(ctx.exception))
        self.assertNotIn("x" * 121, str(ctx.exception))

    def test_no_program_information_invents_none(self):
        with self.assertRaises(sb.HerdrError):
            hc_client([{"id": "t1"}]).pane_process_info("t1")

    def test_read_uses_hc_read(self):
        c = hc_client("screen text")
        self.assertEqual(c.pane_read_visible("t3", 5), "screen text")
        self.assertEqual(c.seen[0][0], [HC, "read", "t3", "--lines", "5"])

    def test_whitelist_unchanged(self):
        self.assertEqual(sb.HerdrClient.SOCKET_METHODS, ("layout.apply",))

    def test_hc_run_without_terminal_id_never_launches_twice(self):
        for out in ('{"ok": true}', ""):
            c = hc_client(out)
            with mock.patch.object(sb.os.path, "exists", lambda p: True):
                with self.assertRaises(sb.HerdrError):
                    c.open_tab_running("w", "cos", "/d", ["x"], {})
            self.assertEqual(c.socket_calls, [])

    def test_fallback_is_noted_on_stderr(self):
        c = hc_client("", hc_rc=1)
        err = io.StringIO()
        with mock.patch.object(sb.os.path, "exists", lambda p: True), mock.patch.object(sb.sys, "stderr", err):
            c.open_tab_running("w", "cos", "/d", ["x"], {})
        self.assertIn("hc run failed", err.getvalue())


class TestHerdrCoreClose(Base):
    def _client(self, listed, app="/usr/bin/herdr-app"):
        calls = []

        def run(argv, **kw):
            calls.append(argv)
            if argv[1:3] == ["ls", "--json"]:
                return SimpleNamespace(returncode=0, stdout=json.dumps([{"id": t} for t in listed]), stderr="")
            return SimpleNamespace(returncode=0, stdout="{}", stderr="")
        which = {"hc": "/usr/bin/hc", "herdr-app": app}
        with mock.patch.object(sb.shutil, "which", lambda n: which.get(n)):
            c = sb.HerdrClient("herdr", runner=run)
            c._core_binaries()
            return c, calls, which

    def test_retire_kills_only_the_recorded_hc_terminal(self):
        c, calls, which = self._client(["t1", "t2"])
        with mock.patch.object(sb.shutil, "which", lambda n: which.get(n)):
            c.pane_close("t1")
        kills = [a for a in calls if "terminal.kill" in a]
        self.assertEqual(kills, [["/usr/bin/herdr-app", "do", "terminal.kill", "--terminal", "t1"]])
        self.assertNotIn(["herdr", "pane", "close", "t1"], calls)

    def test_no_herdr_app_reports_one_line_and_closes_nothing(self):
        c, calls, which = self._client(["t1"], app=None)
        with mock.patch.object(sb.shutil, "which", lambda n: which.get(n)):
            with self.assertRaises(sb.HerdrError) as ctx:
                c.pane_close("t1")
        self.assertIn("retire: cannot close terminal t1: no herdr-app on PATH", str(ctx.exception.detail))
        self.assertFalse([a for a in calls if a[1:2] == ["pane"] or "terminal.kill" in a])

    def test_a_terminal_hc_does_not_list_uses_the_legacy_close(self):
        c, calls, which = self._client(["other"])
        with mock.patch.object(sb.shutil, "which", lambda n: which.get(n)):
            c.pane_close("p9")
        self.assertIn(["herdr", "pane", "close", "p9"], calls)
        self.assertFalse([a for a in calls if "terminal.kill" in a])

    def test_no_send_or_keys_anywhere(self):
        c, calls, which = self._client(["t1"])
        with mock.patch.object(sb.shutil, "which", lambda n: which.get(n)):
            c.pane_close("t1")
        self.assertFalse([a for a in calls if "send" in a or "keys" in a])

    def test_hc_ls_failure_is_said_then_legacy_close(self):
        calls = []

        def run(argv, **kw):
            calls.append(argv)
            if argv[1:2] == ["ls"]:
                return SimpleNamespace(returncode=1, stdout="", stderr="boom")
            return SimpleNamespace(returncode=0, stdout="{}", stderr="")
        which = {"hc": "/usr/bin/hc", "herdr-app": "/usr/bin/herdr-app"}
        err = io.StringIO()
        with mock.patch.object(sb.shutil, "which", lambda n: which.get(n)), mock.patch.object(sb.sys, "stderr", err):
            sb.HerdrClient("herdr", runner=run).pane_close("t1")
        self.assertIn("hc ls failed", err.getvalue())
        self.assertIn(["herdr", "pane", "close", "t1"], calls)

    def test_tab_close_stays_the_legacy_tab_close(self):
        c, calls, which = self._client(["t1"])
        with mock.patch.object(sb.shutil, "which", lambda n: which.get(n)):
            c.tab_close("t1")
        self.assertIn(["herdr", "tab", "close", "t1"], calls)
        self.assertFalse([a for a in calls if "terminal.kill" in a])
