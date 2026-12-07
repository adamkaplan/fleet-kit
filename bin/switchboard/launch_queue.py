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


_FLEETKIT_LAUNCH_QUEUE = []   # S6f-4a: [module or None] once resolved; tests reset it with clear()


def _queue_missing(modname):
    return ImportError("%s did not import: the fleetkit/ directory is missing next to bin/ (install the whole repository, see docs/fleetkit-cutover.md)" % modname)


def _fleetkit_launch_queue():
    """fleetkit.switchboard.launch_queue; an ImportError naming the missing fleetkit/ directory when it does not import (Phase 3: no legacy body answers)."""
    mod = _fleetkit_import(_FLEETKIT_LAUNCH_QUEUE, "fleetkit.switchboard.launch_queue", "queue_fold")
    if mod is None:
        raise _queue_missing("fleetkit.switchboard.launch_queue")
    return mod


def _via_fleetkit_queue(name, *args):
    """The fleetkit function `name`. A QueueError becomes the daemon's FactError (same message); any other failure propagates as it came."""
    mod = _fleetkit_launch_queue()
    try:
        if name == "queue_lines":
            return getattr(mod, name)(*args, parse=load_module("record_json").parse_bounded)
        return getattr(mod, name)(*args)
    except mod.QueueError as err:
        raise FactError(str(err)) from None


def queue_lines(path, keys, tail=None):
    """([(line number, record)], [bad line numbers]): a missing file is empty; a bad line is counted, never raised (delegates to fleetkit)."""
    return _via_fleetkit_queue("queue_lines", path, keys, tail)


def queue_epoch(text):
    """Epoch seconds of an ISO time, or None (delegates to fleetkit)."""
    return _via_fleetkit_queue("queue_epoch", text)


def queue_fold(state_dir):
    """(entries by id, last status by id, bad entry lines, bad status lines) (delegates to fleetkit)."""
    return _via_fleetkit_queue("queue_fold", state_dir)


def queue_view(state_dir, moment):
    """(live entries in launch order; the unreadable line numbers) (delegates to fleetkit)."""
    return _via_fleetkit_queue("queue_view", state_dir, moment)


def queue_append(path, record):
    """ONE O_APPEND write of one JSON line, mode 0600 (delegates to fleetkit). A failure is never retried: the line cap refuses before
    the file is opened (a QueueError, the daemon's FactError with the same message), and any other failure is the daemon's FactError."""
    mod = _fleetkit_launch_queue()
    try:
        return mod.queue_append(path, record)
    except mod.QueueError as err:
        raise FactError(str(err)) from None
    except Exception as err:
        raise FactError("a queue line could not be appended: %s" % err) from None


def queue_age(seconds):
    """Age text of a queued launch (delegates to fleetkit)."""
    mod = _fleetkit_reminders()
    if mod is None:
        raise _queue_missing("fleetkit.switchboard.reminders")
    return mod.queue_age(seconds)


def queue_note(state_dir, key, state, moment, pod=None, reason=None):
    """One status line of the cloud lane's answers (delegates to fleetkit)."""
    return _via_fleetkit_queue("queue_note", state_dir, key, state, moment, pod, reason)


def queue_add(state_dir, lane, fields, moment):
    """The id of the new entry, or a FactError with the one line of the refusal (delegates to fleetkit)."""
    return _via_fleetkit_queue("queue_add", state_dir, lane, fields, moment)


def queue_change(state_dir, lane, key, op, moment, audit, number=None):
    """Priority or cancel by the lane that queued the entry (delegates to fleetkit; the audit line follows the append)."""
    return _via_fleetkit_queue("queue_change", state_dir, lane, key, op, moment, audit, number)


def queue_list_lines(state_dir, moment):
    """One line per live entry, after the unreadable ones (delegates to fleetkit)."""
    return _via_fleetkit_queue("queue_list_lines", state_dir, moment)


def queue_hash(value):
    """The 64 hex characters of a plan hash given as `sha256:<64 hex>` or as bare 64 hex; None for anything else (delegates to fleetkit)."""
    return _via_fleetkit_queue("queue_hash", value)


def _queue_next_notes(state_dir, moment, notes):
    for key, state, reason in notes:
        queue_note(state_dir, key, state, moment, reason=reason) if reason else queue_note(state_dir, key, state, moment)


def queue_next(state_dir, free, moment, live_hash, approvals):
    """(lines to print, entries to launch): the selection is fleetkit's `queue_next_plan`; the view is read and the notes are appended here.
    A fleetkit failure propagates (no note is appended before the selection is whole). An error of `live_hash` other than FactError is
    the caller's and is raised as it came, after the notes due before it are appended."""
    mod = _fleetkit_launch_queue()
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
        out, picked, _ = mod.queue_next_plan(view, free, read, approvals, FactError, notes)
    except Exception:
        if seen:
            _queue_next_notes(state_dir, moment, notes)
            raise seen[0]
        raise
    _queue_next_notes(state_dir, moment, notes)
    return out, picked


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


def _queue_cli(name, *args):
    """The text of the queue command from fleetkit.switchboard.launch_queue_cli; an ImportError naming the missing fleetkit/ directory
    when it does not import, and any failure of the pure text function propagates as it came."""
    mod = _fleetkit_import(_FLEETKIT_LAUNCH_QUEUE_CLI, "fleetkit.switchboard.launch_queue_cli", "queue_join")
    if mod is None:
        raise _queue_missing("fleetkit.switchboard.launch_queue_cli")
    return getattr(mod, name)(*args)


def _queue_help(name):
    return _queue_cli("queue_help", name)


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
            _queue_print(_queue_cli("queue_add_lines", key, wake_failed))
        elif action in ("priority", "cancel"):
            note = queue_change(state_dir, caller, args.id, action, moment, engine.audit, getattr(args, "number", None))
            _queue_print(_queue_cli("queue_change_lines", action, args.id, note))
        elif action == "list":
            _queue_print(_queue_cli("queue_join", queue_list_lines(state_dir, moment)))
        elif action == "next":
            out, _ = queue_next(state_dir, args.free, moment, lambda issue: queue_live_hash(runner, issue), queue_approvals(state_dir))
            _queue_print(_queue_cli("queue_join", out))
        elif action == "status":
            if caller != QUEUE_CLOUD_LANE:
                raise FactError("a status line is appended by %s" % QUEUE_CLOUD_LANE)
            if args.state not in QUEUE_STATES:
                raise FactError("state is one of %s" % ", ".join(QUEUE_STATES))
            if args.id not in queue_fold(state_dir)[0]:
                raise FactError("no queued entry %s" % args.id)
            queue_note(state_dir, args.id, args.state, moment, pod=args.pod, reason=args.reason)
            print(_queue_cli("queue_status_line", args.id, args.state))
    except FactError as err:
        print(_queue_cli("queue_refusal_line", err))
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
