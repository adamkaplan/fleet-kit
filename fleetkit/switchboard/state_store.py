"""Durable state store for the cloud switchboard: versioned key/value rows and per-namespace append logs in one SQLite file.
Reused: nothing. The repository has no SQLite helper (its other stores are JSON files written with `core.safe_io.atomic_write`).
New: this whole module; SQLite gives the transactions that a rename cannot (compare-and-set, contiguous sequence numbers)."""
import json
import sqlite3
import sys
import threading

__all__ = ["VersionConflict", "SqliteStateStore"]

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS kv (ns TEXT NOT NULL, k TEXT NOT NULL, v TEXT NOT NULL, ver INTEGER NOT NULL, PRIMARY KEY (ns, k))",
    "CREATE TABLE IF NOT EXISTS log (ns TEXT NOT NULL, seq INTEGER NOT NULL, rec TEXT NOT NULL, PRIMARY KEY (ns, seq))",
)


class VersionConflict(Exception):
    """The stored version is not the expected one."""


def _dump(value):
    """The JSON text of value; a non-JSON value raises TypeError (or ValueError for a cycle or NaN) before any write."""
    return json.dumps(value, allow_nan=False, sort_keys=True)


class SqliteStateStore:
    def __init__(self, path):
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), timeout=30, check_same_thread=False, isolation_level=None)
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            for statement in _SCHEMA:
                self._db.execute(statement)

    def _rollback(self):
        """Roll back; if the ROLLBACK itself fails, say so on stderr and let the caller's original exception propagate."""
        try:
            self._db.execute("ROLLBACK")
        except sqlite3.Error as err:
            sys.stderr.write("state_store: ROLLBACK failed (%s); the original error follows\n" % err)

    def _write(self, work):
        """Run work() in one immediate transaction: commit on success, roll back and re-raise the original error otherwise."""
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                result = work()
                self._db.execute("COMMIT")
                return result
            except BaseException:
                self._rollback()
                raise

    def get(self, ns, key):
        with self._lock:
            row = self._db.execute("SELECT v, ver FROM kv WHERE ns=? AND k=?", (ns, key)).fetchone()
        return None if row is None else (json.loads(row[0]), row[1])

    def put(self, ns, key, value, expected_version=None):
        text = _dump(value)

        def work():
            row = self._db.execute("SELECT ver FROM kv WHERE ns=? AND k=?", (ns, key)).fetchone()
            current = 0 if row is None else row[0]
            if expected_version is not None and expected_version != current:
                raise VersionConflict("%s/%s: expected version %s, found %s" % (ns, key, expected_version, current))
            self._db.execute("INSERT OR REPLACE INTO kv (ns, k, v, ver) VALUES (?, ?, ?, ?)", (ns, key, text, current + 1))
            return current + 1
        return self._write(work)

    def delete(self, ns, key):
        self._write(lambda: self._db.execute("DELETE FROM kv WHERE ns=? AND k=?", (ns, key)))

    def append(self, ns, record):
        text = _dump(record)

        def work():
            last = self._db.execute("SELECT MAX(seq) FROM log WHERE ns=?", (ns,)).fetchone()[0] or 0
            self._db.execute("INSERT INTO log (ns, seq, rec) VALUES (?, ?, ?)", (ns, last + 1, text))
            return last + 1
        return self._write(work)

    def read_from(self, ns, seq, limit):
        """Up to limit (seq, record) pairs with a sequence number greater than seq, in order."""
        with self._lock:
            rows = self._db.execute("SELECT seq, rec FROM log WHERE ns=? AND seq>? ORDER BY seq LIMIT ?", (ns, seq, limit)).fetchall()
        return [(n, json.loads(text)) for n, text in rows]
