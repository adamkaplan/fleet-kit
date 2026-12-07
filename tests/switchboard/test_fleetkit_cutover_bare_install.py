"""fk-t68: the cutover wrappers answer the same, and say nothing, on a BARE install (no fleetkit/ next to bin/).

For each part or tool with a guarded resolver (the list of docs/fleetkit-resolver-audit.md) one representative wrapped function runs in a
subprocess over a temp tree: once with fleetkit/ copied in, once without. Both runs must print the same bytes, equal to the legacy body's
answer, and the bare run must write nothing to standard error and must not have loaded fleetkit. Small inputs, no network, temp dirs only."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

fbi_ROOT = Path(__file__).resolve().parents[2]

# (file, wrapped public name, arguments as source). The legacy body is `_legacy_<name>` in the same file.
fbi_CASES = [
    ("bin/fleet_health.py", "ask_wait", "({'labels': ['awaiting-cos']}, 100.0)"),
    ("bin/fleet-heartbeat", "format_ago", "(125,)"),
    ("bin/floor_status.py", "format_findings", "({'findings': ['a', 'b']},)"),
    ("bin/health_records.py", "message_tokens", "({'tokens': {'input': 3}},)"),
    ("bin/lost_worker.py", "_clean", "('  worker   one @x ', 20)"),
    ("bin/push_watch.py", "_clean", "('hi @bob \"q\"', 20)"),
    ("bin/registry.py", "no_pane_to_judge", "({'kind': 'cloud'},)"),
    ("bin/switchboard/agents_verify.py", "marked_name", "('widget-api',)"),
    ("bin/switchboard/alert_labels.py", "k_unowned", "('acme/api#2',)"),
    ("bin/switchboard/decision.py", "superseded_by", "([],)"),
    ("bin/switchboard/docker_reaper.py", "_docker_labelled", "('container', {'Id': 'x'})"),
    ("bin/switchboard/facts.py", "disk_guard_settings", "({},)"),
    ("bin/switchboard/heavy_budget.py", "source_budget_seconds", "({'source_budgets': {}}, 'charters')"),
    ("bin/switchboard/judge_request.py", "_what_text", "({'tool': 'bash', 'arguments': 'ls -l'},)"),
    ("bin/switchboard/pr_explain.py", "explainer_text", "('Why: widget',)"),
    ("bin/switchboard/reminders.py", "_clean_line", "('  a   b  ',)"),
    ("bin/switchboard/triage.py", "parked_line_count", "('Parked until: 2030-01-02', ['u:parked'])"),
    ("bin/switchboard/v2_transport.py", "_without", "({'a': 1, 'b': 2}, 'a')"),
    ("tools/fleet_hud_inspector.py", "adapt_findings", "('one\\ntwo', 100)"),
    ("tools/fleet_hud_tiles.py", "accent_for", "('widget-api',)"),
    ("tools/fleet_hud_velocity.py", "sparkline_text", "([0, 1, 3],)"),
    ("tools/fleet_hud_view.py", "merge_caretakers", "([],)"),
]

fbi_RUNNER = r'''
import contextlib, importlib.machinery, importlib.util, io, json, os, sys
root, cases = sys.argv[1], json.loads(sys.argv[2])
sys.path[:0] = [os.path.join(root, "bin")]
entry = os.path.join(root, "bin", "fleet-switchboard")
daemon = None
out = []
for rel, name, args in cases:
    path = os.path.join(root, rel)
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err):
            if os.path.basename(os.path.dirname(path)) == "switchboard":
                if daemon is None:   # a part runs exec'd by the entry's assembler, in the entry's one namespace
                    daemon = {"__name__": "fbi_part", "__file__": entry}
                    try:
                        with open(entry) as handle:
                            exec(compile(handle.read(), entry, "exec"), daemon)
                    except BaseException:
                        daemon = None   # the entry did not assemble (Phase 3: a bare install fails loudly): every part case says so
                        raise
                ns = daemon
            else:
                spec = importlib.util.spec_from_file_location("fbi_part", path, loader=importlib.machinery.SourceFileLoader("fbi_part", path))
                mod = importlib.util.module_from_spec(spec)
                sys.modules["fbi_part"] = mod
                spec.loader.exec_module(mod)
                ns = vars(mod)
            found = [n for n in (name, name.lstrip("_")) if "_legacy_" + n in ns]
            if not found:
                raise KeyError("no _legacy_ body for " + name)
            legacy = ns["_legacy_" + found[0]]
            argv = eval(args)
            for k in [k for k in ns if k.startswith("_FLEETKIT_")]:   # resolve afresh for each case: the answer must not depend on an earlier case's cache
                if not isinstance(ns[k], list):
                    raise TypeError("cache %s is not a list, so it cannot be reset" % k)
                ns[k][:] = []
            got, old = repr(ns[name](*argv)), repr(legacy(*argv))
    except BaseException as exc:
        got = old = "%s: %s" % (type(exc).__name__, exc)
    out.append([got, old, err.getvalue()])
print(json.dumps({"results": out, "loaded": any(k == "fleetkit" or k.startswith("fleetkit.") for k in sys.modules)}))
'''


def fbi_tree(with_fleetkit):
    tmp = Path(tempfile.mkdtemp(prefix="fbi_"))
    for sub in ("bin", "bin/switchboard", "tools"):
        (tmp / sub).mkdir(exist_ok=True)
        for f in (fbi_ROOT / sub).iterdir():
            if f.is_file() and (f.suffix == ".py" or f.name in ("fleet-switchboard", "fleet-switchboard.parts", "fleet-heartbeat", "heartbeat-ack")):
                shutil.copy(str(f), str(tmp / sub / f.name))
    if with_fleetkit:
        shutil.copytree(str(fbi_ROOT / "fleetkit"), str(tmp / "fleetkit"), ignore=shutil.ignore_patterns("__pycache__"))
    return tmp


def fbi_run(present):
    tmp = fbi_tree(present)
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
    done = subprocess.run([sys.executable, "-I", "-c", fbi_RUNNER, str(tmp), json.dumps(fbi_CASES)],
                          cwd=str(tmp), env=env, capture_output=True, text=True, timeout=120)
    shutil.rmtree(str(tmp), True)
    return done


class FbiBareInstall(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runs = {}
        for present in (True, False):
            done = fbi_run(present)
            cls.runs[present] = (done, json.loads(done.stdout) if done.returncode == 0 else None)

    def test_the_runner_finishes_and_fleetkit_is_loaded_only_when_present(self):
        for present, (done, data) in self.runs.items():
            self.assertEqual(done.returncode, 0, done.stderr[-400:])
            self.assertEqual(done.stderr, "")
            self.assertEqual(data["loaded"], present)

    def test_every_case_is_the_same_with_and_without_fleetkit(self):
        for k, (rel, name, args) in enumerate(fbi_CASES):
            with self.subTest(part=rel, function=name):
                with_pkg, bare = (self.runs[p][1]["results"][k] for p in (True, False))
                if rel.startswith("bin/switchboard/"):   # Phase 3: the entry needs fleetkit/ (launch_queue.py has no legacy body) and says so
                    self.assertEqual(with_pkg[2], "")
                    self.assertNotRegex(with_pkg[0], r"^[A-Za-z]*(Error|Exception|Iteration)\b", "the case itself failed")
                    self.assertEqual(with_pkg[0], with_pkg[1])
                    self.assertTrue(bare[0].startswith("ImportError") and "fleetkit/" in bare[0], bare[0])
                    self.assertEqual(bare[2], "")
                    continue
                for label, (got, old, err) in (("present", with_pkg), ("absent", bare)):
                    self.assertEqual(err, "", "stderr with fleetkit %s" % label)
                    self.assertEqual(got, old, "the wrapper differs from the legacy body with fleetkit %s" % label)
                    self.assertNotRegex(got, r"^[A-Za-z]*(Error|Exception|Iteration)\b", "the case itself failed")
                self.assertEqual(with_pkg[0], bare[0])

    def test_every_resolver_file_of_the_audit_has_a_case(self):
        covered = {rel for rel, _, _ in fbi_CASES}
        files = [p for pattern in ("bin/*.py", "bin/switchboard/*.py", "tools/*.py", "bin/fleet-heartbeat") for p in fbi_ROOT.glob(pattern)]
        for p in sorted(files):
            rel = str(p.relative_to(fbi_ROOT))
            text = p.read_text(encoding="utf-8", errors="replace")
            with self.subTest(part=rel):
                if "def _legacy_" in text and "_FLEETKIT_" in text:
                    self.assertIn(rel, covered, "%s has a cut-over wrapper and no bare-install case" % rel)


if __name__ == "__main__":
    unittest.main()
