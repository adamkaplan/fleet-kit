"""Test classes moved unchanged."""
import ast
import errno
import inspect
import json
import os
import re
import subprocess
import sys
import time
import unittest
from support.herdr_world import FakeHerdr, StandInPids, _MADE_UP_BLOCK, _MADE_UP_BY_TEST, _MADE_UP_GIVEN, _pid_alive, _pid_limit, made_up_pid
from support.loader import sb
from support.paths import REPO
from test_cases_07 import TestHeavySlots
from test_cases_141 import TestHeavyWatchdog   # named by a string in run_groups
from test_cases_23 import TestDeliver
from test_cases_27 import TestWorkerDelivery
from unittest import mock


class TestMadeUpPids(unittest.TestCase):
    """The helper of made-up process numbers (#886) and the tests that stand in for a process."""

    def test_s3_a_number_that_is_alive_is_never_returned_and_none_is_self_parent_or_live(self):
        child = subprocess.Popen(["sleep", "30"])
        self.addCleanup(child.wait)
        self.addCleanup(child.kill)   # cleanups run last-in first-out: kill first, then reap
        module, proofs, real = sys.modules["support.herdr_world"], {}, _pid_alive
        spy = lambda pid: proofs.__setitem__(pid, real(pid)) or proofs[pid]           # the proof the helper made for each number it looked at
        with mock.patch.object(module, "_MADE_UP_NEXT", [child.pid]), mock.patch.object(module, "_MADE_UP_GIVEN", set()), mock.patch.object(module, "_pid_alive", spy), \
                mock.patch.object(module, "_MADE_UP_BLOCK", [0]):
            numbers = [made_up_pid() for _ in range(50)]
        self.assertEqual(len(set(numbers)), 50)
        self.assertNotIn(child.pid, numbers)                          # the live number it started at is skipped
        self.assertTrue(proofs[child.pid])
        self.assertEqual([n for n in numbers if proofs.get(n) is not False or n in (os.getpid(), os.getppid(), child.pid)], [])

    def test_s3_the_helper_skips_every_number_the_proof_says_is_alive_even_the_one_it_would_start_at(self):
        with mock.patch.object(sys.modules["support.herdr_world"], "_MADE_UP_NEXT", [5000]), mock.patch.object(sys.modules["support.herdr_world"], "_MADE_UP_GIVEN", set()), \
                mock.patch.object(sys.modules["support.herdr_world"], "_pid_alive", lambda pid: pid in (5000, 5001, 5003)):
            got = [made_up_pid() for _ in range(3)]
        self.assertEqual(got, [5002, 5004, 5005])

    def test_s6_no_number_is_given_twice_in_a_hundred_and_a_restarted_base_does_not_repeat(self):
        numbers = [made_up_pid() for _ in range(100)]
        self.assertEqual(len(set(numbers)), 100)
        with mock.patch.object(sys.modules["support.herdr_world"], "_MADE_UP_NEXT", [numbers[0]]):
            self.assertNotIn(made_up_pid(), numbers)    # the base went back to the first number: it is not handed out again

    def test_the_table_gives_one_number_per_key_inside_a_test_and_other_numbers_to_other_tests(self):
        class Case(StandInPids):
            pass
        one, other = Case(), Case()
        self.assertEqual(one.px[4242], one.px[4242])
        self.assertNotEqual(one.px[4242], one.px[4243])
        self.assertNotEqual(one.px[4242], other.px[4242])

    def test_s2_the_guard_refuses_the_real_parent_and_this_process_and_signals_nothing(self):
        self.assertIn("this command or its parent", sb.daemon_pid_refusal(os.getppid()))
        self.assertIn("this command or its parent", sb.daemon_pid_refusal(os.getpid()))
        self.assertIsNone(sb.daemon_pid_refusal(made_up_pid()))

    def test_the_liveness_proof_pins_every_answer_of_the_system(self):
        module = sys.modules["support.herdr_world"]
        for error, alive in ((ProcessLookupError(), False), (PermissionError(), True), (OSError(errno.EIO, "x"), True)):
            with self.subTest(error=type(error).__name__), mock.patch.object(os, "kill", side_effect=error):
                self.assertIs(module._pid_alive(5), alive)
        with mock.patch.object(os, "kill", return_value=None):
            self.assertTrue(module._pid_alive(5))

    def test_the_helper_never_returns_this_process_its_parent_or_its_grandparent(self):
        module = sys.modules["support.herdr_world"]
        first = [None]
        with mock.patch.object(module, "_MADE_UP_GIVEN", set()), mock.patch.object(module, "_pid_alive", lambda pid: False), mock.patch.object(module, "_MADE_UP_NEXT", [6000]):
            with mock.patch.object(module, "_ancestors", lambda: {6000, 6001, 6002}), mock.patch.object(os, "getppid", lambda: 6003), mock.patch.object(os, "getpid", lambda: 6004):
                got = [made_up_pid() for _ in range(3)]
        self.assertEqual(got, [6005, 6006, 6007])
        self.assertTrue({os.getpid(), os.getppid()} & set(module._ancestors()))

    # -- the completeness scan: no integer literal stands in for a process anywhere in this file but through the helper

    @staticmethod
    def pid_literals(source, skip=("TestMadeUpPids",)):
        """[(line, number, where)]: every integer literal above 1 in a position that names a process: a `pid=`, `ppid=`, `pgid=` or `*_pid=` keyword, a dict key
        of that kind, an assignment or default for a name of that kind, a comparison with one, and the first two numbers of a process-table row (a tuple of
        4 or 5 whose first two are integers, inside a list). A number from `self.px[...]`, the helper, is not a literal."""
        tree = ast.parse(source)
        parents = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
        skipped = {id(inner) for node in tree.body if isinstance(node, ast.ClassDef) and node.name in skip for inner in ast.walk(node)}
        isint = lambda n: isinstance(n, ast.Constant) and type(n.value) is int
        named = lambda name: any(name == k or name.endswith("_" + k) or name.startswith(k + "_") for k in ("pid", "ppid", "pgid", "pgrp"))
        hits = []

        def add(node, why):
            if isint(node) and node.value > 1 and id(node) not in skipped:
                hits.append((node.lineno, node.value, why))
        for node in ast.walk(tree):
            if isinstance(node, ast.keyword) and node.arg and named(node.arg):
                add(node.value, "keyword " + node.arg)
            elif isinstance(node, ast.Dict):
                for key, value in zip(node.keys, node.values):
                    if isinstance(key, ast.Constant) and isinstance(key.value, str) and named(key.value):
                        add(value, "dict " + key.value)
            elif isinstance(node, ast.Assign):
                for target in node.targets:
                    base = target.value if isinstance(target, ast.Subscript) else target
                    name = getattr(base, "attr", None) or getattr(base, "id", None)
                    if name and named(name):
                        add(node.value, "assign " + name)
                        for element in (node.value.elts if isinstance(node.value, (ast.List, ast.Tuple, ast.Set)) else []):
                            add(element, "assign " + name)
            elif isinstance(node, ast.arguments):
                for arg, default in zip(node.args[len(node.args) - len(node.defaults):], node.defaults):
                    if named(arg.arg):
                        add(default, "default " + arg.arg)
            elif isinstance(node, ast.Compare):
                sides = [node.left] + node.comparators
                if any(isinstance(side, ast.Name) and named(side.id) for side in sides):
                    for side in sides:
                        add(side, "compare")
            elif isinstance(node, ast.Tuple) and 4 <= len(node.elts) <= 5 and isinstance(parents.get(node), (ast.List, ast.ListComp)) \
                    and all(isint(e) or isinstance(e, (ast.Subscript, ast.Name, ast.Attribute, ast.Call)) for e in node.elts[:2]):
                add(node.elts[0], "row pid")
                add(node.elts[1], "row ppid")
                if isint(node.elts[2]):
                    add(node.elts[2], "row pgid")
        return sorted(set(hits))

    def test_no_integer_literal_stands_in_for_a_process_anywhere_in_the_test_file(self):
        self.assertEqual(sum((self.pid_literals(p.read_text()) for p in [REPO / "bin" / "test-switchboard", *sorted((REPO / "tests" / "switchboard").glob("test_*.py"))]), []), [])   # this file and the test files the classes moved to

    def test_the_scan_catches_each_position_a_hard_coded_number_can_take(self):
        mutants = ('rows = [(4001, 1, self.p, 7, "x")]', 'rows = [(self.px[1], 4001, self.p, 7)]', 'call(pid=4001)', 'call(shell_pid=4001)', 'x = {"pid": 4001}',
                   'self.job_pid = 4001', 'self.pid[0] = 4001', 'def f(pid=4001): pass', 'if pid != 4001: pass', 'self.alive_pid = [4001]')
        for source in mutants:
            with self.subTest(source=source):
                self.assertEqual([h[1] for h in self.pid_literals(source)], [4001])
        for clean in ('rows = [(self.px[4001], 1, self.p, 7)]', 'call(pid=self.px[4001])', 'x = {"pid": 1}', 'for mode in (1, 2, 3, 4): pass', 'self.assertEqual(got, (5, 6, 7, 9))'):
            with self.subTest(clean=clean):
                self.assertEqual(self.pid_literals(clean), [])

    @staticmethod
    def all_subclasses(base):
        found = []
        for cls in base.__subclasses__():
            found += [cls] + TestMadeUpPids.all_subclasses(cls)
        return list(dict.fromkeys(found))

    @staticmethod
    def stand_in_tests_of(cls):
        """The tests of `cls` that ask for a made-up number, found from the code: a test whose source, or the source of `setUp` or of a method of the class it
        calls (followed through, as far as it goes), mentions `self.px` or `made_up_pid`. A class whose `setUp` asks makes every test of it one."""
        def mentions(name, seen):
            if name in seen:
                return False
            seen.add(name)
            member = getattr(cls, name, None)
            if member is None or not callable(member):
                return False
            try:
                source = inspect.getsource(member)
            except (OSError, TypeError):
                return False
            if "self.px" in source or "made_up_pid" in source:
                return True
            return any(mentions(called, seen) for called in set(re.findall(r"self\.(\w+)\(", source)) if hasattr(cls, called))
        return [n for n in dir(cls) if n.startswith("test") and callable(getattr(cls, n)) and (mentions("setUp", set()) or mentions(n, {"setUp"}))]

    def stand_in_groups(self):
        this_file = sys.modules[__name__]
        real_parent = ("test_odd_file_names_in_the_state_directory_are_left_alone_and_never_stop_the_wrapper",)   # it uses the REAL parent as its live process
        return {cls.__name__: [n for n in self.stand_in_tests_of(cls) if n not in real_parent] for cls in self.all_subclasses(StandInPids)
                if cls is not TestMadeUpPids and cls.__module__ == this_file.__name__}

    def run_groups(self, groups, bases):
        """Each group with 4243 and 4242 as the real parent and grandparent, once per base. [(group, base, tests run, failures, numbers handed out, wrapped)]."""
        this_file, runs = sys.modules[__name__], []
        for group, names in groups.items():
            cls = getattr(this_file, group)
            for base in bases:
                suite, result = unittest.TestSuite(cls(n) for n in names), unittest.TestResult()   # a suite empties itself when it runs: one per base
                given = set(_MADE_UP_GIVEN)
                with mock.patch.object(os, "getppid", lambda: 4243), mock.patch.object(sys.modules["support.herdr_world"], "_ancestors", lambda: {os.getpid(), 4243, 4242}), \
                        mock.patch.object(sys.modules["support.herdr_world"], "_MADE_UP_NEXT", [base]):
                    suite.run(result)
                handed = sorted(_MADE_UP_GIVEN - given)
                runs.append((group, base, result.testsRun, [str(e[0]) for e in result.failures + result.errors], len(handed), bool(handed) and handed[0] < base))
        return runs

    def assert_wrapped(self, runs, groups):
        """The run from the top of the range happened and the helper wrapped in it, for every group that asked for more numbers than fit above the base."""
        top = _pid_limit() - 2
        for group, names in groups.items():
            mine = [r for r in runs if r[0] == group and r[1] == top]
            self.assertEqual(len(mine), 1, "no run from the top of the range for %s" % group)
            if mine[0][4] > 3:
                self.assertTrue(mine[0][5], "the helper asked for %d numbers from the top and never wrapped for %s" % (mine[0][4], group))
        self.assertTrue(any(r[5] for r in runs), "no group wrapped at all")

    def test_dropping_the_run_from_the_top_of_the_range_fails_the_wrap_assertion(self):
        groups = {"TestHeavyWatchdog": ["test_s10_only_the_group_or_tree_the_wrapper_started_is_signalled_never_another_process"]}   # it asks for more than 3 numbers
        with self.assertRaises(AssertionError):
            self.assert_wrapped(self.run_groups(groups, (4240,)), groups)                        # the mutant: only the low base
        self.assert_wrapped(self.run_groups(groups, (4240, _pid_limit() - 2)), groups)           # the real thing passes

    def test_the_fake_herdrs_pane_shell_number_is_made_up_from_either_end_of_the_range(self):
        module = sys.modules["support.herdr_world"]
        for base in (4240, _pid_limit() - 2):
            with mock.patch.object(module, "_MADE_UP_NEXT", [base]), mock.patch.object(module, "_ancestors", lambda: {os.getpid(), 4243, 4242}), \
                    mock.patch.object(os, "getppid", lambda: 4243):
                herdr = FakeHerdr(mock.Mock())
                self.assertEqual(herdr.shell_pid, herdr.shell_pid)
                self.assertNotIn(herdr.shell_pid, (os.getpid(), 4243, 4242))
                self.assertFalse(_pid_alive(herdr.shell_pid))

    def test_a_wrap_never_happens_inside_one_test_and_a_test_that_needs_more_numbers_than_fit_raises(self):
        module = sys.modules["support.herdr_world"]
        top = _pid_limit()
        with mock.patch.object(module, "_MADE_UP_GIVEN", set()), mock.patch.object(module, "_pid_alive", lambda pid: False), mock.patch.object(module, "_ancestors", lambda: set()), \
                mock.patch.object(module, "_MADE_UP_FRESH", [False]), mock.patch.object(module, "_MADE_UP_NEXT", [top - 1]):
            self.assertEqual([made_up_pid(), made_up_pid()], [top - 1, top])
            with self.assertRaises(AssertionError):
                made_up_pid()                                  # the next number would have to wrap: inside a test that is refused, never done

    def test_a_wrap_happens_between_tests_and_inside_each_test_the_numbers_ascend_from_any_base(self):
        module = sys.modules["support.herdr_world"]

        class Asks(unittest.TestCase):
            numbers = []

            def test_a(self):
                Asks.numbers.append([made_up_pid() for _ in range(5)])

            test_b = test_a

        for base in (4240, _pid_limit() - 2, _pid_limit() - 70, _pid_limit() - 63):
            Asks.numbers.clear()
            with mock.patch.object(module, "_MADE_UP_NEXT", [base]), mock.patch.object(module, "_ancestors", lambda: set()):
                result = unittest.TestResult()
                unittest.TestSuite([Asks("test_a"), Asks("test_b")]).run(result)
            with self.subTest(base=base):
                self.assertEqual([str(e[0]) for e in result.failures + result.errors], [])
                self.assertEqual(len(Asks.numbers), 2)
                for got in Asks.numbers:
                    self.assertEqual(got, sorted(got))
                    self.assertEqual(len(set(got)), 5)
                if base > _pid_limit() - _MADE_UP_BLOCK[0] - 1:
                    self.assertLess(Asks.numbers[0][0], base)   # it wrapped, and before the first number of the test

    def test_no_test_asks_for_more_numbers_than_the_reserve_and_the_hungriest_one_passes_from_any_base(self):
        """The reserve is at least what any test asks (checked over every request recorded so far, by any caller), and the test that asks for the most, run from
        bases inside and outside the last stretch of the range, passes: a test cannot run out of numbers because of where the machine's pids stand."""
        module = sys.modules["support.herdr_world"]
        for _ in range(100):
            made_up_pid()                                  # its own ask, so it never depends on which tests ran before it (alone, the registry holds just this)
        hungriest = max(_MADE_UP_BY_TEST, key=lambda test: len(_MADE_UP_BY_TEST[test]))
        self.assertLessEqual(len(_MADE_UP_BY_TEST[hungriest]), _MADE_UP_BLOCK[0], hungriest)
        name = "test_s6_no_number_is_given_twice_in_a_hundred_and_a_restarted_base_does_not_repeat"
        self.assertGreaterEqual(len(_MADE_UP_BY_TEST.get("%s.%s.%s" % (__name__, type(self).__name__, name), [0] * 100)), 100)
        for base in (200, _pid_limit() - 98, _pid_limit() - 68, _pid_limit() - 2, _pid_limit() - 1023, _pid_limit() - 1025):
            result = unittest.TestResult()
            with mock.patch.object(module, "_MADE_UP_NEXT", [base]):
                type(self)(name).run(result)
            with self.subTest(base=base):
                self.assertEqual([str(e[0]) for e in result.failures + result.errors], [])

    def test_every_test_that_has_asked_for_numbers_so_far_in_this_process_was_given_them_in_ascending_order(self):
        """Recorded WHERE THE HELPER IS CALLED, by any caller (a fixture, a fake, a mixin): the registry holds every test that asked, with its numbers."""
        for _ in range(5):
            made_up_pid()                                  # its own ask, so it never depends on which tests ran before it
        self.assertIn(self.id(), _MADE_UP_BY_TEST)
        self.assertEqual([test for test, got in _MADE_UP_BY_TEST.items() if got != sorted(got) or len(set(got)) != len(got)], [])

    def test_the_old_numbers_are_never_handed_out_when_they_are_the_parent_and_grandparent(self):
        module = sys.modules["support.herdr_world"]
        with mock.patch.object(os, "getppid", lambda: 4243), mock.patch.object(module, "_ancestors", lambda: {os.getpid(), 4243, 4242}), \
                mock.patch.object(module, "_MADE_UP_NEXT", [4240]), mock.patch.object(module, "_pid_alive", lambda pid: False):
            got = [made_up_pid() for _ in range(5)]
        self.assertFalse({4242, 4243} & set(got), got)


class TestHeavySlotsReadiness(StandInPids, TestHeavySlots):
    """#688: the readiness helper of TestHeavySlots. Its own checks run here (the inherited tests below are removed: they run once, in TestHeavySlots, and the three
    that failed in CI run again in TestHeavySlotsSlowStart)."""

    def test_the_helper_reads_the_holder_record_the_product_reads_and_the_class_has_no_bare_sleep_wait(self):
        helper = inspect.getsource(TestHeavySlots.ready_holders)
        self.assertIn("self.hs.holders(", helper)
        source = inspect.getsource(TestHeavySlots)
        self.assertEqual(source.count("            time.sleep("), 2, "only the two bounded waits (until, ready_holders) sleep: no test waits by a bare sleep")
        self.assertEqual(TestHeavySlots.READY_TRIES * TestHeavySlots.READY_PAUSE, 60.0)

    def test_a_holder_whose_lock_is_held_but_record_is_not_written_is_not_ready_and_a_never_ready_holder_fails_within_the_bound_naming_it(self):
        import fcntl
        state = self.state()
        fd = os.open(str(state / "heavy-slot-0.lock"), os.O_RDWR | os.O_CREAT, 0o600)   # held, with no record: what the product lists as '?'
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        self.assertEqual([h["name"] for h in self.hs.holders(state, 3)], ["?"])
        begun = time.time()
        with self.assertRaises(AssertionError) as caught:
            self.ready_holders(1, name="slow-one", seconds=1)
        self.assertLess(time.time() - begun, 10.0)
        self.assertIn("slow-one", str(caught.exception))
        self.assertIn("not ready", str(caught.exception))
        self.assertIn("'?'", str(caught.exception))
        os.ftruncate(fd, 0)
        os.write(fd, json.dumps({"name": "slow-one", "command": "sleep", "pid": 1, "since": time.time()}).encode())
        (entry,) = self.ready_holders(1, name="slow-one", seconds=1)
        self.assertEqual((entry["name"], entry["command"]), ("slow-one", "sleep"))

    def test_the_readiness_decision_is_the_final_record_not_the_lock_and_not_the_wrappers_first_record(self):
        """Deterministic: no process, no clock. The cases a lock-only (or first-record) readiness would accept and this one must not."""
        def held(name, command, pid):
            return {"slot": 0, "name": name, "command": command, "pid": pid, "since": 1}
        ready = self.holders_ready
        self.assertFalse(ready([held("?", "?", None)], 1, "the-coder", [self.px[100]]), "the lock is held, no record yet")
        self.assertFalse(ready([held("the-coder", "sleep", self.px[100])], 1, "the-coder", [self.px[100]]), "the wrapper's own first record: the second write (truncate, then the command's pid) is still to come")
        self.assertFalse(ready([held("?", "?", None)], 1, None, []), "a '?' holder is never ready, with or without a name asked for")
        self.assertFalse(ready([held("other", "sleep", self.px[200])], 1, "the-coder", [self.px[100]]), "the wrong holder")
        self.assertFalse(ready([], 1, "the-coder", [self.px[100]]), "no holder")
        self.assertFalse(ready([held("the-coder", "sleep", self.px[200]), held("?", "?", None)], 2, None, [self.px[100]]), "one of two is not ready")
        self.assertTrue(ready([held("the-coder", "sleep", self.px[200])], 1, "the-coder", [self.px[100]]), "the command's pid: the final record")

    def test_the_helper_waits_through_the_wrappers_first_record_until_the_second_is_written(self):
        """The product's own two records, in order and with a deterministic gap: the helper returns only after the second."""
        import fcntl
        state = self.state()
        fd = os.open(str(state / "heavy-slot-0.lock"), os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        self.hs._record(fd, "the-coder", self.px[100], "sleep", time.time())   # the wrapper's first record: pid 100 is the wrapper
        wrapper = mock.Mock(pid=self.px[100])
        with self.assertRaises(AssertionError) as caught:
            self.ready_holders(1, name="the-coder", seconds=0.5, wrappers=[wrapper])
        self.assertIn("not ready", str(caught.exception))
        self.hs._record(fd, "the-coder", self.px[200], "sleep", time.time())   # the second: the command's pid
        (entry,) = self.ready_holders(1, name="the-coder", seconds=0.5, wrappers=[wrapper])
        self.assertEqual(entry["pid"], self.px[200])


class TestDeliverWithTheMemoryOn(TestDeliver):
    """The delivery tests again, with the daemon's memory of its v2 reads ON (default 120 s): the decisions are the same."""
    V2_CACHE = 120


class TestWorkerDeliveryWithTheMemoryOn(TestWorkerDelivery):
    """Worker facts and their delivery again, with the memory on."""
    V2_CACHE = 120
