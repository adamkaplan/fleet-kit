#!/usr/bin/env python3
"""Tests that one quarantined receipt never silently hides later results (Law 2).

Covers:
1. Unreadable receipt n: raw bytes saved (0o600), requester + cos alerted ONCE
   (surviving restarts) with job/seq/reason/path and never "delivered" or "landed".
2. Valid receipt n+1: fetched, validated, saved, and reported ONCE (surviving restarts).
3. Strict contiguous ACK: nothing >= n is ACKed until n is settled; when n becomes
   readable later (new version), n is delivered and ACKs [n, n+1] catch up in order
   without a second notice for n+1.
4. Bounded fetch per pass: a long queue after n fetches at most MAX_UNACKED_FETCH_PER_TICK
   new receipts per pass without re-downloading already-known or quarantined receipts.
5. Missing stderr line at cloud_floor.py:5244: a 0-progress tick with quarantined/error
   state logs rate-limited diagnostic to stderr.
"""

from __future__ import annotations

import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[2]
SB_PATH = REPO_ROOT / "bin" / "fleet-switchboard"


def _load_switchboard():
    name = "fleet_switchboard_quarantine_test"
    if name in sys.modules:
        return sys.modules[name]
    loader = importlib.machinery.SourceFileLoader(name, str(SB_PATH))
    spec = importlib.util.spec_from_loader(name, loader)
    assert spec is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    loader.exec_module(mod)
    return mod


def _make_valid_v1_receipt(*, seq: int, work_id: str, owner: str = "acme-owner", supervisor_id: str = "sup-acme-main") -> dict:
    from fleetkit.exec_client.codec import compute_result_id

    ev_sha = hashlib.sha256(f"ev-{work_id}-{seq}".encode()).hexdigest()
    rid = compute_result_id(work_id, seq, "done", ev_sha)
    return {
        "schema": "workspec.result.v1",
        "seq": seq,
        "work_id": work_id,
        "result_id": rid,
        "operation_id": f"op_{work_id}",
        "idempotency_key": f"idem_{work_id}",
        "owner": owner,
        "supervisor_id": supervisor_id,
        "supervisor_generation": 1,
        "origin": "direct",
        "parent_work_id": "",
        "client_label": "mnd-q-1.v1",
        "consumed": True,
        "acked": False,
        "ack_disposition": "",
        "ack_generation": 0,
        "terminal_state": "done",
        "resolved_rev": "a" * 40,
        "error_code": "",
        "summary": f"Completed {work_id}",
        "proof": {
            "requirement": "turn_evidence",
            "satisfied": True,
            "evidence_sha256": ev_sha,
            "landed_sha": "",
        },
        "artifacts": [],
    }


def _make_bad_receipt_raw(*, seq: int, work_id: str = "wrk_bad_n", result_id: str = "res_bad_n") -> bytes:
    """Unreadable receipt (unknown_field) mirroring a schema mismatch."""
    return json.dumps({
        "schema": "workspec.result.v1",
        "seq": seq,
        "work_id": work_id,
        "result_id": result_id,
        "owner": "acme-owner",
        "supervisor_id": "sup-acme-main",
        "supervisor_generation": 1,
        "origin": "direct",
        "consumed": True,
        "terminal_state": "failed",
        "unexpected_future_field": "v2-only",
        "proof": {"requirement": "turn_evidence", "satisfied": False, "evidence_sha256": "", "landed_sha": ""},
        "artifacts": [],
    }, sort_keys=True).encode("utf-8")


class _FakeIncrementalTransport:
    _supports_incremental_fetch = True

    def __init__(self, raw_by_seq: dict[int, bytes]) -> None:
        self.raw_by_seq = dict(raw_by_seq)
        self.cursor = 0
        self.acked: list[dict] = []
        self.fetched_seqs_history: list[list[int]] = []

    def register_supervisor(self, supervisor_id: str, registration_id: str, **kw) -> dict:
        return {"registered": True, "active_generation": 1, "last_acked_seq": self.cursor}

    def read_ack_cursor(self, supervisor_id: str) -> dict:
        return {
            "schema": "workspec.cursor.v1",
            "supervisor_id": supervisor_id,
            "active_generation": 1,
            "last_acked_seq": self.cursor,
        }

    def fetch_pending_receipts_with_quarantine(
        self,
        *,
        supervisor_id: str,
        after_seq: int = 0,
        skip_seqs: set[int] | frozenset[int] | None = None,
        max_fetch: int | None = None,
    ) -> tuple[list[dict], list[dict]]:
        from fleetkit.exec_client.codec import CodecError, parse_strict_json, validate_result_receipt

        skip = set(skip_seqs or ())
        to_fetch = [s for s in sorted(self.raw_by_seq) if s > after_seq and s not in skip]
        if max_fetch is not None and max_fetch >= 0:
            to_fetch = to_fetch[:int(max_fetch)]
        self.fetched_seqs_history.append(list(to_fetch))

        valid: list[dict] = []
        quarantined: list[dict] = []
        for idx, seq in enumerate(to_fetch):
            raw = self.raw_by_seq[seq]
            try:
                parsed = parse_strict_json(raw)
                rcpt = validate_result_receipt(parsed)
                if int(rcpt["seq"]) != seq:
                    raise CodecError("invalid_ack_sequence", "seq mismatch")
                valid.append(rcpt)
            except CodecError as err:
                wid, rid = "", ""
                try:
                    j = json.loads(raw.decode("utf-8", errors="replace"))
                    if isinstance(j, dict):
                        wid = str(j.get("work_id") or "")[:64]
                        rid = str(j.get("result_id") or "")[:64]
                except Exception:
                    pass
                quarantined.append({
                    "index": idx,
                    "error_code": err.code,
                    "seq": seq,
                    "result_id": rid,
                    "work_id": wid,
                    "raw_bytes": raw,
                })
        return valid, quarantined

    def ack_receipt(self, *, supervisor_id: str, supervisor_generation: int, result_id: str, work_id: str, seq: int, disposition: str) -> dict:
        if seq != self.cursor + 1:
            return {"acked": False, "error_code": "invalid_ack_sequence", "last_acked_seq": self.cursor}
        self.cursor = seq
        self.acked.append({"seq": seq, "work_id": work_id, "result_id": result_id, "disposition": disposition})
        return {"acked": True, "last_acked_seq": self.cursor}


class TestQuarantineNoHeadOfLineBlock(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.sb = _load_switchboard()
        cls.cw = cls.sb.load_module("cloud_worker").bind(vars(cls.sb))
        cls.cf = cls.cw.cloud_floor

    def _env(self) -> dict[str, str]:
        return {
            "CW_FLOOR_URL": "https://floor.example.internal",
            "CW_FLOOR_EXEC_QUEUE": "1",
            "CW_FLOOR_EXEC_QUEUE_URL": "http://127.0.0.1:18080/q",
            "CW_FLOOR_EXEC_BLOB_URL": "http://127.0.0.1:18080/b",
            "CW_FLOOR_EXEC_OWNER": "acme-owner",
            "CW_FLOOR_EXEC_SUPERVISOR_ID": "sup-acme-main",
            "CW_SWITCHBOARD_AUTHORITY": "local",
        }

    def _write_worker(self, state: Path, *, worker: str, work_id: str, reports_to: str) -> None:
        cdir = state / "cloud"
        cdir.mkdir(parents=True, exist_ok=True)
        (cdir / f"{worker}.json").write_text(json.dumps({
            "worker": worker,
            "backend": "floor",
            "exec_transport": "queue",
            "exec_idempotency_key": f"idem_{work_id}",
            "work_id": work_id,
            "reports_to": reports_to,
            "issue": 619,
            "repo": "",
        }), encoding="utf-8")

    def test_quarantined_n_alerts_once_delivers_n1_once_holds_acks_and_recovers_in_order(self) -> None:
        bad_raw = _make_bad_receipt_raw(seq=1, work_id="wrk_bad_n", result_id="res_bad_n")
        good_n1 = _make_valid_v1_receipt(seq=2, work_id="wrk_good_n1")
        tr = _FakeIncrementalTransport({
            1: bad_raw,
            2: json.dumps(good_n1, sort_keys=True).encode("utf-8"),
        })

        sent: list[dict] = []

        class _FakeEngine:
            def send(self, sender, recipient, text, issue=None, repo=None):
                sent.append({"sender": sender, "to": recipient, "text": text, "issue": issue})
                return {"sent": True}

        with tempfile.TemporaryDirectory() as td:
            state = Path(td) / "state"
            state.mkdir(mode=0o700)
            self._write_worker(state, worker="w-bad", work_id="wrk_bad_n", reports_to="req-bad")
            self._write_worker(state, worker="w-good", work_id="wrk_good_n1", reports_to="req-good")

            # Tick 1: n (seq=1) quarantined -> raw bytes saved (0o600), req-bad + cos alerted ONCE;
            #         n+1 (seq=2) delivered to req-good ONCE; ZERO ACKs sent (last_acked_seq == 0).
            runner1 = self.cf.ExecSupervisorRunner(state_dir=state, env=self._env())
            try:
                with mock.patch("fleetkit.exec_client.floor_adapter.build_exec_transport", return_value=tr):
                    res1 = runner1.tick(engine=_FakeEngine())
            finally:
                runner1.close()

            self.assertEqual(res1["delivered"], 1)
            self.assertEqual(tr.acked, [])
            self.assertEqual(tr.cursor, 0)

            # Raw bytes preserved at 0o600
            q_files = list((state / "exec-quarantine").glob("*seq-1*.json"))
            self.assertEqual(len(q_files), 1, f"expected raw quarantine file, got {q_files}")
            self.assertEqual(q_files[0].read_bytes(), bad_raw)
            self.assertEqual(stat.S_IMODE(q_files[0].stat().st_mode), 0o600)

            # Requester (req-bad) and cos each alerted ONCE about seq=1, naming job/seq/reason/path, never "delivered"/"landed"
            cos_name = self.sb.COS_AGENT
            q_alerts_req = [m for m in sent if m["to"] == "req-bad"]
            q_alerts_cos = [m for m in sent if m["to"] == cos_name]
            self.assertEqual(len(q_alerts_req), 1, sent)
            self.assertEqual(len(q_alerts_cos), 1, sent)
            for msg in (q_alerts_req[0]["text"], q_alerts_cos[0]["text"]):
                self.assertIn("seq=1", msg)
                self.assertIn("unknown_field", msg)
                self.assertIn("wrk_bad_n", msg)
                self.assertIn(str(q_files[0]), msg)
                self.assertNotIn("delivered", msg.lower())
                self.assertNotIn("landed", msg.lower())

            # n+1 reached req-good ONCE
            n1_msgs = [m for m in sent if m["to"] == "req-good"]
            self.assertEqual(len(n1_msgs), 1, sent)
            self.assertIn("w-good", n1_msgs[0]["text"])

            # Tick 2 (after restart: brand-new ExecSupervisorRunner):
            # - ZERO duplicate quarantine alerts
            # - ZERO duplicate notice for n+1
            # - Still ZERO ACKs
            # - stderr logs rate-limited diagnostic (cloud_floor.py:5244 fix)
            sent.clear()
            runner2 = self.cf.ExecSupervisorRunner(state_dir=state, env=self._env())
            err_buf = io.StringIO()
            try:
                with (
                    mock.patch("fleetkit.exec_client.floor_adapter.build_exec_transport", return_value=tr),
                    redirect_stderr(err_buf),
                ):
                    res2 = runner2.tick(engine=_FakeEngine())
            finally:
                runner2.close()
            self.assertNotIn("skipped", res2)
            self.assertEqual(res2["delivered"], 0)
            self.assertEqual(sent, [])
            self.assertEqual(tr.acked, [])
            self.assertIn("next_seq=1", err_buf.getvalue())

            # Tick 3 (new FleetKit version makes n readable):
            # Simulate codec upgrade where validate_result_receipt now accepts seq=1's saved raw bytes.
            repaired_n = _make_valid_v1_receipt(seq=1, work_id="wrk_bad_n")
            from fleetkit.exec_client import codec as ec_codec
            orig_validate = ec_codec.validate_result_receipt

            def _upgraded_validate(obj):
                if isinstance(obj, dict) and obj.get("seq") == 1 and "unexpected_future_field" in obj:
                    return dict(repaired_n)
                return orig_validate(obj)

            sent.clear()
            runner3 = self.cf.ExecSupervisorRunner(state_dir=state, env=self._env())
            try:
                with (
                    mock.patch("fleetkit.exec_client.floor_adapter.build_exec_transport", return_value=tr),
                    mock.patch("fleetkit.exec_client.supervisor.validate_result_receipt", side_effect=_upgraded_validate),
                    mock.patch("fleetkit.exec_client.codec.validate_result_receipt", side_effect=_upgraded_validate),
                ):
                    res3 = runner3.tick(engine=_FakeEngine())
            finally:
                runner3.close()
            self.assertNotIn("skipped", res3)

            # n is delivered ONCE; n+1 gets ZERO second notice; ACKs [1, 2] catch up strictly in order!
            self.assertEqual(res3["delivered"], 1)
            self.assertEqual([a["seq"] for a in tr.acked], [1, 2])
            self.assertEqual(tr.cursor, 2)
            self.assertEqual(len([m for m in sent if m["to"] == "req-bad"]), 1)
            self.assertEqual([m for m in sent if m["to"] == "req-good"], [])

    def test_bounded_fetch_per_pass_after_quarantined_n(self) -> None:
        from fleetkit.exec_client.supervisor import MAX_UNACKED_FETCH_PER_TICK

        raw_map = {1: _make_bad_receipt_raw(seq=1, work_id="wrk_bad_n")}
        for s in range(2, 12):
            raw_map[s] = json.dumps(_make_valid_v1_receipt(seq=s, work_id=f"wrk_good_{s}"), sort_keys=True).encode("utf-8")
        tr = _FakeIncrementalTransport(raw_map)
        sent: list[dict] = []

        class _FakeEngine:
            def send(self, sender, recipient, text, issue=None, repo=None):
                sent.append({"to": recipient, "text": text})
                return {"sent": True}

        with tempfile.TemporaryDirectory() as td:
            state = Path(td) / "state"
            state.mkdir(mode=0o700)
            for s in range(2, 12):
                self._write_worker(state, worker=f"w-{s}", work_id=f"wrk_good_{s}", reports_to="req-bulk")

            runner = self.cf.ExecSupervisorRunner(state_dir=state, env=self._env())
            with mock.patch("fleetkit.exec_client.floor_adapter.build_exec_transport", return_value=tr):
                runner.tick(engine=_FakeEngine())
                runner.tick(engine=_FakeEngine())

            # Every fetch batch is bounded to MAX_UNACKED_FETCH_PER_TICK, and Pass 2 skips quarantined seq=1
            # and already-persisted seq=2..5 without re-downloading them!
            for batch in tr.fetched_seqs_history:
                self.assertLessEqual(len(batch), MAX_UNACKED_FETCH_PER_TICK)
            last_batch = tr.fetched_seqs_history[-1]
            self.assertNotIn(1, last_batch)
            self.assertNotIn(2, last_batch)
            self.assertEqual(tr.acked, [])


if __name__ == "__main__":
    unittest.main()
