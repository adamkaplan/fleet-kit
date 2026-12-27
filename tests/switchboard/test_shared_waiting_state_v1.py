"""Tests for shared waiting state (`workspec.wait.v1` / `workspec.wait_answer.v1`),
compiled Lean `exec.wait_governance_step`, and non-terminal waiting notices (`spire-project#514`)."""

from __future__ import annotations

import json
from pathlib import Path
import unittest

from fleetkit.exec_client.codec import (
    WAIT_ANSWER_SCHEMA,
    WAIT_SCHEMA,
    CodecError,
    build_wait_answer,
    build_wait_event,
    compute_result_id,
    compute_wait_id,
    validate_wait_answer,
    validate_wait_event,
)
from fleetkit.exec_client.kernel import decide_wait_governance
from fleetkit.exec_client.lifecycle import format_exec_result_wake, format_wait_notice

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "workspec_wait_v1_vectors.json"


class TestSharedWaitingStateV1(unittest.TestCase):
    def test_frozen_shared_vectors_v2_schema_and_protocol(self) -> None:
        doc = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.assertEqual(doc["schema"], "workspec.wait.v1.vectors")
        self.assertEqual(doc["version"], 2)

        for vec in doc["positive"]:
            with self.subTest(positive=vec["name"]):
                payload = vec["payload"]
                if payload["schema"] == WAIT_SCHEMA:
                    out = validate_wait_event(payload)
                    self.assertEqual(out["wait_id"], compute_wait_id(payload["work_id"], payload["cause"], payload["occurrence"]))
                else:
                    self.assertEqual(payload["schema"], WAIT_ANSWER_SCHEMA)
                    out = validate_wait_answer(payload)
                    self.assertEqual(out["msg_sha256"], payload["msg_sha256"])

        for vec in doc["negative_schema"]:
            with self.subTest(negative_schema=vec["name"]):
                fn = validate_wait_event if vec["schema_target"] == WAIT_SCHEMA else validate_wait_answer
                with self.assertRaises(CodecError) as ctx:
                    fn(vec["payload"])
                self.assertEqual(ctx.exception.code, vec["expected_error"])

        # Protocol-level refusals verified via compiled Lean `exec.wait_governance_step`
        for vec in doc["negative_protocol"]:
            with self.subTest(negative_protocol=vec["name"]):
                w = validate_wait_event(vec["wait"])
                a = validate_wait_answer(vec["answer"])
                dec = decide_wait_governance(
                    {
                        "event": "submit_answer",
                        "cause": w["cause"],
                        "status": w["status"],
                        "epoch": w["epoch"],
                        "answer_epoch": a["epoch"],
                        "wake_at": w["wake_at"],
                        "candidate_expires_at": w["candidate_expires_at"],
                        "resumptions_used": w["resumptions_used"],
                        "max_resumptions": w["max_resumptions"],
                        "disposition": a["disposition"],
                        "carrier": a["carrier"],
                        "simulated": a["simulated"],
                        "is_production": vec.get("environment") == "production",
                        "option_in_allowed": True,
                    }
                )
                self.assertFalse(dec["accepted"])
                self.assertEqual(dec["error_code"], vec["expected_error"])

    def test_compiled_lean_governance_rules(self) -> None:
        # 1) open_auto for trunk_contention while resumptions_used < max_resumptions (no question asked)
        d_auto = decide_wait_governance(
            {
                "event": "open_wait",
                "cause": "trunk_contention",
                "status": "open_auto",
                "epoch": 1,
                "wake_at": 1798383600,
                "candidate_expires_at": 1798980000,
                "resumptions_used": 0,
                "max_resumptions": 3,
                "requester_alive": True,
            }
        )
        self.assertTrue(d_auto["accepted"])
        self.assertEqual(d_auto["next_status"], "open_auto")
        self.assertEqual(d_auto["recipient"], "requester")
        self.assertTrue(d_auto["emit_notice"])
        self.assertFalse(d_auto["forward_to_floor"])

        # 2) Exhausted resumptions (3/3) promotes to owner and requires complete promotion packet
        d_exh_inc = decide_wait_governance(
            {
                "event": "open_wait",
                "cause": "trunk_contention",
                "status": "open_promoted",
                "epoch": 1,
                "wake_at": 1798383600,
                "candidate_expires_at": 1798980000,
                "resumptions_used": 3,
                "max_resumptions": 3,
                "has_question": True,
                "has_options": True,
                "has_evidence": False,
                "has_recommendation": True,
            }
        )
        self.assertFalse(d_exh_inc["accepted"])
        self.assertEqual(d_exh_inc["error_code"], "incomplete_promotion_packet")

        d_exh = decide_wait_governance(
            {
                "event": "open_wait",
                "cause": "trunk_contention",
                "status": "open_promoted",
                "epoch": 1,
                "wake_at": 1798383600,
                "candidate_expires_at": 1798980000,
                "resumptions_used": 3,
                "max_resumptions": 3,
                "has_question": True,
                "has_options": True,
                "has_evidence": True,
                "has_recommendation": True,
            }
        )
        self.assertTrue(d_exh["accepted"])
        self.assertEqual(d_exh["next_status"], "open_promoted")
        self.assertEqual(d_exh["recipient"], "owner")

        # 3) Dead requester routes to successor if present, else principal_inbox (NEVER cos)
        d_succ = decide_wait_governance(
            {
                "event": "open_wait",
                "cause": "trunk_contention",
                "status": "open_auto",
                "epoch": 1,
                "wake_at": 100,
                "candidate_expires_at": 200,
                "resumptions_used": 0,
                "max_resumptions": 3,
                "requester_alive": False,
                "has_successor": True,
            }
        )
        self.assertEqual(d_succ["recipient"], "successor")

        d_prin = decide_wait_governance(
            {
                "event": "open_wait",
                "cause": "trunk_contention",
                "status": "open_auto",
                "epoch": 1,
                "wake_at": 100,
                "candidate_expires_at": 200,
                "resumptions_used": 0,
                "max_resumptions": 3,
                "requester_alive": False,
                "has_successor": False,
            }
        )
        self.assertEqual(d_prin["recipient"], "principal_inbox")

        # 4) clarify leaves epoch unchanged, does NOT settle, does NOT forward to Floor; subsequent retry at epoch 1 succeeds
        d_clar = decide_wait_governance(
            {
                "event": "submit_answer",
                "cause": "trunk_contention",
                "status": "open_promoted",
                "epoch": 1,
                "answer_epoch": 1,
                "resumptions_used": 0,
                "max_resumptions": 3,
                "disposition": "clarify",
                "carrier": "requester",
                "option_in_allowed": True,
            }
        )
        self.assertTrue(d_clar["accepted"])
        self.assertFalse(d_clar["settled"])
        self.assertFalse(d_clar["forward_to_floor"])
        self.assertEqual(d_clar["next_epoch"], 1)

        d_retry = decide_wait_governance(
            {
                "event": "submit_answer",
                "cause": "trunk_contention",
                "status": "open_promoted",
                "epoch": d_clar["next_epoch"],
                "answer_epoch": 1,
                "resumptions_used": 0,
                "max_resumptions": 3,
                "disposition": "retry",
                "carrier": "requester",
                "simulated": True,
                "is_production": False,
                "option_in_allowed": True,
            }
        )
        self.assertTrue(d_retry["accepted"])
        self.assertTrue(d_retry["settled"])
        self.assertTrue(d_retry["forward_to_floor"])

        # 5) Second answer after settled rejected (first-settling-wins)
        d_dup = decide_wait_governance(
            {
                "event": "submit_answer",
                "cause": "trunk_contention",
                "status": "settled",
                "epoch": 1,
                "answer_epoch": 1,
                "disposition": "cancel",
                "carrier": "person",
            }
        )
        self.assertFalse(d_dup["accepted"])
        self.assertEqual(d_dup["error_code"], "already_settled")

        # 6) cancel succeeds even with outdated candidate_sha
        d_can = decide_wait_governance(
            {
                "event": "submit_answer",
                "cause": "trunk_contention",
                "status": "open_promoted",
                "epoch": 1,
                "answer_epoch": 1,
                "disposition": "cancel",
                "carrier": "requester",
                "candidate_matches": False,
                "option_in_allowed": True,
            }
        )
        self.assertTrue(d_can["accepted"])
        self.assertTrue(d_can["settled"])
        self.assertEqual(d_can["next_status"], "cancelled")

        # 7) hold + accept refused in production without real person approval
        d_hold_prod = decide_wait_governance(
            {
                "event": "submit_answer",
                "cause": "hold",
                "status": "open_promoted",
                "epoch": 1,
                "answer_epoch": 1,
                "disposition": "accept",
                "carrier": "person",
                "candidate_matches": True,
                "target_branch_matches": True,
                "is_production": True,
                "real_person_approval": False,
                "simulated": False,
                "option_in_allowed": True,
            }
        )
        self.assertFalse(d_hold_prod["accepted"])
        self.assertEqual(d_hold_prod["error_code"], "protected_path_refused")

    def test_non_terminal_wait_notice_and_person_rejected_display(self) -> None:
        ev = build_wait_event(
            work_id="wrk_0123456789abcdef01234567",
            cause="trunk_contention",
            occurrence=1,
            epoch=1,
            status="open_auto",
            wake_at=1798383600,
            candidate_expires_at=1798980000,
            candidate_sha="a" * 40,
            target_branch="refs/heads/main",
            resumptions_used=0,
            max_resumptions=3,
            wake_reason="auto_retry",
            evidence={"error_code": "trunk_contention", "rounds_used": 1, "artifact_ref": ""},
        )
        notice = format_wait_notice(ev, "requester", worker="w-trunk")
        self.assertIn("waiting: trunk_contention, on requester, until 1798383600", notice)
        self.assertNotIn("finished", notice)
        self.assertNotIn("failed", notice)

        # reject receipt displays "declined by person" (NEVER "failed")
        wid = "wrk_0123456789abcdef01234567"
        rcpt = {
            "schema": "workspec.result.v1",
            "work_id": wid,
            "result_id": compute_result_id(wid, 1, "cancelled", "a" * 64),
            "terminal_state": "cancelled",
            "error_code": "person_rejected",
            "proof": {"requirement": "none", "satisfied": False, "evidence_sha256": "a" * 64, "landed_sha": ""},
            "summary": "Person declined the waiting operation",
            "artifacts": [],
        }
        wake = format_exec_result_wake(rcpt, {"worker": "w-rej"})
        self.assertIn("declined by person", wake)
        self.assertNotIn("(failed,", wake)

        # build_wait_answer round-trip for dated_not_now and edit closed payloads
        a_defer = build_wait_answer(
            work_id=wid,
            wait_id=ev["wait_id"],
            epoch=1,
            answer_id="ans_defer01",
            disposition="dated_not_now",
            carrier="requester",
            simulated=False,
            expected_candidate_sha="a" * 40,
            expected_target_branch="refs/heads/main",
            payload={"wake_at": 1798470000},
        )
        self.assertEqual(a_defer["payload"], {"wake_at": 1798470000})


if __name__ == "__main__":
    unittest.main()
