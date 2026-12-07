"""Test classes moved out of bin/test-switchboard (text unchanged): cases_121 (one path expression, now REPO)."""
import base64
import contextlib
import importlib
import itertools
import json
import os
import re
import subprocess
import types
import urllib.parse
from pathlib import Path
from support.fake_hubs import LEDGER_HEAD
from support.fake_jev import SHIM
from support.paths import REPO
from support.loader import SWITCHBOARD_SOURCE_FILES, captured, sb, switchboard_source
from support.scenario_roles import FAKE_GH, FAKE_REPO
from support.wire_fakes import EPOCH, FAKE_HERDR, FAKE_OPENCODE
from test_cases_25 import IntentCase
from test_cases_28 import LedgerBase
from test_cases_29 import LaneGH
from test_cases_35 import TestPaneExit
from unittest import mock


class TestReviewPostAndDismiss(LedgerBase):
    """#1123: `review post` (one Reviews-API review carrying the reader's marker) and `review dismiss` (a reader clears its OWN CHANGES_REQUESTED), and the `gates` line for a review that blocks."""

    NAMES = LedgerBase.NAMES + ("rdr1", "rdr2")
    HEAD = LEDGER_HEAD
    OLD = "c" * 40
    SECRETS = ("ghp_" + "a1" * 12, "password = hunter2hunter2")

    def setUp(self):
        super().setUp()
        for name in ("rdr1", "rdr2"):   # the readers: their recorded role is `reader`
            self.world.add_agent(name, fleet={"role": "reader"})
        self.reset()

    def reset(self):
        self.posted, self.issue_comments, self.dismissed = [], [], []
        self.reviews, self.inline, self.files, self.refuse_own = [], {}, {}, False
        self.reads, self.fail_read, self.raw_ok = [], None, None
        self.poster, self.fail_user = "poster", False   # the account the fake token belongs to
        self.pr = dict(self.pr, headRefOid=self.HEAD, reviewDecision="", author={"login": "someone-else"})
        self.audit_path = self.world.audit_path
        self.audit_path.write_text("")

    def route(self, argv, **kwargs):
        if argv[0] != FAKE_GH or argv[1] != "api":
            return self.world.route(argv, **kwargs) if argv[0] != FAKE_GH else super().route(argv, **kwargs)
        path = argv[2] if "--method" not in argv else argv[2]
        done = lambda code, body, err="": subprocess.CompletedProcess(argv, code, json.dumps(body), err)
        if "--method" in argv:
            method, sent = argv[argv.index("--method") + 1], json.loads(kwargs.get("input") or "{}")
            if path.endswith("/issues/9/comments"):
                self.issue_comments.append(sent)
                return done(0, {})
            if path.endswith("/pulls/9/reviews"):
                if not path.startswith("repos/acme/app/"):
                    return done(1, {}, "gh: Not Found (HTTP 404)")   # the fake checks the repo it is asked about
                if self.refuse_own and sent["event"] != "COMMENT":
                    return done(1, {}, "gh: Unprocessable Entity: Can not approve your own pull request (HTTP 422)")
                self.posted.append(sent)
                return done(0, {"id": 500 + len(self.posted)})
            if method == "PUT" and path.endswith("/dismissals"):
                rid = int(re.search(r"/reviews/(\d+)/dismissals", path).group(1))
                self.dismissed.append((rid, sent))
                for r in self.reviews:
                    if r["id"] == rid:
                        r["state"] = "DISMISSED"
                if not any(r["state"] == "CHANGES_REQUESTED" for r in self.reviews):
                    self.pr["reviewDecision"] = ""
                return done(0, {})
            raise AssertionError("unexpected write %r" % (argv,))
        self.reads.append(path)
        paged = re.search(r"\?per_page=100&page=(\d+)$", path)
        page = (int(paged.group(1)) - 1) * 100 if paged else 0
        if path == "user":
            return done(1, {}, "gh: boom (HTTP 500)") if self.fail_user else done(0, {"login": self.poster})
        if re.search(r"/pulls/9/reviews\?per_page=100&page=\d+$", path):
            if not path.startswith("repos/acme/app/"):
                return done(1, {}, "gh: Not Found (HTTP 404)")   # the fake checks the repo it is asked about
            return done(*self.fail_read) if self.fail_read and self.fail_read[2] == "reviews" else done(0, self.reviews[page:page + 100])
        found = re.search(r"/pulls/9/reviews/(\d+)(/comments)?", path)
        if found:
            rid = int(found.group(1))
            if found.group(2):
                if self.fail_read and self.fail_read[2] == "comments":
                    return done(*self.fail_read[:2])
                return done(0, self.inline.get(rid, [])[page:page + 100])
            review = next((r for r in self.reviews if r["id"] == rid), None)
            return done(0, review) if review else done(1, {}, "gh: Not Found (HTTP 404)")
        found = re.search(r"/contents/([^?]+)\?ref=([0-9a-f]+)", path)
        if found:
            text = self.files.get((urllib.parse.unquote(found.group(1)), found.group(2)))
            if text is None:
                return done(1, {}, "gh: Not Found (HTTP 404)")
            if text == "\0BIG":
                return done(0, {"content": "", "encoding": "none"})
            return done(0, {"content": base64.b64encode(text.encode()).decode(), "encoding": "base64"})
        return super().route(argv, **kwargs)

    def body_file(self, text="Looks right: R-CODE-3 holds.\n"):
        path = self.world.state / "review-body.txt"
        path.write_text(text)
        return str(path)

    def post(self, who="rdr1", verdict="approve", head=None, text=None, pr=None):
        return self.run_as(who, "review", "post", pr or self.PR, "--head", head or self.HEAD, "--verdict", verdict, "--body-file", self.body_file(*([text] if text is not None else [])))

    def dismiss(self, rid, reason="fixed in the last push", *more, who="rdr1"):
        return self.run_as(who, "review", "dismiss", self.PR, "--review", str(rid), "--reason", reason, *more)

    def audit_lines(self, event):
        return [json.loads(l) for l in self.audit_path.read_text().splitlines() if l.strip() and json.loads(l).get("event") == event]

    def blocking(self, rid=77, by="rdr1", head=None, state="CHANGES_REQUESTED"):
        self.reviews.append({"id": rid, "user": {"login": "shared"}, "state": state, "commit_id": head or self.HEAD,
                             "body": "Review of %s: CHANGES REQUESTED\n\nfinding\n\n%s" % (head or self.HEAD, sb.fleet_mark(by))})
        self.pr["reviewDecision"] = "CHANGES_REQUESTED"

    def finding(self, rid, text="    return old_value", line=4, path="src/widget.py"):
        self.inline[rid] = [{"path": path, "line": line, "original_line": line, "diff_hunk": "@@ -1,3 +1,4 @@\n context\n+%s" % text}]

    # -- the checks (each used by its test and, with a mutant patched in, expected to fail)

    def check_post_marker(self):
        self.reset()
        for verdict, (word, event) in sb.REVIEW_POST_VERDICTS.items():
            code, out, err = self.post(verdict=verdict)
            self.assertEqual(code, 0, err)
            self.assertTrue(self.posted, "no review was posted to the Reviews API")
            sent = self.posted[-1]
            self.assertEqual(sent["event"], event)
            self.assertTrue(sent["body"].startswith("Review of %s: %s\n" % (self.HEAD, word)), sent["body"])
            self.assertTrue(sent["body"].endswith(sb.fleet_mark("rdr1")), sent["body"])   # the one writer's text for the caller's registered name
            self.assertEqual(sb.signed_by_fleet(sent["body"]), "rdr1")
        self.assertEqual((len(self.posted), len(self.issue_comments)), (len(sb.REVIEW_POST_VERDICTS), 0))

    def check_post_head_refusals(self):
        self.reset()
        cases = {"another head": dict(head=self.OLD), "a short head": dict(head=self.HEAD[:7]), "a verdict not in the list": dict(verdict="lgtm"),
                 "an empty body": dict(text="  \n"), "a secret-shaped body": dict(text="token is %s\n" % self.SECRETS[0])}
        for label, kw in cases.items():
            code, out, err = self.post(**kw)
            self.assertNotEqual(code, 0, label)
            self.assertEqual(self.posted, [], label)
            if label == "another head":
                self.assertIn(self.OLD, err)
                self.assertIn(self.HEAD, err)
                self.assertIn("current head", err)

    def check_dismiss_own_and_foreign(self):
        self.reset()
        self.blocking(77, by="rdr1")
        self.blocking(78, by="rdr2")
        self.finding(77, line=4)
        self.finding(78, line=4)   # a re-checkable (changed) finding: only the ownership can refuse the foreign one
        self.files[("src/widget.py", self.HEAD)] = "a\nb\nc\n    return new_value\n"
        code, out, err = self.dismiss(77)
        self.assertEqual(code, 0, err)
        self.assertEqual([d[0] for d in self.dismissed], [77])
        lines = self.audit_lines("review.dismiss")
        self.assertEqual(len(lines), 1)
        self.assertEqual((lines[0]["detail"]["who"], lines[0]["detail"]["review"], lines[0]["detail"]["head"], lines[0]["detail"]["why"]), ("rdr1", 77, self.HEAD[:12], "fixed in the last push"))
        code, out, err = self.dismiss(78)
        self.assertNotEqual(code, 0)
        self.assertEqual([d[0] for d in self.dismissed], [77])
        self.assertEqual(len(self.audit_lines("review.dismiss")), 1)

    def check_gates_line(self):
        self.reset()
        self.blocking(77, by="rdr1", head=self.OLD)
        code, out, err = self.run_as("rdr1", "gates", self.PR)
        lines = [l for l in out.splitlines() if l.startswith("blocking review:")]
        self.assertEqual(len(lines), 1, out)
        self.assertIn("rdr1 CHANGES_REQUESTED at %s" % self.OLD[:12], lines[0])
        self.assertIn("fleet-switchboard review dismiss", lines[0])
        self.assertIn("--review 77", lines[0])

    # -- the tests

    def test_a_review_is_posted_with_the_first_line_and_the_readers_marker_for_each_verdict(self):
        self.check_post_marker()

    def test_each_refusal_posts_nothing_and_the_head_refusal_names_both_heads(self):
        self.check_post_head_refusals()

    def test_a_secret_shaped_value_is_never_echoed_by_the_refusal(self):
        for secret in self.SECRETS:
            with self.subTest(secret=secret):
                code, out, err = self.post(text="found %s in the config\n" % secret)
                self.assertNotEqual(code, 0)
                self.assertEqual(self.posted, [])
                self.assertNotIn(secret, out + err)
                self.assertNotIn(secret.split()[-1], out + err)
        code, out, err = self.dismiss(77, "the key is %s" % self.SECRETS[0])
        self.assertNotIn(self.SECRETS[0], out + err)

    # -- the own-account case, the second review at one head, and the refusal text (#1344)

    def own(self):
        self.pr["author"] = {"login": self.poster}

    def check_own_account(self):
        self.reset()
        for verdict, (word, event) in sb.REVIEW_POST_VERDICTS.items():
            for mine in (True, False):
                self.posted.clear()
                self.reviews.clear()
                self.pr["author"] = {"login": self.poster if mine else "someone-else"}
                code, out, err = self.post(verdict=verdict)
                self.assertEqual(code, 0, err)
                self.assertEqual(len(self.posted), 1)
                sent = self.posted[0]
                self.assertEqual(sent["event"], "COMMENT" if mine else event, (verdict, mine))
                self.assertEqual(sent["body"].splitlines()[0], "Review of %s: %s" % (self.HEAD, word))
                self.assertEqual("posted as a comment" in out, mine and event != "COMMENT", out)

    def check_refusal_reason(self):
        self.reset()
        self.refuse_own, self.fail_user = True, True   # the author cannot be read: GitHub's refusal is all there is
        code, out, err = self.post()
        self.assertEqual((code, self.posted), (2, []))
        self.assertIn("can not approve your own pull request", err.lower())
        self.assertIn("post with `--verdict comment`", err)
        self.assertEqual(len(err.strip().splitlines()), 1)

    def check_one_review_per_head(self):
        self.reset()
        self.reviews.append({"id": 321, "user": {"login": "shared"}, "state": "COMMENTED", "commit_id": self.HEAD,
                             "body": "Review of %s: COMMENT\n\nx\n\n%s" % (self.HEAD, sb.fleet_mark("rdr1"))})
        code, out, err = self.post()
        self.assertEqual((code, self.posted), (2, []))
        self.assertIn("321", err)
        code, out, err = self.run_as("rdr1", "review", "post", self.PR, "--head", self.HEAD, "--verdict", "approve", "--body-file", self.body_file(), "--again")
        self.assertEqual((code, len(self.posted)), (0, 1), err)

    def test_the_own_account_case_is_posted_as_a_comment_review_for_every_verdict_form(self):
        self.check_own_account()

    def test_the_refusal_prints_githubs_reason_as_one_line_and_the_next_step(self):
        self.check_refusal_reason()

    def test_a_second_review_at_one_head_needs_again_and_the_refusal_names_the_earlier_one(self):
        self.check_one_review_per_head()

    def test_a_review_at_another_head_or_by_another_reader_is_not_a_second_review(self):
        self.reset()
        self.reviews.append({"id": 5, "user": {"login": "shared"}, "state": "COMMENTED", "commit_id": self.OLD, "body": "x\n\n" + sb.fleet_mark("rdr1")})
        self.reviews.append({"id": 6, "user": {"login": "shared"}, "state": "COMMENTED", "commit_id": self.HEAD, "body": "x\n\n" + sb.fleet_mark("rdr2")})
        self.assertEqual(self.post()[0], 0)

    def test_the_new_reads_are_never_cached_and_name_the_repo(self):
        self.reset()
        self.post()
        self.assertIn("user", self.reads)
        self.assertTrue(any(r.startswith("repos/acme/app/pulls/9/reviews?") for r in self.reads), self.reads)

    def test_the_mutant_that_drops_the_reason_fails(self):
        self.mutant_fails(self.check_refusal_reason, review_refusal_text=lambda why, head, word: "GitHub refused (nothing was posted)")

    def test_the_mutant_that_posts_the_own_account_case_as_approve_fails(self):
        self.mutant_fails(self.check_own_account, review_is_own_account=lambda author, mine: False)

    def test_the_mutant_that_accepts_a_second_review_at_one_head_fails(self):
        self.mutant_fails(self.check_one_review_per_head, review_earlier=lambda listed, head, name: None)

    def test_the_mutant_that_ignores_again_fails(self):
        self.mutant_fails(self.check_one_review_per_head, review_again=lambda args: False)

    def test_the_caller_must_be_a_registered_reader_or_reviewer_and_is_named_by_its_registered_name(self):
        self.reset()
        self.blocking(77, by="coder")
        for who in ("coder", None):
            with self.subTest(who=who):
                self.assertNotEqual(self.post(who=who)[0], 0)
                self.assertNotEqual(self.dismiss(77, who=who)[0], 0)
        self.assertEqual((self.posted, self.dismissed, self.audit_lines("review.dismiss")), ([], [], []))
        self.assertEqual(self.post(who="rdr2")[0], 0)
        self.assertEqual(sb.signed_by_fleet(self.posted[0]["body"]), "rdr2")

    def test_a_reader_dismisses_only_its_own_review_after_the_cited_line_changed_and_audits_it(self):
        self.check_dismiss_own_and_foreign()

    def test_foreign_review_ids_are_never_dismissed(self):
        self.reset()
        for rid in (81, 82, 83):
            self.blocking(rid, by="rdr2")
            self.assertNotEqual(self.dismiss(rid)[0], 0)
        self.assertEqual(self.dismissed, [])

    def test_a_finding_whose_cited_line_is_unchanged_at_the_current_head_is_refused_unless_withdrawn(self):
        self.reset()
        self.blocking(77)
        self.finding(77, text="    return old_value", line=4)
        self.files[("src/widget.py", self.HEAD)] = "a\nb\nc\n    return old_value\n"
        code, out, err = self.dismiss(77)
        self.assertNotEqual(code, 0)
        self.assertIn("finding still holds at %s: src/widget.py:4" % self.HEAD, err)
        self.assertEqual((self.dismissed, self.audit_lines("review.dismiss")), ([], []))
        self.files[("src/widget.py", self.HEAD)] = "a\nb\nc\n    return new_value\n"
        self.assertEqual(self.dismiss(77)[0], 0)
        self.assertEqual(len(self.dismissed), 1)
        self.reset()
        self.blocking(77)
        self.finding(77)
        self.files[("src/widget.py", self.HEAD)] = "a\nb\nc\n    return old_value\n"
        self.assertEqual(self.dismiss(77, "the finding was wrong: the value is checked above", "--withdraw")[0], 0)

    def test_gates_prints_the_blocking_review_at_the_older_head_and_not_after_it_is_dismissed(self):
        self.check_gates_line()
        self.assertEqual(self.dismiss(77, "withdrawn", "--withdraw")[0], 0)
        code, out, err = self.run_as("coder", "gates", self.PR)
        self.assertNotIn("blocking review:", out)

    def test_every_refusal_writes_no_dismissal_audit_line_and_nothing_is_posted_or_dismissed(self):
        self.reset()
        self.blocking(77, by="rdr1")
        self.blocking(78, by="rdr2")
        self.blocking(79, by="rdr1", state="APPROVED")
        self.finding(77)
        self.files[("src/widget.py", self.HEAD)] = "a\nb\nc\n    return old_value\n"
        refusals = [("no reason", lambda: self.dismiss(77, " ")), ("a secret in the reason", lambda: self.dismiss(77, self.SECRETS[0])),
                    ("no registered role", lambda: self.dismiss(77, who="coder")), ("a foreign review", lambda: self.dismiss(78)),
                    ("a review that is not blocking", lambda: self.dismiss(79)), ("an unknown review", lambda: self.dismiss(99)),
                    ("the finding unchanged", lambda: self.dismiss(77)), ("a bad head", lambda: self.post(head=self.OLD))]
        for label, run in refusals:
            with self.subTest(label):
                self.assertNotEqual(run()[0], 0)
        self.assertEqual((self.posted, self.dismissed, self.audit_lines("review.dismiss"), self.audit_lines("review.post")), ([], [], [], []))

    def test_the_marker_has_one_writer_and_the_existing_recording_paths_text_is_unchanged(self):
        self.assertEqual(sb.fleet_mark("rdr1"), "<!-- fleet-switchboard:from=rdr1 -->")
        source = switchboard_source()   # the entry and every part
        self.assertEqual(len(re.findall(r"fleet-switchboard:from=%s", source)), 1)   # the one function that builds the marker
        self.assertEqual(len(re.findall(r"def cmd_review_post", source)), 1)

    # -- the mutants (S6 and S10): each fails at least one of the checks above

    def mutant_fails(self, check, **patches):
        with contextlib.ExitStack() as stack:
            for name, value in patches.items():
                stack.enter_context(mock.patch.object(sb, name, value))
            with self.assertRaises(AssertionError):
                check()

    # -- #1404: every standing change request is listed by `gates` from the first call; dismissal is only offered

    def standing(self, decision=""):
        """A standing request of rdr1 at the CURRENT head, followed only by a comment-form approval; the decision field does not read changes requested."""
        self.reset()
        self.blocking(77, by="rdr1")
        self.reviews[-1]["submitted_at"] = "2020-01-01T00:00:00Z"
        self.reviews.append({"id": 78, "user": {"login": "shared"}, "state": "COMMENTED", "commit_id": self.HEAD,
                             "body": "Review of %s: APPROVE\n\nfine\n\n%s" % (self.HEAD, sb.fleet_mark("rdr1"))})
        self.pr["reviewDecision"] = decision

    def gate_lines(self):
        code, out, err = self.run_as("coder", "gates", self.PR)
        return out, [l for l in out.splitlines() if l.startswith("blocking review:")]

    def check_standing_listed(self):
        self.standing()
        out, lines = self.gate_lines()
        self.assertEqual(len(lines), 1, out)
        self.assertRegex(lines[0], r"rdr1 CHANGES_REQUESTED at %s \(review 77, \d+d old;" % self.HEAD[:12])

    def check_verdict_names_it(self):
        self.standing()
        out, lines = self.gate_lines()
        verdict = [l for l in out.splitlines() if l.startswith("  BLOCKED:")]
        self.assertEqual(len(verdict), 1, out)
        self.assertIn("review 77", verdict[0])

    def check_other_pr_not_listed(self):
        self.reset()
        out, lines = self.gate_lines()
        self.assertEqual(lines, [], out)

    def check_no_dismissal(self):
        self.standing()
        self.reviews[0]["commit_id"] = self.OLD
        self.reviews.pop()   # no earlier review of the reader at the head: the approve is posted
        for argv in (("gates", self.PR), ("review", "post", self.PR, "--head", self.HEAD, "--verdict", "approve", "--body-file", self.body_file()),
                     ("review", "record", self.PR, "--reviewer", "impact", "--verdict", "approve", "--head", self.HEAD)):
            self.run_as("rdr1" if argv[0] == "review" and argv[1] == "post" else "coder", *argv)
        self.assertEqual(self.dismissed, [])

    def test_gates_lists_a_standing_request_whatever_the_decision_field_says(self):
        self.check_standing_listed()

    def test_the_verdict_list_names_the_pull_request_as_blocked_by_it(self):
        self.check_verdict_names_it()

    def test_a_pull_request_with_no_request_shows_none_and_another_pull_requests_is_not_listed(self):
        self.check_other_pr_not_listed()

    def test_an_approve_at_a_later_head_prints_the_exact_dismiss_command_and_says_it_ran_nothing(self):
        self.standing()
        self.reviews[0]["commit_id"] = self.OLD
        self.reviews.pop()
        code, out, err = self.post()
        self.assertEqual(code, 0, err)
        offers = [l for l in out.splitlines() if "fleet-switchboard review dismiss" in l]
        self.assertEqual(len(offers), 1, out)
        self.assertIn("review dismiss %s --review 77 --reason TEXT" % self.PR, offers[0])
        self.assertIn("did not dismiss it", offers[0])
        self.assertEqual(self.dismissed, [])
        self.reset()
        self.blocking(77, by="rdr2", head=self.OLD)   # another reader's request is not offered to this one
        self.assertNotIn("review dismiss", self.post()[1])

    def test_no_command_sends_a_dismissal(self):
        self.check_no_dismissal()

    def test_the_dismissal_endpoint_has_one_call_site_and_it_is_review_dismiss(self):
        source = Path(sb.__file__).read_text() if getattr(sb, "__file__", None) else (REPO / "bin" / "fleet-switchboard").read_text()
        sites = [m.start() for m in re.finditer(r'"/dismissals"', source)]
        self.assertEqual(len(sites), 1)
        self.assertEqual(re.findall(r"\ndef (\w+)\(", source[:sites[0]])[-1], "cmd_review_dismiss")

    def test_an_unreadable_review_list_says_so_and_never_reads_as_none(self):
        self.standing()
        self.fail_read = (1, {}, "reviews")
        out, lines = self.gate_lines()
        self.assertEqual(len(lines), 1, out)
        self.assertIn("could not be read whole", lines[0])
        self.assertNotIn("none", lines[0])

    def test_a_pull_request_with_no_request_prints_what_it_printed_before(self):
        self.reset()
        self.reviews.append({"id": 5, "user": {"login": "shared"}, "state": "APPROVED", "commit_id": self.HEAD, "body": "x\n\n" + sb.fleet_mark("rdr1")})
        now_out = self.run_as("coder", "gates", self.PR)[1]
        with mock.patch.object(sb, "blocking_review_lines", lambda *a, **k: []):
            before = self.run_as("coder", "gates", self.PR)[1]
        self.assertEqual(now_out, before)

    def test_the_listing_and_the_merge_shims_rule_agree_on_every_combination(self):
        rule = sb.load_review_rule()
        source = (REPO / "shims" / "review_rule.py").read_text()
        states = sorted(set(re.search(r'state in \(([^)]*)\)', source).group(1).replace('"', "").replace(" ", "").split(","))) + ["COMMENTED"]
        self.assertEqual(len(states), 4)
        one = [(s, c) for s in states for c in (self.HEAD, self.OLD)]
        seqs = [[a] for a in one] + [[a, b] for a in one for b in one]
        def build(logins):
            return [{"id": 100 * i + j, "user": {"login": login}, "state": st, "commit_id": c, "body": ""} for i, (login, seq) in enumerate(logins) for j, (st, c) in enumerate(seq)]
        count = 0
        for decision in ("", "CHANGES_REQUESTED"):
            for first in seqs:
                for second in [None] + seqs:
                    reviews = build([("a", first)] + ([("b", second)] if second else []))
                    with mock.patch.object(sb, "_review_pages", lambda *a, **k: (True, reviews, "")):
                        rows, problem = sb.standing_requests(None, None, lambda: 0, "acme/app", 9, self.HEAD, decision)
                    views = [{"author": {"login": r["user"]["login"]}, "state": r["state"], "commit": {"oid": r["commit_id"]}} for r in reviews]
                    self.assertEqual((problem, [r["login"] for r in rows]), ("", [w for w, _ in rule.blocking_reviews(views, self.HEAD, decision)]))
                    count += 1
        self.assertEqual(count, 2 * len(seqs) * (1 + len(seqs)))

    def two_requests(self):
        self.reset()
        self.blocking(77, by="rdr1")
        self.blocking(78, by="rdr2")
        self.reviews[0]["user"] = {"login": "login-one"}   # the rule is per login
        self.reviews[1]["user"] = {"login": "login-two"}

    def check_dismiss_command_only_for_own(self):
        self.two_requests()
        code, out, err = self.run_as("rdr1", "gates", self.PR)
        lines = {l.split()[2]: l for l in out.splitlines() if l.startswith("blocking review:")}
        self.assertEqual(sorted(lines), ["rdr1", "rdr2"], out)
        self.assertIn("review dismiss %s --review 77 --reason TEXT" % self.PR, lines["rdr1"])
        self.assertNotIn("review dismiss", lines["rdr2"])
        self.assertIn("ask rdr2 or a person to dismiss it", lines["rdr2"])

    def test_the_dismiss_command_is_named_only_for_the_callers_own_request(self):
        self.check_dismiss_command_only_for_own()

    def test_the_mutant_that_names_the_command_for_every_author_fails(self):
        real = sb.blocking_review_lines
        self.mutant_fails(self.check_dismiss_command_only_for_own, blocking_review_lines=lambda *a, **k: real(*a[:7]))

    def test_a_caller_that_is_not_a_fleet_agent_is_told_to_ask_for_every_request(self):
        self.two_requests()
        code, out, err = self.run_as(None, "gates", self.PR)
        lines = [l for l in out.splitlines() if l.startswith("blocking review:")]
        self.assertEqual(len(lines), 2, out)
        for line in lines:
            self.assertNotIn("review dismiss", line)
            self.assertRegex(line, r"ask rdr[12] or a person to dismiss it")

    def test_the_blocked_line_says_other_ways_of_requesting_are_not_covered(self):
        self.standing()
        out, lines = self.gate_lines()
        verdict = [l for l in out.splitlines() if l.startswith("  BLOCKED:")][0]
        self.assertIn("no BLOCKED line is not proof that a merge passes", verdict)

    def check_offer_skips_a_superseded_request(self):
        self.standing()
        self.reviews[0]["commit_id"] = self.OLD
        self.reviews.pop()
        out = self.post()[1]
        self.assertIn("your earlier change request 77 (at %s): dismiss it if it is fixed: fleet-switchboard review dismiss" % self.OLD[:12], out)
        self.assertIn("(this approve did not dismiss it and nothing here does)", out)
        self.assertNotIn("still stands", out)
        self.reviews.append({"id": 90, "user": {"login": "shared"}, "state": "APPROVED", "commit_id": self.HEAD, "body": "ok\n\n" + sb.fleet_mark("rdr1")})
        self.assertNotIn("review dismiss", self.post()[1])   # superseded by the same login's approval: the rule no longer lists it

    def test_the_offer_never_offers_a_request_a_later_approval_superseded(self):
        self.check_offer_skips_a_superseded_request()

    def test_the_mutant_that_offers_every_own_request_fails(self):
        def every(engine, runner, now, repo, number, ref, name, head):
            return ["note: your earlier change request 77 (at %s): dismiss it if it is fixed: fleet-switchboard review dismiss %s --review 77 --reason TEXT" % (self.OLD[:12], ref)]
        self.mutant_fails(self.check_offer_skips_a_superseded_request, review_dismiss_offer=every)

    def test_the_mutant_that_lists_no_standing_request_fails(self):
        self.mutant_fails(self.check_standing_listed, standing_requests=lambda *a, **k: ([], ""))
        self.mutant_fails(self.check_verdict_names_it, standing_requests=lambda *a, **k: ([], ""))

    def test_the_mutant_that_lists_a_request_of_another_pull_request_fails(self):
        real = sb._review_pages
        other = {"id": 91, "user": {"login": "shared"}, "state": "CHANGES_REQUESTED", "commit_id": self.HEAD, "body": "x\n\n" + sb.fleet_mark("rdr2")}
        def every_pull_request(*a, **k):
            ok, got, why = real(*a, **k)
            return ok, (got or []) + [other], why
        self.mutant_fails(self.check_other_pr_not_listed, _review_pages=every_pull_request)

    def test_the_mutant_that_dismisses_in_the_approve_fails(self):
        real = sb.review_dismiss_offer
        def dismissing(engine, runner, now, repo, number, ref, name, head):
            sb._review_api(engine, runner, now, repo, "repos/%s/pulls/%d/reviews/77/dismissals" % (repo, number), "PUT", {"message": "x", "event": "DISMISS"})
            return real(engine, runner, now, repo, number, ref, name, head)
        self.mutant_fails(self.check_no_dismissal, review_dismiss_offer=dismissing)

    def test_the_documentation_holds_one_section_with_the_three_statements(self):
        text = (REPO / "docs" / "switchboard.md").read_text()
        sections = [s for s in re.split(r"\n(?=#{2,3} )", text) if s.startswith("### Standing change requests are listed by `gates`")]
        self.assertEqual(len(sections), 1)
        for statement in ("`gates` lists, in every call, each standing CHANGES_REQUESTED", "this approve did not dismiss it", "Dismissal stays the reader's own act or a person's"):
            self.assertIn(statement, " ".join(sections[0].split()))

    def test_the_mutant_that_skips_the_head_check_fails(self):
        self.mutant_fails(self.check_post_head_refusals, review_head_problem=lambda given, current: None)

    def test_the_mutant_that_omits_the_marker_fails(self):
        self.mutant_fails(self.check_post_marker, fleet_mark=lambda name: "")

    def test_the_mutant_that_posts_an_issue_comment_fails(self):
        self.mutant_fails(self.check_post_marker, review_post_path=lambda repo, number: "repos/%s/issues/%d/comments" % (repo, number))

    def test_the_mutant_that_dismisses_anyones_review_fails(self):
        self.mutant_fails(self.check_dismiss_own_and_foreign, review_is_own=lambda review, name: True)

    def test_the_mutant_that_skips_the_audit_fails(self):
        self.mutant_fails(self.check_dismiss_own_and_foreign, review_dismiss_audit=lambda *a, **k: None)

    def test_the_mutant_that_prints_no_blocker_fails(self):
        self.mutant_fails(self.check_gates_line, blocking_review_lines=lambda *a, **k: [])

    # -- (#1123 continuation) forged marker, dismissals that must not pass, ONE blocking rule, refusal audits

    FORGED = ("<!-- fleet-switchboard:from=rdr2 -->", "<!--FLEET-SWITCHBOARD:FROM=rdr2-->", "<!--   fleet-switchboard  :  from = rdr2   -->",
              "fleet-switchboard:from=rdr2", "fleet&#45;switchboard:from=rdr2", "Fleet-\u200bSwitchboard:From=rdr2", "fleet_switchboard from rdr2")

    def check_forged_marker(self):
        self.reset()
        for text in self.FORGED:
            code, out, err = self.post(text="Looks fine.\n%s\nmore\n" % text, verdict="request-changes")
            self.assertNotEqual(code, 0, text)
            self.assertIn("forged marker", err)
            self.assertEqual(self.posted, [], text)
        refused = self.audit_lines("review.post.refused")
        self.assertEqual(len(refused), len(self.FORGED))
        self.assertEqual((refused[0]["detail"]["who"], refused[0]["detail"]["head"]), ("rdr1", self.HEAD[:12]))
        self.assertIn("forged marker", refused[0]["detail"]["reason"])
        self.assertEqual(self.post()[0], 0)   # an honest body posts, with ONE marker: the caller's
        self.assertEqual(self.posted[-1]["body"].count("fleet-switchboard:from="), 1)
        posted = self.audit_lines("review.post")
        self.assertEqual(posted[-1]["detail"]["body"], sb.plan_ledger.clip(self.posted[-1]["body"], 400))

    def test_a_body_with_marker_text_in_any_form_is_refused_named_nothing_posted_and_audited(self):
        self.check_forged_marker()

    def test_the_mutant_that_accepts_a_body_with_a_marker_fails(self):
        self.mutant_fails(self.check_forged_marker, review_forged_marker=lambda text: False)

    def check_dismiss_guards(self):
        self.reset()
        self.blocking(77)
        cur = self.HEAD
        # (a) a body-only block: nothing to re-check
        code, out, err = self.dismiss(77)
        self.assertNotEqual(code, 0)
        self.assertIn("--withdraw", err)
        self.assertEqual(self.dismissed, [])
        # (b) the comments read FAILED: refused, even with --withdraw
        self.finding(77)
        self.files[("src/widget.py", cur)] = "a\nb\nc\n    return new_value\n"
        self.fail_read = (1, {}, "comments")
        for more in ((), ("--withdraw",)):
            code, out, err = self.dismiss(77, "fixed", *more)
            self.assertNotEqual(code, 0)
            self.assertIn("cannot be read", err)
        self.fail_read = None
        self.assertEqual(self.dismissed, [])
        # (c) more than 100 comments: a still-holding finding on page 2 refuses
        self.inline[77] = [{"path": "src/widget.py", "line": 4, "diff_hunk": "@@ -1 +1 @@\n+    return new_value"}] * 100 + \
                          [{"path": "src/widget.py", "line": 4, "diff_hunk": "@@ -1 +1 @@\n+    return still_here"}]
        self.files[("src/widget.py", cur)] = "a\n    return new_value\n    return still_here\n"
        code, out, err = self.dismiss(77)
        self.assertNotEqual(code, 0)
        self.assertIn("still holds", err)
        self.assertEqual(self.dismissed, [])
        self.assertTrue(any(p.endswith("&page=2") for p in self.reads), self.reads)
        # --withdraw is the explicit way out
        self.assertEqual(self.dismiss(77, "withdrawn: wrong", "--withdraw")[0], 0)
        self.assertEqual(len(self.dismissed), 1)

    def test_a_dismissal_with_nothing_to_recheck_needs_withdraw_a_failed_read_refuses_and_comments_are_paged(self):
        self.check_dismiss_guards()

    def test_the_mutant_that_reads_one_page_of_comments_fails(self):
        def one_page(engine, runner, now, repo, path):
            ok, got, why = sb._review_api(engine, runner, now, repo, path + "?per_page=100&page=1")
            return ok, got, why
        self.mutant_fails(self.check_dismiss_guards, _review_pages=one_page)

    def test_the_mutant_that_dismisses_without_withdraw_fails(self):
        self.mutant_fails(self.check_dismiss_guards, _cited_line_state=lambda *a, **k: ("changed", "x:1", ""))

    def cited_cases(self):
        cur = self.HEAD
        return {
            "the file is gone": lambda: self.files.pop(("src/widget.py", cur), None),
            "the contents read fails": lambda: self.files.pop(("src/widget.py", cur), None),
            "the contents are not sent whole": lambda: self.files.__setitem__(("src/widget.py", cur), "\0BIG"),
            "no hunk": lambda: self.inline[77][0].pop("diff_hunk"),
            "no line": lambda: self.inline[77][0].update(line=None, original_line=None),
            "a removed-side line": lambda: self.inline[77][0].update(diff_hunk="@@ -1 +1 @@\n-    return old_value"),
        }

    def check_cited_unknown_and_shift(self):
        for label, spoil in self.cited_cases().items():
            self.reset()
            self.blocking(77)
            self.finding(77)
            self.files[("src/widget.py", self.HEAD)] = "a\nb\nc\n    return new_value\n"
            spoil()
            code, out, err = self.dismiss(77)
            self.assertNotEqual(code, 0, label)
            self.assertIn("could not be re-checked", err, label)
            self.assertEqual(self.dismissed, [], label)
            self.assertEqual(self.dismiss(77, "withdrawn: wrong", "--withdraw")[0], 0, label)
        # a line that only SHIFTED keeps its text: it still holds
        self.reset()
        self.blocking(77)
        self.finding(77, text="    return old_value", line=4)
        self.files[("src/widget.py", self.HEAD)] = "new1\nnew2\nnew3\na\nb\nc\n    return old_value\n"
        code, out, err = self.dismiss(77)
        self.assertNotEqual(code, 0)
        self.assertIn("still holds", err)
        self.assertEqual(self.dismissed, [])
        # a line whose text changed is changed
        self.files[("src/widget.py", self.HEAD)] = "new1\nb\n    return new_value\n"
        self.assertEqual(self.dismiss(77)[0], 0)

    def test_a_cited_line_that_cannot_be_read_found_or_compared_demands_withdraw_and_a_shifted_line_still_holds(self):
        self.check_cited_unknown_and_shift()

    def test_the_mutant_that_reads_a_failed_check_as_changed_fails(self):
        self.mutant_fails(self.check_cited_unknown_and_shift, _cited_line_state=lambda *a, **k: ("changed", "x:1", ""))

    def test_an_already_dismissed_review_is_refused_with_the_reason_and_every_refusal_is_audited(self):
        self.reset()
        self.blocking(77, state="DISMISSED")
        code, out, err = self.dismiss(77)
        self.assertNotEqual(code, 0)
        self.assertIn("already dismissed", err)
        refused = self.audit_lines("review.dismiss.refused")
        self.assertEqual(len(refused), 1)
        self.assertEqual((refused[0]["detail"]["who"], refused[0]["detail"]["head"], refused[0]["detail"]["review"]), ("rdr1", self.HEAD[:12], 77))
        self.assertIn("already dismissed", refused[0]["detail"]["reason"])
        self.assertEqual(self.audit_lines("review.dismiss"), [])

    def test_a_non_json_success_is_a_failure_not_an_empty_answer(self):
        self.reset()
        self.blocking(77)
        real = self.route
        def odd(argv, **kw):
            done = real(argv, **kw)
            if argv[0] == FAKE_GH and "--method" in argv and argv[2].endswith("/dismissals"):
                return subprocess.CompletedProcess(argv, 0, "<html>ok</html>", "")
            return done
        self.finding(77)
        self.files[("src/widget.py", self.HEAD)] = "a\nb\nc\n    return new_value\n"
        with mock.patch.object(self, "route", odd):
            code, out, err = self.dismiss(77)
        self.assertNotEqual(code, 0)
        self.assertIn("not JSON", err)
        self.assertEqual(self.audit_lines("review.dismiss"), [])

    def shim_module(self):
        loader = importlib.machinery.SourceFileLoader("gh_shim_parity_1123", str(SHIM))
        spec = importlib.util.spec_from_loader(loader.name, loader)
        module = importlib.util.module_from_spec(spec)
        loader.exec_module(module)
        return module

    def parity_sets(self):
        """Every review set: the first review's state x the second's (none or any) x author (a login or null) x one marker or two on the one login x the first's commit (current or older)."""
        states = ("CHANGES_REQUESTED", "APPROVED", "DISMISSED", "COMMENTED")
        for first, second, author, two_markers, old in itertools.product(states, (None,) + states, ("shared", None), (False, True), (False, True)):
            reviews = [{"id": 1, "user": {"login": author} if author else None, "state": first, "commit_id": self.OLD if old else self.HEAD, "body": "x\n" + sb.fleet_mark("rdr1")}]
            if second:
                reviews.append({"id": 2, "user": {"login": author} if author else None, "state": second, "commit_id": self.HEAD,
                                "body": "y\n" + sb.fleet_mark("rdr2" if two_markers else "rdr1")})
            yield reviews

    def test_gates_and_the_merge_shim_name_the_same_blockers_over_every_review_set(self):
        shim = self.shim_module()
        cases = 0
        for reviews in self.parity_sets():
            for decision in ("", "CHANGES_REQUESTED"):
                view = [{"author": {"login": r["user"]["login"]} if r["user"] else None, "state": r["state"], "commit": {"oid": r["commit_id"]}} for r in reviews]
                want = shim.review_blockers(view, self.HEAD, decision)
                with mock.patch.object(sb, "_review_pages", return_value=(True, reviews, "")):
                    lines = sb.blocking_review_lines(None, None, None, "o/r", 9, "o/r#9", self.HEAD, decision)
                ids = [int(re.search(r"--review (\d+)", line).group(1)) for line in lines]
                got = sorted({"shared" for i in ids}) if ids else []
                self.assertEqual(len(ids), len(want), (reviews, decision, lines))   # ONE line per blocking login, never one per marker
                self.assertEqual(got, want, (reviews, decision))
                cases += 1
        self.assertEqual(cases, 4 * 5 * 2 * 2 * 2 * 2)   # 4 states x (none or 4) x 2 authors x 2 marker counts x 2 commits x 2 decisions

    def test_the_mutant_that_keys_gates_by_the_marker_name_fails_the_parity(self):
        def by_marker(review):
            view = real(review)
            if view["author"]:
                view["author"] = {"login": sb.signed_by_fleet(review.get("body")) or view["author"]["login"]}
            return view
        real = sb.rest_review_as_view
        with mock.patch.object(sb, "rest_review_as_view", by_marker):
            with self.assertRaises(AssertionError):
                self.test_gates_and_the_merge_shim_name_the_same_blockers_over_every_review_set()

    def test_the_gates_blocker_reads_every_page_of_reviews_and_the_shim_shares_the_rule(self):
        self.reset()
        self.reviews = [{"id": 1000 + i, "user": {"login": "u%d" % i}, "state": "COMMENTED", "commit_id": self.HEAD, "body": "c"} for i in range(100)]
        self.blocking(77, by="rdr1")
        code, out, err = self.run_as("rdr1", "gates", self.PR)
        self.assertIn("--review 77", out)
        self.assertTrue(any(p.endswith("&page=2") for p in self.reads))
        self.assertNotIn("latest[author] = (state", (REPO / "shims" / "gh").read_text())   # the rule is not restated in the shim
        self.assertNotIn("latest[author] = (state", switchboard_source())

    # -- the definitions and the documentation (S11)

    BARE_POST = re.compile(r"pulls/[^\s`]*/reviews|gh pr review|/dismissals")

    def test_no_reviewer_definition_or_skill_names_the_bare_github_command_and_the_docs_name_both_commands(self):
        files = sorted((REPO / "agents" / "reviewers").glob("*.md")) + [REPO / "skills" / "fleet-review" / "SKILL.md"]
        self.assertEqual([f.name for f in files if self.BARE_POST.search(f.read_text())], [])
        for path in files:
            with self.subTest(path=path.name):
                text = path.read_text()
                self.assertIn("review post", text)
                self.assertIn("review dismiss", text)
        docs = (REPO / "docs" / "switchboard.md").read_text()
        section = docs.split("### Reviews a reader posts and dismisses", 1)[1].split("\n### ", 1)[0]
        self.assertIn("fleet-switchboard review post", section)
        self.assertIn("fleet-switchboard review dismiss", section)
        self.assertRegex(section, r"cloud reader.*token allows")


class TestReviewRefusalNamesRule(TestReviewPostAndDismiss):
    """#1544: a refusal of `review post` / `review dismiss` names a fixed rule label and the line and columns of the first match, and shows no matched character."""

    @staticmethod
    def key(chars="QJXZ", n=24):   # built at run time: no key-shaped literal in the file
        return "gh" + "p_" + (chars * n)[:n]

    def where(self, text):
        return sb.find_secret_span(text)

    def check_names(self, text, want):
        """`want` = (rule, line, first column, last column); both commands refuse and say it, nothing posted or dismissed."""
        self.reset()
        self.blocking(77, by="rdr1")
        said = "rule %s, line %d, columns %d to %d" % want
        code, out, err = self.post(text=text)
        self.assertNotEqual(code, 0)
        self.assertIn(said, err)
        self.assertEqual(self.posted, [])
        code, out, err = self.dismiss(77, text)
        self.assertNotEqual(code, 0)
        self.assertIn(said, err)
        self.assertEqual(self.dismissed, [])

    def test_the_refusal_names_the_rule_the_line_and_the_columns(self):   # S2, S3
        text = "one\ntwo\nsee value: %s and more\nfour\nfive\n" % self.key()
        self.assertEqual(self.where(text), ("known-key-prefix", 3, 12, 39))
        self.check_names(text, ("known-key-prefix", 3, 12, 39))

    def test_the_match_first_in_the_file_wins_whichever_rule_it_is(self):   # S4
        text = "see value: %s\nlater: Bearer %s\n" % (self.key(), "Q" * 12)
        self.assertEqual(self.where(text)[:2], ("known-key-prefix", 1))
        text = "Bearer %s\nlater: %s\n" % ("Q" * 12, self.key())
        self.assertEqual(self.where(text), ("bearer-or-basic-token", 1, 1, 19))

    def test_positions_count_characters_from_one_and_a_carriage_return_is_no_column(self):   # U2
        key = self.key()
        for text, want in (("a\tb %s\n" % key, (1, 5, 32)), ("caf\u00e9 \u00fc %s" % key, (1, 8, 35)), ("x\r\ny\r\n\tz %s\r\n" % key, (3, 4, 31))):
            with self.subTest(text=text):
                self.assertEqual(self.where(text), ("known-key-prefix",) + want)
        crlf = "token: Q\r\nnext"
        self.assertEqual(self.where(crlf), ("credential-word-value", 1, 1, 8))

    def corpus(self):
        key, jwt = self.key(), "ey" + "J" + "Q" * 8 + "." + "Z" * 8 + "." + "X" * 4
        return [("Bearer " + "Q" * 8, "bearer-or-basic-token"), ("Bearer Q", None), ("[redacted]", None),
                ("password: " + "Q" * 5, "credential-word-value"), ("one token", None), ("token: [redacted]", None),
                (key, "known-key-prefix"), ("gh" + "p_short", None),
                ("https://acme:" + "Q" * 6 + "@host/x", "url-password"), ("https://acme@host/x", None),
                (jwt, "jwt-shape"), ("ey" + "J" + "Q", None)]

    def test_the_finder_agrees_with_the_old_test_on_a_fixed_corpus_and_always_answers(self):   # S6, S7, U1
        refused = 0
        for text, rule in self.corpus():
            with self.subTest(text=text):
                old = sb.redact_command_text(text) != text
                found = self.where(text)
                self.assertEqual(found is not None, old)
                if old:
                    refused += 1
                    self.assertIn(found[0], sb.SECRET_RULE_NAMES + (sb.SECRET_RULE_SEQUENCE,))
                    self.assertEqual(found[0], rule)
        self.assertGreater(refused, 4)
        self.assertEqual(sb.redact_command_text("Bearer " + "Q" * 8), "Bearer [redacted]")   # the redaction itself is unchanged

    def test_a_body_changed_only_by_the_sequence_still_gets_a_rule_and_a_position(self):   # S7
        for text in ("auth Bearer " + "Q" * 8, "x\ntoken " + "Bearer " + "Z" * 9):
            found = self.where(text)
            self.assertIsNotNone(found, text)
            self.assertTrue(1 <= found[1] <= 2 and 1 <= found[2] <= found[3], found)

    def check_no_matched_character(self):
        self.reset()
        self.blocking(77, by="rdr1")
        text = "intro\n\nsee value: %s\n" % self.key()
        shown = []
        for code, out, err in (self.post(text=text), self.dismiss(77, text)):
            self.assertNotEqual(code, 0)
            shown += [out, err]
        shown.append(self.audit_path.read_text())
        body = self.world.state / "review-body.txt"
        for path in self.world.state.rglob("*"):
            if path.is_file() and path != body:
                shown.append(path.read_bytes().decode("utf-8", "replace"))
        blob = "\n".join(shown)
        for window in ("QJX", "JXZ", "XZQ", "ZQJ"):
            self.assertNotIn(window, blob)
        for char in "QJXZ":
            self.assertNotIn(char, blob)
        self.assertIn("line 3, columns 12 to 39", shown[1])
        return blob

    def test_no_character_of_the_matched_value_reaches_any_output_audit_or_state(self):   # S5
        self.check_no_matched_character()

    def test_mutants_each_fail_a_test(self):   # S8
        real = sb.find_secret_span
        def leak(text):
            found = real(text)
            return (found[0] + " QJX",) + tuple(found[1:]) if found else found
        def off(index):
            def mutant(text):
                found = real(text)
                return tuple(v + 1 if i == index and found else v for i, v in enumerate(found)) if found else found
            return mutant
        for name, mutant, checks in (("text printed", leak, (self.check_no_matched_character,)),
                                     ("line off by one", off(1), (self.test_the_refusal_names_the_rule_the_line_and_the_columns,)),
                                     ("columns off by one", off(3), (self.test_the_refusal_names_the_rule_the_line_and_the_columns,))):
            with self.subTest(mutant=name), mock.patch.object(sb, "find_secret_span", mutant):
                failed = 0
                for check in checks:
                    try:
                        check()
                    except AssertionError:
                        failed += 1
                self.assertEqual(failed, 1, name)

    def test_every_redaction_pattern_has_its_own_rule_name(self):   # U9
        dash = "-" * 5
        whole = "x\n" + dash + "BEGIN " + "PRIVATE" + " KEY" + dash + "\n" + "Q" * 12 + "\n" + dash + "END " + "PRIVATE" + " KEY" + dash + "\n"
        marker = "x\n" + dash + "END " + "PRIVATE" + " KEY" + dash + "\n"

        def check(ns):
            names, table = ns["SECRET_RULE_NAMES"], ns["_SECRET_PATTERNS"]
            self.assertEqual(len(names), len(table), "a redaction pattern has no rule name")
            self.assertEqual(len(set(names)), len(names))
            self.assertEqual(ns["find_secret_span"](whole)[0], "private-key-block")
            self.assertEqual(ns["find_secret_span"](marker)[0], "private-key-marker")
            return list(names), list(table)

        names, table = check(vars(sb))
        print("S9 control: every pattern has one unique rule name, and both key texts are named")
        for added in ("private-key-block", "private-key-marker"):
            self.assertIn(added, names)
        self.assertEqual(len(names), len(table))
        source = (REPO / "bin" / "switchboard" / "secret_spans.py").read_text()
        line = '"private-key-block", "private-key-marker", '
        self.assertEqual(source.count(line), 1)
        mutated = source.replace('"private-key-marker", ', "")
        self.assertNotEqual(mutated, source)
        ns = dict(vars(sb))
        exec(compile(mutated, "scratch_secret_spans.py", "exec"), ns)
        with self.assertRaises(AssertionError) as caught:
            check(ns)
        print("S9 mutant: applied, failed with: %s" % caught.exception)
        self.assertIn("a redaction pattern has no rule name", str(caught.exception))


for _name in dir(TestReviewPostAndDismiss):   # the parent's tests run in their own class
    if _name.startswith("test_") and _name not in TestReviewRefusalNamesRule.__dict__:
        setattr(TestReviewRefusalNamesRule, _name, None)


class LanesCase(IntentCase):
    """Charter 1 (orch-a) holds asks 2, 4, 5, 6; charter 10 belongs to orch-b. Ask 2 has a worker, a pull request and reminders."""

    ISSUES = {
        "1": {"intent": None}, "10": {"intent": None},
        "2": {"intent": "Fix the agents", "done_when": "both answer", "parent": 1, "labels": ["me:awaiting-cos"]},
        "3": {"intent": "Fix the second one", "parent": 2},
        "4": {"intent": "Second ask", "done_when": "d4", "parent": 1},
        "5": {"intent": "Another ask", "done_when": "d5", "parent": 1},
        "6": {"intent": "Fourth ask", "done_when": "d6", "parent": 1},
        "7": {"intent": "Done ask", "parent": 1, "state": "closed"},
        "11": {"intent": None, "state": "closed"}, "12": {"intent": "A pull request", "pr": True},
        "13": {"intent": "A pull request as an ask", "parent": 10, "pr": True},
    }

    def setUp(self):
        super().setUp()
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": FAKE_GH, "intent_repo": FAKE_REPO})
        self.gh = LaneGH(self.ISSUES, {1, 10, 11}, self.world.clock)
        self.gh.bodies = {}
        self.gh.timeline = {2: [{"event": "cross-referenced", "source": {"issue": {"number": 40, "state": "open", "pull_request": {"url": "https://example.test/pull"}}}},
                                {"event": "cross-referenced", "source": {"issue": {"number": 41, "state": "closed", "pull_request": {"url": "https://example.test/pull"}}}}]}
        self.gh.pulls = {40: {"head": {"sha": "a" * 40, "ref": "switchboard/widget-fix"}, "title": "Fix widget"}}
        self.world.add_agent("chief-of-staff", fleet={"role": "chief-of-staff"})
        self.world.add_agent("orch-a", fleet={"role": "orchestrator", "charter": 1})
        self.world.add_agent("orch-b", fleet={"role": "orchestrator", "charter": 10})
        self.world.add_agent("worker", fleet={"role": "coder", "issue": 3, "reports_to": "orch-a"})
        for when, text in ((100, "check CI on the widget"), (200, "ping the reviewer")):
            sb.add_reminder(self.world.state, "orch-a", EPOCH + when, EPOCH, text, 2, "orch-a", FAKE_REPO)
        sb.add_reminder(self.world.state, "orch-a", EPOCH + 300, EPOCH, "another ask's reminder", 4, "orch-a", FAKE_REPO)

    def main(self, *argv):
        def route(argv, **kwargs):
            return self.gh(argv, **kwargs) if argv[0] == FAKE_GH else self.world.route(argv, **kwargs)
        with captured() as (out, err):
            code = sb.main(list(argv), runner=route, now=self.world.clock.now, wait=lambda sock, s: False,
                           socket_call=self.world.herdr.socket)
        return code, out.getvalue(), err.getvalue()

    def as_agent(self, name):
        os.environ["HERDR_PANE_ID"] = self.world.panes[name]

    def parents(self, number=2):
        return [n for n in self.gh.issues if n in (1, 10) and self.gh.issues[number].get("parent") == n]


class TestAdoption(LanesCase):
    """#838: no orphan workers. Charter 1 is orch-a's, charter 10 orch-b's; the Chief of Staff is `chief-of-staff`."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.object(sb, "owner_terminal_problem", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)
        env = mock.patch.dict(os.environ, {}, clear=False)       # HERDR_PANE_ID and the session variable are restored after each test
        env.start()
        self.addCleanup(env.stop)
        self.as_agent("chief-of-staff")
        self.world.herdr.closed.clear()

    def boss(self, name):
        discovery = self.world.new_engine().discover(self.world.clock.now())
        return sb.boss_name(discovery, discovery.agents[name])

    def worker(self, name, boss, charter=None, issue=None, idle=True):
        fleet = {"role": "coder", "reports_to": boss}
        if charter is not None:
            fleet["charter"] = charter
        if issue is not None:
            fleet["issue"] = issue
        self.world.add_agent(name, fleet=fleet)
        if idle:
            self.world.herdr.panes[self.world.panes[name]]["status"] = "idle"

    def daemon_pass(self):
        engine = self.world.new_engine()
        engine.discover(self.world.clock.now())
        sb.pane_health_pass(engine, self.world.clock.now())   # the daemon's own order (#969): the registry takes what the pass saw BEFORE the adoption pass reads it
        sb.adoption_pass(engine, self.world.clock.now())

    def rows(self, event="boss.adopted"):
        return [e for e in self.world.audit() if e["event"] == event]

    def record_path(self):
        return Path(self.world.state) / "boss-overrides.json"

    def operator(self):
        os.environ.pop("HERDR_PANE_ID", None)
        os.environ.pop(sb.SESSION_ENV, None)

    def as_role(self, name):
        os.environ["HERDR_PANE_ID"] = self.world.panes[name]

    def test_a_pass_gives_every_worker_with_no_live_boss_its_heir_once_and_audits_it(self):   # S1 S6 S7
        self.worker("w1", "gone", charter=1)
        self.worker("w2", None, charter=1)
        self.worker("w3", "ghost", charter=10)
        self.worker("w4", "gone")
        self.daemon_pass()
        self.assertEqual([self.boss(n) for n in ("w1", "w2", "w3", "w4")], ["orch-a", "orch-a", "orch-b", "chief-of-staff"])
        mine = {"w1", "w2", "w3", "w4"}
        self.assertEqual(self.boss("worker"), "orch-a", "a worker with a live boss is not touched")
        rows = [r for r in self.rows() if r["detail"]["worker"] in mine]
        self.assertEqual(sorted((r["detail"]["worker"], r["detail"]["heir"], r["detail"]["path"]) for r in rows),
                         [("w1", "orch-a", "pass"), ("w2", "orch-a", "pass"), ("w3", "orch-b", "pass"), ("w4", "chief-of-staff", "pass")])
        self.assertTrue(all(r["detail"]["why"].startswith("boss gone") and r["detail"]["by"] == sb.ADOPT_BY_DAEMON for r in rows))
        before = len(self.rows())
        self.daemon_pass()
        self.assertEqual(len(self.rows()), before, "a second pass writes nothing")

    def test_no_heir_changes_nothing_and_says_so_once(self):   # S7
        sid = self.world.sessions["chief-of-staff"]
        self.world.v2.sessions[sid]["metadata"]["fleet"]["role"] = "coder"
        self.worker("w4", "gone")
        engine = self.world.new_engine()          # the daemon's engine lives across passes: it remembers it said so
        for _ in range(2):
            engine.discover(self.world.clock.now())
            sb.adoption_pass(engine, self.world.clock.now())
        self.assertFalse(self.record_path().exists(), "0 boss records written")
        self.assertEqual(len([r for r in self.rows("boss.no_heir") if r["detail"]["worker"] == "w4"]), 1)

    def test_a_live_boss_a_forged_live_name_and_another_charters_orchestrator_never_adopt(self):   # S8
        self.worker("forged", "orch-b", charter=1)            # a forged boss name that is a live agent
        self.worker("elsewhere", "orch-a", charter=10)        # live boss; the charter's own orchestrator is another one
        self.daemon_pass()
        self.assertEqual((self.boss("forged"), self.boss("elsewhere")), ("orch-b", "orch-a"))
        self.assertEqual([r for r in self.rows() if r["detail"]["worker"] in ("forged", "elsewhere", "worker")], [], "0 rows, 0 boss records for them")
        self.worker("orphan10", "gone", charter=10)
        self.daemon_pass()
        self.assertEqual(self.boss("orphan10"), "orch-b", "never the orchestrator of another charter")

    def test_a_retired_boss_that_still_has_a_pane_is_not_a_boss(self):   # S1
        self.worker("w1", "orch-a", charter=1)
        self.operator()
        self.assertEqual(self.main("retire", "orch-a")[0], 0)
        self.assertEqual(self.boss("w1"), "chief-of-staff", "orch-a is retired and charter 1 has no other orchestrator")

    def test_retiring_an_orchestrator_re_points_its_workers_in_the_same_command(self):   # S2
        self.world.add_agent("orch-a2", fleet={"role": "orchestrator", "charter": 1})
        self.worker("w1", "orch-a", charter=1)
        self.worker("w2", "orch-a", charter=1)
        self.as_agent("chief-of-staff")
        code, out, err = self.main("retire", "orch-a")
        self.assertEqual(code, 0, err)
        self.assertEqual([self.boss(n) for n in ("w1", "w2", "worker")], ["orch-a2"] * 3, "no daemon pass ran (worker has no charter of its own: its old boss's)")
        rows = self.rows()
        self.assertEqual(sorted(r["detail"]["worker"] for r in rows), ["w1", "w2", "worker"])
        self.assertTrue(all(r["detail"]["path"] == "retire" and r["detail"]["was"] == "orch-a" and r["detail"]["heir"] == "orch-a2" for r in rows))
        self.assertIn("adopted: w1 now reports to orch-a2", out)

    def test_retiring_an_orchestrator_with_no_replacement_gives_its_workers_to_the_chief_of_staff(self):   # S2
        self.worker("w1", "orch-a", charter=1)
        self.main("retire", "orch-a")
        self.assertEqual((self.boss("w1"), self.boss("worker")), ("chief-of-staff", "chief-of-staff"))

    def launch_orchestrator(self, name):
        return self.main("launch", name, "--agent", "coder", "--dir", str(self.home), "--headless", "--role", "orchestrator", "--charter", "1")

    def test_relaunching_an_orchestrator_under_the_same_name_leaves_no_worker_orphaned(self):   # S3
        self.worker("w1", "orch-gone", charter=1)
        code, out, err = self.launch_orchestrator("orch-gone")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.boss("w1"), "orch-gone", "the relaunched agent is the live boss")
        self.assertEqual([r for r in self.rows() if r["detail"]["worker"] == "w1"], [], "nothing needed re-pointing: 0 rows for it")

    def test_a_replacement_orchestrator_inherits_the_workers_of_its_charter(self):   # S4
        self.worker("w1", "orch-a", charter=1)
        del self.world.herdr.panes[self.world.panes["orch-a"]]          # orch-a is gone
        code, out, err = self.launch_orchestrator("orch-new")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.boss("w1"), "orch-new")
        self.assertEqual(sorted((r["detail"]["worker"], r["detail"]["path"]) for r in self.rows()), [("w1", "replace")])   # `worker` has no charter and its boss is gone: the next pass gives it to the Chief of Staff

    def test_moving_an_ask_re_points_its_workers_and_only_its_workers(self):   # S5
        self.worker("other", "orch-a", charter=1, issue=4)
        code, out, err = self.main("move", "2", "--to", "10")
        self.assertEqual(code, 0, err)
        self.assertEqual((self.boss("worker"), self.boss("other")), ("orch-b", "orch-a"))
        (row,) = self.rows()
        self.assertEqual((row["detail"]["worker"], row["detail"]["path"], row["detail"]["heir"]), ("worker", "move", "orch-b"))

    DAMAGED = {"corrupt": b"{not json", "truncated": b'{"overrides": {"w', "a list": b"[]", "a record that is not an object": b'{"overrides": {"w": 5}}',
               "unreadable (a directory)": "dir"}

    def damage(self, file, shape):
        path = Path(self.world.state) / file
        if path.exists() and path.is_dir():
            return
        if path.exists():
            path.unlink()
        if shape == "dir":
            path.mkdir()
        elif file == sb.RETIRED_FILE and shape == b'{"overrides": {"w": 5}}':
            path.write_bytes(b'{"w": 5}')
        else:
            path.write_bytes(shape)

    def test_a_record_that_cannot_be_read_in_full_changes_nothing_for_every_strict_record(self):   # S9 (one case per member of the table, per shape)
        files = [f for f, _ in sb.ADOPT_STRICT_RECORDS]
        self.assertEqual(files, [sb.RETIRED_FILE, "boss-overrides.json"], "the table the code loops over is the list under test")
        for file in files:
            for label, shape in self.DAMAGED.items():
                with self.subTest(file=file, shape=label):
                    self.worker("w-%d" % len(self.world.panes), "gone", charter=1)
                    (Path(self.world.state) / "registry.json").unlink(missing_ok=True)   # #969: the fake service's first-seen rows made a registry; this case is about the OLD records that have no registry yet, which fold from the damaged file
                    self.damage(file, shape)
                    before = {f: ((Path(self.world.state) / f).read_bytes() if (Path(self.world.state) / f).is_file() else None) for f in files}
                    engine = self.world.new_engine()   # the adoption pass alone: the observation pass would fold the old records and write the derived file this case is about
                    engine.discover(self.world.clock.now())
                    sb.adoption_pass(engine, self.world.clock.now())
                    self.assertEqual(self.rows(), [], "no boss written")
                    after = {f: ((Path(self.world.state) / f).read_bytes() if (Path(self.world.state) / f).is_file() else None) for f in files}
                    self.assertEqual(before, after)
                    path = Path(self.world.state) / file
                    if path.is_dir():
                        path.rmdir()
                    elif path.exists():
                        path.unlink()

    def test_an_agent_list_that_cannot_be_read_adopts_nothing(self):   # S9 (the agent list)
        self.worker("w1", "gone", charter=1)
        engine = self.world.new_engine()
        discovery = engine.discover(self.world.clock.now())
        discovery.problems.append("session list failed")
        engine.discovery = discovery
        sb.adoption_pass(engine, self.world.clock.now())
        self.assertEqual(self.rows(), [])
        self.assertEqual(sb.adopt_workers(engine, "pass", "x", discovery)[1][:20], "the agent list canno")

    def test_a_boss_set_between_the_plan_and_the_write_is_never_overwritten(self):   # judged again under the lock
        self.worker("w1", "gone", charter=1)
        real = sb._read_strict_records
        sid = self.world.sessions["w1"]

        def concurrent_reassign(state):
            records = real(state)
            module = sb.load_module("reassign")
            module.write_overrides(state, {"w1": {"boss": "orch-b", "was": "gone", "original": "gone", "session": sid, "by": "chief-of-staff", "at": float(self.world.clock.now())}})
            return records

        with mock.patch.object(sb, "_read_strict_records", concurrent_reassign):
            self.daemon_pass()
        self.assertEqual(self.boss("w1"), "orch-b", "the boss set in the gap stands")
        self.assertEqual([r for r in self.rows() if r["detail"]["worker"] == "w1"], [])

    def retired_orphan(self, name="w1", boss="gone", charter=None):
        self.worker(name, boss, charter=charter)
        self.operator()
        self.assertEqual(self.main("retire", name)[0], 0)
        self.world.herdr.closed.clear()
        self.as_agent("chief-of-staff")

    def test_the_chief_of_staff_adopts_a_retired_orphan_and_closes_it_as_its_boss(self):   # S10
        self.retired_orphan()
        pane = self.world.panes["w1"]
        retired_before = sb.read_retired(self.world.state)["w1"]
        code, out, err = self.main("retire", "w1", "--close")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.world.herdr.closed, [pane])
        (closed,) = self.rows("fleetpane.closed")
        self.assertEqual((closed["subject"], closed["detail"]["pane"], closed["detail"]["by"]), ("w1", pane, "chief-of-staff"))
        self.assertIn("adopted by chief-of-staff", closed["detail"]["boss_rule"])
        self.assertNotIn("command", json.dumps(closed))
        (row,) = self.rows()
        self.assertEqual((row["detail"]["path"], row["detail"]["heir"]), ("close", "chief-of-staff"))
        module = sb.load_module("reassign")
        records = module.read_overrides(self.world.state)[0]
        module.prune(records, sb.read_retired(self.world.state), self.world.clock.now())
        self.assertIn("w1", records, "an adoption of a retired worker survives the housekeeping")

    def test_the_close_stays_refused_for_a_live_worker_a_live_boss_and_another_orchestrator(self):   # S12 U2
        self.worker("live", "gone")                                      # not retired
        self.retired_orphan("w2", "orch-a")                              # retired, boss live
        self.retired_orphan("w3", "gone")                                # retired, boss gone
        cases = [("chief-of-staff", "live"), ("chief-of-staff", "w2"), ("orch-b", "w3")]
        for who, name in cases:
            with self.subTest(who=who, worker=name):
                self.as_agent(who)
                before = {f: ((Path(self.world.state) / f).read_bytes() if (Path(self.world.state) / f).exists() else None) for f in (sb.RETIRED_FILE, "boss-overrides.json")}
                code, out, err = self.main("retire", name, "--close")
                self.assertEqual((code, self.world.herdr.closed), (1, []), err)
                after = {f: ((Path(self.world.state) / f).read_bytes() if (Path(self.world.state) / f).exists() else None) for f in before}
                self.assertEqual(before, after)
        self.assertNotIn("live", sb.read_retired(self.world.state))
        self.as_agent("chief-of-staff")
        self.assertIn("may not close live's pane", self.main("retire", "live", "--close")[2])

    # ---- close-pane
    def bare_world(self, **entry):
        wt = self.home / "wt-bare"
        wt.mkdir(exist_ok=True)
        sb.register_worktree(self.world.state, str(wt), "worker", None, "wt-bare", 1)
        base = {"pane_id": "w1:p90", "cwd": str(wt), "foreground_cwd": str(wt), "revision": 7, "processes": ["zsh"]}
        base.update(entry)
        (Path(self.world.state) / sb.BARE_PANES_FILE).unlink(missing_ok=True)      # nothing remembered of any pane: every case starts as a first run
        self.world.herdr.closed.clear()
        self.world.herdr.plain_terminals = [base]
        return base

    def test_the_chief_of_staff_closes_an_idle_bare_shell_inside_a_fleet_worktree(self):   # S11
        self.bare_world()
        code, out, err = self.main("close-pane", "w1:p90")
        self.assertEqual((code, self.world.herdr.closed), (1, []), "the first run only notes its revision")
        self.assertIn("not been seen idle", err)
        self.world.tick(11 * 60)
        code, out, err = self.main("close-pane", "w1:p90")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.world.herdr.closed, ["w1:p90"])
        (row,) = self.rows("fleetpane.closed")
        self.assertEqual((row["detail"]["by"], row["detail"]["pane"]), ("chief-of-staff", "w1:p90"))
        self.assertTrue(row["detail"]["cwd"].endswith("wt-bare"))
        self.assertNotIn("command", json.dumps(row))

    # (guard, variant) -> (marker the refusal names, what a build WITHOUT the guard does: "closes" or None when another check refuses first)
    GUARD_CASES = {
        ("own-pane", "env"): ("the one you are in", "closes"),
        ("listed", "absent"): ("is not listed", None),
        ("unnamed", "pane-health record only"): ("is named by an agent record", "closes"),
        ("unnamed", "herdr agent list only"): ("is named by an agent record", "closes"),
        ("bare-shell", "a job runs"): ("has a foreground job", "closes"),
        ("bare-shell", "no process reported"): ("has a foreground job", "closes"),
        ("worktree", "outside any worktree"): ("not inside a fleet worktree", "closes"),
        ("worktree", "below an agent's own cwd"): ("not inside a fleet worktree", "closes"),
        ("idle", "first run"): ("not been seen idle", "closes"),
    }

    def break_guard(self, guard, variant):
        """The one fact that makes exactly `guard` fail, in the way `variant` says, on an otherwise closable pane. Returns the pane id."""
        self.bare_world()
        plain = self.world.herdr.plain_terminals[0]
        pane = "w1:p90"
        if guard == "own-pane":
            os.environ["HERDR_PANE_ID"] = pane
            os.environ[sb.SESSION_ENV] = self.world.sessions["chief-of-staff"]
        elif guard == "listed":
            self.world.herdr.plain_terminals = []
        elif guard == "unnamed" and variant == "pane-health record only":
            sb.load_module("registry").upsert(str(self.world.state), "ghost", {"pane": pane, "session": "ses_x"})   # a registry row only: the pane an agent record holds
        elif guard == "unnamed":   # herdr's own agent list names a pane that is no fleet agent (a session with no fleet metadata)
            self.world.herdr.plain_terminals = []
            session = self.world.v2.create_session({})
            pane = self.world.herdr.new_pane_id()
            self.world.herdr.add(pane, session, "idle", program="zsh")
            self.world.herdr.panes[pane].update({"cwd": plain["cwd"], "foreground_cwd": plain["cwd"], "revision": 7})
        elif guard == "bare-shell" and variant == "a job runs":
            plain["processes"] = ["vim"]
        elif guard == "bare-shell":
            plain["processes"] = []
        elif guard == "worktree" and variant == "outside any worktree":
            plain["cwd"] = plain["foreground_cwd"] = "/tmp"
        elif guard == "worktree":   # the owner's shell in a directory below an agent's own cwd (a repository root), not in a registered worktree
            root = self.home / "repo-root"
            (root / "docs").mkdir(parents=True, exist_ok=True)
            sb.load_module("registry").upsert(str(self.world.state), "orch", {"pane": "w9:p9", "session": "ses_y", "cwd": str(root)})
            plain["cwd"] = plain["foreground_cwd"] = str(root / "docs")
        elif guard == "idle":
            pass
        else:
            raise AssertionError("a case with no setup: %s / %s" % (guard, variant))
        return pane

    def close_pane_twice(self, pane):
        self.main("close-pane", pane)
        self.world.tick(11 * 60)
        return self.main("close-pane", pane)

    def check_guard(self, guard, variant):
        marker, without = self.GUARD_CASES[(guard, variant)]
        pane = self.break_guard(guard, variant)
        code, out, err = self.main("close-pane", pane) if guard == "idle" else self.close_pane_twice(pane)
        self.assertEqual((code, self.world.herdr.closed), (1, []), err)
        self.assertIn(marker, err)
        refused = self.rows("fleetpane.close_refused")[-1]
        self.assertIn(marker, refused["detail"]["why"])
        self.assertIn("cwd", refused["detail"])
        mutant = tuple(g for g in sb.BARE_PANE_GUARDS if g[0] != guard)      # the same case on a build without this guard
        with mock.patch.object(sb, "BARE_PANE_GUARDS", mutant):
            code, out, err = self.main("close-pane", pane)          # the first run notes the revision (and closes, when the idle guard is the one removed)
            if not self.world.herdr.closed:
                self.world.tick(11 * 60)
                code, out, err = self.main("close-pane", pane)
        if without == "closes":
            self.assertEqual((code, self.world.herdr.closed), (0, [pane]), "without the %s guard (%s) it closes: %s" % (guard, variant, err))
        else:
            self.assertEqual((code, self.world.herdr.closed), (1, []), "a pane herdr does not have cannot be closed by any build")

    def test_the_guard_table_is_whole_and_every_guard_has_a_case(self):   # S11a completeness
        guards = [g for g, _ in sb.bare_pane_guards()]
        self.assertEqual(guards, ["own-pane", "listed", "unnamed", "bare-shell", "worktree", "idle"])
        self.assertEqual({g for g, _ in self.GUARD_CASES}, set(guards), "every guard has at least one case, and no case names a guard that is not in the table")
        for guard, variant in self.GUARD_CASES:
            self.assertTrue(getattr(type(self), "test_guard_%s__%s" % (guard.replace("-", "_"), re.sub(r"\W+", "_", variant)), None), (guard, variant))

    def test_every_guard_denies_by_default_on_a_missing_empty_or_unreadable_input(self):   # the default-deny table: one row per guard
        base = {"pane": "w1:p90", "entry": {"cwd": "/x", "foreground_cwd": "/x", "revision": 3}, "held": [], "processes": [{"name": "zsh"}], "worktrees": {"/x"},
                "discovery": types.SimpleNamespace(agents={}), "health": {"agents": {}}, "window": 10, "now": 10 ** 6, "seen": {"revision": 3, "since": 0}}
        self.assertEqual([g(base) for _, g in sb.bare_pane_guards()], [None] * 6, "the base case passes every guard")
        denies = {"listed": {"entry": None}, "bare-shell": {"processes": []}, "worktree": {"entry": {}}, "idle": {"seen": None}}
        not_input_guards = {"own-pane": "reads the caller's environment, which has nothing to be missing", "unnamed": "absence of a name IS the pass; its unreadable inputs raise before the guards (tested through the command)"}
        self.assertEqual(set(denies) | set(not_input_guards), {g for g, _ in sb.bare_pane_guards()})
        for guard, change in denies.items():
            for label, ctx in ((guard, dict(base, **change)),):
                self.assertTrue(dict(sb.bare_pane_guards())[guard](ctx), "%s denies on %s" % (guard, change))
        for guard, change in (("worktree", {"entry": {"cwd": "", "foreground_cwd": None}}), ("idle", {"entry": {"cwd": "/x", "foreground_cwd": "/x"}}), ("worktree", {"worktrees": set()})):
            self.assertTrue(dict(sb.bare_pane_guards())[guard](dict(base, **change)), (guard, change))

    def test_an_unreadable_input_of_the_context_refuses_the_close(self):   # unreadable: herdr's pane list, agent list, process list, the pane-health record
        for label, patch in (("pane list", mock.patch.object(sb.HerdrClient, "pane_list", side_effect=sb.HerdrError("down", "herdr is down"))),
                             ("agent list", mock.patch.object(sb.HerdrClient, "agent_list", side_effect=sb.HerdrError("down", "herdr is down"))),
                             ("process list", mock.patch.object(sb.HerdrClient, "pane_process_info", side_effect=sb.HerdrError("down", "herdr is down")))):
            with self.subTest(label):
                self.bare_world()
                self.main("close-pane", "w1:p90")
                self.assertEqual(self.world.herdr.closed, [], "the first run only notes it")
                self.world.tick(11 * 60)
                with patch:
                    code, out, err = self.main("close-pane", "w1:p90")
                self.assertEqual((code, self.world.herdr.closed), (1, []), err)
                self.assertIn("cannot be read", err)
        self.bare_world()
        self.main("close-pane", "w1:p90")
        self.world.tick(11 * 60)
        (Path(self.world.state) / "registry.json").write_bytes(b"{not json")   # the agent list the guards read
        code, out, err = self.main("close-pane", "w1:p90")
        self.assertEqual((code, self.world.herdr.closed), (1, []), err)
        self.assertIn("cannot be read", err)

    def test_a_pane_an_agent_holds_changed_between_looks_or_unreadable_is_never_closed(self):   # S11b
        self.bare_world()
        self.main("close-pane", "w1:p90")
        self.world.tick(11 * 60)
        agent_pane = self.world.panes["worker"]
        code, out, err = self.main("close-pane", agent_pane)
        self.assertEqual((code, self.world.herdr.closed), (1, []), err)
        self.assertIn("named by an agent record", err)
        real, calls = sb.bare_pane_problem, []

        def owner_changes(*args):
            calls.append(1)
            if len(calls) == 2:
                self.world.herdr.plain_terminals[0]["processes"] = ["vim"]   # a job started between the first look and the close
            return real(*args)

        with mock.patch.object(sb, "bare_pane_problem", owner_changes):
            code, out, err = self.main("close-pane", "w1:p90")
        self.assertEqual((len(calls), code, self.world.herdr.closed), (2, 1, []), err)
        with mock.patch.object(sb.HerdrClient, "pane_list", side_effect=sb.HerdrError("down", "herdr is down")):
            code, out, err = self.main("close-pane", "w1:p90")
        self.assertEqual((code, self.world.herdr.closed), (1, []), err)
        self.assertEqual(len(self.rows("fleetpane.close_refused")), 4)

    def test_only_the_chief_of_staff_may_close_a_pane_no_record_names(self):   # S11c
        self.bare_world()
        self.world.add_agent("cos", fleet={"role": "coder"})            # named like the Chief of Staff, without the role
        self.main("close-pane", "w1:p90")
        self.world.tick(11 * 60)
        callers = [("orch-a", None), ("worker", None), ("cos", None), ("chief-of-staff", ("unknown", "an uncertain identity"))]
        for who, kind in callers:
            with self.subTest(who=who):
                self.as_agent(who)
                with mock.patch.object(sb, "gates_caller_kind", return_value=kind) if kind else mock.patch.object(sb, "BARE_PANES_FILE", sb.BARE_PANES_FILE):
                    code, out, err = self.main("close-pane", "w1:p90")
                self.assertEqual((code, self.world.herdr.closed), (1, []), err)
                self.assertIn("only the Chief of Staff", err)
        self.assertEqual(len(self.rows("fleetpane.close_refused")), 5, "each refusal is audited with the caller")

    def test_every_path_in_the_table_is_taken_by_a_real_command_and_no_other_path_is(self):   # the paths table, proved by behaviour
        seen = []
        real_adopt, real_repoint = sb.adopt_workers, sb.repoint_workers
        with mock.patch.object(sb, "adopt_workers", lambda engine, path, *a, **k: (seen.append(path), real_adopt(engine, path, *a, **k))[1]), \
                mock.patch.object(sb, "repoint_workers", lambda engine, names, heir, path, by: (seen.append(path), real_repoint(engine, names, heir, path, by))[1]):
            self.main("move", "2", "--to", "10")                                            # move
            self.worker("w-pass", "gone", charter=10)
            self.daemon_pass()                                                              # pass
            self.main("retire", "orch-a")                                                   # retire
            self.launch_orchestrator("orch-new")                                            # relaunch, replace
            self.retired_orphan("w-close", "gone")
            self.main("retire", "w-close", "--close")                                       # close
        self.assertEqual(set(seen), set(sb.ADOPT_PATHS))
        with self.assertRaises(ValueError):
            sb.write_boss_records(self.world.new_engine(), None, [(None, None, "x", "y")], "invented", "x")

    def test_an_entry_the_boss_record_reader_would_drop_is_kept_when_a_boss_is_written(self):   # the strict table is the base of the write
        self.worker("w1", "gone", charter=1)
        path = self.record_path()
        path.write_text(json.dumps({"overrides": {"stray": {"note": "not a boss entry"}}}))
        self.daemon_pass()
        self.assertEqual(self.boss("w1"), "orch-a")
        self.assertIn("stray", json.loads(path.read_text())["overrides"])

    def test_a_boss_that_is_back_or_an_heir_that_is_gone_since_the_plan_stops_the_write(self):   # judged again under the lock
        self.worker("w1", "orch-late", charter=1)
        real = sb._read_strict_records

        def boss_comes_back(state):
            records = real(state)
            self.world.add_agent("orch-late", fleet={"role": "orchestrator", "charter": 1})
            return records

        with mock.patch.object(sb, "_read_strict_records", boss_comes_back):
            self.daemon_pass()
        self.assertEqual(self.boss("w1"), "orch-late")
        self.assertEqual([r for r in self.rows() if r["detail"]["worker"] == "w1"], [])

    def test_a_damaged_record_stops_every_other_path_too_and_the_problem_is_said(self):   # S9 on retire, launch, move and close
        self.worker("w1", "orch-a", charter=1)
        self.world.herdr.panes[self.world.panes["worker"]]["status"] = "idle"
        (Path(self.world.state) / "boss-overrides.json").write_bytes(b"{not json")
        before = (Path(self.world.state) / "boss-overrides.json").read_bytes()
        code, out, err = self.main("move", "2", "--to", "10")
        self.assertIn("is not valid JSON: no worker was re-pointed", err)
        self.assertEqual(self.boss("worker"), "orch-a")
        code, out, err = self.main("retire", "orch-a")
        self.assertIn("were not re-pointed", err)
        self.assertEqual(self.boss("w1"), "orch-a", "orch-a is retired but its workers keep the record they had")
        code, out, err = self.launch_orchestrator("orch-b2")
        self.assertIn("were not re-pointed", err + out)
        self.retired_orphan("w9", "gone")
        code, out, err = self.main("retire", "w9", "--close")
        self.assertEqual((code, self.world.herdr.closed), (1, []), err)
        self.assertEqual((Path(self.world.state) / "boss-overrides.json").read_bytes(), before)
        self.assertEqual(self.rows(), [])

    def put_retired(self, name, record):   # the registry is the one source (#903); retired.json is derived output, so a hand-written file is never read
        reg = sb.load_module("registry")
        reg.unretire(self.world.state, name)
        reg.retire(self.world.state, name, record["by"], record["reason"], session=record["session"] or None, now=record["at"])
        if not record["session"]:
            reg._mutate(self.world.state, lambda doc: (doc["retired"][name].update(session=record["session"]) or True, [], None))

    def test_a_live_boss_whose_retired_record_names_no_session_keeps_its_worker(self):   # S8: a retirement covers only the session it names
        self.worker("w1", "orch-a", charter=1)
        for label, record in (("no session", {"at": 1, "by": "x", "reason": "r", "session": None}), ("another session", {"at": 1, "by": "x", "reason": "r", "session": "ses_old"}),
                              ("an empty session", {"at": 1, "by": "x", "reason": "r", "session": ""})):
            with self.subTest(label):
                self.put_retired("orch-a", record)
                self.daemon_pass()
                self.assertEqual(self.boss("w1"), "orch-a", "orch-a is live: nothing to fill")
                self.assertEqual([r for r in self.rows() if r["detail"]["worker"] == "w1"], [])
        self.put_retired("orch-a", {"at": 1, "by": "x", "reason": "r", "session": self.world.sessions["orch-a"]})
        self.daemon_pass()
        self.assertEqual(self.boss("w1"), "chief-of-staff", "a retirement that names this session does count (charter 1 has no other orchestrator)")

    def test_a_live_heir_whose_retired_record_names_no_session_is_still_an_heir(self):   # S8: the heir side of the same rule
        self.worker("w1", "gone", charter=1)
        self.put_retired("orch-a", {"at": 1, "by": "x", "reason": "r", "session": None})
        self.daemon_pass()
        self.assertEqual(self.boss("w1"), "orch-a")

    def test_the_caller_is_judged_by_role_not_by_name(self):   # U3 S11c: a real Chief of Staff under another name is allowed, an agent named for the role without it is refused
        self.bare_world()
        sid = self.world.sessions["chief-of-staff"]
        self.world.v2.sessions[sid]["metadata"]["fleet"]["role"] = "coder"            # the agent NAMED chief-of-staff has no role now
        self.world.add_agent("deputy", fleet={"role": "chief-of-staff"})
        self.as_agent("chief-of-staff")
        code, out, err = self.main("close-pane", "w1:p90")
        self.assertEqual((code, self.world.herdr.closed), (1, []))
        self.assertIn("only the Chief of Staff", err)
        self.as_agent("deputy")
        self.main("close-pane", "w1:p90")
        self.world.tick(11 * 60)
        code, out, err = self.main("close-pane", "w1:p90")
        self.assertEqual((code, self.world.herdr.closed), (0, ["w1:p90"]), err)

    def test_only_the_heir_adopts_before_a_close_and_another_caller_adopts_nothing(self):   # S12: adopt_before_close for any caller would pass the other tests
        self.retired_orphan("w1", "gone", charter=1)                       # its heir is orch-a (charter 1), not the Chief of Staff
        before = {f: ((Path(self.world.state) / f).read_bytes() if (Path(self.world.state) / f).exists() else None) for f in (sb.RETIRED_FILE, "boss-overrides.json")}
        self.as_agent("chief-of-staff")
        code, out, err = self.main("retire", "w1", "--close")
        self.assertEqual((code, self.world.herdr.closed), (1, []), err)
        self.assertIn("may not close w1's pane", err)
        self.assertEqual([r for r in self.rows() if r["detail"]["worker"] == "w1"], [], "the Chief of Staff is not its heir: 0 adoption rows")
        self.assertEqual({f: ((Path(self.world.state) / f).read_bytes() if (Path(self.world.state) / f).exists() else None) for f in before}, before)
        self.daemon_pass()                                                   # the next pass gives it to its heir, who then closes it as its boss
        self.as_agent("orch-a")
        code, out, err = self.main("retire", "w1", "--close")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.world.herdr.closed, [self.world.panes["w1"]])
        (row,) = [r for r in self.rows() if r["detail"]["worker"] == "w1"]
        self.assertEqual((row["detail"]["heir"], row["detail"]["path"], row["detail"]["by"]), ("orch-a", "pass", sb.ADOPT_BY_DAEMON))

    # ---- the family: every reader of a worker's boss
    @staticmethod
    def scan(sources):
        """{"file:function"} of every function in the given {file: source text} that reads `reports_to` raw (`.get("reports_to")` or `["reports_to"]`)."""
        import ast
        found = set()
        for rel, text in sources.items():
            def walk(node, stack):
                for child in ast.iter_child_nodes(node):
                    if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                        walk(child, stack + [child.name])
                        continue
                    if (isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute) and child.func.attr == "get" and child.args
                            and isinstance(child.args[0], ast.Constant) and child.args[0].value == "reports_to") \
                            or (isinstance(child, ast.Subscript) and isinstance(child.slice, ast.Constant) and child.slice.value == "reports_to"
                                and isinstance(child.ctx, ast.Load)):
                        found.add("%s:%s" % (rel, ".".join(stack[:1] if not stack or not stack[0][0].isupper() else stack[-1:])))
                    walk(child, stack)
            walk(ast.parse(text), [])
        return found

    def sites(self):
        names = [str(p.relative_to(REPO)) for p in SWITCHBOARD_SOURCE_FILES] + sorted(str(p.relative_to(REPO)) for p in (REPO / "bin").glob("*.py"))   # the entry and every part, from the one list
        return self.scan({rel: (REPO / rel).read_text() for rel in names})

    def test_every_reader_of_a_workers_boss_is_in_the_table_and_the_table_has_no_stale_member(self):   # S15
        moved = {"bin/fleet-switchboard:live_cloud_by_lane": "bin/switchboard/heavy_budget.py:live_cloud_by_lane", "bin/fleet-switchboard:cloud_sender": "bin/switchboard/heavy_budget.py:cloud_sender"}   # S9: the daemon's table still names the entry for this one; the function moved, the table's text is not changed here
        self.assertEqual(self.sites(), {moved.get(k, k) for k in sb.BOSS_READ_SITES}, "a new raw reader must go through boss_name, or be named in BOSS_READ_SITES with its reason")

    def test_the_scan_finds_a_raw_reader_when_one_is_planted(self):   # S15 mutant: the real scan, fed a planted source, reports it
        planted = {"bin/planted.py": "def load_row(o):\n    return o.fleet.get('reports_to') == 'x'\n\ndef other(o):\n    return o.fleet['reports_to']\n\ndef safe(o):\n    return boss_name(o)\n"}
        self.assertEqual(self.scan(planted), {"bin/planted.py:load_row", "bin/planted.py:other"})
        table = set(sb.BOSS_READ_SITES) | {"bin/planted.py:other"}      # a table that names only one of the two planted readers
        self.assertNotEqual(self.sites() | self.scan(planted), table, "the table test fails on the planted reader the table does not name")

    def test_an_adopted_worker_is_seen_under_its_heir_by_every_behavioural_reader(self):   # S15
        self.worker("w1", "gone", charter=1)
        self.daemon_pass()
        engine = self.world.new_engine()
        discovery = engine.discover(self.world.clock.now())
        obs = discovery.agents["w1"]
        readers = {
            "boss_name": lambda: sb.boss_name(discovery, obs),
            "notice_boss": lambda: sb.notice_boss(engine, "w1"),
            "work rows": lambda: next(r["reports_to"] for r in sb.EngineWorkHost(engine).agents() if r["name"] == "w1"),
            "reattach caller rule (its heir may reattach)": lambda: "orch-a" if (self.as_agent("orch-a"), sb.reattach_caller_problem(engine, self.world.route, self.world.clock.now, discovery, "w1"))[1] is None else None,
        }
        for label, read in readers.items():
            with self.subTest(reader=label):
                self.assertEqual(read(), "orch-a")


class TestMoveAnAsk(LanesCase):
    def setUp(self):
        super().setUp()
        self.as_agent("chief-of-staff")
        self.before = self.gh.body(2)
        self.before_labels = [l["name"] for l in self.gh.record(2)["labels"]]
        patcher = mock.patch.object(sb, "owner_terminal_problem", return_value=None)   # the tests are no terminal: the person check is patched, and tested below
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_s1_the_ask_changes_parent_and_nothing_else(self):
        code, out, err = self.main("move", "2", "--to", "10")
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.parents(), [10], "1 parent link, on charter 10")
        self.assertEqual(self.gh.writes, [(10, {"sub_issue_id": 1002, "replace_parent": True})], "one write, the parent link")
        self.assertEqual(getattr(self.gh, "patches", []), [], "0 edits to the ask's body")
        self.assertEqual(self.gh.body(2), self.before)
        self.assertEqual([l["name"] for l in self.gh.record(2)["labels"]], self.before_labels)
        self.assertEqual(getattr(self.gh, "comments", []), [], "0 comments written")
        self.assertEqual(self.gh.issues[2]["intent"], "Fix the agents")
        self.assertIn("moved ask #2 from charter #1 to charter #10", out)

    def test_s2_routing_follows_and_each_orchestrator_gets_one_notice(self):
        self.world.engine.intents = None
        reader = sb.IntentReader(FAKE_GH, FAKE_REPO, self.gh, self.world.clock.now, 5)
        self.assertEqual(reader.parent(2), 1)
        code, out, err = self.main("move", "2", "--to", "10")
        self.assertEqual(code, 0, err)
        reader.invalidate(2)   # what the sub-issue webhook does in the daemon
        self.assertEqual(reader.parent(2), 10)
        self.assertEqual((len(self.world.admissions("orch-a")), len(self.world.admissions("orch-b"))), (1, 1))
        self.assertEqual(self.world.admissions("worker"), [])

    def test_s17_the_handover_note_has_six_sections_and_is_sent_once(self):
        self.main("move", "2", "--to", "10")
        (note,) = [a["text"] for a in self.world.admissions("orch-b")]
        for heading in ("State", "Pull requests and heads", "Branches", "Workers", "Waits", "Reminders"):
            self.assertIn("## %s" % heading, note)
        self.assertIn("#40 at %s" % ("a" * 40), note)
        self.assertNotIn("#41", note, "a closed pull request is not handed over")
        self.assertIn("switchboard/widget-fix", note)
        self.assertIn("worker (reports to orch-a)", note)
        self.assertIn("label: me:awaiting-cos", note)

    def test_s12_the_workers_follow_the_ask_and_the_old_notice_names_them(self):
        self.main("move", "2", "--to", "10")
        sid = self.world.sessions["worker"]
        self.assertEqual(self.world.v2.sessions[sid]["metadata"]["fleet"]["reports_to"], "orch-a", "the session's own metadata is never rewritten")   # #838: the boss RECORD moves the worker, see TestAdoption
        (notice,) = [a["text"] for a in self.world.admissions("orch-a")]
        self.assertIn("worker", notice)
        self.assertIn("they now report to orch-b", notice)

    def test_s15_the_remaining_asks_of_the_old_charter_are_listed(self):
        code, out, _ = self.main("move", "2", "--to", "10")
        self.assertIn("charter #1 still holds 3 open ask(s)", out)
        for number in (4, 5, 6):
            self.assertIn("  #%d  " % number, out)
        self.assertNotIn("  #2  ", out)
        self.assertNotIn("  #7  ", out, "a closed ask is not listed")

    def test_s16_the_old_orchestrators_reminders_on_the_ask_are_carried(self):
        code, out, _ = self.main("move", "2", "--to", "10")
        self.assertIn("reminders: 2 carried", out)
        held = {(r["issue"], r["to"]) for r in sb.read_reminders(self.world.state)}
        self.assertEqual(held, {(2, "orch-b"), (4, "orch-a")}, "0 on the old orchestrator for the moved ask; another ask's reminder stays")

    def test_s16_without_a_new_orchestrator_they_are_cancelled(self):
        self.world.engine = None
        sid = self.world.sessions.pop("orch-b")
        self.world.v2.sessions[sid]["metadata"]["fleet"]["role"] = "coder"
        code, out, _ = self.main("move", "2", "--to", "10")
        self.assertIn("reminders: 2 cancelled", out)
        self.assertIn("no orchestrator is running charter #10", out)
        self.assertEqual([r["issue"] for r in sb.read_reminders(self.world.state)], [4])

    def block_named(self):
        """The live shape: the orchestrators carry no charter number in their metadata; each charter's own block names its orchestrator."""
        for name in ("orch-a", "orch-b"):
            fleet = self.world.v2.sessions[self.world.sessions[name]]["metadata"]["fleet"]
            del fleet["charter"]
            fleet["repo"] = FAKE_REPO
            sb.load_module("registry").set_charter(self.world.state, name, None, "test")   # #969: nor does the registry row: the charter's own block names the orchestrator
        self.gh.bodies = {1: "```yaml\norchestrator: orch-a\nstatus: active\n```\n", 10: "```yaml\norchestrator: orch-b\nstatus: active\n```\n"}

    def notice_lines(self):
        return [e for e in self.world.audit() if e["event"] == "lanes.move.notice"]

    def test_s1_orchestrators_named_only_by_the_charter_block_are_told_and_audited(self):
        self.block_named()
        code, out, err = self.main("move", "2", "--to", "10")
        self.assertEqual((code, err), (0, ""), out)
        (note,) = [a["text"] for a in self.world.admissions("orch-b")]
        self.assertEqual(sum("## %s" % h in note for h in sb.load_module("lanes").HANDOVER_SECTIONS), 6)
        self.assertEqual(len(self.world.admissions("orch-a")), 1)
        lines = self.notice_lines()
        self.assertEqual(sorted((l["detail"]["recipient"], l["detail"]["outcome"]) for l in lines), [("orch-a", "sent"), ("orch-b", "sent")])
        self.assertIn("reminders: 2 carried", out)
        held = {(r["issue"], r["to"]) for r in sb.read_reminders(self.world.state)}
        self.assertEqual(held, {(2, "orch-b"), (4, "orch-a")}, "the reminders follow the block-named orchestrator")

    def test_s5_a_charter_block_that_names_no_live_orchestrator_falls_back_to_the_metadata(self):
        self.gh.bodies = {10: "```yaml\norchestrator: nobody-here\n```\n"}
        code, out, err = self.main("move", "2", "--to", "10")
        self.assertEqual((code, len(self.world.admissions("orch-b"))), (0, 1), err)

    def skipped_for_new(self):
        code, out, err = self.main("move", "%s#2" % FAKE_REPO, "--to", "%s#10" % FAKE_REPO)
        self.assertEqual((code, self.parents(), self.world.admissions("orch-b")), (1, [10], []), err + out)
        self.assertEqual([l["detail"]["outcome"] for l in self.notice_lines() if l["detail"]["role"] == "new orchestrator"], ["skipped"])

    def test_a_body_naming_an_orchestrator_of_another_repository_tells_no_one(self):
        self.block_named()
        fleet = self.world.v2.sessions[self.world.sessions["orch-b"]]["metadata"]["fleet"]
        fleet["repo"] = "other-org/other-repo"
        self.skipped_for_new()

    def test_a_prose_line_before_the_block_does_not_name_the_orchestrator(self):
        self.block_named()
        self.gh.bodies[10] = "Notes:\norchestrator: orch-b\n\n```yaml\norchestrator: platform\n```\n"
        self.skipped_for_new()

    def test_a_body_naming_a_coder_tells_no_one(self):
        self.block_named()
        self.gh.bodies[10] = "```yaml\norchestrator: worker\n```\n"
        sid = self.world.sessions["orch-b"]
        self.world.v2.sessions[sid]["metadata"]["fleet"]["role"] = "coder"
        self.skipped_for_new()

    def test_two_metadata_candidates_for_one_charter_tell_no_one(self):
        self.world.add_agent("orch-c", fleet={"role": "orchestrator", "charter": 10})
        self.skipped_for_new()

    def test_s6_the_audit_lines_hold_the_recipient_outcome_and_reason_and_never_the_text(self):
        self.main("move", "2", "--to", "10")
        lines = self.notice_lines()
        self.assertEqual(len(lines), 2)
        for line in lines:
            self.assertEqual(sorted(line["detail"]), ["outcome", "reason", "recipient", "role"])
            self.assertNotIn("## State", json.dumps(line))

    def test_s3_with_no_findable_orchestrator_the_ask_is_moved_one_line_says_skipped_and_the_exit_is_1(self):
        sid = self.world.sessions.pop("orch-b")
        self.world.v2.sessions[sid]["metadata"]["fleet"]["role"] = "coder"
        code, out, err = self.main("move", "2", "--to", "10")
        self.assertEqual(code, 1)
        self.assertEqual(self.parents(), [10])
        self.assertIn("no orchestrator is running charter #10", out)
        self.assertIn("handover note (no orchestrator is running charter #10)", err)
        skipped = [l for l in self.notice_lines() if l["detail"]["outcome"] == "skipped"]
        self.assertEqual(len(skipped), 1)
        self.assertIn("charter #10", skipped[0]["detail"]["reason"])

    def test_s4_a_failed_send_to_the_new_orchestrator_does_not_stop_the_old_notice(self):
        real = sb.Switchboard.send

        def send(engine, sender, recipient, *a, **k):
            if recipient == "orch-b":
                raise RuntimeError("herdr is down")
            return real(engine, sender, recipient, *a, **k)
        with mock.patch.object(sb.Switchboard, "send", send):
            code, out, err = self.main("move", "2", "--to", "10")
        self.assertEqual(code, 1)
        self.assertEqual(self.parents(), [10])
        self.assertEqual((len(self.world.admissions("orch-a")), len(self.world.admissions("orch-b"))), (1, 0))
        outcomes = sorted((l["detail"]["recipient"], l["detail"]["outcome"]) for l in self.notice_lines())
        self.assertEqual(outcomes, [("orch-a", "sent"), ("orch-b", "failed")])

    def test_s3_a_refused_write_leaves_the_ask_under_its_charter_and_names_the_step(self):
        self.gh.fail_write = True
        code, out, err = self.main("move", "2", "--to", "10")
        self.assertEqual(code, 1)
        self.assertEqual(self.parents(), [1], "never 0 parent links")
        self.assertIn("step 're-parent'", err)
        self.assertEqual(self.world.admissions("orch-a") + self.world.admissions("orch-b"), [])
        self.assertEqual(len(sb.read_reminders(self.world.state)), 3, "nothing else was done")

    def test_s3_a_failure_after_the_move_says_the_ask_is_moved_and_which_steps_failed(self):
        with mock.patch.object(sb.Switchboard, "send", side_effect=RuntimeError("herdr is down")):
            code, out, err = self.main("move", "2", "--to", "10")
        self.assertEqual(code, 1)
        self.assertEqual(self.parents(), [10])
        self.assertIn("the ask is moved, but these steps failed", err)
        self.assertIn("handover note to orch-b", err)
        self.assertIn("charter #1 still holds 3", out, "the remaining list is still given")

    def test_a_write_that_does_not_take_is_caught_by_the_read_back(self):
        real = self.gh.serve

        def serve(argv, kwargs):
            if "--method" in argv:
                self.gh.writes.append(json.loads(kwargs["input"]))
                return subprocess.CompletedProcess(argv, 0, "{}", "")   # accepted, parent unchanged
            return real(argv, kwargs)
        self.gh.serve = serve
        code, out, err = self.main("move", "2", "--to", "10")
        self.assertEqual(code, 1)
        self.assertIn("step 'verify'", err)
        self.assertEqual(self.parents(), [1])
        self.assertEqual(self.world.admissions("orch-b"), [], "nobody was told of a move that did not happen")

    def test_a_pull_request_that_cannot_be_read_says_so_in_the_note(self):
        self.gh.pulls = {}   # the timeline names #40, its pull is a KeyError in the fake: make the read fail like gh
        real = self.gh.serve

        def serve(argv, kwargs):
            if "/pulls/" in argv[2]:
                return subprocess.CompletedProcess(argv, 1, "", "gh: HTTP 500\n")
            return real(argv, kwargs)
        self.gh.serve = serve
        self.assertEqual(self.main("move", "2", "--to", "10")[0], 0)
        (note,) = [a["text"] for a in self.world.admissions("orch-b")]
        self.assertIn("- not read (", note)

    def test_someone_else_moving_it_first_stops_this_one_with_nothing_written(self):
        real = self.gh.serve
        seen = []

        def serve(argv, kwargs):
            if argv[2].endswith("/issues/2/parent"):
                seen.append(1)
                if len(seen) == 2:   # the read just before the write: another move got there first
                    self.gh.issues[2]["parent"] = 10
            return real(argv, kwargs)
        self.gh.serve = serve
        code, _, err = self.main("move", "2", "--to", "10")
        self.assertEqual((code, self.gh.writes), (1, []))
        self.assertIn("moved by someone else", err)

    def test_a_shell_that_is_not_established_as_the_owners_terminal_is_refused(self):
        os.environ.pop("HERDR_PANE_ID", None)
        with mock.patch.object(sb, "owner_terminal_problem", return_value="standard input and output are not a terminal"):
            code, _, err = self.main("move", "2", "--to", "10")
        self.assertEqual(code, 1)
        self.assertIn("only the chief-of-staff or the operator", err)
        self.assertIn("unidentified caller", err)
        self.assertEqual((self.gh.writes, self.parents()), ([], [1]))
        self.assertEqual(len([e for e in self.world.audit() if e["event"] == "lanes.move.refused"]), 1)

    def test_an_uncertain_identity_is_refused_audited_and_nothing_is_written(self):
        with mock.patch.object(sb, "caller_fleet", side_effect=sb.IdentityUncertain("two panes claim this session")):
            code, _, err = self.main("move", "2", "--to", "10")
        self.assertEqual(code, 1)
        self.assertIn("unidentified caller", err)
        self.assertEqual((self.gh.writes, self.parents()), ([], [1]))
        self.assertEqual(len([e for e in self.world.audit() if e["event"] == "lanes.move.refused"]), 1)

    def test_the_operator_in_a_plain_shell_may_move(self):
        os.environ.pop("HERDR_PANE_ID", None)
        code, out, err = self.main("move", "2", "--to", "10")
        self.assertEqual((code, self.parents()), (0, [10]), err)

    def test_s11_anyone_else_is_refused_audited_and_nothing_changes(self):
        for who in ("orch-a", "orch-b", "worker"):
            with self.subTest(who=who):
                self.as_agent(who)
                code, _, err = self.main("move", "2", "--to", "10")
                self.assertEqual(code, 1)
                self.assertIn("only the chief-of-staff or the operator", err)
                self.assertEqual((self.gh.writes, self.parents()), ([], [1]))
        refused = [e for e in self.world.audit() if e["event"] == "lanes.move.refused"]
        self.assertEqual(len(refused), 3)

    def test_what_cannot_move_is_refused_with_nothing_written(self):
        for argv, text in ((("2", "--to", "2"), "cannot be moved to itself"), (("1", "--to", "10"), "is a charter"),
                           (("2", "--to", "4"), "not a charter"), (("2", "--to", "11"), "closed"), (("2", "--to", "12"), "is a pull request"),
                           (("13", "--to", "10"), "is a pull request"), (("2", "--to", "999"), "cannot read"),
                           (("2", "--to", "acme/other#10"), "same repository"), (("acme/other#2", "--to", "acme/other#10"), "not a watched repository"),
                           (("3", "--to", "10"), "work item"), (("7", "--to", "10"), "only an open issue counts"),
                           (("2", "--to", "1"), None)):
            with self.subTest(argv=argv):
                code, out, err = self.main("move", *argv)
                if text is None:
                    self.assertEqual((code, "nothing to do" in out), (0, True))
                else:
                    self.assertEqual(code, 2)
                    self.assertIn(text, err)
                self.assertEqual(self.gh.writes, [])

    def test_an_excluded_repository_is_refused_with_nothing_written(self):
        self.write_config({"opencode": FAKE_OPENCODE, "herdr": FAKE_HERDR, "gh": FAKE_GH, "intent_repo": FAKE_REPO,
                           "excluded_repos": [FAKE_REPO]})
        code, _, err = self.main("move", "2", "--to", "10")
        self.assertEqual(code, 2)
        self.assertIn("excluded", err)
        self.assertEqual((self.gh.writes, self.parents()), ([], [1]))

    def test_a_target_whose_state_cannot_be_read_is_refused_with_nothing_written(self):
        real = self.gh.serve

        def serve(argv, kwargs):
            if argv[2].endswith("/issues/10"):
                return subprocess.CompletedProcess(argv, 1, "", "gh: HTTP 500\n")
            return real(argv, kwargs)
        self.gh.serve = serve
        code, _, err = self.main("move", "2", "--to", "10")
        self.assertEqual((code, self.gh.writes), (2, []))
        self.assertIn("cannot read", err)

    def test_the_lab_flag_is_only_for_the_lab(self):
        os.environ.pop(sb.LAB_ENV, None)
        code, _, err = self.main("move", "2", "--to", "10", "--from", "chief-of-staff")
        self.assertEqual(code, 1)
        self.assertIn("only for the Lab", err)
        self.assertEqual(self.gh.writes, [])


class TestPaneExitBoundaries(TestPaneExit):
    """#1030 rev-2: every guard, boundary, recipient, name match and config read of the pane-exit code has a row here. The rows are derived from the code
    (the completeness tests read it with ast); a mutant of each (a window widened or narrowed, a filter or guard removed) fails a row."""

    def fresh(self):
        """A clean slate inside one test: no audit, no state file, no memory of seen exits."""
        self.world.audit_path.write_text("")
        (self.world.state / sb.PANE_EXIT_FILE).unlink(missing_ok=True)
        self.engine.__dict__.pop("pane_exit_seen", None)
        self.engine.__dict__.pop("pane_exit_bursts", None)
        self.engine._last.clear()

    def signal_of(self, terminated_offset):
        self.fresh()
        self.write_log(self.exit_line(-30, 81, 0), self.hangup_line(-30 + terminated_offset, 81))
        self.run_pass()
        return self.audit("fleetpane.exit")[0]["detail"]["signal"]

    def test_the_signal_line_counts_from_the_exit_to_ten_seconds_after_and_not_eleven_or_before(self):
        for offset, expected in ((0, "Hangup"), (10, "Hangup"), (11, None), (-1, None)):
            with self.subTest(offset=offset):
                self.assertEqual(self.signal_of(offset), expected)

    def burst_panes(self, gaps):
        self.fresh()
        self.engine.discover(self.world.clock.now())
        at, lines = -100, []
        for index, gap in enumerate([0] + list(gaps)):
            at += gap
            lines.append(self.exit_line(at, 200 + index, 130))
        self.write_log(*lines)
        self.run_pass()
        return [b["detail"]["panes"] for b in self.audit("fleetpane.exit_burst")]

    def test_a_burst_is_three_exits_each_at_most_five_seconds_after_the_one_before(self):
        rows = ((("two exits", [4]), []), (("three at 4 s", [4, 4]), [["200", "201", "202"]]), (("three at 5 s", [5, 5]), [["200", "201", "202"]]),
                (("three at 6 s", [6, 6]), []), (("three at 59 s", [59, 59]), []), (("a 6 s gap splits", [4, 6, 4]), []), (("four at 4 s", [4, 4, 4]), [["200", "201", "202", "203"]]))
        for (label, gaps), expected in rows:
            with self.subTest(label):
                self.assertEqual(self.burst_panes(gaps), expected)

    def asked_of(self, closed_offset, exit_offset=-5):
        self.fresh()
        entry = {"ts": self.stamp(closed_offset), "actor": "cos", "event": "fleetpane.closed", "subject": "x", "detail": {"pane": "w1:p91", "by": "cos"}}
        self.world.audit_path.write_text(json.dumps(entry) + "\n")
        self.write_log(self.exit_line(exit_offset, 91, 0))
        self.run_pass()
        return [e for e in self.audit("fleetpane.exit")][0]["detail"]["asked"]

    def test_a_close_counts_from_five_minutes_before_the_exit_to_thirty_seconds_after_it(self):
        for before, expected in ((299, True), (301, False), (-29, True), (-31, False)):
            with self.subTest(close_seconds_before_exit=before):
                self.assertEqual(self.asked_of(-5 - before), expected)

    def test_an_exit_is_written_at_an_age_just_under_an_hour_and_not_just_over_it(self):
        for age, written in ((3500, True), (3700, False)):
            with self.subTest(age=age):
                self.fresh()
                self.write_log(self.exit_line(10 - age, 92, 0))
                self.run_pass()
                self.assertEqual(len(self.audit("fleetpane.exit")), 1 if written else 0)

    def test_at_most_twelve_active_runs_are_listed(self):
        for index in range(15):
            self.make_job("job%02d" % index, self.NOW - 100)
        self.write_log(self.exit_line(-5, 93, 0))
        self.run_pass()
        self.assertEqual(len(self.audit("fleetpane.exit")[0]["detail"]["active"]), sb.PANE_EXIT_NAMES)

    def test_a_pass_without_an_audit_or_a_state_directory_writes_nothing_and_does_not_raise(self):
        self.write_log(self.exit_line(-5, 94, 0))
        for attr in ("audit", "state_dir"):
            with self.subTest(attr=attr):
                self.fresh()
                saved = getattr(self.engine, attr)
                setattr(self.engine, attr, None)
                try:
                    self.run_pass()
                finally:
                    setattr(self.engine, attr, saved)
                self.assertEqual(self.audit("fleetpane.exit"), [])

    def test_the_real_pass_and_real_fact_sources_give_one_exit_line_and_one_fact(self):
        self.engine.discover(self.world.clock.now())
        now = self.world.clock.now()
        self.log.write_text("".join(self.exit_line(now - self.NOW - 20 + i, 300 + i, 130) for i in range(3)))
        self.assertEqual(self.engine.config["herdr_log"], str(self.log))
        sb.publish_decisions(self.engine)
        self.assertEqual(len(self.audit("fleetpane.exit")), 3)
        self.assertEqual(len(self.audit("fleetpane.exit_burst")), 1)
        sources = [s for s in sb.fact_sources(self.world.state) if isinstance(s, sb.PaneExitFacts)]
        self.assertEqual(len(sources), 1)
        self.assertEqual(len([s for s in self.engine.sources if isinstance(s, sb.PaneExitFacts)]), 1)
        facts = [f for s in self.engine.sources if isinstance(s, sb.PaneExitFacts) for f in s()]
        self.assertEqual(len(facts), 1)

    def test_a_pass_with_no_new_exit_reads_no_audit_tail_no_job_records_and_no_ps_and_a_new_exit_reads_each_once(self):
        self.make_job("alive", self.NOW - 50)
        self.write_log(self.exit_line(-5, 95, 0))
        self.run_pass()   # the exit is written and marked seen
        counts = {"tail": 0, "runs": 0, "state": 0}
        real = {"tail": sb.pane_exit_audit_tail, "runs": sb.pane_exit_runs, "state": sb.job_state}

        def counting(name):
            def inner(*a, **k):
                counts[name] += 1
                return real[name](*a, **k)
            return inner
        with mock.patch.object(sb, "pane_exit_audit_tail", counting("tail")), mock.patch.object(sb, "pane_exit_runs", counting("runs")), \
                mock.patch.object(sb, "job_state", counting("state")):
            for later in (20, 30, 40):
                self.run_pass(later)
            self.assertEqual(counts, {"tail": 0, "runs": 0, "state": 0})
            self.log.write_text(self.log.read_text() + self.exit_line(-4, 96, 0) + self.exit_line(-3, 97, 0))
            self.run_pass(50)
            self.assertEqual(counts, {"tail": 1, "runs": 1, "state": 1})

    def test_the_job_records_read_are_capped(self):
        for index in range(sb.PANE_EXIT_MAX_JOBS + 5):
            self.make_job("j%04d" % index, self.NOW - 100)
        with mock.patch.object(sb, "job_read", wraps=sb.job_read) as reader:
            sb.pane_exit_runs(self.engine)
        self.assertEqual(reader.call_count, sb.PANE_EXIT_MAX_JOBS)

    def failing_append(self, event, nth):
        """An audit that raises on its nth line of `event` (once): the pass raises out, as a full disk would make it."""
        real, count = self.engine.audit.append, {"n": 0}

        def append(actor, name, subject, detail=None, *a, **k):
            if name == event:
                count["n"] += 1
                if count["n"] == nth:
                    raise OSError(28, "No space left")
            return real(actor, name, subject, detail, *a, **k)
        return mock.patch.object(self.engine.audit, "append", append)

    def test_an_exit_line_that_fails_to_append_never_repeats_an_earlier_line_and_is_written_by_the_next_pass(self):
        for nth in (1, 2, 3):   # the first, the middle and the last exit
            with self.subTest(failing=nth):
                self.fresh()
                self.write_log(*[self.exit_line(-100 + 20 * i, 500 + i, 0) for i in range(3)])
                with self.failing_append("fleetpane.exit", nth):
                    with self.assertRaises(OSError):
                        self.run_pass()
                self.assertEqual(len(self.audit("fleetpane.exit")), nth - 1)
                self.run_pass(20)
                self.run_pass(30)
                self.assertEqual(sorted(e["detail"]["pane"] for e in self.audit("fleetpane.exit")), ["500", "501", "502"])

    def test_a_burst_line_that_fails_to_append_does_not_repeat_the_exit_lines_and_is_written_once_later(self):
        self.engine.discover(self.world.clock.now())
        self.write_log(*[self.exit_line(-20 + i, 520 + i, 130) for i in range(3)])
        with self.failing_append("fleetpane.exit_burst", 1):
            with self.assertRaises(OSError):
                self.run_pass()
        self.assertEqual((len(self.audit("fleetpane.exit")), len(self.audit("fleetpane.exit_burst"))), (3, 0))
        self.run_pass(20)
        self.run_pass(30)
        self.assertEqual((len(self.audit("fleetpane.exit")), len(self.audit("fleetpane.exit_burst"))), (3, 1))

    def test_a_second_burst_line_that_fails_does_not_repeat_the_first(self):
        self.engine.discover(self.world.clock.now())
        self.write_log(*[self.exit_line(base + i, 560 + n * 3 + i, 130) for n, base in enumerate((-100, -50)) for i in range(3)])
        with self.failing_append("fleetpane.exit_burst", 2):
            with self.assertRaises(OSError):
                self.run_pass()
        self.assertEqual(len(self.audit("fleetpane.exit_burst")), 1)
        self.run_pass(20)
        self.run_pass(30)
        self.assertEqual(len(self.audit("fleetpane.exit_burst")), 2)

    def test_the_state_file_is_written_after_each_exit_line(self):
        self.write_log(*[self.exit_line(-100 + 20 * i, 540 + i, 0) for i in range(3)])
        sizes = []
        real = sb._write_small
        with mock.patch.object(sb, "_write_small", lambda d, n, data: (sizes.append(len(data["seen"])), real(d, n, data))[1]):
            self.run_pass()
        self.assertEqual(sizes[:3], [1, 2, 3])

    def burst_source(self):
        self.engine.discover(self.world.clock.now())
        self.write_log(*[self.exit_line(-20 + i, 400 + i, 130) for i in range(3)])
        self.run_pass()
        source = sb.PaneExitFacts()
        source.bind(self.engine)
        return source

    def test_the_fact_goes_to_the_chief_of_staff_only_and_not_to_another_agent(self):
        self.world.add_agent("other", fleet={"role": "orchestrator"})
        source = self.burst_source()
        self.assertEqual([f.recipient for f in source()], ["cos"])

    def test_the_fact_is_not_built_while_discovery_has_problems(self):
        source = self.burst_source()
        self.assertEqual(len(source()), 1)
        self.engine.discovery.problems = ["the service could not be read"]
        self.assertEqual(source(), [])

    def test_a_pane_number_names_an_agent_only_as_a_whole_number_or_the_p_of_a_pane_id(self):
        for recorded, pane, expected in (("w1:p3", "3", True), ("w1:p13", "3", False), ("3", "3", True), ("13", "3", False), ("w1:p3", "13", False), ("", "3", False), (None, "3", False)):
            with self.subTest(recorded=recorded, pane=pane):
                self.assertEqual(sb._pane_matches(recorded, pane), expected)

    def test_an_exit_of_pane_three_names_the_agent_of_w1_p3_and_not_the_one_of_w1_p13(self):
        registry = sb.load_module("registry")
        registry.upsert(self.world.state, "agent-p13", {"session": "ses_example13", "pane": "w1:p13"})
        registry.upsert(self.world.state, "agent-p3", {"session": "ses_example3", "pane": "w1:p3"})
        self.write_log(self.exit_line(-5, 3, 0), self.exit_line(-4, 55, 0))
        self.run_pass()
        lines = {e["detail"]["pane"]: e for e in self.audit("fleetpane.exit")}
        self.assertEqual(lines["3"]["detail"]["agent"], "agent-p3")
        self.assertEqual(lines["3"]["subject"], "agent-p3")
        self.assertIsNone(lines["55"]["detail"]["agent"])
        self.assertEqual(lines["55"]["subject"], "pane:55")

    def test_each_config_key_is_declared_with_its_default_and_refuses_a_wrong_value(self):
        self.assertEqual((sb.DEFAULTS["herdr_log"], sb.DEFAULTS["pane_exit_burst_seconds"], sb.DEFAULTS["pane_exit_burst_min"]),
                         (sb.HERDR_LOG_DEFAULT, sb.PANE_EXIT_BURST_SECONDS, sb.PANE_EXIT_BURST_MIN))
        for key, good, bad in (("herdr_log", ["/x/herdr.log"], [5, "", "  ", None, ["a"]]),
                               ("pane_exit_burst_seconds", [1, 2.5, 3600], [0, -1, "5", True, 3601, float("nan"), None]),
                               ("pane_exit_burst_min", [2, 3, 1000], [1, 0, 2.5, "3", True, 1001, None])):
            for value in good:
                with self.subTest(key=key, good=value):
                    self.assertEqual(sb.validate_config({key: value})[key], value)
            for value in bad:
                with self.subTest(key=key, bad=value):
                    with self.assertRaises(sb.ConfigError):
                        sb.validate_config({key: value})

    def test_the_declared_keys_are_not_warned_about_as_unknown(self):
        sb.UNKNOWN_CONFIG.clear()
        sb.validate_config({"herdr_log": "/x/h.log", "pane_exit_burst_seconds": 5, "pane_exit_burst_min": 3})
        self.assertEqual([k for k in sb.UNKNOWN_CONFIG if k[1].startswith(("herdr_log", "pane_exit"))], [])

    def test_the_burst_settings_are_the_ones_the_pass_uses(self):
        self.engine.config = dict(self.engine.config, pane_exit_burst_min=2)
        self.assertEqual(self.burst_panes([4]), [["200", "201"]])
        self.engine.config = dict(self.engine.config, pane_exit_burst_min=3, pane_exit_burst_seconds=30)
        self.assertEqual(self.burst_panes([20, 20]), [["200", "201", "202"]])

    # ---- the rows are derived from the code
    @staticmethod
    def new_code():
        import ast
        tree = ast.parse(switchboard_source())
        wanted = {"pane_exit_events", "pane_exit_read_log", "_pane_matches", "pane_exit_audit_tail", "_pane_exit_asked", "pane_exit_runs", "pane_exit_active",
                  "pane_exit_pass", "PaneExitFacts"}
        return [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.ClassDef)) and n.name in wanted]

    def test_every_config_key_the_new_code_reads_is_declared(self):
        import ast
        keys = set()
        for node in self.new_code():
            for sub in ast.walk(node):
                if (isinstance(sub, ast.Call) and isinstance(sub.func, ast.Attribute) and sub.func.attr == "get" and isinstance(sub.func.value, ast.Attribute)
                        and sub.func.value.attr == "config" and sub.args and isinstance(sub.args[0], ast.Constant)):
                    keys.add(sub.args[0].value)
                if (isinstance(sub, ast.Subscript) and isinstance(sub.value, ast.Attribute) and sub.value.attr == "config" and isinstance(sub.slice, ast.Constant)):
                    keys.add(sub.slice.value)
        self.assertEqual(keys, {"herdr_log", "pane_exit_burst_seconds", "pane_exit_burst_min"})
        for key in keys:
            self.assertIn(key, sb.DEFAULTS)
            self.assertIn(key, sb.config_known_keys())

    COVERED = {"PANE_EXIT_TAIL_BYTES": "test_a_large_log_is_read_only_in_its_tail", "PANE_EXIT_MAX_AGE": "test_an_exit_is_written_at_an_age_just_under_an_hour",
               "PANE_EXIT_BURST_SECONDS": "test_a_burst_is_three_exits", "PANE_EXIT_BURST_MIN": "test_a_burst_is_three_exits",
               "PANE_EXIT_ASKED_BEFORE": "test_a_close_counts_from", "PANE_EXIT_ASKED_AFTER": "test_a_close_counts_from",
               "PANE_EXIT_SIGNAL_SECONDS": "test_the_signal_line_counts", "PANE_EXIT_SEEN_KEEP": "test_the_exits_seen_are_kept_in_the_state_file",
               "PANE_EXIT_MAX_PER_PASS": "test_a_burst_of_thirty_panes", "PANE_EXIT_MAX_JOBS": "test_the_job_records_read_are_capped", "PANE_EXIT_NAMES": "test_at_most_twelve_active_runs_are_listed",
               "PANE_EXIT_FILE": "test_the_exits_seen_are_kept_in_the_state_file", "HERDR_LOG_DEFAULT": "test_each_config_key_is_declared"}

    def test_every_constant_the_new_code_uses_has_a_row_that_names_an_existing_test(self):
        import ast
        used = {sub.id for node in self.new_code() for sub in ast.walk(node) if isinstance(sub, ast.Name) and sub.id.startswith(("PANE_EXIT_", "HERDR_LOG"))}
        self.assertEqual(used - set(self.COVERED), set(), "a constant of the pane-exit code has no row")
        names = [n for n in dir(TestPaneExitBoundaries)]
        for constant, test in self.COVERED.items():
            self.assertTrue(any(n.startswith(test) for n in names), "%s: no test starts %s" % (constant, test))

    def test_every_guard_of_the_pass_is_one_of_the_rows(self):
        import ast
        pass_fn = next(n for n in self.new_code() if getattr(n, "name", "") == "pane_exit_pass")
        guards = sum(isinstance(n, ast.If) for n in ast.walk(pass_fn))
        self.assertLessEqual(guards, 16, "a guard was added to pane_exit_pass: give it a row and a mutant, then raise this count")
