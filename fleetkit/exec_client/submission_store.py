"""Crash-safe, bounded per-identity durable submission storage.

The original aggregate JSON file is a migration input only.  Once the v2
manifest commits, every exact domain key is stored in one bounded file and is
looked up without reading the rest of the store.  Admission policy remains in
the compiled Lean kernel.
"""
from __future__ import annotations

import base64
import contextlib
import errno
import fcntl
import hashlib
import json
import os
import re
import shutil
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

    # v2 was materialized by the capacity candidate.  It is accepted only by
    # the explicit v2->v3 manifest migration below; all new bytes use v3.
    _MANIFEST_SCHEMA = "submission-store.v3"
    _LEGACY_MANIFEST_SCHEMA = "submission-store.v2"
    _ENTRY_SCHEMA = "submission-entry.v1"
    # The logical entry remains at 4 MiB.  The on-disk envelope has a separate
    # bound because exact key/path bindings legitimately add bytes.
    _MAX_ENTRY_BYTES = 4 * 1024 * 1024
    _MAX_ENTRY_FILE_BYTES = _MAX_ENTRY_BYTES + 128 * 1024
    _MAX_MANIFEST_BYTES = 64 * 1024
    _MAX_LEGACY_BYTES = 16 * 1024 * 1024
    _MAX_ARCHIVE_LEGACY_BYTES = 16 * 1024 * 1024
    _MAX_DOMAIN_KEY_BYTES = 16 * 1024
    _MAX_PAGE_FILES = 1024
    _MAX_PAGE_SCAN_FILES = 128 * 1024
    _MAX_HOT_SHARD_ENTRIES = 8192
    _MAX_PAGE_BYTES = 8 * 1024 * 1024
    _MAX_CURSOR_BYTES = 4096
    _MAX_REVISION_BYTES = 256
    _MAX_TRANSACTION_BYTES = 64 * 1024
    _MIGRATION_TX_VERSION = 3
    _MAX_SCAN_SECONDS = 5.0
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
        self._checked_temp_roots: set[str] = set()

    def _temp_prefix(self, kind: str = "exec-submission") -> str:
        identity = hashlib.sha256(self._store_namespace().encode("utf-8")).hexdigest()[:20]
        return ".%s-%s-" % (kind, identity)

    def _is_private_temp_name(self, name: str) -> bool:
        for kind in ("exec-submission", "exec-submission-raw", "legacy-migration"):
            prefix = self._temp_prefix(kind)
            suffix = name[len(prefix):] if name.startswith(prefix) else ""
            if len(suffix) == 8 and all(ch in "abcdefghijklmnopqrstuvwxyz0123456789_" for ch in suffix):
                return True
        return False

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
    def _revision_path(self) -> Path:
        return self.entries_dir / "mutation-revision"

    @property
    def _migration_tx_path(self) -> Path:
        return self.path.with_name(self.path.name + ".migration-transaction")

    @staticmethod
    def _read_regular_at(parent_fd: int, name: str, limit: int) -> bytes:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        try:
            fd = os.open(name, flags, dir_fd=parent_fd)
        except OSError:
            raise CodecError("unsafe_submission_store", "submission temporary cannot be opened without following links") from None
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_size > limit:
                raise CodecError("unsafe_submission_store", "submission temporary is not a bounded owned regular file")
            chunks = []
            remaining = limit + 1
            while remaining:
                chunk = os.read(fd, min(65536, remaining))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            raw = b"".join(chunks)
            if len(raw) > limit or len(raw) != info.st_size:
                raise CodecError("unsafe_submission_store", "submission temporary changed during bounded recovery read")
            return raw
        finally:
            os.close(fd)

    def _cleanup_private_temps(self, directory: Path) -> None:
        """Remove only exact store-owned temporary grammar in a no-follow dirfd."""
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(str(directory), flags)
        except FileNotFoundError:
            return
        except OSError:
            raise CodecError("unsafe_submission_store", "submission temporary parent cannot be opened without following links") from None
        try:
            parent = os.fstat(fd)
            if (
                not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.geteuid()
                or (directory == self.path.parent and (parent.st_mode & 0o022))
                or (directory != self.path.parent and (parent.st_mode & 0o077))
            ):
                raise CodecError("unsafe_submission_store", "submission temporary parent is not an owned private real directory")
            with os.scandir(fd) as children:
                for child in children:
                    private_name = self._is_private_temp_name(child.name)
                    if directory != self.path.parent and not private_name:
                        for legacy_kind in ("exec-submission", "exec-submission-raw", "legacy-migration"):
                            legacy = "." + legacy_kind + "-"
                            suffix = child.name[len(legacy):] if child.name.startswith(legacy) else ""
                            if len(suffix) == 8 and all(ch in "abcdefghijklmnopqrstuvwxyz0123456789_" for ch in suffix):
                                private_name = True
                                break
                    if not private_name:
                        continue
                    try:
                        info = os.stat(child.name, dir_fd=fd, follow_symlinks=False)
                    except FileNotFoundError:
                        continue
                    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid():
                        raise CodecError("unsafe_submission_store", "recognized submission temporary path is unsafe")
                    # A post-link kill can leave the exact private temp and
                    # artifact on one inode.  Recover the known artifact to a
                    # new private single link; never classify another hard link
                    # as an owned temporary.
                    repair_path: Path | None = None
                    repair_raw: bytes | None = None
                    if info.st_nlink != 1:
                        if directory != self.path.parent:
                            raise CodecError("unsafe_submission_store", "multiply linked submission temporary is unowned")
                        for artifact in (self._legacy_path, self._legacy_archive_path):
                            try:
                                linked = os.lstat(artifact)
                            except FileNotFoundError:
                                continue
                            if linked.st_dev == info.st_dev and linked.st_ino == info.st_ino:
                                repair_path = artifact
                                repair_raw = self._read_regular_at(fd, child.name, self._MAX_LEGACY_BYTES)
                                break
                        if repair_path is None:
                            raise CodecError("unsafe_submission_store", "multiply linked submission temporary has a foreign peer")
                    try:
                        os.unlink(child.name, dir_fd=fd)
                    except FileNotFoundError:
                        pass
                    except OSError as err:
                        self._raise_io(err, "interrupted submission temporary file cannot be cleaned")
                    if repair_path is not None:
                        self._atomic_bytes(repair_path, repair_raw or b"", self._MAX_LEGACY_BYTES)
            os.fsync(fd)
        except CodecError:
            raise
        except OSError as err:
            self._raise_io(err, "submission temporary directory cannot be inspected")
        finally:
            os.close(fd)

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
            or info.st_uid != os.geteuid() or (info.st_mode & 0o022)
        ):
            raise CodecError("unsafe_submission_store", "submission store parent is not an owned non-writable directory")

    def _ensure_entries_dir(self, *, cleanup: bool = True) -> None:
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
        roots_key = str(self.entries_dir)
        cleanup_now = cleanup or roots_key not in self._checked_temp_roots
        if cleanup_now:
            self._cleanup_private_temps(self.entries_dir)
        self._safe_dir(self.entries_dir / "index", cleanup=cleanup_now)
        self._checked_temp_roots.add(roots_key)

    def _safe_dir(self, path: Path, *, cleanup: bool = True) -> None:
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
            if (
                not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
                or info.st_uid != os.geteuid() or (info.st_mode & 0o077)
            ):
                raise CodecError("unsafe_submission_store", "submission storage directory is not a private owned directory")
            os.chmod(path, 0o700)
        except CodecError:
            raise
        except OSError:
            raise CodecError("unsafe_submission_store", "submission storage directory cannot be secured") from None
        if cleanup:
            self._cleanup_private_temps(path)

    @staticmethod
    def _raise_io(err: OSError, detail: str) -> None:
        code = "submission_store_io_full" if err.errno in (errno.ENOSPC, errno.EDQUOT) else "submission_store_io_error"
        raise CodecError(code, detail) from None

    def _atomic_json(self, path: Path, doc: dict, limit: int, *, sync_parent: bool = True, sync_file: bool = True) -> None:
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
            fd, temp = tempfile.mkstemp(prefix=self._temp_prefix(), dir=str(path.parent))
            with os.fdopen(fd, "wb") as handle:
                fd = -1
                handle.write(encoded)
                handle.flush()
                if sync_file:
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
            if sync_parent:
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

    def _atomic_bytes(self, path: Path, encoded: bytes, limit: int) -> None:
        self._safe_parent(path)
        # `_atomic_json` cannot be used for arbitrary legacy bytes.  This
        # second implementation has the same fsync/replace protocol.
        if len(encoded) > limit:
            raise CodecError("store_capacity_exceeded", "bounded submission record exceeds its exact byte limit")
        fd = -1
        temp = ""
        try:
            fd, temp = tempfile.mkstemp(prefix=self._temp_prefix("exec-submission-raw"), dir=str(path.parent))
            with os.fdopen(fd, "wb") as handle:
                fd = -1
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temp, 0o600)
            os.replace(temp, path)
            temp = ""
            self._fsync_dir(path.parent)
        except CodecError:
            raise
        except OSError as err:
            self._raise_io(err, "submission artifact cannot be committed")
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
        try:
            logical = json.dumps(entry, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8")
        except (TypeError, ValueError, UnicodeError, RecursionError):
            raise CodecError("corrupt_submission_entry", "logical submission entry cannot be encoded") from None
        if len(logical) > self._MAX_ENTRY_BYTES:
            raise CodecError("store_capacity_exceeded", "logical submission entry exceeds its exact byte limit")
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

    @staticmethod
    def _canonical_store_path(path: str | Path) -> Path:
        """Resolve only the platform's exact /var alias, never an arbitrary symlink.

        Production state is also checked with lstat at every use.  This additional
        lexical walk prevents a manifest or v2 envelope from turning an ordinary
        symlink into a store alias while retaining macOS's physical /var spelling.
        """
        raw_path = os.fspath(path)
        if not os.path.isabs(raw_path) or ".." in Path(raw_path).parts:
            raise CodecError("unsafe_submission_store", "submission store namespace is not an absolute canonical path")
        absolute = Path(os.path.abspath(raw_path))
        parts = absolute.parts
        seen = Path(parts[0]) if parts else Path("/")
        for index, part in enumerate(parts[1:], start=1):
            seen = seen / part
            if not seen.exists() and not seen.is_symlink():
                continue
            try:
                info = os.lstat(seen)
            except FileNotFoundError:
                continue
            if stat.S_ISLNK(info.st_mode):
                raw = os.path.join(*([str(absolute.anchor)] + list(parts[1:index + 1])))
                target = os.path.realpath(raw)
                if raw != "/var" or target != "/private/var":
                    raise CodecError("unsafe_submission_store", "submission store namespace traverses an unapproved symlink")
        normalized = os.path.normpath(str(absolute))
        if normalized == "/var":
            normalized = "/private/var"
        elif normalized.startswith("/var/"):
            normalized = "/private" + normalized
        return Path(normalized)

    def _store_namespace(self) -> str:
        return str(self._canonical_store_path(self.path))

    def _same_store_path(self, left: str | Path, right: str | Path) -> bool:
        try:
            return self._canonical_store_path(left) == self._canonical_store_path(right)
        except (CodecError, OSError, ValueError):
            return False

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
        if not isinstance(doc, dict):
            raise CodecError("corrupt_submission_store_manifest", "submission store manifest is corrupt")
        if doc.get("schema") == self._LEGACY_MANIFEST_SCHEMA:
            return self._migrate_v2_manifest(doc, raw)
        expected = {"schema", "store_id", "generation", "base_path", "entries_dir", "legacy_files"}
        if set(doc) != expected or doc.get("schema") != self._MANIFEST_SCHEMA:
            code = "submission_store_schema_migration_required" if doc.get("schema") != self._MANIFEST_SCHEMA else "corrupt_submission_store_manifest"
            raise CodecError(code, "submission store manifest is unsupported or corrupt")
        self._validate_manifest_binding(doc)
        self.entries_dir = self.path.with_name(str(doc["entries_dir"]))
        return doc

    def _validate_manifest_legacy_facts(self, manifest: dict) -> None:
        if not isinstance(manifest.get("legacy_files"), list):
            raise CodecError("corrupt_submission_store_manifest", "legacy manifest fact is corrupt")
        for item in manifest["legacy_files"]:
            if not isinstance(item, dict) or set(item) != {"path", "size", "sha256"}:
                raise CodecError("corrupt_submission_store_manifest", "legacy manifest fact is corrupt")
            name, sha, size = str(item.get("path") or ""), item.get("sha256"), item.get("size")
            if (
                not name or Path(name).name != name
                or name not in (self._legacy_path.name, self._legacy_archive_path.name)
                or not isinstance(sha, str) or len(sha) != 64
                or any(ch not in "0123456789abcdef" for ch in sha)
                or not isinstance(size, int) or isinstance(size, bool)
                or not 0 <= size <= self._MAX_LEGACY_BYTES
            ):
                raise CodecError("corrupt_submission_store_manifest", "legacy manifest path is unsafe")

    def _validate_manifest_binding(self, manifest: dict) -> None:
        store_id = manifest.get("store_id")
        try:
            uuid.UUID(store_id) if isinstance(store_id, str) else (_ for _ in ()).throw(ValueError())
        except (ValueError, AttributeError):
            raise CodecError("corrupt_submission_store_manifest", "submission store ID is invalid") from None
        entries_name = manifest.get("entries_dir")
        if (
            not isinstance(store_id, str) or len(store_id) != 36
            or manifest.get("generation") != 1
            or not isinstance(manifest.get("base_path"), str)
            or not self._same_store_path(manifest["base_path"], self._store_namespace())
            or not isinstance(entries_name, str) or not entries_name or Path(entries_name).name != entries_name
            or manifest.get("schema") not in (self._MANIFEST_SCHEMA, self._LEGACY_MANIFEST_SCHEMA)
        ):
            raise CodecError("corrupt_submission_store_manifest", "submission store generation or namespace is unsupported")
        self._validate_manifest_legacy_facts(manifest)

    def _iter_v2_entries(self, manifest: dict):
        entries_name = manifest.get("entries_dir")
        if not isinstance(entries_name, str) or not entries_name or Path(entries_name).name != entries_name:
            raise CodecError("corrupt_submission_store_manifest", "legacy entry directory is unsafe")
        root = self.path.with_name(entries_name)
        self._safe_dir_info(root)
        self._cleanup_private_temps(root)
        bound = set(manifest) == {"schema", "store_id", "generation", "base_path", "entries_dir", "legacy_files"}
        shard_names: list[str] = []
        with os.scandir(root) as root_children:
            for child in root_children:
                if child.name in ("index", "mutation-revision"):
                    continue
                if not (len(child.name) == 2 and all(ch in "0123456789abcdef" for ch in child.name)):
                    raise CodecError("corrupt_submission_entry_index", "legacy entry root has an unknown candidate")
                shard_names.append(child.name)
        for shard_name in sorted(shard_names):
            shard = root / shard_name
            info = os.lstat(shard)
            if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode) or info.st_uid != os.geteuid():
                raise CodecError("unsafe_submission_store", "legacy submission shard is unsafe")
            self._cleanup_private_temps(shard)
            with os.scandir(shard) as children:
                for child in children:
                    if not (len(child.name) == 69 and child.name.endswith(".json") and all(ch in "0123456789abcdef" for ch in child.name[:-5])):
                        raise CodecError("corrupt_submission_entry", "legacy submission shard has an invalid entry name")
                    raw = self._read_regular(Path(child.path), self._MAX_ENTRY_FILE_BYTES, missing=False) or b""
                    self._private_regular(Path(child.path))
                    envelope = self._parse(raw, "corrupt_submission_entry")
                    expected = {"schema", "domain_key", "entry", "store_id", "generation", "base_path", "entry_path", "shard"} if bound else {"schema", "domain_key", "entry"}
                    if not isinstance(envelope, dict) or set(envelope) != expected or envelope.get("schema") != self._ENTRY_SCHEMA:
                        raise CodecError("corrupt_submission_entry", "legacy submission entry envelope is corrupt")
                    domain_key = envelope.get("domain_key")
                    if not isinstance(domain_key, str) or child.name != self._entry_name(domain_key) or shard_name != child.name[:2]:
                        raise CodecError("submission_entry_identity_mismatch", "legacy submission entry has a foreign exact key")
                    if bound:
                        expected_path = Path(manifest["base_path"]).with_name(entries_name) / shard_name / child.name
                        if (
                            envelope.get("store_id") != manifest["store_id"]
                            or envelope.get("generation") != manifest["generation"]
                            or not isinstance(envelope.get("base_path"), str)
                            or not self._same_store_path(envelope["base_path"], manifest["base_path"])
                            or not isinstance(envelope.get("entry_path"), str)
                            or not self._same_store_path(envelope["entry_path"], expected_path)
                            or envelope.get("shard") != shard_name
                        ):
                            raise CodecError("submission_entry_namespace_mismatch", "legacy entry belongs to a foreign store")
                    entry = self._validate_entry(envelope.get("entry"))
                    logical = json.dumps(entry, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8")
                    if len(logical) > self._MAX_ENTRY_BYTES:
                        raise CodecError("store_capacity_exceeded", "legacy logical entry exceeds its exact byte limit")
                    if entry.get("state") == "rejected" and not str(entry.get("error_code") or "").strip():
                        entry = dict(entry, error_code="rejected")
                    yield domain_key, entry

    def _safe_dir_info(self, path: Path) -> os.stat_result:
        try:
            info = os.lstat(path)
        except OSError:
            raise CodecError("unsafe_submission_store", "submission storage directory cannot be inspected") from None
        if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode) or info.st_uid != os.geteuid() or (info.st_mode & 0o077):
            raise CodecError("unsafe_submission_store", "submission storage directory is not private and owned")
        return info

    def _v2_source_facts(self, manifest: dict, source_raw: bytes) -> list[dict]:
        entries_name = str(manifest.get("entries_dir") or "")
        root = self.path.with_name(entries_name)
        self._safe_dir_info(root)
        self._cleanup_private_temps(root)
        tree = hashlib.sha256()
        total = 0
        with os.scandir(root) as children:
            shards = []
            for child in children:
                if child.name in ("index", "mutation-revision"):
                    continue
                if not (len(child.name) == 2 and all(ch in "0123456789abcdef" for ch in child.name)):
                    raise CodecError("corrupt_submission_entry_index", "legacy entry root has an unknown candidate")
                shards.append(child.name)
        for shard_name in sorted(shards):
            shard = root / shard_name
            self._safe_dir_info(shard)
            self._cleanup_private_temps(shard)
            with os.scandir(shard) as children:
                names = sorted(child.name for child in children)
            for name in names:
                if not (len(name) == 69 and name.endswith(".json") and all(ch in "0123456789abcdef" for ch in name[:-5])):
                    raise CodecError("corrupt_submission_entry", "legacy submission shard has an invalid entry name")
                raw = self._read_regular(shard / name, self._MAX_ENTRY_FILE_BYTES, missing=False) or b""
                tree.update(shard_name.encode("ascii"))
                tree.update(name.encode("ascii"))
                tree.update(len(raw).to_bytes(8, "big"))
                tree.update(raw)
                total += len(raw)
        return [
            {"path": self.path.name, "size": len(source_raw), "sha256": hashlib.sha256(source_raw).hexdigest()},
            {"path": entries_name, "size": total, "sha256": tree.hexdigest()},
        ]

    def _new_migration_tx(self, store_id: str, entries_dir: str, sources: list[dict], *, phase: str = "preparing") -> dict:
        return {
            "version": self._MIGRATION_TX_VERSION, "phase": phase,
            "store_id": store_id, "generation": 1,
            "base_path": self._store_namespace(), "entries_dir": entries_dir,
            "sources": sources,
        }

    def _normalize_migration_tx(self, tx: object) -> dict:
        """Recognize only the two installed old shapes and the current v3 shape."""
        if not isinstance(tx, dict):
            raise CodecError("submission_store_migration_conflict", "migration transaction is corrupt")
        fields = set(tx)
        if fields == {"version", "phase", "store_id", "generation", "base_path", "entries_dir", "sources"}:
            if tx.get("version") != self._MIGRATION_TX_VERSION or tx.get("phase") not in ("preparing", "cutover_pending", "committed"):
                raise CodecError("submission_store_migration_conflict", "migration transaction version or phase is unsupported")
            entries_dir = tx.get("entries_dir")
            normalized = tx
        elif fields in (
            {"store_id", "generation", "base_path", "sources"},
            {"store_id", "generation", "base_path", "entries_dir", "sources"},
        ):
            entries_dir = tx.get("entries_dir") if "entries_dir" in tx else ""
            normalized = dict(tx, version=2 if "entries_dir" in tx else 1, phase="preparing")
        else:
            raise CodecError("submission_store_migration_conflict", "migration transaction fields are unsupported")
        sources = normalized.get("sources")
        if not isinstance(sources, list):
            raise CodecError("submission_store_migration_conflict", "migration transaction source facts are corrupt")
        for fact in sources:
            if not isinstance(fact, dict) or set(fact) != {"path", "size", "sha256"}:
                raise CodecError("submission_store_migration_conflict", "migration transaction source fact is corrupt")
            size = fact.get("size")
            digest = fact.get("sha256")
            name = fact.get("path")
            if (
                not isinstance(name, str) or not name or Path(name).name != name
                or not isinstance(size, int) or isinstance(size, bool) or not 0 <= size <= 0x7fffffffffffffff
                or not isinstance(digest, str) or len(digest) != 64
                or any(ch not in "0123456789abcdef" for ch in digest)
            ):
                raise CodecError("submission_store_migration_conflict", "migration transaction source fact is unsafe")
        if entries_dir and (not isinstance(entries_dir, str) or Path(entries_dir).name != entries_dir):
            raise CodecError("submission_store_migration_conflict", "migration transaction target is unsafe")
        try:
            uuid.UUID(str(normalized.get("store_id") or ""))
        except ValueError:
            raise CodecError("submission_store_migration_conflict", "migration transaction store ID is invalid") from None
        if normalized.get("generation") != 1 or not isinstance(normalized.get("base_path"), str):
            raise CodecError("submission_store_migration_conflict", "migration transaction binding is invalid")
        return normalized

    def _safe_preparation_path_for_tx(self, tx: dict, fallback_name: str) -> Path:
        requested = str(tx.get("entries_dir") or fallback_name)
        if Path(requested).name != requested:
            raise CodecError("submission_store_migration_conflict", "migration preparation target is unsafe")
        return self.path.parent / requested

    def _preparation_has_authoritative_writes(self, path: Path) -> bool:
        try:
            revision = path / self._revision_path.name
            return revision.exists()
        except OSError:
            raise CodecError("unsafe_submission_store", "migration preparation authority cannot be inspected") from None

    def _rebase_changed_transaction(self, tx: dict, fallback_name: str) -> tuple[str, Path]:
        old_target = self._safe_preparation_path_for_tx(tx, fallback_name)
        if tx.get("phase") == "committed" or self._preparation_has_authoritative_writes(old_target):
            raise CodecError("submission_store_migration_conflict", "committed final migration tree is preserved without a manifest")
        self._discard_preparation_path(old_target)
        store_id = str(uuid.uuid4())
        return store_id, self.path.parent / self._v3_entries_name(store_id)

    def _migrate_v2_manifest(self, manifest: dict, source_raw: bytes) -> dict:
        original_shape = {"schema", "generation", "entries_dir", "legacy_files"}
        bound_shape = {"schema", "store_id", "generation", "base_path", "entries_dir", "legacy_files"}
        entries_name = manifest.get("entries_dir")
        if (
            set(manifest) not in (original_shape, bound_shape) or manifest.get("generation") != 1
            or not isinstance(entries_name, str) or not entries_name or Path(entries_name).name != entries_name
        ):
            raise CodecError("corrupt_submission_store_manifest", "legacy submission manifest is unsupported")
        if set(manifest) == bound_shape:
            self._validate_manifest_binding(manifest)
            store_id_hint = str(manifest["store_id"])
        else:
            self._validate_manifest_legacy_facts(manifest)
            store_id_hint = ""
        source_facts = self._v2_source_facts(manifest, source_raw)
        tx_raw = self._read_regular(self._migration_tx_path, self._MAX_TRANSACTION_BYTES, missing=True)
        if tx_raw is None:
            store_id = store_id_hint or str(uuid.uuid4())
            target = self.path.parent / self._v3_entries_name(store_id)
            tx = self._new_migration_tx(store_id, target.name, source_facts)
            self._atomic_json(self._migration_tx_path, tx, self._MAX_TRANSACTION_BYTES)
        else:
            self._private_regular(self._migration_tx_path)
            tx = self._normalize_migration_tx(self._parse(tx_raw, "submission_store_migration_conflict"))
            store_id = str(tx.get("store_id") or "")
            fallback_name = self._v3_entries_name(store_id)
            target = self._safe_preparation_path_for_tx(tx, fallback_name)
            if tx.get("phase") == "committed":
                raise CodecError("submission_store_migration_conflict", "committed final migration tree is preserved without a manifest")
            if (
                tx.get("generation") != 1
                or not self._same_store_path(str(tx.get("base_path") or ""), self._store_namespace())
                or tx.get("sources") != source_facts
            ):
                store_id, target = self._rebase_changed_transaction(tx, fallback_name)
                tx = self._new_migration_tx(store_id, target.name, source_facts)
                self._atomic_json(self._migration_tx_path, tx, self._MAX_TRANSACTION_BYTES)
            elif tx.get("version") != self._MIGRATION_TX_VERSION:
                tx = self._new_migration_tx(store_id, target.name, source_facts, phase=str(tx.get("phase") or "preparing"))
                self._atomic_json(self._migration_tx_path, tx, self._MAX_TRANSACTION_BYTES)
        prepared = {
            "schema": self._MANIFEST_SCHEMA, "store_id": store_id, "generation": 1,
            "base_path": self._store_namespace(), "entries_dir": target.name,
            "legacy_files": list(manifest["legacy_files"]),
        }
        previous_entries = self.entries_dir
        self.entries_dir = target
        try:
            self._ensure_entries_dir()
            for domain_key, entry in self._iter_v2_entries(manifest):
                self._write_entry(domain_key, entry, migration=True, manifest=prepared)
                self._migration_after_entry_prepare(domain_key)
            self._fsync_prepared_directories()
            self._migration_after_entry_files()
            current = self._read_regular(self.path, self._MAX_MANIFEST_BYTES, missing=False)
            if current != source_raw or self._v2_source_facts(manifest, source_raw) != source_facts:
                raise CodecError("submission_store_migration_conflict", "legacy v2 source changed before atomic v3 switch")
            self._atomic_json(
                self._migration_tx_path,
                self._new_migration_tx(store_id, target.name, source_facts, phase="cutover_pending"),
                self._MAX_TRANSACTION_BYTES,
            )
            self._atomic_json(self.path, prepared, self._MAX_MANIFEST_BYTES)
            self._atomic_json(
                self._migration_tx_path,
                self._new_migration_tx(store_id, target.name, source_facts, phase="committed"),
                self._MAX_TRANSACTION_BYTES,
            )
            self._migration_after_manifest()
            return prepared
        finally:
            if self._read_regular(self.path, self._MAX_MANIFEST_BYTES, missing=True) == source_raw:
                self.entries_dir = previous_entries

    def _cleanup_discarded_preparations(self) -> None:
        """Recover a kill between atomic staging rename and exact owned deletion."""
        try:
            authority = os.lstat(self.path)
        except FileNotFoundError:
            return
        if not stat.S_ISREG(authority.st_mode) or stat.S_ISLNK(authority.st_mode):
            raise CodecError("unsafe_submission_store", "canonical migration authority is unsafe")
        pattern = re.compile(
            r"^\." + re.escape(self.path.stem)
            + r"-entries(?:-v3-g1-[0-9a-f-]{36})?\.discard-[0-9a-f]{32}$"
        )
        try:
            with os.scandir(self.path.parent) as children:
                discarded = sorted(child.name for child in children if pattern.fullmatch(child.name))
        except OSError:
            raise CodecError("unreadable_submission_store", "submission parent cannot be scanned") from None
        for name in discarded:
            self._gc_abandoned_preparation(self.path.parent / name)

    def _fsync_prepared_directories(self) -> None:
        """Make an entire prepared generation durable with one bounded shard sweep."""
        index_root = self.entries_dir / "index"
        for root in (index_root, self.entries_dir):
            self._safe_dir_info(root)
            shard_names: list[str] = []
            with os.scandir(root) as children:
                for child in children:
                    if root == self.entries_dir and child.name in ("index", "mutation-revision"):
                        continue
                    if not (len(child.name) == 2 and all(ch in "0123456789abcdef" for ch in child.name)):
                        raise CodecError("corrupt_submission_entry_index", "migration preparation has an unknown candidate")
                    shard_names.append(child.name)
            for shard_name in sorted(shard_names):
                self._fsync_dir(root / shard_name)
            self._fsync_dir(root)
        self._fsync_dir(self.entries_dir.parent)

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

    def _v3_entries_name(self, store_id: str) -> str:
        try:
            canonical = str(uuid.UUID(store_id)) if isinstance(store_id, str) else ""
        except (ValueError, AttributeError):
            canonical = ""
        if not canonical:
            raise CodecError("submission_store_migration_conflict", "v3 migration target identity is invalid")
        return self.path.stem + "-entries-v3-g1-" + canonical

    def _discard_preparation_path(self, path: Path) -> None:
        try:
            info = os.lstat(path)
        except FileNotFoundError:
            return
        if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode) or info.st_uid != os.geteuid():
            raise CodecError("unsafe_submission_store", "migration preparation directory is unsafe")
        discarded = path.with_name("." + path.name + ".discard-" + uuid.uuid4().hex)
        try:
            os.replace(path, discarded)
            self._fsync_dir(path.parent)
        except OSError as err:
            self._raise_io(err, "stale migration preparation cannot be discarded")
        self._gc_abandoned_preparation(discarded)

    def _gc_abandoned_preparation(self, path: Path) -> None:
        # The canonical legacy authority has remained byte-for-byte present;
        # only an exact owned staging tree may be removed after the rename.
        try:
            info = os.lstat(path)
            if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode) or info.st_uid != os.geteuid():
                raise CodecError("unsafe_submission_store", "abandoned migration staging is unsafe")
            examined, started = 0, time.monotonic()
            for current, dirs, files in os.walk(path, topdown=True, followlinks=False):
                examined += len(dirs) + len(files)
                if examined > 65536 or time.monotonic() - started >= self._MAX_SCAN_SECONDS:
                    raise CodecError("submission_store_scan_bound", "abandoned migration staging exceeds its bounded cleanup sweep")
                for name in dirs + files:
                    child = os.lstat(Path(current) / name)
                    if child.st_uid != os.geteuid() or stat.S_ISLNK(child.st_mode):
                        raise CodecError("unsafe_submission_store", "abandoned migration staging contains an unsafe path")
            shutil.rmtree(path)
            self._fsync_dir(path.parent)
        except FileNotFoundError:
            return
        except CodecError:
            raise
        except OSError as err:
            self._raise_io(err, "abandoned migration staging cannot be garbage-collected")

    def _discard_preparation(self) -> None:
        self._discard_preparation_path(self.entries_dir)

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
        self._cleanup_private_temps(self.path.parent)
        self._cleanup_discarded_preparations()
        manifest = self._read_manifest()
        if manifest is not None:
            self._ensure_entries_dir(cleanup=False)
            return manifest
        self._ensure_entries_dir()

        sources = [(self.path, self._legacy_path, False), (self.archive_path, self._legacy_archive_path, True)]
        chosen: list[tuple[Path, Path, bytes, bool]] = []
        for original, artifact, is_archive in sources:
            raw_original = self._read_regular(original, self._MAX_LEGACY_BYTES, missing=True)
            raw_artifact = self._read_regular(artifact, self._MAX_LEGACY_BYTES, missing=True)
            if raw_original is not None and os.lstat(original).st_uid != os.geteuid():
                raise CodecError("unsafe_submission_store", "legacy migration source is owned by a foreign identity")
            if raw_original is None and raw_artifact is not None:
                self._private_regular(artifact)
            # The canonical v1 bytes are authoritative until the manifest is
            # installed.  An artifact from an older preparation is never a
            # reason to wedge or overwrite a changed canonical source.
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

        source_facts = [
            {"path": original.name, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
            for original, _artifact, raw, _is_archive in chosen
        ]
        tx_raw = self._read_regular(self._migration_tx_path, self._MAX_TRANSACTION_BYTES, missing=True)
        if tx_raw is None:
            prepared_store_id = str(uuid.uuid4())
            target = self.path.parent / self._v3_entries_name(prepared_store_id)
            tx = self._new_migration_tx(prepared_store_id, target.name, source_facts)
            self._atomic_json(self._migration_tx_path, tx, self._MAX_TRANSACTION_BYTES)
        else:
            self._private_regular(self._migration_tx_path)
            tx = self._normalize_migration_tx(self._parse(tx_raw, "submission_store_migration_conflict"))
            prepared_store_id = str(tx.get("store_id") or "")
            fallback_name = self.entries_dir.name
            target = self._safe_preparation_path_for_tx(tx, fallback_name)
            if tx.get("phase") == "committed":
                raise CodecError("submission_store_migration_conflict", "committed final migration tree is preserved without a manifest")
            if (
                tx.get("generation") != 1
                or not self._same_store_path(str(tx.get("base_path") or ""), self._store_namespace())
                or tx.get("sources") != source_facts
            ):
                prepared_store_id, target = self._rebase_changed_transaction(tx, fallback_name)
                tx = self._new_migration_tx(prepared_store_id, target.name, source_facts)
                self._atomic_json(self._migration_tx_path, tx, self._MAX_TRANSACTION_BYTES)
            elif tx.get("version") != self._MIGRATION_TX_VERSION:
                tx = self._new_migration_tx(
                    prepared_store_id, target.name, source_facts,
                    phase=str(tx.get("phase") or "preparing"),
                )
                self._atomic_json(self._migration_tx_path, tx, self._MAX_TRANSACTION_BYTES)
        self.entries_dir = target
        self._ensure_entries_dir(cleanup=False)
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
        try:
            self._fsync_prepared_directories()
        except OSError as err:
            self._raise_io(err, "prepared submission directory cannot be synchronized")
        self._migration_after_entry_files()

        legacy_facts = []
        for original, artifact, raw, _is_archive in chosen:
            if original.exists():
                try:
                    info = os.lstat(original)
                    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid():
                        raise CodecError("unsafe_submission_store", "legacy migration source is not an owned regular file")
                    if self._read_regular(original, self._MAX_LEGACY_BYTES, missing=False) != raw:
                        raise CodecError("submission_store_migration_conflict", "legacy source changed before atomic switch")
                    os.chmod(original, 0o600)
                    fd, temp = tempfile.mkstemp(prefix=self._temp_prefix("legacy-migration"), dir=str(self.path.parent))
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
                    artifact_info = os.lstat(artifact)
                    if (
                        not stat.S_ISREG(artifact_info.st_mode) or stat.S_ISLNK(artifact_info.st_mode)
                        or artifact_info.st_uid != os.geteuid()
                    ):
                        raise CodecError("unsafe_submission_store", "legacy artifact is not an owned private regular file")
                    existing = self._read_regular(artifact, self._MAX_LEGACY_BYTES, missing=False)
                    if existing != raw or artifact_info.st_nlink != 1 or (artifact_info.st_mode & 0o077):
                        # The canonical source won.  Recreate changed bytes,
                        # unsafe link count, or an owned mode mismatch atomically.
                        self._atomic_bytes(artifact, raw, self._MAX_LEGACY_BYTES)
                except CodecError:
                    raise
                except OSError as err:
                    self._raise_io(err, "legacy aggregate cannot be preserved during migration")
            elif not artifact.exists():
                raise CodecError("missing_submission_entry", "legacy migration source disappeared before commit")
            legacy_facts.append({"path": artifact.name, "size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()})

        self._migration_after_legacy_rename()
        for original, _artifact, raw, _is_archive in chosen:
            if original.exists() and self._read_regular(original, self._MAX_LEGACY_BYTES, missing=False) != raw:
                raise CodecError("submission_store_migration_conflict", "legacy source changed before atomic switch")
        prepared_manifest["legacy_files"] = legacy_facts
        self._atomic_json(
            self._migration_tx_path,
            self._new_migration_tx(prepared_store_id, target.name, source_facts, phase="cutover_pending"),
            self._MAX_TRANSACTION_BYTES,
        )
        self._atomic_json(self.path, prepared_manifest, self._MAX_MANIFEST_BYTES)
        self._atomic_json(
            self._migration_tx_path,
            self._new_migration_tx(prepared_store_id, target.name, source_facts, phase="committed"),
            self._MAX_TRANSACTION_BYTES,
        )
        self._migration_after_manifest()
        return prepared_manifest

    def _read_entry_unlocked(self, domain_key: str, *, manifest: dict | None = None) -> dict | None:
        manifest = manifest or self._read_manifest() or self._ensure_manifest()
        path = self._entry_path(domain_key)
        index_path = self._index_path(domain_key)
        expected_index = self._entry_binding(domain_key, path, manifest)
        index_limit = self._index_limit(expected_index)
        index_raw = self._read_regular(index_path, index_limit, missing=True)
        raw = self._read_regular(path, self._MAX_ENTRY_FILE_BYTES, missing=True)
        if raw is None:
            if index_raw is not None:
                raise CodecError("missing_submission_entry", f"exact submission file is missing: {path.name}")
            return None
        self._private_regular(path)
        doc = self._parse(raw, "corrupt_submission_entry")
        expected_keys = {"schema", "domain_key", "entry", "store_id", "generation", "base_path", "entry_path", "shard"}
        if not isinstance(doc, dict) or set(doc) != expected_keys or doc.get("schema") != self._ENTRY_SCHEMA:
            raise CodecError("corrupt_submission_entry", "submission entry envelope is corrupt")
        if any(doc.get(field) != expected_index[field] for field in ("store_id", "generation", "base_path", "entry_path", "shard")):
            raise CodecError("submission_entry_namespace_mismatch", "submission entry belongs to a foreign store or path")
        if doc.get("domain_key") != domain_key:
            raise CodecError("submission_entry_identity_mismatch", "submission entry does not bind its exact domain key")
        checked = self._validate_entry(doc["entry"])
        if index_raw is None:
            # The entry is already fully bound and authoritative.  A crash may
            # have occurred between its publication and membership index;
            # recover that exact index under the caller's store lock.
            self._safe_dir(index_path.parent)
            self._atomic_json(index_path, expected_index, index_limit)
            return checked
        self._private_regular(index_path)
        index = self._parse(index_raw, "corrupt_submission_entry_index")
        if index != expected_index:
            raise CodecError("submission_entry_index_mismatch", "submission membership index has a foreign or changed binding")
        return checked

    def _mutation_revision(self) -> int:
        raw = self._read_regular(self._revision_path, self._MAX_REVISION_BYTES, missing=True)
        if raw is None:
            return 0
        self._private_regular(self._revision_path)
        doc = self._parse(raw, "corrupt_submission_store_revision")
        if not isinstance(doc, dict) or set(doc) != {"revision"}:
            raise CodecError("corrupt_submission_store_revision", "submission mutation revision is corrupt")
        revision = doc["revision"]
        if not isinstance(revision, int) or isinstance(revision, bool) or revision < 0:
            raise CodecError("corrupt_submission_store_revision", "submission mutation revision is invalid")
        return revision

    def _advance_mutation_revision(self) -> int:
        revision = self._mutation_revision() + 1
        self._atomic_json(self._revision_path, {"revision": revision}, self._MAX_REVISION_BYTES)
        return revision

    @staticmethod
    def _cursor_scope_digest(owner: str, supervisor_id: str, environment: str) -> str:
        scope = json.dumps([owner, supervisor_id, environment], separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        return hashlib.sha256(scope).hexdigest()

    def _encode_page_cursor(self, token: str, manifest: dict, revision: int, *, owner: str, supervisor_id: str, environment: str) -> str:
        raw = json.dumps({
            "store_id": manifest["store_id"], "generation": manifest["generation"],
            "scope_digest": self._cursor_scope_digest(owner, supervisor_id, environment),
            "revision": revision, "token": token,
        }, sort_keys=True, separators=(",", ":")).encode("utf-8")
        return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")

    def _decode_page_cursor(self, cursor: str, manifest: dict, *, owner: str, supervisor_id: str, environment: str) -> tuple[str, int | None]:
        if not cursor:
            return "", None
        if len(cursor.encode("utf-8")) > self._MAX_CURSOR_BYTES:
            raise CodecError("invalid_submission_page", "submission page cursor exceeds its bound")
        try:
            padded = cursor + "=" * (-len(cursor) % 4)
            raw = base64.b64decode(padded, altchars=b"-_", validate=True)
            doc = self._parse(raw, "invalid_submission_page")
        except (ValueError, UnicodeError, CodecError):
            raise CodecError("invalid_submission_page", "submission page cursor is invalid") from None
        if not isinstance(doc, dict) or set(doc) != {
            "store_id", "generation", "scope_digest", "revision", "token",
        }:
            raise CodecError("invalid_submission_page", "submission page cursor fields are invalid")
        if doc.get("store_id") != manifest["store_id"] or doc.get("generation") != manifest["generation"]:
            raise CodecError("submission_store_snapshot_changed", "submission page belongs to another store generation")
        wanted_scope = self._cursor_scope_digest(owner, supervisor_id, environment)
        if doc.get("scope_digest") != wanted_scope:
            raise CodecError("submission_store_snapshot_changed", "submission page belongs to another authorization scope")
        revision = doc.get("revision")
        if not isinstance(revision, int) or isinstance(revision, bool) or revision < 0:
            raise CodecError("invalid_submission_page", "submission page revision is invalid")
        return self._validate_page_token(doc.get("token")), revision

    @staticmethod
    def _validate_page_token(token: object) -> str:
        if not isinstance(token, str):
            raise CodecError("invalid_submission_page", "submission page token is invalid")
        if not token:
            return token
        parts = token.split("/")
        if not (
            len(parts) == 2 and len(parts[0]) == 2
            and all(ch in "0123456789abcdef" for ch in parts[0])
            and len(parts[1]) == 69 and parts[1].endswith(".json")
            and all(ch in "0123456789abcdef" for ch in parts[1][:-5])
        ):
            raise CodecError("invalid_submission_page", "submission page token is invalid")
        return token

    @staticmethod
    def _index_limit(binding: dict) -> int:
        # Exact canonical bytes plus a safety byte, derived from the actual
        # maximum key and namespace binding rather than a fixed 2048 ceiling.
        return len(json.dumps(binding, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8")) + 1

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
        if self._read_regular(self.archive_path, self._MAX_ARCHIVE_LEGACY_BYTES, missing=True) is not None:
            return True
        if self._read_regular(self._legacy_path, self._MAX_LEGACY_BYTES, missing=True) is not None:
            raise CodecError("submission_store_migration_incomplete", "canonical authority is absent but a legacy recovery source exists")
        if self._read_regular(self._legacy_archive_path, self._MAX_LEGACY_BYTES, missing=True) is not None:
            raise CodecError("submission_store_migration_incomplete", "canonical authority is absent but legacy archive recovery exists")
        if self._read_regular(self._migration_tx_path, self._MAX_TRANSACTION_BYTES, missing=True) is not None:
            raise CodecError("submission_store_migration_incomplete", "submission migration transaction is incomplete")
        return False

    def migrate(self) -> dict:
        """Offline quiesced cutover command; returns the complete committed manifest."""
        with _store_lock(self.path):
            return self._ensure_manifest()

    def inspect_entry_unlocked(self, domain_key: str) -> dict | None:
        """Read one recognized exact entry without creating or migrating storage."""
        domain_key = str(domain_key)
        self._key_bytes(domain_key)
        raw_authority = self._read_regular(self.path, self._MAX_LEGACY_BYTES, missing=True)
        if raw_authority is None:
            self.authority_present()
            return None
        authority = self._parse(raw_authority, "corrupt_submission_store")
        if isinstance(authority, dict) and set(authority) == {"entries"}:
            try:
                info = os.lstat(self.path)
            except OSError:
                raise CodecError("unreadable_submission_store", "legacy submission store cannot be inspected") from None
            if info.st_uid != os.geteuid():
                raise CodecError("unsafe_submission_store", "legacy migration source is owned by a foreign identity")
            entries = self._validate_aggregate(raw_authority)
            entry = entries.get(domain_key)
            return dict(entry) if isinstance(entry, dict) else None
        self._private_regular(self.path)
        if not isinstance(authority, dict):
            raise CodecError("corrupt_submission_store_manifest", "submission store manifest is corrupt")
        if len(raw_authority) > self._MAX_MANIFEST_BYTES:
            raise CodecError("corrupt_submission_store_manifest", "submission store manifest exceeds its byte bound")
        schema = authority.get("schema")
        if schema not in (self._LEGACY_MANIFEST_SCHEMA, self._MANIFEST_SCHEMA):
            code = "submission_store_schema_migration_required" if schema != self._MANIFEST_SCHEMA else "corrupt_submission_store_manifest"
            raise CodecError(code, "submission store manifest is unsupported or corrupt")
        entries_name = authority.get("entries_dir")
        if not isinstance(entries_name, str) or not entries_name or Path(entries_name).name != entries_name:
            raise CodecError("corrupt_submission_store_manifest", "submission entry directory is unsafe")
        bound_v2 = False
        if schema == self._LEGACY_MANIFEST_SCHEMA:
            original_shape = {"schema", "generation", "entries_dir", "legacy_files"}
            bound_shape = {"schema", "store_id", "generation", "base_path", "entries_dir", "legacy_files"}
            if set(authority) not in (original_shape, bound_shape) or authority.get("generation") != 1:
                raise CodecError("corrupt_submission_store_manifest", "legacy submission manifest is unsupported")
            bound_v2 = set(authority) == bound_shape
            if bound_v2:
                self._validate_manifest_binding(authority)
            else:
                self._validate_manifest_legacy_facts(authority)
        else:
            expected = {"schema", "store_id", "generation", "base_path", "entries_dir", "legacy_files"}
            if set(authority) != expected:
                raise CodecError("corrupt_submission_store_manifest", "submission store manifest is corrupt")
            self._validate_manifest_binding(authority)

        root = self.path.with_name(entries_name)
        self._safe_dir_info(root)
        if schema == self._MANIFEST_SCHEMA:
            self._safe_dir_info(root / "index")
        name = self._entry_name(domain_key)
        shard_name = name[:2]
        entry_path = root / shard_name / name
        index_root = root / "index"
        if os.path.lexists(entry_path.parent):
            self._safe_dir_info(entry_path.parent)
        entry_exists = os.path.lexists(entry_path)
        index_path = index_root / shard_name / (name[:-5] + ".idx")
        if os.path.lexists(index_path.parent):
            self._safe_dir_info(index_path.parent)
        index_exists = os.path.lexists(index_path)
        if not entry_exists:
            if index_exists:
                raise CodecError("missing_submission_entry", f"exact submission file is missing: {name}")
            return None
        self._private_regular(entry_path)
        raw_entry = self._read_regular(entry_path, self._MAX_ENTRY_FILE_BYTES, missing=False) or b""
        envelope = self._parse(raw_entry, "corrupt_submission_entry")
        bound_shape = schema == self._MANIFEST_SCHEMA or bound_v2
        expected_keys = (
            {"schema", "domain_key", "entry", "store_id", "generation", "base_path", "entry_path", "shard"}
            if bound_shape else {"schema", "domain_key", "entry"}
        )
        if not isinstance(envelope, dict) or set(envelope) != expected_keys or envelope.get("schema") != self._ENTRY_SCHEMA:
            raise CodecError("corrupt_submission_entry", "submission entry envelope is corrupt")
        if envelope.get("domain_key") != domain_key:
            raise CodecError("submission_entry_identity_mismatch", "submission entry does not bind its exact domain key")
        if bound_shape:
            expected_path = Path(authority["base_path"]).with_name(entries_name) / shard_name / name
            expected_binding = {
                "store_id": authority["store_id"], "generation": authority["generation"],
                "base_path": authority["base_path"], "entry_path": str(expected_path), "shard": shard_name,
            }
            if any(envelope.get(field) != expected_binding[field] for field in expected_binding):
                raise CodecError("submission_entry_namespace_mismatch", "submission entry belongs to a foreign store or path")
            if schema == self._MANIFEST_SCHEMA and index_exists:
                index_limit = self._index_limit({"schema": self._ENTRY_SCHEMA, "domain_key": domain_key, **expected_binding})
                raw_index = self._read_regular(index_path, index_limit, missing=False) or b""
                self._private_regular(index_path)
                index = self._parse(raw_index, "corrupt_submission_entry_index")
                wanted_index = {"schema": self._ENTRY_SCHEMA, "domain_key": domain_key, **expected_binding}
                if index != wanted_index:
                    raise CodecError("submission_entry_index_mismatch", "submission membership index has a foreign or changed binding")
        return self._validate_entry(envelope.get("entry"))

    def inspect_entry(self, domain_key: str) -> dict | None:
        """Public no-migration exact-entry inspection for admission pre-CAS proof."""
        return self.inspect_entry_unlocked(domain_key)

    def get_unlocked(self, domain_key: str) -> dict | None:
        self._ensure_manifest()
        return self._read_entry_unlocked(str(domain_key))

    def get(self, domain_key: str) -> dict | None:
        with _store_lock(self.path):
            return self.get_unlocked(domain_key)

    def _write_entry(self, domain_key: str, entry: dict, *, migration: bool = False, manifest: dict | None = None) -> None:
        self._ensure_entries_dir(cleanup=not migration)
        self._ensure_shard(domain_key)
        checked = self._validate_entry(dict(entry))
        active_manifest = manifest
        if active_manifest is None:
            active_manifest = self._read_manifest() or self._ensure_manifest()
        path = self._entry_path(domain_key)
        index_path = self._index_path(domain_key)
        self._safe_dir(index_path.parent, cleanup=not migration)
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
        binding = self._entry_binding(domain_key, path, active_manifest)
        envelope = {**binding, "entry": checked}
        if not migration:
            self._advance_mutation_revision()
        entry_bytes = json.dumps(checked, sort_keys=True, indent=2, ensure_ascii=False).encode("utf-8")
        if len(entry_bytes) > self._MAX_ENTRY_BYTES:
            raise CodecError("store_capacity_exceeded", "logical submission entry exceeds its exact byte limit")
        self._atomic_json(path, envelope, self._MAX_ENTRY_FILE_BYTES, sync_parent=not migration)
        self._atomic_json(index_path, binding, self._index_limit(binding), sync_parent=not migration, sync_file=not migration)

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
        stored_idem = str(cur.get("idempotency_key") or "").strip()
        decision = decide_admission_step({
            "state": "rejected", "stored_spec_sha256": stored_sha,
            "stored_work_id": str(cur.get("work_id") or ""), "event": "stored_observation",
            "expected_idempotency_key": incoming["idempotency_key"] or stored_idem,
            "stored_error_code": str(cur.get("error_code") or "rejected").strip(),
            "lookup_status": "not_requested", "lookup_idempotency_key": "",
            "work_id": "", "found_spec_sha256": "", "lookup_error_code": "",
        }, binary=self.binary, expected_sha256=self.expected_sha256)
        mismatch = ""
        if stored_sha and wanted_sha and stored_sha != wanted_sha:
            proof = decide_admission_step({
                "state": "admitted", "stored_spec_sha256": stored_sha,
                "stored_work_id": "", "event": "submit_retry",
                "incoming_spec_sha256": wanted_sha,
            }, binary=self.binary, expected_sha256=self.expected_sha256)
            mismatch = str(proof.get("error_code") or "spec_digest_mismatch")
        elif incoming["idempotency_key"] and stored_idem and incoming["idempotency_key"] != stored_idem:
            proof = decide_admission_step({
                "state": "indeterminate", "stored_spec_sha256": stored_sha,
                "stored_work_id": "", "event": "stored_observation",
                "expected_idempotency_key": stored_idem,
                "stored_error_code": "", "lookup_status": "admitted",
                "lookup_idempotency_key": incoming["idempotency_key"],
                "work_id": "terminal-replay-probe", "found_spec_sha256": stored_sha,
                "lookup_error_code": "",
            }, binary=self.binary, expected_sha256=self.expected_sha256)
            mismatch = str(proof.get("error_code") or "idempotency_key_mismatch")
        else:
            for field, wanted in incoming.items():
                stored = str(cur.get(field) or "").strip()
                if wanted and stored and wanted != stored:
                    mismatch = field + "_mismatch"
                    break
        if mismatch:
            decision["error_code"] = mismatch
        # Keep a terminal replay-shaped API response; the authoritative terminal
        # decision and all digest/key mismatches above come from the compiled kernel.
        decision["action"] = "reject"
        decision["preserved_existing"] = True
        return decision

    def step(self, domain_key: str, spec_sha256: str, event: str, *, exact_identity: dict | None = None, allow_legacy_upgrade: bool = False, **event_fields) -> dict:
        domain_key = str(domain_key)
        with _store_lock(self.path):
            self._ensure_manifest()
            current = self._read_entry_unlocked(domain_key)
            if current is not None and current.get("state") == "rejected":
                return self._existing_rejection_reply(current, spec_sha256, exact_identity)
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
        owner, worker, supervisor_id, environment = (str(value or "").strip() for value in (owner, worker, supervisor_id, environment))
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
        # Normalize exactly once and use the same values for this single locked
        # CAS and commit.  No preflight values can drift before publication.
        domain_key, wid, idem, sha = (str(value or "").strip() for value in (domain_key, work_id, idempotency_key, spec_sha256))
        owner, worker, supervisor_id, environment = (str(value or "").strip() for value in (owner, worker, supervisor_id, environment))
        if not wid or not idem or len(sha) != 64 or not domain_key.endswith(":" + str(len(idem)) + ":" + idem):
            return {"ok": False, "created": False, "refusal": "incomplete_admission_binding"}
        with _store_lock(self.path):
            self._ensure_manifest()
            entry = self._read_entry_unlocked(domain_key)
            if not isinstance(entry, dict) or entry.get("state") != "admitted":
                return {"ok": False, "created": False, "refusal": "missing_submission_entry" if entry is None else "submission_not_admitted"}
            if str(entry.get("spec_sha256") or "").strip() != sha:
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
        idem = str(idempotency_key or "").strip()
        ack = str(settlement_ack or "").strip()
        expected_ack = "rejected:" + idem
        if not idem or ack != expected_ack:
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
            if stored_idem and stored_idem != idem:
                return False
            stored_code = str(entry.get("error_code") or "").strip()
            normalized_code = stored_code or "rejected"
            requested_code = str(error_code or "").strip() or normalized_code
            if normalized_code != requested_code:
                return False
            stored_ack = str(entry.get("settlement_ack") or "").strip()
            if stored_ack:
                if stored_ack != expected_ack:
                    raise CodecError("settlement_ack_conflict", "different immutable settlement acknowledgement is pending conflict")
                return True
            updated = dict(entry)
            updated["idempotency_key"] = idem
            updated["error_code"] = normalized_code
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
        """Bounded exact page with a generation and mutation fence in its cursor."""
        own, sup = str(owner or "").strip(), str(supervisor_id or "").strip()
        env = str(environment or "").strip()
        if not own or not sup:
            return {"by_worker": {}, "next_cursor": "", "truncated": False}
        if not isinstance(page_size, int) or isinstance(page_size, bool) or not 1 <= page_size <= self._MAX_PAGE_FILES:
            raise CodecError("invalid_submission_page", "submission page size is invalid")
        lock_context = contextlib.nullcontext() if _already_locked else _store_lock(self.path)
        with lock_context:
            manifest = self._ensure_manifest()
            start, fence_revision = self._decode_page_cursor(
                str(cursor or ""), manifest, owner=own, supervisor_id=sup, environment=env,
            )
            revision = self._mutation_revision()
            if fence_revision is not None and fence_revision != revision:
                raise CodecError("submission_store_snapshot_changed", "submission store changed between snapshot pages")
            index_root = self.entries_dir / "index"
            root_info = os.lstat(index_root)
            if not stat.S_ISDIR(root_info.st_mode) or stat.S_ISLNK(root_info.st_mode) or root_info.st_uid != os.geteuid():
                raise CodecError("unsafe_submission_store", "submission membership index directory is unsafe")
            self._cleanup_private_temps(index_root)
            started = time.monotonic()
            shard_names: set[str] = set()
            candidates: list[tuple[str, Path, Path]] = []
            known_bound_more = False
            examined = 0
            try:
                roots = ((index_root, "index"), (self.entries_dir, "entry"))
                for root, family in roots:
                    with os.scandir(root) as children:
                        for child in children:
                            if family == "entry" and child.name in ("index", self._revision_path.name):
                                continue
                            examined += 1
                            if not (len(child.name) == 2 and all(ch in "0123456789abcdef" for ch in child.name)):
                                raise CodecError("corrupt_submission_entry_index", "submission membership index has an invalid shard")
                            shard_names.add(child.name)
                            if examined > self._MAX_PAGE_FILES or time.monotonic() - started >= self._MAX_SCAN_SECONDS:
                                raise CodecError("submission_store_scan_bound", "submission index root scan exceeded its bound")
                start_shard = start[:2] if start else ""
                for shard_name in sorted(shard_names):
                    if start_shard and shard_name < start_shard:
                        continue
                    shard_tokens: set[str] = set()
                    for family, suffix, shard_path in (
                        ("index", ".idx", index_root / shard_name),
                        ("entry", ".json", self.entries_dir / shard_name),
                    ):
                        try:
                            info = os.lstat(shard_path)
                        except FileNotFoundError:
                            continue
                        if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode) or info.st_uid != os.geteuid():
                            raise CodecError("unsafe_submission_store", "submission membership shard is unsafe")
                        self._cleanup_private_temps(shard_path)
                        with os.scandir(shard_path) as files:
                            for item in files:
                                examined += 1
                                if examined > self._MAX_PAGE_SCAN_FILES:
                                    raise CodecError("submission_store_scan_bound", "submission page file scan exceeded its bound")
                                stem_len = 64
                                if not (len(item.name) == stem_len + len(suffix) and item.name.endswith(suffix) and all(ch in "0123456789abcdef" for ch in item.name[:-len(suffix)])):
                                    raise CodecError("corrupt_submission_entry_index", "submission membership has an invalid " + family + " candidate")
                                shard_tokens.add(shard_name + "/" + (item.name[:-len(suffix)] + ".json"))
                    ordered = sorted(token for token in shard_tokens if token > start)
                    consumed = 0
                    if len(shard_tokens) > self._MAX_HOT_SHARD_ENTRIES:
                        consumed = sum(token <= start for token in shard_tokens)
                        if consumed >= self._MAX_HOT_SHARD_ENTRIES:
                            raise CodecError("submission_store_scan_bound", "submission hot shard exceeds its known 8192-entry page limit")
                        allowance = self._MAX_HOT_SHARD_ENTRIES - consumed
                        if len(ordered) > allowance:
                            known_bound_more = True
                            ordered = ordered[:allowance]
                    needed = max(0, page_size + 1 - len(candidates))
                    for token in ordered[:needed]:
                        entry_name = token.split("/", 1)[1]
                        candidates.append((token, self.entries_dir / shard_name / entry_name, index_root / shard_name / (entry_name[:-5] + ".idx")))
                    if len(candidates) > page_size or known_bound_more:
                        break
            except OSError:
                raise CodecError("unreadable_submission_store", "submission directory cannot be enumerated safely") from None
            selected = candidates[:page_size]
            has_more = len(candidates) > page_size or known_bound_more
            by_worker: dict[str, list[dict]] = {}
            retained_bytes = 0
            next_token = start
            for token, entry_path, index_path in selected:
                # Conservative accounting includes the exact index and body
                # passed through the point read plus each byte that page code
                # itself parses.  It cannot grow toward a gigabyte under an
                # 8 MiB page label.
                try:
                    entry_info = os.lstat(entry_path)
                except FileNotFoundError:
                    raw_orphan_index = self._read_regular(index_path, self._MAX_ENTRY_BYTES, missing=True)
                    if raw_orphan_index is not None:
                        orphan = self._parse(raw_orphan_index, "corrupt_submission_entry_index")
                        if isinstance(orphan, dict) and isinstance(orphan.get("domain_key"), str):
                            if index_path != self._index_path(orphan["domain_key"]):
                                raise CodecError("submission_entry_index_mismatch", "submission index candidate is under a copied or foreign path") from None
                    raise CodecError("missing_submission_entry", "exact indexed submission entry is absent") from None
                if not stat.S_ISREG(entry_info.st_mode) or stat.S_ISLNK(entry_info.st_mode):
                    raise CodecError("unsafe_submission_store", "submission entry candidate is unsafe")
                self._private_regular(entry_path)
                raw_entry = self._read_regular(entry_path, self._MAX_ENTRY_FILE_BYTES, missing=False) or b""
                envelope = self._parse(raw_entry, "corrupt_submission_entry")
                if not isinstance(envelope, dict) or not isinstance(envelope.get("domain_key"), str):
                    raise CodecError("corrupt_submission_entry", "submission entry envelope is corrupt")
                domain_key = envelope["domain_key"]
                if entry_path != self._entry_path(domain_key):
                    raise CodecError("submission_entry_namespace_mismatch", "submission entry is under a copied or foreign path")
                index_limit = 6 * self._MAX_DOMAIN_KEY_BYTES + 6 * len(manifest["base_path"].encode("utf-8")) + 2048
                raw_index = self._read_regular(index_path, index_limit, missing=True) or b""
                if raw_index:
                    self._private_regular(index_path)
                    index = self._parse(raw_index, "corrupt_submission_entry_index")
                    if not isinstance(index, dict) or index.get("domain_key") != domain_key:
                        raise CodecError("corrupt_submission_entry_index", "submission membership index is corrupt")
                    if index_path != self._index_path(domain_key) or index_path.parent.name != index.get("shard"):
                        raise CodecError("submission_entry_index_mismatch", "submission index candidate is under a copied or foreign path")
                cost = len(raw_entry) + len(raw_index)
                if retained_bytes + cost > self._MAX_PAGE_BYTES:
                    if retained_bytes == 0:
                        raise CodecError("submission_store_page_bound", "one exact submission candidate exceeds the page byte bound")
                    has_more = True
                    break
                retained_bytes += cost
                expected_binding = self._entry_binding(domain_key, entry_path, manifest)
                if raw_index and index != expected_binding:
                    raise CodecError("submission_entry_index_mismatch", "submission membership index has a foreign or changed binding")
                expected_keys = {"schema", "domain_key", "entry", "store_id", "generation", "base_path", "entry_path", "shard"}
                if not isinstance(envelope, dict) or set(envelope) != expected_keys or envelope.get("schema") != self._ENTRY_SCHEMA:
                    raise CodecError("corrupt_submission_entry", "submission entry envelope is corrupt")
                if any(envelope.get(field) != expected_binding[field] for field in ("store_id", "generation", "base_path", "entry_path", "shard")):
                    raise CodecError("submission_entry_namespace_mismatch", "submission entry belongs to a foreign store or path")
                entry = self._validate_entry(envelope["entry"])
                if not raw_index:
                    self._atomic_json(index_path, expected_binding, self._index_limit(expected_binding))
                next_token = token
                if entry.get("state") != "rejected" or entry.get("owner") != own or entry.get("supervisor_id") != sup:
                    continue
                if env and entry.get("environment") != env:
                    continue
                worker = str(entry.get("worker") or "").strip()
                if not worker:
                    continue
                item = dict(entry)
                item["domain_key"] = domain_key
                by_worker.setdefault(worker, []).append(item)
            if has_more and not selected:
                raise CodecError("submission_store_scan_bound", "submission page cannot make cursor progress")
            next_cursor = self._encode_page_cursor(
                next_token, manifest, revision, owner=own, supervisor_id=sup, environment=env,
            )
            return {"by_worker": by_worker, "next_cursor": next_cursor, "truncated": bool(has_more)}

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
