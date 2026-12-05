# ---- reminders

def _legacy_parse_when(text, now):
    """`30m`, `+2h`, `1d` (from now), or an ISO-8601 time with an offset or `Z`. Epoch seconds."""
    match = re.fullmatch(r"\+?([0-9]+)([smhd])", text.strip())
    if match:
        return now + int(match.group(1)) * REMINDER_UNITS[match.group(2)]
    try:
        moment = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        raise ReminderError("when must be a delay such as 30m, 2h or 1d, or an ISO time with a zone "
                            "such as 2030-01-02T09:00:00Z, got %r" % text) from None
    if moment.tzinfo is None:
        raise ReminderError("when %r has no time zone; add Z or an offset" % text)
    return moment.timestamp()


def parse_when(text, now):
    """Epoch seconds of `30m`, `+2h`, `1d` or an ISO time with a zone (delegates to fleetkit when it imports)."""
    return _via_fleetkit("parse_when", _legacy_parse_when, text, now)


class ReminderError(FactError):
    """reminders.json cannot be read or written, or a reminder cannot be made."""


@contextmanager
def reminders_lock(state_dir):
    """Serialises the CLI and the daemon around the read-modify-write of reminders.json."""
    fd = os.open(str(Path(state_dir) / REMINDER_LOCK), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _legacy_read_reminders(state_dir):
    path = Path(state_dir) / REMINDERS
    try:
        raw = load_module("record_json").parse_bounded(path.read_text())
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as err:
        raise ReminderError("cannot read %s: %s" % (path, err)) from None
    items = raw.get("reminders") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        raise ReminderError("%s must hold {\"reminders\": [...]}" % path)
    for item in items:
        if not (isinstance(item, dict) and isinstance(item.get("id"), str) and isinstance(item.get("to"), str)
                and _is_number(item.get("at")) and isinstance(item.get("text"), str)):
            raise ReminderError("%s has a reminder without id, to, at and text: %r" % (path, item))
        if item.get("condition") is not None and not isinstance(item["condition"], dict):
            raise ReminderError("%s has a reminder whose condition is not an object: %r" % (path, item))
    return items


def _legacy_write_reminders(state_dir, items):
    """Replace reminders.json atomically, mode 0600: a crash leaves the old file or the new one."""
    path = Path(state_dir) / REMINDERS
    temp = path.with_name("%s.%d.tmp" % (REMINDERS, os.getpid()))
    fd = os.open(str(temp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w") as handle:
            json.dump({"reminders": items}, handle, indent=1, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(str(temp), str(path))
    except BaseException:
        try:
            os.unlink(str(temp))
        except OSError:
            pass
        raise


LATE_NOTE_SECONDS = 300
TEXT_CAP = 4000  # mirrors MESSAGE_CAP in bin/fleet-switchboard: a text over it is refused on the command line and carried in parts from `--text-file` (#1355)
TEXT_FILE_MAX = 100000  # characters of a `--text-file`: about 30 parts, well inside the 50-part bound of the parts carrier, so nothing is ever refused after arming


REMINDER_TTL_MAX = 86400   # #1563: the longest ttl `remind --ttl` takes


def _legacy_parse_ttl(text):
    """`--ttl 30m` (seconds, minutes, hours, days) as whole seconds, 1 to 24 hours; ReminderError otherwise (one line)."""
    match = re.fullmatch(r"([0-9]{1,9})([smhd])", str(text).strip())
    seconds = int(match.group(1)) * REMINDER_UNITS[match.group(2)] if match else 0
    if not match or seconds < 1 or seconds > REMINDER_TTL_MAX:
        raise ReminderError("--ttl must be a duration such as 30m or 2h, from 1s to 24h, got %r" % str(text)[:40])
    return seconds


def _legacy_ttl_text(seconds):
    """1800 as `30m`: the largest unit that divides it exactly."""
    seconds = int(seconds)
    for unit, size in (("h", 3600), ("m", 60)):
        if seconds % size == 0:
            return "%d%s" % (seconds // size, unit)
    return "%ds" % seconds


_FLEETKIT_REMINDERS = []   # S6f-1a: [module or None, then names already noted] once resolved (see docs/fleetkit-cutover.md); tests reset it with clear()


def _fleetkit_import(cache, modname, probe):
    """The fleetkit module `modname`, or None when it does not import. Resolved once into `cache`, never raises (the fsm4 hook's idiom)."""
    if cache:
        return cache[0]
    found = None
    import sys as _s
    try:
        import os.path as _p
        for attempt in (1, 2):
            try:
                found = __import__(modname, fromlist=[probe])
                break
            except ImportError:
                root = _p.dirname(_p.dirname(_p.abspath(__file__)))
                if attempt == 2 or root in _s.path:
                    raise
                _s.path.insert(0, root)
    except Exception as err:   # absent fleetkit is the documented legacy case; any other import failure is said once
        found = None
        if not (isinstance(err, ModuleNotFoundError) and str(getattr(err, "name", "")).startswith("fleetkit")):
            _s.stderr.write("%s did not import (%s: %s); the legacy bodies answer\n" % (modname, type(err).__name__, err))
    cache.append(found)
    return found


def _fleetkit_reminders():
    """fleetkit.switchboard.reminders, or None when it does not import."""
    return _fleetkit_import(_FLEETKIT_REMINDERS, "fleetkit.switchboard.reminders", "parse_ttl")


def _fleetkit_note(name, err):
    """One standard-error line per fleetkit failure (S6f-1b): a persistent fault is never masked by the fallback."""
    import sys as _s
    _s.stderr.write("fleetkit %s failed (%s: %s); the legacy body answered\n" % (name, type(err).__name__, err))


def _via_fleetkit(name, legacy, *args):
    """The fleetkit function when there is one, else the legacy body. A fleetkit refusal becomes the daemon's ReminderError (same
    message); any other fleetkit failure is written to standard error (every time), then the legacy body answers."""
    mod = _fleetkit_reminders()
    fn = getattr(mod, name, None) if mod is not None else None
    if fn is None:
        return legacy(*args)
    try:
        return fn(*args)
    except getattr(mod, "ReminderError", ()) as err:
        raise ReminderError(str(err)) from None
    except Exception as err:
        _fleetkit_note(name, err)
        return legacy(*args)


_FLEETKIT_REMINDERS_STORE = []   # S6f-1b: [module or None] once resolved; tests reset it with clear()


def _fleetkit_reminders_store():
    """fleetkit.switchboard.reminders_store, or None when it does not import."""
    return _fleetkit_import(_FLEETKIT_REMINDERS_STORE, "fleetkit.switchboard.reminders_store", "read_reminders")


def _via_fleetkit_store(name, legacy, *args):
    """As _via_fleetkit for the store. A write that failed inside fleetkit has not replaced reminders.json (the write is one
    os.replace, last), so the legacy retry cannot leave two different contents; every failure is written to standard error."""
    mod = _fleetkit_reminders_store()
    fn = getattr(mod, name, None) if mod is not None else None
    if fn is None:
        return legacy(*args)
    try:
        return fn(*args, parse=load_module("record_json").parse_bounded) if name == "read_reminders" else fn(*args)
    except getattr(mod, "ReminderError", ()) as err:
        raise ReminderError(str(err)) from None
    except Exception as err:
        _fleetkit_note(name, err)
        return legacy(*args)


def read_reminders(state_dir):
    """reminders.json as a list (delegates to fleetkit with the daemon's own bounded parse; the legacy body is the fallback)."""
    return _via_fleetkit_store("read_reminders", _legacy_read_reminders, state_dir)


def write_reminders(state_dir, items):
    """Replace reminders.json atomically, mode 0600 (delegates to fleetkit; the legacy body is the fallback)."""
    return _via_fleetkit_store("write_reminders", _legacy_write_reminders, state_dir, items)


def parse_ttl(text):
    """`--ttl 30m` as whole seconds, 1 to 24 hours; ReminderError otherwise (delegates to fleetkit when it imports)."""
    return _via_fleetkit("parse_ttl", _legacy_parse_ttl, text)


def ttl_text(seconds):
    """1800 as `30m`: the largest unit that divides it exactly (delegates to fleetkit when it imports)."""
    return _via_fleetkit("ttl_text", _legacy_ttl_text, seconds)


def add_reminder(state_dir, to, at, created, text, issue=None, sender=None, repo=None, condition=None, key=None, wake_class=None, ttl=None, every=None, check_chain=False):
    if not isinstance(to, str) or not to.strip():
        raise ReminderError("a reminder needs the name of the agent it is for")
    if not text.strip():
        raise ReminderError("a reminder needs text")
    item = {"id": uuid.uuid4().hex[:12], "to": to, "at": float(at), "created": float(created),
            "text": text, "issue": issue, "from": sender}
    if repo:
        item["repo"] = repo  # PR 15: the repo `issue` is in
    if wake_class:
        item["wake_class"] = wake_class  # #1275: folded with the sweep and triage items of the same wake
    if condition:
        item["condition"] = dict(condition)  # checked when it is due: {"unless_report_from", "since"} or {"while_running"}
    if key:
        item["key"] = key
    if ttl:
        item["ttl"] = int(ttl)   # #1563: seconds after `at` past which the copy is dropped, audited
    if every:
        item["every"] = int(every)   # #2544: seconds; the daemon arms the next tick on the 15-minute UTC grid when this one is delivered
    with reminders_lock(state_dir):
        items = read_reminders(state_dir)
        refusal = self_poll_chain(state_dir, sender, to, at, created, bool(key or every)) if check_chain else None   # #2544: check and write are one critical section
        if refusal:
            raise ReminderError(refusal)
        if key and isinstance(sender, str) and sender.strip():   # one pending per owner and key; another owner or key, a fired one and a sender-less one are never touched
            items = [i for i in items if not (i.get("key") == key and i.get("from") == sender and i.get("at", 0) > created)]
        write_reminders(state_dir, items + [item])
    return item


# ---- repeats (#1275): a reminder repeated for the same (kind, subject, state) is delivered once per REPEAT_WINDOW

REPEAT_WINDOW = 6 * 3600
REPEAT_FILE = "reminder-repeats.json"
RECORD_CAP = 1000000   # bytes a state record may have before it is not read


def read_record_file(path, cap=RECORD_CAP):
    """THE safe reader of a small JSON state record: never follows a symlink, never blocks on a FIFO or device, refuses a file that is not
    regular or is over `cap` bytes. Returns the parsed value or None (missing, unsafe, too big or damaged)."""
    try:
        fd = os.open(str(path), os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > cap:
            return None
        data = os.read(fd, cap + 1)
    except OSError:
        return None
    finally:
        os.close(fd)
    try:
        return load_module("record_json").parse_bounded(data.decode("utf-8"))
    except (ValueError, UnicodeError):
        return None


def _repeat_read(state_dir):
    raw = read_record_file(Path(state_dir) / REPEAT_FILE)
    return raw if isinstance(raw, dict) else {}


def last_send_at(state_dir, sender, recipient):
    """When `sender` last sent to `recipient` (last-reports.json `send_to`), or None."""
    try:
        entry = _read_small(state_dir, LAST_REPORT_FILE).get(sender, {})
        sent = (entry.get("send_to") or {}).get(recipient)
    except (OSError, AttributeError):
        return None
    return float(sent) if _is_number(sent) else None


def repeat_key(kind, subject, to):
    return "%s|%s|%s" % (kind, subject, to)


def repeat_held(state_dir, to, kind, subject, state, now, first=False, answered_at=None, window=None):
    """True when a reminder of this (kind, subject, state) for `to` is a repeat to hold back. Writes nothing.
    A first sight, a changed state and a `first` report are never held (an owner wait, a held PR and the FIRST report of a dead or blocked agent
    are not repeats). An unchanged state is held for `window` seconds (6 hours) after it was delivered. ANSWERED means `answered_at`: the
    recipient's own send to the item's subject since the finding; it silences an unchanged state for `window` after the answer, never longer.
    A clock that went backwards (now before the record) is no reason to hold: it is due."""
    window = REPEAT_WINDOW if window is None else window
    before = _repeat_read(state_dir).get(repeat_key(kind, subject, to))
    if first or not (isinstance(before, dict) and before.get("state") == state and _is_number(before.get("at"))):
        return False
    if now < before["at"]:
        return False
    if answered_at is not None and answered_at >= before["at"] and now - answered_at < window:
        return True
    return now - before["at"] < window


def repeat_record(state_dir, to, kind, subject, state, now, window=None):
    """Remember that this (kind, subject, state) was delivered at `now`; forgets the keys older than twice the window."""
    window = REPEAT_WINDOW if window is None else window
    with reminders_lock(state_dir):
        known = _repeat_read(state_dir)
        known[repeat_key(kind, subject, to)] = {"state": state, "at": float(now)}
        known = {k: v for k, v in known.items() if isinstance(v, dict) and _is_number(v.get("at")) and not now - v["at"] > 2 * window}
        path = Path(state_dir) / REPEAT_FILE
        temp = path.with_name("%s.%d.tmp" % (REPEAT_FILE, os.getpid()))
        fd = os.open(str(temp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
        try:
            with os.fdopen(fd, "w") as handle:
                handle.write(json.dumps(known, sort_keys=True))
            os.replace(str(temp), str(path))
        except BaseException:
            try:
                os.unlink(str(temp))
            except OSError:
                pass
            raise


def add_repeat_reminder(state_dir, to, at, created, text, kind, subject, state, first=False, answered_at=None, window=REPEAT_WINDOW, **more):
    """add_reminder behind the repeat rule: returns the item, or None when it is a repeat held back. The repeat is recorded only AFTER the
    reminder was stored: a failed add leaves nothing recorded, so the next tick delivers it."""
    if repeat_held(state_dir, to, kind, subject, state, at, first=first, answered_at=answered_at, window=window):
        return None
    item = add_reminder(state_dir, to, at, created, text, **more)
    repeat_record(state_dir, to, kind, subject, state, at, window=window)
    return item


# The table of every finding kind sent to the Chief of Staff, by the function that sends it:
# function -> (kind, repeat key, window, test). docs/switchboard.md carries the same table; a test derives the senders from the source.
FINDING_TABLE = {
    "blocked_tick": ("Blocked agent", "agent, recipient, event, held, refused, kind, reason", "6 hours; first report and end line at once", "test_tell_holds_a_repeat_and_passes_the_first_report"),
    "undelivered_wake_tick": ("Undelivered wake", "agent, incident (own state)", "once per incident", "test_the_chief_of_staff_is_told_once_when_the_resume_did_not_deliver"),
    "load_tick": ("load alert", "lane, severity and reasons", "6 hours; merged into the wake message", "test_load_alert_is_keyed_by_the_data_not_the_text"),
    "friction_tick": ("friction wake", "slot (own state)", "per slot", "test_one_wake_per_orchestrator_per_day_not_for_cos_or_coders"),
    "cmd_budget_notice": ("budget notice", "account (own claim)", "1 hour", "test_s2_the_top_spenders_orchestrator_gets_one_message_with_the_agent_and_the_numbers_and_a_second_call_sends_none"),
    "_impact_matrix_episode": ("impact matrix unreadable", "episode (own state)", "per episode", "test_s6_an_unreadable_matrix_changes_nothing_and_says_so_once_for_the_episode"),
    "_impact_post_list": ("owner-hold rule list", "rule version (own state)", "per rule", "test_s8_an_unreadable_decision_or_rule_or_file_list_is_refused_and_nothing_is_lifted"),
    "cmd_remind": ("a reminder the agent set (`remind`)", "its own id (a request, not a finding)", "none: sent as asked", "test_a_reminder_is_a_fact_only_once_it_is_due"),
    "set_checkpoint_reminders": ("checkpoint reminder", "launch (own id)", "once per launch", "test_a_launch_checkpoint_reminder_is_not_a_wait_and_a_workers_own_reminder_is"),
    "notify_drop": ("reminder drop notice", "dropped reminder (removed first)", "once", "test_a_drop_sends_the_setter_one_notice_naming_text_and_reason_audited_once"),
    "comment_window_alert": ("comment window not read to its start alert", "repo, comments, day (own state, open-list-alert.json)", "once a day per repository", "test_s4_a_window_not_read_to_its_start_is_said_once_a_day"),
    "open_list_alert": ("open-item list cut alert", "repo and day (own state, open-list-alert.json)", "once a day per repository", "test_s4_one_alert_a_day_and_one_more_the_next_day"),
    "SweepFacts": ("sweep (a fact, merged per wake)", "set and slot (own key)", "re-alarm hours", "test_s4_three_finding_kinds_of_one_wake_are_one_queued_message_with_three_lines"),
    "TriageFacts": ("triage (a fact, merged per wake)", "set and slot (own key)", "re-alarm hours", "test_s4_three_finding_kinds_of_one_wake_are_one_queued_message_with_three_lines"),
}
# Every state file the gate reads or writes: file -> (who reads it, who writes it)
STATE_FILE_TABLE = {
    REPEAT_FILE: ("repeat_held", "repeat_record"),
    LAST_REPORT_FILE: ("last_send_at", "report and send"),
}
# The sweep, triage and load-alert items of one wake are ONE message (merge_wake_facts); these are the classes it merges
WAKE_KINDS = ("sweep", "triage")
WAKE_LOAD = "load"

_ESCAPES = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[@-_]|[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def _clean_line(line):
    return " ".join(_ESCAPES.sub("", str(line)).split())


def merge_wake(items):
    """One message per wake: `items` is [(class, line)]; one line per item, one header with the count. Escape sequences are stripped."""
    lines = ["- %s: %s" % (_clean_line(cls), _clean_line(line)) for cls, line in items]
    return "%d item%s this wake\n%s" % (len(lines), "" if len(lines) == 1 else "s", "\n".join(lines))


def wake_class_of(fact):
    return fact.kind if fact.kind in WAKE_KINDS else getattr(fact, "wake_class", None)


WAKE_MERGE_BUDGET = 3000   # characters of merged text: the cap (4000) less compose's header, group lines and the "and N more" line


def merge_wake_facts(recipient, facts, budget=None):
    """The facts of ONE wake for `recipient` with the sweep, triage and load-alert items folded into one fact (one line per item, newest
    first). Only as many items as FIT in `budget` (header included) are merged; the REST stay separate pending facts for the next message, so
    every finding is delivered over successive messages and none is lost. Everything else (an owner wait, a held PR, a blocked agent's report,
    a send) is passed through untouched. The merged fact keeps `members` (keys) and `member_lines`; deliver acknowledges only the carried ones."""
    budget = WAKE_MERGE_BUDGET if budget is None else budget
    mine = [f for f in facts if wake_class_of(f)]
    if len(mine) < 2:
        return list(facts)
    mine.sort(key=lambda f: (-f.created, f.key))
    take = 0
    for count in range(1, len(mine) + 1):
        if len(merge_wake([(wake_class_of(f), f.summary) for f in mine[:count]])) > budget:
            break
        take = count
    if take < 2:
        return list(facts)
    group, rest = mine[:take], mine[take:]
    keys = [f.key for f in group]
    merged = Fact("wake:" + hashlib.sha256("|".join(keys).encode()).hexdigest()[:12], recipient, "wake",
                  merge_wake([(wake_class_of(f), f.summary) for f in group]), max(f.created for f in group),
                  batch=all(f.batch for f in group), sender="switchboard")
    merged.members = keys
    merged.sent_min = min(f.created for f in group)   # #1402: the oldest member, so an old digest does not look new
    merged.member_lines = {f.key: "- %s: %s" % (_clean_line(wake_class_of(f)), _clean_line(f.summary)) for f in group}
    return [f for f in facts if not wake_class_of(f)] + rest + [merged]


DELAYED_MARK_SECONDS = 1800   # #1468: a reminder copy delivered later than this after it fired is marked "delayed: sent HH:MMZ"


def _legacy_delayed_text(text, sent_at):
    """The reminder text with the first line "delayed: sent HH:MMZ" (UTC)."""
    return "delayed: sent %sZ\n%s" % (time.strftime("%H:%M", time.gmtime(sent_at)), text)


def delayed_text(text, sent_at):
    """The reminder text with the "delayed: sent HH:MMZ" first line (delegates to fleetkit when it imports)."""
    return _via_fleetkit("delayed_text", _legacy_delayed_text, text, sent_at)


def merge_reminder_copies(facts):
    """#1468: queued reminder copies with the same sender, recipient and text (keyed or not) become ONE fact with the count and the newest
    sent time. The merged fact carries every copy's key in `members`, so all are acknowledged. Any other fact passes through untouched."""
    groups = {}
    for fact in facts:
        if fact.kind == "reminder" and not getattr(fact, "wake_class", None) and hasattr(fact, "reminder_text"):
            groups.setdefault((fact.sender, fact.recipient, fact.reminder_text), []).append(fact)
    merged_for = {}
    for (sender, recipient, text), group in groups.items():
        if len(group) < 2:
            continue
        newest = max(group, key=lambda f: (f.created, f.key))
        body = "%s (%d copies, newest sent %sZ)" % (text, len(group), time.strftime("%H:%M", time.gmtime(newest.created)))
        if getattr(newest, "delayed", False):
            body = delayed_text(body, newest.created)
        keys = sorted(f.key for f in group)
        merged = Fact("reminder-merge:" + hashlib.sha256("|".join(keys).encode()).hexdigest()[:12], recipient, "reminder", body,
                      newest.created, issue=newest.issue, batch=False, sender=sender, repo=newest.repo)
        merged.members = keys
        for f in group:
            merged_for[id(f)] = merged
    out, seen = [], set()
    for fact in facts:
        merged = merged_for.get(id(fact))
        if merged is None:
            out.append(fact)
        elif id(merged) not in seen:
            seen.add(id(merged))
            out.append(merged)
    return out


# ---- #1402: what is dropped at delivery
DIGEST_REPLACE_AFTER = 6 * 3600      # seconds: a digest older than this is replaced by the current one
MAX_PRESENT_READS = 10               # present-state reads per delivery (one per subject); the rest are delivered unverified
DIGEST_KEY_RE = re.compile(r"^triage:[0-9a-f]{10}:[0-9]+$")
PULL_ALERT_RE = re.compile(r"^red-ci:pr(?:-unowned)?:([^#:\s]+/[^#:\s]+)#([0-9]+):([^:]*):")
ISSUE_ALERT_RE = re.compile(r"^alert:([^#:\s]+/[^#:\s]+)#([0-9]+) (.+):[^:]+$")
STANDING_ALERT_RE = re.compile(r"^alert-standing:([^#:\s]+/[^#:\s]+)#([0-9]+):")
UNVERIFIED_MARK = "[unverified: its present state could not be read] "


def is_digest(fact):
    return fact.kind == "triage" and bool(DIGEST_KEY_RE.match(fact.key))


def alert_subject(fact):
    """(kind, repo, number, expected) of what an alert says is true, or None when it names no subject:
    ("pull", repo, n, head) a red check on that head of an open pull request; ("issue", repo, n, label) an open issue carrying that label;
    ("standing", repo, n, None) an issue with no standing line yet. One table: every member has a reader in `alert_stale`."""
    if fact.kind != "alert":
        return None
    found = PULL_ALERT_RE.match(fact.key)
    if found:
        return ("pull", found.group(1), int(found.group(2)), found.group(3))
    found = STANDING_ALERT_RE.match(fact.key)
    if found:
        return ("standing", found.group(1), int(found.group(2)), None)
    found = ISSUE_ALERT_RE.match(fact.key)
    if found and fact.issue == int(found.group(2)):
        label = found.group(3).split(" ", 1)[1] if " " in found.group(3) else None
        return ("issue", found.group(1), int(found.group(2)), label)
    return None


SUBJECT_ENDPOINT = {"pull": "pulls", "issue": "issues", "standing": "issues"}   # the present record each subject kind is read from


def alert_stale(subject, record, fact, standing):
    """Why the alert is no longer true against its present record, or "" when it still is. Pure."""
    kind, _repo, _number, expected = subject
    if kind == "pull":
        sha = ((record.get("head") or {}).get("sha")) if isinstance(record.get("head"), dict) else None
        if record.get("merged") or record.get("merged_at"):
            return "the pull request is merged"
        if record.get("state") != "open":
            return "the pull request is closed"
        if isinstance(sha, str) and expected and sha.lower() != expected.lower():
            return "the head moved on to %s" % sha[:12]
        return ""
    if record.get("state") == "closed":
        return "the issue is closed"
    if kind == "issue":
        names = [l.get("name") if isinstance(l, dict) else l for l in record.get("labels") or []]
        if expected and "labels" in record and expected not in names:
            return "the label %s is gone" % expected
    if kind == "standing" and standing(record.get("body"), fact.created) is not None:
        return "a standing line is already posted"
    return ""


PASS_SUBJECTS = {"sweep": "sweep_facts", "triage": "triage_facts", "plan": "plan_wake_facts"}   # #1542: the fact source whose pass keeps each kind's present state
SWEEP_KEY_RE = re.compile(r"^sweep:[0-9a-f]{10}:[0-9]+$")
PLAN_KEY_RE = re.compile(r"^plan:([^#:\s]+/[^#:\s]+)#([0-9]+):(\S+):[^:\s]+$")


def pass_subject(fact):
    """(kind, repo, number, expected) of a sweep fact, a triage digest or a plan notice, or None; judged against the pass's present pairs or the newest plan hash."""
    if fact.kind == "sweep" and SWEEP_KEY_RE.match(fact.key):
        return ("sweep", "", 0, fact.key)
    if is_digest(fact):
        return ("triage", "", 0, fact.key)
    found = PLAN_KEY_RE.match(fact.key) if fact.kind == "plan" else None
    return ("plan", found.group(1), int(found.group(2)), found.group(3)) if found else None


def pass_stale(subject, record):
    """Why a sweep, triage or plan fact is no longer true against its pass's present state, or "" when it still is. One pair still present keeps the whole fact. Pure."""
    kind, _repo, _number, expected = subject
    if kind == "plan":
        now = record.get("hash")
        return "a newer plan (hash %s) replaced it" % str(now)[:12] if isinstance(now, str) and now != expected else ""
    pairs, present = record.get("pairs"), record.get("present")
    if not isinstance(pairs, list) or not isinstance(present, list) or not pairs or record.get("hidden"):   # a fact that hides findings ("+N more") is never dropped: the shown ones are not the whole fact
        return ""
    return "" if any(tuple(p) in {tuple(q) for q in present} for p in pairs) else "none of its %d finding%s is present any more" % (len(pairs), "" if len(pairs) == 1 else "s")


def digest_replaced(facts, delivered):
    """{key: the current digest} for each digest older than DIGEST_REPLACE_AFTER that a newer digest for the same recipient replaces."""
    newest = {}
    for fact in facts:
        if is_digest(fact):
            top = newest.get(fact.recipient)
            if top is None or (fact.created, fact.key) > (top.created, top.key):
                newest[fact.recipient] = fact
    return {f.key: newest[f.recipient] for f in facts
            if is_digest(f) and newest[f.recipient] is not f and delivered - f.created > DIGEST_REPLACE_AFTER}


def judge_delivery(facts, delivered, read, standing):
    """(kept, dropped [(fact, kind, why)]) for the facts about to be delivered. `read(subject)` is the present record of an alert's subject, None when
    unreadable (it is called at most once per subject by the caller's cache). A read that fails keeps the alert, marked unverified: never a silent drop."""
    kept, dropped, reads = [], [], 0
    replaced = {} if fault("keep-old-digest") else digest_replaced(facts, delivered)
    for fact in facts:
        if fact.key in replaced:
            dropped.append((fact, "digest", "replaced by the current digest %s" % replaced[fact.key].key))
            continue
        subject = (pass_subject(fact) or alert_subject(fact)) if read is not None else None   # #1542: a sweep fact, a triage digest or a plan notice is judged by its own pass's present state
        if subject is None:
            kept.append(fact)
            continue
        try:
            record = read(subject)
        except Exception:
            record = None
        if not isinstance(record, dict):
            kept.append(Fact(fact.key, fact.recipient, fact.kind, UNVERIFIED_MARK + fact.summary, fact.created, issue=fact.issue, batch=fact.batch,
                             sender=fact.sender, rider=fact.rider, repo=fact.repo))
            continue
        mine = subject[0] in PASS_SUBJECTS
        why = pass_stale(subject, record) if mine else alert_stale(subject, record, fact, standing)
        if why and (mine or not fault("deliver-stale-alert")):
            dropped.append((fact, subject[0] if mine else "alert", why))
        else:
            kept.append(fact)
    return kept, dropped


def remove_reminders(state_dir, ids):
    """Drop these ids from reminders.json. Returns the ids that were there."""
    with reminders_lock(state_dir):
        items = read_reminders(state_dir)
        gone = [item["id"] for item in items if item["id"] in ids]
        if gone:
            write_reminders(state_dir, [item for item in items if item["id"] not in ids])
    return gone


def cancel_chain(state_dir, sender, key):
    """#1401: drop every WAITING copy (pending or fired, still in the file) of the chain of this sender and key, in one locked step.
    Returns the ids dropped. Another sender's or another key's reminder, and a sender-less one, are never matched; a delivered copy is not in the file."""
    if not key or not isinstance(sender, str) or not sender.strip():
        return []
    with reminders_lock(state_dir):
        items = read_reminders(state_dir)
        gone = [i["id"] for i in items if i.get("key") == key and i.get("from") == sender]
        if gone:
            write_reminders(state_dir, [i for i in items if i["id"] not in gone])
    return gone


DROP_HOOK = None  # test hook: called between the snapshot read and the locked drop


def drop_superseded_item(state_dir, item_id, kept_id):
    """Remove item_id only if kept_id is STILL in the file: one read-modify-write under the lock."""
    if DROP_HOOK is not None:
        DROP_HOOK()
    with reminders_lock(state_dir):
        items = read_reminders(state_dir)
        if not any(i["id"] == kept_id for i in items) or not any(i["id"] == item_id for i in items):
            return False
        write_reminders(state_dir, [i for i in items if i["id"] != item_id])
    return True


def found_reason(why):
    return "merged" if why.endswith(" is merged") else "closed"


class ReminderFacts:
    """`reminder:<id>` facts for reminders that are due. A reminder not yet due is no fact.

    A due reminder skips the batch window: it is one event at an exact time.
    It stays in the file until its key shows in the recipient's transcript or
    inbox (prune_delivered_reminders), so a crash before delivery loses nothing.
    """

    __name__ = "reminder_facts"

    def __init__(self, state_dir):
        self.state_dir, self.engine = Path(state_dir), None
        self.swept = set()   # #1711: ids dropped at a delivery for a newer copy of the same key and recipient

    def bind(self, engine):
        self.engine = engine

    def due(self):
        now = self.engine.now() if self.engine else time.time()
        return [item for item in read_reminders(self.state_dir) if item["at"] <= now]

    def until_holds(self, condition):
        """A reminder's cancel condition (`until_closed` an issue, `until_merged` a pull request, each `owner/repo#N`):
        the reason it is moot, or None (not met, or cannot be read now: the reminder stays)."""
        for key, kind in (("until_closed", "issue"), ("until_merged", "pr")):
            ref = condition.get(key)
            match = re.fullmatch(r"([\w.-]+/[\w.-]+)#([0-9]+)", ref) if isinstance(ref, str) else None
            if match is None or self.engine is None:
                continue
            try:
                state = read_ref_state(self.engine, match.group(1), int(match.group(2)), kind)
            except (NoticeError, OSError, ValueError):
                continue
            if (key == "until_closed" and state in ("closed", "merged")) or (key == "until_merged" and state == "merged"):
                return "%s is %s" % (ref, state)
        return None

    def last_report(self, worker, boss=None):
        """When `worker` last made a report (to anyone) or sent a message to `boss` (epoch seconds, from `last-reports.json`), or None. A time in the
        future is no sign of life: a damaged or forged record cannot silence the wake for good."""
        try:
            entry = _read_small(self.state_dir, LAST_REPORT_FILE).get(worker, {})
            sends = entry.get("send_to") if isinstance(entry.get("send_to"), dict) else {}
            times = [entry.get("at"), sends.get(boss) if isinstance(boss, str) else None]
        except (OSError, AttributeError):
            return None
        now = self.engine.now() if self.engine else time.time()
        times = [float(t) for t in times if _is_number(t) and t <= now + 60]
        return max(times) if times else None

    def overdue_text(self, item):
        """The wake's text with the fact the boss needs: when the worker last reported, or that it has not since the launch."""
        worker, since = item["condition"].get("unless_report_from"), item["condition"].get("since", 0)
        last = self.last_report(worker, item["to"]) if isinstance(worker, str) else None
        if last is None:
            tail = "no report from %s since launch" % _plain(worker, 60)
        else:
            tail = "last report from %s %s ago%s" % (_plain(worker, 60), _age_text(max(0, int(self.engine.now() - last))), "" if not _is_number(since) or last >= since else " (before this launch)")
        return "%s (%s)" % (item["text"], tail)

    def verdict(self, item):
        """For a due conditional reminder: None (the condition is unreadable: it delivers, audited as reminder.condition_unreadable), "deliver", or the reason to drop it.
        One read of the boss's transcript and inbox, and only for a reminder that is due and has a condition."""
        condition, discovery = item["condition"], self.engine.discovery if self.engine else None
        moot = self.until_holds(condition)
        if moot:
            return moot  # a cancel condition holds: dropped (audited by the caller)
        if discovery is None:
            return None
        worker = condition.get("unless_report_from") or condition.get("while_running")
        if isinstance(worker, str) and worker not in discovery.agents:
            return "%s is gone" % worker if not discovery.problems else None
        if not isinstance(condition.get("unless_report_from"), str):
            return "deliver"
        boss, since = discovery.agents.get(item["to"]), condition.get("since", 0)
        if not _is_number(since):  # a forged or damaged condition is no condition: deliver, audited
            if self.engine is not None and self.engine.audit is not None:
                self.engine.audit.append(self.engine.actor, "reminder.condition_unusable", item["to"],
                                         {"id": item["id"]})
            return "deliver"
        last = self.last_report(worker, item["to"])
        if last is not None and last >= since:   # the durable record `report` writes for EVERY report (a rider, a direct one, to any boss): it needs no read of the boss's transcript, which v2_light never makes and a delivered rider no longer shows
            return "%s reported to its boss since the launch (%s ago)" % (worker, _age_text(max(0, int(self.engine.now() - last))))
        if boss is None:
            return None
        try:
            lines = synthetic_lines(self.engine, boss.session_id, since, waiting=True)
            riders = read_report_riders(self.state_dir)
        except (V2Error, ReminderError):
            return None
        for _, _, _, line in lines:
            match = REPORT_LINE.match(line) or SEND_LINE.match(line)
            if match and match.group(1) == worker:
                return "%s reported to %s since the launch" % (worker, item["to"])
        if any(r.get("from") == worker and r["to"] == item["to"] and r["created"] >= since for r in riders):
            return "%s reported to %s since the launch" % (worker, item["to"])
        return "deliver"

    def notify_drop(self, item, why):
        """#1132: a reminder dropped because its issue closed or its pull request merged tells its setter ONCE. Called only by the caller
        that removed the reminder from the file (`gone` was non-empty), so a second sweep finds nothing to drop and sends nothing."""
        sender = item.get("from")
        match = re.search(r" is (closed|merged)$", why)
        if match is None or not isinstance(sender, str) or not sender.strip() or self.engine is None:
            return
        reason = "the pull request merged" if match.group(1) == "merged" else "the issue closed"
        text = "Reminder %s for %s was dropped, unsent: %s (%s). Its text: %s. Set it with --keep-if-closed to keep it." % (
            item["id"], item["to"], reason, why, item["text"])
        add_reminder(self.state_dir, sender, self.engine.now(), self.engine.now(), text)
        if self.engine.audit is not None:
            self.engine.audit.append(self.engine.actor, "reminder.drop_notice", sender, {"id": item["id"], "why": found_reason(why)})

    def superseded(self, item, items):
        """The newer item of the same owner and key that is DUE or fired, if any (only keyed items with a string sender).
        A newer item still in the future never supersedes: the older one is delivered (late note) so the lane is not left with nothing."""
        sender = item.get("from")
        if not item.get("key") or not isinstance(sender, str) or not sender.strip():
            return None
        now = self.engine.now() if self.engine else time.time()
        newer = [i for i in items if i["id"] != item["id"] and i.get("key") == item["key"] and i.get("from") == item.get("from")
                 and i["at"] <= now and (i.get("created", 0), i["at"]) > (item.get("created", 0), item["at"])]
        return max(newer, key=lambda i: (i.get("created", 0), i["at"])) if newer else None

    def newest_first(self, facts):
        """The reminder facts in the order of their copies' (created, at), newest first, so a delivery sweeps the older copies before it asks about them.
        It has no side effect: `swept` is cleared where a pass starts (`__call__`), not per delivery call."""
        try:
            marks = {"reminder:" + i["id"]: (i.get("created", 0), i["at"]) for i in read_reminders(self.state_dir)}
        except ReminderError:
            return list(facts)   # the recheck itself reads the file again and defers the delivery
        return sorted(facts, key=lambda f: marks.get(str(f.key), (0, 0)), reverse=True)

    def drop_older_copies(self, item, items):
        """#1711: at the delivery of a keyed, unconditional copy, every OTHER older copy of the same key and recipient still in the file
        (whatever its sender, also none) is dropped, one audit line each. Called under the lock with `items` just read. An unkeyed copy,
        another key, another recipient and a copy already delivered (not in the file) are never touched."""
        if not item.get("key") or item.get("condition"):
            return []
        mark = (item.get("created", 0), item["at"])
        older = [i for i in items if i["id"] != item["id"] and i.get("key") == item["key"] and i["to"] == item["to"]
                 and (i.get("created", 0), i["at"]) < mark]
        if not older:
            return []
        gone = {i["id"] for i in older}
        self.swept |= gone
        write_reminders(self.state_dir, [i for i in items if i["id"] not in gone])
        if self.engine is not None and self.engine.audit is not None:
            for i in older:
                self.engine.audit.append(self.engine.actor, "reminder.drop_superseded", i["to"],
                                         {"dropped": i["id"], "kept": item["id"], "key": _one_line(item["key"], 60), "by": "delivered"})
        return sorted(gone)

    def recheck_delivery(self, fact):
        """#1401: the delivery step asks once more, under the lock, whether a reminder fact is still wanted. Returns None (deliver it) or the
        id of the newer copy that replaces it, or "cancelled" when it is no longer in the file; a dropped superseded copy is removed here."""
        if not str(getattr(fact, "key", "")).startswith("reminder:"):
            return None
        item_id = fact.key[len("reminder:"):]
        with reminders_lock(self.state_dir):
            items = read_reminders(self.state_dir)
            item = next((i for i in items if i["id"] == item_id), None)
            if item is None:
                return "swept" if item_id in self.swept else "cancelled"
            kept = self.superseded(item, items)
            if kept is None or kept.get("condition"):   # a gated newer copy may not be delivered: the older one is not dropped for it
                self.drop_older_copies(item, items)
                return None
            write_reminders(self.state_dir, [i for i in items if i["id"] != item_id])
        return kept["id"]

    def release(self, discovery, now):
        """#2243, amendment 2: at its due time a reminder is handed to the ordinary send path (`send_fact`), once per pass and recipient: every due
        reminder of a lane goes in ONE message, queued behind a real turn, a new turn when the lane is idle, steered as a send is steered. There is no
        batch window and no wait of its own. What was delivered leaves the store at once. A lane that is gone or cannot be written to now (held) keeps
        its reminders in the store, as a send to it is held. Returns the outcomes (with the recipient)."""
        engine, outcomes = self.engine, []
        by_recipient = {}
        for fact in self():
            if getattr(fact, "wake_class", None):
                continue   # a load alert is a member of its lane's ONE wake message (merge_wake_facts): the wake path delivers it, `prune_delivered_reminders` forgets it
            by_recipient.setdefault(fact.recipient, []).append(fact)
        for recipient in sorted(by_recipient):
            if recipient not in discovery.agents:
                continue
            first, rest = by_recipient[recipient][0], by_recipient[recipient][1:]
            try:
                outcome = engine.send_fact(first, discovery, now, carried=rest)
            except Exception as err:   # the reminders stay in the store: the next pass hands them over again
                engine._note("reminder.release_error", recipient, {"error": _one_line("%s: %s" % (type(err).__name__, err), 200)})
                continue
            if outcome.get("sent"):
                gone = [k[len("reminder:"):] for k in outcome.get("keys", []) if str(k).startswith("reminder:")]
                gone += [m[len("reminder:"):] for f in by_recipient[recipient] for m in (getattr(f, "members", None) or []) if str(m).startswith("reminder:")]
                if gone:
                    self.audit_rearmed(remove_delivered(self.state_dir, set(gone), now)[2])   # #2544: an `--every` one arms its next tick first
            outcomes.append(dict(outcome, recipient=recipient))
        return outcomes

    def audit_rearmed(self, armed):
        for item in armed if self.engine is not None and self.engine.audit is not None else ():
            self.engine.audit.append(self.engine.actor, "reminder.rearm", item["to"], {"id": item["id"], "at": iso(item["at"]), "key": _one_line(item.get("key") or "", 60)})

    def __call__(self):
        self.swept.clear()   # #1711: a pass starts here (each source is read once per pass), so `swept` holds only this pass's ids
        facts = []
        everything = read_reminders(self.state_dir)
        for item in self.due():
            raw_ttl, now_ts = item.get("ttl"), (self.engine.now() if self.engine else time.time())
            ttl = int(raw_ttl) if _is_number(raw_ttl) and raw_ttl > 0 else REMINDER_TTL_MAX
            if now_ts - item["at"] > ttl:
                kept = self.superseded(item, everything)
                if remove_reminders(self.state_dir, {item["id"]}) and self.engine is not None and self.engine.audit is not None:
                    self.engine.audit.append(self.engine.actor, "reminder.drop_ttl", item["to"], {"id": item["id"], "due": iso(item["at"]), "ttl": ttl})
                    if raw_ttl is None and kept is None and hasattr(self.engine, "send"):
                        try: self.engine.send("switchboard", item["to"], "Reminder %s (due %s) was dropped unsent after 24h stale: %s" % (item["id"], iso(item["at"]), _clean_line(item["text"])[:200]), issue=item.get("issue"), repo=item.get("repo"))
                        except Exception as err: self.engine.audit.append(self.engine.actor, "reminder.ttl_notice_error", item["to"], {"id": item["id"], "error": _one_line("%s: %s" % (type(err).__name__, err), 160)})
                continue
            kept = self.superseded(item, everything)
            if kept is not None and kept.get("condition") and self.verdict(kept) not in ("deliver", None):
                kept = None   # the newer one is gated by a met condition: it will not be delivered, so deliver the older (#2243: an unreadable condition delivers, so the newer replaces the older)
            if kept is not None:
                if drop_superseded_item(self.state_dir, item["id"], kept["id"]) and self.engine is not None and self.engine.audit is not None:
                    self.engine.audit.append(self.engine.actor, "reminder.drop_superseded", item["to"],
                                             {"dropped": item["id"], "kept": kept["id"], "key": _one_line(item["key"], 60)})
                continue
            unreadable = False
            if item.get("condition"):
                found = self.verdict(item)
                if found is None:   # #2243: the condition is checked ONCE, at the due time: one that cannot be read now does not hold the reminder
                    found, unreadable = "deliver", True
                    if self.engine is not None and self.engine.audit is not None:
                        self.engine.audit.append(self.engine.actor, "reminder.condition_unreadable", item["to"], {"id": item["id"]})
                if found != "deliver":
                    gone = remove_reminders(self.state_dir, {item["id"]})
                    if gone and self.engine is not None and self.engine.audit is not None:
                        self.engine.audit.append(self.engine.actor, "reminder.drop", item["to"],
                                                 {"id": item["id"], "why": found})
                    if gone:
                        self.notify_drop(item, found)
                    continue
            text = self.overdue_text(item) if isinstance(item.get("condition"), dict) and isinstance(item["condition"].get("unless_report_from"), str) and self.engine else item["text"]
            late = (self.engine.now() if self.engine else time.time()) - item["at"]
            raw_text = text
            if late > DELAYED_MARK_SECONDS:
                text = delayed_text(text, item["at"])
            elif late >= LATE_NOTE_SECONDS:
                note = " (late by %d min)" % int(late // 60)
                text = text + note   # #1355: never cut here: an over-cap text is carried in parts by compose, the note ends the last part
            if unreadable:
                text = text + " (condition unreadable)"
            facts.append(Fact("reminder:" + item["id"], item["to"], "reminder", text, item["at"],
                              issue=item.get("issue"), batch=False, sender=item.get("from"), repo=item.get("repo")))
            facts[-1].reminder_text = raw_text
            facts[-1].delayed = late > DELAYED_MARK_SECONDS
            if isinstance(item.get("wake_class"), str):
                facts[-1].wake_class = item["wake_class"]
        return facts


def reminder_bound(config, item):
    """#1728: the bound in SECONDS of a due reminder: `checkpoint_bound_minutes` (default 5) for one a launch checkpoint set (its condition names
    the worker, or the overdue one to its boss), else `reminder_bound_minutes` (default 10)."""
    condition = item.get("condition") if isinstance(item.get("condition"), dict) else {}
    checkpoint = "while_running" in condition or "unless_report_from" in condition
    key, default = ("checkpoint_bound_minutes", 5) if checkpoint else ("reminder_bound_minutes", 10)
    minutes = config.get(key, default)
    return (minutes if _is_number(minutes) and minutes >= 0 else default) * 60


def late_reminder_counts(state_dir, config, now):
    """#1728: {lane: reminders delivered LATER than their bound in the last 24 hours}, from the audit lines. Each `reminder.add` (id, `at`, recipient)
    is paired with the FIRST `v2.synthetic` line whose keys hold `reminder:<id>`; delivery minus `at` is compared with `reminder_bound`."""
    from datetime import datetime
    parse = load_module("record_json").parse_bounded
    def epoch(text):
        try:
            return datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    added, delivered, counts = {}, {}, {}
    try:
        cap = 8 * 1024 * 1024   # only a bounded TAIL of the audit is ever read
        with open(str(state_dir) + "/audit.jsonl", "rb") as handle:
            size = handle.seek(0, 2)
            handle.seek(max(0, size - cap))
            data = handle.read(cap)
            if size > cap:
                data = data.partition(b"\n")[2]   # drop the first partial line
        lines = data.decode("utf-8", errors="replace").splitlines()
    except OSError:
        return counts
    for line in lines:
        try:
            entry = parse(line)
        except ValueError:
            continue
        if not isinstance(entry, dict):
            continue
        detail = entry.get("detail") if isinstance(entry, dict) and isinstance(entry.get("detail"), dict) else {}
        if entry.get("event") == "reminder.add" and detail.get("id") is not None:
            added[str(detail["id"])] = (entry.get("subject"), epoch(detail.get("at")), {"condition": {"unless_report_from": 1} if detail.get("for") else {}})
        elif entry.get("event") == "v2.synthetic":
            for key in detail.get("keys") or []:
                if isinstance(key, str) and key.startswith("reminder:"):
                    delivered.setdefault(key[len("reminder:"):], epoch(entry.get("ts")))
    for item_id, (lane, due, item) in added.items():
        counts.setdefault(lane, 0)
        sent = delivered.get(item_id)
        if due is not None and sent is not None and sent >= now - 86400 and sent - due > reminder_bound(config, item):
            counts[lane] += 1
    return counts


def late_reminder_worst(state_dir, now):
    """{lane: worst lateness in seconds (0 when on time)} for reminders delivered in the last 24 hours, from the audit tail."""
    from datetime import datetime
    parse = load_module("record_json").parse_bounded
    def epoch(text):
        try:
            return datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    added, delivered, worst = {}, {}, {}
    try:
        cap = 8 * 1024 * 1024
        with open(str(state_dir) + "/audit.jsonl", "rb") as handle:
            size = handle.seek(0, 2)
            handle.seek(max(0, size - cap))
            data = handle.read(cap)
            if size > cap:
                data = data.partition(b"\n")[2]
        lines = data.decode("utf-8", errors="replace").splitlines()
    except OSError:
        return worst
    for line in lines:
        try:
            entry = parse(line)
        except ValueError:
            continue
        if not isinstance(entry, dict):
            continue
        detail = entry.get("detail") if isinstance(entry.get("detail"), dict) else {}
        if entry.get("event") == "reminder.add" and detail.get("id") is not None:
            added[str(detail["id"])] = (entry.get("subject"), epoch(detail.get("at")))
        elif entry.get("event") == "v2.synthetic":
            for key in detail.get("keys") or []:
                if isinstance(key, str) and key.startswith("reminder:"):
                    delivered.setdefault(key[len("reminder:"):], epoch(entry.get("ts")))
    for item_id, (lane, due) in added.items():
        sent = delivered.get(item_id)
        if due is not None and sent is not None and sent >= now - 86400:
            worst[lane] = max(worst.get(lane, 0), sent - due, 0)
    return worst


def late_reminder_lines(state_dir, config, now):
    """One `status` line per lane: how many reminders came later than their bound in the last 24 hours, and the worst lateness."""
    worst = late_reminder_worst(state_dir, now)
    return ["      reminders  %s: %d later than the bound in 24h, worst %dm" % (lane, n, int(worst.get(lane, 0) // 60))
            for lane, n in sorted(late_reminder_counts(state_dir, config, now).items())]


# ---- #2544: recurring reminders sit on the 15-minute UTC grid; a one-off stays exact
GRID_SECONDS = 900
SELF_WAKE_FILE = "self-wakes.json"   # {name: {"at": when a self-set reminder was delivered}}
PROTECTED_ROLES = ("chief-of-staff", "orchestrator")


def _legacy_grid_when(text, now):
    """`--key` / `--every` time: a delay under 15m is refused, a longer one snaps UP onto :00/:15/:30/:45 UTC, an ISO time must be future and on the grid."""
    at = parse_when(text, now)
    if re.fullmatch(r"\+?[0-9]+[smhd]", text.strip()):
        if at - now < GRID_SECONDS:
            raise ReminderError("a --key or --every reminder needs at least 15m (got %r): use 15m or more, or arm upfront one-shots without --key" % text[:40])
        return float((int(at // GRID_SECONDS) + (1 if at % GRID_SECONDS else 0)) * GRID_SECONDS)
    if at <= now:
        raise ReminderError("a --key or --every reminder at an explicit time must be in the future: %r is in the past (now is %s)" % (text[:40], iso(now)))
    if at % GRID_SECONDS:
        raise ReminderError("a --key or --every reminder at an explicit time must fall on :00, :15, :30 or :45 UTC with :00 seconds, got %r" % text[:40])
    return at


def grid_when(text, now):
    """`--key` / `--every` time on the 15-minute grid (delegates to fleetkit when it imports)."""
    return _via_fleetkit("grid_when", _legacy_grid_when, text, now)


def _legacy_parse_every(text):
    """`--every 30m`: seconds, at least 15m and a multiple of 15m."""
    match = re.fullmatch(r"([0-9]{1,6})([mhd])", str(text).strip())
    seconds = int(match.group(1)) * REMINDER_UNITS[match.group(2)] if match else 0
    if seconds < GRID_SECONDS or seconds % GRID_SECONDS:
        raise ReminderError("--every must be a multiple of 15m, at least 15m (15m, 30m, 1h, 2h, 1d), got %r" % str(text)[:40])
    return seconds


def parse_every(text):
    """`--every 30m` as seconds (delegates to fleetkit when it imports)."""
    return _via_fleetkit("parse_every", _legacy_parse_every, text)


def _legacy_next_tick(at, every, now):
    """The first tick after `now` of the series at, at+every, ...: anchored to the schedule, so a late delivery never drifts."""
    return at + max(1, int((now - at) // every) + 1) * every


def next_tick(at, every, now):
    """The first tick after `now` of the series (delegates to fleetkit when it imports)."""
    return _via_fleetkit("next_tick", _legacy_next_tick, at, every, now)


def rearm_item(item, now):
    """The next tick of a delivered `--every` reminder, or None."""
    if not _is_number(item.get("every")) or item["every"] < GRID_SECONDS:
        return None
    return dict(item, id=uuid.uuid4().hex[:12], at=float(next_tick(item["at"], item["every"], now)), created=float(now))


def note_self_wake(state_dir, name, now):
    """Remember that a self-set reminder reached `name` at `now` (read by `self_poll_chain`)."""
    with reminders_lock(state_dir):
        known = read_record_file(Path(state_dir) / SELF_WAKE_FILE)
        known = {k: v for k, v in (known if isinstance(known, dict) else {}).items()
                 if isinstance(v, dict) and _is_number(v.get("at")) and now - v["at"] < 2 * GRID_SECONDS}
        known[name] = {"at": float(now)}
        write_text_atomic(Path(state_dir) / SELF_WAKE_FILE, json.dumps(known, sort_keys=True))


def write_text_atomic(path, text):
    temp = path.with_name("%s.%d.tmp" % (path.name, os.getpid()))
    fd = os.open(str(temp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(str(temp), str(path))
    finally:
        if os.path.exists(str(temp)):
            os.unlink(str(temp))


def self_poll_chain(state_dir, sender, to, at, now, keyed):
    """The refusal text for an unkeyed self-reminder under 15m armed within 15m of waking from a self-reminder (a polling chain), else None.
    Upfront one-shots and launch checkpoint reminders (set by the boss) pass."""
    if keyed or not (isinstance(sender, str) and sender.strip() and sender == to) or at - now >= GRID_SECONDS:
        return None
    last = (read_record_file(Path(state_dir) / SELF_WAKE_FILE) or {}).get(sender)
    woke = [last["at"]] if isinstance(last, dict) and _is_number(last.get("at")) else []
    woke += [i["at"] for i in read_reminders(state_dir) if i.get("from") == i.get("to") == sender and i["at"] <= now]
    if any(0 <= now - w < GRID_SECONDS for w in woke):
        return ("you woke from a reminder you set for yourself less than 15m ago and this arms another under 15m: that is a self-polling chain. "
                "Use --key with --every (15m or more, on :00/:15/:30/:45 UTC), or arm one-shots upfront (+5m, +15m, +30m) before the first fires")
    return None


def remove_delivered(state_dir, ids, now, extra=()):
    """One locked step for delivered reminders (`ids`) and ones to drop (`extra`): an `--every` one still in the file arms its next tick first (a
    cancelled one is never brought back; a newer pending one of the same key and sender wins), a self-reminder is noted as a wake.
    Returns (delivered ids removed, extra ids removed, next-tick items armed)."""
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
            write_reminders(state_dir, [i for i in items if i["id"] not in ids | extra] + armed)
    if not (armed or dropped):
        gone = remove_reminders(state_dir, ids) if ids else []
    for name in sorted(woke):
        note_self_wake(state_dir, name, now)
    return gone, dropped, armed


def retired_orphans(state_dir, discovery, items):
    """Ids of reminders for a retired worker (or its `--every` chain): never a registered, live or chartered name."""
    reg = load_module("registry").read(state_dir) if discovery is not None and not getattr(discovery, "problems", None) else {}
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


def prune_delivered_reminders(engine, discovery):
    """Forget the due reminders whose key is already in their recipient's transcript or inbox."""
    source = next((s for s in engine.sources if isinstance(s, ReminderFacts)), None)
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
            keys, _ = engine.delivered_keys(observation.session_id, min(i["at"] for i in items) - SINCE_SLACK)
        except V2Error:
            continue
        delivered += [item["id"] for item in items if "reminder:" + item["id"] in keys]
    orphans = retired_orphans(source.state_dir, discovery, read_reminders(source.state_dir))
    gone, dropped, armed = remove_delivered(source.state_dir, set(delivered), engine.now(), orphans) if delivered or orphans else ([], [], [])
    source.audit_rearmed(armed)
    for event, found in (("reminder.prune", gone), ("reminder.prune_orphans", dropped)):   # audited after the removal, each only for its own ids
        if found and engine.audit is not None:
            engine.audit.append(engine.actor, event, None, {"ids": found})
    return gone


# ---- ci-queue (#1961): a read-only measure of the Actions queue; INLINED here until #1092 (no new flat module). GET only, writes nothing.

CI_QUEUE_GATE_LEGS = ("test (ubuntu-latest)", "test-cloud (ubuntu-latest)", "test (macos-latest)", "test-cloud (macos-latest)")   # bin/merge_gate.py UBUNTU_LEGS + MAC_LEGS (a test holds them equal)
CI_QUEUE_GATE_FEEDERS = ("plan",)   # a job no gate names but that builds the matrix of the jobs a gate does name: never a cut candidate
CI_QUEUE_WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"   # #2197: the workflow files whose job names a gate reads
CI_QUEUE_PAGES = 10                 # pages of 100 read for one run's jobs (bounded)
CI_QUEUE_RUN_PAGES = 40             # pages of 100 read for the run list (bounded)


def _ci_time(text):
    """Epoch seconds of an Actions timestamp, or None when it is absent."""
    if not isinstance(text, str) or not text:
        return None
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def _ci_peak(spans, now):
    """The most intervals open at one instant. `spans` are (start, end or None); None runs to now. At one instant an end is counted before a start."""
    events = []
    for start, end in spans:
        events.append((start, 1))
        events.append((now if end is None else end, -1))
    open_now = peak = 0
    for _, step in sorted(events):
        open_now += step
        peak = max(peak, open_now)
    return peak


def ci_queue_measure(runs, jobs_by_run, now, hours=24, gate_names=(), docs_only=()):
    """The counts of the window: per run the queue wait (run created to first job started; an unstarted run waits until `now`), the run time and the jobs
    by name; the job-minutes by workflow; the peak of jobs queued at once and the observed ceiling of jobs running at once; the cut, dedupe and move
    candidates with job-minutes per day. `runs` and `jobs_by_run` are the Actions API objects (`created_at`, `started_at`, `completed_at`)."""
    since = now - hours * 3600
    per_run, minutes, queued, running, job_minutes = [], {}, [], [], {}
    seen_heads, repeat_runs, repeat_minutes, move_minutes = set(), 0, 0.0, 0.0
    for run in sorted((r for r in runs if (_ci_time(r.get("created_at")) or 0) >= since), key=lambda r: _ci_time(r["created_at"])):
        created, jobs = _ci_time(run["created_at"]), jobs_by_run.get(run["id"]) or []
        starts = [t for t in (_ci_time(j.get("started_at")) for j in jobs) if t is not None]
        first = min(starts) if starts else None
        wait = (first if first is not None else now) - created
        done = bool(jobs) and all(j.get("completed_at") for j in jobs)
        end = max(_ci_time(j["completed_at"]) for j in jobs) if done else now
        names = {}
        run_minutes = macos_minutes = 0.0
        for job in jobs:
            names[job["name"]] = names.get(job["name"], 0) + 1
            job_start, job_end = _ci_time(job.get("started_at")), _ci_time(job.get("completed_at"))
            queued.append((_ci_time(job.get("created_at")) or created, job_start))
            if job_start is not None:
                running.append((job_start, job_end))
                spent = ((now if job_end is None else job_end) - job_start) / 60.0
                run_minutes += spent
                job_minutes[job["name"]] = job_minutes.get(job["name"], 0.0) + spent
                if "macos" in job["name"]:
                    macos_minutes += spent
        workflow = run.get("name") or "?"
        minutes[workflow] = minutes.get(workflow, 0.0) + run_minutes
        head = (workflow, run.get("event"), run.get("head_sha"))
        if run.get("event") == "pull_request" and run.get("head_sha"):
            if head in seen_heads:
                repeat_runs += 1
                repeat_minutes += run_minutes
            seen_heads.add(head)
        if run["id"] in docs_only:
            move_minutes += macos_minutes
        per_run.append({"id": run["id"], "workflow": workflow, "event": run.get("event"), "wait_seconds": int(round(wait)),
                        "run_seconds": int(round(end - first)) if first is not None else 0, "jobs": len(jobs), "job_names": names})
    scale = 24.0 / hours
    cut = [{"kind": "cut", "what": name, "job_minutes_per_day": int(round(spent * scale))} for name, spent in sorted(job_minutes.items())
           if name not in gate_names and name not in CI_QUEUE_GATE_FEEDERS]
    cut = [c for c in cut if "${{" not in c["what"] and not c["what"].startswith("matrix.")]   # #2197: a matrix placeholder is never a name
    candidates = cut + [
        {"kind": "dedupe", "what": "%d run(s) on a head that already had a run" % repeat_runs, "job_minutes_per_day": int(round(repeat_minutes * scale))},
        {"kind": "move", "what": "macOS legs of %d run(s) whose change touches no platform path" % len(set(docs_only)), "job_minutes_per_day": int(round(move_minutes * scale))}]
    return {"window_hours": hours, "runs": per_run, "job_minutes_by_workflow": {k: int(round(v)) for k, v in sorted(minutes.items())},
            "peak_queued": _ci_peak(queued, now), "observed_ceiling": _ci_peak(running, now), "published_limit": "not readable by a lane",
            "repeat_runs": repeat_runs, "draft_push_runs": sum(1 for r in runs if r.get("draft") is True), "candidates": candidates}


def ci_queue_lines(report):
    out = ["%-12s %-18s %-14s %8s %8s %5s" % ("run", "workflow", "event", "wait s", "run s", "jobs")]
    for run in report["runs"]:
        out.append("%-12s %-18s %-14s %8d %8d %5d" % (run["id"], run["workflow"], run["event"], run["wait_seconds"], run["run_seconds"], run["jobs"]))
        out.extend("    %s x %d" % (name, count) for name, count in sorted(run["job_names"].items()))
    out.append("job-minutes by workflow (%dh window):" % report["window_hours"])
    out.extend("    %s = %d" % (name, value) for name, value in report["job_minutes_by_workflow"].items())
    out.append("peak queued = %d" % report["peak_queued"])
    out.append('runner limit: "observed" ceiling of %d concurrent jobs; published limit: "%s"' % (report["observed_ceiling"], report["published_limit"]))
    out.append("repeat runs on one head: %d; draft push runs: %d" % (report["repeat_runs"], report["draft_push_runs"]))
    out.append("candidates (job-minutes per day):")
    out.extend("    %s: %s = %d" % (c["kind"], c["what"], c["job_minutes_per_day"]) for c in report["candidates"])
    return out

def ci_queue_get(runner, gh, path, timeout):
    """ONE `gh api` GET (no method flag, no field flag: gh sends GET); the JSON object, or None when the call failed. Never prints the output."""
    try:
        done = runner([gh, "api", path], capture_output=True, text=True, timeout=timeout)
        return json.loads(done.stdout) if done.returncode == 0 else None
    except Exception:   # a timeout, a missing gh or a body that is not JSON: the read failed, nothing else is said (never the output: it could carry a credential)
        return None

def ci_queue_fetch(runner, gh, repo, since, patterns=(), timeout=60):
    """(runs, jobs_by_run, docs_only run ids) of the repository since `since`: one list call per page and one jobs call per run, GET only."""
    runs, jobs_by_run, docs_only = [], {}, set()
    for page in range(1, CI_QUEUE_RUN_PAGES + 1):   # newest first: stop at the first page that reaches back past the window
        data = ci_queue_get(runner, gh, "repos/%s/actions/runs?per_page=100&page=%d" % (repo, page), timeout)
        if data is None:
            raise ReminderError("the run list could not be read")
        listed = data.get("workflow_runs") or []
        runs.extend(r for r in listed if (_ci_time(r.get("created_at")) or 0) >= since)
        if len(listed) < 100 or any((_ci_time(r.get("created_at")) or 0) < since for r in listed):
            break
    for run in runs:
        found = []
        for page in range(1, CI_QUEUE_PAGES + 1):
            data = ci_queue_get(runner, gh, "repos/%s/actions/runs/%s/jobs?filter=all&per_page=100&page=%d" % (repo, run["id"], page), timeout)
            if data is None:
                raise ReminderError("the jobs of run %s could not be read" % run["id"])
            found.extend(data.get("jobs") or [])
            if len(data.get("jobs") or []) < 100:
                break
        jobs_by_run[run["id"]] = found
    heads = {}
    for run in runs:
        if run.get("head_sha") and any("macos" in j["name"] and j.get("started_at") for j in jobs_by_run[run["id"]]):
            heads.setdefault(run["head_sha"], []).append(run["id"])
    for head, ids in (heads.items() if patterns else ()):
        commit = ci_queue_get(runner, gh, "repos/%s/commits/%s" % (repo, head), timeout) or {}
        files = [f.get("filename", "") for f in commit.get("files") or []]
        if files and not any(re.fullmatch(".*".join(re.escape(p) for p in pattern.replace("**", "*").split("*")), name) for name in files for pattern in patterns):
            docs_only.update(ids)
    return runs, jobs_by_run, docs_only

def ci_queue_platform_paths(path):
    """The globs of a macos-platform-paths.txt file (`*` crosses a `/`); [] when the file cannot be read (then no run is a `move` candidate)."""
    try:
        text = Path(path).read_text()
    except (OSError, UnicodeError):
        return []
    return [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]

def ci_queue_workflow_jobs(directory):
    """The job names the workflow files in `directory` give their checks, a literal matrix list (`key: [1, 2]`) expanded one name per value (#2197: a gate
    reads them by name). A name that stays a `${{ ... }}` placeholder (a matrix built at run time) is not returned. [] when the files cannot be read."""
    names = []
    for path in sorted(Path(directory).glob("*.yml")):
        try:
            lines = path.read_text().splitlines()
        except (OSError, UnicodeError):
            continue
        jobs, current, in_jobs = [], None, False
        for line in lines:
            if re.match(r"jobs:\s*$", line):
                in_jobs = True
            elif in_jobs and re.match(r"  [\w-]+:\s*$", line):
                current = {"id": line.strip()[:-1], "name": None, "matrix": {}}
                jobs.append(current)
            elif in_jobs and current is not None:
                found = re.match(r"    name:\s*(.+?)\s*$", line)
                lists = re.match(r"        (\w+):\s*\[(.*)\]\s*$", line)
                if found:
                    current["name"] = found.group(1).strip("\"'")
                elif lists:
                    current["matrix"][lists.group(1)] = [v.strip().strip("\"'") for v in lists.group(2).split(",") if v.strip()]
        for item in jobs:
            expanded = [item["name"] or item["id"]]
            for key, values in item["matrix"].items():
                expanded = [n.replace("${{ matrix.%s }}" % key, v) for n in expanded for v in values] if any("${{ matrix.%s }}" % key in n for n in expanded) else expanded
            names.extend(n for n in expanded if "${{" not in n)
    return tuple(names)


def cmd_ci_queue(args, runner, now):
    """`ci-queue [--repo OWNER/REPO] [--hours N] [--until ISO] [--paths-file F] [--json]`: the queue wait, run time, jobs, job-minutes, peak queued and the observed ceiling of the
    Actions runs of the window, and the cut / dedupe / move candidates. Read-only: GET requests only, nothing is written to GitHub."""
    engine, _, config = build_engine(runner, now, "cli", writable=False)
    repo = args.repo or config.get("intent_repo")
    if not repo or not re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        sys.stderr.write("%s: ci-queue: give --repo OWNER/REPO\n" % PROG)
        return EXIT_USAGE
    if not 1 <= args.hours <= 168:
        sys.stderr.write("%s: ci-queue: --hours is 1 to 168\n" % PROG)
        return EXIT_USAGE
    try:
        end = _ci_time(args.until) if args.until else now()
    except ValueError:
        sys.stderr.write("%s: ci-queue: --until is an ISO time with a zone\n" % PROG)
        return EXIT_USAGE
    try:
        runs, jobs_by_run, docs_only = ci_queue_fetch(runner, config["gh"], repo, end - args.hours * 3600, ci_queue_platform_paths(args.paths_file))
    except (ReminderError, OSError) as err:
        sys.stderr.write("%s: ci-queue: %s\n" % (PROG, _one_line(str(err), 120)))
        return EXIT_ERROR
    report = ci_queue_measure([r for r in runs if (_ci_time(r.get("created_at")) or 0) <= end], jobs_by_run, end, args.hours,
                              CI_QUEUE_GATE_LEGS + ci_queue_workflow_jobs(CI_QUEUE_WORKFLOWS), docs_only)
    print(json.dumps(report, indent=1, sort_keys=True) if args.json else "\n".join(ci_queue_lines(report)))
    return EXIT_OK


cmd_ci_queue.direct = True   # reads GitHub only; no daemon start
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


def queue_note(state_dir, key, state, moment, pod=None, reason=None):
    """One status line of the cloud lane's answers; `rev` is how many lines of the queue it has seen."""
    seen = max([n for n, _ in queue_lines(Path(state_dir) / QUEUE_FILE, ("id",))[0]] or [0])
    rec = {"id": key, "state": state, "at": iso(moment), "rev": seen}
    if pod:
        rec["pod"] = pod
    if reason:
        rec["reason"] = reason
    queue_append(Path(state_dir) / QUEUE_STATUS_FILE, rec)


def queue_add(state_dir, lane, fields, moment):
    """The id of the new entry, or a FactError with the one line of the refusal."""
    view, _ = queue_view(state_dir, moment)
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
    queue_append(Path(state_dir) / QUEUE_FILE, entry)
    return key


def queue_change(state_dir, lane, key, op, moment, audit, number=None):
    """Priority or cancel by the lane that queued the entry: one line appended, one audit line."""
    entries, _, _, _ = queue_fold(state_dir)
    entry = entries.get(key)
    if entry is None or entry.get("cancelled"):
        raise FactError("no queued entry %s" % key)
    if entry["lane"] != lane:
        raise FactError("%s was queued by %s, not by %s: refused" % (key, entry["lane"], lane))
    if op == "priority" and not (isinstance(number, int) and 0 <= number <= 100):
        raise FactError("priority is a whole number from 0 to 100 (the plan gives no range): %r" % (number,))
    last = queue_fold(state_dir)[1].get(key) or {}
    note = "note: %s is refused (%s); it stays skipped until its lane appends a replacement line" % (key, last.get("reason")) if last.get("state") == "refused" else None
    rec = {"id": key, "op": op, "lane": lane, "at": iso(moment)}
    old = entry.get("priority")
    if op == "priority":
        rec["priority"] = number
    queue_append(Path(state_dir) / QUEUE_FILE, rec)
    if audit is not None:
        audit.append("cli", "queue." + op, entry["name"], {"lane": lane, "id": key, "name": entry["name"], "old": old, "new": number})
    return note


def _legacy_queue_hash(value):
    """The 64 hex characters of a plan hash given as `sha256:<64 hex>` or as bare 64 hex; None for anything else."""
    text = value[7:] if isinstance(value, str) and value.startswith("sha256:") else value
    return text if isinstance(text, str) and re.fullmatch(r"[0-9a-f]{64}", text) else None


def queue_hash(value):
    """The 64 hex characters of a plan hash given as `sha256:<64 hex>` or as bare 64 hex; None for anything else (delegates to fleetkit)."""
    return _via_fleetkit_queue("queue_hash", _legacy_queue_hash, value)


def queue_next(state_dir, free, moment, live_hash, approvals):
    """(lines to print, entries to launch): `live_hash(issue)` is the live plan hash or None; `approvals` is a set of (issue, plan_hash)."""
    out, picked = [], []
    if free <= 0:
        return out, picked
    view, _ = queue_view(state_dir, moment)
    for item in view:
        if len(picked) >= free:
            break
        key, name = item["id"], item["name"]
        if item["stale"]:
            if item["state"] != "stale":
                queue_note(state_dir, key, "stale", moment)
            out.append("stale: %s, queued %s ago" % (name, queue_age(item["age"])))
            continue
        if item["skipped"]:
            continue
        if item["kind"] == "builder":
            full = queue_hash(item.get("plan_hash_full"))
            if full is None:
                queue_note(state_dir, key, "refused", moment, reason="no-plan-hash")
                continue
            try:
                live = queue_hash(live_hash(item.get("plan_issue")))
                if live is None:
                    raise FactError("no 64-hex plan hash")
            except FactError as err:
                why = "hash-unread: %s" % err   # waiting, not refused: a read that failed may succeed at the next slot
                if item["state"] != "waiting" or item.get("reason") != why:
                    queue_note(state_dir, key, "waiting", moment, reason=why)
                out.append("not launched: %s: the live plan hash could not be read: %s" % (name, err))
                continue
            if live != full:
                queue_note(state_dir, key, "refused", moment, reason="hash-mismatch %s" % live[:8])
                out.append("not launched: %s: the live plan hash %s is not the one the entry needs %s" % (name, live[:8], full[:8]))
                continue
            if (item.get("plan_issue"), full) not in approvals:   # approvals hold normalised hashes
                queue_note(state_dir, key, "refused", moment, reason="no-approval")
                continue
        picked.append(item)
        out.append(json.dumps({k: v for k, v in item.items() if k in QUEUE_KEYS}, sort_keys=True))
    return out, picked


def queue_list_lines(state_dir, moment):
    view, bad = queue_view(state_dir, moment)
    lines = ["unreadable: line %d" % number for number in bad]
    for item in view:
        lines.append("%s %s p%s age %s %s%s" % (item["id"], item["name"], item.get("priority"), queue_age(item["age"]), item["state"],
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


def cmd_queue(args, runner, now):
    engine, _, _ = build_engine(runner, now, "cli")
    caller = identify_caller(engine.herdr, engine.v2, os.environ)
    state_dir, moment, action = str(engine.state_dir), now(), args.queue_action
    try:
        if action == "add":
            fields = {k: getattr(args, k) for k in QUEUE_KEYS if hasattr(args, k)}
            fields["repo"] = args.repo
            key = queue_add(state_dir, caller, fields, moment)
            print(key)
            try:
                engine.send(caller, QUEUE_CLOUD_LANE, "entry %s queued" % key)
            except Exception:   # the entry is written: a failed wake never fails the add
                print("queue: the wake failed; the entry %s is written" % key)
        elif action in ("priority", "cancel"):
            note = queue_change(state_dir, caller, args.id, action, moment, engine.audit, getattr(args, "number", None))
            print("%s: %s" % (action, args.id))
            if note:
                print(note)
        elif action == "list":
            lines = queue_list_lines(state_dir, moment)
            if lines:
                print("\n".join(lines))
        elif action == "next":
            out, _ = queue_next(state_dir, args.free, moment, lambda issue: queue_live_hash(runner, issue), queue_approvals(state_dir))
            if out:
                print("\n".join(out))
        elif action == "status":
            if caller != QUEUE_CLOUD_LANE:
                raise FactError("a status line is appended by %s" % QUEUE_CLOUD_LANE)
            if args.state not in QUEUE_STATES:
                raise FactError("state is one of %s" % ", ".join(QUEUE_STATES))
            if args.id not in queue_fold(state_dir)[0]:
                raise FactError("no queued entry %s" % args.id)
            queue_note(state_dir, args.id, args.state, moment, pod=args.pod, reason=args.reason)
            print("status: %s %s" % (args.id, args.state))
    except FactError as err:
        print("queue: %s" % err)
        return QUEUE_REFUSED
    return EXIT_OK


def add_queue_parsers(sub):
    queue = sub.add_parser("queue", help="The standing launch queue: add, change, list; the cloud lane reads it at a free slot")
    actions = queue.add_subparsers(dest="queue_action", required=True)
    add = actions.add_parser("add", help="Queue one pod to launch")
    for flag in QUEUE_KEYS:
        if flag not in ("id", "enqueued", "lane"):
            add.add_argument("--" + flag.replace("_", "-"), dest=flag, default=None, type=int if flag in ("ask", "priority", "idle", "hard") else str)
    add.add_argument("--repo", default=None, help="owner/repo for a bare --plan-issue number")
    for action in ("priority", "cancel"):
        one = actions.add_parser(action, help="%s an entry you queued" % action.capitalize())
        one.add_argument("id")
        if action == "priority":
            one.add_argument("number", type=int)
    actions.add_parser("list", help="The queue in launch order")
    nxt = actions.add_parser("next", help="The entries to launch at FREE free slots")
    nxt.add_argument("--free", type=int, required=True)
    status = actions.add_parser("status", help="The cloud lane's answer for an entry")
    status.add_argument("id")
    status.add_argument("state")
    status.add_argument("--pod")
    status.add_argument("--reason")
