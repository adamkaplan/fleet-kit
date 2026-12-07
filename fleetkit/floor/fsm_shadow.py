"""Record-only shadow of the generated heartbeat_tick table at the pane gate of the tick (fk-fsm-shadow).

Off unless the caller's environment mapping has FLEET_FSM_SHADOW_HEARTBEAT_TICK == '1' (the convention of FLEET_FSM4_SHADOW). When on, the live inputs of
`gate` are mapped through fleetkit.floor.fsm_names (the one mapping, shared with the table generator), looked up in the
table through the fleetkit.fsm engine in shadow mode, and a divergence is handed to the sink. The result of the live
decision is never changed and nothing raises out of `gate_shadowed`. A pane that is mid-attempt is skipped: the table
refuses there by the abstraction's own contract, python's `gate` never does.
"""
from __future__ import annotations

import json
import sys

from fleetkit.floor import fsm_names as names
from fleetkit.floor import tick as T
from fleetkit.fsm import Machine, Table
from fleetkit.fsm4.shadow import shadow_enabled as _enabled
from fleetkit.fsm.tables import heartbeat_tick as _rows

__all__ = ["ENV_FLAG", "MACHINE", "default_sink", "gate_shadowed", "heartbeat_tick_shadow_check", "shadow_enabled"]

ENV_FLAG = "FLEET_FSM_SHADOW_HEARTBEAT_TICK"
MACHINE = "heartbeat_tick"


def shadow_enabled(env):
    """True only when the mapping has the flag == '1', as every shadow flag (the one reader is fsm4's). Never raises."""
    return _enabled(env, ENV_FLAG)


def default_sink(record):
    print("fsm-shadow-divergence " + json.dumps(record, sort_keys=True), file=sys.stderr)


def _table():
    delta = {(s, e): (n, o) for s, e, n, o in _rows.ROWS}
    return Table(sorted({s for s, _ in delta}), sorted({e for _, e in delta}), delta)


def heartbeat_tick_shadow_check(env, live_inputs, live_decision, sink, table=None):
    """Compare the table's output for `live_inputs` (pane_state, now, is_paused) with `live_decision` (the answer of
    `gate`). Returns None always; the flag unset returns at once. `table` is for tests (a mutated copy)."""
    if not shadow_enabled(env):
        return None
    pane, now, is_paused = live_inputs
    state = names.state_of(pane, now)
    if state[0] == "attempting":
        return None
    state_text, event = names.state_name(state), names.gate_event(pane, now, is_paused)
    machine = Machine(table if table is not None else _table(), {"FLEET_FSM_MODE": "shadow"})
    result = machine.run(state_text, event)
    expected = result.output if hasattr(result, "output") else None
    observed = names.output_of_gate(live_decision)
    if expected != observed:
        sink({"machine": MACHINE, "state": state_text, "event": event, "expected": expected, "observed": observed})
    return None


def gate_shadowed(pane_state, now, is_paused, env=None, sink=None, table=None):
    """`tick.gate` with the shadow check after it. The live answer is returned unchanged whatever the check does."""
    answer = T.gate(pane_state, now, is_paused)
    try:
        heartbeat_tick_shadow_check(env, (pane_state, now, is_paused), answer, sink or default_sink, table)
    except Exception as exc:
        try:
            print("fsm-shadow: %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        except Exception:
            pass
    return answer
