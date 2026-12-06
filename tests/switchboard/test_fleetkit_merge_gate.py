"""fleetkit.switchboard.merge_gate: parity with the pure functions of bin/merge_gate.py."""
from __future__ import annotations

import ast
import itertools
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import merge_gate as mgk_new  # noqa: E402

MGK_ROOT = Path(__file__).resolve().parents[2]
MGK_SRC = MGK_ROOT / "bin" / "merge_gate.py"
MGK_FUNCS = ("validate", "settings", "listed", "is_gated", "is_held", "judge_legs", "rollup_legs", "decide", "block",
             "lock_name", "lock_stale")
MGK_CONSTS = ("CONFIG_KEY", "WAIT_MINUTES", "LOCK_MINUTES", "HOLDER_GRACE", "REPO_RE", "BRANCH_RE", "HOLD_WORDS",
              "UBUNTU_LEGS", "MAC_LEGS", "MERGE_FLAGS")


def mgk_load_real():
    """Exec only the named functions and constants of the legacy module, never the script."""
    keep = []
    for node in ast.parse(MGK_SRC.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.FunctionDef) and node.name in MGK_FUNCS:
            keep.append(node)
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) \
                and node.targets[0].id in MGK_CONSTS:
            keep.append(node)
    ns = {"re": re}
    exec(compile(ast.Module(body=keep, type_ignores=[]), str(MGK_SRC), "exec"), ns)
    return ns


MGK_REAL = mgk_load_real()


def mgk_both(name, *args, **kw):
    out = []
    for fn in (MGK_REAL[name], getattr(mgk_new, name)):
        try:
            out.append(("ok", fn(*args, **kw)))
        except Exception as e:  # noqa: BLE001
            out.append(("raise", type(e).__name__, str(e)))
    return out


def mgk_facts():
    base = {"problems": [], "state": "OPEN", "gated": True, "branch": "main", "branch_result": "green", "branch_runs": [],
            "pr_result": "green", "failing": [], "head": "a" * 40, "tip": "b" * 40, "run_base": "b" * 40,
            "legs": (False, True, "x"), "behind": None, "repo": "acme-org/widget-service", "number": 7}
    cases = [dict(base)]
    for key, vals in (("problems", [["boom"]]), ("state", ["CLOSED", "", None]), ("gated", [False]),
                      ("branch_result", ["red"]), ("pr_result", ["none", "red", "pending"]),
                      ("legs", [(True, False, "a absent"), (True, False, "b"), (True, True, "ok")]),
                      ("run_base", ["", "c" * 40]), ("behind", [0, 3]),
                      ("failing", [["t1", "t2", "t3", "t4"]]),
                      ("branch_runs", [[{"workflow": "ci", "result": "red", "sha": "d" * 40}], [{"workflow": "w", "result": "green", "sha": ""}]])):
        for v in vals:
            cases.append(dict(base, **{key: v}))
    cases.append(dict(base, branch_result="red", branch_runs=[{"workflow": "ci", "result": "red", "sha": "d" * 40}]))
    cases.append(dict(base, tip="", run_base="", branch=None))
    return cases


class TestFleetkitMergeGate(unittest.TestCase):
    def test_validate_and_settings(self):
        raws = [None, {}, [], {"repos": {}}, {"repos": {"acme-org/widget-service": None}},
                {"repos": {"acme-org/widget-service": {"branches": ["main", "dev"]}}},
                {"repos": {"acme-org/widget-service": {"branches": []}}}, {"repos": {"bad": None}},
                {"repos": []}, {"extra": 1}, {"wait_minutes": 0}, {"wait_minutes": True}, {"wait_minutes": 30, "lock_minutes": 1440},
                {"lock_minutes": 1441}, {"repos": {"Acme/Widget": {"branches": ["a b"]}}}, {"repos": {"Acme/Widget": {}}}]
        for raw in raws:
            self.assertEqual(*mgk_both("validate", raw))
            self.assertEqual(*mgk_both("settings", {"merge_gate": raw}))
        self.assertEqual(*mgk_both("settings", None))

    def test_gated_and_held(self):
        conf = mgk_new.settings({"merge_gate": {"repos": {"Acme-Org/Widget-Service": {"branches": ["main"]}, "acme/b": None}}})
        for repo, branch, default in itertools.product(("acme-org/widget-service", "ACME/B", "x/y"), ("main", "dev"), ("main", "dev")):
            self.assertEqual(*mgk_both("listed", conf, repo))
            self.assertEqual(*mgk_both("is_gated", conf, repo, branch, default))
        for labels in (None, [], ["merge-captain"], ["Hold-me"], ["x", 3], ["bug"], "hold-x"):
            self.assertEqual(*mgk_both("is_held", labels))

    def test_legs(self):
        names = mgk_new.UBUNTU_LEGS + mgk_new.MAC_LEGS
        for picks in itertools.product(("success", "failure", None), repeat=4):
            states = {n: p for n, p in zip(names, picks) if p is not None}
            for later in (False, True):
                self.assertEqual(*mgk_both("judge_legs", states, later))
        for run_a, run_b in itertools.product(("1", "2"), repeat=2):
            newest = [{"name": names[0], "status": "COMPLETED", "conclusion": "SUCCESS", "detailsUrl": "https://x/runs/1"},
                      {"name": names[2], "status": "COMPLETED", "conclusion": "SUCCESS", "detailsUrl": "https://x/runs/" + run_a},
                      {"name": names[3], "status": None, "conclusion": "success", "detailsUrl": "https://x/runs/" + run_b},
                      {"name": "other"}]
            for rollup in (newest, [], None, [3] + newest):
                self.assertEqual(*mgk_both("rollup_legs", newest, rollup))
        self.assertEqual(*mgk_both("rollup_legs", [{"name": names[2], "status": "IN_PROGRESS"}], []))

    def test_decide_and_block(self):
        for facts in mgk_facts():
            for waived in (False, True):
                self.assertEqual(*mgk_both("decide", facts, waived))
                allowed, reason, _ = mgk_new.decide(facts, waived)
                self.assertEqual(*mgk_both("block", facts, allowed, reason, waived))

    def test_lock(self):
        for repo, branch in (("Acme-Org/Widget-Service", "feat/x y"), ("a/b", "main")):
            self.assertEqual(*mgk_both("lock_name", repo, branch))
        alive = {1: True, 2: False}
        locks = [{}, {"since": 0}, {"since": 1000, "pid": 2}, {"since": 1000, "pid": 1}, {"since": 1900, "pid": 2},
                 {"since": "x", "pid": True}, {"since": 1000, "pid": -1}, {"since": 100.5, "pid": 2}]
        for lock, now, lease in itertools.product(locks, (1000, 1100, 2500, 5000), (600, 1200)):
            self.assertEqual(*mgk_both("lock_stale", lock, now, lease, lambda p: alive.get(p, False)))

    def test_constants(self):
        for name in MGK_CONSTS:
            a, b = MGK_REAL[name], getattr(mgk_new, name)
            self.assertEqual(getattr(a, "pattern", a), getattr(b, "pattern", b))


class TestFleetkitMergeGateHygiene(unittest.TestCase):
    def test_imports_stay_pure(self):
        tree = ast.parse(Path(mgk_new.__file__).read_text(encoding="utf-8"))
        mods = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                mods |= {a.name.split(".")[0] for a in n.names}
            elif isinstance(n, ast.ImportFrom):
                mods.add((n.module or "").split(".")[0])
        self.assertFalse(mods & {"os", "subprocess", "socket", "time", "urllib", "tempfile", "fcntl"}, mods)

    def test_every_function_is_the_legacy_text(self):
        def segs(path):
            s = Path(path).read_text(encoding="utf-8")
            return {n.name: ast.get_source_segment(s, n) for n in ast.parse(s).body if isinstance(n, ast.FunctionDef)}
        old, new = segs(MGK_SRC), segs(mgk_new.__file__)
        for name in MGK_FUNCS:
            self.assertEqual(old[name], new[name], name)

    def test_every_constant_is_the_legacy_text(self):
        def segs(path):
            s = Path(path).read_text(encoding="utf-8")
            return {n.targets[0].id: ast.get_source_segment(s, n) for n in ast.parse(s).body
                    if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)}
        old, new = segs(MGK_SRC), segs(mgk_new.__file__)
        for name in MGK_CONSTS:
            self.assertEqual(old[name], new[name], name)


if __name__ == "__main__":
    unittest.main()
