"""Record-only shadow of the FSM 4 engine at the decision write commands (#34, slice S4b-1a).

Off unless the caller's environment mapping has FLEET_FSM4_SHADOW == '1'. With it unset nothing here imports fleetkit, calls
the audit function or changes anything. With it on, one Observation per decision write goes to the engine's ShadowRunner
whose sink is the injected `audit` callable: a disagreement, an unmapped input or an error is RECORDED and never acted on.
Nothing is returned for a caller to use and nothing raises. Everything is a parameter (`environ`, `audit`): no name of the
entry is used, only the standard library.

The daemon is not the engine's shape: `closed`, `go` and `budget_left` are not stored anywhere. The values used below are
CONVENTIONS (closed=0, go=1, budget_left=1, the neutral "nothing blocks" state), never facts about the decision. Only
escalate and resolve of a decision of tier `cos` or `human` are mapped; a supersede (the kind of the superseding decision
is not derived) and a refusal (the engine's refusal kind is not derived) are recorded as unmapped. `review_decide` of the
plan review is not wired.
"""
import sys

_FLAG = "FLEET_FSM4_SHADOW"
_AUTH_FLAG = "FLEET_FSM4_AUTHORITATIVE"             # in this slice parsed and observable, NEVER changes a decision
_ESCALATE, _RESOLVE = 6, 5                          # the engine's command numbers (a test pins every number below to the engine)
_CONVENTION = (0, 1, 1)                             # closed, go, budget_left: conventions, not facts
_LEDGER_OF_TIER = {"cos": 4, "human": 2}            # one pending decision owned by the tier (its kind is a convention)
_KIND_OF_TIER = {"cos": 7, "human": 0}              # the engine kind of that convention ledger
_OWNER = {"cos": 0, "human": 1}
_runner = {}


def inputs_for_decision(decision, action, name=None):
    """The engine's six inputs (closed, go, budget_left, ledger, cmd, arg) for a decision write by `name` (None: a person),
    or None when they are not derived with certainty (a supersede, an unknown action or tier)."""
    try:
        cmd = {"escalate": _ESCALATE, "resolve": _RESOLVE}.get(action)
        ledger = _LEDGER_OF_TIER.get(decision.get("tier"))
        if cmd is None or ledger is None:
            return None
        person = name is None
        if cmd == _ESCALATE:
            arg = 2 if person else 1                # the engine's actor: human, executive
        else:
            arg = 1 if person else 0                # the engine's tier of the resolver: human, cos
        return _CONVENTION + (ledger, cmd, arg)
    except Exception:
        return None


def observed_for_legacy(action, result, decision):
    """The 12 output integers the legacy write amounts to, or None when not certain. `result` is True for a write that
    went through; a refusal or a failure is None (its engine kind is not derived)."""
    try:
        tier = decision.get("tier")
        if result is not True or tier not in _OWNER or action not in ("escalate", "resolve"):
            return None
        owner, status = (1, 0) if action == "escalate" else (_OWNER[tier], 1)
        head = (_KIND_OF_TIER[tier], owner, status)
        return (0, 255, 255) + _CONVENTION + (1,) + head + head[1:]
    except Exception:
        return None


def _note(where, err):
    """A broken shadow leaves one line on stderr and, when an audit function is known, an `fsm4_shadow_error` record
    (only reached with the flag on); it never raises."""
    try:
        sys.stderr.write("fsm4 shadow: %s failed: %s\n" % (where, type(err).__name__))
    except Exception:
        pass
    if where not in ("audit", "flag"):
        try:
            _runner["sink"]({"kind": "fsm4_shadow_error", "where": where, "error": type(err).__name__, "at": None})
        except Exception:
            pass


def _sink(record):
    """The runner's sink: the injected audit; its failure is noted on stderr and then re-raised for the runner to count."""
    try:
        _runner.get("seen", []).append(record)
        _runner["sink"](record)
    except Exception as err:
        _note("audit", err)
        raise


def _flag_on(environ, name):
    """True only when the mapping has `name` == '1'. Read afresh on every call (no latch, no cache); never raises. An
    object without `get` is simply off; a mapping whose `get` raises is off AND leaves one line on stderr."""
    try:
        get = getattr(environ, "get", None)
        if get is None:
            return False
        return get(name) == "1"
    except Exception as err:
        _note("flag", err)
        return False


def shadow_enabled(environ):
    return _flag_on(environ, _FLAG)


def authoritative_enabled(environ):
    """True only for the exact string '1' in FLEET_FSM4_AUTHORITATIVE; never raises; a non-mapping is False."""
    return _flag_on(environ, _AUTH_FLAG)


def _agreed(records):
    """From the records the runner handed to the sink for this one observation: none means the engine agreed (True), a
    divergence False, anything else (unmapped, error) None. The runner's own comparison is the only one."""
    if not records:
        return True
    return False if records[0].get("kind") == "fsm4_divergence" else None


def _flags_on(environ):
    """(authoritative, shadow) from ONE read of the mapping: a broken mapping leaves one stderr line, not two."""
    try:
        get = getattr(environ, "get", None)
        if get is None:
            return False, False
        return get(_AUTH_FLAG) == "1", get(_FLAG) == "1"
    except Exception as err:
        _note("flag", err)
        return False, False


def observe(label, inputs, observed, environ, audit):
    """Record one comparison. Returns None at once unless a flag is '1'; never raises; returns nothing to act on. With
    FLEET_FSM4_AUTHORITATIVE=1 the comparison is on too and one `fsm4.authoritative_ignored` record says the legacy path
    decided (it always does in this slice) and whether the engine agreed."""
    try:
        authoritative, shadow_on = _flags_on(environ)
        if not (authoritative or shadow_on):
            return None
        try:
            import os.path as _p
            for attempt in (1, 2):
                try:
                    shadow = __import__("fleetkit.fsm4.shadow", fromlist=["ShadowRunner"])
                    break
                except ImportError:
                    root = _p.dirname(_p.dirname(_p.dirname(_p.abspath(__file__))))
                    if attempt == 2 or root in sys.path:
                        raise
                    sys.path.insert(0, root)
        except Exception as err:
            _note("import", err)
            return None
        _runner["sink"] = audit
        if "run" not in _runner:
            _runner["run"] = shadow.ShadowRunner(True, _sink)
        _runner["seen"] = seen = []
        _runner["run"].run(shadow.Observation(str(label), inputs, observed))
        if authoritative:
            try:
                audit({"kind": "fsm4.authoritative_ignored", "label": str(label), "decided_by": "legacy",
                       "agreed": _agreed(seen), "at": None})
            except Exception as err:
                _note("audit", err)
    except Exception as err:
        _note("observe", err)
    return None


def observe_decision(action, decision, name, accepted, audit, environ=None):
    """Shadow one decision write (`action` by `name`, None for a person; `accepted` True when it went through). The
    environment is the process's unless a mapping is passed (the entry's `os` is not used: this part imports its own)."""
    try:
        if environ is None:
            import os
            environ = os.environ
        label = "decisions.%s" % action
        observe(label, inputs_for_decision(decision, action, name), observed_for_legacy(action, accepted, decision),
                environ, audit)
    except Exception as err:
        _note("decision", err)
    return None
