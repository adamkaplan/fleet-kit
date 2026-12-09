"""Contract tests of the SQLite state store (fleetkit/switchboard/state_store.py). Temp directories only."""
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from fleetkit.switchboard import state_store as cbs_mod  # noqa: E402


class cbs_TestSqliteStateStoreContract(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "state.db"
        self.s = cbs_mod.SqliteStateStore(self.path)
        self.addCleanup(self.s.close)

    def test_put_get_versions(self):
        self.assertIsNone(self.s.get("a", "k"))
        self.assertEqual([self.s.put("a", "k", {"n": i}) for i in (1, 2, 3)], [1, 2, 3])
        self.assertEqual(self.s.get("a", "k"), ({"n": 3}, 3))

    def test_wrong_version_conflicts_and_keeps_value(self):
        self.s.put("a", "k", 1)
        with self.assertRaises(cbs_mod.VersionConflict):
            self.s.put("a", "k", 2, expected_version=5)
        self.assertEqual(self.s.get("a", "k"), (1, 1))
        self.assertEqual(self.s.put("a", "k", 2, expected_version=1), 2)

    def test_create_only(self):
        self.assertEqual(self.s.put("a", "k", 1, expected_version=0), 1)
        with self.assertRaises(cbs_mod.VersionConflict):
            self.s.put("a", "k", 2, expected_version=0)

    def test_delete(self):
        self.s.put("a", "k", 1)
        self.s.delete("a", "k")
        self.assertIsNone(self.s.get("a", "k"))
        self.s.delete("a", "k")

    def test_append_and_read_order_and_isolation(self):
        self.assertEqual([self.s.append("x", {"i": i}) for i in range(3)], [1, 2, 3])
        self.assertEqual(self.s.append("y", "first"), 1)
        self.assertEqual(self.s.read_from("x", 2, 10), [(2, {"i": 1}), (3, {"i": 2})])
        self.assertEqual(self.s.read_from("x", 1, 1), [(1, {"i": 0})])
        self.assertEqual(self.s.read_from("y", 1, 10), [(1, "first")])
        self.s.put("x", "k", 1)
        self.assertIsNone(self.s.get("y", "k"))

    def test_non_json_raises_before_writing(self):
        with self.assertRaises(TypeError):
            self.s.put("a", "k", {"bad": object()})
        with self.assertRaises(TypeError):
            self.s.append("a", {1, 2})
        with self.assertRaises(TypeError):
            self.s.put("a", "k", float("nan"))
        self.assertIsNone(self.s.get("a", "k"))
        self.assertEqual(self.s.read_from("a", 0, 10), [])

    def test_durable_across_a_second_store(self):
        self.s.put("a", "k", [1], expected_version=0)
        self.s.append("a", "r")
        other = cbs_mod.SqliteStateStore(self.path)
        self.addCleanup(other.close)
        self.assertEqual(other.get("a", "k"), ([1], 1))
        self.assertEqual(other.read_from("a", 0, 10), [(1, "r")])

    def test_threads_get_unique_contiguous_seqs(self):
        got = []

        def run():
            for _ in range(25):
                got.append(self.s.append("t", "x"))
        threads = [threading.Thread(target=run) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(got), list(range(1, 101)))

    def _break_insert(self):
        real = self.s._db

        class Wrap(object):
            def execute(self, sql, *a):
                if sql.startswith("INSERT"):
                    raise RuntimeError("insert failed")
                return real.execute(sql, *a)

            def __getattr__(self, name):
                return getattr(real, name)
        self.s._db = Wrap()
        self.addCleanup(setattr, self.s, "_db", real)
        return real

    def test_put_rolls_back_and_reraises_original(self):
        real = self._break_insert()
        with self.assertRaises(RuntimeError):
            self.s.put("a", "k", 1)
        self.assertFalse(real.in_transaction)

    def test_append_rolls_back_and_reraises_original(self):
        real = self._break_insert()
        with self.assertRaises(RuntimeError):
            self.s.append("a", 1)
        self.assertFalse(real.in_transaction)

    def test_rollback_failure_does_not_mask_original(self):
        real = self.s._db

        class Wrap(object):
            def execute(self, sql, *a):
                if sql == "ROLLBACK":
                    raise cbs_mod.sqlite3.OperationalError("no transaction")
                if sql.startswith("INSERT"):
                    raise RuntimeError("insert failed")
                return real.execute(sql, *a)

            def __getattr__(self, name):
                return getattr(real, name)
        self.s._db = Wrap()
        self.addCleanup(setattr, self.s, "_db", real)
        with self.assertRaises(RuntimeError):
            self.s.append("a", 1)
        real.execute("ROLLBACK")

    def test_failed_commit_rolls_back_and_the_store_still_works(self):
        real = self.s._db

        class Wrap(object):
            fail = True

            def execute(self, sql, *a):
                if sql == "COMMIT" and Wrap.fail:
                    raise cbs_mod.sqlite3.OperationalError("busy")
                return real.execute(sql, *a)

            def __getattr__(self, name):
                return getattr(real, name)
        self.s._db = Wrap()
        with self.assertRaises(cbs_mod.sqlite3.OperationalError):
            self.s.put("a", "k", 1)
        self.assertFalse(real.in_transaction)
        Wrap.fail = False
        self.assertEqual(self.s.put("a", "k", 2), 1)
        self.assertEqual(self.s.get("a", "k"), (2, 1))
