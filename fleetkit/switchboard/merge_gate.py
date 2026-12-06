"""The pure gate predicates of bin/merge_gate.py (strangler copy; parity tests in tests/switchboard/test_fleetkit_merge_gate.py).

Configuration validation and reading, the gated/held predicates, the macOS-leg reading, the merge decision and its block, the lock name and
staleness test. `now` is always a parameter; no file, process, clock or network is touched.
Pinned to the legacy source: each function and constant below is a byte-for-byte copy of the same name in bin/merge_gate.py, and
tests/switchboard/test_fleetkit_merge_gate.py runs both over the same generated tables.
Status: a temporary duplicate; its owner and end condition are in docs/fleetkit-cutover.md.
Not here: review_blockers (it already has one shared owner, shims/review_rule.py), read_facts, rerun, wait_*, Guard, locks and passes on disk, pid_alive, gate_pass, check_merge, pass_and_merge (GitHub, files, clock, processes).
"""
from __future__ import annotations

import re

# PINNED: each name below is the intended duplicate of the same name in bin/merge_gate.py; tests/switchboard/test_fleetkit_merge_gate.py compares the source text.
CONFIG_KEY = "merge_gate"   # the module declares its own configuration key (bin/fleet-switchboard config_declarations)
WAIT_MINUTES = 45           # the longest the gate waits for the re-run
LOCK_MINUTES = 20           # a lock is recovered when its holder has held it longer than this without merging
HOLDER_GRACE = 120          # seconds a lock is kept when its holder process is gone (a shell that ran the gate has exited; the merge follows)
REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
BRANCH_RE = re.compile(r"^[A-Za-z0-9._/-]{1,100}$")
HOLD_WORDS = ("merge-captain", "hold-")   # a label that holds the pull request for the owner (by suffix, whatever the prefix)
UBUNTU_LEGS = ("test (ubuntu-latest)", "test-cloud (ubuntu-latest)")
MAC_LEGS = ("test (macos-latest)", "test-cloud (macos-latest)")
MERGE_FLAGS = ("--squash",)   # the one merge method the shim's gated path allows here; never --admin, never an over-review flag


def validate(raw, source="config"):
    """`merge_gate`: absent = nothing is enforced. Else {"repos": {"owner/name": {"branches": ["main"]} or null}, "wait_minutes": n, "lock_minutes": n}.
    A listed repository without `branches` gates its default branch only; the integration branch is gated only when listed. Raises ValueError."""
    if raw is None:
        return
    bad = ValueError("%s: 'merge_gate' must be {\"repos\": {\"owner/name\": {\"branches\": [\"main\"]}}, \"wait_minutes\": n, \"lock_minutes\": n}, got %r" % (source, raw))
    if not isinstance(raw, dict) or set(raw) - {"repos", "wait_minutes", "lock_minutes"}:
        raise bad
    repos = raw.get("repos", {})
    if not isinstance(repos, dict):
        raise bad
    for name, entry in repos.items():
        if not isinstance(name, str) or not REPO_RE.match(name) or entry not in (None, {}) and not (
                isinstance(entry, dict) and set(entry) == {"branches"} and isinstance(entry["branches"], list) and entry["branches"]
                and all(isinstance(b, str) and BRANCH_RE.match(b) for b in entry["branches"])):
            raise bad
    for key in ("wait_minutes", "lock_minutes"):
        value = raw.get(key)
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not 1 <= value <= 1440):
            raise bad


def settings(config):
    """{"repos": {lower-cased repo: [branches] or None}, "wait": seconds, "lock": seconds} from the configuration (never raises)."""
    raw = config.get(CONFIG_KEY) if isinstance(config, dict) else None
    raw = raw if isinstance(raw, dict) else {}
    repos = {}
    for name, entry in (raw.get("repos") if isinstance(raw.get("repos"), dict) else {}).items():
        branches = entry.get("branches") if isinstance(entry, dict) else None
        repos[str(name).lower()] = list(branches) if isinstance(branches, list) else None
    def minutes(key, default):
        value = raw.get(key)
        return (value if isinstance(value, (int, float)) and not isinstance(value, bool) and 1 <= value <= 1440 else default) * 60
    return {"repos": repos, "wait": minutes("wait_minutes", WAIT_MINUTES), "lock": minutes("lock_minutes", LOCK_MINUTES)}


def listed(conf, repo):
    return repo.lower() in conf["repos"]


def is_gated(conf, repo, branch, default_branch):
    """True when `branch` of `repo` is gated: the repository is listed and the branch is in its `branches`, or (no `branches`) is its default branch."""
    if not listed(conf, repo):
        return False
    branches = conf["repos"][repo.lower()]
    return branch in branches if branches is not None else branch == default_branch


def is_held(labels):
    return any(any(word in str(label).lower() for word in HOLD_WORDS) for label in labels or [])


def judge_legs(states, later_run):
    """(applies, ok, reading): `states` maps a leg name to its conclusion word (`success`, `skipped`, `cancelled`, `failure`, `in_progress`...); a leg not in it is
    absent. `later_run` is true when the head had an earlier run than the one that carried the macOS legs (the gate pass's merge-ref run), so the reading says which.
    Not applicable (applies False) when the ubuntu legs are not there at all."""
    if not any(n in states for n in UBUNTU_LEGS):
        return False, True, "no macOS rule for this workflow"
    bad = ["%s %s" % (n, states.get(n) or "absent") for n in MAC_LEGS if states.get(n) != "success"]
    if bad:
        return True, False, "the macOS legs are not green (%s): the gate pass's run on the merge ref must report both" % "; ".join(bad)
    return True, True, "macOS legs green on the gate pass's run on the merge ref of this head" if later_run else "macOS legs green at the head"


def rollup_legs(newest, rollup):
    """The same reading from gh's statusCheckRollup (G4): (applies, ok, reading). `newest` is the caller's `ci_runs.newest(rollup)` (the module the daemon
    configured: a leg is its NEWEST check); the run id is in the check's URL."""
    states, runs = {}, {}
    for check in newest:
        name = check.get("name")
        if name in UBUNTU_LEGS + MAC_LEGS:
            done = check.get("status") in (None, "COMPLETED")
            states[name] = str(check.get("conclusion") or "").lower() if done else "in_progress"
            runs[name] = (re.search(r"/runs/(\d+)", str(check.get("detailsUrl") or "")) or [None, None])[1]
    every = {m.group(1) for c in (rollup if isinstance(rollup, list) else []) if isinstance(c, dict)
             for m in [re.search(r"/runs/(\d+)", str(c.get("detailsUrl") or ""))] if m}
    mac_runs = {runs[n] for n in MAC_LEGS if runs.get(n)}
    return judge_legs(states, bool(mac_runs) and bool(every - mac_runs))


def decide(facts, waived=False):
    """(allowed, reason, need): whether a merge is allowed now and why in ONE line; `need` is "rerun" when the branch moved and a re-run is the way
    forward, else None. Fail closed: an unread, unknown or pending state never allows. A waiver (a logged one for this head) allows and says so."""
    if waived:
        return True, "waived: a logged waiver names this head", None
    if facts["problems"]:
        return False, "unreadable: %s" % facts["problems"][0], None
    if facts["state"] != "OPEN":
        return False, "the pull request is %s, not open" % (facts["state"] or "in an unknown state").lower(), None
    if not facts["gated"]:
        return True, "branch %s is not gated: no gate pass is needed" % facts["branch"], None
    if facts["branch_result"] == "red":
        red = [r["workflow"] for r in facts["branch_runs"] if r["result"] == "red"]
        return False, "the latest completed run on %s is red (%s): nothing merges into it until it is fixed, except what a waiver names" % (facts["branch"], ", ".join(red[:3])), None
    if facts["pr_result"] == "none":
        return False, "no CI run at the head %s: nothing was tested" % facts["head"][:8], None
    if facts["pr_result"] == "red":
        return False, "CI is red at the head %s: failing %s" % (facts["head"][:8], ", ".join(facts["failing"][:3])), None
    if facts["pr_result"] == "pending":
        return False, "CI is still running at the head %s: wait for it" % facts["head"][:8], None
    applies, legs_ok, legs_said = facts["legs"]
    if applies and not legs_ok:
        return False, legs_said, "rerun" if "absent" in legs_said else None
    if not facts["run_base"]:
        return False, "the branch tip the last run was computed on is not recorded: re-run its CI", "rerun"
    if facts["run_base"] != facts["tip"]:
        return False, "%s moved after the last green run (tested on %s, tip now %s%s): its CI must run again on the current merge ref" % (
            facts["branch"], facts["run_base"][:8], facts["tip"][:8], ", %d commits behind" % facts["behind"] if facts.get("behind") is not None else ""), "rerun"
    return True, "green at the head %s on the current tip %s%s" % (facts["head"][:8], facts["tip"][:8], "; " + legs_said if applies else ""), None


def block(facts, allowed, reason, waived=False):
    """The one block `merge-gate` prints."""
    short = lambda s: s[:8] if s else "unknown"
    lines = ["merge-gate %s#%d" % (facts["repo"], facts["number"]),
             "  branch %s: %s" % (facts["branch"] or "unknown", "gated" if facts["gated"] else "not gated"),
             "  branch tip now:           %s" % short(facts["tip"]),
             "  CI computed on tip:       %s" % short(facts["run_base"]),
             "  equal:                    %s" % ("yes" if facts["tip"] and facts["tip"] == facts["run_base"] else "no"),
             "  CI result at head %s: %s%s" % (short(facts["head"]), facts["pr_result"], (" (" + ", ".join(facts["failing"][:3]) + ")") if facts["failing"] else ""),
             "  latest run on branch:     %s" % (", ".join("%s %s at %s" % (r["workflow"], r["result"], short(r["sha"])) for r in facts["branch_runs"][:3]) or facts["branch_result"]),
             "  merge allowed now:        %s: %s" % ("yes" if allowed else "no", reason)]
    return "\n".join(lines)


def lock_name(repo, branch):
    return re.sub(r"[^A-Za-z0-9._-]", "_", "%s@%s" % (repo.lower(), branch)) + ".lock.json"


def lock_stale(lock, now, lease, alive):
    """(stale, why): the lease ran out, or the holder's process is gone and the grace after the pass is over."""
    since = lock.get("since") if isinstance(lock.get("since"), (int, float)) else 0
    if now - since > lease:
        return True, "held longer than %d minutes without a merge" % (lease // 60)
    pid = lock.get("pid")
    if isinstance(pid, int) and not isinstance(pid, bool) and pid > 0 and now - since > HOLDER_GRACE and not alive(pid):
        return True, "its holder is gone"
    return False, ""

