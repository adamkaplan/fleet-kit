"""Durable supervisor result-delivery and generation-fenced ack loop (`workspec.result.v1`).

Delivery semantics (at-least-once, persist-before-ack):
  1. Acquire an exclusive cross-process supervisor instance lock for the lifetime of
     `SupervisorLoop` so two loops never race on the same store.
  2. Fetch pending `workspec.result.v1` receipts over HTTP
     (`GET /v1/work/receipts/pending?supervisor_id=<id>`). Invalid or foreign-owner
     receipts are quarantined visibly without discarding valid receipts in the batch.
  3. Persist every valid fetched receipt durably to local disk (`fsync` + atomic rename
     under cross-process `fcntl.flock`) BEFORE local delivery or remote acknowledgment.
  4. Verify generation and sequence readiness via compiled Lean `exec.delivery_ack`
     BEFORE calling `deliver_fn`. Local delivery is **at-least-once**: if the process
     crashes after `deliver_fn` runs and before `record_local_delivery` fsyncs, restart
     will invoke `deliver_fn` again; callers MUST deduplicate on `receipt["result_id"]`.
  5. Send `POST /v1/work/receipts/ack` with the current `supervisor_generation`.
  6. Advance the durable local cursor ONLY after the remote ack succeeds (`acked` or
     `idempotent_acked`), archiving the acknowledged receipt to `<stem>.archive.jsonl`
     (never silently deleted).

Static-to-registered supervisor migration:
  A supervisor bound by static configuration and never registered continues working at
  generation 1. To migrate to explicit registration, persist a stable `registration_id`
  via `SupervisorReceiptStore.get_or_create_registration_id(...)` and call
  `transport.register_supervisor(...)` (binds generation 1 if unregistered), or
  perform one explicit `transport.takeover_supervisor(..., expected_generation=...)`
  when replacing a previously registered installation.
"""
from __future__ import annotations

import fcntl
import json
import os
import secrets
import stat
import threading
import time
from pathlib import Path
from typing import Callable

from fleetkit.exec_client.client import _atomic_write_json, _file_lock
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
MAX_QUARANTINE_ITEMS = 256
MAX_ACKED_RECORDS = 512
MAX_UNACKED_FETCH_PER_TICK = 4
QUARANTINE_RECHECK_MIN_S = 60
QUARANTINE_RECHECK_MAX_S = 3600

_ACTIVE_SUPERVISOR_LOCKS_GUARD = threading.Lock()
_ACTIVE_SUPERVISOR_LOCKS: set[str] = set()


class SupervisorLockError(RuntimeError):
    """Raised when another `SupervisorLoop` instance already holds the exclusive supervisor lock."""

    def __init__(self, message: str = "supervisor loop lock is already held by another instance"):
        super().__init__(message)
        self.code = "supervisor_lock_held"


def _lp(value: str) -> str:
    return f"{len(value)}:{value}"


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
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = os.read(fd, min(65536, max_bytes - total + 1))
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise CodecError("unknown_field", "supervisor receipt store exceeds maximum size")
            chunks.append(chunk)
        raw = b"".join(chunks)
    finally:
        os.close(fd)
    doc = parse_strict_json(raw)
    if not isinstance(doc, dict):
        raise CodecError("unknown_field", "corrupt supervisor receipt store")
    return doc


def _append_archive_jsonl(archive_path: Path, record: dict) -> None:
    archive_path.parent.mkdir(parents=True, exist_ok=True)
    line = (json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")
    fd = os.open(str(archive_path), os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
    try:
        os.chmod(archive_path, 0o600)
        written = 0
        while written < len(line):
            written += os.write(fd, line[written:])
        os.fsync(fd)
    finally:
        os.close(fd)


class SupervisorReceiptStore:
    """Durable restart-persistent local store for fetched receipts, quarantine, archive, and ack cursors."""

    def __init__(
        self,
        path: str | Path,
        binary: str | None = None,
        expected_sha256: str | None = None,
        max_acked_records: int = MAX_ACKED_RECORDS,
    ):
        self.path = Path(path)
        self.binary = binary
        self.expected_sha256 = expected_sha256
        if isinstance(max_acked_records, bool) or not isinstance(max_acked_records, int) or max_acked_records < 1:
            raise CodecError("missing_required_field", "max_acked_records must be a positive integer")
        self._max_acked_records = int(max_acked_records)

    @property
    def archive_path(self) -> Path:
        return self.path.parent / f"{self.path.stem}.archive.jsonl"

    def _load(self) -> dict:
        doc = _read_regular_json_file(self.path)
        if doc is None:
            return {
                "schema": SUPERVISOR_STORE_SCHEMA,
                "cursors": {},
                "receipts": {},
                "acked_records": {},
                "quarantined": [],
                "registrations": {},
            }
        if doc.get("schema") != SUPERVISOR_STORE_SCHEMA:
            raise CodecError("invalid_schema_version", "unsupported supervisor receipt store schema")
        if not isinstance(doc.get("cursors"), dict) or not isinstance(doc.get("receipts"), dict):
            raise CodecError("unknown_field", "corrupt supervisor receipt store structure")
        doc.setdefault("acked_records", {})
        doc.setdefault("quarantined", [])
        doc.setdefault("registrations", {})
        return doc

    def _save(self, doc: dict) -> None:
        _atomic_write_json(self.path, doc)

    @staticmethod
    def _sup_key(owner: str, supervisor_id: str) -> str:
        return f"{_lp(owner)}:{_lp(supervisor_id)}"

    @staticmethod
    def _entry_key(owner: str, supervisor_id: str, seq: int) -> str:
        return f"{_lp(owner)}:{_lp(supervisor_id)}:{int(seq)}"

    def get_or_create_registration_id(self, owner: str, supervisor_id: str) -> str:
        """Return the stable persisted `registration_id` for `(owner, supervisor_id)`, creating it once."""
        with _file_lock(self.path):
            doc = self._load()
            skey = self._sup_key(owner, supervisor_id)
            existing = doc["registrations"].get(skey)
            if isinstance(existing, str) and existing.strip():
                return existing
            reg_id = "reg_" + secrets.token_hex(12)
            doc["registrations"][skey] = reg_id
            self._save(doc)
            return reg_id

    def last_acked_seq(self, owner: str, supervisor_id: str) -> int:
        with _file_lock(self.path):
            doc = self._load()
            return int(doc["cursors"].get(self._sup_key(owner, supervisor_id), 0))

    def sync_remote_cursor(self, owner: str, supervisor_id: str, remote_last_acked_seq: int) -> int:
        """Monotonically advance local cursor to match an authoritative remote cursor (never decreases)."""
        if isinstance(remote_last_acked_seq, bool) or not isinstance(remote_last_acked_seq, int) or remote_last_acked_seq < 0:
            raise CodecError("invalid_ack_sequence", "remote_last_acked_seq must be a non-negative integer")
        with _file_lock(self.path):
            doc = self._load()
            skey = self._sup_key(owner, supervisor_id)
            cur = int(doc["cursors"].get(skey, 0))
            if remote_last_acked_seq > cur:
                doc["cursors"][skey] = int(remote_last_acked_seq)
                self._save(doc)
                return int(remote_last_acked_seq)
            return cur

    def _lookup_archived_ack(self, owner: str, supervisor_id: str, seq: int) -> dict | None:
        """Scan sibling `<stem>.archive.jsonl` for an older remote-acked receipt pruned from hot `acked_records`."""
        if not self.archive_path.is_file():
            return None
        target_seq = int(seq)
        try:
            with open(self.archive_path, "r", encoding="utf-8") as handle:
                for line in handle:
                    s = line.strip()
                    if not s:
                        continue
                    try:
                        rec = json.loads(s)
                    except ValueError:
                        continue
                    if (
                        isinstance(rec, dict)
                        and rec.get("owner") == owner
                        and rec.get("supervisor_id") == supervisor_id
                        and int(rec.get("seq") or 0) == target_seq
                    ):
                        rcpt = rec.get("receipt") if isinstance(rec.get("receipt"), dict) else {}
                        return {
                            "owner": owner,
                            "supervisor_id": supervisor_id,
                            "seq": target_seq,
                            "receipt_supervisor_gen": int(rcpt.get("supervisor_generation") or 1),
                            "result_id": str(rcpt.get("result_id") or ""),
                            "work_id": str(rcpt.get("work_id") or ""),
                            "local_disposition": str(rec.get("disposition") or ""),
                            "remote_acked": True,
                            "ack_gen": int(rec.get("ack_gen") or 0),
                        }
        except OSError:
            return None
        return None

    def get_entry(self, owner: str, supervisor_id: str, seq: int) -> dict | None:
        with _file_lock(self.path):
            doc = self._load()
            ekey = self._entry_key(owner, supervisor_id, seq)
            entry = doc["receipts"].get(ekey)
            if entry is not None:
                return dict(entry)
            acked = doc["acked_records"].get(ekey)
            if acked is not None:
                return dict(acked)
            archived = self._lookup_archived_ack(owner, supervisor_id, seq)
            if archived is not None:
                return archived
            return None

    def pending_entries(self, owner: str, supervisor_id: str) -> list[dict]:
        """Return all locally persisted entries for exact `(owner, supervisor_id)` not yet remotely acked."""
        with _file_lock(self.path):
            doc = self._load()
            items = [
                dict(entry)
                for entry in doc["receipts"].values()
                if (
                    entry.get("receipt", {}).get("owner") == owner
                    and entry.get("receipt", {}).get("supervisor_id") == supervisor_id
                    and not entry.get("remote_acked", False)
                )
            ]
            items.sort(key=lambda e: int(e["receipt"]["seq"]))
            return items

    def quarantined_entries(self) -> list[dict]:
        """Return all quarantined malformed, foreign-owner, or conflicting receipts."""
        with _file_lock(self.path):
            doc = self._load()
            return [dict(q) for q in doc.get("quarantined", [])]

    def _quarantine_dir(self, quarantine_dir: Path | None = None) -> Path:
        return Path(quarantine_dir) if quarantine_dir is not None else (self.path.parent / "exec-quarantine")

    def _save_quarantine_raw(self, qdir: Path, supervisor_id: str, seq: int, raw_bytes: bytes) -> str:
        qdir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(qdir, 0o700)
        except OSError:
            pass
        safe_sup = "".join(ch if (ch.isalnum() or ch in "._-") else "_" for ch in (supervisor_id or "sup"))[:64] or "sup"
        dest = qdir / f"{safe_sup}-seq-{int(seq)}.json"
        if not dest.exists():
            tmp = qdir / f".{dest.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
            fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(raw_bytes)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(tmp, dest)
                try:
                    os.chmod(dest, 0o600)
                except OSError:
                    pass
            except Exception:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass
                raise
        return str(dest)

    def record_quarantined(
        self,
        items: list[dict],
        *,
        owner: str = "",
        supervisor_id: str = "",
        quarantine_dir: Path | None = None,
    ) -> None:
        if not items:
            return
        qdir = self._quarantine_dir(quarantine_dir)
        with _file_lock(self.path):
            doc = self._load()
            qlist = doc["quarantined"]
            for raw_item in items:
                item = {k: v for k, v in raw_item.items() if k != "raw_bytes"}
                sup = str(item.get("supervisor_id") or supervisor_id or "").strip()
                own = str(item.get("owner") or owner or "").strip()
                seq = item.get("seq")
                seq_int = int(seq) if isinstance(seq, int) and not isinstance(seq, bool) else 0
                if sup:
                    item["supervisor_id"] = sup
                if own:
                    item["owner"] = own
                raw_b = raw_item.get("raw_bytes")
                if isinstance(raw_b, (bytes, bytearray)) and seq_int > 0:
                    item["raw_path"] = self._save_quarantine_raw(qdir, sup, seq_int, bytes(raw_b))
                # Deduplicate by (supervisor_id, seq) when seq > 0, preserving alerted_recipients & existing raw_path,
                # and advancing persisted exponential recheck backoff (1m -> 2m -> ... -> 1h).
                now_s = int(time.time())
                replaced = False
                if seq_int > 0:
                    for idx, existing in enumerate(qlist):
                        ex_sup = str(existing.get("supervisor_id") or "").strip()
                        ex_seq = existing.get("seq")
                        if ex_seq == seq_int and (ex_sup == sup or not ex_sup or not sup):
                            merged = dict(existing)
                            merged.update(item)
                            prev_recips = list(existing.get("alerted_recipients") or [])
                            if prev_recips:
                                merged["alerted_recipients"] = prev_recips
                            else:
                                merged.setdefault("alerted_recipients", [])
                            if existing.get("alerted"):
                                merged["alerted"] = True
                            if existing.get("raw_path") and not item.get("raw_path"):
                                merged["raw_path"] = existing["raw_path"]
                            attempts = max(1, int(existing.get("recheck_attempts") or 1)) + 1
                            delay = min(QUARANTINE_RECHECK_MAX_S, QUARANTINE_RECHECK_MIN_S * (2 ** (attempts - 1)))
                            merged["recheck_attempts"] = attempts
                            merged["next_recheck_epoch_s"] = now_s + delay
                            qlist[idx] = merged
                            replaced = True
                            break
                if not replaced:
                    item.setdefault("alerted", False)
                    item.setdefault("alerted_recipients", [])
                    item["recheck_attempts"] = 1
                    item["next_recheck_epoch_s"] = now_s + QUARANTINE_RECHECK_MIN_S
                    qlist.append(item)
            if len(qlist) > MAX_QUARANTINE_ITEMS:
                doc["quarantined"] = qlist[-MAX_QUARANTINE_ITEMS:]
            self._save(doc)

    def quarantined_seqs(self, supervisor_id: str) -> set[int]:
        sup = str(supervisor_id or "").strip()
        with _file_lock(self.path):
            doc = self._load()
            out: set[int] = set()
            for q in doc.get("quarantined", []):
                q_sup = str(q.get("supervisor_id") or "").strip()
                q_seq = q.get("seq")
                if isinstance(q_seq, int) and not isinstance(q_seq, bool) and q_seq > 0 and (q_sup == sup or not q_sup):
                    out.add(q_seq)
            return out

    def due_quarantined_seqs(self, supervisor_id: str, *, now_epoch_s: int | None = None) -> set[int]:
        sup = str(supervisor_id or "").strip()
        now_s = int(time.time()) if now_epoch_s is None else int(now_epoch_s)
        with _file_lock(self.path):
            doc = self._load()
            out: set[int] = set()
            for q in doc.get("quarantined", []):
                q_sup = str(q.get("supervisor_id") or "").strip()
                q_seq = q.get("seq")
                nxt = q.get("next_recheck_epoch_s")
                if (
                    isinstance(q_seq, int) and not isinstance(q_seq, bool) and q_seq > 0
                    and (q_sup == sup or not q_sup)
                    and (nxt is None or int(nxt) <= now_s)
                ):
                    out.add(q_seq)
            return out

    def quarantined_for_alerts(self, supervisor_id: str) -> list[dict]:
        """Return all active quarantined entries for `supervisor_id` (each carries `alerted_recipients`)."""
        sup = str(supervisor_id or "").strip()
        with _file_lock(self.path):
            doc = self._load()
            out: list[dict] = []
            for q in doc.get("quarantined", []):
                q_sup = str(q.get("supervisor_id") or "").strip()
                if q_sup == sup or not q_sup:
                    out.append(dict(q))
            out.sort(key=lambda e: int(e.get("seq") or 0))
            return out

    def mark_quarantined_recipient_alerted(self, supervisor_id: str, seq: int, recipient: str) -> None:
        sup = str(supervisor_id or "").strip()
        recip = str(recipient or "").strip()
        if not recip:
            return
        with _file_lock(self.path):
            doc = self._load()
            changed = False
            for q in doc.get("quarantined", []):
                q_sup = str(q.get("supervisor_id") or "").strip()
                if q.get("seq") == int(seq) and (q_sup == sup or not q_sup):
                    recips = list(q.get("alerted_recipients") or [])
                    if recip not in recips:
                        recips.append(recip)
                        q["alerted_recipients"] = recips
                        changed = True
            if changed:
                self._save(doc)

    def unalerted_quarantined(self, supervisor_id: str) -> list[dict]:
        sup = str(supervisor_id or "").strip()
        with _file_lock(self.path):
            doc = self._load()
            out: list[dict] = []
            for q in doc.get("quarantined", []):
                q_sup = str(q.get("supervisor_id") or "").strip()
                if (q_sup == sup or not q_sup) and not q.get("alerted"):
                    out.append(dict(q))
            out.sort(key=lambda e: int(e.get("seq") or 0))
            return out

    def mark_quarantined_alerted(self, supervisor_id: str, seq: int) -> None:
        sup = str(supervisor_id or "").strip()
        with _file_lock(self.path):
            doc = self._load()
            changed = False
            for q in doc.get("quarantined", []):
                q_sup = str(q.get("supervisor_id") or "").strip()
                if q.get("seq") == int(seq) and (q_sup == sup or not q_sup):
                    if not q.get("alerted"):
                        q["alerted"] = True
                        changed = True
            if changed:
                self._save(doc)

    def clear_quarantined_seq(self, supervisor_id: str, seq: int) -> None:
        sup = str(supervisor_id or "").strip()
        with _file_lock(self.path):
            doc = self._load()
            before = doc.get("quarantined", [])
            after = [
                q for q in before
                if not (q.get("seq") == int(seq) and (str(q.get("supervisor_id") or "").strip() in (sup, "")))
            ]
            if len(after) != len(before):
                doc["quarantined"] = after
                self._save(doc)

    def try_rehydrate_quarantined(self, expected_owner: str, expected_supervisor_id: str) -> list[dict]:
        """Re-check saved quarantine raw files against the current validator (e.g. after an upgrade).
        Any receipt that now validates is persisted normally and cleared from quarantine."""
        candidates = []
        with _file_lock(self.path):
            doc = self._load()
            for q in doc.get("quarantined", []):
                q_sup = str(q.get("supervisor_id") or "").strip()
                raw_path = str(q.get("raw_path") or "").strip()
                q_seq = q.get("seq")
                if raw_path and isinstance(q_seq, int) and not isinstance(q_seq, bool) and q_seq > 0 and (q_sup == expected_supervisor_id or not q_sup):
                    candidates.append((q_seq, Path(raw_path)))
        promoted: list[dict] = []
        for q_seq, path in sorted(candidates):
            if not path.is_file():
                continue
            try:
                raw = path.read_bytes()
                parsed = parse_strict_json(raw)
                rcpt = validate_result_receipt(parsed)
                if int(rcpt["seq"]) != q_seq:
                    continue
                if rcpt["owner"] != expected_owner or rcpt["supervisor_id"] != expected_supervisor_id:
                    continue
            except (OSError, CodecError):
                continue
            validated, _ = self.persist_fetched_with_quarantine([rcpt], expected_owner, expected_supervisor_id)
            if validated:
                self.clear_quarantined_seq(expected_supervisor_id, q_seq)
                promoted.extend(validated)
        return promoted

    def persist_fetched_with_quarantine(
        self,
        receipts: list[dict],
        expected_owner: str,
        expected_supervisor_id: str,
    ) -> tuple[list[dict], list[dict]]:
        """Validate and durably persist valid receipts BEFORE delivery/ack; quarantine bad/foreign ones."""
        with _file_lock(self.path):
            doc = self._load()
            changed = False
            validated: list[dict] = []
            quarantined: list[dict] = []
            for raw in receipts:
                try:
                    rcpt = validate_result_receipt(raw)
                except CodecError as err:
                    quarantined.append({
                        "error_code": err.code,
                        "seq": raw.get("seq") if isinstance(raw, dict) and isinstance(raw.get("seq"), int) and not isinstance(raw.get("seq"), bool) else 0,
                        "result_id": str(raw.get("result_id") or "")[:64] if isinstance(raw, dict) else "",
                        "work_id": str(raw.get("work_id") or "")[:64] if isinstance(raw, dict) else "",
                    })
                    changed = True
                    continue
                if rcpt["owner"] != expected_owner or rcpt["supervisor_id"] != expected_supervisor_id:
                    quarantined.append({
                        "error_code": "unauthorized_origin",
                        "seq": int(rcpt["seq"]),
                        "result_id": rcpt["result_id"],
                        "work_id": rcpt["work_id"],
                    })
                    changed = True
                    continue
                ekey = self._entry_key(rcpt["owner"], rcpt["supervisor_id"], int(rcpt["seq"]))
                existing = doc["receipts"].get(ekey)
                acked_rec = doc["acked_records"].get(ekey)
                if existing is None and acked_rec is None:
                    last_acked = int(doc["cursors"].get(self._sup_key(rcpt["owner"], rcpt["supervisor_id"]), 0))
                    if int(rcpt["seq"]) <= last_acked:
                        acked_rec = self._lookup_archived_ack(rcpt["owner"], rcpt["supervisor_id"], int(rcpt["seq"]))
                if existing is not None:
                    prev = existing["receipt"]
                    if prev["result_id"] != rcpt["result_id"] or prev["work_id"] != rcpt["work_id"]:
                        quarantined.append({
                            "error_code": "ack_conflict",
                            "seq": int(rcpt["seq"]),
                            "result_id": rcpt["result_id"],
                            "work_id": rcpt["work_id"],
                        })
                        changed = True
                        continue
                elif acked_rec is not None:
                    if acked_rec["result_id"] != rcpt["result_id"] or acked_rec["work_id"] != rcpt["work_id"]:
                        quarantined.append({
                            "error_code": "ack_conflict",
                            "seq": int(rcpt["seq"]),
                            "result_id": rcpt["result_id"],
                            "work_id": rcpt["work_id"],
                        })
                        changed = True
                        continue
                else:
                    doc["receipts"][ekey] = {
                        "receipt": rcpt,
                        "local_disposition": "",
                        "remote_acked": False,
                        "ack_gen": 0,
                    }
                    changed = True
                validated.append(rcpt)
            if quarantined:
                doc["quarantined"].extend(quarantined)
                if len(doc["quarantined"]) > MAX_QUARANTINE_ITEMS:
                    doc["quarantined"] = doc["quarantined"][-MAX_QUARANTINE_ITEMS:]
            if changed or (validated and not self.path.exists()):
                self._save(doc)
            return validated, quarantined

    def persist_fetched(self, receipts: list[dict], expected_owner: str, expected_supervisor_id: str) -> list[dict]:
        """Strict wrapper: persists valid receipts and raises `CodecError` if any receipt was quarantined."""
        validated, quarantined = self.persist_fetched_with_quarantine(receipts, expected_owner, expected_supervisor_id)
        if quarantined:
            raise CodecError(quarantined[0]["error_code"], "invalid, foreign, or conflicting receipt quarantined")
        return validated

    def record_local_delivery(self, owner: str, supervisor_id: str, seq: int, disposition: str) -> dict:
        """Durably record the local delivery disposition BEFORE sending the remote HTTP ack."""
        if not isinstance(disposition, str) or disposition not in ACK_DISPOSITIONS:
            raise CodecError("invalid_ack_sequence", "invalid local delivery disposition")
        with _file_lock(self.path):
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
        with _file_lock(self.path):
            doc = self._load()
            ekey = self._entry_key(owner, supervisor_id, seq)
            entry = doc["receipts"].get(ekey)
            acked_rec = doc["acked_records"].get(ekey)
            last_acked = int(doc["cursors"].get(self._sup_key(owner, supervisor_id), 0))
            if entry is None and acked_rec is None and int(seq) <= last_acked:
                acked_rec = self._lookup_archived_ack(owner, supervisor_id, seq)
            if entry is not None:
                rcpt = entry["receipt"]
                rsup = rcpt["supervisor_id"]
                rgen = int(rcpt["supervisor_generation"])
                rseq = int(rcpt["seq"])
                rrid = rcpt["result_id"]
                rwid = rcpt["work_id"]
                crid = rrid if entry.get("remote_acked") else ""
                cwid = rwid if entry.get("remote_acked") else ""
                cdisp = str(entry.get("local_disposition") or "") if entry.get("remote_acked") else ""
            elif acked_rec is not None:
                rsup = str(acked_rec["supervisor_id"])
                rgen = int(acked_rec["receipt_supervisor_gen"])
                rseq = int(acked_rec["seq"])
                rrid = str(acked_rec["result_id"])
                rwid = str(acked_rec["work_id"])
                crid = rrid
                cwid = rwid
                cdisp = str(acked_rec["local_disposition"])
            else:
                raise CodecError("invalid_ack_sequence", "receipt not found in local store")
        return decide_delivery_ack(
            {
                "receipt_supervisor": rsup,
                "receipt_supervisor_gen": rgen,
                "active_supervisor_gen": int(active_supervisor_gen),
                "receipt_seq": rseq,
                "receipt_result_id": rrid,
                "receipt_work_id": rwid,
                "last_acked_seq": last_acked,
                "committed_result_id": crid,
                "committed_work_id": cwid,
                "committed_disposition": cdisp,
                "event": "supervisor_ack",
                "ack_supervisor": supervisor_id,
                "ack_gen": int(ack_gen),
                "ack_seq": rseq,
                "ack_result_id": rrid,
                "ack_work_id": rwid,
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
        """Archive the acknowledged receipt to `<stem>.archive.jsonl` and advance contiguous cursor."""
        with _file_lock(self.path):
            doc = self._load()
            ekey = self._entry_key(owner, supervisor_id, seq)
            entry = doc["receipts"].get(ekey)
            if entry is None:
                raise CodecError("invalid_ack_sequence", "receipt not found in local store")
            rcpt = entry["receipt"]
            # Durably append to sibling archive BEFORE removing full payload from hot store.
            _append_archive_jsonl(
                self.archive_path,
                {
                    "owner": owner,
                    "supervisor_id": supervisor_id,
                    "seq": int(seq),
                    "ack_gen": int(ack_gen),
                    "disposition": disposition,
                    "receipt": rcpt,
                },
            )
            doc["acked_records"][ekey] = {
                "owner": owner,
                "supervisor_id": supervisor_id,
                "seq": int(seq),
                "receipt_supervisor_gen": int(rcpt["supervisor_generation"]),
                "result_id": rcpt["result_id"],
                "work_id": rcpt["work_id"],
                "local_disposition": disposition,
                "remote_acked": True,
                "ack_gen": int(ack_gen),
            }
            doc["receipts"].pop(ekey, None)
            # Keep hot `acked_records` bounded; older acked receipts remain durably in `<stem>.archive.jsonl`.
            if len(doc["acked_records"]) > self._max_acked_records:
                ordered = sorted(
                    doc["acked_records"].items(),
                    key=lambda kv: (int(kv[1].get("seq") or 0), kv[0]),
                )
                doc["acked_records"] = dict(ordered[-self._max_acked_records:])
            skey = self._sup_key(owner, supervisor_id)
            prev = int(doc["cursors"].get(skey, 0))
            if int(new_last_acked_seq) > prev:
                doc["cursors"][skey] = int(new_last_acked_seq)
            self._save(doc)


class SupervisorLoop:
    """Durable supervisor poll loop holding an exclusive cross-process supervisor instance lock."""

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
        self._lock_fd: int | None = None
        self._lock_key: str = ""
        self._acquire_instance_lock()

    def _acquire_instance_lock(self) -> None:
        lock_path = self.store.path.parent / f"{self.store.path.name}.supervisor.lock"
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock_key = str(lock_path.resolve())
        with _ACTIVE_SUPERVISOR_LOCKS_GUARD:
            if lock_key in _ACTIVE_SUPERVISOR_LOCKS:
                raise SupervisorLockError()
            fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
            try:
                os.chmod(lock_path, 0o600)
            except OSError:
                pass
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                os.close(fd)
                raise SupervisorLockError() from None
            except BaseException:
                os.close(fd)
                raise
            _ACTIVE_SUPERVISOR_LOCKS.add(lock_key)
            self._lock_fd = fd
            self._lock_key = lock_key

    def close(self) -> None:
        """Release the exclusive supervisor instance lock."""
        fd = self._lock_fd
        key = self._lock_key
        if fd is None:
            return
        self._lock_fd = None
        self._lock_key = ""
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)
        finally:
            with _ACTIVE_SUPERVISOR_LOCKS_GUARD:
                _ACTIVE_SUPERVISOR_LOCKS.discard(key)

    def __enter__(self) -> SupervisorLoop:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass

    def _current_generation(self) -> int:
        gen = self._get_generation()
        if isinstance(gen, bool) or not isinstance(gen, int) or gen < 1:
            raise CodecError("stale_supervisor_generation", "supervisor generation must be a positive integer")
        return int(gen)

    def poll_once(self) -> dict:
        """Execute one durable fetch -> persist -> Lean pre-check -> deliver -> remote ack cycle."""
        current_gen = self._current_generation()
        errors: list[str] = []
        acked_seqs: list[int] = []
        queued_acks: list[int] = []
        delivered_count = 0

        # Step 0 (async cursor-backed transports only; no-op for HTTP):
        # Verify remote cursor supervisor + generation fencing, archive confirmed acks, and sync cursor.
        remote_last_acked = None
        if hasattr(self.transport, "read_ack_cursor"):
            try:
                cursor = self.transport.read_ack_cursor(self.supervisor_id)
            except (TransportError, CodecError) as err:
                errors.append(getattr(err, "code", "transport_io_error"))
                return self._summary(0, 0, acked_seqs, errors, current_gen, queued_acks=queued_acks)
            remote_gen = int(cursor.get("active_generation") or 0)
            remote_last_acked = int(cursor.get("last_acked_seq") or 0)
            if remote_gen > 0 and current_gen < remote_gen:
                errors.append("stale_supervisor_generation")
                return self._summary(0, 0, acked_seqs, errors, current_gen, queued_acks=queued_acks)
            if remote_last_acked > 0:
                for entry in list(self.store.pending_entries(self.owner, self.supervisor_id)):
                    rcpt = entry.get("receipt") or {}
                    seq = int(rcpt.get("seq") or 0)
                    disp = str(entry.get("local_disposition") or "")
                    if 0 < seq <= remote_last_acked and disp:
                        self.store.commit_remote_ack(
                            owner=self.owner,
                            supervisor_id=self.supervisor_id,
                            seq=seq,
                            ack_gen=current_gen,
                            new_last_acked_seq=remote_last_acked,
                            disposition=disp,
                        )
                        acked_seqs.append(seq)
                self.store.sync_remote_cursor(self.owner, self.supervisor_id, remote_last_acked)

        # Step 1a: Re-check any saved quarantined raw receipts first (e.g. after a codec upgrade).
        self.store.try_rehydrate_quarantined(self.owner, self.supervisor_id)

        # For incremental Queue/Blob transports, never re-fetch receipts already saved in
        # SupervisorReceiptStore or already quarantined, and bound each pass to at most
        # MAX_UNACKED_FETCH_PER_TICK new receipts so a long backlog past a quarantined receipt
        # never re-downloads the whole queue.
        known_seqs = {
            int(e["receipt"]["seq"])
            for e in self.store.pending_entries(self.owner, self.supervisor_id)
            if isinstance(e.get("receipt"), dict) and "seq" in e["receipt"]
        }
        q_seqs = self.store.quarantined_seqs(self.supervisor_id)
        due_q_seqs = self.store.due_quarantined_seqs(self.supervisor_id)
        skip_q_seqs = q_seqs - due_q_seqs
        next_needed_seq = self.store.last_acked_seq(self.owner, self.supervisor_id) + 1
        try:
            if getattr(self.transport, "_supports_incremental_fetch", False):
                if next_needed_seq in known_seqs:
                    fetched, fetch_quarantined = [], []
                elif next_needed_seq in q_seqs:
                    fetched, fetch_quarantined = self.transport.fetch_pending_receipts_with_quarantine(
                        supervisor_id=self.supervisor_id,
                        after_seq=remote_last_acked,
                        skip_seqs=known_seqs | skip_q_seqs,
                        max_fetch=MAX_UNACKED_FETCH_PER_TICK,
                    )
                else:
                    fetched, fetch_quarantined = self.transport.fetch_pending_receipts_with_quarantine(
                        supervisor_id=self.supervisor_id,
                        after_seq=remote_last_acked,
                        skip_seqs=known_seqs | skip_q_seqs,
                        max_fetch=1,
                    )
                    if fetch_quarantined and any(q.get("seq") == next_needed_seq for q in fetch_quarantined):
                        self.store.record_quarantined(
                            fetch_quarantined,
                            owner=self.owner,
                            supervisor_id=self.supervisor_id,
                        )
                        errors.extend(item["error_code"] for item in fetch_quarantined)
                        q_seqs = self.store.quarantined_seqs(self.supervisor_id)
                        due_q_seqs = self.store.due_quarantined_seqs(self.supervisor_id)
                        skip_q_seqs = q_seqs - due_q_seqs
                        more_fetched, more_q = self.transport.fetch_pending_receipts_with_quarantine(
                            supervisor_id=self.supervisor_id,
                            after_seq=remote_last_acked,
                            skip_seqs=known_seqs | skip_q_seqs,
                            max_fetch=MAX_UNACKED_FETCH_PER_TICK,
                        )
                        fetched.extend(more_fetched)
                        fetch_quarantined = more_q
            else:
                fetched, fetch_quarantined = self.transport.fetch_pending_receipts_with_quarantine(
                    supervisor_id=self.supervisor_id,
                )
        except (TransportError, CodecError) as err:
            errors.append(getattr(err, "code", "transport_io_error"))
            return self._summary(0, 0, acked_seqs, errors, current_gen, queued_acks=queued_acks)

        if fetch_quarantined:
            self.store.record_quarantined(
                fetch_quarantined,
                owner=self.owner,
                supervisor_id=self.supervisor_id,
            )
            errors.extend(item["error_code"] for item in fetch_quarantined)

        # Step 1: Persist valid receipts durably BEFORE any local delivery or remote ack.
        validated, store_quarantined = self.store.persist_fetched_with_quarantine(
            fetched, self.owner, self.supervisor_id,
        )
        if store_quarantined:
            errors.extend(item["error_code"] for item in store_quarantined)
        server_pending_seqs = {int(r["seq"]) for r in validated}
        # Any previously quarantined seq that healed on re-fetch is cleared from active quarantine
        # (its saved raw evidence file on disk stays untouched).
        for healed_seq in server_pending_seqs & q_seqs:
            self.store.clear_quarantined_seq(self.supervisor_id, healed_seq)

        # Step 2: Re-ack any already-committed receipt the server still reports as pending.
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
            rid = entry["receipt"]["result_id"] if "receipt" in entry else entry["result_id"]
            wid = entry["receipt"]["work_id"] if "receipt" in entry else entry["work_id"]
            try:
                ack_res = self.transport.ack_receipt(
                    supervisor_id=self.supervisor_id,
                    supervisor_generation=current_gen,
                    result_id=rid,
                    work_id=wid,
                    seq=seq,
                    disposition=disp,
                )
            except TransportError as err:
                errors.append(err.code)
                return self._summary(len(validated), delivered_count, acked_seqs, errors, current_gen)
            if ack_res.get("queued") and not ack_res.get("acked"):
                queued_acks.append(seq)
                return self._summary(len(validated), delivered_count, acked_seqs, errors, current_gen, queued_acks=queued_acks)
            if not ack_res["acked"]:
                errors.append(ack_res["error_code"] or "invalid_ack_sequence")
                return self._summary(len(validated), delivered_count, acked_seqs, errors, current_gen, queued_acks=queued_acks)
            acked_seqs.append(seq)

        # Step 3: Deliver and ack strictly contiguous unacked receipts (`last_acked_seq + 1`).
        # When `next_seq` itself is quarantined (unreadable), continue bounded local delivery of
        # later valid receipts so one bad receipt never hides later results, while holding ALL
        # remote ACKs strictly in order (`>= next_seq` stays unacked until `next_seq` is settled).
        next_seq = self.store.last_acked_seq(self.owner, self.supervisor_id) + 1
        while True:
            entry = self.store.get_entry(self.owner, self.supervisor_id, next_seq)
            if entry is None or "receipt" not in entry:
                active_q = self.store.quarantined_seqs(self.supervisor_id)
                if next_seq in active_q:
                    if not errors:
                        q_code = next(
                            (str(q.get("error_code") or "") for q in self.store.quarantined_entries()
                             if q.get("seq") == next_seq and str(q.get("supervisor_id") or "") in (self.supervisor_id, "")),
                            "quarantined",
                        ) or "quarantined"
                        errors.append(q_code)
                    later_undelivered = [
                        e for e in self.store.pending_entries(self.owner, self.supervisor_id)
                        if int(e["receipt"]["seq"]) > next_seq and not e.get("local_disposition")
                    ][:MAX_UNACKED_FETCH_PER_TICK]
                    for later_entry in later_undelivered:
                        lrcpt = later_entry["receipt"]
                        lseq = int(lrcpt["seq"])
                        ldisp = str(self.deliver_fn(dict(lrcpt)) or "").strip()
                        if not ldisp:
                            continue
                        if ldisp not in ACK_DISPOSITIONS:
                            raise CodecError(
                                "invalid_delivery_disposition",
                                f"deliver_fn returned invalid disposition {ldisp!r} for seq={lseq} work_id={lrcpt.get('work_id')!r}; expected one of {sorted(ACK_DISPOSITIONS)}",
                            )
                        self.store.record_local_delivery(self.owner, self.supervisor_id, lseq, ldisp)
                        delivered_count += 1
                else:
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
                # Verify generation & sequence readiness with compiled Lean BEFORE calling deliver_fn!
                pre_dec = self.store.check_ack_with_kernel(
                    owner=self.owner,
                    supervisor_id=self.supervisor_id,
                    seq=next_seq,
                    ack_gen=current_gen,
                    active_supervisor_gen=current_gen,
                    disposition="accepted",
                )
                if not pre_dec["acked"]:
                    errors.append(pre_dec["error_code"] or "stale_supervisor_generation")
                    break
                disp = str(self.deliver_fn(dict(rcpt)) or "").strip()
                if not disp:
                    break
                if disp not in ACK_DISPOSITIONS:
                    raise CodecError(
                        "invalid_delivery_disposition",
                        f"deliver_fn returned invalid disposition {disp!r} for seq={next_seq} work_id={rcpt.get('work_id')!r}; expected one of {sorted(ACK_DISPOSITIONS)}",
                    )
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

            if ack_res.get("queued") and not ack_res.get("acked"):
                queued_acks.append(next_seq)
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

        return self._summary(len(validated), delivered_count, acked_seqs, errors, current_gen, queued_acks=queued_acks)

    def _summary(
        self,
        fetched: int,
        delivered: int,
        acked: list[int],
        errors: list[str],
        generation: int,
        *,
        queued_acks: list[int] | None = None,
    ) -> dict:
        out = {
            "fetched": fetched,
            "delivered": delivered,
            "acked": acked,
            "errors": errors,
            "last_acked_seq": self.store.last_acked_seq(self.owner, self.supervisor_id),
            "generation": generation,
        }
        if queued_acks:
            out["queued_acks"] = list(queued_acks)
        return out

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


class WaitGovernanceStore:
    """Durable, flock-protected governance store for `workspec.wait.v1` notices, open questions,
    and the principal durable inbox (never falling back to `cos`).

    - Stores open questions FIRST before notifying; marks `dedup_key` sent ONLY after confirmed delivery.
    - `open_auto`: never creates an open question.
    - `open_promoted`: stores the complete promotion packet durably until settled/cancelled/closed.
    - `owner` / `principal_inbox` recipients write to `inbox_path` (separate test inbox on staging).
    - `close_waits_for_work(work_id)`: closes all waits & inbox items when the final receipt arrives.
    """

    def __init__(self, path: str | Path, *, inbox_path: str | Path | None = None):
        self.path = Path(path)
        self._lock_path = self.path.parent / f"{self.path.name}.lock"
        self.inbox_path = Path(inbox_path) if inbox_path else (self.path.parent / "principal-wait-inbox.json")

    def _with_lock(self, fn):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(self._lock_path), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            data = self._read_unlocked()
            res, mutated = fn(data)
            if mutated:
                self._write_unlocked(data)
            return res
        finally:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            finally:
                os.close(fd)

    def _read_unlocked(self) -> dict:
        if not self.path.exists():
            return {
                "sent_dedup_keys": [],
                "closed_work_ids": [],
                "reported_errors": {},
                "waits": {},
            }
        raw = self.path.read_text(encoding="utf-8")
        obj = json.loads(raw)
        if not isinstance(obj, dict):
            raise CodecError("corrupt_wait_store", "wait governance store must be a JSON object")
        obj.setdefault("sent_dedup_keys", [])
        obj.setdefault("closed_work_ids", [])
        obj.setdefault("reported_errors", {})
        obj.setdefault("waits", {})
        return obj

    def _write_unlocked(self, data: dict) -> None:
        tmp = self.path.parent / f".{self.path.name}.{os.getpid()}.tmp"
        tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(str(tmp), str(self.path))

    def _sync_principal_inbox_unlocked(self, data: dict) -> None:
        items = [
            {
                "wait_id": r["wait_id"],
                "work_id": r["work_id"],
                "cause": r["cause"],
                "epoch": r["epoch"],
                "recipient": r["recipient"],
                "wake_at": r["wake_at"],
                "question": r["open_question"]["question"],
                "options": list(r["open_question"]["options"]),
                "evidence": dict(r["open_question"]["evidence"]),
                "recommendation": r["open_question"]["recommendation"],
            }
            for r in data["waits"].values()
            if isinstance(r, dict)
            and r.get("status") == "open_promoted"
            and r.get("recipient") in ("owner", "principal_inbox")
            and isinstance(r.get("open_question"), dict)
        ]
        items.sort(key=lambda x: (str(x["work_id"]), str(x["wait_id"])))
        self.inbox_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.inbox_path.parent / f".{self.inbox_path.name}.{os.getpid()}.tmp"
        tmp.write_text(json.dumps({"items": items}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(str(tmp), str(self.inbox_path))

    def principal_inbox_items(self) -> list[dict]:
        if not self.inbox_path.exists():
            return []
        try:
            obj = json.loads(self.inbox_path.read_text(encoding="utf-8"))
            return list(obj.get("items") or []) if isinstance(obj, dict) else []
        except Exception:
            return []

    def has_sent_dedup_key(self, dedup_key: str) -> bool:
        return bool(self._with_lock(lambda d: (dedup_key in d["sent_dedup_keys"], False)))

    def mark_dedup_sent(self, dedup_key: str) -> None:
        def _op(d: dict):
            if dedup_key not in d["sent_dedup_keys"]:
                d["sent_dedup_keys"].append(dedup_key)
                return True, True
            return False, False
        self._with_lock(_op)

    def is_work_closed(self, work_id: str) -> bool:
        return bool(self._with_lock(lambda d: (str(work_id) in d["closed_work_ids"], False)))

    def close_waits_for_work(self, work_id: str, *, reason: str = "terminal_receipt") -> int:
        """Close all waits for `work_id` when its final receipt arrives and remove them from the principal inbox."""
        wid_s = str(work_id or "").strip()
        if not wid_s:
            return 0

        def _op(d: dict):
            closed = 0
            mutated = False
            if wid_s not in d["closed_work_ids"]:
                d["closed_work_ids"].append(wid_s)
                mutated = True
            for rec in d["waits"].values():
                if isinstance(rec, dict) and rec.get("work_id") == wid_s and rec.get("status") not in ("settled", "cancelled", "closed"):
                    rec["status"] = "closed"
                    rec["closed_reason"] = str(reason)
                    rec["open_question"] = None
                    closed += 1
                    mutated = True
            if mutated:
                self._sync_principal_inbox_unlocked(d)
            return closed, mutated

        return int(self._with_lock(_op))

    def is_deferred_until(self, wait_id: str, now_s: int) -> bool:
        def _op(d: dict):
            rec = d["waits"].get(wait_id)
            if not isinstance(rec, dict):
                return False, False
            du = int(rec.get("deferred_until") or 0)
            return (du > 0 and int(now_s) < du), False
        return bool(self._with_lock(_op))

    def record_error_once(self, err_key: str, detail: str) -> bool:
        """Record an error key once; returns True iff this is the first time `err_key` was seen."""
        def _op(d: dict):
            if err_key in d["reported_errors"]:
                return False, False
            d["reported_errors"][err_key] = str(detail)
            return True, True
        return bool(self._with_lock(_op))

    def reported_errors(self) -> dict:
        return dict(self._with_lock(lambda d: (dict(d["reported_errors"]), False)))

    def record_wait_observation(
        self,
        wait_event: dict,
        *,
        recipient: str,
        next_status: str,
        promotion_packet: dict | None = None,
        mark_dedup_sent: bool = False,
    ) -> dict:
        """Persist wait observation (and sync principal inbox for owner/principal_inbox) atomically.

        Stores `open_question` ONLY when `next_status == "open_promoted"` (never on `open_auto`).
        Never overwrites an already-settled, cancelled, or closed wait record.
        """
        wid = str(wait_event["wait_id"])
        dk = str(wait_event["dedup_key"])

        def _op(d: dict):
            mutated = False
            if mark_dedup_sent and dk not in d["sent_dedup_keys"]:
                d["sent_dedup_keys"].append(dk)
                mutated = True
            existing = d["waits"].get(wid)
            if isinstance(existing, dict) and existing.get("status") in ("settled", "cancelled", "closed"):
                return dict(existing), mutated
            rec = {
                "wait_id": wid,
                "work_id": str(wait_event["work_id"]),
                "cause": str(wait_event["cause"]),
                "occurrence": int(wait_event["occurrence"]),
                "epoch": int(wait_event["epoch"]),
                "status": str(next_status),
                "recipient": str(recipient),
                "wake_at": int(wait_event["wake_at"]),
                "candidate_expires_at": int(wait_event["candidate_expires_at"]),
                "candidate_sha": str(wait_event["candidate_sha"]),
                "target_branch": str(wait_event["target_branch"]),
                "resumptions_used": int(wait_event["resumptions_used"]),
                "max_resumptions": int(wait_event["max_resumptions"]),
                "evidence": dict(wait_event.get("evidence") or {}),
                "open_question": dict(promotion_packet) if (next_status == "open_promoted" and isinstance(promotion_packet, dict)) else None,
                "answers": list(existing.get("answers") or []) if isinstance(existing, dict) else [],
                "deferred_until": int(existing.get("deferred_until") or 0) if isinstance(existing, dict) else 0,
            }
            d["waits"][wid] = rec
            self._sync_principal_inbox_unlocked(d)
            return dict(rec), True

        return self._with_lock(_op)

    def get_wait(self, wait_id: str) -> dict | None:
        return self._with_lock(lambda d: (dict(d["waits"][wait_id]) if wait_id in d["waits"] else None, False))

    def open_questions(self) -> list[dict]:
        def _op(d: dict):
            out = [
                dict(r)
                for r in d["waits"].values()
                if isinstance(r, dict) and r.get("status") == "open_promoted" and isinstance(r.get("open_question"), dict)
            ]
            out.sort(key=lambda r: (str(r.get("work_id") or ""), str(r.get("wait_id") or "")))
            return out, False

        return self._with_lock(_op)

    def record_answer(
        self,
        wait_id: str,
        *,
        answer_id: str,
        disposition: str,
        carrier: str,
        next_status: str,
        next_epoch: int,
        settled: bool,
        payload: dict | None = None,
    ) -> dict:
        def _op(d: dict):
            rec = d["waits"].get(wait_id)
            if not isinstance(rec, dict):
                raise CodecError("wait_not_found", f"unknown wait_id: {wait_id}")
            rec["status"] = str(next_status)
            rec["epoch"] = int(next_epoch)
            rec.setdefault("answers", []).append({
                "answer_id": str(answer_id),
                "disposition": str(disposition),
                "carrier": str(carrier),
                "settled": bool(settled),
                "payload": dict(payload or {}),
            })
            if disposition == "dated_not_now" and isinstance(payload, dict) and payload.get("wake_at"):
                rec["deferred_until"] = int(payload["wake_at"])
                rec["open_question"] = None
            if settled:
                rec["settled_answer_id"] = str(answer_id)
                rec["settled_disposition"] = str(disposition)
                rec["open_question"] = None
            self._sync_principal_inbox_unlocked(d)
            return dict(rec), True

        return self._with_lock(_op)
