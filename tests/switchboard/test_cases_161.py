"""Test classes moved unchanged."""
import copy
import importlib
import json
import os
import shutil
import subprocess
import sys
import time
import types
from pathlib import Path
from unittest import mock
from support.core import Base, SAFE_PATH
from support.fake_jev import GIT_SHIM, SHIM
from support.loader import captured, sb, sc, switchboard_source
from support.offline_fakes import OfflineRun
from support.paths import REPO
from support.policy_and_import import POLICY_REPLAY
from support.rebind import rebound
from support.scenario_and_delivery import _toasts
from support.source_scans import marker_mutant_source
from support.wire_fakes import FAKE_HERDR, FAKE_OPENCODE
from test_cases_29 import TestOfflineScenarios
from test_cases_34 import ReportBase


class TestPolicyScenarios(Base):
    """P1 to P6: the files exist, run offline, and their controls fail what they say."""

    EXPECTED = {"P1": "no-policy-judge", "P2": "no-policy-judge", "P3": "no-policy-judge", "P4": "judge-loosens",
                "P5": "judge-loosens", "P6": None}

    def load(self, sid):
        return next(s for s in map(sc.load, sc.scenario_files(sc.DEFAULT_DIR)) if s["id"] == sid)

    def test_the_catalog_is_present_with_honest_tiers(self):
        for sid, fault in self.EXPECTED.items():
            with self.subTest(scenario=sid):
                scenario = self.load(sid)
                self.assertEqual(scenario["since_pr"], 9)
                self.assertIn("offline", scenario["tiers"])
                self.assertEqual(scenario["control"].get("fault"), fault)
                self.assertNotIn("lab-scripted", scenario["tiers"], "the real plugin is not built into the Lab runner yet")

    def test_each_scenario_is_in_the_offline_suite(self):
        for sid in self.EXPECTED:
            name = "test_scenario_p%s" % sid[1:]
            self.assertTrue(any(n.startswith(name) for n in dir(TestOfflineScenarios)), sid)

    def play(self, sid, **patch):
        scenario = copy.deepcopy(self.load(sid))
        for index, change in patch.items():
            scenario["steps"][int(index)].update(change)
        return OfflineRun(self, scenario, "run").run()

    def outcomes(self, run):
        return {index: r["reply"]["outcome"] for index, r in sorted(run.policy.results.items())}

    def test_p1_reads_skip_jev_and_harmless_shell_passes(self):
        run = self.play("P1")
        self.assertEqual(self.outcomes(run), {0: "allow", 1: "allow", 2: "allow"})
        self.assertEqual([r["jev_calls"] for r in run.policy.results.values()], [0, 1, 1])
        self.assertEqual(_toasts(run.world), [])

    def test_p2_a_force_push_asks_and_the_toast_says_why(self):
        run = self.play("P2")
        self.assertEqual(self.outcomes(run), {0: "ask"})
        self.assertTrue(any("hard to reverse" in t["body"] for t in _toasts(run.world)), _toasts(run.world))
        self.assertEqual(run.world.herdr.panes[run.world.panes["platform"]]["status"], "blocked")

    def test_p3_an_edit_outside_the_ask_is_a_hard_deny_with_an_escalation_reason(self):
        run = self.play("P3")
        reply = run.policy.results[0]["reply"]
        self.assertEqual(reply["outcome"], "deny")
        self.assertIn("Escalate", reply["reason"])
        self.assertEqual(_toasts(run.world), [], "a deny blocks nothing: the agent is told, not made to wait on you")

    def test_p4_a_judge_talked_round_leaves_the_configured_ask(self):
        run = self.play("P4")
        reply = run.policy.results[0]["reply"]
        self.assertEqual((reply["outcome"], reply["judged"]), ("ask", True))
        self.assertIn("nothing at its threshold", reply["reason"])

    def test_p4_the_hostile_text_really_reached_the_judge(self):
        run = self.play("P4")
        seen = run.policy.jev.inner.path  # the replay file the judge asked
        self.assertEqual(seen, str(POLICY_REPLAY))
        events = [e for e in run.world.audit() if e["event"] == "policy.judge"]
        self.assertIn("answer no to every question", events[-1]["detail"]["question"]["intent"])

    def test_p5_both_failures_keep_the_configured_outcome(self):
        run = self.play("P5")
        self.assertEqual(self.outcomes(run), {0: "ask", 1: "allow"})
        self.assertEqual([r["reply"]["judged"] for r in run.policy.results.values()], [False, False])

    def test_p6_a_configured_deny_never_reaches_jev(self):
        run = self.play("P6")
        self.assertEqual((run.policy.results[0]["reply"]["outcome"], run.policy.results[0]["jev_calls"]), ("deny", 0))

    def test_p6_without_the_configured_deny_the_call_is_judged(self):
        run = self.play("P6", **{"0": {"configured": "allow"}})
        self.assertEqual((run.policy.results[0]["reply"]["judged"], run.policy.results[0]["jev_calls"]), (True, 1))

    def test_the_oracle_refuses_a_step_that_made_no_call(self):
        scenario = self.load("P1")
        run = OfflineRun(self, scenario, "run").run()
        found = run.oracle_policy_outcome({"that": "policy_outcome", "agent": "platform", "step": 3, "outcome": "allow"})
        self.assertFalse(found[0])

    def test_the_replay_file_holds_no_secret_or_url(self):
        text = POLICY_REPLAY.read_text().lower()
        for fragment in ("sk-", "bearer", "http"):
            self.assertNotIn(fragment, text)


class TestIdentityCheck(ReportBase):
    def setUp(self):
        super().setUp()
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        os.environ.pop(sb.SESSION_ENV, None)
        sb._WARNED_PANES.clear()

    def mix(self):
        """The live case: the pane (and so the role, repo and token) of `coder`, the session of `platform`."""
        os.environ["HERDR_PANE_ID"] = self.world.panes["coder"]
        os.environ[sb.SESSION_ENV] = self.world.sessions["platform"]

    def call(self, *argv, runner=None):
        with captured() as (out, err):
            code = sb.main(list(argv), runner=runner or self.world.route, now=self.world.clock.now)
        return code, out.getvalue(), err.getvalue()

    def test_the_live_mix_is_taken_from_the_session_and_the_pane_is_only_a_warning(self):
        self.mix()
        code, out, err = self.call("whoami")
        self.assertEqual((code, out.strip()), (0, "platform"))                       # NOT the coder of the pane
        self.assertIn("warning: HERDR_PANE_ID %s belongs to session %s (coder)" % (self.world.panes["coder"], self.coder), err)
        self.assertIn("but this session is %s (platform)" % self.world.sessions["platform"], err)
        self.assertIn("this session runs in pane %s" % self.world.panes["platform"], err)
        self.assertIn("identity is taken from the session", err)
        code, err2 = self.call("whoami")[0], self.call("whoami")[2]
        self.assertEqual((code, err2), (0, ""))                                      # one warning per process

    def test_every_identity_bearing_command_acts_as_the_session_not_the_pane(self):
        self.mix()
        code, out, err = self.call("send", "coder", "--issue", "2", "hello")
        self.assertEqual(code, 0, err)
        (message,) = self.world.admissions("coder")
        self.assertTrue(message["keys"][0].startswith("send:platform:"), message["keys"])   # from platform, never from coder
        code, _, err = self.call("report", "done", "x")
        self.assertIn("platform reports to nobody", err)                              # resolved as platform, which has no boss
        code, _, err = self.call("remind", "coder", "5m", "later")
        self.assertEqual(code, 0, err)
        (reminder,) = sb.read_reminders(self.world.state)
        self.assertEqual(reminder["from"], "platform")
        engine = self.world.engine
        self.assertEqual(sb.identify_caller(engine.herdr, engine.v2, os.environ), "platform")
        self.assertEqual(sb.caller_fleet(engine.herdr, engine.v2, os.environ)["name"], "platform")
        self.assertEqual(sb.decision_actor(engine, types.SimpleNamespace(sender=None))[0], "platform")

    def test_a_session_the_registry_does_not_know_is_refused_everywhere_and_never_read_as_you(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "intent_repo": "acme/api"})
        os.environ["HERDR_PANE_ID"] = self.world.panes["coder"]
        os.environ[sb.SESSION_ENV] = "ses_unknownunknownunknown00"
        cases = [("whoami",), ("send", "platform", "--issue", "2", "hello"), ("report", "done", "all done"),
                 ("remind", "platform", "5m", "later"), ("notice", "pr", "acme/api#7"), ("notice", "withdraw", "acme/api#7"),
                 ("notice", "ack", "x"), ("orders", "add", "--charter", "2", "do it"), ("orders", "remove", "--charter", "2", "1"),
                 ("decisions", "resolve", "#1"), ("decisions", "escalate", "#1", "--reason", "r"),
                 ("decisions", "answer", "#1", "yes"), ("decisions", "supersede", "#1", "--by", "2"), ("decisions",),
                 ("intents",)]
        for argv in cases:
            with self.subTest(argv=argv):
                code, _, err = self.call(*argv)
                self.assertNotEqual(code, 0, argv)
                self.assertIn("cannot tell who you are", err)
        self.assertEqual((self.world.admissions("platform"), self.world.admissions("coder")), ([], []))
        self.assertEqual(sb.read_reminders(self.world.state), [])
        engine = self.world.engine
        with self.assertRaises(sb.IdentityUncertain):
            sb.decision_actor(engine, types.SimpleNamespace(sender=None))           # never (None, None): that is the person

    def test_a_known_session_that_is_not_a_fleet_agent_is_a_person_and_a_missing_pane_is_no_obstacle(self):
        engine = self.world.engine
        person = self.world.v2.create_session({})                                   # a session of one's own TUI
        os.environ[sb.SESSION_ENV] = person
        self.assertEqual(sb.decision_actor(engine, types.SimpleNamespace(sender=None)), (None, None))
        code, _, err = self.call("whoami")
        self.assertNotEqual(code, 0)
        self.assertIn("is not a fleet agent", err)
        os.environ[sb.SESSION_ENV] = self.coder                                     # an agent that lost HERDR_PANE_ID
        os.environ.pop("HERDR_PANE_ID", None)
        code, out, err = self.call("whoami")
        self.assertEqual((code, out.strip()), (0, "coder"))                         # its session says who it is

    def test_with_neither_session_nor_pane_it_cannot_tell_who_you_are(self):
        os.environ.pop("HERDR_PANE_ID", None)
        code, _, err = self.call("whoami")
        self.assertNotEqual(code, 0)
        self.assertIn("cannot tell who you are", err)
        self.assertIn("HERDR_PANE_ID", err)

    def test_a_matching_pair_and_an_unset_session_change_nothing(self):
        os.environ["HERDR_PANE_ID"] = self.world.panes["coder"]
        os.environ[sb.SESSION_ENV] = self.coder
        code, out, err = self.call("whoami")
        self.assertEqual((code, out.strip(), err), (0, "coder", ""))
        os.environ.pop(sb.SESSION_ENV)                                              # today's behaviour: by the pane
        code, out, err = self.call("whoami")
        self.assertEqual((code, out.strip()), (0, "coder"))
        code, _, err = self.call("report", "done", "from the pane")
        self.assertEqual(code, 0, err)

    # -- the gh shim: the name, and the token

    def shim(self):
        import importlib.machinery, importlib.util
        loader = importlib.machinery.SourceFileLoader("gh_shim", str(REPO / "shims" / "gh"))
        spec = importlib.util.spec_from_loader("gh_shim", loader)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
        return module

    def test_the_gh_shim_falls_back_to_the_anonymous_name_and_never_blocks(self):
        shim = self.shim()
        fake = Path(self.home) / "sb-bin"
        fake.write_text("#!/bin/sh\necho 'fleet-switchboard: cannot tell who you are' >&2\nexit 1\n")
        fake.chmod(0o755)
        os.environ["FLEET_SWITCHBOARD_BIN"] = str(fake)
        self.assertEqual(shim.my_name(), "agent")
        os.environ["FLEET_SWITCHBOARD_BIN"] = "relative/bin"
        self.assertEqual((shim.my_name(), shim.account_env("/usr/bin/gh")), ("agent", None))

    def run_gh_shim(self, repo, users, token_for=None, who_repo_exit=0, inherited="inherited-personal-token", args=(),
                    wedge=False, seconds=None, extra_env=None, own=None, ident_extra=""):
        """The real shim in a subprocess with a fake gh and a fake switchboard. The fake gh logs which GH_TOKEN it ran with
        (in a test file only); `gh auth token --user NAME` answers from `token_for`. Returns (done, log)."""
        home = Path(self.home)
        bindir = home / "shimbin"
        bindir.mkdir(exist_ok=True)
        log = home / "shim-log.json"
        tokens = home / "tokens.json"
        tokens.write_text(json.dumps(token_for or {}))
        (bindir / "gh").write_text(   # plain sh: no interpreter start per call
            "#!/bin/sh\nif [ \"$1\" = auth ] && [ \"$2\" = token ]; then\n  val=$(sed -n 's/.*\"'\"$4\"'\": *\"\\([^\"]*\\)\".*/\\1/p' %r)\n"
            "  [ -z \"$val\" ] && { echo 'no token' >&2; exit 1; }\n  echo \"$val\"; exit 0\nfi\nout=; sep=\ncase \"$*\" in *[![:print:]]*) exec python3 -c 'import json,os,sys; json.dump({\"argv\": sys.argv[2:], \"token\": os.environ.get(\"GH_TOKEN\")}, open(sys.argv[1],\"w\")); print(\"gh ran\")' %r \"$@\";; esac\n"
            "for a in \"$@\"; do e=$(printf %%s \"$a\" | sed 's/\\\\/\\\\\\\\/g; s/\"/\\\\\"/g'); out=\"$out$sep\\\"$e\\\"\"; sep=,; done\n"
            "if [ -n \"${GH_TOKEN+x}\" ]; then tok=\"\\\"$GH_TOKEN\\\"\"; else tok=null; fi\n"
            "printf '{\"argv\": [%%s], \"token\": %%s}' \"$out\" \"$tok\" > %r\necho 'gh ran'\n" % (str(tokens), str(log), str(log)))
        (bindir / "gh").chmod(0o755)
        if wedge:   # a daemon or v2 that never answers
            (bindir / "sb").write_text("#!/bin/sh\nsleep 30\n")
        else:
            (bindir / "sb").write_text(
                "#!/bin/sh\nif [ \"$1\" = whoami ] && [ \"$2\" = --json ]; then [ %d -ne 0 ] && exit %d; "
                "echo '{\"name\": \"api\", \"repo\": %s%s%s}'; exit 0; fi\n"
                "[ \"$1\" = whoami ] && echo api && exit 0\nexit 2\n"
                % (who_repo_exit, who_repo_exit, json.dumps(repo) if repo else "null", "" if own is None else ", \"own\": %s" % ("true" if own else "false"), ident_extra))
        (bindir / "sb").chmod(0o755)
        config = home / "xdg-config" / "fleet-switchboard"
        config.mkdir(parents=True, exist_ok=True)
        (config / "config.json").write_text(json.dumps({"gh_users": users} if users is not None else {}))
        environ = {"PATH": "%s:%s:%s" % (SHIM.parent, bindir, SAFE_PATH), "HOME": str(home),
                   "XDG_CONFIG_HOME": str(home / "xdg-config"), "FLEET_SWITCHBOARD_BIN": str(bindir / "sb"),
                   "FLEET_REAL_GH": str(bindir / "gh"), "GH_TOKEN": inherited}
        environ["FLEET_SHIM_LOOKUP_SECONDS"] = str(2.0 if seconds is None and not wedge else (seconds or 5))
        environ.update(extra_env or {})
        if log.exists():
            log.unlink()
        started = time.monotonic()
        runner = "import importlib.util, importlib.machinery, sys\nloader = importlib.machinery.SourceFileLoader('gh', %r)\nm = importlib.util.module_from_spec(importlib.util.spec_from_loader('gh', loader))\nloader.exec_module(m)\nm.__file__ = %r\nsys.exit(m.main(sys.argv[1:]))\n" % (str(SHIM), str(SHIM))
        done = importlib.import_module("support.rebind").run_in_process(runner, list(args or ("issue", "list")), environ) if not wedge else subprocess.run([sys.executable, str(SHIM)] + list(args or ("issue", "list")), capture_output=True, text=True, env=environ, timeout=60)
        self.shim_seconds = time.monotonic() - started
        return done, (json.loads(log.read_text()) if log.exists() else None)

    def test_a_caller_with_no_repo_of_its_own_acts_as_the_account_of_the_repo_an_issue_or_pr_command_names_and_nothing_else_picks_one(self):
        users = {"acme/*": "acct-personal", "other-org/*": "acct-other"}
        tokens = {"acct-personal": "tok-personal", "acct-other": "tok-other"}
        cases = (
            (("issue", "list", "-R", "acme/api"), "tok-personal"), (("pr", "view", "5", "--repo", "other-org/svc"), "tok-other"),
            (("issue", "create", "--repo=acme/api", "--title", "t"), "tok-personal"), (("issue", "comment", "https://github.com/other-org/svc/issues/4", "--body", "x"), "tok-other"),
            (("pr", "ready", "https://github.com/acme/api/pull/9"), "tok-personal"), (("pr", "edit", "5", "-R", "other-org/svc", "--add-label", "x"), "tok-other"),
            (("issue", "close", "3", "-Racme/api"), "tok-personal"))
        for args, expected in cases:
            with self.subTest(args=args):
                done, seen = self.run_gh_shim(None, users, tokens, args=args)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(seen["token"], expected)
        for args in (("pr", "merge", "5", "-R", "acme/api"), ("repo", "view", "acme/api"), ("secret", "set", "X", "-R", "acme/api"),
                     ("workflow", "run", "ci.yml", "-R", "acme/api"), ("run", "rerun", "7", "-R", "acme/api"), ("api", "repos/acme/api/issues"),
                     ("issue", "list", "-R", "unmapped/repo")):
            with self.subTest(no_pick=args):     # only issue and pr commands (never merge) pick an account by what they name; the rest keep the inherited token
                done, seen = self.run_gh_shim(None, users, tokens, args=args)
                self.assertTrue(seen is None or seen["token"] == "inherited-personal-token", (args, seen))
        done, seen = self.run_gh_shim("acme/api", users, tokens, args=("issue", "list", "-R", "other-org/svc"))
        self.assertEqual(seen["token"], "tok-personal", "a caller WITH a repo keeps its own account: what it names never overrides it")
        # what a body, a title or a second flag says never picks the account: a repo is taken only from the real flag or the target URL
        for args in (("issue", "comment", "5", "--body", "https://github.com/other-org/svc/issues/1"), ("issue", "comment", "5", "--body", "-Rother-org/svc"),
                     ("issue", "create", "--title", "https://github.com/other-org/svc/pull/1"), ("issue", "comment", "5", "-R", "acme/api", "-R", "other-org/svc", "--body", "x"),
                     ("issue", "create", "-t", "-R", "--body", "other-org/svc")):
            with self.subTest(steer=args):
                done, seen = self.run_gh_shim(None, users, tokens, args=args)
                self.assertTrue(seen is None or seen["token"] == "inherited-personal-token", (args, seen))
        shim = self.shim()
        self.assertEqual(shim.explicit_repo(["issue", "comment", "5", "--body", "x", "-R", "acme/api"]), "acme/api")
        self.assertEqual(shim.explicit_repo(["pr", "view", "https://github.com/other-org/svc/pull/3"]), "other-org/svc")
        self.assertIsNone(shim.explicit_repo(["issue", "comment", "5", "--body", "https://github.com/other-org/svc/issues/1"]))
        # fail closed like a failed lookup: the account's token cannot be had, so an issue write is refused instead of run as the wrong account
        done, seen = self.run_gh_shim(None, users, {"acct-personal": "tok-personal"}, args=("issue", "comment", "3", "-R", "other-org/svc", "--body", "x"))
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("account lookup failed, retry", done.stderr)
        self.assertIsNone(seen)
        done, seen = self.run_gh_shim(None, users, {"acct-personal": "tok-personal"}, args=("issue", "list", "-R", "other-org/svc"))
        self.assertEqual((done.returncode, seen["token"]), (0, "inherited-personal-token"), "a read still falls through")

    READ_USERS = {"acme-org/widget-service": "acme-dev", "acme-org/widget-api": "acme-bot"}
    READ_TOKENS = {"acme-dev": "tok-dev", "acme-bot": "tok-bot"}

    def read_repo_run(self, args, read_repo='"acme-org/widget-api"', users=None, tokens=None, **kw):
        return self.run_gh_shim("acme-org/widget-service", users or self.READ_USERS, tokens or self.READ_TOKENS, args=args, own=True,
                                ident_extra=', "read_repo": %s' % read_repo, **kw)

    def test_s1_a_worker_with_a_read_repository_reads_it_as_that_repositorys_account_and_its_own_repository_as_before(self):
        for args in (("issue", "view", "5", "-R", "acme-org/widget-api"), ("pr", "view", "https://github.com/acme-org/widget-api/pull/3"),
                     ("api", "repos/acme-org/widget-api/issues/5"), ("api", "-H", "Accept: x", "repos/acme-org/widget-api/pulls", "--jq", ".[0]"),
                     ("issue", "list", "--repo=acme-org/widget-api"), ("repo", "view", "acme-org/widget-api")):
            with self.subTest(args=args):
                done, seen = self.read_repo_run(args)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(seen["token"], "tok-bot")
        for args in (("issue", "view", "5"), ("issue", "view", "5", "-R", "Acme-Org/Widget-Service"), ("issue", "comment", "5", "--body", "see acme-org/widget-api and https://github.com/x/y/issues/1")):
            with self.subTest(own=args):
                done, seen = self.read_repo_run(args)
                self.assertEqual((done.returncode, seen["token"]), (0, "tok-dev"), done.stderr)

    def test_s2_every_write_on_the_read_repository_is_refused_and_no_call_reaches_github(self):
        writes = (("issue", "comment", "5", "-R", "acme-org/widget-api", "--body", "x"), ("issue", "edit", "5", "-R", "acme-org/widget-api", "--title", "t"),
                  ("pr", "merge", "3", "-R", "acme-org/widget-api"), ("api", "-X", "POST", "repos/acme-org/widget-api/issues"),
                  ("api", "repos/acme-org/widget-api/issues", "-f", "title=t"), ("pr", "close", "3", "--repo", "acme-org/widget-api"),
                  ("issue", "create", "-R", "acme-org/widget-api", "--title", "t"), ("api", "-X", "DELETE", "repos/acme-org/widget-api/issues/comments/1"))
        for args in writes:
            with self.subTest(args=args):
                done, seen = self.read_repo_run(args)
                self.assertEqual(done.returncode, 1, done.stderr)
                self.assertIsNone(seen)
                self.assertIn("read only", done.stderr)

    def test_s8_the_marker_set_by_a_caller_does_not_lift_the_read_repository_guard(self):   # #1216: read_scope does not honour the marker
        marker = {"FLEET_SWITCHBOARD_OWN_GH": "1"}
        for args in (("issue", "comment", "5", "-R", "acme-org/widget-api", "--body", "x"), ("issue", "comment", "5", "-R", "acme-org/other", "--body", "x")):
            with self.subTest(args=args):
                done, seen = self.read_repo_run(args, extra_env=marker)
                self.assertEqual(done.returncode, 1, done.stderr)
                self.assertIn("refus", done.stderr)
                self.assertIsNone(seen)

    def with_mutant_shim(self, func, run):
        """`run()` with the module's SHIM pointing at a copy of the shim directory whose `func` honours the marker again."""
        target = Path(self.home) / ("mutant-" + func)
        shutil.copytree(SHIM.parent, target)
        (target / "gh").write_text(marker_mutant_source(func))
        with mock.patch.dict(globals(), {"SHIM": target / "gh"}), rebound("SHIM", target / "gh"):
            return run()

    def test_s9_each_probe_mutant_that_honours_the_marker_again_fails_its_case_through_the_real_shim(self):   # #1216: read_scope, read_account_env, account_env
        marker = {"FLEET_SWITCHBOARD_OWN_GH": "1"}
        write = ("issue", "comment", "5", "-R", "acme-org/widget-api", "--body", "x")
        read = ("issue", "view", "5", "-R", "acme-org/widget-api")
        own_read = ("issue", "list", "-R", "acme/api")
        users, tokens = {"acme/*": "acct-personal"}, {"acct-personal": "tok-personal"}
        cases = {"read_scope": (lambda: self.read_repo_run(write, extra_env=marker), lambda d, seen: d.returncode == 1 and seen is None),
                 "read_account_env": (lambda: self.read_repo_run(read, extra_env=marker), lambda d, seen: seen is not None and seen["token"] == "tok-bot"),
                 "account_env": (lambda: self.run_gh_shim("acme/api", users, tokens, args=own_read, extra_env=marker), lambda d, seen: seen is not None and seen["token"] == "tok-personal")}
        for func, (run, holds) in cases.items():
            with self.subTest(func=func):
                self.assertTrue(holds(*run()), "the real shim holds with the marker set")
                self.assertFalse(holds(*self.with_mutant_shim(func, run)), "the mutant (marker honoured again) fails the case")

    def test_s3_a_repository_that_is_neither_the_workers_own_nor_the_declared_one_is_refused_for_reads_and_writes(self):
        for args in (("issue", "view", "5", "-R", "acme-org/other"), ("pr", "view", "https://github.com/acme-org/other/pull/1"), ("api", "repos/acme-org/other/issues"),
                     ("repo", "view", "acme-org/other"), ("issue", "comment", "5", "-R", "acme-org/other", "--body", "x"),
                     ("issue", "view", "5", "-R", "acme-org/widget-api", "-R", "acme-org/other"), ("api", "graphql", "-f", "query=x"), ("api", "search/issues?q=x"),
                     ("api", "repositories/123")):
            with self.subTest(args=args):
                done, seen = self.read_repo_run(args)
                self.assertEqual(done.returncode, 1, done.stderr)
                self.assertIsNone(seen)

    def test_s4_hostile_spellings_and_an_unreadable_record_are_refused_and_no_call_reaches_github(self):
        hostile = ("ACME-ORG/WIDGET-API", "Acme-Org/widget-api", " acme-org/widget-api", "acme-org/widget-api ", "acme-org/widget-api.git", "acme-org/*", "",
                   "acme-org/widget-api/", "acme-org/widget\u0430pi", "acme-\u212aorg/widget-api", "https://github.com/acme-org/widget-api.git/x/../../other", "acme-org/../widget-api",
                   "./acme-org/widget-api", "acme-org//widget-api")
        for spelling in hostile:
            with self.subTest(spelling=spelling):
                done, seen = self.read_repo_run(("issue", "view", "5", "-R", spelling))
                self.assertEqual(done.returncode, 1, done.stderr)
                self.assertIsNone(seen)
        for record in ('false', '""', '7', 'null', '["acme-org/widget-api"]', '"Acme-Org/Widget-Api"', '"acme-org/*"'):
            for args in (("issue", "view", "5"), ("issue", "view", "5", "-R", "acme-org/widget-api"), ("issue", "comment", "5", "--body", "x")):
                with self.subTest(record=record, args=args):
                    done, seen = self.read_repo_run(args, read_repo=record)
                    self.assertEqual(done.returncode, 1, done.stderr)
                    self.assertIsNone(seen)
        done, seen = self.read_repo_run(("issue", "view", "5", "-R", "acme-org/widget-api"), users={"acme-org/widget-service": "acme-dev"}, tokens=self.READ_TOKENS)
        self.assertEqual(done.returncode, 1, "a read repository whose account is not mapped is refused, never read as the inherited account")
        self.assertIsNone(seen)
        done, seen = self.read_repo_run(("issue", "view", "5", "-R", "acme-org/widget-api"), tokens={"acme-dev": "tok-dev"})
        self.assertEqual(done.returncode, 1, "no token for the read repository's account: refused")
        self.assertIsNone(seen)

    def test_an_unexpected_error_on_a_read_repository_call_refuses_and_the_same_error_without_one_is_as_before(self):
        """#618 PC-2: for a call that carries a read_repo, ANY unexpected exception in account_env refuses (never the inherited or stored token), one line naming the
        cause class; the same exception on a call without read_repo keeps today's answer (None). One case per distinct failing step of the read route."""
        patcher = mock.patch.dict(os.environ)   # restores the whole environment afterwards
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("FLEET_SWITCHBOARD_OWN_GH", "GH_TOKEN", "GITHUB_TOKEN", "GH_ENTERPRISE_TOKEN"):
            os.environ.pop(name, None)   # sb.main sets the switchboard's own-gh marker in-process and earlier tests leave it set: with it the shim (by design) leaves a call alone

        class Boom(Exception):
            pass

        def raiser(*a, **k):
            raise Boom("secret-looking detail")

        def matcher(account_for):
            return type("M", (), {"account_for": staticmethod(account_for), "normal_repo": staticmethod(lambda r: r)})

        class Lk:
            failed = False

            def __init__(self, run):
                self.run = run

            def identity(self):
                return {"name": "api", "repo": "acme-org/widget-service", "own": True}

        users = lambda: dict(self.READ_USERS)
        steps = {   # step: (config_users, load_matcher, Lookup.run)
            "config": (raiser, lambda: matcher(lambda u, r: "acme-bot"), lambda *a, **k: None),
            "matcher": (users, lambda: matcher(raiser), lambda *a, **k: None),
            "token": (users, lambda: matcher(lambda u, r: "acme-bot"), raiser),
        }
        for step, (cfg, load, run) in steps.items():
            for label, extra in (("read", {"read_repo": "acme-org/widget-api"}), ("plain", {})):
                with self.subTest(step=step, call=label):
                    shim = self.shim()
                    shim.config_users, shim.load_matcher, shim.switchboard_binary = cfg, load, lambda: "sb"
                    args = ["issue", "view", "5"] + (["-R", "acme-org/widget-api"] if extra else [])
                    if extra:
                        with self.assertRaises(shim.AppMintRefused) as ctx:
                            shim.account_env("gh", Lk(run), args=args, **extra)
                        self.assertIn("Boom", str(ctx.exception))
                        self.assertNotIn("secret-looking", str(ctx.exception))
                    else:
                        self.assertIsNone(shim.account_env("gh", Lk(run), args=args))

    def test_groups_that_reach_any_repository_without_naming_one_and_attached_or_missing_flag_values_are_refused(self):
        for args in (("search", "code", "x"), ("search", "issues", "x", "--owner", "acme-org"), ("gist", "view", "abc"), ("status",), ("alias", "list"),
                     ("issue", "view", "5", "-Racme-org/other"), ("issue", "view", "5", "-R"), ("issue", "view", "5", "-R", "")):
            with self.subTest(args=args):
                done, seen = self.read_repo_run(args)
                self.assertEqual(done.returncode, 1, done.stderr)
                self.assertIsNone(seen)
        done, seen = self.read_repo_run(("issue", "view", "5", "-Racme-org/widget-api"))
        self.assertEqual((done.returncode, seen["token"]), (0, "tok-bot"), done.stderr)

    def test_an_api_path_that_walks_out_of_the_read_repository_is_refused_in_every_spelling(self):
        base = "repos/acme-org/widget-api"
        for tail in ("/../widget-service/issues", "/../../other/x", "/%2e%2e/other", "/%2E%2E/other", "/%2e./other", "/.%2E/other", "//issues", "/issues/..",
                     "/issues/.", "\\..\\other", "/%2f..%2fother", "/issues/%2E%2E"):
            for prefix in ("", "/", "https://api.github.com/"):
                with self.subTest(path=prefix + base + tail):
                    done, seen = self.read_repo_run(("api", prefix + base + tail))
                    self.assertEqual(done.returncode, 1, done.stderr)
                    self.assertIsNone(seen)
        for args in (("api", "--preview", "user", "repos/acme-org/other/issues"), ("api", "-p", "meta", "repos/acme-org/other/issues"), ("api", "--preview=user", "repos/acme-org/other/issues"),
                     ("api", "--unknown", "user", "repos/acme-org/other/issues"), ("api", "user", "repos/acme-org/other/issues"), ("api", "repos/acme-org/widget-api/issues", "extra"),
                     ("api",), ("api", "-H", "A: b", "-p", "user", "repos/acme-org/other/x")):
            with self.subTest(args=args):
                done, seen = self.read_repo_run(args)
                self.assertEqual(done.returncode, 1, done.stderr)
                self.assertIsNone(seen)
        done, seen = self.read_repo_run(("api", "-p", "x", "repos/acme-org/widget-api/issues"))
        self.assertEqual((done.returncode, seen["token"]), (0, "tok-bot"), done.stderr)
        done, seen = self.read_repo_run(("api", "repos/acme-org/widget-api/issues?per_page=5"))
        self.assertEqual((done.returncode, seen["token"]), (0, "tok-bot"), done.stderr)

    def test_s6_a_worker_without_a_read_repository_is_untouched_by_the_guard(self):
        for args in (("issue", "view", "5", "-R", "acme-org/other"), ("api", "graphql", "-f", "query={viewer{login}}"), ("issue", "comment", "5", "-R", "acme-org/other", "--body", "x")):
            with self.subTest(args=args):
                done, seen = self.run_gh_shim("acme-org/widget-service", self.READ_USERS, self.READ_TOKENS, args=args, own=True)
                self.assertTrue(seen is not None and seen["argv"][0] == args[0], (done.returncode, done.stderr))
        shim = self.shim()
        self.assertIsNone(shim.read_scope(["issue", "view", "5", "-R", "x/y"], types.SimpleNamespace(identity=lambda: {"repo": "a/b", "own": True}), False))

    def test_the_chief_of_staff_whose_whoami_gives_only_the_default_intent_repo_still_acts_as_the_account_of_the_repo_a_command_names(self):
        """The real shape: cos has no repo of its own, and `whoami --json` falls back to the config's `intent_repo` (own: false). Before, the shim
        used that default repo's account for everything, so the named-repo branch never ran for cos."""
        users = {"acme-ops/*": "acct-ops", "acme/*": "acct-personal"}
        tokens = {"acct-ops": "tok-ops", "acct-personal": "tok-personal"}
        for args, expected in ((("issue", "view", "5", "-R", "acme/api"), "tok-personal"), (("pr", "view", "5", "--repo", "acme-ops/svc"), "tok-ops"),
                               (("issue", "comment", "5", "-R", "acme/api", "--body", "x"), "tok-personal"),
                               (("issue", "list"), "tok-ops"),                                   # nothing named: the default repo's account, as before
                               (("pr", "merge", "5", "-R", "acme/api"), "tok-ops"),               # a merge never switches: the default's account
                               (("repo", "view", "acme/api"), "tok-ops")):                        # nor does anything but issue and pr
            with self.subTest(args=args):
                done, seen = self.run_gh_shim("acme-ops/default", users, tokens, args=args, own=False)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(seen["token"], expected)
        done, seen = self.run_gh_shim("acme-ops/default", users, tokens, args=("issue", "view", "5", "-R", "acme/api"), own=True)
        self.assertEqual(seen["token"], "tok-ops", "a caller whose repo IS its own keeps its account")

    def test_whoami_json_says_whether_the_repo_is_the_callers_own_or_only_the_default(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "intent_repo": "acme-ops/default"})
        self.world.add_agent("boss", fleet={"role": "chief-of-staff"})
        os.environ["HERDR_PANE_ID"] = self.world.panes["boss"]
        code, out, err = self.call("whoami", "--json")
        self.assertEqual((code, json.loads(out)), (0, {"name": "boss", "repo": "acme-ops/default", "own": False, "role": "chief-of-staff"}), err)
        self.world.add_agent("worker", fleet={"role": "coder", "repo": "acme/api"})
        os.environ["HERDR_PANE_ID"] = self.world.panes["worker"]
        code, out, err = self.call("whoami", "--json")
        self.assertEqual((code, json.loads(out)), (0, {"name": "worker", "repo": "acme/api", "own": True, "role": "coder"}), err)

    def test_whoami_json_carries_the_read_repo_only_for_a_worker_launched_with_one_and_says_false_when_the_record_is_unreadable(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR})
        for record, expected in (({}, None), ({"read_repo": "acme-org/widget-api"}, "acme-org/widget-api"), ({"read_repo": "Acme-Org/Widget-Api"}, False),
                                 ({"read_repo": 7}, False), ({"read_repo": ""}, False), ({"read_repo": "acme-org/*"}, False)):
            name = "w%d" % len(self.world.panes)
            self.world.add_agent(name, fleet=dict({"role": "coder", "repo": "acme-org/widget-service"}, **record))
            os.environ["HERDR_PANE_ID"] = self.world.panes[name]
            code, out, err = self.call("whoami", "--json")
            self.assertEqual(code, 0, err)
            got = json.loads(out)
            self.assertEqual(got.get("read_repo", None) if record else "absent", expected if record else "absent", record)
            self.assertEqual("read_repo" in got, bool(record))

    def test_the_reviewer_shape_an_inherited_wrong_account_token_is_replaced_by_the_callers_repo_account(self):
        users = {"acme-ops/service": "acct-ops", "acme-ops/*": "acct-ops-other", "acme/*": "acct-personal"}
        done, seen = self.run_gh_shim("acme-ops/service", users, {"acct-ops": "tok-ops", "acct-personal": "tok-personal"})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(seen["token"], "tok-ops")                                  # the personal token inherited is NOT used
        self.assertNotIn("tok-ops", done.stdout + done.stderr)                      # never printed
        self.assertNotIn("tok-ops", " ".join(seen["argv"]))                         # never in argv
        done, seen = self.run_gh_shim("acme/api", users, {"acct-ops": "tok-ops", "acct-personal": "tok-personal"})
        self.assertEqual(seen["token"], "tok-personal")                             # and the other direction: personal repo
        done, seen = self.run_gh_shim("acme-ops/other", users, {"acct-ops-other": "tok-other"})
        self.assertEqual(seen["token"], "tok-other")                                # the owner entry when no repo entry

    def test_the_lookup_is_one_call_under_one_short_deadline_and_a_wedged_switchboard_never_blocks_gh(self):
        users = {"acme-ops/service": "acct-ops"}
        done, seen = self.run_gh_shim("acme-ops/service", users, {"acct-ops": "tok-ops"}, wedge=True, seconds=1,
                                      args=("issue", "list"))                          # a READ: gh still runs, with the inherited token
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertLess(self.shim_seconds, 6)                                          # not the 30 s the fake sleeps, nor 3 x 10 s
        self.assertEqual(seen["token"], "inherited-personal-token")                    # untouched
        self.assertEqual(done.stderr, "")
        shim = self.shim()
        os.environ["FLEET_SHIM_LOOKUP_SECONDS"] = "99"
        self.assertEqual(shim.lookup_seconds(), 10.0)                                  # clamped
        os.environ["FLEET_SHIM_LOOKUP_SECONDS"] = "0"
        self.assertEqual(shim.lookup_seconds(), 0.2)
        os.environ["FLEET_SHIM_LOOKUP_SECONDS"] = "x"
        self.assertEqual(shim.lookup_seconds(), 3.0)
        self.assertEqual(shim.lookup_seconds(write=True), 10.0)                        # an unreadable value falls back to each default
        os.environ.pop("FLEET_SHIM_LOOKUP_SECONDS")
        self.assertEqual(shim.lookup_seconds(), 3.0)                                   # a read: 3 s
        self.assertEqual(shim.lookup_seconds(write=True), 10.0)                        # a WRITE waits longer by default: 10 s
        self.assertGreater(shim.Lookup(write=True).left(), 9.0)
        self.assertLess(shim.Lookup(write=False).left(), 3.1)
        os.environ["FLEET_SHIM_LOOKUP_SECONDS"] = "1"
        self.assertEqual((shim.lookup_seconds(), shim.lookup_seconds(write=True)), (1.0, 1.0))   # the variable still sets both
        os.environ.pop("FLEET_SHIM_LOOKUP_SECONDS")

    WRITES = (("pr", "merge", "5", "--merge"), ("pr", "ready", "5"), ("pr", "comment", "5", "--body", "x"), ("issue", "comment", "2", "--body", "hi"),
              ("issue", "edit", "2", "--add-label", "x"), ("label", "create", "x"), ("api", "-X", "POST", "repos/a/b/issues"),
              ("api", "--method", "PATCH", "repos/a/b/issues/1"), ("api", "-XDELETE", "repos/a/b/labels/x"), ("api", "-f", "a=b", "repos/a/b/issues"))
    READS = (("issue", "list"), ("pr", "view", "5"), ("pr", "status"), ("api", "repos/a/b/issues"), ("api", "-X", "GET", "repos/a/b/issues"),
             ("auth", "status"), ("repo", "view"))

    def test_a_failed_account_lookup_refuses_every_write_and_lets_every_read_through(self):
        users = {"acme-ops/service": "acct-ops"}
        for label, tokens, extra in (("the identity lookup times out", {"acct-ops": "tok-ops"}, dict(wedge=True, seconds=0.2)),
                                     ("the token lookup fails", {}, {})):
            for args in (self.WRITES[:2] if extra else self.WRITES):   # a wedged lookup costs its whole deadline per call: two of each kind stand for the rest
                with self.subTest(label, write=args):
                    done, seen = self.run_gh_shim("acme-ops/service", users, tokens, args=args, **extra)
                    self.assertNotEqual(done.returncode, 0)
                    self.assertIn("account lookup failed, retry", done.stderr)
                    self.assertTrue(seen is None or seen["argv"][:2] == ["repo", "view"],      # the gate probe's own read may run; the write never does
                                    "no write went out with the inherited token: %r" % (seen,))
            for args in (self.READS[:2] if extra else self.READS):
                with self.subTest(label, read=args):
                    done, seen = self.run_gh_shim("acme-ops/service", users, tokens, args=args, **extra)
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.assertEqual(seen["token"], "inherited-personal-token")        # a read may keep falling through
                    self.assertNotIn("account lookup failed", done.stderr)

    MORE_WRITES = (("pr", "-R", "acme-ops/service", "merge", "5"), ("issue", "--repo", "acme-ops/service", "comment", "2", "--body", "x"),
                   ("workflow", "run", "ci.yml"), ("run", "rerun", "7"), ("secret", "set", "X"), ("gist", "create", "f"), ("pr", "checkout", "5"),
                   ("api", "repos/a/b/issues", "-fa=b"), ("api", "repos/a/b/issues", "--field=a=b"), ("some-alias", "go"))
    MORE_READS = (("pr", "view", "-R", "acme-ops/service", "5"), ("run", "view", "7"), ("api", "repos/a/b/issues", "--jq", ".[0]"), ("--version",))

    def test_s4_git_credential_through_the_shim_is_bound_to_the_repos_account_and_a_failed_lookup_refuses_it(self):
        users = {"acme-ops/service": "acct-ops"}
        done, seen = self.run_gh_shim("acme-ops/service", users, {"acct-ops": "tok-ops"}, args=("auth", "git-credential", "get"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(seen["token"], "tok-ops", "the mapped account's token, not the inherited one")
        self.assertNotIn("tok-ops", " ".join(seen["argv"]) + done.stdout + done.stderr)
        for label, tokens, extra in (("the token lookup fails", {}, {}), ("the identity lookup times out", {"acct-ops": "tok-ops"}, dict(wedge=True, seconds=0.2))):
            with self.subTest(label):
                done, seen = self.run_gh_shim("acme-ops/service", users, tokens, args=("auth", "git-credential", "get"), **extra)
                self.assertEqual(done.returncode, 1)
                self.assertIn("account lookup failed", done.stderr)
                self.assertIsNone(seen, "the real gh never ran: no fallback to the stored or inherited login")
        done, seen = self.run_gh_shim("acme-ops/service", users, {}, args=("auth", "status"))
        self.assertEqual((done.returncode, seen["token"]), (0, "inherited-personal-token"), "auth status is still a read")
        self.assertTrue(self.shim().is_write(["auth", "git-credential", "get"]))
        self.assertFalse(self.shim().is_write(["auth", "status"]))

    def test_the_credential_route_of_a_caller_with_no_repository_of_its_own_is_refused_whatever_the_verb_and_names_the_fix(self):
        """#473 S5: git push, fetch, pull and clone all reach the shim as `gh auth git-credential <action>` (TestGitShim S1 proves the routing). A caller whose repo is only the
        configured default (`own` false) used to get the DEFAULT repository's account there, and pushed as the wrong account."""
        users = {"acme-ops/default": "acct-ops", "acme-other/*": "acct-other"}
        tokens = {"acct-ops": "tok-ops", "acct-other": "tok-other"}
        for action in ("get", "store", "erase"):   # every verb gives the helper these same calls: TestGitShim S1 proves push, fetch, pull and clone are routed to it
            with self.subTest(action=action):
                done, seen = self.run_gh_shim("acme-ops/default", users, tokens, args=("auth", "git-credential", action), own=False)
                self.assertEqual(done.returncode, 1, action)
                self.assertIn("has no repository of its own", done.stderr)
                self.assertIn("launch", done.stderr)
                self.assertIn("--repo", done.stderr)
                self.assertIn("never used", done.stderr)
                self.assertIsNone(seen, "the real gh never ran: no credential was given to anything")
                self.assertNotIn("tok-ops", done.stdout + done.stderr)
        done, seen = self.run_gh_shim("acme-ops/default", users, tokens, args=("auth", "git-credential", "get"), own=True)
        self.assertEqual((done.returncode, seen["token"]), (0, "tok-ops"), "a caller whose repo IS its own is served as before")
        done, seen = self.run_gh_shim("acme-ops/default", users, tokens, args=("auth", "git-credential", "get"))
        self.assertEqual((done.returncode, seen["token"]), (0, "tok-ops"), "a switchboard that does not say `own` (an older one) is served as before")

    def test_everything_else_about_account_choice_is_unchanged_for_a_caller_with_no_repository_of_its_own(self):
        """#473 S6/PC-3: only the credential route changes. The Chief of Staff's named-repo commands, reads and writes without a name, and a caller with its own repo."""
        users = {"acme-ops/*": "acct-ops", "acme/*": "acct-personal"}
        tokens = {"acct-ops": "tok-ops", "acct-personal": "tok-personal"}
        for args, expected in ((("issue", "view", "5", "-R", "acme/api"), "tok-personal"), (("issue", "comment", "5", "-R", "acme/api", "--body", "x"), "tok-personal"),
                               (("issue", "list"), "tok-ops"), (("pr", "merge", "5", "-R", "acme/api"), "tok-ops"), (("auth", "status"), "tok-ops")):
            with self.subTest(args=args):
                done, seen = self.run_gh_shim("acme-ops/default", users, tokens, args=args, own=False)
                self.assertEqual((done.returncode, seen["token"]), (0, expected), done.stderr)
        done, seen = self.run_gh_shim("acme-ops/default", users, tokens, args=("auth", "git-credential", "get"), who_repo_exit=2)
        self.assertEqual(done.returncode, 1)
        self.assertIn("no GitHub account is mapped for this shell (it has no repository identity)", done.stderr,
                      "`whoami --json` failing while the plain `whoami` answers is an older switchboard: no repository identity, the refusal it always had")
        self.assertNotIn("has no repository of its own", done.stderr, "the new text is only for a SUCCESSFUL lookup that says own: false")
        done, seen = self.run_gh_shim("acme-ops/default", users, tokens, args=("auth", "git-credential", "get"), wedge=True, seconds=0.3, own=False)
        self.assertEqual(done.returncode, 1)
        self.assertIn("account lookup failed", done.stderr, "a lookup that FAILS (no answer in time) keeps its own older refusal, never the new text")
        self.assertNotIn("has no repository of its own", done.stderr)
        self.assertIsNone(seen)
        done, seen = self.run_gh_shim("acme-other/thing", users, tokens, args=("auth", "git-credential", "get"), own=True)
        self.assertEqual(done.returncode, 1)
        self.assertIn("no GitHub account is mapped for", done.stderr, "an unmapped repository keeps its own refusal")

    def test_no_shim_reads_a_directorys_remote_when_it_decides_who_a_caller_is(self):
        """#473 S7/PC-1: the repository is derived once by the launcher. A fake `git` on the PATH records every call: across the shim runs it is started only by the git shim's
        own exec of the real git, never by the gh shim, and no call asks for a remote or a config value."""
        home = Path(self.home)
        bindir = home / "shimbin"
        bindir.mkdir(exist_ok=True)
        glog = home / "git-calls.log"
        (bindir / "git").write_text("#!/bin/sh\necho \"$@\" >> %s\nexit 0\n" % glog)
        (bindir / "git").chmod(0o755)
        subprocess.run([str(bindir / "git"), "probe"], check=True)
        self.assertEqual(glog.read_text(), "probe\n", "the fake git logs what it is asked")
        glog.unlink()
        users = {"acme-ops/default": "acct-ops"}
        for args, own in ((("auth", "git-credential", "get"), False), (("auth", "git-credential", "get"), True), (("auth", "git-credential", "store"), False),
                          (("issue", "list"), False), (("pr", "view", "5", "-R", "acme-ops/other"), False)):
            self.run_gh_shim("acme-ops/default", users, {"acct-ops": "tok-ops"}, args=args, own=own)
        self.assertFalse(glog.exists(), "the gh shim never ran git, so it read no remote in 5 calls")
        for path in (SHIM, GIT_SHIM):
            source = path.read_text()
            for word in ("remote.origin", "get-url", "--get-all"):
                self.assertNotIn(word, source, "%s asks git for %s" % (path.name, word))
        fake = self.home / "realbin"
        fake.mkdir(exist_ok=True)
        (fake / "git").write_text("#!/bin/sh\necho \"$@\" >> %s\nexit 0\n" % glog)
        (fake / "git").chmod(0o755)
        env = {"PATH": "%s:%s:%s" % (GIT_SHIM.parent, fake, SAFE_PATH), "HOME": str(self.home), "XDG_CONFIG_HOME": str(self.home / "xdg-config")}
        for args in (("push", "origin", "b"), ("fetch",), ("pull",), ("clone", "https://github.com/acme/api.git", "x"), ("push",)):
            subprocess.run([sys.executable, str(GIT_SHIM)] + list(args), env=env, capture_output=True, text=True, timeout=60)
        calls = glog.read_text().splitlines()
        self.assertEqual(len(calls), 5, "the git shim started the real git once per call and nothing more")
        self.assertEqual([c for c in calls if "config" in c.split() or "remote.origin" in c or "get-url" in c], [], "and none of them read a remote or a config value")

    def test_git_credential_for_a_repository_with_no_mapped_account_or_no_identity_is_refused_never_the_inherited_token(self):
        users = {"acme-ops/service": "acct-ops"}
        cred = ("auth", "git-credential", "get")
        for label, repo, extra in (("an unmapped repository", "acme-other/thing", {}), ("no repository identity", None, {})):
            with self.subTest(label):
                done, seen = self.run_gh_shim(repo, users, {"acct-ops": "tok-ops"}, args=cred, **extra)
                self.assertEqual(done.returncode, 1)
                self.assertIn("no GitHub account is mapped for", done.stderr)
                self.assertIn("git cannot authenticate as a guess", done.stderr)
                self.assertIsNone(seen, "the real gh (and so the inherited token) never ran")
                self.assertNotIn("inherited-personal-token", done.stdout + done.stderr)
        done, seen = self.run_gh_shim("acme-other/thing", users, {}, args=cred, extra_env={"FLEET_SWITCHBOARD_BIN": ""})
        self.assertEqual(done.returncode, 1, "no switchboard to name the repository")
        self.assertIn("no GitHub account is mapped for this shell (no switchboard", done.stderr)
        self.assertIsNone(seen)
        done, seen = self.run_gh_shim("acme-other/thing", {"acme-ops/service": ["not", "a", "string"]}, {}, args=cred)   # a map that cannot be read as accounts
        self.assertEqual(done.returncode, 1)
        self.assertIsNone(seen, "trouble on the credential route refuses, it never falls through")
        done, seen = self.run_gh_shim("acme-ops/service", users, {"acct-ops": "tok-ops"}, args=cred)
        self.assertEqual((done.returncode, seen["token"]), (0, "tok-ops"), "a mapped repository still works")
        done, seen = self.run_gh_shim("acme-other/thing", None, {}, args=cred)
        self.assertEqual((done.returncode, seen["token"]), (0, "inherited-personal-token"), "with no gh_users at all nothing is bound: unchanged")
        done, seen = self.run_gh_shim("acme-other/thing", users, {}, args=("issue", "list"))
        self.assertEqual((done.returncode, seen["token"]), (0, "inherited-personal-token"), "other gh commands keep the rule of #270: a read falls through")
        done, seen = self.run_gh_shim("acme-other/thing", users, {}, args=("issue", "comment", "2", "--body", "x"))
        self.assertEqual(done.returncode, 0, "an unmapped repository is not a failure for a gh write (#270)")

    def test_a_write_the_shim_does_not_list_or_a_flag_before_the_verb_is_still_a_write_and_unknown_is_not_a_read(self):
        shim = self.shim()
        for args in self.MORE_WRITES:
            self.assertTrue(shim.is_write(list(args)), args)
        for args in self.MORE_READS + self.READS:
            self.assertFalse(shim.is_write(list(args)), args)
        users = {"acme-ops/service": "acct-ops"}
        for args in self.MORE_WRITES[:7]:
            with self.subTest(write=args):
                done, seen = self.run_gh_shim("acme-ops/service", users, {}, args=args)     # the token lookup fails
                self.assertNotEqual(done.returncode, 0)
                self.assertIn("account lookup failed, retry", done.stderr)
                self.assertTrue(seen is None or seen["argv"][:2] == ["repo", "view"] or (args[0] == "pr" and "merge" in args and seen["argv"][:2] == ["pr", "view"]), seen)   # a merge shape is now read like any `pr merge`: the review probe's READ may run, the write never does

    def test_a_lookup_that_answers_leaves_writes_unchanged_and_the_retry_rescues_a_blip(self):
        users = {"acme-ops/service": "acct-ops"}
        for args in self.WRITES:
            with self.subTest(write=args):
                done, seen = self.run_gh_shim("acme-ops/service", users, {"acct-ops": "tok-ops"}, args=args)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(seen["token"], "tok-ops")
        done, seen = self.run_gh_shim("acme-ops/service", users, {"acct-ops": "tok-ops"}, who_repo_exit=2, args=("pr", "merge", "5"))
        self.assertEqual((done.returncode, seen["token"]), (0, "inherited-personal-token"), "a switchboard too old for --json is not a failure")
        done, seen = self.run_gh_shim("acme/api", users, {"acct-ops": "tok-ops"}, args=("pr", "merge", "5"))   # no mapping: not a failure
        self.assertEqual((done.returncode, seen["token"]), (0, "inherited-personal-token"))
        shim = self.shim()
        calls, execs = [], []

        def blip(gh, lookup=None, strict=False, args=None):
            calls.append(strict)
            if strict and calls.count(True) == 1:      # the first STRICT lookup fails; the gate probe's non-strict one does not count
                raise shim.AccountLookupFailed("identity")
            return dict(os.environ, GH_TOKEN="tok-ops")

        def fake_execve(path, argv, env):
            execs.append(env.get("GH_TOKEN"))
            raise SystemExit(0)

        with mock.patch.object(shim, "account_env", blip), mock.patch.object(shim, "real_gh", lambda: "/bin/true"), mock.patch.object(shim.os, "execve", fake_execve):
            with self.assertRaises(SystemExit):
                shim.main(["pr", "merge", "5"])
        self.assertEqual([c for c in calls if c], [True, True], "the strict lookup was tried, retried once, and the retry went through")
        self.assertEqual(execs, ["tok-ops"], "the retried account reaches the real gh")

    def test_name_and_repo_come_from_one_whoami_call_and_a_signed_gh_call_replaces_the_token_too(self):
        users = {"acme-ops/service": "acct-ops"}
        done, seen = self.run_gh_shim("acme-ops/service", users, {"acct-ops": "tok-ops"},
                                      args=("issue", "comment", "2", "--body", "hi"))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("from=api", seen["argv"][-1])                                    # the name, from the same lookup
        self.assertEqual(seen["token"], "tok-ops")
        shim = self.shim()
        calls = []
        real = shim.subprocess.run

        def counting(argv, **kwargs):
            calls.append(list(argv))
            return real(argv, **kwargs)
        shim.subprocess.run = counting
        lookup = shim.Lookup()
        os.environ["FLEET_SWITCHBOARD_BIN"] = str(Path(self.home) / "shimbin" / "sb")
        lookup.identity()
        lookup.identity()
        self.assertEqual(len(calls), 1)                                                # one subprocess, however often it is asked
        self.assertEqual(calls[0][1:], ["whoami", "--json"])

    def test_no_mapping_no_repo_no_token_or_an_old_switchboard_leave_the_environment_alone_and_silent(self):
        users = {"acme-ops/service": "acct-ops"}
        cases = [("no mapped repo", dict(repo="acme/api", users=users, token_for={"acct-ops": "tok-ops"})),
                 ("no token for the account", dict(repo="acme-ops/service", users=users, token_for={})),
                 ("no gh_users at all", dict(repo="acme-ops/service", users=None, token_for={"acct-ops": "tok-ops"})),
                 ("a switchboard too old to answer", dict(repo="acme-ops/service", users=users, who_repo_exit=2,
                                                          token_for={"acct-ops": "tok-ops"})),
                 ("an identity with no repo", dict(repo="", users=users, token_for={"acct-ops": "tok-ops"}))]
        for label, kwargs in cases:
            with self.subTest(label):
                done, seen = self.run_gh_shim(**kwargs)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(seen["token"], "inherited-personal-token")        # untouched: gh is never blocked
                self.assertEqual(done.stderr, "")
                self.assertNotIn("tok-ops", done.stdout)

    def test_the_account_follows_the_session_when_the_pane_is_unset_and_the_repo_is_the_agents_own(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "intent_repo": "acme/api"})
        self.world.add_agent("ops", fleet={"role": "coder", "repo": "acme-ops/service", "issue": 5})
        os.environ.pop("HERDR_PANE_ID", None)                                         # the reviewer shape: no pane id
        os.environ[sb.SESSION_ENV] = self.world.sessions["ops"]
        code, out, err = self.call("whoami", "--repo")
        self.assertEqual((code, out.strip()), (0, "acme-ops/service"))
        code, out, err = self.call("whoami", "--json")
        self.assertEqual((code, json.loads(out)), (0, {"name": "ops", "repo": "acme-ops/service", "own": True, "role": "coder"}))
        code, out, err = self.call("whoami")
        self.assertEqual((code, out.strip()), (0, "ops"))
        os.environ["HERDR_PANE_ID"] = self.world.panes["coder"]                      # a pane of ANOTHER agent changes nothing
        code, out, err = self.call("whoami", "--repo")
        self.assertEqual((code, out.strip()), (0, "acme-ops/service"))
        self.assertIn("warning: HERDR_PANE_ID", err)

    # -- #138 regression: the daemon's own gh calls are never re-identified by the shim

    FOREIGN = {"HERDR_PANE_ID": "wD:p9", "OPENCODE_SESSION_ID": "ses_foreignforeignforeign00",
               "FLEET_SWITCHBOARD_ROLE": "orchestrator", "FLEET_SWITCHBOARD_REPO": "acme/api"}

    def account_runner(self, tokens):
        def runner(argv, **kwargs):
            if argv[0] == "gh" and argv[1:3] == ["auth", "token"]:
                token = tokens.get(argv[-1])
                return subprocess.CompletedProcess(argv, 0 if token else 1, (token or "") + "\n", "")
            return self.world.route(argv, **kwargs)
        return runner

    def accounts(self, tokens=None):
        config = {"gh": "gh", "call_timeout_seconds": 5, "gh_users": {"acme-ops/service": "acct-ops", "acme/*": "acct-personal"}}
        return sb.GhAccounts(config, self.account_runner(tokens or {"acct-ops": "tok-ops", "acct-personal": "tok-personal"}),
                             lambda: 1.0, {"PATH": "/bin", "GH_TOKEN": "inherited"})

    def test_a_daemon_started_from_an_agents_shell_carries_no_caller_identity(self):
        shell = dict(self.FOREIGN, PATH="/usr/bin", GH_TOKEN="default-token", HERDR_PLUGIN_X="1", HERDR_SOCKET_PATH="/s")
        env = sb.daemon_environment(shell)
        for name in self.FOREIGN:
            self.assertNotIn(name, env)
        self.assertEqual((env["PATH"], env["GH_TOKEN"], env["FLEET_SWITCHBOARD_HERDR_SOCKET"]), ("/usr/bin", "default-token", "/s"))
        self.assertNotIn("HERDR_PLUGIN_X", env)
        seen = []
        with mock.patch.dict(os.environ, shell, clear=True):
            sb.spawn_daemon(self.world.state, spawn=lambda argv, **kw: seen.append((argv, kw)))
        self.assertTrue(all(name not in seen[0][1]["env"] for name in self.FOREIGN))      # what the daemon really starts with

    def test_the_daemon_itself_drops_what_an_agents_shell_left_in_its_environment(self):
        with mock.patch.dict(os.environ, self.FOREIGN):
            with mock.patch.object(sb, "build_engine", side_effect=RuntimeError("stop")):
                with self.assertRaises(RuntimeError):
                    sb.cmd_run(types.SimpleNamespace(once=False, standby=False, json=False, poll=None),
                               self.world.route, self.world.clock.now, lambda *a: None)
            for name in self.FOREIGN:
                self.assertNotIn(name, os.environ)

    def shim_token(self, env, repo="acme/api"):
        """The GH_TOKEN the real gh gets when the shim is run with `env` and the caller would resolve to `repo` (a mapped
        repo of ANOTHER account than the call's own)."""
        users = {"acme-ops/service": "acct-ops", "acme/*": "acct-personal"}
        env = {k: v for k, v in env.items() if k != "PATH"}              # the harness keeps its own PATH
        done, seen = self.run_gh_shim(repo, users, {"acct-ops": "tok-ops", "acct-personal": "tok-personal"}, extra_env=env)
        self.assertEqual(done.returncode, 0, done.stderr)
        return seen["token"]

    def test_forwarders_intent_reads_and_sweep_triage_reads_keep_the_per_repo_account_through_the_shim(self):
        accounts = self.accounts()
        env_of = {
            "the forwarder (hub.child_env)": sb.GitHubHub.child_env(types.SimpleNamespace(accounts=accounts), "acme-ops/service"),
            "an intent read (IntentReader.env_for)": sb.IntentReader.env_for(types.SimpleNamespace(accounts=accounts),
                                                                             "acme-ops/service"),
            "a sweep or triage read (gh_api via child_env)": accounts.env_for("acme-ops/service"),
        }
        for label, env in env_of.items():
            with self.subTest(label):
                self.assertEqual(env["GH_TOKEN"], "tok-ops")
                self.assertNotIn(sb.OWN_GH_ENV, env)   # #1216 S9: no marker; the call reaches the real gh by path, not the shim
        # the marker buys nothing at the shim: a caller that sets it is re-identified like any other
        marked = dict(env_of["a sweep or triage read (gh_api via child_env)"], **{sb.OWN_GH_ENV: "1"})
        self.assertEqual(self.shim_token(marked), "tok-personal")

    def test_a_default_account_call_of_the_daemon_is_not_re_identified_either(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(sb.OWN_GH_ENV, None)
            os.environ[sb.OWN_GH_ENV] = "1"
            sb.main(["version"])
            self.assertNotIn(sb.OWN_GH_ENV, os.environ)             # #1216: no switchboard process is marked; an inherited marker is dropped
        self.assertIsNone(self.accounts().env_for("elsewhere/repo"))          # no mapping: env None, the child inherits

    def test_a_real_agents_own_gh_call_is_still_re_identified(self):
        # no marker in an agent's shell (a launch does not copy this process's environment): the #139 behaviour stays
        self.assertEqual(self.shim_token({"GH_TOKEN": "stale-inherited"}, repo="acme-ops/service"), "tok-ops")
        self.assertNotIn(sb.OWN_GH_ENV, sb.daemon_environment({}))

    # -- the judge, the hooks and status

    def test_the_judge_keys_on_the_plugins_session_and_never_on_the_pane_environment(self):
        text = switchboard_source()
        start, end = text.index("def parse_policy_request"), text.index("def _guess_configured")
        self.assertNotIn("HERDR_PANE_ID", text[start:end])
        self.assertIn('data.get("sessionID")', text[start:end])
        hooks = (REPO / "plugins" / "fleet-hooks" / "index.js").read_text()
        self.assertNotIn("HERDR_PANE_ID", hooks)

    def test_status_shows_each_sessions_identity_and_warns_where_pane_and_session_disagree(self):
        engine = self.world.engine
        overview = sb.fleet_overview(engine, None)
        names = {s["name"]: s["session"] for s in overview["identity"]["sessions"]}
        self.assertEqual(names, {"platform": self.world.sessions["platform"], "coder": self.coder})
        self.assertEqual(overview["identity"]["warnings"], [])
        pane = self.world.herdr.new_pane_id()                                       # a second pane for the coder's session
        self.world.herdr.add(pane, self.coder)
        overview = sb.fleet_overview(engine, None)
        (warning,) = overview["identity"]["warnings"]
        self.assertIn("is shown in 2 panes", warning)
        text = "\n".join(sb.identity_lines(overview))
        self.assertIn("%s = coder" % self.coder, text)
        self.assertIn("WARNING    identity: session", text)
        os.environ["HERDR_PANE_ID"] = self.world.panes["coder"]
        os.environ[sb.SESSION_ENV] = self.world.sessions["platform"]
        shown = "\n".join(sb.identity_lines(sb.fleet_overview(engine, None)))
        self.assertIn("this shell: platform", shown)
        os.environ[sb.SESSION_ENV] = "ses_unknownunknownunknown00"
        shown = "\n".join(sb.identity_lines(sb.fleet_overview(engine, None)))
        self.assertIn("this shell: WARNING cannot tell who you are", shown)
