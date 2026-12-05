"""fleetkit.fsm4: the pinned governance conformance vectors (data only; the engine follows)."""
from __future__ import annotations

import hashlib
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

DATA = Path(__file__).resolve().parents[2] / "fleetkit" / "fsm4" / "testdata" / "fsm4-governance.json"
SHA256 = "3fb5c63569dcda07d03ec375b9f77166a13fb640839d33d45d4e8d0b2467f45b"
INPUTS = ["closed", "go", "budget_left", "ledger", "cmd", "arg"]
OUTPUTS = ["result", "result_kind", "result_decision", "closed", "go", "budget_left",
           "n_decisions", "head_kind", "head_owner", "head_status", "d0_owner", "d0_status"]


class TestFleetkitFsm4Data(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = DATA.read_text(encoding="utf-8")
        cls.doc = json.loads(cls.text)

    def test_header(self):
        self.assertEqual(self.doc["format"], "workflow-fsm-vectors-1")
        self.assertEqual(self.doc["name"], "fsm4-governance")
        self.assertEqual(self.doc["count"], len(self.doc["rows"]))
        self.assertEqual(len(self.doc["rows"]), 840)

    def test_columns(self):
        self.assertEqual(self.doc["columns"], INPUTS)
        self.assertEqual(self.doc["outputs"], OUTPUTS)

    def test_rows_are_18_ints(self):
        for i, row in enumerate(self.doc["rows"]):
            self.assertEqual(len(row), len(INPUTS) + len(OUTPUTS), i)
            for v in row:
                self.assertIs(type(v), int, i)

    def test_inputs_pairwise_distinct(self):
        prefixes = {tuple(r[:6]) for r in self.doc["rows"]}
        self.assertEqual(len(prefixes), len(self.doc["rows"]))

    def test_sha256_of_text_without_trailing_newline(self):
        self.assertTrue(self.text.endswith("\n"))
        digest = hashlib.sha256(self.text[:-1].encode("utf-8")).hexdigest()
        self.assertEqual(digest, SHA256)


if __name__ == "__main__":
    unittest.main()
