"""Every guarded fleetkit resolver computes the repository root (where fleetkit/ sits) from its own file's real path."""
from __future__ import annotations

import ast
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

frr_ROOT = Path(__file__).resolve().parents[2]
frr_DIRS = ("bin", "tools")


def frr_expressions(path):
    """[(line, source of the expression)] for every `root = <expr using __file__>` in a file that talks to fleetkit."""
    text = path.read_text(encoding="utf-8", errors="replace")
    if "fleetkit" not in text:
        return []
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    found = []
    for node in ast.walk(tree):
        if (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id == "root"
                and any(isinstance(n, ast.Name) and n.id == "__file__" for n in ast.walk(node.value))):
            found.append((node.lineno, ast.get_source_segment(text, node.value)))
    return found


def frr_files():
    out = []
    for d in frr_DIRS:
        for p in sorted((frr_ROOT / d).rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts and p.suffix in ("", ".py") and p.name != "test-switchboard" and frr_expressions(p):
                out.append(p)
    return out


def frr_contexts(path):
    """The __file__ values a resolver runs under: its own path, and for a part also the daemon entry that execs it."""
    out = [path.resolve()]
    if path.parent.name == "switchboard" and path.parent.parent.name == "bin":
        out.append((frr_ROOT / "bin" / "fleet-switchboard").resolve())
    return out


def frr_evaluate(expr, file_path):
    import os.path as _p
    return eval(expr, {"os": os, "_p": _p, "Path": Path, "__file__": str(file_path)})


class FrrRootsAreTheRepository(unittest.TestCase):
    def test_there_are_resolvers(self):
        names = {p.name for p in frr_files()}
        self.assertIn("fleet-heartbeat", names)
        self.assertIn("decision.py", names)

    def test_every_root_is_the_repository_root(self):
        for p in frr_files():
            for line, expr in frr_expressions(p):
                for ctx in frr_contexts(p):
                    with self.subTest(file=str(p.relative_to(frr_ROOT)), line=line, ctx=ctx.name):
                        got = os.path.realpath(frr_evaluate(expr, ctx))
                        self.assertEqual(got, os.path.realpath(frr_ROOT), "%s: %s" % (p.name, expr))

    def test_the_two_dirname_idiom_is_wrong_for_a_part(self):
        part = frr_ROOT / "bin" / "switchboard" / "decision.py"
        two = "_p.dirname(_p.dirname(_p.abspath(__file__)))"
        self.assertNotEqual(os.path.realpath(frr_evaluate(two, part)), os.path.realpath(frr_ROOT))
        self.assertEqual(os.path.realpath(frr_evaluate(two, part)), os.path.realpath(frr_ROOT / "bin"))

    def test_the_three_dirname_idiom_is_wrong_for_the_daemon_entry(self):
        three = "_p.dirname(_p.dirname(_p.dirname(_p.abspath(__file__))))"
        entry = frr_ROOT / "bin" / "fleet-switchboard"
        self.assertNotEqual(os.path.realpath(frr_evaluate(three, entry)), os.path.realpath(frr_ROOT))


class FrrRootsImport(unittest.TestCase):
    def test_fleetkit_imports_from_each_resolver_root_with_only_bin_on_the_path(self):
        code = (
            "import sys\n"
            "sys.path[:] = [sys.argv[1]]\n"
            "try:\n    import fleetkit\n    sys.exit(3)\n"
            "except ImportError:\n    pass\n"
            "sys.path.insert(0, sys.argv[2])\n"
            "import fleetkit.switchboard\n"
        )
        for p in frr_files():
            for line, expr in frr_expressions(p):
                for ctx in frr_contexts(p):
                  with self.subTest(file=str(p.relative_to(frr_ROOT)), line=line, ctx=ctx.name):
                    root = frr_evaluate(expr, ctx)
                    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
                    done = subprocess.run([sys.executable, "-I", "-c", code, str(frr_ROOT / "bin"), root],
                                          cwd="/", env=env, capture_output=True, text=True, timeout=60)
                    self.assertEqual(done.returncode, 0, done.stderr[-300:])


if __name__ == "__main__":
    unittest.main()
