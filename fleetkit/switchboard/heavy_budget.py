"""The pure budget arithmetic of bin/switchboard/heavy_budget.py (strangler copy; parity tests in tests/switchboard/test_fleetkit_heavy_budget.py).

Time budgets of the heavy readers, the live-cloud-record test and the finished-coder test. `now` is always a parameter and no file,
process or clock is touched. Differences from the real code: `ConfigError` is `fleetkit.core.config.ConfigError` (a ValueError, same message).
Status: this copy is temporary; it ends when the wiring slice points `bin/switchboard/heavy_budget.py` at this module and deletes the daemon's own copies.
Not here: set_source_state, source_states, load_tick, live_cloud_by_lane, cloud_sender and the load-replay command (engine, files, GitHub).
"""
from __future__ import annotations

from datetime import datetime, timezone

from fleetkit.core.config import ConfigError

SOURCE_BUDGET_DEFAULTS = {"load_alert": 20, "charters": 15, "catch_up": 90}   # seconds a pass; catch_up's default is the bound it always had

CLOUD_LOAD_STALE_SECONDS = 3600   # a record that carries last_report_at older than this is not live
CLOUD_BOSS_MAX = 64


def validate_source_budgets(config, source):
    """`source_budgets`: absent is the defaults; an object of {load_alert, charters, catch_up} seconds (a number, 0 = no limit)."""
    raw = config.get("source_budgets")
    if raw is None:
        return
    if not isinstance(raw, dict):
        raise ConfigError("%s: 'source_budgets' must be an object, got %r" % (source, type(raw).__name__))
    unknown = sorted(set(raw) - set(SOURCE_BUDGET_DEFAULTS))
    if unknown:
        raise ConfigError("%s: 'source_budgets' has no key %s (it has %s)" % (source, ", ".join(repr(k) for k in unknown), ", ".join(SOURCE_BUDGET_DEFAULTS)))
    for key, value in raw.items():
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 3600:
            raise ConfigError("%s: 'source_budgets.%s' must be a number of seconds from 0 (no limit) to 3600, got %r" % (source, key, value))


def source_budget_seconds(config, name):
    """The seconds a pass may spend in the reader `name` (0: no limit); the default when the key is absent."""
    raw = (config or {}).get("source_budgets")
    value = raw.get(name) if isinstance(raw, dict) else None
    return SOURCE_BUDGET_DEFAULTS[name] if value is None else value


class SourceBudget:
    """The time one reader has in this pass, checked between its calls: `spent()` is True once `seconds` have passed since it was made
    (never when `seconds` is 0). It stops nothing by itself: the reader asks and stops at a safe point."""

    def __init__(self, seconds, now):
        self.seconds, self.now, self.started = seconds, now, now()

    def spent(self):
        return bool(self.seconds) and self.now() - self.started >= self.seconds


def coder_finished(obs, retired, last_reports):
    """True for a coder that is on the books but done: on the retired list (the same name and session, as the pane check reads it), or whose
    last report was a final `done` or `failed` (a later `working` report replaces it, so a coder given new work counts again)."""
    name = obs.name
    entry = retired.get(name)
    if isinstance(entry, dict) and entry.get("session") in (None, obs.session_id):
        return True
    return (last_reports.get(name) or {}).get("state") in ("done", "failed")


def _cloud_boss(value):
    """#1097: the lane key a record's reports_to gives: a string with its control characters removed and at most CLOUD_BOSS_MAX long; else "" (no boss)."""
    if not isinstance(value, str):
        return ""
    return "".join(ch for ch in value if ch.isprintable())[:CLOUD_BOSS_MAX].strip()


def _cloud_when(text):
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


def cloud_record_live(record, worker, retired, last_reports, now):
    """The ONE liveness test of a cloud worker's record (#1097, #1066): not retired, no final report, not past its hard deadline (a record WITHOUT a valid
    one is no evidence of life), and a last_report_at, if present, neither future-dated nor older than CLOUD_LOAD_STALE_SECONDS. An ended record stays on
    disk until cloud-clear, so a file's existence proves nothing."""
    if worker in retired or (last_reports.get(worker) or {}).get("state") in ("done", "failed") or record.get("retired"):
        return False
    if record.get("ended_at") or str(record.get("state") or record.get("floor_state") or "").lower() in ("done", "failed", "cancelled", "completed", "retired", "rejected"):
        return False
    ends = _cloud_when(record.get("hard_deadline"))
    if ends is None or ends < now:
        return False
    if "last_report_at" in record:
        seen = _cloud_when(record.get("last_report_at"))
        if seen is None or seen > now or now - seen > CLOUD_LOAD_STALE_SECONDS:
            return False
    return True
