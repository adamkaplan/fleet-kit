"""The generated heartbeat tick table agrees with the python rules and the Lean names, and loads as a fleetkit.fsm Table (no World)."""
import hashlib
import importlib.util
import io
import re
import subprocess
import sys
import tokenize
import unittest
from pathlib import Path

fht_REPO = Path(__file__).resolve().parents[2]
if str(fht_REPO) not in sys.path:
    sys.path.insert(0, str(fht_REPO))
from fleetkit.fsm import Table as fht_Table  # noqa: E402
from fleetkit.floor import health as fht_health  # noqa: E402
from fleetkit.floor import tick as fht_tick  # noqa: E402


def fht_load(path, name):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


fht_GEN = fht_load(fht_REPO / "tools" / "fsm_table_heartbeat_tick.py", "fht_generator")
fht_DEC = fht_load(fht_REPO / "tools" / "fsm_table_decisions.py", "fht_decisions_tool")
fht_TABLE = fht_load(fht_REPO / "fleetkit" / "fsm" / "tables" / "heartbeat_tick.py", "fht_heartbeat_tick")
fht_LEAN = (fht_REPO / "fsm" / "FleetKitFsm" / "HeartbeatTick.lean").read_text(encoding="utf-8")


def fht_ctors(typ):
    m = re.search(r"^inductive %s where\n((?:  \| .*\n)+)" % typ, fht_LEAN, re.M)
    return {re.match(r"  \| (\S+)", line).group(1) for line in m.group(1).splitlines()}


def fht_thresholds():
    values = set(fht_health.BACKOFF_STEPS)
    for name in dir(fht_health):
        if name.startswith("CHRONIC_"):
            values.add(getattr(fht_health, name))
    values.update([fht_tick.ATTEMPT_HISTORY, fht_tick.DEFAULT_INTERVAL_MINUTES])
    return values


def fht_numbers(source):
    toks = tokenize.generate_tokens(io.StringIO(source).readline)
    return [float(t.string.replace("_", "")) for t in toks if t.type == tokenize.NUMBER]


class fht_TestHeartbeatTickTable(unittest.TestCase):
    def test_rows_equal_the_python_rules(self):
        got = {(s, e): (n, o) for s, e, n, o in fht_TABLE.ROWS}
        for state in fht_GEN.states():
            for event in fht_GEN.EVENTS:
                self.assertEqual(got[(fht_GEN.state_name(state), event)], fht_GEN.run(state, event), (state, event))

    def test_covers_exactly_the_enumerated_input_space(self):
        want = {(fht_GEN.state_name(s), e) for s in fht_GEN.states() for e in fht_GEN.EVENTS}
        keys = [(s, e) for s, e, _, _ in fht_TABLE.ROWS]
        self.assertEqual(len(keys), len(set(keys)))
        self.assertEqual(set(keys), want)
        self.assertEqual(list(fht_TABLE.ROWS), sorted(fht_TABLE.ROWS))

    def test_check_passes(self):
        proc = subprocess.run([sys.executable, str(fht_REPO / "tools" / "fsm_table_heartbeat_tick.py"), "--check"],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_spec_hash_matches_rows(self):
        self.assertEqual(fht_TABLE.SPEC, "heartbeat_tick")
        sha = hashlib.sha256(fht_DEC.rows_text(fht_TABLE.ROWS).encode("ascii")).hexdigest()
        self.assertEqual(fht_TABLE.SPEC_SHA256, sha)

    def test_names_are_the_lean_constructor_names(self):
        rows = fht_TABLE.ROWS
        self.assertEqual({r[1] for r in rows}, fht_ctors("Event"))
        self.assertEqual({r[3] for r in rows}, fht_ctors("Output"))
        phases, backoffs = fht_ctors("Phase"), fht_ctors("Backoff")
        self.assertEqual({r[0] for r in rows} | {r[2] for r in rows},
                         {"%s.%s" % (p, b) for p in phases for b in backoffs})

    def test_generator_restates_no_floor_threshold(self):
        found = set(fht_numbers((fht_REPO / "tools" / "fsm_table_heartbeat_tick.py").read_text(encoding="utf-8")))
        self.assertEqual(found & {float(v) for v in fht_thresholds()}, set())

    def test_loads_as_a_table(self):
        names = {n for row in fht_TABLE.ROWS for n in (row[0], row[2])}
        events = sorted({row[1] for row in fht_TABLE.ROWS})
        delta = {(s, e): (n, o) for s, e, n, o in fht_TABLE.ROWS}
        table = fht_Table(sorted(names), events, delta)
        self.assertTrue(all(table.lookup(s, e) == v for (s, e), v in delta.items()))


if __name__ == "__main__":
    unittest.main()
