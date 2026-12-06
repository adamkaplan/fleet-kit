"""fk-t66: the build-time staging of fleetkit/ into the worker image context is pinned without running docker."""
import os, subprocess, tempfile, unittest

_FKS_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))


def _fks_read(*parts):
    with open(os.path.join(_FKS_ROOT, *parts), encoding="utf-8") as f:
        return f.read()


class FleetkitStagingPin(unittest.TestCase):
    def test_script_copies_and_cleans_up(self):
        s = _fks_read("cloud", "worker", "stage-fleetkit.sh")
        self.assertIn('cp -R "$CLOUD/../fleetkit" "$STAGE/fleetkit"', s)
        self.assertIn("trap 'rm -rf \"$STAGE\"' EXIT", s)
        self.assertLess(s.index("[ -d \"$CLOUD/../fleetkit\" ]"), s.index("cp -R"))

    def test_dockerfile_copies_staged_dir(self):
        d = _fks_read("cloud", "worker", "Dockerfile")
        self.assertIn("COPY .stage/fleetkit /opt/fleetkit/fleetkit", d)
        self.assertIn("ENV PYTHONPATH=/opt/fleetkit", d)

    def test_stage_dir_is_ignored_and_not_tracked(self):
        self.assertIn("cloud/.stage/", _fks_read(".gitignore").splitlines())
        out = subprocess.run(["git", "ls-files", "cloud/.stage"], cwd=_FKS_ROOT, capture_output=True, text=True).stdout
        self.assertEqual(out.strip(), "")

    def test_missing_command_fails_before_build(self):
        r = subprocess.run(["bash", os.path.join(_FKS_ROOT, "cloud", "worker", "stage-fleetkit.sh")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 3)

    def test_staging_runs_command_then_removes_stage(self):
        with tempfile.TemporaryDirectory() as t:
            marker = os.path.join(t, "seen")
            cmd = ["bash", os.path.join(_FKS_ROOT, "cloud", "worker", "stage-fleetkit.sh"), "--", "sh", "-c",
                   'test -f .stage/fleetkit/__init__.py && echo ok > "$1"', "x", marker]
            r = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(os.path.exists(marker))
            self.assertFalse(os.path.exists(os.path.join(_FKS_ROOT, "cloud", ".stage")))


if __name__ == "__main__":
    unittest.main()
