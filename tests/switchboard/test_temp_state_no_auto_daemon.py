#!/usr/bin/env python3
"""Tests that commands using a temporary state directory never leave a permanent daemon behind.

Root cause: isolated staging/test invocations pointing XDG_STATE_HOME or
FLEET_SWITCHBOARD_STATE at a temporary directory triggered `ensure_on_use` and
auto-spawned detached `fleet-switchboard run` daemons (PPID=1) that kept polling
GitHub and spawning `gh webhook forward` loops indefinitely after the command exited.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
SB_PATH = REPO_ROOT / "bin" / "fleet-switchboard"


def _load_switchboard():
    name = "fleet_switchboard_temp_state_test"
    if name in sys.modules:
        return sys.modules[name]
    loader = importlib.machinery.SourceFileLoader(name, str(SB_PATH))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    loader.exec_module(mod)
    return mod


class TestTempStateNoAutoDaemon(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sb = _load_switchboard()

    def test_is_temp_state_dir_classifies_temp_vs_home_paths(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            self.assertTrue(self.sb._is_temp_state_dir(Path(td) / "state" / "fleet-switchboard"))
        self.assertTrue(self.sb._is_temp_state_dir("/tmp/fk-test/state/fleet-switchboard"))
        self.assertTrue(self.sb._is_temp_state_dir("/var/tmp/fk-test/state/fleet-switchboard"))
        self.assertFalse(self.sb._is_temp_state_dir(Path.home() / ".local" / "state" / "fleet-switchboard"))

        with tempfile.TemporaryDirectory() as custom_tmp:
            with mock.patch.dict(os.environ, {"TMPDIR": custom_tmp}):
                self.assertTrue(self.sb._is_temp_state_dir(Path(custom_tmp) / "sub" / "state"))

    def test_ensure_on_use_refuses_real_popen_for_temp_state_dir_by_default(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            state = Path(td) / "state" / "fleet-switchboard"
            cfg_dir = Path(td) / "cfg" / "fleet-switchboard"
            cfg_dir.mkdir(parents=True)
            (cfg_dir / "config.json").write_text(json.dumps({}), encoding="utf-8")

            env_patch = {
                "XDG_STATE_HOME": str(Path(td) / "state"),
                "XDG_CONFIG_HOME": str(Path(td) / "cfg"),
            }
            with (
                mock.patch.dict(os.environ, env_patch, clear=False),
                mock.patch.object(self.sb, "ENSURE_ON_USE", True),
                mock.patch.object(subprocess, "Popen") as mock_popen,
            ):
                os.environ.pop("FLEET_SWITCHBOARD_NO_DAEMON", None)
                os.environ.pop("FLEET_SWITCHBOARD_ALLOW_TEMP_DAEMON", None)
                os.environ.pop("FLEET_SWITCHBOARD_STATE", None)
                res = self.sb.ensure_on_use(subprocess.Popen, state_dir=state)

            self.assertIsNone(res)
            mock_popen.assert_not_called()
            self.assertFalse((state / "run.lock").exists())

    def test_ensure_on_use_allows_temp_state_dir_only_with_explicit_opt_in(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            state = Path(td) / "state" / "fleet-switchboard"
            cfg_dir = Path(td) / "cfg" / "fleet-switchboard"
            cfg_dir.mkdir(parents=True)
            (cfg_dir / "config.json").write_text(json.dumps({}), encoding="utf-8")

            env_patch = {
                "XDG_STATE_HOME": str(Path(td) / "state"),
                "XDG_CONFIG_HOME": str(Path(td) / "cfg"),
                "FLEET_SWITCHBOARD_ALLOW_TEMP_DAEMON": "1",
            }
            with (
                mock.patch.dict(os.environ, env_patch, clear=False),
                mock.patch.object(self.sb, "ENSURE_ON_USE", True),
                mock.patch.object(self.sb, "ensure_daemon", return_value="started") as mock_ed,
            ):
                os.environ.pop("FLEET_SWITCHBOARD_NO_DAEMON", None)
                res = self.sb.ensure_on_use(subprocess.Popen, state_dir=state)

            self.assertEqual(res, "started")
            mock_ed.assert_called_once()

    def test_launch_check_never_calls_ensure_on_use_even_outside_temp(self) -> None:
        ensured: list[str] = []
        with (
            mock.patch.object(self.sb, "ensure_on_use", lambda *a, **kw: ensured.append("called")),
            mock.patch.object(self.sb, "cmd_launch", return_value=0),
        ):
            code = self.sb.main([
                "launch", "acme-1-check", "--cloud", "--agent", "coder",
                "--repo", "acme-org/widget-service", "--branch", "main",
                "--issue", "1", "--brief-from-issue", "--check",
            ])
        self.assertEqual(code, 0)
        self.assertEqual(ensured, [])

    def test_real_subprocess_launch_with_temp_xdg_state_leaves_no_daemon(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cfg_dir = Path(td) / "cfg" / "fleet-switchboard"
            cfg_dir.mkdir(parents=True)
            (cfg_dir / "config.json").write_text(json.dumps({}), encoding="utf-8")
            state_root = Path(td) / "state"
            env = dict(os.environ)
            env["XDG_STATE_HOME"] = str(state_root)
            env["XDG_CONFIG_HOME"] = str(cfg_dir.parent)
            env.pop("FLEET_SWITCHBOARD_STATE", None)
            env.pop("FLEET_SWITCHBOARD_NO_DAEMON", None)
            env.pop("FLEET_SWITCHBOARD_ALLOW_TEMP_DAEMON", None)

            proc = subprocess.run(
                [sys.executable, str(SB_PATH), "launch", "acme-1-temp", "--cloud", "--repo", "acme-org/widget-service", "--branch", "main"],
                env=env,
                capture_output=True,
                text=True,
                timeout=15,
            )
            # Launch fails because --agent is missing, but critically must NEVER have spawned a daemon.
            self.assertNotEqual(proc.returncode, 0)
            run_lock = state_root / "fleet-switchboard" / "run.lock"
            self.assertFalse(run_lock.exists(), f"temp launch unexpectedly spawned a daemon ({run_lock})")


if __name__ == "__main__":
    unittest.main()
