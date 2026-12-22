"""Tests for #2610: shims/gh merge_gate_probe handling of land_repos (allowed=true, head=null).

When fleet-switchboard merge-gate returns {"allowed": true, "head": null, "reason": "land_repos repository"},
shims/gh reads the PR head SHA from GitHub via the real gh binary and binds the merge to it.
It still fails closed whenever the head cannot be read, is not a 40-hex SHA, mismatches --match-head-commit,
or when head is missing for any non-land_repos reason.
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import stat
import sys
import tempfile
from pathlib import Path
from unittest import mock

TESTS_SWITCHBOARD_DIR = Path(__file__).resolve().parent
REPO_ROOT = TESTS_SWITCHBOARD_DIR.parents[1]
if str(TESTS_SWITCHBOARD_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_SWITCHBOARD_DIR))

from support.core import Base

GOOD_HEAD = "a" * 40
OTHER_HEAD = "b" * 40
REPO = "acme-org/widget-service"


def _load_shim():
    path = str(REPO_ROOT / "shims" / "gh")
    loader = importlib.machinery.SourceFileLoader("gh_shim_land_repos_test", path)
    spec = importlib.util.spec_from_loader("gh_shim_land_repos_test", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class TestGhShimLandReposHead(Base):
    def setUp(self):
        super().setUp()
        self.shim = _load_shim()
        self._td = tempfile.TemporaryDirectory(prefix="gh-shim-2610-")
        self.addCleanup(self._td.cleanup)
        self.td = Path(self._td.name)

    def _make_script(self, name: str, body: str) -> str:
        p = self.td / name
        p.write_text("#!/bin/sh\n" + body + "\n", encoding="utf-8")
        os.chmod(p, stat.S_IRWXU)
        return str(p)

    def _run_probe(self, args: list[str], gate_payload: dict, gh_script_body: str | None = None):
        gh_log = self.td / "gh.log"
        if gh_log.exists():
            gh_log.unlink()
        sb_bin = self._make_script(
            "fake-sb",
            f"printf '%s\\n' {json.dumps(json.dumps(gate_payload))}",
        )
        gh_bin = None
        if gh_script_body is not None:
            gh_bin = self._make_script(
                "fake-gh",
                f'printf "%s\\n" "$*" >> "{gh_log}"\n' + gh_script_body,
            )
        with mock.patch.object(self.shim, "merge_gate_repos", return_value={REPO.lower()}), \
             mock.patch.object(self.shim, "mg_binary", return_value=sb_bin), \
             mock.patch.object(self.shim, "account_env", return_value=dict(os.environ)):
            res = self.shim.merge_gate_probe(args, {}, gh_bin)
        logged = gh_log.read_text(encoding="utf-8").splitlines() if gh_log.exists() else []
        return res, logged

    def test_land_repos_reads_head_from_github_and_binds_merge(self):
        gate = {"allowed": True, "head": None, "locked": False, "reason": "land_repos repository"}
        res, logged = self._run_probe(
            ["pr", "merge", "42", "--repo", REPO, "--squash"],
            gate,
            f"printf '%s\\n' '{GOOD_HEAD}'",
        )
        self.assertEqual(res[0], "go")
        self.assertIsNone(res[2])
        self.assertIn("--match-head-commit", res[1])
        self.assertIn(GOOD_HEAD, res[1])
        self.assertEqual(logged, [f"pr view 42 -R {REPO} --json headRefOid -q .headRefOid"])

    def test_land_repos_matching_and_mismatching_caller_head_commit(self):
        gate = {"allowed": True, "head": None, "locked": False, "reason": "land_repos repository"}
        res_ok, _ = self._run_probe(
            ["pr", "merge", "42", "--repo", REPO, "--squash", "--match-head-commit", GOOD_HEAD],
            gate,
            f"printf '%s\\n' '{GOOD_HEAD}'",
        )
        self.assertEqual(res_ok[0], "go")

        res_bad, _ = self._run_probe(
            ["pr", "merge", "42", "--repo", REPO, "--squash", "--match-head-commit", OTHER_HEAD],
            gate,
            f"printf '%s\\n' '{GOOD_HEAD}'",
        )
        self.assertEqual(res_bad[0], "refuse")

    def test_land_repos_fails_closed_when_github_head_unreadable_or_invalid(self):
        gate = {"allowed": True, "head": None, "locked": False, "reason": "land_repos repository"}
        for case, body in (
            ("gh_error", "exit 1"),
            ("empty", "printf '\\n'"),
            ("short", "printf 'abcdef\\n'"),
            ("uppercase", f"printf '%s\\n' '{'A' * 40}'"),
            ("no_gh", None),
        ):
            with self.subTest(case=case):
                res, _ = self._run_probe(["pr", "merge", "42", "--repo", REPO, "--squash"], gate, body)
                self.assertEqual(res[0], "refuse")
                self.assertIn("gave no head", res[1])

    def test_non_land_repos_missing_head_still_fails_closed_without_calling_gh(self):
        gate = {"allowed": True, "head": None, "locked": False, "reason": "other"}
        res, logged = self._run_probe(
            ["pr", "merge", "42", "--repo", REPO, "--squash"],
            gate,
            f"printf '%s\\n' '{GOOD_HEAD}'",
        )
        self.assertEqual(res[0], "refuse")
        self.assertIn("gave no head", res[1])
        self.assertEqual(logged, [])

    def test_gate_provided_head_does_not_call_gh(self):
        gate = {"allowed": True, "head": GOOD_HEAD, "locked": True, "reason": "ok"}
        res, logged = self._run_probe(
            ["pr", "merge", "42", "--repo", REPO, "--squash"],
            gate,
            f"printf '%s\\n' '{OTHER_HEAD}'",
        )
        self.assertEqual(res[0], "go")
        self.assertEqual(res[2], f"{REPO}#42")
        self.assertIn(GOOD_HEAD, res[1])
        self.assertEqual(logged, [])
