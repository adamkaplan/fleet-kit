"""registry: the one agent registry (slice 2 of #903). Interface frozen in docs/agent-registry.md (#906).

One file, `registry.json`, in the daemon's state directory (mode 0600): `{"version": 1, "agents": {name: Agent}, "retired": {name: Retired}}`.
Readers take no lock and rely on the atomic write (temp file, fsync, rename). Every write call takes an exclusive flock on `registry.lock`, reads,
changes and writes in one step, and returns `{"changed": bool, "problem": str|None}`. LOCK ORDER: this lock first, then the boss-record lock.

`read` returns `{"whole", "version", "agents", "retired", "problem"}`: `whole` is true only when the file was read, parsed and its version is known
(a missing file is whole and empty). Anything else reads nothing (`agents` and `retired` empty, `whole` false, one `problem` line); a caller that
ACTS on a read acts only when `whole` is true. `pane-health.json` and `retired.json` are folded in on the first read or write of a state directory
that has no registry yet; `retired.json` is then rewritten from the registry as DERIVED output on every change.

Python 3.9+, standard library only; loaded by path from beside bin/fleet-switchboard.
"""

import fcntl
import json
from urllib.parse import urlsplit, parse_qsl
import os
import time
from pathlib import Path

import importlib.util as _ilu
_spec = _ilu.spec_from_file_location("record_json", str(Path(__file__).resolve().parent / "record_json.py"))
_record_json = _ilu.module_from_spec(_spec)
_spec.loader.exec_module(_record_json)   # the shared bounded-depth parse (#1314): registry.json and retired.json are record files another process can write

VERSION = 1
FILE = "registry.json"
LOCK = "registry.lock"
AUDIT = "registry-audit.jsonl"
RETIRED_DERIVED = "retired.json"
PANE_HEALTH = "pane-health.json"
MAX_BYTES = 4000000
AUDIT_MAX_BYTES = 512000
RETIRED_KEEP_SECONDS = 4 * 7 * 86400   # a retirement long past the status window is dropped (the bound the old retired.json had)
STATES = ("working", "blocked", "idle", "detached", "dead")
ORCHESTRATOR = "orchestrator"   # the role of an agent that owns a charter (a name, not a comparison: this module decides nothing about who may act)
PROJECTIONS = ("discovery", "change", "record")   # the three fixed-list views of a row: discovery from the registry, the pane pass's change test, the retirement record
REQUIRED_FIELDS = ("session", "pane", "role", "charter", "repo", "workspace", "cwd")   # the seven fields every row carries (None when unknown)
OPTIONAL_FIELDS = ("endpoint",)   # additive fields: written only when given, never as null (no field is added to a row that has none)
ROW_FIELDS = REQUIRED_FIELDS + OPTIONAL_FIELDS + ("state", "kind", "run_id", "since", "bell")   # THE tuple: every field a row can hold; each projection below derives from it
# A field is in all three projections unless named here, with the reason. A field of ROW_FIELDS in no projection and not exempt fails the completeness test.
EXEMPT = {
    ("session", "record"): "kept as the retirement entry's own `session`",
    ("state", "discovery"): "the pane pass takes the state from its own verdict",
    ("state", "record"): "a retired agent has no live state",
    ("kind", "discovery"): "the pane pass judges local rows only",
    ("kind", "change"): "never changed by the pane pass",
    ("kind", "record"): "kept by pane_record's non-local rule",
    ("run_id", "discovery"): "the pane pass judges local rows only",
    ("run_id", "change"): "never changed by the pane pass",
    ("run_id", "record"): "kept by pane_record's non-local rule",
    ("since", "discovery"): "set by the registry",
    ("since", "change"): "set by the registry",
    ("since", "record"): "set by the registry",
    ("bell", "discovery"): "a person's opt-in, kept by upsert",
    ("bell", "change"): "a person's opt-in, kept by upsert",
    ("bell", "record"): "a person's opt-in, not a pane field",
}


def fields_of(projection):
    """The fields of one projection, derived from ROW_FIELDS and EXEMPT (the only place a projection's list is made)."""
    return tuple(f for f in ROW_FIELDS if (f, projection) not in EXEMPT)


AGENT_FIELDS = fields_of("discovery")   # what discovery takes of a row
CHANGE_FIELDS = fields_of("change")     # what the pane pass compares (state included)
RECORD_FIELDS = fields_of("record")     # what a retirement keeps of an agent row
LOCK_SECONDS = 5
BELL_MIGRATED = "bell-migrated.json"   # written once the one-time migration of the live bell state into the `bell` field has run
BELL_DEFAULT = False   # a record with no `bell` field: the heartbeat's opt-in is OFF until `set_bell` (or `fleet-heartbeat bell NAME on`) turns it on; the ONE place the default lives


def _version_line(found):
    return "%s is version %s; this reader knows %d: nothing read" % (FILE, found, VERSION)


def _empty(whole=True, problem=None, version=VERSION):
    return {"whole": whole, "version": version, "agents": {}, "retired": {}, "problem": problem}


def _is_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _parse(raw):
    """The Read for the bytes of the file."""
    if len(raw) > MAX_BYTES:
        return _empty(False, "%s is too large: nothing read" % FILE)
    try:
        doc = _record_json.parse_bounded(raw.decode("utf-8"))
    except (ValueError, UnicodeError):
        return _empty(False, "%s is not valid JSON: nothing read" % FILE)
    if not isinstance(doc, dict) or not _is_int(doc.get("version")):
        return _empty(False, "%s has no version: nothing read" % FILE)
    if doc["version"] > VERSION:
        return _empty(False, _version_line(doc["version"]), doc["version"])
    agents, retired = doc.get("agents"), doc.get("retired", {})
    if not isinstance(agents, dict) or not isinstance(retired, dict) \
            or not all(isinstance(v, dict) for v in agents.values()) or not all(isinstance(v, dict) for v in retired.values()):
        return _empty(False, "%s is not a map of agents: nothing read" % FILE)
    return {"whole": True, "version": doc["version"], "agents": agents, "retired": retired, "problem": None}


def _load(state_dir):
    """The file as it is: a Read, with `exists` apart. No migration."""
    try:
        with open(str(Path(state_dir) / FILE), "rb") as handle:
            raw = handle.read(MAX_BYTES + 1)
    except FileNotFoundError:
        return None
    except OSError as err:
        return _empty(False, "%s cannot be read (%s): nothing read" % (FILE, getattr(err, "strerror", None) or type(err).__name__))
    return _parse(raw)


def _small(state_dir, name):
    try:
        with open(str(Path(state_dir) / name), "rb") as handle:
            raw = json.loads(handle.read(1000001).decode("utf-8"))
    except (OSError, ValueError, UnicodeError):
        return {}
    return raw if isinstance(raw, dict) else {}


def _old_retired(state_dir):
    """(retired map, problem) from the old `retired.json`: a MISSING file is empty; one that is unreadable, not JSON, not a map of objects or too large is a
    problem (the fold must never read corruption as 'nobody is retired': that would let a retired agent come back)."""
    try:
        with open(str(Path(state_dir) / RETIRED_DERIVED), "rb") as handle:
            raw = handle.read(1000001)
    except FileNotFoundError:
        return {}, None
    except OSError as err:
        return {}, "%s cannot be read (%s)" % (RETIRED_DERIVED, getattr(err, "strerror", None) or type(err).__name__)
    try:
        data = _record_json.parse_bounded(raw.decode("utf-8"))
    except (ValueError, UnicodeError):
        return {}, "%s is not valid JSON" % RETIRED_DERIVED
    if not isinstance(data, dict) or len(raw) > 1000000 or not all(isinstance(v, dict) for v in data.values()):
        return {}, "%s is not a map of retired agents" % RETIRED_DERIVED
    return data, None


def pane_record(row):
    """What a retirement keeps of an agent row: the pane fields, and for a non-local agent its `kind` and `run_id` (so `unretire` restores a cloud worker as one)."""
    out = {k: row[k] for k in RECORD_FIELDS if isinstance(row, dict) and row.get(k) is not None}
    if isinstance(row, dict) and row.get("kind") not in (None, "local"):
        out["kind"] = row["kind"]
        if row.get("run_id") is not None:
            out["run_id"] = row["run_id"]
    return out


def _agent(fields, state="idle", since=None):
    """A complete Agent: the seven fields, `state`, `kind`, `run_id`, `since`; a new optional field given is kept."""
    out = {k: fields.get(k) for k in REQUIRED_FIELDS}
    out.update({k: v for k, v in fields.items() if k not in out and k not in ("seen",) and not (k in OPTIONAL_FIELDS and v is None)})
    out["state"] = out.get("state") if out.get("state") in STATES else state
    out["kind"] = out.get("kind") or "local"
    out["run_id"] = out.get("run_id")
    out["since"] = out.get("since") if _is_int(out.get("since")) else (since if since is not None else int(time.time()))
    return out


def fold_old(state_dir, now=None):
    """The registry document made from today's records: `pane-health.json` agents (with their states), `retired.json` and the cloud records
    of `state/cloud/*.json`. Nothing is lost: the seven fields, every retirement incl. `record` and `headless`. Pure: reads, writes nothing."""
    now = int(time.time() if now is None else now)
    health = _small(state_dir, PANE_HEALTH)
    retired, problem = _old_retired(state_dir)
    if problem:
        return _empty(False, "%s: nothing read" % problem)
    states = health.get("states") if isinstance(health.get("states"), dict) else {}
    agents = {}
    for name, row in (health.get("agents") if isinstance(health.get("agents"), dict) else {}).items():
        if not isinstance(row, dict):
            continue
        entry = retired.get(name)
        if isinstance(entry, dict) and entry.get("session") is not None and entry.get("session") == row.get("session"):
            continue   # retired for this very session: it lives under `retired` only
        live = (states.get(name) or {}).get("state") if isinstance(states.get(name), dict) else None
        mapped = {"detached": "detached", "dead": "dead"}.get(live, "idle")
        agents[name] = _agent(row, mapped, row.get("seen") if _is_int(row.get("seen")) else now)
    cloud = Path(state_dir) / "cloud"
    if cloud.is_dir():
        for path in sorted(cloud.glob("*.json")):
            try:
                rec = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            if isinstance(rec, dict) and path.name[:-5] not in agents and not covers(retired.get(path.name[:-5]), rec.get("session")):
                agents[path.name[:-5]] = _agent({"session": rec.get("session"), "repo": rec.get("repo"), "kind": "cloud",
                                                 "run_id": rec.get("run_id") or rec.get("runtime_id")}, "idle", now)
    return {"whole": True, "version": VERSION, "agents": agents, "retired": retired, "problem": None}


def _text(doc):
    return json.dumps({"version": doc["version"] if _is_int(doc.get("version")) else VERSION, "agents": doc["agents"], "retired": doc["retired"]},
                      indent=1, sort_keys=True) + "\n"


def _write_atomic(path, text):
    temp = path.with_name("%s.%d.tmp" % (path.name, os.getpid()))
    fd = os.open(str(temp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.rename(str(temp), str(path))
    except OSError:
        try:
            os.unlink(str(temp))
        except OSError:
            pass
        raise


def _derive(state_dir, doc):
    """`retired.json` as derived output of the registry (the old format, so old readers see the same). Best effort: the registry is the record."""
    try:
        _write_atomic(Path(state_dir) / RETIRED_DERIVED, json.dumps(doc["retired"], indent=1, sort_keys=True) + "\n")
    except OSError:
        pass


def _stamp(now):
    return int(time.time() if now is None else now)


def _audit(state_dir, events, now=None):
    if not events:
        return
    path = Path(state_dir) / AUDIT
    try:
        try:
            if path.stat().st_size > AUDIT_MAX_BYTES:
                lines = path.read_text().splitlines()
                path.write_text("\n".join(lines[len(lines) // 2:]) + "\n")
        except OSError:
            pass
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a") as handle:
            for event in events:
                handle.write(json.dumps(dict({"at": _stamp(now)}, **event), sort_keys=True) + "\n")
    except OSError:
        pass


class _Lock:
    def __init__(self, state_dir):
        self.path = Path(state_dir) / LOCK
        self.fd = None

    def __enter__(self):
        self.fd = os.open(str(self.path), os.O_WRONLY | os.O_CREAT, 0o600)
        deadline = time.monotonic() + LOCK_SECONDS
        while True:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError:
                if time.monotonic() > deadline:
                    os.close(self.fd)
                    raise TimeoutError("%s is busy" % LOCK)
                time.sleep(0.02)

    def __exit__(self, *exc):
        try:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
        finally:
            os.close(self.fd)


def _migrate(state_dir):
    """Create the registry from the old records when there is none (under the lock). The Read, or None when it could not be written."""
    try:
        with _Lock(state_dir):
            found = _load(state_dir)
            if found is not None:
                return found
            doc = fold_old(state_dir)
            if not doc["whole"]:
                return doc
            _write_atomic(Path(state_dir) / FILE, _text(doc))
            _derive(state_dir, doc)
            return doc
    except (OSError, TimeoutError):
        return None


def read(state_dir):
    """The Read. No lock. A directory with no registry but old records is folded first; a fold that cannot be written is still returned (in memory)."""
    if state_dir is None:
        return _empty()
    found = _load(state_dir)
    if found is not None:
        return found
    old = [n for n in (PANE_HEALTH, RETIRED_DERIVED) if (Path(state_dir) / n).exists()] or (["cloud"] if (Path(state_dir) / "cloud").is_dir() else [])
    if not old:
        return _empty()
    return _migrate(state_dir) or fold_old(state_dir)


def get(state_dir, name):
    """The Agent, or None. `None` with a problem is not 'absent': use `read` to tell (a caller that acts reads `whole`)."""
    return read(state_dir)["agents"].get(name)


def get_retired(state_dir, name):
    """The Retired record (session, at, by, reason, `record`...), or None. A record with no `session` covers nothing (#870 rule): it is still returned
    (the caller decides), but `known_agent` and `covers` treat it as no agent."""
    entry = read(state_dir)["retired"].get(name)
    return entry if isinstance(entry, dict) else None


def _legacy_covers(entry, session):
    """True when the retirement `entry` is for THIS session (#870: no session on the record covers nothing)."""
    return isinstance(entry, dict) and entry.get("session") is not None and entry.get("session") == session


def _mutate(state_dir, change, now=None):
    """One locked read-change-write. `change(doc)` returns (changed, events, problem)."""
    try:
        with _Lock(state_dir):
            doc = _load(state_dir)
            if doc is None:
                doc = fold_old(state_dir)
            if not doc["whole"]:
                return {"changed": False, "problem": doc["problem"]}
            changed, events, problem = change(doc)
            if changed:
                _write_atomic(Path(state_dir) / FILE, _text(doc))
                _derive(state_dir, doc)
            _audit(state_dir, events, now)   # a change that wrote nothing may still carry an event (a REFUSED removal is audited with its reason)
            return {"changed": changed, "problem": problem}
    except TimeoutError as err:
        return {"changed": False, "problem": str(err)}
    except OSError as err:
        return {"changed": False, "problem": "%s could not be written (%s)" % (FILE, getattr(err, "strerror", None) or type(err).__name__)}


def _prune(retired, now):
    for old in [n for n, v in retired.items() if now - (v.get("at") or 0) > RETIRED_KEEP_SECONDS]:
        retired.pop(old, None)


def _retire(state_dir, name, by, reason, auto, event, session=None, record=None, extra=None, now=None):
    def change(doc):
        now_ = _stamp(now)
        row = doc["agents"].pop(name, None)
        if row is None and session is None and name not in doc["retired"]:
            pass   # nothing known of it: retired with no session, which covers nothing
        _prune(doc["retired"], now_)
        entry = {"at": now_, "by": by, "reason": reason, "session": session or (row or {}).get("session"), "auto": bool(auto)}
        rec = record if record is not None else (pane_record(row) if row else None)
        if rec:
            entry["record"] = rec
        entry.update(extra or {})
        doc["retired"][name] = entry
        return True, [{"event": event, "name": name, "by": by, "reason": reason, "auto": bool(auto), "session": entry["session"]}], None
    return _mutate(state_dir, change, now)


def retire(state_dir, name, by, reason, auto=False, session=None, record=None, extra=None, now=None):
    """The agent keeps its record under `retired` and leaves `agents`. `session`, `record` and `extra` (optional) carry what the caller knows when the
    agent has no row (a lost headless worker, a retirement of an agent seen only by discovery)."""
    return _retire(state_dir, name, by, reason, auto, "retire", session, record, extra, now)


def close(state_dir, name, by, reason, session=None, record=None, extra=None, now=None):
    """The pane is closed on purpose: as `retire`, with the reason recorded."""
    return _retire(state_dir, name, by, reason, False, "close", session, record, extra, now)


def unretire(state_dir, name):
    """The reverse of retire. The agent row comes back from `retired[name].record` with its session (a headless worker, which has no pane record, comes back
    from its own launch record, not from here). `changed: false` with no problem when it was not retired."""
    def change(doc):
        entry = doc["retired"].pop(name, None)
        if entry is None:
            return False, [], None
        if entry.get("session") and not entry.get("headless") and name not in doc["agents"]:
            doc["agents"][name] = _agent(dict(entry["record"] if isinstance(entry.get("record"), dict) else {}, session=entry["session"]), "idle")
        return True, [{"event": "unretire", "name": name}], None
    return _mutate(state_dir, change)


_SECRET_QUERY = ("token", "access_token", "auth", "key", "apikey", "api_key", "secret", "password", "passwd", "sig", "signature", "credential")


def _legacy_endpoint_problem(fields):
    """Why a row may not be written for its endpoint, or None. An endpoint is an address only (PC-4): a URL with a userinfo part or a credential-shaped
    query is refused; a row with an endpoint holds no pane (PC-7)."""
    if not isinstance(fields, dict) or fields.get("endpoint") is None:
        return None
    value = fields["endpoint"]
    if not isinstance(value, str) or not value.strip() or len(value) > 2000:
        return "endpoint must be a non-empty address string: nothing written"
    if fields.get("pane") is not None:
        return "a row with an endpoint holds no pane: nothing written"
    try:
        parts = urlsplit(value if "//" in value else "//" + value)
        userinfo = "@" in (parts.netloc or "")
        query = parse_qsl(parts.query, keep_blank_values=True)
    except ValueError:
        return "endpoint is not an address: nothing written"
    if userinfo or any(k.lower() in _SECRET_QUERY for k, _ in query):
        return "endpoint holds a credential (an address only): nothing written"
    return None


NO_PANE_KINDS = ("cloud", "orchestrator")


def _legacy_no_pane_to_judge(row):
    """THE predicate (#1181): this row has no pane to judge. A row of kind `cloud` or `orchestrator` (with or without an endpoint), or a row that holds an
    endpoint and no pane. Every supervising reader of the dead verdict or the missing count asks it; none reads such a row as dead (PC-1)."""
    if not isinstance(row, dict):
        return False
    if row.get("kind") in NO_PANE_KINDS:
        return True
    return row.get("endpoint") is not None and not row.get("pane")


def _legacy_route_for(row):
    """Where a message to this agent WOULD go (a function only: send does not call it yet): its pane when it has one (as before), else its registry endpoint; None when neither."""
    if not isinstance(row, dict):
        return None
    if row.get("pane") is not None:
        return {"via": "pane", "to": row["pane"]}
    if row.get("endpoint") is not None:
        return {"via": "endpoint", "to": row["endpoint"]}
    return None


def upsert(state_dir, name, agent, now=None):
    """Add or update an agent. NO CHURN: nothing changed writes nothing (`changed: false`). An agent retired for this very session is refused."""
    def change(doc):
        old = doc["agents"].get(name)
        if covers(doc["retired"].get(name), (agent or {}).get("session")):
            return False, [], "%s is retired for this session" % name
        fields = dict(agent or {})
        if (fields.get("kind") or (old or {}).get("kind") or "local") != "local" and fields.get("pane"):
            return False, [], "%s is not a local agent: a cloud worker has no pane (refused pane %s)" % (name, fields["pane"])
        if fields.get("pane"):
            for other, row in doc["agents"].items():   # a pane bound to a LIVE agent is never rebound to another (#1066)
                if other != name and isinstance(row, dict) and row.get("pane") == fields["pane"] and (row.get("kind") or "local") == "local" \
                        and row.get("state") not in ("dead", "detached"):
                    return False, [], "pane %s is bound to the live agent %s: refused to bind it to %s" % (fields["pane"], other, name)
        refused = endpoint_problem(fields)
        if refused:
            return False, [], refused
        if "bell" not in fields:
            if isinstance((old or {}).get("bell"), bool):
                fields["bell"] = old["bell"]   # a pass that records state never forgets the opt-in a person set
            elif old is None and bell_migrated(state_dir):
                fields["bell"] = BELL_DEFAULT   # a NEW agent gets the field; before the one-time migration has run no record is given one, or the migration would skip it and lose its live opt-in
        new = _agent(fields, (old or {}).get("state") or "idle", (old or {}).get("since") or _stamp(now))
        if old == new:
            return False, [], None
        doc["agents"][name] = new
        return True, [{"event": "update" if old else "add", "name": name}] if not old else [], None   # an audit line on add only: a change of state is no event
    return _mutate(state_dir, change, now)


def is_charter(value):
    """True for an issue number a charter can be (a positive int, never a bool)."""
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def orchestrator_charters(agents):
    """{name: charter number} of the orchestrators of a registry's `agents` that record a charter (rows with none are left out). The ONE reading of "whose charter is this" (#969)."""
    return {name: row["charter"] for name, row in (agents or {}).items()
            if isinstance(row, dict) and row.get("role") == ORCHESTRATOR and is_charter(row.get("charter"))}


def duplicate_charters(agents, repos=None):
    """{(repo, charter): [names]} of a charter number recorded by two or more orchestrators of the same repo (sorted names). `repos` maps an agent name to its repo when the row has none."""
    found = {}
    for name, number in orchestrator_charters(agents).items():
        row = agents[name]
        repo = row.get("repo") or (repos or {}).get(name)
        found.setdefault((repo, number), []).append(name)
    return {key: sorted(names) for key, names in found.items() if len(names) > 1}


def set_charter(state_dir, name, charter, by, now=None, check=None):
    """Write an orchestrator's registry charter (an issue number, or None to clear it): the ONLY command-side writer of the field. One audit event with the old and the new value and who ran it.
    Refused (nothing written, a problem line) for an agent not in the registry, one retired, or one that is not an orchestrator, and for a value that is not an issue number or None."""
    refused = []
    def reject(why, text):
        refused.append((why, text))
        return False, [], text
    def change(doc):
        row = doc["agents"].get(name)
        if not isinstance(row, dict):
            return reject("absent", "%s is not a registered agent" % name)
        if name in doc["retired"]:
            return reject("retired", "%s is retired" % name)
        if row.get("role") != ORCHESTRATOR:
            return reject("not an orchestrator", "%s is not an orchestrator" % name)
        if charter is not None and not is_charter(charter):
            return reject("value", "a charter is an issue number or none")
        if check is not None:
            verdict = check(doc, row)   # #1143: the caller's guard, judged on THIS locked read, so check and write are one step
            if verdict:
                return reject(*verdict)
        old = row.get("charter")
        if old == charter:
            return False, [], None
        row["charter"] = charter
        return True, [{"event": "charter", "name": name, "old": old, "new": charter, "by": by}], None
    got = _mutate(state_dir, change, now)
    if refused:
        got = dict(got, why=refused[0][0])
    return got


def _legacy_bell_of(agent):
    """The heartbeat's opt-in of an Agent: its `bell` field when it is a bool, else BELL_DEFAULT. Supervision POLICY: it says who is nudged, never who exists."""
    value = agent.get("bell") if isinstance(agent, dict) else None
    return value if isinstance(value, bool) else BELL_DEFAULT


def set_bell(state_dir, name, on):
    """Set the heartbeat's opt-in of a recorded agent. An agent that is not recorded is refused (it does not exist; nothing is added). NO CHURN."""
    def change(doc):
        row = doc["agents"].get(name)
        if row is None:
            return False, [], "%s is not a recorded agent" % name
        if row.get("bell") is on:
            return False, [], None
        row["bell"] = bool(on)
        return True, [{"event": "bell", "name": name, "bell": bool(on)}], None
    return _mutate(state_dir, change)


def bell_migrated(state_dir):
    return (Path(state_dir) / BELL_MIGRATED).exists()


def migrate_bell(state_dir, belled_panes, whole, now=None):
    """The ONE-TIME migration (#973): write `bell` for every recorded agent that has none, true when its pane is in `belled_panes` (the live bell state the
    caller read ONCE), else false; each write is audited (`bell_migrated`); then the marker file is written and it never runs again. Refuses unless `whole`
    is True (the caller's live read was whole: nothing written, no marker, tried again next pass). Returns {"changed": n, "problem": ...}."""
    if bell_migrated(state_dir):
        return {"changed": 0, "problem": None, "ran": False}
    if whole is not True:
        return {"changed": 0, "problem": "the live read was not whole: nothing migrated", "ran": False}
    count = [0]

    def change(doc):
        events = []
        for name, row in sorted(doc["agents"].items()):
            if isinstance(row, dict) and not isinstance(row.get("bell"), bool):
                row["bell"] = row.get("pane") in belled_panes
                events.append({"event": "bell_migrated", "name": name, "bell": row["bell"]})
        count[0] = len(events)
        return bool(events), events, None
    got = _mutate(state_dir, change, now)
    if got["problem"] is None:
        try:
            _write_atomic(Path(state_dir) / BELL_MIGRATED, json.dumps({"at": _stamp(now), "agents": count[0]}) + "\n")
        except OSError as err:
            return {"changed": count[0], "problem": "marker not written (%s)" % (getattr(err, "strerror", None) or type(err).__name__), "ran": True}
    return {"changed": count[0], "problem": got["problem"], "ran": True}


def no_pane_by_both_rules(row):
    """A row BOTH old rules call pane-less: `no_pane_to_judge(row)` and the registry's old test (no pane, an endpoint). The one copy, used by shows_dead and reconcile_remove."""
    return no_pane_to_judge(row) and row.get("pane") is None and row.get("endpoint") is not None


def _legacy_evidence_shows_absent(evidence):
    """THE one test of the evidence for death (#1884): the pane was READ (listed or not: pane_listed is not None) AND the process of the agent was checked and not found.
    An unchecked part (None) is not absence. Called by shows_dead and by the daemon's pane pass."""
    return isinstance(evidence, dict) and evidence.get("pane_listed") is not None and evidence.get("process_found") is False


def shows_dead(row, evidence):
    """THE registry-side dead verdict: does the evidence show this row dead? A row with no pane to judge (`no_pane_to_judge`): only the bounded
    endpoint check answering "dead". Any other row: its recorded state is `dead` and the pane and the process were both checked absent (an unchecked
    part, None, is not absence). Evidence that is not a dict shows nothing."""
    if not isinstance(evidence, dict):
        return False
    if no_pane_by_both_rules(row):
        return evidence.get("endpoint_verdict") == "dead"
    return row.get("state") == "dead" and evidence_shows_absent(evidence)


def reconcile_remove(state_dir, name, evidence, whole):
    """Remove a DEAD agent. Refuses unless `whole` is True AND the registry's own check of the evidence shows it dead: the agent's recorded state is
    `dead`, and the live read lacked its pane (`evidence["pane_listed"]` false) and its process (`evidence["process_found"]` false)."""
    def change(doc):
        row = doc["agents"].get(name)
        if row is None:
            return False, [], None
        if no_pane_by_both_rules(row):   # a no-pane row: removed only on a bounded check's evidence of death (shows_dead, one verdict)
            if not shows_dead(row, evidence):
                why = "%s has no pane and no evidence of death for its endpoint: nothing removed" % name
                return False, [{"event": "reconcile_refused", "name": name, "evidence": evidence if isinstance(evidence, dict) else None, "why": why}], why
            doc["agents"].pop(name)
            return True, [{"event": "reconcile_remove", "name": name, "evidence": evidence, "session": row.get("session")}], None
        if not shows_dead(row, evidence):
            why = "%s is not shown dead by the evidence: nothing removed" % name
            return False, [{"event": "reconcile_refused", "name": name, "evidence": evidence if isinstance(evidence, dict) else None, "why": why}], why
        doc["agents"].pop(name)
        return True, [{"event": "reconcile_remove", "name": name, "evidence": evidence, "session": row.get("session")}], None
    if whole is not True:
        why = "the read was not whole: nothing removed"
        _audit(state_dir, [{"event": "reconcile_refused", "name": name, "evidence": evidence if isinstance(evidence, dict) else None, "why": why}])
        return {"changed": False, "problem": why}
    return _mutate(state_dir, change)


_FLEETKIT_REGISTRY = []   # fk-t58: [module or None, then names already noted] once resolved (see docs/fleetkit-cutover.md); tests reset it by slice assignment


def _fleetkit_registry():
    """fleetkit.switchboard.registry, or None when it does not import. Resolved once, never raises."""
    if _FLEETKIT_REGISTRY:
        return _FLEETKIT_REGISTRY[0]
    found = None
    import sys as _s
    try:
        for attempt in (1, 2):
            try:
                found = __import__("fleetkit.switchboard.registry", fromlist=["covers"])
                break
            except ImportError:
                root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
                if attempt == 2 or root in _s.path:
                    raise
                _s.path.insert(0, root)
    except Exception as err:   # absent fleetkit is the documented legacy case; any other import failure is said once
        found = None
        if not (isinstance(err, ModuleNotFoundError) and str(getattr(err, "name", "")).startswith("fleetkit")):
            _s.stderr.write("fleetkit.switchboard.registry did not import (%s: %s); the legacy bodies answer\n" % (type(err).__name__, err))
    _FLEETKIT_REGISTRY.append(found)
    return found


def _via_fleetkit_registry(name, legacy, *args):
    """The fleetkit function when there is one, else the legacy body. A fleetkit failure is noted once on standard error, then the legacy body answers."""
    mod = _fleetkit_registry()
    fn = getattr(mod, name, None) if mod is not None else None
    if fn is None:
        return legacy(*args)
    try:
        return fn(*args)
    except Exception as err:
        answer = legacy(*args)
        if name not in _FLEETKIT_REGISTRY[1:]:
            _FLEETKIT_REGISTRY.append(name)
            import sys as _s
            _s.stderr.write("fleetkit %s failed (%s: %s); the legacy body answered\n" % (name, type(err).__name__, err))
        return answer


def covers(entry, session):
    """True when the retirement `entry` is for THIS session (delegates to fleetkit when it imports)."""
    return _via_fleetkit_registry("covers", _legacy_covers, entry, session)


def endpoint_problem(fields):
    """Why a row may not be written for its endpoint, or None (delegates to fleetkit when it imports)."""
    return _via_fleetkit_registry("endpoint_problem", _legacy_endpoint_problem, fields)


def no_pane_to_judge(row):
    """THE predicate (#1181): this row has no pane to judge (delegates to fleetkit when it imports)."""
    return _via_fleetkit_registry("no_pane_to_judge", _legacy_no_pane_to_judge, row)


def route_for(row):
    """Where a message to this agent would go, or None (delegates to fleetkit when it imports)."""
    return _via_fleetkit_registry("route_for", _legacy_route_for, row)


def bell_of(agent):
    """The heartbeat's opt-in of an Agent (delegates to fleetkit when it imports)."""
    return _via_fleetkit_registry("bell_of", _legacy_bell_of, agent)


def evidence_shows_absent(evidence):
    """THE one test of the evidence for death (#1884) (delegates to fleetkit when it imports)."""
    return _via_fleetkit_registry("evidence_shows_absent", _legacy_evidence_shows_absent, evidence)
