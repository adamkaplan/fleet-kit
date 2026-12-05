"""fleetkit.swarm: the floor-acp swarm contract (contract.py) and HTTP client (client.py), pinned to floor-acp 0.1.4.

The pin, FLOOR_ACP_PIN = "0.1.4", is defined once, in contract.py. Tier-3 layer: imports only fsm4 and core. See docs/swarm.md.
"""
from .contract import FLOOR_ACP_PIN  # noqa: F401
