"""fleet_hud_inspector: the Work Inspector data of the Fleet HUD (the model lives in `fleetkit/hud/inspector.py`; the public names delegate to it directly).

inspector(row, findings_text, wake_evidence) takes a Floor session row, either shape: {session_id, repo, ref, mode,
state, round_num, candidate_sha, landed_sha, updated_at} or the older {name, state, repo, branch, rounds}. It returns
{id, title, metadata, exit_reason, artifacts, stages, tabs}. stages is the spire-land timeline (author, checks, council,
repair, landed), each {name, state: done|active|failed|pending, detail}, derived from the row and, when given, land
output text. Text is already redacted upstream: it is stripped of terminal escapes and clipped, never redacted.
The legacy bodies were deleted (Phase 3, docs/fleetkit-cutover.md): an import failure of fleetkit raises ImportError, and a fleetkit failure
at call time is raised as RuntimeError with the type name and the text."""
import os
import sys

_FLEETKIT_HUD_INSPECTOR = []   # [module] once resolved (docs/fleetkit-cutover.md); tests reset it by slice assignment


def _fleetkit_hud_inspector():
    """fleetkit.hud.inspector; ImportError with the real cause when it does not import. Resolved once."""
    if _FLEETKIT_HUD_INSPECTOR:
        return _FLEETKIT_HUD_INSPECTOR[0]
    root = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    for attempt in (1, 2):
        try:
            found = __import__("fleetkit.hud.inspector", fromlist=["inspector"])
            break
        except ImportError as err:
            if attempt == 2 or root in sys.path:
                raise _import_error(err, root) from err
            sys.path.insert(0, root)
        except Exception as err:   # a SyntaxError or a fault inside a fleetkit module: said as it is, not as a missing directory
            raise _import_error(err, root) from err
    _FLEETKIT_HUD_INSPECTOR.append(found)
    return found


def _import_error(err, root):
    missing = isinstance(err, ModuleNotFoundError) and str(getattr(err, "name", "")).startswith("fleetkit")
    return ImportError("fleetkit.hud.inspector is required and did not import (%s: %s)%s"
                       % (type(err).__name__, err, "; fleetkit/ directory missing next to tools/ (%s/fleetkit)" % root if missing else ""))


def _call(name, *args):
    """The fleetkit.hud.inspector function `name`; a failure of it is raised as RuntimeError('<type>: <text>') from the original."""
    mod = _fleetkit_hud_inspector()
    try:
        return getattr(mod, name)(*args)
    except Exception as err:
        raise RuntimeError("fleetkit.hud.inspector.%s failed: %s: %s" % (name, type(err).__name__, err)) from err


STAGE_NAMES = _fleetkit_hud_inspector().STAGE_NAMES


def adapt_findings(text, limit=2048):
    """Strip ANSI escapes and control characters; clip to limit characters on a line boundary (fleetkit.hud.inspector.adapt_findings)."""
    return _call("adapt_findings", text, limit)


def exit_reason(row, text=None):
    """One line saying why the work stopped, or None (fleetkit.hud.inspector.exit_reason)."""
    return _call("exit_reason", row, text)


def inspector(row, findings_text=None, wake_evidence=None):
    """The Work Inspector data of one session row (fleetkit.hud.inspector.inspector; see the module docstring)."""
    return _call("inspector", row, findings_text, wake_evidence)
