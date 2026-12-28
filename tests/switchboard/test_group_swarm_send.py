"""Tests for Swarm `workspec.group.v1` request building, decision record, and real QueueTransport send."""
import base64
import hashlib
import json
import unittest
import xml.etree.ElementTree as ET
from unittest import mock

from fleetkit.exec_client import (
    CodecError,
    GROUP_WORKSPEC_SCHEMA,
    build_swarm_coordination_decision,
    build_swarm_workspec,
    validate_group_workspec,
)
from fleetkit.exec_client.queue_transport import ExecQueueBlobTransport


def _sample_swarm_contributions():
    return [
        {
            "contrib_id": "finder-a",
            "contributor_id": "seat-a",
            "role": "finder",
            "brief": "Inspect module A for defects.",
            "sources": [{"name": "a.py", "sha256": "9e26bf369911c45c243c684147b23fc9e1dcfcf257d299a1c632016a6fcd33f4", "content": "x = 1\n"}],
        },
        {
            "contrib_id": "finder-b",
            "contributor_id": "seat-b",
            "role": "finder",
            "brief": "Inspect module B for defects.",
            "sources": [{"name": "a.py", "sha256": "9e26bf369911c45c243c684147b23fc9e1dcfcf257d299a1c632016a6fcd33f4", "content": "x = 1\n"}],
        },
        {
            "contrib_id": "challenger-c",
            "contributor_id": "seat-c",
            "role": "challenger",
            "brief": "Challenge finder-a and finder-b claims independently.",
            "sources": [{"name": "a.py", "sha256": "9e26bf369911c45c243c684147b23fc9e1dcfcf257d299a1c632016a6fcd33f4", "content": "x = 1\n"}],
        },
    ]


def _canonical_swarm_example():
    return build_swarm_workspec(
        operation_id="op-swarm-golden-1",
        idempotency_key="idem-swarm-golden-1",
        client_label="swarm-golden-example",
        revision_id="rev-1",
        decision_id="dec-swarm-golden-1",
        group_budget_max=6,
        contributions=_sample_swarm_contributions(),
        required_check_ids=["content-review"],
        deadline_epoch_s=1900000000,
        timeout_seconds=600,
        max_seats=3,
        supervisor_hint={"delivery_target": "sup-swarm-1"},
    )


class TestSwarmGroupSend(unittest.TestCase):
    def test_swarm_workspec_carries_all_12_keys_and_omits_mode_and_required_seats(self):
        spec = _canonical_swarm_example()
        self.assertEqual(spec["schema"], GROUP_WORKSPEC_SCHEMA)
        self.assertNotIn("mode", spec)
        self.assertNotIn("required_seats", spec)
        self.assertEqual(spec["client_label"], "swarm-golden-example")
        self.assertEqual(spec["supervisor_hint"], {"delivery_target": "sup-swarm-1"})
        self.assertEqual([c["role"] for c in spec["contributions"]], ["finder", "finder", "challenger"])

    def test_missing_client_label_or_supervisor_hint_refused(self):
        for drop_key in ("client_label", "supervisor_hint"):
            bad = _canonical_swarm_example()
            del bad[drop_key]
            with self.assertRaises(CodecError) as ctx:
                validate_group_workspec(bad, require_swarm_roles=True)
            self.assertEqual(ctx.exception.code, "missing_required_field")

    def test_request_with_required_seats_or_mode_is_refused(self):
        spec = _canonical_swarm_example()
        for forbidden_key, val in (("required_seats", 3), ("mode", "swarm")):
            bad = dict(spec)
            bad[forbidden_key] = val
            with self.assertRaises(CodecError) as ctx:
                validate_group_workspec(bad, require_swarm_roles=True)
            self.assertEqual(ctx.exception.code, "unknown_field")

    def test_missing_or_unknown_role_refused(self):
        bad_missing = _sample_swarm_contributions()
        del bad_missing[0]["role"]
        with self.assertRaises(CodecError):
            build_swarm_workspec(
                operation_id="op-swarm-3",
                idempotency_key="idem-swarm-3",
                client_label="swarm-test",
                revision_id="rev-1",
                decision_id="dec-swarm-3",
                group_budget_max=6,
                contributions=bad_missing,
                required_check_ids=["content-review"],
                deadline_epoch_s=1900000000,
                timeout_seconds=600,
                max_seats=3,
                supervisor_hint={"delivery_target": "sup-swarm-1"},
            )

        bad_role = _sample_swarm_contributions()
        bad_role[2]["role"] = "reviewer"
        with self.assertRaises(CodecError):
            build_swarm_workspec(
                operation_id="op-swarm-4",
                idempotency_key="idem-swarm-4",
                client_label="swarm-test",
                revision_id="rev-1",
                decision_id="dec-swarm-4",
                group_budget_max=6,
                contributions=bad_role,
                required_check_ids=["content-review"],
                deadline_epoch_s=1900000000,
                timeout_seconds=600,
                max_seats=3,
                supervisor_hint={"delivery_target": "sup-swarm-1"},
            )

    def test_swarm_coordination_decision_carries_mode_and_required_seats(self):
        dec = build_swarm_coordination_decision(
            "dec-swarm-golden-1",
            mandate_id="mnd-stg-1",
            required_seats=3,
            chosen_by="caretaker-1",
            rationale="independent finders with separate challenger",
        )
        self.assertEqual(dec["mode"], "swarm")
        self.assertEqual(dec["required_seats"], 3)
        with self.assertRaises(CodecError):
            build_swarm_coordination_decision(
                "dec-bad",
                mandate_id="mnd-stg-1",
                required_seats=0,
                chosen_by="caretaker-1",
                rationale="invalid",
            )

    def test_queue_transport_submit_admission_sends_canonical_swarm_example(self):
        spec = _canonical_swarm_example()
        sent = []

        def fake_http(method, url, body=None, headers=None):
            sent.append((method, url, body))
            return 201, b""

        qt = ExecQueueBlobTransport(
            queue_url="https://example.queue.core.windows.net/work-stg",
            blob_url="https://example.blob.core.windows.net/work-stg",
            queue_sas_provider=lambda: "sv=test",
            blob_sas_provider=lambda: "sv=test",
        )
        with mock.patch.object(qt, "_http_once", side_effect=fake_http):
            res = qt.submit_admission(spec)
        self.assertEqual(res["outcome"], "queued")
        self.assertEqual(len(sent), 1)
        root = ET.fromstring(sent[0][2])
        env = json.loads(base64.b64decode(root.findtext("MessageText")).decode("utf-8"))
        self.assertEqual(env["schema"], "workspec.envelope.v1")
        self.assertEqual(env["op"], "admit")
        wire_spec = env["spec"]
        canonical_bytes = json.dumps(wire_spec, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        digest = hashlib.sha256(canonical_bytes).hexdigest()
        self.assertEqual(wire_spec["schema"], GROUP_WORKSPEC_SCHEMA)
        self.assertNotIn("mode", wire_spec)
        self.assertNotIn("required_seats", wire_spec)
        self.assertEqual(wire_spec["client_label"], "swarm-golden-example")
        self.assertEqual(wire_spec["supervisor_hint"], {"delivery_target": "sup-swarm-1"})
        self.assertEqual([c["role"] for c in wire_spec["contributions"]], ["finder", "finder", "challenger"])
        self.assertEqual(len(digest), 64)


if __name__ == "__main__":
    unittest.main()
