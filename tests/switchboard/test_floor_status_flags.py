"""`floor status --limit N`, `--all` and `--active`: the parser and the pass-through to the status function."""
import argparse
import contextlib
import importlib.machinery
import importlib.util
import io
import unittest
from pathlib import Path

fsf_REPO = Path(__file__).resolve().parents[2]


class fsf_TestFloorStatusFlags(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        loader = importlib.machinery.SourceFileLoader("fsf_sb", str(fsf_REPO / "bin" / "fleet-switchboard"))
        spec = importlib.util.spec_from_loader("fsf_sb", loader)
        cls.sb = importlib.util.module_from_spec(spec)
        loader.exec_module(cls.sb)

    def parser(self):
        parser = argparse.ArgumentParser()
        self.sb.add_floor_parsers(parser.add_subparsers(dest="action"))
        return parser

    def rejects(self, words):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            self.parser().parse_args(words)

    def dispatch(self, words):
        calls = []

        class Fake:
            @staticmethod
            def status(get, repo, out, **kw):
                calls.append((repo, kw))
                return 0
        original = self.sb.load_module
        self.sb.load_module = lambda name: Fake
        try:
            self.assertEqual(self.sb.cmd_floor(self.parser().parse_args(words), None, None, get=lambda p: {}), 0)
        finally:
            self.sb.load_module = original
        return calls[0]

    def test_parser_accepts(self):
        self.assertEqual(self.parser().parse_args(["floor", "status", "--limit", "5"]).limit, 5)
        self.assertTrue(self.parser().parse_args(["floor", "status", "--all"]).all)
        self.assertTrue(self.parser().parse_args(["floor", "status", "--active"]).active)

    def test_parser_rejects(self):
        self.rejects(["floor", "status", "--limit", "0"])
        self.rejects(["floor", "status", "--limit", "x"])
        self.rejects(["floor", "status", "--limit", "3", "--all"])

    def test_pass_through(self):
        self.assertEqual(self.dispatch(["floor", "status"]), (None, {"limit": 10, "active_only": False}))
        self.assertEqual(self.dispatch(["floor", "status", "--limit", "5", "--repo", "acme-org/widget-service"]),
                         ("acme-org/widget-service", {"limit": 5, "active_only": False}))
        self.assertEqual(self.dispatch(["floor", "status", "--all"])[1]["limit"], None)
        self.assertTrue(self.dispatch(["floor", "status", "--active"])[1]["active_only"])

    def test_help_mentions_flags(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            self.parser().parse_args(["floor", "status", "--help"])
        for flag in ("--limit", "--all", "--active"):
            self.assertIn(flag, out.getvalue())
