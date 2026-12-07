"""fleetkit.switchboard.push_watch: parity with golden answers recorded from the legacy bodies of bin/push_watch.py (now deleted)."""
from __future__ import annotations

import ast
import builtins
import importlib.util
import io
import json
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import push_watch as pwk_mine  # noqa: E402

PWK_ROOT = Path(__file__).resolve().parents[2]
PWK_SRC = PWK_ROOT / "bin" / "push_watch.py"
PWK_GOLDEN = json.loads((Path(__file__).resolve().parent / "golden" / "push_watch.json").read_text(encoding="utf-8"))
PWK_WRAP = {"settings": "settings", "_clean": "clean", "land_trailer": "land_trailer", "_login": "login", "_hms": "hms", "_is_limit": "is_limit",
            "_dicts": "dicts", "item_text": "item_text"}


def pwk_real_module():
    """The real bin/push_watch.py executed as a module (a fresh copy, its fleetkit slot empty)."""
    spec = importlib.util.spec_from_file_location("pwk_bin_push_watch", str(PWK_SRC))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestFleetkitPushWatch(unittest.TestCase):
    """The fleetkit-backed public functions against the golden answers of the deleted legacy bodies (tests/switchboard/golden/push_watch.json)."""

    def test_settings(self):
        for cfg, want in PWK_GOLDEN["settings"]:
            self.assertEqual(pwk_mine.settings(cfg), want, repr(cfg))
            self.assertEqual(pwk_real_module().settings(cfg), want, repr(cfg))
        self.assertEqual(PWK_GOLDEN["defaults"], pwk_mine.DEFAULTS)

    def test_clean(self):
        for text, limit, want in PWK_GOLDEN["clean"]:
            self.assertEqual(pwk_mine.clean(text, limit), want)
            self.assertEqual(pwk_real_module()._clean(text, limit), want)

    def test_land_trailer(self):
        for message, want in PWK_GOLDEN["land_trailer"]:
            self.assertEqual(pwk_mine.land_trailer(message), want, repr(message))
        self.assertEqual(PWK_GOLDEN["constants"]["LAND_TRAILER"], pwk_mine.LAND_TRAILER.pattern)

    def test_login_and_dicts(self):
        for commit, want in PWK_GOLDEN["login"]:
            self.assertEqual(pwk_mine.login(commit), want)
        for value, want in PWK_GOLDEN["dicts"]:
            self.assertEqual(pwk_mine.dicts(value), want)

    def test_hms_and_is_limit(self):
        for epoch, want in PWK_GOLDEN["hms"]:
            self.assertEqual(pwk_mine.hms(epoch), want)
        for err, want in PWK_GOLDEN["is_limit"]:
            self.assertEqual(pwk_mine.is_limit(err), want, repr(err))

    def test_item_text(self):
        for args, want in PWK_GOLDEN["item_text"]:
            self.assertEqual(pwk_mine.item_text(*args), want)
            self.assertEqual(pwk_real_module().item_text(*args), want)
        self.assertEqual((PWK_GOLDEN["constants"]["SUBJECT_MAX"], PWK_GOLDEN["constants"]["PATH_MAX"]), (pwk_mine.SUBJECT_MAX, pwk_mine.PATH_MAX))


class TestFleetkitPushWatchHygiene(unittest.TestCase):
    def test_imports_only_stdlib_and_no_io(self):
        text = (PWK_ROOT / "fleetkit" / "switchboard" / "push_watch.py").read_text(encoding="utf-8")
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, ast.Import):
                mods = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                mods = [node.module or ""]
            else:
                continue
            for mod in mods:
                self.assertTrue(mod.split(".")[0] in ("__future__", "re", "datetime") or mod.startswith("fleetkit.core"), mod)
        for bad in ("open(", "os.", "environ", "logging", "time.time(", "subprocess", "socket", "now()"):
            self.assertNotIn(bad, text, bad)


class TestFleetkitPushWatchCutover(unittest.TestCase):
    def test_wrappers_delegate_to_fleetkit(self):
        mod = pwk_real_module()
        mod._FLEETKIT_PUSH_WATCH[:] = [pwk_mine]
        self.assertIs(mod._fleetkit_push_watch(), pwk_mine)
        for old, new in PWK_WRAP.items():
            calls = []
            original = getattr(pwk_mine, new)
            setattr(pwk_mine, new, lambda *a, _c=calls, **k: _c.append(a) or "fk")
            try:
                args = {"settings": ({},), "_clean": ("a", 3), "land_trailer": ("m",), "_login": ({},), "_hms": (0,), "_is_limit": ("x",), "_dicts": ({},),
                        "item_text": ("w", "b", "0123456789", {})}[old]
                self.assertEqual(getattr(mod, old)(*args), "fk", old)
            finally:
                setattr(pwk_mine, new, original)
            self.assertEqual(len(calls), 1, old)

    def test_a_fleetkit_failure_propagates_with_the_same_message(self):
        mod = pwk_real_module()

        class Broken:
            def clean(self, *a):
                raise RuntimeError("boom")
        mod._FLEETKIT_PUSH_WATCH[:] = [Broken()]
        err = io.StringIO()
        with redirect_stderr(err), self.assertRaises(RuntimeError) as caught:
            mod._clean("a", 10)
        self.assertEqual(str(caught.exception), "boom")
        self.assertEqual(err.getvalue(), "")

    def test_a_missing_fleetkit_fails_loudly_naming_the_directory(self):
        mod = pwk_real_module()
        mod._FLEETKIT_PUSH_WATCH[:] = []
        saved = {k: sys.modules.pop(k) for k in list(sys.modules) if k == "fleetkit" or k.startswith("fleetkit.")}
        real_import = builtins.__import__

        def refuse(name, *a, **k):
            if name.startswith("fleetkit"):
                raise ModuleNotFoundError("No module named 'fleetkit'", name="fleetkit")
            return real_import(name, *a, **k)
        builtins.__import__ = refuse
        try:
            with self.assertRaises(ImportError) as caught:
                mod._clean("a", 3)
        finally:
            builtins.__import__ = real_import
            sys.modules.update(saved)
        self.assertIn("fleetkit/", str(caught.exception))

    def test_the_real_module_resolves_fleetkit(self):
        mod = pwk_real_module()
        self.assertEqual(mod._fleetkit_push_watch().__name__, "fleetkit.switchboard.push_watch")

    def test_no_legacy_body_is_left(self):
        self.assertNotIn("_legacy_", PWK_SRC.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
