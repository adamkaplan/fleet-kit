"""Synthetic unit tests for the reproducible ACA switchboard receiver packaging."""
import email.message
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "cloud" / "switchboard"))
import aca_switchboard_entry as entry  # noqa: E402


class TestExtractSecret(unittest.TestCase):
    def test_delimited_secret_extracted(self):
        self.assertEqual(
            entry.extract_secret("agent=relay;secret=SYNTHETIC_VAL;role=test"),
            "SYNTHETIC_VAL",
        )

    def test_bare_secret_passthrough(self):
        self.assertEqual(entry.extract_secret("  SYNTHETIC_BARE  "), "SYNTHETIC_BARE")

    def test_empty_and_missing_fail_closed(self):
        self.assertEqual(entry.extract_secret(""), "")
        self.assertEqual(entry.extract_secret(None), "")
        self.assertEqual(entry.extract_secret("agent=relay;secret="), "")


class TestCanonicalizeHeaders(unittest.TestCase):
    def test_lowercase_headers_canonicalized(self):
        msg = email.message.Message()
        msg["x-switchboard-auth"] = "agent=cos;session=ses_0123456789abcdef;secret=SYNTH"
        msg["x-switchboard-report-id"] = "rpt_1"
        msg["x-switchboard-report-digest"] = "abc123"
        msg["x-other"] = "keep"
        entry.canonicalize_request_headers(msg)
        raw = dict(msg)
        self.assertEqual(raw.get("X-Switchboard-Auth"), "agent=cos;session=ses_0123456789abcdef;secret=SYNTH")
        self.assertEqual(raw.get("X-Switchboard-Report-Id"), "rpt_1")
        self.assertEqual(raw.get("X-Switchboard-Report-Digest"), "abc123")
        self.assertEqual(raw.get("x-other"), "keep")

    def test_already_canonical_preserved(self):
        msg = email.message.Message()
        msg["X-Switchboard-Auth"] = "val"
        entry.canonicalize_request_headers(msg)
        self.assertEqual(dict(msg).get("X-Switchboard-Auth"), "val")


class TestBootstrapConfig(unittest.TestCase):
    def test_seeds_config_0600_without_clobbering(self):
        with tempfile.TemporaryDirectory() as td:
            entry.bootstrap_config(td, "/opt/synthetic/opencode")
            cfg_dir = Path(td) / ".config" / "fleet-switchboard"
            cfg_path = cfg_dir / "config.json"
            self.assertEqual(stat.S_IMODE(os.stat(cfg_dir).st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(os.stat(cfg_path).st_mode), 0o600)
            doc = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertEqual(doc["opencode_executable"], "/opt/synthetic/opencode")
            self.assertEqual(doc["opencode"], "/opt/synthetic/opencode")

            # Existing values must not be overwritten on subsequent startup.
            entry.bootstrap_config(td, "/opt/other/opencode")
            doc2 = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertEqual(doc2["opencode_executable"], "/opt/synthetic/opencode")
            self.assertEqual(doc2["opencode"], "/opt/synthetic/opencode")


class TestDockerfileStatic(unittest.TestCase):
    def test_dockerfile_fail_closed_and_non_root(self):
        text = (ROOT / "cloud" / "switchboard" / "Dockerfile.aca").read_text(encoding="utf-8")
        self.assertIn("FROM --platform=linux/amd64 ubuntu:24.04 AS kernel-build", text)
        self.assertIn("ARG LEAN_VERSION=4.36.0", text)
        self.assertIn("ARG LEAN_SHA256=", text)
        self.assertIn("sha256sum -c -", text)
        self.assertNotIn("floor-lean-builder:local", text)
        self.assertNotIn("CW_FLOOR_URL=", text)
        self.assertNotIn("FLOOR_HTTP_URL=", text)
        self.assertIn("ARG GIT_COMMIT=unknown", text)
        self.assertIn("GIT_COMMIT build-arg required", text)
        self.assertIn("USER 10001:10001", text)
        self.assertIn("COPY --from=kernel-build", text)
        self.assertIn("/usr/local/bin/fleet-kernel", text)
        self.assertIn("/usr/local/bin/fleet-kernel --replay /tmp/receiver-kernel-vectors.json", text)
        self.assertIn("/run/home/app/fleetkit/core/receiver_kernel.py", text)
        self.assertIn("chown 0:0 /run/home /run/home/app", text)
        self.assertIn("COPY tools/ /run/home/app/tools/", text)
        self.assertNotIn("chown 10001:10001 /run/home/app/CODE_SHA", text)
        self.assertIn("compute_code_tree_hash", text)
        self.assertIn("/healthz", text)


if __name__ == "__main__":
    unittest.main()
