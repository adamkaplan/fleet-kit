"""The generated launch queue table agrees with the python rules and the Lean names, and loads as a fleetkit.fsm Table (no World)."""
import hashlib
import importlib.util
import re
import subprocess
import sys
import unittest
from pathlib import Path

flaut_REPO = Path(__file__).resolve().parents[2]
if str(flaut_REPO) not in sys.path:
    sys.path.insert(0, str(flaut_REPO))
from fleetkit.fsm import Table as flaut_Table  # noqa: E402


def flaut_load(path, name):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


flaut_GEN = flaut_load(flaut_REPO / "tools" / "fsm_table_launch_queue.py", "flaut_generator")
flaut_DEC = flaut_load(flaut_REPO / "tools" / "fsm_table_decisions.py", "flaut_decisions_tool")
flaut_TABLE = flaut_load(flaut_REPO / "fleetkit" / "fsm" / "tables" / "launch_queue.py", "flaut_launch_queue")
flaut_LEAN = (flaut_REPO / "fsm" / "FleetKitFsm" / "LaunchQueue.lean").read_text(encoding="utf-8")


def flaut_ctors(typ):
    m = re.search(r"^inductive %s where\n((?:  \| .*\n)+)" % typ, flaut_LEAN, re.M)
    return {re.match(r"  \| (\S+)", line).group(1) for line in m.group(1).splitlines()}


class flaut_TestLaunchQueueTable(unittest.TestCase):
    def test_rows_equal_the_python_rules(self):
        got = {(s, e): (n, o) for s, e, n, o in flaut_TABLE.ROWS}
        for state in flaut_GEN.states():
            for event in flaut_GEN.EVENTS:
                self.assertEqual(got[(flaut_GEN.state_name(state), event)], flaut_GEN.run(state, event), (state, event))

    def test_covers_exactly_the_enumerated_input_space(self):
        want = {(flaut_GEN.state_name(s), e) for s in flaut_GEN.states() for e in flaut_GEN.EVENTS}
        keys = [(s, e) for s, e, _, _ in flaut_TABLE.ROWS]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(set(keys), want)
        self.assertEqual(list(flaut_TABLE.ROWS), sorted(flaut_TABLE.ROWS))

    def test_check_passes(self):
        proc = subprocess.run([sys.executable, str(flaut_REPO / "tools" / "fsm_table_launch_queue.py"), "--check"],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_spec_hash_matches_rows(self):
        self.assertEqual(flaut_TABLE.SPEC, "launch_queue")
        sha = hashlib.sha256(flaut_DEC.rows_text(flaut_TABLE.ROWS).encode("ascii")).hexdigest()
        self.assertEqual(flaut_TABLE.SPEC_SHA256, sha)

    def test_names_are_the_lean_constructor_names(self):
        rows = flaut_TABLE.ROWS
        self.assertEqual({r[1] for r in rows}, flaut_ctors("Event"))
        self.assertEqual({r[3] for r in rows}, flaut_ctors("Output"))
        phases = flaut_ctors("Phase")
        for name in {r[0] for r in rows} | {r[2] for r in rows}:
            phase, cancelled, skipped = name.split(".")
            self.assertIn(phase, phases)
            self.assertIn(cancelled, ("true", "false"))
            self.assertIn(skipped, ("true", "false"))

    def test_loads_as_a_table(self):
        names = {n for row in flaut_TABLE.ROWS for n in (row[0], row[2])}
        events = sorted({row[1] for row in flaut_TABLE.ROWS})
        delta = {(s, e): (n, o) for s, e, n, o in flaut_TABLE.ROWS}
        table = flaut_Table(sorted(names), events, delta)
        self.assertTrue(all(table.lookup(s, e) == v for (s, e), v in delta.items()))


if __name__ == "__main__":
    unittest.main()
