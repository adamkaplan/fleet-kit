"""fleetkit.switchboard.push_watch: parity with the real pure functions of bin/push_watch.py."""
from __future__ import annotations

import ast
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.switchboard import push_watch as pwk_mine  # noqa: E402

PWK_ROOT = Path(__file__).resolve().parents[2]
PWK_SRC = PWK_ROOT / "bin" / "push_watch.py"
PWK_FUNCS = ("settings", "_clean", "land_trailer", "_login", "_hms", "_is_limit", "_dicts", "item_text")
PWK_NAMES = ("SUBJECT_MAX", "PATH_MAX", "DEFAULTS", "LAND_TRAILER", "_clean_plain")


def pwk_load_real():
    """Exec the real definitions picked BY NAME. The legacy file defines `_clean` twice (the second wraps the first through `_clean_plain = _clean`):
    exactly two are expected, and the LAST one is the one that runs, so it is the one compared. A changed count means the legacy file changed
    and this test must be revisited."""
    tree = ast.parse(PWK_SRC.read_text(encoding="utf-8"))
    body = []
    cleans = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_clean"]
    assert len(cleans) == 2, "bin/push_watch.py defines _clean %d times, not 2: the legacy file changed and this test must be revisited" % len(cleans)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in PWK_FUNCS:
            body.append(node)
        elif isinstance(node, ast.Assign) and any(getattr(t, "id", "") in PWK_NAMES for t in node.targets):
            body.append(node)
    ns = {"re": re}
    exec(compile(ast.Module(body=body, type_ignores=[]), str(PWK_SRC), "exec"), ns)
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
        tree = ast.parse(PWK_SRC.read_text(encoding="utf-8"))
        self.assertEqual(len([n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_clean"]), 2,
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


if __name__ == "__main__":
    unittest.main()
