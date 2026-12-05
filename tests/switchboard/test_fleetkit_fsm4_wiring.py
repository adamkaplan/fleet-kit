"""The record-only FSM 4 shadow hook of the decision write commands (#34, slice S4b-1a): off by default, never raises."""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

ROOT = Path(__file__).resolve().parents[2]


def _load_hook():
    spec = importlib.util.spec_from_file_location("fsm4_shadow_hook_under_test", str(ROOT / "bin" / "switchboard" / "fsm4_shadow_hook.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


COS = {"id": "api-1", "tier": "cos", "kind": "issue"}
HUMAN = {"id": "api-2", "tier": "human", "kind": "issue"}
ON = {"FLEET_FSM4_SHADOW": "1"}


class TestFleetkitFsm4WiringOff(unittest.TestCase):
    def test_flag_unset_returns_none_imports_nothing_and_never_audits(self):
        for env in ({}, {"FLEET_FSM4_SHADOW": "0"}, {"FLEET_FSM4_SHADOW": "true"}):
            mod, seen = _load_hook(), []
            for name in [n for n in sys.modules if n.startswith("fleetkit.fsm4")]:
                del sys.modules[name]
            self.assertIsNone(mod.observe("x", (0, 1, 1, 4, 6, 1), (0,) * 12, env, seen.append))
            self.assertIsNone(mod.observe_decision("escalate", COS, None, True, seen.append, env))
            self.assertEqual(seen, [])
            self.assertFalse([n for n in sys.modules if n.startswith("fleetkit.fsm4")])


class TestFleetkitFsm4WiringOn(unittest.TestCase):
    def test_agreement_is_silent_and_a_deliberate_divergence_is_one_record(self):
        mod, seen = _load_hook(), []
        # the Chief of Staff escalating a cos decision: the engine and the legacy agree
        self.assertIsNone(mod.observe_decision("escalate", COS, "cos", True, seen.append, ON))
        self.assertEqual(seen, [])
        # a person escalating: the legacy allows it, the engine calls it out of scope
        self.assertIsNone(mod.observe_decision("escalate", COS, None, True, seen.append, ON))
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["kind"], "fsm4_divergence")
        self.assertEqual(seen[0]["label"], "decisions.escalate")

    def test_resolve_of_each_tier_agrees(self):
        mod, seen = _load_hook(), []
        mod.observe_decision("resolve", COS, "cos", True, seen.append, ON)
        mod.observe_decision("resolve", HUMAN, None, True, seen.append, ON)
        self.assertEqual(seen, [])

    def test_unmapped_cases_are_recorded_as_unmapped(self):
        mod, seen = _load_hook(), []
        mod.observe_decision("supersede", COS, None, True, seen.append, ON)
        mod.observe_decision("resolve", {"id": "x", "tier": "orchestrator"}, None, True, seen.append, ON)
        mod.observe_decision("escalate", COS, None, False, seen.append, ON)
        self.assertEqual(len(seen), 3)
        self.assertTrue(all(r["kind"].startswith("fsm4_unmapped") for r in seen), seen)

    def test_the_helpers_are_none_when_not_certain(self):
        mod = _load_hook()
        self.assertIsNone(mod.inputs_for_decision(COS, "supersede"))
        self.assertIsNone(mod.inputs_for_decision({"tier": "orchestrator"}, "resolve"))
        self.assertIsNone(mod.inputs_for_decision(None, "resolve"))
        self.assertIsNone(mod.observed_for_legacy("resolve", False, COS))
        self.assertEqual(len(mod.inputs_for_decision(COS, "resolve")), 6)
        self.assertEqual(len(mod.observed_for_legacy("resolve", True, COS)), 12)


class TestFleetkitFsm4WiringSwallows(unittest.TestCase):
    def test_an_audit_that_raises_is_swallowed(self):
        mod = _load_hook()

        def boom(record):
            raise OSError("disk full")
        self.assertIsNone(mod.observe_decision("escalate", COS, None, True, boom, ON))

    def test_a_failing_import_is_swallowed(self):
        mod, seen = _load_hook(), []
        saved = {n: m for n, m in sys.modules.items() if n == "fleetkit" or n.startswith("fleetkit.")}
        for n in saved:
            del sys.modules[n]
        sys.modules["fleetkit"] = None  # makes `import fleetkit...` raise ImportError
        try:
            self.assertIsNone(mod.observe_decision("escalate", COS, None, True, seen.append, ON))
        finally:
            del sys.modules["fleetkit"]
            sys.modules.update(saved)
        self.assertEqual(seen, [])

    def test_bad_arguments_are_swallowed(self):
        mod = _load_hook()
        self.assertIsNone(mod.observe("x", None, None, None, None))
        self.assertIsNone(mod.observe_decision(None, None, None, None, None, ON))

    def test_a_call_site_that_fails_is_reported_and_changes_no_result(self):
        src = (ROOT / "bin" / "switchboard" / "answer_delivery.py").read_text()
        lines = src.splitlines()
        sites = [i for i, l in enumerate(lines) if "observe_decision(" in l]
        self.assertEqual(len(sites), 2)
        for i in sites:
            self.assertTrue(lines[i].strip().startswith("try:"))
            self.assertTrue(lines[i + 1].strip().startswith("except Exception as err: sys.stderr.write("))


class TestFleetkitFsm4WiringPinned(unittest.TestCase):
    def test_the_copied_numbers_are_the_engines(self):
        from fleetkit.fsm4 import model, step
        mod = _load_hook()
        self.assertEqual((mod._ESCALATE, mod._RESOLVE), (model.ESCALATE, model.RESOLVE))
        self.assertEqual(mod._KIND_OF_TIER["cos"], model.UNKNOWN_FAILURE)
        self.assertEqual(mod._KIND_OF_TIER["human"], model.NO_GO)
        self.assertEqual(mod._OWNER, {"cos": model.OWNER_COS, "human": model.OWNER_HUMAN})
        for tier, code in mod._LEDGER_OF_TIER.items():
            (d,) = model.ledger_from_code(code)
            self.assertEqual((d.kind, d.owner, d.status), (mod._KIND_OF_TIER[tier], mod._OWNER[tier], model.PENDING))


def _function(name, namespace):
    """Compile one function of answer_delivery.py alone, against a namespace of stand-ins for what the entry supplies."""
    import ast
    tree = ast.parse((ROOT / "bin" / "switchboard" / "answer_delivery.py").read_text())
    node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name)
    exec(compile(ast.Module(body=[node], type_ignores=[]), name, "exec"), namespace)
    return namespace[name]


class _Audit:
    def __init__(self):
        self.records = []

    def append(self, *record):
        self.records.append(record)


class TestFleetkitFsm4WiringCallSites(unittest.TestCase):
    """Each decision command, run with the flag unset, on, and on with a failing audit: the same result and output."""

    def run_supersede(self, env, failing=False):
        import contextlib
        import io
        import os
        hook, audit = _load_hook(), _Audit()
        if failing:
            audit.append = lambda *a: (_ for _ in ()).throw(OSError("full"))
        engine = type("E", (), {"audit": audit, "actor": "me"})()
        ns = {"parse_superseding": lambda e, by: ("acme/api", 7, "acme/api#7"), "decision_or_persisted": lambda *a: dict(COS),
              "refuse_human_tier": lambda *a: None, "supersede_decision": lambda *a: "done", "DecisionError": ValueError,
              "IntentError": KeyError, "_one_line": lambda t, n: t, "EXIT_ERROR": 1, "EXIT_OK": 0, "sys": sys,
              "observe_decision": hook.observe_decision, "decision_miss_hint": lambda *a: ""}
        fn = _function("cmd_decision_supersede", ns)
        args = type("A", (), {"by": "x", "ids": ["api-1"], "note": None})()
        out, err = io.StringIO(), io.StringIO()
        old = dict(os.environ)
        os.environ.pop("FLEET_FSM4_SHADOW", None)
        os.environ.update(env)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = fn(args, engine, [], "cos", None)
        finally:
            os.environ.clear()
            os.environ.update(old)
        return code, out.getvalue(), err.getvalue(), audit.records

    def test_supersede_is_identical_with_the_flag_unset_on_and_failing(self):
        base = self.run_supersede({})
        self.assertEqual(base[:3], (0, "api-1: done\n", ""))
        self.assertEqual(base[3], [])
        on = self.run_supersede(ON)
        self.assertEqual(on[:3], base[:3])
        self.assertEqual(len(on[3]), 1)                       # an unmapped record in the audit
        failing = self.run_supersede(ON, failing=True)
        self.assertEqual(failing[:2], base[:2])
        self.assertIn("fsm4 shadow", failing[2])              # reported, not silent

    def test_escalate_is_identical_with_the_flag_unset_on_and_failing(self):
        import contextlib
        import io
        import os
        hook = _load_hook()
        results = []
        for env, failing in (({}, False), (ON, False), (ON, True)):
            audit = _Audit()
            if failing:
                audit.append = lambda *a: (_ for _ in ()).throw(OSError("full"))
            engine = type("E", (), {"audit": audit, "actor": "me"})()
            ns = {"EXIT_OK": 0, "EXIT_USAGE": 2, "EXIT_ERROR": 1, "PROG": "fleet-switchboard", "sys": sys, "DecisionError": ValueError,
                  "CallerError": KeyError, "DecisionReadError": OSError, "_one_line": lambda t, n: t,
                  "fresh_engine_decisions": lambda *a, **k: (engine, [], None), "decision_actor": lambda e, a: (None, None),
                  "decision_or_persisted": lambda *a: dict(COS), "refuse_human_tier": lambda *a: None,
                  "escalate_decision": lambda *a: "escalated", "resolve_decision": lambda *a: "resolved",
                  "finish_decision_write": lambda *a: None, "observe_decision": hook.observe_decision,
                  "decision_miss_hint": lambda *a: "", "cmd_decision_batch": None, "cmd_decision_supersede": None}
            fn = _function("cmd_decision_write", ns)
            args = type("A", (), {"id": "api-1", "reason": None, "note": None, "ids": ["api-1"]})()
            out, err = io.StringIO(), io.StringIO()
            old = dict(os.environ)
            os.environ.pop("FLEET_FSM4_SHADOW", None)
            os.environ.update(env)
            try:
                with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                    code = fn(args, "escalate", None, None)
            finally:
                os.environ.clear()
                os.environ.update(old)
            results.append((code, out.getvalue(), err.getvalue(), audit.records))
        self.assertEqual(results[0], (0, "escalated\n", "", []))
        self.assertEqual(results[1][:3], results[0][:3])
        self.assertEqual(results[2][:2], results[0][:2])
        self.assertIn("fsm4 shadow", results[2][2])


if __name__ == "__main__":
    unittest.main()
