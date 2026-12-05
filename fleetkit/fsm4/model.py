"""Immutable data of the FSM 4 governance host engine: state, command, result and the vector codec. Pure: stdlib only."""
from __future__ import annotations

from typing import NamedTuple, Tuple

# commands
DISPATCH, EXTEND, ORACLE_FAILED, OUT_OF_SCOPE, GRANT_GO, RESOLVE, ESCALATE, SUPERSEDE, CANCEL, UNKNOWN_UNHEALED = range(10)
# tiers and actors
TIER_COS, TIER_HUMAN = 0, 1
ACTOR_CARETAKER, ACTOR_EXECUTIVE, ACTOR_HUMAN = 0, 1, 2
# decision kinds
(NO_GO, CLOSED_ASK, BUDGET_EXHAUSTED, ORACLE_FAILED_KIND, OUT_OF_SCOPE_KIND, TIER_VIOLATION,
 UNKNOWN_DECISION, UNKNOWN_FAILURE) = range(8)
# decision status
PENDING, RESOLVED, SUPERSEDED = range(3)
# owners (the same numbers as the tiers)
OWNER_COS, OWNER_HUMAN = TIER_COS, TIER_HUMAN
# results
ACCEPTED, REFUSED, BLOCKED, IGNORED, SUPERSEDED_RESULT = range(5)

NONE = 255
_HUMAN_KINDS = (NO_GO, CLOSED_ASK, BUDGET_EXHAUSTED, ORACLE_FAILED_KIND, TIER_VIOLATION, UNKNOWN_DECISION)


class Decision(NamedTuple):
    kind: int
    owner: int
    status: int


class State(NamedTuple):
    closed: int
    go: int
    budget_left: int
    ledger: Tuple[Decision, ...]


class Result(NamedTuple):
    code: int
    kind: int = NONE
    decision: int = NONE


def owner_of_kind(kind: int) -> int:
    return OWNER_HUMAN if kind in _HUMAN_KINDS else OWNER_COS


_LEDGERS = (
    (),
    (Decision(OUT_OF_SCOPE_KIND, OWNER_COS, PENDING),),
    (Decision(NO_GO, OWNER_HUMAN, PENDING),),
    (Decision(NO_GO, OWNER_HUMAN, RESOLVED),),
    (Decision(UNKNOWN_FAILURE, OWNER_COS, PENDING),),
)


def ledger_from_code(code: int) -> Tuple[Decision, ...]:
    if type(code) is not int or not 0 <= code < len(_LEDGERS):
        raise ValueError("unknown ledger code: %r" % (code,))
    return _LEDGERS[code]


def decode_row(row):
    """A vector row -> (state, cmd, arg, expected outputs)."""
    if len(row) != 18:
        raise ValueError("a vector row has 18 integers, got %d" % len(row))
    closed, go, budget, ledger, cmd, arg = row[:6]
    return State(closed, go, budget, ledger_from_code(ledger)), cmd, arg, tuple(row[6:])


def _decision_cols(d):
    return (d.kind, d.owner, d.status) if d else (NONE, NONE, NONE)


def encode_outputs(result: Result, state: State):
    """The 12 output integers of a step."""
    ledger = state.ledger
    head = _decision_cols(ledger[-1] if ledger else None)
    d0 = _decision_cols(ledger[0] if ledger else None)
    return (result.code, result.kind, result.decision, state.closed, state.go, state.budget_left,
            len(ledger)) + head + (d0[1], d0[2])
