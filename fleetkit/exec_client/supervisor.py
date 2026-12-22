"""Durable supervisor result-delivery and generation-fenced ack loop (`workspec.result.v1`).

Lifecycle invariant (persist-before-ack):
  1. Fetch pending `workspec.result.v1` receipts over HTTP (`GET /v1/work/receipts/pending`).
  2. Persist every fetched receipt durably to local disk (`fsync` + atomic rename) BEFORE
     local delivery or remote acknowledgment.
  3. Deliver locally in strictly contiguous `seq` order (`last_acked_seq + 1`) and durably
     record the returned closed disposition BEFORE sending the remote HTTP ack.
  4. Verify the ack transition through the compiled Lean `fleet-generic-exec-kernel`
     (`exec.delivery_ack`), then send `POST /v1/work/receipts/ack` with the current
     `supervisor_generation`.
  5. Advance the durable local cursor ONLY after the remote ack succeeds (`acked` or
     `idempotent_acked`).

Survives process restart, dropped/lost replies, duplicate deliveries, sequence gaps,
and supervisor generation replacement without losing receipts or duplicating local delivery.
"""
from __future__ import annotations

import os
import stat
import time
from pathlib import Path
from typing import Callable

from fleetkit.exec_client.client import _atomic_write_json
from fleetkit.exec_client.codec import (
    ACK_DISPOSITIONS,
    CodecError,
    parse_strict_json,
    validate_result_receipt,
)
from fleetkit.exec_client.http_transport import ExecHttpTransport, TransportError
from fleetkit.exec_client.kernel import decide_delivery_ack

SUPERVISOR_STORE_SCHEMA = "fleetkit.supervisor_receipts.v1"
MAX_STORE_BYTES = 8 * 1024 * 1024


def _read_regular_json_file(path: Path, max_bytes: int = MAX_STORE_BYTES) -> dict | None:
    if not path.exists():
        return None
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        fd = os.open(str(path), flags)
    except OSError:
        raise CodecError("unknown_field", "supervisor receipt store unreadable") from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise CodecError("unknown_field", "supervisor receipt store is not a regular file")
        if st.st_size > max_bytes:
            raise CodecError("unknown_field", "supervisor receipt store exceeds maximum size")
        raw = os.read(fd, max_bytes + 1)
    finally:
        os.close(fd)
    if len(raw) > max_bytes:
        raise CodecError("unknown_field", "supervisor receipt store exceeds maximum size")
    doc = parse_strict_json(raw)
    if not isinstance(doc, dict):
        raise CodecError("unknown_field", "corrupt supervisor receipt store")
    return doc


class SupervisorReceiptStore:
    """Durable restart-persistent local store for fetched receipts, local dispositions, and ack cursors."""

    def __init__(self, path: str | Path, binary: str | None = None, expected_sha256: str | None = None):
        self.path = Path(path)
        self.binary = binary
        self.expected_sha256 = expected_sha256

    def _load(self) -> dict:
        doc = _read_regular_json_file(self.path)
        if doc is None:
            return {"schema": SUPERVISOR_STORE_SCHEMA, "cursors": {}, "receipts": {}}
        if doc.get("schema") != SUPERVISOR_STORE_SCHEMA:
            raise CodecError("invalid_schema_version", "unsupported supervisor receipt store schema")
        if not isinstance(doc.get("cursors"), dict) or not isinstance(doc.get("receipts"), dict):
            raise CodecError("unknown_field", "corrupt supervisor receipt store structure")
        return doc

    def _save(self, doc: dict) -> None:
        _atomic_write_json(self.path, doc)

    @staticmethod
    def _sup_key(owner: str, supervisor_id: str) -> str:
        return f"{owner}:{supervisor_id}"

    @staticmethod
    def _entry_key(owner: str, supervisor_id: str, seq: int) -> str:
        return f"{owner}:{supervisor_id}:{int(seq)}"

    def last_acked_seq(self, owner: str, supervisor_id: str) -> int:
        doc = self._load()
        return int(doc["cursors"].get(self._sup_key(owner, supervisor_id), 0))

    def get_entry(self, owner: str, supervisor_id: str, seq: int) -> dict | None:
        doc = self._load()
        entry = doc["receipts"].get(self._entry_key(owner, supervisor_id, seq))
        return dict(entry) if entry is not None else None

    def pending_entries(self, owner: str, supervisor_id: str) -> list[dict]:
        """Return all locally persisted entries not yet remotely acked, sorted by `seq`."""
        doc = self._load()
        prefix = f"{owner}:{supervisor_id}:"
        items = [
            dict(entry)
            for key, entry in doc["receipts"].items()
            if key.startswith(prefix) and not entry.get("remote_acked", False)
        ]
        items.sort(key=lambda e: int(e["receipt"]["seq"]))
        return items

    def persist_fetched(self, receipts: list[dict], expected_owner: str, expected_supervisor_id: str) -> list[dict]:
        """Validate and durably persist fetched receipts BEFORE any delivery or remote ack."""
        doc = self._load()
        changed = False
        validated: list[dict] = []
        for raw in receipts:
            rcpt = validate_result_receipt(raw)
            if rcpt["owner"] != expected_owner or rcpt["supervisor_id"] != expected_supervisor_id:
                raise CodecError("unauthorized_origin", "fetched receipt owner or supervisor_id mismatch")
            ekey = self._entry_key(rcpt["owner"], rcpt["supervisor_id"], int(rcpt["seq"]))
            existing = doc["receipts"].get(ekey)
            if existing is None:
                doc["receipts"][ekey] = {
                    "receipt": rcpt,
                    "local_disposition": "",
                    "remote_acked": False,
                    "ack_gen": 0,
                }
                changed = True
            else:
                prev = existing["receipt"]
                if prev["result_id"] != rcpt["result_id"] or prev["work_id"] != rcpt["work_id"]:
                    raise CodecError("ack_conflict", "conflicting duplicate receipt for seq")
            validated.append(rcpt)
        if changed or (validated and not self.path.exists()):
            self._save(doc)
        return validated

    def record_local_delivery(self, owner: str, supervisor_id: str, seq: int, disposition: str) -> dict:
        """Durably record the local delivery disposition BEFORE sending the remote HTTP ack."""
        if not isinstance(disposition, str) or disposition not in ACK_DISPOSITIONS:
            raise CodecError("invalid_ack_sequence", "invalid local delivery disposition")
        doc = self._load()
        ekey = self._entry_key(owner, supervisor_id, seq)
        entry = doc["receipts"].get(ekey)
        if entry is None:
            raise CodecError("invalid_ack_sequence", "cannot record local delivery for unpersisted receipt")
        existing_disp = str(entry.get("local_disposition") or "")
        if existing_disp and existing_disp != disposition:
            raise CodecError("ack_conflict", "conflicting local delivery disposition for seq")
        if not existing_disp:
            entry["local_disposition"] = disposition
            self._save(doc)
        return dict(entry)

    def check_ack_with_kernel(
        self,
        *,
        owner: str,
        supervisor_id: str,
        seq: int,
        ack_gen: int,
        active_supervisor_gen: int,
        disposition: str,
    ) -> dict:
        """Delegate the delivery-ack transition decision to the compiled Lean kernel."""
        doc = self._load()
        ekey = self._entry_key(owner, supervisor_id, seq)
        entry = doc["receipts"].get(ekey)
        if entry is None:
            raise CodecError("invalid_ack_sequence", "receipt not found in local store")
        rcpt = entry["receipt"]
        last_acked = int(doc["cursors"].get(self._sup_key(owner, supervisor_id), 0))
        committed_rid = rcpt["result_id"] if entry.get("remote_acked") else ""
        committed_wid = rcpt["work_id"] if entry.get("remote_acked") else ""
        committed_disp = str(entry.get("local_disposition") or "") if entry.get("remote_acked") else ""
        return decide_delivery_ack(
            {
                "receipt_supervisor": rcpt["supervisor_id"],
                "receipt_supervisor_gen": int(rcpt["supervisor_generation"]),
                "active_supervisor_gen": int(active_supervisor_gen),
                "receipt_seq": int(rcpt["seq"]),
                "receipt_result_id": rcpt["result_id"],
                "receipt_work_id": rcpt["work_id"],
                "last_acked_seq": last_acked,
                "committed_result_id": committed_rid,
                "committed_work_id": committed_wid,
                "committed_disposition": committed_disp,
                "event": "supervisor_ack",
                "ack_supervisor": supervisor_id,
                "ack_gen": int(ack_gen),
                "ack_seq": int(rcpt["seq"]),
                "ack_result_id": rcpt["result_id"],
                "ack_work_id": rcpt["work_id"],
                "disposition": disposition,
            },
            binary=self.binary,
            expected_sha256=self.expected_sha256,
        )

    def commit_remote_ack(
        self,
        *,
        owner: str,
        supervisor_id: str,
        seq: int,
        ack_gen: int,
        new_last_acked_seq: int,
        disposition: str,
    ) -> None:
        """Persist remote ack confirmation and advance contiguous cursor monotonically."""
        doc = self._load()
        ekey = self._entry_key(owner, supervisor_id, seq)
        entry = doc["receipts"].get(ekey)
        if entry is None:
            raise CodecError("invalid_ack_sequence", "receipt not found in local store")
        entry["local_disposition"] = disposition
        entry["remote_acked"] = True
        entry["ack_gen"] = int(ack_gen)
        skey = self._sup_key(owner, supervisor_id)
        prev = int(doc["cursors"].get(skey, 0))
        if int(new_last_acked_seq) > prev:
            doc["cursors"][skey] = int(new_last_acked_seq)
        self._save(doc)


class SupervisorLoop:
    """Durable supervisor poll loop: fetch -> persist -> deliver locally -> Lean check -> remote ack."""

    def __init__(
        self,
        *,
        transport: ExecHttpTransport,
        store: SupervisorReceiptStore,
        owner: str,
        supervisor_id: str,
        generation_provider: Callable[[], int] | int,
        deliver_fn: Callable[[dict], str],
        sleep_fn: Callable[[float], None] = time.sleep,
    ):
        if not isinstance(owner, str) or not owner.strip():
            raise CodecError("unauthorized_origin", "owner is required")
        if not isinstance(supervisor_id, str) or not supervisor_id.strip():
            raise CodecError("unauthorized_origin", "supervisor_id is required")
        if not callable(deliver_fn):
            raise CodecError("missing_required_field", "deliver_fn must be callable")
        if callable(generation_provider):
            self._get_generation = generation_provider
        elif not isinstance(generation_provider, bool) and isinstance(generation_provider, int) and generation_provider >= 1:
            gen_val = int(generation_provider)
            self._get_generation = lambda: gen_val
        else:
            raise CodecError("stale_supervisor_generation", "generation_provider must be a positive int or callable")

        self.transport = transport
        self.store = store
        self.owner = owner
        self.supervisor_id = supervisor_id
        self.deliver_fn = deliver_fn
        self._sleep_fn = sleep_fn

    def _current_generation(self) -> int:
        gen = self._get_generation()
        if isinstance(gen, bool) or not isinstance(gen, int) or gen < 1:
            raise CodecError("stale_supervisor_generation", "supervisor generation must be a positive integer")
        return int(gen)

    def poll_once(self) -> dict:
        """Execute one durable fetch -> persist -> deliver -> Lean-verified ack cycle."""
        current_gen = self._current_generation()
        errors: list[str] = []
        acked_seqs: list[int] = []
        delivered_count = 0

        fetched = self.transport.fetch_pending_receipts()
        # Step 1: Persist durably BEFORE any local delivery or remote acknowledgment.
        validated = self.store.persist_fetched(fetched, self.owner, self.supervisor_id)
        server_pending_seqs = {int(r["seq"]) for r in validated}

        # Step 2: Re-ack any already-committed receipt the server still reports as pending
        # (e.g. if a previous remote ack response was lost after local commit or server rolled back).
        last_acked = self.store.last_acked_seq(self.owner, self.supervisor_id)
        for seq in sorted(s for s in server_pending_seqs if s <= last_acked):
            entry = self.store.get_entry(self.owner, self.supervisor_id, seq)
            if entry is None or not entry.get("local_disposition"):
                continue
            disp = str(entry["local_disposition"])
            dec = self.store.check_ack_with_kernel(
                owner=self.owner,
                supervisor_id=self.supervisor_id,
                seq=seq,
                ack_gen=current_gen,
                active_supervisor_gen=current_gen,
                disposition=disp,
            )
            if not dec["acked"]:
                errors.append(dec["error_code"] or "ack_conflict")
                return self._summary(len(validated), delivered_count, acked_seqs, errors, current_gen)
            rcpt = entry["receipt"]
            try:
                ack_res = self.transport.ack_receipt(
                    supervisor_id=self.supervisor_id,
                    supervisor_generation=current_gen,
                    result_id=rcpt["result_id"],
                    work_id=rcpt["work_id"],
                    seq=seq,
                    disposition=disp,
                )
            except TransportError as err:
                errors.append(err.code)
                return self._summary(len(validated), delivered_count, acked_seqs, errors, current_gen)
            if not ack_res["acked"]:
                errors.append(ack_res["error_code"] or "invalid_ack_sequence")
                return self._summary(len(validated), delivered_count, acked_seqs, errors, current_gen)
            acked_seqs.append(seq)

        # Step 3: Deliver and ack strictly contiguous unacked receipts (`last_acked_seq + 1`).
        next_seq = self.store.last_acked_seq(self.owner, self.supervisor_id) + 1
        while True:
            entry = self.store.get_entry(self.owner, self.supervisor_id, next_seq)
            if entry is None:
                # If higher-seq receipts are persisted, verify via Lean that out-of-order ack is refused.
                higher = [e for e in self.store.pending_entries(self.owner, self.supervisor_id) if int(e["receipt"]["seq"]) > next_seq]
                if higher:
                    gap_seq = int(higher[0]["receipt"]["seq"])
                    gap_dec = self.store.check_ack_with_kernel(
                        owner=self.owner,
                        supervisor_id=self.supervisor_id,
                        seq=gap_seq,
                        ack_gen=current_gen,
                        active_supervisor_gen=current_gen,
                        disposition="accepted",
                    )
                    if not gap_dec["acked"] and gap_dec["error_code"]:
                        errors.append(gap_dec["error_code"])
                break

            rcpt = entry["receipt"]
            disp = str(entry.get("local_disposition") or "")
            if not disp:
                # Verify generation/sequence readiness with Lean before delivering or acking.
                disp = str(self.deliver_fn(dict(rcpt)) or "").strip()
                if not disp:
                    # Local delivery not yet confirmed: do NOT acknowledge and preserve order.
                    break
                if disp not in ACK_DISPOSITIONS:
                    errors.append("invalid_ack_sequence")
                    break
                # Persist local delivery disposition durably BEFORE sending remote ack.
                self.store.record_local_delivery(self.owner, self.supervisor_id, next_seq, disp)
                delivered_count += 1

            dec = self.store.check_ack_with_kernel(
                owner=self.owner,
                supervisor_id=self.supervisor_id,
                seq=next_seq,
                ack_gen=current_gen,
                active_supervisor_gen=current_gen,
                disposition=disp,
            )
            if not dec["acked"]:
                errors.append(dec["error_code"] or "invalid_ack_sequence")
                break

            try:
                ack_res = self.transport.ack_receipt(
                    supervisor_id=self.supervisor_id,
                    supervisor_generation=current_gen,
                    result_id=rcpt["result_id"],
                    work_id=rcpt["work_id"],
                    seq=next_seq,
                    disposition=disp,
                )
            except TransportError as err:
                errors.append(err.code)
                break

            if not ack_res["acked"]:
                errors.append(ack_res["error_code"] or "invalid_ack_sequence")
                break

            self.store.commit_remote_ack(
                owner=self.owner,
                supervisor_id=self.supervisor_id,
                seq=next_seq,
                ack_gen=current_gen,
                new_last_acked_seq=dec["new_last_acked_seq"],
                disposition=disp,
            )
            acked_seqs.append(next_seq)
            next_seq += 1

        return self._summary(len(validated), delivered_count, acked_seqs, errors, current_gen)

    def _summary(self, fetched: int, delivered: int, acked: list[int], errors: list[str], generation: int) -> dict:
        return {
            "fetched": fetched,
            "delivered": delivered,
            "acked": acked,
            "errors": errors,
            "last_acked_seq": self.store.last_acked_seq(self.owner, self.supervisor_id),
            "generation": generation,
        }

    def run_forever(self, *, poll_interval_s: float = 1.0, max_ticks: int | None = None, stop_event=None) -> list[dict]:
        """Run `poll_once()` repeatedly until `max_ticks` is reached or `stop_event` is set."""
        if isinstance(poll_interval_s, bool) or not isinstance(poll_interval_s, (int, float)) or float(poll_interval_s) < 0:
            raise CodecError("missing_required_field", "poll_interval_s must be non-negative")
        results: list[dict] = []
        tick = 0
        while True:
            if stop_event is not None and stop_event.is_set():
                break
            if max_ticks is not None and tick >= max_ticks:
                break
            results.append(self.poll_once())
            tick += 1
            if max_ticks is not None and tick >= max_ticks:
                break
            if stop_event is not None and stop_event.is_set():
                break
            self._sleep_fn(float(poll_interval_s))
        return results
