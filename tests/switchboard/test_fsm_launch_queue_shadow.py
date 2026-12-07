"""The launch queue shadow hook: off by default, record-only, one shared live->table mapping (no World)."""
import contextlib
import importlib.util
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

fsq_REPO = Path(__file__).resolve().parents[2]
if str(fsq_REPO) not in sys.path:
    sys.path.insert(0, str(fsq_REPO))
from fleetkit.switchboard import launch_queue as fsq_LQ  # noqa: E402
from fleetkit.switchboard import launch_queue_shadow as fsq_SH  # noqa: E402

_spec = importlib.util.spec_from_file_location("fsq_generator", str(fsq_REPO / "tools" / "fsm_table_launch_queue.py"))
fsq_GEN = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fsq_GEN)
fsq_ON = {fsq_SH.FLAG: "1"}


def fsq_mutated():
    table = fsq_SH.launch_queue_table()
    return table.replace_cell("queued.false.false", "noteWaiting", ("launched.false.false", "listed"))


def fsq_run(env, state_dir, phases):
    """Notes through the real queue_note; (stderr text, status file text)."""
    err = io.StringIO()
    fsq_LQ.queue_append(Path(state_dir) / fsq_LQ.QUEUE_FILE, {"id": "q-1", "name": "widget-api", "lane": fsq_LQ.QUEUE_CLOUD_LANE})
    with contextlib.redirect_stderr(err):
        for phase in phases:
            fsq_LQ.queue_note(state_dir, "q-1", phase, 1000.0, env=env)
    return err.getvalue(), (Path(state_dir) / fsq_LQ.QUEUE_STATUS_FILE).read_text()


class fsq_TestLaunchQueueShadow(unittest.TestCase):
    def test_flag_unset_does_nothing_over_the_whole_input_space(self):
        calls = []
        for state in fsq_GEN.states():
            for event in fsq_GEN.EVENTS:
                for env in ({}, {fsq_SH.FLAG: ""}, {fsq_SH.FLAG: "0"}, None):
                    if env is None:
                        continue
                    self.assertIsNone(fsq_SH.launch_queue_shadow_check(env, state, event, ("stale", True, False), calls.append))
        self.assertEqual(calls, [])

    def test_flag_unset_queue_note_is_identical_and_silent(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            err_off, out_off = fsq_run({}, a, ["waiting", "launched"])
            err_on, out_on = fsq_run(fsq_ON, b, ["waiting", "launched"])
        self.assertEqual(err_off, "")
        self.assertEqual(err_on, "")
        self.assertEqual([json.loads(x)["state"] for x in out_off.split()], [json.loads(x)["state"] for x in out_on.split()])

    def test_consistent_inputs_record_nothing(self):
        got = []
        want = {(r[0], r[1]): r[2] for r in fsq_GEN.rows()}
        for state in fsq_GEN.states():
            for event in fsq_GEN.EVENTS:
                nxt = want[(fsq_GEN.state_name(state), event)]
                after = [s for s in fsq_GEN.states() if fsq_GEN.state_name(s) == nxt][0]
                live = event[4:].lower() if event.startswith("note") else event
                fsq_SH.launch_queue_shadow_check(fsq_ON, state, live, after, got.append)
        self.assertEqual(got, [])

    def test_a_mutated_copy_records_a_divergence_and_the_result_is_unchanged(self):
        got = []
        fsq_SH.launch_queue_shadow_check(fsq_ON, ("queued", False, False), "waiting", ("waiting", False, False), got.append, fsq_mutated())
        self.assertEqual(len(got), 1)
        self.assertEqual(set(got[0]), {"machine", "state", "event", "expected", "observed"})
        self.assertEqual((got[0]["expected"], got[0]["observed"]), ("launched.false.false", "waiting.false.false"))
        real = []
        fsq_SH.launch_queue_shadow_check(fsq_ON, ("queued", False, False), "waiting", ("waiting", False, False), real.append)
        self.assertEqual(real, [])

    def test_the_default_sink_is_one_prefixed_json_line_and_the_write_is_unchanged(self):
        original, fsq_SH._TABLE = fsq_SH._TABLE, fsq_mutated()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                err, out = fsq_run(fsq_ON, tmp, ["waiting"])
        finally:
            fsq_SH._TABLE = original
        lines = err.splitlines()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("fsm-shadow-divergence "))
        self.assertEqual(json.loads(lines[0].split(" ", 1)[1])["machine"], "launch_queue")
        self.assertEqual(json.loads(out)["state"], "waiting")

    def test_a_raising_sink_is_swallowed_at_the_site(self):
        original_table, original_sink = fsq_SH._TABLE, fsq_SH.default_sink
        fsq_SH._TABLE = fsq_mutated()

        def boom(record):
            raise RuntimeError("sink down")
        fsq_SH.default_sink = boom
        try:
            with tempfile.TemporaryDirectory() as tmp:
                err, out = fsq_run(fsq_ON, tmp, ["waiting"])
        finally:
            fsq_SH._TABLE, fsq_SH.default_sink = original_table, original_sink
        self.assertEqual(err.strip(), "fsm-shadow: RuntimeError: sink down")
        self.assertEqual(json.loads(out)["state"], "waiting")

    def test_generator_and_hook_share_the_mapping_by_identity(self):
        self.assertIs(fsq_GEN.state_name, fsq_LQ.abstract_state_name)
        self.assertIs(fsq_SH.LQ.abstract_event, fsq_LQ.abstract_event)
        self.assertIs(fsq_SH.LQ.abstract_state_name, fsq_GEN.LQ.abstract_state_name)
        self.assertEqual(fsq_GEN.EVENTS, tuple(fsq_LQ.abstract_event(e) for e in fsq_LQ.QUEUE_PLAIN_EVENTS + fsq_LQ.QUEUE_STATES))
