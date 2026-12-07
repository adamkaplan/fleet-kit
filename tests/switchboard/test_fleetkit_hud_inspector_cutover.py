"""The S6f-2d cutover: tools/fleet_hud_inspector.py delegates adapt_findings, exit_reason and inspector to fleetkit.hud.inspector directly.

The answers are compared with the golden recorded from the deleted legacy bodies (see test_fleetkit_hud_inspector.py); a fleetkit failure is loud."""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

HIC_ROOT = Path(__file__).resolve().parents[2]
HIC_ROWS = [
    {"session_id": "ses_example1", "repo": "acme-org/widget-service", "ref": "main", "state": "failed", "round_num": 2, "candidate_sha": "abcdef1234567890"},
    {"name": "widget-api", "state": "running", "branch": "b", "rounds": 1}, {"state": "completed", "landed_sha": "f" * 40},
    {"state": "stuck"}, {}, "x", None,
]
HIC_TEXTS = [None, "", "land: check FAILED: lint\nLand-Council: ran: a=approve", "\x1b[31mred\x1b[0m\r\nUnresolved council finding P2", "Terminal landing stop: x", "a\n" * 3000]
HIC_WAKES = [None, "tail\nlines", ["a", "b"], 5]


def hic_load():
    spec = importlib.util.spec_from_file_location("hic_fleet_hud_inspector", HIC_ROOT / "tools" / "fleet_hud_inspector.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@contextlib.contextmanager
def hic_stderr():
    buf = io.StringIO()
    old = sys.stderr
    sys.stderr = buf
    try:
        yield buf
    finally:
        sys.stderr = old


def hic_run(fn, *args):
    try:
        return ("ok", fn(*args))
    except Exception as err:
        return ("raised", type(err).__name__)


def hic_dig(obj):
    return hashlib.sha256(repr(obj).encode()).hexdigest()[:20]


def hic_golden():
    return json.loads((HIC_ROOT / "tests" / "switchboard" / "golden" / "fleet_hud_inspector.json").read_text())


def hic_calls(mod):
    out = []
    for row in HIC_ROWS:
        for text in HIC_TEXTS:
            if isinstance(row, dict):
                out.append(hic_run(mod.exit_reason, row, text))
            for wake in HIC_WAKES:
                out.append(hic_run(mod.inspector, row, text, wake))
    out += [hic_run(mod.adapt_findings, t, n) for t in HIC_TEXTS + [7] for n in (2048, 10, 0, None)]
    return out


class HicDelegates(unittest.TestCase):
    def test_equal_to_the_golden_and_uses_fleetkit(self):
        mod = hic_load()
        with hic_stderr() as err:
            got = hic_calls(mod)
        self.assertEqual([hic_dig(x) for x in got], hic_golden()["cutover"])
        self.assertEqual(err.getvalue(), "")
        self.assertIsNotNone(mod._fleetkit_hud_inspector())

    def test_an_unreadable_row_is_answered_by_fleetkit(self):
        mod = hic_load()
        got = [mod.inspector(r, "t", None) for r in ("x", None)]
        self.assertEqual([hic_dig(x) for x in got], hic_golden()["unreadable_row"])
        self.assertIn("warning: not a readable session row", got[0]["tabs"]["summary"])

    def test_the_public_names_return_what_fleetkit_returns(self):
        mod = hic_load()

        class Stub:
            adapt_findings = staticmethod(lambda text, limit: ("hic-a", limit))
            exit_reason = staticmethod(lambda row, text: ("hic-b", text))
            inspector = staticmethod(lambda row, findings, wake: ("hic-c", findings, wake))
        mod._FLEETKIT_HUD_INSPECTOR[:] = [Stub()]
        with hic_stderr() as err:
            got = [mod.adapt_findings("t", 5), mod.exit_reason({}, "u"), mod.inspector({}, "f", "w"), mod.inspector("x", "f", "w")]
        self.assertEqual(got, [("hic-a", 5), ("hic-b", "u"), ("hic-c", "f", "w"), ("hic-c", "f", "w")])
        self.assertEqual(err.getvalue(), "")

    def test_resolver_caches(self):
        mod = hic_load()
        first = mod._fleetkit_hud_inspector()
        self.assertIs(first, mod._fleetkit_hud_inspector())
        self.assertEqual(len(mod._FLEETKIT_HUD_INSPECTOR), 1)


class HicFailsLoudly(unittest.TestCase):
    def test_a_raising_function_is_raised_as_runtime_error_with_type_and_text(self):
        mod = hic_load()

        class Boom:
            def inspector(self, row, findings, wake):
                raise ValueError("boom")

            def exit_reason(self, row, text):
                raise KeyError()
        mod._FLEETKIT_HUD_INSPECTOR[:] = [Boom()]
        with self.assertRaises(RuntimeError) as a:
            mod.inspector({"state": "stuck"}, "t", None)
        self.assertIn("ValueError: boom", str(a.exception))
        self.assertIn("inspector", str(a.exception))
        with self.assertRaises(RuntimeError) as b:
            mod.exit_reason({"state": "stuck"})
        self.assertIn("KeyError", str(b.exception))
        with self.assertRaises(RuntimeError) as c:
            mod.adapt_findings("x")   # attribute missing: said, never answered silently
        self.assertIn("AttributeError", str(c.exception))

    def _import_with(self, blocked_exc):
        mod = hic_load()
        saved = {k: sys.modules.pop(k) for k in list(sys.modules) if k == "fleetkit" or k.startswith("fleetkit.")}
        real = __import__

        def fake(name, *a, **k):
            if name.startswith("fleetkit"):
                raise blocked_exc
            return real(name, *a, **k)
        mod._FLEETKIT_HUD_INSPECTOR[:] = []
        try:
            with mock.patch("builtins.__import__", fake):
                with self.assertRaises(ImportError) as ctx:
                    mod._fleetkit_hud_inspector()
        finally:
            sys.modules.update(saved)
        return str(ctx.exception)

    def test_a_missing_package_names_the_directory(self):
        text = self._import_with(ModuleNotFoundError("No module named 'fleetkit'", name="fleetkit"))
        self.assertIn("fleetkit/ directory missing", text)
        self.assertIn("ModuleNotFoundError", text)

    def test_another_import_failure_carries_its_cause_and_is_not_a_missing_directory(self):
        text = self._import_with(ImportError("cannot import name 'x' from 'fleetkit.hud.inspector'", name="x"))
        self.assertNotIn("directory missing", text)
        self.assertIn("cannot import name 'x'", text)
        text = self._import_with(SyntaxError("bad syntax here"))
        self.assertNotIn("directory missing", text)
        self.assertIn("SyntaxError", text)
        self.assertIn("bad syntax here", text)


if __name__ == "__main__":
    unittest.main()
