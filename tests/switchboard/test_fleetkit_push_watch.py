"""fleetkit.switchboard.push_watch: parity with the real pure functions of bin/push_watch.py."""
from __future__ import annotations

import ast
import importlib.util
import io
import re
import sys
import unittest
from contextlib import redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import push_watch as pwk_mine  # noqa: E402

PWK_ROOT = Path(__file__).resolve().parents[2]
PWK_SRC = PWK_ROOT / "bin" / "push_watch.py"
PWK_FUNCS = ("_legacy_settings", "_legacy_clean", "_legacy_land_trailer", "_legacy_login", "_legacy_hms", "_legacy_is_limit", "_legacy_dicts", "_legacy_item_text")
PWK_NAMES = ("SUBJECT_MAX", "PATH_MAX", "DEFAULTS", "LAND_TRAILER")
PWK_WRAP = {"settings": "settings", "_clean": "clean", "land_trailer": "land_trailer", "_login": "login", "_hms": "hms", "_is_limit": "is_limit",
            "_dicts": "dicts", "item_text": "item_text"}


def pwk_tree():
    return ast.parse(PWK_SRC.read_text(encoding="utf-8"))


def pwk_load_real():
    """Exec the legacy bodies (`_legacy_*`) picked BY NAME from the real source. Exactly one `_clean` wrapper and one `_legacy_clean` are expected
    (the shadowed earlier duplicate is gone); a changed count means the legacy file changed and this test must be revisited."""
    tree = pwk_tree()
    body = []
    for name in ("_clean", "_legacy_clean"):
        found = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == name]
        assert len(found) == 1, "bin/push_watch.py defines %s %d times, not 1" % (name, len(found))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in PWK_FUNCS:
            body.append(node)
        elif isinstance(node, ast.Assign) and any(getattr(t, "id", "") in PWK_NAMES for t in node.targets):
            body.append(node)
    ns = {"re": re}
    exec(compile(ast.Module(body=body, type_ignores=[]), str(PWK_SRC), "exec"), ns)
    ns["_clean"] = ns["_legacy_clean"]
    ns["_hms"] = ns["_legacy_hms"]
    ns["_login"] = ns["_legacy_login"]
    ns["_is_limit"] = ns["_legacy_is_limit"]
    ns["_dicts"] = ns["_legacy_dicts"]
    ns["item_text"] = ns["_legacy_item_text"]
    ns["land_trailer"] = ns["_legacy_land_trailer"]
    ns["settings"] = ns["_legacy_settings"]
    return ns


PWK_COMMITS = [
    {}, {"files": []}, {"files": "x", "stats": "y"},
    {"files": [{"filename": "a.py", "additions": 3, "deletions": 1}, {"filename": "b`<>@\"c", "additions": True}, "junk", {"filename": 5}, {"filename": "d"}],
     "commit": {"message": "Fix @bob \"it\"\nbody"}, "author": {"login": "al!ce_9"}},
    {"files": [{"filename": "x" * 300}], "stats": {"additions": 4, "deletions": 6}, "commit": {"message": "s" * 300}},
    {"stats": {"additions": True, "deletions": 2}, "commit": {"message": None}},
    {"commit": "notdict", "author": {"login": ""}}, {"author": {"login": "x" * 80}}, {"author": "n"}, {"author": {"login": 7}},
]


class TestFleetkitPushWatch(unittest.TestCase):
    real = pwk_load_real()

    def test_settings(self):
        for cfg in (None, {}, {"enabled": False}, {"enabled": 1}, {"interval": 5}, {"interval": True}, {"interval": -1}, {"quiet_minutes": 2.5, "x": 1}):
            self.assertEqual(self.real["settings"](cfg), pwk_mine.settings(cfg), repr(cfg))
        self.assertEqual(self.real["DEFAULTS"], pwk_mine.DEFAULTS)

    def test_clean(self):
        for text in ("", "a\x00b", "`x<y>@z\"w", 5, None, "é" * 300, "  pad  ", "a\x9fb"):
            for limit in (0, 1, 5, 80, 500):
                self.assertEqual(self.real["_clean"](text, limit), pwk_mine.clean(text, limit))

    def test_clean_selection_guard(self):
        self.assertEqual(len([n for n in pwk_tree().body if isinstance(n, ast.FunctionDef) and n.name == "_clean"]), 1,
                         "a changed count means the legacy file changed and this test must be revisited")

    def test_land_trailer(self):
        messages = [None, 5, "", "subject", "s\n\nLand-Checks: ok", "s\n\nLanded-by: x", "Land-Checks:\n", "s\r\n\r\nLand-A-b :  v", "s\n\nLand-Checks: ok\n\nmore",
                    "Land-Checks: quoted\n\nbody", "s\n \t\nLand-X: y\nother"]
        for message in messages:
            self.assertEqual(self.real["land_trailer"](message), pwk_mine.land_trailer(message), repr(message))
        self.assertEqual(self.real["LAND_TRAILER"].pattern, pwk_mine.LAND_TRAILER.pattern)

    def test_login_and_dicts(self):
        for commit in PWK_COMMITS:
            self.assertEqual(self.real["_login"](commit), pwk_mine.login(commit))
        for value in (None, 1, {}, {"a": 1}, [{"a": 1}, 2, [{"b": 2}, 3]], [[{"c": 1}], "s"]):
            self.assertEqual(self.real["_dicts"](value), pwk_mine.dicts(value))

    def test_hms_and_is_limit(self):
        for epoch in (0, 1, 86399, 1700000000, 1700000000.9):
            self.assertEqual(self.real["_hms"](epoch), pwk_mine.hms(epoch))
        for err in ("", "HTTP 429", "x429", "4290", "sha 1429ab", "Rate Limit hit", "(429)", None, 429, "rate  limit"):
            self.assertEqual(self.real["_is_limit"](err), pwk_mine.is_limit(err), repr(err))

    def test_item_text(self):
        for commit in PWK_COMMITS:
            for kind, quiet, pushed_at, made in (("push", None, None, None), ("quiet", 12, 1700000000, None), ("quiet", 3, 1700000000, 1699990000)):
                args = ("wk@\"1`", "feat/`x`", "0123456789abcdef", commit, kind, quiet, pushed_at, made)
                self.assertEqual(self.real["item_text"](*args), pwk_mine.item_text(*args))
        self.assertEqual((self.real["SUBJECT_MAX"], self.real["PATH_MAX"]), (pwk_mine.SUBJECT_MAX, pwk_mine.PATH_MAX))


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


def pwk_real_module():
    """The real bin/push_watch.py executed as a module (a fresh copy, its fleetkit slot empty)."""
    spec = importlib.util.spec_from_file_location("pwk_bin_push_watch", str(PWK_SRC))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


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

    def test_a_fleetkit_failure_is_noted_once_and_the_legacy_body_answers(self):
        mod = pwk_real_module()

        class Broken:
            def clean(self, *a):
                raise RuntimeError("boom")
        mod._FLEETKIT_PUSH_WATCH[:] = [Broken()]
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(mod._clean("a@b\"c", 10), "ab'c")
            self.assertEqual(mod._clean("x", 10), "x")
        self.assertEqual(err.getvalue().count("fleetkit clean failed"), 1)

    def test_a_missing_fleetkit_is_the_legacy_case(self):
        mod = pwk_real_module()
        mod._FLEETKIT_PUSH_WATCH[:] = [None]
        self.assertEqual(mod._clean("a@b", 10), "ab")
        self.assertEqual(mod._is_limit("HTTP 429"), True)
        self.assertEqual(mod.settings({"interval": 5})["interval"], 5)

    def test_the_real_module_resolves_fleetkit(self):
        mod = pwk_real_module()
        self.assertEqual(mod._fleetkit_push_watch().__name__, "fleetkit.switchboard.push_watch")

    def test_the_legacy_file_has_one_clean_and_no_clean_plain(self):
        text = PWK_SRC.read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r"^def _clean\(", text, re.M)), 1)
        self.assertNotIn("_clean_plain", text)


if __name__ == "__main__":
    unittest.main()
