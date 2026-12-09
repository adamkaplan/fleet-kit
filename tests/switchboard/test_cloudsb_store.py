"""Tests of fleetkit/switchboard/state_store.py (temp directories only)."""
import contextlib
import io
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from fleetkit.switchboard import state_store as cbs_mod  # noqa: E402


class cbs_TestSqliteStateStore(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "state.db"
        self.store = cbs_mod.SqliteStateStore(self.path)

    def test_put_get_versions(self):
        self.assertIsNone(self.store.get("a", "k"))
        self.assertEqual([self.store.put("a", "k", {"n": i}) for i in (1, 2, 3)], [1, 2, 3])
        self.assertEqual(self.store.get("a", "k"), ({"n": 3}, 3))

    def test_wrong_version_conflicts_and_keeps_value(self):
        self.store.put("a", "k", 1)
        with self.assertRaises(cbs_mod.VersionConflict):
            self.store.put("a", "k", 2, expected_version=5)
        self.assertEqual(self.store.get("a", "k"), (1, 1))
        self.assertEqual(self.store.put("a", "k", 2, expected_version=1), 2)

    def test_create_only(self):
        self.assertEqual(self.store.put("a", "k", 1, expected_version=0), 1)
        with self.assertRaises(cbs_mod.VersionConflict):
            self.store.put("a", "k", 2, expected_version=0)

    def test_delete(self):
        self.store.put("a", "k", 1)
        self.store.delete("a", "k")
        self.assertIsNone(self.store.get("a", "k"))
        self.store.delete("a", "k")

    def test_append_and_read_from(self):
        seqs = [self.store.append("a", {"i": i}) for i in range(4)]
        self.assertEqual(seqs, [1, 2, 3, 4])
        self.assertEqual(self.store.read_from("a", 2, 10), [(3, {"i": 2}), (4, {"i": 3})])
        self.assertEqual(len(self.store.read_from("a", 0, 2)), 2)

    def test_namespaces_isolated(self):
        self.store.put("a", "k", 1)
        self.store.put("b", "k", 2)
        self.assertEqual(self.store.append("a", "x"), 1)
        self.assertEqual(self.store.append("b", "y"), 1)
        self.assertEqual(self.store.get("a", "k")[0], 1)
        self.assertEqual(self.store.read_from("b", 0, 10), [(1, "y")])

    def test_non_json_raises_before_writing(self):
        with self.assertRaises(TypeError):
            self.store.put("a", "k", {"x": object()})
        with self.assertRaises(TypeError):
            self.store.append("a", object())
        self.assertIsNone(self.store.get("a", "k"))
        self.assertEqual(self.store.read_from("a", 0, 10), [])

    def test_second_store_sees_data(self):
        self.store.put("a", "k", [1])
        self.store.append("a", "r")
        other = cbs_mod.SqliteStateStore(self.path)
        self.assertEqual(other.get("a", "k"), ([1], 1))
        self.assertEqual(other.read_from("a", 0, 5), [(1, "r")])

    def test_threads_get_contiguous_sequences(self):
        got = []

        def run():
            got.extend(self.store.append("a", i) for i in range(25))
        threads = [threading.Thread(target=run) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(got), list(range(1, 101)))

    def _failing(self, table):
        """Make any INSERT into table raise: a trigger in the database."""
        self.store._db.execute("CREATE TRIGGER boom BEFORE INSERT ON %s BEGIN SELECT RAISE(ABORT, 'boom'); END" % table)

    def test_append_failure_rolls_back_and_propagates(self):
        self._failing("log")
        with self.assertRaises(sqlite3.Error) as ctx:
            self.store.append("a", "r")
        self.assertIn("boom", str(ctx.exception))
        self.assertFalse(self.store._db.in_transaction)

    def test_put_failure_rolls_back_and_propagates(self):
        self._failing("kv")
        with self.assertRaises(sqlite3.Error) as ctx:
            self.store.put("a", "k", 1)
        self.assertIn("boom", str(ctx.exception))
        self.assertFalse(self.store._db.in_transaction)

    @staticmethod
    def _raise_key_error():
        raise KeyError("original")

    def test_a_failed_rollback_is_reported_and_the_original_error_propagates(self):
        class Db:
            def execute(self, sql, *args):
                if sql == "ROLLBACK":
                    raise sqlite3.OperationalError("rollback broke")
                return None
        real, self.store._db = self.store._db, Db()
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(KeyError):
            self.store._write(self._raise_key_error)
        self.store._db = real
        self.assertIn("rollback broke", err.getvalue())


if __name__ == "__main__":
    unittest.main()
