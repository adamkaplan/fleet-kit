"""waiting_on: which subscriber waits on which upstream target (an issue closing, or a platform version event).

The store is a plain dict {subscriber: [target, ...]} (targets sorted, no duplicates). Every function but `load`/`save` is pure: it never
mutates its argument and does no I/O. A target is `issue:<owner>/<repo>#<n>` or `platform:floor-controller`; anything else is a ValueError.
`load`/`save` are the thin file half (state/waiting-on.json): a missing, corrupt or wrong-typed file reads as empty."""
import inspect
import json
import os
import re
import uuid

_SUBSCRIBER = re.compile(r"[A-Za-z0-9_.-]{1,64}")
_TARGET = re.compile(r"issue:[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+#[0-9]+|platform:floor-controller")
_ISSUE_TARGET = re.compile(r"issue:([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)#([0-9]+)")
MAX_TARGET = 200
FILE_NAME = "waiting-on.json"
PENDING_FILE_NAME = "waiting-on-pending.json"
META_FILE_NAME = "waiting-on-meta.json"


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


def periodic_check_text(target, subscriber):
    return "waiting_on: %s still open, check again; resume %s" % (target, subscriber)


def meta_key(subscriber, target):
    return "%s\t%s" % (subscriber, target)


def load_meta(path):
    """Load bounded-wait timestamps `{key: {'subscribed_at': int, 'last_check_wake_at': int}}`; missing/corrupt -> {}."""
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except (FileNotFoundError, OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    out = {}
    for k, v in raw.items():
        if isinstance(k, str) and isinstance(v, dict):
            sa = v.get("subscribed_at")
            lw = v.get("last_check_wake_at", 0)
            if isinstance(sa, int) and not isinstance(sa, bool) and isinstance(lw, int) and not isinstance(lw, bool):
                out[k] = {"subscribed_at": sa, "last_check_wake_at": lw}
    return out


def save_meta(path, meta, write_private):
    if not meta:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        return
    write_private(path, json.dumps(meta, indent=2, sort_keys=True) + "\n")


def wake_dedup_key(event=None, subscriber=None):
    """Fresh per-wake dedup key matching SEND_DEDUP_KEY_RE (^[A-Za-z0-9._:-]{1,96}$).
    Created once when persisted to `waiting-on-pending.json` and kept across retries of that wake,
    so a later re-subscription to the same issue gets a new key and is never swallowed."""
    return "waiting-on:" + uuid.uuid4().hex[:24]


def parse_issue_target(target):
    """Return `(repo, number)` for `issue:<owner>/<repo>#<n>`, else None."""
    if not isinstance(target, str):
        return None
    m = _ISSUE_TARGET.fullmatch(target)
    if not m:
        return None
    return m.group(1), int(m.group(2))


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


def load_pending(path, strict=False):
    """Load durable pending wakes `{dedup_key: {'subscriber': str, 'event': dict}}`.
    Missing -> {}. When `strict=True`, corrupt/unreadable/wrong-typed raises ValueError instead of
    silently returning {} and risking overwriting saved wakes."""
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as err:
        if strict:
            raise ValueError("%s is unreadable (%s): move it aside or fix it" % (path, err))
        return {}
    if not isinstance(raw, dict):
        if strict:
            raise ValueError("%s is not a JSON object" % path)
        return {}
    out = {}
    for dk, entry in raw.items():
        if not isinstance(dk, str) or not dk or not isinstance(entry, dict):
            if strict:
                raise ValueError("%s contains invalid pending entry %r" % (path, dk))
            continue
        try:
            sub = check_subscriber(entry.get("subscriber"))
            ev = check_event(entry.get("event"))
        except ValueError:
            if strict:
                raise
            continue
        out[dk] = {"subscriber": sub, "event": ev}
    return out


def save_pending(path, pending, write_private):
    if not pending:
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass
        return
    write_private(path, json.dumps(pending, indent=2, sort_keys=True) + "\n")


def _call_deliver(deliver, name, text, dedup_key):
    try:
        sig = inspect.signature(deliver)
        accepts_dk = (
            "dedup_key" in sig.parameters
            or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
        )
    except (TypeError, ValueError):
        accepts_dk = False
    if accepts_dk:
        return deliver(name, text, dedup_key=dedup_key)
    return deliver(name, text)


def drain_pending_wakes(state_dir, deliver, write_private):
    """Retry any wake saved to `waiting-on-pending.json` before a crash. Each pending entry keeps its own
    per-wake `dedup_key` across retries for at-most-once delivery. A damaged pending file raises ValueError
    and is never overwritten."""
    pending_path = os.path.join(str(state_dir), PENDING_FILE_NAME)
    pending = load_pending(pending_path, strict=True)
    if not pending:
        return {"woken": [], "failed": []}
    woken, failed = [], []
    remaining = dict(pending)
    for dk in sorted(pending):
        entry = pending[dk]
        name, event = entry["subscriber"], entry["event"]
        try:
            _call_deliver(deliver, name, wake_text(event, name), dk)
            woken.append(name)
            remaining.pop(dk, None)
        except Exception:
            failed.append(name)
    save_pending(pending_path, remaining, write_private)
    return {"woken": woken, "failed": failed}


def apply_event(state_dir, event, deliver, write_private):
    """Wake every subscriber the event matches. Pending wakes are persisted BEFORE clearing `waiting-on.json`,
    and the cleared store is saved BEFORE any delivery so a crash between save and deliver recovers on restart
    without losing the wake. Each wake gets its own fresh `dedup_key` kept across retries. A damaged store or
    damaged pending file raises ValueError and is never overwritten."""
    event = check_event(event)
    path = os.path.join(str(state_dir), FILE_NAME)
    pending_path = os.path.join(str(state_dir), PENDING_FILE_NAME)
    before = load(path, True)   # an unreadable file is refused (ValueError), never rewritten without its bad entries
    pending = load_pending(pending_path, strict=True)
    names, cleared = subscribers_to_wake(before, event)
    if not names:
        return {"woken": [], "failed": []}
    dks = {}
    for name in names:
        dk = wake_dedup_key(event, name)
        dks[name] = dk
        pending[dk] = {"subscriber": name, "event": event}
    save_pending(pending_path, pending, write_private)
    save(path, cleared, write_private)
    woken, failed = [], []
    for name in names:
        try:
            _call_deliver(deliver, name, wake_text(event, name), dks[name])
            woken.append(name)
        except Exception:
            failed.append(name)
    if failed:
        back = load(path)   # re-read: a subscription added meanwhile is kept
        for name in failed:
            back = subscribe(back, name, event["target"])
        save(path, back, write_private)
    # Remove handled entries (both woken and rolled-back-to-waiting-on.json) from pending
    cur_pending = load_pending(pending_path, strict=True)
    for name in names:
        cur_pending.pop(dks[name], None)
    save_pending(pending_path, cur_pending, write_private)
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
