"""Tests for `--brief-from-issue` (single-read Goal/Plan/Criteria + hashes) and read-only `launch --check`."""
from __future__ import annotations

import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import sys
import tempfile
import time
import types
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
BIN_DIR = REPO_ROOT / "bin"


def _load_switchboard():
    sys.path.insert(0, str(REPO_ROOT))
    sys.path.insert(0, str(BIN_DIR))
    loader = importlib.machinery.SourceFileLoader("t_sb_bfi", str(BIN_DIR / "fleet-switchboard"))
    spec = importlib.util.spec_from_loader("t_sb_bfi", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _sample_issue_body(*, extra_plan_note: str = "") -> str:
    return (
        "## Goal\n\n"
        "Survive a brief transient outage when reading default branch.\n\n"
        "## Plan\n\n"
        f"Update the controller default-branch lookup with bounded retries.{extra_plan_note}\n\n"
        "## Criteria\n\n"
        "- Survives transient outage up to 10s.\n"
        "- Never assumes a branch name.\n\n"
        "## Delivery\n\n"
        "- Target repository: `acme-org/widget-service`, `refs/heads/main` (`main_gated`).\n"
    )


class TestBriefFromIssueAndLaunchCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sb = _load_switchboard()
        cls.cw = cls.sb.load_module("cloud_worker").bind(vars(cls.sb))
        cls.cf = cls.cw.cloud_floor

    def test_real_launch_mandate_refuses_brief_file_and_flagless_relaunch_before_spec(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            state = Path(td) / "state"
            (state / "cloud").mkdir(parents=True)
            brief = Path(td) / "brief.txt"
            brief.write_text("Unapproved local text.\n", encoding="utf-8")
            fake_engine = types.SimpleNamespace(intents=None, config={}, audit=None, actor="cli")
            env_map = {"CW_FLOOR_EXEC_QUEUE": "1", "CW_REMOTE_BACKEND": "floor"}
            base_args = dict(
                name="ws-41-file-refusal", agent="coder", role="coder", repo="acme-org/widget-service",
                issue=41, branch="work/refusal", base="main", hard="30m", idle=None,
                reports_to="acme-lead", brief_file=str(brief), brief_from_issue=False,
                snapshot_issue=False, check=False, shape=None, stack=False, preview=False,
                priority_class="production", no_commit=False, charter=None, pr_label=None,
                mandate_id="mnd-41-1", mandate_version=1, mandate_repo="acme-org/widget-service",
                child_landing_destinations=None, child_delegatable_roles=None, dir=None,
            )
            read_calls = []
            reserve_calls = []
            with (
                mock.patch.object(self.cf, "env_of", return_value=env_map),
                mock.patch.dict(self.cf.D["H"], {
                    "build_engine": lambda r, n, m: (fake_engine, state, {}),
                    "read_brief": lambda *a: read_calls.append(True),
                }),
                mock.patch.object(self.cw, "load_record", return_value=None),
            ):
                with self.assertRaises(self.cw.Refusal) as refused:
                    self.cf.launch_floor(types.SimpleNamespace(**base_args), mock.Mock(), lambda: 1900000000.0, reserve_calls.append, "acme-org/widget-service", "work/refusal", mock.Mock())
            self.assertIn("local, stdin, or --brief-file text is not an approved exact source", str(refused.exception))
            self.assertEqual(read_calls, [])
            self.assertEqual(reserve_calls, [])

            existing = {
                "worker": "ws-41-file-refusal", "backend": "floor", "exec_transport": "queue",
                "exec_client_label": "mnd-41-1.v1", "exec_mandate_repo": "acme-org/widget-service",
                "exec_mandate_issue": 41, "issue": 41,
                "exec_spec_sha256": "a" * 64, "exec_deadline_epoch_s": 1900001000,
            }
            relaunch_args = dict(base_args, mandate_id=None, mandate_version=None, mandate_repo=None)
            original = (state / "cloud" / "existing.json")
            original.write_text(json.dumps(existing), encoding="utf-8")
            with (
                mock.patch.object(self.cf, "env_of", return_value=env_map),
                mock.patch.dict(self.cf.D["H"], {
                    "build_engine": lambda r, n, m: (fake_engine, state, {}),
                    "read_brief": lambda *a: read_calls.append(True),
                }),
                mock.patch.object(self.cw, "load_record", return_value=existing),
            ):
                with self.assertRaises(self.cw.Refusal) as restored:
                    self.cf.launch_floor(types.SimpleNamespace(**relaunch_args), mock.Mock(), lambda: 1900000000.0, reserve_calls.append, "acme-org/widget-service", "work/refusal", mock.Mock())
            self.assertIn("local, stdin, or --brief-file text is not an approved exact source", str(restored.exception))
            self.assertEqual(read_calls, [])
            self.assertEqual(json.loads(original.read_text(encoding="utf-8")), existing)

    def test_extract_brief_from_issue_body_verbatim_and_excludes_delivery(self) -> None:
        body = _sample_issue_body()
        brief = self.cf.extract_brief_from_issue_body(body)
        self.assertIn("## Goal\n\nSurvive a brief transient outage", brief)
        self.assertIn("## Plan\n\nUpdate the controller default-branch lookup", brief)
        self.assertIn("## Criteria\n\n- Survives transient outage up to 10s.", brief)
        self.assertNotIn("## Delivery", brief)
        self.assertNotIn("main_gated", brief)

    def test_extract_brief_ignores_fenced_headings(self) -> None:
        body = (
            "## Goal\n\nGoal text.\n\n"
            "## Plan\n\nPlan text:\n```markdown\n## Goal\nfake\n## Criteria\nfake\n```\n\n"
            "## Criteria\n\n- Criterion 1.\n\n"
            "## Delivery\n\n- Deliver.\n"
        )
        brief = self.cf.extract_brief_from_issue_body(body)
        self.assertIn("```markdown\n## Goal\nfake\n## Criteria\nfake\n```", brief)
        self.assertNotIn("## Delivery", brief)

    def test_extract_brief_refuses_missing_or_duplicate_sections(self) -> None:
        missing_criteria = "## Goal\n\nGoal.\n\n## Plan\n\nPlan.\n\n## Delivery\n\nDeliver.\n"
        with self.assertRaises(self.cw.Refusal):
            self.cf.extract_brief_from_issue_body(missing_criteria)

        dup_plan = "## Goal\n\nGoal.\n\n## Plan\n\nPlan 1.\n\n## Plan\n\nPlan 2.\n\n## Criteria\n\n- C1.\n"
        with self.assertRaises(self.cw.Refusal):
            self.cf.extract_brief_from_issue_body(dup_plan)

        empty_goal = "## Goal\n\n## Plan\n\nPlan.\n\n## Criteria\n\n- C1.\n"
        with self.assertRaises(self.cw.Refusal):
            self.cf.extract_brief_from_issue_body(empty_goal)

    def test_cli_parser_accepts_brief_from_issue_and_check_flags(self) -> None:
        parser = self.sb.build_parser()
        ns = parser.parse_args([
            "launch", "ws-42-test",
            "--cloud", "--agent", "coder", "--role", "coder",
            "--repo", "acme-org/widget-service", "--issue", "42",
            "--branch", "main", "--base", "main", "--hard", "30m",
            "--brief-from-issue", "--check",
        ])
        self.assertTrue(ns.brief_from_issue)
        self.assertTrue(ns.check)

    def test_launch_check_with_brief_from_issue_single_read_never_sends_and_refuses_edit(self) -> None:
        body = _sample_issue_body()
        revs = self.cf.extract_exact_plan_revisions(body)
        now_s = int(time.time())
        deadline = now_s + 7200
        asmt_comment = {
            "id": 1001,
            "user": {"login": "acme-bot"},
            "created_at": "2026-12-26T10:00:00Z",
            "updated_at": "2026-12-26T10:00:00Z",
            "body": (
                "```fleet-assessment\n"
                + json.dumps({
                    "assessment_id": "asmt-42-1",
                    "author_id": "author-agent",
                    "assessor_id": "assessor-agent",
                    "assessment_verdict": "pass",
                    "assessed_plan_rev": revs["plan_rev"],
                    "assessed_criteria_rev": revs["criteria_rev"],
                    "assessed_deliverable_rev": revs["delivery_rev"],
                })
                + "\n```"
            ),
        }
        mandate_rec = {
            "mandate_id": "mnd-42-1",
            "grant_version": 1,
            "mandate_repo": "acme-org/widget-service",
            "mandate_issue": 42,
            "source_body_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
            "principal_id": "principal-oid-1",
            "tenant_id": "tenant-acme",
            "environment": "staging",
            "goal_rev": revs["goal_rev"],
            "plan_rev": revs["plan_rev"],
            "criteria_rev": revs["criteria_rev"],
            "delivery_rev": revs["delivery_rev"],
            "approved_assessment_id": "asmt-42-1",
            "deliverable_kind": "required_landed_code",
            "granted_approve_actor": "principal-oid-1",
            "granted_commission_actor": "principal-oid-1",
            "granted_choose_mode_actor": "principal-oid-1",
            "ceiling": {
                "effect_class": "land_gated",
                "repo_access": "write",
                "landing_policy": "main_gated",
                "preview_access": "none",
                "egress_profile": "standard",
                "github_api_access": "none",
                "deadline_epoch_s": deadline,
                "remaining_timeout_seconds": 1800,
                "remaining_seats": 1,
                "max_inflight": 1,
                "current_inflight": 0,
                "max_brief_bytes": 65536,
                "delegation_allowed": False,
                "remaining_depth": 0,
                "remaining_children": 0,
                "min_proof_requirement": "landed_commit",
            },
            "allowed_repos": ["acme-org/widget-service"],
            "allowed_source_refs": ["main"],
            "allowed_landing_destinations": ["refs/heads/main"],
        }
        appr_comment = {
            "id": 1002,
            "user": {"login": "acme-bot"},
            "created_at": "2026-12-26T10:01:00Z",
            "updated_at": "2026-12-26T10:01:00Z",
            "body": "```fleet-mandate-event\n" + json.dumps({"kind": "issued", "record": mandate_rec}) + "\n```",
        }

        fetch_calls = []

        norm_comments = [self.cf._normalize_gh_comment(asmt_comment), self.cf._normalize_gh_comment(appr_comment)]

        def fake_fetch(repo, issue, **kwargs):
            fetch_calls.append((repo, issue))
            return body, norm_comments

        with tempfile.TemporaryDirectory() as td:
            state = Path(td) / "state"
            state.mkdir(mode=0o700)
            env_map = {
                "CW_FLOOR_URL": "https://floor.example.internal",
                "CW_FLOOR_EXEC_QUEUE": "1",
                "CW_FLOOR_EXEC_QUEUE_URL": "http://127.0.0.1:18080/q",
                "CW_FLOOR_EXEC_BLOB_URL": "http://127.0.0.1:18080/b",
                "CW_FLOOR_REQUIRE_MANDATE": "1",
                "CW_FLOOR_ENVIRONMENT": "staging",
                "CW_FLOOR_TENANT_ID": "tenant-acme",
                "CW_FLOOR_LANDING_POLICY": "main_gated",
                "CW_FLOOR_LANDING_DESTINATION": "refs/heads/main",
                "CW_MANDATE_ID": "mnd-42-1",
                "CW_MANDATE_GRANT_VERSION": "1",
                "CW_MANDATE_ISSUE_REPO": "acme-org/widget-service",
                "CW_MANDATE_COMMENT_AUTHORS": "acme-bot",
                "CW_FLOOR_CALLER": "acme-caller",
            }
            args = types.SimpleNamespace(
                name="ws-42-check",
                agent="coder",
                role="coder",
                repo="acme-org/widget-service",
                issue=42,
                branch="main",
                base="main",
                hard="30m",
                idle=None,
                reports_to="acme-lead",
                brief_file=None,
                brief_from_issue=True,
                check=True,
                shape=None,
                stack=False,
                preview=False,
                priority_class="production",
                no_commit=False,
                charter=None,
                pr_label=None,
                mandate_id=None,
                mandate_version=None,
                mandate_repo=None,
                child_landing_destinations=None,
                child_delegatable_roles=None,
                dir=None,
            )
            fake_engine = types.SimpleNamespace(intents=None, config={}, audit=None, actor="cli")
            reserved = []

            def fake_reserve(_st):
                reserved.append(True)

            out = io.StringIO()
            err = io.StringIO()
            with (
                mock.patch.object(self.cf, "env_of", return_value=env_map),
                mock.patch.object(self.cf, "_fetch_github_issue_and_comments", side_effect=fake_fetch),
                mock.patch.object(self.cf, "_resolve_signed_in_principal_oid", return_value="principal-oid-1"),
                mock.patch.dict(self.cf.D["H"], {"build_engine": lambda r, n, m: (fake_engine, state, {}), "uses_spire_land": lambda c, r: True}),
                mock.patch.object(self.cw, "check_allowed", lambda r: None),
                mock.patch.object(self.cw, "load_record", lambda s, n: None),
                mock.patch("fleetkit.exec_client.ExecQueueBlobTransport.submit_admission", side_effect=AssertionError("MUST NOT SEND")),
                mock.patch("fleetkit.exec_client.ExecQueueBlobTransport.prepare_admission", side_effect=AssertionError("MUST NOT PREPARE")),
                redirect_stdout(out),
                redirect_stderr(err),
            ):
                rc = self.cf.launch_floor(args, None, lambda: float(now_s), fake_reserve, "acme-org/widget-service", "main", None)

            self.assertEqual(rc, self.sb.EXIT_OK)
            # Single GitHub read used for BOTH brief extraction AND approval hash verification.
            self.assertEqual(len(fetch_calls), 1)
            # Read-only --check NEVER reserves or writes any cloud/exec state files.
            self.assertEqual(reserved, [])
            self.assertEqual(list(state.iterdir()), [])
            doc = json.loads(out.getvalue())
            self.assertTrue(doc["check_only"])
            self.assertTrue(doc["approval_checked"])
            self.assertTrue(doc["eligible"])
            self.assertFalse(doc["worker_exists"])
            self.assertEqual(doc["mandate_id"], "mnd-42-1")
            self.assertEqual(doc["grant_version"], 1)
            self.assertEqual(doc["plan_rev"], revs["plan_rev"])
            expected_brief = self.cf.extract_brief_from_issue_body(body)
            self.assertEqual(doc["brief_sha256"], hashlib.sha256(expected_brief.encode("utf-8")).hexdigest())

            # Any body edit must fail the exact approved source digest before send.
            edited_body = _sample_issue_body(extra_plan_note=" TAMPERED")

            def fake_fetch_edited(repo, issue, **kwargs):
                return edited_body, norm_comments

            with (
                mock.patch.object(self.cf, "env_of", return_value=env_map),
                mock.patch.object(self.cf, "_fetch_github_issue_and_comments", side_effect=fake_fetch_edited),
                mock.patch.object(self.cf, "_resolve_signed_in_principal_oid", return_value="principal-oid-1"),
                mock.patch.dict(self.cf.D["H"], {"build_engine": lambda r, n, m: (fake_engine, state, {}), "uses_spire_land": lambda c, r: True}),
                mock.patch.object(self.cw, "check_allowed", lambda r: None),
                mock.patch.object(self.cw, "load_record", lambda s, n: None),
                mock.patch("fleetkit.exec_client.ExecQueueBlobTransport.submit_admission", side_effect=AssertionError("MUST NOT SEND")),
                mock.patch("fleetkit.exec_client.ExecQueueBlobTransport.prepare_admission", side_effect=AssertionError("MUST NOT PREPARE")),
            ):
                with self.assertRaises(self.cw.Refusal) as ctx:
                    self.cf.launch_floor(args, None, lambda: float(now_s), fake_reserve, "acme-org/widget-service", "main", None)
            self.assertIn("mandate_source_binding_mismatch", str(ctx.exception))
            self.assertEqual(list(state.iterdir()), [])

    def test_uncached_read_bypasses_gh_shim_cache_and_refuses_fresh_edit_and_quota_failure(self) -> None:
        """Cached old text matches approval, fresh text is edited -> FLEET_SHIM_CACHE=off MUST be passed
        so fresh text is read and commissioning refuses; quota exhaustion (non-zero exit) also refuses."""
        old_body = _sample_issue_body()
        fresh_body = _sample_issue_body(extra_plan_note=" EDITED_AFTER_APPROVAL")
        revs = self.cf.extract_exact_plan_revisions(old_body)
        now_s = int(time.time())
        deadline = now_s + 7200
        asmt_comment = {
            "id": 2001,
            "user": {"login": "acme-bot"},
            "created_at": "2026-12-26T10:00:00Z",
            "updated_at": "2026-12-26T10:00:00Z",
            "body": (
                "```fleet-assessment\n"
                + json.dumps({
                    "assessment_id": "asmt-43-1",
                    "author_id": "author-agent",
                    "assessor_id": "assessor-agent",
                    "assessment_verdict": "pass",
                    "assessed_plan_rev": revs["plan_rev"],
                    "assessed_criteria_rev": revs["criteria_rev"],
                    "assessed_deliverable_rev": revs["delivery_rev"],
                })
                + "\n```"
            ),
        }
        mandate_rec = {
            "mandate_id": "mnd-43-1",
            "grant_version": 1,
            "mandate_repo": "acme-org/widget-service",
            "mandate_issue": 43,
            "source_body_sha256": hashlib.sha256(old_body.encode("utf-8")).hexdigest(),
            "principal_id": "principal-oid-1",
            "tenant_id": "tenant-acme",
            "environment": "staging",
            "goal_rev": revs["goal_rev"],
            "plan_rev": revs["plan_rev"],
            "criteria_rev": revs["criteria_rev"],
            "delivery_rev": revs["delivery_rev"],
            "approved_assessment_id": "asmt-43-1",
            "deliverable_kind": "required_landed_code",
            "granted_approve_actor": "principal-oid-1",
            "granted_commission_actor": "principal-oid-1",
            "granted_choose_mode_actor": "principal-oid-1",
            "ceiling": {
                "effect_class": "land_gated",
                "repo_access": "write",
                "landing_policy": "main_gated",
                "preview_access": "none",
                "egress_profile": "standard",
                "github_api_access": "none",
                "deadline_epoch_s": deadline,
                "remaining_timeout_seconds": 1800,
                "remaining_seats": 1,
                "max_inflight": 1,
                "current_inflight": 0,
                "max_brief_bytes": 65536,
                "delegation_allowed": False,
                "remaining_depth": 0,
                "remaining_children": 0,
                "min_proof_requirement": "landed_commit",
            },
            "allowed_repos": ["acme-org/widget-service"],
            "allowed_source_refs": ["main"],
            "allowed_landing_destinations": ["refs/heads/main"],
        }
        appr_comment = {
            "id": 2002,
            "user": {"login": "acme-bot"},
            "created_at": "2026-12-26T10:01:00Z",
            "updated_at": "2026-12-26T10:01:00Z",
            "body": "```fleet-mandate-event\n" + json.dumps({"kind": "issued", "record": mandate_rec}) + "\n```",
        }

        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            state = td_p / "state"
            state.mkdir(mode=0o700)
            fixtures = td_p / "fixtures.json"
            fixtures.write_text(json.dumps({
                "old_body": old_body,
                "fresh_body": fresh_body,
                "comments": [asmt_comment, appr_comment],
                "quota_fail": False,
            }), encoding="utf-8")
            fake_gh = td_p / "fake-gh"
            fake_gh.write_text(
                "#!/usr/bin/env python3\n"
                "import json, os, sys\n"
                f"data = json.load(open({str(fixtures)!r}))\n"
                "uncached = os.environ.get('FLEET_SHIM_CACHE') == 'off'\n"
                "if data.get('quota_fail') and uncached:\n"
                "    sys.stderr.write('HTTP 403 API rate limit exceeded\\n')\n"
                "    sys.exit(1)\n"
                "arg = sys.argv[-1]\n"
                "if '/comments' in arg:\n"
                "    print(json.dumps(data['comments']))\n"
                "else:\n"
                "    print(json.dumps({'body': data['fresh_body'] if uncached else data['old_body']}))\n",
                encoding="utf-8",
            )
            fake_gh.chmod(0o755)

            env_map = {
                "CW_GH_BIN": str(fake_gh),
                "CW_FLOOR_URL": "https://floor.example.internal",
                "CW_FLOOR_EXEC_QUEUE": "1",
                "CW_FLOOR_EXEC_QUEUE_URL": "http://127.0.0.1:18080/q",
                "CW_FLOOR_EXEC_BLOB_URL": "http://127.0.0.1:18080/b",
                "CW_FLOOR_REQUIRE_MANDATE": "1",
                "CW_FLOOR_ENVIRONMENT": "staging",
                "CW_FLOOR_TENANT_ID": "tenant-acme",
                "CW_FLOOR_LANDING_POLICY": "main_gated",
                "CW_FLOOR_LANDING_DESTINATION": "refs/heads/main",
                "CW_MANDATE_ID": "mnd-43-1",
                "CW_MANDATE_GRANT_VERSION": "1",
                "CW_MANDATE_ISSUE_REPO": "acme-org/widget-service",
                "CW_MANDATE_COMMENT_AUTHORS": "acme-bot",
                "CW_FLOOR_CALLER": "acme-caller",
            }
            args = types.SimpleNamespace(
                name="ws-43-uncached",
                agent="coder",
                role="coder",
                repo="acme-org/widget-service",
                issue=43,
                branch="main",
                base="main",
                hard="30m",
                idle=None,
                reports_to="acme-lead",
                brief_file=None,
                brief_from_issue=True,
                check=True,
                shape=None,
                stack=False,
                preview=False,
                priority_class="production",
                no_commit=False,
                charter=None,
                pr_label=None,
                mandate_id=None,
                mandate_version=None,
                mandate_repo=None,
                child_landing_destinations=None,
                child_delegatable_roles=None,
                dir=None,
            )
            fake_engine = types.SimpleNamespace(intents=None, config={}, audit=None, actor="cli")

            # 1) Cached old text would have passed, but FLEET_SHIM_CACHE=off reads fresh edited text -> refused!
            with (
                mock.patch.object(self.cf, "env_of", return_value=env_map),
                mock.patch.object(self.cf, "_resolve_signed_in_principal_oid", return_value="principal-oid-1"),
                mock.patch.dict(self.cf.D["H"], {"build_engine": lambda r, n, m: (fake_engine, state, {}), "uses_spire_land": lambda c, r: True}),
                mock.patch.object(self.cw, "check_allowed", lambda r: None),
                mock.patch.object(self.cw, "load_record", lambda s, n: None),
                mock.patch("fleetkit.exec_client.ExecQueueBlobTransport.submit_admission", side_effect=AssertionError("MUST NOT SEND")),
            ):
                with self.assertRaises(self.cw.Refusal) as ctx:
                    self.cf.launch_floor(args, None, lambda: float(now_s), lambda _s: None, "acme-org/widget-service", "main", None)
            self.assertIn("mandate_source_binding_mismatch", str(ctx.exception))

            # 2) Fresh read fails (e.g. GitHub quota exhausted) -> refused fail-closed, never falls back to cache!
            fx = json.loads(fixtures.read_text(encoding="utf-8"))
            fx["quota_fail"] = True
            fixtures.write_text(json.dumps(fx), encoding="utf-8")
            with (
                mock.patch.object(self.cf, "env_of", return_value=env_map),
                mock.patch.object(self.cf, "_resolve_signed_in_principal_oid", return_value="principal-oid-1"),
                mock.patch.dict(self.cf.D["H"], {"build_engine": lambda r, n, m: (fake_engine, state, {}), "uses_spire_land": lambda c, r: True}),
                mock.patch.object(self.cw, "check_allowed", lambda r: None),
                mock.patch.object(self.cw, "load_record", lambda s, n: None),
                mock.patch("fleetkit.exec_client.ExecQueueBlobTransport.submit_admission", side_effect=AssertionError("MUST NOT SEND")),
            ):
                with self.assertRaises(self.cw.Refusal) as ctx2:
                    self.cf.launch_floor(args, None, lambda: float(now_s), lambda _s: None, "acme-org/widget-service", "main", None)
            self.assertIn("nothing was sent", str(ctx2.exception))

    def test_second_check_before_send_rereads_uncached_refusing_withdrawal_and_edit(self) -> None:
        """On a real launch with --brief-from-issue, the 2nd commission check directly before
        sending MUST re-read uncached and refuse if the approval was withdrawn or the issue edited."""
        body = _sample_issue_body()
        edited_body = body.replace("bounded retries", "limited retries")
        self.assertEqual(len(edited_body), len(body))
        revs = self.cf.extract_exact_plan_revisions(body)
        now_s = int(time.time())
        deadline = now_s + 7200
        asmt_cmt = self.cf._normalize_gh_comment({
            "id": 3001,
            "user": {"login": "acme-bot"},
            "created_at": "2026-12-26T10:00:00Z",
            "updated_at": "2026-12-26T10:00:00Z",
            "body": (
                "```fleet-assessment\n"
                + json.dumps({
                    "assessment_id": "asmt-44-1",
                    "author_id": "author-agent",
                    "assessor_id": "assessor-agent",
                    "assessment_verdict": "pass",
                    "assessed_plan_rev": revs["plan_rev"],
                    "assessed_criteria_rev": revs["criteria_rev"],
                    "assessed_deliverable_rev": revs["delivery_rev"],
                })
                + "\n```"
            ),
        })
        mandate_rec = {
            "mandate_id": "mnd-44-1",
            "grant_version": 1,
            "mandate_repo": "acme-org/widget-service",
            "mandate_issue": 44,
            "source_body_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
            "principal_id": "principal-oid-1",
            "tenant_id": "tenant-acme",
            "environment": "staging",
            "goal_rev": revs["goal_rev"],
            "plan_rev": revs["plan_rev"],
            "criteria_rev": revs["criteria_rev"],
            "delivery_rev": revs["delivery_rev"],
            "approved_assessment_id": "asmt-44-1",
            "deliverable_kind": "required_landed_code",
            "granted_approve_actor": "principal-oid-1",
            "granted_commission_actor": "principal-oid-1",
            "granted_choose_mode_actor": "principal-oid-1",
            "ceiling": {
                "effect_class": "land_gated",
                "repo_access": "write",
                "landing_policy": "main_gated",
                "preview_access": "none",
                "egress_profile": "standard",
                "github_api_access": "none",
                "deadline_epoch_s": deadline,
                "remaining_timeout_seconds": 1800,
                "remaining_seats": 1,
                "max_inflight": 1,
                "current_inflight": 0,
                "max_brief_bytes": 65536,
                "delegation_allowed": False,
                "remaining_depth": 0,
                "remaining_children": 0,
                "min_proof_requirement": "landed_commit",
            },
            "allowed_repos": ["acme-org/widget-service"],
            "allowed_source_refs": ["main"],
            "allowed_landing_destinations": ["refs/heads/main"],
        }
        appr_cmt = self.cf._normalize_gh_comment({
            "id": 3002,
            "user": {"login": "acme-bot"},
            "created_at": "2026-12-26T10:01:00Z",
            "updated_at": "2026-12-26T10:01:00Z",
            "body": "```fleet-mandate-event\n" + json.dumps({"kind": "issued", "record": mandate_rec}) + "\n```",
        })
        revoke_cmt = self.cf._normalize_gh_comment({
            "id": 3003,
            "user": {"login": "acme-bot"},
            "created_at": "2026-12-26T10:02:00Z",
            "updated_at": "2026-12-26T10:02:00Z",
            "body": "```fleet-mandate-event\n" + json.dumps({"kind": "withdrawn", "mandate_id": "mnd-44-1", "grant_version": 1}) + "\n```",
        })

        for case_name, second_resp, expected_err in (
            ("withdrawn_between_checks", (body, [asmt_cmt, appr_cmt, revoke_cmt]), "mandate_withdrawn"),
            ("edited_between_checks", (edited_body, [asmt_cmt, appr_cmt]), "brief_issue_changed_before_send"),
        ):
            with self.subTest(case=case_name), tempfile.TemporaryDirectory() as td:
                state = Path(td) / "state"
                state.mkdir(mode=0o700)
                calls = []

                def fake_fetch(repo, issue, **kwargs):
                    calls.append((repo, issue))
                    return (body, [asmt_cmt, appr_cmt]) if len(calls) == 1 else second_resp

                env_map = {
                    "CW_FLOOR_URL": "https://floor.example.internal",
                    "CW_FLOOR_EXEC_QUEUE": "1",
                    "CW_FLOOR_EXEC_QUEUE_URL": "http://127.0.0.1:18080/q",
                    "CW_FLOOR_EXEC_BLOB_URL": "http://127.0.0.1:18080/b",
                    "CW_FLOOR_REQUIRE_MANDATE": "1",
                    "CW_FLOOR_ENVIRONMENT": "staging",
                    "CW_FLOOR_TENANT_ID": "tenant-acme",
                    "CW_FLOOR_LANDING_POLICY": "main_gated",
                    "CW_FLOOR_LANDING_DESTINATION": "refs/heads/main",
                    "CW_MANDATE_ID": "mnd-44-1",
                    "CW_MANDATE_GRANT_VERSION": "1",
                    "CW_MANDATE_ISSUE_REPO": "acme-org/widget-service",
                    "CW_MANDATE_COMMENT_AUTHORS": "acme-bot",
                    "CW_FLOOR_CALLER": "acme-caller",
                }
                args = types.SimpleNamespace(
                    name=f"ws-44-{case_name[:8]}",
                    agent="coder",
                    role="coder",
                    repo="acme-org/widget-service",
                    issue=44,
                    branch="main",
                    base="main",
                    hard="30m",
                    idle=None,
                    reports_to="acme-lead",
                    brief_file=None,
                    brief_from_issue=True,
                    check=False,
                    shape=None,
                    stack=False,
                    preview=False,
                    priority_class="production",
                    no_commit=False,
                    charter=None,
                    pr_label=None,
                    mandate_id=None,
                    mandate_version=None,
                    mandate_repo=None,
                    child_landing_destinations=None,
                    child_delegatable_roles=None,
                    dir=None,
                )
                class _FakeTransport:
                    def prepare_admission(self, spec):
                        return (b"{}", None)
                    def submit_admission(self, spec, *, prepared=None):
                        raise AssertionError("MUST NOT SEND")

                fake_engine = types.SimpleNamespace(intents=None, config={}, audit=None, actor="cli")
                with (
                    mock.patch.object(self.cf, "env_of", return_value=env_map),
                    mock.patch.object(self.cf, "_fetch_github_issue_and_comments", side_effect=fake_fetch),
                    mock.patch.object(self.cf, "_resolve_signed_in_principal_oid", return_value="principal-oid-1"),
                    mock.patch.dict(self.cf.D["H"], {"build_engine": lambda r, n, m: (fake_engine, state, {}), "uses_spire_land": lambda c, r: True}),
                    mock.patch.object(self.cw, "check_allowed", lambda r: None),
                    mock.patch.object(self.cw, "load_record", lambda s, n: None),
                    mock.patch("fleetkit.exec_client.floor_adapter.build_exec_transport", return_value=_FakeTransport()),
                ):
                    with self.assertRaises(self.cw.Refusal) as ctx:
                        self.cf.launch_floor(args, None, lambda: float(now_s), lambda _s: None, "acme-org/widget-service", "main", None)
                self.assertEqual(len(calls), 2)
                self.assertIn(expected_err, str(ctx.exception))

    def test_check_without_approval_and_existing_worker_report_accurately(self) -> None:
        now_s = int(time.time())
        with tempfile.TemporaryDirectory() as td:
            state = Path(td) / "state"
            state.mkdir(mode=0o700)
            brief_f = Path(td) / "brief.txt"
            brief_f.write_text("Check without mandate.\n", encoding="utf-8")
            env_map = {
                "CW_FLOOR_URL": "https://floor.example.internal",
                "CW_FLOOR_EXEC_QUEUE": "1",
                "CW_FLOOR_EXEC_QUEUE_URL": "http://127.0.0.1:18080/q",
                "CW_FLOOR_EXEC_BLOB_URL": "http://127.0.0.1:18080/b",
                "CW_FLOOR_ENVIRONMENT": "staging",
                "CW_FLOOR_TENANT_ID": "tenant-acme",
                "CW_FLOOR_CALLER": "acme-caller",
            }
            args = types.SimpleNamespace(
                name="ws-45-noappr",
                agent="coder",
                role="coder",
                repo="acme-org/widget-service",
                issue=45,
                branch="main",
                base="main",
                hard="30m",
                idle=None,
                reports_to="acme-lead",
                brief_file=str(brief_f),
                brief_from_issue=False,
                check=True,
                shape=None,
                stack=False,
                preview=False,
                priority_class="production",
                no_commit=False,
                charter=None,
                pr_label=None,
                mandate_id=None,
                mandate_version=None,
                mandate_repo=None,
                child_landing_destinations=None,
                child_delegatable_roles=None,
                dir=None,
            )
            fake_engine = types.SimpleNamespace(intents=None, config={}, audit=None, actor="cli")

            # 1) No approval requirement -> approval_checked=False, eligible=False, worker_exists=False
            out1 = io.StringIO()
            with (
                mock.patch.object(self.cf, "env_of", return_value=env_map),
                mock.patch.dict(self.cf.D["H"], {"build_engine": lambda r, n, m: (fake_engine, state, {}), "uses_spire_land": lambda c, r: True}),
                mock.patch.object(self.cw, "check_allowed", lambda r: None),
                mock.patch.object(self.cw, "load_record", lambda s, n: None),
                redirect_stdout(out1),
            ):
                rc1 = self.cf.launch_floor(args, None, lambda: float(now_s), lambda _s: None, "acme-org/widget-service", "main", None)
            self.assertEqual(rc1, self.sb.EXIT_OK)
            d1 = json.loads(out1.getvalue())
            self.assertFalse(d1["approval_checked"])
            self.assertFalse(d1["eligible"])
            self.assertFalse(d1["worker_exists"])

            # 2) Worker name already exists -> worker_exists=True, eligible=False, approval_checked=False
            existing_rec = {
                "worker": "ws-45-noappr",
                "backend": "floor",
                "exec_transport": "queue",
                "session": "ses_existing_1",
                "work_id": "wrk_existing_1",
            }
            out2 = io.StringIO()
            with (
                mock.patch.object(self.cf, "env_of", return_value=env_map),
                mock.patch.dict(self.cf.D["H"], {"build_engine": lambda r, n, m: (fake_engine, state, {}), "uses_spire_land": lambda c, r: True}),
                mock.patch.object(self.cw, "check_allowed", lambda r: None),
                mock.patch.object(self.cw, "load_record", lambda s, n: existing_rec),
                redirect_stdout(out2),
            ):
                rc2 = self.cf.launch_floor(args, None, lambda: float(now_s), lambda _s: None, "acme-org/widget-service", "main", None)
            self.assertEqual(rc2, self.sb.EXIT_OK)
            d2 = json.loads(out2.getvalue())
            self.assertTrue(d2["worker_exists"])
            self.assertFalse(d2["approval_checked"])
            self.assertFalse(d2["eligible"])


if __name__ == "__main__":
    unittest.main()
