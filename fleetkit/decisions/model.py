"""Named enums and frozen value types of the decisions layer, built from the fsm4 constants. Pure."""
from __future__ import annotations

import enum
from dataclasses import dataclass
from typing import Optional

from fleetkit.fsm4 import model as m

Command = enum.IntEnum("Command", [
    (n, getattr(m, n)) for n in ("DISPATCH", "EXTEND", "ORACLE_FAILED", "OUT_OF_SCOPE", "GRANT_GO", "RESOLVE",
                                 "ESCALATE", "SUPERSEDE", "CANCEL", "UNKNOWN_UNHEALED")])
Actor = enum.IntEnum("Actor", [("CARETAKER", m.ACTOR_CARETAKER), ("EXECUTIVE", m.ACTOR_EXECUTIVE),
                               ("HUMAN", m.ACTOR_HUMAN)])
Kind = enum.IntEnum("Kind", [
    ("NO_GO", m.NO_GO), ("CLOSED_ASK", m.CLOSED_ASK), ("BUDGET_EXHAUSTED", m.BUDGET_EXHAUSTED),
    ("ORACLE_FAILED", m.ORACLE_FAILED_KIND), ("OUT_OF_SCOPE", m.OUT_OF_SCOPE_KIND),
    ("TIER_VIOLATION", m.TIER_VIOLATION), ("UNKNOWN_DECISION", m.UNKNOWN_DECISION),
    ("UNKNOWN_FAILURE", m.UNKNOWN_FAILURE)])
Status = enum.IntEnum("Status", [("PENDING", m.PENDING), ("RESOLVED", m.RESOLVED), ("SUPERSEDED", m.SUPERSEDED)])
Owner = enum.IntEnum("Owner", [("COS", m.OWNER_COS), ("HUMAN", m.OWNER_HUMAN)])
ResultCode = enum.IntEnum("ResultCode", [
    ("ACCEPTED", m.ACCEPTED), ("REFUSED", m.REFUSED), ("BLOCKED", m.BLOCKED), ("IGNORED", m.IGNORED),
    ("SUPERSEDED", m.SUPERSEDED_RESULT)])


@dataclass(frozen=True)
class Decision:
    kind: Kind
    owner: Owner
    status: Status

    def as_dict(self) -> dict:
        return {"kind": self.kind.name, "owner": self.owner.name, "status": self.status.name}

    @classmethod
    def from_engine(cls, d) -> "Decision":
        return cls(Kind(d.kind), Owner(d.owner), Status(d.status))


@dataclass(frozen=True)
class Outcome:
    code: ResultCode
    kind: Optional[Kind]
    decision: Optional[int]
    state: m.State

    def as_dict(self) -> dict:
        return {"code": self.code.name, "kind": self.kind.name if self.kind is not None else None,
                "decision": self.decision, "closed": self.state.closed, "go": self.state.go,
                "budget_left": self.state.budget_left,
                "decisions": [Decision.from_engine(d).as_dict() for d in self.state.ledger]}

    @classmethod
    def from_engine(cls, result, state) -> "Outcome":
        kind = None if result.kind == m.NONE else Kind(result.kind)
        index = None if result.decision == m.NONE else result.decision
        return cls(ResultCode(result.code), kind, index, state)
