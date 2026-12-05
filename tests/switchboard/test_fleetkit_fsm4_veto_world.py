"""S4b-2b: the daemon scenarios of the engine veto of `escalate` (FLEET_FSM4_AUTHORITATIVE=1). The pure truth table is in
test_fleetkit_fsm4_veto.py. The classes use the runner's BaselineWorld (found by its file name, as test_escalate_human_tier does).
Synthetic names only."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from support.core import Base
from support.loader import sb


def _host():
    for module in list(sys.modules.values()):
        if str(getattr(module, "__file__", "") or "").endswith("test-switchboard") and hasattr(module, "BaselineWorld"):
            return module
    return None


HOST = _host()


class _FvwNotExecutive(str):
    """A role that passes the legacy `role != chief-of-staff` check but is not the Chief of Staff for the engine's actor mapping."""

    def __ne__(self, other):
        return False

    def __eq__(self, other):
        return False

    __hash__ = str.__hash__


@unittest.skipIf(HOST is None, "needs the runner's BaselineWorld")
class FvwEscalateWorld(HOST.BaselineWorld if HOST is not None else Base):
    def setUp(self):
        super().setUp()
        self._fvw_env = os.environ.get("FLEET_FSM4_AUTHORITATIVE")
        self.addCleanup(self._fvw_restore)
        os.environ.pop("FLEET_FSM4_AUTHORITATIVE", None)
        self._fvw_repo = HOST.API
        for number, title in ((2, "Which database? one"), (3, "Which database? two")):
            self.gh.issue(self._fvw_repo, number, title, labels=["me:awaiting-cos"])

    def _fvw_restore(self):
        if self._fvw_env is None:
            os.environ.pop("FLEET_FSM4_AUTHORITATIVE", None)
        else:
            os.environ["FLEET_FSM4_AUTHORITATIVE"] = self._fvw_env

    def _fvw_run(self, who, flag, text, *argv):
        """One decision command by `who`, with the flag unset or `flag`; its result with the decision's id and title made neutral."""
        ident = self.id_of(text)
        if flag is None:
            os.environ.pop("FLEET_FSM4_AUTHORITATIVE", None)
        else:
            os.environ["FLEET_FSM4_AUTHORITATIVE"] = flag
        got = self.cmd(who, "decisions", argv[0], ident, *argv[1:])
        os.environ.pop("FLEET_FSM4_AUTHORITATIVE", None)
        return {k: (v.replace(ident, "<id>").replace(text, "<title>") if isinstance(v, str) else v) for k, v in got.items()}


class FvwEscalateIsIdenticalWithTheFlag(FvwEscalateWorld):
    def _fvw_same(self, who, *argv):
        first = self._fvw_run(who, None, "Which database? one", *argv)
        second = self._fvw_run(who, "1", "Which database? two", *argv)
        self.assertEqual(first, second)
        return first

    def test_the_chief_of_staff_escalates_identically(self):
        got = self._fvw_same("cos", "escalate", "--reason", "the owner decides")
        self.assertEqual(got["code"], 0, got)
        self.assertEqual(self.audit_events("decisions.refused"), [])
        (record,) = [e for e in self.audit_events("decisions.fsm4_authoritative")]
        self.assertIn("accepted", str(record))

    def test_a_person_at_a_shell_escalates_identically(self):
        got = self._fvw_same("you", "escalate", "--reason", "the owner decides")
        self.assertEqual(got["code"], 0, got)
        self.assertEqual(self.audit_events("decisions.refused"), [])

    def test_resolve_is_identical_for_both_callers(self):
        self._fvw_same("cos", "resolve", "--note", "done")
        self.assertEqual(self.audit_events("decisions.fsm4_authoritative"), [], "only escalate is checked")

    def test_the_flag_is_unset_by_default_and_no_record_is_written(self):
        self._fvw_run("cos", None, "Which database? one", "escalate")
        self.assertEqual(self.audit_events("decisions.fsm4_authoritative"), [])


class FvwEscalateVetoesAPlantedCaller(FvwEscalateWorld):
    def _fvw_planted(self):
        planted = mock.patch.object(sb, "decision_actor", lambda engine, args: ("helper", _FvwNotExecutive("coder")))
        planted.start()
        self.addCleanup(planted.stop)

    def test_a_non_executive_caller_the_legacy_check_let_through_is_vetoed_and_nothing_is_written(self):
        self._fvw_planted()
        got = self._fvw_run("cos", "1", "Which database? one", "escalate", "--reason", "x")
        self.assertEqual(got["code"], 2, got)
        self.assertIn("fsm4: escalate by a non-executive actor", got["err"])
        self.assertEqual(got["out"], "")
        self.assertEqual(self.gh.names(self._fvw_repo, 2), ["me:awaiting-cos"], "no label moved")
        self.assertEqual(self.gh.comments, [])
        (refused,) = self.audit_events("decisions.refused")
        self.assertIn("non-executive", str(refused))
        self.assertIn("vetoed", str(self.audit_events("decisions.fsm4_authoritative")))

    def test_the_same_caller_is_not_vetoed_with_the_flag_unset(self):
        self._fvw_planted()
        got = self._fvw_run("cos", None, "Which database? one", "escalate")
        self.assertEqual(got["code"], 0, got)
        self.assertEqual(self.audit_events("decisions.refused"), [])
