"""The generated decisions table agrees with the python machine and loads as a fleetkit.fsm Table (static, no World)."""
import hashlib
import importlib.util
import subprocess
import sys
import unittest
from pathlib import Path

fdt_REPO = Path(__file__).resolve().parents[2]
if str(fdt_REPO) not in sys.path:
    sys.path.insert(0, str(fdt_REPO))
from fleetkit.fsm import Table as fdt_Table  # noqa: E402
from fleetkit.fsm4.step import step as fdt_step  # noqa: E402


def fdt_load(path, name):
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


fdt_GEN = fdt_load(fdt_REPO / "tools" / "fsm_table_decisions.py", "fdt_generator")
fdt_TABLE = fdt_load(fdt_REPO / "fleetkit" / "fsm" / "tables" / "decisions.py", "fdt_decisions")


def fdt_three_way(rows, spec_sha):
    """The one parity check: rows equal the python step, cover exactly the input space, and hash to spec_sha.
    Returns the names of the failing checks (empty when all pass)."""
    want = {}
    for state, cmd, arg in fdt_GEN.inputs():
        result, new = fdt_step(state, cmd, arg)
        want[(fdt_GEN.state_name(state), fdt_GEN.event_name(cmd, arg))] = (
            fdt_GEN.state_name(new), fdt_GEN.output_name(result))
    got = {(s, e): (n, o) for s, e, n, o in rows}
    bad = []
    if got != want:
        bad.append("step")
    if len(got) != len(rows) or set(got) != set(want):
        bad.append("space")
    if spec_sha != hashlib.sha256(fdt_GEN.rows_text(rows).encode("ascii")).hexdigest():
        bad.append("hash")
    return bad


class fdt_TestDecisionsTable(unittest.TestCase):
    def test_rows_equal_the_python_step(self):
        self.assertNotIn("step", fdt_three_way(fdt_TABLE.ROWS, fdt_TABLE.SPEC_SHA256))

    def test_covers_exactly_the_input_space(self):
        self.assertNotIn("space", fdt_three_way(fdt_TABLE.ROWS, fdt_TABLE.SPEC_SHA256))
        self.assertEqual(list(fdt_TABLE.ROWS), sorted(fdt_TABLE.ROWS))

    def test_check_passes(self):
        proc = subprocess.run([sys.executable, str(fdt_REPO / "tools" / "fsm_table_decisions.py"), "--check"],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_spec_hash_matches_rows(self):
        self.assertEqual(fdt_TABLE.SPEC, "decisions")
        self.assertNotIn("hash", fdt_three_way(fdt_TABLE.ROWS, fdt_TABLE.SPEC_SHA256))

    def test_loads_as_a_table(self):
        names = {n for row in fdt_TABLE.ROWS for n in (row[0], row[2])}
        events = sorted({row[1] for row in fdt_TABLE.ROWS})
        delta = {(s, e): (n, o) for s, e, n, o in fdt_TABLE.ROWS}
        table = fdt_Table(sorted(names), events, delta)
        self.assertTrue(all(table.lookup(s, e) == v for (s, e), v in delta.items()))

    def test_file_is_ascii_with_final_newline(self):
        data = (fdt_REPO / "fleetkit" / "fsm" / "tables" / "decisions.py").read_bytes()
        data.decode("ascii")
        self.assertTrue(data.endswith(b"\n"))


if __name__ == "__main__":
    unittest.main()
