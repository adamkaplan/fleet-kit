"""DecisionLedger: an immutable fsm4 State behind one typed method per engine command. Pure, no I/O.

Each method returns an Outcome and advances the ledger only when the engine ACCEPTS the command; a refused, blocked
or ignored command leaves the state as it was (the Outcome still carries the engine's would-be state). The ledger
never re-implements a rule: it reports what `fsm4.step.step` returns.
"""
from __future__ import annotations

from typing import List, Optional

from fleetkit.fsm4.model import ACCEPTED, Decision as EngineDecision, State
from fleetkit.fsm4.step import step

from .model import Command, Decision, Kind, Outcome, Owner, Status

_FIELDS = ("closed", "go", "budget_left", "decisions")
_DKEYS = {"kind": Kind, "owner": Owner, "status": Status}


def _int(value, what):
    if type(value) is not int:
        raise ValueError("%s must be an int, got %r" % (what, value))
    return value


def _flag(d, key):
    if _int(d[key], key) not in (0, 1):
        raise ValueError("%s out of range: %r" % (key, d[key]))
    return d[key]


def _decision(d):
    if not isinstance(d, dict) or set(d) != set(_DKEYS):
        raise ValueError("a decision needs exactly %s" % sorted(_DKEYS))
    values = []
    for key, enum_cls in _DKEYS.items():
        value = _int(d[key], key)
        try:
            values.append(enum_cls(value))
        except ValueError:
            raise ValueError("%s out of range: %r" % (key, value)) from None
    return EngineDecision(*[int(v) for v in values])


class DecisionLedger:
    """arg per command: dispatch/extend/oracle_failed/out_of_scope/cancel/unknown_unhealed take none (out_of_scope
    keeps a 0 argument slot, accepted and ignored); grant_go(tier): 1 (human) grants, 0 is a tier violation;
    resolve(index, actor): index must be 0 (the engine acts on the first decision), actor is the owner number;
    escalate(actor): only the executive (1) escalates; supersede(kind): the Kind number of the replacing decision."""

    def __init__(self, state: Optional[State] = None):
        self._state = state if state is not None else State(0, 0, 1, ())

    def _run(self, cmd, arg=0) -> Outcome:
        result, new = step(self._state, int(cmd), int(arg))
        if result.code == ACCEPTED:
            self._state = new
        return Outcome.from_engine(result, new)

    def dispatch(self, arg: int = 0) -> Outcome:
        return self._run(Command.DISPATCH, arg)

    def extend(self, arg: int = 0) -> Outcome:
        return self._run(Command.EXTEND, arg)

    def oracle_failed(self) -> Outcome:
        return self._run(Command.ORACLE_FAILED)

    def out_of_scope(self, arg: int = 0) -> Outcome:
        return self._run(Command.OUT_OF_SCOPE, arg)

    def grant_go(self, arg: int) -> Outcome:
        return self._run(Command.GRANT_GO, arg)

    def resolve(self, index: int, actor: int) -> Outcome:
        if _int(index, "index") != 0:
            raise ValueError("only decision 0 can be resolved, got %r" % (index,))
        return self._run(Command.RESOLVE, actor)

    def escalate(self, actor: int) -> Outcome:
        return self._run(Command.ESCALATE, actor)

    def supersede(self, index: int) -> Outcome:
        return self._run(Command.SUPERSEDE, index)

    def cancel(self) -> Outcome:
        return self._run(Command.CANCEL)

    def unknown_unhealed(self) -> Outcome:
        return self._run(Command.UNKNOWN_UNHEALED)

    @property
    def state(self) -> State:
        return self._state

    def pending(self) -> List[Decision]:
        return [Decision.from_engine(d) for d in self._state.ledger if d.status == Status.PENDING]

    def head(self) -> Optional[Decision]:
        ledger = self._state.ledger
        return Decision.from_engine(ledger[-1]) if ledger else None

    def by_owner(self, owner) -> List[Decision]:
        owner = Owner(owner)
        return [Decision.from_engine(d) for d in self._state.ledger if d.owner == owner]

    def snapshot(self) -> dict:
        s = self._state
        return {"closed": s.closed, "go": s.go, "budget_left": s.budget_left,
                "decisions": [{"kind": d.kind, "owner": d.owner, "status": d.status} for d in s.ledger]}

    @classmethod
    def from_snapshot(cls, d) -> "DecisionLedger":
        if not isinstance(d, dict) or set(d) != set(_FIELDS):
            raise ValueError("a snapshot needs exactly %s" % list(_FIELDS))
        if not isinstance(d["decisions"], list):
            raise ValueError("decisions must be a list")
        decisions = tuple(_decision(x) for x in d["decisions"])
        return cls(State(_flag(d, "closed"), _flag(d, "go"), _flag(d, "budget_left"), decisions))
