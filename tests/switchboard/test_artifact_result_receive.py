"""End-to-end receiving tests for Pass 4 `workspec.result.artifact.v1` receipts.

Verifies that FleetKit:
1. Accepts valid `workspec.result.artifact.v1` (`delivered`) receipts, saves and checks
   each artifact's SHA-256 + byte length BEFORE ACK, and delivers a notice saying
   `delivered` (never `landed` or `commit=`).
2. Holds ACK (never ACKs) when a fetched artifact fails SHA-256 verification.
3. Accepts refused `workspec.result.artifact.v1` (`failed`, e.g. `required_check_unavailable`),
   delivers 1 notice carrying the exact error_code and `optional_outcomes` (never `landed`),
   and ACKs with `escalated`.
4. Rejects `terminal_state="landed"` or `landed_sha` in `proof`, while keeping
   `workspec.v1` and `workspec.result.v1` unchanged.
"""
from __future__ import annotations

import hashlib
import importlib.machinery
import importlib.util
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
BIN_DIR = REPO_ROOT / "bin"


def _load_switchboard():
    sys.path.insert(0, str(REPO_ROOT))
    sys.path.insert(0, str(BIN_DIR))
    loader = importlib.machinery.SourceFileLoader("t_sb_art_rx", str(BIN_DIR / "fleet-switchboard"))
    spec = importlib.util.spec_from_loader("t_sb_art_rx", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _pkg_sha(artifacts: list[dict]) -> str:
    norm = sorted([[a["name"], a["sha256"]] for a in artifacts])
    return hashlib.sha256(json.dumps(norm, separators=(",", ":"), ensure_ascii=True).encode("utf-8")).hexdigest()


def _make_artifact_receipt(
    *,
    seq: int = 1,
    work_id: str = "wrk_art_rx_001",
    result_id: str = "res_art_rx_001",
    terminal_state: str = "delivered",
    error_code: str = "",
    satisfied: bool = True,
    candidate_bytes: bytes = b"# Non-Git Design Report\nVerified body.\n",
    source_bytes: bytes = b"Input source v1\n",
    include_artifacts: bool = True,
    optional_outcomes: list[dict] | None = None,
    summary: str = "Delivered report.md after independent content review.",
) -> dict:
    file_sha = _sha(candidate_bytes)
    src_sha = _sha(source_bytes)
    artifacts = (
        [
            {
                "name": "report.md",
                "sha256": file_sha,
                "bytes": len(candidate_bytes),
                "blob_ref": f"{work_id}/round-1/report.md",
            }
        ]
        if include_artifacts
        else []
    )
    cand_sha = _pkg_sha(artifacts) if artifacts else file_sha
    return {
        "schema": "workspec.result.artifact.v1",
        "seq": seq,
        "work_id": work_id,
        "result_id": result_id,
        "operation_id": f"op_art_{seq}",
        "idempotency_key": f"idem_art_{seq}",
        "owner": "acme-owner",
        "supervisor_id": "sup-acme-main",
        "supervisor_generation": 1,
        "origin": "direct",
        "parent_work_id": "",
        "client_label": "mnd-art-1.v1",
        "consumed": True,
        "acked": False,
        "ack_disposition": "",
        "ack_generation": 0,
        "summary": summary,
        "error_code": error_code,
        "terminal_state": terminal_state,
        "proof": {
            "requirement": "artifact_verified",
            "satisfied": satisfied,
            "candidate_sha256": cand_sha,
            "sources_sha256": src_sha,
            "round_num": 1,
        },
        "artifacts": artifacts,
        "optional_outcomes": [{"check_id": "opt-style", "status": "passed"}] if optional_outcomes is None else optional_outcomes,
    }


class _FakeArtifactQueueTransport:
    """In-memory queue/blob transport that validates receipts through the real codec."""

    def __init__(self, receipts: list[dict], blobs: dict[str, bytes]) -> None:
        self.receipts = list(receipts)
        self.blobs = dict(blobs)
        self.cursor = 0
        self.acked: list[dict] = []
        self.events: list[str] = []

    def register_supervisor(self, supervisor_id: str, registration_id: str, *, takeover: bool = False, expected_generation: int | None = None) -> dict:
        return {"registered": True, "active_generation": 1, "last_acked_seq": self.cursor}

    def read_ack_cursor(self, supervisor_id: str) -> dict:
        return {"schema": "workspec.cursor.v1", "supervisor_id": supervisor_id, "active_generation": 1, "last_acked_seq": self.cursor}

    def list_receipt_seqs_after(self, supervisor_id: str, *, after_seq: int = 0) -> list[int]:
        return sorted(int(r["seq"]) for r in self.receipts if int(r["seq"]) > after_seq)

    def fetch_pending_receipts_with_quarantine(self, *, supervisor_id: str, after_seq: int = 0, limit: int = 10) -> tuple[list[dict], list[dict]]:
        from fleetkit.exec_client.codec import CodecError, validate_result_receipt

        valid = []
        quarantined = []
        for r in self.receipts:
            if int(r["seq"]) <= after_seq:
                continue
            try:
                valid.append(validate_result_receipt(r))
            except CodecError as err:
                quarantined.append({"seq": int(r["seq"]), "error_code": err.code})
            if len(valid) >= limit:
                break
        return valid, quarantined

    def fetch_work_artifact(
        self,
        *,
        work_id: str,
        artifact_path: str,
        expected_sha256: str,
        expected_bytes: int,
        max_bytes: int = 1024 * 1024,
        blob_ref: str = "",
    ) -> bytes:
        from fleetkit.exec_client.codec import CodecError
        from fleetkit.exec_client.http_transport import TransportError

        self.events.append(f"fetch:{artifact_path}")
        key = blob_ref or f"{work_id}/{artifact_path}"
        if key not in self.blobs:
            raise TransportError("not_found", "artifact blob not found", status_code=404)
        raw = self.blobs[key]
        if len(raw) != expected_bytes or hashlib.sha256(raw).hexdigest() != expected_sha256:
            raise CodecError("invalid_brief_digest", "fetched artifact sha256 or byte length mismatch")
        return raw

    def ack_receipt(self, *, supervisor_id: str, supervisor_generation: int, result_id: str, work_id: str, seq: int, disposition: str) -> dict:
        self.events.append(f"ack:{seq}:{disposition}")
        self.acked.append({
            "supervisor_id": supervisor_id,
            "supervisor_generation": supervisor_generation,
            "result_id": result_id,
            "work_id": work_id,
            "seq": seq,
            "disposition": disposition,
        })
        self.cursor = max(self.cursor, int(seq))
        return {"acked": True, "last_acked_seq": self.cursor}


class TestArtifactResultReceive(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sb = _load_switchboard()
        cls.cw = cls.sb.load_module("cloud_worker").bind(vars(cls.sb))
        cls.cf = cls.cw.cloud_floor

    def _run_supervisor_tick(
        self,
        state: Path,
        transport: _FakeArtifactQueueTransport,
        record: dict,
        *,
        owner: str = "acme-owner",
        supervisor_id: str = "sup-acme-main",
    ) -> tuple[dict, list[dict]]:
        cloud_dir = state / "cloud"
        cloud_dir.mkdir(parents=True, exist_ok=True)
        (cloud_dir / f"{record['worker']}.json").write_text(json.dumps(record), encoding="utf-8")

        sent: list[dict] = []

        class _FakeEngine:
            def send(self, sender, recipient, text, issue=None, repo=None):
                transport.events.append(f"notice:{recipient}")
                sent.append({"sender": sender, "to": recipient, "text": text, "issue": issue, "repo": repo})
                return {"sent": True}

        env_map = {
            "CW_FLOOR_URL": "https://floor.example.internal",
            "CW_FLOOR_EXEC_QUEUE": "1",
            "CW_FLOOR_EXEC_QUEUE_URL": "http://127.0.0.1:18080/q",
            "CW_FLOOR_EXEC_BLOB_URL": "http://127.0.0.1:18080/b",
            "CW_FLOOR_EXEC_OWNER": owner,
            "CW_FLOOR_EXEC_SUPERVISOR_ID": supervisor_id,
            "CW_SWITCHBOARD_AUTHORITY": "local",
        }
        runner = self.cf.ExecSupervisorRunner(state_dir=state, env=env_map)
        with mock.patch("fleetkit.exec_client.floor_adapter.build_exec_transport", return_value=transport):
            res = runner.tick(engine=_FakeEngine())
        return res, sent

    def test_delivered_artifact_saves_and_verifies_before_ack_and_says_delivered_never_landed(self) -> None:
        body = b"# Non-Git Design Report\nVerified body.\n"
        rcpt = _make_artifact_receipt(candidate_bytes=body)
        tr = _FakeArtifactQueueTransport([rcpt], {f"{rcpt['work_id']}/round-1/report.md": body})
        rec = {
            "worker": "art-job-1",
            "backend": "floor",
            "exec_transport": "queue",
            "exec_idempotency_key": rcpt["idempotency_key"],
            "work_id": rcpt["work_id"],
            "reports_to": "widget-lead",
            "issue": 619,
            "repo": "",
        }
        with tempfile.TemporaryDirectory() as td:
            state = Path(td) / "state"
            state.mkdir(mode=0o700)
            res, sent = self._run_supervisor_tick(state, tr, rec)

            self.assertEqual(res["delivered"], 1)
            self.assertEqual(len(tr.acked), 1)
            self.assertEqual(tr.acked[0]["disposition"], "accepted")
            # Strictly ordered: fetch & verify -> notice -> ack
            self.assertEqual(tr.events, ["fetch:report.md", "notice:widget-lead", "ack:1:accepted"])

            # Saved file exists with exact content and 0o600 permissions
            saved_files = list((state / "exec-results").glob("*report.md"))
            self.assertEqual(len(saved_files), 1)
            self.assertEqual(saved_files[0].read_bytes(), body)
            self.assertEqual(saved_files[0].stat().st_mode & 0o777, 0o600)

            # Notice says "delivered", carries candidate_sha256 + optional_checks + saved path, NEVER "landed"
            self.assertEqual(len(sent), 1)
            txt = sent[0]["text"]
            self.assertIn("delivered, verified artifact", txt)
            self.assertIn(rcpt["proof"]["candidate_sha256"], txt)
            self.assertIn("optional_checks=opt-style:passed", txt)
            self.assertIn(str(saved_files[0]), txt)
            self.assertNotIn("landed", txt.lower())
            self.assertNotIn("commit=", txt)

    def test_corrupted_artifact_holds_ack_and_never_delivers_as_accepted(self) -> None:
        good_body = b"# Non-Git Design Report\nVerified body.\n"
        tampered_body = b"# Non-Git Design Report\nTAMPERED body!\n"
        rcpt = _make_artifact_receipt(seq=1, candidate_bytes=good_body)
        tr = _FakeArtifactQueueTransport([rcpt], {f"{rcpt['work_id']}/round-1/report.md": tampered_body})
        rec = {
            "worker": "art-job-corrupt",
            "backend": "floor",
            "exec_transport": "queue",
            "exec_idempotency_key": rcpt["idempotency_key"],
            "work_id": rcpt["work_id"],
            "reports_to": "widget-lead",
            "issue": 619,
            "repo": "",
        }
        with tempfile.TemporaryDirectory() as td:
            state = Path(td) / "state"
            state.mkdir(mode=0o700)
            res, sent = self._run_supervisor_tick(state, tr, rec)

            self.assertEqual(res["delivered"], 0)
            self.assertEqual(tr.acked, [])
            self.assertEqual(tr.cursor, 0)
            # Alarm sent, never accepted notice
            self.assertTrue(any("artifact custody failed" in m["text"] for m in sent))
            self.assertFalse(any("delivered, verified artifact" in m["text"] for m in sent))

    def test_refused_artifact_job_acks_escalated_and_reports_error_never_landed(self) -> None:
        rcpt = _make_artifact_receipt(
            seq=1,
            work_id="wrk_art_ref_001",
            result_id="res_art_ref_001",
            terminal_state="failed",
            error_code="required_check_unavailable",
            satisfied=False,
            include_artifacts=False,
            optional_outcomes=[{"check_id": "opt-style", "status": "unavailable"}],
            summary="Required content review check was unavailable.",
        )
        tr = _FakeArtifactQueueTransport([rcpt], {})
        rec = {
            "worker": "art-job-refused",
            "backend": "floor",
            "exec_transport": "queue",
            "exec_idempotency_key": rcpt["idempotency_key"],
            "work_id": rcpt["work_id"],
            "reports_to": "widget-lead",
            "issue": 619,
            "repo": "",
        }
        with tempfile.TemporaryDirectory() as td:
            state = Path(td) / "state"
            state.mkdir(mode=0o700)
            res, sent = self._run_supervisor_tick(state, tr, rec)

            self.assertEqual(res["delivered"], 1)
            self.assertEqual(len(tr.acked), 1)
            self.assertEqual(tr.acked[0]["disposition"], "escalated")
            req_msgs = [m for m in sent if m["to"] == "widget-lead"]
            self.assertEqual(len(req_msgs), 1)
            txt = req_msgs[0]["text"]
            self.assertIn("failed", txt)
            self.assertIn("error=required_check_unavailable", txt)
            self.assertIn("optional_checks=opt-style:unavailable", txt)
            for m in sent:
                self.assertNotIn("landed", m["text"].lower())
                self.assertNotIn("commit=", m["text"])

    def test_codec_rejects_landed_state_and_landed_sha_on_artifact_receipt(self) -> None:
        from fleetkit.exec_client.codec import CodecError, validate_result_receipt

        bad_state = _make_artifact_receipt(terminal_state="landed")
        with self.assertRaises(CodecError) as ctx1:
            validate_result_receipt(bad_state)
        self.assertEqual(ctx1.exception.code, "invalid_state_transition")

        bad_proof = _make_artifact_receipt()
        bad_proof["proof"] = dict(bad_proof["proof"], landed_sha="a" * 64)
        with self.assertRaises(CodecError) as ctx2:
            validate_result_receipt(bad_proof)
        self.assertEqual(ctx2.exception.code, "proof_missing_or_invalid")

    def test_delivered_with_empty_artifacts_or_mismatched_candidate_sha256_refused(self) -> None:
        from fleetkit.exec_client.codec import CodecError, validate_result_receipt

        # 1) delivered with empty artifacts list -> refused
        empty_arts = _make_artifact_receipt(include_artifacts=False)
        with self.assertRaises(CodecError) as ctx1:
            validate_result_receipt(empty_arts)
        self.assertEqual(ctx1.exception.code, "proof_missing_or_invalid")

        # 2) delivered with single artifact whose sha256 != proof.candidate_sha256 -> refused
        wrong_sha = _make_artifact_receipt()
        wrong_sha["proof"] = dict(wrong_sha["proof"], candidate_sha256="b" * 64)
        with self.assertRaises(CodecError) as ctx2:
            validate_result_receipt(wrong_sha)
        self.assertEqual(ctx2.exception.code, "proof_missing_or_invalid")

        # 3) delivered with multiple artifacts bound to uniform sorted JSON digest -> passes, wrong digest -> refused
        b1 = b"report body\n"
        b2 = b'{"ok":true}\n'
        s1, s2 = _sha(b1), _sha(b2)
        multi = _make_artifact_receipt()
        multi["artifacts"] = [
            {"name": "report.md", "sha256": s1, "bytes": len(b1), "blob_ref": f"{multi['work_id']}/round-1/report.md"},
            {"name": "manifest.json", "sha256": s2, "bytes": len(b2), "blob_ref": f"{multi['work_id']}/round-1/manifest.json"},
        ]
        multi["proof"] = dict(multi["proof"], candidate_sha256=_pkg_sha(multi["artifacts"]))
        self.assertEqual(validate_result_receipt(multi)["terminal_state"], "delivered")

        multi_bad = dict(multi, proof=dict(multi["proof"], candidate_sha256="c" * 64))
        with self.assertRaises(CodecError) as ctx3:
            validate_result_receipt(multi_bad)
        self.assertEqual(ctx3.exception.code, "proof_missing_or_invalid")

        # 4) delivered with 0-byte file -> refused
        zero_byte = _make_artifact_receipt(candidate_bytes=b"")
        with self.assertRaises(CodecError) as ctx4:
            validate_result_receipt(zero_byte)
        self.assertEqual(ctx4.exception.code, "proof_missing_or_invalid")

        # 5) non-ASCII / invalid artifact filename -> refused
        bad_name = _make_artifact_receipt()
        bad_name["artifacts"][0]["name"] = "report bad.md"
        with self.assertRaises(CodecError) as ctx5:
            validate_result_receipt(bad_name)
        self.assertEqual(ctx5.exception.code, "invalid_brief_digest")

    def test_blob_ref_from_another_work_id_refused_in_codec_and_transport(self) -> None:
        from fleetkit.exec_client.codec import CodecError, validate_result_receipt
        from fleetkit.exec_client.queue_transport import ExecQueueBlobTransport

        foreign = _make_artifact_receipt(work_id="wrk_art_job_a")
        foreign["artifacts"][0]["blob_ref"] = "wrk_art_job_b/artifacts/report.md"
        with self.assertRaises(CodecError) as ctx1:
            validate_result_receipt(foreign)
        self.assertEqual(ctx1.exception.code, "unauthorized_origin")

        tr = ExecQueueBlobTransport(
            queue_url="http://127.0.0.1:18080/q",
            blob_url="http://127.0.0.1:18080/b",
            azure_token_provider=lambda: "tok",
        )
        with self.assertRaises(CodecError) as ctx2:
            tr.fetch_work_artifact(
                work_id="wrk_art_job_a",
                artifact_path="report.md",
                expected_sha256="a" * 64,
                expected_bytes=10,
                blob_ref="wrk_art_job_b/artifacts/report.md",
            )
        self.assertEqual(ctx2.exception.code, "unauthorized_origin")

    def test_non_delivered_with_proof_satisfied_true_refused(self) -> None:
        from fleetkit.exec_client.codec import CodecError, validate_result_receipt

        for state in ("failed", "cancelled", "indeterminate"):
            bad = _make_artifact_receipt(terminal_state=state, satisfied=True, include_artifacts=False, error_code="required_check_failed")
            with self.assertRaises(CodecError) as ctx:
                validate_result_receipt(bad)
            self.assertEqual(ctx.exception.code, "proof_missing_or_invalid")

    def test_shared_artifact_receipt_examples_fixture(self) -> None:
        from fleetkit.exec_client.codec import validate_result_receipt

        fixture_path = Path(__file__).resolve().parent / "fixtures" / "artifact_receipt_examples.json"
        fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
        report_bytes = fixture["report_md_utf8"].encode("utf-8")
        self.assertEqual(len(report_bytes), 89)

        delivered = validate_result_receipt(fixture["delivered"])
        failed = validate_result_receipt(fixture["failed"])
        self.assertEqual(delivered["terminal_state"], "delivered")
        self.assertEqual(failed["terminal_state"], "failed")
        self.assertEqual(
            delivered["proof"]["candidate_sha256"],
            "260f6ef4c968f81bfbd3b7fde0d1b9249b804dc213eb45f1c5824f6740e39ca5",
        )
        self.assertEqual(_sha(report_bytes), delivered["artifacts"][0]["sha256"])

        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "state"
            state.mkdir(mode=0o700)
            tr = _FakeArtifactQueueTransport(
                [delivered],
                {delivered["artifacts"][0]["blob_ref"]: report_bytes},
            )
            tr.cursor = 100
            rec = {
                "worker": "acme-shared-ex",
                "backend": "floor",
                "exec_transport": "queue",
                "exec_idempotency_key": delivered["idempotency_key"],
                "work_id": delivered["work_id"],
                "reports_to": "widget-lead",
                "issue": 619,
                "repo": "",
            }
            res, sent = self._run_supervisor_tick(
                state,
                tr,
                rec,
                owner=delivered["owner"],
                supervisor_id=delivered["supervisor_id"],
            )
            self.assertEqual(res["delivered"], 1)
            self.assertEqual(tr.acked[0]["disposition"], "accepted")
            saved_files = list((state / "exec-results").glob("*report.md"))
            self.assertEqual(len(saved_files), 1)
            self.assertEqual(saved_files[0].read_bytes(), report_bytes)
            req_msgs = [m for m in sent if m["to"] == "widget-lead"]
            self.assertEqual(len(req_msgs), 1)
            self.assertIn("delivered, verified artifact", req_msgs[0]["text"])
            self.assertNotIn("landed", req_msgs[0]["text"].lower())

    def test_refused_artifact_with_preserved_candidate_uses_not_accepted_candidate_filename_and_label(self) -> None:
        cand_body = b"Unaccepted candidate text.\n"
        rcpt = _make_artifact_receipt(
            seq=1,
            work_id="wrk_art_refused_cand",
            result_id="res_art_refused_cand",
            terminal_state="failed",
            satisfied=False,
            error_code="artifact_digest_mismatch",
            candidate_bytes=cand_body,
            include_artifacts=True,
            summary="artifact delivery refused: artifact_digest_mismatch; NOT ACCEPTED",
        )
        tr = _FakeArtifactQueueTransport(
            [rcpt],
            {rcpt["artifacts"][0]["blob_ref"]: cand_body},
        )
        rec = {
            "worker": "art-refused-cand",
            "backend": "floor",
            "exec_transport": "queue",
            "exec_idempotency_key": rcpt["idempotency_key"],
            "work_id": rcpt["work_id"],
            "reports_to": "widget-lead",
            "issue": 619,
            "repo": "",
        }
        with tempfile.TemporaryDirectory() as td:
            state = Path(td) / "state"
            state.mkdir(mode=0o700)
            res, sent = self._run_supervisor_tick(state, tr, rec)
            self.assertEqual(res["delivered"], 1)
            self.assertEqual(tr.acked[0]["disposition"], "escalated")

            saved_files = list((state / "exec-results").glob("*report.md"))
            self.assertEqual(len(saved_files), 1)
            self.assertIn("not_accepted_candidate", saved_files[0].name)
            self.assertEqual(saved_files[0].read_bytes(), cand_body)

            req_msgs = [m for m in sent if m["to"] == "widget-lead"]
            self.assertEqual(len(req_msgs), 1)
            txt = req_msgs[0]["text"]
            self.assertIn(f"not_accepted_candidate={saved_files[0]}", txt)
            self.assertNotIn("full_answer=", txt)
            self.assertNotIn("delivered, verified artifact", txt)
            self.assertNotIn("landed", txt.lower())


if __name__ == "__main__":
    unittest.main()
