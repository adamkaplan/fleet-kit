"""Durable state store for the cloud switchboard: versioned key/value records and numbered append logs in SQLite.

Reused: nothing. No sqlite or transaction helper exists in fleetkit, bin or tools today (checked by grep).
New: VersionConflict and SqliteStateStore (WAL mode, one connection guarded by a lock, JSON values only).
Stdlib only; no I/O at import time; values are never put in exception text.
"""
import json
import sqlite3
import threading


class VersionConflict(Exception):
    """The expected version does not match the stored one."""


def _encode(value):
    """JSON text of a value; a non-JSON value raises TypeError before anything is written."""
    try:
        return json.dumps(value, allow_nan=False)
    except ValueError:
        raise TypeError("value is not JSON")


class SqliteStateStore(object):
    def __init__(self, path):
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("CREATE TABLE IF NOT EXISTS kv (ns TEXT NOT NULL, k TEXT NOT NULL, "
                             "v TEXT NOT NULL, ver INTEGER NOT NULL, PRIMARY KEY (ns, k))")
            self._db.execute("CREATE TABLE IF NOT EXISTS log (ns TEXT NOT NULL, seq INTEGER NOT NULL, "
                             "rec TEXT NOT NULL, PRIMARY KEY (ns, seq))")

    def _rollback(self):
        """Roll back; a failing ROLLBACK is returned, never raised, so the original error propagates."""
        try:
            self._db.execute("ROLLBACK")
        except sqlite3.Error as err:
            return err
        return None

    def _txn(self, work):
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                result = work()
            except BaseException:
                self._rollback()
                raise
            try:
                self._db.execute("COMMIT")
            except BaseException:
                self._rollback()
                raise
            return result

    def get(self, ns, key):
        with self._lock:
            row = self._db.execute("SELECT v, ver FROM kv WHERE ns=? AND k=?", (ns, key)).fetchone()
        return None if row is None else (json.loads(row[0]), row[1])

    def put(self, ns, key, value, expected_version=None):
        text = _encode(value)

        def work():
            row = self._db.execute("SELECT ver FROM kv WHERE ns=? AND k=?", (ns, key)).fetchone()
            current = 0 if row is None else row[0]
            if expected_version is not None and expected_version != current:
                raise VersionConflict("version conflict")
            self._db.execute("INSERT OR REPLACE INTO kv (ns, k, v, ver) VALUES (?,?,?,?)",
                             (ns, key, text, current + 1))
            return current + 1
        return self._txn(work)

    def delete(self, ns, key):
        self._txn(lambda: self._db.execute("DELETE FROM kv WHERE ns=? AND k=?", (ns, key)))

    def append(self, ns, record):
        text = _encode(record)

        def work():
            row = self._db.execute("SELECT MAX(seq) FROM log WHERE ns=?", (ns,)).fetchone()
            seq = (row[0] or 0) + 1
            self._db.execute("INSERT INTO log (ns, seq, rec) VALUES (?,?,?)", (ns, seq, text))
            return seq
        return self._txn(work)

    def read_from(self, ns, seq, limit):
        with self._lock:
            rows = self._db.execute("SELECT seq, rec FROM log WHERE ns=? AND seq>=? ORDER BY seq LIMIT ?",
                                    (ns, seq, int(limit))).fetchall()
        return [(s, json.loads(r)) for s, r in rows]

    def close(self):
        with self._lock:
            self._db.close()
