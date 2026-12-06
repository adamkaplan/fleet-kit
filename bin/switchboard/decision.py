# ------------------------------------------------------------ the decision

import copy
import hashlib
import math


class MessageTooLong(Exception):
    """A message that would be cut at the delivery cap: refused to the sender, nothing delivered."""


class InterruptRefused(Exception):
    """`send --interrupt` from anyone but the recipient's boss."""


class Plan:
    """What the delivery rule says for one recipient now.

    action: "wait" (batching), "hold" (reason says why), "note" or "wake".
    """

    def __init__(self, recipient, action, reason, pending, observation=None, ready_at=None):
        self.recipient, self.action, self.reason = recipient, action, reason
        self.pending, self.observation, self.ready_at = pending, observation, ready_at
        self.folded = False   # #352: a report folded into the sender's earlier send: a note, never a second wake

    def to_json(self):
        return {"recipient": self.recipient, "action": self.action, "reason": self.reason,
                "ready_at": iso(self.ready_at), "pending": [fact.to_json() for fact in self.pending]}


def hold_reason(observation, missing=None):
    """Why nothing may be written to this agent now, or None."""
    if observation is None:
        return missing or "not found"
    if observation.conflict:
        return "%s is claimed by more than one session (%s); fix the fleet metadata" % (
            observation.name, ", ".join([observation.session_id] + observation.conflict))
    if observation.problem:
        return observation.problem
    if observation.status == "blocked":
        if getattr(observation, "errored", False):
            return None   # #1697: idle after a provider error, nothing open: a send is delivered and wakes it
        return "%s is blocked on a permission request or a question" % observation.name
    if observation.status not in ("idle", "working"):
        return "%s has status %s in herdr" % (observation.name, observation.status)
    return None


# ---- #2545: an orchestrator's non-urgent events are batched onto synchronized UTC buckets (the Chief of Staff, workers and testers keep `batch_seconds`).
# Tier 0: at once. Tier 1: the next :00/:30 UTC. Tier 2: the next :00 UTC. Tier 3: a rider, never the reason for a message.
# Every wake carries everything pending (Tier 0 to 3). A deterministic per-agent jitter (sha256 of the name, 0 to 45 s) spreads the lanes.
ORCH_BUCKET_SECONDS = {1: 1800, 2: 3600}
ORCH_JITTER_MAX = 45
def orchestrator_jitter(recipient):
    """0 to ORCH_JITTER_MAX seconds, the same for one name on every pass and every machine."""
    return int(hashlib.sha256(str(recipient).encode("utf-8")).hexdigest(), 16) % (ORCH_JITTER_MAX + 1)


def bucket_target(recipient, tier, since):
    """The first bucket boundary (plus the recipient's jitter) at or after `since`: :00/:30 UTC for tier 1, :00 UTC for tier 2."""
    period, jitter = ORCH_BUCKET_SECONDS[tier], orchestrator_jitter(recipient)
    return math.ceil((since - jitter) / period) * period + jitter


def github_tier(item, hub):
    """The tier (1, 2 or 3) of a GitHub item bound for an orchestrator, from the item's own fields (never from its summary text); None for a kind not tiered here."""
    kind, key, actionable = item.kind, item.key, bool(item.actionable)
    if kind in ("github.conflict", "github.pr_green"):
        return 1
    if kind == "github.stage":
        return 2
    if kind in ("github.pr", "github.subissue"):
        return "drop" if hub._fleet_login(getattr(item, "actor", None) or item.sender) else 3
    if kind == "github.check":
        return 1 if actionable else 3   # a failed check; a passing one is only carried
    if kind == "github.review":
        return 2 if key.startswith("github.botreview:") else 1 if actionable else 3   # changes requested; approved and commented only ride
    if kind == "github.comment":
        login = str(item.sender or "").lower()
        bot = login.endswith("[bot]") or login in {str(b).lower() for b in (hub.config.get("github_bot_logins") or [])}
        if key.startswith("github.reviewcomment:"):
            return 2 if bot else 1
        return 1 if actionable and not bot else 3
    if kind == "github.issue":
        action, label, actor = getattr(item, "action", None), getattr(item, "label", None), getattr(item, "actor", None)
        if action == "labeled" and isinstance(label, str) and ":awaiting-" in label:
            return 1
        if action in ("closed", "reopened") and not hub._fleet_login(actor):
            return 1   # an external close or reopen
        if hub._fleet_login(actor or item.sender):
            return "drop"
        return 3
    return None


def issue_item_list(item, action, label, actor):
    """[item] with the fields `github_tier` reads (the webhook's action, the label and who did it), or [] for no item."""
    if item is None:
        return []
    item.action, item.label, item.actor = action, label, actor
    return [item]


def tiered_fact(item, fact_class, hub):
    """The Fact of a routed GitHub item, with its `tier` (the one decision.fact_tier reads)."""
    fact = fact_class(item.key, item.recipient, item.kind, item.summary, item.created, issue=item.issue, sender=item.sender, repo=item.repo)
    fact.tier = github_tier(item, hub)
    return fact


def _legacy_fact_tier(fact):
    """0, 1, 2 or 3 for a fact bound for an orchestrator, or None for a kind this rule does not tier (it keeps `batch_seconds`)."""
    if not fact.batch or fact.kind in ("send", "report", "reminder", "intent.edit"):
        return 0
    if fact.rider:
        return 3
    return getattr(fact, "tier", None)


_FLEETKIT_DECISION_FACTS = []   # fk-t38: [module or None, then names already noted] once resolved (see docs/fleetkit-cutover.md); tests reset it by slice assignment


def _fleetkit_decision_facts():
    """fleetkit.decisions.facts, or None when it does not import. Resolved once, never raises (the reminders idiom)."""
    if _FLEETKIT_DECISION_FACTS:
        return _FLEETKIT_DECISION_FACTS[0]
    found = None
    import sys as _s
    try:
        import os.path as _p
        for attempt in (1, 2):
            try:
                found = __import__("fleetkit.decisions.facts", fromlist=["superseded_by"])
                break
            except ImportError:
                root = next((d for d in (_p.dirname(_p.dirname(_p.abspath(__file__))), _p.dirname(_p.dirname(_p.dirname(_p.abspath(__file__))))) if _p.isdir(_p.join(d, "fleetkit"))), _p.dirname(_p.dirname(_p.abspath(__file__))))
                if attempt == 2 or root in _s.path:
                    raise
                _s.path.insert(0, root)
    except Exception as err:   # absent fleetkit is the documented legacy case; any other import failure is said once
        found = None
        if not (isinstance(err, ModuleNotFoundError) and str(getattr(err, "name", "")).startswith("fleetkit")):
            _s.stderr.write("fleetkit.decisions.facts did not import (%s: %s); the legacy bodies answer\n" % (type(err).__name__, err))
    _FLEETKIT_DECISION_FACTS.append(found)
    return found


def _via_fleetkit_decision_facts(name, legacy, *args):
    """The fleetkit function when there is one, else the legacy body. A fleetkit failure is noted on standard error, then the legacy body answers
    (and raises what it always raised: none of these functions has an error class of its own)."""
    mod = _fleetkit_decision_facts()
    fn = getattr(mod, name, None) if mod is not None else None
    if fn is None:
        return legacy(*args)
    try:
        return fn(*args)
    except Exception as err:
        answer = legacy(*args)   # a caller's bad argument fails here too, with the legacy error and no note: the fault is not fleetkit's
        import sys as _s
        _s.stderr.write("fleetkit %s failed (%s); the legacy body answered\n" % (name, type(err).__name__))   # every failure is said; the type only, never fact text
        return answer


def fact_tier(fact):
    """0, 1, 2 or 3 for a fact bound for an orchestrator, or None for a kind this rule does not tier (delegates to fleetkit when it imports)."""
    return _via_fleetkit_decision_facts("fact_tier", _legacy_fact_tier, fact)


def is_orchestrator(observation):
    return observation is not None and (getattr(observation, "fleet", None) or {}).get("role") == "orchestrator"


def mark_bucket_targets(recipient, facts, now):
    """Sets `bucket_target` on every pending fact of an orchestrator that is not tier 0, before anything is delivered or measured: tier 1 and 2 to their bucket,
    tier 3 (which has no time of its own) to `now`. DELAYED_AFTER counts from it, so a fact flushed early by a tier 0 event, or at its bucket, is never late for waiting."""
    for fact in facts:
        tier = fact_tier(fact)
        if tier in ORCH_BUCKET_SECONDS:
            fact.bucket_target = bucket_target(recipient, tier, fact.created)
        elif tier == 3:
            fact.bucket_target = now


def orchestrator_ready_at(recipient, chosen, batch_seconds):
    """When the first of `chosen` (facts that are not riders; `mark_bucket_targets` has run) may start a message to an orchestrator."""
    return min(f.bucket_target if fact_tier(f) in ORCH_BUCKET_SECONDS else f.created + (0 if fact_tier(f) == 0 else batch_seconds) for f in chosen)


def lane_gate(discovery, recipient, tier, now, since, worker=None, root=None, pod_jobs=None, jobs_alive=None):
    """"go", "wait" or "drop" for a message the daemon itself would send to `recipient` (push_watch, pod_silence). Only an orchestrator is gated:
    tier 3 is dropped, tier 2 and 1 wait for their bucket (tier 2 also while the worker has a detached `job` alive here, or a cw-run job its pod record names
    in `pod_jobs`), tier 0 goes. A fleet that was not read (no discovery, or one with problems) waits: a role that is not known is never taken for not an orchestrator."""
    if tier == 0:
        return "go"
    if discovery is None or getattr(discovery, "problems", None):
        return "wait"
    if not is_orchestrator((getattr(discovery, "agents", None) or {}).get(recipient)):
        return "go"
    if tier == 3:
        return "drop"
    if tier == 2 and (pod_jobs or (worker and jobs_alive is not None and jobs_alive(worker, root))):
        return "wait"
    return "go" if now >= bucket_target(recipient, tier, since) else "wait"


def pr_green_notes(held, told):
    """[(repo, number, head)] for each held PR read that is open and whose checks all finished green, once per (repo, pr, head) (`told` is the set)."""
    found = []
    for key, entry in sorted((held or {}).items()):
        facts = entry.get("facts") if isinstance(entry, dict) else None
        repo, _, number = key.rpartition("#")
        head = facts.get("head") if facts else None
        if not facts or facts.get("state") != "open" or facts.get("ci") != "green" or not isinstance(head, str) or not head or not number.isdigit():
            continue
        if (repo, int(number), head) not in told:
            found.append((repo, int(number), head))
    return found


def decide(recipient, pending, observation, now, batch_seconds, engaged_seconds, missing=None):
    """The delivery rule for one recipient's pending facts. Reads nothing; writes nothing.

    Batch: wait until the oldest pending fact is `batch_seconds` old, unless a
    pending fact skips batching (`send`), or under `no-batch`. Then hold if
    the agent is gone, blocked, unknown or unreadable; else a note if you are
    engaged with it, else a wake.
    """
    pending = sorted(pending, key=lambda fact: (fact.created, fact.key))
    # PR 17: standing orders go first and alone, at once, as a note (a wake only under `orders-wake`)
    standing = [fact for fact in pending if fact.orders]
    if standing:
        reason = hold_reason(observation, missing)
        if not reason:
            return Plan(recipient, "wake" if fault("orders-wake") else "note",
                        "standing orders are noted at once, and never wake anyone", standing, observation)
        pending = [fact for fact in pending if not fact.orders]
        if not pending:
            return Plan(recipient, "hold", reason, standing, observation)
    # PR 13: riders are carried, never the reason for a message. Only the others choose the action
    # and start the batch clock; when there is any other, every rider goes with it.
    orchestrator = is_orchestrator(observation)
    if orchestrator:
        pending = [fact for fact in pending if fact_tier(fact) != "drop"]
        if not pending:
            return None
        mark_bucket_targets(recipient, pending, now)   # before the batching rule and before delayed_since: a fact flushed early is not late for its bucket
    chosen = pending if fault("no-rider") else [fact for fact in pending if not fact.rider and not (orchestrator and fact_tier(fact) == 3)]   # #2545: tier 3 never starts a message
    if not chosen:
        return None
    if not fault("no-batch") and all(fact.batch for fact in chosen):
        ready_at = orchestrator_ready_at(recipient, chosen, batch_seconds) if orchestrator else chosen[0].created + batch_seconds
        if now < ready_at:
            return Plan(recipient, "wait", "batching until %s" % iso(ready_at), pending, observation, ready_at)
    reason = hold_reason(observation, missing)
    if reason:
        return Plan(recipient, "hold", reason, pending, observation)
    if observation.engaged(now, engaged_seconds):
        return Plan(recipient, "note", "you prompted %s at %s" % (recipient, iso(observation.last_human_prompt)),
                    pending, observation)
    return Plan(recipient, "wake", "no prompt from you in the engagement window", pending, observation)


def steers_into_turn(config, observation, carried, discovery=None, age=None, now=None):
    """A wake to an agent that is working goes in as `steer` (with `resume`, so one that outlives its turn starts
    the next at once): the running turn takes it at its next safe point instead of after the turn. Only a
    message that carries a `send` from the agent's own boss; `send_to_working` "queue" turns it off. Measured in
    a throwaway v2 2.0.24: a steer lands after the in-flight tool call, before the next model request.
    #1540: with `steer_after_minutes` on (not 0) and a turn that has lasted MORE than that (`age`, seconds, from the
    recorded turn start; None = unknown = young), a message made only of peer sends and reminders steers too."""
    if observation.status != "working":
        return False
    if now is not None and any(fact.kind == "reminder" and now - fact.created > getattr(fact, "bound", float("inf")) for fact in carried) \
            and all(fact.kind in ("send", "reminder") for fact in carried):
        return True   # #1728: a reminder older than its bound (reminder_bound) steers, whatever the age of the turn and `steer_after_minutes`
    limit = config.get("steer_after_minutes", 0)
    if limit and age is not None and age > limit * 60 and carried \
            and all(fact.kind in ("send", "reminder") for fact in carried):
        return True
    return (config.get("send_to_working", "steer") == "steer"
            and any(fact.kind == "send" and fact.sender and fact.sender == boss_name(discovery, observation) for fact in carried))


def clock_utc(epoch):
    """HH:MMZ (UTC) of an epoch: the time a message was sent or delivered, as the header shows it."""
    try:
        return time.strftime("%H:%MZ", time.gmtime(epoch))
    except (OverflowError, ValueError, OSError, TypeError):
        return "??:??Z"   # a time that is not a time never stops a message


def clock_day(epoch, delivered):
    """clock_utc of an epoch, with its date (2026-10-31 15:15Z) when its UTC day is not the delivery's day."""
    if delivered is None:
        return clock_utc(epoch)
    try:
        if time.gmtime(epoch)[:3] != time.gmtime(delivered)[:3]:
            return time.strftime("%Y-%m-%d %H:%MZ", time.gmtime(epoch))
    except (OverflowError, ValueError, OSError, TypeError):
        return "??:??Z"
    return clock_utc(epoch)


def _legacy_superseded_by(facts):
    """{key of an older undelivered `send`: the newer `send` that replaces it}: the same sender, about the same issue (repo and number), to the same
    recipient. Never across senders or issues, and a send with no issue is never superseded. The older text is KEPT (the caller marks it, never drops it)."""
    newest = {}
    for fact in facts:
        if fact.kind == "send" and fact.sender and fact.issue:
            group = (fact.recipient, fact.sender, fact.repo, fact.issue)
            if group not in newest or (fact.created, fact.key) > (newest[group].created, newest[group].key):
                newest[group] = fact
    found = {}
    for fact in facts:
        if fact.kind == "send" and fact.sender and fact.issue:
            top = newest[(fact.recipient, fact.sender, fact.repo, fact.issue)]
            if top is not fact:
                found[fact.key] = top
    return found


def superseded_by(facts):
    """superseded_by (delegates to fleetkit when it imports; the legacy body is _legacy_superseded_by)."""
    return _via_fleetkit_decision_facts("superseded_by", _legacy_superseded_by, facts)


# ---- #1402: a fact is made at one time and delivered at another. At delivery each alert or digest shows its sent time and is marked delayed when it is old
# (what is dropped as stale lives in reminders.py: judge_delivery).
DELAYED_AFTER = 1800                 # seconds: an alert or digest older than this at delivery is marked "delayed: sent HH:MMZ"


OWN_LATE_MARK_KINDS = ("reminder",)   # #1564: the kinds whose text already says how late they are (#1285); a queued copy (#1468) joins when it exists


def _legacy_sent_at(fact):
    """When the fact was made: a merged wake fact keeps the oldest of its members (`created` is the newest, so an old digest must not look new)."""
    return getattr(fact, "sent_min", fact.created)


def sent_at(fact):
    """sent_at (delegates to fleetkit when it imports; the legacy body is _legacy_sent_at)."""
    return _via_fleetkit_decision_facts("sent_at", _legacy_sent_at, fact)


def _legacy_in_late_scope(fact):
    """#1564: every delivered kind but the ones that carry their own mark (a plain reminder says "late by N min" itself): what the delayed mark is about.
    The digests (merged or not) and the load alerts that ride with them stay in scope as before."""
    return (fact.kind not in OWN_LATE_MARK_KINDS or bool(getattr(fact, "members", None)) or bool(getattr(fact, "wake_class", None)) or fact.kind in ("triage", "sweep"))


def in_late_scope(fact):
    """in_late_scope (delegates to fleetkit when it imports; the legacy body is _legacy_in_late_scope)."""
    return _via_fleetkit_decision_facts("in_late_scope", _legacy_in_late_scope, fact)


def _legacy_delayed_since(facts, delivered):
    """The oldest sent time among the alerts and digests older than DELAYED_AFTER at `delivered`, or None."""
    late = [sent_at(f) for f in facts if in_late_scope(f) and delivered - (getattr(f, "bucket_target", None) or sent_at(f)) > DELAYED_AFTER]   # #2545: a fact held to its bucket is late from the bucket target
    return min(late) if late else None


def delayed_since(facts, delivered):
    """delayed_since (delegates to fleetkit when it imports; the legacy body is _legacy_delayed_since)."""
    return _via_fleetkit_decision_facts("delayed_since", _legacy_delayed_since, facts, delivered)


NEWEST_FIRST_MARK = " [newest first]"


def _legacy_compose_order(fact):
    """#1275 ordering rule: every pass-through fact (owner wait, held PR, first report, send) sorts BEFORE the merged wake fact whatever its age,
    newest first among themselves; the merged fact (the reminders) is LAST."""
    reminder = bool(getattr(fact, "members", None)) or fact.kind in ("sweep", "triage") or bool(getattr(fact, "wake_class", None))   # the merged fact and the sweep/triage/load items left over
    return (reminder, -fact.created, fact.key)


def compose_order(fact):
    """compose_order (delegates to fleetkit when it imports; the legacy body is _legacy_compose_order)."""
    return _via_fleetkit_decision_facts("compose_order", _legacy_compose_order, fact)


def compose(recipient, facts, cap=MESSAGE_CAP, section=None, repos=None, delivered=None, resume=None, in_turn=False, delivery=None):
    """One message for `facts`, newest first (a newer result is never held behind older reminders). Returns (text, the facts it carries). With `delivered` (epoch) the header says when the
    message was sent (the carried facts' creation) and when it is delivered; a send that a NEWER one from the same sender about the
    same issue replaces (`superseded_by`) stays in the message, marked, so no key is left out of what is acknowledged.

    The first line names the count and the first item; each item follows in
    full. Items that do not fit under `cap` stay pending: the message ends with
    how many, and they go in the next message. A single item longer than the
    cap is cut, and says so. With `section` (PR 6, see sectioned_lines) every
    item that names an issue sits under its ask's Intent lines.
    """
    # #1275: pass-through facts (owner wait, held PR, first report, send: all that is not a merged wake) first, newest first; the merged wake (reminders, and the wake items not merged yet) LAST whatever its age
    facts = sorted(facts, key=compose_order)
    if not facts:
        raise ValueError("nothing to compose")
    held_word = lambda held: "held ??" if not -1e18 < held < 1e18 else "held %d h" % (held // 3600) if held >= 7200 else "held %d min" % (held // 60)   # a time that is not finite never stops a message
    if facts[0].orders:  # PR 17: the orders note, whole: every order
        note = orders_note(recipient, facts[0], repos)
        late = None if delivered is None or fault("no-sent-time") else delayed_since(facts[:1], delivered)
        if late is not None:   # #1564: an old order says so in its first line (the one age rule)
            first, _, rest = note.partition("\n")
            note = "%s (delayed: sent %s, %s, delivered %s):%s" % (first.rstrip(":"), clock_day(late, delivered), held_word(delivered - late), clock_utc(delivered), "\n" + rest if rest else "")
        return note, facts[:1]

    replaced = {}
    if section is not None:   # one answer per ask for the whole compose (the retries under the cap must not turn a full header into a brief one)
        _asked, _section = {}, section
        section = lambda issue, repo=None: _asked.setdefault((issue, repo), _section(issue, repo))

    def item(fact):
        where = " (issue %s)" % issue_tag(fact.repo, fact.issue, repos) if fact.issue else ""
        body = fact.summary.strip().replace("\n", "\n  ")
        mark = ""
        if fact.key in replaced:
            mark = " [superseded by the newer message from %s sent %s]" % (fact.sender, clock_utc(replaced[fact.key].created))
        return "- %s from %s%s%s: %s" % (fact.kind, fact.sender or "the fleet", where, mark, body)

    def render(count):
        lead = next((fact for fact in facts if not fact.rider), facts[0])
        taken = facts[:count]
        replaced.clear()
        replaced.update(superseded_by(taken))
        when = ""
        if delivered is not None and not fault("no-sent-time"):
            first, last = clock_day(min(sent_at(f) for f in taken), delivered), clock_day(max(f.created for f in taken), delivered)
            late = delayed_since(taken, delivered)   # #1402: the sent time comes first, and an old alert or digest says so in this first line
            if late is not None:
                held = held_word(delivered - late)
                sent = "delayed: sent %s, %s" % (clock_day(late, delivered), held) + ("" if first == last else ", newest sent %s" % last)
            else:
                sent = "sent %s" % (first if first == last else "%s-%s" % (first, last))
            when = " (%s, delivered %s%s)" % (sent, clock_utc(delivered), (", steered into a turn" if delivery == "steer" else ", queued behind a turn") if in_turn else "")
        waiting = sorted({t for f in taken for t in f.supersedes})
        if waiting:   # the earlier messages stay where they are, unchanged: this says only that the newer one replaces them
            names = sorted({f.sender for f in taken if f.supersedes and f.sender})
            when = (when[:-1] + "; " if when else " (") + "supersedes %d earlier message%s from %s on this issue, still waiting: sent %s)" % (
                len(waiting), "" if len(waiting) == 1 else "s", ", ".join(names) or "the same sender", ", ".join(clock_day(t, delivered) for t in waiting[:5]))
        lead_text = _one_line(lead.summary, 200)
        while lead_text.rstrip().endswith(NEWEST_FIRST_MARK.strip()):   # an agent's text must never forge the daemon's mark (numbering): only the count decides it
            lead_text = lead_text.rstrip()[:-len(NEWEST_FIRST_MARK.strip())].rstrip()
        head = "[switchboard] %d for %s%s: %s" % (count, recipient, when, lead_text)
        if count > 1:
            head += NEWEST_FIRST_MARK   # #1275: a reader of the transcript puts the lines back in time order
        idle = [fact for fact in taken if fact.kind == WORKER_IDLE and fact.rider and getattr(fact, "clean", False)]
        shown = [fact for fact in taken if fact not in idle] if len(idle) < len(taken) else taken
        if shown is taken:
            idle = []  # nothing but idle riders: there is no news to fold them under
        lines = [head] + (sectioned_lines(shown, section, item) if section else [item(fact) for fact in shown])
        if idle:  # no-change worker lines are ONE quiet line next to real news (the keys are still carried)
            names = sorted({fact.sender or "a worker" for fact in idle})
            lines.append("- quiet: %d worker finish%s with no change (%s)" % (
                len(idle), "" if len(idle) == 1 else "es", ", ".join(names[:5]) + (", ..." if len(names) > 5 else "")))
        rest = len(facts) - count
        if rest:
            lines.append("\u2026 and %d more: run fleet-switchboard pending %s" % (rest, recipient))
        return "\n".join(lines)

    for count in range(len(facts), 0, -1):
        text = render(count)
        if len(text) <= cap:
            return text, facts[:count]
    if facts[0].kind != "send" and not getattr(facts[0], "members", None):   # #1302: a finding over the cap is carried over successive messages, never cut
        part = finding_part(recipient, facts[0], facts[1:], cap, section, repos, delivered, resume)
        if part is not None:
            return part
    marker = "\n[cut at %d characters]" % cap
    return text[:cap - len(marker)] + marker, facts[:1]


FINDING_MAX_PARTS = 50   # a finding is carried over at most this many messages; beyond it the rest is refused (named, audited), never dropped silently
LINE_CONTINUES = "(line continues)"
PART_TRUNCATED = "(truncated)"


def finding_parts(fact, budget):
    """The summary of one finding as chunks of WHOLE lines: `text_parts` of its summary. Returns (chunks, refused_text)."""
    return text_parts(fact.summary, budget)


def text_parts(text, budget):
    """THE splitter of a long text (a finding, a `send --file`, a `remind --text-file`): chunks of WHOLE lines, each at most `budget` characters (a
    longer line is split over chunks with a continuation mark: nothing is cut). Pure and deterministic: the same text gives the same chunks, so the
    continuation is derived from how many parts were delivered. Returns (chunks, refused_text)."""
    lines = []
    for line in text.strip().split("\n"):
        line = "".join(c if c.isprintable() else " " for c in line).rstrip()
        if len(line) > budget:   # #1302: a long line is split, never cut: a mark ends each piece and begins the next
            width = budget - 2 * len(LINE_CONTINUES) - 2
            pieces = [line[i:i + width] for i in range(0, len(line), width)]
            for n, piece in enumerate(pieces):
                lines.append(("%s " % LINE_CONTINUES if n else "") + piece + (" %s" % LINE_CONTINUES if n < len(pieces) - 1 else ""))
            continue
        lines.append(line)
    chunks, now, size = [], [], 0
    for line in lines:
        if now and size + len(line) + 3 > budget:
            chunks.append("\n".join(now))
            now, size = [], 0
        now.append(line)
        size += len(line) + 3
    if now:
        chunks.append("\n".join(now))
    refused = ""
    if len(chunks) > FINDING_MAX_PARTS:
        refused = "\n".join(chunks[FINDING_MAX_PARTS:])
        chunks = chunks[:FINDING_MAX_PARTS]
    return chunks, refused


def finding_part(recipient, fact, rest, cap, section, repos, delivered, resume):
    """#1302: the next part of an over-cap finding. `resume` maps a key to how many parts were already delivered (persisted by the daemon,
    so a restart continues). The carried fact has `partial=(i, n)` when more parts follow (its key must NOT be acknowledged yet)."""
    done = (resume or {}).get(fact.key, 0)
    probe = copy.copy(fact)
    probe.summary = "(part 99 of 99)\n"
    fixed = len(compose(recipient, [probe], 10 ** 9, section, repos, delivered, None)[0])
    budget = max(200, cap - fixed - 400)   # the header repeats the first 200 characters; the item indents every line; room for the part label and the refusal note
    chunks, refused = finding_parts(fact, budget)
    if len(chunks) < 2:
        return None
    n = len(chunks)
    index = min(done, n - 1)
    short = copy.copy(fact)
    last = index == n - 1
    tail = "\n(%d characters of this finding past the %d-part limit were refused; the full text is in the audit)" % (len(refused), FINDING_MAX_PARTS) if refused and last else ""
    short.summary = "(part %d of %d)\n%s%s" % (index + 1, n, chunks[index], tail)
    if len(short.summary) + fixed > cap:   # reachable only when the cap is tiny (the budget floor is 200): the cut is marked, never silent
        keep = max(0, cap - fixed - len(PART_TRUNCATED))
        short.summary = short.summary[:keep] + PART_TRUNCATED
    if not last:
        short.partial = (index + 1, n)
    short.refused = refused if index == 0 else ""
    text, carried = compose(recipient, [short], 10 ** 9, section, repos, delivered, None)
    if len(text) > cap:
        text = text[:cap - len(PART_TRUNCATED)] + PART_TRUNCATED   # marked, never silent
    return text, [short]


ORDERS_CLOSING = ("These are the owner's standing instructions for this charter. Act on them without asking "
                  "again, within their words. They cover nothing they do not name.")
COS_ORDERS_CLOSING = ("These are the owner's standing orders to you. Answer for the owner only within their words; "
                      "anything they do not name goes to the owner.")


def orders_note(recipient, fact, repos=None):
    """The standing-orders note: each order on its own line, then the closing line. Never cut. PR 18: the Chief of
    Staff's own orders (key `orders:cos:...`) are the file's text as the owner wrote it."""
    if fact.key.startswith("%s:cos:" % ORDERS_KIND):
        return "\n".join(["[switchboard] standing orders for %s (the owner's, to you):" % recipient,
                          fact.summary.strip(), COS_ORDERS_CLOSING])
    lines = ["[switchboard] standing orders for %s (charter %s):" % (recipient, issue_tag(fact.repo, fact.issue, repos))]
    lines.extend("- %s" % order for order in fact.summary.splitlines() if order.strip())
    lines.append(ORDERS_CLOSING)
    return "\n".join(lines)


def is_withdrawal(summary):
    """A `withdrawn` report rider never ages out: only a message carrying it (or its worker going) drops it."""
    return (summary or "").startswith("withdrawn: ")


def collapse_riders(facts, now, max_age):
    """PR 13: riders cut to what is still worth carrying. A rider older than `max_age` seconds is
    dropped, and only the newest `worker.idle` of each sender stays. Facts that are not riders pass."""
    newest = {}
    for fact in facts:
        if fact.rider and fact.kind == WORKER_IDLE:
            known = newest.get(fact.sender)
            if known is None or (fact.created, fact.key) > (known.created, known.key):
                newest[fact.sender] = fact
    kept = []
    for fact in facts:
        if not fact.rider:
            kept.append(fact)
        elif now - fact.created > max_age and not is_withdrawal(fact.summary):
            continue
        elif fact.kind == WORKER_IDLE and newest.get(fact.sender) is not fact:
            continue
        else:
            kept.append(fact)
    return kept


DESCRIBED_AS = {"send": "message", "report": "report", "worker.idle": "finished", "worker.stopped": "stopped",
                "worker.blocked": "blocked", "nudge": "nudge", "sweep": "sweep", "triage": "triage", "plan": "plan posted", "alert": "alert issue", "disk": "disk guard", "janitor": "janitor preview"}


def _line_of(text, limit):
    """`text` as one line of at most `limit` characters, with anything shaped like a bearer
    credential or a provider key taken out."""
    return decision_core.line_of(text, limit)


def describe_items(recipient, facts, repos=None):
    """The one human line v2's TUI shows for a message (PR 13): `switchboard: <sender> <what> on #<issue>:
    <first 100 characters>` for one item, `switchboard: <n> items for <recipient>: <first item, 80 characters>`
    for several. At most DESCRIPTION_MAX characters, never a newline."""
    facts = sorted(facts, key=lambda fact: (fact.created, fact.key))
    if all(fact.orders for fact in facts):
        return "switchboard: standing orders for %s" % recipient
    lead = next((fact for fact in facts if not fact.rider), facts[0])
    if len(facts) == 1:
        where = " on %s" % issue_tag(lead.repo, lead.issue, repos) if lead.issue else ""
        line = "switchboard: %s %s%s: %s" % (lead.sender or "the fleet", DESCRIBED_AS.get(lead.kind, lead.kind),
                                             where, _line_of(lead.summary, 100))
    else:
        line = "switchboard: %d items for %s: %s" % (len(facts), recipient, _line_of(lead.summary, 80))
    return _one_line(line, DESCRIPTION_MAX)


def queue_pr_green(hub, now, item_class):
    """#2545: `github.pr_green` for an open PR whose checks all finished green (`pr_green_notes`), once per (repo, pr, head sha): the check and the record are one step under the lock,
    from the notice reads already held (no read of its own)."""
    for repo, number, head in pr_green_notes(getattr(hub.engine, "notice_facts", None), ()):
        item = item_class("github.pr_green:%s#%d:%s" % (repo, number, head), "github.pr_green", "PR #%d: all checks finished green at head %s" % (number, head[:7]),
                          repo, [], [("pr", number)], None, now, [number], True)
        with hub.lock:
            green = hub.__dict__.setdefault("_green", set())   # kept on the hub, made at the first pass
            if (repo, number, head) in green:
                continue
            if len(green) > 20000:
                green.clear()
            green.add((repo, number, head))
            hub.queue.setdefault(item.key, item)
