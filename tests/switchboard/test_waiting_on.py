"""waiting_on: subscribe/unsubscribe/list, strict validation, wake and clear, the file half, and the `waiting-on` command."""
import importlib.machinery
import importlib.util
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("waiting_on", REPO / "tools" / "waiting_on.py")
wo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(wo)

ISSUE = "issue:acme-org/widget-service#12"
OTHER = "issue:acme-org/widget-service#13"
PLATFORM = "platform:floor-controller"


def write_private(path, text):
    Path(path).write_text(text)
    os.chmod(path, 0o600)


class TestWaitingOn(unittest.TestCase):
    def test_add_list_remove(self):
        store = wo.subscribe(wo.subscribe({}, "w1", OTHER), "w1", ISSUE)
        self.assertEqual(wo.list_for(store, "w1"), [ISSUE, OTHER])
        self.assertEqual(wo.list_for(wo.unsubscribe(store, "w1", ISSUE), "w1"), [OTHER])
        self.assertEqual(wo.unsubscribe({}, "w1", ISSUE), {})
        self.assertEqual(wo.list_for(store, "w1"), [ISSUE, OTHER])   # the argument was not changed

    def test_duplicates_collapse(self):
        store = wo.subscribe(wo.subscribe({}, "w1", ISSUE), "w1", ISSUE)
        self.assertEqual(wo.list_for(store, "w1"), [ISSUE])

    def test_targets_are_strict(self):
        for bad in ["", "issue:o/r#", "issue:o/r#1 ", "issue:o/r#1\n", "issue:o/r#1; rm -rf /", "issue:o/r#$(id)", "platform:other",
                    "issue:o r/x#1", "http://x/y", None, 5, "issue:o/" + "r" * 200 + "#1"]:
            with self.assertRaises(ValueError, msg=repr(bad)):
                wo.subscribe({}, "w1", bad)

    def test_subscribers_are_strict(self):
        for bad in ["", "a b", "a/b", "x" * 65, "a;b", "$(id)", "a\n", None]:
            with self.assertRaises(ValueError, msg=repr(bad)):
                wo.subscribe({}, bad, ISSUE)

    def test_issue_closed_wakes_and_clears_idempotently(self):
        store = wo.subscribe(wo.subscribe(wo.subscribe({}, "b", ISSUE), "a", ISSUE), "c", OTHER)
        event = {"kind": "issue-closed", "target": ISSUE}
        woken, after = wo.subscribers_to_wake(store, event)
        self.assertEqual(woken, ["a", "b"])
        self.assertEqual(after, {"c": [OTHER]})
        self.assertEqual(wo.subscribers_to_wake(after, event), ([], after))
        self.assertEqual(len(store), 3)

    def test_platform_version_wakes_only_platform_subscribers(self):
        store = wo.subscribe(wo.subscribe({}, "p", PLATFORM), "i", ISSUE)
        woken, after = wo.subscribers_to_wake(store, {"kind": "platform-version", "target": PLATFORM, "version": "2"})
        self.assertEqual((woken, after), (["p"], {"i": [ISSUE]}))
        self.assertEqual(wo.subscribers_to_wake(store, {"kind": "issue-closed", "target": PLATFORM})[0], [])

    def test_unknown_events_wake_no_one(self):
        store = wo.subscribe({}, "p", PLATFORM)
        for event in (None, "x", {}, {"kind": "other", "target": PLATFORM}):
            self.assertEqual(wo.subscribers_to_wake(store, event), ([], store))

    def test_missing_corrupt_and_wrong_typed_files_read_as_empty(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "waiting-on.json")
            self.assertEqual(wo.load(path), {})
            for text in ("{not json", "[]", '"x"', '{"a": "str"}', '{"a b": ["%s"]}' % ISSUE, '{"a": [5]}'):
                Path(path).write_text(text)
                self.assertEqual(wo.load(path), {}, text)

    def test_a_write_never_replaces_a_file_that_could_not_be_read(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "waiting-on.json")
            Path(path).write_text("{not json")
            with self.assertRaises(ValueError):
                wo.run(d, ["add", "w1", ISSUE], write_private)
            self.assertEqual(Path(path).read_text(), "{not json")
            for text in ('{"w1": ["issue:o/r#1; id"], "w2": ["%s"]}' % ISSUE, '{"w 1": ["%s"]}' % ISSUE, '{"w1": "str"}'):
                Path(path).write_text(text)
                with self.assertRaises(ValueError, msg=text):
                    wo.run(d, ["add", "w3", OTHER], write_private)
                self.assertEqual(Path(path).read_text(), text)

    def test_save_is_private_and_leaves_no_temp_file(self):
        with tempfile.TemporaryDirectory() as d:
            loader = importlib.machinery.SourceFileLoader("sb_waiting_on", str(REPO / "bin" / "fleet-switchboard"))
            sb = importlib.util.module_from_spec(importlib.util.spec_from_loader("sb_waiting_on", loader))
            loader.exec_module(sb)
            path = os.path.join(d, "waiting-on.json")
            wo.save(path, {"a": [ISSUE]}, sb._write_private)
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
            self.assertEqual(os.listdir(d), ["waiting-on.json"])
            self.assertEqual(wo.load(path), {"a": [ISSUE]})


class TestWaitingOnCli(unittest.TestCase):
    def run_cli(self, home, *args):
        return subprocess.run([sys.executable, str(REPO / "bin" / "fleet-switchboard"), "waiting-on"] + list(args),
                              capture_output=True, text=True, timeout=120, env={"PATH": "/usr/bin:/bin", "HOME": home})

    def test_add_list_remove_and_exit_codes(self):
        with tempfile.TemporaryDirectory() as home:
            self.assertEqual(self.run_cli(home, "add", "w1", ISSUE).returncode, 0)
            out = self.run_cli(home, "list", "w1")
            self.assertEqual((out.returncode, out.stdout), (0, "w1 %s\n" % ISSUE))
            self.assertEqual(self.run_cli(home, "list").stdout, "w1 %s\n" % ISSUE)
            self.assertEqual(self.run_cli(home, "remove", "w1", ISSUE).returncode, 0)
            self.assertEqual(self.run_cli(home, "list").stdout, "")

    def test_bad_input_exits_1_with_one_line(self):
        with tempfile.TemporaryDirectory() as home:
            for args in (("add", "w1", "issue:o/r#1; id"), ("add", "bad name", ISSUE), ("add", "w1"), ("remove",)):
                out = self.run_cli(home, *args)
                self.assertEqual(out.returncode, 1, args)
                self.assertEqual(len(out.stderr.strip().splitlines()), 1, out.stderr)


CLOSED = {"kind": "issue-closed", "target": ISSUE}
VERSION = {"kind": "platform-version", "target": PLATFORM, "version": "1.2.3"}


class TestApplyEvent(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = self._tmp.name
        self.addCleanup(self._tmp.cleanup)
        self.path = os.path.join(self.dir, wo.FILE_NAME)
        self.sent = []

    def seed(self, store):
        wo.save(self.path, store, write_private)

    def apply(self, event, deliver=None):
        return wo.apply_event(self.dir, event, deliver or (lambda s, t: self.sent.append((s, t))), write_private)

    def test_wakes_and_clears_issue_subscriber_idempotent(self):
        self.seed({"w1": [ISSUE, OTHER], "w2": [OTHER]})
        self.assertEqual(self.apply(CLOSED), {"woken": ["w1"], "failed": []})
        self.assertEqual(self.sent, [("w1", "waiting_on: %s changed (closed); resume w1" % ISSUE)])
        self.assertEqual(wo.load(self.path), {"w1": [OTHER], "w2": [OTHER]})
        self.assertEqual(self.apply(CLOSED), {"woken": [], "failed": []})
        self.assertEqual(len(self.sent), 1)

    def test_platform_version_wakes_only_platform_subscribers(self):
        self.seed({"w1": [ISSUE], "w2": [PLATFORM]})
        self.assertEqual(self.apply(VERSION)["woken"], ["w2"])
        self.assertEqual(self.sent, [("w2", "waiting_on: %s changed (version 1.2.3); resume w2" % PLATFORM)])
        self.assertEqual(wo.load(self.path), {"w1": [ISSUE]})

    def test_failed_delivery_stays_subscribed_and_others_wake(self):
        self.seed({"w1": [ISSUE], "w2": [ISSUE]})

        def deliver(sub, text):
            if sub == "w1":
                raise RuntimeError("down")
            self.sent.append(sub)
        self.assertEqual(self.apply(CLOSED, deliver), {"woken": ["w2"], "failed": ["w1"]})
        self.assertEqual(wo.load(self.path), {"w1": [ISSUE]})

    def test_corrupt_store_is_refused_and_left_alone(self):
        Path(self.path).write_text("{not json")
        with self.assertRaises(ValueError):
            self.apply(CLOSED)
        self.assertEqual(Path(self.path).read_text(), "{not json")
        self.assertEqual(self.sent, [])

    def test_partly_invalid_store_is_not_rewritten(self):
        raw = json.dumps({"w1": [ISSUE], "bad name": [ISSUE]})
        Path(self.path).write_text(raw)
        with self.assertRaises(ValueError):
            self.apply(CLOSED)
        self.assertEqual(Path(self.path).read_text(), raw)

    def test_save_happens_before_delivery(self):
        self.seed({"w1": [ISSUE]})
        seen = []
        self.apply(CLOSED, lambda s, t: seen.append(wo.load(self.path)))
        self.assertEqual(seen, [{}])

    def test_bad_events_raise(self):
        for event in ({"kind": "x", "target": ISSUE}, {"kind": "issue-closed", "target": PLATFORM},
                      {"kind": "platform-version", "target": PLATFORM}, {"kind": "platform-version", "target": PLATFORM, "version": "a b"},
                      {"kind": "issue-closed", "target": "bad"}, []):
            with self.assertRaises(ValueError, msg=event):
                self.apply(event)


if __name__ == "__main__":
    unittest.main()
