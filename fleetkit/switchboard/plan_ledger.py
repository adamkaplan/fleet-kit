"""The pure functions of bin/plan_ledger.py (strangler copy; parity tests in tests/switchboard/test_fleetkit_plan_ledger.py).

Here: the ledger fold (`record_identity`, `stale_pass`, `already_recorded`, `as_current`, `authors_of`, `known_writers`, `review_blocks`,
`review_records_at`), the scenario readers (`proof_of`, `evaluator_of`, `claim_of`), `ask_head`, `may_record_verdict` and the constants they read.
No file, process, network or clock is touched; entries are parameters.
Status: bin/plan_ledger.py keeps its own bodies; see docs/fleetkit-cutover.md (plan_ledger, fk-t56).
Not here: the ledger file, the lock, the chain hash, the gate evaluation and everything that takes a state directory or the clock.
"""
from __future__ import annotations

EVIDENCE_KINDS = ("proof", "verdict", "consensus", "waiver")

EVALUATOR_ALIASES = {"adam": "owner"}

JUDGED_FIELDS = {
    "proof": ("result", "plan_hash"),
    "verdict": ("result", "plan_hash"),
    "review_record": ("verdict", "blocks", "notes", "impact_action", "impact_class", "impact_severity", "impact_probability", "carry_confirmed", "block_sha256", "mutants_run", "mutants_survived", "blast_radius"),
}

STALE_PASS_REASON = "a newer fail is recorded at this head: re-test at a new head or waive"

CI_RECORDER = "switchboard"

REVIEWERS_NOW = ("code", "architecture", "security", "impact", "test")


def record_identity(entry):
    # a proof is the author's step: the same proof by another agent is the same record; a verdict or a review by another agent is its own fact
    return (entry.get("kind"), entry.get("pr"), entry.get("head"), entry.get("scenario"), entry.get("evaluator") or entry.get("reviewer"),
            None if entry.get("kind") == "proof" else entry.get("by"))


def stale_pass(entries, entry):
    """True when `entry` is a pass whose key already holds a pass, with a newer fail after it: writing it would flip the verdict back (#1049)."""
    if entry.get("kind") not in EVIDENCE_KINDS or entry.get("result") != "pass":
        return False
    ident = record_identity(entry)
    same = [e for e in entries if record_identity(e) == ident]
    if not same or same[-1].get("result") != "fail":
        return False
    return any(e.get("result") == "pass" and e.get("plan_hash") == entry.get("plan_hash") for e in same)


def already_recorded(entries, entry):
    """The newest entry with the same identity as `entry` when it also judged the same thing, else None."""
    ident = record_identity(entry)
    newest = next((e for e in reversed(entries) if record_identity(e) == ident), None)
    if newest is None or any(newest.get(f) != entry.get(f) for f in JUDGED_FIELDS.get(entry.get("kind"), ())):
        return None
    return newest


def proof_of(scenario):
    return " ".join(str(scenario.get("proof", "")).split())


def evaluator_of(scenario):
    name = " ".join(str(scenario.get("evaluator", "")).split())
    return EVALUATOR_ALIASES.get(name, name)


def claim_of(scenario):
    """`pr` or `epic`: who claims a scenario, read AS WRITTEN (the checker's parsed scenario keeps only the keys the author wrote; its canonical text, and so the plan hash, fills `pr` in and is not
    touched here). An explicit claim is read as it is written. With NONE written, a scenario whose evaluator is the tester and whose proof is a measure is a live check that can only be made after
    the merge, so it is not claimed by a slice pull request: it is read as `epic` (proven at the ask's integration check, and listed as such). Every other scenario with no claim is `pr`."""
    written = " ".join(str(scenario.get("claim") or "").split())
    if written:
        return written
    if evaluator_of(scenario) == "tester" and " ".join(str(scenario.get("proof") or "").split()) == "measure":
        return "epic"
    return "pr"


def authors_of(entries, pr, notice_senders=(), github_author=None):
    """The writers of this PR: the author GitHub reports for it (not a field the writer sets), whoever recorded a PROOF
    for it, and the senders of its notice. An evaluator can never be one of them."""
    names = {e.get("by") for e in entries if e.get("pr") == pr and e.get("kind") == "proof" and e.get("by") != CI_RECORDER}
    names.update(notice_senders)
    names.add(github_author)
    return {n for n in names if n}


def as_current(entries, hashes):
    """#1713: the same entries with each entry's `plan_hash` and ask head mapped to the NEW form when it is the OLD form of the live text (`hashes` is plan_check.plan_hashes(text)); every other value stays as it is, and the ledger itself is never rewritten."""
    if not hashes or len(hashes) < 2:
        return entries
    new, olds = hashes[0], set(hashes[1:]) - {hashes[0]}
    old_heads, new_head = {ask_head(o) for o in olds}, ask_head(hashes[0])
    out = []
    for entry in entries:
        if entry.get("plan_hash") in olds or entry.get("head") in old_heads:
            entry = dict(entry)
            if entry.get("plan_hash") in olds:
                entry["plan_hash"] = new
            if entry.get("head") in old_heads:
                entry["head"] = new_head
        out.append(entry)
    return out


def ask_head(plan_hash):
    """#1130: the "head" an ask issue's record carries: the first 40 hex digits of the plan hash (`sha256:<hex>`). A revised plan has another hash, so the
    record is void exactly as a pull request's is when its head moves."""
    return str(plan_hash).split(":", 1)[-1][:40]


def known_writers(entries, pr, notice_senders=()):
    """True when the switchboard knows at least one agent that wrote this PR (a proof or a notice): until then a verdict is
    refused, because a writer that has declared nothing could otherwise register as its own evaluator."""
    return bool(authors_of(entries, pr, notice_senders))


def may_record_verdict(evaluator, caller, allowed, authors):
    """(ok, why not). `allowed` maps an evaluator (ci|tester|reviewer|owner) to the agent names that may record its
    verdicts; an evaluator with no names is one nobody may record for yet (the default). The caller must not be a
    writer of the PR."""
    names = (allowed or {}).get(evaluator) or []
    if caller == CI_RECORDER:
        return False, "`%s` is the built-in recorder's name, not an agent: `ci` verdicts are recorded by `gates ci-record`" % CI_RECORDER
    if caller in authors:
        return False, ("%s wrote this PR (recorded its proof or sent its notice): an author cannot record a verdict "
                       "on its own work" % caller)
    if caller not in names:
        if not names:
            return False, ("no agent is registered to record %s verdicts: list its names under `plan_evaluators.%s` "
                           "in the switchboard config" % (evaluator, evaluator))
        return False, "%s is not registered to record %s verdicts" % (caller, evaluator)
    return True, None


def review_blocks(entry):
    """The ONE blocking decision for a review record: only a request-changes that names a rule blocks. An uncited request-changes is recorded and
    shown ("names no rule") but, as the review laws say (R-LAW-1, R-LAW-8), a finding that cites no rule does not block."""
    return entry.get("verdict") == "request-changes" and entry.get("uncited") is not True


def review_records_at(entries, pr, head, expected=REVIEWERS_NOW):
    """The reviewer records of PR `pr` AT `head` (the latest per reviewer wins): {"expected", "recorded": {reviewer: verdict}, "missing"}.
    A record at another head does not count: a push voids it. SHADOW: this is shown by `gates`, never counted towards ready, and a record
    names the session that wrote it, which while agents share one account is a mistake guard and not a boundary."""
    recorded, uncited, blocking = {}, [], []
    for entry in entries:
        if entry.get("kind") == "review_record" and entry.get("pr") == pr and entry.get("head") == head and entry.get("reviewer") in expected:
            recorded[entry["reviewer"]] = entry.get("verdict")
            if review_blocks(entry):
                if entry["reviewer"] not in blocking:
                    blocking.append(entry["reviewer"])
            elif entry["reviewer"] in blocking:
                blocking.remove(entry["reviewer"])
            if entry.get("uncited") is True and entry.get("verdict") == "request-changes":
                if entry["reviewer"] not in uncited:
                    uncited.append(entry["reviewer"])
            elif entry["reviewer"] in uncited:
                uncited.remove(entry["reviewer"])
    return {"expected": list(expected), "recorded": recorded, "uncited": uncited, "blocking": blocking, "missing": [r for r in expected if r not in recorded]}
