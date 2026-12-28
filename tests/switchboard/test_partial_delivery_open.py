"""Tests for `workspec.result.artifact.v1` partial delivery (`error_code == 'partial_delivery_open'`,
`spire-project#643` / `spire-floor#294`)."""

from __future__ import annotations

import hashlib
import json
import unittest

from fleetkit.exec_client.codec import CodecError, validate_artifact_result_receipt
from fleetkit.exec_client.lifecycle import format_exec_result_wake


def _make_partial_receipt(*, error_code: str = "partial_delivery_open", satisfied: bool = False, artifacts=None, cand_sha=None) -> dict:
    wid = "wrk_0123456789abcdef01234567"
    art_sha = hashlib.sha256(b"clean subset content\n").hexdigest()
    if artifacts is None:
        artifacts = [{
            "name": "clean-part.md",
            "sha256": art_sha,
            "bytes": 21,
            "blob_ref": f"{wid}/{art_sha}-clean-part.md",
        }]
    if cand_sha is None:
        norm = sorted([[a["name"], a["sha256"]] for a in artifacts])
        cand_sha = hashlib.sha256(json.dumps(norm, separators=(",", ":"), ensure_ascii=True).encode("utf-8")).hexdigest()
    return {
        "schema": "workspec.result.artifact.v1",
        "result_id": "res_partial01",
        "work_id": wid,
        "operation_id": "op_partial01",
        "idempotency_key": "idem_partial01",
        "parent_work_id": "",
        "client_label": "w-workroom",
        "origin": "direct",
        "owner": "owner-a",
        "supervisor_id": "sup-a",
        "supervisor_generation": 1,
        "seq": 1,
        "terminal_state": "delivered",
        "consumed": True,
        "summary": "partly delivered, open: clean-part.md verified; contrib-2 failed; requester holds open obligation",
        "error_code": error_code,
        "proof": {
            "requirement": "artifact_verified",
            "satisfied": satisfied,
            "candidate_sha256": cand_sha,
            "sources_sha256": "b" * 64,
            "round_num": 1,
        },
        "artifacts": artifacts,
        "optional_outcomes": [],
    }


class TestPartialDeliveryOpen(unittest.TestCase):
    def test_partial_delivery_open_accepted_and_never_renders_plain_delivered(self) -> None:
        rcpt = _make_partial_receipt()
        validated = validate_artifact_result_receipt(rcpt)
        self.assertEqual(validated["error_code"], "partial_delivery_open")
        self.assertFalse(validated["proof"]["satisfied"])

        wake = format_exec_result_wake(validated, {"worker": "w-workroom"})
        self.assertIn("partly delivered, open", wake)
        self.assertIn("objective stays open", wake)
        self.assertNotIn("(delivered,", wake)
        self.assertNotIn("delivered, verified artifact", wake)

    def test_unsatisfied_delivered_without_partial_error_code_still_refused(self) -> None:
        rcpt = _make_partial_receipt(error_code="", satisfied=False)
        with self.assertRaises(CodecError) as ctx:
            validate_artifact_result_receipt(rcpt)
        self.assertEqual(ctx.exception.code, "proof_missing_or_invalid")

    def test_partial_delivery_open_with_tampered_digest_or_empty_artifacts_refused(self) -> None:
        bad_sha = _make_partial_receipt(cand_sha="0" * 64)
        with self.assertRaises(CodecError) as ctx:
            validate_artifact_result_receipt(bad_sha)
        self.assertEqual(ctx.exception.code, "proof_missing_or_invalid")

        empty_arts = _make_partial_receipt(artifacts=[], cand_sha="a" * 64)
        with self.assertRaises(CodecError) as ctx2:
            validate_artifact_result_receipt(empty_arts)
        self.assertEqual(ctx2.exception.code, "proof_missing_or_invalid")


if __name__ == "__main__":
    unittest.main()
