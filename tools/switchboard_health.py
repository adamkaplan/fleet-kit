"""switchboard_health: freshness of the switchboard state files (relay, floor-live) and busy Floor sessions gone silent.

    python3 tools/switchboard_health.py [STATE_DIR]   exit 0 healthy, else one reason per line and exit 1

The 120 s default is the stall watchdog's bound (a 2 minute loop); the sidebar in plugins/fleet-decisions-tui/health.mjs
shows a looser 600 s staleness for floor-live.json, a display threshold, not a stall alarm."""
import json
import os
import sys
import time

NAMES = ("relay", "floor-live")
STALL_BOUND_S = 120


def check_freshness(now, mtimes, max_age_s=STALL_BOUND_S):
    """(name, reason) for each of relay and floor-live whose mtime is missing or older than max_age_s."""
    out = []
    for name in NAMES:
        m = mtimes.get(name)
        if m is None:
            out.append((name, "missing"))
        elif now - m > max_age_s:
            out.append((name, "stale: %ds old" % int(now - m)))
    return out


def check_silent_turns(now, sessions, max_silence_s=STALL_BOUND_S):
    """(name, reason) for each busy session with no output for max_silence_s, or with no last_output_at."""
    out = []
    for s in sessions:
        if not s.get("busy"):
            continue
        t = s.get("last_output_at")
        if t is None:
            out.append((s["name"], "busy with no output recorded"))
        elif now - t > max_silence_s:
            out.append((s["name"], "silent: %ds without output" % int(now - t)))
    return out


def _sessions(state_dir):
    """(rows, problems): the usable session rows of floor-live.json, and a (name, reason) for a file or row that cannot be read.
    An absent file is not a problem here (check_freshness reports it as missing)."""
    try:
        with open(os.path.join(state_dir, "floor-live.json")) as f:
            data = json.load(f)
    except FileNotFoundError:
        return [], []
    except (OSError, ValueError) as err:
        return [], [("floor-live", "unparseable: %s" % err)]
    rows = data.get("sessions", []) if isinstance(data, dict) else None
    if not isinstance(rows, list):
        return [], [("floor-live", "unparseable: no sessions list")]
    good, problems = [], []
    for i, r in enumerate(rows):
        if isinstance(r, dict) and "name" in r and "busy" in r:
            good.append(r)
        else:
            problems.append(("floor-live", "row %d lacks name or busy" % i))
    return good, problems


def _mtime(state_dir, name):
    for suffix in ("", ".json"):
        try:
            return os.stat(os.path.join(state_dir, name + suffix)).st_mtime
        except FileNotFoundError:
            pass
    return None


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    state_dir = argv[0] if argv else "state"
    mtimes, unreadable = {}, []
    for n in NAMES:
        try:
            mtimes[n] = _mtime(state_dir, n)
        except OSError as err:
            unreadable.append((n, "unreadable: %s" % err.strerror))
    found = unreadable + check_freshness(time.time(), {k: v for k, v in mtimes.items()})
    found = [f for f in found if not (f[1] == "missing" and f[0] in dict(unreadable))]
    rows, problems = _sessions(state_dir)
    found += problems + check_silent_turns(time.time(), rows)
    for name, reason in found:
        print("%s: %s" % (name, reason))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
