# Fleet Kit Swarm Triage: 95-task manifest (revision 3)

Revision 3 adds fk-t92..fk-t95 (the shared-resolver consolidation and the per-domain legacy-deletion tasks the councils asked for). Revision 2 added fk-t76..fk-t91: one cutover task for each extraction task fk-t45..fk-t60 (council finding: an extraction with no cutover task leaves a duplicate with no owner or end). Notes from Wave 1: fk-t20 and fk-t26 were no-ops (their extraction already existed from S6c-1/S6c-2); fk-t21 and fk-t27 are the real HUD cutovers. Generated for the owner-approved Swarm Triage of charter #34 (the ground-up refactor). The machine-readable manifest is `fk-triage-manifest.json` (format `fleet-kit-swarm-triage-1`); this page is its summary.

## Shape

- 95 tasks (fk-t01..fk-t91) over 10 domains; critical path 17 tasks; 34 tasks ready now (no deps, no owner input); 11 need an owner decision or action; 6 are in the authority area (the owner reviews the diff).
- Recipes: C x32, D x6, DOC x4, I x2, P x1, S x4, T x5, X x41 (recipe texts are in the manifest `recipes` object; the standing guard-set command is in `standing_guards`).

## Domains and integration branches

| Domain | Integration branch | Tasks | Ids |
|---|---|---|---|
| decisions | `swarm/fk-int-decisions` | 9 | t36, t37, t38, t39, t40, t41, t42, t43, t44 |
| docs | `swarm/fk-int-docs` | 4 | t72, t73, t74, t75 |
| flat | `swarm/fk-int-flat` | 10 | t56, t57, t58, t59, t60, t87, t88, t89, t90, t91 |
| floor | `swarm/fk-int-floor` | 8 | t28, t29, t30, t31, t32, t33, t34, t35 |
| hud | `swarm/fk-int-hud` | 8 | t20, t21, t22, t23, t24, t25, t26, t27 |
| parts | `swarm/fk-int-parts` | 22 | t45, t46, t47, t48, t49, t50, t51, t52, t53, t54, t55, t76, t77, t78, t79, t80, t81, t82, t83, t84, t85, t86 |
| queue | `swarm/fk-int-queue` | 6 | t01, t15, t16, t17, t18, t19 |
| reminders | `swarm/fk-int-reminders` | 13 | t02, t03, t04, t05, t06, t07, t08, t09, t10, t11, t12, t13, t14 |
| ship | `swarm/fk-int-ship` | 10 | t66, t67, t68, t69, t70, t71, t92, t93, t94, t95 |
| tests | `swarm/fk-int-tests` | 5 | t61, t62, t63, t64, t65 |

Per-task branches are `swarm/fk-int-<domain>/<task id>`. Workers coordinate on the shared board and /btw; a task is claimed on the board before work starts.

## Ordering

Within a domain, tasks that share a file are chained (the generator verified that no two tasks sharing a non-hot spine path are unordered). Domains are independent of each other except `ship` (fleetkit/ must ship with every install before any `_legacy_` body is deleted) and `docs` (after the code it documents). Width by dependency layer: L1=38, L2=30, L3=5, L4=4, L5=3, L6=2, L7=1, L8=1, L9=1, L10=1, L11=1, L12=1, L13=1, L14=1, L15=1, L16=1, L17=3.

## Tasks

| Id | Domain | Recipe | Size | Status | Deps | Title |
|---|---|---|---|---|---|---|
| fk-t01 | queue | P | L | ready | - | Cut the launch-queue section out of bin/switchboard/reminders.py into its own part |
| fk-t02 | reminders | X | M | waits-on-deps | t01 | Extract rearm_item and the self-wake helpers |
| fk-t03 | reminders | C | M | waits-on-deps | t02 | Cut rearm_item over to fleetkit |
| fk-t04 | reminders | X | M | waits-on-deps | t03 | Extract the wake-merge functions |
| fk-t05 | reminders | C | M | waits-on-deps | t04 | Cut the wake-merge functions over |
| fk-t06 | reminders | X | M | waits-on-deps | t05 | Extract the delivery-judging functions |
| fk-t07 | reminders | C | M | waits-on-deps | t06 | Cut the delivery-judging functions over |
| fk-t08 | reminders | X | M | waits-on-deps | t07 | Extract the late-reminder readers |
| fk-t09 | reminders | C | M | waits-on-deps | t08 | Cut the late-reminder readers over |
| fk-t10 | reminders | X | M | waits-on-deps | t09 | Extract the CI-queue measurement |
| fk-t11 | reminders | C | M | waits-on-deps | t10 | Cut the CI-queue measurement over |
| fk-t12 | reminders | X | M | waits-on-deps | t11 | Extract the repeat-suppression store |
| fk-t13 | reminders | C | M | waits-on-deps | t12 | Cut the repeat-suppression store over |
| fk-t14 | reminders | X | L | waits-on-deps | t13 | Extract the delivered-reminder pruning and chain check |
| fk-t15 | queue | X | M | waits-on-deps | t01 | Extract the queue composites |
| fk-t16 | queue | C | M | waits-on-deps | t15 | Cut the queue composites over |
| fk-t17 | queue | X | M | waits-on-deps | t16 | Extract the pure selection of queue_next |
| fk-t18 | queue | C | M | waits-on-deps | t17 | Cut queue_next's selection over |
| fk-t19 | queue | X | M | waits-on-deps | t18 | Extract the queue CLI formatting |
| fk-t20 | hud | X | M | ready | - | Extract the rest of the tile model |
| fk-t21 | hud | C | M | waits-on-deps | t20 | Cut the rest of the tile model over |
| fk-t22 | hud | X | M | ready | - | Extract the velocity model |
| fk-t23 | hud | C | M | waits-on-deps | t22 | Cut the velocity model over |
| fk-t24 | hud | X | M | ready | - | Extract the inspector model |
| fk-t25 | hud | C | M | waits-on-deps | t24 | Cut the inspector model over |
| fk-t26 | hud | X | M | waits-on-deps | t22 | Extract build_view's core with injected collaborators |
| fk-t27 | hud | C | M | waits-on-deps | t26 | Cut build_view over |
| fk-t28 | floor | X | M | ready | - | Extract the heartbeat pane tick |
| fk-t29 | floor | C | M | waits-on-deps | t28 | Cut the heartbeat pane tick over |
| fk-t30 | floor | X | M | ready | - | Extract the Floor status model |
| fk-t31 | floor | C | M | waits-on-deps | t30 | Cut the Floor status model over |
| fk-t32 | floor | X | M | ready | - | Extract the health-record readers |
| fk-t33 | floor | X | M | ready | - | Extract the load and backlog figures |
| fk-t34 | floor | C | M | waits-on-deps | t33 | Cut the load and backlog figures over |
| fk-t35 | floor | X | M | ready | - | Extract the liveness readers |
| fk-t36 | decisions | X | L | ready | - | Extract the report-tier and decision-core derivations |
| fk-t37 | decisions | C | M | waits-on-deps | t36 | Cut the decision-core derivations over |
| fk-t38 | decisions | X | M | ready | - | Extract the decision fact readers |
| fk-t39 | decisions | X | M | ready | - | Extract the batch decision functions |
| fk-t40 | decisions | X | M | ready | - | Extract the report-derived decisions |
| fk-t41 | decisions | X | M | ready | - | Extract the order-derived decisions and derive_decisions |
| fk-t42 | decisions | I | M | blocked-on-owner | - | Plan-review hook points for the FSM 4 shadow |
| fk-t43 | decisions | DOC | M | waits-on-deps | t42 | Record the escalate veto semantics and the executive-actor mapping |
| fk-t44 | decisions | X | M | blocked-on-owner | - | Extract the answer/resolve command argument checks |
| fk-t45 | parts | X | L | ready | - | Extract the pure functions of bin/switchboard/triage.py |
| fk-t46 | parts | X | L | ready | - | Extract the pure functions of bin/switchboard/sweep.py |
| fk-t47 | parts | X | L | ready | - | Extract the pure functions of bin/switchboard/handoff.py |
| fk-t48 | parts | X | L | ready | - | Extract the pure functions of bin/switchboard/judge_request.py |
| fk-t49 | parts | X | L | ready | - | Extract the pure functions of bin/switchboard/v2_transport.py |
| fk-t50 | parts | X | L | ready | - | Extract the pure functions of bin/switchboard/agents_verify.py |
| fk-t51 | parts | X | L | ready | - | Extract the pure functions of bin/switchboard/docker_reaper.py |
| fk-t52 | parts | X | L | ready | - | Extract the pure functions of bin/switchboard/facts.py |
| fk-t53 | parts | X | L | ready | - | Extract the pure functions of bin/switchboard/alert_labels.py |
| fk-t54 | parts | X | L | ready | - | Extract the pure functions of bin/switchboard/pr_explain.py |
| fk-t55 | parts | X | L | ready | - | Extract the pure functions of bin/switchboard/heavy_budget.py |
| fk-t56 | flat | X | M | ready | - | Extract the pure functions of bin/plan_ledger.py |
| fk-t57 | flat | X | M | ready | - | Extract the pure functions of bin/merge_gate.py |
| fk-t58 | flat | X | M | ready | - | Extract the pure functions of bin/registry.py |
| fk-t59 | flat | X | M | ready | - | Extract the pure functions of bin/lost_worker.py |
| fk-t60 | flat | X | M | ready | - | Extract the pure functions of bin/push_watch.py |
| fk-t61 | tests | T | L | ready | - | Test split: next self-contained batch (A) |
| fk-t62 | tests | T | L | waits-on-deps | t61 | Test split: next self-contained batch (B) |
| fk-t63 | tests | T | L | waits-on-deps | t62 | Test split: next self-contained batch (C) |
| fk-t64 | tests | T | L | waits-on-deps | t63 | Test split: classes that share module-level helpers (with their helpers) |
| fk-t65 | tests | T | L | waits-on-deps | t64 | Test split: lower the bin/test-switchboard ceiling to the measured size |
| fk-t66 | ship | S | M | blocked-on-owner | - | Ship fleetkit/ in the worker image |
| fk-t67 | ship | S | M | blocked-on-owner | - | Ship fleetkit/ with the daemon install |
| fk-t68 | ship | S | M | waits-on-deps | t66, t67 | Prove the cutover wrappers under a bare install |
| fk-t69 | ship | D | L | blocked-on-owner | t68, t14, t19 | Delete the legacy reminders and queue bodies |
| fk-t70 | ship | D | M | blocked-on-owner | t68, t20, t21, t22, t23, t24, t25, t26, t27 | Delete the legacy HUD bodies |
| fk-t71 | ship | D | M | blocked-on-owner | t68, t28, t29 | Delete the legacy heartbeat bodies |
| fk-t72 | docs | DOC | M | ready | - | Rewrite the fleetkit section of docs/architecture.md to the real state |
| fk-t73 | docs | DOC | M | ready | - | Write docs/commissioning-recipe.md |
| fk-t74 | docs | DOC | M | waits-on-deps | t73 | Add tools/fleetkit-precheck |
| fk-t75 | docs | I | M | ready | - | Inventory what is left of bin/fleet-switchboard after the cutovers |
| fk-t76 | parts | C | M | waits-on-deps | t45 | Cut the functions extracted by fk-t45 over to fleetkit (triage.py) |
| fk-t77 | parts | C | M | waits-on-deps | t46 | Cut the functions extracted by fk-t46 over to fleetkit (sweep.py) |
| fk-t78 | parts | C | M | waits-on-deps | t47 | Cut the functions extracted by fk-t47 over to fleetkit (handoff.py) |
| fk-t79 | parts | C | M | waits-on-deps | t48 | Cut the functions extracted by fk-t48 over to fleetkit (judge_request.py) |
| fk-t80 | parts | C | M | waits-on-deps | t49 | Cut the functions extracted by fk-t49 over to fleetkit (v2_transport.py) |
| fk-t81 | parts | C | M | waits-on-deps | t50 | Cut the functions extracted by fk-t50 over to fleetkit (agents_verify.py) |
| fk-t82 | parts | C | M | waits-on-deps | t51 | Cut the functions extracted by fk-t51 over to fleetkit (docker_reaper.py) |
| fk-t83 | parts | C | M | waits-on-deps | t52 | Cut the functions extracted by fk-t52 over to fleetkit (facts.py) |
| fk-t84 | parts | C | M | waits-on-deps | t53 | Cut the functions extracted by fk-t53 over to fleetkit (alert_labels.py) |
| fk-t85 | parts | C | M | waits-on-deps | t54 | Cut the functions extracted by fk-t54 over to fleetkit (pr_explain.py) |
| fk-t86 | parts | C | M | waits-on-deps | t55 | Cut the functions extracted by fk-t55 over to fleetkit (heavy_budget.py) |
| fk-t87 | flat | C | M | waits-on-deps | t56 | Cut the functions extracted by fk-t56 over to fleetkit (plan_ledger.py) |
| fk-t88 | flat | C | M | waits-on-deps | t57 | Cut the functions extracted by fk-t57 over to fleetkit (merge_gate.py) |
| fk-t89 | flat | C | M | waits-on-deps | t58 | Cut the functions extracted by fk-t58 over to fleetkit (registry.py) |
| fk-t90 | flat | C | M | waits-on-deps | t59 | Cut the functions extracted by fk-t59 over to fleetkit (lost_worker.py) |
| fk-t91 | flat | C | M | waits-on-deps | t60 | Cut the functions extracted by fk-t60 over to fleetkit (push_watch.py) |
| fk-t92 | ship | S | L | blocked-on-owner | t01, t02, t03, t04, t05, t06, t07, t08, t09, t10, t11, t12, t13, t14, t15, t16, t17, t18, t19, t20, t21, t22, t23, t24, t25, t26, t27, t28, t29, t30, t31, t32, t33, t34, t35, t38, t39, t45, t46, t47, t48, t49, t50, t51, t52, t53, t54, t55, t56, t57, t58, t59, t60, t69, t70, t71, t76, t77, t78, t79, t80, t81, t82, t83, t84, t85, t86, t87, t88, t89, t90, t91 | Consolidate the guarded-import resolver (_via_fleetkit idiom) into one shared helper |
| fk-t93 | ship | D | L | blocked-on-owner | t45, t46, t47, t48, t49, t50, t51, t52, t53, t54, t55, t68, t76, t77, t78, t79, t80, t81, t82, t83, t84, t85, t86, t92 | Delete the legacy bodies of the parts domain cutovers |
| fk-t94 | ship | D | L | blocked-on-owner | t30, t31, t32, t33, t34, t35, t56, t57, t58, t59, t60, t68, t87, t88, t89, t90, t91, t92 | Delete the legacy bodies of the flat-module cutovers |
| fk-t95 | ship | D | L | blocked-on-owner | t38, t39, t68, t92 | Delete the legacy bodies of the decisions-domain cutovers |

## Needs the owner

- Authority area (diff reviewed by the owner): fk-t36, fk-t37, fk-t40, fk-t41, fk-t44, fk-t95.
- Decisions or actions: fk-t42, fk-t44, fk-t66, fk-t67, fk-t69, fk-t70, fk-t71, fk-t92, fk-t93, fk-t94, fk-t95 (image roll and installer runs are owner actions; the deletion tasks wait for proof that every install ships fleetkit/; the plan-review shadow needs answers to open questions 1-5 of docs/fsm4-hook-points.md).

## Known risks

- `bin/test-switchboard` registration lines are touched by almost every task (one name inside an existing line); the fk-t61/fk-t62/fk-t63/fk-t64/fk-t65 split tasks also remove large ranges from it, so they should land in a quiet window.
- Extraction tasks for the big parts (domains `parts`, `flat`) say `discover the pure functions with windowed grep`: the worker, not this manifest, names the functions; expect some to report `nothing pure to extract` and close early.
- The two cut-over chains (`reminders`, `queue`) edit live-state paths: the recipe forbids a retry after a possible write.
- Floor infrastructure faults seen in Phase 2 (HTTP 500 from the session service, a controller rollout) were transient and cleared on relaunch.
- The ship tasks fk-t66, fk-t67, fk-t68, fk-t69, fk-t70, fk-t71, fk-t92, fk-t93, fk-t94, fk-t95 are owner actions in part (image roll, installer run); the deletion tasks wait for them.
