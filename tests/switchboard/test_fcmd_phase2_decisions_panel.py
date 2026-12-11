"""Static facts about the Decisions view; runs cargo when it is installed."""
import shutil
import subprocess
import unittest
from pathlib import Path

fe_ROOT = Path(__file__).resolve().parents[2]
fe_CRATE = fe_ROOT / "crates" / "fleet-command-views"
fe_SRC = fe_CRATE / "src" / "decisions.rs"
fe_TESTS = fe_CRATE / "tests" / "decisions_panel.rs"
fe_BANNED = ["unwrap(", "expect(", "unsafe", "todo!", "SystemTime", "Instant", "std::fs", "std::net"]


class fe_TestFcmdPhase2DecisionsPanel(unittest.TestCase):
    def test_stub_is_gone_and_panel_id(self):
        text = fe_SRC.read_text()
        self.assertNotIn("STUB", text)
        self.assertIn('pub const PANEL_ID: &str = "decisions";', text)

    def test_signature(self):
        self.assertIn("pub fn panel(d: &fleet_command_core::decisioncustody::State) -> crate::Panel",
                      fe_SRC.read_text())

    def test_no_banned_words(self):
        text = fe_SRC.read_text()
        for b in fe_BANNED:
            self.assertNotIn(b, text)

    def test_enough_tests(self):
        self.assertGreaterEqual(fe_TESTS.read_text().count("#[test]"), 6)

    def test_cargo_when_present(self):
        if not shutil.which("cargo"):
            self.skipTest("no cargo")
        r = subprocess.run(["cargo", "test", "--offline", "--manifest-path",
                            str(fe_CRATE / "Cargo.toml"), "--test", "decisions_panel"],
                           capture_output=True, text=True, timeout=600)
        self.assertEqual(r.returncode, 0, (r.stdout + r.stderr)[-2000:])
