"""The docker reaper's pure selection of bin/switchboard/docker_reaper.py (strangler copy; parity tests in tests/switchboard/test_fleetkit_docker_reaper.py).

Labels, the strict id shapes, `_docker_run`, `_docker_inspect`, `_docker_labelled` and `docker_reap`. The docker binary, the process runner (`runner`),
`now` and the audit are all parameters: nothing here starts a process or reads a clock or a file. `_plain` and `_one_line` are copies of the
daemon's helpers (the second is `decision_core.one_line`).
Status: temporary; the legacy file now delegates here (fk-t82) and keeps its old bodies as _legacy_*; the copies of _plain and _one_line go with those bodies (docs/fleetkit-cutover.md).
Not here: _docker_problem, _docker_executable, _docker_message (they stat the filesystem and PATH), DockerReapFacts (thread, state file) and the temp janitor.
"""
from __future__ import annotations

import json
import re
import subprocess


def _one_line(text, limit=300):
    """`text` on one line, at most `limit` characters (an ellipsis when it was cut)."""
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[:limit - 1] + "\u2026"


def _plain(text, limit=300):
    """One line with every control character (ESC included) turned into a space, bounded: for text GitHub's users write (a label, a check name)."""
    return _one_line(re.sub(r"[\x00-\x1f\x7f-\x9f]", " ", str(text)), limit)


DOCKER_LABEL_OWNER = "fleet.owner"
DOCKER_LABEL_EXPIRES = "fleet.expires"
DOCKER_REAP_TIMEOUT = 60
DOCKER_REAP_FILE = "docker-reap.json"
DOCKER_REAP_INTERVAL = 86400
DOCKER_REAP_RETRY = 3600
_DOCKER_LIST_IDS = {   # the ids only (never a label in a line: a label value may hold a newline), then `inspect` says the truth
    "container": ("ps", "-a", "-q", "--no-trunc", "--filter", "label=" + DOCKER_LABEL_EXPIRES),
    "network": ("network", "ls", "-q", "--no-trunc", "--filter", "label=" + DOCKER_LABEL_EXPIRES),
    "volume": ("volume", "ls", "-q", "--filter", "label=" + DOCKER_LABEL_EXPIRES),
}
_DOCKER_RUNNING_IDS = ("ps", "-q", "--no-trunc", "--filter", "status=running")
_DOCKER_REMOVE = {"container": ("rm", "-f", "--"), "network": ("network", "rm", "--"), "volume": ("volume", "rm", "--")}
_DOCKER_ID = {"container": re.compile(r"[0-9a-f]{64}"), "network": re.compile(r"[0-9a-f]{64}"), "volume": re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,254}")}
DOCKER_EPOCH_MIN = 10 ** 9      # an expiry before the year 2001 is not a plan, it is a way to get an object removed at once
DOCKER_INSPECT_CHUNK = 100


def _docker_run(docker, runner, argv):
    done = runner([docker] + list(argv), capture_output=True, text=True, timeout=DOCKER_REAP_TIMEOUT, stdin=subprocess.DEVNULL)
    if done.returncode != 0:
        raise OSError("docker %s: exit %s: %s" % (" ".join(argv[:2]), done.returncode, _plain(done.stderr or done.stdout, 160)))
    return done.stdout or ""


def _docker_inspect(docker, runner, kind, ids):
    """The inspect records of `ids` (a list of dicts): the labels as docker says they are NOW."""
    found = []
    for start in range(0, len(ids), DOCKER_INSPECT_CHUNK):
        try:
            records = json.loads(_docker_run(docker, runner, ("inspect", "--type", kind) + ("--",) + tuple(ids[start:start + DOCKER_INSPECT_CHUNK])) or "[]")
        except ValueError:
            raise OSError("docker inspect: not JSON")
        found.extend(r for r in records if isinstance(r, dict))
    return found


def _docker_labelled(kind, record):
    """(id, owner, expires) when the record carries BOTH labels with an owner and an epoch expiry, else None. The id is checked against the strict shape for its kind."""
    labels = ((record.get("Config") or {}).get("Labels") if kind == "container" else record.get("Labels")) or {}
    ident = record.get("Id") if kind != "volume" else record.get("Name")
    owner, expires = labels.get(DOCKER_LABEL_OWNER), labels.get(DOCKER_LABEL_EXPIRES)
    if not (isinstance(ident, str) and _DOCKER_ID[kind].fullmatch(ident) and isinstance(owner, str) and owner.strip()
            and isinstance(expires, str) and re.fullmatch(r"\d{1,12}", expires) and int(expires) >= DOCKER_EPOCH_MIN):
        return None
    return ident, owner.strip(), int(expires)


def docker_reap(docker, runner, now, apply, audit=None, actor="daemon"):
    """Remove (apply) or list (dry run) the EXPIRED labelled docker objects. Returns {"removed": [...], "kept": [...], "errors": [...]}; each entry is
    (kind, id, owner, expires[, reason]). What is listed is only ids; each object's labels are read from `docker inspect` (not from a text line a label
    could forge), and an id must have docker's own shape. A listing that fails ends the run before anything is removed. The listing and the removal are
    two steps: a volume a container starts to use in between is refused by docker itself, which is the backstop."""
    result = {"removed": [], "kept": [], "errors": []}
    expired = {}
    try:
        for kind, argv in _DOCKER_LIST_IDS.items():
            ids = [line.strip() for line in _docker_run(docker, runner, argv).splitlines() if _DOCKER_ID[kind].fullmatch(line.strip())]
            expired[kind] = []
            for record in _docker_inspect(docker, runner, kind, ids) if ids else []:
                labelled = _docker_labelled(kind, record)
                if labelled is None:
                    continue
                if labelled[2] <= now:
                    expired[kind].append(labelled)
                else:
                    result["kept"].append((kind,) + labelled + ("not expired",))
    except (OSError, subprocess.SubprocessError) as err:
        result["errors"].append(_plain(str(err), 200))
        return result

    def remove(kind, ident, owner, expires):
        if apply:
            try:
                _docker_run(docker, runner, _DOCKER_REMOVE[kind] + (ident,))
            except (OSError, subprocess.SubprocessError) as err:
                result["errors"].append(_plain("%s %s: %s" % (kind, ident, err), 200))
                return
            result["removed"].append((kind, ident, owner, expires))
            try:
                if audit is not None:
                    audit.append(actor, "docker.reaped", ident, {"kind": kind, "owner": owner, "expires": expires})
            except Exception as err:   # the object is already gone: say the audit failed and go on with the rest
                result["errors"].append(_plain("audit of %s %s failed: %s" % (kind, ident, err), 200))
            return
        result["removed"].append((kind, ident, owner, expires))

    for labelled in expired["container"]:
        remove("container", *labelled)
    for labelled in expired["network"]:
        remove("network", *labelled)
    if expired["volume"]:
        try:
            running = [line.strip() for line in _docker_run(docker, runner, _DOCKER_RUNNING_IDS).splitlines() if _DOCKER_ID["container"].fullmatch(line.strip())]
            in_use = {m.get("Name") for r in (_docker_inspect(docker, runner, "container", running) if running else []) for m in (r.get("Mounts") or [])
                      if isinstance(m, dict) and m.get("Type") == "volume"}   # after the containers went: what a still-running one holds
        except (OSError, subprocess.SubprocessError) as err:
            result["errors"].append(_plain(str(err), 200))
            return result
        for ident, owner, expires in expired["volume"]:
            if ident in in_use:
                result["kept"].append(("volume", ident, owner, expires, "a running container mounts it"))
            else:
                remove("volume", ident, owner, expires)
    return result
