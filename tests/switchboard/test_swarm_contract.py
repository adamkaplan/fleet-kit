import json
import re
import sys
import unittest
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import swarm_contract  # noqa: E402
from mock_floor_acp import mock_floor_acp  # noqa: E402


def entry(kind, text="t", **extra):
    return dict({"id": "e-" + text, "kind": kind, "text": text}, **extra)


def http_json(url, body=None):
    data = None if body is None else json.dumps(body).encode()
    with urllib.request.urlopen(urllib.request.Request(url, data=data), timeout=5) as r:
        return json.loads(r.read())


class TestSwarmContract(unittest.TestCase):
    def test_parse_board_all_kinds_and_unknown(self):
        got = swarm_contract.parse_board({"entries": [entry(k) for k in ("obs", "ruled_out", "claim", "done")] + [entry("weird")]})
        self.assertEqual([e["kind"] for e in got], ["obs", "ruled_out", "claim", "done", "other"])
        self.assertEqual(got[-1]["raw_kind"], "weird")

    def test_parse_board_shapes_and_junk(self):
        self.assertEqual(len(swarm_contract.parse_board([entry("obs")])), 1)
        self.assertEqual(len(swarm_contract.parse_board({"entries": [entry("obs"), {"kind": "obs"}, "x", None]})), 1)
        self.assertEqual(swarm_contract.parse_board({"entries": []}), [])
        for junk in (None, 5, "x", {"entries": 3}, {}, {"error": "boom"}):
            with self.assertRaises(ValueError):
                swarm_contract.parse_board(junk)

    def test_kinds_match_the_document(self):
        doc = (REPO / "docs/swarm.md").read_text()
        line = re.search(r"`kind` is one of ([^.]*)\.", doc).group(1)
        self.assertEqual(tuple(re.findall(r"`(\w+)`", line)), swarm_contract._KINDS)

    def test_format_board_order_counts_and_clip(self):
        entries = swarm_contract.parse_board([entry("obs", "first"), entry("claim", "x" * 300, author="seat-2"), entry("done", "last")])
        lines = swarm_contract.format_board(entries)
        self.assertEqual(lines[0], "obs=1 ruled_out=0 claim=1 done=1")
        self.assertEqual(lines[1], "[done] last")
        self.assertTrue(lines[2].startswith("[claim] seat-2: xxx"))
        self.assertLessEqual(max(map(len, lines)), 100)
        self.assertEqual(len(swarm_contract.format_board(entries, limit=1)), 2)

    def test_parse_btw(self):
        got = swarm_contract.parse_btw({"known": True, "domain_confidence": 0.73, "answer": " hi ",
                            "citations": [{"source": "docs", "ref": "a.md"}, {"ref": "no-source"}]})
        self.assertEqual((got["known"], got["domain_confidence"], got["answer"]), (True, 0.73, "hi"))
        self.assertEqual([c["source"] for c in got["citations"]], ["docs"])
        for junk in (None, "x", []):
            with self.assertRaises(ValueError):
                swarm_contract.parse_btw(junk)
        for junk in ({}, {"domain_confidence": 7, "known": "yes"}):
            out = swarm_contract.parse_btw(junk)
            self.assertEqual((out["known"], out["domain_confidence"], out["citations"]), (False, None, []))

    def test_format_btw(self):
        lines = swarm_contract.format_btw(swarm_contract.parse_btw({"known": True, "domain_confidence": 0.73, "answer": "word " * 60,
                                            "citations": [{"source": "docs", "ref": "a.md", "quote": "q" * 200}]}))
        self.assertEqual(lines[:2], ["known: yes", "confidence: 73%"])
        self.assertLessEqual(max(map(len, lines)), 100)
        self.assertEqual(lines[lines.index("citations:") + 1][:14], "  1. docs a.md")
        plain = swarm_contract.format_btw(swarm_contract.parse_btw({}))
        self.assertEqual(plain, ["known: no", "confidence: —"])

    def test_build_launch_spec(self):
        spec = swarm_contract.build_launch_spec("widget-api", 2, roles=["lead"])
        self.assertEqual(spec, {"project": "widget-api", "seats": [{"id": "seat-1", "role": "lead"}, {"id": "seat-2"}]})
        for project, seats in (("bad name", 1), ("", 1), ("widget-api", 0), ("widget-api", 33), ("widget-api", "x")):
            with self.assertRaises(ValueError):
                swarm_contract.build_launch_spec(project, seats)

    def test_public_surface(self):
        public = {n for n in dir(swarm_contract) if not n.startswith("_") and callable(getattr(swarm_contract, n))}
        self.assertEqual(public, {"parse_board", "format_board", "parse_btw", "format_btw", "build_launch_spec"})

    def test_round_trip_against_mock(self):
        board = {"widget-api": [entry("obs", "a"), entry("claim", "b"), entry("done", "c")]}
        btw = {"known": True, "domain_confidence": 0.5, "answer": "yes", "citations": [{"source": "docs"}]}
        with mock_floor_acp(board, btw) as mock:
            got = swarm_contract.parse_board(http_json(mock.url + "/v1/board/widget-api/read?limit=2&kind=claim"))
            self.assertEqual([e["text"] for e in got], ["b"])
            self.assertEqual(len(swarm_contract.parse_board(http_json(mock.url + "/v1/board/widget-api/read"))), 3)
            asked = http_json(mock.url + "/v1/btw", {"project": "widget-api", "question": "why?"})
            self.assertEqual(swarm_contract.parse_btw(asked)["answer"], "yes")
            spec = swarm_contract.build_launch_spec("widget-api", 2)
            launched = http_json(mock.url + "/swarm", spec)
            self.assertEqual([s["id"] for s in launched["seats"]], ["seat-1", "seat-2"])
            self.assertIn("swarm_id", launched)
            seen = mock.requests
        self.assertEqual(seen[0][:2], ("GET", "/v1/board/widget-api/read?limit=2&kind=claim"))
        self.assertEqual(seen[2], ("POST", "/v1/btw", {"project": "widget-api", "question": "why?"}))
        self.assertEqual(seen[3], ("POST", "/swarm", spec))


if __name__ == "__main__":
    unittest.main()
