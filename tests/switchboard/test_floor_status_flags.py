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
        bundle = self.parser().parse_args([
            "floor", "bundle", "wrk_bundle", "--base-sha", "1" * 40,
            "--branch", "fleet/bundle", "--out", "/safe/out", "--source-repo", "/safe/source",
        ])
        self.assertEqual(bundle.selector, "wrk_bundle")
        self.assertEqual(bundle.base_sha, "1" * 40)
        self.assertEqual(bundle.branch, "fleet/bundle")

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

    def test_bundle_dispatch_prints_turn_evidence_not_checks(self):
        seen = {}

        class FakeFloor:
            class FloorBundleError(Exception):
                pass

            @staticmethod
            def materialize_delivered_bundle(**kwargs):
                seen.update(kwargs)
                return {
                    "proof_requirement": "turn_evidence",
                    "checks": "not_run",
                    "push": "not_performed",
                    "branch": kwargs["branch"],
                }

        class FakeCloudWorker:
            cloud_floor = FakeFloor

            @staticmethod
            def bind(_namespace):
                return FakeCloudWorker

        original = self.sb.load_module
        self.sb.load_module = lambda name: FakeCloudWorker if name == "cloud_worker" else original(name)
        try:
            with contextlib.redirect_stdout(io.StringIO()) as out:
                rc = self.sb.cmd_floor(self.parser().parse_args([
                    "floor", "bundle", "wrk_bundle", "--base-sha", "1" * 40,
                    "--branch", "fleet/bundle", "--out", "/safe/out", "--source-repo", "/safe/source",
                ]), None, None)
            self.assertEqual(rc, self.sb.EXIT_OK)
            self.assertIn('"checks": "not_run"', out.getvalue())
            self.assertIn('"proof_requirement": "turn_evidence"', out.getvalue())
            self.assertEqual(seen["selector"], "wrk_bundle")
            self.assertEqual(seen["expected_base_sha"], "1" * 40)
            self.assertEqual(seen["branch"], "fleet/bundle")
            self.assertEqual(seen["out_dir"], "/safe/out")
            self.assertEqual(seen["source_repo"], "/safe/source")
            self.assertTrue(seen["state_dir"])
        finally:
            self.sb.load_module = original

    def test_bundle_dispatch_reports_floor_bundle_errors_as_usage_failure(self):
        class FakeFloor:
            class FloorBundleError(Exception):
                pass

            @staticmethod
            def materialize_delivered_bundle(**_kwargs):
                raise FakeFloor.FloorBundleError("candidate.bundle bytes or sha256 do not match")

        class FakeCloudWorker:
            cloud_floor = FakeFloor

            @staticmethod
            def bind(_namespace):
                return FakeCloudWorker

        original = self.sb.load_module
        self.sb.load_module = lambda name: FakeCloudWorker if name == "cloud_worker" else original(name)
        try:
            with contextlib.redirect_stderr(io.StringIO()) as err:
                rc = self.sb.cmd_floor(self.parser().parse_args([
                    "floor", "bundle", "wrk_bundle", "--base-sha", "1" * 40,
                    "--branch", "fleet/bundle", "--out", "/safe/out", "--source-repo", "/safe/source",
                ]), None, None)
            self.assertEqual(rc, 1)
            self.assertIn("floor bundle", err.getvalue())
            self.assertIn("sha256 do not match", err.getvalue())
        finally:
            self.sb.load_module = original

    def test_help_mentions_flags(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            self.parser().parse_args(["floor", "status", "--help"])
        for flag in ("--limit", "--all", "--active"):
            self.assertIn(flag, out.getvalue())
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            self.parser().parse_args(["floor", "bundle", "--help"])
        for flag in ("--base-sha", "--branch", "--out", "--source-repo"):
            self.assertIn(flag, out.getvalue())
