"""Tests for `workspec.objective_check.v1` closed contract, queue size cap, confirm-before-coding ordering,
and linked post-land receipt rendering."""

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

        # 2) Linked check passes -> "landed, objective met" (with checked commit)
        r_met = {
            "schema": "workspec.result.v1",
            "work_id": check_wid,
            "parent_work_id": coding_wid,
            "result_id": compute_result_id(check_wid, 2, "done", "b" * 64),
            "terminal_state": "done",
            "resolved_rev": "a" * 40,
            "proof": {"requirement": "verify_verdict", "satisfied": True, "evidence_sha256": "b" * 64, "landed_sha": ""},
            "summary": "Check passed",
            "artifacts": [],
        }
        self.assertFalse(is_failed_objective_check(r_met))
        w_met = format_exec_result_wake(r_met, {"worker": "w-chk"})
        self.assertIn(f"landed, objective met (for {coding_wid})", w_met)
        self.assertIn("commit=" + "a" * 40, w_met)

        # 3) Linked check fails (negative verdict) -> "landed, objective open (objective check did not pass; ...)"
        r_fail = {
            "schema": "workspec.result.v1",
            "work_id": check_wid,
            "parent_work_id": coding_wid,
            "result_id": compute_result_id(check_wid, 3, "failed", "c" * 64),
            "terminal_state": "failed",
            "error_code": "objective_failed",
            "resolved_rev": "a" * 40,
            "proof": {"requirement": "verify_verdict", "satisfied": False, "evidence_sha256": "c" * 64, "landed_sha": ""},
            "summary": "Assertion failed",
            "artifacts": [],
        }
        self.assertTrue(is_failed_objective_check(r_fail))
        w_fail = format_exec_result_wake(r_fail, {"worker": "w-chk"})
        self.assertIn("landed, objective missed", w_fail)
        self.assertIn("objective check did not pass; issue stays open", w_fail)
        self.assertNotIn("objective met", w_fail)

        # 4) Linked check could not run -> "landed, objective open (objective check could not run; ...)", NEVER met
        r_norun = dict(r_fail, error_code="execution_failed", result_id=compute_result_id(check_wid, 4, "failed", "d" * 64))
        self.assertTrue(is_failed_objective_check(r_norun))
        w_norun = format_exec_result_wake(r_norun, {"worker": "w-chk"})
        self.assertIn("objective open, check could not run", w_norun)
        self.assertNotIn("objective met", w_norun)

        # 5) Linked check unclear (indeterminate) -> "landed, objective open (objective check unclear; ...)", NEVER met
        r_unc = dict(r_fail, terminal_state="indeterminate", error_code="", result_id=compute_result_id(check_wid, 5, "indeterminate", "e" * 64))
        self.assertTrue(is_failed_objective_check(r_unc))
        w_unc = format_exec_result_wake(r_unc, {"worker": "w-chk"})
        self.assertIn("objective open, check could not run", w_unc)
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
        self.assertIn("objective missed (objective check did not pass; issue stays open", w_miss)
        self.assertIn(f"check_sha256={chk_sha}", w_miss)
        self.assertIn(f"commit={landed_sha}", w_miss)

        # 4) could_not_run (including #319 objective_check_expired ending 'pending', never treated as code fault)
        for ec in ("objective_check_could_not_run", "objective_check_expired"):
            r_cnr = dict(r_miss, error_code=ec)
            self.assertEqual(classify_objective_check_outcome(r_cnr, rec_with_chk), "could_not_run")
            w_cnr = format_exec_result_wake(r_cnr, rec_with_chk)
            self.assertIn("objective open, check could not run", w_cnr)
            self.assertIn(f"check_sha256={chk_sha}", w_cnr)
            self.assertIn(f"commit={landed_sha}", w_cnr)

        # Point 4: workspec.result.v1 carries no check_spec_sha256; digest comes from local record or says missing
        r_no_field = dict(r_met)
        r_no_field.pop("check_spec_sha256", None)
        w_from_rec = format_exec_result_wake(r_no_field, rec_with_chk)
        self.assertIn(f"check_sha256={chk_sha} (from local launch record)", w_from_rec)
        w_missing_rec = format_exec_result_wake(r_no_field, None)
        self.assertIn("check_sha256=unknown (local launch record missing)", w_missing_rec)

        # Point 3 (19:40Z): plain verify-only job (no parent_work_id, no check digest) is NOT an objective check
        plain_verify_rcpt = {
            "schema": "workspec.result.v1",
            "work_id": "wrk_plainverify000000000000",
            "result_id": "res_plain_verify_1",
            "seq": 20,
            "terminal_state": "done",
            "summary": "All 12 verification checks passed.",
            "proof": {"requirement": "verify_verdict", "satisfied": True, "evidence_ref": "verdict://ok"},
        }
        self.assertEqual(classify_objective_check_outcome(plain_verify_rcpt, {"worker": "plain-verifier"}), "")
        w_plain = format_exec_result_wake(plain_verify_rcpt, {"worker": "plain-verifier"})
        self.assertNotIn("objective met", w_plain)
        self.assertNotIn("check_sha256=", w_plain)

    def test_queue_transport_submit_objective_check_confirm_polling_and_red_cases(self) -> None:
        import base64
        import tempfile
        import types
        import xml.etree.ElementTree as ET
        from unittest import mock

        from fleetkit.exec_client.queue_transport import ExecQueueBlobTransport

        coding_wid = "wrk_" + "a" * 24
        spec = build_objective_check_spec(coding_wid, "pytest -q tests/smoke.py", timeout_seconds=120)

        def _make_transport(blob_responses):
            tr = ExecQueueBlobTransport(
                queue_url="https://acct.queue.core.windows.net/cmd-q",
                blob_url="https://acct.blob.core.windows.net/floor-b",
                azure_token_provider=lambda: "tok-test",
                sleep_fn=lambda _s: None,
            )
            sent_q = []
            idx = {"n": 0}
            now_t = {"v": 100.0}

            def _fake_once(method, url, headers=None, body=None):
                sent_q.append((method, url, body))
                return 201, b""

            def _fake_idem(method, url, headers=None, max_response_bytes=65536):
                i = min(idx["n"], len(blob_responses) - 1)
                idx["n"] += 1
                now_t["v"] += 10.0
                return blob_responses[i]

            return tr, sent_q, _fake_once, _fake_idem, (lambda: now_t["v"])

        # Case A (RED): Queue HTTP 201, Floor stays silent (404 until timeout) -> reject + 0 coding jobs
        tr_a, sent_a, once_a, idem_a, clk_a = _make_transport([(404, b"")])
        coding_sent_a = []
        with mock.patch.object(tr_a, "_http_once", side_effect=once_a), \
             mock.patch.object(tr_a, "_http_idempotent", side_effect=idem_a):
            with self.assertRaises(CodecError) as ctx_a:
                submit_objective_check_before_coding(
                    lambda s: tr_a.submit_objective_check(s, confirm_timeout_s=20.0, poll_interval_s=1.0, clock=clk_a),
                    lambda s: coding_sent_a.append(s),
                    spec,
                    {"schema": "workspec.v1"},
                )
        self.assertEqual(ctx_a.exception.code, "objective_check_not_confirmed")
        self.assertIn("objective_check_confirm_timeout", str(ctx_a.exception))
        self.assertEqual(coding_sent_a, [])

        # Case B (RED): Queue HTTP 201, Floor refuses in confirm blob -> reject + 0 coding jobs
        refuse_blob = json.dumps({
            "schema": "workspec.objective_check.confirm.v1",
            "decision": "reject",
            "error_code": "unauthorized_origin",
            "coding_work_id": coding_wid,
            "spec_sha256": spec["spec_sha256"],
        }).encode("utf-8")
        tr_b, _, once_b, idem_b, clk_b = _make_transport([(200, refuse_blob)])
        coding_sent_b = []
        with mock.patch.object(tr_b, "_http_once", side_effect=once_b), \
             mock.patch.object(tr_b, "_http_idempotent", side_effect=idem_b):
            with self.assertRaises(CodecError) as ctx_b:
                submit_objective_check_before_coding(
                    lambda s: tr_b.submit_objective_check(s, confirm_timeout_s=20.0, poll_interval_s=1.0, clock=clk_b),
                    lambda s: coding_sent_b.append(s),
                    spec,
                    {"schema": "workspec.v1"},
                )
        self.assertEqual(ctx_b.exception.code, "objective_check_not_confirmed")
        self.assertIn("unauthorized_origin", str(ctx_b.exception))
        self.assertEqual(coding_sent_b, [])

        # Case C (RED): Queue HTTP 201, blob holds confirmation for ANOTHER spec_sha256 -> reject + 0 coding jobs
        other_blob = json.dumps({
            "schema": "workspec.objective_check.confirm.v1",
            "decision": "admit",
            "coding_work_id": coding_wid,
            "spec_sha256": "0" * 64,
            "state": "registered",
        }).encode("utf-8")
        tr_c, _, once_c, idem_c, clk_c = _make_transport([(200, other_blob)])
        coding_sent_c = []
        with mock.patch.object(tr_c, "_http_once", side_effect=once_c), \
             mock.patch.object(tr_c, "_http_idempotent", side_effect=idem_c):
            with self.assertRaises(CodecError) as ctx_c:
                submit_objective_check_before_coding(
                    lambda s: tr_c.submit_objective_check(s, confirm_timeout_s=20.0, poll_interval_s=1.0, clock=clk_c),
                    lambda s: coding_sent_c.append(s),
                    spec,
                    {"schema": "workspec.v1"},
                )
        self.assertEqual(ctx_c.exception.code, "objective_check_not_confirmed")
        self.assertIn("objective_check_digest_mismatch", str(ctx_c.exception))
        self.assertEqual(coding_sent_c, [])

        # Case D (GREEN): Queue HTTP 201 + 404 then matching confirm blob -> confirmed, coding job sent once
        ok_blob = json.dumps({
            "schema": "workspec.objective_check.confirm.v1",
            "decision": "admit",
            "coding_work_id": coding_wid,
            "spec_sha256": spec["spec_sha256"],
            "state": "registered",
        }).encode("utf-8")
        tr_d, sent_d, once_d, idem_d, clk_d = _make_transport([(404, b""), (200, ok_blob)])
        coding_sent_d = []
        with mock.patch.object(tr_d, "_http_once", side_effect=once_d), \
             mock.patch.object(tr_d, "_http_idempotent", side_effect=idem_d):
            chk_out, _ = submit_objective_check_before_coding(
                lambda s: tr_d.submit_objective_check(s, confirm_timeout_s=30.0, poll_interval_s=1.0, clock=clk_d),
                lambda s: (coding_sent_d.append(s) or {"decision": "admit"}),
                spec,
                {"schema": "workspec.v1"},
            )
        self.assertTrue(chk_out["confirmed"])
        self.assertEqual(chk_out["decision"], "admit")
        self.assertEqual(len(coding_sent_d), 1)
        root = ET.fromstring(sent_d[0][2])
        msg_obj = json.loads(base64.b64decode(root.findtext("MessageText") or "").decode("utf-8"))
        self.assertEqual(msg_obj["schema"], "workspec.objective_check.v1")
        self.assertEqual(msg_obj["spec_sha256"], spec["spec_sha256"])

        # Case E (Point 2, 19:40Z): stale refusal for older spec A present on poll 1, then admit for B on poll 2 -> B accepted, coding job sent once
        stale_refuse_a = json.dumps({
            "schema": "workspec.objective_check.confirm.v1",
            "decision": "reject",
            "error_code": "unauthorized_origin",
            "coding_work_id": coding_wid,
            "spec_sha256": "1" * 64,
        }).encode("utf-8")
        tr_e, _, once_e, idem_e, clk_e = _make_transport([(200, stale_refuse_a), (200, ok_blob)])
        coding_sent_e = []
        with mock.patch.object(tr_e, "_http_once", side_effect=once_e), \
             mock.patch.object(tr_e, "_http_idempotent", side_effect=idem_e):
            chk_out_e, _ = submit_objective_check_before_coding(
                lambda s: tr_e.submit_objective_check(s, confirm_timeout_s=30.0, poll_interval_s=1.0, clock=clk_e),
                lambda s: (coding_sent_e.append(s) or {"decision": "admit"}),
                spec,
                {"schema": "workspec.v1"},
            )
        self.assertTrue(chk_out_e["confirmed"])
        self.assertEqual(chk_out_e["decision"], "admit")
        self.assertEqual(len(coding_sent_e), 1)

        # Point 3: bin/cloud_floor._prepare_launch_objective_check rejects empty & placeholder red evidence
        import sys
        bin_dir = str(Path(__file__).resolve().parents[2] / "bin")
        if bin_dir not in sys.path:
            sys.path.insert(0, bin_dir)
        import cloud_floor

        class _FakeRefusal(Exception):
            pass

        with mock.patch.object(cloud_floor, "D", {"Refusal": _FakeRefusal}, create=True):
            a_none = types.SimpleNamespace(objective_check_cmd=None, objective_check_files=None, objective_check_timeout=300, objective_check_red_evidence=None)
            self.assertEqual(cloud_floor._prepare_launch_objective_check(a_none, coding_wid), (None, ""))

            for bad_red in (None, "", "tbd", "placeholder", "N/A", "<ref>", "ok"):
                a_bad = types.SimpleNamespace(objective_check_cmd="pytest -q", objective_check_files=None, objective_check_timeout=300, objective_check_red_evidence=bad_red)
                with self.assertRaises(_FakeRefusal):
                    cloud_floor._prepare_launch_objective_check(a_bad, coding_wid)

            # bash -n pre-send syntax check rejects malformed shell commands with the error line
            a_syntax = types.SimpleNamespace(
                objective_check_cmd="if then fi ((",
                objective_check_files=None,
                objective_check_timeout=300,
                objective_check_red_evidence="acr:ch999-red-before-coding",
            )
            with self.assertRaises(_FakeRefusal) as ctx_syn:
                cloud_floor._prepare_launch_objective_check(a_syntax, coding_wid)
            self.assertIn("bash -n", str(ctx_syn.exception))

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
                c_spec, r_ev = cloud_floor._prepare_launch_objective_check(a_ok, coding_wid)
                self.assertEqual(c_spec["schema"], "workspec.objective_check.v1")
                self.assertEqual(c_spec["timeout_seconds"], 180)
                self.assertEqual(r_ev, "acr:ch999-red-before-coding")
            finally:
                Path(tf_path).unlink(missing_ok=True)

    def test_launch_path_refuses_unconfirmed_check_and_uses_exec_caller_id(self) -> None:
        """Test through bin/cloud_floor._launch_floor_exec_http (not only helper):
        1) CW_FLOOR_EXEC_CALLER_ID controls domain_key -> coding_work_id in workspec.objective_check.v1;
        2) Silent Floor (timeout), Floor refusal, or wrong-digest confirm blob raises CloudError with 0 coding jobs sent."""
        import sys
        import tempfile
        import types
        from unittest import mock

        bin_dir = str(Path(__file__).resolve().parents[2] / "bin")
        if bin_dir not in sys.path:
            sys.path.insert(0, bin_dir)
        import cloud_floor
        from fleetkit.exec_client import codec
        from fleetkit.exec_client.queue_transport import ExecQueueBlobTransport

        class _FakeRefusal(Exception):
            pass

        class _FakeCloudError(Exception):
            pass

        class _FakeLaunchError(Exception):
            pass

        for case_name, blob_resps, expected_err in (
            ("timeout", [(404, b"")], "objective_check_confirm_timeout"),
            (
                "refusal",
                [(200, json.dumps({
                    "schema": "workspec.objective_check.confirm.v1",
                    "decision": "reject",
                    "error_code": "unauthorized_origin",
                    "coding_work_id": "PLACEHOLDER",
                    "spec_sha256": "PLACEHOLDER",
                }).encode("utf-8"))],
                "unauthorized_origin",
            ),
            (
                "wrong_digest",
                [(200, json.dumps({
                    "schema": "workspec.objective_check.confirm.v1",
                    "decision": "admit",
                    "coding_work_id": "PLACEHOLDER",
                    "spec_sha256": "0" * 64,
                    "state": "registered",
                }).encode("utf-8"))],
                "objective_check_digest_mismatch",
            ),
        ):
            with self.subTest(case=case_name), tempfile.TemporaryDirectory() as td:
                tr = ExecQueueBlobTransport(
                    queue_url="https://acct.queue.core.windows.net/cmd-q",
                    blob_url="https://acct.blob.core.windows.net/floor-b",
                    azure_token_provider=lambda: "tok-test",
                    sleep_fn=lambda _s: None,
                )
                seen_checks = []
                coding_submissions = []
                now_t = {"v": 100.0}

                def _fake_once(method, url, headers=None, body=None):
                    return 201, b""

                orig_submit_chk = tr.submit_objective_check

                def _wrapped_submit_chk(chk_spec):
                    seen_checks.append(chk_spec)
                    resolved_resps = []
                    for st, raw in blob_resps:
                        if raw:
                            obj = json.loads(raw.decode("utf-8"))
                            if obj.get("coding_work_id") == "PLACEHOLDER":
                                obj["coding_work_id"] = chk_spec["coding_work_id"]
                            if obj.get("spec_sha256") == "PLACEHOLDER":
                                obj["spec_sha256"] = chk_spec["spec_sha256"]
                            raw = json.dumps(obj).encode("utf-8")
                        resolved_resps.append((st, raw))
                    idx = {"n": 0}

                    def _fake_idem(method, url, headers=None, max_response_bytes=65536):
                        i = min(idx["n"], len(resolved_resps) - 1)
                        idx["n"] += 1
                        now_t["v"] += 15.0
                        return resolved_resps[i]

                    with mock.patch.object(tr, "_http_once", side_effect=_fake_once), \
                         mock.patch.object(tr, "_http_idempotent", side_effect=_fake_idem):
                        return orig_submit_chk(chk_spec, confirm_timeout_s=20.0, poll_interval_s=1.0, clock=lambda: now_t["v"])

                args = types.SimpleNamespace(
                    name=f"w-{case_name}",
                    role="coder",
                    agent=None,
                    preview=False,
                    hard=None,
                    idle=None,
                    issue=648,
                    reports_to="cos",
                    objective_check_cmd="pytest -q tests/smoke.py",
                    objective_check_files=None,
                    objective_check_timeout=120,
                    objective_check_red_evidence="acr:ch999-red-before-coding",
                    mandate_id=None,
                    mandate_version=None,
                    mandate_repo=None,
                )
                env_map = {
                    "CW_FLOOR_EXEC_QUEUE": "1",
                    "CW_FLOOR_EXEC_OWNER": "acme-owner",
                    "CW_FLOOR_EXEC_CALLER_ID": "caller-stg-queue",
                    "CW_FLOOR_EXEC_SUPERVISOR_ID": "sup-laptop-main",
                    "CW_FLOOR_ENVIRONMENT": "staging",
                }
                fake_d = {
                    "Refusal": _FakeRefusal,
                    "CloudError": _FakeCloudError,
                    "H": {"LaunchError": _FakeLaunchError},
                }

                with mock.patch.object(cloud_floor, "D", fake_d, create=True), \
                     mock.patch.object(cloud_floor, "env_of", return_value=env_map), \
                     mock.patch.object(cloud_floor, "_exec_supervisor_identity", return_value=("acme-owner", "sup-laptop-main")), \
                     mock.patch.object(cloud_floor, "_verify_exec_kernel", return_value=None), \
                     mock.patch("fleetkit.exec_client.floor_adapter.build_exec_transport", return_value=tr), \
                     mock.patch.object(tr, "submit_objective_check", side_effect=_wrapped_submit_chk), \
                     mock.patch.object(tr, "submit_admission", side_effect=lambda s: coding_submissions.append(s)):
                    with self.assertRaises(_FakeCloudError) as ctx:
                        cloud_floor._launch_floor_exec_http(
                            args,
                            engine="floor",
                            state=td,
                            config={},
                            now=lambda: 1798478000,
                            repo="acme-org/widget-service",
                            branch="widget-land-test",
                            base="widget-land-test",
                            who="kit-exec-wiring",
                            session_id="ses_test_1234",
                            existing=None,
                            brief="Add one line to README.md",
                            pclass="standard",
                            exec_mode="queue",
                        )
                self.assertIn(expected_err, str(ctx.exception))
                self.assertEqual(len(coding_submissions), 0, "0 coding jobs must be sent on unconfirmed check")
                self.assertEqual(len(seen_checks), 1)
                expected_ik = cloud_floor.launch_key("kit-exec-wiring", "ses_test_1234")
                expected_dk = (
                    f"direct:{len('acme-owner')}:acme-owner:"
                    f"{len('caller-stg-queue')}:caller-stg-queue:{len(expected_ik)}:{expected_ik}"
                )
                self.assertEqual(seen_checks[0]["coding_work_id"], codec.compute_work_id(expected_dk))
                self.assertEqual(seen_checks[0]["supervisor_id"], "sup-laptop-main")

        # Condition 3: supervisor_id is part of spec_sha256; omitted digest unchanged; tamper rejected
        wid_t = "wrk_" + "b" * 24
        s_no = build_objective_check_spec(wid_t, "echo ok", timeout_seconds=60)
        s_sup = build_objective_check_spec(wid_t, "echo ok", timeout_seconds=60, supervisor_id="sup-laptop-main")
        self.assertNotIn("supervisor_id", s_no)
        self.assertEqual(s_sup["supervisor_id"], "sup-laptop-main")
        self.assertNotEqual(s_no["spec_sha256"], s_sup["spec_sha256"])
        tampered = dict(s_sup, supervisor_id="sup-other")
        with self.assertRaises(CodecError) as ctx_t:
            validate_objective_check_spec(tampered)
        self.assertEqual(ctx_t.exception.code, "invalid_spec_digest")

    def test_child_receipt_parent_work_id_resolves_coding_record_and_digest(self) -> None:
        """Bug B end-to-end check on FleetKit side: a Floor objective-check child receipt
        (`origin="direct"`, `parent_work_id=coding_work_id`, `error_code="objective_failed"`)
        passes real `validate_result_receipt`, resolves the coding job's launch record via
        `parent_work_id`, and surfaces the coding job ID and `check_sha256`."""
        import hashlib
        from fleetkit.exec_client import codec, lifecycle

        coding_wid = "wrk_" + "9" * 24
        child_wid = "wrk_" + "a" * 24
        chk_sha = hashlib.sha256(b"objective-check-spec").hexdigest()
        seq = 56
        rcpt = {
            "schema": "workspec.result.v1",
            "result_id": codec.compute_result_id(child_wid, seq, "failed", ""),
            "work_id": child_wid,
            "operation_id": f"op_{coding_wid}:objcheck:a1",
            "idempotency_key": f"{coding_wid}:objcheck:a1",
            "origin": "direct",
            "owner": "acme-owner",
            "parent_work_id": coding_wid,
            "supervisor_id": "sup-laptop-main",
            "supervisor_generation": 1,
            "seq": seq,
            "terminal_state": "failed",
            "consumed": False,
            "client_label": "objective_check.v1",
            "resolved_rev": "e" * 40,
            "proof": {
                "requirement": "verify_verdict",
                "satisfied": False,
                "evidence_sha256": "",
                "landed_sha": "",
            },
            "artifacts": [],
            "error_code": "objective_failed",
            "summary": "objective check objective_failed (exit 1).",
        }
        codec.validate_result_receipt(rcpt)
        rec = {
            "name": "widget-missed-check",
            "work_id": coding_wid,
            "exec_objective_check_sha256": chk_sha,
            "reports_to": "cos",
            "issue": "648",
            "repo": "acme-org/widget-service",
        }
        self.assertEqual(lifecycle.classify_objective_check_outcome(rcpt, rec), "missed")
        wake = lifecycle.format_exec_result_wake(rcpt, rec)
        self.assertIn(coding_wid, wake)
        self.assertIn(chk_sha, wake)
        self.assertIn("missed", wake)

        # Case 3 notice: terminal_state='cancelled', error_code='objective_check_not_needed'
        # must pass validate_result_receipt, classify as 'not_needed', and say
        # "not checked, the coding job did not land" (never "cancelled" in the header).
        n_wid = f"{coding_wid}:objective_check"
        n_rcpt = {
            "schema": "workspec.result.v1",
            "result_id": codec.compute_result_id(n_wid, 66, "cancelled", ""),
            "work_id": n_wid,
            "operation_id": f"oc_end_{coding_wid}_not_needed",
            "idempotency_key": f"oc_end_{coding_wid}_not_needed",
            "origin": "delegated",
            "owner": "acme-owner",
            "parent_work_id": coding_wid,
            "supervisor_id": "sup-laptop-main",
            "supervisor_generation": 1,
            "seq": 66,
            "terminal_state": "cancelled",
            "consumed": False,
            "client_label": f"objective-check:{coding_wid}",
            "resolved_rev": "",
            "proof": {"requirement": "verify_verdict", "satisfied": False, "evidence_sha256": "", "landed_sha": ""},
            "artifacts": [],
            "error_code": "objective_check_not_needed",
            "summary": "objective not checked: the coding job did not land",
        }
        codec.validate_result_receipt(n_rcpt)
        self.assertEqual(lifecycle.classify_objective_check_outcome(n_rcpt, rec), "not_needed")
        n_wake = lifecycle.format_exec_result_wake(n_rcpt, rec)
        self.assertIn("not checked, the coding job did not land", n_wake)
        self.assertNotIn("cancelled", n_wake.splitlines()[0].lower())
        self.assertIn(coding_wid, n_wake)
        self.assertIn(chk_sha, n_wake)

    def test_shared_lean_answer_vectors_validate_and_classify(self) -> None:
        """Read the exact Lean-exported objective-check answer vectors
        through FleetKit's real `validate_result_receipt` and `classify_objective_check_outcome`."""
        from fleetkit.exec_client import codec, lifecycle

        vec_path = Path(__file__).resolve().parent / "fixtures" / "objective-check-answer-vectors.json"
        vectors = json.loads(vec_path.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(vectors), 7)
        expected_outcomes = {
            "met": "met",
            "open_failed": "missed",
            "open_could_not_run": "could_not_run",
            "open_unauthorized_same_owner": "could_not_run",
            "open_unclear": "could_not_run",
            "closed_not_needed": "not_needed",
            "expired_orphan": "could_not_run",
        }
        expected_headers = {
            "met": "Floor worker wrk_vec_01:objective_check finished (done, result_id=res_c251b6860f76ee2b351f3d83); landed, objective met (for wrk_vec_01); check_sha256=unknown (local launch record missing); commit=aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            "open_failed": "Floor worker wrk_vec_02:objective_check finished (failed, result_id=res_86471a6208bb09116c026a4e); landed, objective missed (objective check did not pass; issue stays open; for wrk_vec_02); commit not named in the answer; check_sha256=unknown (local launch record missing); error=objective_failed",
            "open_could_not_run": "Floor worker wrk_vec_03:objective_check finished (failed, result_id=res_2665f524b35d33ce25ce9437); objective open, check could not run (for wrk_vec_03); check_sha256=unknown (local launch record missing); error=objective_check_could_not_run",
            "open_unauthorized_same_owner": "Floor worker wrk_vec_04:objective_check finished (failed, result_id=res_a87df33f755c651aadc05185); objective open, check could not run (for wrk_vec_04); check_sha256=unknown (local launch record missing); error=unauthorized_origin",
            "open_unclear": "Floor worker wrk_vec_05:objective_check finished (failed, result_id=res_ba6a287f4e631c7611fec26f); objective open, check could not run (for wrk_vec_05); check_sha256=unknown (local launch record missing); error=coding_outcome_unclear",
            "closed_not_needed": "Floor worker wrk_vec_06:objective_check objective check not needed (result_id=res_4d97825cf7e534fe6117d693); not checked, the coding job did not land (for wrk_vec_06); error=objective_check_not_needed",
            "expired_orphan": "Floor worker wrk_vec_07:objective_check finished (failed, result_id=res_660b5aa811a61ca23efb15f9); objective open, check could not run (for wrk_vec_07); check_sha256=unknown (local launch record missing); error=objective_check_expired",
        }
        for vec in vectors:
            rcpt = vec["receipt"]
            codec.validate_result_receipt(rcpt)
            kind = vec["kind"]
            self.assertEqual(
                lifecycle.classify_objective_check_outcome(rcpt),
                expected_outcomes[kind],
                f"mismatch for vector kind={kind}",
            )
            header = lifecycle.format_exec_result_wake(rcpt).splitlines()[0]
            self.assertEqual(header, expected_headers[kind], f"header mismatch for kind={kind}")

        # Plain verify-only (passed and failed): exact unchanged header lines, no "landed" or "objective" text
        p_wid = "wrk_" + "5" * 24
        r_plain_done = {
            "schema": "workspec.result.v1",
            "work_id": p_wid,
            "parent_work_id": "",
            "result_id": codec.compute_result_id(p_wid, 1, "done", ""),
            "terminal_state": "done",
            "resolved_rev": "e" * 40,
            "proof": {"requirement": "verify_verdict", "satisfied": True, "evidence_sha256": "", "landed_sha": ""},
            "error_code": "",
            "summary": "verify output",
            "artifacts": [],
        }
        self.assertEqual(
            lifecycle.format_exec_result_wake(r_plain_done).splitlines()[0],
            f"Floor worker {p_wid} finished (done, result_id={r_plain_done['result_id']}); commit={'e' * 40}",
        )
        r_plain_fail = {
            "schema": "workspec.result.v1",
            "work_id": p_wid,
            "parent_work_id": "",
            "result_id": codec.compute_result_id(p_wid, 1, "failed", ""),
            "terminal_state": "failed",
            "resolved_rev": "e" * 40,
            "proof": {"requirement": "verify_verdict", "satisfied": False, "evidence_sha256": "", "landed_sha": ""},
            "error_code": "check_failed",
            "summary": "verify output",
            "artifacts": [],
        }
        self.assertEqual(
            lifecycle.format_exec_result_wake(r_plain_fail).splitlines()[0],
            f"Floor worker {p_wid} finished (failed, result_id={r_plain_fail['result_id']}); objective check could not run; issue stays open; commit={'e' * 40}; error=check_failed",
        )

    def test_bash_n_timeout_refuses_cleanly(self) -> None:
        """Point 4: subprocess.TimeoutExpired during bash -n must refuse cleanly (nothing sent)."""
        import subprocess
        import sys
        import types
        from unittest import mock

        bin_dir = str(Path(__file__).resolve().parents[2] / "bin")
        if bin_dir not in sys.path:
            sys.path.insert(0, bin_dir)
        import cloud_floor

        class _FakeRefusal(Exception):
            pass

        with mock.patch.object(cloud_floor, "D", {"Refusal": _FakeRefusal}, create=True), \
             mock.patch.object(cloud_floor.subprocess, "run", side_effect=subprocess.TimeoutExpired(["bash", "-n"], 5)):
            a = types.SimpleNamespace(
                objective_check_cmd="echo ok",
                objective_check_files=None,
                objective_check_timeout=60,
                objective_check_red_evidence="acr:ch999-red",
            )
            with self.assertRaises(_FakeRefusal) as ctx:
                cloud_floor._prepare_launch_objective_check(a, "wrk_" + "a" * 24)
            self.assertIn("bash -n", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
