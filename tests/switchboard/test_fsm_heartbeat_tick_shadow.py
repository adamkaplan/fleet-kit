"""The shadow hook of the heartbeat tick gate: off by default, record-only, never raises (no World)."""
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path

fsht_REPO = Path(__file__).resolve().parents[2]
if str(fsht_REPO) not in sys.path:
    sys.path.insert(0, str(fsht_REPO))
from fleetkit.floor import fsm_names as fsht_names  # noqa: E402
from fleetkit.floor import fsm_shadow as fsht_hook  # noqa: E402
from fleetkit.floor import tick as fsht_tick  # noqa: E402
import importlib.util as fsht_ilu  # noqa: E402

fsht_spec = fsht_ilu.spec_from_file_location("fsht_generator", str(fsht_REPO / "tools" / "fsm_table_heartbeat_tick.py"))
fsht_GEN = fsht_ilu.module_from_spec(fsht_spec)
fsht_spec.loader.exec_module(fsht_GEN)
fsht_ON = {fsht_hook.ENV_FLAG: "1"}


def fsht_inputs():
    """Every idle-ish state of the table's space crossed with the three gate events, as live inputs."""
    for state in fsht_GEN.states():
        if state[0] == "attempting":
            continue
        for event in ("due", "notDue", "paused"):
            pane = fsht_GEN._gated(fsht_GEN._pane(state), event)
            yield (pane, fsht_GEN.NOW, event == "paused")


def fsht_run(env, inputs, table=None, sink=None):
    got, err = [], io.StringIO()
    with contextlib.redirect_stderr(err):
        answer = fsht_hook.gate_shadowed(inputs[0], inputs[1], inputs[2], env, sink or got.append, table)
    return answer, got, err.getvalue()


class fsht_TestShadow(unittest.TestCase):
    def test_flag_unset_does_nothing_and_results_are_identical(self):
        for inputs in fsht_inputs():
            want = fsht_tick.gate(dict(inputs[0]), inputs[1], inputs[2])
            for env in ({}, {fsht_hook.ENV_FLAG: ""}, {fsht_hook.ENV_FLAG: "0"}, None):
                answer, got, err = fsht_run(env, inputs)
                self.assertEqual((answer, got, err), (want, [], ""))

    def test_consistent_inputs_record_nothing(self):
        for inputs in fsht_inputs():
            answer, got, err = fsht_run(fsht_ON, inputs)
            self.assertEqual((got, err), ([], ""), inputs)

    def test_a_mutated_table_records_a_divergence_and_the_live_result_is_unchanged(self):
        pane = {"next_due": 0}
        state, event = fsht_names.state_name(fsht_names.state_of(pane, 5.0)), "due"
        table = fsht_hook._table().replace_cell(state, event, (state, "paused"))
        answer, got, err = fsht_run(fsht_ON, (pane, 5.0, False), table)
        self.assertEqual(answer, fsht_tick.gate(pane, 5.0, False))
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0], {"machine": "heartbeat_tick", "state": state, "event": event, "expected": "paused",
                                  "observed": fsht_names.output_of_gate(None)})

    def test_a_raising_sink_is_swallowed(self):
        pane = {"next_due": 0}
        state = fsht_names.state_name(fsht_names.state_of(pane, 5.0))
        table = fsht_hook._table().replace_cell(state, "due", (state, "paused"))

        def boom(record):
            raise RuntimeError("sink down")
        answer, got, err = fsht_run(fsht_ON, (pane, 5.0, False), table, boom)
        self.assertIsNone(answer)
        self.assertIn("fsm-shadow: RuntimeError: sink down", err)

    def test_the_default_sink_writes_one_prefixed_json_line(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            fsht_hook.default_sink({"machine": "heartbeat_tick"})
        line = err.getvalue()
        self.assertTrue(line.startswith("fsm-shadow-divergence "))
        self.assertEqual(json.loads(line.split(" ", 1)[1]), {"machine": "heartbeat_tick"})
        self.assertEqual(line.count("\n"), 1)

    def test_the_generator_and_the_hook_use_the_same_mapping(self):
        self.assertIs(fsht_hook.names, fsht_names)
        self.assertIs(fsht_GEN.N, fsht_names)
        self.assertIs(fsht_GEN.state_name, fsht_names.state_name)
        self.assertIs(fsht_GEN._probe_attempting, fsht_names.probe_attempting)

    def test_a_pane_mid_attempt_is_skipped(self):
        pane = {"attempts": [{"status": fsht_names.probe_attempting()}]}
        self.assertEqual(fsht_run(fsht_ON, (pane, 5.0, False))[1:], ([], ""))


if __name__ == "__main__":
    unittest.main()
