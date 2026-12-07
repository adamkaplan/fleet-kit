"""Shadow comparator for the FSM 4 governance engine (slice S3b). Layer fsm4: stdlib and fleetkit only.

Shadow mode only RECORDS: the sink receives divergence, unmapped and shadow-error records, never agreement. The engine's output is NEVER acted on: nothing here returns it for a caller to use, and a
divergence changes no behaviour of the host. The call sites in bin/ that will supply real observations come in a later
slice; until then this is an injectable library. The module does no I/O: no file, no environment, no clock of its own,
no logging. The caller passes the environment mapping, the sink (which owns JSON-line logging) and the clock.
"""
from __future__ import annotations

from typing import Any, Callable, NamedTuple, Optional, Tuple

from .model import encode_outputs, ledger_from_code, State
from .step import step

ENV_FLAG = "FLEET_FSM4_SHADOW"
OUTPUT_NAMES = ("result", "result_kind", "result_decision", "closed", "go", "budget_left", "n_decisions",
                "head_kind", "head_owner", "head_status", "d0_owner", "d0_status")
DIVERGENCE, UNMAPPED_INPUT, UNMAPPED_OBSERVATION = "fsm4_divergence", "fsm4_unmapped_input", "fsm4_unmapped_observation"


def shadow_enabled(env: Any, flag: str = ENV_FLAG) -> bool:
    """True only when the caller's mapping has `flag` (default FLEET_FSM4_SHADOW) == '1'. Default off; never raises.
    The one definition of an enabled shadow flag: the other shadow hooks pass their own flag name."""
    try:
        return bool(hasattr(env, "get") and hasattr(env, "keys") and env.get(flag) == "1")
    except Exception:
        return False


class Observation(NamedTuple):
    """What the existing governance operation did: inputs (closed, go, budget_left, ledger, cmd, arg) and the 12
    output integers it produced (None when the operation could not be mapped)."""
    label: str
    inputs: Tuple[int, ...]
    observed: Optional[Tuple[int, ...]]


class Divergence(NamedTuple):
    kind: str
    label: str
    inputs: Tuple[Any, ...]
    expected: Optional[Tuple[int, ...]]
    observed: Optional[Tuple[int, ...]]
    columns: Tuple[str, ...]
    at: Any = None

    def as_dict(self) -> dict:
        return {"kind": self.kind, "label": self.label, "inputs": [_plain(x) for x in self.inputs],
                "expected": None if self.expected is None else list(self.expected),
                "observed": None if self.observed is None else [_plain(x) for x in self.observed],
                "columns": list(self.columns), "at": self.at}


def _plain(x: Any) -> Any:
    return x if type(x) is int else repr(x)


def _differing(expected, observed) -> Tuple[str, ...]:
    return tuple(n for n, e, o in zip(OUTPUT_NAMES, expected, observed) if e != o)


def divergence_record(obs: Observation, expected, at: Any = None) -> dict:
    """The JSON-serialisable record of a disagreement between the engine (`expected`) and the observation."""
    observed = None if obs.observed is None else tuple(obs.observed)
    cols = OUTPUT_NAMES if observed is None else _differing(expected, observed)
    return Divergence(DIVERGENCE, str(obs.label), tuple(obs.inputs), tuple(expected), observed, cols, at).as_dict()


def _unmapped(kind: str, obs: Observation, at: Any = None) -> dict:
    inputs = tuple(obs.inputs) if isinstance(obs.inputs, (tuple, list)) else (obs.inputs,)
    observed = None if obs.observed is None else tuple(obs.observed)
    return Divergence(kind, str(obs.label), inputs, None, observed, (), at).as_dict()


def _expected(inputs):
    """The engine's 12 outputs for the inputs, or None when they are outside the engine's input space."""
    try:
        closed, go, budget, ledger, cmd, arg = inputs
        state = State(closed, go, budget, ledger_from_code(ledger))
        return encode_outputs(*step(state, cmd, arg))
    except Exception:
        return None


def compare(obs: Observation, at: Any = None) -> Optional[dict]:
    """None when the engine agrees with the observation, else a record. Never raises for bad input."""
    if not isinstance(obs.observed, (tuple, list)) or len(obs.observed) != len(OUTPUT_NAMES):
        return _unmapped(UNMAPPED_OBSERVATION, obs, at)
    expected = _expected(obs.inputs) if isinstance(obs.inputs, (tuple, list)) else None
    if expected is None:
        return _unmapped(UNMAPPED_INPUT, obs, at)
    if tuple(obs.observed) == expected:
        return None
    return divergence_record(obs, expected, at)


class ShadowRunner:
    """Runs the comparison when enabled and hands only disagreements, unmapped inputs or observations, and failure notes to `sink(record)`. Swallows every exception so
    shadow mode cannot affect the host. `run` returns None: the engine's output is never exposed to act on."""

    def __init__(self, enabled: bool, sink: Callable[[dict], Any], clock: Optional[Callable[[], Any]] = None):
        self.enabled, self._sink, self._clock = bool(enabled), sink, clock
        self.stats = {"compared": 0, "diverged": 0, "unmapped": 0, "errors": 0}

    @property
    def errors(self) -> int:
        return self.stats["errors"]

    def run(self, obs: Observation) -> None:
        if not self.enabled:
            return
        try:
            self._run(obs)
        except Exception as exc:
            self.stats["errors"] += 1
            self._report_error(obs, exc)

    def _report_error(self, obs: Observation, exc: Exception) -> None:
        """Leave a trace of a failed comparison; this itself can never raise."""
        try:
            self._sink({"kind": "fsm4_shadow_error", "label": str(getattr(obs, "label", "")),
                        "error": type(exc).__name__, "at": None})
        except Exception:
            self.stats["errors"] += 1  # the failure note itself was lost: count it, never raise

    def _run(self, obs: Observation) -> None:
        record = compare(obs)
        self.stats["compared"] += 1
        if record is None:
            return
        self.stats["unmapped" if record["kind"] != DIVERGENCE else "diverged"] += 1
        if self._clock is not None:
            record["at"] = self._clock()
        self._sink(record)
