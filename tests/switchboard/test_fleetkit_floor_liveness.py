"""fleetkit.floor.liveness and the bin/host_liveness.py and bin/endpoint_liveness.py wrappers: the answers are pinned by
golden/host-liveness.json, generated from the bodies that stood in bin/ before the cutover (p3-cutover-host-liveness)."""
from __future__ import annotations

import ast
import importlib.util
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
flvq_GOLDEN = Path(__file__).resolve().parent / "golden" / "host-liveness.json"


def flvq_load(name):
    spec = importlib.util.spec_from_file_location("flvq_bin_" + name, str(flvq_ROOT / "bin" / (name + ".py")))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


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
        return ["ok", call()]
    except Exception as exc:
        return ["raised", "RuntimeError" if isinstance(exc, RuntimeError) else type(exc).__name__, str(exc)]


def flvq_raise(exc):
    raise exc


def flvq_compute(host, ep):
    """Every answer of the public functions of the two bin modules over the input tables, as JSON-able data. `host` and `ep` carry
    `_remote`, `default_ask`, `check` and `has_cloud_record`, `check`, `check_all`."""
    out = {"remote": {}, "check": {}, "default_ask": {}, "endpoint_check": {}, "has_cloud_record": {}, "check_all": None}
    reports = flvq_reports()
    for code, (i, rep) in itertools.product((0, 1, 255), enumerate(reports)):
        seen = []

        def runner(cmd, **kw):
            seen.append([cmd, sorted(kw)])
            return flvq_Done(code, rep)
        out["remote"]["%d/%d" % (code, i)] = [flvq_outcome(lambda: host._remote("h1", runner)), seen]
    asks = {"list": lambda h, a: ["x", "y"], "tuple": lambda h, a: ("x",), "set": lambda h, a: {"x"}, "str": lambda h, a: "x",
            "none": lambda h, a: None, "raises": lambda h, a: flvq_raise(ValueError("no"))}
    for hst, agent, ask in itertools.product(("h1", "h2", "bad host", "", None, "x" * 65), ("x", "y", "zz", "a b"), asks):
        out["check"]["%s|%s|%s" % (hst, agent, ask)] = host.check(hst, agent, asks[ask], "h1")
    for hst, this in itertools.product(("h1", "h2"), ("h1", "h9")):
        out["default_ask"]["%s|%s" % (hst, this)] = host.default_ask(hst, "x", this, lambda h: ["r", h], lambda: ["l"])
    rows = {"none": None, "empty": {}, "blank": {"endpoint": ""}, "e": {"endpoint": "e"}, "str": "x"}
    reads = {"true": lambda n, lim: True, "false": lambda n, lim: False, "raises": lambda n, lim: 1 / 0}
    records = {"yes": lambda n: True, "no": lambda n: False, "raises": lambda n: 1 / 0}
    for name, row, read, record in itertools.product(("n1", ""), rows, reads, records):
        out["endpoint_check"]["%s|%s|%s|%s" % (name, row, read, record)] = ep.check(name, rows[row], 3, reads[read], lambda: 12.7, records[record])
    with tempfile.TemporaryDirectory() as tmp:
        os.makedirs(os.path.join(tmp, "fleet-switchboard", "cloud"))
        Path(tmp, "fleet-switchboard", "cloud", "w1.json").write_text("{}")
        old = os.environ.get("XDG_STATE_HOME")
        os.environ["XDG_STATE_HOME"] = tmp
        try:
            for name in ("w1", "w2", "", None, "a/b", "../w1"):
                out["has_cloud_record"][repr(name)] = ep.has_cloud_record(name)
        finally:
            if old is None:
                del os.environ["XDG_STATE_HOME"]
            else:
                os.environ["XDG_STATE_HOME"] = old
    many = {"b": {"endpoint": "e"}, "a": {"endpoint": "e"}, "c": {}}
    out["check_all"] = ep.check_all(many, 2, lambda n, lim: n == "a", lambda: 5, lambda n: True)
    return out


class TestFleetkitFloorLiveness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.host = flvq_load("host_liveness")
        cls.ep = flvq_load("endpoint_liveness")

    def test_wrappers_answer_as_the_golden_file(self):
        want = json.loads(flvq_GOLDEN.read_text(encoding="utf-8"))
        got = json.loads(json.dumps(flvq_compute(self.host, self.ep)))
        for section in want:
            self.assertEqual(got[section], want[section], section)
        self.assertGreater(len(want["check"]), 100)

    def test_golden_file_is_deterministic_and_has_every_section(self):
        want = json.loads(flvq_GOLDEN.read_text(encoding="utf-8"))
        self.assertEqual(sorted(want), ["check", "check_all", "default_ask", "endpoint_check", "has_cloud_record", "remote"])
        self.assertIn("alive", {v["verdict"] for v in want["check"].values()})
        self.assertIn("dead", {v["verdict"] for v in want["check"].values()})

    def test_constants_match(self):
        self.assertEqual(flvq_new.SSH_SECONDS, self.host.SSH_SECONDS)
        self.assertEqual(flvq_new.NAME, self.host.NAME)
        self.assertEqual(flvq_new.LIVENESS_SECONDS, self.ep.LIVENESS_SECONDS)

    def test_the_wrappers_hold_no_body(self):
        for name in ("host_liveness", "endpoint_liveness"):
            text = (flvq_ROOT / "bin" / (name + ".py")).read_text(encoding="utf-8")
            self.assertNotIn("_legacy_", text)
            self.assertNotIn("capture_output", text)
            self.assertNotIn("json.loads", text)

    def test_a_missing_fleetkit_fails_loudly_naming_the_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            bindir = Path(tmp, "bin")
            bindir.mkdir()
            for name in ("host_liveness.py", "endpoint_liveness.py"):
                (bindir / name).write_text((flvq_ROOT / "bin" / name).read_text(encoding="utf-8"), encoding="utf-8")
            code = ("import sys; sys.path.insert(0, %r)\nimport host_liveness, endpoint_liveness\n"
                    "for fn in (lambda: host_liveness.check('h1', 'a', ask=lambda h, a: []), lambda: endpoint_liveness.unknown('x')):\n"
                    "    try:\n        fn()\n    except ImportError as e:\n        print('IMPORTERROR', e)\n"
                    "    else:\n        print('NOERROR')\n" % str(bindir))
            done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=tmp)
            self.assertEqual(done.stdout.count("IMPORTERROR"), 2, done.stdout + done.stderr)
            self.assertIn("fleetkit", done.stdout)

    def test_remote_names_golden_command_is_an_ssh_read(self):
        want = json.loads(flvq_GOLDEN.read_text(encoding="utf-8"))
        cmd = want["remote"]["0/0"][1][0][0]
        self.assertEqual(cmd[0], "ssh")
        self.assertEqual(cmd[-3:], ["fleet-switchboard", "status", "--json"])

    def test_remote_refusal_is_a_runtime_error(self):
        with self.assertRaises(RuntimeError):
            flvq_new.remote_names("h1", lambda cmd, **kw: flvq_Done(1, ""))

    def test_local_names(self):
        got = {"whole": True, "agents": {"a": {"session": "s"}, "b": {"session": ""}, "c": "x", "d": {"session": "t"}}}
        self.assertEqual(flvq_new.local_names(got), ["a", "d"])
        with self.assertRaises(flvq_new.LivenessRefused):
            flvq_new.local_names({"whole": False, "agents": {}})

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

    def test_check_all_timeout(self):
        rec = lambda n: True   # noqa: E731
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
