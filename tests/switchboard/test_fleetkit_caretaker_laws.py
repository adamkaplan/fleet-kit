import json
import sys
import unittest
from pathlib import Path

fcl_ROOT = Path(__file__).resolve().parents[2]
if str(fcl_ROOT) not in sys.path:
    sys.path.insert(0, str(fcl_ROOT))
from fleetkit.swarm import caretaker_laws as fcl_L  # noqa: E402

fcl_BODY = "## Mission\nKeep widgets healthy.\n\n## OKRs\n1. Error rate below 1% [x]\n2. Docs current [ ]\n"
fcl_DONE = "## Mission\nShip.\n\n## OKRs\n- A [x]\n- B [X]\n"
fcl_BAD = (None, [], 5, "x", 1.5, {"a": 1})


def fcl_req(**kw):
    r = {"epic_id": "epic-1", "scope": "epic", "repos": ["acme-org/widget-service", "acme-org/widget-api"], "charter": fcl_BODY}
    r.update(kw)
    return r


class fcl_TestFleetkitCaretakerLaws(unittest.TestCase):
    def test_charter_cases(self):
        cases = json.loads((fcl_ROOT / "tests/switchboard/fixtures/charter_cases.json").read_text())
        for c in cases:
            got = fcl_L.parse_okr_block(c["body"])
            if "## OKRs" in c["body"]:
                self.assertEqual([k["text"] for k in got["krs"]], c["expected"]["success"], c["name"])
                self.assertEqual(got["objective"], c["expected"]["purpose"])
            else:
                self.assertIsNone(got, c["name"])

    def test_parse_states(self):
        p = fcl_L.parse_okr_block(fcl_BODY)
        self.assertEqual([k["done"] for k in p["krs"]], [True, False])
        self.assertEqual(p["krs"][0]["id"], "1")
        self.assertEqual(p["krs"][0]["text"], "Error rate below 1%")

    def test_parse_bullets_and_objective_line(self):
        p = fcl_L.parse_okr_block("Objective: grow\n## OKRs\n- one\n- two [x]\n")
        self.assertEqual(p["objective"], "grow")
        self.assertEqual(p["krs"][0]["id"], "KR1")

    def test_parse_none(self):
        for b in fcl_BAD + ("", "## OKRs\n", "## Mission\nx\n", "## OKRs\n- a\n"):
            self.assertIsNone(fcl_L.parse_okr_block(b))

    def test_epic_ok_multi_repo(self):
        self.assertEqual(fcl_L.law_caretaker_is_per_epic(fcl_req(), {"caretakers": []}), [])

    def test_epic_missing(self):
        r = fcl_req()
        del r["epic_id"]
        self.assertEqual(len(fcl_L.law_caretaker_is_per_epic(r, [])), 1)

    def test_epic_equals_repo(self):
        v = fcl_L.law_caretaker_is_per_epic(fcl_req(epic_id="widget-api", repos=["widget-api"]), [])
        self.assertTrue(v)

    def test_epic_slash_repo_name(self):
        self.assertTrue(fcl_L.law_caretaker_is_per_epic(fcl_req(epic_id="acme-org/widget-api"), []))

    def test_scope_repo(self):
        self.assertTrue(fcl_L.law_caretaker_is_per_epic(fcl_req(scope="repo"), []))

    def test_second_live(self):
        reg = {"caretakers": [{"epic_id": "epic-1", "status": "live"}]}
        self.assertEqual(fcl_L.law_caretaker_is_per_epic(fcl_req(), reg)[0]["law"], fcl_L.LAW_PER_EPIC)

    def test_retired_does_not_block(self):
        reg = [{"epic_id": "epic-1", "status": "retired"}, {"epic_id": "epic-2", "status": "live"}]
        self.assertEqual(fcl_L.law_caretaker_is_per_epic(fcl_req(), reg), [])

    def test_epic_malformed(self):
        for b in fcl_BAD:
            v = fcl_L.law_caretaker_is_per_epic(b, b)
            if isinstance(b, dict):
                self.assertTrue(v)
            else:
                self.assertEqual(v, [{"law": fcl_L.LAW_PER_EPIC, "reason": "malformed request"}])
        self.assertEqual(fcl_L.law_caretaker_is_per_epic(fcl_req(), "junk"), [])
        self.assertEqual(fcl_L.law_caretaker_is_per_epic(fcl_req(), [None, 3]), [])

    def test_null_status_is_live(self):
        reg = [{"epic_id": "epic-1", "status": None}]
        self.assertTrue(fcl_L.law_caretaker_is_per_epic(fcl_req(), reg))
        okr = fcl_L.parse_okr_block(fcl_DONE)
        self.assertTrue(fcl_L.law_auto_retire_when_done({"status": None}, okr))

    def test_chartered_ok(self):
        self.assertEqual(fcl_L.law_no_unchartered_caretaker(fcl_req()), [])

    def test_unchartered(self):
        self.assertEqual(len(fcl_L.law_no_unchartered_caretaker(fcl_req(charter="no okrs"))), 1)
        self.assertEqual(len(fcl_L.law_no_unchartered_caretaker(fcl_req(charter=None))), 1)

    def test_chartered_no_objective(self):
        self.assertTrue(fcl_L.law_no_unchartered_caretaker(fcl_req(charter="## OKRs\n- a\n")))

    def test_chartered_malformed(self):
        for b in fcl_BAD:
            if not isinstance(b, dict):
                self.assertEqual(fcl_L.law_no_unchartered_caretaker(b)[0]["reason"], "malformed request")

    def test_retire_all_done(self):
        okr = fcl_L.parse_okr_block(fcl_DONE)
        self.assertTrue(fcl_L.should_retire(okr))
        v = fcl_L.law_auto_retire_when_done({"epic_id": "e", "status": "live"}, okr)
        self.assertEqual(v[0]["law"], fcl_L.LAW_AUTO_RETIRE)

    def test_retire_ok_when_retired(self):
        okr = fcl_L.parse_okr_block(fcl_DONE)
        self.assertEqual(fcl_L.law_auto_retire_when_done({"status": "retired"}, okr), [])

    def test_partial_not_retired(self):
        okr = fcl_L.parse_okr_block(fcl_BODY)
        self.assertFalse(fcl_L.should_retire(okr))
        self.assertEqual(fcl_L.law_auto_retire_when_done({"status": "live"}, okr), [])

    def test_empty_never_retires(self):
        self.assertFalse(fcl_L.should_retire({"objective": "o", "krs": []}))
        self.assertEqual(fcl_L.law_auto_retire_when_done({"status": "live"}, {"krs": []}), [])

    def test_retire_malformed(self):
        for b in fcl_BAD:
            self.assertFalse(fcl_L.should_retire(b))
            self.assertIsInstance(fcl_L.law_auto_retire_when_done(b, b), list)
        self.assertEqual(fcl_L.law_auto_retire_when_done(None, None)[0]["reason"], "malformed caretaker")

    def test_check_all_order(self):
        reg = [{"epic_id": "epic-1", "status": "live"}]
        st = {"caretaker": {"status": "live"}, "okr": fcl_L.parse_okr_block(fcl_DONE)}
        v = fcl_L.check_all(fcl_req(charter="x"), reg, st)
        self.assertEqual([x["law"] for x in v], [fcl_L.LAW_PER_EPIC, fcl_L.LAW_CHARTERED, fcl_L.LAW_AUTO_RETIRE])

    def test_check_all_ok(self):
        self.assertEqual(fcl_L.check_all(fcl_req(), [], None), [])

    def test_determinism(self):
        a = fcl_L.check_all(fcl_req(scope="repo"), [], {"caretaker": {}, "okr": None})
        self.assertEqual(a, fcl_L.check_all(fcl_req(scope="repo"), [], {"caretaker": {}, "okr": None}))

    def test_no_raise_any(self):
        for a in fcl_BAD:
            for b in fcl_BAD:
                self.assertIsInstance(fcl_L.check_all(a, b, a), list)
                self.assertIsInstance(fcl_L.check_all(a, b, {"caretaker": b, "okr": a}), list)

    def test_violation_shape(self):
        for v in fcl_L.check_all(None, None, {}):
            self.assertEqual(set(v), {"law", "reason"})


if __name__ == "__main__":
    unittest.main()
