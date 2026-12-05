"""The pure FSM 4 governance host engine (strangler slice S3).

Layer fsm4: stdlib and fleetkit.core only, zero I/O. The engine is `model.py` (immutable data and the vector codec) and `step.py` (the one pure `step`), checked against the pinned conformance vectors. Consumers: the shadow mode (S3b) and the decisions cutover (S4).
"""

__all__ = []
