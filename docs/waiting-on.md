# waiting_on subscriptions

A session that is blocked on something upstream can subscribe to it and be woken when it happens, instead of polling.

## Store

`tools/waiting_on.py` keeps the subscriptions as a plain dict `{subscriber: [target, ...]}` (targets sorted, no duplicates). The
functions `subscribe`, `unsubscribe`, `list_for` and `subscribers_to_wake` are pure: they never change their argument and do no I/O.
`load` and `save` are the thin file half for `state/waiting-on.json`; the write is atomic with mode 0600, and a missing, corrupt or
wrong-typed file reads as empty from `load`, but the command reads strictly: a file with any entry it cannot read is refused (exit 1, one line) and never rewritten.

The accepted subscriber and target forms are the two regexes `_SUBSCRIBER` and `_TARGET` in `tools/waiting_on.py` (the one definition); anything
else is a `ValueError`. There are two target kinds: an upstream issue (woken by an `issue-closed` event naming it) and `platform:floor-controller`
(woken by a `platform-version` event carrying the new version).

`subscribers_to_wake(store, event)` returns the sorted subscribers to wake and a new store with those subscriptions cleared, so a repeat of
the same event wakes no one. Other targets are untouched; an unknown event wakes no one.

## Command

`fleet-switchboard waiting-on add <subscriber> <target>`, `waiting-on list [subscriber]` and `waiting-on remove <subscriber> <target>`
read and write the local file only (no network, no daemon start); a bad subscriber or target exits 1 with one line. `waiting-on add`
refuses a subscriber name the service does not know (must be a non-retired agent known in `registry.json`, `agents/`, `cloud/`, or live discovery).

## Waking on an event & regular GitHub polling

`apply_event(state_dir, event, deliver, write_private)` in `tools/waiting_on.py` is the one place an event is applied. `check_event` defines
the accepted event shapes and `wake_text` the one-line wake message (read them there; they are the single definition). Both `waiting-on.json`
and `waiting-on-pending.json` are read strictly: an unreadable file or one with a bad entry is refused (`ValueError`) and never overwritten.
Before clearing `waiting-on.json`, `apply_event` persists each matched wake into `waiting-on-pending.json` (mode `0600`) with a fresh per-wake
`dedup_key` (`waiting-on:<24 hex>`), then saves the cleared store atomically **before** delivering. If the process crashes between saving and
delivering, `drain_pending_wakes` recovers the wake on restart using that same `dedup_key` (at-most-once delivery without swallowing a later
re-subscription to the same issue). A subscriber whose `deliver` raises is put back into `waiting-on.json` and listed under `failed`, while
others still wake.

`tools/in-cluster-switchboard-server` serves `POST /v1/waiting-on/event` (`waiting_on_event`, a thin call into `apply_event`). It uses the
same `X-Switchboard-Auth` check as the other `/v1` routes (401 without it), refuses a body over 4 KiB (413), answers 400 for a bad event or
an unreadable store, and delivers through the server's existing `eng.send` path.

The regular switchboard pass (`waiting_on_pass` inside `publish_decisions`) drains any pending wakes and polls each unique subscribed GitHub
issue **at most once every 5 minutes** (`WAITING_ON_POLL_INTERVAL_S = 300.0`, also after an error or rate limit) using the existing cache
(`fresh=False`). When `state == "closed"`, it calls `apply_event` (handling closed-later, already-closed, and lost events with one mechanism).
Read errors, rate limits, and unreadable responses change nothing and retry after the interval. If a known waiter disappears or a closed-issue
wake cannot be delivered for 30 minutes (`WAITING_ON_GRACE_S = 1800.0`), `waiting_on_pass` emits one visible `tier="human"` entry in
`decisions.json` with a stable `since` timestamp (never a `cos` message). If discovery is incomplete or `registry.json` / `waiting-on.json`
is unreadable, the missing-waiter check is skipped with one log line (zero false alarms). An ask counts as complete when its issue is closed;
`platform:floor-controller` events still arrive via `/v1/waiting-on/event`.
