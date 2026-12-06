"""The S6f-2d cutover: tools/fleet_hud_inspector.py delegates adapt_findings, exit_reason and inspector to fleetkit.hud.inspector and falls back to the legacy bodies."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import sys
import unittest
from pathlib import Path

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


def hic_calls(mod, prefix):
    out = []
    for row in HIC_ROWS:
        for text in HIC_TEXTS:
            if isinstance(row, dict):   # the legacy exit_reason raises on a non-row, and so does fleetkit's: the failure line is then expected
                out.append(hic_run(getattr(mod, prefix + "exit_reason"), row, text))
            for wake in HIC_WAKES:
                out.append(hic_run(getattr(mod, prefix + "inspector"), row, text, wake))
    out += [hic_run(getattr(mod, prefix + "adapt_findings"), t, n) for t in HIC_TEXTS + [7] for n in (2048, 10, 0, None)]
    return out


class HicDelegates(unittest.TestCase):
    def test_equal_to_legacy_and_uses_fleetkit(self):
        mod = hic_load()
        with hic_stderr() as err:
            self.assertEqual(hic_calls(mod, ""), hic_calls(mod, "_legacy_"))
        self.assertEqual(err.getvalue(), "")
        self.assertIsNotNone(mod._fleetkit_hud_inspector())

    def test_the_public_names_return_what_fleetkit_returns(self):
        mod = hic_load()

        class Stub:
            adapt_findings = staticmethod(lambda text, limit: ("hic-a", limit))
            exit_reason = staticmethod(lambda row, text: ("hic-b", text))
            inspector = staticmethod(lambda row, findings, wake: ("hic-c", findings, wake))
        mod._FLEETKIT_HUD_INSPECTOR[:] = [Stub()]
        with hic_stderr() as err:
            got = [mod.adapt_findings("t", 5), mod.exit_reason({}, "u"), mod.inspector({}, "f", "w")]
        self.assertEqual(got, [("hic-a", 5), ("hic-b", "u"), ("hic-c", "f", "w")])
        self.assertEqual(err.getvalue(), "")

    def test_inspector_hands_an_unreadable_row_to_the_legacy_body_without_calling_fleetkit(self):
        mod = hic_load()

        class Boom:
            def inspector(self, row, findings, wake):
                raise RuntimeError("must not be called")
        mod._FLEETKIT_HUD_INSPECTOR[:] = [Boom()]
        with hic_stderr() as err:
            got = [mod.inspector(r, "t", None) for r in ("x", None)]
        self.assertEqual(got, [mod._legacy_inspector(r, "t", None) for r in ("x", None)])
        self.assertIn("warning: not a readable session row", got[0]["tabs"]["summary"])
        self.assertEqual(err.getvalue(), "")

    def test_a_raising_inspector_and_exit_reason_write_one_line_and_the_legacy_result_stands(self):
        mod = hic_load()

        class Boom:
            def inspector(self, row, findings, wake):
                raise RuntimeError("boom")

            def exit_reason(self, row, text):
                raise RuntimeError("boom")
        mod._FLEETKIT_HUD_INSPECTOR[:] = [Boom()]
        row = {"state": "stuck", "session_id": "ses_example1"}
        with hic_stderr() as err:
            a = mod.inspector(row, "t", None)
            b = mod.exit_reason(row, "t")
        self.assertEqual(a, mod._legacy_inspector(row, "t", None))
        self.assertEqual(b, mod._legacy_exit_reason(row, "t"))
        self.assertEqual(len(err.getvalue().splitlines()), 2)

    def test_resolver_caches(self):
        mod = hic_load()
        first = mod._fleetkit_hud_inspector()
        self.assertIs(first, mod._fleetkit_hud_inspector())
        self.assertEqual(len(mod._FLEETKIT_HUD_INSPECTOR), 1)


class HicFallsBack(unittest.TestCase):
    def test_absent_package_is_silent(self):
        mod = hic_load()
        mod._FLEETKIT_HUD_INSPECTOR[:] = [None]
        with hic_stderr() as err:
            self.assertEqual(hic_calls(mod, ""), hic_calls(mod, "_legacy_"))
        self.assertEqual(err.getvalue(), "")

    def test_raising_function_writes_one_line_each_time(self):
        mod = hic_load()

        class Boom:
            def adapt_findings(self, text, limit):
                raise RuntimeError("boom")
        mod._FLEETKIT_HUD_INSPECTOR[:] = [Boom()]
        with hic_stderr() as err:
            a = mod.adapt_findings("x\x1b[0m", 5)
            b = mod.adapt_findings("x\x1b[0m", 5)
            c = mod.exit_reason({"state": "stuck"})   # attribute missing: legacy, no line
        self.assertEqual(a, b)
        self.assertEqual(a, mod._legacy_adapt_findings("x\x1b[0m", 5))
        self.assertEqual(c, mod._legacy_exit_reason({"state": "stuck"}))
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertIn("adapt_findings", lines[0])
        self.assertIn("RuntimeError: boom", lines[0])


if __name__ == "__main__":
    unittest.main()
