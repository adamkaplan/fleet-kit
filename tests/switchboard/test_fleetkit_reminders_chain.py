"""fleetkit.switchboard.reminders_chain: parity with the legacy bodies in bin/switchboard/reminders.py (parsed with ast, never imported),
and the daemon's cutover wrapper (the real `_via_fleetkit_chain` and the real public functions, executed from the source)."""
from __future__ import annotations

import ast
import io
import json
import os
import sys
import tempfile
import types
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import reminders_chain as rch_mine  # noqa: E402
from fleetkit.switchboard import reminders_rearm as rch_rearm  # noqa: E402
from fleetkit.switchboard import reminders_store as rch_store  # noqa: E402

RCH_ROOT = Path(__file__).resolve().parents[2]
RCH_SRC = (RCH_ROOT / "bin" / "switchboard" / "reminders.py").read_text()
RCH_NAMES = ("self_poll_chain", "remove_delivered", "retired_orphans", "prune_delivered_reminders")
RCH_NOW = 1767268800.0
RCH_PRUNED = ("prune_delivered_reminders",)   # deleted legacy bodies (Phase 3): answers are in golden/reminders_p3a.json
RCH_SLACK = 777   # not the daemon's own value: the wrapper must pass whatever the daemon has


class RchReminderError(Exception):
    pass


class RchV2Error(Exception):
    pass


class RchFacts:
    def __init__(self, state_dir, due):
        self.state_dir, self._due, self.rearmed = state_dir, due, []

    def due(self):
        return list(self._due)

    def audit_rearmed(self, armed):
        self.rearmed.append(armed)


class RchEngine:
    def __init__(self, source, keys, audit_error=None):
        self.sources, self.keys, self.seen, self.events, self.actor, self.audit_error = [source], keys, [], [], "actor", audit_error
        self.audit = types.SimpleNamespace(append=self.append)

    def delivered_keys(self, session, since):
        self.seen.append((session, since))
        if session == "bad":
            raise RchV2Error("x")
        return self.keys.get(session, set()), None

    def now(self):
        return RCH_NOW

    def append(self, actor, event, target, data):
        if self.audit_error:
            raise self.audit_error
        self.events.append((actor, event, target, data))


def rch_namespace(mod=None, registry=None):
    ns = {"os": os, "json": json, "Path": Path, "ReminderError": RchReminderError, "reminders_lock": rch_store.reminders_lock,
          "GRID_SECONDS": 900, "SELF_WAKE_FILE": "self-wakes.json", "PROTECTED_ROLES": ("chief-of-staff", "orchestrator"),
          "SINCE_SLACK": RCH_SLACK, "V2Error": RchV2Error, "ReminderFacts": RchFacts,
          "_is_number": lambda value: isinstance(value, (int, float)) and not isinstance(value, bool),
          "load_module": lambda name: types.SimpleNamespace(read=lambda state_dir: registry, parse_bounded=rch_store.parse_bounded),
          "read_record_file": lambda path, cap=1000000: (lambda p: json.loads(p.read_text()) if p.is_file() else None)(Path(path)),
          "read_reminders": lambda state_dir: rch_store.read_reminders(state_dir, parse=rch_store.parse_bounded),
          "write_reminders": rch_store.write_reminders,
          "rearm_item": lambda item, now: rch_rearm.rearm_item(item, now, new_id=lambda: "rearmed"),
          "note_self_wake": lambda state_dir, name, now: rch_rearm.note_self_wake(
              state_dir, name, now, read_record=lambda p: json.loads(p.read_text()) if p.is_file() else None),
          "_FLEETKIT_REMINDERS_CHAIN": [], "_fleetkit_note": lambda n, e: sys.stderr.write("note %s %s\n" % (n, e)),
          "_fleetkit_import": lambda cache, modname, probe: mod}
    funcs = {n.name: n for n in ast.parse(RCH_SRC).body if isinstance(n, ast.FunctionDef)}
    for name in tuple("_legacy_" + n for n in RCH_NAMES if n not in RCH_PRUNED) + RCH_NAMES + ("remove_reminders", "_via_fleetkit_chain", "_fleetkit_required"):
        exec(compile(ast.get_source_segment(RCH_SRC, funcs[name]), name, "exec"), ns)
    return ns


def rch_files(root):
    return {p.name: p.read_bytes() for p in sorted(Path(root).iterdir()) if p.is_file() and not p.name.endswith(".lock")}


def rch_item(ident, to="w", sender="w", at=RCH_NOW - 10, **more):
    return dict({"id": ident, "to": to, "from": sender, "at": at, "created": at - 5, "text": "t"}, **more)


def rch_world(tmp, items, wakes=None):
    (Path(tmp) / "reminders.json").write_text(json.dumps({"reminders": items}))
    if wakes is not None:
        (Path(tmp) / "self-wakes.json").write_text(json.dumps(wakes))


RCH_WORLDS = [
    ([], None),
    ([rch_item("a")], None),
    ([rch_item("a", at=RCH_NOW - 100), rch_item("b", to="x", sender="y")], {"w": {"at": RCH_NOW - 3000}}),
    ([rch_item("a", every=900, key="k", at=RCH_NOW - 100)], None),
    ([rch_item("a", every=900, key="k", at=RCH_NOW - 100), rch_item("n", every=900, key="k", at=RCH_NOW + 600)], None),
    ([rch_item("a", every=900, key="k", at=RCH_NOW - 100), rch_item("b"), rch_item("c", to="z", sender="q", at=RCH_NOW + 50)], {"w": {"at": "x"}}),
]


class RchParity(unittest.TestCase):
    def setUp(self):
        self.legacy = rch_namespace()

    def test_self_poll_chain_over_tables(self):
        wakes = [None, {}, {"w": {"at": RCH_NOW - 100}}, {"w": {"at": RCH_NOW - 2000}}, {"w": {"at": "x"}}, {"w": 5}, {"w": {"at": RCH_NOW + 5}}]
        for items, _ in RCH_WORLDS:
            for wake in wakes:
                for sender, to in (("w", "w"), ("w", "x"), ("", ""), (None, None), ("  ", "  ")):
                    for at, keyed in ((RCH_NOW + 60, False), (RCH_NOW + 900, False), (RCH_NOW + 60, True)):
                        with tempfile.TemporaryDirectory() as tmp:
                            rch_world(tmp, items, wake)
                            ns = self.legacy
                            want = ns["_legacy_self_poll_chain"](tmp, sender, to, at, RCH_NOW, keyed)
                            got = rch_mine.self_poll_chain(tmp, sender, to, at, RCH_NOW, keyed, read_record=ns["read_record_file"], read_reminders=ns["read_reminders"])
                            self.assertEqual(want, got, (items, wake, sender, to, at, keyed))

    def test_the_refusal_text_is_the_daemons(self):
        funcs = {n.name: n for n in ast.parse(RCH_SRC).body if isinstance(n, ast.FunctionDef)}
        theirs = [n.value for n in ast.walk(funcs["_legacy_self_poll_chain"]) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
        mine = [n.value for n in ast.walk(ast.parse((RCH_ROOT / "fleetkit/switchboard/reminders_chain.py").read_text())) if isinstance(n, ast.Constant)]
        for text in theirs:
            if "self-polling" in text or "--key" in text:
                self.assertIn(text, mine)

    def test_retired_orphans_over_tables(self):
        def reg(**more):
            return dict({"whole": True, "agents": {"live": 1}, "retired": {
                "gone": {"session": "s", "record": {}}, "nosess": {"record": {}}, "chart": {"session": "s", "record": {"charter": "c"}},
                "boss": {"session": "s", "record": {"role": "orchestrator"}}, "orch": {"session": "s", "record": {"kind": "orchestrator"}},
                "live": {"session": "s", "record": {}}, "up": {"session": "s", "record": 5}, "chief-of-staff": {"session": "s", "record": {}}}}, **more)
        items = [rch_item("1", to="gone"), rch_item("2", to="q", sender="gone"), rch_item("3", to="q", sender="gone", every=900), rch_item("4", to="nosess"),
                 rch_item("5", to="chart"), rch_item("6", to="boss"), rch_item("7", to="orch"), rch_item("8", to="live"), rch_item("9", to="up"),
                 rch_item("10", to="chief-of-staff"), rch_item("11", to="alive")]
        for registry in (reg(), reg(whole=False), {}, reg(agents={})):
            for discovery in (types.SimpleNamespace(agents={"alive": 1}), types.SimpleNamespace(agents={}, problems=["p"]), None):
                ns = rch_namespace(registry=registry)
                want = ns["_legacy_retired_orphans"]("/x", discovery, items)
                got = rch_mine.retired_orphans("/x", discovery, items, read_registry=ns["load_module"]("registry").read)
                self.assertEqual(want, got)

    def test_remove_delivered_writes_the_same_bytes(self):
        for items, wakes in RCH_WORLDS:
            for ids, extra in ((["a"], ()), (["a", "b"], ["c"]), ([], ["b"]), (["zz"], ["yy"]), ((), ()), (["a"], ["a"])):
                outs = []
                for use_mine in (False, True):
                    with tempfile.TemporaryDirectory() as tmp:
                        rch_world(tmp, items, wakes)
                        ns = self.legacy
                        if use_mine:
                            got = rch_mine.remove_delivered(tmp, ids, RCH_NOW, extra, read_reminders=ns["read_reminders"], write_reminders=ns["write_reminders"],
                                                            note_self_wake=ns["note_self_wake"], rearm_item=ns["rearm_item"])
                        else:
                            got = ns["_legacy_remove_delivered"](tmp, ids, RCH_NOW, extra)
                        outs.append((got, rch_files(tmp)))
                self.assertEqual(outs[0], outs[1], (items, wakes, ids, extra))

    def prune_world(self, tmp):
        items = [rch_item("a", to="w", at=RCH_NOW - 500), rch_item("b", to="w", at=RCH_NOW - 300), rch_item("c", to="bad", at=RCH_NOW - 10),
                 rch_item("d", to="nobody", at=RCH_NOW - 10), rch_item("e", to="gone", at=RCH_NOW - 10, sender="gone")]
        rch_world(tmp, items)
        registry = {"whole": True, "agents": {}, "retired": {"gone": {"session": "s", "record": {}}}}
        source = RchFacts(tmp, items)
        discovery = types.SimpleNamespace(agents={"w": types.SimpleNamespace(session_id="sw"), "bad": types.SimpleNamespace(session_id="bad"),
                                                  "gone": types.SimpleNamespace(session_id="sg")})
        return source, discovery, registry

    def test_prune_delivered_reminders_matches_the_golden(self):
        gold = json.loads((RCH_ROOT / "tests" / "switchboard" / "golden" / "reminders_p3a.json").read_text())["prune"]["world"]
        with tempfile.TemporaryDirectory() as tmp:
            source, discovery, registry = self.prune_world(tmp)
            ns = rch_namespace(registry=registry)
            engine = RchEngine(source, {"sw": {"reminder:a"}})
            got = rch_mine.prune_delivered_reminders(engine, discovery, facts_class=RchFacts, v2_error=RchV2Error, since_slack=RCH_SLACK, read_reminders=ns["read_reminders"],
                                                     retired_orphans=ns["retired_orphans"], remove_delivered=ns["remove_delivered"])
            seen = {"got": got, "files": {k: v.decode() for k, v in rch_files(tmp).items()}, "events": engine.events, "seen": engine.seen, "rearmed": source.rearmed}
        self.assertEqual(json.loads(json.dumps(seen)), gold)
        self.assertEqual(got, ["a"])
        self.assertIn(("sw", RCH_NOW - 500 - RCH_SLACK), engine.seen)

    def test_prune_without_a_reminder_source_is_empty(self):
        engine = types.SimpleNamespace(sources=[object()])
        self.assertEqual(rch_mine.prune_delivered_reminders(engine, None, facts_class=RchFacts, v2_error=RchV2Error, since_slack=1, read_reminders=None,
                                                            retired_orphans=None, remove_delivered=None), [])


class RchCutover(unittest.TestCase):
    """The real wrapper and the real public functions, with the real module (or a broken one) behind them."""

    def test_delegates_and_absent_fleetkit_uses_the_legacy_body(self):
        for mod in (rch_mine, None):
            with tempfile.TemporaryDirectory() as tmp:
                rch_world(tmp, [rch_item("a", every=900, key="k", at=RCH_NOW - 100)])
                ns = rch_namespace(mod)
                err = io.StringIO()
                with redirect_stderr(err):
                    self.assertIsNone(ns["self_poll_chain"](tmp, "w", "w", RCH_NOW + 5000, RCH_NOW, False))
                    self.assertIn("self-polling", ns["self_poll_chain"](tmp, "w", "w", RCH_NOW + 5, RCH_NOW, False))
                    gone, dropped, armed = ns["remove_delivered"](tmp, ["a"], RCH_NOW)
                    self.assertEqual((gone, dropped, [a["id"] for a in armed]), (["a"], [], ["rearmed"]))
                    self.assertEqual(ns["retired_orphans"](tmp, None, []), [])
                self.assertEqual(err.getvalue(), "")

    def test_the_wrapper_passes_the_daemons_own_since_slack(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, discovery, registry = RchParity.prune_world(self, tmp)
            ns = rch_namespace(rch_mine, registry)
            engine = RchEngine(source, {"sw": {"reminder:a"}})
            self.assertEqual(ns["prune_delivered_reminders"](engine, discovery), ["a"])
            self.assertIn(("sw", RCH_NOW - 500 - RCH_SLACK), engine.seen)
        text = (RCH_ROOT / "fleetkit" / "switchboard" / "reminders_chain.py").read_text()
        self.assertNotIn("SINCE_SLACK", text.replace("`since_slack`", ""))
        self.assertIn('since_slack=SINCE_SLACK', RCH_SRC)

    def test_a_failure_before_any_write_falls_back_with_one_stderr_line(self):
        def boom(*a, **k):
            raise RuntimeError("boom")
        broken = types.SimpleNamespace(ChainWriteError=rch_mine.ChainWriteError, **{n: boom for n in RCH_NAMES})
        with tempfile.TemporaryDirectory() as tmp:
            source, discovery, registry = RchParity.prune_world(self, tmp)
            ns = rch_namespace(broken, registry)
            engine = RchEngine(source, {"sw": {"reminder:a"}})
            err = io.StringIO()
            with redirect_stderr(err):
                self.assertIsNone(ns["self_poll_chain"](tmp, "w", "w", RCH_NOW + 5000, RCH_NOW, False))
                self.assertEqual(ns["retired_orphans"](tmp, discovery, []), [])
                self.assertEqual(ns["remove_delivered"](tmp, ["b"], RCH_NOW)[0], ["b"])
            self.assertTrue(all(line.startswith("note ") for line in err.getvalue().splitlines()))
            self.assertGreaterEqual(err.getvalue().count("boom"), 3)

    def test_a_plain_failure_before_the_first_write_inside_fleetkit_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            rch_world(tmp, [rch_item("a")])
            ns = rch_namespace(rch_mine)
            real, calls = ns["read_reminders"], []

            def flaky(state_dir):
                calls.append(1)
                if len(calls) == 1:
                    raise RuntimeError("first read fails")
                return real(state_dir)
            ns["read_reminders"] = flaky
            err = io.StringIO()
            with redirect_stderr(err):
                self.assertEqual(ns["remove_delivered"](tmp, ["a"], RCH_NOW)[0], ["a"])
            self.assertEqual(err.getvalue().count("\n"), 1)
            self.assertIn("first read fails", err.getvalue())

    def test_a_failed_read_of_the_removal_step_is_before_any_write_and_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            rch_world(tmp, [rch_item("a")])
            before = rch_files(tmp)
            ns = rch_namespace(rch_mine)
            real, calls = ns["read_reminders"], []

            def flaky(state_dir):
                calls.append(1)
                if len(calls) == 2:   # the read of the removal step, after the first read of the step above it
                    raise RuntimeError("removal read fails")
                return real(state_dir)
            ns["read_reminders"] = flaky
            err = io.StringIO()
            with redirect_stderr(err):
                self.assertEqual(ns["remove_delivered"](tmp, ["a"], RCH_NOW)[0], ["a"])
            self.assertEqual(err.getvalue().count("\n"), 1)
            self.assertIn("removal read fails", err.getvalue())
            self.assertNotEqual(rch_files(tmp), before)   # the legacy body removed it once

    def test_a_failed_write_is_raised_never_retried_and_leaves_the_bytes(self):
        for failure in (OSError("disk"), RchReminderError("refused")):
            with tempfile.TemporaryDirectory() as tmp:
                rch_world(tmp, [rch_item("a", every=900, key="k", at=RCH_NOW - 100)])
                before = rch_files(tmp)
                ns = rch_namespace(rch_mine)
                legacy_calls = []
                ns["_legacy_remove_delivered"] = lambda *a, **k: legacy_calls.append(1)

                def failing(state_dir, items, failure=failure):
                    raise failure
                ns["write_reminders"] = failing
                err = io.StringIO()
                with redirect_stderr(err), self.assertRaises(RchReminderError) as caught:
                    ns["remove_delivered"](tmp, ["a"], RCH_NOW)
                if isinstance(failure, RchReminderError):
                    self.assertIs(caught.exception, failure)
                self.assertEqual(legacy_calls, [])
                self.assertEqual(rch_files(tmp), before)   # byte for byte
                self.assertEqual(err.getvalue().count("\n"), 1)

    def test_a_failure_after_one_write_is_not_repeated(self):
        with tempfile.TemporaryDirectory() as tmp:
            rch_world(tmp, [rch_item("a", every=900, key="k", at=RCH_NOW - 100, to="w", sender="w")])
            ns = rch_namespace(rch_mine)
            ns["_legacy_remove_delivered"] = lambda *a, **k: self.fail("retried")

            def failing(state_dir, name, now):
                raise OSError("wake note")
            ns["note_self_wake"] = failing
            with redirect_stderr(io.StringIO()), self.assertRaises(RchReminderError):
                ns["remove_delivered"](tmp, ["a"], RCH_NOW)
            items = json.loads((Path(tmp) / "reminders.json").read_text())["reminders"]
            self.assertEqual([i["id"] for i in items], ["rearmed"])   # written once, not twice

    def test_a_failed_audit_after_the_removal_is_raised_never_retried(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, discovery, registry = RchParity.prune_world(self, tmp)
            ns = rch_namespace(rch_mine, registry)
            engine = RchEngine(source, {"sw": {"reminder:a"}}, audit_error=OSError("audit"))
            with redirect_stderr(io.StringIO()), self.assertRaises(RchReminderError):
                ns["prune_delivered_reminders"](engine, discovery)
            ids = [i["id"] for i in json.loads((Path(tmp) / "reminders.json").read_text())["reminders"]]
            self.assertNotIn("a", ids)   # the removal happened once; the failed audit did not bring it back or repeat it

    def test_each_real_wrapper_routes_through_the_fleetkit_wrapper_under_its_own_name(self):
        funcs = {n.name: n for n in ast.parse(RCH_SRC).body if isinstance(n, ast.FunctionDef)}
        for name in tuple(n for n in RCH_NAMES if n not in RCH_PRUNED):
            calls = [c for c in ast.walk(funcs[name]) if isinstance(c, ast.Call) and getattr(c.func, "id", "") == "_via_fleetkit_chain"]
            self.assertEqual(len(calls), 1, name)
            self.assertEqual((calls[0].args[0].value, calls[0].args[1].id), (name, "_legacy_" + name))

    def test_prune_is_direct_and_fails_loudly_without_fleetkit_or_on_a_call_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            source, discovery, registry = RchParity.prune_world(self, tmp)
            engine = RchEngine(source, {"sw": {"reminder:a"}})
            with self.assertRaisesRegex(ImportError, "fleetkit/ directory"):
                rch_namespace(None, registry)["prune_delivered_reminders"](engine, discovery)
            self.assertNotIn("_legacy_prune_delivered_reminders", RCH_SRC)

    def test_add_reminder_still_refuses_through_the_public_chain_check(self):
        funcs = {n.name: n for n in ast.parse(RCH_SRC).body if isinstance(n, ast.FunctionDef)}
        names = {getattr(c.func, "id", "") for c in ast.walk(funcs["add_reminder"]) if isinstance(c, ast.Call)}
        self.assertIn("self_poll_chain", names)
        self.assertNotIn("_legacy_self_poll_chain", names)


class RchHygiene(unittest.TestCase):
    def test_imports_stay_in_the_allowed_layers(self):
        text = (RCH_ROOT / "fleetkit" / "switchboard" / "reminders_chain.py").read_text()
        for node in ast.walk(ast.parse(text)):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else (
                [node.module] if isinstance(node, ast.ImportFrom) and node.module else [])
            for name in names:
                self.assertTrue(name.split(".")[0] in ("__future__", "pathlib") or name.startswith("fleetkit.switchboard."), name)
        for word in ("environ", "logging", "subprocess", "time.time", "datetime", "utcnow", "json"):
            self.assertNotIn(word, text)

    def test_the_protected_roles_equal_the_daemons(self):
        tree = ast.parse(RCH_SRC)
        theirs = [ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "PROTECTED_ROLES"]
        self.assertEqual(theirs, [rch_mine.PROTECTED_ROLES])


if __name__ == "__main__":
    unittest.main()
