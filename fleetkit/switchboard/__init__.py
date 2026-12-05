"""Switchboard layer of fleetkit (strangler slice S6a).

Stdlib and fleetkit.core only, zero I/O. `reminders.py` is the pure reminder time grammar, checked for parity against
the real code in `bin/switchboard/reminders.py`. No call site in `bin/` uses it yet: the wiring is a later slice.
"""

__all__ = ["reminders"]
