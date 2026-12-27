"""Tests for `workspec.objective_check.v1` closed contract, queue size cap, confirm-before-coding ordering,
and linked post-land receipt rendering (`spire-project#648`)."""

from __future__ import annotations

import json
from pathlib import Path
import unittest

from fleetkit.exec_client.codec import (
    OBJECTIVE_CHECK_MAX_MESSAGE_BYTES,
    OBJECTIVE_CHECK_SCHEMA,
    CodecError,
    build_objective_check_spec,
    compute_result_id,
    validate_objective_check_spec,
)
from fleetkit.exec_client.lifecycle import (
    format_exec_result_wake,
    is_failed_objective_check,
    submit_objective_check_before_coding,
)

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "objective_check_v1_vectors.json"


class TestObjectiveCheckV1(unittest.TestCase):
    def test_shared_vectors_valid_and_refused(self) -> None:
        doc = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(doc["queue_max_message_bytes"], OBJECTIVE_CHECK_MAX_MESSAGE_BYTES)
        self.assertGreaterEqual(len(doc["valid"]), 2)
        self.assertGreaterEqual(len(doc["refused_schema"]), 10)

        for vec in doc["valid"]:
            with self.subTest(valid=vec["name"]):
                res = validate_objective_check_spec(vec["payload"])
                self.assertEqual(res["schema"], OBJECTIVE_CHECK_SCHEMA)
                self.assertEqual(res["spec_sha256"], vec["payload"]["spec_sha256"])

        for vec in doc["refused_schema"]:
            with self.subTest(refused=vec["name"]):
                with self.assertRaises(CodecError) as ctx:
                    validate_objective_check_spec(vec["payload"])
                self.assertEqual(ctx.exception.error_code, vec["expected_error"])

    def test_confirm_before_coding_submit_strict_order_and_refusal(self) -> None:
        check = build_objective_check_spec(
            "wrk_0123456789abcdef01234567",
            "python3 /tmp/objective-check/check_goal.py",
            timeout_seconds=120,
            check_files=[("check_goal.py", b'print("ok")\n')],
        )
        coding = {"schema": "workspec.v1", "work_id": "wrk_0123456789abcdef01234567"}

        # 1) Confirmed stored -> check sent first, coding sent second
        order = []
        r_chk, r_cod = submit_objective_check_before_coding(
            lambda s: (order.append("check"), {"decision": "admit", "spec_sha256": s["spec_sha256"]})[1],
            lambda s: (order.append("coding"), {"decision": "admit", "work_id": s["work_id"]})[1],
            check,
            coding,
        )
        self.assertEqual(order, ["check", "coding"])
        self.assertEqual(r_chk["decision"], "admit")
        self.assertEqual(r_cod["decision"], "admit")

        # 2) Refused by Floor (e.g., unauthorized_origin / objective_check_conflict / timeout) -> coding NEVER sent
        for reply in (
            {"decision": "reject", "error_code": "unauthorized_origin"},
            {"decision": "reject", "error_code": "objective_check_conflict"},
            {"decision": "reject", "error_code": "coding_job_already_started"},
            None,
        ):
            called_coding = []
            with self.assertRaises(CodecError) as ctx:
                submit_objective_check_before_coding(
                    lambda _s, r=reply: r,
                    lambda s: called_coding.append(s),
                    check,
                    coding,
                )
            self.assertEqual(ctx.exception.error_code, "objective_check_not_confirmed")
            self.assertEqual(called_coding, [])

        # 3) Oversized check (>32 KiB queue cap) refused locally BEFORE touching network
        called_check = []
        called_coding = []
        doc = json.loads(FIXTURE.read_text(encoding="utf-8"))
        big_payload = next(v["payload"] for v in doc["refused_schema"] if v["name"] == "message_too_large_for_queue")
        with self.assertRaises(CodecError) as ctx:
            submit_objective_check_before_coding(
                lambda s: called_check.append(s),
                lambda s: called_coding.append(s),
                big_payload,
                coding,
            )
        self.assertEqual(ctx.exception.error_code, "message_too_large")
        self.assertEqual(called_check, [])
        self.assertEqual(called_coding, [])

    def test_linked_receipt_rendering_and_landed_receipt_does_not_wait(self) -> None:
        coding_wid = "wrk_0123456789abcdef01234567"
        check_wid = "wrk_aaaaaaaaaaaaaaaaaaaaaaaa"

        # 1) Coding job lands -> immediate receipt says "landed, objective not checked" (never waits for check)
        r_land = {
            "schema": "workspec.result.v1",
            "work_id": coding_wid,
            "result_id": compute_result_id(coding_wid, 1, "done", "a" * 64),
            "terminal_state": "done",
            "proof": {"requirement": "landed_commit", "satisfied": True, "evidence_sha256": "a" * 64, "landed_sha": "1" * 40},
            "summary": "Landed on main",
            "artifacts": [],
        }
        w_land = format_exec_result_wake(r_land, {"worker": "w-code"})
        self.assertIn("landed, objective not checked", w_land)

        # 2) Linked check passes -> "landed, objective met"
        r_met = {
            "schema": "workspec.result.v1",
            "work_id": check_wid,
            "parent_work_id": coding_wid,
            "result_id": compute_result_id(check_wid, 2, "done", "b" * 64),
            "terminal_state": "done",
            "proof": {"requirement": "verify_verdict", "satisfied": True, "evidence_sha256": "b" * 64, "landed_sha": ""},
            "summary": "Check passed",
            "artifacts": [],
        }
        self.assertFalse(is_failed_objective_check(r_met))
        w_met = format_exec_result_wake(r_met, {"worker": "w-chk"})
        self.assertIn(f"landed, objective met (for {coding_wid})", w_met)

        # 3) Linked check fails (negative verdict) -> "landed, objective open (objective check did not pass; ...)"
        r_fail = {
            "schema": "workspec.result.v1",
            "work_id": check_wid,
            "parent_work_id": coding_wid,
            "result_id": compute_result_id(check_wid, 3, "failed", "c" * 64),
            "terminal_state": "failed",
            "error_code": "objective_failed",
            "proof": {"requirement": "verify_verdict", "satisfied": False, "evidence_sha256": "c" * 64, "landed_sha": ""},
            "summary": "Assertion failed",
            "artifacts": [],
        }
        self.assertTrue(is_failed_objective_check(r_fail))
        w_fail = format_exec_result_wake(r_fail, {"worker": "w-chk"})
        self.assertIn("landed, objective open", w_fail)
        self.assertIn("objective check did not pass; issue stays open", w_fail)
        self.assertNotIn("objective met", w_fail)

        # 4) Linked check could not run -> "landed, objective open (objective check could not run; ...)", NEVER met
        r_norun = dict(r_fail, error_code="execution_failed", result_id=compute_result_id(check_wid, 4, "failed", "d" * 64))
        self.assertTrue(is_failed_objective_check(r_norun))
        w_norun = format_exec_result_wake(r_norun, {"worker": "w-chk"})
        self.assertIn("landed, objective open", w_norun)
        self.assertIn("objective check could not run; issue stays open", w_norun)
        self.assertNotIn("objective met", w_norun)

        # 5) Linked check unclear (indeterminate) -> "landed, objective open (objective check unclear; ...)", NEVER met
        r_unc = dict(r_fail, terminal_state="indeterminate", error_code="", result_id=compute_result_id(check_wid, 5, "indeterminate", "e" * 64))
        self.assertTrue(is_failed_objective_check(r_unc))
        w_unc = format_exec_result_wake(r_unc, {"worker": "w-chk"})
        self.assertIn("landed, objective open", w_unc)
        self.assertIn("objective check unclear; issue stays open", w_unc)
        self.assertNotIn("objective met", w_unc)


if __name__ == "__main__":
    unittest.main()
