"""Layer fsm: the generic, I/O-free table-driven state-machine engine (stdlib and fleetkit.core only).

`Table` is an immutable, validated transition table; `Machine` steps it and has three modes (off, shadow, enforce)
read from a mapping the caller passes. Nothing here touches a file, the environment, a clock or a logger.
"""
from .engine import MODES, Machine, Refused, Step, read_mode
from .table import Table, TableError

__all__ = ["MODES", "Machine", "Refused", "Step", "Table", "TableError", "read_mode"]
