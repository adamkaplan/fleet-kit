"""fleetkit.switchboard.ci_queue: the answers match the goldens of the deleted legacy bodies, and the daemon's wrappers delegate directly."""
from __future__ import annotations

import ast
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import ci_queue as cqx_mine  # noqa: E402

CQX_ROOT = Path(__file__).resolve().parents[2]
CQX_SRC = (CQX_ROOT / "bin" / "switchboard" / "reminders.py").read_text()
CQX_NAMES = ("_ci_time", "_ci_peak", "ci_queue_measure", "ci_queue_lines", "ci_queue_platform_paths", "ci_queue_workflow_jobs")


def cqx_public(name):
    return name.lstrip("_")


def cqx_golden():
    return json.loads((CQX_ROOT / "tests" / "switchboard" / "golden" / "reminders_p3a.json").read_text())


def cqx_norm(value):
    return json.loads(json.dumps(value, default=sorted))


def cqx_namespace(mod=cqx_mine):
    """The real wrappers of the daemon's text, executed with `mod` as the resolved fleetkit module (None: absent)."""
    ns = {"_FLEETKIT_CI_QUEUE": [], "_fleetkit_import": lambda cache, modname, probe: mod}
    wanted = CQX_NAMES + ("_fleetkit_ci_queue", "_fleetkit_required")
    for node in ast.parse(CQX_SRC).body:
        if isinstance(node, ast.FunctionDef) and node.name in wanted:
            exec(compile(ast.get_source_segment(CQX_SRC, node), node.name, "exec"), ns)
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
    """The fleetkit answers equal the goldens taken from the deleted legacy bodies (tests/switchboard/golden/reminders_p3a.json)."""

    def test_time_and_peak_over_tables(self):
        gold = cqx_golden()
        for text in (None, "", 5, "2026-01-01T10:00:00Z", "2026-01-01T10:00:00+02:00", "2026-01-01T10:00:00.5Z"):
            self.assertEqual(cqx_mine.ci_time(text), gold["ci_time"][repr(text)], repr(text))
        for bad in ("nonsense", "2026-13-01"):
            with self.assertRaises(ValueError):
                cqx_mine.ci_time(bad)
        for spans in ([], [(1, 5)], [(1, 5), (5, 9)], [(1, None), (2, 3), (2, None)], [(3, 3), (1, 2)]):
            for now in (0, 4, 10):
                self.assertEqual(cqx_mine.ci_peak(spans, now), gold["ci_peak"][repr((spans, now))], (spans, now))

    def test_measure_over_windows_and_gates(self):
        gold = cqx_golden()["measure"]
        runs, jobs = cqx_runs()
        now = cqx_mine.ci_time("2026-01-01T12:00:00Z")
        for hours in (1, 2, 24, 24 * 90):
            for gates in ((), ("test (ubuntu-latest)", "test (macos-latest)")):
                for docs_only in ((), (1,), (1, 2)):
                    self.assertEqual(cqx_norm(cqx_mine.ci_queue_measure(runs, jobs, now, hours, gates, set(docs_only))), gold[repr((hours, gates, docs_only))], (hours, gates, docs_only))
        self.assertEqual(cqx_norm(cqx_mine.ci_queue_measure([], {}, now)), gold["empty"])

    def test_lines_over_reports(self):
        gold = cqx_golden()["lines"]
        runs, jobs = cqx_runs()
        now = cqx_mine.ci_time("2026-01-01T12:00:00Z")
        for hours in (2, 24):
            self.assertEqual(cqx_mine.ci_queue_lines(cqx_mine.ci_queue_measure(runs, jobs, now, hours, (), (1,))), gold[str(hours)])
        self.assertEqual(cqx_mine.ci_queue_lines(cqx_mine.ci_queue_measure([], {}, now)), gold["empty"])

    def test_platform_paths_and_workflow_jobs_over_files(self):
        gold = cqx_golden()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "paths.txt").write_text("# comment\n\n  src/**\n  # another\nbin/*.py\n")
            (root / "bad.txt").write_bytes(b"\xff\xfe\x00")
            for name in ("paths.txt", "bad.txt", "missing.txt"):
                self.assertEqual(cqx_norm(cqx_mine.ci_queue_platform_paths(root / name)), gold["paths"][name], name)
            wf = root / "wf"
            wf.mkdir()
            (wf / "a.yml").write_text("name: x\njobs:\n  plan:\n    runs-on: x\n  test:\n    name: test (${{ matrix.os }})\n    strategy:\n"
                                      "      matrix:\n        os: [ubuntu-latest, 'macos-latest']\n  other:\n    name: \"Other\"\n  dyn:\n    name: d (${{ matrix.z }})\n")
            (wf / "b.yml").write_bytes(b"\xff\xfe\x00")
            (wf / "c.yml").write_text("jobs:\n  solo:\n    runs-on: x\n")
            for key, directory in (("wf", wf), ("none", root / "none"), ("root", root)):
                self.assertEqual(cqx_norm(cqx_mine.ci_queue_workflow_jobs(directory)), gold["workflow_jobs"][key], key)
            self.assertIn("test (macos-latest)", cqx_mine.ci_queue_workflow_jobs(wf))


class CqxCutover(unittest.TestCase):
    def calls(self):
        runs, jobs = cqx_runs()
        now = cqx_mine.ci_time("2026-01-01T12:00:00Z")
        report = cqx_mine.ci_queue_measure(runs, jobs, now)
        return {"_ci_time": ("2026-01-01T10:00:00Z",), "_ci_peak": ([(1, 4), (2, None)], 9), "ci_queue_measure": (runs, jobs, now, 24, (), ()),
                "ci_queue_lines": (report,), "ci_queue_platform_paths": ("/nonexistent/x",), "ci_queue_workflow_jobs": ("/nonexistent/dir",)}

    def test_delegates_directly_to_fleetkit(self):
        ns = cqx_namespace()
        for name, args in self.calls().items():
            self.assertEqual(ns[name](*args), getattr(cqx_mine, cqx_public(name))(*args), name)

    def test_absent_fleetkit_fails_loudly_with_no_legacy_answer(self):
        ns = cqx_namespace(None)
        for name, args in self.calls().items():
            with self.assertRaisesRegex(ImportError, "fleetkit/ directory"):
                ns[name](*args)

    def test_a_call_time_failure_propagates_with_its_type_and_message(self):
        class Broken:
            pass
        for name in CQX_NAMES:
            setattr(Broken, cqx_public(name), staticmethod(lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))))
        ns = cqx_namespace(Broken)
        for name, args in self.calls().items():
            with self.assertRaisesRegex(RuntimeError, "boom"):
                ns[name](*args)

    def test_a_bad_timestamp_error_is_a_value_error(self):
        with self.assertRaises(ValueError):
            cqx_namespace()["_ci_time"]("nonsense")

    def test_no_legacy_body_or_fallback_remains(self):
        text = CQX_SRC
        for word in ("_legacy_ci_", "_via_fleetkit_ci_queue"):
            self.assertNotIn(word, text)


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
