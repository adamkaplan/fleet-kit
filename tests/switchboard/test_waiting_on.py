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
            state_dir = Path(home) / ".local" / "state" / "fleet-switchboard"
            state_dir.mkdir(parents=True, exist_ok=True)
            (state_dir / "registry.json").write_text(json.dumps({"entries": {"w1": {"session": "ses_w1", "role": "orchestrator"}}}))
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

    def test_crash_between_save_and_deliver_recovers_once_without_losing_wake(self):
        self.seed({"w1": [ISSUE]})

        class _SimulatedCrash(BaseException):
            pass

        def crash_before_send(sub, text):
            # waiting-on.json is already cleared, pending file must hold the wake for recovery
            self.assertEqual(wo.load(self.path), {})
            raise _SimulatedCrash("power loss")

        with self.assertRaises(_SimulatedCrash):
            self.apply(CLOSED, crash_before_send)
        self.assertEqual(wo.load(self.path), {})
        # On restart, draining pending wakes delivers the wake exactly once
        res = wo.drain_pending_wakes(self.dir, lambda s, t, dedup_key="": self.sent.append((s, t, dedup_key)), write_private)
        self.assertEqual(res["woken"], ["w1"])
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0][0], "w1")
        self.assertTrue(self.sent[0][2].startswith("waiting-on:"))
        # Second drain is a no-op
        res2 = wo.drain_pending_wakes(self.dir, lambda s, t, dedup_key="": self.sent.append((s, t, dedup_key)), write_private)
        self.assertEqual(res2["woken"], [])
        self.assertEqual(len(self.sent), 1)

    def test_second_wait_on_same_issue_gets_distinct_dedup_key(self):
        keys = []
        self.seed({"w1": [ISSUE]})
        self.apply(CLOSED, lambda s, t, dedup_key="": keys.append(dedup_key))
        # Re-subscribe to same issue after reopen and close again -> must get a fresh dedup_key
        self.seed({"w1": [ISSUE]})
        self.apply(CLOSED, lambda s, t, dedup_key="": keys.append(dedup_key))
        self.assertEqual(len(keys), 2)
        self.assertNotEqual(keys[0], keys[1])

    def test_damaged_pending_file_is_refused_and_never_overwritten(self):
        self.seed({"w1": [ISSUE]})
        pending_path = os.path.join(self.dir, wo.PENDING_FILE_NAME)
        Path(pending_path).write_text("{damaged json")
        with self.assertRaises(ValueError):
            wo.drain_pending_wakes(self.dir, lambda s, t, dedup_key="": self.sent.append((s, t)), write_private)
        self.assertEqual(Path(pending_path).read_text(), "{damaged json")
        with self.assertRaises(ValueError):
            self.apply(CLOSED)
        self.assertEqual(Path(pending_path).read_text(), "{damaged json")


class TestWaitingOnServiceIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        loader = importlib.machinery.SourceFileLoader("sb_wo_int", str(REPO / "bin" / "fleet-switchboard"))
        spec = importlib.util.spec_from_loader("sb_wo_int", loader)
        cls.sb = importlib.util.module_from_spec(spec)
        loader.exec_module(cls.sb)

    def test_cli_add_refuses_unknown_subscriber_and_accepts_known(self):
        with tempfile.TemporaryDirectory() as home:
            env = {"PATH": "/usr/bin:/bin", "HOME": home}
            out = subprocess.run(
                [sys.executable, str(REPO / "bin" / "fleet-switchboard"), "waiting-on", "add", "ghost-unknown", ISSUE],
                capture_output=True, text=True, timeout=60, env=env,
            )
            self.assertEqual(out.returncode, 1, out.stderr)
            self.assertIn("unknown", out.stderr.lower())
            # Register known agent w1 in state/registry.json -> add succeeds
            state_dir = Path(home) / ".local" / "state" / "fleet-switchboard"
            state_dir.mkdir(parents=True, exist_ok=True)
            (state_dir / "registry.json").write_text(json.dumps({"entries": {"w1": {"session": "ses_1", "role": "orchestrator"}}}))
            ok = subprocess.run(
                [sys.executable, str(REPO / "bin" / "fleet-switchboard"), "waiting-on", "add", "w1", ISSUE],
                capture_output=True, text=True, timeout=60, env=env,
            )
            self.assertEqual(ok.returncode, 0, ok.stderr)

    def test_poll_reads_once_per_issue_wakes_on_closed_and_ignores_errors(self):
        with tempfile.TemporaryDirectory() as d:
            wo.save(os.path.join(d, wo.FILE_NAME), {"w1": [ISSUE], "w2": [ISSUE], "w3": [OTHER]}, write_private)
            reads = []
            sent = []

            class _FakeHub:
                def __init__(self, responses):
                    self.responses = responses

                def _read_one(self, repo, path, now, fresh=False):
                    reads.append((repo, path))
                    val = self.responses[(repo, path)]
                    if isinstance(val, Exception):
                        raise val
                    return val

            class _FakeAgent:
                def __init__(self, name):
                    self.name = name

            class _FakeEngine:
                def __init__(self, hub):
                    self.state_dir = Path(d)
                    self.hub = hub
                    self.intents = None
                    self.discovery = type("D", (), {"agents": {"w1": _FakeAgent("w1"), "w2": _FakeAgent("w2"), "w3": _FakeAgent("w3")}, "problems": []})()
                    self.audit = None
                    self.config = {}

                def send(self, sender, recipient, text, issue=None, repo=None, dedup_key=None):
                    sent.append((recipient, text, dedup_key))
                    return {"sent": True}

            # Pass 1: #12 open, #13 rate-limited error -> 0 wakes, 1 read per issue
            eng1 = _FakeEngine(_FakeHub({
                ("acme-org/widget-service", "issues/12"): {"state": "open"},
                ("acme-org/widget-service", "issues/13"): RuntimeError("rate limited"),
            }))
            missing1 = self.sb.waiting_on_pass(eng1, 1000.0)
            self.assertEqual(missing1, [])
            self.assertEqual(sorted(reads), [("acme-org/widget-service", "issues/12"), ("acme-org/widget-service", "issues/13")])
            self.assertEqual(sent, [])
            self.assertEqual(wo.load(os.path.join(d, wo.FILE_NAME)), {"w1": [ISSUE], "w2": [ISSUE], "w3": [OTHER]})

            # Pass 2 (>= 5m later): #12 closed, #13 unreadable ({}) -> w1 & w2 woken once each, #12 read once, #13 stays subscribed
            reads.clear()
            eng2 = _FakeEngine(_FakeHub({
                ("acme-org/widget-service", "issues/12"): {"state": "closed"},
                ("acme-org/widget-service", "issues/13"): {},
            }))
            self.sb.waiting_on_pass(eng2, 1305.0)
            self.assertEqual(sorted(reads), [("acme-org/widget-service", "issues/12"), ("acme-org/widget-service", "issues/13")])
            self.assertEqual([s[0] for s in sent], ["w1", "w2"])
            self.assertEqual(wo.load(os.path.join(d, wo.FILE_NAME)), {"w3": [OTHER]})

            # Pass 3 (>= 5m later): #12 no longer read; #13 closed -> w3 woken once
            reads.clear()
            eng3 = _FakeEngine(_FakeHub({("acme-org/widget-service", "issues/13"): {"state": "closed"}}))
            self.sb.waiting_on_pass(eng3, 1610.0)
            self.assertEqual(reads, [("acme-org/widget-service", "issues/13")])
            self.assertEqual([s[0] for s in sent], ["w1", "w2", "w3"])
            self.assertEqual(wo.load(os.path.join(d, wo.FILE_NAME)), {})

    def test_disappeared_waiter_emits_one_human_decision_and_no_cos_message(self):
        with tempfile.TemporaryDirectory() as d:
            wo.save(os.path.join(d, wo.FILE_NAME), {"w-gone": [ISSUE]}, write_private)
            sent = []

            class _FakeHub:
                def _read_one(self, repo, path, now, fresh=False):
                    return {"state": "open"}

            class _FakeEngine:
                def __init__(self):
                    self.state_dir = Path(d)
                    self.hub = _FakeHub()
                    self.intents = None
                    self.discovery = type("D", (), {"agents": {}, "problems": []})()
                    self.audit = None
                    self.config = {}

                def send(self, sender, recipient, text, issue=None, repo=None, dedup_key=None):
                    sent.append((recipient, text))
                    return {"sent": True}

            eng = _FakeEngine()
            # Unregistered/retired waiter: grace period (< 30m) -> no alarm yet
            self.assertEqual(self.sb.waiting_on_pass(eng, 1000.0), [])
            # After 30m -> one visible human decision entry, 0 cos messages
            missing = self.sb.waiting_on_pass(eng, 2801.0)
            self.assertEqual(len(missing), 1)
            self.assertEqual(missing[0]["tier"], "human")
            self.assertEqual(missing[0]["agent"], "w-gone")
            self.assertEqual(missing[0]["id"], "waiting-on:w-gone")
            self.assertEqual(sent, [])

    def test_registered_quiet_post_with_open_issue_never_alarms_even_after_24h(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "registry.json").write_text(json.dumps({"entries": {"quiet-post": {"session": "ses_q"}}}))
            wo.save(os.path.join(d, wo.FILE_NAME), {"quiet-post": [ISSUE]}, write_private)

            class _FakeHub:
                def _read_one(self, repo, path, now, fresh=False):
                    return {"state": "open"}

            class _FakeEngine:
                def __init__(self):
                    self.state_dir = Path(d)
                    self.hub = _FakeHub()
                    self.intents = None
                    self.discovery = type("D", (), {"agents": {}, "problems": []})()
                    self.audit = None
                    self.config = {}

                def send(self, sender, recipient, text, issue=None, repo=None, dedup_key=None):
                    return {"sent": False}

            eng = _FakeEngine()
            self.assertEqual(self.sb.waiting_on_pass(eng, 1000.0), [])
            # 24 hours later (86400s): still registered & not retired, issue still open -> NO entry at all!
            self.assertEqual(self.sb.waiting_on_pass(eng, 1000.0 + 86400.0), [])

    def test_pending_wake_after_crash_with_empty_store_alarms_after_30min(self):
        with tempfile.TemporaryDirectory() as d:
            # waiting-on.json is empty (cleared before crash), waiting-on-pending.json holds the unsent wake
            wo.save(os.path.join(d, wo.FILE_NAME), {}, write_private)
            wo.save_pending(
                os.path.join(d, wo.PENDING_FILE_NAME),
                {"waiting-on:deadbeef0123456789abcdef": {"subscriber": "w-lost", "event": CLOSED}},
                write_private,
            )

            class _FakeEngine:
                def __init__(self):
                    self.state_dir = Path(d)
                    self.hub = None
                    self.intents = None
                    self.discovery = type("D", (), {"agents": {}, "problems": []})()
                    self.audit = None
                    self.config = {}

                def send(self, sender, recipient, text, issue=None, repo=None, dedup_key=None):
                    return {"sent": False, "action": "hold"}

            eng = _FakeEngine()
            self.assertEqual(self.sb.waiting_on_pass(eng, 1000.0), [])
            self.assertEqual(self.sb.waiting_on_pass(eng, 2700.0), [])
            m = self.sb.waiting_on_pass(eng, 2801.0)
            self.assertEqual(len(m), 1)
            self.assertEqual(m[0]["tier"], "human")
            self.assertEqual(m[0]["agent"], "w-lost")
            self.assertEqual(m[0]["id"], "waiting-on:w-lost")

    def test_incomplete_discovery_logs_once_per_episode(self):
        with tempfile.TemporaryDirectory() as d:
            wo.save(os.path.join(d, wo.FILE_NAME), {"w1": [ISSUE]}, write_private)
            notes = []

            class _FakeHub:
                def _read_one(self, repo, path, now, fresh=False):
                    return {"state": "open"}

            class _EpEngine:
                def __init__(self):
                    self.state_dir = Path(d)
                    self.hub = _FakeHub()
                    self.intents = None
                    self.discovery = type("D", (), {"agents": {}, "problems": ["herdr down"]})()
                    self.audit = None
                    self.config = {}

                def _note(self, event, subject, detail):
                    notes.append(event)

                def send(self, sender, recipient, text, issue=None, repo=None, dedup_key=None):
                    return {"sent": False}

            eng = _EpEngine()
            self.sb.waiting_on_pass(eng, 1000.0)
            self.sb.waiting_on_pass(eng, 1005.0)
            self.sb.waiting_on_pass(eng, 1010.0)
            # Logged ONLY ONCE across 3 consecutive failing passes
            self.assertEqual(notes.count("waiting_on.incomplete_discovery"), 1)
            # Discovery recovers -> episode clears; next outage logs once again
            eng.discovery = type("D", (), {"agents": {"w1": object()}, "problems": []})()
            self.sb.waiting_on_pass(eng, 1015.0)
            eng.discovery = type("D", (), {"agents": {}, "problems": ["herdr down again"]})()
            self.sb.waiting_on_pass(eng, 1020.0)
            self.assertEqual(notes.count("waiting_on.incomplete_discovery"), 2)

    def test_question_d_launch_refuses_second_session_while_same_name_alive(self):
        with tempfile.TemporaryDirectory() as d:
            class _LiveAgent:
                headless = True
                pane = "pane-1"

            class _FakeEngine:
                state_dir = Path(d)
                config = {}

                def now(self):
                    return 1000.0

                def discover(self, now):
                    return type("D", (), {"agents": {"caretaker-live": _LiveAgent()}})()

            with self.assertRaises(self.sb.LaunchError) as ctx_h:
                self.sb.launch_headless(_FakeEngine(), "caretaker-live", "orchestrator", d)
            self.assertIn("already exists", str(ctx_h.exception))
            with self.assertRaises(self.sb.LaunchError) as ctx_t:
                self.sb.launch_agent(_FakeEngine(), "caretaker-live", "orchestrator", d, "ws-1")
            self.assertIn("already runs", str(ctx_t.exception))

    def test_poll_interval_5min_throttle_also_after_error_and_dedup_conflict_not_delivered(self):
        with tempfile.TemporaryDirectory() as d:
            wo.save(os.path.join(d, wo.FILE_NAME), {"w1": [ISSUE]}, write_private)
            reads = []
            send_results = [{"sent": False, "action": "dedup_conflict"}, {"sent": True}]

            class _FakeHub:
                def __init__(self):
                    self.mode = "error"

                def _read_one(self, repo, path, now, fresh=False):
                    reads.append((repo, path, fresh, now))
                    if self.mode == "error":
                        raise RuntimeError("rate limited")
                    return {"state": "closed"}

            class _FakeAgent:
                pass

            class _FakeEngine:
                def __init__(self, hub):
                    self.state_dir = Path(d)
                    self.hub = hub
                    self.intents = None
                    self.discovery = type("D", (), {"agents": {"w1": _FakeAgent()}, "problems": []})()
                    self.audit = None
                    self.config = {}

                def send(self, sender, recipient, text, issue=None, repo=None, dedup_key=None):
                    return send_results.pop(0)

            hub = _FakeHub()
            eng = _FakeEngine(hub)
            # t=1000: read fails -> throttled for 5 minutes (300s)
            self.sb.waiting_on_pass(eng, 1000.0)
            self.assertEqual(len(reads), 1)
            self.assertIs(reads[0][2], False)  # fresh=False uses cache
            # t=1100 (< 300s later): must NOT read GitHub again
            self.sb.waiting_on_pass(eng, 1100.0)
            self.assertEqual(len(reads), 1)
            # t=1301 (>= 300s later): reads again, sees closed, send returns dedup_conflict -> NOT counted as delivered!
            hub.mode = "closed"
            self.sb.waiting_on_pass(eng, 1301.0)
            self.assertEqual(len(reads), 2)
            self.assertEqual(wo.load(os.path.join(d, wo.FILE_NAME)), {"w1": [ISSUE]})
            # t=1602 (>= 300s later): send succeeds -> cleared
            self.sb.waiting_on_pass(eng, 1602.0)
            self.assertEqual(wo.load(os.path.join(d, wo.FILE_NAME)), {})

    def test_dead_waiter_still_in_registry_30min_grace_and_stable_since(self):
        with tempfile.TemporaryDirectory() as d:
            # w-dead is still in registry.json, but NOT in live discovery.agents
            Path(d, "registry.json").write_text(json.dumps({"entries": {"w-dead": {"session": "ses_dead"}}}))
            wo.save(os.path.join(d, wo.FILE_NAME), {"w-dead": [ISSUE]}, write_private)

            class _FakeHub:
                def _read_one(self, repo, path, now, fresh=False):
                    return {"state": "closed"}

            class _FakeEngine:
                def __init__(self):
                    self.state_dir = Path(d)
                    self.hub = _FakeHub()
                    self.intents = None
                    self.discovery = type("D", (), {"agents": {}, "problems": []})()
                    self.audit = None
                    self.config = {}

                def send(self, sender, recipient, text, issue=None, repo=None, dedup_key=None):
                    return {"sent": False, "action": "hold"}

            eng = _FakeEngine()
            # t=1000: dead waiter cannot be reached -> no alarm yet (30-min grace for successor)
            m0 = self.sb.waiting_on_pass(eng, 1000.0)
            self.assertEqual(m0, [])
            # t=2700 (28.3m < 30m): still in grace period -> no alarm yet
            m1 = self.sb.waiting_on_pass(eng, 2700.0)
            self.assertEqual(m1, [])
            # t=2801 (>= 30m): one visible human decision entry with stable `since` == iso(1000.0)
            m2 = self.sb.waiting_on_pass(eng, 2801.0)
            self.assertEqual(len(m2), 1)
            self.assertEqual(m2[0]["tier"], "human")
            self.assertEqual(m2[0]["agent"], "w-dead")
            since_first = m2[0]["since"]
            # t=3500: `since` MUST stay identical (no churn in decisions.json)
            m3 = self.sb.waiting_on_pass(eng, 3500.0)
            self.assertEqual(len(m3), 1)
            self.assertEqual(m3[0]["since"], since_first)

    def test_incomplete_discovery_or_corrupt_store_emits_no_false_alarm(self):
        with tempfile.TemporaryDirectory() as d:
            wo.save(os.path.join(d, wo.FILE_NAME), {"w1": [ISSUE]}, write_private)

            class _FakeHub:
                def _read_one(self, repo, path, now, fresh=False):
                    return {"state": "open"}

            class _IncompleteEngine:
                def __init__(self):
                    self.state_dir = Path(d)
                    self.hub = _FakeHub()
                    self.intents = None
                    self.discovery = type("D", (), {"agents": {}, "problems": ["herdr unreachable"]})()
                    self.audit = None
                    self.config = {}

                def send(self, sender, recipient, text, issue=None, repo=None, dedup_key=None):
                    return {"sent": False}

            # Discovery has problems -> must skip missing-waiter alarm (0 false alarms!)
            self.assertEqual(self.sb.waiting_on_pass(_IncompleteEngine(), 5000.0), [])
            # Corrupt waiting-on.json -> must not alarm or overwrite
            Path(d, wo.FILE_NAME).write_text("{corrupt")
            self.assertEqual(self.sb.waiting_on_pass(_IncompleteEngine(), 6000.0), [])
            self.assertEqual(Path(d, wo.FILE_NAME).read_text(), "{corrupt")

    def test_known_waiting_on_subscribers_excludes_retired_agent(self):
        with tempfile.TemporaryDirectory() as d:
            reg = self.sb.load_module("registry")
            reg.upsert(d, "w-live", {"session": "ses_live", "role": "orchestrator"})
            reg.upsert(d, "w-ret", {"session": "ses_ret", "role": "orchestrator"})
            reg.retire(d, "w-ret", "test", "finished", session="ses_ret")
            known = self.sb.known_waiting_on_subscribers(Path(d))
            self.assertIn("w-live", known)
            self.assertNotIn("w-ret", known)

    def test_waiting_on_pass_surfaces_retired_waiter_after_grace(self):
        with tempfile.TemporaryDirectory() as d:
            reg = self.sb.load_module("registry")
            reg.upsert(d, "w-live", {"session": "ses_live", "role": "orchestrator"})
            reg.upsert(d, "w-ret", {"session": "ses_ret", "role": "orchestrator"})
            reg.retire(d, "w-ret", "test", "finished", session="ses_ret")
            wo.save(os.path.join(d, wo.FILE_NAME), {"w-live": [ISSUE], "w-ret": [ISSUE]}, write_private)

            class _OpenHub:
                def _read_one(self, repo, path, now, fresh=False):
                    return {"state": "open"}

            class _FakeEngine:
                def __init__(self):
                    self.state_dir = Path(d)
                    self.hub = _OpenHub()
                    self.intents = None
                    self.discovery = type("D", (), {"agents": {}, "problems": []})()
                    self.audit = None
                    self.config = {}

                def send(self, sender, recipient, text, issue=None, repo=None, dedup_key=None):
                    return {"sent": False}

            eng = _FakeEngine()
            # During grace (<30m): no alarm for either
            self.assertEqual(self.sb.waiting_on_pass(eng, 1000.0), [])
            # After grace (>=30m): retired waiter surfaces, quiet live registered waiter stays silent
            entries = self.sb.waiting_on_pass(eng, 2801.0)
            self.assertEqual([e["agent"] for e in entries], ["w-ret"])
            self.assertEqual(entries[0]["tier"], "human")

    def test_herdr_unreachable_retired_counts_as_gone_and_undelivered_wake_says_state_unknown(self):
        """Red on a4594ccd: unreachable herdr must NOT disable waiting_on_pass:
        1) retired.json still counts as proven gone -> surfaces with restart hint after 30m.
        2) unretired waiter on OPEN issue stays silent (0 false alarms).
        3) undelivered closed-issue wake >30m for unretired waiter surfaces
           'could not be delivered ... state of the agent unknown' (never 'dead', no restart hint)."""
        with tempfile.TemporaryDirectory() as d:
            reg = self.sb.load_module("registry")
            reg.upsert(d, "w-open", {"session": "ses_open", "role": "orchestrator"})
            reg.upsert(d, "w-ret", {"session": "ses_ret", "role": "orchestrator"})
            reg.upsert(d, "w-wake", {"session": "ses_wake", "role": "orchestrator"})
            reg.retire(d, "w-ret", "test", "finished", session="ses_ret")
            issue_open = "issue:acme/api#10"
            issue_closed = "issue:acme/api#11"
            wo.save(
                os.path.join(d, wo.FILE_NAME),
                {"w-open": [issue_open], "w-ret": [issue_open], "w-wake": [issue_closed]},
                write_private,
            )

            class _Hub:
                def _read_one(self, repo, path, now, fresh=False):
                    return {"state": "closed"} if path.endswith("/11") else {"state": "open"}

            class _HerdrlessEngine:
                def __init__(self):
                    self.state_dir = Path(d)
                    self.hub = _Hub()
                    self.intents = None
                    self.discovery = type("D", (), {"agents": {}, "problems": ["herdr unreachable"]})()
                    self.audit = None
                    self.config = {}

                def send(self, sender, recipient, text, issue=None, repo=None, dedup_key=None):
                    return {"sent": False}

            eng = _HerdrlessEngine()
            # t=1000: within 30m grace -> no alarm yet
            self.assertEqual(self.sb.waiting_on_pass(eng, 1000.0), [])
            # t=2801 (>30m): w-ret (proven gone via retired.json) AND w-wake (undelivered wake) surface;
            # w-open (unretired, open issue) stays silent.
            entries = self.sb.waiting_on_pass(eng, 2801.0)
            by_agent = {e["agent"]: e for e in entries}
            self.assertEqual(sorted(by_agent), ["w-ret", "w-wake"])
            # w-ret: proven gone -> restart hint allowed
            self.assertIn("start post:", by_agent["w-ret"]["headline"])
            # w-wake: not proven gone -> "could not be delivered ... state of the agent unknown", NO "dead", NO restart hint
            h_wake = by_agent["w-wake"]["headline"]
            self.assertIn("could not be delivered", h_wake)
            self.assertIn("state of the agent unknown", h_wake)
            self.assertNotIn("dead", h_wake.lower())
            self.assertNotIn("start post:", h_wake)

    def test_herdr_unreachable_owed_cloud_result_says_state_unknown_unless_retired(self):
        """Red on a4594ccd: same guard for cloud job results in owed_duty_pass when herdr is unreachable."""
        with tempfile.TemporaryDirectory() as d:
            owed = self.sb.load_module("owed_items")
            reg = self.sb.load_module("registry")
            reg.upsert(d, "post-unk", {"session": "ses_unk", "role": "orchestrator"})
            reg.upsert(d, "post-ret", {"session": "ses_ret", "role": "orchestrator"})
            reg.retire(d, "post-ret", "test", "finished", session="ses_ret")
            owed.record_owed_item(
                d, "job:w-unk:res_1", post="post-unk", what="finished job w-unk",
                first_failed_at=1000, repo="acme/api", message="job w-unk finished",
            )
            owed.record_owed_item(
                d, "job:w-ret:res_2", post="post-ret", what="finished job w-ret",
                first_failed_at=1000, repo="acme/api", message="job w-ret finished",
            )

            class _HerdrlessEngine:
                def __init__(self):
                    self.state_dir = Path(d)
                    self.discovery = type("D", (), {"agents": {}, "problems": ["herdr unreachable"]})()
                    self.audit = None
                    self.config = {}

                def discover(self, now):
                    return self.discovery

                def send(self, sender, recipient, text, issue=None, repo=None, dedup_key=None):
                    return {"sent": False}

            eng = _HerdrlessEngine()
            entries = self.sb.owed_duty_pass(eng, 2801.0)
            by_agent = {e["agent"]: e for e in entries}
            self.assertEqual(sorted(by_agent), ["post-ret", "post-unk"])
            # post-unk: herdr unreachable, not retired -> state unknown, NO restart hint, NO "dead"
            h_unk = by_agent["post-unk"]["headline"]
            self.assertIn("could not be delivered", h_unk)
            self.assertIn("state of the agent unknown", h_unk)
            self.assertNotIn("dead", h_unk.lower())
            self.assertNotIn("start post:", h_unk)
            # post-ret: proven gone via retired.json -> restart hint included
            self.assertIn("start post:", by_agent["post-ret"]["headline"])


if __name__ == "__main__":
    unittest.main()
