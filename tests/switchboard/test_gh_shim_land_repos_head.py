"""Tests for #2610: shims/gh merge_gate_probe handling of land_repos (allowed=true, head=null).

Narrowed rules verified here:
1. Only the normal `gh pr merge` route (kind == "pr") resolves the head from GitHub; the
   `gh api .../pulls/N/merge` route stays refused as before.
2. In a `land_repos` repository, the merge passes only when the caller holds the live land
   token (`fleet-switchboard land-gate check --name <caller> <repo>` exits 0); otherwise
   it is refused with "take the land token first" without calling GitHub.
3. The merge is bound to the checked head via `--match-head-commit`, so a head change
   between check and merge is refused (both locally if caller passed a stale head and at
   merge execution time via the bound `--match-head-commit`).
4. Missing/unreadable/invalid head or non-`land_repos` missing head still fails closed.
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import stat
import subprocess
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
CALLER = "widget-coder"


def _load_shim():
    path = str(REPO_ROOT / "shims" / "gh")
    loader = importlib.machinery.SourceFileLoader("gh_shim_land_repos_test", path)
    spec = importlib.util.spec_from_loader("gh_shim_land_repos_test", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class _FakeLookup:
    def __init__(self, name: str | None = CALLER):
        self._name = name

    def identity(self):
        return {"name": self._name, "repo": REPO} if self._name else {}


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

    def _run_probe(
        self,
        args: list[str],
        gate_payload: dict,
        gh_script_body: str | None = None,
        land_gate_rc: int = 0,
        caller: str | None = CALLER,
    ):
        gh_log = self.td / "gh.log"
        sb_log = self.td / "sb.log"
        for f in (gh_log, sb_log):
            if f.exists():
                f.unlink()
        gate_json = json.dumps(gate_payload)
        sb_bin = self._make_script(
            "fake-sb",
            f'printf "%s\\n" "$*" >> "{sb_log}"\n'
            f'if [ "$1" = "merge-gate" ]; then\n'
            f"  printf '%s\\n' {json.dumps(gate_json)}\n"
            f"  exit 0\n"
            f"fi\n"
            f'if [ "$1" = "land-gate" ]; then\n'
            f"  exit {int(land_gate_rc)}\n"
            f"fi\n"
            f"exit 1\n",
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
            res = self.shim.merge_gate_probe(args, _FakeLookup(caller), gh_bin)
        logged_gh = gh_log.read_text(encoding="utf-8").splitlines() if gh_log.exists() else []
        logged_sb = sb_log.read_text(encoding="utf-8").splitlines() if sb_log.exists() else []
        return res, logged_gh, logged_sb, gh_bin

    def test_land_repos_pr_merge_with_live_token_reads_head_and_binds(self):
        gate = {"allowed": True, "head": None, "locked": False, "reason": "land_repos repository"}
        res, logged_gh, logged_sb, _ = self._run_probe(
            ["pr", "merge", "42", "--repo", REPO, "--squash"],
            gate,
            f"printf '%s\\n' '{GOOD_HEAD}'",
            land_gate_rc=0,
        )
        self.assertEqual(res[0], "go")
        self.assertIsNone(res[2])
        self.assertIn("--match-head-commit", res[1])
        self.assertIn(GOOD_HEAD, res[1])
        self.assertEqual(logged_gh, [f"pr view 42 -R {REPO} --json headRefOid -q .headRefOid"])
        self.assertIn(f"land-gate check --name {CALLER} {REPO}", logged_sb)

    def test_land_repos_api_merge_route_stays_refused(self):
        gate = {"allowed": True, "head": None, "locked": False, "reason": "land_repos repository"}
        res, logged_gh, logged_sb, _ = self._run_probe(
            ["api", "-X", "PUT", f"repos/{REPO}/pulls/42/merge"],
            gate,
            f"printf '%s\\n' '{GOOD_HEAD}'",
            land_gate_rc=0,
        )
        self.assertEqual(res[0], "refuse")
        self.assertIn("gave no head", res[1])
        self.assertEqual(logged_gh, [])
        self.assertFalse(any(line.startswith("land-gate ") for line in logged_sb))

    def test_land_repos_refused_without_live_land_token(self):
        gate = {"allowed": True, "head": None, "locked": False, "reason": "land_repos repository"}
        for case, rc, caller in (
            ("token_not_held_exit_3", 3, CALLER),
            ("land_gate_error_exit_1", 1, CALLER),
            ("unknown_caller", 0, None),
        ):
            with self.subTest(case=case):
                res, logged_gh, _, _ = self._run_probe(
                    ["pr", "merge", "42", "--repo", REPO, "--squash"],
                    gate,
                    f"printf '%s\\n' '{GOOD_HEAD}'",
                    land_gate_rc=rc,
                    caller=caller,
                )
                self.assertEqual(res[0], "refuse")
                self.assertIn("take the land token first", res[1])
                self.assertEqual(logged_gh, [])

    def test_head_changed_between_check_and_merge_is_refused(self):
        gate = {"allowed": True, "head": None, "locked": False, "reason": "land_repos repository"}
        # 1) Caller passed stale --match-head-commit while GitHub already moved to OTHER_HEAD.
        res_stale, _, _, _ = self._run_probe(
            ["pr", "merge", "42", "--repo", REPO, "--squash", "--match-head-commit", GOOD_HEAD],
            gate,
            f"printf '%s\\n' '{OTHER_HEAD}'",
            land_gate_rc=0,
        )
        self.assertEqual(res_stale[0], "refuse")

        # 2) Head changes AFTER probe check, BEFORE merge execution: bound --match-head-commit rejects merge.
        head_file = self.td / "live_head.txt"
        head_file.write_text(GOOD_HEAD + "\n", encoding="utf-8")
        gh_body = (
            'if [ "$1" = "pr" ] && [ "$2" = "view" ]; then\n'
            f'  cat "{head_file}"\n'
            "  exit 0\n"
            "fi\n"
            'if [ "$1" = "pr" ] && [ "$2" = "merge" ]; then\n'
            f'  LIVE=$(cat "{head_file}")\n'
            '  PREV=""\n'
            '  GOT=""\n'
            '  for a in "$@"; do\n'
            '    if [ "$PREV" = "--match-head-commit" ]; then GOT="$a"; fi\n'
            '    PREV="$a"\n'
            "  done\n"
            '  if [ "$GOT" = "$LIVE" ]; then exit 0; else echo "head mismatch: $GOT != $LIVE" >&2; exit 1; fi\n'
            "fi\n"
            "exit 2\n"
        )
        res_go, _, _, gh_bin = self._run_probe(
            ["pr", "merge", "42", "--repo", REPO, "--squash"],
            gate,
            gh_body,
            land_gate_rc=0,
        )
        self.assertEqual(res_go[0], "go")
        # Simulate a new commit arriving on GitHub between check and merge:
        head_file.write_text(OTHER_HEAD + "\n", encoding="utf-8")
        merged = subprocess.run([gh_bin] + res_go[1], capture_output=True, text=True, timeout=10)
        self.assertNotEqual(merged.returncode, 0)
        self.assertIn("head mismatch", merged.stderr)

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
                res, _, _, _ = self._run_probe(
                    ["pr", "merge", "42", "--repo", REPO, "--squash"],
                    gate,
                    body,
                    land_gate_rc=0,
                )
                self.assertEqual(res[0], "refuse")
                self.assertIn("gave no head", res[1])

    def test_non_land_repos_missing_head_still_fails_closed_without_calling_gh(self):
        gate = {"allowed": True, "head": None, "locked": False, "reason": "other"}
        res, logged_gh, logged_sb, _ = self._run_probe(
            ["pr", "merge", "42", "--repo", REPO, "--squash"],
            gate,
            f"printf '%s\\n' '{GOOD_HEAD}'",
            land_gate_rc=0,
        )
        self.assertEqual(res[0], "refuse")
        self.assertIn("gave no head", res[1])
        self.assertEqual(logged_gh, [])
        self.assertFalse(any(line.startswith("land-gate ") for line in logged_sb))

    def test_gate_provided_head_does_not_call_gh_or_land_gate(self):
        gate = {"allowed": True, "head": GOOD_HEAD, "locked": True, "reason": "ok"}
        res, logged_gh, logged_sb, _ = self._run_probe(
            ["pr", "merge", "42", "--repo", REPO, "--squash"],
            gate,
            f"printf '%s\\n' '{OTHER_HEAD}'",
            land_gate_rc=3,
        )
        self.assertEqual(res[0], "go")
        self.assertEqual(res[2], f"{REPO}#42")
        self.assertIn(GOOD_HEAD, res[1])
        self.assertEqual(logged_gh, [])
        self.assertFalse(any(line.startswith("land-gate ") for line in logged_sb))
