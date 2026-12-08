"""endpoint_liveness (#1181): the liveness of a row that has no pane to judge. ON DEMAND only (the doctor's charters check, tests): the daemon pass never calls it. It needs a CLOUD RECORD (state/cloud/NAME.json); with none the answer is `unknown`. It then runs `fleet-switchboard read NAME --cloud-only --limit 1`, which reads the session THROUGH THAT RECORD (the row's endpoint value is not read here) and never falls to a local agent of the same name. The answer is `alive` with the time it answered, or `unknown`: NEVER `dead`. A failed, slow, refused or partial answer is
`unknown` and changes nothing. The request is the reused `fleet-switchboard read NAME` (tunnel + the pod's own Basic-auth password, kept by cloud_worker); no credential is read here or stored in the row.

    check(name, row, ...) -> {"verdict": "alive", "at": epoch} | {"verdict": "unknown", "why": text}
    check_all(rows, ...)  -> {name: answer}: one request per row, all at once (on demand; never per pass), never waiting longer than LIVENESS_SECONDS in all.
"""
import os
import sys
import time

LIVENESS_SECONDS = 5   # the one named time limit: a request, and the whole pass's wait for all of them
SWITCHBOARD = os.path.join(os.path.dirname(os.path.realpath(__file__)), "fleet-switchboard")   # FLEET_SWITCHBOARD_BIN names another (a test stub)


_FLEETKIT_LIVENESS = []   # [module] once resolved (docs/fleetkit-cutover.md, cut over directly, no legacy fallback (Phase 3)); tests reset it by slice assignment


def _fleetkit_liveness():
    """fleetkit.floor.liveness. A missing fleetkit/ directory next to bin/ is an ImportError that names it: there is no legacy body to fall back to."""
    if _FLEETKIT_LIVENESS:
        return _FLEETKIT_LIVENESS[0]
    root = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    for attempt in (1, 2):
        try:
            found = __import__("fleetkit.floor.liveness", fromlist=["check"])
            break
        except ImportError as err:
            if attempt == 1 and root not in sys.path:
                sys.path.insert(0, root)
                continue
            raise ImportError("%s needs the fleetkit/ directory next to bin/ (looked in %s): %s" % (os.path.basename(__file__), os.path.join(root, "fleetkit"), err)) from err
    _FLEETKIT_LIVENESS.append(found)
    return found


def read_newest(name, limit):
    """The reused call: `fleet-switchboard read NAME --cloud-only --limit 1`; True when it exits 0 within `limit` seconds (fleetkit.floor.liveness)."""
    return _fleetkit_liveness().read_newest(name, limit)


def has_cloud_record(name):
    """True when state/cloud/NAME.json exists. A local agent of that name is not one."""
    return _fleetkit_liveness().has_cloud_record(name)


def unknown(why):
    return _fleetkit_liveness().unknown(why)


def check(name, row, limit=LIVENESS_SECONDS, read=None, clock=time.time, record=None):
    """One request, only when a cloud record exists for NAME; else unknown. Never raises, never says dead."""
    return _fleetkit_liveness().check(name, row, limit, read or read_newest, clock, record or has_cloud_record)


def check_all(rows, limit=LIVENESS_SECONDS, read=None, clock=time.time, record=None):
    """{name: answer} for {name: row}: one request per row, the pass waits at most `limit` seconds in all."""
    return _fleetkit_liveness().check_all(rows, limit, read or read_newest, clock, record or has_cloud_record)
