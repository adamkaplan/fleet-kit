"""Offline conformance, golden-parity, and fail-closed tests for the FleetKit generic execution client.

Covers scenarios S1-S7 and U1 of plan #2589 (`workspec.v1` / `workspec.envelope.v1` /
`turn_evidence.v1` / `workspec.result.v1` / `workspec.ack.v1`):
  - Checked-in golden vector parity over JSON-RPC 2.0 (`fsm/generic-exec-kernel/vectors.json`).
  - T1: Direct admission & proof for client-only `"policy-auditor"` and test-time-only `"compliance-scout"`,
        plus ASCII and Unicode UTF-8 brief digest vectors.
  - T2: Delegated caretaker parity (byte-identical `spec_sha256`, disjoint `work_id` domains,
        inactive parent refused, identical `workspec.v1` across HTTP, Queue inline/blob, and `floor_launches.json`).
  - T3: Total monotonic narrowing (repo, effect, repo_access, landing_policy, exact landing_destination,
        preview_access, egress_profile, delegation, proof_requirement floor).
  - T4: Transport receipt != durable admission, lost reply -> `indeterminate` (no blind replay),
        absent lookup after uncertain send stays `indeterminate` with delayed arrival recovery,
        duplicate replay vs `spec_digest_mismatch`.
  - T5: Exit code 0 without task proof refused, `consumed_valid_noop` refused when output/verdict/landing
        required, `failed_after_consumption` preserves `consumed=True`, restart-persistent durable
        ResultReceipt automatic re-delivery, wake never acks, current-generation supervisor fence,
        closed 4-disposition enum, and `ack_conflict` on mismatched duplicate ack.
  - T6/T7/T8: Duplicate JSON keys, `workspec.v99`, client-asserted origin fields, missing/corrupt role catalog,
        deadline/timeout/quota widening, secret redaction in error outputs, and fail-closed kernel checks.
  - Opt-in `bin/cloud_floor.py` generic-role wiring (fails closed on unresolved roles; legacy unchanged when off).
"""
import hashlib
import importlib.machinery
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import types
from pathlib import Path
from unittest import mock

TESTS_SWITCHBOARD_DIR = Path(__file__).resolve().parent
REPO_ROOT = TESTS_SWITCHBOARD_DIR.parents[1]
if str(TESTS_SWITCHBOARD_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_SWITCHBOARD_DIR))
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
if str(REPO_ROOT / "bin") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "bin"))

from support.core import Base
from fleetkit.core.kernel_client import KernelError
from fleetkit import exec_client as ec

VECTORS_PATH = REPO_ROOT / "fsm" / "generic-exec-kernel" / "vectors.json"
_REAL_BIN = REPO_ROOT / "fsm" / "generic-exec-kernel" / ".lake" / "build" / "bin" / "fleet-generic-exec-kernel"
_FAKE_BIN = REPO_ROOT / "tests" / "fixtures" / "fake_generic_exec_kernel.py"

ASCII_BRIEF = "Audit repository policy compliance and emit report."
ASCII_SHA256 = "fdff6e5a1af0d6dbc99602310c3b64728d7cc31bd0036590f3ff320242ad41bf"
ASCII_BYTES = 51

UNICODE_BRIEF = "Audit policy: caf\u00e9 \u2014 \u65e5\u672c\u8a9e \u2713"
UNICODE_SHA256 = "9e5457f096331f54ab474c6c02aa67827d4472f1098b7374b72edd444f6d9beb"
UNICODE_BYTES = 37


def _kernel_bin_for_test():
    env_bin = os.environ.get("FLEET_EXEC_KERNEL_BIN")
    if env_bin and os.path.isfile(env_bin) and os.access(env_bin, os.X_OK):
        return env_bin
    if _REAL_BIN.is_file() and os.access(str(_REAL_BIN), os.X_OK):
        return str(_REAL_BIN)
    return str(_FAKE_BIN)


def _base_ceiling(**overrides):
    base = {
        "effect_class": "land_gated",
        "repo_access": "write",
        "landing_policy": "main_gated",
        "preview_access": "none",
        "egress_profile": "standard",
        "delegation": {"allowed": True, "remaining_depth": 2, "remaining_children": 20},
        "min_proof_requirement": "turn_evidence",
        "deadline_epoch_s": 1797880000,
        "remaining_timeout_seconds": 3600,
        "remaining_seats": 10,
        "max_inflight": 20,
        "current_inflight": 3,
        "max_brief_bytes": 65536,
    }
    base.update(overrides)
    return base


def _origin(kind="direct", **overrides):
    base = {
        "origin": kind,
        "caller_id": "caller-alpha" if kind == "direct" else "",
        "owner": "acme-owner",
        "parent_work_id": "" if kind == "direct" else "wrk_parent01",
        "parent_state": "running",
        "supervisor_id": "supervisor-alpha",
        "supervisor_generation": 1,
        "allowed_supervisors": ["supervisor-alpha"],
        "allowed_repos": ["acme-org/widget-service"],
        "allowed_landing_destinations": ["refs/heads/main"],
        "grant_ceiling": _base_ceiling(),
        "now_epoch_s": 1797875000,
    }
    base.update(overrides)
    return base


class TestGenericExecClient(Base):
    def setUp(self):
        super().setUp()
        self._kpatch = mock.patch.dict(os.environ, {"FLEET_EXEC_KERNEL_BIN": _kernel_bin_for_test()})
        self._kpatch.start()
        self.addCleanup(self._kpatch.stop)

    def test_checked_in_golden_vectors_zero_diff_over_json_rpc(self):
        vectors = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))["vectors"]
        self.assertTrue(vectors)
        from fleetkit.exec_client import kernel as ec_kernel
        dispatch = {
            "exec.admit": ec.decide_admit,
            "exec.admission_step": ec.decide_admission_step,
            "exec.evaluate_completion": ec.decide_completion,
            "exec.delivery_ack": ec.decide_delivery_ack,
            "exec.supervisor_register": ec.decide_supervisor_register,
            "exec.cancel_step": ec.decide_cancel_step,
            "exec.observe_state": ec.decide_observe_state,
            "exec.poll_obligation": ec.decide_poll_obligation,
            "exec.artifact_read_auth": ec.decide_artifact_read_auth,
            "exec.format_summary": ec.decide_summary,
            "exec.commission_check": ec_kernel.decide_commission_check,
            "exec.mandate_commission_check": ec_kernel.decide_mandate_commission,
            "exec.mandate_running_action": ec_kernel.decide_mandate_running_action,
            "exec.owed_duty_step": ec_kernel.decide_owed_duty,
            "exec.bounded_wait_step": ec_kernel.decide_bounded_wait,
            "exec.caretaker_health_step": ec_kernel.decide_caretaker_health,
        }
        replayed_poll_vectors = []
        for vec in vectors:
            with self.subTest(vector=vec["id"]):
                self.assertIn(vec["method"], dispatch)
                got = dispatch[vec["method"]](vec["params"])
                self.assertEqual(got, vec["expected"])
                if vec["method"] == "exec.poll_obligation":
                    replayed_poll_vectors.append(vec["id"])
        expected_poll_ids = [vec["id"] for vec in vectors if vec["method"] == "exec.poll_obligation"]
        self.assertEqual(replayed_poll_vectors, expected_poll_ids)
        self.assertTrue(expected_poll_ids)

    def test_poll_obligation_fake_and_compiled_share_complete_terminal_matrix(self):
        base = {
            "objective_registered": True, "coding_result_acked": True,
            "objective_result_acked": True, "objective_result_linked": True,
            "objective_outcome": "met", "expected_landed_sha": "0123456789abcdef",
            "observed_landed_sha": "0123456789abcdef", "parent_did_not_land": False,
            "admission_rejected": False, "coding_cancelled": False,
        }
        matrix = (
            ("met", {}, {"keep_polling": False, "disposition": "objective_answer"}),
            ("missed", {"objective_outcome": "missed", "expected_landed_sha": "", "observed_landed_sha": ""}, {"keep_polling": False, "disposition": "objective_answer"}),
            ("could_not_run", {"objective_outcome": "could_not_run", "expected_landed_sha": "", "observed_landed_sha": ""}, {"keep_polling": False, "disposition": "objective_answer"}),
            ("not_needed", {"objective_outcome": "not_needed", "expected_landed_sha": "", "observed_landed_sha": "", "parent_did_not_land": True}, {"keep_polling": False, "disposition": "objective_not_needed"}),
            ("admission_rejected", {"objective_result_acked": False, "objective_result_linked": False, "admission_rejected": True}, {"keep_polling": False, "disposition": "admission_rejected"}),
            ("coding_cancelled", {"objective_result_acked": False, "objective_result_linked": False, "coding_cancelled": True}, {"keep_polling": False, "disposition": "coding_cancelled"}),
            ("pending", {"objective_result_acked": False, "objective_result_linked": False}, {"keep_polling": True, "disposition": "objective_waiting"}),
        )
        binaries = [str(_FAKE_BIN)]
        if _REAL_BIN.is_file() and os.access(str(_REAL_BIN), os.X_OK):
            binaries.append(str(_REAL_BIN))
        covered = set()
        for name, changes, expected in matrix:
            covered.add(name)
            params = dict(base, **changes)
            with self.subTest(case=name):
                for binary in binaries:
                    binary_pin = hashlib.sha256(Path(binary).read_bytes()).hexdigest()
                    self.assertEqual(
                        ec.decide_poll_obligation(params, binary=binary, expected_sha256=binary_pin),
                        expected,
                    )
        self.assertTrue({"met", "missed", "could_not_run", "not_needed", "admission_rejected", "coding_cancelled", "pending"} <= covered)

    def test_poll_obligation_fake_rejects_unregistered_result(self):
        """A fake missing the method, stale vectors, or self-answering unknown facts must fail closed."""
        vector = next(
            vec for vec in json.loads(VECTORS_PATH.read_text(encoding="utf-8"))["vectors"]
            if vec["id"] == "poll_obligation_not_needed_after_nonlanding_parent_stops"
        )
        self.assertEqual(ec.decide_poll_obligation(vector["params"]), vector["expected"])
        plain_landed = {
            "objective_registered": False, "coding_result_acked": True,
            "objective_result_acked": False, "objective_result_linked": False,
            "objective_outcome": "", "expected_landed_sha": "0123456789abcdef",
            "observed_landed_sha": "", "parent_did_not_land": False,
            "admission_rejected": False, "coding_cancelled": False,
        }
        self.assertEqual(ec.decide_poll_obligation(plain_landed), {"keep_polling": False, "disposition": "coding"})
        plain_non_landed = dict(plain_landed, expected_landed_sha="", parent_did_not_land=True)
        self.assertEqual(ec.decide_poll_obligation(plain_non_landed), {"keep_polling": False, "disposition": "coding"})
        unfinished_valid_shape = dict(plain_landed, coding_result_acked=False, expected_landed_sha="different-valid-sha")
        self.assertEqual(ec.decide_poll_obligation(unfinished_valid_shape)["keep_polling"], True)
        unknown = dict(vector["params"], objective_outcome="unknown_new_outcome")
        with self.assertRaises(KernelError):
            ec.decide_poll_obligation(unknown)
        with self.assertRaises(KernelError):
            ec.decide_poll_obligation({"objective_registered": True})

    def test_submission_store_reader_is_bounded_and_refuses_special_paths(self):
        from fleetkit.exec_client import CodecError, SubmissionStore

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            self.assertIsNone(SubmissionStore(root / "missing.json").get("key"))

            good = root / "good.json"
            good.write_text('{"entries": {"key": {"state": "transport_queued"}}}', encoding="utf-8")
            self.assertEqual(SubmissionStore(good).get("key")["state"], "transport_queued")

            oversized = root / "oversized.json"
            oversized.write_bytes(b" " * (4 * 1024 * 1024 + 1))
            symlink = root / "symlink.json"
            symlink.symlink_to(good)
            directory = root / "directory.json"
            directory.mkdir()
            for unsafe in (oversized, symlink, directory):
                with self.subTest(path=unsafe.name), self.assertRaises(CodecError):
                    SubmissionStore(unsafe).get("key")

            with mock.patch("fleetkit.exec_client.client.read_bytes", side_effect=PermissionError("unreadable")):
                with self.assertRaises(CodecError):
                    SubmissionStore(good).get("key")

    def test_submission_store_writer_refuses_valid_json_past_capacity_atomically(self):
        from fleetkit.exec_client import CodecError, SubmissionStore

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "submissions.json"
            store = SubmissionStore(path)
            below = {"entries": {"key": {
                "state": "admitted", "spec_sha256": "a", "work_id": "wrk_ok",
                "valid_json_padding": "",
            }}}
            store._ensure_manifest()
            empty_size = len(json.dumps(below["entries"]["key"], sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8"))
            below["entries"]["key"]["valid_json_padding"] = "x" * (store._MAX_ENTRY_BYTES - empty_size)
            self.assertEqual(
                len(json.dumps(below["entries"]["key"], sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8")),
                store._MAX_ENTRY_BYTES,
            )
            store._save(below)
            self.assertEqual(store.get("key")["work_id"], "wrk_ok")
            entry_path = store._entry_path("key")
            old_bytes = entry_path.read_bytes()
            oversized = {"entries": {"key": dict(below["entries"]["key"])}}
            oversized["entries"]["key"]["valid_json_padding"] += "x"
            with self.assertRaises(CodecError) as raised:
                store._save(oversized)
            self.assertEqual(raised.exception.code, "store_capacity_exceeded")
            self.assertEqual(entry_path.read_bytes(), old_bytes)
            self.assertEqual(store.get("key")["work_id"], "wrk_ok")

    def test_submission_store_explicitly_migrates_original_and_bound_v2_shapes(self):
        from fleetkit.exec_client import SubmissionStore
        import uuid

        for bound in (False, True):
            with self.subTest(bound=bound), tempfile.TemporaryDirectory() as td:
                path = Path(td) / "submissions.json"
                probe = SubmissionStore(path)
                self.assertTrue(probe._same_store_path(
                    "/var/tmp/widget-submissions.json", "/private/var/tmp/widget-submissions.json",
                ))
                self.assertFalse(probe._same_store_path(
                    "/var/tmp/widget-submissions.json", "/private/var/tmp/foreign-submissions.json",
                ))
                old_dir = path.with_name(path.stem + "-entries")
                old_dir.mkdir(mode=0o700)
                (old_dir / "index").mkdir(mode=0o700)
                exact = {
                    "queued": {"state": "transport_queued", "spec_sha256": "a" * 64, "work_id": ""},
                    "active": {"state": "indeterminate", "spec_sha256": "b" * 64, "work_id": ""},
                    "admitted": {"state": "admitted", "spec_sha256": "c" * 64, "work_id": "wrk-old"},
                    "refused": {"state": "rejected", "spec_sha256": "d" * 64, "work_id": ""},
                }
                old_paths = []
                store_id = str(uuid.uuid4()) if bound else ""
                for domain_key, entry in exact.items():
                    name = probe._entry_name(domain_key)
                    shard = old_dir / name[:2]
                    shard.mkdir(mode=0o700, exist_ok=True)
                    envelope = {"schema": probe._ENTRY_SCHEMA, "domain_key": domain_key, "entry": entry}
                    if bound:
                        envelope.update(
                            store_id=store_id, generation=1, base_path=probe._store_namespace(),
                            entry_path=str(shard / name), shard=name[:2],
                        )
                    entry_path = shard / name
                    entry_path.write_text(json.dumps(envelope), encoding="utf-8")
                    os.chmod(entry_path, 0o600)
                    old_paths.append(entry_path)
                old_manifest = {
                    "schema": probe._LEGACY_MANIFEST_SCHEMA, "generation": 1,
                    "entries_dir": old_dir.name, "legacy_files": [],
                }
                if bound:
                    old_manifest.update(store_id=store_id, base_path=probe._store_namespace())
                original = json.dumps(old_manifest, sort_keys=True).encode("utf-8")
                path.write_bytes(original)
                os.chmod(path, 0o600)

                store = SubmissionStore(path)
                with mock.patch.object(store, "_migration_after_entry_prepare", side_effect=RuntimeError("crash")):
                    with self.assertRaisesRegex(RuntimeError, "crash"):
                        store.get("queued")
                self.assertEqual(path.read_bytes(), original)
                self.assertTrue(all(item.exists() for item in old_paths))

                # Rebase stale preparation only; the changed old source remains
                # authoritative and is never deleted.
                late_key = "arrived-after-crash"
                late_entry = {"state": "indeterminate", "spec_sha256": "c" * 64, "work_id": ""}
                late_name = probe._entry_name(late_key)
                late_shard = old_dir / late_name[:2]
                late_shard.mkdir(mode=0o700, exist_ok=True)
                late_envelope = {"schema": probe._ENTRY_SCHEMA, "domain_key": late_key, "entry": late_entry}
                if bound:
                    late_envelope.update(
                        store_id=store_id, generation=1, base_path=probe._store_namespace(),
                        entry_path=str(late_shard / late_name), shard=late_name[:2],
                    )
                late_path = late_shard / late_name
                late_path.write_text(json.dumps(late_envelope), encoding="utf-8")
                os.chmod(late_path, 0o600)
                old_paths.append(late_path)

                restarted = SubmissionStore(path)
                for key, expected in exact.items():
                    if key == "refused":
                        continue
                    self.assertEqual(restarted.get(key), expected)
                self.assertEqual(restarted.get(late_key), late_entry)
                refused = restarted.get("refused")
                self.assertEqual(refused["state"], "rejected")
                self.assertEqual(refused["error_code"], "rejected")
                manifest = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(manifest["schema"], restarted._MANIFEST_SCHEMA)
                self.assertNotEqual(manifest["entries_dir"], old_dir.name)
                self.assertTrue(all(item.exists() for item in old_paths))

    def test_submission_store_migrates_beyond_removed_count_and_preserves_exact_states(self):
        from fleetkit.exec_client import SubmissionStore

        former_whole_store_boundary_control = 8 * 1024
        count_control = former_whole_store_boundary_control + 3
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "submissions.json"
            states = ("transport_queued", "indeterminate", "admitted", "rejected")
            entries = {}
            for index in range(count_control):
                state = states[index % len(states)]
                entry = {
                    "state": state,
                    "spec_sha256": f"{index:064x}",
                    "work_id": f"wrk_{index:06d}" if state == "admitted" else "",
                }
                if state == "rejected":
                    entry.update(
                        error_code="commissioning_refused", settlement_ack=f"ack-{index}",
                        owner="owner-scope", supervisor_id="supervisor-scope",
                        environment="production", worker=f"worker-{index}", idempotency_key=f"idem-{index}",
                    )
                entries[f"exact-key-{index}"] = entry
            path.write_text(json.dumps({"entries": entries}), encoding="utf-8")

            store = SubmissionStore(path)
            for index, key in enumerate(entries):
                self.assertEqual(store.get(key), entries[key], "generated member %d was omitted" % index)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["schema"], store._MANIFEST_SCHEMA)
            self.assertTrue(store._legacy_path.is_file())
            listed = store.list_authorized_refusals(
                owner="owner-scope", supervisor_id="supervisor-scope", environment="production"
            )
            listed_keys = {
                item["domain_key"] for items in listed.values() for item in items
            }
            expected_refusals = {key for key, value in entries.items() if value["state"] == "rejected"}
            self.assertEqual(listed_keys, expected_refusals)

    def test_submission_store_migration_phase_crashes_recover_one_exact_source(self):
        from fleetkit.exec_client import SubmissionStore

        for phase in ("_migration_after_entry_files", "_migration_after_legacy_rename", "_migration_after_manifest"):
            with self.subTest(phase=phase), tempfile.TemporaryDirectory() as td:
                path = Path(td) / "submissions.json"
                exact = {
                    "queued": {"state": "transport_queued", "spec_sha256": "a" * 64, "work_id": ""},
                    "active": {"state": "indeterminate", "spec_sha256": "b" * 64, "work_id": ""},
                    "admitted": {"state": "admitted", "spec_sha256": "c" * 64, "work_id": "wrk_admitted"},
                    "refused": {
                        "state": "rejected", "spec_sha256": "d" * 64, "work_id": "",
                        "error_code": "approval_revoked", "settlement_ack": "ack-refused",
                    },
                }
                original = json.dumps({"entries": exact}, sort_keys=True).encode("utf-8")
                path.write_bytes(original)
                archived = {
                    "old-refusal": {
                        "state": "rejected", "spec_sha256": "e" * 64, "work_id": "",
                        "error_code": "quota_exceeded", "settlement_ack": "ack-old",
                        "tombstone": True, "settlement_kind": "consumed_refusal",
                    }
                }
                SubmissionStore(path).archive_path.write_text(json.dumps({"entries": archived}), encoding="utf-8")
                store = SubmissionStore(path)
                with mock.patch.object(store, phase, side_effect=RuntimeError("simulated migration crash")):
                    with self.assertRaisesRegex(RuntimeError, "simulated migration crash"):
                        store.get("active")
                restarted = SubmissionStore(path)
                for domain_key, entry in exact.items():
                    self.assertEqual(restarted.get(domain_key), entry)
                self.assertEqual(restarted.get("old-refusal"), archived["old-refusal"])
                replay = restarted.try_begin_submit("old-refusal", archived["old-refusal"]["spec_sha256"])
                self.assertEqual(replay["action"], "reject")
                self.assertEqual(replay["error_code"], "quota_exceeded")
                self.assertEqual(restarted._legacy_path.read_bytes(), original)
                self.assertTrue(restarted._legacy_archive_path.is_file())

    def test_submission_store_terminal_replay_fingerprint_precedence_matches_installed_paths(self):
        from fleetkit.exec_client import SubmissionStore

        for api_name in ("record_local_pre_send_refusal", "try_commission_and_begin_submit"):
            for same_fp, same_digest in ((True, False), (False, True)):
                with self.subTest(api=api_name, same_fp=same_fp, same_digest=same_digest), tempfile.TemporaryDirectory() as td:
                    store = SubmissionStore(Path(td) / "replays.json")
                    key = "exact-refusal"
                    stored = {
                        "state": "rejected", "spec_sha256": "a" * 64, "work_id": "",
                        "error_code": "approval_revoked", "caller_fingerprint": "stored-fingerprint",
                    }
                    store._save({"entries": {key: stored}})
                    before = {
                        str(item.relative_to(td)): item.read_bytes()
                        for item in Path(td).rglob("*") if item.is_file()
                    }
                    incoming_digest = stored["spec_sha256"] if same_digest else "b" * 64
                    refusal_meta = {"caller_fingerprint": "stored-fingerprint" if same_fp else "foreign-fingerprint"}
                    if api_name == "record_local_pre_send_refusal":
                        reply = store.record_local_pre_send_refusal(key, incoming_digest, "different", refusal_meta=refusal_meta)
                    else:
                        commission = mock.Mock(side_effect=AssertionError("terminal replay reached commission"))
                        reply = store.try_commission_and_begin_submit(
                            key, incoming_digest, commission, refusal_meta=refusal_meta,
                        )
                        commission.assert_not_called()
                    self.assertEqual(reply["error_code"], "approval_revoked" if same_fp else "spec_digest_mismatch")
                    after = {
                        str(item.relative_to(td)): item.read_bytes()
                        for item in Path(td).rglob("*") if item.is_file()
                    }
                    self.assertEqual(after, before)

    def test_submission_store_read_only_refusal_inspection_preserves_v1_archive_tree(self):
        from fleetkit.exec_client import SubmissionStore

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "submissions.json"
            archive = SubmissionStore(path).archive_path
            archived = {
                "state": "rejected", "spec_sha256": "a" * 64, "work_id": "",
                "error_code": "approval_revoked", "owner": "owner-scope",
                "supervisor_id": "supervisor-scope", "environment": "production",
                "worker": "worker-exact", "idempotency_key": "idem-exact",
                "settlement_ack": "rejected:idem-exact", "settlement_kind": "consumed_refusal",
            }
            archive.write_text(json.dumps({"entries": {"refusal": archived}}), encoding="utf-8")
            os.chmod(archive, 0o600)
            store = SubmissionStore(path)
            before = {
                str(item.relative_to(td)): item.read_bytes()
                for item in Path(td).rglob("*") if item.is_file()
            }
            self.assertEqual(store.inspect_entry("refusal"), archived)
            page = store.list_authorized_refusal_page(
                owner="owner-scope", supervisor_id="supervisor-scope", environment="production",
            )
            self.assertEqual(page["by_worker"]["worker-exact"][0]["domain_key"], "refusal")
            self.assertEqual(store.list_authorized_refusals(
                owner="owner-scope", supervisor_id="supervisor-scope", environment="production",
            )["worker-exact"][0]["error_code"], "approval_revoked")
            after = {
                str(item.relative_to(td)): item.read_bytes()
                for item in Path(td).rglob("*") if item.is_file()
            }
            self.assertEqual(after, before)

    def test_submission_store_foreign_v2_transaction_refuses_without_deleting_authority(self):
        from fleetkit.exec_client import CodecError, SubmissionStore
        import uuid

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "submissions.json"
            store = SubmissionStore(path)
            store_id = str(uuid.uuid4())
            old_root = path.with_name(path.stem + "-entries")
            old_root.mkdir(mode=0o700)
            (old_root / "index").mkdir(mode=0o700)
            entry = {"state": "transport_queued", "spec_sha256": "a" * 64, "work_id": ""}
            name = store._entry_name("old")
            shard = old_root / name[:2]
            shard.mkdir(mode=0o700)
            entry_path = shard / name
            entry_path.write_text(json.dumps({"schema": store._ENTRY_SCHEMA, "domain_key": "old", "entry": entry}), encoding="utf-8")
            os.chmod(entry_path, 0o600)
            manifest = {"schema": store._LEGACY_MANIFEST_SCHEMA, "generation": 1, "entries_dir": old_root.name, "legacy_files": []}
            manifest_raw = json.dumps(manifest, sort_keys=True).encode("utf-8")
            path.write_bytes(manifest_raw)
            os.chmod(path, 0o600)
            sources = store._v2_source_facts(manifest, manifest_raw)
            transaction = store._new_migration_tx(store_id, old_root.name, sources)
            store._atomic_json(store._migration_tx_path, transaction, store._MAX_TRANSACTION_BYTES)
            lock_path = path.with_name(path.name + ".lock")
            lock_path.write_bytes(b"")
            os.chmod(lock_path, 0o600)
            before = {
                str(item.relative_to(td)): item.read_bytes()
                for item in Path(td).rglob("*") if item.is_file()
            }
            with self.assertRaises(CodecError) as refused:
                store.get("old")
            self.assertEqual(refused.exception.code, "submission_store_migration_conflict")
            after = {
                str(item.relative_to(td)): item.read_bytes()
                for item in Path(td).rglob("*") if item.is_file()
            }
            self.assertEqual(after, before)

    def test_submission_store_live_rejection_and_archive_tombstone_merge_exactly(self):
        from fleetkit.exec_client import CodecError, SubmissionStore

        live = {
            "state": "rejected", "spec_sha256": "d" * 64, "work_id": "",
            "error_code": "approval_revoked", "settlement_ack": "ack-live",
            "owner": "owner-scope", "supervisor_id": "supervisor-scope",
            "worker": "worker-exact", "idempotency_key": "idem-exact",
            "environment": "production",
        }
        tombstone = dict(live, tombstone=True, settlement_kind="consumed_refusal")
        for conflict in (False, True):
            with self.subTest(conflict=conflict), tempfile.TemporaryDirectory() as td:
                path = Path(td) / "submissions.json"
                path.write_text(json.dumps({"entries": {"refusal": live}}), encoding="utf-8")
                archived = dict(tombstone)
                if conflict:
                    archived["error_code"] = "different_refusal"
                SubmissionStore(path).archive_path.write_text(json.dumps({"entries": {"refusal": archived}}), encoding="utf-8")
                store = SubmissionStore(path)
                if conflict:
                    with self.assertRaises(CodecError) as raised:
                        store.get("refusal")
                    self.assertEqual(raised.exception.code, "submission_store_migration_conflict")
                else:
                    self.assertEqual(store.get("refusal"), live)

    def test_submission_store_full_and_rename_failures_preserve_legacy_source_and_retry(self):
        from fleetkit.exec_client import CodecError, SubmissionStore

        for failure in ("entry-full", "legacy-copy"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as td:
                path = Path(td) / "submissions.json"
                exact = {"state": "transport_queued", "spec_sha256": "a" * 64, "work_id": ""}
                original = json.dumps({"entries": {"key": exact}}, sort_keys=True).encode("utf-8")
                path.write_bytes(original)
                store = SubmissionStore(path)
                real_replace, real_link = os.replace, os.link

                def fail_replace(source, destination):
                    if failure == "entry-full" and Path(destination) == store._entry_path("key"):
                        raise OSError(28, "simulated quota failure")
                    return real_replace(source, destination)

                def fail_link(source, destination):
                    if failure == "legacy-copy" and Path(destination) == store._legacy_path:
                        raise OSError(5, "simulated link failure")
                    return real_link(source, destination)

                with mock.patch("fleetkit.exec_client.client.os.replace", side_effect=fail_replace), mock.patch("fleetkit.exec_client.client.os.link", side_effect=fail_link):
                    with self.assertRaises(CodecError) as raised:
                        store.get("key")
                self.assertEqual(path.read_bytes(), original)
                self.assertIn(raised.exception.code, ("submission_store_io_full", "submission_store_io_error"))
                self.assertEqual(SubmissionStore(path).get("key"), exact)

    def test_submission_store_repairs_owned_legacy_artifact_mode_and_refuses_foreign_owner(self):
        from fleetkit.exec_client import CodecError, SubmissionStore

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "submissions.json"
            exact = {"state": "transport_queued", "spec_sha256": "a" * 64, "work_id": ""}
            raw = json.dumps({"entries": {"key": exact}}, sort_keys=True).encode("utf-8")
            path.write_bytes(raw)
            os.chmod(path, 0o600)
            store = SubmissionStore(path)
            store._legacy_path.write_bytes(raw)
            os.chmod(store._legacy_path, 0o640)
            self.assertEqual(store.get("key"), exact)
            self.assertEqual(os.lstat(store._legacy_path).st_mode & 0o777, 0o600)
            self.assertEqual(store._legacy_path.read_bytes(), raw)

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "foreign.json"
            path.write_bytes(raw)
            os.chmod(path, 0o600)
            store = SubmissionStore(path)
            store._legacy_path.write_bytes(raw)
            os.chmod(store._legacy_path, 0o600)
            real_lstat = os.lstat
            foreign_uid = os.geteuid() + 1

            def foreign_artifact(value):
                info = real_lstat(value)
                if Path(value) == store._legacy_path:
                    changed = list(info)
                    changed[4] = foreign_uid
                    return os.stat_result(changed)
                return info

            with mock.patch("fleetkit.exec_client.client.os.lstat", side_effect=foreign_artifact):
                with self.assertRaises(CodecError) as refused:
                    store.get("key")
            self.assertEqual(refused.exception.code, "unsafe_submission_store")
            self.assertEqual(path.read_bytes(), raw)

    def test_submission_store_keeps_101_separate_process_writes(self):
        from fleetkit.exec_client import SubmissionStore

        process_count = 101
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "submissions.json"
            env = dict(os.environ, PYTHONPATH=str(REPO_ROOT))
            barrier = Path(td) / "race-barrier"
            barrier.mkdir()
            processes = []
            for index in range(process_count):
                domain_key = "shared-collision" if index % 2 == 0 else "proc-%d" % index
                ready = barrier / ("ready-%03d" % index)
                started = barrier / ("started-%03d" % index)
                code = (
                    "import json,time,pathlib; from fleetkit.exec_client import SubmissionStore; "
                    f"pathlib.Path({str(ready)!r}).write_text('1'); "
                    f"go=pathlib.Path({str(barrier / 'go')!r}); "
                    "deadline=time.monotonic()+60; "
                    "\nwhile time.monotonic()<deadline and not go.exists(): time.sleep(0.001)\n"
                    "assert go.exists(), 'shared start barrier timed out'; "
                    f"pathlib.Path({str(started)!r}).write_text(str(time.time_ns())); "
                    f"s=SubmissionStore({str(path)!r}); "
                    f"d=s.try_begin_submit({domain_key!r}, '{index:064x}'); "
                    "print(json.dumps(d, sort_keys=True))"
                )
                processes.append(subprocess.Popen(
                    [sys.executable, "-c", code], env=env,
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                ))
            deadline = time.monotonic() + 60
            while len(list(barrier.glob("ready-*"))) < process_count and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertEqual(len(list(barrier.glob("ready-*"))), process_count)
            (barrier / "go").write_text("go")
            decisions = []
            for process in processes:
                stdout, stderr = process.communicate(timeout=60)
                self.assertEqual(process.returncode, 0, stdout + stderr)
                decisions.append(json.loads(stdout))
            starts = sorted(int(item.read_text()) for item in barrier.glob("started-*"))
            self.assertEqual(len(starts), process_count)
            self.assertTrue(any(right - left <= 50_000_000 for left, right in zip(starts, starts[1:])))
            store = SubmissionStore(path)
            odd = [i for i in range(process_count) if i % 2]
            for index in odd:
                self.assertEqual(store.get(f"proc-{index}")["spec_sha256"], f"{index:064x}")
                self.assertEqual(store.get(f"proc-{index}")["state"], "transport_queued")
            self.assertEqual(sum(d["action"] == "allow_initial_submit" for d in decisions), len(odd) + 1)
            shared = store.get("shared-collision")
            self.assertEqual(shared["state"], "indeterminate")

    def test_submission_store_old_transaction_and_8195_hot_shard_pages_exactly(self):
        from fleetkit.exec_client import CodecError, SubmissionStore

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "submissions.json"
            source = {"entries": {"old": {
                "state": "transport_queued", "spec_sha256": "a" * 64, "work_id": "",
            }}}
            original = json.dumps(source, sort_keys=True).encode("utf-8")
            path.write_bytes(original)
            os.chmod(path, 0o600)
            old_tx = {
                "store_id": str(__import__("uuid").uuid4()), "generation": 1,
                "base_path": str(path.resolve()), "sources": [],
            }
            Path(str(path) + ".migration-transaction").write_text(json.dumps(old_tx), encoding="utf-8")
            os.chmod(Path(str(path) + ".migration-transaction"), 0o600)
            self.assertEqual(SubmissionStore(path).get("old")["spec_sha256"], "a" * 64)

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "hot.json"
            store = SubmissionStore(path)
            manifest = store._ensure_manifest()
            target_shard = "aa"
            desired = 8195
            keys = []
            nonce = 0
            while len(keys) < desired:
                candidate = "hot-exact-%d" % nonce
                nonce += 1
                if store._entry_name(candidate).startswith(target_shard):
                    keys.append(candidate)
            shard = store.entries_dir / target_shard
            index_shard = store.entries_dir / "index" / target_shard
            shard.mkdir(mode=0o700, parents=True, exist_ok=True)
            index_shard.mkdir(mode=0o700, parents=True, exist_ok=True)
            self.assertGreaterEqual(len(set(keys)), 8192)
            for index, domain_key in enumerate(keys):
                entry = {
                    "state": "rejected", "spec_sha256": f"{index:064x}", "work_id": "",
                    "owner": "owner-scope", "supervisor_id": "supervisor-scope",
                    "worker": "worker-exact", "idempotency_key": "idem-%d" % index,
                    "environment": "production", "error_code": "approval_revoked",
                }
                binding = store._entry_binding(domain_key, store._entry_path(domain_key), manifest)
                entry_path = store._entry_path(domain_key)
                index_path = store._index_path(domain_key)
                entry_path.write_text(json.dumps({**binding, "entry": entry}, sort_keys=True), encoding="utf-8")
                index_path.write_text(json.dumps(binding, sort_keys=True), encoding="utf-8")
                os.chmod(entry_path, 0o600)
                os.chmod(index_path, 0o600)

            seen = set()
            cursor = ""
            reached_known_bound = False
            while True:
                try:
                    page = store.list_authorized_refusal_page(
                        owner="owner-scope", supervisor_id="supervisor-scope",
                        environment="production", cursor=cursor, page_size=store._MAX_PAGE_FILES,
                    )
                except CodecError as bounded:
                    self.assertEqual(bounded.code, "submission_store_scan_bound")
                    print("first_known_hot_shard_refusal=%s error=%s" % (str(bounded), bounded.code))
                    reached_known_bound = True
                    break
                for item in page["by_worker"]["worker-exact"]:
                    self.assertNotIn(item["domain_key"], seen)
                    seen.add(item["domain_key"])
                if not page["truncated"]:
                    break
                cursor = page["next_cursor"]
            self.assertTrue(reached_known_bound)
            self.assertEqual(len(seen), store._MAX_HOT_SHARD_ENTRIES)
            self.assertTrue(seen < set(keys))
            self.assertFalse(set(keys) == seen)
            self.assertTrue(all(store._entry_name(key).startswith(target_shard) for key in keys))

            first = store.list_authorized_refusal_page(
                owner="owner-scope", supervisor_id="supervisor-scope",
                environment="production", page_size=1,
            )
            store._write_entry("mutation-after-page", {
                "state": "transport_queued", "spec_sha256": "b" * 64, "work_id": "",
            })
            with self.assertRaises(CodecError) as changed:
                store.list_authorized_refusal_page(
                    owner="owner-scope", supervisor_id="supervisor-scope",
                    environment="production", cursor=first["next_cursor"], page_size=1,
                )
            self.assertEqual(changed.exception.code, "submission_store_snapshot_changed")

    def test_submission_store_temps_are_store_owned_and_recover_post_link_hardlinks(self):
        from fleetkit.exec_client import SubmissionStore

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            first = SubmissionStore(root / "first.json")
            second = SubmissionStore(root / "second.json")
            first_fd, first_name = tempfile.mkstemp(prefix=first._temp_prefix(), dir=td)
            second_fd, second_name = tempfile.mkstemp(prefix=second._temp_prefix(), dir=td)
            os.close(first_fd)
            os.close(second_fd)
            first_temp, second_temp = Path(first_name), Path(second_name)
            second.get("never-seen")
            self.assertTrue(first_temp.exists())
            self.assertFalse(second_temp.exists())

            os.link(first_temp, first._legacy_path)
            linked_inode = os.lstat(first._legacy_path).st_ino
            self.assertEqual(os.lstat(first._legacy_path).st_nlink, 2)
            first._cleanup_private_temps(root)
            self.assertFalse(first_temp.exists())
            self.assertEqual(os.lstat(first._legacy_path).st_nlink, 1)
            self.assertNotEqual(os.lstat(first._legacy_path).st_ino, linked_inode)

    def test_submission_store_authorized_refusal_pagination_and_scope_are_exact(self):
        from fleetkit.exec_client import CodecError, SubmissionStore

        with tempfile.TemporaryDirectory() as td:
            store = SubmissionStore(Path(td) / "submissions.json")
            entries = {}
            for index in range(3):
                entries[f"ref-{index}"] = {
                    "state": "rejected", "spec_sha256": f"{index:064x}", "work_id": "",
                    "owner": "owner-scope", "supervisor_id": "supervisor-scope",
                    "worker": f"worker-{index}", "idempotency_key": f"idem-{index}",
                    "environment": "production" if index < 2 else "staging",
                    "error_code": "approval_revoked",
                }
            store._save({"entries": entries})
            cursor = ""
            seen_workers = set()
            page_count = 0
            while True:
                page = store.list_authorized_refusal_page(
                    owner="owner-scope", supervisor_id="supervisor-scope",
                    environment="production", cursor=cursor, page_size=1,
                )
                page_count += 1
                seen_workers.update(page["by_worker"])
                if not page["truncated"]:
                    break
                self.assertNotEqual(page["next_cursor"], cursor)
                if page["truncated"] and not cursor:
                    with self.assertRaises(CodecError):
                        store.list_authorized_refusal_page(
                            owner="foreign-owner", supervisor_id="supervisor-scope",
                            environment="production", cursor=page["next_cursor"], page_size=1,
                        )
                    with self.assertRaises(CodecError):
                        store.list_authorized_refusal_page(
                            owner="owner-scope", supervisor_id="supervisor-scope",
                            environment="production", cursor="aa/" + "0" * 64 + ".json", page_size=1,
                        )
                cursor = page["next_cursor"]
            self.assertGreater(page_count, 1)
            self.assertEqual(seen_workers, {"worker-0", "worker-1"})
            exact, error = store.get_authorized_refusal(
                owner="owner-scope", supervisor_id="supervisor-scope",
                worker="worker-0", idempotency_key="idem-0", environment="production",
            )
            self.assertEqual(error, "")
            self.assertEqual(exact["domain_key"], "ref-0")
            missing, error = store.get_authorized_refusal(
                owner="owner-scope", supervisor_id="supervisor-scope",
                worker="worker-2", idempotency_key="idem-2", environment="production",
            )
            self.assertIsNone(missing)
            self.assertEqual(error, "")

    def test_submission_store_corrupt_entry_is_per_key_and_safe_paths_are_refused(self):
        from fleetkit.exec_client import CodecError, SubmissionStore

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "submissions.json"
            store = SubmissionStore(path)
            store._save({"entries": {
                "healthy": {"state": "admitted", "spec_sha256": "a" * 64, "work_id": "wrk_healthy"},
                "broken": {"state": "indeterminate", "spec_sha256": "b" * 64, "work_id": ""},
            }})
            broken = store._entry_path("broken")
            broken.write_bytes(b"not json")
            self.assertEqual(store.get("healthy")["work_id"], "wrk_healthy")
            with self.assertRaises(CodecError):
                store.get("broken")

            other = Path(td) / "wrong-name.json"
            wrong = SubmissionStore(other)
            wrong._save({"entries": {"right": {"state": "transport_queued", "spec_sha256": "c" * 64, "work_id": ""}}})
            entry = wrong._entry_path("right")
            doc = json.loads(entry.read_text(encoding="utf-8"))
            doc["domain_key"] = "other"
            entry.write_text(json.dumps(doc), encoding="utf-8")
            with self.assertRaises(CodecError) as raised:
                wrong.get("right")
            self.assertEqual(raised.exception.code, "submission_entry_identity_mismatch")

            symlink = Path(td) / "symlink.json"
            symlink.symlink_to(path)
            with self.assertRaises(CodecError):
                SubmissionStore(symlink).get("healthy")

    def test_submission_store_missing_membership_and_settlement_proof_are_immutable(self):
        from fleetkit.exec_client import CodecError, SubmissionStore

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "settlements.json"
            store = SubmissionStore(path)
            key = "exact-refusal"
            entry = {
                "state": "rejected", "spec_sha256": "a" * 64, "work_id": "",
                "error_code": "approval_revoked", "idempotency_key": "idem-exact",
            }
            store._save({"entries": {key: entry}})
            expected_ack = "rejected:" + entry["idempotency_key"]
            self.assertFalse(store.mark_refusal_settled(key, entry["spec_sha256"], entry["idempotency_key"], "ack-A"))
            self.assertTrue(store.mark_refusal_settled(key, entry["spec_sha256"], entry["idempotency_key"], expected_ack))
            exact_bytes = store._entry_path(key).read_bytes()
            self.assertTrue(store.mark_refusal_settled(key, entry["spec_sha256"], entry["idempotency_key"], expected_ack))
            self.assertEqual(store._entry_path(key).read_bytes(), exact_bytes)
            self.assertFalse(store.mark_refusal_settled(key, entry["spec_sha256"], "other-idem", "rejected:other-idem"))
            foreign_entry = dict(store.get(key), settlement_ack="foreign-proof")
            store._write_entry(key, foreign_entry)
            foreign_bytes = store._entry_path(key).read_bytes()
            with self.assertRaises(CodecError) as conflict:
                store.mark_refusal_settled(key, entry["spec_sha256"], entry["idempotency_key"], expected_ack)
            self.assertEqual(conflict.exception.code, "settlement_ack_conflict")
            self.assertEqual(store._entry_path(key).read_bytes(), foreign_bytes)

            store._entry_path(key).unlink()
            with self.assertRaises(CodecError) as missing:
                store.get(key)
            self.assertEqual(missing.exception.code, "missing_submission_entry")
            self.assertEqual(store.get("never-seen"), None)

            store._save({"entries": {key: entry}})
            envelope_path = store._entry_path(key)
            envelope = json.loads(envelope_path.read_text(encoding="utf-8"))
            envelope["store_id"] = "00000000-0000-4000-8000-000000000000"
            envelope_path.write_text(json.dumps(envelope), encoding="utf-8")
            os.chmod(envelope_path, 0o600)
            with self.assertRaises(CodecError) as foreign:
                store.get(key)
            self.assertEqual(foreign.exception.code, "submission_entry_namespace_mismatch")

    def test_submission_store_recovers_exact_membership_and_supports_max_domain_key(self):
        from fleetkit.exec_client import CodecError, SubmissionStore

        with tempfile.TemporaryDirectory() as td:
            store = SubmissionStore(Path(td) / "submissions.json")
            exact_key = "\"" + ("k" * (store._MAX_DOMAIN_KEY_BYTES - 1))
            entry = {
                "state": "rejected", "spec_sha256": "a" * 64, "work_id": "",
                "owner": "owner-scope", "supervisor_id": "supervisor-scope",
                "worker": "worker-exact", "idempotency_key": "idem-exact",
                "environment": "production", "error_code": "approval_revoked",
            }
            store._save({"entries": {exact_key: entry}})
            index_path = store._index_path(exact_key)
            index_path.unlink()
            self.assertEqual(store.get(exact_key), entry)
            self.assertTrue(index_path.is_file())
            index_path.unlink()
            entry_bytes = store._entry_path(exact_key).read_bytes()
            with self.assertRaises(CodecError) as missing_index:
                store.list_authorized_refusal_page(
                    owner="owner-scope", supervisor_id="supervisor-scope", environment="production"
                )
            self.assertEqual(missing_index.exception.code, "corrupt_submission_entry_index")
            self.assertFalse(index_path.exists())
            self.assertEqual(store._entry_path(exact_key).read_bytes(), entry_bytes)
            self.assertEqual(store.get(exact_key), entry)
            page = store.list_authorized_refusal_page(
                owner="owner-scope", supervisor_id="supervisor-scope", environment="production"
            )
            self.assertEqual(page["by_worker"]["worker-exact"][0]["domain_key"], exact_key)
            self.assertTrue(index_path.is_file())

            copied = index_path.with_name("f" * 64 + ".idx")
            copied.write_bytes(index_path.read_bytes())
            os.chmod(copied, 0o600)
            with self.assertRaises(CodecError) as mismatch:
                store.list_authorized_refusal_page(
                    owner="owner-scope", supervisor_id="supervisor-scope", environment="production"
                )
            self.assertEqual(mismatch.exception.code, "submission_entry_index_mismatch")

    def test_submission_store_rebases_preparation_and_fences_mutating_pages(self):
        from fleetkit.exec_client import CodecError, SubmissionStore

        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "submissions.json"
            path.write_text(json.dumps({"entries": {"old": {
                "state": "transport_queued", "spec_sha256": "a" * 64, "work_id": "",
            }}}), encoding="utf-8")
            store = SubmissionStore(path)
            with mock.patch.object(store, "_migration_after_entry_files", side_effect=RuntimeError("crash")):
                with self.assertRaisesRegex(RuntimeError, "crash"):
                    store.get("old")
            path.write_text(json.dumps({"entries": {"new": {
                "state": "transport_queued", "spec_sha256": "b" * 64, "work_id": "",
            }}}), encoding="utf-8")
            restarted = SubmissionStore(path)
            self.assertIsNone(restarted.get("old"))
            self.assertEqual(restarted.get("new")["spec_sha256"], "b" * 64)

            refusal = {
                "state": "rejected", "spec_sha256": "c" * 64, "work_id": "",
                "owner": "owner-scope", "supervisor_id": "supervisor-scope",
                "worker": "worker-exact", "idempotency_key": "idem-exact",
                "environment": "production", "error_code": "approval_revoked",
            }
            restarted._write_entry("refusal", refusal)
            page = restarted.list_authorized_refusal_page(
                owner="owner-scope", supervisor_id="supervisor-scope",
                environment="production", page_size=1,
            )
            restarted._write_entry("later", dict(refusal, idempotency_key="idem-later", worker="worker-later"))
            with self.assertRaises(CodecError) as changed:
                restarted.list_authorized_refusal_page(
                    owner="owner-scope", supervisor_id="supervisor-scope",
                    environment="production", cursor=page["next_cursor"], page_size=1,
                )
            self.assertEqual(changed.exception.code, "submission_store_snapshot_changed")

            manifest = json.loads(path.read_text(encoding="utf-8"))
            final_tree = Path(td) / manifest["entries_dir"]
            exact_final = {
                str(item.relative_to(final_tree)): item.read_bytes()
                for item in final_tree.rglob("*") if item.is_file()
            }
            path.unlink()
            with self.assertRaises(CodecError) as preserved:
                SubmissionStore(path).get("refusal")
            self.assertEqual(preserved.exception.code, "submission_store_migration_conflict")
            after = {
                str(item.relative_to(final_tree)): item.read_bytes()
                for item in final_tree.rglob("*") if item.is_file()
            }
            self.assertEqual(after, exact_final)

    def test_t1_direct_invented_roles_and_utf8_brief_digests(self):
        # Verify ASCII and Unicode shared brief digest vectors
        self.assertEqual(ec.compute_brief_digest(ASCII_BRIEF), (ASCII_SHA256, ASCII_BYTES))
        self.assertEqual(ec.compute_brief_digest(UNICODE_BRIEF), (UNICODE_SHA256, UNICODE_BYTES))

        # Built-in client-only invented role "policy-auditor"
        spec1 = ec.translate_role_to_workspec(
            role_name="policy-auditor",
            operation_id="op_direct_1",
            idempotency_key="idem_audit_1",
            repo="acme-org/widget-service",
            ref="main",
            brief_text=ASCII_BRIEF,
            deadline_epoch_s=1797876000,
            supervisor_delivery_target="supervisor-alpha",
            correlation_id="ask-42",
        )
        res1 = ec.admit_workspec(spec1, _origin("direct"))
        self.assertEqual(res1["decision"], "admit")
        self.assertTrue(res1["work_id"].startswith("wrk_"))
        self.assertEqual(len(res1["spec_sha256"]), 64)

        # Dynamically defined test-time-only role (never registered in any platform/kernel table)
        with tempfile.TemporaryDirectory() as td:
            cat_path = Path(td) / "role-catalog.json"
            cat_doc = {
                "schema": "fleetkit.role_catalog.v1",
                "roles": {
                    "compliance-scout": {
                        "client_label": "compliance-scout",
                        "description": "Test-time invented role proving zero platform coupling.",
                        "authority": {
                            "effect_class": "artifact_only",
                            "repo_access": "read",
                            "landing_policy": "none",
                            "preview_access": "none",
                            "egress_profile": "read_only",
                            "delegation": {"allowed": False, "max_depth": 0, "max_children": 0},
                        },
                        "proof_requirement": "turn_evidence",
                        "require_task_output": True,
                        "default_limits": {"timeout_seconds": 300, "max_seats": 1, "max_brief_bytes": 65536},
                    }
                },
            }
            cat_path.write_text(json.dumps(cat_doc), encoding="utf-8")
            spec2 = ec.translate_role_to_workspec(
                role_name="compliance-scout",
                operation_id="op_dynamic_1",
                idempotency_key="idem_dynamic_1",
                repo="acme-org/widget-service",
                ref="main",
                brief_text=UNICODE_BRIEF,
                deadline_epoch_s=1797876000,
                catalog_path=cat_path,
            )
            self.assertEqual(spec2["brief"]["bytes"], UNICODE_BYTES)
            self.assertEqual(spec2["brief"]["sha256"], UNICODE_SHA256)
            res2 = ec.admit_workspec(spec2, _origin("direct"))
            self.assertEqual(res2["decision"], "admit")
            self.assertEqual(spec2["client_label"], "compliance-scout")

    def test_t2_direct_vs_delegated_parity_envelopes_and_disjoint_domains(self):
        direct_spec = ec.translate_role_to_workspec(
            role_name="policy-auditor",
            operation_id="op_direct_attempt",
            idempotency_key="idem_shared_parity",
            repo="acme-org/widget-service",
            ref="main",
            brief_text=UNICODE_BRIEF,
            deadline_epoch_s=1797876000,
        )
        delegated_spec = ec.translate_role_to_workspec(
            role_name="policy-auditor",
            operation_id="op_caretaker_attempt",
            idempotency_key="idem_shared_parity",
            repo="acme-org/widget-service",
            ref="main",
            brief_text=UNICODE_BRIEF,
            deadline_epoch_s=1797876000,
        )
        # Canonical capability payload digest is byte-identical across direct and delegated paths
        self.assertEqual(ec.canonical_spec_sha256(direct_spec), ec.canonical_spec_sha256(delegated_spec))

        # All three transport envelopes carry the exact same WorkSpec v1
        http_env = ec.make_http_envelope(direct_spec)
        queue_env = ec.make_queue_inline_envelope(direct_spec)
        blob_env, blob_bytes = ec.make_queue_blob_envelope(direct_spec, "payload/op_direct_attempt.json")
        child_env = ec.make_child_file_envelope([delegated_spec])

        self.assertEqual(ec.validate_envelope(http_env, "http"), [direct_spec])
        self.assertEqual(ec.validate_envelope(queue_env, "queue"), [direct_spec])
        self.assertEqual(ec.validate_envelope(blob_env, "queue", blob_loader=lambda _p: blob_bytes), [direct_spec])
        self.assertEqual(ec.validate_envelope(child_env, "child_file"), [delegated_spec])

        # Disjoint key domains produce distinct work_id values for the same idempotency_key
        r_direct = ec.admit_workspec(direct_spec, _origin("direct"))
        r_deleg = ec.admit_workspec(delegated_spec, _origin("delegated"))
        self.assertEqual(r_direct["decision"], "admit")
        self.assertEqual(r_deleg["decision"], "admit")
        self.assertNotEqual(r_direct["work_id"], r_deleg["work_id"])

        # Inactive parent is refused fail-closed
        for bad_state in ("done", "cancelled", "cancelling", "failed", "indeterminate"):
            r_bad = ec.admit_workspec(delegated_spec, _origin("delegated", parent_state=bad_state))
            self.assertEqual(r_bad["decision"], "reject")
            self.assertEqual(r_bad["error_code"], "parent_not_active")

    def test_t3_monotonic_narrowing_refuses_every_widening_dimension(self):
        base_spec = ec.translate_role_to_workspec(
            role_name="policy-auditor",
            operation_id="op_narrow",
            idempotency_key="idem_narrow",
            repo="acme-org/widget-service",
            ref="main",
            brief_text=ASCII_BRIEF,
            deadline_epoch_s=1797876000,
        )

        # 1. Disallowed repo
        r = ec.admit_workspec(base_spec, _origin("delegated", allowed_repos=["acme-org/other-repo"]))
        self.assertEqual((r["decision"], r["error_code"]), ("reject", "unauthorized_origin"))

        # 2. Effect widening
        r = ec.admit_workspec(base_spec, _origin("delegated", grant_ceiling=_base_ceiling(effect_class="read_only")))
        self.assertEqual((r["decision"], r["error_code"]), ("reject", "authority_widening"))

        # 3. Egress widening
        w_egress = json.loads(json.dumps(base_spec))
        w_egress["authority"]["egress_profile"] = "standard"
        r = ec.admit_workspec(w_egress, _origin("delegated", grant_ceiling=_base_ceiling(egress_profile="read_only")))
        self.assertEqual((r["decision"], r["error_code"]), ("reject", "authority_widening"))

        # 4. Preview widening
        w_prev = json.loads(json.dumps(base_spec))
        w_prev["authority"]["preview_access"] = "read"
        r = ec.admit_workspec(w_prev, _origin("delegated", grant_ceiling=_base_ceiling(preview_access="none")))
        self.assertEqual((r["decision"], r["error_code"]), ("reject", "authority_widening"))

        # 5. Exact landing destination bypass (main_gated does NOT grant arbitrary branch)
        coder_spec = ec.translate_role_to_workspec(
            role_name="coder",
            operation_id="op_coder_1",
            idempotency_key="idem_coder_1",
            repo="acme-org/widget-service",
            ref="main",
            branch="feat/x",
            landing_destination="refs/heads/unlisted-branch",
            brief_text=ASCII_BRIEF,
            deadline_epoch_s=1797876000,
        )
        r = ec.admit_workspec(coder_spec, _origin("direct", allowed_landing_destinations=["refs/heads/main"]))
        self.assertEqual((r["decision"], r["error_code"]), ("reject", "landing_gate_bypass_forbidden"))

        # 6. Delegation widening on delegated child (max_depth must be strictly < remaining_depth)
        ct_spec = ec.translate_role_to_workspec(
            role_name="caretaker",
            operation_id="op_ct_1",
            idempotency_key="idem_ct_1",
            repo="acme-org/widget-service",
            ref="main",
            brief_text=ASCII_BRIEF,
            deadline_epoch_s=1797876000,
        )
        r = ec.admit_workspec(
            ct_spec,
            _origin(
                "delegated",
                grant_ceiling=_base_ceiling(
                    github_api_access="write",
                    delegation={"allowed": True, "remaining_depth": 2, "remaining_children": 20},
                ),
            ),
        )
        self.assertEqual((r["decision"], r["error_code"]), ("reject", "delegation_forbidden"))

        # 6b. github_api_access widening above a read ceiling refused (isolate that dimension)
        github_spec = json.loads(json.dumps(ct_spec))
        github_spec["authority"]["github_api_access"] = "write"
        r = ec.admit_workspec(github_spec, _origin("direct", grant_ceiling=_base_ceiling(
            github_api_access="read",
            delegation={"allowed": True, "remaining_depth": 10, "remaining_children": 1_000_000},
        )))
        self.assertEqual((r["decision"], r["error_code"]), ("reject", "authority_widening"))

        # 7. Proof requirement downgrade below ceiling floor
        r = ec.admit_workspec(base_spec, _origin("direct", grant_ceiling=_base_ceiling(min_proof_requirement="verify_verdict")))
        self.assertEqual((r["decision"], r["error_code"]), ("reject", "proof_downgrade_forbidden"))

        # 8. Deadline & remaining timeout widening
        r = ec.admit_workspec(base_spec, _origin("delegated", grant_ceiling=_base_ceiling(remaining_timeout_seconds=120)))
        self.assertEqual((r["decision"], r["error_code"]), ("reject", "deadline_widening"))

        # 9. Quota exceeded (inflight cap)
        r = ec.admit_workspec(base_spec, _origin("delegated", grant_ceiling=_base_ceiling(max_inflight=5, current_inflight=5)))
        self.assertEqual((r["decision"], r["error_code"]), ("reject", "quota_exceeded"))

    def test_t4_transport_receipt_vs_admission_lost_reply_and_delayed_arrival(self):
        with tempfile.TemporaryDirectory() as td:
            store_path = Path(td) / "submissions.json"
            store = ec.SubmissionStore(store_path)
            dk = "direct:10:acme-owner:12:caller-alpha:10:idem_lost1"
            sha1 = "a" * 64
            sha2 = "b" * 64

            # Queue enqueue is NOT durable admission
            d1 = store.step(dk, sha1, "queue_enqueued")
            self.assertEqual(d1["next_state"], "transport_queued")
            self.assertFalse(d1["allow_new_execution"])

            # Lost reply transitions to indeterminate
            d2 = store.step(dk, sha1, "reply_lost")
            self.assertEqual(d2["next_state"], "indeterminate")
            self.assertEqual(d2["error_code"], "ambiguous_dispatch_no_replay")

            # Restart store from disk: blind retry is refused
            restarted = ec.SubmissionStore(store_path)
            d3 = restarted.step(dk, sha1, "submit_retry", incoming_spec_sha256=sha1)
            self.assertEqual(d3["action"], "reject")
            self.assertEqual(d3["error_code"], "ambiguous_dispatch_no_replay")
            self.assertFalse(d3["allow_new_execution"])

            # Absent lookup after uncertain send is NOT proof of no queued request: stays indeterminate
            d4 = restarted.step(dk, sha1, "lookup_absent_or_unknown")
            self.assertEqual(d4["next_state"], "indeterminate")
            self.assertFalse(d4["allow_new_execution"])

            # Delayed arrival later confirmed via authenticated scoped lookup recovers admitted with 0 new executions
            d5 = restarted.step(dk, sha1, "lookup_confirmed", work_id="wrk_delayed01", found_spec_sha256=sha1)
            self.assertEqual(d5["next_state"], "admitted")
            self.assertEqual(d5["action"], "recovered_admitted")
            self.assertEqual(d5["work_id"], "wrk_delayed01")
            self.assertFalse(d5["allow_new_execution"])

            # Same idempotency_key + same digest -> idempotent_replay; altered digest -> spec_digest_mismatch
            d6 = restarted.step(dk, sha1, "submit_retry", incoming_spec_sha256=sha1)
            self.assertEqual(d6["action"], "idempotent_replay")
            self.assertFalse(d6["allow_new_execution"])

            d7 = restarted.step(dk, sha1, "submit_retry", incoming_spec_sha256=sha2)
            self.assertEqual(d7["action"], "reject")
            self.assertEqual(d7["error_code"], "spec_digest_mismatch")

    def test_t5_task_proof_and_durable_generation_fenced_supervisor_ack_across_restart(self):
        ev_sha = "c" * 64
        prompt_sha = "d" * 64
        base_te = {
            "schema": "turn_evidence.v1",
            "work_id": "wrk_01",
            "session_id": "ses_01",
            "turn_num": 1,
            "cmd_id": "cmd_01",
            "prompt_sha256": prompt_sha,
            "turn_nonce": "nonce_01",
            "consumed": True,
            "classification": "consumed_with_output",
            "exit_code": 0,
            "noop_reason": "",
            "failure_reason": "",
            "fresh_artifacts": [],
            "evidence_sha256": ev_sha,
        }
        common = dict(
            expected_work_id="wrk_01", expected_session_id="ses_01", expected_turn_num=1,
            expected_cmd_id="cmd_01", expected_prompt_sha256=prompt_sha, expected_turn_nonce="nonce_01",
        )

        # Exit code 0 with 0 fresh artifacts fails closed
        c_empty = ec.evaluate_work_completion(proof_requirement="turn_evidence", require_task_output=True, turn_evidence=base_te, **common)
        self.assertEqual(c_empty["terminal_state"], "failed")
        self.assertFalse(c_empty["proof_satisfied"])
        self.assertEqual(c_empty["error_code"], "proof_missing_or_invalid")

        # Stale turn_nonce fails closed
        stale_te = dict(base_te, turn_nonce="nonce_stale", fresh_artifacts=[{"path": "report.md", "sha256": ev_sha, "bytes": 42}])
        c_stale = ec.evaluate_work_completion(proof_requirement="turn_evidence", require_task_output=True, turn_evidence=stale_te, **common)
        self.assertEqual(c_stale["terminal_state"], "failed")
        self.assertFalse(c_stale["proof_satisfied"])

        # consumed_valid_noop refused for required output / verdict / landing
        noop_te = dict(base_te, classification="consumed_valid_noop", noop_reason="nothing changed")
        c_noop = ec.evaluate_work_completion(proof_requirement="verify_verdict", require_task_output=True, turn_evidence=noop_te, **common)
        self.assertEqual(c_noop["terminal_state"], "failed")
        self.assertFalse(c_noop["proof_satisfied"])

        # failed_after_consumption preserves consumed=True and publishes 0 artifacts
        fac_te = dict(base_te, classification="failed_after_consumption", exit_code=1, fresh_artifacts=[{"path": "partial.md", "sha256": ev_sha, "bytes": 10}])
        c_fac = ec.evaluate_work_completion(proof_requirement="turn_evidence", require_task_output=True, turn_evidence=fac_te, **common)
        self.assertEqual(c_fac["terminal_state"], "failed")
        self.assertTrue(c_fac["consumed"])
        self.assertFalse(c_fac["publish_artifacts"])

        # Fresh bound artifact succeeds
        good_te = dict(base_te, fresh_artifacts=[{"path": "report.md", "sha256": ev_sha, "bytes": 1024}])
        c_good = ec.evaluate_work_completion(proof_requirement="turn_evidence", require_task_output=True, turn_evidence=good_te, **common)
        self.assertEqual(c_good["terminal_state"], "done")
        self.assertTrue(c_good["proof_satisfied"])
        self.assertTrue(c_good["publish_artifacts"])

        # Durable ResultReceipt persists across restart, wake never acks, generation-fenced ack across replacement
        with tempfile.TemporaryDirectory() as td:
            rpath = Path(td) / "receipts.json"
            rstore = ec.ReceiptStore(rpath)
            r1 = rstore.record_receipt(
                work_id="wrk_01", operation_id="op_01", idempotency_key="idem_01",
                origin="delegated", owner="acme-owner", parent_work_id="wrk_parent01",
                supervisor_id="supervisor-alpha", supervisor_generation=1,
                terminal_state="done", consumed=True, client_label="policy-auditor",
                resolved_rev="0" * 40,
                proof={"requirement": "turn_evidence", "satisfied": True, "evidence_sha256": ev_sha, "landed_sha": ""},
                artifacts=good_te["fresh_artifacts"], summary="completed with fresh turn evidence",
            )
            self.assertTrue(r1["result_id"].startswith("res_"))

            # Transport wake never marks receipt acknowledged
            w = rstore.record_transport_wake("acme-owner", "supervisor-alpha", 1, active_supervisor_gen=1)
            self.assertFalse(w["acked"])

            # Restart store: receipt automatically pending for re-delivery
            rstore2 = ec.ReceiptStore(rpath)
            pending = rstore2.pending_for_supervisor("acme-owner", "supervisor-alpha")
            self.assertEqual([p["result_id"] for p in pending], [r1["result_id"]])

            # Supervisor replaced (gen 1 -> gen 2): stale gen 1 ack is REFUSED even though receipt_gen == 1
            stale_ack = rstore2.submit_ack(
                owner="acme-owner", ack_supervisor="supervisor-alpha",
                ack_gen=1, active_supervisor_gen=2, ack_seq=1,
                ack_result_id=r1["result_id"], ack_work_id="wrk_01", disposition="accepted",
            )
            self.assertFalse(stale_ack["acked"])
            self.assertEqual(stale_ack["error_code"], "stale_supervisor_generation")

            # Unregistered disposition "rejected" is refused (no implicit mapping)
            bad_disp = rstore2.submit_ack(
                owner="acme-owner", ack_supervisor="supervisor-alpha",
                ack_gen=2, active_supervisor_gen=2, ack_seq=1,
                ack_result_id=r1["result_id"], ack_work_id="wrk_01", disposition="rejected",
            )
            self.assertFalse(bad_disp["acked"])

            # Replaced gen-2 supervisor acks with closed disposition "relaunch_requested"
            ok_ack = rstore2.submit_ack(
                owner="acme-owner", ack_supervisor="supervisor-alpha",
                ack_gen=2, active_supervisor_gen=2, ack_seq=1,
                ack_result_id=r1["result_id"], ack_work_id="wrk_01", disposition="relaunch_requested",
            )
            self.assertTrue(ok_ack["acked"])
            self.assertFalse(ok_ack["idempotent"])
            self.assertEqual(rstore2.pending_for_supervisor("acme-owner", "supervisor-alpha"), [])

            # Duplicate matching ack is idempotent; conflicting disposition fails closed with ack_conflict
            dup_ok = rstore2.submit_ack(
                owner="acme-owner", ack_supervisor="supervisor-alpha",
                ack_gen=2, active_supervisor_gen=2, ack_seq=1,
                ack_result_id=r1["result_id"], ack_work_id="wrk_01", disposition="relaunch_requested",
            )
            self.assertTrue(dup_ok["acked"])
            self.assertTrue(dup_ok["idempotent"])

            dup_conflict = rstore2.submit_ack(
                owner="acme-owner", ack_supervisor="supervisor-alpha",
                ack_gen=2, active_supervisor_gen=2, ack_seq=1,
                ack_result_id=r1["result_id"], ack_work_id="wrk_01", disposition="escalated",
            )
            self.assertFalse(dup_conflict["acked"])
            self.assertEqual(dup_conflict["error_code"], "ack_conflict")

    def test_t7_corrupt_inputs_origin_spoofing_and_no_secret_echo(self):
        # Missing & corrupt role catalog fail closed
        with self.assertRaises(ec.RoleCatalogError) as ctx:
            ec.load_role_catalog("/nonexistent/role-catalog.json")
        self.assertEqual(ctx.exception.code, "catalog_unreadable")

        with tempfile.TemporaryDirectory() as td:
            bad_cat = Path(td) / "dup.json"
            bad_cat.write_text('{"schema":"fleetkit.role_catalog.v1","roles":{},"roles":{}}', encoding="utf-8")
            with self.assertRaises(ec.RoleCatalogError) as ctx2:
                ec.load_role_catalog(bad_cat)
            self.assertEqual(ctx2.exception.code, "catalog_corrupt")

            bad_enum_cat = Path(td) / "bad-enum.json"
            bad_enum_cat.write_text(json.dumps({
                "schema": "fleetkit.role_catalog.v1",
                "roles": {
                    "bad-role": {
                        "client_label": "bad-role",
                        "description": "Invalid enum value.",
                        "authority": {
                            "effect_class": "super_admin",
                            "repo_access": "read",
                            "landing_policy": "none",
                            "preview_access": "none",
                            "egress_profile": "read_only",
                            "delegation": {"allowed": False, "max_depth": 0, "max_children": 0},
                        },
                        "proof_requirement": "turn_evidence",
                        "require_task_output": True,
                        "default_limits": {"timeout_seconds": 60, "max_seats": 1, "max_brief_bytes": 1024},
                    }
                },
            }), encoding="utf-8")
            with self.assertRaises(ec.RoleCatalogError) as ctx3:
                ec.load_role_catalog(bad_enum_cat)
            self.assertEqual(ctx3.exception.code, "catalog_corrupt")

        # Missing authenticated origin ceiling fails closed (no silent defaults)
        spec_tmp = ec.translate_role_to_workspec(
            role_name="policy-auditor", operation_id="op_no_orig", idempotency_key="idem_no_orig",
            repo="acme-org/widget-service", ref="main", brief_text=ASCII_BRIEF, deadline_epoch_s=1797876000,
        )
        no_ceil = ec.admit_workspec(spec_tmp, {"origin": "direct", "owner": "acme-owner"})
        self.assertEqual((no_ceil["decision"], no_ceil["error_code"]), ("reject", "unauthorized_origin"))

        # Duplicate JSON key rejected
        with self.assertRaises(ec.CodecError) as dctx:
            ec.parse_strict_json('{"schema":"workspec.v1","schema":"workspec.v1"}')
        self.assertEqual(dctx.exception.code, "unknown_field")

        # Client-asserted origin fields & unsupported schema fail closed without echoing secret values
        secret_val = "TOP_SECRET_VALUE_SHOULD_NOT_ECHO"
        spec = ec.translate_role_to_workspec(
            role_name="policy-auditor",
            operation_id="op_sec",
            idempotency_key="idem_sec",
            repo="acme-org/widget-service",
            ref="main",
            brief_text=ASCII_BRIEF,
            deadline_epoch_s=1797876000,
        )
        for bad_key in ("owner", "caller_id", "parent_work_id", "origin", "supervisor_generation"):
            spoofed = dict(spec, **{bad_key: secret_val})
            with self.assertRaises(ec.CodecError) as sctx:
                ec.validate_workspec(spoofed)
            self.assertEqual(sctx.exception.code, "unknown_field")
            self.assertNotIn(secret_val, str(sctx.exception))

        bad_ver = dict(spec, schema="workspec.v99")
        res = ec.admit_workspec(bad_ver, _origin("direct"))
        self.assertEqual((res["decision"], res["error_code"]), ("reject", "invalid_schema_version"))

        # Blob digest mismatch fails closed
        benv, _ = ec.make_queue_blob_envelope(spec, "payload/spec.json")
        with self.assertRaises(ec.CodecError) as bctx:
            ec.validate_envelope(benv, "queue", blob_loader=lambda _p: b"tampered-bytes")
        self.assertEqual(bctx.exception.code, "invalid_brief_digest")

    def test_absent_malformed_and_hash_mismatched_kernel_fail_closed(self):
        sample_params = json.loads(VECTORS_PATH.read_text(encoding="utf-8"))["vectors"][0]["params"]

        # Absent binary
        with self.assertRaises(KernelError):
            ec.decide_admit(sample_params, binary="/nonexistent/fleet-generic-exec-kernel")

        # Tampered SHA-256 pin & required-pin fail-closed
        with self.assertRaises(KernelError):
            ec.decide_admit(sample_params, binary=_kernel_bin_for_test(), expected_sha256="0" * 64)
        with mock.patch.dict(os.environ, {"FLEET_EXEC_KERNEL_REQUIRE_PIN": "1", "FLEET_EXEC_KERNEL_SHA256": ""}):
            with self.assertRaises(KernelError):
                ec.resolve_exec_kernel_bin(binary=_kernel_bin_for_test())

        with tempfile.TemporaryDirectory() as td:
            # Non-JSON output
            bad_bin = Path(td) / "bad-kernel"
            bad_bin.write_text("#!/bin/sh\necho 'not-json'\n", encoding="utf-8")
            os.chmod(str(bad_bin), 0o755)
            with self.assertRaises(KernelError):
                ec.decide_admit(sample_params, binary=str(bad_bin))

            # Unexpected decision value / extra keys
            bad_dec = Path(td) / "bad-dec-kernel"
            bad_dec.write_text(
                '#!/bin/sh\nread line\necho \'{"jsonrpc":"2.0","id":1,"result":{"decision":"mystery","domain_key":"","error_code":""}}\'\n',
                encoding="utf-8",
            )
            os.chmod(str(bad_dec), 0o755)
            with self.assertRaises(KernelError):
                ec.decide_admit(sample_params, binary=str(bad_dec))

    def test_cloud_floor_opt_in_generic_role_wiring_fails_closed(self):
        loader = importlib.machinery.SourceFileLoader("cf_generic_unit", str(REPO_ROOT / "bin" / "cloud_floor.py"))
        cf = importlib.util.module_from_spec(importlib.util.spec_from_loader("cf_generic_unit", loader))
        loader.exec_module(cf)

        class _Refusal(Exception):
            pass

        cf.D = {
            "Refusal": _Refusal,
            "H": {"uses_spire_land": lambda _cfg, _repo: True},
        }
        args_pa = types.SimpleNamespace(
            name="acme-42-audit", agent="policy-auditor", role="policy-auditor",
            stack=False, persistent=False, no_commit=False, reports_to="supervisor-alpha", issue=42, hard=600,
        )
        # When CW_FLOOR_GENERIC_ROLES is OFF, legacy check_floor_admission refuses unknown author role as before
        with mock.patch.dict(os.environ, {"CW_REMOTE_BACKEND": "floor", "CW_FLOOR_GENERIC_ROLES": ""}):
            with self.assertRaises(_Refusal):
                cf.check_floor_admission(args_pa, "acme-org/widget-service", ASCII_BRIEF, {})

        # When CW_FLOOR_GENERIC_ROLES and CW_FLOOR_EXEC_HTTP are ON, "policy-auditor" is admitted and translates to canonical workspec.v1
        with mock.patch.dict(os.environ, {"CW_REMOTE_BACKEND": "floor", "CW_FLOOR_GENERIC_ROLES": "1", "CW_FLOOR_EXEC_HTTP": "1"}):
            cf.check_floor_admission(args_pa, "acme-org/widget-service", ASCII_BRIEF, {})
            spec, env = cf.translate_floor_workspec(
                args_pa, ASCII_BRIEF, "acme-org/widget-service", base="main",
                operation_id="op_cf_1", idempotency_key="idem_cf_1", deadline_epoch_s=1797876000, now=1797875000,
            )
            self.assertNotIn("client_label", spec)
            self.assertEqual(env["schema"], "workspec.envelope.v1")
            self.assertEqual(ec.validate_envelope(env, "http"), [spec])

            # Unresolved role fails closed (never falls back to legacy coder authority)
            args_unknown = types.SimpleNamespace(
                name="acme-42-bad", agent="nonexistent-role", role="nonexistent-role",
                stack=False, persistent=False, no_commit=False, reports_to="supervisor-alpha", issue=42, hard=600,
            )
            with self.assertRaises(_Refusal) as uctx:
                cf.check_floor_admission(args_unknown, "acme-org/widget-service", ASCII_BRIEF, {})
            self.assertIn("unknown_role", str(uctx.exception))

    def test_paired_offline_direct_and_caretaker_child_e2e_with_automatic_return_and_ack(self):
        """Paired offline execution through BOTH actual adapters (direct cloud_floor + caretaker child_file),
        producing verifiable task results and automatic generation-fenced return/ack to the bound supervisor."""
        loader = importlib.machinery.SourceFileLoader("cf_e2e_unit", str(REPO_ROOT / "bin" / "cloud_floor.py"))
        cf = importlib.util.module_from_spec(importlib.util.spec_from_loader("cf_e2e_unit", loader))
        loader.exec_module(cf)

        class _Refusal(Exception):
            pass

        cf.D = {"Refusal": _Refusal, "H": {"uses_spire_land": lambda _cfg, _repo: True}}

        args_direct = types.SimpleNamespace(
            name="acme-77-direct", agent="policy-auditor", role="policy-auditor",
            stack=False, persistent=False, no_commit=False, reports_to="supervisor-alpha", issue=77, hard=600,
        )
        args_child = types.SimpleNamespace(
            name="acme-77-child", agent="policy-auditor", role="policy-auditor",
            stack=False, persistent=False, no_commit=False, reports_to="supervisor-alpha", issue=77, hard=600,
        )

        with tempfile.TemporaryDirectory() as td, mock.patch.dict(
            os.environ, {"CW_REMOTE_BACKEND": "floor", "CW_FLOOR_GENERIC_ROLES": "1", "CW_FLOOR_EXEC_HTTP": "1"}
        ):
            sub_store = ec.SubmissionStore(Path(td) / "submissions.json")
            rec_store = ec.ReceiptStore(Path(td) / "receipts.json")

            # 1) Direct path via bin/cloud_floor.py HTTP envelope adapter
            cf.check_floor_admission(args_direct, "acme-org/widget-service", UNICODE_BRIEF, {})
            d_spec, d_env = cf.translate_floor_workspec(
                args_direct, UNICODE_BRIEF, "acme-org/widget-service", base="main",
                operation_id="op_e2e_direct", idempotency_key="idem_e2e_77",
                deadline_epoch_s=1797876000, transport_kind="http", now=1797875000,
            )
            [d_unwrapped] = ec.validate_envelope(d_env, "http")

            # 2) Caretaker delegated child path via bin/cloud_floor.py child_file (floor_launches.json) adapter
            cf.check_floor_admission(args_child, "acme-org/widget-service", UNICODE_BRIEF, {})
            c_spec, c_env = cf.translate_floor_workspec(
                args_child, UNICODE_BRIEF, "acme-org/widget-service", base="main",
                operation_id="op_e2e_child", idempotency_key="idem_e2e_77",
                deadline_epoch_s=1797876000, transport_kind="child_file", now=1797875000,
            )
            child_file = Path(td) / "floor_launches.json"
            child_file.write_text(json.dumps(c_env, sort_keys=True, ensure_ascii=False), encoding="utf-8")
            [c_unwrapped] = ec.validate_envelope(ec.parse_strict_json(child_file.read_text(encoding="utf-8")), "child_file")

            # Canonical payload parity + disjoint direct/delegated work_id domains
            self.assertEqual(ec.canonical_spec_sha256(d_unwrapped), ec.canonical_spec_sha256(c_unwrapped))
            d_adm = ec.admit_workspec(d_unwrapped, _origin("direct"))
            c_adm = ec.admit_workspec(c_unwrapped, _origin("delegated"))
            self.assertEqual((d_adm["decision"], c_adm["decision"]), ("admit", "admit"))
            self.assertNotEqual(d_adm["work_id"], c_adm["work_id"])

            # 3) Durable admission + real verifiable task result artifact + automatic return for BOTH runs
            for idx, (adm, spec, origin_kind, parent_wid) in enumerate(
                [(d_adm, d_unwrapped, "direct", ""), (c_adm, c_unwrapped, "delegated", "wrk_parent01")], start=1
            ):
                step = sub_store.step(adm["domain_key"], adm["spec_sha256"], "durable_admitted", work_id=adm["work_id"])
                self.assertEqual(step["next_state"], "admitted")
                art_bytes = f"policy audit report #{idx} for {adm['work_id']}\n".encode("utf-8")
                art_sha = hashlib.sha256(art_bytes).hexdigest()
                ev_sha = hashlib.sha256(f"{adm['work_id']}:{art_sha}".encode("utf-8")).hexdigest()
                te = {
                    "schema": "turn_evidence.v1",
                    "work_id": adm["work_id"],
                    "session_id": f"ses_e2e_{idx}",
                    "turn_num": 1,
                    "cmd_id": f"cmd_e2e_{idx}",
                    "prompt_sha256": spec["brief"]["sha256"],
                    "turn_nonce": f"nonce_e2e_{idx}",
                    "consumed": True,
                    "classification": "consumed_with_output",
                    "exit_code": 0,
                    "noop_reason": "",
                    "failure_reason": "",
                    "fresh_artifacts": [{"path": f"audit-{idx}.md", "sha256": art_sha, "bytes": len(art_bytes)}],
                    "evidence_sha256": ev_sha,
                }
                comp = ec.evaluate_work_completion(
                    proof_requirement=spec["proof_requirement"],
                    require_task_output=True,
                    turn_evidence=te,
                    expected_work_id=adm["work_id"],
                    expected_session_id=f"ses_e2e_{idx}",
                    expected_turn_num=1,
                    expected_cmd_id=f"cmd_e2e_{idx}",
                    expected_prompt_sha256=spec["brief"]["sha256"],
                    expected_turn_nonce=f"nonce_e2e_{idx}",
                )
                self.assertEqual((comp["terminal_state"], comp["proof_satisfied"]), ("done", True))
                rec_store.record_receipt(
                    work_id=adm["work_id"], operation_id=spec["operation_id"],
                    idempotency_key=spec["idempotency_key"], origin=origin_kind,
                    owner="acme-owner", parent_work_id=parent_wid,
                    supervisor_id="supervisor-alpha", supervisor_generation=1,
                    terminal_state=comp["terminal_state"], consumed=comp["consumed"],
                    client_label=spec.get("client_label", ""), resolved_rev="a" * 40,
                    proof={"requirement": spec["proof_requirement"], "satisfied": True, "evidence_sha256": ev_sha, "landed_sha": ""},
                    artifacts=te["fresh_artifacts"], summary=f"verified {origin_kind} audit",
                )

            # 4) Restart receipt store: both direct and child receipts automatically re-delivered in seq order
            restarted = ec.ReceiptStore(Path(td) / "receipts.json")
            pending = restarted.pending_for_supervisor("acme-owner", "supervisor-alpha")
            self.assertEqual([r["seq"] for r in pending], [1, 2])

            # Negative r4 §7 checks: future generation, wrong identity, sequence gap
            fut = restarted.submit_ack(
                owner="acme-owner", ack_supervisor="supervisor-alpha", ack_gen=3, active_supervisor_gen=2,
                ack_seq=1, ack_result_id=pending[0]["result_id"], ack_work_id=pending[0]["work_id"], disposition="accepted",
            )
            self.assertEqual((fut["acked"], fut["error_code"]), (False, "stale_supervisor_generation"))

            wrong_id = restarted.submit_ack(
                owner="acme-owner", ack_supervisor="supervisor-other", ack_gen=2, active_supervisor_gen=2,
                ack_seq=1, ack_result_id=pending[0]["result_id"], ack_work_id=pending[0]["work_id"], disposition="accepted",
                target_supervisor="supervisor-alpha",
            )
            self.assertEqual((wrong_id["acked"], wrong_id["error_code"]), (False, "unauthorized_origin"))

            gap = restarted.submit_ack(
                owner="acme-owner", ack_supervisor="supervisor-alpha", ack_gen=2, active_supervisor_gen=2,
                ack_seq=2, ack_result_id=pending[1]["result_id"], ack_work_id=pending[1]["work_id"], disposition="accepted",
            )
            self.assertEqual((gap["acked"], gap["error_code"]), (False, "invalid_ack_sequence"))

            # Valid contiguous acks across supervisor replacement (gen 2) clear both obligations
            for r in pending:
                ack = restarted.submit_ack(
                    owner="acme-owner", ack_supervisor="supervisor-alpha", ack_gen=2, active_supervisor_gen=2,
                    ack_seq=r["seq"], ack_result_id=r["result_id"], ack_work_id=r["work_id"], disposition="accepted",
                )
                self.assertTrue(ack["acked"])
            self.assertEqual(restarted.pending_for_supervisor("acme-owner", "supervisor-alpha"), [])

