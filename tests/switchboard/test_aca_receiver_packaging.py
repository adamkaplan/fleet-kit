"""Offline unit tests for reproducible ACA switchboard receiver packaging and entrypoint."""
import email.message
import io
import json
import os
import stat
import sys
import tempfile
from pathlib import Path
from unittest import mock

from support.core import Base

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "cloud" / "switchboard") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "cloud" / "switchboard"))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import aca_switchboard_entry as entry  # noqa: E402
from fleetkit.core import receiver_kernel as rk  # noqa: E402
from fleetkit.core.kernel_client import KernelError  # noqa: E402

_REAL_BIN = REPO_ROOT / "fsm" / "receiver-kernel" / ".lake" / "build" / "bin" / "fleet-receiver-kernel"
_FAKE_BIN = REPO_ROOT / "tests" / "fixtures" / "fake_receiver_kernel.py"


def _kernel_bin_for_test():
    env_bin = os.environ.get("FLEET_KERNEL_BIN")
    if env_bin and os.path.isfile(env_bin) and os.access(env_bin, os.X_OK):
        return env_bin
    if _REAL_BIN.is_file() and os.access(str(_REAL_BIN), os.X_OK):
        return str(_REAL_BIN)
    return str(_FAKE_BIN)


class TestAcaReceiverPackaging(Base):
    def setUp(self):
        super().setUp()
        self._kpatch = mock.patch.dict(os.environ, {"FLEET_KERNEL_BIN": _kernel_bin_for_test()})
        self._kpatch.start()
        self.addCleanup(self._kpatch.stop)

    def test_extract_secret_delimited_bare_and_empty(self):
        self.assertEqual(
            entry.extract_secret("agent=relay;secret=SYNTHETIC_VAL;role=test"),
            "SYNTHETIC_VAL",
        )
        self.assertEqual(entry.extract_secret("  SYNTHETIC_BARE  "), "SYNTHETIC_BARE")
        self.assertEqual(entry.extract_secret(""), "")
        self.assertEqual(entry.extract_secret(None), "")
        self.assertEqual(entry.extract_secret("agent=relay;secret="), "")

    def test_canonicalize_headers_lowercase_and_already_canonical(self):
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

        msg2 = email.message.Message()
        msg2["X-Switchboard-Auth"] = "val"
        entry.canonicalize_request_headers(msg2)
        self.assertEqual(dict(msg2).get("X-Switchboard-Auth"), "val")

    def test_bootstrap_config_non_clobbering_and_edge_cases(self):
        with tempfile.TemporaryDirectory() as td:
            # 1) Empty opencode_bin is a safe no-op.
            entry.bootstrap_config(td, "")
            cfg_path = Path(td) / ".config" / "fleet-switchboard" / "config.json"
            self.assertFalse(cfg_path.exists())

            # 2) Seeds 0700 dir and 0600 config.json without clobbering existing values.
            entry.bootstrap_config(td, "/opt/synthetic/opencode")
            cfg_dir = cfg_path.parent
            self.assertEqual(stat.S_IMODE(os.stat(cfg_dir).st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(os.stat(cfg_path).st_mode), 0o600)
            doc = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertEqual(doc["opencode_executable"], "/opt/synthetic/opencode")
            self.assertEqual(doc["opencode"], "/opt/synthetic/opencode")

            entry.bootstrap_config(td, "/opt/other/opencode")
            doc2 = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertEqual(doc2["opencode_executable"], "/opt/synthetic/opencode")

            # 3) Partial existing config fills only missing key.
            cfg_path.write_text(json.dumps({"opencode": "/opt/custom/opencode"}), encoding="utf-8")
            entry.bootstrap_config(td, "/opt/default/opencode")
            doc3 = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertEqual(doc3["opencode"], "/opt/custom/opencode")
            self.assertEqual(doc3["opencode_executable"], "/opt/default/opencode")

            # 4) Non-dict existing config is replaced cleanly.
            cfg_path.write_text("[1, 2, 3]", encoding="utf-8")
            entry.bootstrap_config(td, "/opt/repaired/opencode")
            doc4 = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertEqual(doc4["opencode_executable"], "/opt/repaired/opencode")

    def test_evaluate_startup_policy_uid_zero_and_missing_dir(self):
        fake_root_ro = os.stat_result((stat.S_IFDIR | 0o755, 0, 0, 1, 0, 0, 0, 0, 0, 0))
        with mock.patch.object(os, "lstat", side_effect=[fake_root_ro, fake_root_ro]):
            dec = entry.evaluate_startup_policy("/run/home/app", "sha123", False, "", uid=0)
        self.assertFalse(dec["allow"])
        self.assertEqual(dec["reason"], "must_not_run_as_root")

        with self.assertRaises(OSError):
            entry.evaluate_startup_policy("/nonexistent-aca-code-parent/app", "sha123", False, "", uid=10001)

    def test_main_fail_closed_and_success_paths(self):
        orig_parse = entry.http.server.BaseHTTPRequestHandler.parse_request
        self.addCleanup(setattr, entry.http.server.BaseHTTPRequestHandler, "parse_request", orig_parse)
        with tempfile.TemporaryDirectory() as td:
            td_path = Path(td)
            app_dir = td_path / "app"
            app_dir.mkdir()
            (app_dir / "CODE_SHA").write_text("deadbeef123456\n", encoding="utf-8")
            fake_root_ro = os.stat_result((stat.S_IFDIR | 0o755, 0, 0, 1, 0, 0, 0, 0, 0, 0))
            raw_secret = "agent=relay;secret=SUPER_SECRET_SYNTH_VALUE;role=test"

            # 1) KernelError -> SystemExit(1), server not launched, secret not leaked to stderr.
            err_buf = io.StringIO()
            with mock.patch.dict(os.environ, {"SWITCHBOARD_APP_DIR": str(app_dir), "SWITCHBOARD_AUTH_SECRET": raw_secret, "HOME": str(td_path)}, clear=False), \
                 mock.patch.object(entry, "evaluate_startup_policy", side_effect=KernelError(f"boom {raw_secret}")), \
                 mock.patch.object(entry.runpy, "run_path") as run_srv, \
                 mock.patch.object(sys, "stderr", err_buf):
                os.environ.pop("SWITCHBOARD_PINNED_SHA", None)
                with self.assertRaises(SystemExit) as cm:
                    entry.main()
            self.assertEqual(cm.exception.code, 1)
            run_srv.assert_not_called()
            self.assertNotIn("SUPER_SECRET_SYNTH_VALUE", err_buf.getvalue())

            # 2) Policy refusal (allow=False) -> SystemExit(1), server not launched, secret not leaked.
            err_buf2 = io.StringIO()
            with mock.patch.dict(os.environ, {"SWITCHBOARD_APP_DIR": str(app_dir), "SWITCHBOARD_AUTH_SECRET": raw_secret, "HOME": str(td_path)}, clear=False), \
                 mock.patch.object(entry, "evaluate_startup_policy", return_value={"allow": False, "secret": "", "reason": "code_parent_not_immutable_root"}), \
                 mock.patch.object(entry.runpy, "run_path") as run_srv, \
                 mock.patch.object(sys, "stderr", err_buf2):
                with self.assertRaises(SystemExit) as cm2:
                    entry.main()
            self.assertEqual(cm2.exception.code, 1)
            run_srv.assert_not_called()
            self.assertIn("code_parent_not_immutable_root", err_buf2.getvalue())
            self.assertNotIn("SUPER_SECRET_SYNTH_VALUE", err_buf2.getvalue())

            # 3) state_dir OSError -> SystemExit(1) (no silent swallow!).
            err_buf3 = io.StringIO()
            with mock.patch.dict(os.environ, {"SWITCHBOARD_APP_DIR": str(app_dir), "SWITCHBOARD_AUTH_SECRET": raw_secret, "HOME": str(td_path)}, clear=False), \
                 mock.patch.object(entry, "evaluate_startup_policy", return_value={"allow": True, "secret": "SUPER_SECRET_SYNTH_VALUE", "reason": ""}), \
                 mock.patch.object(os, "chmod", side_effect=OSError(13, "Permission denied")), \
                 mock.patch.object(entry.runpy, "run_path") as run_srv, \
                 mock.patch.object(sys, "stderr", err_buf3):
                with self.assertRaises(SystemExit) as cm3:
                    entry.main()
            self.assertEqual(cm3.exception.code, 1)
            run_srv.assert_not_called()
            self.assertIn("state dir setup failed", err_buf3.getvalue())

            # 4) bootstrap_config OSError -> SystemExit(1) (no silent swallow!).
            err_buf4 = io.StringIO()
            with mock.patch.dict(os.environ, {"SWITCHBOARD_APP_DIR": str(app_dir), "SWITCHBOARD_AUTH_SECRET": raw_secret, "HOME": str(td_path)}, clear=False), \
                 mock.patch.object(entry, "evaluate_startup_policy", return_value={"allow": True, "secret": "SUPER_SECRET_SYNTH_VALUE", "reason": ""}), \
                 mock.patch.object(entry, "bootstrap_config", side_effect=OSError(30, "Read-only file system")), \
                 mock.patch.object(entry.runpy, "run_path") as run_srv, \
                 mock.patch.object(sys, "stderr", err_buf4):
                with self.assertRaises(SystemExit) as cm4:
                    entry.main()
            self.assertEqual(cm4.exception.code, 1)
            run_srv.assert_not_called()
            self.assertIn("config bootstrap failed", err_buf4.getvalue())

            # 5) Valid startup: reads CODE_SHA fallback, normalizes SWITCHBOARD_AUTH_SECRET, launches server.
            with mock.patch.dict(os.environ, {"SWITCHBOARD_APP_DIR": str(app_dir), "SWITCHBOARD_AUTH_SECRET": raw_secret, "HOME": str(td_path)}, clear=False), \
                 mock.patch.object(os, "getuid", return_value=10001), \
                 mock.patch.object(os, "lstat", side_effect=[os.stat_result((stat.S_IFREG | 0o644, 0, 0, 1, 0, 0, 16, 0, 0, 0)), fake_root_ro, fake_root_ro]), \
                 mock.patch.object(entry.runpy, "run_path") as run_srv:
                os.environ.pop("SWITCHBOARD_PINNED_SHA", None)
                entry.main()
                self.assertEqual(os.environ.get("SWITCHBOARD_PINNED_SHA"), "deadbeef123456")
                self.assertEqual(os.environ.get("SWITCHBOARD_AUTH_SECRET"), "SUPER_SECRET_SYNTH_VALUE")
            run_srv.assert_called_once_with(str(app_dir / "tools" / "in-cluster-switchboard-server"), run_name="__main__")

    def test_dockerfile_security_and_reproducibility_invariants(self):
        text = (REPO_ROOT / "cloud" / "switchboard" / "Dockerfile.aca").read_text(encoding="utf-8")
        # Digest-pinned base images and SHA256-verified Lean toolchain archive.
        self.assertIn("@sha256:", text)
        self.assertIn("sha256sum -c -", text)
        self.assertNotIn("floor-lean-builder:local", text)
        # Fail-closed build arg, non-root runtime, immutable root-owned code parent & dir.
        self.assertIn("GIT_COMMIT build-arg required", text)
        self.assertIn("USER 10001:10001", text)
        self.assertIn("chown 0:0 /run/home /run/home/app", text)
        self.assertNotIn("chown 10001:10001 /run/home/app/CODE_SHA", text)
        # Final-stage runtime kernel replay & no baked Floor host URL defaults.
        self.assertIn("/usr/local/bin/fleet-kernel --replay /tmp/receiver-kernel-vectors.json", text)
        self.assertNotIn("CW_FLOOR_URL=", text)
        self.assertNotIn("FLOOR_HTTP_URL=", text)
