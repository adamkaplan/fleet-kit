"""fleetkit.floor.liveness: parity with the real functions of bin/host_liveness.py and bin/endpoint_liveness.py."""
from __future__ import annotations

import ast
import itertools
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.floor import liveness as flvq_new  # noqa: E402

flvq_ROOT = Path(__file__).resolve().parents[2]
flvq_HOST = flvq_ROOT / "bin" / "host_liveness.py"
flvq_ENDPOINT = flvq_ROOT / "bin" / "endpoint_liveness.py"


def flvq_extract(path, funcs, consts, patch=None):
    """Exec only the named functions and constants of a legacy file, never the whole module."""
    src = path.read_text(encoding="utf-8")
    if patch:
        src = src.replace(*patch)
    keep = []
    for node in ast.parse(src).body:
        if isinstance(node, ast.FunctionDef) and node.name in funcs:
            keep.append(node)
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 \
                and isinstance(node.targets[0], ast.Name) and node.targets[0].id in consts:
            keep.append(node)
    ns = {"json": json, "os": os, "socket": socket, "subprocess": subprocess, "sys": sys, "time": time,
          "signal": __import__("signal"), "threading": __import__("threading")}
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(path), "exec"), ns)
    return ns


flvq_HOST_REAL = flvq_extract(flvq_HOST, ("_local", "_remote", "default_ask", "check"), ("SSH_SECONDS", "NAME"))
flvq_EP_REAL = flvq_extract(flvq_ENDPOINT, ("has_cloud_record", "unknown", "check", "check_all"), ("LIVENESS_SECONDS",))


class flvq_Done:
    def __init__(self, code, out):
        self.returncode = code
        self.stdout = out


def flvq_reports():
    ok = {"ok": True, "agents": {"problems": [], "list": [
        {"name": "a1", "observation": {}}, {"name": "pending"}, {"observation": {}}, "junk", {"name": "a2", "observation": 1}]}}
    return [json.dumps(ok), json.dumps(dict(ok, ok=False)),
            json.dumps({"ok": True, "agents": {"problems": ["x"], "list": []}}),
            json.dumps({"ok": True, "agents": {"problems": [], "list": []}}),
            json.dumps({"ok": True}), "not json", json.dumps({"agents": {"problems": [], "list": []}})]


def flvq_outcome(call):
    try:
        return ("ok", call())
    except Exception as exc:
        return ("raised", type(exc).__name__ if not isinstance(exc, flvq_new.LivenessRefused) else "RuntimeError", str(exc))


class TestFleetkitFloorLiveness(unittest.TestCase):
    def test_constants_match(self):
        self.assertEqual(flvq_new.SSH_SECONDS, flvq_HOST_REAL["SSH_SECONDS"])
        self.assertEqual(flvq_new.NAME, flvq_HOST_REAL["NAME"])
        self.assertEqual(flvq_new.LIVENESS_SECONDS, flvq_EP_REAL["LIVENESS_SECONDS"])

    def test_remote_names_parity(self):
        for code, out in itertools.product((0, 1, 255), flvq_reports()):
            seen = []

            def runner(cmd, **kw):
                seen.append((cmd, kw))
                return flvq_Done(code, out)
            want = flvq_outcome(lambda: flvq_HOST_REAL["_remote"]("h1", runner))
            got = flvq_outcome(lambda: flvq_new.remote_names("h1", runner))
            self.assertEqual(got, want, (code, out))
            self.assertEqual(seen[0], seen[1])

    def test_remote_refusal_is_a_runtime_error(self):
        with self.assertRaises(RuntimeError):
            flvq_new.remote_names("h1", lambda cmd, **kw: flvq_Done(1, ""))

    def test_local_names(self):
        got = {"whole": True, "agents": {"a": {"session": "s"}, "b": {"session": ""}, "c": "x", "d": {"session": "t"}}}
        self.assertEqual(flvq_new.local_names(got), ["a", "d"])
        with self.assertRaises(flvq_new.LivenessRefused):
            flvq_new.local_names({"whole": False, "agents": {}})

    def test_check_host_grid(self):
        asks = [lambda h, a: ["x", "y"], lambda h, a: ("x",), lambda h, a: {"x"}, lambda h, a: "x",
                lambda h, a: None, lambda h, a: (_ for _ in ()).throw(ValueError("no"))]
        n = 0
        for host, agent, ask in itertools.product(("h1", "h2", "bad host", "", None, "x" * 65), ("x", "y", "zz", "a b"), asks):
            want = flvq_HOST_REAL["check"](host, agent, ask, "h1")
            self.assertEqual(flvq_new.check_host(host, agent, ask, "h1"), want, (host, agent))
            n += 1
        self.assertGreater(n, 100)

    def test_default_ask_parity(self):
        for host, this in itertools.product(("h1", "h2"), ("h1", "h9")):
            want = flvq_HOST_REAL["default_ask"](host, "x", this, lambda h: ["r", h], lambda: ["l"])
            got = flvq_new.default_ask(host, "x", this, lambda h: ["r", h], lambda: ["l"])
            self.assertEqual(got, want)

    def test_default_path_failures_read_the_same(self):
        def boom(host):
            raise flvq_new.LivenessRefused("ssh exited with status 1")
        got = flvq_new.check_host("h2", "x", None, "h1", remote=boom)
        self.assertEqual(got, {"verdict": "unreachable", "why": "the host could not be asked: RuntimeError"})
        self.assertEqual(flvq_new.check_host("h1", "x", None, "h1", remote=boom, local=lambda: ["x"])["verdict"], "alive")
        with self.assertRaises(flvq_new.LivenessUnwired):
            flvq_new.check_host("h1", "x", None, "h1", remote=boom)

    def test_default_local_reader_is_injected_not_assumed(self):
        host = socket.gethostname()
        with self.assertRaises(flvq_new.LivenessUnwired):
            flvq_new.check_host(host, "x", None, host)
        for names, verdict in ((["x"], "alive"), (["y"], "dead")):
            self.assertEqual(flvq_new.check_host(host, "x", None, host, local=lambda n=names: n)["verdict"], verdict)

    def test_endpoint_check_grid(self):
        rows = [None, {}, {"endpoint": ""}, {"endpoint": "e"}, "x"]
        reads = [None, lambda n, lim: True, lambda n, lim: False, lambda n, lim: 1 / 0]
        records = [lambda n: True, lambda n: False, lambda n: 1 / 0]
        for name, row, read, record in itertools.product(("n1", ""), rows, reads, records):
            if read is None:
                read = lambda n, lim: False   # noqa: E731
            want = flvq_EP_REAL["check"](name, row, 3, read, lambda: 12.7, record)
            self.assertEqual(flvq_new.check(name, row, 3, read, lambda: 12.7, record), want)

    def test_has_cloud_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "fleet-switchboard", "cloud"))
            Path(tmp, "fleet-switchboard", "cloud", "w1.json").write_text("{}")
            old = os.environ.get("XDG_STATE_HOME")
            os.environ["XDG_STATE_HOME"] = tmp
            try:
                for name in ("w1", "w2", "", None, "a/b", "../w1"):
                    self.assertEqual(flvq_new.has_cloud_record(name), flvq_EP_REAL["has_cloud_record"](name), name)
                self.assertTrue(flvq_new.has_cloud_record("w1"))
            finally:
                if old is None:
                    del os.environ["XDG_STATE_HOME"]
                else:
                    os.environ["XDG_STATE_HOME"] = old

    def test_check_all_parity_and_timeout(self):
        rows = {"b": {"endpoint": "e"}, "a": {"endpoint": "e"}, "c": {}}
        read = lambda n, lim: n == "a"   # noqa: E731
        rec = lambda n: True   # noqa: E731
        self.assertEqual(flvq_new.check_all(rows, 2, read, lambda: 5, rec), flvq_EP_REAL["check_all"](rows, 2, read, lambda: 5, rec))
        slow = lambda n, lim: time.sleep(0.5) or True   # noqa: E731
        out = flvq_new.check_all({"s": {"endpoint": "e"}}, 0.05, slow, lambda: 5, rec)
        self.assertEqual(out, {"s": {"verdict": "unknown", "why": "no answer within 0.05s"}})

    def test_check_host_lets_an_interrupt_through(self):
        for exc in (KeyboardInterrupt, SystemExit):
            def ask(h, a, exc=exc):
                raise exc()
            with self.assertRaises(exc):
                flvq_new.check_host("h1", "x", ask)

    def test_read_newest_exit_codes_and_kill_at_the_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp, "stub.py")
            script.write_text("import os, sys, time\n"
                              "mode = os.environ.get('FLVQ_MODE')\n"
                              "if mode == 'slow':\n    open(os.environ['FLVQ_PID'], 'w').write(str(os.getpid()))\n    time.sleep(30)\n"
                              "sys.exit(0 if mode == 'ok' else 1)\n")
            keep = {k: os.environ.get(k) for k in ("FLEET_SWITCHBOARD_BIN", "FLVQ_MODE", "FLVQ_PID")}
            os.environ["FLEET_SWITCHBOARD_BIN"] = str(script)
            os.environ["FLVQ_PID"] = str(Path(tmp, "pid"))
            try:
                for mode, want in (("ok", True), ("fail", False)):
                    os.environ["FLVQ_MODE"] = mode
                    self.assertIs(flvq_new.read_newest("n1", 5), want)
                os.environ["FLVQ_MODE"] = "slow"
                self.assertIs(flvq_new.read_newest("n1", 1), False)
                pid = int(Path(tmp, "pid").read_text())
                time.sleep(0.2)
                with self.assertRaises(OSError):
                    os.kill(pid, 0)
            finally:
                for k, v in keep.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v

    def test_detects_drift(self):
        ns = flvq_extract(flvq_ENDPOINT, ("unknown", "has_cloud_record", "check"), ("LIVENESS_SECONDS",),
                          ("no cloud record", "no record"))
        args = ("n", {"endpoint": "e"}, 3, lambda n, lim: True, lambda: 1, lambda n: False)
        self.assertNotEqual(ns["check"](*args), flvq_new.check(*args))


class TestFleetkitFloorLivenessHygiene(unittest.TestCase):
    def test_imports_only_stdlib_and_no_private_reads(self):
        text = (flvq_ROOT / "fleetkit" / "floor" / "liveness.py").read_text(encoding="utf-8")
        std = getattr(sys, "stdlib_module_names", None)
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                mods = [node.module or ""]
            else:
                continue
            for mod in mods:
                if std is not None:
                    self.assertIn(mod.split(".")[0], std)
        for bad in ("password", "token", "logging"):
            self.assertIsNone(re.search(r"\b%s\b" % bad, text), bad)

    def test_docstring_names_the_refusal(self):
        self.assertIn("LivenessRefused (a RuntimeError)", flvq_new.remote_names.__doc__)


if __name__ == "__main__":
    unittest.main()
