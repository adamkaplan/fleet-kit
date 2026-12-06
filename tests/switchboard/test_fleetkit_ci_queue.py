"""fleetkit.switchboard.ci_queue: parity with the legacy bodies in bin/switchboard/reminders.py (parsed with ast, never
imported), and the daemon's cutover wrappers."""
from __future__ import annotations

import ast
import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import ci_queue as cqx_mine  # noqa: E402

CQX_ROOT = Path(__file__).resolve().parents[2]
CQX_SRC = (CQX_ROOT / "bin" / "switchboard" / "reminders.py").read_text()
CQX_NAMES = ("_ci_time", "_ci_peak", "ci_queue_measure", "ci_queue_lines", "ci_queue_platform_paths", "ci_queue_workflow_jobs")


def cqx_public(name):
    return name.lstrip("_")


def cqx_namespace():
    ns = {"re": __import__("re"), "Path": Path, "datetime": __import__("datetime").datetime}
    tree = ast.parse(CQX_SRC)
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") in ("CI_QUEUE_GATE_FEEDERS",) for t in node.targets):
            exec(compile(ast.Module([node], []), "const", "exec"), ns)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name.startswith("_legacy_") and node.name[len("_legacy_"):] in tuple(n.lstrip("_") for n in CQX_NAMES):
            exec(compile(ast.get_source_segment(CQX_SRC, node), node.name, "exec"), ns)
    # the legacy bodies call each other by their own legacy names
    for name in CQX_NAMES:
        ns[name] = ns["_legacy_" + cqx_public(name)]
    return ns


def cqx_runs():
    base = "2026-01-01T"
    runs = [{"id": 1, "name": "ci", "event": "pull_request", "head_sha": "a1", "created_at": base + "10:00:00Z"},
            {"id": 2, "name": "ci", "event": "pull_request", "head_sha": "a1", "created_at": base + "10:30:00Z", "draft": True},
            {"id": 3, "name": "docs", "event": "push", "head_sha": "b2", "created_at": base + "11:00:00Z"},
            {"id": 4, "name": None, "event": "pull_request", "head_sha": None, "created_at": base + "11:30:00Z"},
            {"id": 5, "name": "ci", "event": "push", "head_sha": "c3", "created_at": "2025-12-01T00:00:00Z"}]
    jobs = {1: [{"name": "test (ubuntu-latest)", "created_at": base + "10:00:05Z", "started_at": base + "10:05:00Z", "completed_at": base + "10:15:00Z"},
                {"name": "test (macos-latest)", "created_at": base + "10:00:05Z", "started_at": base + "10:06:00Z", "completed_at": base + "10:20:00Z"},
                {"name": "plan", "created_at": base + "10:00:05Z", "started_at": base + "10:00:30Z", "completed_at": base + "10:01:00Z"}],
            2: [{"name": "test (macos-latest)", "created_at": base + "10:30:05Z", "started_at": base + "10:40:00Z", "completed_at": None},
                {"name": "lint", "created_at": None, "started_at": None, "completed_at": None},
                {"name": "${{ matrix.os }}", "created_at": base + "10:31:00Z", "started_at": base + "10:32:00Z", "completed_at": base + "10:33:00Z"}],
            3: [], 4: [{"name": "extra", "started_at": base + "11:31:00Z", "completed_at": base + "11:32:00Z"}]}
    return runs, jobs


class CqxParity(unittest.TestCase):
    def test_time_and_peak_over_tables(self):
        ns = cqx_namespace()
        for text in (None, "", 5, "2026-01-01T10:00:00Z", "2026-01-01T10:00:00+02:00", "2026-01-01T10:00:00.5Z"):
            self.assertEqual(cqx_mine.ci_time(text), ns["_ci_time"](text), repr(text))
        for bad in ("nonsense", "2026-13-01"):
            with self.assertRaises(ValueError):
                cqx_mine.ci_time(bad)
            with self.assertRaises(ValueError):
                ns["_ci_time"](bad)
        tables = [[], [(1, 5)], [(1, 5), (5, 9)], [(1, None), (2, 3), (2, None)], [(3, 3), (1, 2)]]
        for spans in tables:
            for now in (0, 4, 10):
                self.assertEqual(cqx_mine.ci_peak(spans, now), ns["_ci_peak"](spans, now), (spans, now))

    def test_measure_over_windows_and_gates(self):
        ns = cqx_namespace()
        runs, jobs = cqx_runs()
        now = cqx_mine.ci_time("2026-01-01T12:00:00Z")
        for hours in (1, 2, 24, 24 * 90):
            for gates in ((), ("test (ubuntu-latest)", "test (macos-latest)")):
                for docs_only in ((), (1,), {1, 2}):
                    self.assertEqual(cqx_mine.ci_queue_measure(runs, jobs, now, hours, gates, docs_only),
                                     ns["ci_queue_measure"](runs, jobs, now, hours, gates, docs_only), (hours, gates, docs_only))
        self.assertEqual(cqx_mine.ci_queue_measure([], {}, now), ns["ci_queue_measure"]([], {}, now))

    def test_lines_over_reports(self):
        ns = cqx_namespace()
        runs, jobs = cqx_runs()
        now = cqx_mine.ci_time("2026-01-01T12:00:00Z")
        for hours in (2, 24):
            report = ns["ci_queue_measure"](runs, jobs, now, hours, (), (1,))
            self.assertEqual(cqx_mine.ci_queue_lines(report), ns["ci_queue_lines"](report))
        self.assertEqual(cqx_mine.ci_queue_lines(ns["ci_queue_measure"]([], {}, now)), ns["ci_queue_lines"](ns["ci_queue_measure"]([], {}, now)))

    def test_platform_paths_and_workflow_jobs_over_files(self):
        ns = cqx_namespace()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "paths.txt").write_text("# comment\n\n  src/**\n  # another\nbin/*.py\n")
            (root / "bad.txt").write_bytes(b"\xff\xfe\x00")
            for name in ("paths.txt", "bad.txt", "missing.txt"):
                self.assertEqual(cqx_mine.ci_queue_platform_paths(root / name), ns["ci_queue_platform_paths"](root / name), name)
            wf = root / "wf"
            wf.mkdir()
            (wf / "a.yml").write_text("name: x\njobs:\n  plan:\n    runs-on: x\n  test:\n    name: test (${{ matrix.os }})\n    strategy:\n"
                                      "      matrix:\n        os: [ubuntu-latest, 'macos-latest']\n  other:\n    name: \"Other\"\n  dyn:\n    name: d (${{ matrix.z }})\n")
            (wf / "b.yml").write_bytes(b"\xff\xfe\x00")
            (wf / "c.yml").write_text("jobs:\n  solo:\n    runs-on: x\n")
            for directory in (wf, root / "none", root):
                self.assertEqual(cqx_mine.ci_queue_workflow_jobs(directory), ns["ci_queue_workflow_jobs"](directory), str(directory))
            self.assertIn("test (macos-latest)", cqx_mine.ci_queue_workflow_jobs(wf))


class CqxCutover(unittest.TestCase):
    def namespace(self, mod):
        ns = cqx_namespace()
        ns.update({"_FLEETKIT_CI_QUEUE": [], "_fleetkit_note": lambda n, e: sys.stderr.write("note %s %s\n" % (n, e)),
                   "_fleetkit_import": lambda cache, modname, probe: mod})
        wanted = CQX_NAMES + ("_via_fleetkit_ci_queue",)
        for node in ast.parse(CQX_SRC).body:
            if isinstance(node, ast.FunctionDef) and node.name in wanted:
                exec(compile(ast.get_source_segment(CQX_SRC, node), node.name, "exec"), ns)
        return ns

    def calls(self):
        runs, jobs = cqx_runs()
        now = cqx_mine.ci_time("2026-01-01T12:00:00Z")
        report = cqx_mine.ci_queue_measure(runs, jobs, now)
        return {"_ci_time": ("2026-01-01T10:00:00Z",), "_ci_peak": ([(1, 4), (2, None)], 9), "ci_queue_measure": (runs, jobs, now, 24, (), ()),
                "ci_queue_lines": (report,), "ci_queue_platform_paths": ("/nonexistent/x",), "ci_queue_workflow_jobs": ("/nonexistent/dir",)}

    def test_delegates_when_fleetkit_answers(self):
        ns = self.namespace(cqx_mine)
        for name, args in self.calls().items():
            self.assertEqual(ns[name](*args), getattr(cqx_mine, cqx_public(name))(*args), name)

    def test_absent_fleetkit_uses_the_legacy_body(self):
        ns = self.namespace(None)
        err = io.StringIO()
        with redirect_stderr(err):
            for name, args in self.calls().items():
                self.assertEqual(ns[name](*args), getattr(cqx_mine, cqx_public(name))(*args), name)
        self.assertEqual(err.getvalue(), "")

    def test_every_wrapper_falls_back_with_one_stderr_line_when_fleetkit_raises(self):
        class Broken:
            pass
        for name in CQX_NAMES:
            setattr(Broken, cqx_public(name), staticmethod(lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))))
        ns = self.namespace(Broken)
        for name, args in self.calls().items():
            err = io.StringIO()
            with redirect_stderr(err):
                got = ns[name](*args)
            self.assertEqual(got, getattr(cqx_mine, cqx_public(name))(*args), name)
            self.assertEqual(err.getvalue().count("\n"), 1, name)
            self.assertIn("boom", err.getvalue(), name)

    def test_a_bad_timestamp_error_is_the_same_on_both_paths(self):
        ns = self.namespace(cqx_mine)
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(ValueError):
                ns["_ci_time"]("nonsense")

    def test_each_real_wrapper_routes_through_the_fleetkit_wrapper_under_its_own_name(self):
        funcs = {n.name: n for n in ast.parse(CQX_SRC).body if isinstance(n, ast.FunctionDef)}
        for name in CQX_NAMES:
            calls = [c for c in ast.walk(funcs[name]) if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "_via_fleetkit_ci_queue"]
            self.assertEqual(len(calls), 1, name)
            self.assertEqual((calls[0].args[0].value, calls[0].args[1].id), (name, "_legacy_" + cqx_public(name)))


class CqxHygiene(unittest.TestCase):
    def test_imports_stay_in_the_allowed_layers(self):
        text = (CQX_ROOT / "fleetkit" / "switchboard" / "ci_queue.py").read_text()
        for node in ast.walk(ast.parse(text)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else (
                [node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
            for name in names:
                self.assertIn(name.split(".")[0], ("__future__", "re", "datetime", "pathlib"), name)
        for word in ("environ", "logging", "subprocess", "time.time", "datetime.now", "utcnow"):
            self.assertNotIn(word, text)


if __name__ == "__main__":
    unittest.main()
