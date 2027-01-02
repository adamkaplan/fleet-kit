"""Crash-safe, bounded per-identity durable submission storage.

The original aggregate JSON file is a migration input only.  Once the v2
manifest commits, every exact domain key is stored in one bounded file and is
looked up without reading the rest of the store.  Admission policy remains in
the compiled Lean kernel.
"""
from __future__ import annotations

import contextlib
import errno
import fcntl
import hashlib
import json
import os
import stat
import tempfile
import threading
import time
from pathlib import Path

from fleetkit.core.safe_io import SafeIOError, read_bytes
from fleetkit.exec_client.codec import CodecError, parse_strict_json
from fleetkit.exec_client.kernel import decide_admission_step


_PROCESS_LOCKS_GUARD = threading.Lock()
_PROCESS_LOCKS: dict[str, threading.Lock] = {}


@contextlib.contextmanager
def _store_lock(path: Path):
    lock_path = path.parent / f"{path.name}.lock"
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    key = str(lock_path.absolute())
    with _PROCESS_LOCKS_GUARD:
        lock = _PROCESS_LOCKS.setdefault(key, threading.Lock())
    with lock:
        flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        try:
            fd = os.open(str(lock_path), flags, 0o600)
        except OSError:
            raise CodecError("unsafe_submission_store_lock", "submission store lock is not a safe regular file") from None
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise CodecError("unsafe_submission_store_lock", "submission store lock is not a regular file")
            os.fchmod(fd, 0o600)
            fcntl.flock(fd, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


class SubmissionStore:
    """Exact submission identities in one bounded file per domain key."""

    _MANIFEST_SCHEMA = "submission-store.v2"
    _ENTRY_SCHEMA = "submission-entry.v1"
    _MAX_ENTRY_BYTES = 4 * 1024 * 1024
    _MAX_MANIFEST_BYTES = 64 * 1024
    _MAX_LEGACY_BYTES = 16 * 1024 * 1024
    _MAX_ARCHIVE_LEGACY_BYTES = 16 * 1024 * 1024
    _MAX_DOMAIN_KEY_BYTES = 16 * 1024
    _MAX_SCAN_FILES = 8192
    _MAX_SCAN_BYTES = 8 * 1024 * 1024
    _MAX_SCAN_SECONDS = 1.0
    _ENTRY_FIELDS = frozenset({
        "state", "spec_sha256", "work_id", "error_code", "owner", "supervisor_id",
        "environment", "worker", "idempotency_key", "caller_fingerprint", "deadline_epoch_s",
        "settled_at_epoch_s", "settlement_ack", "settlement_kind", "tombstone",
        "valid_json_padding",
    })

    def __init__(self, path: str | Path, binary: str | None = None, expected_sha256: str | None = None):
        self.path = Path(path)
        self.binary = binary
        self.expected_sha256 = expected_sha256
        self.entries_dir = self.path.with_name(self.path.stem + "-entries")

    @property
    def archive_path(self) -> Path:
        return self.path.with_name(self.path.stem + "-settlement-archive" + self.path.suffix)

    @property
    def _legacy_path(self) -> Path:
        return self.path.with_name(self.path.name + ".legacy-migration")

    @property
    def _legacy_archive_path(self) -> Path:
        return self.archive_path.with_name(self.archive_path.name + ".legacy-migration")

    @staticmethod
    def _safe_parent(path: Path) -> None:
        try:
            info = os.lstat(path.parent)
        except FileNotFoundError:
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            info = os.lstat(path.parent)
        except OSError:
            raise CodecError("unreadable_submission_store", "submission store parent cannot be inspected") from None
        if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
            raise CodecError("unsafe_submission_store", "submission store parent is not a real directory")

    def _ensure_entries_dir(self) -> None:
        self._safe_parent(self.path)
        try:
            info = os.lstat(self.entries_dir)
        except FileNotFoundError:
            try:
                os.mkdir(self.entries_dir, 0o700)
                info = os.lstat(self.entries_dir)
            except FileExistsError:
                info = os.lstat(self.entries_dir)
            except OSError as err:
                self._raise_io(err, "entries directory cannot be created")
        except OSError as err:
            self._raise_io(err, "entries directory cannot be inspected")
        if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
            raise CodecError("unsafe_submission_store", "submission entries path is not a real directory")
        try:
            os.chmod(self.entries_dir, 0o700)
        except OSError:
            pass

    @staticmethod
    def _raise_io(err: OSError, detail: str) -> None:
        code = "submission_store_io_full" if err.errno in (errno.ENOSPC, errno.EDQUOT) else "submission_store_io_error"
        raise CodecError(code, detail) from None

    def _atomic_json(self, path: Path, doc: dict, limit: int) -> None:
        self._safe_parent(path)
        try:
            encoded = json.dumps(doc, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8")
        except (TypeError, ValueError, UnicodeError):
            raise CodecError("corrupt_submission_store", "submission record cannot be encoded") from None
        if len(encoded) > limit:
            raise CodecError("store_capacity_exceeded", "bounded submission record exceeds its exact byte limit")
        fd = -1
        temp = ""
        try:
            fd, temp = tempfile.mkstemp(prefix=".exec-submission-", dir=str(path.parent))
            with os.fdopen(fd, "wb") as handle:
                fd = -1
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temp, 0o600)
            if path.exists() and (path.is_symlink() or not path.is_file()):
                raise CodecError("unsafe_submission_store", "submission destination is not a regular file")
            os.replace(temp, path)
            temp = ""
            self._fsync_dir(path.parent)
        except CodecError:
            raise
        except OSError as err:
            self._raise_io(err, "submission record cannot be committed")
        finally:
            if fd >= 0:
                os.close(fd)
            if temp:
                try:
                    os.unlink(temp)
                except OSError:
                    pass

    @staticmethod
    def _fsync_dir(path: Path) -> None:
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(str(path), flags)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)

    def _read_regular(self, path: Path, limit: int, *, missing: bool) -> bytes | None:
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            return None if missing else self._missing(path)
        except OSError:
            raise CodecError("unreadable_submission_store", "submission file cannot be inspected") from None
        if not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode):
            raise CodecError("unsafe_submission_store", "submission path is not a bounded regular file")
        try:
            return read_bytes(path, limit)
        except SafeIOError:
            raise CodecError("unsafe_submission_store", "submission file is not bounded and regular") from None
        except OSError:
            raise CodecError("unreadable_submission_store", "submission file cannot be read") from None

    @staticmethod
    def _missing(path: Path):
        raise CodecError("missing_submission_entry", f"exact submission file is missing: {path.name}")

    @staticmethod
    def _parse(raw: bytes, code: str) -> object:
        depth = 0
        quoted = False
        escaped = False
        for byte in raw:
            if quoted:
                if escaped:
                    escaped = False
                elif byte == 92:
                    escaped = True
                elif byte == 34:
                    quoted = False
                continue
            if byte == 34:
                quoted = True
            elif byte in (91, 123):
                depth += 1
                if depth > 32:
                    raise CodecError(code, "submission storage JSON is nested too deeply")
            elif byte in (93, 125):
                depth -= 1
                if depth < 0:
                    raise CodecError(code, "submission storage JSON is corrupt")
        try:
            return parse_strict_json(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, CodecError, RecursionError):
            raise CodecError(code, "submission storage JSON is corrupt") from None

    def _validate_entry(self, entry: object) -> dict:
        if not isinstance(entry, dict) or set(entry) - self._ENTRY_FIELDS:
            raise CodecError("corrupt_submission_entry", "corrupt submission entry")
        if not isinstance(entry.get("state"), str) or not entry.get("state"):
            raise CodecError("corrupt_submission_entry", "invalid submission state")
        if not isinstance(entry.get("spec_sha256", ""), str) or not isinstance(entry.get("work_id", ""), str):
            raise CodecError("corrupt_submission_entry", "corrupt submission identity")
        return entry

    def _validate_aggregate(self, raw: bytes | None, *, archive: bool = False) -> dict[str, dict]:
        if raw is None:
            return {}
        doc = self._parse(raw, "corrupt_submission_settlement_archive" if archive else "corrupt_submission_store")
        if not isinstance(doc, dict) or set(doc) != {"entries"} or not isinstance(doc["entries"], dict):
            raise CodecError("corrupt_submission_settlement_archive" if archive else "corrupt_submission_store", "legacy submission store is corrupt")
        entries = doc["entries"]
        for key, value in entries.items():
            if not isinstance(key, str) or not key:
                raise CodecError("corrupt_submission_store", "corrupt legacy submission identity")
            self._validate_entry(value)
            if len(key.encode("utf-8")) > self._MAX_DOMAIN_KEY_BYTES:
                raise CodecError("corrupt_submission_store", "legacy submission identity is too large")
            if archive and (value.get("state") != "rejected" or not str(value.get("settlement_ack") or "").strip()):
                raise CodecError("corrupt_submission_settlement_archive", "legacy settlement archive lacks exact settlement proof")
        return dict(entries)

    def _key_bytes(self, domain_key: str) -> bytes:
        if not isinstance(domain_key, str) or not domain_key:
            raise CodecError("invalid_submission_domain_key", "submission domain key is invalid")
        encoded = domain_key.encode("utf-8")
        if len(encoded) > self._MAX_DOMAIN_KEY_BYTES:
            raise CodecError("invalid_submission_domain_key", "submission domain key exceeds its byte bound")
        return encoded

    def _entry_name(self, domain_key: str) -> str:
        return hashlib.sha256(self._key_bytes(domain_key)).hexdigest() + ".json"

    def _entry_path(self, domain_key: str) -> Path:
        name = self._entry_name(domain_key)
        return self.entries_dir / name[:2] / name

    def _ensure_shard(self, domain_key: str) -> None:
        path = self._entry_path(domain_key).parent
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            try:
                os.mkdir(path, 0o700)
                info = os.lstat(path)
            except FileExistsError:
                info = os.lstat(path)
            except OSError as err:
                self._raise_io(err, "submission entry shard cannot be created")
        except OSError as err:
            self._raise_io(err, "submission entry shard cannot be inspected")
        if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
            raise CodecError("unsafe_submission_store", "submission entry shard is not a real directory")
        try:
            os.chmod(path, 0o700)
        except OSError:
            pass

    def _read_manifest(self) -> dict | None:
        # A v1 aggregate may be much larger than the v2 manifest. Read only the
        # legacy bounded maximum until migration has committed the manifest.
        raw = self._read_regular(self.path, self._MAX_LEGACY_BYTES, missing=True)
        if raw is None:
            return None
        doc = self._parse(raw, "corrupt_submission_store_manifest")
        if isinstance(doc, dict) and set(doc) == {"entries"}:
            return None
        if len(raw) > self._MAX_MANIFEST_BYTES:
            raise CodecError("corrupt_submission_store_manifest", "submission store manifest exceeds its byte bound")
        expected = {"schema", "generation", "entries_dir", "legacy_files"}
        if not isinstance(doc, dict) or set(doc) != expected or doc.get("schema") != self._MANIFEST_SCHEMA:
            raise CodecError("corrupt_submission_store_manifest", "submission store manifest is corrupt")
        if doc.get("generation") != 1 or doc.get("entries_dir") != self.entries_dir.name or not isinstance(doc.get("legacy_files"), list):
            raise CodecError("corrupt_submission_store_manifest", "submission store generation is unsupported")
        for item in doc["legacy_files"]:
            if not isinstance(item, dict) or set(item) != {"path", "size", "sha256"}:
                raise CodecError("corrupt_submission_store_manifest", "legacy manifest fact is corrupt")
            if Path(str(item["path"])).name != str(item["path"]) or not isinstance(item.get("sha256"), str):
                raise CodecError("corrupt_submission_store_manifest", "legacy manifest path is unsafe")
        return doc

    def _migration_after_entry_files(self) -> None:
        """Fault-injection seam: after all exact v2 files exist, before source rename."""

    def _migration_after_legacy_rename(self) -> None:
        """Fault-injection seam: after legacy sources move, before manifest commit."""

    def _migration_after_manifest(self) -> None:
        """Fault-injection seam: after the authoritative manifest commits."""

    def _ensure_manifest(self) -> dict:
        manifest = self._read_manifest()
        if manifest is not None:
            self._ensure_entries_dir()
            return manifest
        self._ensure_entries_dir()

        aggregate_sources = [(self.path, self._legacy_path), (self.archive_path, self._legacy_archive_path)]
        chosen: list[tuple[Path, bytes, bool]] = []
        for original, renamed in aggregate_sources:
            raw_original = self._read_regular(original, self._MAX_LEGACY_BYTES, missing=True)
            raw_renamed = self._read_regular(renamed, self._MAX_LEGACY_BYTES, missing=True)
            if raw_original is not None and raw_renamed is not None:
                raise CodecError("submission_store_migration_conflict", "legacy aggregate has two migration sources")
            raw = raw_original if raw_original is not None else raw_renamed
            if raw is not None:
                chosen.append((original if raw_original is not None else renamed, raw, original == self.archive_path))

        merged: dict[str, dict] = {}
        for source, raw, is_archive in chosen:
            del source
            for key, entry in self._validate_aggregate(raw, archive=is_archive).items():
                old = merged.get(key)
                if old is not None and old != entry:
                    raise CodecError("submission_store_migration_conflict", "one legacy identity has conflicting exact records")
                merged[key] = dict(entry)

        for domain_key, entry in merged.items():
            self._write_entry(domain_key, entry, migration=True)
        self._fsync_dir(self.entries_dir)
        self._migration_after_entry_files()

        legacy_facts = []
        for source, raw, is_archive in chosen:
            original = self.archive_path if is_archive else self.path
            renamed = self._legacy_archive_path if is_archive else self._legacy_path
            if source == original:
                try:
                    os.replace(original, renamed)
                    self._fsync_dir(self.path.parent)
                except FileExistsError:
                    raise CodecError("submission_store_migration_conflict", "legacy migration destination already exists") from None
                except OSError as err:
                    self._raise_io(err, "legacy aggregate cannot be renamed during migration")
            legacy_facts.append({"path": renamed.name, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})

        self._migration_after_legacy_rename()
        new_manifest = {
            "schema": self._MANIFEST_SCHEMA,
            "generation": 1,
            "entries_dir": self.entries_dir.name,
            "legacy_files": legacy_facts,
        }
        self._atomic_json(self.path, new_manifest, self._MAX_MANIFEST_BYTES)
        self._migration_after_manifest()
        return new_manifest

    def _read_entry_unlocked(self, domain_key: str) -> dict | None:
        path = self._entry_path(domain_key)
        raw = self._read_regular(path, self._MAX_ENTRY_BYTES, missing=True)
        if raw is None:
            return None
        doc = self._parse(raw, "corrupt_submission_entry")
        if not isinstance(doc, dict) or set(doc) != {"schema", "domain_key", "entry"} or doc.get("schema") != self._ENTRY_SCHEMA:
            raise CodecError("corrupt_submission_entry", "submission entry envelope is corrupt")
        if doc.get("domain_key") != domain_key:
            raise CodecError("submission_entry_identity_mismatch", "submission entry does not bind its exact domain key")
        return self._validate_entry(doc["entry"])

    def get_unlocked(self, domain_key: str) -> dict | None:
        self._ensure_manifest()
        return self._read_entry_unlocked(str(domain_key))

    def get(self, domain_key: str) -> dict | None:
        with _store_lock(self.path):
            return self.get_unlocked(domain_key)

    def _write_entry(self, domain_key: str, entry: dict, *, migration: bool = False) -> None:
        self._ensure_entries_dir()
        self._ensure_shard(domain_key)
        checked = self._validate_entry(dict(entry))
        existing = self._read_entry_unlocked(domain_key)
        if existing is not None:
            if existing == checked:
                return
            if migration:
                raise CodecError("submission_store_migration_conflict", "per-entry migration conflicts with exact persisted state")
        envelope = {"schema": self._ENTRY_SCHEMA, "domain_key": domain_key, "entry": checked}
        self._atomic_json(self._entry_path(domain_key), envelope, self._MAX_ENTRY_BYTES)

    def _save(self, doc: dict, *, protect_key: str | None = None) -> None:
        del protect_key
        if not isinstance(doc, dict) or set(doc) != {"entries"} or not isinstance(doc["entries"], dict):
            raise CodecError("unknown_field", "corrupt submission store")
        with _store_lock(self.path):
            self._ensure_manifest()
            for domain_key, entry in doc["entries"].items():
                self._write_entry(str(domain_key), self._validate_entry(entry))

    def _step_unlocked(self, doc: dict, domain_key: str, spec_sha256: str, event: str, **event_fields) -> dict:
        cur = doc["entries"].get(domain_key) or {"state": "not_submitted", "spec_sha256": spec_sha256, "work_id": ""}
        params = {
            "state": cur["state"], "stored_spec_sha256": cur["spec_sha256"],
            "stored_work_id": cur["work_id"], "event": event, **event_fields,
        }
        decision = decide_admission_step(params, binary=self.binary, expected_sha256=self.expected_sha256)
        updated = dict(cur)
        updated["state"] = decision["next_state"]
        updated["spec_sha256"] = cur["spec_sha256"]
        updated["work_id"] = decision["work_id"] or cur["work_id"]
        if decision["next_state"] in ("rejected", "indeterminate") and decision.get("error_code"):
            updated["error_code"] = str(decision["error_code"])
        elif decision["next_state"] == "admitted":
            updated.pop("error_code", None)
        doc["entries"][domain_key] = updated
        return decision

    @staticmethod
    def _attach_refusal_meta(entry: dict, meta: dict | None) -> None:
        if not isinstance(meta, dict):
            return
        for key in ("owner", "supervisor_id", "environment", "worker", "idempotency_key", "caller_fingerprint"):
            value = str(meta.get(key) or "").strip()
            if value and not entry.get(key):
                entry[key] = value
        deadline = meta.get("deadline_epoch_s")
        if isinstance(deadline, int) and not isinstance(deadline, bool) and deadline > 0 and not entry.get("deadline_epoch_s"):
            entry["deadline_epoch_s"] = deadline

    @staticmethod
    def _existing_rejection_reply(cur: dict, incoming_spec_sha256: str, refusal_meta: dict | None) -> dict:
        incoming_fp = str((refusal_meta or {}).get("caller_fingerprint") or "").strip()
        stored_fp = str(cur.get("caller_fingerprint") or "").strip()
        stored_sha = str(cur.get("spec_sha256") or "").strip()
        mismatch = (stored_fp and incoming_fp and stored_fp != incoming_fp) or (not stored_fp and stored_sha and incoming_spec_sha256 and stored_sha != incoming_spec_sha256)
        return {
            "next_state": "rejected", "action": "reject",
            "error_code": "spec_digest_mismatch" if mismatch else str(cur.get("error_code") or "commissioning_refused"),
            "work_id": "", "allow_new_execution": False, "preserved_existing": True,
        }

    def step(self, domain_key: str, spec_sha256: str, event: str, *, exact_identity: dict | None = None, allow_legacy_upgrade: bool = False, **event_fields) -> dict:
        domain_key = str(domain_key)
        with _store_lock(self.path):
            self._ensure_manifest()
            current = self._read_entry_unlocked(domain_key)
            if current is not None and current.get("state") == "rejected" and current.get("tombstone") is True:
                return self._existing_rejection_reply(current, spec_sha256, None)
            if exact_identity is not None:
                if not isinstance(exact_identity, dict) or current is None:
                    raise CodecError("incomplete_admission_binding" if isinstance(exact_identity, dict) else "incomplete_admission_binding", "exact submission entry is missing")
                expected = {
                    "spec_sha256": str(spec_sha256), "idempotency_key": str(exact_identity.get("idempotency_key") or "").strip(),
                    "owner": str(exact_identity.get("owner") or "").strip(), "worker": str(exact_identity.get("worker") or "").strip(),
                    "supervisor_id": str(exact_identity.get("supervisor_id") or "").strip(), "environment": str(exact_identity.get("environment") or "").strip(),
                }
                if any(not value for value in expected.values()):
                    raise CodecError("incomplete_admission_binding", "exact admission identity is incomplete")
                for field, wanted in expected.items():
                    stored = str(current.get(field) or "").strip()
                    if stored and stored != wanted:
                        raise CodecError(field + "_mismatch", "stored admission identity is foreign")
                    if not stored and (not allow_legacy_upgrade or current.get("state") != "transport_queued"):
                        raise CodecError("incomplete_admission_binding", "stored admission identity is incomplete")
                if allow_legacy_upgrade:
                    current = dict(current)
                    for field, wanted in expected.items():
                        if not current.get(field) and field != "spec_sha256":
                            current[field] = wanted
            doc = {"entries": {domain_key: current} if current is not None else {}}
            before = json.dumps(current, sort_keys=True, separators=(",", ":"))
            decision = self._step_unlocked(doc, domain_key, spec_sha256, event, **event_fields)
            updated = doc["entries"][domain_key]
            if before != json.dumps(updated, sort_keys=True, separators=(",", ":")):
                self._write_entry(domain_key, updated)
            return decision

    def try_begin_submit(self, domain_key: str, spec_sha256: str, *, submission_meta: dict | None = None) -> dict:
        domain_key = str(domain_key)
        with _store_lock(self.path):
            self._ensure_manifest()
            current = self._read_entry_unlocked(domain_key)
            if isinstance(current, dict) and current.get("state") == "rejected" and current.get("tombstone") is True:
                return self._existing_rejection_reply(current, spec_sha256, submission_meta)
            doc = {"entries": {domain_key: current} if current is not None else {}}
            decision = self._step_unlocked(doc, domain_key, spec_sha256, "submit_retry", incoming_spec_sha256=spec_sha256)
            if decision["action"] == "allow_initial_submit":
                self._step_unlocked(doc, domain_key, spec_sha256, "queue_enqueued")
                self._attach_refusal_meta(doc["entries"][domain_key], submission_meta)
            self._write_entry(domain_key, doc["entries"][domain_key])
            return decision

    def check_confirmed_work_id(self, domain_key: str, spec_sha256: str, idempotency_key: str, work_id: str, *, owner: str = "", worker: str = "", supervisor_id: str = "", environment: str = "") -> dict:
        wid, idem, sha = str(work_id or "").strip(), str(idempotency_key or "").strip(), str(spec_sha256 or "").strip()
        if not wid or not idem or len(sha) != 64 or not str(domain_key or "").endswith(":" + str(len(idem)) + ":" + idem):
            return {"ok": False, "created": False, "refusal": "incomplete_admission_binding"}
        with _store_lock(self.path):
            self._ensure_manifest()
            entry = self._read_entry_unlocked(str(domain_key))
            if not isinstance(entry, dict):
                return {"ok": False, "created": False, "refusal": "missing_submission_entry"}
            if str(entry.get("state") or "") != "admitted":
                return {"ok": False, "created": False, "refusal": "submission_not_admitted"}
            if str(entry.get("spec_sha256") or "") != sha:
                return {"ok": False, "created": False, "refusal": "spec_digest_mismatch"}
            stored_idem = str(entry.get("idempotency_key") or "").strip()
            if stored_idem and stored_idem != idem:
                return {"ok": False, "created": False, "refusal": "idempotency_key_mismatch"}
            stored_wid = str(entry.get("work_id") or "").strip()
            if stored_wid and stored_wid != wid:
                return {"ok": False, "created": False, "refusal": "work_id_conflict"}
            for field, wanted in (("owner", owner), ("worker", worker), ("supervisor_id", supervisor_id), ("environment", environment)):
                stored = str(entry.get(field) or "").strip()
                if wanted and stored and stored != str(wanted).strip():
                    return {"ok": False, "created": False, "refusal": field + "_mismatch"}
            needs = any(str(wanted or "").strip() and not str(entry.get(field) or "").strip() for field, wanted in (("owner", owner), ("worker", worker), ("supervisor_id", supervisor_id), ("environment", environment)))
            return {"ok": True, "created": not stored_wid or stored_idem != idem or needs, "refusal": ""}

    def bind_confirmed_work_id(self, domain_key: str, spec_sha256: str, idempotency_key: str, work_id: str, *, owner: str = "", worker: str = "", supervisor_id: str = "", environment: str = "") -> dict:
        preflight = self.check_confirmed_work_id(domain_key, spec_sha256, idempotency_key, work_id, owner=owner, worker=worker, supervisor_id=supervisor_id, environment=environment)
        if not preflight.get("ok"):
            return preflight
        domain_key, wid, idem = str(domain_key), str(work_id), str(idempotency_key)
        with _store_lock(self.path):
            self._ensure_manifest()
            entry = self._read_entry_unlocked(domain_key)
            if not isinstance(entry, dict) or entry.get("state") != "admitted":
                return {"ok": False, "created": False, "refusal": "missing_submission_entry" if entry is None else "submission_not_admitted"}
            if str(entry.get("spec_sha256") or "") != str(spec_sha256 or ""):
                return {"ok": False, "created": False, "refusal": "spec_digest_mismatch"}
            stored_idem = str(entry.get("idempotency_key") or "").strip()
            stored_wid = str(entry.get("work_id") or "").strip()
            if stored_idem and stored_idem != idem:
                return {"ok": False, "created": False, "refusal": "idempotency_key_mismatch"}
            if stored_wid and stored_wid != wid:
                return {"ok": False, "created": False, "refusal": "work_id_conflict"}
            updated = dict(entry)
            for field, wanted in (("owner", owner), ("worker", worker), ("supervisor_id", supervisor_id), ("environment", environment)):
                stored = str(entry.get(field) or "").strip()
                if wanted and stored and stored != str(wanted).strip():
                    return {"ok": False, "created": False, "refusal": field + "_mismatch"}
                if wanted:
                    updated[field] = str(wanted)
            updated["work_id"], updated["idempotency_key"] = wid, idem
            if updated != entry:
                self._write_entry(domain_key, updated)
            return {"ok": True, "created": not stored_wid, "refusal": ""}

    def mark_refusal_settled(self, domain_key: str, spec_sha256: str, idempotency_key: str, settlement_ack: str, *, error_code: str = "") -> bool:
        ack = str(settlement_ack or "").strip()
        if not ack:
            return False
        domain_key = str(domain_key)
        with _store_lock(self.path):
            self._ensure_manifest()
            entry = self._read_entry_unlocked(domain_key)
            if not isinstance(entry, dict) or entry.get("state") != "rejected":
                return False
            if str(entry.get("spec_sha256") or "") != str(spec_sha256 or ""):
                return False
            stored_idem = str(entry.get("idempotency_key") or "").strip()
            if stored_idem and stored_idem != str(idempotency_key or ""):
                return False
            if error_code and str(entry.get("error_code") or "") != str(error_code):
                return False
            if str(entry.get("settlement_ack") or "") == ack:
                return True
            updated = dict(entry)
            updated["idempotency_key"] = str(idempotency_key)
            updated["settlement_ack"] = ack
            updated["settled_at_epoch_s"] = int(time.time())
            self._write_entry(domain_key, updated)
            return True

    def record_local_pre_send_refusal(self, domain_key: str, spec_sha256: str, error_code: str, *, refusal_meta: dict | None = None) -> dict:
        domain_key = str(domain_key)
        with _store_lock(self.path):
            self._ensure_manifest()
            current = self._read_entry_unlocked(domain_key)
            if isinstance(current, dict) and current.get("state") != "not_submitted":
                if current.get("state") == "rejected":
                    return self._existing_rejection_reply(current, spec_sha256, refusal_meta)
                return dict(decide_admission_step({
                    "state": current["state"], "stored_spec_sha256": current["spec_sha256"],
                    "stored_work_id": current["work_id"], "event": "local_pre_send_rejected", "error_code": error_code,
                }, binary=self.binary, expected_sha256=self.expected_sha256), preserved_existing=True)
            doc = {"entries": {domain_key: current} if current is not None else {}}
            decision = self._step_unlocked(doc, domain_key, spec_sha256, "local_pre_send_rejected", error_code=error_code)
            self._attach_refusal_meta(doc["entries"][domain_key], refusal_meta)
            self._write_entry(domain_key, doc["entries"][domain_key])
            return decision

    def try_commission_and_begin_submit(self, domain_key: str, spec_sha256: str, commission_check_fn, *, refusal_meta: dict | None = None) -> dict:
        domain_key = str(domain_key)
        with _store_lock(self.path):
            self._ensure_manifest()
            current = self._read_entry_unlocked(domain_key)
            if isinstance(current, dict) and current.get("state") == "rejected":
                return self._existing_rejection_reply(current, spec_sha256, refusal_meta)
            doc = {"entries": {domain_key: current} if current is not None else {}}
            pre = self._step_unlocked(doc, domain_key, spec_sha256, "submit_retry", incoming_spec_sha256=spec_sha256)
            if pre["action"] != "allow_initial_submit":
                if current is None or current.get("state") == "not_submitted":
                    self._write_entry(domain_key, doc["entries"][domain_key])
                return pre
            commission = commission_check_fn()
            if not commission.get("eligible"):
                decision = self._step_unlocked(doc, domain_key, spec_sha256, "local_pre_send_rejected", error_code=str(commission.get("error_code") or "commissioning_refused"))
                self._attach_refusal_meta(doc["entries"][domain_key], refusal_meta)
                self._write_entry(domain_key, doc["entries"][domain_key])
                return decision
            self._step_unlocked(doc, domain_key, spec_sha256, "queue_enqueued")
            self._attach_refusal_meta(doc["entries"][domain_key], refusal_meta)
            self._write_entry(domain_key, doc["entries"][domain_key])
            return pre

    def list_authorized_refusal_page(self, *, owner: str, supervisor_id: str, environment: str = "", cursor: str = "", page_size: int = 256, _already_locked: bool = False) -> dict:
        own, sup = str(owner or "").strip(), str(supervisor_id or "").strip()
        env = str(environment or "").strip()
        if not own or not sup:
            return {"by_worker": {}, "next_cursor": "", "truncated": False}
        if not isinstance(page_size, int) or isinstance(page_size, bool) or not 1 <= page_size <= 1024:
            raise CodecError("invalid_submission_page", "submission page size is invalid")
        lock_context = contextlib.nullcontext() if _already_locked else _store_lock(self.path)
        with lock_context:
            self._ensure_manifest()
            start = str(cursor or "")
            cursor_parts = start.split("/") if start else []
            if start and not (
                len(cursor_parts) == 2
                and len(cursor_parts[0]) == 2
                and all(ch in "0123456789abcdef" for ch in cursor_parts[0])
                and len(cursor_parts[1]) == 69
                and cursor_parts[1].endswith(".json")
                and all(ch in "0123456789abcdef" for ch in cursor_parts[1][:-5])
            ):
                raise CodecError("invalid_submission_page", "submission page cursor is invalid")
            by_worker: dict[str, list[dict]] = {}
            names: list[tuple[str, Path]] = []
            examined = 0
            started = time.monotonic()
            complete = True
            scan_interrupted = False
            try:
                root_info = os.lstat(self.entries_dir)
                if not stat.S_ISDIR(root_info.st_mode) or stat.S_ISLNK(root_info.st_mode):
                    raise CodecError("unsafe_submission_store", "submission entries directory is unsafe")
                with os.scandir(self.entries_dir) as shards:
                    shard_names = []
                    for shard in shards:
                        if len(shard.name) == 2 and all(ch in "0123456789abcdef" for ch in shard.name):
                            shard_names.append(shard.name)
                        examined += 1
                        if examined >= self._MAX_SCAN_FILES or time.monotonic() - started >= self._MAX_SCAN_SECONDS:
                            complete = False
                            scan_interrupted = True
                            break
                for shard_name in sorted(shard_names):
                    shard_path = self.entries_dir / shard_name
                    info = os.lstat(shard_path)
                    if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
                        raise CodecError("unsafe_submission_store", "submission shard is unsafe")
                    with os.scandir(shard_path) as files:
                        for item in files:
                            examined += 1
                            token = shard_name + "/" + item.name
                            if token > start and len(item.name) == 69 and item.name.endswith(".json") and all(ch in "0123456789abcdef" for ch in item.name[:-5]):
                                names.append((token, Path(item.path)))
                            if examined >= self._MAX_SCAN_FILES or time.monotonic() - started >= self._MAX_SCAN_SECONDS:
                                complete = False
                                scan_interrupted = True
                                break
                    if not complete:
                        break
            except OSError:
                raise CodecError("unreadable_submission_store", "submission directory cannot be enumerated safely") from None
            if scan_interrupted:
                return {"by_worker": {}, "next_cursor": start, "truncated": True}
            names.sort(key=lambda row: row[0])
            selected = names[:page_size]
            next_cursor = start
            scanned_bytes = 0
            for token, path in selected:
                try:
                    info = os.lstat(path)
                except FileNotFoundError:
                    next_cursor = token
                    complete = False
                    continue
                except OSError:
                    raise CodecError("unreadable_submission_store", "submission entry cannot be inspected") from None
                if scanned_bytes + int(info.st_size) > self._MAX_SCAN_BYTES:
                    complete = False
                    break
                raw = self._read_regular(path, self._MAX_ENTRY_BYTES, missing=True)
                next_cursor = token
                scanned_bytes += len(raw) if raw is not None else 0
                if raw is None:
                    complete = False
                    continue
                try:
                    doc = self._parse(raw, "corrupt_submission_entry")
                    if not isinstance(doc, dict) or set(doc) != {"schema", "domain_key", "entry"} or doc.get("schema") != self._ENTRY_SCHEMA:
                        continue
                    entry = self._validate_entry(doc["entry"])
                    if not isinstance(doc.get("domain_key"), str) or self._entry_name(doc["domain_key"]) != path.name:
                        continue
                except CodecError:
                    continue
                if entry.get("state") != "rejected" or entry.get("owner") != own or entry.get("supervisor_id") != sup:
                    continue
                if env and entry.get("environment") != env:
                    continue
                worker = str(entry.get("worker") or "").strip()
                if not worker:
                    continue
                item = dict(entry)
                item["domain_key"] = str(doc["domain_key"])
                by_worker.setdefault(worker, []).append(item)
            has_more_names = len(names) > page_size or next_cursor != (selected[-1][0] if selected else start)
            return {"by_worker": by_worker, "next_cursor": next_cursor, "truncated": not complete or has_more_names}

    def list_authorized_refusals(self, *, owner: str, supervisor_id: str, environment: str = "") -> dict[str, list[dict]]:
        by_worker: dict[str, list[dict]] = {}
        cursor = ""
        with _store_lock(self.path):
            self._ensure_manifest()
            while True:
                page = self.list_authorized_refusal_page(
                    owner=owner, supervisor_id=supervisor_id, environment=environment,
                    cursor=cursor, page_size=256, _already_locked=True,
                )
                for worker, items in page["by_worker"].items():
                    by_worker.setdefault(worker, []).extend(items)
                next_cursor = str(page["next_cursor"] or "")
                if page["truncated"] and next_cursor == cursor:
                    raise CodecError("submission_store_scan_bound", "submission refusal enumeration exceeded its bounded page")
                if not page["truncated"]:
                    return by_worker
                cursor = next_cursor

    def get_authorized_refusal(self, *, owner: str, supervisor_id: str, worker: str = "", idempotency_key: str = "", environment: str = "") -> tuple[dict | None, str]:
        own, sup = str(owner or "").strip(), str(supervisor_id or "").strip()
        wrk, ikey = str(worker or "").strip(), str(idempotency_key or "").strip()
        if not own or not sup or (not wrk and not ikey):
            return None, ""
        matches = []
        cursor = ""
        with _store_lock(self.path):
            self._ensure_manifest()
            while True:
                page = self.list_authorized_refusal_page(
                    owner=own, supervisor_id=sup, environment=environment,
                    cursor=cursor, page_size=256, _already_locked=True,
                )
                for ent_worker, items in page["by_worker"].items():
                    if wrk and ent_worker != wrk:
                        continue
                    for item in items:
                        if not ikey or item.get("idempotency_key") == ikey:
                            matches.append(item)
                            if len(matches) > 1:
                                return None, "ambiguous_refusal_record"
                next_cursor = str(page["next_cursor"] or "")
                if page["truncated"] and next_cursor == cursor:
                    return None, "submission_store_scan_bound"
                if not page["truncated"]:
                    break
                cursor = next_cursor
        return (matches[0], "") if matches else (None, "")
