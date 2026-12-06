"""The engine: Machine(table).step(state, event) -> Step or Refused, with a mode of off, shadow or enforce.

The mode is read from a mapping the caller passes (same idiom as fleetkit/fsm4/shadow.py). off does no work, shadow
returns the result and records a divergence dict through an injected sink and never raises, enforce raises the
caller's error class on a refusal. No I/O, no clock, no environment, no logging.
"""
from __future__ import annotations

from typing import Any, Callable, Mapping, NamedTuple, Optional

from .table import Table

MODES = ("off", "shadow", "enforce")
MODE_KEY = "FLEET_FSM_MODE"


class Step(NamedTuple):
    next_state: Any
    output: Any


class Refused(NamedTuple):
    reason: str
    state: Any = None
    event: Any = None


def read_mode(env: Any, key: str = MODE_KEY) -> str:
    """off unless the caller's mapping names a known mode under `key`. Never raises."""
    try:
        value = env.get(key) if hasattr(env, "get") and hasattr(env, "keys") else None
    except Exception:
        return "off"
    return value if isinstance(value, str) and value in MODES else "off"


class Machine:
    def __init__(self, table: Table, env: Optional[Mapping] = None, sink: Optional[Callable[[dict], Any]] = None,
                 error: type = RuntimeError, key: str = MODE_KEY):
        self.table, self.sink, self.error = table, sink, error
        self.errors = 0
        self.mode = read_mode(env, key) if env is not None else "off"

    def step(self, state: Any, event: Any):
        """Step or Refused: the pure transition, whatever the mode."""
        cell = self.table.lookup(state, event)
        if cell is None:
            return Refused("no transition for state %r on event %r" % (state, event), state, event)
        return Step(cell[0], cell[1])

    def run(self, state: Any, event: Any, observed: Any = None):
        """The moded entry. off: None, no work. shadow: the result; a divergence from `observed` (a Step, a Refused
        or None to skip the comparison) goes to the sink; never raises. enforce: the Step, or raises the error class."""
        if self.mode == "off":
            return None
        if self.mode == "enforce":
            return self._enforce(state, event)
        result = self.step(state, event)
        try:
            self._record(state, event, result, observed)
        except Exception as exc:
            self._report_error(exc)
        return result

    def _report_error(self, exc: Exception) -> None:
        """Leave a trace of a failed comparison or sink; if the sink itself fails, count it. Never raises."""
        self.errors += 1
        try:
            if self.sink is not None:
                self.sink({"kind": "fsm_shadow_error", "spec_hash": self.table.spec_hash, "error": type(exc).__name__})
        except Exception:
            pass

    def _enforce(self, state: Any, event: Any):
        result = self.step(state, event)
        if isinstance(result, Refused):
            raise self.error(result.reason)
        return result

    def _record(self, state: Any, event: Any, result: Any, observed: Any) -> None:
        if observed is None or self.sink is None or tuple(observed) == tuple(result):
            return
        self.sink({"kind": "fsm_divergence", "spec_hash": self.table.spec_hash, "state": repr(state),
                   "event": repr(event), "expected": repr(tuple(result)), "observed": repr(tuple(observed))})
