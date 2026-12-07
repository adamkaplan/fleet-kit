"""fleetkit.hud.inspector and the public names of tools/fleet_hud_inspector.py against golden answers.

The golden (tests/switchboard/golden/fleet_hud_inspector.json) was recorded from the legacy `_legacy_*` bodies at commit 6d07e3da by
`python3 tools/golden-hud-inspector` (it runs only at that commit: the bodies are deleted since). Each entry is a short sha256 of the
answer's repr, in the order of the input tables below."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from fleetkit.hud import inspector as hi_mine  # noqa: E402

HI_ROOT = Path(__file__).resolve().parents[2]


def hi_golden():
    return json.loads((HI_ROOT / "tests" / "switchboard" / "golden" / "fleet_hud_inspector.json").read_text())


def hi_dig(obj):
    return hashlib.sha256(repr(obj).encode()).hexdigest()[:20]


def hi_tool():
    spec = importlib.util.spec_from_file_location("hi_fleet_hud_inspector", HI_ROOT / "tools" / "fleet_hud_inspector.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


HI_GOLDEN = hi_golden()


HI_STATES = ("", "landed", "done", "failed", "stuck", "queued", "pending", "validating", "verifying", "reviewing",
             "revising", "repairing", "running", None, 5, " Landed ")
HI_ROUNDS = (None, 0, 1, 2, 5, True, "2")
HI_TEXTS = (None, "", 5, "plain\n", "land: check FAILED: lint x\n", "Land-Council: approved\n",
            "Unresolved council finding (reason=bad thing) here\n", "Terminal landing stop: no\n",
            "\x1b[31mred\x1b[0m\r\nline\x07\x00\n", "a\n" * 3000, "x" * 5000,
            "Land-Council: ok\nland: check FAILED: t\nTerminal landing stop: z " + "q" * 300)
HI_WAKES = (None, [], ["a", "b"], ("l1", 5), "w\n" * 40, 7, "\x1b[1mbold\x1b[0m")


def hi_rows():
    out = [None, [], "x", {}, {"name": "widget-api"}]
    for s in HI_STATES:
        for r in HI_ROUNDS:
            out.append({"session_id": "ses_example_1", "repo": "acme-org/widget-service", "ref": "b", "state": s,
                        "round_num": r, "candidate_sha": "c" * 40})
            out.append({"name": "widget-api", "state": s, "rounds": r, "branch": "br", "landed_sha": " abcdef0123456789 "})
    return out


class TestFleetkitHudInspectorParity(unittest.TestCase):
    def test_enough_inputs(self):
        self.assertGreater(len(hi_rows()) * len(HI_TEXTS), 100)
        self.assertEqual(len(HI_GOLDEN["inspector"]), len(hi_rows()) * len(HI_TEXTS))

    def test_constants(self):
        self.assertEqual(list(hi_mine.STAGE_NAMES), HI_GOLDEN["stage_names"])
        self.assertEqual(list(hi_tool().STAGE_NAMES), HI_GOLDEN["stage_names"])

    def test_inspector(self):
        tool = hi_tool()
        got = [(hi_dig(hi_mine.inspector(row, t, HI_WAKES[i % len(HI_WAKES)])), hi_dig(tool.inspector(row, t, HI_WAKES[i % len(HI_WAKES)])))
               for row in hi_rows() for i, t in enumerate(HI_TEXTS)]
        self.assertEqual([g[0] for g in got], HI_GOLDEN["inspector"])
        self.assertEqual([g[1] for g in got], HI_GOLDEN["inspector"])

    def test_parts(self):
        tool = hi_tool()
        self.assertEqual([hi_dig(f(t, lim)) for t in HI_TEXTS for lim in (1, 10, 2048, 0, None, True) for f in (hi_mine.adapt_findings,)],
                         HI_GOLDEN["adapt_findings"])
        self.assertEqual([hi_dig(tool.adapt_findings(t, lim)) for t in HI_TEXTS for lim in (1, 10, 2048, 0, None, True)],
                         HI_GOLDEN["adapt_findings"])
        for f in (hi_mine.exit_reason, tool.exit_reason):
            self.assertEqual([hi_dig(f(row if isinstance(row, dict) else {}, t)) for t in HI_TEXTS for row in hi_rows()],
                             HI_GOLDEN["exit_reason"])

    def test_deterministic(self):
        r = {"session_id": "ses_example_1", "state": "reviewing", "round_num": 2}
        self.assertEqual(hi_mine.inspector(r, "Land-Council: ok"), hi_mine.inspector(r, "Land-Council: ok"))


class TestFleetkitHudInspectorHygiene(unittest.TestCase):
    def test_stdlib_and_pure(self):
        text = (HI_ROOT / "fleetkit" / "hud" / "inspector.py").read_text()
        mods = set(re.findall(r"^(?:import|from)\s+([\w.]+)", text, re.M))
        self.assertLessEqual(mods, {"__future__", "re", "fleetkit.hud"})
        for banned in ("open(", "os.", "environ", "logging", "subprocess", "importlib"):
            self.assertNotIn(banned, text, banned)


if __name__ == "__main__":
    unittest.main()
