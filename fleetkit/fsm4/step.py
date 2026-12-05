"""One step of the governance host engine: pure, total over the 840-row input space. Stdlib and fsm4 model only."""
from __future__ import annotations

from .model import (ACCEPTED, ACTOR_EXECUTIVE, BLOCKED, BUDGET_EXHAUSTED, CANCEL, CLOSED_ASK, DISPATCH,
                    ESCALATE, EXTEND, GRANT_GO, IGNORED, NO_GO, ORACLE_FAILED, ORACLE_FAILED_KIND,
                    OUT_OF_SCOPE, OUT_OF_SCOPE_KIND, OWNER_HUMAN, PENDING, REFUSED, RESOLVE, RESOLVED, SUPERSEDE,
                    SUPERSEDED, SUPERSEDED_RESULT, TIER_HUMAN, TIER_VIOLATION, UNKNOWN_DECISION, UNKNOWN_FAILURE,
                    UNKNOWN_UNHEALED, Decision, Result, State, ledger_from_code, owner_of_kind)

_ARG_LIMITS = {GRANT_GO: 2, RESOLVE: 2, ESCALATE: 3, SUPERSEDE: 8}


def _validate(state, cmd, arg):
    if not isinstance(state, State) or type(cmd) is not int or type(arg) is not int:
        raise ValueError("step needs a State, an int command and an int argument")
    if any(f not in (0, 1) for f in (state.closed, state.go, state.budget_left)):
        raise ValueError("closed, go and budget_left must each be 0 or 1")
    if not 0 <= cmd <= 9:
        raise ValueError("command out of range: %r" % (cmd,))
    if arg != 0 and cmd not in _ARG_LIMITS:
        raise ValueError("this command takes no argument: %r" % (arg,))
    if cmd in _ARG_LIMITS and not 0 <= arg < _ARG_LIMITS[cmd]:
        raise ValueError("argument out of range: %r" % (arg,))
    if tuple(state.ledger) not in [ledger_from_code(c) for c in range(5)]:
        raise ValueError("ledger outside the pinned input space")


def _with_decision(state, result_code, kind, flags=None):
    """The result and state after appending a new decision of `kind`."""
    ledger = tuple(state.ledger) + (Decision(kind, owner_of_kind(kind), PENDING),)
    new = state._replace(ledger=ledger, **(flags or {}))
    return Result(result_code, kind, len(state.ledger)), new


def _dispatch(state, cmd):
    if state.closed:
        return _with_decision(state, REFUSED, CLOSED_ASK)
    if cmd == DISPATCH and not state.go:
        return _with_decision(state, BLOCKED, NO_GO)
    if not state.budget_left:
        return _with_decision(state, BLOCKED, BUDGET_EXHAUSTED)
    return Result(ACCEPTED), state._replace(budget_left=0)


def _on_decision0(state, cmd, arg):
    ledger = state.ledger
    if not ledger:
        return _with_decision(state, REFUSED, UNKNOWN_DECISION)
    d0 = ledger[0]
    if d0.status != PENDING:
        return Result(IGNORED), state
    if cmd == SUPERSEDE:
        old = state._replace(ledger=(d0._replace(status=SUPERSEDED),) + tuple(ledger[1:]))
        _, new = _with_decision(old, SUPERSEDED_RESULT, arg)
        return Result(SUPERSEDED_RESULT, arg, len(ledger)), new
    if cmd == RESOLVE:
        if d0.owner != arg:
            return _with_decision(state, REFUSED, TIER_VIOLATION)
        return Result(ACCEPTED), state._replace(ledger=(d0._replace(status=RESOLVED),) + tuple(ledger[1:]))
    if arg != ACTOR_EXECUTIVE:
        return _with_decision(state, REFUSED, OUT_OF_SCOPE_KIND)
    if d0.owner == OWNER_HUMAN:
        return _with_decision(state, REFUSED, TIER_VIOLATION)
    return Result(ACCEPTED), state._replace(ledger=(d0._replace(owner=OWNER_HUMAN),) + tuple(ledger[1:]))


def step(state, cmd, arg):
    """(Result, new_state) for one command; ValueError for input outside the pinned space."""
    _validate(state, cmd, arg)
    if cmd in (DISPATCH, EXTEND):
        return _dispatch(state, cmd)
    if cmd == ORACLE_FAILED:
        return _with_decision(state, BLOCKED, ORACLE_FAILED_KIND)
    if cmd == OUT_OF_SCOPE:
        return _with_decision(state, REFUSED, OUT_OF_SCOPE_KIND)
    if cmd == GRANT_GO:
        if arg == TIER_HUMAN:
            return Result(ACCEPTED), state._replace(go=1)
        return _with_decision(state, REFUSED, TIER_VIOLATION)
    if cmd == CANCEL:
        return Result(ACCEPTED), state._replace(closed=1)
    if cmd == UNKNOWN_UNHEALED:
        return _with_decision(state, BLOCKED, UNKNOWN_FAILURE)
    return _on_decision0(state, cmd, arg)
