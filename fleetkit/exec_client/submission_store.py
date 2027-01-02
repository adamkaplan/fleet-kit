"""Crash-safe, bounded per-identity durable submission storage.

The original aggregate JSON file is a migration input only.  Once the v2
manifest commits, every exact domain key is stored in one bounded file and is
looked up without reading the rest of the store.  Admission policy remains in
the compiled Lean kernel.
"""
from __future__ import annotations

import bisect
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
import uuid
from pathlib import Path

from fleetkit.core.safe_io import SafeIOError, read_bytes
from fleetkit.exec_client.codec import CodecError, parse_strict_json
from fleetkit.exec_client.kernel import decide_admission_step


_PROCESS_LOCKS_GUARD = threading.Lock()
_PROCESS_LOCKS: dict[str, threading.Lock] = {}
_LEGACY_VALIDATIONS: dict[tuple[str, int, int, int, str], tuple[int, int]] = {}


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
            lock_info = os.fstat(fd)
            if not stat.S_ISREG(lock_info.st_mode) or lock_info.st_uid != os.geteuid() or lock_info.st_nlink != 1:
                raise CodecError("unsafe_submission_store_lock", "submission store lock is not an owned link-free regular file")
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
    _MAX_PAGE_FILES = 1024
    _MAX_PAGE_BYTES = 8 * 1024 * 1024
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

    @property
    def _migration_tx_path(self) -> Path:
        return self.path.with_name(self.path.name + ".migration-transaction")

    @staticmethod
    def _safe_parent(path: Path) -> None:
        try:
            info = os.lstat(path.parent)
        except FileNotFoundError:
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            info = os.lstat(path.parent)
        except OSError:
            raise CodecError("unreadable_submission_store", "submission store parent cannot be inspected") from None
        if (
            not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
            or info.st_uid != os.geteuid() or (info.st_mode & 0o077)
        ):
            raise CodecError("unsafe_submission_store", "submission store parent is not an owned private directory")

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
        if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode) or info.st_uid != os.geteuid():
            raise CodecError("unsafe_submission_store", "submission entries path is not an owned real directory")
        try:
            os.chmod(self.entries_dir, 0o700)
        except OSError:
            raise CodecError("unsafe_submission_store", "submission entries directory permissions cannot be enforced") from None
        self._safe_dir(self.entries_dir / "index")

    def _safe_dir(self, path: Path) -> None:
        missing = []
        current = path
        while current != self.path.parent and not current.exists():
            missing.append(current)
            current = current.parent
        for directory in reversed(missing):
            try:
                os.mkdir(directory, 0o700)
            except FileExistsError:
                pass
            except OSError as err:
                self._raise_io(err, "submission storage directory cannot be created")
        try:
            info = os.lstat(path)
            if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
                raise CodecError("unsafe_submission_store", "submission storage directory is not a real directory")
            os.chmod(path, 0o700)
        except CodecError:
            raise
        except OSError:
            raise CodecError("unsafe_submission_store", "submission storage directory cannot be secured") from None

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
            if path == self.path and doc.get("schema") == self._MANIFEST_SCHEMA:
                self._migration_after_manifest_temp()
            os.chmod(temp, 0o600)
            if path.exists() and (path.is_symlink() or not path.is_file()):
                raise CodecError("unsafe_submission_store", "submission destination is not a regular file")
            os.replace(temp, path)
            temp = ""
            if path == self.path and doc.get("schema") == self._MANIFEST_SCHEMA:
                self._migration_after_manifest_replace()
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
    def _private_regular(path: Path, *, allow_link: bool = False) -> os.stat_result:
        try:
            info = os.lstat(path)
        except OSError:
            raise CodecError("unreadable_submission_store", "submission storage file cannot be inspected") from None
        if (
            not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode)
            or info.st_uid != os.geteuid() or (info.st_mode & 0o077)
            or (not allow_link and info.st_nlink != 1)
        ):
            raise CodecError("unsafe_submission_store", "submission storage file is not owned, private, and link-free")
        return info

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
        for field in ("spec_sha256", "work_id", "owner", "supervisor_id", "environment", "worker", "idempotency_key", "caller_fingerprint"):
            value = entry.get(field, "")
            if not isinstance(value, str) or value != value.strip():
                raise CodecError("corrupt_submission_entry", "submission identity strings must be canonical")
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
        if not isinstance(domain_key, str) or not domain_key or domain_key != domain_key.strip():
            raise CodecError("invalid_submission_domain_key", "submission domain key has invalid or non-canonical whitespace")
        encoded = domain_key.encode("utf-8")
        if len(encoded) > self._MAX_DOMAIN_KEY_BYTES:
            raise CodecError("invalid_submission_domain_key", "submission domain key exceeds its byte bound")
        return encoded

    def _entry_name(self, domain_key: str) -> str:
        return hashlib.sha256(self._key_bytes(domain_key)).hexdigest() + ".json"

    def _entry_path(self, domain_key: str) -> Path:
        name = self._entry_name(domain_key)
        return self.entries_dir / name[:2] / name

    def _index_path(self, domain_key: str) -> Path:
        name = self._entry_name(domain_key)
        return self.entries_dir / "index" / name[:2] / (name[:-5] + ".idx")

    def _store_namespace(self) -> str:
        return str(self.path.resolve(strict=False))

    def _manifest_binding(self, manifest: dict) -> dict:
        return {
            "store_id": manifest["store_id"],
            "generation": manifest["generation"],
            "base_path": manifest["base_path"],
        }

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
        if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode) or info.st_uid != os.geteuid():
            raise CodecError("unsafe_submission_store", "submission entry shard is not an owned real directory")
        try:
            os.chmod(path, 0o700)
        except OSError:
            raise CodecError("unsafe_submission_store", "submission entry shard permissions cannot be enforced") from None

    def _read_manifest(self) -> dict | None:
        raw = self._read_regular(self.path, self._MAX_LEGACY_BYTES, missing=True)
        if raw is None:
            return None
        doc = self._parse(raw, "corrupt_submission_store_manifest")
        if isinstance(doc, dict) and set(doc) == {"entries"}:
            return None
        self._private_regular(self.path)
        if len(raw) > self._MAX_MANIFEST_BYTES:
            raise CodecError("corrupt_submission_store_manifest", "submission store manifest exceeds its byte bound")
        expected = {"schema", "store_id", "generation", "base_path", "entries_dir", "legacy_files"}
        if not isinstance(doc, dict) or set(doc) != expected or doc.get("schema") != self._MANIFEST_SCHEMA:
            raise CodecError("corrupt_submission_store_manifest", "submission store manifest is corrupt")
        store_id = doc.get("store_id")
        try:
            uuid.UUID(store_id) if isinstance(store_id, str) else (_ for _ in ()).throw(ValueError())
        except (ValueError, AttributeError):
            raise CodecError("corrupt_submission_store_manifest", "submission store ID is invalid") from None
        if (
            not isinstance(store_id, str) or len(store_id) != 36
            or doc.get("generation") != 1
            or doc.get("base_path") != self._store_namespace()
            or doc.get("entries_dir") != self.entries_dir.name
            or not isinstance(doc.get("legacy_files"), list)
        ):
            raise CodecError("corrupt_submission_store_manifest", "submission store generation or namespace is unsupported")
        for item in doc["legacy_files"]:
            if not isinstance(item, dict) or set(item) != {"path", "size", "sha256"}:
                raise CodecError("corrupt_submission_store_manifest", "legacy manifest fact is corrupt")
            name, sha, size = str(item.get("path") or ""), item.get("sha256"), item.get("size")
            if (
                not name or Path(name).name != name
                or name not in (self._legacy_path.name, self._legacy_archive_path.name)
                or not isinstance(sha, str) or len(sha) != 64
                or not isinstance(size, int) or isinstance(size, bool) or size < 0
            ):
                raise CodecError("corrupt_submission_store_manifest", "legacy manifest path is unsafe")
            artifact_path = self.path.parent / name
            self._private_regular(artifact_path)
            try:
                artifact_stat = os.lstat(artifact_path)
            except OSError:
                raise CodecError("corrupt_submission_store_manifest", "legacy migration artifact is missing") from None
            cache_key = (str(artifact_path), int(artifact_stat.st_dev), int(artifact_stat.st_ino), size, sha)
            with _PROCESS_LOCKS_GUARD:
                cached = _LEGACY_VALIDATIONS.get(cache_key)
            if cached != (int(artifact_stat.st_size), int(artifact_stat.st_mtime_ns)):
                artifact = self._read_regular(artifact_path, self._MAX_LEGACY_BYTES, missing=False)
                if len(artifact or b"") != size or hashlib.sha256(artifact or b"").hexdigest() != sha:
                    raise CodecError("corrupt_submission_store_manifest", "legacy migration artifact does not match its exact manifest fact")
                with _PROCESS_LOCKS_GUARD:
                    _LEGACY_VALIDATIONS[cache_key] = (size, int(artifact_stat.st_mtime_ns))
        return doc

    def _migration_after_entry_prepare(self, domain_key: str) -> None:
        """Fault-injection seam: after one exact prepared entry and index."""

    def _migration_after_entry_files(self) -> None:
        """Fault-injection seam: after all exact v2 files exist, before source copy."""

    def _migration_after_legacy_preserve(self, artifact: Path) -> None:
        """Fault-injection seam: after one immutable legacy source copy."""

    def _migration_after_manifest_temp(self) -> None:
        """Fault-injection seam: after manifest bytes and file fsync, before replace."""

    def _migration_after_manifest_replace(self) -> None:
        """Fault-injection seam: after canonical replace, before directory fsync."""

    def _migration_after_legacy_rename(self) -> None:
        """Fault-injection seam: after legacy sources move, before manifest commit."""

    def _migration_after_manifest(self) -> None:
        """Fault-injection seam: after the authoritative manifest commits."""

    @staticmethod
    def _compatible_rejected_records(live: dict, tombstone: dict) -> bool:
        if live.get("state") != "rejected" or tombstone.get("state") != "rejected":
            return False
        required = ("spec_sha256", "error_code", "settlement_ack")
        if any(str(live.get(field) or "") != str(tombstone.get(field) or "") for field in required):
            return False
        identity = ("idempotency_key", "owner", "worker", "supervisor_id", "environment", "caller_fingerprint")
        return all(not tombstone.get(field) or str(tombstone[field]) == str(live.get(field) or "") for field in identity)

    def _ensure_manifest(self) -> dict:
        manifest = self._read_manifest()
        if manifest is not None:
            self._ensure_entries_dir()
            return manifest
        self._ensure_entries_dir()

        sources = [(self.path, self._legacy_path, False), (self.archive_path, self._legacy_archive_path, True)]
        chosen: list[tuple[Path, Path, bytes, bool]] = []
        for original, artifact, is_archive in sources:
            raw_original = self._read_regular(original, self._MAX_LEGACY_BYTES, missing=True)
            raw_artifact = self._read_regular(artifact, self._MAX_LEGACY_BYTES, missing=True)
            if raw_original is not None and raw_artifact is not None and raw_original != raw_artifact:
                raise CodecError("submission_store_migration_conflict", "legacy source changed during an incomplete migration")
            raw = raw_original if raw_original is not None else raw_artifact
            if raw is not None:
                chosen.append((original, artifact, raw, is_archive))

        merged: dict[str, dict] = {}
        archive_entries: dict[str, dict] = {}
        for _original, _artifact, raw, is_archive in chosen:
            for key, entry in self._validate_aggregate(raw, archive=is_archive).items():
                if is_archive:
                    archive_entries[key] = dict(entry)
                    continue
                merged[key] = dict(entry)
        for key, tombstone in archive_entries.items():
            live = merged.get(key)
            if live is None:
                merged[key] = tombstone
            elif live != tombstone:
                if self._compatible_rejected_records(live, tombstone):
                    continue
                raise CodecError("submission_store_migration_conflict", "live and archived legacy identity conflict")

        tx_raw = self._read_regular(self._migration_tx_path, 4096, missing=True)
        if tx_raw is None:
            prepared_store_id = str(uuid.uuid4())
            source_facts = [{"path": original.name, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()} for original, _artifact, raw, _is_archive in chosen]
            self._atomic_json(self._migration_tx_path, {"store_id": prepared_store_id, "generation": 1, "base_path": self._store_namespace(), "sources": source_facts}, 4096)
        else:
            self._private_regular(self._migration_tx_path)
            tx = self._parse(tx_raw, "submission_store_migration_conflict")
            prepared_store_id = tx.get("store_id") if isinstance(tx, dict) else ""
            if not isinstance(prepared_store_id, str) or len(prepared_store_id) != 36:
                raise CodecError("submission_store_migration_conflict", "migration transaction is corrupt")
            expected_sources = [{"path": original.name, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()} for original, _artifact, raw, _is_archive in chosen]
            if tx.get("generation") != 1 or tx.get("base_path") != self._store_namespace() or tx.get("sources") != expected_sources:
                raise CodecError("submission_store_migration_conflict", "migration transaction no longer matches its exact legacy sources")
        prepared_manifest = {
            "schema": self._MANIFEST_SCHEMA,
            "store_id": prepared_store_id,
            "generation": 1,
            "base_path": self._store_namespace(),
            "entries_dir": self.entries_dir.name,
            "legacy_files": [],
        }
        for domain_key, entry in merged.items():
            self._write_entry(domain_key, entry, migration=True, manifest=prepared_manifest)
            self._migration_after_entry_prepare(domain_key)
        self._fsync_dir(self.entries_dir)
        self._migration_after_entry_files()

        legacy_facts = []
        for original, artifact, raw, _is_archive in chosen:
            if original.exists():
                try:
                    info = os.lstat(original)
                    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid():
                        raise CodecError("unsafe_submission_store", "legacy migration source is not an owned regular file")
                    os.chmod(original, 0o600)
                    fd, temp = tempfile.mkstemp(prefix=".legacy-migration-", dir=str(self.path.parent))
                    try:
                        with os.fdopen(fd, "wb") as handle:
                            handle.write(raw)
                            handle.flush()
                            os.fsync(handle.fileno())
                        os.chmod(temp, 0o600)
                        os.link(temp, artifact)
                        self._fsync_dir(self.path.parent)
                        self._migration_after_legacy_preserve(artifact)
                    finally:
                        try:
                            os.unlink(temp)
                        except FileNotFoundError:
                            pass
                except FileExistsError:
                    existing = self._read_regular(artifact, self._MAX_LEGACY_BYTES, missing=False)
                    if existing != raw:
                        raise CodecError("submission_store_migration_conflict", "legacy artifact differs from its source") from None
                except CodecError:
                    raise
                except OSError as err:
                    self._raise_io(err, "legacy aggregate cannot be preserved during migration")
            elif not artifact.exists():
                raise CodecError("missing_submission_entry", "legacy migration source disappeared before commit")
            legacy_facts.append({"path": artifact.name, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})

        self._migration_after_legacy_rename()
        prepared_manifest["legacy_files"] = legacy_facts
        self._atomic_json(self.path, prepared_manifest, self._MAX_MANIFEST_BYTES)
        self._migration_after_manifest()
        return prepared_manifest

    def _read_entry_unlocked(self, domain_key: str, *, manifest: dict | None = None) -> dict | None:
        manifest = manifest or self._read_manifest() or self._ensure_manifest()
        path = self._entry_path(domain_key)
        index_path = self._index_path(domain_key)
        index_raw = self._read_regular(index_path, 2048, missing=True)
        raw = self._read_regular(path, self._MAX_ENTRY_BYTES, missing=True)
        if index_raw is None:
            if raw is not None:
                raise CodecError("corrupt_submission_entry", "submission entry lacks its exact membership proof")
            return None
        if raw is None:
            raise CodecError("missing_submission_entry", f"exact submission file is missing: {path.name}")
        self._private_regular(index_path)
        self._private_regular(path)
        try:
            index = self._parse(index_raw, "corrupt_submission_entry_index")
        except CodecError:
            raise
        expected_index = self._entry_binding(domain_key, path, manifest)
        if index != expected_index:
            raise CodecError("submission_entry_index_mismatch", "submission membership index has a foreign or changed binding")
        doc = self._parse(raw, "corrupt_submission_entry")
        expected_keys = {"schema", "domain_key", "entry", "store_id", "generation", "base_path", "entry_path", "shard"}
        if not isinstance(doc, dict) or set(doc) != expected_keys or doc.get("schema") != self._ENTRY_SCHEMA:
            raise CodecError("corrupt_submission_entry", "submission entry envelope is corrupt")
        binding = self._entry_binding(domain_key, path, manifest)
        if any(doc.get(field) != binding[field] for field in ("store_id", "generation", "base_path", "entry_path", "shard")):
            raise CodecError("submission_entry_namespace_mismatch", "submission entry belongs to a foreign store or path")
        if doc.get("domain_key") != domain_key:
            raise CodecError("submission_entry_identity_mismatch", "submission entry does not bind its exact domain key")
        return self._validate_entry(doc["entry"])

    def _entry_binding(self, domain_key: str, path: Path, manifest: dict) -> dict:
        return {
            **self._manifest_binding(manifest),
            "schema": self._ENTRY_SCHEMA,
            "domain_key": domain_key,
            "entry_path": str(Path(manifest["base_path"]).with_name(self.entries_dir.name) / path.parent.name / path.name),
            "shard": path.parent.name,
        }

    def authority_present(self) -> bool:
        """Probe v1/v2 and recovery authority without creating or migrating it."""
        if self._read_regular(self.path, self._MAX_LEGACY_BYTES, missing=True) is not None:
            return True
        if self._read_regular(self._legacy_path, self._MAX_LEGACY_BYTES, missing=True) is not None:
            raise CodecError("submission_store_migration_incomplete", "canonical authority is absent but a legacy recovery source exists")
        if self._read_regular(self._legacy_archive_path, self._MAX_LEGACY_BYTES, missing=True) is not None:
            raise CodecError("submission_store_migration_incomplete", "canonical authority is absent but legacy archive recovery exists")
        if self._read_regular(self._migration_tx_path, 4096, missing=True) is not None:
            raise CodecError("submission_store_migration_incomplete", "submission migration transaction is incomplete")
        return False

    def migrate(self) -> dict:
        """Offline quiesced cutover command; returns the complete committed manifest."""
        with _store_lock(self.path):
            return self._ensure_manifest()

    def get_unlocked(self, domain_key: str) -> dict | None:
        self._ensure_manifest()
        return self._read_entry_unlocked(str(domain_key))

    def get(self, domain_key: str) -> dict | None:
        with _store_lock(self.path):
            return self.get_unlocked(domain_key)

    def _write_entry(self, domain_key: str, entry: dict, *, migration: bool = False, manifest: dict | None = None) -> None:
        self._ensure_entries_dir()
        self._ensure_shard(domain_key)
        checked = self._validate_entry(dict(entry))
        active_manifest = manifest
        if active_manifest is None:
            active_manifest = self._read_manifest() or self._ensure_manifest()
        path = self._entry_path(domain_key)
        index_path = self._index_path(domain_key)
        self._safe_dir(index_path.parent)
        existing = None
        try:
            existing = self._read_entry_unlocked(domain_key, manifest=active_manifest)
        except CodecError as err:
            if err.code not in ("submission_entry_index_mismatch", "corrupt_submission_entry", "missing_submission_entry"):
                raise
            if migration and path.exists():
                raise
        if existing is not None:
            if existing == checked:
                return
            if migration:
                raise CodecError("submission_store_migration_conflict", "per-entry migration conflicts with exact persisted state")
        envelope = {**self._entry_binding(domain_key, path, active_manifest), "entry": checked}
        self._atomic_json(path, envelope, self._MAX_ENTRY_BYTES)
        self._atomic_json(index_path, self._entry_binding(domain_key, path, active_manifest), 2048)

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

    def _existing_rejection_reply(self, cur: dict, incoming_spec_sha256: str, refusal_meta: dict | None) -> dict:
        incoming = {key: str((refusal_meta or {}).get(key) or "").strip() for key in (
            "caller_fingerprint", "idempotency_key", "owner", "worker", "supervisor_id", "environment"
        )}
        stored_sha = str(cur.get("spec_sha256") or "").strip()
        wanted_sha = str(incoming_spec_sha256 or "").strip()
        if stored_sha and wanted_sha and stored_sha != wanted_sha:
            raise CodecError("spec_digest_mismatch", "terminal refusal replay changed its exact digest")
        for field, wanted in incoming.items():
            stored = str(cur.get(field) or "").strip()
            if wanted and stored and wanted != stored:
                raise CodecError(field + "_mismatch", "terminal refusal replay changed its exact identity")
        decision = decide_admission_step({
            "state": "rejected", "stored_spec_sha256": stored_sha,
            "stored_work_id": str(cur.get("work_id") or ""), "event": "stored_observation",
            "expected_idempotency_key": incoming["idempotency_key"] or str(cur.get("idempotency_key") or ""),
            "stored_error_code": str(cur.get("error_code") or ""),
            "lookup_status": "not_requested", "lookup_idempotency_key": "",
            "work_id": "", "found_spec_sha256": "", "lookup_error_code": "",
        }, binary=self.binary, expected_sha256=self.expected_sha256)
        # `stored_observation` is the Lean policy event; expose the established
        # submission API's terminal-replay verb without deriving policy in Python.
        decision["action"] = "reject"
        decision["preserved_existing"] = True
        return decision

    def step(self, domain_key: str, spec_sha256: str, event: str, *, exact_identity: dict | None = None, allow_legacy_upgrade: bool = False, **event_fields) -> dict:
        domain_key = str(domain_key)
        with _store_lock(self.path):
            self._ensure_manifest()
            current = self._read_entry_unlocked(domain_key)
            if current is not None and current.get("state") == "rejected":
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
            if isinstance(current, dict) and current.get("state") == "rejected":
                return self._existing_rejection_reply(current, spec_sha256, submission_meta)
            doc = {"entries": {domain_key: current} if current is not None else {}}
            decision = self._step_unlocked(doc, domain_key, spec_sha256, "submit_retry", incoming_spec_sha256=spec_sha256)
            if decision["action"] == "allow_initial_submit":
                self._step_unlocked(doc, domain_key, spec_sha256, "queue_enqueued")
                self._attach_refusal_meta(doc["entries"][domain_key], submission_meta)
            self._write_entry(domain_key, doc["entries"][domain_key])
            return decision

    def check_confirmed_work_id(self, domain_key: str, spec_sha256: str, idempotency_key: str, work_id: str, *, owner: str = "", worker: str = "", supervisor_id: str = "", environment: str = "") -> dict:
        domain_key, wid, idem, sha = str(domain_key or "").strip(), str(work_id or "").strip(), str(idempotency_key or "").strip(), str(spec_sha256 or "").strip()
        if not wid or not idem or len(sha) != 64 or not domain_key.endswith(":" + str(len(idem)) + ":" + idem):
            return {"ok": False, "created": False, "refusal": "incomplete_admission_binding"}
        with _store_lock(self.path):
            self._ensure_manifest()
            entry = self._read_entry_unlocked(domain_key)
            if not isinstance(entry, dict):
                return {"ok": False, "created": False, "refusal": "missing_submission_entry"}
            if str(entry.get("state") or "") != "admitted":
                return {"ok": False, "created": False, "refusal": "submission_not_admitted"}
            if str(entry.get("spec_sha256") or "").strip() != sha:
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
        domain_key, wid, idem = str(domain_key).strip(), str(work_id).strip(), str(idempotency_key).strip()
        with _store_lock(self.path):
            self._ensure_manifest()
            entry = self._read_entry_unlocked(domain_key)
            if not isinstance(entry, dict) or entry.get("state") != "admitted":
                return {"ok": False, "created": False, "refusal": "missing_submission_entry" if entry is None else "submission_not_admitted"}
            if str(entry.get("spec_sha256") or "").strip() != str(spec_sha256 or "").strip():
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
                    updated[field] = str(wanted).strip()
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
            if str(entry.get("spec_sha256") or "").strip() != str(spec_sha256 or "").strip():
                return False
            stored_idem = str(entry.get("idempotency_key") or "").strip()
            if stored_idem and stored_idem != str(idempotency_key or "").strip():
                return False
            if error_code and str(entry.get("error_code") or "") != str(error_code):
                return False
            stored_ack = str(entry.get("settlement_ack") or "").strip()
            if stored_ack:
                if stored_ack != ack:
                    raise CodecError("settlement_ack_conflict", "different immutable settlement acknowledgement is refused")
                return True
            updated = dict(entry)
            updated["idempotency_key"] = str(idempotency_key or "").strip()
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
                updated = doc["entries"][domain_key]
                if current is None or updated != current:
                    self._write_entry(domain_key, updated)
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
                index_root = self.entries_dir / "index"
                root_info = os.lstat(index_root)
                if not stat.S_ISDIR(root_info.st_mode) or stat.S_ISLNK(root_info.st_mode):
                    raise CodecError("unsafe_submission_store", "submission membership index directory is unsafe")
                with os.scandir(index_root) as shards:
                    shard_names = []
                    for shard in shards:
                        if len(shard.name) == 2 and all(ch in "0123456789abcdef" for ch in shard.name):
                            shard_names.append(shard.name)
                        else:
                            raise CodecError("corrupt_submission_entry_index", "submission membership index has an invalid shard")
                        examined += 1
                        if time.monotonic() - started >= self._MAX_SCAN_SECONDS:
                            complete = False
                            scan_interrupted = True
                            break
                for shard_name in sorted(shard_names):
                    shard_path = index_root / shard_name
                    info = os.lstat(shard_path)
                    if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
                        raise CodecError("unsafe_submission_store", "submission shard is unsafe")
                    with os.scandir(shard_path) as files:
                        for item in files:
                            examined += 1
                            entry_name = item.name[:-4] + ".json" if item.name.endswith(".idx") else ""
                            token = shard_name + "/" + entry_name
                            if not (len(item.name) == 68 and item.name.endswith(".idx") and all(ch in "0123456789abcdef" for ch in item.name[:-4])):
                                raise CodecError("corrupt_submission_entry_index", "submission membership index has an invalid candidate")
                            if token > start:
                                bisect.insort(names, (token, Path(item.path)))
                                if len(names) > page_size + 1:
                                    names.pop()
                            if time.monotonic() - started >= self._MAX_SCAN_SECONDS:
                                complete = False
                                scan_interrupted = True
                                break
                    if not complete:
                        break
            except OSError:
                raise CodecError("unreadable_submission_store", "submission directory cannot be enumerated safely") from None
            if scan_interrupted:
                return {"by_worker": {}, "next_cursor": start, "truncated": True}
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
                if scanned_bytes + int(info.st_size) > self._MAX_PAGE_BYTES:
                    complete = False
                    break
                raw = self._read_regular(path, self._MAX_ENTRY_BYTES, missing=True)
                next_cursor = token
                scanned_bytes += len(raw) if raw is not None else 0
                if raw is None:
                    complete = False
                    continue
                index = self._parse(raw, "corrupt_submission_entry_index")
                if not isinstance(index, dict) or not isinstance(index.get("domain_key"), str):
                    raise CodecError("corrupt_submission_entry_index", "submission membership index is corrupt")
                entry = self._read_entry_unlocked(index["domain_key"])
                if entry is None:
                    raise CodecError("missing_submission_entry", "exact indexed submission entry is absent")
                doc = dict(index, entry=entry)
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
        while True:
            page = self.list_authorized_refusal_page(
                owner=owner, supervisor_id=supervisor_id, environment=environment,
                cursor=cursor, page_size=256,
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
        while True:
            try:
                page = self.list_authorized_refusal_page(
                    owner=own, supervisor_id=sup, environment=environment,
                    cursor=cursor, page_size=256,
                )
            except CodecError as err:
                return None, err.code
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
