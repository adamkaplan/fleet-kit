"""Fleet Command Step 0a: the Lean skeleton, mise.toml and tier1.sh."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

fc0_REPO = Path(__file__).resolve().parents[2]
fc0_TIER1 = fc0_REPO / "tier1.sh"
fc0_FORBIDDEN = re.compile(r"\b(sorry|admit|native_decide|axiom)\b")


def fc0_run(args, env_extra=None, path=None):
    env = dict(os.environ)
    env.update(env_extra or {})
    if path is not None:
        env["PATH"] = path
    return subprocess.run(["bash", str(fc0_TIER1)] + args, capture_output=True, text=True, env=env, timeout=60)


def fc0_path_without_lake(tmp):
    """A PATH holding only the tools tier1.sh needs, and no lake."""
    bindir = Path(tmp) / "bin"
    bindir.mkdir()
    for tool in ("bash", "dirname", "grep", "git"):
        found = shutil.which(tool)
        if found:
            (bindir / tool).symlink_to(found)
    return str(bindir)


class fc0_TestStep0a(unittest.TestCase):
    def test_script_is_valid_bash(self):
        r = subprocess.run(["bash", "-n", str(fc0_TIER1)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_help(self):
        r = fc0_run(["--help"])
        self.assertEqual(r.returncode, 0)
        self.assertIn("--strict", r.stdout)
        self.assertIn("--only", r.stdout)

    def test_unknown_step_is_refused(self):
        self.assertNotEqual(fc0_run(["--only", "nope"]).returncode, 0)

    def test_lean_skips_without_lake_and_strict_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = fc0_path_without_lake(tmp)
            r = fc0_run(["--only", "lean"], path=path)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("SKIP lean", r.stdout)
            r = fc0_run(["--only", "lean", "--strict"], path=path)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("FAIL lean", r.stdout)

    def test_forbidden_tokens_fail_on_planted_and_pass_on_clean(self):
        for token in ("sorry", "admit", "native_decide", "axiom"):
            with tempfile.TemporaryDirectory() as tmp:
                (Path(tmp) / "fsm" / "Sub").mkdir(parents=True)
                (Path(tmp) / "fsm" / "Sub" / "A.lean").write_text("theorem t : True := by\n  %s\n" % token)
                r = fc0_run(["--only", "forbidden-tokens"], {"FLEET_TIER1_ROOT": tmp})
                self.assertNotEqual(r.returncode, 0, token)
                self.assertIn("FAIL forbidden-tokens", r.stdout)
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "fsm").mkdir()
            (Path(tmp) / "fsm" / "A.lean").write_text("def x : Nat := 1\n")
            r = fc0_run(["--only", "forbidden-tokens"], {"FLEET_TIER1_ROOT": tmp})
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertIn("PASS forbidden-tokens", r.stdout)

    def test_forbidden_tokens_fail_when_the_tree_is_missing_or_unreadable(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = fc0_run(["--only", "forbidden-tokens"], {"FLEET_TIER1_ROOT": tmp})
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("FAIL forbidden-tokens", r.stdout)
        if os.geteuid() == 0:
            return  # root reads mode 000 files
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "fsm").mkdir()
            f = Path(tmp) / "fsm" / "A.lean"
            f.write_text("def x : Nat := 1\n")
            f.chmod(0)
            r = fc0_run(["--only", "forbidden-tokens"], {"FLEET_TIER1_ROOT": tmp})
            self.assertNotEqual(r.returncode, 0)

    def test_mise_toml_has_task_and_no_tools_table(self):
        text = (fc0_REPO / "mise.toml").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"^\s*\[tools[\].]", text, re.M), "a pin must not be added before the image has the tool")
        try:
            import tomllib
        except ImportError:
            self.assertIn("[tasks.tier1]", text)
            return
        data = tomllib.loads(text)
        self.assertNotIn("tools", data)
        self.assertEqual(data["tasks"]["tier1"]["run"], "bash tier1.sh")

    def test_lakefile_names_both_libs(self):
        text = (fc0_REPO / "fsm" / "lakefile.toml").read_text(encoding="utf-8")
        self.assertIn('name = "FleetKitFsm"', text)
        self.assertIn('name = "FleetCommandFsm"', text)

    def test_root_module_exists_and_is_clean(self):
        text = (fc0_REPO / "fsm" / "FleetCommandFsm.lean").read_text(encoding="utf-8")
        self.assertIsNone(fc0_FORBIDDEN.search(text))


if __name__ == "__main__":
    unittest.main()
