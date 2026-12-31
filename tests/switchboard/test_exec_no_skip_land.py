"""Failing-first tests for R1-R5 FleetKit admission guard (#2589):
a plain Floor launch must not offer any option that skips Land.
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

TESTS_SWITCHBOARD_DIR = Path(__file__).resolve().parent
REPO = TESTS_SWITCHBOARD_DIR.parents[1]
for p in (TESTS_SWITCHBOARD_DIR, REPO):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from support.core import Base


class _Refusal(Exception):
    pass


def _load_cf():
    sb_loader = importlib.machinery.SourceFileLoader("sb_no_skip_land", str(REPO / "bin/fleet-switchboard"))
    sb_mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("sb_no_skip_land", sb_loader))
    sb_loader.exec_module(sb_mod)
    cf_loader = importlib.machinery.SourceFileLoader("cloud_floor_no_skip_land_test", str(REPO / "bin/cloud_floor.py"))
    cf = importlib.util.module_from_spec(importlib.util.spec_from_loader("cloud_floor_no_skip_land_test", cf_loader))
    cf_loader.exec_module(cf)
    cf.D = {
        "Refusal": _Refusal,
        "H": {"uses_spire_land": lambda cfg, repo: repo in (cfg or {}).get("land_repos", [])},
    }
    return sb_mod, cf


class TestFloorRefuseSkipLand(Base):
    def setUp(self):
        super().setUp()
        self.sb, self.cf = _load_cf()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = "acme-org/widget-service"
        self.config = {"land_repos": [self.repo]}

    def _args(self, **over):
        base = dict(
            name="wk-1-test",
            agent="coder",
            role=None,
            repo=self.repo,
            branch="feat/test",
            base="main",
            no_commit=False,
            stack=False,
            persistent=False,
            preview=False,
            deliver_bundle=False,
        )
        base.update(over)
        return types.SimpleNamespace(**base)

    def test_1_no_commit_refused_in_queue_http_and_legacy_modes(self):
        modes = [
            {"CW_REMOTE_BACKEND": "floor", "CW_FLOOR_EXEC_QUEUE": "1"},
            {"CW_REMOTE_BACKEND": "floor", "CW_FLOOR_EXEC_HTTP": "1"},
            {"CW_REMOTE_BACKEND": "floor", "CW_FLOOR_VERIFY_ENABLED": "1"},
        ]
        for env in modes:
            with mock.patch.dict(os.environ, env, clear=False):
                with self.assertRaises(self.cf.D["Refusal"]) as ctx:
                    self.cf.check_floor_admission(self._args(no_commit=True), self.repo, "Implement fix.", self.config)
                self.assertIn("--no-commit", str(ctx.exception))
                self.assertIn("nothing was created", str(ctx.exception))

    def test_2_rehearsal_brief_refused_in_queue_http_and_legacy_modes(self):
        modes = [
            {"CW_REMOTE_BACKEND": "floor", "CW_FLOOR_EXEC_QUEUE": "1"},
            {"CW_REMOTE_BACKEND": "floor", "CW_FLOOR_EXEC_HTTP": "1"},
            {"CW_REMOTE_BACKEND": "floor", "CW_FLOOR_VERIFY_ENABLED": "1"},
        ]
        for env in modes:
            with mock.patch.dict(os.environ, env, clear=False):
                with self.assertRaises(self.cf.D["Refusal"]) as ctx:
                    self.cf.check_floor_admission(self._args(), self.repo, "REHEARSAL BRIEF\nmeasure it", self.config)
                self.assertIn("REHEARSAL BRIEF", str(ctx.exception))
                self.assertIn("nothing was created", str(ctx.exception))

    def test_3_custom_catalog_write_role_without_gated_landing_refused(self):
        bad_cat = Path(self.tmp.name) / "bad-catalog.json"
        bad_cat.write_text(json.dumps({
            "schema": "fleetkit.role_catalog.v1",
            "roles": {
                "draft-coder": {
                    "client_label": "draft-coder",
                    "description": "Write-capable role that tries to skip Land.",
                    "authority": {
                        "effect_class": "workspace_write",
                        "repo_access": "write",
                        "landing_policy": "none",
                        "preview_access": "none",
                        "egress_profile": "standard",
                        "github_api_access": "none",
                        "delegation": {"allowed": False, "max_depth": 0, "max_children": 0},
                    },
                    "proof_requirement": "turn_evidence",
                    "require_task_output": True,
                    "default_limits": {"timeout_seconds": 1200, "max_seats": 1, "max_brief_bytes": 65536},
                }
            }
        }), encoding="utf-8")
        env = {
            "CW_REMOTE_BACKEND": "floor",
            "CW_FLOOR_EXEC_QUEUE": "1",
            "CW_ROLE_CATALOG_PATH": str(bad_cat),
        }
        with mock.patch.dict(os.environ, env, clear=False):
            with self.assertRaises(self.cf.D["Refusal"]) as ctx:
                self.cf.check_floor_admission(self._args(role="draft-coder"), self.repo, "Implement fix.", self.config)
            self.assertIn("Land", str(ctx.exception))
            self.assertIn("nothing was created", str(ctx.exception))

    def test_4_landing_coder_and_read_only_artifact_roles_remain_admitted(self):
        env = {"CW_REMOTE_BACKEND": "floor", "CW_FLOOR_EXEC_QUEUE": "1"}
        with mock.patch.dict(os.environ, env, clear=False):
            # Landing coder (main_gated + landed_commit) is admitted
            self.cf.check_floor_admission(self._args(role="coder"), self.repo, "Implement fix.", self.config)
            # Read-only artifact role (policy-auditor) and caretaker (explicit --no-child-landing) are admitted
            self.cf.check_floor_admission(self._args(role="policy-auditor"), self.repo, "Inspect repo.", self.config)
            self.cf.check_floor_admission(self._args(role="caretaker", no_child_landing=True), self.repo, "Coordinate work.", self.config)

    def test_5_bundle_coder_requires_explicit_delivery_and_never_widens_other_roles(self):
        env = {"CW_REMOTE_BACKEND": "floor", "CW_FLOOR_EXEC_QUEUE": "1", "CW_FLOOR_REPOS": self.repo}
        pr_repo_config = {"land_repos": []}
        with mock.patch.dict(os.environ, env, clear=False):
            self.cf.check_floor_admission(
                self._args(role="bundle-coder", deliver_bundle=True), self.repo, "Implement FleetKit change.", pr_repo_config,
            )
            with self.assertRaises(self.cf.D["Refusal"]) as missing_flag:
                self.cf.check_floor_admission(
                    self._args(role="bundle-coder"), self.repo, "Implement FleetKit change.", pr_repo_config,
                )
            self.assertIn("--deliver-bundle", str(missing_flag.exception))
            with self.assertRaises(self.cf.D["Refusal"]) as wrong_role:
                self.cf.check_floor_admission(
                    self._args(role="coder", deliver_bundle=True), self.repo, "Implement FleetKit change.", pr_repo_config,
                )
            self.assertIn("bundle-coder", str(wrong_role.exception))


if __name__ == "__main__":
    unittest.main()
