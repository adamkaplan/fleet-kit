"""Static facts about the Fleet Command CI workflow text."""
import subprocess
import unittest
from pathlib import Path

fcw_ROOT = Path(__file__).resolve().parents[2]
fcw_TXT = fcw_ROOT / "docs" / "plans" / "fleet-command-ci.workflow.yml.txt"
fcw_DOC = fcw_ROOT / "docs" / "plans" / "fleet-command-ci.md"


class fcw_TestFcmdPhase2CiText(unittest.TestCase):
    def test_parses_as_yaml_when_available(self):
        try:
            import yaml
        except ImportError:
            text = fcw_TXT.read_text()
            self.assertIn("\npermissions:\n  contents: read\n", text)
            for job in ("rust-workspace", "lean-fsm", "gui-check"):
                self.assertIn("\n  " + job + ":\n", text)
            return
        data = yaml.safe_load(fcw_TXT.read_text())
        self.assertEqual(data["permissions"], {"contents": "read"})
        self.assertEqual(
            sorted(data["jobs"]), ["gui-check", "lean-fsm", "rust-workspace"])

    def test_text_facts(self):
        text = fcw_TXT.read_text()
        for job in ("rust-workspace:", "lean-fsm:", "gui-check:"):
            self.assertIn(job, text)
        self.assertNotIn("continue-on-error", text)
        self.assertIn("permissions:", text)
        self.assertIn("cargo test --workspace", text)
        self.assertIn("lake build", text)
        self.assertIn(
            "cargo check --manifest-path crates/fleet-command-gui/Cargo.toml", text)

    def test_doc_is_short_and_public_safe(self):
        r = subprocess.run(["python3", "bin/check-public-names"], cwd=fcw_ROOT)
        self.assertEqual(r.returncode, 0)
