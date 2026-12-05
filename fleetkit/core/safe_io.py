"""Bounded, symlink-refusing file reads and atomic private writes.

Replaces, in its strangler slice, the bin/ private-file writer `_write_private` of bin/cloud_worker.py (and the
bounded private reader `_read_private` beside it). Those helpers keep working, unchanged, until that slice lands with
parity tests (tests/switchboard/test_fleetkit_core.py already compares the writer's result). Consumers: see
docs/architecture.md.
"""
from __future__ import annotations

import os
import stat

_READ_FLAGS = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOFOLLOW", 0)
_WRITE_FLAGS = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0)


class SafeIOError(OSError):
    """A path was refused: a symlink, a non-regular file, or over the size limit."""


def read_bytes(path, limit: int) -> bytes:
    """At most `limit` bytes of a regular file; a larger file, a symlink, a FIFO or a directory is refused."""
    try:
        fd = os.open(str(path), _READ_FLAGS)
    except OSError as err:
        raise SafeIOError("cannot open %s: %s" % (path, err)) from None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise SafeIOError("%s is not a regular file" % (path,))
        data = os.read(fd, limit + 1)
        while data and len(data) <= limit:
            more = os.read(fd, limit + 1 - len(data))
            if not more:
                break
            data += more
    finally:
        os.close(fd)
    if len(data) > limit:
        raise SafeIOError("%s is larger than %d bytes" % (path, limit))
    return data


def read_text(path, limit: int = 1 << 20) -> str:
    return read_bytes(path, limit).decode("utf-8")


def atomic_write(path, data, mode: int = 0o600) -> None:
    """Write `data` (str or bytes) through a temp file in the same directory, fsync, then replace."""
    path = str(path)
    if os.path.islink(path):
        raise SafeIOError("%s is a symlink" % (path,))
    payload = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    temp = "%s.%d.tmp" % (path, os.getpid())
    try:
        fd = os.open(temp, _WRITE_FLAGS, mode)
    except OSError as err:
        raise SafeIOError("cannot create %s: %s" % (temp, err)) from None
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temp, mode)
        os.replace(temp, path)
    except BaseException:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise
