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

## Next slice

The switchboard server will call `subscribers_to_wake` when an upstream ask closes or a platform version event arrives, and deliver the wake
through the existing send/remind path. This slice is the data and the command only.
