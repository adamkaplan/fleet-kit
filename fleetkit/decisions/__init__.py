"""Typed decisions API over the fsm4 governance engine (strangler slice S4a).

Layer decisions: stdlib, fleetkit.core and fleetkit.fsm4 only, zero I/O. `model.py` has the named enums and the frozen
Decision and Outcome, `ledger.py` the DecisionLedger (one method per engine command) and `tiers.py` the pure tier and
owner rules. No call site in `bin/` uses it yet: the wiring is S4b and the helper migration S4c.
"""

__all__ = ["model", "ledger", "tiers"]
