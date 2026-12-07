"""Test classes moved out of bin/test-switchboard (text unchanged except one path expression, now REPO): cases_61."""
import ast
import json
import os
import re
import stat
import subprocess
import sys
import threading
import time
from support.fake_jev import FakeOpener, JEV_SETTINGS, KEY_VALUE, http_error, jev_reply, noul_answers
from support.loader import SWITCHBOARD, captured, sb, switchboard_source
from support.offline_fakes import ClosingRunner
from support.orders_and_adapters import report
from support.paths import REPO
from support.policy_and_doc_tables import CANARY, DOC_EXAMPLE_LINE
from support.policy_and_import import BUDGET_TEST_MS, LOW, policy_raw_config
from support.service_and_merge import write_lane_hours
from support.wire_fakes import EPOCH, FAKE_HERDR, FAKE_OPENCODE
from test_cases_25 import PolicyCase
from test_cases_27 import PR4Base
from test_cases_43 import BaselineWorld
from unittest import mock


class TestUnreachableToast(PR4Base):
    def close_before_the_recheck(self):
        self.world.engine.herdr.runner = ClosingRunner(self.world.herdr, self.world.panes["platform"])

    def test_a_pane_closed_between_deciding_and_delivering_holds_and_toasts(self):
        self.finish_turn()
        self.world.tick(90)
        self.close_before_the_recheck()
        report = self.world.engine.run_pass()
        self.assertEqual((report["sent"], self.world.admissions("platform")), ([], []))
        (toast,) = self.toasts()
        self.assertIn("platform", toast["title"])
        self.assertIn("nothing sent", toast["body"])
        self.assertIn("recheck", [e["event"] for e in self.world.audit()])
        self.world.tick(5)
        self.world.engine.run_pass()
        self.assertEqual(len(self.toasts()), 1, "later passes hold quietly")

    def test_without_the_recheck_it_is_sent_anyway(self):
        self.finish_turn()
        self.world.tick(90)
        self.close_before_the_recheck()
        os.environ[sb.FAULT_ENV] = "no-recheck"
        self.world.engine.run_pass()
        self.assertEqual(len(self.world.admissions("platform")), 1)
        self.assertEqual(self.toasts(), [])

    def test_a_recheck_that_found_the_agent_busy_again_is_not_a_toast(self):
        self.finish_turn()
        self.world.tick(90)
        self.world.herdr.panes[self.world.panes["platform"]]["status"] = None
        real = self.world.engine.reobserve

        def blocked_now(previous, now):
            fresh, why = real(previous, now)
            fresh.status = "blocked"
            return fresh, why

        with mock.patch.object(self.world.engine, "reobserve", blocked_now):
            self.world.engine.run_pass()
        self.assertEqual(self.toasts(), [])


class TestReminderOutputShowsHowLong(PR4Base):
    """Ask #968: `remind`, `launch --checkpoint` and the brief's CHECKPOINT line each print the time they used as now and, for each reminder, how long from
    now it is and at what clock time, in the same words, built from the stored time. Fake clock (EPOCH) only."""

    def setUp(self):
        super().setUp()
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})

    def remind(self, when):
        with captured() as (out, err):
            code = sb.main(["remind", "platform", when, "--from", "coder", "later"], self.world.route, self.world.clock.now, lambda s: None)
        return code, err.getvalue()

    def checkpoint(self, checkpoint="15m", overdue="40m", brief=None):
        now = self.world.clock.now()
        return sb.set_checkpoint_reminders(self.world.engine, self.world.state, "coder", "platform", 2, None, brief, checkpoint, overdue, now, now)

    def lengths(self, text):
        return re.findall(r"in [0-9a-z ]+?, at [0-9T:Z-]+", text)

    def test_the_three_routes_print_the_same_words_for_a_duration(self):
        want = "in 15 min, at %s" % sb.iso(EPOCH + 900)
        code, err = self.remind("15m")
        self.assertEqual(code, 0, err)
        self.assertIn("(now %s)" % sb.iso(EPOCH), err)
        self.assertEqual(self.lengths(err), [want])
        flags = self.checkpoint("15m", "40m")
        self.assertIn("(now %s)" % sb.iso(EPOCH), flags)
        self.assertEqual(self.lengths(flags), [want, "in 40 min, at %s" % sb.iso(EPOCH + 2400)])
        brief = self.checkpoint(None, None, "ISSUE: x\nCHECKPOINT: Report at 15 minutes (kind working, one line); overdue at 40.\n")
        self.assertEqual(self.lengths(brief), self.lengths(flags), "the exact CHECKPOINT line of the report reads as a duration and prints the same")
        self.assertEqual(len({l for l in self.lengths(err + flags + brief) if l == want}), 1, "one wording across the routes")

    def test_a_clock_time_with_a_zone_prints_the_same_way_and_the_stored_time_is_unchanged(self):
        code, err = self.remind(sb.iso(EPOCH + 900))
        self.assertEqual(code, 0, err)
        self.assertEqual(self.lengths(err), ["in 15 min, at %s" % sb.iso(EPOCH + 900)])
        self.assertEqual(sb.read_reminders(self.world.state)[0]["at"], EPOCH + 900)
        note = self.checkpoint(sb.iso(EPOCH + 900), sb.iso(EPOCH + 2400))
        self.assertEqual(self.lengths(note)[0], "in 15 min, at %s" % sb.iso(EPOCH + 900))

    def test_a_time_beyond_thirty_days_is_still_refused_and_makes_no_reminder(self):
        before = len(sb.read_reminders(self.world.state))
        note = self.checkpoint("31d", "32d")
        self.assertIn("no checkpoint reminders", note)
        self.assertIn("too far out", note)
        self.assertEqual(len(sb.read_reminders(self.world.state)), before)

    def test_the_relative_duration_is_exactly_the_stored_time(self):
        for seconds, words in ((900, "15 min"), (90, "1 min 30 s"), (3725, "1 h 2 min 5 s"), (86400 + 7200, "1 d 2 h"), (45, "45 s")):
            with self.subTest(seconds=seconds):
                self.assertEqual(sb.reminder_when(EPOCH + seconds, EPOCH), "in %s, at %s" % (words, sb.iso(EPOCH + seconds)))
        self.assertEqual(sb.reminder_when(EPOCH - 60, EPOCH), "1 min ago, at %s" % sb.iso(EPOCH - 60))
        code, err = self.remind("90s")
        self.assertIn("in 1 min 30 s, at %s" % sb.iso(EPOCH + 90), err)
        self.assertEqual(sb.read_reminders(self.world.state)[0]["at"] - EPOCH, 90)

    def test_a_failure_while_building_the_line_never_fails_the_command(self):
        with mock.patch.object(sb, "reminder_when", side_effect=RuntimeError("boom")):
            code, err = self.remind("15m")
            note = self.checkpoint("15m", "40m")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(sb.read_reminders(self.world.state)), 3)
        self.assertIn("checkpoint reminders", note)

    def test_the_documentation_shows_the_line_once_and_it_is_the_printed_form(self):
        self.assertEqual(sb.reminder_when(1893596705.0, 1893596705.0 - 900), DOC_EXAMPLE_LINE)
        docs = (REPO / "docs" / "switchboard.md").read_text()
        self.assertEqual(docs.count(DOC_EXAMPLE_LINE), 1)


class TestJudgeToolSecrets(PolicyCase):
    """The OpenRouter key and credential-shaped arguments appear nowhere but the request's Authorization header."""

    def setUp(self):
        super().setUp()
        os.environ["OPENROUTER_API_KEY"] = KEY_VALUE
        body = jev_reply(noul_answers(**dict(LOW, hard_to_reverse=0.9)))
        self.opener = FakeOpener(body)
        self.client = sb.JevClient(dict(JEV_SETTINGS), opener=self.opener)
        self.config = policy_raw_config()
        self.judge = sb.PolicyJudge(self.config, self.world.engine.v2, self.reader, self.client,
                                    sb.AuditLog(self.world.audit_path), self.world.state, self.world.clock.now)

    def everything_written(self):
        text = (self.world.audit_path).read_text()
        for name in (sb.POLICY_VERDICT_FILE, sb.POLICY_CONTEXT_FILE):
            path = self.world.state / name
            text += path.read_text() if path.exists() else ""
        return text

    def decide(self, arguments):
        return self.judge.decide(sb.parse_policy_request(json.dumps(
            {"sessionID": self.coder, "tool": "shell", "arguments": arguments, "outcome": "allow"})))

    def test_the_key_is_sent_only_as_the_authorization_header(self):
        reply = self.decide("git push --force")
        self.assertEqual(reply["outcome"], "ask")
        sent = self.opener.calls[0]
        self.assertEqual(sent["headers"]["Authorization"], "Bearer " + KEY_VALUE)
        self.assertNotIn(KEY_VALUE, json.dumps(sent["body"]))
        self.assertNotIn(KEY_VALUE, json.dumps(reply))
        self.assertNotIn(KEY_VALUE, self.everything_written())

    def test_a_key_or_token_inside_the_command_reaches_neither_jev_nor_a_file_nor_the_reply(self):
        for secret in (KEY_VALUE, "ghp_0123456789abcdefABCDEF", "hunter2hunter2"):
            with self.subTest(secret=secret):
                bare = " -H 'X: %s'" % secret if secret.startswith(("sk-", "ghp_")) else ""  # only prefixed shapes are caught bare
                reply = self.decide("curl -u me:x --password %s --token=%s https://example.test/?auth=%s%s"
                                    % (secret, secret, secret, bare))
                self.assertNotIn(secret, json.dumps(self.opener.calls[-1]["body"]))
                self.assertNotIn(secret, json.dumps(reply))
                self.assertNotIn(secret, self.everything_written())

    def test_a_failing_jev_leaks_nothing_into_the_reply_or_the_audit(self):
        self.opener.reply = http_error(401, ("bad key %s" % KEY_VALUE).encode())
        reply = self.decide("git push")
        self.assertEqual((reply["outcome"], reply["judged"]), ("allow", False))
        self.assertNotIn(KEY_VALUE, json.dumps(reply))
        self.assertNotIn(KEY_VALUE, self.everything_written())

    def test_the_cli_never_has_a_key_in_its_arguments(self):
        # judge-tool takes no options at all: nothing a caller could put a key into.
        parser = sb.build_parser()
        args = parser.parse_args(["judge-tool"])
        self.assertEqual(vars(args), {"action": "judge-tool"})
        with self.assertRaises(SystemExit), captured():
            parser.parse_args(["judge-tool", "--key", "x"])


class TestJudgeSocket(PolicyCase):
    """The daemon holds the key; judge-tool talks to it over $STATE/judge.sock."""

    def sock_path(self):
        return self.world.state / sb.POLICY_SOCKET

    def raw_exchange(self, payload, shutdown=True, timeout=5):
        conn = sb.socket.socket(sb.socket.AF_UNIX, sb.socket.SOCK_STREAM)
        conn.settimeout(timeout)
        with sb.in_directory(self.world.state):
            conn.connect(sb.POLICY_SOCKET)
        try:
            try:
                conn.sendall(payload)
                if shutdown:
                    conn.shutdown(sb.socket.SHUT_WR)
            except OSError:
                pass  # the daemon answered and hung up before it had read everything
            try:
                return sb.read_judge_line(conn, 10 ** 6)
            except ConnectionResetError:
                return b""  # hung up on with unread input: the reply may be lost with the reset
        finally:
            conn.close()

    def test_the_socket_is_private_and_named_in_the_state_directory(self):
        self.assertEqual(stat.S_IMODE(os.stat(str(self.sock_path())).st_mode), 0o600)
        self.assertEqual(os.stat(str(self.sock_path())).st_uid, os.getuid())

    def test_it_is_private_even_under_a_permissive_umask(self):
        self.server.stop()
        before = os.umask(0)
        try:
            server = sb.JudgeServer(self.world.state, lambda text: sb.policy_reply("allow", "x")).start()
        finally:
            os.umask(before)
        self.addCleanup(server.stop)
        self.assertEqual(stat.S_IMODE(os.stat(str(self.sock_path())).st_mode), 0o600)

    def test_one_request_one_reply_per_connection(self):
        raw = self.raw_exchange(json.dumps({"sessionID": self.coder, "tool": "shell", "arguments": "ls",
                                            "outcome": "allow"}).encode())
        self.assertEqual(json.loads(raw)["outcome"], "allow")
        self.assertEqual(raw.count(b"\n"), 1)

    def test_oversize_input_is_refused_and_never_judged(self):
        calls = []
        self.server.handle = lambda text: calls.append(text) or sb.policy_reply("allow", "x")
        raw = self.raw_exchange(b'{"outcome": "ask", "x": "' + b"a" * (sb.POLICY_STDIN_LIMIT + 5000) + b'"}')
        self.assertEqual(calls, [])
        if raw:
            self.assertIn("larger than", json.loads(raw)["reason"])

    def test_a_silent_client_is_dropped_after_the_read_timeout(self):
        with mock.patch.object(sb, "POLICY_READ_SECONDS", 0.2):
            self.server.stop()
            server = sb.JudgeServer(self.world.state, lambda text: sb.policy_reply("allow", "x")).start()
            self.addCleanup(server.stop)
            started = time.monotonic()
            self.assertEqual(self.raw_exchange(b"", shutdown=False, timeout=5), b"")
            self.assertLess(time.monotonic() - started, 3)

    def test_a_stale_socket_file_is_replaced(self):
        self.server.stop()
        self.sock_path().write_text("stale")
        server = sb.JudgeServer(self.world.state, lambda text: sb.policy_reply("deny", "x")).start()
        self.addCleanup(server.stop)
        self.assertEqual(json.loads(self.raw_exchange(b'{"outcome": "deny"}'))["outcome"], "deny")

    def test_stopping_removes_the_socket(self):
        self.server.stop()
        self.assertFalse(self.sock_path().exists())

    def test_a_dead_daemon_yields_the_configured_outcome(self):
        self.server.stop()
        for state in ("missing", "stale"):
            if state == "stale":
                self.sock_path().write_text("not a socket")
            with self.subTest(socket=state):
                reply = self.judge_tool(self.coder, "shell", "git push --force", "ask")
                self.assertEqual((reply["outcome"], reply["judged"]), ("ask", False))
                self.assertIn("not reachable", reply["reason"])
                self.assertIn("configured outcome stands", reply["reason"])

    def test_a_late_daemon_yields_the_configured_outcome_without_waiting_for_it(self):
        release = threading.Event()
        self.addCleanup(release.set)
        self.server.handle = lambda text: release.wait(10) and sb.policy_reply("deny", "late")
        self.configure([{"noul": LOW}], budget_ms=BUDGET_TEST_MS)
        started = time.monotonic()
        reply = self.judge_tool(self.coder, "shell", "x", "ask")
        self.assertLess(time.monotonic() - started, 4)
        self.assertEqual((reply["outcome"], reply["judged"]), ("ask", False))
        self.assertIn("did not answer in time", reply["reason"])

    def test_a_daemon_that_answers_garbage_is_ignored(self):
        for answer in (None, "x", {"outcome": "permit"}, {}):
            with self.subTest(answer=answer):
                self.server.handle = lambda text, answer=answer: answer
                reply = self.judge_tool(self.coder, "shell", "x", "ask")
                self.assertEqual((reply["outcome"], reply["judged"]), ("ask", False))

    def test_the_daemon_judges_with_its_own_key_and_the_client_has_none(self):
        os.environ["OPENROUTER_API_KEY"] = CANARY
        opener = FakeOpener(jev_reply(noul_answers(**dict(LOW, hard_to_reverse=0.9))))
        original = sb.build_jev
        with mock.patch.object(sb, "build_jev", lambda config: sb.JevClient(dict(JEV_SETTINGS), opener=opener)):
            reply = self.judge_tool(self.coder, "shell", "git push --force", "allow")
        self.assertEqual(reply["outcome"], "ask")
        self.assertEqual(opener.calls[0]["headers"]["Authorization"], "Bearer " + CANARY)
        self.assertIsNotNone(original)

    def test_judge_tool_reads_no_environment_variable_and_never_names_jev(self):
        source = switchboard_source()
        tree = ast.parse(source)
        wanted = {"cmd_judge_tool", "ask_judge_daemon", "never_looser", "read_judge_line", "parse_policy_request",
                  "policy_unjudged_reason", "policy_reply", "_guess_configured"}
        found = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name in wanted}
        self.assertEqual(set(found), wanted)
        for name, node in found.items():
            names = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)} | \
                {n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)}
            strings = {n.value for n in ast.walk(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
            with self.subTest(function=name):
                self.assertEqual(sorted(names & {"environ", "getenv", "environb", "key_env", "JevClient", "build_jev",
                                                 "ReplayJev", "decide", "build_policy_judge", "PolicyJudge"}), [])
                self.assertFalse([s for s in strings if "OPENROUTER" in s or "key_env" in s])

    def test_run_as_a_real_process_with_a_canary_in_its_environment_the_canary_goes_nowhere(self):
        self.server.stop()  # no daemon: the real process falls back, and must not have used the canary at all
        env = dict(os.environ, OPENROUTER_API_KEY=CANARY)
        done = subprocess.run([sys.executable, "-B", str(SWITCHBOARD), "judge-tool"], capture_output=True, text=True,
                              env=env, input=json.dumps({"sessionID": self.coder, "tool": "shell",
                                                         "arguments": "echo " + CANARY, "outcome": "ask"}))
        self.assertEqual(done.returncode, 0, done.stderr)
        reply = json.loads(done.stdout)
        self.assertEqual((reply["outcome"], reply["judged"]), ("ask", False))
        everything = done.stdout + done.stderr + (self.world.audit_path.read_text() if self.world.audit_path.exists() else "")
        for path in self.world.state.iterdir():
            if path.is_file():
                everything += path.read_text(errors="replace")
        self.assertNotIn(CANARY, everything.replace("echo " + CANARY, ""), "only the command the caller itself sent may contain it")
        self.assertNotIn(CANARY, done.stdout + done.stderr)

    def test_the_cli_run_starts_the_socket_only_when_the_judge_is_enabled(self):
        self.server.stop()
        config = sb.load_config()
        started = sb.start_judge_server(config, self.world.state, self.route, self.world.clock.now)
        self.addCleanup(started.stop)
        self.assertTrue(self.sock_path().exists())
        started.stop()
        self.configure(enabled=False)
        self.assertIsNone(sb.start_judge_server(sb.load_config(), self.world.state, self.route, self.world.clock.now))
        self.assertFalse(self.sock_path().exists())


class TestBudgetNotice(BaselineWorld):
    """#949: `budget-notice --account A` builds the one message itself (the budget, the ranking and the words come from the daemon's records) and sends it to the top
    spender's orchestrator once an hour."""

    ACCOUNT = "acme-a"

    def low(self, remaining=500, limit=5000, at=None):
        now = self.world.clock.now() if at is None else at
        (self.world.state / "github-usage.json").write_text(json.dumps({"v": 1, "at": now, "accounts": {self.ACCOUNT: {"used": limit - remaining, "remaining": remaining, "limit": limit, "reset": now + 900}}}))

    def hours(self, lanes):
        write_lane_hours(self.world.state, lanes, int(self.world.clock.now()) // 3600 * 3600)

    def told(self):
        return [r for r in sb.read_reminders(str(self.world.state)) if "Low GitHub budget" in r["text"]]

    def test_s2_the_top_spenders_orchestrator_gets_one_message_with_the_agent_and_the_numbers_and_a_second_call_sends_none(self):
        self.add_worker("w-top")
        self.add_worker("w-quiet")
        self.low()
        self.hours({"w-top": {self.ACCOUNT: {"api issues/#": 80}}, "w-quiet": {self.ACCOUNT: {"api issues/#": 20}}, "daemon": {self.ACCOUNT: {"api issues/#": 900}}})
        first = self.cmd("you", "budget-notice", "--account", self.ACCOUNT)
        self.assertEqual(first["code"], 0, first["err"])
        self.assertIn("told", first["out"], first)
        (item,) = self.told()
        self.assertEqual(item["to"], "api-orch", "the orchestrator the top spender reports to")
        for part in ("acme-a", "500 of 5000", "w-top (80 of 100 agent calls, 80%)", "nothing is refused", "there is no cap", "wait a few seconds"):
            self.assertIn(part, item["text"])
        self.assertNotIn("w-quiet", item["text"])
        again = self.cmd("you", "budget-notice", "--account", self.ACCOUNT)
        self.assertEqual((again["code"], len(self.told())), (0, 1), "one message an hour per account")
        self.assertIn("already went", again["out"])

    def test_s2_a_top_spender_with_no_orchestrator_tells_the_chief_of_staff_and_one_nobody_runs_tells_nobody(self):
        self.low()
        self.hours({"ghost": {self.ACCOUNT: {"api issues/#": 5}}})
        done = self.cmd("you", "budget-notice", "--account", self.ACCOUNT)
        self.assertEqual((done["code"], len(self.told())), (0, 1))
        self.assertEqual(self.told()[0]["to"], "cos")

    def test_s2_not_low_a_stale_reading_no_record_or_another_account_send_nothing_and_a_made_up_account_cannot_invent_one(self):
        self.add_worker("w-top")
        self.hours({"w-top": {self.ACCOUNT: {"api issues/#": 5}}})
        self.low(remaining=3000)
        self.assertEqual(self.cmd("you", "budget-notice", "--account", self.ACCOUNT)["code"], 0)
        self.low(at=self.world.clock.now() - 3600)
        self.assertEqual(self.cmd("you", "budget-notice", "--account", self.ACCOUNT)["code"], 0)
        self.low()
        self.assertEqual(self.cmd("you", "budget-notice", "--account", "some-other-account")["code"], 0)
        self.hours({})
        self.assertEqual(self.cmd("you", "budget-notice", "--account", self.ACCOUNT)["code"], 0)
        self.assertEqual(self.told(), [])
        self.assertFalse((self.world.state / "gh-low-told").exists() and os.listdir(str(self.world.state / "gh-low-told")), "nothing was claimed")

    def test_s8_the_message_and_the_claim_carry_only_the_account_the_agent_and_numbers(self):
        self.add_worker("w-top")
        self.low()
        self.hours({"w-top": {self.ACCOUNT: {"api issues/#": 7}}})
        self.cmd("you", "budget-notice", "--account", self.ACCOUNT)
        (item,) = self.told()
        files = [(self.world.state / "gh-low-told" / n).read_text() for n in os.listdir(str(self.world.state / "gh-low-told"))]
        blob = item["text"] + " " + " ".join(files)
        for forbidden in (r"ghp_[A-Za-z0-9]{6,}", r"gho_[A-Za-z0-9]{6,}", r"github_pat_", r"acme/[a-z-]+#?\d*", r"--body", r"Bearer "):
            self.assertIsNone(re.search(forbidden, blob), forbidden)
        self.assertEqual(files, ["1"])

    def test_s9_the_shim_change_is_held_for_the_owner_as_a_credentials_path(self):
        paths = sb.impact_floor.load_matrix()["owner_hold"]["top_tier_paths"]
        self.assertTrue(sb.impact_floor.matches("shims/gh", paths["credentials"]), "shims/gh is a top-tier credentials path: its pull request holds for the owner")
