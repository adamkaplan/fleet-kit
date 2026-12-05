"""fleetkit: the strangler target of fleet-kit.

Why it exists: the owner approved a ground-up refactor, done as independent strangler slices. Each slice builds one
layer here with parity tests against the code it will replace, then moves the production path over.

Today bin/ is untouched and is the only production path. Nothing in bin/ imports this package, and nothing here
imports bin/ or tools/. No bin/ unit is changed to import fleetkit until its strangler slice lands with parity tests.

The layer map and who consumes each core module, and when, are written once, in docs/architecture.md ("The fleetkit
package (strangler target)"); the rule itself is the ALLOWED constant of tests/switchboard/test_fleetkit_layers.py.
"""
__version__ = "0.0.0"
