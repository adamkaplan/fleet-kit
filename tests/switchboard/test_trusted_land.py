"""Exact stored-identity controls for normalized trusted-Land verification and its inactive adapter."""
from __future__ import annotations

import ast
import copy
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

from fleetkit.exec_client.trusted_land import (
    CANDIDATE_IDENTITY_FIELDS,
    LAND_DESTINATION,
    MAX_NORMALIZED_LAND_INPUT_BYTES,
    LandReceiptPending,
    LandReceiptRefusal,
    TrustedLandRequest,
    call_trusted_land_receiver,
    derive_trusted_land_candidate_identity,
    normalize_trusted_land_request,
    verify_trusted_land_receipt,
)


class TestTrustedLandReceiptVerifier(unittest.TestCase):
    """Focused exact controls for normalized trusted-Land receipts, without transport IO."""

    def setUp(self):
        self.saved_result = {
            "work_id": "wrk_land_1",
            "result_id": "res_land_1",
            "repo": "acme-org/widget-service",
            "status": "done",
            "disposition": "accepted",
        }
        self.artifact = {
            "path": "candidate.bundle",
            "kind": "git_bundle",
            "sha256": "e" * 64,
            "bytes": 128,
            "base_sha": "a" * 40,
            "head_sha": "b" * 40,
        }
        self.candidate_tree_sha = "c" * 40
        self.identity = derive_trusted_land_candidate_identity(
            self.saved_result,
            self.artifact,
            self.candidate_tree_sha,
        )
        self.landed_sha = "d" * 40
        self.receipt = {
            "work_id": self.identity["work_id"],
            "result_id": self.identity["result_id"],
            "repo": self.identity["repo"],
            "base_sha": self.identity["base_sha"],
            "candidate_head_sha": self.identity["head_sha"],
            "candidate_tree_sha": self.identity["candidate_tree_sha"],
            "bundle_sha256": self.identity["bundle_sha256"],
            "bundle_bytes": self.identity["bundle_bytes"],
            "destination": LAND_DESTINATION,
            "state": "landed",
            "landed_sha": self.landed_sha,
            "landed_tree_sha": self.candidate_tree_sha,
            "land_checks_receipt": {
                "context": "land/checks",
                "state": "success",
                "sha": self.landed_sha,
                "tree_sha": self.candidate_tree_sha,
                "description": "verified exact tree=" + self.candidate_tree_sha[:12],
            },
            "land_council_receipt": {
                "context": "land/council",
                "state": "success",
                "sha": self.landed_sha,
                "tree_sha": self.candidate_tree_sha,
                "description": "arbitrary non-policy prose",
            },
        }

    def _assert_refusal(self, receipt, code, *, field="", identity=None):
        with self.assertRaises(LandReceiptRefusal) as caught:
            verify_trusted_land_receipt(identity or self.identity, receipt)
        self.assertEqual(code, caught.exception.code)
        self.assertFalse(caught.exception.retryable)
        self.assertNotEqual("", caught.exception.summary)
        if field:
            self.assertEqual(field, caught.exception.field)
        self.assertNotIn("candidate.bundle bytes", caught.exception.summary)
        return caught.exception

    def test_trusted_land_0_uses_only_saved_manifest_identity_and_never_fetches_body(self):
        fetch = mock.Mock(side_effect=AssertionError("artifact fetch must not run"))
        identity_before = copy.deepcopy(self.identity)
        result = verify_trusted_land_receipt(self.identity, self.receipt)

        fetch.assert_not_called()
        self.assertEqual("verified", result["state"])
        self.assertEqual(self.identity["head_sha"], result["candidate_head_sha"])
        self.assertNotEqual(self.identity["head_sha"], result["landed_sha"])
        self.assertEqual(self.candidate_tree_sha, result["landed_tree_sha"])
        self.assertEqual(identity_before, self.identity)
        self.assertTrue(set(self.identity) == {field for field, _receipt in CANDIDATE_IDENTITY_FIELDS})
        for forbidden in ("path", "raw", "body", "bundle", "url", "signed_url", "artifact_payload"):
            self.assertNotIn(forbidden, self.identity)

    def test_trusted_land_1_missing_pending_and_unknown_are_retryable_and_reusable(self):
        # A passing terminal control is anchored first for this request.
        self.assertEqual("verified", verify_trusted_land_receipt(self.identity, self.receipt)["state"])
        compact_pending = {
            receipt_field: self.identity[candidate_field]
            for candidate_field, receipt_field in CANDIDATE_IDENTITY_FIELDS
        }
        pending_receipts = (
            None,
            dict(compact_pending, state="pending"),
            dict(compact_pending, state="unknown"),
        )
        for receipt in pending_receipts:
            identity_before = copy.deepcopy(self.identity)
            receipt_before = copy.deepcopy(receipt)
            with self.assertRaises(LandReceiptPending) as caught:
                verify_trusted_land_receipt(self.identity, receipt)
            self.assertEqual("land_receipt_not_terminal", caught.exception.code)
            self.assertTrue(caught.exception.retryable)
            self.assertEqual(identity_before, self.identity)
            self.assertEqual(receipt_before, receipt)
            self.assertEqual("verified", verify_trusted_land_receipt(self.identity, self.receipt)["state"])

        foreign = dict(self.receipt, state="unknown", work_id="wrk_other_9")
        self._assert_refusal(foreign, "land_receipt_identity_mismatch", field="work_id")

    def test_trusted_land_2_exact_later_duplicate_is_byte_equal_and_does_not_mutate(self):
        identity_before = copy.deepcopy(self.identity)
        receipt_before = copy.deepcopy(self.receipt)
        first = verify_trusted_land_receipt(self.identity, self.receipt)
        second = verify_trusted_land_receipt(self.identity, self.receipt)
        first_bytes = json.dumps(first, sort_keys=True, separators=(",", ":")).encode("utf-8")
        second_bytes = json.dumps(second, sort_keys=True, separators=(",", ":")).encode("utf-8")
        self.assertEqual(first_bytes, second_bytes)
        self.assertEqual(identity_before, self.identity)
        self.assertEqual(receipt_before, self.receipt)
        self.assertNotIn(b"http", first_bytes.lower())
        self.assertNotIn(b"candidate.bundle", first_bytes)

    def test_trusted_land_3_every_production_identity_member_has_one_exact_mutant(self):
        control = verify_trusted_land_receipt(self.identity, self.receipt)
        self.assertEqual("verified", control["state"])
        for candidate_field, receipt_field in CANDIDATE_IDENTITY_FIELDS:
            mutant = copy.deepcopy(self.receipt)
            value = self.receipt[receipt_field]
            if candidate_field == "bundle_bytes":
                mutant[receipt_field] = value + 1
            elif candidate_field == "destination":
                mutant[receipt_field] = "refs/heads/not-main"
            elif candidate_field == "repo":
                mutant[receipt_field] = "acme-org/other-service"
            elif candidate_field in ("base_sha", "head_sha", "candidate_tree_sha"):
                mutant[receipt_field] = "f" * 40
            elif candidate_field == "bundle_sha256":
                mutant[receipt_field] = "f" * 64
            else:
                mutant[receipt_field] = str(value) + "_other"
            with self.subTest(candidate_field=candidate_field):
                code = (
                    "land_receipt_destination_mismatch"
                    if candidate_field == "destination"
                    else "land_receipt_identity_mismatch"
                )
                error = self._assert_refusal(mutant, code, field=candidate_field)
                self.assertIn(candidate_field, error.summary)

    def test_trusted_land_4_terminal_and_land_status_mutants_are_exact_refusals(self):
        self.assertEqual("verified", verify_trusted_land_receipt(self.identity, self.receipt)["state"])
        self._assert_refusal(dict(self.receipt, state="done"), "land_receipt_not_terminal", field="state")
        self._assert_refusal(dict(self.receipt, landed_sha="a" * 40), "land_receipt_status_mismatch", field="land/checks")
        self._assert_refusal(
            dict(self.receipt, landed_tree_sha="f" * 40),
            "land_receipt_tree_mismatch",
            field="landed_tree_sha",
        )

        for status_field, status_context in (
            ("land_checks_receipt", "land/checks"),
            ("land_council_receipt", "land/council"),
        ):
            for member, bad_value in (
                ("context", "land/foreign"),
                ("state", "failure"),
                ("sha", self.identity["head_sha"]),
                ("tree_sha", "8" * 40),
            ):
                mutant = copy.deepcopy(self.receipt)
                mutant[status_field][member] = bad_value
                with self.subTest(status=status_context, member=member):
                    self._assert_refusal(mutant, "land_receipt_status_mismatch", field=status_context)

            missing = copy.deepcopy(self.receipt)
            missing[status_field] = None
            self._assert_refusal(missing, "land_receipt_status_missing", field=status_context)
            duplicate = copy.deepcopy(self.receipt)
            duplicate[status_field] = [duplicate[status_field], copy.deepcopy(duplicate[status_field])]
            self._assert_refusal(duplicate, "land_receipt_status_duplicate", field=status_context)

        wrong_description = copy.deepcopy(self.receipt)
        wrong_description["land_checks_receipt"]["description"] = "verified tree=" + "0" * 12
        self._assert_refusal(wrong_description, "land_receipt_status_mismatch", field="land/checks")
        wrong_context = copy.deepcopy(self.receipt)
        wrong_context["land_council_receipt"] = copy.deepcopy(self.receipt["land_checks_receipt"])
        self._assert_refusal(wrong_context, "land_receipt_status_mismatch", field="land/council")

        council_prose = copy.deepcopy(self.receipt)
        council_prose["land_council_receipt"]["description"] = "independent arbitrary prose"
        self.assertEqual("verified", verify_trusted_land_receipt(self.identity, council_prose)["state"])

    def test_trusted_land_5_exact_trees_are_required_but_candidate_sha_may_differ(self):
        valid = verify_trusted_land_receipt(self.identity, self.receipt)
        self.assertNotEqual(valid["candidate_head_sha"], valid["landed_sha"])
        self.assertEqual(valid["candidate_tree_sha"], valid["landed_tree_sha"])

        receipt = copy.deepcopy(self.receipt)
        receipt["landed_sha"] = self.identity["head_sha"]
        receipt["landed_tree_sha"] = "e" * 40
        receipt["land_checks_receipt"]["sha"] = receipt["landed_sha"]
        receipt["land_checks_receipt"]["tree_sha"] = receipt["landed_tree_sha"]
        receipt["land_checks_receipt"]["description"] = "tree=" + receipt["landed_tree_sha"][:12]
        receipt["land_council_receipt"]["sha"] = receipt["landed_sha"]
        receipt["land_council_receipt"]["tree_sha"] = receipt["landed_tree_sha"]
        self._assert_refusal(receipt, "land_receipt_tree_mismatch", field="landed_tree_sha")

    def test_trusted_land_6_closed_keys_and_bounded_inputs_refuse_before_comparison(self):
        self.assertEqual("verified", verify_trusted_land_receipt(self.identity, self.receipt)["state"])
        candidate_extra = dict(self.identity, unexpected="x")
        with self.assertRaises(LandReceiptRefusal) as candidate_error:
            verify_trusted_land_receipt(candidate_extra, dict(self.receipt, work_id="wrk_other"))
        self.assertEqual("land_receipt_input_invalid", candidate_error.exception.code)

        receipt_extra = dict(self.receipt, unexpected="x")
        with self.assertRaises(LandReceiptRefusal) as receipt_error:
            verify_trusted_land_receipt(self.identity, receipt_extra)
        self.assertEqual("land_receipt_input_invalid", receipt_error.exception.code)

        oversized = copy.deepcopy(self.receipt)
        oversized["land_checks_receipt"]["description"] = "x" * (MAX_NORMALIZED_LAND_INPUT_BYTES + 1)
        with self.assertRaises(LandReceiptRefusal) as size_error:
            verify_trusted_land_receipt(self.identity, oversized)
        self.assertEqual("land_receipt_input_too_large", size_error.exception.code)
        self.assertLessEqual(len(size_error.exception.summary.encode("utf-8")), 256)

    def test_trusted_land_7_each_escape_is_a_typed_pending_or_refusal(self):
        malformed = (
            ([], self.receipt),
            (self.identity, []),
            (dict(self.identity, bundle_bytes=True), self.receipt),
            (self.identity, dict(self.receipt, landed_sha=None)),
        )
        for candidate, receipt in malformed:
            with self.subTest(candidate_type=type(candidate).__name__, receipt_type=type(receipt).__name__):
                with self.assertRaises((LandReceiptPending, LandReceiptRefusal)) as caught:
                    verify_trusted_land_receipt(candidate, receipt)
                self.assertNotIn("verified", caught.exception.summary.lower())


class TestTrustedLandAdapter(unittest.TestCase):
    """Exact fixture controls for the inactive injected trusted-Land adapter."""

    def setUp(self):
        self.manifest = {
            "path": "candidate.bundle",
            "kind": "git_bundle",
            "sha256": "e" * 64,
            "bytes": 128,
            "base_sha": "a" * 40,
            "head_sha": "b" * 40,
        }
        self.saved_result = {
            "work_id": "wrk_land_adapter",
            "result_id": "res_land_adapter",
            "repo": "acme-org/widget-service",
            "disposition": "accepted",
            "status": "done",
            "exec_role": "coder",
            "proof_requirement": "landed_commit",
            "proof_satisfied": True,
            "artifact_manifest": [dict(self.manifest)],
            "artifact_manifest_truncated": False,
        }
        self.grant = {
            "repo": "acme-org/widget-service",
            "destination": LAND_DESTINATION,
            "effect_class": "land_gated",
            "repo_access": "write",
            "landing_policy": "main_gated",
            "proof_requirement": "landed_commit",
        }
        self.adapter_input = {
            "saved_result": self.saved_result,
            "verified_artifact_manifest": self.manifest,
            "original_grant": self.grant,
            "candidate_tree_sha": "c" * 40,
            "expected_repo": self.saved_result["repo"],
            "destination": LAND_DESTINATION,
        }
        self.request = normalize_trusted_land_request(self.adapter_input)

    def _reply(self, request):
        request_dict = request.as_dict()
        landed_sha = "d" * 40
        return dict(
            request_dict,
            state="landed",
            landed_sha=landed_sha,
            landed_tree_sha=request.tree_sha,
            checks_receipt={
                "context": "land/checks",
                "state": "success",
                "sha": landed_sha,
                "tree_sha": request.tree_sha,
                "description": "verified exact tree=" + request.tree_sha[:12],
            },
            council_receipt={
                "context": "land/council",
                "state": "success",
                "sha": landed_sha,
                "tree_sha": request.tree_sha,
            },
        )

    def test_trusted_land_adapter_0_eligible_original_main_grant_calls_once_with_closed_request(self):
        receiver = mock.Mock(side_effect=self._reply)
        verified = call_trusted_land_receiver(self.adapter_input, receiver)

        self.assertIsInstance(receiver.call_args.args[0], TrustedLandRequest)
        self.assertEqual(receiver.call_args.args[0], self.request)
        receiver.assert_called_once_with(self.request)
        self.assertEqual(
            frozenset(self.request.as_dict()),
            frozenset({
                "work_id", "result_id", "repo", "base_sha", "head_sha", "tree_sha",
                "bundle_sha256", "bytes", "idempotency_key",
            }),
        )
        self.assertIsInstance(self.request.bytes, int)
        self.assertNotIn("candidate.bundle", json.dumps(self.request.as_dict()))
        self.assertEqual("verified", verified["state"])
        self.assertEqual(self.request.idempotency_key, verified["idempotency_key"])

    def test_trusted_land_adapter_1_bundle_coder_workspace_write_and_turn_evidence_call_zero(self):
        receiver = mock.Mock(side_effect=AssertionError("ineligible source reached receiver"))
        mutants = []
        turn = copy.deepcopy(self.adapter_input)
        turn["saved_result"]["exec_role"] = "bundle-coder"
        turn["saved_result"]["proof_requirement"] = "turn_evidence"
        turn["saved_result"]["proof_satisfied"] = True
        turn["original_grant"] = dict(self.grant, effect_class="workspace_write", landing_policy="none", proof_requirement="turn_evidence")
        mutants.append(turn)
        workspace = copy.deepcopy(self.adapter_input)
        workspace["original_grant"]["effect_class"] = "workspace_write"
        mutants.append(workspace)
        for mutant in mutants:
            with self.subTest(mutant=mutant["original_grant"]["effect_class"]):
                with self.assertRaises(LandReceiptRefusal):
                    call_trusted_land_receiver(mutant, receiver)
        receiver.assert_not_called()

    def test_trusted_land_adapter_2_every_source_guard_mutant_calls_zero(self):
        receiver = mock.Mock(side_effect=AssertionError("invalid source reached receiver"))
        mutants = []
        for field in ("repo", "destination"):
            item = copy.deepcopy(self.adapter_input)
            item["original_grant"][field] = "acme-org/other-service" if field == "repo" else "refs/heads/staging"
            mutants.append(("grant_" + field, item))
        for field, bad in (
            ("base_sha", "f" * 40),
            ("head_sha", "f" * 40),
            ("sha256", "f" * 64),
            ("bytes", 129),
        ):
            item = copy.deepcopy(self.adapter_input)
            item["verified_artifact_manifest"][field] = bad
            mutants.append(("manifest_" + field, item))
        item = copy.deepcopy(self.adapter_input)
        item["candidate_tree_sha"] = ""
        mutants.append(("missing_tree", item))
        item = copy.deepcopy(self.adapter_input)
        del item["original_grant"]["landing_policy"]
        mutants.append(("missing_grant", item))
        for name, mutant in mutants:
            with self.subTest(name=name):
                with self.assertRaises(LandReceiptRefusal):
                    call_trusted_land_receiver(mutant, receiver)
        receiver.assert_not_called()

    def test_trusted_land_adapter_3_every_reply_identity_mutant_reaches_only_verifier(self):
        self.assertEqual("verified", call_trusted_land_receiver(self.adapter_input, self._reply)["state"])
        for field in self.request.as_dict():
            calls = []

            def receiver(request, field=field):
                reply = self._reply(request)
                value = reply[field]
                if field == "bytes":
                    reply[field] = value + 1
                else:
                    reply[field] = str(value) + "_other"
                calls.append(request.as_dict())
                return reply

            with self.subTest(field=field):
                with self.assertRaises(LandReceiptRefusal) as caught:
                    call_trusted_land_receiver(self.adapter_input, receiver)
                self.assertEqual("land_adapter_reply_identity_mismatch", caught.exception.code)
                self.assertEqual(1, len(calls))

    def test_trusted_land_adapter_4_lost_reply_replays_same_create_once_key_and_exact_output(self):
        baseline_calls = []

        def baseline_receiver(request):
            baseline_calls.append(request)
            return self._reply(request)

        baseline = call_trusted_land_receiver(self.adapter_input, baseline_receiver)
        lossy_calls = []

        def lossy_receiver(request):
            lossy_calls.append(request)
            return None if len(lossy_calls) == 1 else self._reply(request)

        with self.assertRaises(LandReceiptPending) as caught:
            call_trusted_land_receiver(self.adapter_input, lossy_receiver)
        self.assertTrue(caught.exception.retryable)
        replayed = call_trusted_land_receiver(self.adapter_input, lossy_receiver)

        self.assertEqual(2, len(lossy_calls))
        self.assertEqual(lossy_calls[0].idempotency_key, lossy_calls[1].idempotency_key)
        self.assertEqual(lossy_calls[0], lossy_calls[1])
        self.assertEqual(
            json.dumps(baseline, sort_keys=True, separators=(",", ":")),
            json.dumps(replayed, sort_keys=True, separators=(",", ":")),
        )

    def test_trusted_land_adapter_5_same_result_with_different_candidate_refuses_or_replays_mismatch(self):
        changed = copy.deepcopy(self.adapter_input)
        changed["verified_artifact_manifest"]["sha256"] = "f" * 64
        receiver = mock.Mock(side_effect=AssertionError("changed supplied manifest reached receiver"))
        with self.assertRaises(LandReceiptRefusal) as caught:
            call_trusted_land_receiver(changed, receiver)
        self.assertEqual("land_adapter_artifact_mismatch", caught.exception.code)
        receiver.assert_not_called()

        coherent_change = copy.deepcopy(self.adapter_input)
        coherent_change["saved_result"]["artifact_manifest"][0]["sha256"] = "f" * 64
        coherent_change["verified_artifact_manifest"]["sha256"] = "f" * 64
        original_request = normalize_trusted_land_request(self.adapter_input)
        changed_request = normalize_trusted_land_request(coherent_change)
        self.assertEqual(original_request.idempotency_key, changed_request.idempotency_key)
        self.assertNotEqual(original_request.bundle_sha256, changed_request.bundle_sha256)

        def same_result_receiver(request):
            self.assertEqual(original_request.idempotency_key, request.idempotency_key)
            return self._reply(original_request)

        with self.assertRaises(LandReceiptRefusal) as caught:
            call_trusted_land_receiver(coherent_change, same_result_receiver)
        self.assertEqual("land_adapter_reply_identity_mismatch", caught.exception.code)
        self.assertEqual("bundle_sha256", caught.exception.field)

    def test_trusted_land_adapter_6_raw_path_bytes_and_url_are_closed_input_refusals(self):
        receiver = mock.Mock(side_effect=AssertionError("unknown adapter input reached receiver"))
        for key, value in (
            ("bundle_path", "/private/candidate.bundle"),
            ("bundle_bytes", b"raw bundle"),
            ("signed_url", "https://example.invalid/artifact"),
        ):
            mutant = dict(self.adapter_input, **{key: value})
            with self.subTest(key=key):
                with self.assertRaises(LandReceiptRefusal):
                    call_trusted_land_receiver(mutant, receiver)
        receiver.assert_not_called()

    def test_trusted_land_adapter_7_terminal_refusal_and_normalized_verifier_cannot_bypass_checks(self):
        def refused(request):
            return dict(request.as_dict(), state="refused", refusal_reason="destination_not_eligible")

        with self.assertRaises(LandReceiptRefusal) as caught:
            call_trusted_land_receiver(self.adapter_input, refused)
        self.assertEqual("land_receipt_refused", caught.exception.code)
        self.assertEqual("destination_not_eligible", caught.exception.summary)

        def bad_checks(request):
            reply = self._reply(request)
            reply["checks_receipt"]["tree_sha"] = "f" * 40
            return reply

        with self.assertRaises(LandReceiptRefusal) as caught:
            call_trusted_land_receiver(self.adapter_input, bad_checks)
        self.assertEqual("land_receipt_status_mismatch", caught.exception.code)

    def test_trusted_land_adapter_8_production_module_has_no_transport_io_or_status_writer(self):
        source_path = REPO / "fleetkit" / "exec_client" / "trusted_land.py"
        source = source_path.read_text(encoding="utf-8")
        tree = ast.parse(source)
        imports = {
            alias.name.split(".")[0]
            for node in ast.walk(tree)
            if isinstance(node, (ast.Import, ast.ImportFrom))
            for alias in node.names
        }
        self.assertTrue(imports.isdisjoint({"http", "https", "urllib", "requests", "subprocess", "socket", "pathlib", "os"}))
        for forbidden in ("http://", "https://", "/v1/work/results/", "status.write", "open(", "subprocess."):
            self.assertNotIn(forbidden, source)
        self.assertIn("receiver(request)", source)


if __name__ == "__main__":
    unittest.main()
