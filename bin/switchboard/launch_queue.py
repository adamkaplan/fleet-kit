# ---- queue (#1786)
# The standing launch queue: `launch-queue.jsonl` (the lanes append) and `launch-queue.status.jsonl` (the cloud lane appends), both in the
# state directory. It decides the order, the staleness and the hash check; it never starts a pod. Temporary home: moves with #1092.

QUEUE_FILE = "launch-queue.jsonl"
QUEUE_STATUS_FILE = "launch-queue.status.jsonl"
QUEUE_LINE_MAX = 2000
QUEUE_STALE_SECONDS = 120 * 60
QUEUE_CLOUD_LANE = "fleet-cloud"
QUEUE_REFUSED = 1
QUEUE_KINDS = ("builder", "tester", "measure")
QUEUE_KEYS = ("id", "enqueued", "lane", "name", "kind", "ask", "brief_file", "base_branch", "wip_branch", "role", "reports_to", "shape",
              "idle", "hard", "priority", "plan_issue", "plan_hash_full", "approved_by", "approved_at", "until")
QUEUE_STATES = ("queued", "waiting", "launched", "refused", "stale", "superseded", "finished")
QUEUE_GONE = ("launched", "finished", "superseded")


def _legacy_queue_append(path, record):
    data = (json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    if len(data) > QUEUE_LINE_MAX + 1:
        raise FactError("a queue line is at most %d bytes" % QUEUE_LINE_MAX)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, data)   # one O_APPEND write: one line, never half read
    finally:
        os.close(fd)


def _legacy_queue_lines(path, keys, tail=None):
    """([(line number, record)], [bad line numbers]): a missing file is empty; a bad line is counted, never raised."""
    try:
        with open(str(path), "rb") as handle:
            if tail:
                handle.seek(0, os.SEEK_END)
                handle.seek(max(0, handle.tell() - tail))
            raw = handle.read()
    except FileNotFoundError:
        return [], []
    except OSError:
        return [], [0]
    good, bad = [], []
    for number, line in enumerate(raw.split(b"\n"), 1):
        if not line.strip():
            continue
        try:
            if len(line) > QUEUE_LINE_MAX:
                raise ValueError("long")
            record = load_module("record_json").parse_bounded(line.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            bad.append(number)
            continue
        if isinstance(record, dict) and all(isinstance(record.get(key), str) for key in keys):
            good.append((number, record))
        else:
            bad.append(number)
    return good, bad


def _legacy_queue_epoch(text):
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except (ValueError, AttributeError):
        return None


def _legacy_queue_fold(state_dir):
    """(entries by id in file order, last status by id, bad entry lines, bad status lines): the last line of an id decides."""
    entries, status = {}, {}
    lines, bad = _legacy_queue_lines(Path(state_dir) / QUEUE_FILE, ("id",))
    for number, rec in lines:
        key = rec["id"]
        if rec.get("op") is None:
            if isinstance(rec.get("name"), str) and (key not in entries or entries[key]["lane"] == rec.get("lane")):
                entries[key] = dict(rec, line=number)
            else:
                bad.append(number)
        elif key in entries and rec.get("lane") == entries[key]["lane"]:
            if rec["op"] == "priority" and isinstance(rec.get("priority"), int):
                entries[key]["priority"] = rec["priority"]
            elif rec["op"] == "cancel":
                entries[key]["cancelled"] = True
    rows, bad_status = _legacy_queue_lines(Path(state_dir) / QUEUE_STATUS_FILE, ("id", "state"))
    for _, rec in rows:
        status[rec["id"]] = rec
    return entries, status, sorted(bad), bad_status


def _legacy_queue_view(state_dir, moment):
    """(live entries in launch order, each with age, state and stale; the unreadable line numbers)."""
    entries, status, bad, bad_status = _legacy_queue_fold(state_dir)
    view = []
    for key, entry in entries.items():
        last = status.get(key) or {}
        if entry.get("cancelled") or last.get("state") in QUEUE_GONE:
            continue
        queued = _legacy_queue_epoch(entry.get("enqueued") or "")
        until = _legacy_queue_epoch(entry["until"]) if isinstance(entry.get("until"), str) else None
        age = moment - queued if queued is not None else QUEUE_STALE_SECONDS + 1
        stale = moment > until if until is not None else age > QUEUE_STALE_SECONDS
        refused = last.get("state") == "refused" and last.get("rev", 0) >= entry["line"]
        priority = entry["priority"] if isinstance(entry.get("priority"), int) else 5
        view.append(dict(entry, age=age, state=last.get("state") or "queued", reason=last.get("reason"), stale=stale, skipped=refused, order=(priority, queued or 0, key)))
    view.sort(key=lambda item: item["order"])
    return view, bad + bad_status


_FLEETKIT_LAUNCH_QUEUE = []   # S6f-4a: [module or None] once resolved; tests reset it with clear()


def _fleetkit_launch_queue():
    """fleetkit.switchboard.launch_queue, or None when it does not import."""
    return _fleetkit_import(_FLEETKIT_LAUNCH_QUEUE, "fleetkit.switchboard.launch_queue", "queue_fold")


def _via_fleetkit_queue(name, legacy, *args):
    """The fleetkit read when there is one, else the legacy body. A QueueError becomes the daemon's FactError (same message); any
    other fleetkit failure is written to standard error (every time), then the legacy body answers. Never raises on its own."""
    mod = _fleetkit_launch_queue()
    fn = getattr(mod, name, None) if mod is not None else None
    if fn is None:
        return legacy(*args)
    try:
        if name == "queue_lines":
            return fn(*args, parse=load_module("record_json").parse_bounded)
        return fn(*args)
    except getattr(mod, "QueueError", ()) as err:
        raise FactError(str(err)) from None
    except Exception as err:
        _fleetkit_note(name, err)
        return legacy(*args)


def queue_lines(path, keys, tail=None):
    """([(line number, record)], [bad line numbers]): a missing file is empty; a bad line is counted, never raised (delegates to fleetkit)."""
    return _via_fleetkit_queue("queue_lines", _legacy_queue_lines, path, keys, tail)


def queue_epoch(text):
    """Epoch seconds of an ISO time, or None (delegates to fleetkit when it imports)."""
    return _via_fleetkit_queue("queue_epoch", _legacy_queue_epoch, text)


def queue_fold(state_dir):
    """(entries by id, last status by id, bad entry lines, bad status lines) (delegates to fleetkit when it imports)."""
    return _via_fleetkit_queue("queue_fold", _legacy_queue_fold, state_dir)


def queue_view(state_dir, moment):
    """(live entries in launch order; the unreadable line numbers) (delegates to fleetkit when it imports)."""
    return _via_fleetkit_queue("queue_view", _legacy_queue_view, state_dir, moment)


def queue_append(path, record):
    """ONE O_APPEND write of one JSON line, mode 0600 (delegates to fleetkit when it imports). A function that appends must never append
    twice, and a size probe cannot prove nothing was written under concurrent appenders, so a failure is never retried: the line cap
    refuses before the file is opened (a QueueError, the daemon's FactError), and any other failure is noted on standard error and
    re-raised as the daemon's FactError. The legacy body answers only when fleetkit is absent."""
    mod = _fleetkit_launch_queue()
    fn = getattr(mod, "queue_append", None) if mod is not None else None
    if fn is None:
        return _legacy_queue_append(path, record)
    try:
        return fn(path, record)
    except getattr(mod, "QueueError", ()) as err:
        raise FactError(str(err)) from None
    except Exception as err:
        _fleetkit_note("queue_append", err)
        raise FactError("a queue line could not be appended: %s" % err) from None


def _legacy_queue_age(seconds):
    return "%dm" % (max(seconds, 0) // 60) if seconds < 7200 else "%dh" % (seconds // 3600)


def queue_age(seconds):
    """Age text of a queued launch (delegates to fleetkit when it imports)."""
    return _via_fleetkit("queue_age", _legacy_queue_age, seconds)


def _via_fleetkit_queue_write(name, legacy, files, *args):
    """A composite that appends: the fleetkit one when there is one, else the legacy body. A QueueError becomes the daemon's FactError
    (same message). On any other fleetkit failure one line goes to standard error; the legacy body then answers only when no byte
    was appended to `files` (their sizes are as before the call), else the call raises FactError and is never retried: a concurrent
    appender can make a failed write report may have appended although this call wrote no line (the size check cannot tell them
    apart)."""
    mod = _fleetkit_launch_queue()
    fn = getattr(mod, name, None) if mod is not None else None
    if fn is None:
        return legacy(*args)
    before = [_queue_size(f) for f in files]
    try:
        return fn(*args)
    except getattr(mod, "QueueError", ()) as err:
        raise FactError(str(err)) from None
    except Exception as err:
        _fleetkit_note(name, err)
        if [_queue_size(f) for f in files] != before:
            raise FactError("%s failed after a queue line may have been appended: %s" % (name, err)) from None
        # fallback only while nothing was appended (owner confirmation of P15 pending)
        return legacy(*args)


def _queue_size(path):
    try:
        return Path(path).stat().st_size
    except OSError:
        return None


def _legacy_queue_note(state_dir, key, state, moment, pod=None, reason=None):
    """One status line of the cloud lane's answers; `rev` is how many lines of the queue it has seen."""
    seen = max([n for n, _ in _legacy_queue_lines(Path(state_dir) / QUEUE_FILE, ("id",))[0]] or [0])
    rec = {"id": key, "state": state, "at": iso(moment), "rev": seen}
    if pod:
        rec["pod"] = pod
    if reason:
        rec["reason"] = reason
    _legacy_queue_append(Path(state_dir) / QUEUE_STATUS_FILE, rec)


def _legacy_queue_add(state_dir, lane, fields, moment):
    """The id of the new entry, or a FactError with the one line of the refusal."""
    view, _ = _legacy_queue_view(state_dir, moment)
    if any(item["name"] == fields.get("name") for item in view):
        raise FactError("%s is already queued" % fields.get("name"))
    if not isinstance(fields.get("ask"), int):
        raise FactError("--ask is required: the issue number the pod works under")
    if fields.get("kind") not in QUEUE_KINDS:
        raise FactError("kind is one of %s" % ", ".join(QUEUE_KINDS))
    if not (isinstance(fields.get("name"), str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", fields["name"])):
        raise FactError("name is 1 to 64 letters, digits, dots, dashes")
    if not (isinstance(fields.get("brief_file"), str) and fields["brief_file"].startswith("/")):
        raise FactError("brief_file is the absolute path of the brief")
    if fields.get("kind") == "builder":
        issue = fields.get("plan_issue")
        if isinstance(issue, str) and re.fullmatch(r"[0-9]+", issue):
            if not (isinstance(fields.get("repo"), str) and re.fullmatch(r"[^/\s#]+/[^/\s#]+", fields["repo"])):
                raise FactError("plan_issue %s is a bare number: give --repo owner/repo or the whole owner/repo#N" % issue)
            fields = dict(fields, plan_issue="%s#%s" % (fields["repo"], issue))
        elif not (isinstance(issue, str) and re.fullmatch(r"[^/\s#]+/[^/\s#]+#[0-9]+", issue)):
            raise FactError("plan_issue is owner/repo#N, the form of the plan.approved audit event")
    digits = re.sub(r"[^0-9]", "", iso(moment))
    key = "q-%s-%s-%s" % (digits[:8], digits[8:14], fields.get("ask"))
    entry = {k: v for k, v in fields.items() if k in QUEUE_KEYS and v is not None}
    entry.update(id=key, enqueued=iso(moment), lane=lane)
    _legacy_queue_append(Path(state_dir) / QUEUE_FILE, entry)
    return key


def _legacy_queue_change(state_dir, lane, key, op, moment, audit, number=None):
    """Priority or cancel by the lane that queued the entry: one line appended, one audit line."""
    entries, _, _, _ = _legacy_queue_fold(state_dir)
    entry = entries.get(key)
    if entry is None or entry.get("cancelled"):
        raise FactError("no queued entry %s" % key)
    if entry["lane"] != lane:
        raise FactError("%s was queued by %s, not by %s: refused" % (key, entry["lane"], lane))
    if op == "priority" and not (isinstance(number, int) and 0 <= number <= 100):
        raise FactError("priority is a whole number from 0 to 100 (the plan gives no range): %r" % (number,))
    last = _legacy_queue_fold(state_dir)[1].get(key) or {}
    note = "note: %s is refused (%s); it stays skipped until its lane appends a replacement line" % (key, last.get("reason")) if last.get("state") == "refused" else None
    rec = {"id": key, "op": op, "lane": lane, "at": iso(moment)}
    old = entry.get("priority")
    if op == "priority":
        rec["priority"] = number
    _legacy_queue_append(Path(state_dir) / QUEUE_FILE, rec)
    if audit is not None:
        audit.append("cli", "queue." + op, entry["name"], {"lane": lane, "id": key, "name": entry["name"], "old": old, "new": number})
    return note


def queue_note(state_dir, key, state, moment, pod=None, reason=None):
    """One status line of the cloud lane's answers (delegates to fleetkit; the write rule is _via_fleetkit_queue_write's)."""
    return _via_fleetkit_queue_write("queue_note", _legacy_queue_note, [Path(state_dir) / QUEUE_STATUS_FILE], state_dir, key, state, moment, pod, reason)


def queue_add(state_dir, lane, fields, moment):
    """The id of the new entry, or a FactError with the one line of the refusal (delegates to fleetkit)."""
    return _via_fleetkit_queue_write("queue_add", _legacy_queue_add, [Path(state_dir) / QUEUE_FILE], state_dir, lane, fields, moment)


def queue_change(state_dir, lane, key, op, moment, audit, number=None):
    """Priority or cancel by the lane that queued the entry (delegates to fleetkit; the audit line follows the append)."""
    return _via_fleetkit_queue_write("queue_change", _legacy_queue_change, [Path(state_dir) / QUEUE_FILE], state_dir, lane, key, op, moment, audit, number)


def queue_list_lines(state_dir, moment):
    """One line per live entry, after the unreadable ones (delegates to fleetkit when it imports)."""
    return _via_fleetkit_queue("queue_list_lines", _legacy_queue_list_lines, state_dir, moment)


def _legacy_queue_hash(value):
    """The 64 hex characters of a plan hash given as `sha256:<64 hex>` or as bare 64 hex; None for anything else."""
    text = value[7:] if isinstance(value, str) and value.startswith("sha256:") else value
    return text if isinstance(text, str) and re.fullmatch(r"[0-9a-f]{64}", text) else None


def queue_hash(value):
    """The 64 hex characters of a plan hash given as `sha256:<64 hex>` or as bare 64 hex; None for anything else (delegates to fleetkit)."""
    return _via_fleetkit_queue("queue_hash", _legacy_queue_hash, value)


def _queue_next_notes(state_dir, moment, notes):
    for key, state, reason in notes:
        queue_note(state_dir, key, state, moment, reason=reason) if reason else queue_note(state_dir, key, state, moment)


def queue_next(state_dir, free, moment, live_hash, approvals):
    """(lines to print, entries to launch): the selection is fleetkit's `queue_next_plan`; the view is read and the notes are appended here.
    A fleetkit failure writes one stderr line and the legacy body answers; no note is appended before the selection is whole, so the
    fallback never repeats a write. An error of `live_hash` other than FactError is the caller's and is raised as it came."""
    mod = _fleetkit_launch_queue()
    fn = getattr(mod, "queue_next_plan", None) if mod is not None else None
    if fn is None:
        return _legacy_queue_next(state_dir, free, moment, live_hash, approvals)
    if free <= 0:
        return [], []
    seen, notes = [], []

    def read(issue):
        try:
            return live_hash(issue)
        except FactError:
            raise
        except Exception as err:
            seen.append(err)
            raise
    try:
        view, _ = queue_view(state_dir, moment)
        out, picked, _ = fn(view, free, read, approvals, FactError, notes)
    except Exception as err:
        if seen:   # the legacy body had appended the notes due before the failing read: so does this path
            _queue_next_notes(state_dir, moment, notes)
            raise seen[0]
        _fleetkit_note("queue_next", err)
        return _legacy_queue_next(state_dir, free, moment, live_hash, approvals)
    _queue_next_notes(state_dir, moment, notes)
    return out, picked


def _legacy_queue_next(state_dir, free, moment, live_hash, approvals):
    """(lines to print, entries to launch): `live_hash(issue)` is the live plan hash or None; `approvals` is a set of (issue, plan_hash)."""
    out, picked = [], []
    if free <= 0:
        return out, picked
    view, _ = _legacy_queue_view(state_dir, moment)
    for item in view:
        if len(picked) >= free:
            break
        key, name = item["id"], item["name"]
        if item["stale"]:
            if item["state"] != "stale":
                _legacy_queue_note(state_dir, key, "stale", moment)
            out.append("stale: %s, queued %s ago" % (name, _legacy_queue_age(item["age"])))
            continue
        if item["skipped"]:
            continue
        if item["kind"] == "builder":
            full = _legacy_queue_hash(item.get("plan_hash_full"))
            if full is None:
                _legacy_queue_note(state_dir, key, "refused", moment, reason="no-plan-hash")
                continue
            try:
                live = _legacy_queue_hash(live_hash(item.get("plan_issue")))
                if live is None:
                    raise FactError("no 64-hex plan hash")
            except FactError as err:
                why = "hash-unread: %s" % err   # waiting, not refused: a read that failed may succeed at the next slot
                if item["state"] != "waiting" or item.get("reason") != why:
                    _legacy_queue_note(state_dir, key, "waiting", moment, reason=why)
                out.append("not launched: %s: the live plan hash could not be read: %s" % (name, err))
                continue
            if live != full:
                _legacy_queue_note(state_dir, key, "refused", moment, reason="hash-mismatch %s" % live[:8])
                out.append("not launched: %s: the live plan hash %s is not the one the entry needs %s" % (name, live[:8], full[:8]))
                continue
            if (item.get("plan_issue"), full) not in approvals:   # approvals hold normalised hashes
                _legacy_queue_note(state_dir, key, "refused", moment, reason="no-approval")
                continue
        picked.append(item)
        out.append(json.dumps({k: v for k, v in item.items() if k in QUEUE_KEYS}, sort_keys=True))
    return out, picked


def _legacy_queue_list_lines(state_dir, moment):
    view, bad = _legacy_queue_view(state_dir, moment)
    lines = ["unreadable: line %d" % number for number in bad]
    for item in view:
        lines.append("%s %s p%s age %s %s%s" % (item["id"], item["name"], item.get("priority"), _legacy_queue_age(item["age"]), item["state"],
                                                " stale" if item["stale"] else ""))
    return lines


def queue_live_hash(runner, issue):
    """The live plan hash of the plan issue, read the way `plan check` reads it; a FactError naming the cause when it cannot be read."""
    try:
        done = runner([sys.executable, sys.argv[0], "plan", "check", str(issue), "--json"], capture_output=True, text=True, timeout=60)
    except Exception as err:
        raise FactError("%s: %s" % (type(err).__name__, str(err)[:100]))
    try:
        got = load_module("record_json").parse_bounded(done.stdout)
    except Exception:
        raise FactError("plan check printed no JSON: %s" % (done.stdout or "").strip()[:100])
    if not isinstance(got, dict):
        raise FactError("plan check printed no JSON object")
    if got.get("result") == "error":
        raise FactError("plan check says: %s" % str(got.get("error"))[:100])
    if not got.get("plan_hash"):
        raise FactError("plan check gave no plan_hash")
    return got["plan_hash"]


def queue_approvals(state_dir):
    rows, _ = queue_lines(Path(state_dir) / "audit.jsonl", ("event",), tail=8 * 1024 * 1024)
    found = set()
    for _, rec in rows:
        detail = rec.get("detail")
        if rec["event"] == "plan.approved" and isinstance(detail, dict):
            found.add((detail.get("issue"), queue_hash(detail.get("plan_hash"))))
    return found


_FLEETKIT_LAUNCH_QUEUE_CLI = []   # fk-t19: [module or None] once resolved; tests reset it with clear()


def _legacy_queue_add_lines(key, wake_failed):
    return [str(key)] + (["queue: the wake failed; the entry %s is written" % key] if wake_failed else [])


def _legacy_queue_change_lines(action, key, note):
    return ["%s: %s" % (action, key)] + ([note] if note else [])


def _legacy_queue_join(lines):
    return "\n".join(lines) if lines else None


def _legacy_queue_status_line(key, state):
    return "status: %s %s" % (key, state)


def _legacy_queue_refusal_line(err):
    return "queue: %s" % err


_LEGACY_QUEUE_HELP = {
    "queue": "The standing launch queue: add, change, list; the cloud lane reads it at a free slot",
    "add": "Queue one pod to launch",
    "list": "The queue in launch order",
    "next": "The entries to launch at FREE free slots",
    "status": "The cloud lane's answer for an entry",
    "add-repo": "owner/repo for a bare --plan-issue number",
}


def _legacy_queue_help(name):
    if name in ("priority", "cancel"):
        return "%s an entry you queued" % name.capitalize()
    return _LEGACY_QUEUE_HELP[name]


def _queue_cli(name, legacy, *args):
    """The text of the queue command from fleetkit.switchboard.launch_queue_cli when it answers, else the legacy body. A fleetkit
    failure writes one stderr line and the legacy body answers (the owner decision P15 of docs/fleetkit-cutover.md); the text is
    pure, so the fallback never repeats a write."""
    mod = _fleetkit_import(_FLEETKIT_LAUNCH_QUEUE_CLI, "fleetkit.switchboard.launch_queue_cli", "queue_join")
    fn = getattr(mod, name, None) if mod is not None else None
    if fn is None:
        return legacy(*args)
    try:
        return fn(*args)
    except Exception as err:
        _fleetkit_note(name, err)
        return legacy(*args)


def _queue_help(name):
    return _queue_cli("queue_help", _legacy_queue_help, name)


def _queue_print(text):
    if text is not None:
        print("\n".join(text) if isinstance(text, list) else text)


def cmd_queue(args, runner, now):
    engine, _, _ = build_engine(runner, now, "cli")
    caller = identify_caller(engine.herdr, engine.v2, os.environ)
    state_dir, moment, action = str(engine.state_dir), now(), args.queue_action
    try:
        if action == "add":
            fields = {k: getattr(args, k) for k in QUEUE_KEYS if hasattr(args, k)}
            fields["repo"] = args.repo
            key = queue_add(state_dir, caller, fields, moment)
            wake_failed = False
            try:
                engine.send(caller, QUEUE_CLOUD_LANE, "entry %s queued" % key)
            except Exception:   # the entry is written: a failed wake never fails the add
                wake_failed = True
            _queue_print(_queue_cli("queue_add_lines", _legacy_queue_add_lines, key, wake_failed))
        elif action in ("priority", "cancel"):
            note = queue_change(state_dir, caller, args.id, action, moment, engine.audit, getattr(args, "number", None))
            _queue_print(_queue_cli("queue_change_lines", _legacy_queue_change_lines, action, args.id, note))
        elif action == "list":
            _queue_print(_queue_cli("queue_join", _legacy_queue_join, queue_list_lines(state_dir, moment)))
        elif action == "next":
            out, _ = queue_next(state_dir, args.free, moment, lambda issue: queue_live_hash(runner, issue), queue_approvals(state_dir))
            _queue_print(_queue_cli("queue_join", _legacy_queue_join, out))
        elif action == "status":
            if caller != QUEUE_CLOUD_LANE:
                raise FactError("a status line is appended by %s" % QUEUE_CLOUD_LANE)
            if args.state not in QUEUE_STATES:
                raise FactError("state is one of %s" % ", ".join(QUEUE_STATES))
            if args.id not in queue_fold(state_dir)[0]:
                raise FactError("no queued entry %s" % args.id)
            queue_note(state_dir, args.id, args.state, moment, pod=args.pod, reason=args.reason)
            print(_queue_cli("queue_status_line", _legacy_queue_status_line, args.id, args.state))
    except FactError as err:
        print(_queue_cli("queue_refusal_line", _legacy_queue_refusal_line, err))
        return QUEUE_REFUSED
    return EXIT_OK


def add_queue_parsers(sub):
    queue = sub.add_parser("queue", help=_queue_help("queue"))
    actions = queue.add_subparsers(dest="queue_action", required=True)
    add = actions.add_parser("add", help=_queue_help("add"))
    for flag in QUEUE_KEYS:
        if flag not in ("id", "enqueued", "lane"):
            add.add_argument("--" + flag.replace("_", "-"), dest=flag, default=None, type=int if flag in ("ask", "priority", "idle", "hard") else str)
    add.add_argument("--repo", default=None, help=_queue_help("add-repo"))
    for action in ("priority", "cancel"):
        one = actions.add_parser(action, help=_queue_help(action))
        one.add_argument("id")
        if action == "priority":
            one.add_argument("number", type=int)
    actions.add_parser("list", help=_queue_help("list"))
    nxt = actions.add_parser("next", help=_queue_help("next"))
    nxt.add_argument("--free", type=int, required=True)
    status = actions.add_parser("status", help=_queue_help("status"))
    status.add_argument("id")
    status.add_argument("state")
    status.add_argument("--pod")
    status.add_argument("--reason")
