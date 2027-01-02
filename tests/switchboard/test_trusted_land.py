"""Stored-identity controls for normalized trusted-Land verification and its inactive adapter."""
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
    LAND_GRANT_REQUIREMENTS,
    LAND_IDENTITY_FIELDS,
    LAND_REPLAY_FIELDS,
    LAND_RESULT_REQUIREMENTS,
    MAX_BUNDLE_ARTIFACT_BYTES,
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
    """Exact controls for normalized receipts, without transport IO."""

    def setUp(self):
        self.saved_result = {
            "work_id": "wrk_land_1",
            "result_id": "res_land_1",
            "repo": "acme-org/widget-service",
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

    def _identity_receipt(self, state="pending"):
        return dict(
            {
                receipt_field: self.identity[candidate_field]
                for candidate_field, receipt_field in CANDIDATE_IDENTITY_FIELDS
            },
            state=state,
        )

    def _assert_refusal(self, receipt, code, *, field="", identity=None):
        with self.assertRaises(LandReceiptRefusal) as caught:
            verify_trusted_land_receipt(self.identity if identity is None else identity, receipt)
        self.assertEqual(code, caught.exception.code)
        self.assertFalse(caught.exception.retryable)
        self.assertNotEqual("", caught.exception.summary)
        if field:
            self.assertEqual(field, caught.exception.field)
        self.assertNotIn("candidate.bundle bytes", caught.exception.summary)
        return caught.exception

    def test_trusted_land_0_only_saved_manifest_identity_is_verified(self):
        identity_before = copy.deepcopy(self.identity)
        result = verify_trusted_land_receipt(self.identity, self.receipt)

        self.assertEqual("verified", result["state"])
        self.assertEqual(self.identity["head_sha"], result["candidate_head_sha"])
        self.assertNotEqual(self.identity["head_sha"], result["landed_sha"])
        self.assertEqual(self.candidate_tree_sha, result["landed_tree_sha"])
        self.assertEqual(identity_before, self.identity)
        self.assertEqual(
            set(self.identity),
            {candidate_field for candidate_field, _receipt_field in CANDIDATE_IDENTITY_FIELDS},
        )
        encoded = json.dumps(self.identity, sort_keys=True, separators=(",", ":"))
        for forbidden in ("candidate.bundle", "path", "raw", "body", "url", "signed_url", "artifact_payload"):
            self.assertNotIn(forbidden, encoded)

    def test_trusted_land_1_missing_pending_and_unknown_are_retryable_and_reusable(self):
        self.assertEqual("verified", verify_trusted_land_receipt(self.identity, self.receipt)["state"])
        receipts = (
            None,
            self._identity_receipt("pending"),
            self._identity_receipt("unknown"),
        )
        for receipt in receipts:
            identity_before = copy.deepcopy(self.identity)
            receipt_before = copy.deepcopy(receipt)
            with self.subTest(state=None if receipt is None else receipt["state"]):
                with self.assertRaises(LandReceiptPending) as caught:
                    verify_trusted_land_receipt(self.identity, receipt)
                self.assertEqual("land_receipt_not_terminal", caught.exception.code)
                self.assertTrue(caught.exception.retryable)
                self.assertEqual(identity_before, self.identity)
                self.assertEqual(receipt_before, receipt)
                self.assertEqual("verified", verify_trusted_land_receipt(self.identity, self.receipt)["state"])

        foreign = self._identity_receipt("unknown")
        foreign["work_id"] = "wrk_other_9"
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

    def test_trusted_land_3_every_identity_member_and_scalar_type_has_one_mutant(self):
        self.assertEqual("verified", verify_trusted_land_receipt(self.identity, self.receipt)["state"])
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

        float_size = dict(self.receipt, bundle_bytes=float(self.receipt["bundle_bytes"]))
        self._assert_refusal(float_size, "land_receipt_identity_mismatch", field="bundle_bytes")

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

            unknown = copy.deepcopy(self.receipt)
            unknown[status_field]["unknown"] = "value"
            self._assert_refusal(unknown, "land_receipt_status_mismatch", field=status_context)

        wrong_description = copy.deepcopy(self.receipt)
        wrong_description["land_checks_receipt"]["description"] = "verified tree=" + "0" * 12
        self._assert_refusal(wrong_description, "land_receipt_status_mismatch", field="land/checks")
        repeated_tree = copy.deepcopy(self.receipt)
        repeated_tree["land_checks_receipt"]["description"] += " tree=" + self.candidate_tree_sha[:12]
        self._assert_refusal(repeated_tree, "land_receipt_status_mismatch", field="land/checks")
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

    def test_trusted_land_6_closed_bounded_and_refusal_inputs_are_typed(self):
        self.assertEqual("verified", verify_trusted_land_receipt(self.identity, self.receipt)["state"])
        candidate_extra = dict(self.identity, unexpected="x")
        with self.assertRaises(LandReceiptRefusal) as candidate_error:
            verify_trusted_land_receipt(candidate_extra, dict(self.receipt, work_id="wrk_other"))
        self.assertEqual("land_receipt_input_invalid", candidate_error.exception.code)

        for field, bad in (
            ("bundle_bytes", 0),
            ("bundle_bytes", MAX_BUNDLE_ARTIFACT_BYTES + 1),
            ("bundle_bytes", True),
            ("destination", "refs/heads/staging"),
        ):
            identity = copy.deepcopy(self.identity)
            identity[field] = bad
            with self.subTest(field=field, bad=bad):
                with self.assertRaises(LandReceiptRefusal) as caught:
                    verify_trusted_land_receipt(identity, self.receipt)
                expected = "land_receipt_destination_mismatch" if field == "destination" else "land_receipt_input_invalid"
                self.assertEqual(expected, caught.exception.code)

        receipt_extra = dict(self.receipt, unexpected="x")
        self._assert_refusal(receipt_extra, "land_receipt_input_invalid")
        oversized = copy.deepcopy(self.receipt)
        oversized["land_checks_receipt"]["description"] = "x" * (MAX_NORMALIZED_LAND_INPUT_BYTES + 1)
        self._assert_refusal(oversized, "land_receipt_input_too_large")

        for bad_state in ([], {}):
            malformed = copy.deepcopy(self.receipt)
            malformed["state"] = bad_state
            self._assert_refusal(malformed, "land_receipt_input_invalid", field="state")
        refused = self._identity_receipt("refused")
        refused["refusal_reason"] = "destination_not_eligible"
        self._assert_refusal(refused, "land_receipt_refused", field="state")
        refused["refusal_reason"] = ["invalid"]
        self._assert_refusal(refused, "land_receipt_input_invalid", field="refusal_reason")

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
    """Controls for the inactive, injected stored-result Land adapter."""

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
            "work_id": self.saved_result["work_id"],
            "result_id": self.saved_result["result_id"],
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
            "verified_candidate": {"head_sha": self.manifest["head_sha"], "tree_sha": "c" * 40},
            "expected_repo": self.saved_result["repo"],
            "destination": LAND_DESTINATION,
        }
        self.request = normalize_trusted_land_request(self.adapter_input)

    def _reply(self, request):
        landed_sha = "d" * 40
        return dict(
            request.as_dict(),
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

    def _assert_input_refusal(self, adapter_input, code, *, field=""):
        receiver = mock.Mock(side_effect=AssertionError("invalid source reached receiver"))
        with self.assertRaises(LandReceiptRefusal) as caught:
            call_trusted_land_receiver(adapter_input, receiver)
        self.assertEqual(code, caught.exception.code)
        if field:
            self.assertEqual(field, caught.exception.field)
        receiver.assert_not_called()

    def _assert_reply_refusal(self, receiver, code, *, field=""):
        calls = []

        def observed(request):
            calls.append(request)
            return receiver(request)

        with self.assertRaises((LandReceiptPending, LandReceiptRefusal)) as caught:
            call_trusted_land_receiver(self.adapter_input, observed)
        self.assertEqual(code, caught.exception.code)
        if field:
            self.assertEqual(field, caught.exception.field)
        self.assertEqual(1, len(calls))
        return caught.exception

    def test_trusted_land_adapter_0_eligible_grant_calls_once_with_closed_derived_request(self):
        receiver = mock.Mock(side_effect=self._reply)
        verified = call_trusted_land_receiver(self.adapter_input, receiver)

        self.assertIsInstance(receiver.call_args.args[0], TrustedLandRequest)
        self.assertEqual(receiver.call_args.args[0], self.request)
        receiver.assert_called_once_with(self.request)
        expected_fields = {
            request_field
            for _candidate_field, _receipt_field, request_field in LAND_IDENTITY_FIELDS
        } | {"idempotency_key"}
        self.assertEqual(expected_fields, set(self.request.as_dict()))
        self.assertIsInstance(self.request.bytes, int)
        encoded = json.dumps(self.request.as_dict(), sort_keys=True, separators=(",", ":"))
        for forbidden in ("candidate.bundle", "artifact_path", "bundle_path", "body", "signed_url", "token"):
            self.assertNotIn(forbidden, encoded)
        self.assertEqual("verified", verified["state"])
        self.assertEqual(self.request.idempotency_key, verified["idempotency_key"])

    def test_trusted_land_adapter_1_every_saved_result_guard_has_one_single_fault(self):
        self.assertEqual("verified", call_trusted_land_receiver(self.adapter_input, self._reply)["state"])
        for field, expected in LAND_RESULT_REQUIREMENTS:
            mutant = copy.deepcopy(self.adapter_input)
            mutant["saved_result"][field] = not expected if type(expected) is bool else str(expected) + "_other"
            with self.subTest(field=field):
                self._assert_input_refusal(mutant, "land_adapter_result_ineligible")

        missing_role = copy.deepcopy(self.adapter_input)
        del missing_role["saved_result"]["exec_role"]
        self._assert_input_refusal(missing_role, "land_adapter_result_ineligible")

    def test_trusted_land_adapter_2_every_grant_guard_and_work_binding_has_one_mutant(self):
        self.assertEqual("verified", call_trusted_land_receiver(self.adapter_input, self._reply)["state"])
        for field, expected in LAND_GRANT_REQUIREMENTS:
            mutant = copy.deepcopy(self.adapter_input)
            mutant["original_grant"][field] = str(expected) + "_other"
            with self.subTest(field=field):
                self._assert_input_refusal(mutant, "land_adapter_grant_missing")

        for field in ("work_id", "result_id"):
            mutant = copy.deepcopy(self.adapter_input)
            mutant["original_grant"][field] = str(mutant["original_grant"][field]) + "_other"
            with self.subTest(identity=field):
                self._assert_input_refusal(mutant, "land_adapter_grant_identity_mismatch", field=field)

        for field, expected_code in (
            ("repo", "land_adapter_repo_mismatch"),
            ("destination", "land_adapter_destination_mismatch"),
        ):
            mutant = copy.deepcopy(self.adapter_input)
            mutant["original_grant"][field] = "acme-org/other-service" if field == "repo" else "refs/heads/staging"
            with self.subTest(field=field):
                self._assert_input_refusal(mutant, expected_code)

        missing = copy.deepcopy(self.adapter_input)
        del missing["original_grant"]["landing_policy"]
        self._assert_input_refusal(missing, "land_receipt_input_invalid")

    def test_trusted_land_adapter_3_manifest_and_verified_tree_guards_call_zero(self):
        self.assertEqual("verified", call_trusted_land_receiver(self.adapter_input, self._reply)["state"])
        for field, bad in (
            ("base_sha", "f" * 40),
            ("head_sha", "f" * 40),
            ("sha256", "f" * 64),
            ("bytes", 129),
            ("path", "other.bundle"),
            ("kind", "blob"),
        ):
            mutant = copy.deepcopy(self.adapter_input)
            mutant["verified_artifact_manifest"][field] = bad
            with self.subTest(field=field):
                self._assert_input_refusal(mutant, "land_adapter_artifact_mismatch")

        extra = copy.deepcopy(self.adapter_input)
        extra["verified_artifact_manifest"]["unknown"] = "value"
        self._assert_input_refusal(extra, "land_adapter_artifact_mismatch")

        too_large = copy.deepcopy(self.adapter_input)
        too_large["saved_result"]["artifact_manifest"][0]["bytes"] = MAX_BUNDLE_ARTIFACT_BYTES + 1
        too_large["verified_artifact_manifest"]["bytes"] = MAX_BUNDLE_ARTIFACT_BYTES + 1
        self._assert_input_refusal(too_large, "land_receipt_input_invalid")

        for truncated in (True, "false", None):
            mutant = copy.deepcopy(self.adapter_input)
            mutant["saved_result"]["artifact_manifest_truncated"] = truncated
            with self.subTest(truncated=truncated):
                self._assert_input_refusal(mutant, "land_adapter_manifest_invalid")

        duplicate = copy.deepcopy(self.adapter_input)
        duplicate["saved_result"]["artifact_manifest"].append(copy.deepcopy(self.manifest))
        self._assert_input_refusal(duplicate, "land_adapter_artifact_mismatch")
        missing_manifest = copy.deepcopy(self.adapter_input)
        missing_manifest["saved_result"]["artifact_manifest"] = None
        self._assert_input_refusal(missing_manifest, "land_adapter_manifest_invalid")

        wrong_head = copy.deepcopy(self.adapter_input)
        wrong_head["verified_candidate"]["head_sha"] = "f" * 40
        self._assert_input_refusal(wrong_head, "land_adapter_tree_head_mismatch")
        missing_tree = copy.deepcopy(self.adapter_input)
        missing_tree["verified_candidate"]["tree_sha"] = ""
        self._assert_input_refusal(missing_tree, "land_receipt_input_invalid")

        wrong_expected_repo = copy.deepcopy(self.adapter_input)
        wrong_expected_repo["expected_repo"] = "acme-org/other-service"
        self._assert_input_refusal(wrong_expected_repo, "land_adapter_repo_mismatch")

    def test_trusted_land_adapter_4_every_request_and_reply_member_is_exactly_echoed(self):
        self.assertEqual("verified", call_trusted_land_receiver(self.adapter_input, self._reply)["state"])
        request_fields = {
            request_field
            for _candidate_field, _receipt_field, request_field in LAND_IDENTITY_FIELDS
        } | {"idempotency_key"}
        self.assertEqual(request_fields, set(self.request.as_dict()))

        for field in request_fields:
            def receiver(request, field=field):
                reply = self._reply(request)
                value = reply[field]
                reply[field] = value + 1 if field == "bytes" else str(value) + "_other"
                return reply

            with self.subTest(field=field):
                self._assert_reply_refusal(receiver, "land_adapter_reply_identity_mismatch", field=field)

        def float_bytes(request):
            reply = self._reply(request)
            reply["bytes"] = float(reply["bytes"])
            return reply

        self._assert_reply_refusal(float_bytes, "land_adapter_reply_identity_mismatch", field="bytes")

    def test_trusted_land_adapter_5_lost_reply_replays_same_key_and_exact_output(self):
        baseline = call_trusted_land_receiver(self.adapter_input, self._reply)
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

        for replay_field in LAND_REPLAY_FIELDS:
            if replay_field == "destination":
                continue
            mutant = copy.deepcopy(self.adapter_input)
            replacement = "acme-org/other-service" if replay_field == "repo" else "value_" + replay_field
            mutant["saved_result"][replay_field] = replacement
            if replay_field in ("work_id", "result_id"):
                mutant["original_grant"][replay_field] = replacement
            if replay_field == "repo":
                mutant["original_grant"][replay_field] = replacement
                mutant["expected_repo"] = replacement
            changed_request = normalize_trusted_land_request(mutant)
            with self.subTest(replay_field=replay_field):
                self.assertNotEqual(self.request.idempotency_key, changed_request.idempotency_key)

    def test_trusted_land_adapter_6_same_result_candidate_change_reuses_key_and_refuses_old_receipt(self):
        changed = copy.deepcopy(self.adapter_input)
        changed["verified_artifact_manifest"]["sha256"] = "f" * 64
        self._assert_input_refusal(changed, "land_adapter_artifact_mismatch")

        coherent_change = copy.deepcopy(self.adapter_input)
        coherent_change["saved_result"]["artifact_manifest"][0]["sha256"] = "f" * 64
        coherent_change["verified_artifact_manifest"]["sha256"] = "f" * 64
        original_request = normalize_trusted_land_request(self.adapter_input)
        changed_request = normalize_trusted_land_request(coherent_change)
        self.assertEqual(original_request.idempotency_key, changed_request.idempotency_key)
        self.assertNotEqual(original_request.bundle_sha256, changed_request.bundle_sha256)

        def same_result_receiver(_request):
            return self._reply(original_request)

        with self.assertRaises(LandReceiptRefusal) as caught:
            call_trusted_land_receiver(coherent_change, same_result_receiver)
        self.assertEqual("land_adapter_reply_identity_mismatch", caught.exception.code)
        self.assertEqual("bundle_sha256", caught.exception.field)

    def test_trusted_land_adapter_7_closed_raw_inputs_and_reply_states_are_typed(self):
        for key, value in (
            ("bundle_path", "/private/candidate.bundle"),
            ("bundle_bytes", b"raw bundle"),
            ("signed_url", "https://example.invalid/artifact"),
        ):
            mutant = dict(self.adapter_input, **{key: value})
            with self.subTest(key=key):
                self._assert_input_refusal(mutant, "land_receipt_input_invalid")

        for state in ("pending", "unknown"):
            def pending(request, state=state):
                return dict(request.as_dict(), state=state)

            with self.subTest(state=state):
                error = self._assert_reply_refusal(pending, "land_receipt_not_terminal")
                self.assertTrue(error.retryable)

        for bad_state in ([], {}):
            def invalid_state(request, bad_state=bad_state):
                return dict(request.as_dict(), state=bad_state)

            self._assert_reply_refusal(invalid_state, "land_adapter_reply_invalid", field="state")

        unknown_key = lambda request: dict(self._reply(request), unexpected="value")
        self._assert_reply_refusal(unknown_key, "land_receipt_input_invalid")

    def test_trusted_land_adapter_8_refusal_and_status_verification_cannot_be_bypassed(self):
        def refused(request):
            return dict(request.as_dict(), state="refused", refusal_reason="destination_not_eligible")

        with self.assertRaises(LandReceiptRefusal) as caught:
            call_trusted_land_receiver(self.adapter_input, refused)
        self.assertEqual("land_receipt_refused", caught.exception.code)
        self.assertEqual("destination_not_eligible", caught.exception.summary)

        def invalid_refusal(request):
            return dict(request.as_dict(), state="refused", refusal_reason=["invalid"])

        self._assert_reply_refusal(invalid_refusal, "land_adapter_reply_invalid", field="refusal_reason")

        def bad_checks(request):
            reply = self._reply(request)
            reply["checks_receipt"]["tree_sha"] = "f" * 40
            return reply

        self._assert_reply_refusal(bad_checks, "land_receipt_status_mismatch", field="land/checks")

        def bad_council(request):
            reply = self._reply(request)
            reply["council_receipt"]["state"] = "failure"
            return reply

        self._assert_reply_refusal(bad_council, "land_receipt_status_mismatch", field="land/council")

    def test_trusted_land_adapter_9_production_module_has_no_transport_io_or_status_writer(self):
        source = (REPO / "fleetkit" / "exec_client" / "trusted_land.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        imports = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imports.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module.split(".")[0])
        self.assertTrue(
            imports.isdisjoint({"http", "https", "urllib", "requests", "subprocess", "socket", "pathlib", "os"})
        )
        call_names = {
            node.func.id if isinstance(node.func, ast.Name) else node.func.attr
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, (ast.Name, ast.Attribute))
        }
        self.assertTrue(call_names.isdisjoint({"open", "urlopen", "system", "popen", "run"}))
        for forbidden in ("http://", "https://", "/v1/work/results/", "status.write", "open(", "subprocess."):
            self.assertNotIn(forbidden, source)


if __name__ == "__main__":
    unittest.main()
