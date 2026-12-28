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
                self.assertEqual(ctx.exception.code, vec["expected_error"])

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
            self.assertEqual(ctx.exception.code, "objective_check_not_confirmed")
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
        self.assertEqual(ctx.exception.code, "message_too_large")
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

    def test_four_distinct_outcomes_with_digest_and_landed_commit(self) -> None:
        from fleetkit.exec_client import classify_objective_check_outcome

        coding_wid = "wrk_" + "a" * 24
        check_wid = "wrk_" + "b" * 24
        chk_sha = "c" * 64
        landed_sha = "1" * 40
        rec_with_chk = {"worker": "w-code", "exec_objective_check_sha256": chk_sha}
        rec_no_chk = {"worker": "w-code"}

        # 1) no_check_given
        r_land = {
            "schema": "workspec.result.v1",
            "work_id": coding_wid,
            "result_id": compute_result_id(coding_wid, 1, "done", "a" * 64),
            "terminal_state": "done",
            "error_code": "",
            "proof": {"requirement": "landed_commit", "satisfied": True, "evidence_sha256": "a" * 64, "landed_sha": landed_sha},
            "summary": "Landed",
            "artifacts": [],
        }
        self.assertEqual(classify_objective_check_outcome(r_land, rec_no_chk), "no_check_given")
        w_none = format_exec_result_wake(r_land, rec_no_chk)
        self.assertIn("no check given", w_none)
        self.assertIn(f"commit={landed_sha}", w_none)

        # pending when check attached
        self.assertEqual(classify_objective_check_outcome(r_land, rec_with_chk), "pending")
        w_pend = format_exec_result_wake(r_land, rec_with_chk)
        self.assertIn(f"check_sha256={chk_sha}", w_pend)

        # 2) met
        r_met = {
            "schema": "workspec.result.v1",
            "work_id": check_wid,
            "parent_work_id": coding_wid,
            "result_id": compute_result_id(check_wid, 2, "done", "b" * 64),
            "terminal_state": "done",
            "error_code": "",
            "resolved_rev": landed_sha,
            "check_spec_sha256": chk_sha,
            "proof": {"requirement": "verify_verdict", "satisfied": True, "evidence_sha256": "b" * 64, "landed_sha": ""},
            "summary": "Passed",
            "artifacts": [],
        }
        self.assertEqual(classify_objective_check_outcome(r_met, rec_with_chk), "met")
        w_met = format_exec_result_wake(r_met, rec_with_chk)
        self.assertIn(f"check_sha256={chk_sha}", w_met)
        self.assertIn(f"commit={landed_sha}", w_met)

        # 3) missed
        r_miss = dict(r_met, terminal_state="failed", error_code="objective_failed", proof={"requirement": "verify_verdict", "satisfied": False, "evidence_sha256": "d" * 64, "landed_sha": ""})
        self.assertEqual(classify_objective_check_outcome(r_miss, rec_with_chk), "missed")
        w_miss = format_exec_result_wake(r_miss, rec_with_chk)
        self.assertIn("missed; not repaired automatically", w_miss)
        self.assertIn(f"check_sha256={chk_sha}", w_miss)
        self.assertIn(f"commit={landed_sha}", w_miss)

        # 4) could_not_run (never treated as code fault)
        r_cnr = dict(r_miss, error_code="objective_check_could_not_run")
        self.assertEqual(classify_objective_check_outcome(r_cnr, rec_with_chk), "could_not_run")
        w_cnr = format_exec_result_wake(r_cnr, rec_with_chk)
        self.assertIn("not a fault in the code", w_cnr)
        self.assertIn(f"check_sha256={chk_sha}", w_cnr)
        self.assertIn(f"commit={landed_sha}", w_cnr)

    def test_queue_transport_submit_objective_check_and_cli_prepare(self) -> None:
        import base64
        import tempfile
        import types
        import xml.etree.ElementTree as ET
        from unittest import mock

        from fleetkit.exec_client.queue_transport import ExecQueueBlobTransport

        tr = ExecQueueBlobTransport(
            queue_url="https://acct.queue.core.windows.net/cmd-q",
            blob_url="https://acct.blob.core.windows.net/floor-b",
            azure_token_provider=lambda: "tok-test",
        )
        sent = []

        def _fake_http(method, url, headers=None, body=None):
            sent.append((method, url, body))
            return 201, b""

        spec = build_objective_check_spec("wrk_" + "a" * 24, "pytest -q tests/smoke.py", timeout_seconds=120)
        with mock.patch.object(tr, "_http_once", side_effect=_fake_http):
            out = tr.submit_objective_check(spec)
        self.assertEqual(out["decision"], "admit")
        self.assertEqual(out["spec_sha256"], spec["spec_sha256"])
        self.assertEqual(len(sent), 1)
        root = ET.fromstring(sent[0][2])
        msg_obj = json.loads(base64.b64decode(root.findtext("MessageText") or "").decode("utf-8"))
        self.assertEqual(msg_obj["schema"], "workspec.objective_check.v1")
        self.assertEqual(msg_obj["spec_sha256"], spec["spec_sha256"])

        # Test bin/cloud_floor._prepare_launch_objective_check validation & red-evidence enforcement
        import sys
        bin_dir = str(Path(__file__).resolve().parents[2] / "bin")
        if bin_dir not in sys.path:
            sys.path.insert(0, bin_dir)
        import cloud_floor

        class _FakeRefusal(Exception):
            pass

        with mock.patch.object(cloud_floor, "D", {"Refusal": _FakeRefusal}, create=True):
            # No flags -> (None, "")
            a_none = types.SimpleNamespace(objective_check_cmd=None, objective_check_files=None, objective_check_timeout=300, objective_check_red_evidence=None)
            self.assertEqual(cloud_floor._prepare_launch_objective_check(a_none, "wrk_" + "a" * 24), (None, ""))

            # --objective-check-cmd without --objective-check-red-evidence -> refused
            a_nored = types.SimpleNamespace(objective_check_cmd="pytest -q", objective_check_files=None, objective_check_timeout=300, objective_check_red_evidence=None)
            with self.assertRaises(_FakeRefusal):
                cloud_floor._prepare_launch_objective_check(a_nored, "wrk_" + "a" * 24)

            # Valid --objective-check-cmd + --objective-check-red-evidence + --objective-check-file
            with tempfile.NamedTemporaryFile("wb", delete=False) as tf:
                tf.write(b"assert 1 == 1\n")
                tf_path = tf.name
            try:
                a_ok = types.SimpleNamespace(
                    objective_check_cmd="python3 check.py",
                    objective_check_files=[f"check.py={tf_path}"],
                    objective_check_timeout=180,
                    objective_check_red_evidence="acr:ch999-red-before-coding",
                )
                c_spec, r_ev = cloud_floor._prepare_launch_objective_check(a_ok, "wrk_" + "a" * 24)
                self.assertEqual(c_spec["schema"], "workspec.objective_check.v1")
                self.assertEqual(c_spec["timeout_seconds"], 180)
                self.assertEqual(r_ev, "acr:ch999-red-before-coding")
            finally:
                Path(tf_path).unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
