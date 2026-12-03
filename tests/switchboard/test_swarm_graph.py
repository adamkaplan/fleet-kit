"""swarm_graph: the JSON graph, the ASCII picture, an empty swarm, a /btw edge, loud rejects and the `status --swarm` wiring."""
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location("swarm_graph", REPO / "bin" / "swarm_graph.py")
sg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sg)

DESC = {"seats": [{"id": "s1", "name": "widget-api", "nano_aiu": 120, "cost": 0.5}, {"id": "s2", "name": "widget-ui", "nano_aiu": 30}],
        "tasks": [{"id": "t1", "seat": "s1", "title": "add retry", "nano_aiu": 80, "cost": 0.25}, {"id": "t2", "seat": "gone", "title": "orphan"}],
        "btw": [{"from": "s1", "to": "s2", "note": "see acme/api#2"}, {"from": "s1", "to": "nobody"}]}


OLD_RENDER = "\n".join(["[s1] widget-api  aiu=120 cost=0.5", "  +- (t1) add retry  aiu=80 cost=0.25", "  `-/btw-> [s2] see acme/api#2", "[s2] widget-ui  aiu=30 cost=0",
                        "dropped: task t2: unknown seat gone", "dropped: btw s1 -> nobody: unknown seat", "seats=2 tasks=1 btw=1 aiu=230 cost=0.75"])


def _d(**kw):
    d = {"seats": [{"id": "s1"}, {"id": "s2"}], "tasks": [{"id": "t1", "seat": "s1"}]}
    d.update(kw)
    return d


class TestSwarmGraph(unittest.TestCase):
    def test_json_graph(self):
        g = sg.build_graph(DESC)
        json.dumps(g)
        self.assertEqual({n["id"] for n in g["nodes"]}, {"s1", "s2", "t1"})
        self.assertIn({"from": "s1", "to": "t1", "kind": "assigned", "note": ""}, g["edges"])
        self.assertEqual(g["totals"], {"seats": 2, "tasks": 1, "btw": 1, "nano_aiu": 230, "cost": 0.75, "execution_cost": None, "coordination_cost": None,
                                       "cached_tokens": None, "prompt_tokens": None, "coordination_share": None, "cache_hit_ratio": None})

    def test_btw_edge_only_between_known_seats_and_drops_are_listed(self):
        g = sg.build_graph(DESC)
        self.assertEqual([e for e in g["edges"] if e["kind"] == "btw"], [{"from": "s1", "to": "s2", "kind": "btw", "note": "see acme/api#2"}])
        self.assertEqual(len(g["dropped"]), 2)
        self.assertTrue(any("t2" in d for d in g["dropped"]))

    def test_ascii_shows_what_the_totals_count_and_the_drops(self):
        text = sg.render_ascii(sg.build_graph(DESC))
        self.assertIn("[s1] widget-api", text)
        self.assertIn("(t1) add retry", text)
        self.assertIn("/btw-> [s2] see acme/api#2", text)
        self.assertIn("dropped: task t2", text)
        self.assertIn("tasks=1", text.splitlines()[-1])

    def test_empty_swarm(self):
        for desc in ({}, {"seats": []}):
            g = sg.build_graph(desc)
            self.assertEqual((g["nodes"], g["edges"]), ([], []))
            self.assertEqual(sg.render_ascii(g), "swarm: no seats")

    def test_a_task_naming_a_task_is_dropped_and_a_swarm_without_seats_still_lists_drops(self):
        g = sg.build_graph({"seats": [{"id": "s1"}], "tasks": [{"id": "t1", "seat": "s1"}, {"id": "t3", "seat": "t1"}]})
        self.assertEqual({n["id"] for n in g["nodes"]}, {"s1", "t1"})
        self.assertEqual(g["totals"]["tasks"], 1)
        self.assertTrue(any("t3" in d for d in g["dropped"]))
        text = sg.render_ascii(sg.build_graph({"tasks": [{"id": "t9", "seat": "nobody"}]}))
        self.assertTrue(text.startswith("swarm: no seats"))
        self.assertIn("dropped: task t9", text)

    def test_malformed_descriptions_are_refused(self):
        for desc in ("junk", None, [], {"seats": [{"id": "a", "nano_aiu": "x"}]}, {"seats": [{"id": "a", "cost": True}]},
                     {"seats": [{"id": "a"}, {"id": "a"}]}, {"seats": [{"id": "a"}], "tasks": [{"id": "a", "seat": "a"}]}, {"seats": [{"name": "no id"}]}):
            with self.assertRaises(ValueError):
                sg.build_graph(desc)

    def test_per_node_sums(self):
        d = _d()
        d["seats"][0].update(execution_cost=1, cached_tokens=10)
        d["tasks"][0].update(execution_cost=2, coordination_cost=1, cached_tokens=20, prompt_tokens=60)
        t = sg.build_graph(d)["totals"]
        self.assertEqual((t["execution_cost"], t["coordination_cost"], t["cached_tokens"], t["prompt_tokens"]), (3, 1, 30, 60))
        self.assertEqual((t["coordination_share"], t["cache_hit_ratio"]), (0.25, 0.5))

    def test_aggregate_used_and_per_node_wins(self):
        agg = dict(execution_cost=3, coordination_cost=1, cached_tokens=1, prompt_tokens=3)
        t = sg.build_graph(_d(**agg))["totals"]
        self.assertEqual((t["execution_cost"], t["cache_hit_ratio"]), (3, 0.3333))
        d = _d(**agg)
        d["tasks"][0].update(execution_cost=5)
        t = sg.build_graph(d)["totals"]
        self.assertEqual((t["execution_cost"], t["coordination_cost"]), (5, 1))

    def test_float_sums_are_rounded(self):
        d = _d()
        d["seats"][0]["execution_cost"] = 0.1
        d["tasks"][0]["execution_cost"] = 0.2
        self.assertEqual(sg.build_graph(d)["totals"]["execution_cost"], 0.3)

    def test_unknowns_and_zero_denominators(self):
        t = sg.build_graph(_d())["totals"]
        self.assertTrue(all(t[k] is None for k in ("execution_cost", "coordination_share", "cache_hit_ratio", "prompt_tokens")))
        t = sg.build_graph(_d(execution_cost=0, coordination_cost=0, cached_tokens=0, prompt_tokens=0))["totals"]
        self.assertIsNone(t["coordination_share"])
        self.assertIsNone(t["cache_hit_ratio"])
        self.assertIsNone(sg.build_graph(_d(execution_cost=1))["totals"]["coordination_share"])

    def test_render(self):
        out = sg.render_ascii(sg.build_graph(_d(execution_cost=3, coordination_cost=1, cached_tokens=5)))
        self.assertIn("cost split: execution=3 coordination=1 (coordination 25%)", out)
        self.assertTrue(out.endswith("prompt cache: 5/\u2014 tokens (hit \u2014)"))
        out = sg.render_ascii(sg.build_graph(_d(cached_tokens=1, prompt_tokens=4)))
        self.assertNotIn("cost split", out)
        self.assertIn("prompt cache: 1/4 tokens (hit 25%)", out)
        self.assertNotIn("cost split", sg.render_ascii(sg.build_graph(_d())))

    def test_unchanged_without_new_fields(self):
        self.assertEqual(sg.render_ascii(sg.build_graph(DESC)), OLD_RENDER)

    def test_junk_raises_like_existing_fields(self):
        for bad in ("x", True):
            with self.assertRaises(ValueError):
                sg.build_graph(_d(execution_cost=bad))
        d = _d(execution_cost="x")
        d["tasks"][0]["execution_cost"] = 1
        with self.assertRaises(ValueError):
            sg.build_graph(d)
        d = _d()
        d["tasks"][0]["prompt_tokens"] = "x"
        with self.assertRaises(ValueError):
            sg.build_graph(d)


class TestSwarmCli(unittest.TestCase):
    def run_cli(self, text, *extra):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "swarm.json"
            path.write_text(text)
            return subprocess.run([sys.executable, str(REPO / "bin" / "fleet-switchboard"), "status", "--swarm", str(path)] + list(extra),
                                  capture_output=True, text=True, timeout=120, env={"PATH": "/usr/bin:/bin", "HOME": d})

    def test_ascii_and_json(self):
        out = self.run_cli(json.dumps(DESC))
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("[s1] widget-api", out.stdout)
        out = self.run_cli(json.dumps(DESC), "--json")
        self.assertEqual(json.loads(out.stdout)["totals"]["seats"], 2)

    def test_a_malformed_file_or_description_exits_1_with_one_line(self):
        for text in ("{not json", "[]", '{"seats": [{"id": "a", "cost": "x"}]}'):
            out = self.run_cli(text)
            self.assertEqual(out.returncode, 1)
            self.assertIn("status --swarm", out.stderr)
            self.assertEqual(out.stdout, "")
