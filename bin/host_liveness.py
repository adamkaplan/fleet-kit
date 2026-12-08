"""host_liveness — is the agent a charter names (`host:<hostname>/<agent>`) on that host's list of agents? (ask #1984, scenario S7)

Three answers: alive (the agent is on the host's list), dead (the host answered and the agent is absent) and unreachable (the host could not
be asked: neither alive nor dead). `check` answers unreachable for every ordinary failure; it lets KeyboardInterrupt and SystemExit through, and a missing fleetkit/ directory raises an ImportError naming it (no legacy body).

The default read: on THIS host the registry read of bin/registry.py (read-only, no lock): the agents that hold a session. On another host ssh
(5-second limit, BatchMode, no password, no credential read or written here) runs the switchboard's read-only `status --json` there and takes
the agent names of its overview. Any failure is unreachable.

The readers live in fleetkit/floor/liveness.py; this file delegates to them and has no legacy body (cut over directly, Phase 3).
"""
import os
import socket
import subprocess
import sys

SSH_SECONDS = 5
NAME = "[A-Za-z0-9][A-Za-z0-9._-]{0,63}"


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


def _local(state_dir=None):
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import registry
    state = state_dir or os.environ.get("FLEET_REGISTRY_DIR") or os.path.join(
        os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "fleet-switchboard")
    return _fleetkit_liveness().local_names(registry.read(state))


def _remote(host, runner=subprocess.run):
    return _fleetkit_liveness().remote_names(host, runner)


def default_ask(host, agent, this_host=None, remote=_remote, local=_local):
    return _fleetkit_liveness().default_ask(host, agent, this_host, remote, local)


def check(host, agent, ask=None, this_host=None):
    return _fleetkit_liveness().check_host(host, agent, ask, this_host, _remote, _local)
