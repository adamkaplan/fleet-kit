# FSM 4 hook points in the daemon (slice S4b-0, discovery)

This began as a map (slice S4b-0, discovery; sections 1 to 6 are that record and were written before any wiring: "Nothing in `bin/` was changed" was true then). Section 7 records what slice S4b-1a wired and section 8 what S4b-1b wired. The map locates where the existing governance decisions happen today, so the wiring slices (S4b-1a, the record-only shadow, is section 7 and supersedes the plan in section 5; S4b-1b, the inert authoritative flag, is section 8; S4b-1:
`FLEET_FSM4_SHADOW=1` shadow, opt-in `FLEET_FSM4_AUTHORITATIVE=1`, both default off, one flag back to the legacy path) can be
briefed exactly. Nothing in `bin/` was changed. Line numbers are those of the commit this file was written on and drift;
search by function name. Paths are relative to the repository root; `bin/switchboard/` holds parts of the daemon listed in
`bin/fleet-switchboard.parts`.

**The main finding.** The engine (`fleetkit/fsm4`) is a small model of one *work item under governance*: flags
`closed`, `go`, `budget_left` (0/1 each), a ledger of decisions, and ten commands. The daemon has no single object of that
shape. Its governance lives in two separate subsystems, and each covers only part of the engine:

* the **decisions subsystem** (what waits on the Chief of Staff or the owner: `decisions escalate|resolve|answer|supersede`),
  which covers the engine's `escalate`, `resolve`, `supersede` and the `cos`/`human` tiers;
* the **plan review** (`plan review start|round|decide`, rounds cap and escalation), which is the only place with a
  rounds budget, a "no rounds left" escalation and a consensus (go) verdict.

Nothing in the code found corresponds to `dispatch`, `extend`, `oracle-failed`, `out-of-scope`, `unknown-unhealed` or `cancel`
as commands. They are marked *none* below rather than guessed.

## 1. Commands: engine versus real code

Confidence: **certain** = the function is the operation and the fields are read from the code; **probable** = same intent,
different shape; **unclear** = only a resemblance.

| Engine command | Real function(s) today | Reads / writes | Confidence |
|---|---|---|---|
| `dispatch` | none for a decision. Nearest: `plan_review.may_start` (`bin/plan_review.py:208`) and its caller `review_start` (`bin/switchboard/plan_review.py:205`), which refuse a start (no go) for an undecided escalation, an open review, an existing consensus or spent rounds | reads the plan ledger entries (`lineage_state`: `rounds`, `escalated`, `undecided`, `open_review`, `consensus_hashes`); `review_start` appends a `round` entry | unclear |
| `extend` | none. The nearest is a round after an escalation (`POST_ESCALATION_ROUNDS`, `bin/plan_review.py:27`; `may_open_round`, line 222) | plan ledger `round` entries | unclear |
| `oracle-failed` | none. No oracle concept in `bin/` (the word appears only in a secret-URL pattern and in a plan-review lane text) | none | none |
| `out-of-scope` | none as a ledger decision. `refuse_human_tier` (`bin/switchboard/answer_delivery.py:154`) refuses a Chief of Staff action on a non-`cos` decision, which is the engine's `tier-violation`, not out-of-scope | audit line `decisions.refused` | none |
| `grant-go` | probable: `decide_consensus` (`bin/plan_review.py:279`, "consensus") and `review_decide` accept/override (`bin/switchboard/plan_review.py:651`; `decision_allowed` line 448 and `can_override` line 315 say who may). Gating by `tier` of the *argument*: only a person grants for the risk lane or a held area | plan ledger entry `consensus` (with `overridden_by` when overridden), `decision` entries | probable |
| `resolve` | `resolve_decision` (`bin/switchboard/answer_delivery.py:278`; issue / report only), `answer_decision` (line 326; permission or question), via `cmd_decision_write` (line 648). Plan review: `review_decide` | GitHub labels on the issue (both awaiting labels off), a delivered answer, audit `decisions.resolve`; plan ledger `decision` entry | certain |
| `escalate` | `escalate_decision` (`bin/switchboard/answer_delivery.py:224`), `escalate_notice` (line 196); plan review: `_escalate` (`bin/switchboard/plan_review.py:603`) and `_escalation_target` (line 579) | issue label (owner's on, Chief of Staff's off); `escalated-requests.json` through `mark_escalated` (`bin/switchboard/decisions_a.py:90`, read by `read_escalated` line 48, pruned by `prune_escalated` line 221); plan ledger `escalation` entry with `boss`, `owner_only` | certain |
| `supersede` | `supersede_decision` (`bin/switchboard/answer_delivery.py:536`), `cmd_decision_supersede` (line 579), `parse_superseding` (line 518). A fact-side reader: `superseded_by` (`bin/switchboard/decision.py:255`) | an issue comment "Superseded by ...", both labels off; for a report a `send` to its worker; audit `decisions.supersede` | certain |
| `cancel` | none found for a decision or a plan review (`closed` has no writer). Not searched beyond the decision and plan-review paths | none | unclear |
| `unknown-unhealed` | none. Nearest: `DecisionError` "no decision ... is waiting" in `cmd_decision_write` (engine's `unknown-decision`) | none | none |

## 2. Decision kinds and statuses

The code has no integer codes and no typed ledger. A decision is a dict built by `derive_decisions`
(`bin/switchboard/decisions_b.py:261`) from `decisions_from_reports` (`bin/switchboard/decisions_a.py:239`),
`decisions_from_notices` (line 707), `decisions_from_order_notices` (`bin/switchboard/decisions_b.py:162`),
`decisions_from_github` and `decisions_from_requests` (`bin/switchboard/batch_decision.py:45`, `:72`). Its `kind` and `tier`
are strings.

| Engine kind (int) | Real string / field | Where | Notes |
|---|---|---|---|
| `no-go` (0) | none for a decision. Plan review: `may_start` refusing, verdict `pending` | `bin/plan_review.py` | a refusal text, not a stored decision |
| `closed-ask` (1) | none | | no `closed` flag exists |
| `budget-exhausted` (2) | none stored. Plan review: `_rounds_left` false (`bin/plan_review.py:202`, `CAP_ROUNDS = 3`), and `decide_consensus` then returns `escalate` | plan ledger | the only budget: rounds per lineage. `session_budget_ok` (line 255) and `starts_today_ok` (line 259) are further limits |
| `oracle-failed` (3) | none | | |
| `out-of-scope` (4) | none | | |
| `tier-violation` (5) | none stored. Refusal by `refuse_human_tier` and audit `decisions.refused` | `answer_delivery.py:154` | the refusal is the whole record |
| `unknown-decision` (6) | none stored. `DecisionError` "no decision ... is waiting" | `answer_delivery.py:648` | |
| `unknown-failure` (7) | none | | |
| status `pending` (0) | a decision present in the derived list (`decisions.json`) | `derive_decisions` | no stored status field found |
| status `resolved` (1) | the decision is absent from the next derivation (labels off / answered); plan ledger `decision` entry removes an id from `_undecided` (`bin/plan_review.py:149`) | | status is implied by absence |
| status `superseded` (2) | none distinct: same as resolved plus a comment | | |

Real `kind` strings seen: `issue`, `report`, `permission`, `question`, `captain`, `notice`. They are what the *decision*
is about, not why it was raised, so they do not map onto the engine's eight kinds. Plan-review ledger entry kinds seen:
`round`, `lane`, `escalation`, `decision`, `consensus`.

## 3. Owner, tier and actor vocabulary

| Engine | Real | Notes |
|---|---|---|
| owner / tier `cos` (0) | `tier` string `"cos"` (`decision_core.report_tier`, `bin/decision_core.py:183`) | exact |
| owner / tier `human` (1) | `tier` string `"human"`; the plan review says `owner` (`_escalation_target`) | exact for decisions |
| (no engine value) | `tier` `"orchestrator"` (a report whose boss has a boss) | the engine has no third tier: an open question |
| actor `human` (2) | a person at a terminal: `decision_actor` returns `(None, None)`; plan review `gates_caller_kind` returns `"person"` | probable |
| actor `executive` (1) | role string `"chief-of-staff"` (`cmd_decision_write`) | probable; see below |
| actor `caretaker` (0) | no role of that name in the decisions path. Other fleet-agent roles are refused outright | unclear |

**"Only the executive escalates."** Not enforced as the engine states it. Today the rule is wider and different:
`cmd_decision_write` (`bin/switchboard/answer_delivery.py:648`) lets *only the Chief of Staff, or a person in a plain shell*
write *any* decision action (`escalate`, `resolve`, `answer`, `supersede`); every other role is refused and audited
(`decisions.refused`). `refuse_human_tier` (line 154) exempts `escalate` from the own-tier rule on purpose, so the Chief of
Staff may escalate a `cos` decision, and a person may do anything. The engine's `escalate` by a non-executive is
`out-of-scope`; there is no such refusal kind. In plan review, `_escalate` is called by the planner's own `round` flow and
the target is the boss, or the owner when the planner is that boss (`owner_only`).

## 4. Existing tests that exercise these paths

Run each with `python3 bin/test-switchboard <Class>` (never the bare suite on a small sandbox). A flag-on run (shadow or
authoritative) must keep all of these green.

| Class | File | Exercises |
|---|---|---|
| `TestEscalateAndResolve` | `bin/test-switchboard` | escalate, resolve |
| `TestEscalateARequestOrAReport` | `bin/test-switchboard` | escalate of a request or report |
| `TestEscalationPrune` | `bin/test-switchboard` | `escalated-requests.json` prune |
| `TestEscalateANotice`, `TestEscalateALabelsOnlyHeldPullRequest` | `tests/switchboard/test_cases_43.py` | escalate, other kinds |
| `TestEscalateHeldPullRequestTier` | `tests/switchboard/test_escalate_human_tier.py` | tier read back after escalate |
| `TestDecisionBaselineSources`, `...Ids`, `...Headlines`, `...Folding`, `...Answered`, `...Writes`, `...Batch`, `...Views`, `...Status`, `...Projection` | `bin/test-switchboard` | the decisions characterisation; expected output is in `scenarios/switchboard/decisions-baseline/` (adapters `tests/switchboard/support/orders_and_adapters.py`, `baseline_adapters.py`; refresh only for a meant change with `DECISIONS_BASELINE_UPDATE=1`) |
| `TestPlanReviewCommands`, `TestPlanReviewCore` | `bin/test-switchboard`, `tests/switchboard/test_cases_31.py` | rounds, escalation, decide, consensus |
| `TestFleetkitDecisions` and the fsm4 classes | `tests/switchboard/test_fleetkit_decisions.py`, `test_fleetkit_fsm4.py` | the engine's own 840 vectors |
| `TestAuthorityModulesGuard`, `TestImpactEntriesMissing` | `tests/switchboard/test_cases_03.py`, `test_impact_entries.py` | see section 5 |

Some of these classes build a world and are heavy: on a small sandbox run one class at a time.

## 5. Proposed minimal wiring for S4b-1

(The plan as written for S4b-0. Section 7 records what S4b-1a actually wired; where they differ, section 7 is the account.)

Because the mapping is partial, shadow comparison can only be honest for the operations that map: **`escalate`,
`resolve`, `supersede`** (decisions) and **`escalate` / `grant-go`** (plan review). The rest has no `Observation` to build.

* **Call sites (shadow, no behaviour change).** After the legacy result is known, emit one `Observation(label, inputs,
  observed)` to an injected sink: in `cmd_decision_write` (`answer_delivery.py:648`), after the `escalate_decision` /
  `resolve_decision` line is produced and in `cmd_decision_supersede` (line 579) per id; and in `review_decide`
  (`bin/switchboard/plan_review.py:651`) after the ledger entry is appended. The `closed`, `go`, `budget_left` and ledger
  inputs must be *derived* from the decision dict and plan lineage state (for example `budget_left` from `_rounds_left`),
  which no code does today: where the derivation is not certain, the observation's `observed` is `None`, which the
  runner records as unmapped. A pure helper module, not the daemon, should own the derivation.
* **Env flag.** Daemon idiom: `os.environ.get("FLEET_...")` read at the point of use (for example `FLEET_REAL_GH` in
  `own_gh_path(name, environ=None)`, `bin/fleet-switchboard:3706`; `FLEET_STRICT_MESSAGE_TOO_LONG` line 2611). Pass an
  `environ` mapping, default `os.environ`, to `fleetkit.fsm4.shadow.shadow_enabled(env)`. The daemon does not read
  `fleetkit/core/config.py` `Settings`, which covers only the `FLOOR_*` contract. `bin/` still imports nothing from
  `fleetkit`: the first import is a decision for S4b-1 (the layer test forbids the reverse only).
* **Authoritative.** Do not wire it in S4b-1 for the unmapped commands. For the mapped three, the legacy refusal order
  (`refuse_human_tier`, then the action) must stay first, so a flag cannot loosen a refusal.
* **Size ceiling.** `python3 bin/size_ceilings.py check --tip origin/main --head HEAD` printed nothing and exited 0 (pass).
  The `fleet-switchboard` row of the Known violations table of `docs/architecture.md` owns the ceiling, and the file was
  at that ceiling when this was written: **no headroom**. Put new code in a part (`bin/switchboard/*.py`, listed in
  `bin/fleet-switchboard.parts`) and keep `bin/fleet-switchboard` itself no longer; any edit there that adds a line fails
  the check unless the ceiling is raised in the same diff. Parts have their own default limits in the architecture test.
* **Guards the edit would trip.** `TestAuthorityModulesGuard`: any module in `bin/` with a function name containing a
  word of the vocabulary in `docs/review-laws/impact-matrix.json` (`owner_hold.authority_modules`, for example `grant`,
  `decide`, `only`, `role`, `refuse`, `chief`) must be a top-tier path or be listed in `exempt`; `exempt` is empty today and
  the existing modules are named in the matrix's path list (`bin/plan_review.py`, `bin/switchboard/decisions_a.py`,
  `bin/switchboard/plan_review.py` among them). A new module needs an entry there, and `TestImpactEntriesMissing` /
  `docs/review-laws/impact-entries/` need a matching entry file. `tools/derive-closure --check` derives the clear's
  closure over the entry plus every part in `fleet-switchboard.parts`, so a new part must be added to that list and the
  closure regenerated. A change to the matrix or to these paths is a change to who may clear: it holds for the owner.
  Also keep `TestEveryTestClassIsolates` in mind: a new test class that builds no World must be registered in
  `bin/test-switchboard` in the same commit.

## 6. Open questions

1. What are `closed`, `go` and `budget_left` for a decision? No stored field exists. Plan review has a rounds budget and a
   consensus, but a decision from a report or an issue has neither.
2. Is `dispatch`/`extend` meant to be a plan review `start` and `round`, or a worker dispatch? Not established.
3. Is there any `oracle` (an automated check that can fail and raise a decision)? None found in `bin/`.
4. Where does `out-of-scope` happen? Nothing refuses with that meaning. Who is the `caretaker` actor in the daemon?
5. What does `cancel` (`closed = 1`) correspond to: a retired worker, a closed issue, a withdrawn plan? Not searched
   beyond the decision and plan-review paths.
6. The third tier `orchestrator` has no engine owner.
7. Statuses are implied by presence in a derived list, not stored: how should `resolved` and `superseded` be observed
   without a read-after-write?
8. The plan review's `tier` (a review tier of lanes) is a different thing from the decisions' `tier`; they share a word only.
9. Whether `escalated-requests.json` and the plan ledger are the only durable records of an escalation (no search of the
   merge-captain path beyond `escalate_decision`).
10. Test class names above were taken from the file; their exact scope was not run (heavy on this sandbox).

## 7. What S4b-1a wired (record-only shadow)

* **Flag.** `FLEET_FSM4_SHADOW=1`, read from the process environment at the point of use. Unset (the default) the daemon behaves
  byte for byte as before: the `fleetkit` import is not even attempted. The authoritative flag is section 8.
* **Part.** `bin/switchboard/fsm4_shadow_hook.py` (`observe`, `observe_decision` and the pure helpers `inputs_for_decision`,
  `observed_for_legacy`). It uses no name of the entry: it imports `os` and `sys` itself and takes the audit function as a
  parameter. The guarded import of `fleetkit.fsm4.shadow` happens only when the flag is on; an import error, an audit that
  raises or any other failure is swallowed. Records go to the audit log as `decisions.fsm4_shadow`.
* **Call sites.** `cmd_decision_write` (after an escalate or resolve went through, before its line is printed) and
  `cmd_decision_supersede` (per id, after the legacy write), each one `try` / `except Exception: pass` line pair.
* **Mapped.** Only escalate and resolve of a decision of tier `cos` or `human` that went through. `closed=0`, `go=1`,
  `budget_left=1` and the kind of the one pending decision are conventions (the daemon stores none of them), never facts.
  A person escalating is a deliberate divergence (the legacy allows it, the engine says out-of-scope).
* **Recorded as unmapped.** Supersede (the kind of the superseding decision is not derived) and a tier the engine lacks
  (`orchestrator`). A refused or failed write is NOT observed: both call sites run only after the legacy write went through.
* **Shadow failures.** An import, audit or comparison failure leaves one line on stderr and, when the audit function is
  known, an `fsm4_shadow_error` record; the legacy write is never affected.
* **Skipped.** `review_decide` of the plan review (no certain derivation of `go` and `budget_left`), `answer` and `batch`.

## 8. What S4b-1b wired (the authoritative flag, inert)

* **Flag.** `FLEET_FSM4_AUTHORITATIVE=1` (only the exact string `1`), read on every call from the same environment as the
  shadow flag; there is no latch and no cache keyed on it. `authoritative_enabled(environ)` never raises and a non-mapping is
  off. A mapping whose `get` raises reads as off and leaves one `fsm4 shadow: flag failed` line on stderr, so an unreadable
  flag is visible.
* **What "authoritative" means in this slice: nothing is decided by the engine.** The daemon's governance is not the engine's
  shape (section 2: only escalate, resolve and supersede map, the refusal kinds differ, `closed`, `go` and `budget_left` are
  not stored), so letting the engine decide would change behaviour nobody has specified. With the flag on the legacy path
  STILL decides every command: results, exit codes and files are byte-identical. The flag only turns the shadow comparison on
  as well and adds one `fsm4.authoritative_ignored` record per observed decision command through the same injected audit and
  guarded `observe` path: `{"decided_by": "legacy", "agreed": true | false | null}` (`null` when the case is unmapped). When the `fleetkit` import fails no record is written, only the stderr line.
* **Fallback.** Unset the flag, or set it to anything but `1`, and the previous behaviour returns with nothing left behind.
  With both flags unset nothing is imported and nothing is recorded.
* **Making the engine decide is an owner decision**, to be taken after the shadow and `authoritative_ignored` records show how
  the two diverge.

## 9. The engine as a veto of `escalate` (S4b-2a the function, S4b-2b the call)

* **What exists.** `authoritative_veto(action, decision, actor_kind, environ, audit)` in `bin/switchboard/fsm4_shadow_hook.py`
  is pure and never raises. With `FLEET_FSM4_AUTHORITATIVE` exactly `1` (read at every call), the action `escalate`, a tier
  that maps (`cos`, `human`) and an actor that is not the executive, it asks `fleetkit.fsm4.step` and returns the refusal text
  `fsm4: escalate by a non-executive actor` when the engine refuses; otherwise `None`. The engine only vetoes, never grants:
  an acceptance, an unmapped tier or any failure (import, step, derivation: fail-open by the owner's rule: one stderr line `fsm4 veto: failed` and a record with result `error`) returns `None`
  and the legacy path decides. One `fsm4.authoritative_checked` record (`accepted`, `vetoed`, `unmapped`, `deferred`, `error`) goes
  to the injected audit when the flag is on and the action is `escalate`.
* **Called (S4b-2b).** `cmd_decision_write` calls it once, after the legacy refusals (`refuse_human_tier` and the role check
  run first and stay first) and before the legacy escalate. A veto refuses with an audit record `decisions.refused` (reason
  `fsm4: escalate by a non-executive actor`), the usage exit code, and writes nothing. Active only for `escalate`: for resolve,
  supersede and answer `authoritative_ignored` still applies. For every caller the daemon accepts today (the Chief of Staff,
  a person at a shell) the behaviour is identical with the flag unset and set to `1`, apart from one `fsm4.authoritative_checked`
  record (audit event `decisions.fsm4_authoritative`); tests: `tests/switchboard/test_fleetkit_fsm4_veto_world.py`.
  This touches the authority area (who may escalate).
* **Inputs.** The conventions of section 7 (`_CONVENTION` in the part).
* **Actor mapping (the author's interpretation, to be confirmed by the owner).** The Chief of Staff and a person at a shell
  both map to the executive actor (the owner must never be locked out; the engine's human actor has no counterpart in this
  path). Every other role maps to the caretaker and is vetoed; the legacy role check refuses those first, so the veto is
  defence in depth if that check is ever loosened. The engine refusing an executive (a human-tier decision) is left to the
  legacy refusal (`deferred`): the veto never fires for an executive.
* **Off.** Unset the flag.
