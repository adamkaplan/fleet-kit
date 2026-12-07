"""Record-only shadow of the generated launch queue table at `queue_note`, off unless FLEET_FSM_SHADOW_LAUNCH_QUEUE is truthy.

The live values are mapped to the table's names ONLY by the functions of fleetkit.switchboard.launch_queue (`abstract_event`,
`abstract_state_name`), which the table generator uses too. The table is looked up through the fleetkit.fsm engine in shadow mode
and a disagreement with the live new state goes to a sink. Nothing here changes behaviour or raises to the caller.
"""
from __future__ import annotations

import json
import os
import sys
from typing import Any, Callable, Optional

from fleetkit.fsm import Machine, Table
from fleetkit.fsm.engine import MODE_KEY
from fleetkit.fsm.tables import launch_queue as _spec
from fleetkit.switchboard import launch_queue as LQ

FLAG = "FLEET_FSM_SHADOW_LAUNCH_QUEUE"
MACHINE = "launch_queue"
TRUTHY = ("1", "true", "yes", "on")
_TABLE = None


def shadow_enabled(env: Any = None) -> bool:
    """True when `env` (default the process environment) has the flag truthy. Never raises."""
    try:
        env = os.environ if env is None else env
        value = env.get(FLAG)
        return isinstance(value, str) and value.strip().lower() in TRUTHY
    except Exception:
        return False


def launch_queue_table() -> Table:
    """The generated table as a fleetkit.fsm Table (built once)."""
    global _TABLE
    if _TABLE is None:
        states = sorted({row[0] for row in _spec.ROWS} | {row[2] for row in _spec.ROWS})
        events = sorted({row[1] for row in _spec.ROWS})
        _TABLE = Table(states, events, {(s, e): (n, o) for s, e, n, o in _spec.ROWS})
    return _TABLE


def default_sink(record: dict) -> None:
    print("fsm-shadow-divergence " + json.dumps(record, sort_keys=True), file=sys.stderr)


def launch_queue_shadow_check(env: Any, before: Any, event: str, after: Any, sink: Optional[Callable[[dict], Any]] = None,
                              table: Optional[Table] = None) -> None:
    """Record a divergence when the table's next state for (before, event) is not `after`.

    `before` and `after` are live (phase, cancelled, skipped) tuples, `event` a live op or status phase. Flag unset: returns at once."""
    if not shadow_enabled(env):
        return
    machine = Machine(table or launch_queue_table(), {MODE_KEY: "shadow"})
    state, name = LQ.abstract_state_name(before), LQ.abstract_event(event)
    got = machine.step(state, name)
    expected = getattr(got, "next_state", None)
    observed = LQ.abstract_state_name(after)
    if expected != observed:
        (sink or default_sink)({"machine": MACHINE, "state": state, "event": name, "expected": expected, "observed": observed})


def before(state_dir: Any, key: str, env: Any) -> Any:
    """The live state of the id before a note, or None when the flag is off or the id is unknown."""
    if not shadow_enabled(env):
        return None
    return LQ.queue_abstract_state(state_dir, key)


def after(prior: Any, state_dir: Any, key: str, phase: str, env: Any, sink: Optional[Callable[[dict], Any]] = None) -> None:
    if prior is None:
        return
    launch_queue_shadow_check(env, prior, phase, LQ.queue_abstract_state(state_dir, key), sink)
