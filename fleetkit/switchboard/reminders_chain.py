"""The self-poll chain and delivered-reminder removal of bin/switchboard/reminders.py (strangler copy of `self_poll_chain`,
`remove_delivered`, `retired_orphans` and `prune_delivered_reminders`; the daemon calls these through its wrapper and keeps the
`_legacy_` bodies; parity tests in tests/switchboard/test_fleetkit_reminders_chain.py).

Everything the daemon owns is injected: the readers and writers of reminders (`read_reminders`, `write_reminders`,
`note_self_wake`, `rearm_item`, `read_record`), the registry reader, the fact source class, the transport error class and the look-back
slack (`since_slack`, a parameter on purpose: its value belongs to the daemon's observing part and is never copied here). `now` is a
parameter. The only file touched directly is the reminders lock under `state_dir`.

Live state: once a write may have started (an injected writer was called, or an audit line was appended) a failure is raised as
`ChainWriteError` (its `__cause__` is the real error) so that the caller never repeats it; a failure before that is the plain error and a
fallback repeats nothing.
"""
from __future__ import annotations

from pathlib import Path

from fleetkit.switchboard.reminders import GRID_SECONDS, _is_number
from fleetkit.switchboard.reminders_rearm import SELF_WAKE_FILE
from fleetkit.switchboard.reminders_store import reminders_lock

PROTECTED_ROLES = ("chief-of-staff", "orchestrator")

__all__ = ["PROTECTED_ROLES", "ChainWriteError", "self_poll_chain", "remove_delivered", "retired_orphans", "prune_delivered_reminders"]


class ChainWriteError(Exception):
    """A failure after a write may have started; `__cause__` is the real error. Never retry."""


def self_poll_chain(state_dir, sender, to, at, now, keyed, read_record, read_reminders):
    """The refusal text for an unkeyed self-reminder under 15m armed within 15m of waking from a self-reminder (a polling chain), else None.
    Upfront one-shots and launch checkpoint reminders (set by the boss) pass."""
    if keyed or not (isinstance(sender, str) and sender.strip() and sender == to) or at - now >= GRID_SECONDS:
        return None
    last = (read_record(Path(state_dir) / SELF_WAKE_FILE) or {}).get(sender)
    woke = [last["at"]] if isinstance(last, dict) and _is_number(last.get("at")) else []
    woke += [i["at"] for i in read_reminders(state_dir) if i.get("from") == i.get("to") == sender and i["at"] <= now]
    if any(0 <= now - w < GRID_SECONDS for w in woke):
        return ("you woke from a reminder you set for yourself less than 15m ago and this arms another under 15m: that is a self-polling chain. "
                "Use --key with --every (15m or more, on :00/:15/:30/:45 UTC), or arm one-shots upfront (+5m, +15m, +30m) before the first fires")
    return None


def remove_delivered(state_dir, ids, now, extra=(), *, read_reminders, write_reminders, note_self_wake, rearm_item):
    """One locked step for delivered reminders (`ids`) and ones to drop (`extra`): an `--every` one still in the file arms its next tick first (a
    cancelled one is never brought back; a newer pending one of the same key and sender wins), a self-reminder is noted as a wake.
    Returns (delivered ids removed, extra ids removed, next-tick items armed)."""
    started = False   # set just before each injected writer is called: from then on a failure is a ChainWriteError
    try:
        ids, extra, armed, woke = set(ids), set(extra) - set(ids), [], set()
        with reminders_lock(state_dir):
            items = read_reminders(state_dir)
            for item in (i for i in items if i["id"] in ids):
                if item.get("from") == item["to"]:
                    woke.add(item["to"])
                nxt = rearm_item(item, now) if item.get("every") else None
                if nxt and not any(i.get("key") == nxt.get("key") and i.get("from") == nxt.get("from") and i["id"] not in ids and i["at"] > now for i in items):
                    armed.append(nxt)
            gone, dropped = [i["id"] for i in items if i["id"] in ids], [i["id"] for i in items if i["id"] in extra]
            if armed or dropped:
                started = True
                write_reminders(state_dir, [i for i in items if i["id"] not in ids | extra] + armed)
        if not (armed or dropped) and ids:   # the daemon's `remove_reminders`, inline so that `started` is set only at its write, never at its read
            with reminders_lock(state_dir):
                items = read_reminders(state_dir)
                gone = [item["id"] for item in items if item["id"] in ids]
                if gone:
                    started = True
                    write_reminders(state_dir, [item for item in items if item["id"] not in ids])
        elif not (armed or dropped):
            gone = []
        for name in sorted(woke):
            started = True
            note_self_wake(state_dir, name, now)
        return gone, dropped, armed
    except Exception as err:
        if started:
            raise ChainWriteError(str(err)) from err
        raise


def retired_orphans(state_dir, discovery, items, read_registry):
    """Ids of reminders for a retired worker (or its `--every` chain): never a registered, live or chartered name."""
    reg = read_registry(state_dir) if discovery is not None and not getattr(discovery, "problems", None) else {}
    if not reg.get("whole"):
        return []   # a partial look at the fleet (or an unreadable registry) never prunes
    gone = []
    for item in items:
        for who, chain_only in ((item.get("to"), False), (item.get("from"), True)):
            entry = reg["retired"].get(who)
            if not isinstance(entry, dict) or not entry.get("session") or who in reg["agents"] or who in discovery.agents or who in PROTECTED_ROLES or (chain_only and not item.get("every")):
                continue
            record = entry["record"] if isinstance(entry.get("record"), dict) else {}
            if record.get("charter") or record.get("role") in PROTECTED_ROLES or record.get("kind") == "orchestrator":
                continue
            gone.append(item["id"])
            break
    return gone


def prune_delivered_reminders(engine, discovery, *, facts_class, v2_error, since_slack, read_reminders, retired_orphans, remove_delivered):
    """Forget the due reminders whose key is already in their recipient's transcript or inbox. `since_slack` is the daemon's look-back
    (seconds read back beyond the oldest fact); `retired_orphans` and `remove_delivered` are the daemon's public functions."""
    source = next((s for s in engine.sources if isinstance(s, facts_class)), None)
    if source is None:
        return []
    by_recipient = {}
    for item in source.due():
        by_recipient.setdefault(item["to"], []).append(item)
    delivered = []
    for name, items in sorted(by_recipient.items()):
        observation = discovery.agents.get(name)
        if observation is None:
            continue
        try:
            keys, _ = engine.delivered_keys(observation.session_id, min(i["at"] for i in items) - since_slack)
        except v2_error:
            continue
        delivered += [item["id"] for item in items if "reminder:" + item["id"] in keys]
    orphans = retired_orphans(source.state_dir, discovery, read_reminders(source.state_dir))
    try:   # from here the removal, the rearm audit and the audit lines write: a failure is never retried
        gone, dropped, armed = remove_delivered(source.state_dir, set(delivered), engine.now(), orphans) if delivered or orphans else ([], [], [])
        source.audit_rearmed(armed)
        for event, found in (("reminder.prune", gone), ("reminder.prune_orphans", dropped)):   # audited after the removal, each only for its own ids
            if found and engine.audit is not None:
                engine.audit.append(engine.actor, event, None, {"ids": found})
    except Exception as err:
        raise ChainWriteError(str(err)) from err
    return gone
