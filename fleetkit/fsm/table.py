"""An immutable transition table: states, events and delta[(state, event)] -> (next_state, output)."""
from __future__ import annotations

import hashlib
from typing import Any, Dict, Iterable, Tuple


class TableError(ValueError):
    """The table is malformed."""


class Table:
    """states and events are tuples; delta maps (state, event) to (next_state, output). Partial tables are allowed:
    a pair not in delta is a refusal. `total` says whether every pair is defined; `check_total` raises if not."""

    __slots__ = ("states", "events", "_delta", "spec_hash")

    def __init__(self, states: Iterable[Any], events: Iterable[Any], delta: Dict[Tuple[Any, Any], Tuple[Any, Any]]):
        object.__setattr__(self, "states", tuple(states))
        object.__setattr__(self, "events", tuple(events))
        object.__setattr__(self, "_delta", dict(delta))
        self._validate()
        object.__setattr__(self, "spec_hash", self._hash())

    def __setattr__(self, name, value):
        raise AttributeError("Table is immutable")

    @property
    def delta(self) -> Dict[Tuple[Any, Any], Tuple[Any, Any]]:
        return dict(self._delta)

    def lookup(self, state: Any, event: Any):
        """(next_state, output), or None when the pair is not in the table."""
        try:
            return self._delta.get((state, event))
        except TypeError:   # an unhashable state or event is simply not in the table
            return None

    def _validate(self) -> None:
        if len(set(self.states)) != len(self.states) or len(set(self.events)) != len(self.events):
            raise TableError("duplicate state or event")
        for key, value in self._delta.items():
            if not (isinstance(key, tuple) and len(key) == 2 and key[0] in self.states and key[1] in self.events):
                raise TableError("undeclared state or event in key %r" % (key,))
            if not (isinstance(value, tuple) and len(value) == 2 and value[0] in self.states):
                raise TableError("bad value for %r: %r" % (key, value))

    def missing(self) -> Tuple[Tuple[Any, Any], ...]:
        """Every declared (state, event) pair the table does not define."""
        return tuple((s, e) for s in self.states for e in self.events if (s, e) not in self._delta)

    @property
    def total(self) -> bool:
        return not self.missing()

    def check_total(self) -> None:
        gaps = self.missing()
        if gaps:
            raise TableError("not total: %d undefined pair(s), first %r" % (len(gaps), gaps[0]))

    def _hash(self) -> str:
        rows = sorted(repr((k, v)) for k, v in self._delta.items())
        text = repr((self.states, self.events)) + "\n" + "\n".join(rows)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def replace_cell(self, state: Any, event: Any, value: Tuple[Any, Any]) -> "Table":
        """A new table with one cell changed (the original is untouched)."""
        delta = dict(self._delta)
        delta[(state, event)] = value
        return Table(self.states, self.events, delta)
