"""waiting_on: which subscriber waits on which upstream target (an issue closing, or a platform version event).

The store is a plain dict {subscriber: [target, ...]} (targets sorted, no duplicates). Every function but `load`/`save` is pure: it never
mutates its argument and does no I/O. A target is `issue:<owner>/<repo>#<n>` or `platform:floor-controller`; anything else is a ValueError.
`load`/`save` are the thin file half (state/waiting-on.json): a missing, corrupt or wrong-typed file reads as empty."""
import json
import os
import re

_SUBSCRIBER = re.compile(r"[A-Za-z0-9_.-]{1,64}")
_TARGET = re.compile(r"issue:[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#[0-9]+|platform:floor-controller")
MAX_TARGET = 200
FILE_NAME = "waiting-on.json"


def check_subscriber(subscriber):
    if not isinstance(subscriber, str) or not _SUBSCRIBER.fullmatch(subscriber):
        raise ValueError("subscriber must match [A-Za-z0-9_.-]{1,64}")
    return subscriber


def check_target(target):
    if not isinstance(target, str) or len(target) > MAX_TARGET or not _TARGET.fullmatch(target):
        raise ValueError("target must be issue:<owner>/<repo>#<n> or platform:floor-controller")
    return target


_VERSION = re.compile(r"[A-Za-z0-9_.+-]{1,64}")


def check_event(event):
    """The event when it is well formed, else ValueError. Kinds: issue-closed (an issue target) and platform-version (the platform target and a version)."""
    if not isinstance(event, dict):
        raise ValueError("event must be a JSON object")
    kind, target = event.get("kind"), check_target(event.get("target"))
    if kind == "issue-closed" and target.startswith("issue:"):
        return {"kind": kind, "target": target}
    if kind == "platform-version" and target == "platform:floor-controller":
        version = event.get("version")
        if not isinstance(version, str) or not _VERSION.fullmatch(version):
            raise ValueError("version must match [A-Za-z0-9_.+-]{1,64}")
        return {"kind": kind, "target": target, "version": version}
    raise ValueError("kind must be issue-closed (issue target) or platform-version (platform target)")


def wake_text(event, subscriber):
    what = "closed" if event["kind"] == "issue-closed" else "version %s" % event["version"]
    return "waiting_on: %s changed (%s); resume %s" % (event["target"], what, subscriber)


def _copy(store):
    return {s: list(t) for s, t in store.items()}


def subscribe(store, subscriber, target):
    """A new store with `subscriber` waiting on `target` (a repeat is a no-op)."""
    check_subscriber(subscriber)
    check_target(target)
    out = _copy(store)
    out[subscriber] = sorted(set(out.get(subscriber, [])) | {target})
    return out


def unsubscribe(store, subscriber, target):
    """A new store without that subscription (absent is a no-op); a subscriber left with nothing is dropped."""
    check_subscriber(subscriber)
    check_target(target)
    out = _copy(store)
    left = [t for t in out.get(subscriber, []) if t != target]
    out.pop(subscriber, None)
    if left:
        out[subscriber] = left
    return out


def list_for(store, subscriber):
    """The sorted targets `subscriber` waits on."""
    check_subscriber(subscriber)
    return sorted(store.get(subscriber, []))


def _matches(event, target):
    if event.get("kind") == "issue-closed":
        return target == event.get("target") and target.startswith("issue:")   # a platform target never wakes on an issue event
    if event.get("kind") == "platform-version":
        return target == event.get("target") == "platform:floor-controller"
    return False


def subscribers_to_wake(store, event):
    """(sorted subscribers to wake, a NEW store with the matching subscriptions cleared). An unknown or malformed event wakes no one."""
    if not isinstance(event, dict):
        return [], _copy(store)
    woken, out = [], {}
    for subscriber, targets in store.items():
        kept = [t for t in targets if not _matches(event, t)]
        if len(kept) != len(targets):
            woken.append(subscriber)
        if kept:
            out[subscriber] = kept
    return sorted(woken), out


def _clean(raw, strict=False):
    """The valid part of a decoded file: a dict of subscriber -> list of targets; anything else is dropped, or (strict) raises ValueError."""
    if not isinstance(raw, dict):
        if strict:
            raise ValueError("not a JSON object")
        return {}
    out = {}
    for subscriber, targets in raw.items():
        try:
            check_subscriber(subscriber)
            if not isinstance(targets, list):
                raise ValueError("%r: targets must be a list" % (subscriber,))
            out[subscriber] = sorted({check_target(t) for t in targets})
        except ValueError:
            if strict:
                raise
    return {s: t for s, t in out.items() if t}


def load(path, strict=False):
    """The store in `path`; empty when the file is missing. A corrupt, unreadable or wrong-typed file reads as empty too, unless `strict`,
    which raises ValueError so a write never replaces a file that could not be read."""
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
        return _clean(raw, strict)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as err:
        if strict:
            raise ValueError("%s is unreadable (%s): move it aside or fix it" % (path, err))
        return {}


def save(path, store, write_private):
    """Write the store through `write_private` (atomic, 0600)."""
    write_private(path, json.dumps(store, indent=2, sort_keys=True) + "\n")


def apply_event(state_dir, event, deliver, write_private):
    """Wake every subscriber the event matches. The cleared store is saved BEFORE any delivery; a subscriber whose `deliver(subscriber, text)`
    raises is put back, so a subscription is never lost silently. Returns {'woken': [...], 'failed': [...]}. A bad event or an unreadable store raises ValueError."""
    event = check_event(event)
    path = os.path.join(str(state_dir), FILE_NAME)
    before = load(path, True)   # an unreadable file is refused (ValueError), never rewritten without its bad entries
    names, cleared = subscribers_to_wake(before, event)
    if not names:
        return {"woken": [], "failed": []}
    save(path, cleared, write_private)
    woken, failed = [], []
    for name in names:
        try:
            deliver(name, wake_text(event, name))
            woken.append(name)
        except Exception:
            failed.append(name)
    if failed:
        back = load(path)   # re-read: a subscription added meanwhile is kept
        for name in failed:
            back = subscribe(back, name, event["target"])
        save(path, back, write_private)
    return {"woken": woken, "failed": failed}


def run(state_dir, argv, write_private):
    """The CLI half: argv is [verb, ...]; returns the text to print. A bad subscriber or target raises ValueError."""
    path = os.path.join(str(state_dir), FILE_NAME)
    store, verb, rest = load(path, True), argv[0], argv[1:]
    if verb == "list":
        names = rest or sorted(store)
        return "\n".join("%s %s" % (n, t) for n in names for t in list_for(store, n))
    if len(rest) != 2:
        raise ValueError("%s needs <subscriber> <target>" % verb)
    change = subscribe if verb == "add" else unsubscribe
    save(path, change(store, rest[0], rest[1]), write_private)
    return ""
