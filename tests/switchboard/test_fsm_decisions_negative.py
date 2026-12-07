"""Negative and mutation tests over the decisions table: the complement is refused, a flipped cell or hash is caught,
and the engine modes behave (static, builds no World)."""
import unittest

from test_fsm_decisions_table import fdt_REPO, fdt_TABLE, fdt_three_way as fdn_parity
from fleetkit.fsm import Machine as fdn_Machine, Refused as fdn_Refused, Table as fdn_Table


def fdn_table(rows):
    names = sorted({n for row in rows for n in (row[0], row[2])})
    return fdn_Table(names, sorted({row[1] for row in rows}), {(s, e): (n, o) for s, e, n, o in rows})


def fdn_mutated_rows():
    """Rows loaded from a COPY of the table text with one output cell flipped."""
    text = (fdt_REPO / "fleetkit" / "fsm" / "tables" / "decisions.py").read_text()
    first = fdt_TABLE.ROWS[0]
    old = '(%r, %r, %r, %r)' % first
    old = old.replace("'", '"')
    flipped = old.replace(first[3], "mutated." + first[3])
    assert old in text
    scope = {}
    exec(compile(text.replace(old, flipped, 1), "fdn_copy", "exec"), scope)
    return scope["ROWS"]


class fdn_TestDecisionsNegative(unittest.TestCase):
    def setUp(self):
        self.table = fdn_table(fdt_TABLE.ROWS)
        self.machine = fdn_Machine(self.table)

    def test_complement_of_the_rows_is_refused(self):
        rows = {(s, e) for s, e, _, _ in fdt_TABLE.ROWS}
        for s in self.table.states:
            for e in self.table.events:
                got = self.machine.step(s, e)
                self.assertEqual(isinstance(got, fdn_Refused), (s, e) not in rows, (s, e))
        self.assertEqual(set(self.table.missing()), {(s, e) for s in self.table.states for e in self.table.events} - rows)

    def test_undeclared_names_are_refused(self):
        s, e = fdt_TABLE.ROWS[0][:2]
        for pair in (("no.such.state", e), (s, "no.such.event"), (None, e), (s, ["unhashable"])):
            self.assertIsInstance(self.machine.step(*pair), fdn_Refused, pair)

    def test_closed_states_still_answer_every_command(self):
        closed = {n for _, e, n, o in fdt_TABLE.ROWS if e == "cancel" and o == "accepted"}  # what cancel closes
        self.assertTrue(closed)
        events = {e for _, e, _, _ in fdt_TABLE.ROWS}
        for s in closed:
            answered = {e for st, e, _, _ in fdt_TABLE.ROWS if st == s}
            self.assertEqual(answered, events, s)
            for e in events:
                self.assertNotIsInstance(self.machine.step(s, e), fdn_Refused)

    def test_flipped_cell_fails_parity_and_flipped_hash_fails_hash(self):
        self.assertEqual(fdn_parity(fdt_TABLE.ROWS, fdt_TABLE.SPEC_SHA256), [])
        bad = fdn_parity(fdn_mutated_rows(), fdt_TABLE.SPEC_SHA256)
        self.assertIn("step", bad)
        self.assertIn("hash", bad)
        fdn_table(fdn_mutated_rows())  # the mutated copy still loads as a Table
        flipped = ("0" if fdt_TABLE.SPEC_SHA256[0] != "0" else "1") + fdt_TABLE.SPEC_SHA256[1:]
        self.assertEqual(fdn_parity(fdt_TABLE.ROWS, flipped), ["hash"])

    def test_modes(self):
        s, e, n, o = fdt_TABLE.ROWS[0]
        seen = []
        env = lambda m: {"FLEET_FSM_MODE": m}
        shadow = fdn_Machine(self.table, env("shadow"), seen.append)
        self.assertEqual(tuple(shadow.run(s, e, observed=(n, "mutated." + o))), (n, o))
        self.assertEqual([d["kind"] for d in seen], ["fsm_divergence"])
        self.assertIsInstance(shadow.run("no.such.state", e), fdn_Refused)
        enforce = fdn_Machine(self.table, env("enforce"), seen.append, error=KeyError)
        self.assertEqual(tuple(enforce.run(s, e)), (n, o))
        with self.assertRaises(KeyError):
            enforce.run("no.such.state", e)
        off = fdn_Machine(self.table, env("off"), seen.append)
        before = len(seen)
        self.assertIsNone(off.run(s, e, observed=(n, "x")))
        self.assertEqual(len(seen), before)


if __name__ == "__main__":
    unittest.main()
