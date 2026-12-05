"""The pure FSM 4 governance host engine (strangler slice S3).

Layer fsm4: stdlib and fleetkit.core only, zero I/O. This slice pins the conformance vectors; the engine follows in the next slice. Consumers: the shadow mode (S3b) and the decisions cutover (S4).
"""

__all__ = []
