"""Test classes moved out of bin/test-switchboard (text unchanged): cases_42."""
import argparse
import ast
import traceback
import base64
import calendar
import collections
import concurrent.futures
import multiprocessing
import contextlib
import errno
import copy
import datetime as _dt
import fcntl
import gzip
import fnmatch
import hashlib
import hmac
import importlib.machinery
import importlib.util
import inspect
import http.client
import io
import itertools
import select
import json
import os
from pathlib import Path
import re
from urllib.parse import unquote
import shlex
import shutil
import textwrap
import zipfile
import signal
import socket
import stat
import tarfile
import subprocess
import sys
import sysconfig
import tempfile
import threading
import time
import types
import unittest
import uuid
import urllib.parse
from unittest import mock
from support.core import Base, SAFE_PATH
from support.fake_jev import GIT_SHIM, SHIM
from support.installs_and_keys import GOOD_DONE_WHEN, GOOD_PLAN
from support.loader import SWITCHBOARD, SWITCHBOARD_SOURCE_FILES, captured, sb, switchboard_source
from support.paths import BIN, REPO

__file__ = str(BIN / "test-switchboard")   # the moved text finds the repository through the runner's own path
from support.installer_tables import ORIGINAL_MEMORY_READING, ORIGINAL_PROCESS_TABLE
from support.orders_and_adapters import FakePruneDocker, janitor_review
from support.wire_fakes import FAKE_HERDR, FAKE_OPENCODE
from support.herdr_world import World
from support.wire_fakes import EPOCH, _record_keys, fact
from support.baseline_adapters import baseline_assign_ids
from support.fake_hubs import FakeTriageHub, tri_issue
from support.import_fakes import load_judge_eval
from support.installs_and_keys import DECISIONS_PLUGIN
from support.orders_and_adapters import baseline_golden
from support.panel_harnesses import CAPTAIN_ROW_HARNESS, LAYOUT_HARNESS, LINK_HARNESS, NOTICE_HARNESS, ORDER_PANEL_HARNESS, STYLED_UNIT_HARNESS
from support.policy_and_import import FORBIDDEN_IN_PUBLIC_TEXT, NODE
from support.scenario_and_delivery import VIEW_HARNESS
from support.orders_and_adapters import BoundedOut
from support.orders_and_adapters import BoundedList
from support.herdr_world import StandInPids
from support.orders_and_adapters import report
from support.wire_fakes import SimClock
from support.process_and_ci import EXEC_CHILD
from support.service_and_merge import V2TransportBase
from support.service_and_merge import feed_line
from support.helper_fakes2 import StubHub
from support.import_fakes import ALERT_BAD_SHAPES
from support.installs_and_keys import FakeDaemons
from support.policy_and_doc_tables import CRED_CRITERIA, CRED_DOC_PATH, CRED_TOKEN_PATTERNS, IMPACT_TABLE, cred_doc_sections
from support.process_and_ci import USE_COMMANDS, ci_run
from support.scenario_and_delivery import DECISIONS_HARNESS
from support.scenario_roles import FAKE_GH
from support.service_and_merge import FakeMergedGh
from support.source_scans import load_check_public_names


from support.bodies_and_comments import converted_body
from support.core import FakeRunner
from support.fake_jev import FakeJev, noul_answers
from support.import_fakes import fake_import_problems
from support.panel_harnesses import HARNESS_CASES
from support.policy_and_doc_tables import CUTOVER_DOC, POLICY_CASES
from support.policy_and_import import FLEET_HOOKS, HARNESS
from support.process_and_ci import SHELL_HOOK_CASES, _alive, parse_plugin_manifest
from support.wire_fakes import SES
from support.bodies_and_comments import sb_form_arg_names, sb_form_args
from support.import_fakes import _fixture_path
from support.loader import _load, sc
from support.offline_fakes import OfflineRun, run_scenario
from support.policy_and_doc_tables import PR4_CATALOG, derived_forms, measured_table
from support.scenario_and_delivery import DELIVERY_FIXTURE, IDLE_CASES, _clock_at, delivery_fixture
from support.scenario_roles import format_scenario_report
from support.wire_fakes import FORBIDDEN_HERDR, FakeHTTP, FakeV2, herdr_typing_violations
from support.herdr_world import made_up_pid
from support.source_scans import _url_tail, urllib_query
from support.scenario_roles import GH_BIN, GH_REPO
from support.loader import class_source, with_http_head
from support.bodies_and_comments import edited_body
from support.orders_and_adapters import pr_view_json
from support.scenario_roles import FAKE_REPO, LEGACY_POLICY
from support.policy_and_import import LOW, policy_raw_config, policy_replay_file
from support.offline_fakes import FakeGH
from support.installs_and_keys import ACME_API, ACME_WEB, DEFAULT_TOKEN, FAKE_TOKENS, ORDERS_CHARTER_BODY, secrets_in
from support.scenario_roles import BRIEF_30_60
from support.scenario_and_delivery import _toasts


from support.fake_hubs import FLOOR_CONFIG, FakeHub, LEDGER_HEAD, LEDGER_NEW_HEAD, LEDGER_PLAN, top_tier_migrations
from support.service_and_merge import FakeMergeGitHub, MG_HEAD, MG_NEWTIP, MG_TIP
from support.fake_jev import SHIM_LOOKUP_SECONDS
from support.source_scans import marker_mutant_source
import datetime
from test_cases_25 import PolicyCase
from test_cases_27 import PR4Base


from support.bodies_and_comments import APPROVAL_DW, APPROVAL_DW, APPROVAL_DW, intent_body, plan_body, plan_body, plan_body
from test_cases_25 import IntentCase, IntentCase
from support.fake_jev import choice_answer, confident
from test_cases_24 import GithubRig, GithubRig
from support.wire_fakes import HERDR_ALLOWED
from support.fake_hubs import write_report_replay
from support.wire_fakes import observation

from support.helper_fakes import LabelGh
from support.installs_and_keys import API, TIER_LABELS, WEB
from support.loader import class_source_fn
from support.fake_hubs import DECISION_LABEL
from support.offline_fakes import FakeV1
from support.import_fakes import V2_SHAPE
from support.policy_and_import import FAKE_V1, V1_CHILD, V1_CHILD_ID, V1_MAIN, V1_MAIN_ID, convert, v1_export
from test_cases_24 import FakeGitHub


class ImportCase(Base):
    """The CLI over the three fakes: v2, herdr and the v1 binary."""

    def setUp(self):
        super().setUp()
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "v1_opencode": FAKE_V1,
                           "gh": FAKE_GH, "intent_repo": FAKE_REPO})
        self.world = World(self, agents=())
        self.v1 = FakeV1({V1_MAIN_ID: v1_export(), V1_CHILD_ID: v1_export(V1_CHILD)})

    def route(self, argv, **kwargs):
        if argv[0] == FAKE_V1:
            return self.v1(argv, **kwargs)
        return self.world.route(argv, **kwargs)

    def main(self, *argv):
        with captured() as (out, err):
            code = sb.main(list(argv), runner=self.route, now=self.world.clock.now, wait=lambda sock, s: False)
        return code, out.getvalue(), err.getvalue()

    def import_main(self):
        return self.main("import-v1", "--session", V1_MAIN_ID, "--name", "chief", "--role", "chief-of-staff")

    def imports(self):
        return getattr(self.world.v2, "import_writes", [])

    def imported(self):
        return [s for s in self.world.v2.sessions.values() if "imported_from" in (s["metadata"].get("fleet") or {})]


class TestImportV1Command(ImportCase):
    def test_a_session_read_through_v1_lands_in_v2_with_every_message(self):
        code, out, err = self.import_main()
        self.assertEqual((code, err), (0, ""), out)
        (session,) = self.imported()
        self.assertEqual(len(session["messages"]), len(v1_export()["messages"]))
        self.assertEqual(session["metadata"]["fleet"], {"name": "chief", "role": "chief-of-staff",
                                                         "imported_from": "v1:" + V1_MAIN_ID})
        self.assertIn("imported: v1 %s -> v2 %s, 7 message(s)" % (V1_MAIN_ID, session["id"]), out)
        self.assertEqual(self.v1.calls, [[FAKE_V1, "export", V1_MAIN_ID]], "v1 was only asked to export")

    def test_the_body_names_the_location_beside_the_info(self):
        self.import_main()
        body = self.imports()[0]["body"]
        self.assertEqual(body["location"], {"directory": "/work/example-repo"})
        self.assertEqual(body["location"], body["info"]["location"])
        self.assertEqual(sorted(body), ["info", "location", "messages"])

    def test_the_dropped_items_are_printed_and_audited_never_silent(self):
        code, out, _ = self.import_main()
        self.assertIn("dropped 10 item(s):", out)
        self.assertRegex(out, r"4\s+step-marker")
        self.assertRegex(out, r"1\s+synthetic-text")
        self.assertIn("filled in 1 value(s)", out)
        intent = [e for e in self.world.audit() if e["event"] == "v2.session.import" and e["phase"] == "intent"]
        self.assertEqual(len(intent), 1)
        detail = intent[0]["detail"]
        self.assertEqual((detail["dropped_total"], detail["messages"]), (10, 7))
        self.assertEqual(len(detail["dropped_examples"]), 10)
        self.assertEqual({r["kind"] for r in detail["dropped_by_kind"]}, {d["kind"] for d in detail["dropped_examples"]})

    def test_the_audit_is_written_before_and_after_the_write(self):
        self.import_main()
        entries = [e for e in self.world.audit() if e["event"] == "v2.session.import"]
        self.assertEqual([e["phase"] for e in entries], ["intent", "result"])
        self.assertTrue(entries[1]["ok"])
        self.assertEqual(self.imports()[0]["audit_lines"], 1, "the intent line was already on disk")

    def test_the_audit_names_no_message_text(self):
        export = v1_export()
        export["messages"][0]["parts"][0]["text"] = "SENTINEL-PRIVATE-TEXT"
        export["messages"][1]["parts"][3]["state"]["output"] = "SENTINEL-OUTPUT"
        self.v1.exports[V1_MAIN_ID] = json.dumps(export)
        os.environ["OPENROUTER_API_KEY"] = "sk-or-test-0123456789abcdef"
        code, out, err = self.import_main()
        self.assertEqual(code, 0)
        for text in (self.world.audit_path.read_text(), out, err):
            self.assertNotIn("SENTINEL", text)
            self.assertNotIn("sk-or-test", text)

    def test_the_same_session_twice_imports_once(self):
        self.import_main()
        code, out, _ = self.import_main()
        self.assertEqual(code, 0)
        self.assertIn("already imported (nothing done)", out)
        self.assertEqual(len(self.imports()), 1)
        self.assertEqual(len(self.imported()), 1)
        self.assertEqual(len([e for e in self.world.audit() if e["event"] == "v2.session.import"]), 2, "one write only")

    def test_found_by_listing_across_pages(self):
        for n in range(5):
            self.world.v2.create_session({"fleet": {"name": "other%d" % n}}, directory="/work/example-repo")
        self.import_main()
        for n in range(5):  # newer sessions push the import down the listing
            self.world.v2.create_session({"fleet": {"name": "later%d" % n}}, directory="/work/example-repo")
        self.world.v2.list_page_cap = 3
        code, out, _ = self.import_main()
        self.assertIn("already imported", out)
        self.assertEqual(len(self.imports()), 1)

    def test_a_listing_too_long_to_read_is_refused_not_assumed_empty(self):
        for n in range(4):
            self.world.v2.create_session({}, directory="/work/example-repo")
        self.world.v2.list_page_cap = 1
        with mock.patch.object(sb, "V1_LIST_MAX_PAGES", 2):
            code, _, err = self.import_main()
        self.assertEqual(code, 1)
        self.assertIn("cannot prove", err)
        self.assertEqual(self.imports(), [])

    def test_a_dry_run_writes_nothing_anywhere(self):
        code, out, _ = self.main("import-v1", "--file", str(V1_MAIN), "--name", "chief", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("would import", out)
        self.assertIn("7 message(s)", out)
        self.assertEqual(self.imports(), [])
        self.assertEqual(self.world.v2.sessions, {})
        self.assertFalse(self.world.audit_path.exists(), "not even an audit line")
        self.assertEqual(self.v1.calls, [])

    def test_json_output_carries_the_dropped_list(self):
        code, out, _ = self.main("import-v1", "--file", str(V1_MAIN), "--name", "chief", "--dry-run", "--json")
        report = json.loads(out)
        self.assertEqual((report["status"], report["messages"], len(report["dropped"])), ("dry-run", 7, 10))

    def test_v1_is_never_touched_beyond_one_export(self):
        self.import_main()
        self.import_main()
        self.assertEqual(self.v1.calls, [[FAKE_V1, "export", V1_MAIN_ID]] * 2)

    def test_the_agent_is_found_by_its_metadata_once_a_pane_shows_it(self):
        self.import_main()
        (session,) = self.imported()
        self.world.herdr.add(self.world.herdr.new_pane_id(), session["id"])
        engine = self.world.new_engine("cli", writable=False)
        agent = engine.discover(self.world.clock.now()).agents["chief"]
        self.assertEqual((agent.session_id, agent.fleet["role"], agent.fleet["imported_from"]),
                         (session["id"], "chief-of-staff", "v1:" + V1_MAIN_ID))

    def test_an_imported_session_does_not_look_like_a_worker_that_just_finished(self):
        code, _, _ = self.main("import-v1", "--session", V1_MAIN_ID, "--name", "orch", "--role", "orchestrator",
                               "--reports-to", "chief")
        self.assertEqual(code, 0)
        (session,) = self.imported()
        self.world.herdr.add(self.world.herdr.new_pane_id(), session["id"])
        engine = self.world.new_engine("cli", writable=False)
        engine.discover(self.world.clock.now())
        source = sb.WorkerFacts()
        source.bind(engine)
        self.assertEqual(source(), [], "no time.idle on the import, so nobody is told it 'finished'")


class TestImportV1Refusals(ImportCase):
    def assertRefused(self, argv, word, writes=0):
        code, out, err = self.main(*argv)
        self.assertEqual(code, 1, out + err)
        self.assertIn(word, err)
        self.assertEqual(len(self.imports()), writes)
        self.assertNotIn("Traceback", err)
        return err

    def test_no_v1_binary_configured_means_no_session_import(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        self.assertRefused(("import-v1", "--session", V1_MAIN_ID, "--name", "chief"), "v1_opencode")
        self.assertEqual(self.v1.calls, [])

    def test_a_file_needs_no_v1_binary(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        self.assertEqual(self.main("import-v1", "--file", str(V1_MAIN), "--name", "chief")[0], 0)

    def test_no_v2_binary_configured(self):
        self.write_config({"v1_opencode": FAKE_V1})
        self.assertRefused(("import-v1", "--file", str(V1_MAIN), "--name", "chief"), "'opencode' is not configured")

    def test_a_session_id_that_is_not_one(self):
        for bad in ("-x", "ses", "ses_a b", "../ses_1", "ses_1;rm"):
            with self.subTest(bad=bad):
                self.assertRefused(("import-v1", "--session=" + bad, "--name", "chief"), "--session")
        self.assertEqual(self.v1.calls, [])

    def test_a_session_v1_does_not_have(self):
        self.assertRefused(("import-v1", "--session", "ses_nothere", "--name", "chief"), "Session not found")

    def test_v1_that_cannot_run_or_hangs(self):
        for failure, word in ((FileNotFoundError(2, "No such file or directory"), "cannot run"),
                              (subprocess.TimeoutExpired([FAKE_V1], 1), "did not finish")):
            with self.subTest(word=word):
                self.route = lambda argv, f=failure, **kw: (_ for _ in ()).throw(f) if argv[0] == FAKE_V1 \
                    else self.world.route(argv, **kw)
                self.assertRefused(("import-v1", "--session", V1_MAIN_ID, "--name", "chief"), word)

    def test_bad_json_from_v1_or_a_file(self):
        self.v1.exports[V1_MAIN_ID] = "Exporting session...\n{"
        self.assertRefused(("import-v1", "--session", V1_MAIN_ID, "--name", "chief"), "not valid JSON")
        bad = self.home / "bad.json"
        bad.write_text("not json")
        self.assertRefused(("import-v1", "--file", str(bad), "--name", "chief"), "not valid JSON")
        self.assertRefused(("import-v1", "--file", str(self.home / "missing.json"), "--name", "chief"), "cannot read")

    def test_json_that_is_not_an_export(self):
        wrong = self.home / "wrong.json"
        wrong.write_text('{"info": {}, "messages": []}')
        self.assertRefused(("import-v1", "--file", str(wrong), "--name", "chief"), "not a usable v1 export")

    def test_a_conversion_that_breaks_the_schema_sends_nothing(self):
        real = sb.convert_v1_export

        def broken(export, fleet=None, tool_output_limit=None, directory=None):
            out = real(export, fleet, tool_output_limit, directory)
            out["messages"][1]["content"][0]["type"] = "thought"
            return out
        with mock.patch.object(sb, "convert_v1_export", broken):
            err = self.assertRefused(("import-v1", "--session", V1_MAIN_ID, "--name", "chief"), "breaks v2's schema")
        self.assertIn("messages[1].content[0]", err)
        self.assertEqual([c for c in self.world.v2.calls if "experimental.session.import" in c], [])
        self.assertEqual([c for c in self.world.v2.calls if "session.list" in c], [], "not even a read")
        self.assertFalse(self.world.audit_path.exists())

    def test_a_body_too_long_for_one_argument_is_refused_with_the_way_out(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "v1_opencode": FAKE_V1,
                           "import_body_limit_bytes": 4000})
        err = self.assertRefused(("import-v1", "--file", str(V1_MAIN), "--name", "chief"), "bytes")
        self.assertIn("--tool-output-limit", err)

    def test_a_tool_output_limit_gets_it_under_the_limit(self):
        export = v1_export()
        export["messages"][1]["parts"][3]["state"]["output"] = "x" * 8000
        big = self.home / "big.json"
        big.write_text(json.dumps(export))
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "import_body_limit_bytes": 9000})
        self.assertRefused(("import-v1", "--file", str(big), "--name", "chief"), "bytes")
        code, out, _ = self.main("import-v1", "--file", str(big), "--name", "chief", "--tool-output-limit", "100")
        self.assertEqual(code, 0)
        self.assertIn("tool output cut from 8000 to 100", out)

    def test_a_child_before_its_parent_is_refused_and_after_it_goes_in(self):
        args = ("import-v1", "--session", V1_CHILD_ID, "--name", "explorer")
        err = self.assertRefused(args, "import the parent first")
        self.assertIn(sb.v1_target_id("ses", V1_MAIN_ID), err)
        self.assertEqual(self.main("import-v1", "--session", V1_MAIN_ID, "--name", "chief")[0], 0)
        self.assertEqual(self.main(*args)[0], 0)
        parent, child = (s for s in self.world.v2.sessions.values() if s["metadata"])
        self.assertEqual(child["parentID"], parent["id"])
        self.assertEqual([i["session"] for i in self.imports()], [parent["id"], child["id"]])

    def test_a_409_is_already_imported_not_an_error_and_not_a_second_copy(self):
        self.import_main()
        (session,) = self.imported()
        session["metadata"] = {}  # the listing no longer shows where it came from; the id still collides
        code, out, err = self.import_main()
        self.assertEqual((code, err), (0, ""))
        self.assertIn("already imported", out)
        self.assertEqual(len(self.imports()), 1)

    def test_a_name_and_numbers_are_checked(self):
        self.assertRefused(("import-v1", "--file", str(V1_MAIN), "--name", "Chief Of Staff"), "--name")
        self.assertRefused(("import-v1", "--file", str(V1_MAIN), "--name", "chief", "--issue", "0"), "--issue")
        self.assertRefused(("import-v1", "--file", str(V1_MAIN), "--name", "chief", "--charter", "-2"), "--charter")
        self.assertRefused(("import-v1", "--file", str(V1_MAIN), "--name", "chief", "--tool-output-limit", "0"),
                           "--tool-output-limit")

    def test_one_source_and_a_name_are_required(self):
        self.assertEqual(self.main("import-v1", "--name", "chief")[0], 2)
        self.assertEqual(self.main("import-v1", "--file", "a", "--session", "ses_1", "--name", "chief")[0], 2)
        self.assertEqual(self.main("import-v1", "--file", "a")[0], 2)

    def test_v2_unreachable_is_an_error_and_nothing_is_claimed(self):
        self.world.v2.down = True
        code, _, err = self.import_main()
        self.assertEqual(code, 1)
        self.assertIn("cannot reach", err)
        self.assertEqual(self.imports(), [])

    def test_a_failed_import_is_audited_as_failed(self):
        real = sb.V2Client.session_import

        def fail(self, *a, **k):
            raise sb.V2Error("http", 400, "bad body")
        with mock.patch.object(sb.V2Client, "session_import", fail):
            code, _, err = self.import_main()
        self.assertEqual(code, 1)
        results = [e for e in self.world.audit() if e["event"] == "v2.session.import" and e["phase"] == "result"]
        self.assertEqual([r["ok"] for r in results], [False])
        self.assertIs(sb.V2Client.session_import, real)


class TestImportMeasuredRules(ImportCase):
    def test_ids_start_with_ses_and_msg_and_never_repeat_across_sessions(self):
        parent, child = convert(), convert(v1_export(V1_CHILD), fleet=None)
        ids = [m["id"] for c in (parent, child) for m in c["messages"]]
        self.assertEqual(len(ids), len(set(ids)), "v2 answers 500 to a message id it already holds")
        self.assertTrue(all(i.startswith("msg") for i in ids))
        self.assertTrue(parent["info"]["id"].startswith("ses") and child["info"]["id"].startswith("ses"))
        self.assertNotEqual(parent["info"]["id"], child["info"]["id"])
        self.assertEqual({i for i in ids}, {m["id"] for c in (convert(), convert(v1_export(V1_CHILD), fleet=None))
                                            for m in c["messages"]}, "a re-run mints the same ids")

    def test_the_same_v1_message_ids_in_two_sessions_still_get_different_ids(self):
        other = v1_export()
        other["info"]["id"] = "ses_fixture00000000000009"
        a, b = convert(), convert(other)
        self.assertEqual(set(m["id"] for m in a["messages"]) & set(m["id"] for m in b["messages"]), set())

    def test_v1_bash_is_v2_shell(self):
        export = v1_export()
        export["messages"][1]["parts"][4]["tool"] = "bash"
        names = [c["name"] for c in convert(export)["messages"][1]["content"] if c["type"] == "tool"]
        self.assertEqual(names, ["read", "shell"])
        self.assertEqual(convert()["messages"][1]["content"][3]["name"], "bash".replace("bash", "shell"))

    def test_only_text_reasoning_and_tool_reach_assistant_content_and_the_rest_is_dropped_loudly(self):
        out = convert()
        kinds = {c["type"] for m in out["messages"] if m["type"] == "assistant" for c in m["content"]}
        self.assertEqual(kinds, {"text", "reasoning", "tool"})
        self.assertEqual({m["type"] for m in out["messages"]}, {"user", "assistant"}, "no idle, no fabricated markers")
        self.assertIn("unknown:future-kind", {d["kind"] for d in out["dropped"]})

    def test_the_directory_flag_overrides_what_v1_recorded(self):
        out = convert(directory="/work/elsewhere")
        self.assertEqual(out["info"]["location"], {"directory": "/work/elsewhere"})
        bare = v1_export()
        bare["info"].pop("directory")
        self.assertEqual(convert(bare, directory="/work/x")["info"]["location"], {"directory": "/work/x"})
        with self.assertRaises(sb.ImportV1Error):
            convert(bare)
        code, _, err = self.main("import-v1", "--file", str(V1_MAIN), "--name", "chief", "--dir", "rel")
        self.assertEqual(code, 1)
        self.assertIn("--dir", err)
        self.assertEqual(self.main("import-v1", "--file", str(V1_MAIN), "--name", "chief", "--dir", "/work/x")[0], 0)
        self.assertEqual(self.imported()[0]["directory"], "/work/x")

    def test_what_v2_really_exports_passes_our_schema_and_ours_has_the_same_shape(self):
        sample = json.loads(V2_SHAPE.read_text())
        real = [m for m in sample["messages"] if m["type"] in ("user", "assistant")]
        self.assertEqual({m["type"] for m in sample["messages"]}, {"user", "assistant", "idle"})
        self.assertEqual(sb.v2_import_problems(
            {k: v for k, v in sample["info"].items() if k not in ("outcome",)}, real, sample["info"]["location"]), [])
        ours = convert()["messages"]
        for kind in ("user", "assistant"):
            theirs_keys = set().union(*[set(m) for m in real if m["type"] == kind])
            our_keys = set().union(*[set(m) for m in ours if m["type"] == kind])
            self.assertLessEqual(our_keys - {"files", "agents", "error", "retry", "rawFinish"}, theirs_keys | {"id"}, kind)
        tool = next(c for m in real if m["type"] == "assistant" for c in m["content"] if c["type"] == "tool")
        mine = next(c for m in ours for c in m.get("content", []) if c["type"] == "tool" and c["state"]["status"] == "completed")
        self.assertLessEqual(set(mine) - {"executed"}, set(tool))
        self.assertLessEqual(set(mine["state"]), set(tool["state"]))
        self.assertEqual(tool["name"], "shell")

    def test_the_shape_fixture_is_synthetic(self):
        text = V2_SHAPE.read_text()
        for fragment in ("/us" + "ers/", "/ho" + "me/", "fleet-switchboard", "lab-"):
            self.assertNotIn(fragment, text)


class TestImportedAgentIsSeen(ImportCase):
    ISSUES = {"1": {"intent": None},
              "2": {"intent": "Add a health check", "done_when": "GET /health returns 200", "parent": 1},
              "3": {"intent": "Write the rollout note", "done_when": "the note is merged", "parent": 1}}

    def setUp(self):
        super().setUp()
        self.gh = FakeGH(self.ISSUES, {1}, self.world.clock)
        self.world.intents = sb.IntentReader(FAKE_GH, FAKE_REPO, self.gh, self.world.clock.now, 5)
        self.world.config = sb.validate_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR,
                                                "gh": FAKE_GH, "intent_repo": FAKE_REPO})
        self.world.engine = self.world.new_engine()
        self.world.add_agent("platform", fleet={"role": "orchestrator", "charter": 1})

    def route(self, argv, **kwargs):
        return self.gh(argv) if argv[0] == FAKE_GH else super().route(argv, **kwargs)

    def test_intents_lists_the_open_asks_of_an_imported_chief_of_staff(self):
        self.assertEqual(self.import_main()[0], 0)
        (session,) = self.imported()
        pane = self.world.herdr.new_pane_id()
        self.world.herdr.add(pane, session["id"])
        os.environ["HERDR_PANE_ID"] = pane
        code, out, err = self.main("intents")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines(), [
            "#2  [platform]  Add a health check  | Done when: GET /health returns 200",
            "#3  [platform]  Write the rollout note  | Done when: the note is merged"])

    def test_without_the_import_metadata_the_agent_is_a_stranger(self):
        os.environ[sb.LAB_ENV], os.environ[sb.FAULT_ENV] = "1", "no-import-metadata"
        self.assertEqual(self.import_main()[0], 0)
        (session,) = [s for s in self.world.v2.sessions.values() if s["messages"]]
        pane = self.world.herdr.new_pane_id()
        self.world.herdr.add(pane, session["id"])
        os.environ["HERDR_PANE_ID"] = pane
        code, _, err = self.main("intents")
        self.assertEqual(code, 1)
        self.assertIn("not a fleet agent", err)

    def test_status_shows_the_imported_agent_by_name(self):
        self.import_main()
        (session,) = self.imported()
        self.world.herdr.add(self.world.herdr.new_pane_id(), session["id"])
        report = json.loads(self.main("status", "--json")[1])
        names = [a["name"] for a in report["agents"]["list"]]
        self.assertIn("chief", names)


class GitHubFarm:
    """Several fake repos behind one `gh`. A repo mapped to an account answers only to that account's
    token, as a repo another account owns would answer 404 to a stranger. `gh auth token --user` hands
    out the fake tokens. Everything the hub ran is kept in `ran`, for the "secret never text" scan."""

    def __init__(self, clock, repos, accounts=None):
        self.repos = {repo: FakeGitHub(clock, repo) for repo in repos}
        self.accounts = dict(accounts or {})  # repo -> gh account
        for repo, account in self.accounts.items():
            self.repos[repo].token = FAKE_TOKENS[account]
        self.ran, self.token_asks = [], []
        self.hub = None

    def attach(self, hub):
        self.hub = hub
        for gh in self.repos.values():
            gh.hub = hub

    def runner(self, argv, **kwargs):
        argv = list(argv)
        self.ran.append(argv)
        if argv[:2] == [GH_BIN, "auth"]:
            if argv[2:4] != ["token", "--user"] or "GH_TOKEN" in (kwargs.get("env") or {}):
                raise AssertionError("fake gh: `auth token --user NAME`, with no GH_TOKEN in the environment: %r" % argv)
            self.token_asks.append(argv[4])
            token = FAKE_TOKENS.get(argv[4])
            if token is None:
                return subprocess.CompletedProcess(argv, 1, "", "no token found for %s\n" % argv[4])
            return subprocess.CompletedProcess(argv, 0, token + "\n", "")
        found = re.match(r"^repos/([^/]+/[^/]+)/", argv[-1])
        gh = self.repos.get(found.group(1)) if found else None
        if gh is None:
            return subprocess.CompletedProcess(argv, 1, "", "gh: Not Found (HTTP 404)\n")
        return gh.runner(argv, **kwargs)

    def spawn(self, argv, log_path, env=None):
        self.ran.append(list(argv))
        repo = next(a for a in argv if a.startswith("--repo="))[len("--repo="):]
        return self.repos[repo].spawn(argv, log_path, env)


class FarmRig:
    """A hub on a farm of fake repos, over an engine on the fake fleet, on one simulated clock."""

    def __init__(self, test, agents=None, repos=(ACME_API, ACME_WEB), accounts=None, baseline=(), config=None):
        raw = {"github_repos": list(baseline), "gh": GH_BIN,
               "gh_users": {repo: account for repo, account in (accounts or {}).items()}}
        raw.update(config or {})
        self.world = World(test, agents=(), config=raw)
        for name, fleet in (agents or {}).items():
            self.world.add_agent(name, fleet=fleet)
        self.farm = GitHubFarm(self.world.clock, repos, accounts)
        self.hub = sb.GitHubHub(self.world.config, self.world.state, sb.AuditLog(self.world.audit_path),
                                self.farm.runner, self.farm.spawn, self.world.clock.now)
        self.hub.autostart, self.hub.port = False, 4711
        self.farm.attach(self.hub)
        self.world.engine = self.hub.attach(self.world.new_engine())

    def pump(self, seconds, every=5):
        for _ in range(0, int(seconds), every):
            self.world.tick(every)
            self.hub.tick()
            self.world.engine.run_pass()

    def repo(self, name):
        return self.farm.repos[name]

    def leave(self, name):
        self.world.herdr.panes.pop(self.world.panes.pop(name))

    def toasts(self):
        return [t["title"] for t in self.world.herdr.toasts]


class TestWatchedReposAreDerived(Base):
    def test_a_repo_joins_when_an_agent_naming_it_appears_and_leaves_when_the_agent_goes(self):
        rig = FarmRig(self, baseline=[ACME_API])
        rig.pump(10)
        self.assertEqual(sorted(rig.hub.watches), [ACME_API])
        rig.world.add_agent("web-orch", fleet={"role": "orchestrator", "charter": 1, "repo": ACME_WEB})
        rig.pump(10)
        self.assertEqual(sorted(rig.hub.watches), [ACME_API, ACME_WEB])
        forwarder = rig.repo(ACME_WEB).forwarder()
        self.assertIsNotNone(forwarder)
        rig.leave("web-orch")
        rig.pump(10)
        self.assertEqual(sorted(rig.hub.watches), [ACME_API], "no live agent and no baseline names it any more")
        self.assertEqual(forwarder.poll(), -15, "its forwarder was stopped")
        self.assertIsNotNone(rig.repo(ACME_API).forwarder(), "the baseline repo is untouched")

    def test_a_charter_with_no_repo_of_its_own_watches_the_intent_repo(self):
        rig = FarmRig(self, agents={"orch": {"role": "orchestrator", "charter": 1}}, config={"intent_repo": ACME_WEB})
        rig.pump(10)
        self.assertEqual(sorted(rig.hub.watches), [ACME_WEB])

    def test_the_static_repos_fault_never_notices_a_new_repo(self):
        os.environ[sb.FAULT_ENV] = "static-repos"
        rig = FarmRig(self, agents={"web-orch": {"role": "orchestrator", "charter": 1, "repo": ACME_WEB}},
                      baseline=[ACME_API])
        rig.pump(10)
        self.assertEqual(sorted(rig.hub.watches), [ACME_API])

    def test_a_watch_that_left_is_never_started_again_by_a_tick_that_already_held_it(self):
        rig = FarmRig(self, agents={"web-orch": {"role": "orchestrator", "charter": 1, "repo": ACME_WEB}})
        rig.pump(10)
        old = rig.hub.watches[ACME_WEB]
        rig.leave("web-orch")
        rig.pump(10)
        before = len(rig.repo(ACME_WEB).procs)
        rig.world.clock.t += 600
        rig.hub._tick_watch(old, rig.world.clock.now())  # the supervisor's copy of the list was taken before
        self.assertEqual(len(rig.repo(ACME_WEB).procs), before)

    def test_an_unreadable_fleet_never_drops_a_watch(self):
        rig = FarmRig(self, agents={"web-orch": {"role": "orchestrator", "charter": 1, "repo": ACME_WEB}})
        rig.pump(10)
        rig.world.herdr.down = True
        rig.pump(10)
        self.assertEqual(sorted(rig.hub.watches), [ACME_WEB])

    def test_a_restart_with_no_state_derives_the_same_set_in_one_pass(self):
        rig = FarmRig(self, agents={"web-orch": {"role": "orchestrator", "charter": 1, "repo": ACME_WEB}})
        rig.pump(10)
        shutil.rmtree(str(rig.world.state))
        rig.world.state.mkdir(mode=0o700)
        fresh = FarmRig.__new__(FarmRig)
        fresh.__dict__.update(rig.__dict__)
        fresh.hub = sb.GitHubHub(rig.world.config, rig.world.state, sb.AuditLog(rig.world.audit_path),
                                 rig.farm.runner, rig.farm.spawn, rig.world.clock.now)
        fresh.hub.autostart, fresh.hub.port = False, 4711
        rig.farm.attach(fresh.hub)
        fresh.world.engine = fresh.hub.attach(fresh.world.new_engine())
        fresh.pump(10)
        self.assertEqual(sorted(fresh.hub.watches), [ACME_WEB])


class TestForwarderFallback(Base):
    AGENTS = {"web-orch": {"role": "orchestrator", "charter": 1, "repo": ACME_WEB}}

    def rig(self, **kwargs):
        rig = FarmRig(self, agents=self.AGENTS, **kwargs)
        rig.repo(ACME_WEB).issue(2, parent=1)
        return rig

    def test_a_repo_without_webhook_rights_is_polled_says_so_and_toasts_once(self):
        rig = self.rig()
        rig.repo(ACME_WEB).webhook_ok = False
        rig.pump(300)
        watch = rig.hub.watches[ACME_WEB]
        self.assertTrue(watch.polling)
        info = watch.to_json()
        self.assertEqual(info["mode"], "polling")
        self.assertIn("admin rights", info["last_error"])
        self.assertEqual(len([t for t in rig.toasts() if ACME_WEB in t]), 1, rig.toasts())

    def test_a_polled_repos_events_still_arrive_without_a_forwarder(self):
        rig = self.rig()
        rig.repo(ACME_WEB).webhook_ok = False
        rig.pump(20)
        rig.repo(ACME_WEB).comment(2, "please look", 5001, forward=False)
        rig.pump(1900)
        keys = [k for a in rig.world.admissions("web-orch") for k in a["keys"]]
        self.assertEqual(keys, ["github.comment:5001"])

    def test_the_poll_is_gentle_on_the_api(self):
        rig = self.rig(config={"github_poll_seconds": 60})
        rig.repo(ACME_WEB).webhook_ok = False
        rig.pump(660)
        reads = [c for c in rig.repo(ACME_WEB).api_calls if c.startswith("repos/%s/issues/comments" % ACME_WEB)]
        self.assertLessEqual(len(reads), 13, "one read of comments a minute, not one a pass")
        self.assertGreaterEqual(len(reads), 8)

    def test_a_repo_that_does_not_exist_yet_retries_and_starts_when_it_appears(self):
        rig = self.rig()
        rig.repo(ACME_WEB).exists = False
        rig.pump(60)
        watch = rig.hub.watches[ACME_WEB]
        self.assertEqual(watch.to_json()["mode"], "failed")
        self.assertIn("Not Found", watch.last_error)
        rig.repo(ACME_WEB).exists = True
        rig.pump(400)
        self.assertEqual(rig.hub.watches[ACME_WEB].to_json()["mode"], "forwarder")
        self.assertIsNotNone(rig.repo(ACME_WEB).forwarder())

    def test_a_forwarder_that_recovers_stops_the_polling(self):
        rig = self.rig()
        rig.repo(ACME_WEB).webhook_ok = False
        rig.pump(60)
        self.assertTrue(rig.hub.watches[ACME_WEB].polling)
        rig.repo(ACME_WEB).webhook_ok = True
        rig.pump(400)
        self.assertFalse(rig.hub.watches[ACME_WEB].polling)
        self.assertEqual(rig.hub.watches[ACME_WEB].state, "running")


class TestAccountPerRepo(Base):
    ACCOUNTS = {ACME_API: "alice-bot", ACME_WEB: "acme-ci"}
    AGENTS = {"api-orch": {"role": "orchestrator", "charter": 1, "repo": ACME_API},
              "web-orch": {"role": "orchestrator", "charter": 1, "repo": ACME_WEB}}

    def rig(self, **kwargs):
        rig = FarmRig(self, agents=self.AGENTS, accounts=self.ACCOUNTS, **kwargs)
        for repo in (ACME_API, ACME_WEB):
            rig.repo(repo).issue(2, parent=1)
        return rig

    def test_each_forwarder_gets_its_own_accounts_token_in_its_environment_only(self):
        rig = self.rig()
        rig.pump(20)
        for repo, account in self.ACCOUNTS.items():
            proc = rig.repo(repo).forwarder()
            self.assertIsNotNone(proc, repo)
            self.assertEqual(proc.env["GH_TOKEN"], FAKE_TOKENS[account])
            self.assertNotIn(FAKE_TOKENS[account], " ".join(proc.argv))

    def test_catch_up_and_lookup_reads_use_the_repos_own_account(self):
        rig = self.rig()
        rig.repo(ACME_WEB).webhook_ok = False
        rig.pump(120)
        self.assertEqual(rig.hub.watches[ACME_WEB].catch_up_error, None, "the right token reads the repo")
        self.assertIn("acme-ci", rig.farm.token_asks)

    def test_the_one_account_fault_reads_every_repo_with_the_default_token(self):
        os.environ[sb.FAULT_ENV] = "one-account"
        rig = self.rig()
        rig.pump(60)
        self.assertEqual(rig.farm.token_asks, [])
        self.assertTrue(all(not rig.repo(r).forwarder() for r in (ACME_API, ACME_WEB)), "the strangers' token is refused")

    def test_a_token_gh_will_not_give_is_a_failure_that_names_the_account_never_a_token(self):
        rig = self.rig(config={"gh_users": {ACME_API: "alice-bot", ACME_WEB: "nobody"}})
        rig.pump(20)
        error = rig.hub.watches[ACME_WEB].last_error
        self.assertIn("nobody", error)
        self.assertNotIn("SECRET", error)


class TestStatusPerRepo(Base):
    AGENTS = {"api-orch": {"role": "orchestrator", "charter": 1, "repo": ACME_API},
              "web-orch": {"role": "orchestrator", "charter": 1, "repo": ACME_WEB},
              "web-coder": {"role": "coder", "issue": 2, "repo": ACME_WEB}, "cos": {"role": "chief-of-staff"}}
    ACCOUNTS = {ACME_API: "alice-bot", ACME_WEB: "acme-ci"}

    def setUp(self):
        super().setUp()
        self.rig = FarmRig(self, agents=self.AGENTS, accounts=self.ACCOUNTS, baseline=[ACME_API])
        self.rig.repo(ACME_WEB).webhook_ok = False
        for repo in (ACME_API, ACME_WEB):
            self.rig.repo(repo).issue(2, parent=1)
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": GH_BIN, "github_repos": [ACME_API],
                           "gh_users": self.ACCOUNTS})
        self.rig.pump(60)

    def status(self, *argv):
        with captured() as (out, _):
            code = sb.main(["status", *argv], runner=self.rig.world.route, now=self.rig.world.clock.now)
        return code, out.getvalue()

    def test_json_lists_each_repo_how_it_is_watched_its_account_and_its_agents(self):
        code, out = self.status("--json")
        detail = {d["repo"]: d for d in json.loads(out)["github"]["detail"]}
        self.assertEqual(sorted(detail), [ACME_API, ACME_WEB])
        self.assertEqual((detail[ACME_API]["how"], detail[ACME_API]["account"], detail[ACME_API]["agents"]),
                         ("forwarder", "alice-bot", ["api-orch"]))
        self.assertEqual((detail[ACME_WEB]["how"], detail[ACME_WEB]["account"], detail[ACME_WEB]["agents"]),
                         ("polling", "acme-ci", ["web-coder", "web-orch"]))
        self.assertIn("cannot create a webhook", detail[ACME_WEB]["why"])

    def test_the_text_says_it_in_a_line_per_repo(self):
        _, out = self.status()
        lines = {line.split()[0]: line for line in out.splitlines() if line.strip().startswith("acme/")}
        self.assertIn("forwarder", lines[ACME_API])
        self.assertIn("account alice-bot", lines[ACME_API])
        self.assertIn("api-orch", lines[ACME_API])
        self.assertIn("polling every 60s", lines[ACME_WEB])
        self.assertIn("account acme-ci", lines[ACME_WEB])
        self.assertIn("web-coder, web-orch", lines[ACME_WEB])

    def test_no_token_appears_anywhere_in_status(self):
        for argv in ((), ("--json",)):
            _, out = self.status(*argv)
            for token in list(FAKE_TOKENS.values()) + [DEFAULT_TOKEN]:
                self.assertNotIn(token, out)

    def test_a_repo_no_agent_or_baseline_names_is_not_listed(self):
        self.rig.leave("web-orch")
        self.rig.leave("web-coder")
        self.rig.pump(10)
        _, out = self.status("--json")
        self.assertEqual([d["repo"] for d in json.loads(out)["github"]["detail"]], [ACME_API])

    def test_without_a_daemon_the_how_is_unknown_but_the_account_and_agents_are_known(self):
        (self.rig.world.state / sb.WATCH_FILE).unlink()
        _, out = self.status("--json")
        detail = {d["repo"]: d for d in json.loads(out)["github"]["detail"]}
        self.assertEqual((detail[ACME_WEB]["how"], detail[ACME_WEB]["account"]), ("unknown", "acme-ci"))

    def test_a_repo_with_no_mapped_account_says_default(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": GH_BIN, "github_repos": [ACME_API]})
        _, out = self.status("--json")
        self.assertEqual({d["account"] for d in json.loads(out)["github"]["detail"]}, {"default"})


class TestSecretNeverTextInTheHub(Base):
    def test_a_forwarder_and_a_poll_that_fail_with_a_leaking_gh_leave_no_token_anywhere(self):
        rig = FarmRig(self, agents=TestAccountPerRepo.AGENTS, accounts=TestAccountPerRepo.ACCOUNTS)
        for repo in (ACME_API, ACME_WEB):
            rig.repo(repo).issue(2, parent=1)
        rig.pump(20)
        for repo in (ACME_API, ACME_WEB):
            rig.repo(repo).leak, rig.repo(repo).exists = True, False
            rig.repo(repo).token = "someone-elses"
            rig.repo(repo).kill_forwarder()
        rig.pump(400)
        self.assertTrue(all(w.polling for w in rig.hub.watches.values()), "the polls ran, and failed")
        self.assertTrue(all(w.catch_up_error for w in rig.hub.watches.values()))
        rig.world.engine.audit.append("daemon", "probe", None, {})
        found = []
        for watch in rig.hub.watches.values():
            found += secrets_in(json.dumps(watch.to_json()))
        found += secrets_in(rig.world.state_text() if hasattr(rig.world, "state_text") else "")
        text = "\n".join(p.read_text(errors="replace") for p in sorted(rig.world.state.rglob("*")) if p.is_file())
        text += "\n".join(m.get("text") or "" for s in rig.world.v2.sessions.values() for m in s["messages"])
        text += "\n".join(t["title"] + (t["body"] or "") for t in rig.world.herdr.toasts)
        self.assertEqual(found + secrets_in(text), [])
        argvs = " ".join(" ".join(a) for a in rig.farm.ran)
        self.assertEqual(secrets_in(argvs), [], "no argv, forwarder or read, holds a token")


class TestDecisionsAcrossRepos(Base):
    """The Decisions list (PR 14) over many repos (PR 15): an id carries its repo, every watched repo is read
    with its own account, and nothing depends on the intent repo."""
    ACCOUNTS = {ACME_API: "alice-bot", ACME_WEB: "acme-ci"}
    AGENTS = {"api-orch": {"role": "orchestrator", "charter": 1, "repo": ACME_API},
              "web-orch": {"role": "orchestrator", "charter": 1, "repo": ACME_WEB}}

    def rig(self, agents=None, repos=(ACME_API, ACME_WEB), accounts=None, **config):
        rig = FarmRig(self, agents=self.AGENTS if agents is None else agents, repos=repos,
                      accounts=accounts, config=dict({"awaiting_label": DECISION_LABEL}, **config))
        rig.world.engine.hub = rig.hub
        return rig

    def derive(self, rig):
        rig.world.engine.discover(rig.world.clock.now())
        rig.world.engine.collect_facts()
        return sb.derive_decisions(rig.world.engine, rig.world.clock.now())

    def label_both(self, rig):
        rig.repo(ACME_API).issue(2, title="Ship the API?", labels=[DECISION_LABEL])
        rig.repo(ACME_WEB).issue(2, title="Launch the page?", labels=[DECISION_LABEL])
        rig.pump(70)

    def test_one_issue_number_in_two_repos_is_two_decisions_each_naming_its_repo(self):
        rig = self.rig()
        self.label_both(rig)
        found, errors = self.derive(rig)
        self.assertEqual(errors, [])
        self.assertEqual(sorted((d["id"], d["repo"], d["ask"]) for d in found),
                         [("api#2", ACME_API, 2), ("web#2", ACME_WEB, 2)])

    def test_with_one_repo_the_id_is_the_bare_number_and_the_repo_is_still_recorded(self):
        rig = self.rig(agents={"api-orch": self.AGENTS["api-orch"]}, repos=(ACME_API,))
        rig.repo(ACME_API).issue(2, title="Ship the API?", labels=[DECISION_LABEL])
        rig.pump(70)
        (one,), errors = self.derive(rig)
        self.assertEqual((one["id"], one["repo"]), ("#2", ACME_API))

    def test_two_repos_that_share_a_name_are_told_apart_by_their_owner(self):
        rig = self.rig(agents={"a": {"role": "orchestrator", "charter": 1, "repo": "acme/site"},
                               "b": {"role": "orchestrator", "charter": 1, "repo": "beta/site"}},
                       repos=("acme/site", "beta/site"))
        rig.repo("acme/site").issue(2, title="one", labels=[DECISION_LABEL])
        rig.repo("beta/site").issue(2, title="two", labels=[DECISION_LABEL])
        rig.pump(70)
        found, _ = self.derive(rig)
        self.assertEqual(sorted(d["id"] for d in found), ["acme/site#2", "beta/site#2"])

    def test_every_watched_repo_is_read_whatever_the_intent_repo_and_the_baseline_are(self):
        rig = self.rig(intent_repo="acme/elsewhere")
        self.assertEqual(rig.world.config["github_repos"], [])
        self.label_both(rig)
        found, errors = self.derive(rig)
        self.assertEqual((len(found), errors), (2, []))

    def test_each_repo_is_read_with_its_own_account(self):
        rig = self.rig(accounts=self.ACCOUNTS)
        self.label_both(rig)
        found, errors = self.derive(rig)
        self.assertEqual((sorted(d["repo"] for d in found), errors), ([ACME_API, ACME_WEB], []))
        os.environ[sb.LAB_ENV], os.environ[sb.FAULT_ENV] = "1", "one-account"
        lone = self.rig(accounts=self.ACCOUNTS)
        self.label_both(lone)
        found, errors = self.derive(lone)
        self.assertEqual(found, [], "with one account for everything, the repos the other account owns are unreadable")
        self.assertTrue(errors)

    def test_a_repo_read_that_fails_is_said_by_repo_and_does_not_hide_the_other(self):
        rig = self.rig(accounts=self.ACCOUNTS)
        rig.repo(ACME_WEB).token = "tok-revoked"  # the account's token no longer opens this repo
        self.label_both(rig)
        found, errors = self.derive(rig)
        self.assertEqual([d["id"] for d in found], ["api#2"])
        self.assertTrue(any(ACME_WEB in e["error"] for e in errors), errors)
        self.assertFalse(any(ACME_API in e["error"] for e in errors), errors)

    def test_the_bare_issue_number_fault_drops_the_repo_from_the_id(self):
        os.environ[sb.LAB_ENV], os.environ[sb.FAULT_ENV] = "1", "bare-issue-number"
        rig = self.rig()
        self.label_both(rig)
        found, _ = self.derive(rig)
        self.assertNotIn("api#2", [d["id"] for d in found])
        self.assertEqual(len({d["id"] for d in found}), 2, "the ids still never collide")

    def test_the_file_and_the_command_show_the_repo_tag(self):
        rig = self.rig()
        self.label_both(rig)
        rig.world.engine.run_pass()
        body = json.loads((rig.world.state / sb.DECISIONS_FILE).read_text())
        self.assertEqual(sorted(d["id"] for d in body["decisions"]), ["api#2", "web#2"])
        text = sb.format_decisions(sb.decisions_report(rig.world.state, rig.world.clock.now()), rig.world.clock.now())
        self.assertIn("api#2  waiting", text)
        self.assertIn("web#2  waiting", text)

    def test_status_counts_the_decisions_of_each_repo_when_several_are_watched(self):
        rig = self.rig()
        self.label_both(rig)
        rig.world.engine.run_pass()
        summary = sb.decisions_summary(rig.world.state, rig.world.clock.now)
        self.assertEqual(summary["by_repo"], {ACME_API: 1, ACME_WEB: 1})
        self.assertIn("(acme/api 1, acme/web 1;", "\n".join(sb.format_decisions_status(summary)))

    def test_status_names_no_repo_with_one_repo(self):
        rig = self.rig(agents={"api-orch": self.AGENTS["api-orch"]}, repos=(ACME_API,))
        rig.repo(ACME_API).issue(2, title="Ship the API?", labels=[DECISION_LABEL])
        rig.pump(70)
        rig.world.engine.run_pass()
        text = "\n".join(sb.format_decisions_status(sb.decisions_summary(rig.world.state, rig.world.clock.now)))
        self.assertIn("1 waiting on you", text)
        self.assertNotIn("acme", text)

    def test_decisions_fresh_reads_every_watched_repo_with_its_account(self):
        rig = self.rig(accounts=self.ACCOUNTS)
        self.label_both(rig)
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": GH_BIN, "awaiting_label": DECISION_LABEL,
                           "gh_users": self.ACCOUNTS})
        route = lambda argv, **kw: rig.farm.runner(argv, **kw) if argv[0] == GH_BIN else rig.world.route(argv, **kw)
        report = sb.fresh_decisions(route, rig.world.clock.now)
        self.assertEqual(report["errors"], [])
        self.assertEqual(sorted(d["id"] for d in report["decisions"]), ["api#2", "web#2"])

    def block(self, rig, name, boss, repo):
        rig.world.add_agent(name, fleet={"role": "coder", "reports_to": boss, "issue": 2, "repo": repo})
        rig.world.v2.start_turn(rig.world.sessions[name], "fleet task", fleet=True, lasts=86400)
        rig.world.herdr.panes[rig.world.panes[name]]["status"] = "blocked"
        rig.world.v2.ask_permission(rig.world.sessions[name])

    def test_a_blocked_workers_decision_and_toast_and_pending_name_its_repo(self):
        rig = self.rig()
        self.block(rig, "w-api", "api-orch", ACME_API)
        self.block(rig, "w-web", "web-orch", ACME_WEB)
        found, _ = self.derive(rig)
        self.assertEqual(sorted((d["repo"], d["id"][:5]) for d in found), [(ACME_API, "api#2"), (ACME_WEB, "web#2")])
        rig.pump(10)
        toasts = [t["body"] for t in rig.world.herdr.toasts]
        self.assertTrue(any("(issue api#2)" in body for body in toasts), toasts)
        self.assertTrue(any("(issue web#2)" in body for body in toasts), toasts)
        (admitted,) = rig.world.admissions("web-orch")  # what `pending` would have shown, delivered by the pass
        self.assertIn("from w-web (issue web#2)", admitted["text"])
        self.assertNotIn("api#2", admitted["text"])

    def test_a_reports_issue_tag_is_read_back_to_its_repo(self):
        match = sb.REPORT_LINE.match("- report from w-web (issue web#2): question: which db?")
        self.assertEqual(match.groups(), ("w-web", "web", "2", "question", "which db?"))
        bare = sb.REPORT_LINE.match("- report from coder (issue #2): question: which db?")
        self.assertEqual(bare.groups(), ("coder", None, "2", "question", "which db?"))
        self.assertEqual(sb.repo_of_tag("web", [ACME_API, ACME_WEB]), ACME_WEB)
        self.assertEqual(sb.repo_of_tag("beta/site", ["acme/site", "beta/site"]), "beta/site")
        self.assertIsNone(sb.repo_of_tag("site", ["acme/site", "beta/site"]), "an ambiguous short tag names nobody")

    def test_the_decision_id_helper_prefixes_the_tag(self):
        items = [{"seed": "a", "ask": 2, "agent": "x", "bare": True, "since": EPOCH, "repo": ACME_API},
                 {"seed": "b", "ask": 2, "agent": "x", "bare": True, "since": EPOCH, "repo": ACME_WEB},
                 {"seed": "c", "ask": 2, "agent": "x", "bare": False, "since": EPOCH, "repo": ACME_WEB}]
        ids = sb.assign_decision_ids(items, [ACME_API, ACME_WEB])
        self.assertEqual(ids[:2], ["api#2", "web#2"])
        self.assertRegex(ids[2], r"^web#2[a-z]{2}$")


class TestExcludedRepos(Base):
    """Ask #446: an excluded repository is never watched and never read; an agent working in it still sends and reports; an az key command names its subscription."""

    def rig(self, excluded, **kwargs):
        return FarmRig(self, config={"excluded_repos": excluded}, **kwargs)

    def test_s1_an_excluded_repo_named_by_an_agent_and_a_charter_is_never_watched_or_read(self):
        rig = self.rig(["ACME/Web"], baseline=[ACME_API], agents={
            "web-orch": {"role": "orchestrator", "charter": 1, "repo": ACME_WEB},
            "web-coder": {"role": "worker", "repo": "acme/WEB"}})
        rig.pump(20)
        self.assertEqual(sorted(rig.hub.watches), [ACME_API], "no watch, so no forwarder")
        self.assertIsNone(rig.repo(ACME_WEB).forwarder())
        fleets = {"web-orch": {"role": "orchestrator", "charter": 1, "repo": ACME_WEB}}
        self.assertEqual(sb.watched_repos(rig.world.config, fleets), [ACME_API], "the one derivation every consumer (sweep, triage, the hub) uses")
        self.assertEqual(rig.world.engine.repos_in_play(), [ACME_API])
        calls = []
        reader = sb.IntentReader(GH_BIN, ACME_API, lambda argv, **kw: calls.append(argv) or subprocess.CompletedProcess(argv, 0, "{}", ""))
        reader.config = rig.world.config
        with self.assertRaises(sb.IntentError) as caught:
            reader.issue(5, ACME_WEB)
        self.assertEqual(caught.exception.reason, "excluded")
        self.assertEqual(calls, [], "the intent reader made no call for it")

    def test_s2_status_lists_it_once_as_excluded_and_never_as_failing(self):
        config = sb.validate_config({"github_repos": [ACME_API], "excluded_repos": [ACME_WEB]})
        lines = sb.format_github(sb.github_status(config, self.home, {"w": {"role": "worker", "repo": ACME_WEB}}))
        excluded = [line for line in lines if "excluded" in line]
        self.assertEqual(len(excluded), 1, lines)
        self.assertIn(ACME_WEB, excluded[0])
        self.assertEqual(len(lines), len([line for line in lines if "excluded" in line or ACME_API in line or "daemon not running" in line]), "no line but the excluded one, the watch and the daemon note")
        only = sb.validate_config({"excluded_repos": [ACME_WEB]})
        self.assertEqual(len(sb.format_github(sb.github_status(only, self.home))), 1, "even with nothing else watched it is said once")

    def test_s3_and_s7_a_worker_in_an_excluded_repo_still_sends_and_is_answered(self):
        rig = self.rig([ACME_WEB], agents={"web-coder": {"role": "worker", "repo": ACME_WEB, "boss": "cos"},
                                           "cos": {"role": "chief-of-staff"}})
        rig.pump(10)
        out = rig.world.engine.send("web-coder", "cos", "a question for you")
        out2 = rig.world.engine.send("cos", "web-coder", "the answer")
        self.assertEqual((out["sent"], out["action"]), (True, "wake"), out)
        self.assertEqual((out2["sent"], out2["action"]), (True, "wake"), out2)
        self.assertEqual(sorted(rig.hub.watches), [], "and the repository is still not watched")

    def test_s4_a_bad_list_is_refused_naming_the_key_and_a_cased_entry_excludes(self):
        for bad in (["not a repo"], "acme/web", ["acme/web", "ACME/web"], [5]):
            with self.assertRaises(sb.ConfigError) as caught:
                sb.validate_config({"excluded_repos": bad})
            self.assertIn("excluded_repos", str(caught.exception))
        config = sb.validate_config({"github_repos": ["acme/web"], "excluded_repos": ["ACME/Web"]})
        self.assertEqual(sb.watched_repos(config, {}), [])
        with self.assertRaises(sb.ConfigError):
            sb.validate_config({"excluded_repos": ["acme/web\n"]})   # a trailing newline is not a repository name
        both = sb.validate_config({"excluded_repos": ["acme/web"], "spotlight_guard": False})
        self.assertEqual((both["excluded_repos"], both["spotlight_guard"]), (["acme/web"], False), "both opt-in keys are known together")

    def write_mapping(self, key_source):
        path = self.home / "mapping.json"
        path.write_text(json.dumps({"base_url": "https://example.invalid", "key_source": key_source}))
        return str(path)

    def load_with(self, mapping):
        sb._WARNED_CONFIG.clear()
        out = io.StringIO()
        raw = {"external_decisions": {"enabled": True, "adapter": "mcp_rest", "mapping_file": mapping, "tier_map": {t: "x" for t in ("orchestrator", "cos", "human")},
                                      "repos": [ACME_API]}}
        with contextlib.redirect_stderr(out):
            sb.validate_config(raw, "config")
        return out.getvalue()

    def test_s5_an_az_key_command_without_a_subscription_warns_once_and_with_one_does_not(self):
        bare = self.write_mapping({"command": ["az", "keyvault", "secret", "show", "--vault-name", "vault-xyz", "--name", "secret-abc", "--query", "value", "-o", "tsv"]})
        text = self.load_with(bare)
        self.assertEqual(text.count("warning"), 1, text)
        self.assertIn("--subscription", text)
        self.assertIn("external_decisions", text)
        out = io.StringIO()
        with contextlib.redirect_stderr(out):   # a second load in the same process says nothing more
            sb.validate_config({"external_decisions": {"enabled": True, "adapter": "mcp_rest", "mapping_file": bare, "tier_map": {t: "x" for t in ("orchestrator", "cos", "human")}, "repos": [ACME_API]}}, "config")
        self.assertEqual(out.getvalue(), "")
        named = self.write_mapping({"command": ["az", "keyvault", "secret", "show", "--subscription", "00000000-0000", "--name", "n"]})
        self.assertEqual(self.load_with(named), "")
        other = self.write_mapping({"command": ["vault-tool", "get", "x"]})
        self.assertEqual(self.load_with(other), "")

    def test_the_az_check_reads_both_key_source_forms_a_rotation_and_never_raises(self):
        mod = sb.load_module("repo_exclusion")
        bare = ["az", "keyvault", "secret", "show"]
        for source, expected in (
                ({"command": bare}, True), ("command:" + json.dumps(bare), True), ([{"command": ["vault-tool"]}, {"command": bare}], True),
                ({"command": bare + ["--subscription=abc"]}, False), ({"command": bare + ["-s", "abc"]}, False),
                ("command:" + json.dumps(bare + ["--subscription", "abc"]), False), ("env:KEY", False), ("command:[not json", False), (None, False)):
            self.assertEqual(mod.az_without_subscription(self.write_mapping(source)), expected, source)
        self.assertFalse(mod.az_without_subscription(str(self.home / "no-such-file.json")))
        (self.home / "bad.json").write_text("{not json")
        self.assertFalse(mod.az_without_subscription(str(self.home / "bad.json")))

    def test_a_reader_built_with_accounts_only_still_refuses_an_excluded_repo(self):
        calls = []
        config = sb.validate_config({"excluded_repos": [ACME_WEB]})
        runner = lambda argv, **kw: calls.append(argv) or subprocess.CompletedProcess(argv, 0, "{}", "")
        reader = sb.IntentReader(GH_BIN, ACME_API, runner, accounts=sb.GhAccounts(config, runner, time.time))
        with self.assertRaises(sb.IntentError) as caught:
            reader.issue(5, ACME_WEB)
        self.assertEqual(caught.exception.reason, "excluded")
        self.assertEqual(calls, [])

    def test_the_choke_point_no_gh_read_spawns_a_process_for_an_excluded_repo_and_other_repos_still_read(self):
        rig = self.rig([ACME_WEB], baseline=[ACME_API])
        calls = []

        def counting(argv, **kwargs):
            calls.append(list(argv))
            return subprocess.CompletedProcess(argv, 0, json.dumps({"state": "OPEN", "number": 5}), "")
        engine, hub, config = rig.world.engine, rig.hub, rig.world.config
        engine.gh_runner = counting
        hub.runner = counting
        accounts = sb.GhAccounts(config, counting, time.time)
        hub.accounts = accounts
        reader = sb.IntentReader(GH_BIN, ACME_API, counting, accounts=accounts)
        for name, call in (
                ("GhAccounts.read", lambda: accounts.read(counting, "repos/%s/issues/5" % ACME_WEB, ACME_WEB, 5)),
                ("GhAccounts.read, other case", lambda: accounts.read(counting, "repos/ACME/WEB/issues/5", "ACME/WEB", 5)),
                ("read_pr_json", lambda: sb.read_pr_json(engine, ACME_WEB, 5)),
                ("read_ref_state issue", lambda: sb.read_ref_state(engine, ACME_WEB, 5, "issue")),
                ("read_ref_state pr", lambda: sb.read_ref_state(engine, ACME_WEB, 5, "pr")),
                ("the hub's gh_api", lambda: hub.gh_api("repos/%s/issues/5/comments" % ACME_WEB)),
                ("the intent reader", lambda: reader.issue(5, ACME_WEB)),
                ("the hub's child environment (the forwarder start)", lambda: hub.child_env(ACME_WEB)),
                ("the reds zip read", lambda: sb._RedsReader(config, counting, time.time, ACME_WEB).zip("repos/%s/actions/artifacts/1/zip" % ACME_WEB)),
                ("the check review measure and reds make (the same function)", lambda: sb.refuse_excluded(config, ACME_WEB))):
            with self.assertRaises((sb.RepoExcluded, sb.NoticeError, sb.GitHubUnavailable, sb.IntentError), msg=name):
                call()
            self.assertEqual(calls, [], "%s started a process for an excluded repository" % name)
        # U1: a repository that is not excluded still reads, through every one of them
        self.assertEqual(sb.read_ref_state(engine, ACME_API, 5, "issue"), "open")
        self.assertEqual(sb.read_pr_json(engine, ACME_API, 5)["number"], 5)
        self.assertEqual(accounts.read(counting, "repos/%s/issues/5" % ACME_API, ACME_API, 5).returncode, 0)
        hub.gh_api("repos/%s/issues/5/comments" % ACME_API)
        self.assertEqual(len(calls), 4, calls)   # (the 4 reads above; the excluded ones started none)

    def test_the_hub_child_environment_takes_the_config_from_its_accounts_and_no_config_at_all_allows(self):
        config = sb.validate_config({"excluded_repos": [ACME_WEB]})
        accounts = sb.GhAccounts(config, lambda *a, **k: None, time.time)
        with self.assertRaises(sb.GitHubUnavailable):
            sb.GitHubHub.child_env(types.SimpleNamespace(accounts=accounts), ACME_WEB)
        other = types.SimpleNamespace(accounts=types.SimpleNamespace(env_for=lambda repo: None))
        self.assertIsNone(sb.GitHubHub.child_env(other, ACME_WEB), "no config anywhere: the check is skipped, on purpose")
        self.assertIsNone(sb.refuse_excluded(None, ACME_WEB))

    def test_the_intent_repo_itself_being_excluded_is_not_read_either(self):
        calls = []
        reader = sb.IntentReader(GH_BIN, ACME_WEB, lambda argv, **kw: calls.append(argv) or subprocess.CompletedProcess(argv, 0, "{}", ""))
        reader.config = sb.validate_config({"excluded_repos": [ACME_WEB]})
        with self.assertRaises(sb.IntentError):
            reader.issue(5)
        self.assertEqual(calls, [])

    def test_s6_the_warning_never_prints_the_commands_other_arguments(self):
        text = self.load_with(self.write_mapping({"command": ["az", "keyvault", "secret", "show", "--vault-name", "vault-xyz", "--name", "secret-abc"]}))
        self.assertTrue(text)
        for private in ("vault-xyz", "secret-abc", "keyvault", "--vault-name"):
            self.assertNotIn(private, text)
