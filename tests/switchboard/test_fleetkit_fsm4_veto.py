"""The pure engine veto of `escalate` (#34, S4b-2a): only a veto, never a grant, never raises; not yet called by the daemon."""
from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

_FAV_ROOT = Path(__file__).resolve().parents[2]


def _fav_hook():
    spec = importlib.util.spec_from_file_location("fav_hook_under_test", str(_FAV_ROOT / "bin" / "switchboard" / "fsm4_shadow_hook.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FavVetoTable(unittest.TestCase):
    def test_truth_table(self):
        hook = _fav_hook()
        for flag in (None, "0", "1", "true", ""):
            for actor in ("cos", "person", "caretaker", "worker"):
                for tier in ("cos", "human", "orchestrator", "x"):
                    for action in ("escalate", "resolve", "supersede", "answer"):
                        env = {} if flag is None else {"FLEET_FSM4_AUTHORITATIVE": flag}
                        got = hook.authoritative_veto(action, {"tier": tier}, actor, env, lambda r: None)
                        want = flag == "1" and action == "escalate" and actor in ("caretaker", "worker") and tier in ("cos", "human")
                        self.assertEqual(got is not None, want, (flag, actor, tier, action))
                        if want:
                            self.assertIn("fsm4: escalate by a non-executive actor", got)

    def test_records_the_check(self):
        hook, seen = _fav_hook(), []
        env = {"FLEET_FSM4_AUTHORITATIVE": "1"}
        hook.authoritative_veto("escalate", {"tier": "cos"}, "cos", env, seen.append)
        hook.authoritative_veto("escalate", {"tier": "cos"}, "worker", env, seen.append)
        hook.authoritative_veto("escalate", {"tier": "orchestrator"}, "cos", env, seen.append)
        self.assertEqual([r["result"] for r in seen], ["accepted", "vetoed", "unmapped"])
        self.assertEqual({r["kind"] for r in seen}, {"fsm4.authoritative_checked"})

    def test_reread_every_call(self):
        hook, env = _fav_hook(), {}
        for flag, want in (("1", True), ("0", False), ("1", True)):
            env["FLEET_FSM4_AUTHORITATIVE"] = flag
            self.assertEqual(hook.authoritative_veto("escalate", {"tier": "cos"}, "worker", env, lambda r: None) is not None, want)


class FavVetoNeverBlocks(unittest.TestCase):
    def _run(self, hook, environ, audit=lambda r: None):
        import io
        import contextlib
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            got = hook.authoritative_veto("escalate", {"tier": "cos"}, "worker", environ, audit)
        return got, err.getvalue().strip().splitlines()

    def test_raising_step(self):
        hook = _fav_hook()
        import fleetkit.fsm4.step as st
        real = st.step

        def boom(*a):
            raise RuntimeError("x")
        st.step = boom
        try:
            got, lines = self._run(hook, {"FLEET_FSM4_AUTHORITATIVE": "1"})
        finally:
            st.step = real
        self.assertIsNone(got)
        self.assertEqual(len(lines), 1)

    def test_failing_import(self):
        hook = _fav_hook()
        hook._engine = lambda *n: (_ for _ in ()).throw(ImportError("x"))
        got, lines = self._run(hook, {"FLEET_FSM4_AUTHORITATIVE": "1"})
        self.assertIsNone(got)
        self.assertEqual(len(lines), 1)

    def test_a_failure_is_recorded(self):
        hook, seen = _fav_hook(), []
        hook._engine = lambda *n: (_ for _ in ()).throw(ImportError("x"))
        self._run(hook, {"FLEET_FSM4_AUTHORITATIVE": "1"}, seen.append)
        self.assertEqual([r["result"] for r in seen], ["error"])

    def test_broken_environ(self):
        class Bad:
            def get(self, k):
                raise RuntimeError("x")
        got, lines = self._run(_fav_hook(), Bad())
        self.assertIsNone(got)
        self.assertEqual(len(lines), 1)

    def test_failing_audit_still_vetoes(self):
        def bad(r):
            raise RuntimeError("x")
        got, lines = self._run(_fav_hook(), {"FLEET_FSM4_AUTHORITATIVE": "1"}, bad)
        self.assertIsNotNone(got)
        self.assertEqual(len(lines), 1)


class FavVetoParity(unittest.TestCase):
    def test_refusal_matches_step_over_the_vectors(self):
        from fleetkit.fsm4 import model, step
        hook = _fav_hook()
        doc = json.loads((_FAV_ROOT / "fleetkit" / "fsm4" / "testdata" / "fsm4-governance.json").read_text())
        rows = [r for r in doc["rows"] if r[4] == model.ESCALATE]
        self.assertTrue(rows)
        checked = []
        for row in rows:
            state, cmd, arg, _ = model.decode_row(row)
            refused = step.step(state, cmd, arg)[0].code == model.REFUSED
            for tier, ledger in (("cos", 4), ("human", 2)):
                if row[:4] != [0, 1, 1, ledger]:
                    continue
                actor = {model.ACTOR_CARETAKER: "worker", model.ACTOR_EXECUTIVE: "cos"}.get(arg)
                if actor is None:
                    continue
                checked.append(arg)
                got = hook.authoritative_veto("escalate", {"tier": tier}, actor, {"FLEET_FSM4_AUTHORITATIVE": "1"}, lambda r: None)
                if arg == model.ACTOR_CARETAKER:
                    self.assertTrue(refused)
                    self.assertIsNotNone(got)
                else:
                    self.assertIsNone(got)    # the engine never vetoes the executive: legacy refusals come first
        self.assertIn(model.ACTOR_CARETAKER, checked)
        self.assertIn(model.ACTOR_EXECUTIVE, checked)


if __name__ == "__main__":
    unittest.main()
