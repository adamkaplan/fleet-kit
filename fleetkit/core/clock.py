"""Time as a dependency: code takes a Clock so tests can run without sleeping.

Consumers: see docs/architecture.md, "The fleetkit package (strangler target)".
"""
from __future__ import annotations

import time


class Clock:
    """The interface: now() in seconds since the epoch, sleep(seconds)."""

    def now(self) -> float:
        raise NotImplementedError

    def sleep(self, seconds: float) -> None:
        raise NotImplementedError


class SystemClock(Clock):
    def now(self) -> float:
        return time.time()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


class FakeClock(Clock):
    """A clock for tests: sleep advances the time and returns at once."""

    def __init__(self, start: float = 0.0) -> None:
        self._now = float(start)

    def now(self) -> float:
        return self._now

    def sleep(self, seconds: float) -> None:
        self._now += max(0.0, float(seconds))
