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
read and write the local file only (no network, no daemon start); a bad subscriber or target exits 1 with one line.

## Slice 2b: waking on an event

`apply_event(state_dir, event, deliver, write_private)` in `tools/waiting_on.py` is the one place an event is applied. `check_event` defines
the accepted event shapes and `wake_text` the one-line wake message (read them there; they are the single definition). The store is read
strictly: an unreadable file or one with a bad entry is refused (`ValueError`) and never rewritten. The cleared store is saved atomically
**before** delivering; a subscriber whose `deliver(subscriber, text)` raises is put back into the store and listed under `failed`, and the
others still wake. It returns `{"woken": [...], "failed": [...]}`.

`tools/in-cluster-switchboard-server` serves `POST /v1/waiting-on/event` (`waiting_on_event`, a thin call into `apply_event`). It uses the
same `X-Switchboard-Auth` check as the other `/v1` routes (401 without it), refuses a body over 4 KiB (413), answers 400 for a bad event or
an unreadable store, and delivers through the server's existing `eng.send` path.

Producers are out of scope here: an issue-closed notifier and the floor-controller rollout are expected to post these events. Nothing polls
GitHub or the controller yet. An ask counts as complete when its issue is closed; other kinds of ask are not covered.
