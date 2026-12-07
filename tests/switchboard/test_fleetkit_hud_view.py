"""fleetkit.hud.view and the public names of tools/fleet_hud_view.py against golden answers recorded from the deleted legacy bodies
(tests/switchboard/golden/fleet_hud_view.json; regenerate with tools/golden-hud-view only at the commit it names, where the bodies still exist),
no mutation, determinism, hygiene."""
from __future__ import annotations

import copy
import hashlib
import json
import importlib.util
import re
import sys
import unittest
from pathlib import Path

HVV_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(HVV_ROOT))

from fleetkit.hud import view as hvv_mine  # noqa: E402

hvv_spec = importlib.util.spec_from_file_location("hvv_fleet_hud_view", HVV_ROOT / "tools" / "fleet_hud_view.py")
hvv_tool = importlib.util.module_from_spec(hvv_spec)
hvv_spec.loader.exec_module(hvv_tool)

HVV_NOW = 1700000000
HVV_SIB = dict(velocity=hvv_tool._velocity.velocity, idle=hvv_tool._health.check_idle_caretakers)


def hvv_bv(mod, *a, **k):
    return (mod.build_view(*a, **k, **HVV_SIB) if mod is hvv_mine else mod.build_view(*a, **k))


def hvv_digest(obj):
    return hashlib.sha256(repr(obj).encode()).hexdigest()


def hvv_load_golden():
    return json.loads((HVV_ROOT / "tests" / "switchboard" / "golden" / "fleet_hud_view.json").read_text())


HVV_SCRUB_EXTRA = (ValueError("a=b http://x.example/y [z]"), "", 5, None, "word " * 60)
HVV_NUMS = (1, 1.5, True, None, "1", [], float("inf"))
HVV_SIDS = ("ct-widget-api-p3ok", "ct-widget-pool", "ct-", "-p1", "abc", 5, None)
HVV_ROWS_FOR_ID = ({"id": 1}, {"name": "n", "id": 2}, {"session_id": "s"}, {}, None, 5)


def hvv_merge_fixed():
    w = [{"session": "ses_example_1", "name": "n", "agent": "a", "state": "running"}, {"session_id": "ses_example_2"}]
    c = [{"session_id": "ses_example_1", "state": "landed", "name": None, "landed_sha": "abc"}, {"session_id": "ses_example_3"}]
    return w, c


def hvv_merge_pairs():
    rows = [r for r in hvv_rows() if isinstance(r, list)]
    return [(live, ctl) for i, live in enumerate(rows) for ctl in (rows[(i + 1) % len(rows)], live, [], None)]


def hvv_ct_inputs():
    return [[r for r in rows if isinstance(r, dict)] for rows in hvv_rows() if isinstance(rows, list)]


def hvv_rows():
    ct = {"session": "ct-widget-api-p3ok", "name": "widget-api", "repo": "acme-org/widget-service", "agent": "caretaker", "updated_at": HVV_NOW - 7200}
    ctl = {"session_id": "ct-widget-api-p3ok", "repo": "acme-org/widget-service", "state": "running", "round_num": 2, "updated_at": HVV_NOW - 100}
    out = [[], None, "x", [{}], [{}, 5, None], [ct], [ct, ctl], [ctl], [dict(ct, name=None)], [{"session_id": "ct-widget-pool"}]]
    for s in ("queued", "running", "landed", "failed", "validating", "revising", "needs_you", None, 4):
        out.append([ct, {"session_id": "ses_example_" + str(s), "repo": "acme-org/widget-service", "state": s, "updated_at": HVV_NOW - 50}])
        out.append([{"name": "w", "branch": "widget-api/fix", "state": s, "landed_sha": "abc" if s == "landed" else None, "updated_at": "2023-11-14T22:00:00Z"}])
    out.append([ct, dict(ct, session="ct-other-p1", name="other"), dict(ct, session="ct-third-p2", name="third")])
    out.append([{"name": "a", "repo": "r", "issue": 3}, {"name": "ct-a", "repo": "r", "issue": True, "state": "running", "updated_at": "junk"}])
    return out


def hvv_view_inputs():
    caretakers = (None, {}, {"acme-org/widget-service": "widget-api"}, {"r": "ct-a"}, [], "junk")
    health = (None, [], [("widget-api", "IDLE_CARETAKER: x")], [("a", "r")], "bad", [5], ((),))
    budget = (None, {"cap": 5}, 3, "x")
    sources = (hvv_mine.LIVE_ONLY, hvv_mine.BOTH, None, "other")
    errors = (None, "", "URLError: http://host.example/v1/x?token=abc123 failed",
              "HTTPError: 500 {\"body\": 1} /home/user/.config/x api_key=sk-xyz " + "long " * 40, "Timeout [1,2] <b>")
    nows = (HVV_NOW, HVV_NOW + 86400, "2023-11-14T22:13:20Z", None, "junk", True, float("nan"))
    out = []
    for i, rows in enumerate(hvv_rows()):
        out.append((rows, caretakers[i % 6], nows[i % 7], health[i % 7], budget[i % 4], sources[i % 4], errors[i % 5]))
        out.append((rows, caretakers[(i + 2) % 6], HVV_NOW, None, None, hvv_mine.LIVE_ONLY, None))
    return out


def hvv_swarms():
    seat = {"id": "s1", "role": "builder", "task": "t"}
    board = [{"kind": "obs", "text": "a  b\n" + "x" * 200, "author": "s1"}, {"kind": "done"}, 5, {"kind": None, "text": None}] * 4
    base = {"project": "widget-api", "seats": [seat, {"id": None}, 7, {"id": 2, "role": 3}], "board": board,
            "counts": {"obs": 2, "claim": True, "done": 1.5, "ruled_out": "x"}, "fetched_at": HVV_NOW - 30}
    cost = {"execution_cost": 1.5, "coordination_share": 0.2}
    return [(s, n, c) for s in (None, "x", [], {}, base, dict(base, fetched_at=None), dict(base, fetched_at="z"), dict(base, seats=None, board=None, counts=None),
                                 dict(base, board=5), dict(base, seats=[{"id": "q"}] * 3)) for n in (HVV_NOW, None, "junk") for c in (None, cost)]


def hvv_same(a, b, msg=None):
    assert repr(a) == repr(b), "%s: %r != %r" % (msg, a, b)


class TestFleetkitHudViewParity(unittest.TestCase):
    def setUp(self):
        self.golden = hvv_load_golden()

    def test_enough_inputs(self):
        self.assertGreaterEqual(len(hvv_view_inputs()), 40)
        self.assertGreaterEqual(len(hvv_swarms()), 40)
        self.assertEqual(len(self.golden["build_view"]), len(hvv_view_inputs()))
        self.assertEqual(len(self.golden["swarm_view"]), len(hvv_swarms()))

    def test_build_view_through_fleetkit_and_the_tool(self):
        for case, want in zip(hvv_view_inputs(), self.golden["build_view"]):
            self.assertEqual(hvv_digest(hvv_bv(hvv_mine, *case)), want, case)
            self.assertEqual(hvv_digest(hvv_bv(hvv_tool, *case)), want, case)

    def test_build_view_keywords(self):
        for (rows, ct, now, health, budget, source, error), want in zip(hvv_view_inputs(), self.golden["build_view"]):
            kw = dict(health=health, budget=budget, source=source, error=error)
            self.assertEqual(hvv_digest(hvv_mine.build_view(rows, ct, now, **kw, **HVV_SIB)), want)
            self.assertEqual(hvv_digest(hvv_tool.build_view(rows, ct, now, **kw)), want)

    def test_swarm_view(self):
        for (sw, now, cost), want, want_no in zip(hvv_swarms(), self.golden["swarm_view"], self.golden["swarm_view_no_cost"]):
            for mod in (hvv_mine, hvv_tool):
                self.assertEqual(hvv_digest(mod.swarm_view(sw, now, cost)), want, sw)
                self.assertEqual(hvv_digest(mod.swarm_view(sw, now)), want_no, sw)

    def test_swarm_view_note_matches_the_recorded_stderr(self):
        for (sw, now, cost), want in zip(hvv_swarms(), self.golden["swarm_notes"]):
            notes = []
            hvv_mine.swarm_view(sw, now, cost, note=notes.append)
            self.assertEqual("".join(n + "\n" for n in notes), want, sw)

    def test_build_view_names_a_failure_to_note_and_still_returns_the_empty_view(self):
        def boom(*a):
            if a[0]:
                raise ValueError("x")
            return {"need_you": None}
        notes = []
        out = hvv_mine.build_view([{"name": "w"}], None, HVV_NOW, velocity=boom, idle=HVV_SIB["idle"], note=notes.append)
        self.assertEqual(len(notes), 1)
        self.assertIn("ValueError", notes[0])
        self.assertEqual(out["tiles"], [])

    def test_merge_caretakers(self):
        for rows, want in zip(hvv_ct_inputs(), self.golden["merge_caretakers"]):
            self.assertEqual(hvv_digest(hvv_mine.merge_caretakers(copy.deepcopy(rows))), want, rows)
            self.assertEqual(hvv_digest(hvv_tool.merge_caretakers(copy.deepcopy(rows))), want, rows)

    def test_merge(self):
        for (live, ctl), want in zip(hvv_merge_pairs(), self.golden["merge"]):
            self.assertEqual(hvv_digest(hvv_mine.merge(live, ctl)), want, (live, ctl))
            self.assertEqual(hvv_digest(hvv_tool.merge(live, ctl)), want, (live, ctl))
        w, c = hvv_merge_fixed()
        self.assertEqual(hvv_digest(hvv_mine.merge(w, c)), self.golden["merge_fixed"])

    def test_scrub_and_small_helpers(self):
        errs = [e for *_, e in hvv_view_inputs()] + list(HVV_SCRUB_EXTRA)
        self.assertEqual([hvv_digest(hvv_mine._scrub(e)) for e in errs], self.golden["scrub"])
        self.assertEqual([hvv_digest(hvv_mine._num(x)) for x in HVV_NUMS], self.golden["num"])
        self.assertEqual([hvv_digest(hvv_mine._derived_name(s)) for s in HVV_SIDS], self.golden["derived_name"])
        self.assertEqual([hvv_digest(hvv_mine._id(r)) for r in HVV_ROWS_FOR_ID], self.golden["id"])
        self.assertEqual([hvv_mine.LIVE_ONLY, hvv_mine.BOTH, list(hvv_mine.KINDS)], self.golden["constants"])

    def test_the_tool_reads_the_fleetkit_copy_of_the_constants_and_helpers(self):
        self.assertEqual((hvv_tool.LIVE_ONLY, hvv_tool.BOTH), (hvv_mine.LIVE_ONLY, hvv_mine.BOTH))
        for e in hvv_view_inputs()[:12]:
            self.assertEqual(hvv_tool._scrub(e[-1]), hvv_mine._scrub(e[-1]))

    def test_change_detector_sees_drift(self):
        case = hvv_view_inputs()[7]
        drifted = copy.deepcopy(hvv_bv(hvv_mine, *case))
        drifted["sessions_source"] = "drift"
        self.assertNotEqual(hvv_digest(drifted), self.golden["build_view"][7])

    def test_no_mutation_and_determinism(self):
        for case in hvv_view_inputs():
            before = copy.deepcopy(case)
            first = hvv_bv(hvv_mine, *case)
            hvv_same(case, before)
            hvv_same(hvv_bv(hvv_mine, *case), first)
        for sw, now, cost in hvv_swarms():
            before = copy.deepcopy((sw, cost))
            hvv_mine.swarm_view(sw, now, cost)
            hvv_same((sw, cost), before)
        for live, ctl in hvv_merge_pairs():
            before = copy.deepcopy((live, ctl))
            hvv_mine.merge(live, ctl)
            hvv_same((live, ctl), before)


class TestFleetkitHudViewHygiene(unittest.TestCase):
    def test_imports_only_stdlib_and_tiles(self):
        text = (HVV_ROOT / "fleetkit" / "hud" / "view.py").read_text()
        mods = set(re.findall(r"^(?:import|from)\s+([\w.]+)", text, re.M))
        self.assertLessEqual(mods, {"__future__", "re", "fleetkit.hud"})
        self.assertIn("from fleetkit.hud import tiles", text)

    def test_no_io(self):
        text = (HVV_ROOT / "fleetkit" / "hud" / "view.py").read_text()
        for bad in ("open(", "os.", "environ", "logging", "subprocess", "time.time", "print(", "sys."):
            self.assertNotIn(bad, text, bad)


if __name__ == "__main__":
    unittest.main()
