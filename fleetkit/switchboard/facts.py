"""The pure disk-guard functions of bin/switchboard/facts.py (strangler copy; parity tests in tests/switchboard/test_fleetkit_facts.py).

Here: `validate_disk_guard`, `disk_guard_settings`, `disk_status_line` (the text only: the caller reads the volume) and the DISK_GUARD_* constants.
No file, process, network or clock is touched.
Status: the legacy functions in bin/switchboard/facts.py delegate here with a fallback; see docs/fleetkit-cutover.md (facts).
Not here: `disk_free` (reads the volume), the fact classes (files, the engine, the clock).
"""
from __future__ import annotations

DISK_GUARD_DEFAULTS = {"min_free_gb": 50, "hard_free_gb": 10}
DISK_GUARD_KEYS = tuple(DISK_GUARD_DEFAULTS) + ("prune",)


class DiskGuardError(ValueError):
    """A `disk_guard` setting that cannot be used (the daemon turns it into its own ConfigError with the same message)."""


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def validate_disk_guard(raw, source):
    """`disk_guard`: absent or null = the defaults; false = off; else {"min_free_gb", "hard_free_gb"} (numbers, hard at most min) and "prune" (a boolean: absent = on only for Docker Desktop)."""
    if raw is None or raw is False:
        return
    if not isinstance(raw, dict):
        raise DiskGuardError("%s: 'disk_guard' must be false, null or an object, got %r" % (source, raw))
    unknown = sorted(set(raw) - set(DISK_GUARD_KEYS))
    if unknown:
        raise DiskGuardError("%s: 'disk_guard' has unknown key(s) %s (it takes %s)" % (source, ", ".join(unknown), ", ".join(DISK_GUARD_KEYS)))
    if "prune" in raw and not isinstance(raw["prune"], bool):
        raise DiskGuardError("%s: 'disk_guard.prune' must be true or false, got %r" % (source, raw["prune"]))
    for key, value in raw.items():
        if key == "prune":
            continue   # a boolean, checked above
        if not is_number(value) or value < 0:
            raise DiskGuardError("%s: 'disk_guard.%s' must be a number of gigabytes of at least 0, got %r" % (source, key, value))
    merged = dict(DISK_GUARD_DEFAULTS, **{k: v for k, v in raw.items() if k != "prune"})
    if merged["hard_free_gb"] > merged["min_free_gb"]:
        raise DiskGuardError("%s: 'disk_guard.hard_free_gb' (%r) must not be more than 'min_free_gb' (%r)" % (source, merged["hard_free_gb"], merged["min_free_gb"]))


def disk_guard_settings(config):
    """{"min_free_gb", "hard_free_gb"}, or None when the guard is off."""
    raw = config.get("disk_guard")
    if raw is False:
        return None
    return dict(DISK_GUARD_DEFAULTS, **(raw or {}))


def disk_status_line(config, found):
    """`238 GB free (24%)`, with LOW and the thresholds when below the guard; None when `found` (free bytes, total bytes) is None."""
    if found is None:
        return None
    free, total = found
    gb = free / 1e9
    line = "%d GB free (%d%%)" % (gb, round(100.0 * free / total)) if total else "%d GB free" % gb
    guard = disk_guard_settings(config)
    if guard is not None and gb < guard["min_free_gb"]:
        line += ": %s (below %g GB; hard line %g GB)" % ("VERY LOW" if gb < guard["hard_free_gb"] else "LOW", guard["min_free_gb"], guard["hard_free_gb"])
    return line
