"""fleetkit.hud.view: parity with the real tools/fleet_hud_view.py (imported by path), no mutation, determinism, hygiene."""
from __future__ import annotations

import copy
import importlib.util
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from fleetkit.hud import view as mine  # noqa: E402

_spec = importlib.util.spec_from_file_location("real_fleet_hud_view", ROOT / "tools" / "fleet_hud_view.py")
real = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(real)

NOW = 1700000000
SIB = dict(velocity=real._velocity.velocity, idle=real._health.check_idle_caretakers)


def _bv(mod, *a, **k):
    return (mod.build_view(*a, **k, **SIB) if mod is mine else mod.build_view(*a, **k))


def _rows():
    ct = {"session": "ct-widget-api-p3ok", "name": "widget-api", "repo": "acme-org/widget-service", "agent": "caretaker", "updated_at": NOW - 7200}
    ctl = {"session_id": "ct-widget-api-p3ok", "repo": "acme-org/widget-service", "state": "running", "round_num": 2, "updated_at": NOW - 100}
    out = [[], None, "x", [{}], [{}, 5, None], [ct], [ct, ctl], [ctl], [dict(ct, name=None)], [{"session_id": "ct-widget-pool"}]]
    for s in ("queued", "running", "landed", "failed", "validating", "revising", "needs_you", None, 4):
        out.append([ct, {"session_id": "ses_example_" + str(s), "repo": "acme-org/widget-service", "state": s, "updated_at": NOW - 50}])
        out.append([{"name": "w", "branch": "widget-api/fix", "state": s, "landed_sha": "abc" if s == "landed" else None, "updated_at": "2023-11-14T22:00:00Z"}])
    out.append([ct, dict(ct, session="ct-other-p1", name="other"), dict(ct, session="ct-third-p2", name="third")])
    out.append([{"name": "a", "repo": "r", "issue": 3}, {"name": "ct-a", "repo": "r", "issue": True, "state": "running", "updated_at": "junk"}])
    return out


def _view_inputs():
    caretakers = (None, {}, {"acme-org/widget-service": "widget-api"}, {"r": "ct-a"}, [], "junk")
    health = (None, [], [("widget-api", "IDLE_CARETAKER: x")], [("a", "r")], "bad", [5], ((),))
    budget = (None, {"cap": 5}, 3, "x")
    sources = (mine.LIVE_ONLY, mine.BOTH, None, "other")
    errors = (None, "", "URLError: http://host.example/v1/x?token=abc123 failed",
              "HTTPError: 500 {\"body\": 1} /home/user/.config/x api_key=sk-xyz " + "long " * 40, "Timeout [1,2] <b>")
    nows = (NOW, NOW + 86400, "2023-11-14T22:13:20Z", None, "junk", True, float("nan"))
    out = []
    for i, rows in enumerate(_rows()):
        out.append((rows, caretakers[i % 6], nows[i % 7], health[i % 7], budget[i % 4], sources[i % 4], errors[i % 5]))
        out.append((rows, caretakers[(i + 2) % 6], NOW, None, None, mine.LIVE_ONLY, None))
    return out


def _swarms():
    seat = {"id": "s1", "role": "builder", "task": "t"}
    board = [{"kind": "obs", "text": "a  b\n" + "x" * 200, "author": "s1"}, {"kind": "done"}, 5, {"kind": None, "text": None}] * 4
    base = {"project": "widget-api", "seats": [seat, {"id": None}, 7, {"id": 2, "role": 3}], "board": board,
            "counts": {"obs": 2, "claim": True, "done": 1.5, "ruled_out": "x"}, "fetched_at": NOW - 30}
    cost = {"execution_cost": 1.5, "coordination_share": 0.2}
    return [(s, n, c) for s in (None, "x", [], {}, base, dict(base, fetched_at=None), dict(base, fetched_at="z"), dict(base, seats=None, board=None, counts=None),
                                 dict(base, board=5), dict(base, seats=[{"id": "q"}] * 3)) for n in (NOW, None, "junk") for c in (None, cost)]


def _same(a, b, msg=None):
    assert repr(a) == repr(b), "%s: %r != %r" % (msg, a, b)


class TestFleetkitHudViewParity(unittest.TestCase):
    def test_enough_inputs(self):
        self.assertGreaterEqual(len(_view_inputs()), 40)
        self.assertGreaterEqual(len(_swarms()), 40)

    def test_build_view(self):
        for case in _view_inputs():
            _same(_bv(mine, *case), _bv(real, *case), case)

    def test_build_view_keywords(self):
        for rows, ct, now, health, budget, source, error in _view_inputs():
            kw = dict(health=health, budget=budget, source=source, error=error)
            _same(mine.build_view(rows, ct, now, **kw, **SIB), real.build_view(rows, ct, now, **kw))

    def test_swarm_view(self):
        for sw, now, cost in _swarms():
            _same(mine.swarm_view(sw, now, cost), real.swarm_view(sw, now, cost), sw)
            _same(mine.swarm_view(sw, now), real.swarm_view(sw, now))

    def test_swarm_view_note_matches_real_stderr(self):
        import contextlib
        import io
        for sw, now, cost in _swarms():
            buf, notes = io.StringIO(), []
            with contextlib.redirect_stderr(buf):
                real.swarm_view(sw, now, cost)
            mine.swarm_view(sw, now, cost, note=notes.append)
            _same(buf.getvalue(), "".join(n + "\n" for n in notes), sw)

    def test_build_view_names_a_failure_to_note_and_still_returns_the_empty_view(self):
        def boom(*a):
            if a[0]:
                raise ValueError("x")
            return {"need_you": None}
        notes = []
        out = mine.build_view([{"name": "w"}], None, NOW, velocity=boom, idle=SIB["idle"], note=notes.append)
        self.assertEqual(len(notes), 1)
        self.assertIn("ValueError", notes[0])
        self.assertEqual(out["tiles"], [])

    def test_merge_caretakers(self):
        for rows in _rows():
            if isinstance(rows, list):
                cts = [r for r in rows if isinstance(r, dict)]
                _same(mine.merge_caretakers(copy.deepcopy(cts)), real.merge_caretakers(copy.deepcopy(cts)), rows)

    def test_merge(self):
        rows = [r for r in _rows() if isinstance(r, list)]
        for i, live in enumerate(rows):
            for ctl in (rows[(i + 1) % len(rows)], live, [], None):
                _same(mine.merge(live, ctl), real.merge(live, ctl), (live, ctl))
        w = [{"session": "ses_example_1", "name": "n", "agent": "a", "state": "running"}, {"session_id": "ses_example_2"}]
        c = [{"session_id": "ses_example_1", "state": "landed", "name": None, "landed_sha": "abc"}, {"session_id": "ses_example_3"}]
        _same(mine.merge(w, c), real.merge(w, c))

    def test_scrub_and_small_helpers(self):
        for _, _, _, _, _, _, err in _view_inputs():
            _same(mine._scrub(err), real._scrub(err), err)
        for e in (ValueError("a=b http://x.example/y [z]"), "", 5, None, "word " * 60):
            _same(mine._scrub(e), real._scrub(e))
        for x in (1, 1.5, True, None, "1", [], float("inf")):
            _same(mine._num(x), real._num(x))
        for sid in ("ct-widget-api-p3ok", "ct-widget-pool", "ct-", "-p1", "abc", 5, None):
            _same(mine._derived_name(sid), real._derived_name(sid))
        for r in ({"id": 1}, {"name": "n", "id": 2}, {"session_id": "s"}, {}, None, 5):
            _same(mine._id(r), real._id(r))
        for name in ("LIVE_ONLY", "BOTH", "KINDS"):
            _same(getattr(mine, name), getattr(real, name))

    def test_change_detector_sees_drift(self):
        case = _view_inputs()[7]
        expected = _bv(real, *case)
        drifted = copy.deepcopy(expected)
        drifted["sessions_source"] = "drift"
        with self.assertRaises(AssertionError):
            _same(_bv(mine, *case), drifted)

    def test_no_mutation_and_determinism(self):
        for case in _view_inputs():
            for mod in (mine, real):
                before = copy.deepcopy(case)
                first = _bv(mod, *case)
                _same(case, before)
                _same(_bv(mod, *case), first)
        for sw, now, cost in _swarms():
            before = copy.deepcopy((sw, cost))
            for mod in (mine, real):
                mod.swarm_view(sw, now, cost)
            _same((sw, cost), before)
        rows = [r for r in _rows() if isinstance(r, list)]
        for live in rows:
            before = copy.deepcopy(live)
            mine.merge(live, rows[0])
            real.merge(live, rows[0])
            mine.merge_caretakers([r for r in live if isinstance(r, dict)])
            real.merge_caretakers([r for r in live if isinstance(r, dict)])
            _same(live, before)


class TestFleetkitHudViewHygiene(unittest.TestCase):
    def test_imports_only_stdlib_and_tiles(self):
        text = (ROOT / "fleetkit" / "hud" / "view.py").read_text()
        mods = set(re.findall(r"^(?:import|from)\s+([\w.]+)", text, re.M))
        self.assertLessEqual(mods, {"__future__", "re", "fleetkit.hud"})
        self.assertIn("from fleetkit.hud import tiles", text)

    def test_no_io(self):
        text = (ROOT / "fleetkit" / "hud" / "view.py").read_text()
        for bad in ("open(", "os.", "environ", "logging", "subprocess", "time.time", "print(", "sys."):
            self.assertNotIn(bad, text, bad)


if __name__ == "__main__":
    unittest.main()
