# Reminder lifecycle: phases, events and open questions (design note, no code)

Purpose: the reminder delivery code has no literal state machine. A reminder's phase is implicit in its fields (`at`, `ttl`,
`every`, `key`, `from`, `condition`, `wake_class`) and in where the item sits (the `reminders.json` store, the repeat record, the
audit). This note derives the phases from the code so the owner can confirm them before any formal model is written. Be careful:
**INFERRED** marks a phase the code never names; "unknown" marks something the code does not settle.

Files: `R` = `bin/switchboard/reminders.py` (the daemon; it owns the due check, ttl, conditions and delivery, and still wraps the
modules below), `fleetkit/switchboard/` modules `reminders_store`, `reminders_chain`, `reminders_rearm`, `reminders_repeat`,
`reminders_late`, `reminders` (time grammar), `wake_merge`, `delivery_judge`. `ci_queue.py` measures CI runs and has no reminder
state at all (it is out of scope for the lifecycle). Line numbers are of the checkout this note was written against.

## 1. Phases

A reminder is one JSON item in `reminders.json` (`reminders_store.read_reminders`). A phase is a property of that item at a moment.

| Phase | Name in code? | Meaning |
|---|---|---|
| `pending` | no (INFERRED): "pending" appears only in comments ("one pending per owner and key") | in the store, `at > now` |
| `due` | yes: `ReminderFacts.due()` | in the store, `at <= now`; not yet judged |
| `condition-gated` | partly: `condition`, `verdict()` | due and carries a `condition` (`unless_report_from`, `while_running`, `until_closed`, `until_merged`); checked once, at the due time |
| `queued as fact` | no (INFERRED) | judged deliverable; a `reminder:<id>` fact exists for this pass only (not stored) |
| `delivered` | yes: audit key `reminder:<id>`, `remove_delivered` | the send path reported `sent`; the item is removed from the store |
| `rearmed` | yes: audit `reminder.rearm`, `rearm_item` | a delivered `every` item produced a NEW item (new id, next grid tick); the old one is gone |
| `dropped: ttl` | yes: audit `reminder.drop_ttl` | due for longer than `ttl` (default `REMINDER_TTL_MAX`, 24h); removed unsent |
| `dropped: condition` | yes: audit `reminder.drop` (+ `reminder.drop_notice` to the setter) | verdict is a reason, not `deliver` (condition moot, worker gone, already reported) |
| `dropped: superseded` | yes: audit `reminder.drop_superseded` | a newer copy of the same `key` and recipient exists; the older one is removed |
| `cancelled` | yes: `recheck_delivery` returns `"cancelled"`; `cancel_chain` | removed from the store by the setter before delivery |
| `swept` | yes: `ReminderFacts.swept` | removed in this pass by `drop_older_copies` when a newer copy was delivered |
| `orphaned` | yes: `retired_orphans` | recipient (or chain sender) is a retired worker; pruned without rearm |
| `repeat-held` | yes: `repeat_held` | NOT a state of an item: the item is never created (see 2, `add_repeat_reminder`) |
| `late` / `delayed` | yes: `delayed_text`, `late_reminder_*` | a text annotation on a delivered item, not a phase |

Terminal phases: `delivered` (after its rearm, if any), every `dropped:*`, `cancelled`, `swept`, `orphaned`.

## 2. Events

`tick` (a pass: `ReminderFacts.__call__`), `delivery accepted` (send path says `sent`), `delivery refused or failed` (exception, lane
gone or held), `ttl expiry` (checked in the tick), `rearm` (inside `remove_delivered`), `cancel` (`cancel_chain`,
`remove_reminders`), `condition change` (verdict changes between ticks; see question 4), `superseded` (a newer same-key copy
is added or delivered), `prune` (delivery found in the transcript or inbox), `add` (`add_reminder`, `add_repeat_reminder`).

## 3. Transition table

| Phase | Event | Next phase / output | Implemented in |
|---|---|---|---|
| (none) | add | `pending`; same sender and key: older copies with `at > created` removed | `reminders_store.py:add_reminder` (118) |
| (none) | add through repeat rule, state unchanged inside the window (6h) | nothing stored; returns None | `reminders_repeat.py:repeat_held` (83), `add_repeat_reminder` (124) |
| (none) | add through repeat rule, stored | `pending`, then the repeat is recorded (only after the add) | `reminders_repeat.py:add_repeat_reminder` (124), `repeat_record` (99) |
| `pending` | tick, `at > now` | `pending`, no output | `R:ReminderFacts.due` (321) |
| `pending` | tick, `at <= now` | `due` | `R:ReminderFacts.due` (321) |
| `pending` / `due` | cancel | `cancelled` | `reminders_store.py:cancel_chain` (155), `remove_reminders` (145) |
| `due` | tick, `now - at > ttl` | `dropped: ttl`; audit; a 24h-default drop with no newer copy notifies the recipient | `R:ReminderFacts.__call__` (506) |
| `due` | tick, newer same-key copy exists and is not gated | `dropped: superseded` | `R:ReminderFacts.__call__` (506), `reminders_store.py:drop_superseded_item` (167) |
| `due` | tick, no condition | `queued as fact` | `R:ReminderFacts.__call__` (506) |
| `due` with condition | tick, verdict `deliver` | `queued as fact` | `R:verdict` (364) |
| `due` with condition | tick, verdict unreadable (None) | `queued as fact`, text marked "(condition unreadable)", audit | `R:__call__` (506) |
| `due` with condition | tick, verdict is a reason | `dropped: condition`; setter notified | `R:__call__` (506), `R:notify_drop` (402) |
| `queued as fact` | re-check under lock: gone from the store | `cancelled` or `swept`; not delivered | `R:recheck_delivery` (456) |
| `queued as fact` | re-check: newer ungated copy | `dropped: superseded` | `R:recheck_delivery` (456) |
| `queued as fact` | stale judged (an alert or pass fact only, not a plain reminder) | dropped with a reason | `delivery_judge.py:judge_delivery` (106) |
| `queued as fact` | many reminders for one lane | one merged message; members keep their keys | `wake_merge.py:merge_reminder_copies` (64), `merge_wake_facts` (37) |
| `queued as fact` | delivery accepted | `delivered` (+ `rearmed` if `every`) | `R:ReminderFacts.release` (474) -> `reminders_chain.py:remove_delivered` (45) |
| `queued as fact` | delivery refused, lane gone or held | stays in the store as `due`; next tick tries again | `R:ReminderFacts.release` (474) |
| `due` | transcript or inbox already holds `reminder:<id>` (a crash before removal) | `delivered` (+ `rearmed`) | `reminders_chain.py:prune_delivered_reminders` (102) |
| `delivered` with `every` | rearm | NEW item: new id, `at = next_tick(at, every, now)`, same key and sender | `reminders.py:rearm_item` (100), `reminders_rearm.py:rearm_item` (23) |
| `delivered`, `from == to` | self-wake note | recorded in `self-wakes.json` (feeds the polling-chain refusal) | `reminders_rearm.py:note_self_wake` (51) |
| any | recipient retired | `orphaned` (no rearm) | `reminders_chain.py:retired_orphans` (83) |
| (none) | add: unkeyed self-reminder under 15m soon after a self-wake | refused (an add error) | `reminders_chain.py:self_poll_chain` (31) |

`delivery refused` has no phase of its own and no retry counter: refusal means the item simply stays `due`.

## 4. Invariants the code seems to intend

| Invariant | Enforced by |
|---|---|
| A delivered reminder does not reappear | partly: removal under the lock after `sent` (`remove_delivered`) and the transcript prune (`prune_delivered_reminders`). A crash between send and removal is the known gap; the prune closes it only if the key is found within `since_slack`. Otherwise not enforced |
| An `every` chain rearms exactly once per delivery | at most once: `remove_delivered` skips the rearm when a newer same-key, same-sender item with `at > now` exists (`reminders_chain.py:45`). "At least once" is not enforced: see questions 1 and 2 |
| A rearmed `at` is on the grid and anchored to the schedule, never drifting | `next_tick` (`reminders.py:95`), covered by the grid tests |
| A ttl-expired reminder is never delivered | the ttl check precedes the condition check and the fact in `__call__` (506). Not enforced after that point: the re-check in `recheck_delivery` does not look at ttl, so a reminder that expires between the tick and the send can be delivered (unknown how long that window is) |
| One pending reminder per sender and key | `add_reminder` (`reminders_store.py:118`), under the lock; a due copy is not removed there |
| A condition is judged once, at the due time | `R:__call__` comment (#2243); an unreadable condition delivers |
| A repeat is recorded only after the reminder is stored | `add_repeat_reminder` (124) |
| A drop never rearms a chain | by omission (nothing calls `rearm_item` outside `remove_delivered`); not asserted by a test that this note found |
| Store writes are atomic and serialised | `write_reminders` (atomic replace), `reminders_lock` (flock) |

## 5. Disagreements and ambiguities (questions for the owner)

1. **A dropped item ends its `every` chain.** `dropped: ttl`, `dropped: condition` and `orphaned` call `remove_reminders` and never
   `rearm_item`. For an `every` reminder that was down for over `ttl`, the whole chain silently stops. Intended, or should a ttl
   drop of an `every` item rearm? (Unknown: the tests found pin the drop, not the chain.)
2. **Rearm needs the item still in the file.** `remove_delivered` rearms only items it finds in the store. A cancel racing a
   delivery ends the chain (the comment says that is intended: "a cancelled one is never brought back").
3. **Two sources of "delivered".** The store removal, the transcript/inbox key (`prune`) and the audit's FIRST `v2.synthetic`
   line (`reminders_late._pair_reminders`) are three views of the same fact. If they disagree (a re-sent key), lateness counts
   follow the first send. Which one is the truth? Unknown.
4. **Condition change after the due check.** A condition is judged once. A reminder whose condition becomes true (or false) after
   the tick that judged it is already a fact. Intended (per #2243), but the table has no "condition change" row for that reason.
5. **ttl vs `recheck_delivery`.** See section 4: the re-check does not repeat the ttl test.
6. **Supersession with a gated newer copy.** The older copy is delivered if the newer one's condition says drop, and the newer
   one's verdict is evaluated twice (in `__call__` and again at its own due time). Intended; the double read is not documented.
7. **Rearmed items inherit everything.** `rearm_item` copies the item with `dict(item, ...)`, so `ttl`, `condition` and `wake_class`
   carry to every later tick, including a `since` in a condition that was true only for the first launch. Unknown whether intended.
8. **`repeat-held` is not an item phase.** A held repeat leaves no trace (no audit in these modules). Whether a held repeat should
   be audited is unknown.
9. **`merge_reminder_copies` merges by text**, keyed or not; its members are all removed on delivery, but each member's `every`
   rearm is decided per id. Whether a merged group rearms every member is unknown (the code does it per member).

## 6. Recommendation

A Lean model is worth it, but only after questions 1, 2 and 5 are answered, because the model would otherwise pin a guess. The
abstraction: a per-item machine over the phases above with state `(phase, at, ttl, every?)` and a single abstract `store`
of items keyed by id; events `tick(now)`, `accept`, `refuse`, `cancel`, `add`. Leave out text, merging, the judge, grid
arithmetic, files and locks (modelled as atomic steps). Proofs: terminal phases are absorbing; `delivered` yields at most one
successor when `every` is set; no transition from a phase with `now - at > ttl` reaches `delivered` through `tick`; a
`refuse` never changes the item. First step before the model: lift the phase decision out of `ReminderFacts.__call__` (about 60
lines of mixed reads, audits and writes) into one pure function `classify(item, now, others, verdict) -> phase`, with the daemon
performing the I/O. That function is the natural thing to formalise and test against vectors, as the decision machine was.
