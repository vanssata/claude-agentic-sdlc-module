# Plan: Process audit 2026-12

[Intent and answers](../intent/process-audit-2026-12.questions.md) · [Specification including intent](../specs/process-audit-2026-12.md) · [Evidence](../specs/process-audit-2026-12.facts.md)

Deliver 13 separately verified tasks in the order below. R40 is a measurement after delivery. Use `--from-topic process-audit-2026-12` on each start. The user accepted concerns 1–10 and the proposed defaults in the planning conversation. These decisions resolve the spec's open policy questions.

| Concern | Decision |
|---|---|
| 1 | New installs use `by_files`. Existing projects keep `one` until explicit opt-in. Keep all R26 exclusions. |
| 2–3 | Only declared, ignored, non-live project scratch. Print and journal test/golden pins, at most 40 within 2 s. |
| 4–5 | One active task per checkout. A successful mutating command can take ownership and must journal the transfer. Session identity protects against accidents. |
| 6 | Accept residual risks of shared temp roots and wrongly declared scratch. Document private temporary directories and exclude sensitive data. |
| 7 | Carry preferences only within the same project for four hours after close. Never transfer consent. |
| 8 | Limit read exceptions to R13 and deterministic commit generation to the body. Keep existing behaviour without a reliable runtime ID. |
| 9 | Resolve runtime uncertainties through the checks in WP1, WP5, WP2, WP11 and WP6 before changing each affected path. |
| 10 | Grandfather this spec. Apply the 250-line limit to future specs. |

Suite defaults are 600 seconds and 20 runs. A task becomes stale after four hours. The decision window remains 120 seconds.

## Files that change

Expand the following relative paths in each row before registration. A bare Python module filename is under `skills/ai-task/rr_state/`. A test stem means `tests/test_<stem>.py`. New files are marked **new**. Each row includes the corresponding fixed-text references at the end for impact review. Keep historical captures immutable. Register exact affected fixtures before editing (C4).

| Set | Files and checks |
|---|---|
| S | For changed state names run `python3 tools/state-partition.py --write` with `tests/fixtures/state/partition.json`. Check state_layout, state_partition_write and state_characterization. For changed CLI output include affected `tests/fixtures/state/goldens/{help,light,guarded,full,dialog}.txt`. |
| G | `tests/fixtures/guard-characterization/golden.txt`, guard_characterization, guard_differential, antigravity_hooks. Inspect scope cases in `tests/fixtures/scope-guard/*.json` and `tests/fixtures/codex-hooks/2*-scope-*.json` (also 22-scope-apply-patch-mixed.json and 23-scope-apply-patch-forbidden.json). Re-record only intentional differences for that row. |
| H | For shipped templates or `ai/`, run `python3 tools/build-template-history.py`. Include `skills/project-update/history/index.json`, affected `skills/project-update/history/blobs/*`, `tests/fixtures/update/goldens/{apply,errors,help,plan}.txt`. Run project_update, regenerate, update_characterization. |
| W | H plus `skills/ai-init/templates/.ai/policies/weight.json`, `skills/ai-task/weight.py` (mirror), `skills/ai-init/templates/.ai/policies/weight.md`, `.ai/policies/weight.md`, `docs/weight.md`, weight. Render mirrors from the respective effective tables with `state.py weight --mirror`. Preserve project overrides. |
| K | skills_surface, instruction_budget, doc_texts for changed instructions. |

## Order of work

### s1 — WP0 · R1 · light candidate, b0

**Consumes** none

Freeze the six current decisions before production edits. Use isolated roots, explicit runtime IDs and fixed elapsed times. Prove the tests pass on the starting revision. Keep legacy expectations under compatibility settings as each later row changes its default.

- **Files** ai_scope_guard, ai_path_guard, ai_task_state, choices. Tests only.
- **Checks** R1 below. No production or golden diff.

### s2 — WP1 · R2–R6 · full, b2

**Consumes** s1

First exercise both guards on `.ai/local/scratch/` and an external private temp file. In `check` and `_check_bound` run forbidden checks first, then apply one per-target predicate. Resolve parent and existing leaf links, reject escapes and compare path components. External temp roots exclude the real checkout. Inside it require declared containment, the spec live-list exclusions and a successful bounded `git check-ignore -q --`. Keep ordinary scope checks for every other target. In `check_bash` point the long-command error at an actually usable location. Keep LONG_CMD unchanged.

- **Files** G, H, `hooks/guard/{scope,git,paths_bash}.py` (optional timeout in `git_out`), `skills/ai-init/templates/.ai/policies/scope.json` **new**, `docs/hooks.md`, ai_scope_guard, ai_path_guard.
- **Checks** R2–R6, including a repository under /tmp and a mixed write.

### s3 — WP3 · R11–R12 · guarded candidate, b1

**Consumes** s1, s2

Update both control-file refusals in `interpreter_text` and ordinary owner scope exits in `check` and `_check_bound`. Keep the reason first. End with the read route or a shell-safe amendment for this path. Keep forbidden refusals distinct. Exercise existing `report_cmd.py::cmd_status` and `cli.py` registration for `status --json`.

- **Files** G, `hooks/guard/{paths_interp,scope}.py`, `docs/hooks.md`, ai_scope_guard, ai_path_guard, ere_unit, doc_texts.
- **Checks** R11–R12. Compare verdicts before comparing wording.

### s4 — WP5 · R14–R16 · guarded candidate, b1

**Consumes** s1

Check four keyed questions and the maximum option count on each runtime. Use smaller keyed calls if required, never repeat an answered question. Implement `choice session` and reset in `cmd_choice`. Route through picker answers, keep project defaults first and preserve explicit overrides. Store validated runtime-scoped records under `.ai/state/sessions/<id>.json` with mode 0600. Bind a preferences-only transfer to the project and source close time. Expire after four hours without refreshing on read. No valid ID means per-task behaviour. WP12 connects the closing handoff. Use the actual workers reader and setup writer.

- **Files** S, K, `choices.py`, `questions_cmd.py`, `questions.py`, `cli.py`, `policy.py` (read_workers), `fs.py`, `dialog.py`, `skills/rr-setup/setup.py` (workers_values, cmd_workers), `skills/rr-{build,spec,plan,review,ship}/SKILL.md`, choices, setup, dialog_contract, dialog_consent.
- **Checks** R14–R16. If changes affect installation decisions, classify b2 and use full before editing.

### s5 — WP8 · R23–R27 · full, b2 · highest risk

**Consumes** s1, s4

Keep the shipped fallback `one` for installations without a review key. Seed `by_files` only in the fresh-project overlay, with a 20-file limit. In `scaffold_ai.py::main` distinguish fresh creation from a rerun in an existing project missing its overlay. In `split_once` keep the old default during update and legacy split, including when the old overlay matches a shipped template. Preserve explicit overrides and announce opt-in in update output and CHANGELOG. Test the effective policy after a second update.

Compute eligibility once for `close_owed`, `cmd_close_v7` and the status recommendation. Use actual distinct changed paths from `sensors.diff_files`, a green suite and e2e settlement on the same tree, both facts and all R26 exclusions. Unknown evidence, open blockers or failed counting retain review. Journal `review_waived` only on successful waived close. Keep full approval intact. Make the light route weigh first and pass explicit reviewer tiers.

- **Files** S, W, K, `skills/ai-init/templates/.ai/policies/weight.project.json`, `skills/project-update/rr_update/{weights,build}.py`, `skills/rr-setup/{setup,scaffold_ai}.py`, `close.py`, `policy.py` (review_next_action), `report_cmd.py`, `skills/rr-{build,review}/SKILL.md`, `ai/agents/reviewer.md`, `CHANGELOG.md`, setup, scaffold_differential, scaffold_idempotency, ai_task_state, state_review, state_batch.
- **Checks** R23–R27. Prove install compatibility first, then the waiver, then routing. Review this task under full rules.

### s6 — WP9 · R28–R31 · full, b2

**Consumes** s1, s5

In `cmd_verify` check required tests of open steps before launching the suite. A failing precheck returns red and costs no suite run. In `run_v7` sum actual suite durations including failed runs. In `budget` preserve count mode and existing authorised override handling. Enforce both time and count ceilings before the next launch. Print the same totals in verify, handoff and reports. Warn once about an old count-only key.

- **Files** S, W, `verify.py`, `policy.py`, `handoff.py`, `report.py`, `report_cmd.py`, ai_task_state, state_batch.
- **Checks** R28–R31 with a fake clock, including reruns and interrupted verification.

### s7 — WP7 · R20–R22 · full, b2

**Consumes** s1, s6

Share one bounded literal search between `cmd_weight` and `cmd_start`. Search concrete paths and basenames only inside configured test and golden globs. Deduplicate, skip all on overflow, timeout or error. Attach pins to the relevant step in `arm_scope`, print them and journal `scope_pins`. Keep them out of scoring, including later reweighing. In `start_amend` distinguish human requests from automatic pins and ordinary changes. Require turn evidence for the human form.

- **Files** S, W, `start.py`, `cli.py`, `task.py`, `policy.py`, `skills/ai-task/sensors.py`, ai_task_state, ai_task_sensors, ai_scope_guard.
- **Checks** R20–R22. R20 widens write permission, so C6 overrides the guarded estimate.

### s8 — WP2 · R7–R10 · full, b2

**Consumes** s2, s7

Compare redacted parent and child hook IDs with the runtime ID available to state commands for Claude Code, Codex and Antigravity. Record matches and missing fields only. Never infer ownership from the last SessionStart. Populate `owner_session` at start and alongside `claim_runtime` on successful mutation. Read-only calls cannot take over. In both scope branches compare known runtime/ID pairs after forbidden checks. Foreign sessions get scratch only. Keep the existing binding for unknown IDs or `session_binding=off`. Print the worktree and resume routes in `cmd_start`. Mention park only once WP11 exists.

- **Files** S, G, `task.py`, `start.py`, `dialog.py`, `hooks/guard/scope.py`, `docs/hooks.md`, ai_task_state, ai_scope_guard, storage_db_mode.
- **Checks** R7–R10. No verified Antigravity ID means neither ownership enforcement nor session picks for that runtime.

### s9 — WP10 · R32–R35 · guarded candidate, b1

**Consumes** s4, s7

In `cmd_choice` report pending questions before any architect dispatch. Hash intent, answers and facts deterministically. Record the hash beside the topic questions only after a completed run. Reuse an unchanged design. Under Codex allow dispatch only for full or novelty 2, subject to project instructions. Add `doc check --kind spec` with the size line and exit 3 for overflow. Require a separate facts file for research and a “Not in version 1” list for new specs.

- **Files** S, W, K, `choices.py`, `questions_cmd.py`, `fs.py`, `cli.py`, `doc.py` **new**, `skills/rr-{spec,plan}/SKILL.md`, `ai/policies/model-routing.md`, choices, ai_task_state.
- **Checks** R32–R35. If the project requires an architect for a non-trivial task, surface the conflict before dispatch.

### s10 — WP11 · R36–R37 · full, b2

**Consumes** s8, s9

Characterize `cmd_close_v7 --abandon` and the hook's human-verb routing separately. In `cmd_start` calculate idle age from updated_at and offer Park and start, Resume, Keep and stop only past the threshold. Register park/unpark through `human_route` and guard verb classification. Under the task lock validate IDs, persist a complete parked copy plus tree and dirty paths, verify it, then remove the matching active slot through fs. Retry only for the same unchanged task. Restore in reverse order, reject an occupied slot and warn about tree drift. Keep the journal, reports, worktree, index and stash untouched. Exercise file and database state.

- **Files** S, W, G, `start.py`, `park.py` **new**, `cli.py`, `labels.py`, `fs.py`, `task.py`, `dialog.py`, `hooks/guard/paths_human.py`, `skills/rr-build/SKILL.md`, ai_task_state, storage_db_mode, dialog_human_verbs, ai_path_guard, K.
- **Checks** R36–R37. Simulate interruption on both sides of each transfer.

### s11 — WP6 · R17–R19 · full, b2

**Consumes** s4, s10

Measure approval → close → commit with the existing 120 s window using an isolated repository and test decisions. Check whether the second pick survives archive. Prepare the exact command before the dialog. For full mode combine `offer_approval` and the commit decision in `print_dialog` only when both remain independently valid. Consume in order after validating the tree. A decline, failed close, expired pick or changed command never executes a commit. If the window or lifecycle prevents safe use, offer a fresh post-close decision and report R18 as conditional. Never extend consent. With `never` print the suggestion only.

- **Files** S, K, `cli.py`, `close.py`, `dialog_cmd.py` (cmd_decision), `dialog.py`, `gate.py`, `gate_cmd.py`, `skills/rr-ship/SKILL.md`, dialog_batch, dialog_consent, dialog_gate, state_gate, state_dialog_route.
- **Checks** R17–R19. Exercise disjoint decisions, expiry and replay with simulated time.

### s12 — WP12 · R38–R39 · guarded candidate, b0

**Consumes** s4, s9, s11

In `archive_v7` prepare a closing handoff before cleanup and publish on successful close. Print NEXT in `cmd_close_v7`. In `on_session_start` and `handoff_block` inject it once only when idle. Use WP5's scoped preference reference and original expiry. Keep picks, commands and approval data out. Register `commit-message` to read task.md and print only the deterministic body. Keep WP6 command matching exact.

- **Files** S, H, K, `close.py`, `handoff.py`, `fs.py`, `report_cmd.py`, `cli.py`, `hooks/context-guard.py`, `skills/rr-ship/SKILL.md`, `ai/policies/model-routing.md`, context_guard, ai_task_state, choices.
- **Checks** R38–R39, plus expiry and reset across threads.

### s13 — WP4 · R13 · full, b2

**Consumes** s3, s12

Limit the exception in `interpreter_text` to the control-file branch. Validate each simple substitution using `shell_segments` and read-tool checks. Preserve independent write indicators in the outer expression and the existing secret, store and notes checks. Refuse ambiguous syntax. Update WP3's absolute wording to describe the narrower rule.

- **Files** G, `hooks/guard/paths_interp.py` (_writes_files, text_tool_segment), `docs/hooks.md`, ai_path_guard, ere_unit, doc_texts.
- **Checks** R13 including timed cases. Record the final delivery date for R40.

## Risks

- **WP8 has the widest impact.** Updating a shared default alone could silently remove review for existing projects. Keep the compatibility check ahead of the waiver. WP0, WP1 and WP5 provide the baseline, a reviewed guard change and the routing needed first. Never apply the new waiver to b2 work.
- WP1 and WP4 can grant unintended writes. Run differential fixtures per package. A declared link outside its root, a tracked ignored file or a mixed command must never inherit an exception.
- WP5, WP2 and WP12 can confuse two sessions. Exercise concurrent worktrees, missing IDs and a fresh thread in another project. Never share approval or use a global last-session pointer.
- WP11 can lose work or expose dirty changes to the next task. Validate recovery with both storage backends and print parked dirty paths before a new baseline. WP6 must fail closed across archival and expiry.
- Changes to generated policies can drift on reinstall. Compare a clean install, edited overlay, legacy split and repeated update. Inspect new CLI names against state layering and packaging.

## Proof (tests)

Test names below are acceptance targets. Use existing equivalent cases where they pin the same decision. Run each row's test files through `python3 -I tests/run_suite.py {files}` with the expanded paths.

| Requirement | Test and observable result |
|---|---|
| R1 | WP0 matrix in ai_scope_guard, ai_path_guard, ai_task_state and choices pins outside-root Write, long command, interpreter control read with substitution, close_owed by mode, count limit and resolve order. |
| R2 | test_scratch_tmp_passes and test_scratch_symlink_into_repo_refused across all four edit tools. |
| R3 | test_scratch_project_dir_needs_ignore and test_scratch_live_list_refused include tracked and escaped targets. |
| R4 | test_scratch_forbidden_wins and test_bound_step_scratch cover mixed targets and sensitive paths. |
| R5 | test_scratch_git_timeout_fails_closed covers missing git, errors and timeout. |
| R6 | test_long_command_exit_end_to_end follows refusal, Write and harmless execution through both guards. |
| R7 | test_mutating_verb_takes_over_and_journals checks one transfer and no claim by status. |
| R8 | test_other_session_repo_write_refused, test_other_session_scratch_passes and test_unknown_session_is_todays_check cover opt-out too. |
| R9 | test_subagent_of_owner covers matching and absent IDs. |
| R10 | test_start_in_flight_routes checks one slot and a separate checkout. |
| R11 | test_interp_read_route checks Read and parseable status JSON without mutation. |
| R12 | test_scope_amend_text checks quoted paths and exact amendment arguments. |
| R13 | test_interp_read_with_ls_substitution_passes covers both syntaxes. Unknown, nested, redirected, shell-piped and mixed writers fail. Add a timed near-limit case. |
| R14 | test_session_pick_asked_once checks four keyed answers, first options, reset and fallback. |
| R15 | test_resolve_order_with_session checks stage → task → upgrade → plan-free → session → project → ask and session source. |
| R16 | test_ask_scope_task_is_unchanged compares original output bytes. |
| R17 | test_commit_never_opens_no_decision and test_commit_offer_after_close count prompts. |
| R18 | test_approval_and_commit_one_call_two_picks verifies order, independent refusal and expiry at the window boundary. Record measurement and fallback result. |
| R19 | test_commit_offer_gives_no_consent rejects absent, reused or altered picks. |
| R20 | test_start_pins_tests_and_goldens compares weight preview, armed step and journal. |
| R21 | test_pins_over_cap_adds_none and test_pins_not_weighed cover 40/41, timeout and reweigh. |
| R22 | test_amend_human_kind checks turn attribution and all three kinds. |
| R23 | test_light_route_weight_first checks three calls, no planning document or optional prompts. |
| R24 | test_guarded_20_files_green_closes and test_waiver_needs_facts_green check stale suite/e2e, new vs existing install and waiver event. |
| R25 | test_guarded_21_files_owes_review and test_review_one_keeps_today include full and full_irreversible. |
| R26 | test_waiver_off_when_tests_weakened also exercises batch and each axis at 2 independently. |
| R27 | test_review_tiers_explicit checks BALANCED guarded and STRONG full. |
| R28 | test_time_budget_refuses_at_limit and test_cheap_runs_not_refused check cumulative time at 599/600 s. |
| R29 | test_ceiling_breaks_loop prevents run 21 even with spare time. |
| R30 | test_step_red_skips_suite_uncharged checks process count and both counters. |
| R31 | test_budget_count_is_today checks old count mode and the legacy-key notice. |
| R32 | test_architect_hold_on_pending reports the pending keys. |
| R33 | test_architect_skip_unchanged_input changes each hash input separately and retries an interrupted design. |
| R34 | test_architect_codex_guarded_no checks full and novelty 2 exceptions. |
| R35 | test_doc_check_cap checks 250/251 lines, exit 3, facts and exclusions. |
| R36 | test_stale_choices checks exactly four hours, just over and all three responses. |
| R37 | test_park_halfway_resumes, test_park_twice_noop and test_park_leaves_tree include occupied restore, drift and denied agent calls. |
| R38 | test_close_writes_closing_handoff checks ≤30 lines, one idle injection, active-task precedence and preference expiry. |
| R39 | test_commit_message_deterministic compares bytes across repeated reads of the same task.md. |
| R40 | At final delivery +30 days repeat the facts-file method by runtime. Compare question share and waiting hours, Commit prompts, scratch denials (target zero), repeat refusals, amendment share by kind, small-task median, reviewer runs/tokens, waivers and linked defects, budget hits, design reruns, closure ratio and top-ten thread input. Record denominators and missing data in a separate audit report. |

## Global constraints

Copy this block verbatim into each brief.

> C1–C3. Preserve unrelated production behaviour. Characterize first, pin every blocker with a failing regression and time new command patterns at the measured size. Keep refactoring separate.
>
> C4. Expand the row's exact files, generated outputs and tests before start. Stop with SCOPE_CHANGE_REQUIRED for anything else. Keep state imports downward and leave vendor/ and node_modules/ untouched.
>
> C5. No merge or deploy. Approval, commit and push require separate recorded human picks, verbatim and once. A preference grants no authority.
>
> C6. Run state.py weight for this row. Declare behaviour=2 with the actual permission, approval or installation effect where applicable. Start b2 work with --mode full --by <name> and retain STRONG review and the human gate. No waiver for these rows.
>
> Run row checks, then state.py verify --scope all once to completion per .ai/policies/verification.md. This includes e2e after a green suite when required by the mode. Do not run e2e twice. Fix failures as one batch. Have log-reader summarize failures. Report results and remaining risks.

## Review focus

- A temporary checkout hides a repository write → test_scratch_symlink_into_repo_refused.
- An old overlay lacks a review key after two upgrades → test_review_one_keeps_today.
- A session is resumed after four hours or in another project → test_session_pick_asked_once and test_close_writes_closing_handoff.
- A crash occurs after the parked copy is durable → test_park_halfway_resumes.
- Approval succeeds and commit expires during close → test_approval_and_commit_one_call_two_picks.
- An allowed substitution sits beside a write → R13 mixed-writer and timing cases.

## Rollback

Revert affected row commits in reverse dependency order, including their mirrors, fixtures and history. Retain WP0 and compatibility tests for supported modes. Before rolling back WP11, restore parked tasks one at a time through the human route and verify each active slot. Preserve reports and journals. Finish or invalidate pending dialogs before reverting WP6. Reset session preferences before removing WP5. For immediate policy rollback use `review=one`, `tests.budget=count`, `ask_scope=task`, `session_binding=off`, `scratch.temp=false` and an empty project scratch list. Re-run the affected checks and both suites on the restored tree.

## Fixed-text references by row

The following paths are relative to `tests/`. They belong to the named row's impact check. A substring match in a legacy fixture is evidence to inspect, never a reason to rewrite history.

**WP1** · `-character shell command`, `write it to a file`, `LONG_CMD`

`fixtures/guard-characterization/golden.txt`, `test_ai_path_guard.py`, `test_doc_texts.py`

**WP3** · `writes the task's own control files`, `is outside the approved scope`, `Stop implementing, report SCOPE_CHANGE_REQUIRED`, `Allowed for this step:`, `status --json`

`fixtures/guard-characterization/golden.txt`, `fixtures/guard-port/ai-path-guard.sh`, `fixtures/guard-port/ai-scope-guard.sh`, `fixtures/state/goldens/light.txt`

**WP5** · `choice ask`, `CHOICE_ASK`, `CHOICE_UNRECORDED`, `workers.json`

`fixtures/state/goldens/help.txt`, `test_choices.py`, `test_setup.py`, `test_skills_surface.py`, `test_state_batch.py`, `test_step_amend.py`, `test_storage_db_mode.py`, `test_workers_cap.py`

**WP8** · `one review verdict`, `review required`, `one review per task`, `review_next_action`, `close_owed`

`fixtures/memory/goldens/journal-summary.txt`, `fixtures/memory/legacy-reports/T-2026-09-23-001/state.json`, `fixtures/memory/legacy-reports/T-2026-10-15-001/events.jsonl`, `fixtures/memory/legacy-reports/T-2026-10-15-001/state.json`, `fixtures/memory/legacy-reports/T-2026-10-25-004/events.jsonl`, `fixtures/memory/legacy-reports/T-2026-10-25-004/state.json`, `fixtures/state/goldens/guarded.txt`, `fixtures/state/partition.json`, `test_skills_surface.py`, `test_state_batch.py`, `test_state_gate.py`, `test_state_review.py`

**WP9** · `SUITE_BUDGET`, `max_suite_runs`, `suite runs`, `verify --scope all`

`fixtures/guard-characterization/golden.txt`, `fixtures/guard-characterization/moved-3.4.json`, `fixtures/memory/goldens/files-mode.txt`, `fixtures/memory/goldens/status-py.txt`, `fixtures/memory/legacy-reports/T-2026-10-26-002/task.md`, `fixtures/memory/legacy-reports/T-2026-10-27-007/events.jsonl`, `fixtures/memory/legacy-reports/T-2026-10-27-007/task.md`, `fixtures/memory/legacy-reports/T-2026-10-28-009/task.md`, `fixtures/regenerate/fresh/.ai/policies/weight.project.json`, `fixtures/regenerate/v3.1.0-edited/.ai/AGENTS.md`, `fixtures/regenerate/v3.1.0-edited/.ai/policies/testing.md`, `fixtures/regenerate/v3.1.0-edited/.ai/policies/weight.json`, `fixtures/regenerate/v3.1.0/.ai/AGENTS.md`, `fixtures/regenerate/v3.1.0/.ai/policies/testing.md`, `fixtures/regenerate/v3.1.0/.ai/policies/weight.json`, `fixtures/regenerate/v3.1.0/.ai/policies/weight.md`, `fixtures/state/goldens/dialog.txt`, `fixtures/state/goldens/full.txt`, `fixtures/state/goldens/guarded.txt`, `fixtures/state/goldens/light.txt`, `fixtures/update/goldens/apply.txt`, `fixtures/update/goldens/plan.txt`, `install_harness.py`, `test_ai_path_guard.py`, `test_ai_status_root.py`, `test_dialog_consent.py`, `test_dialog_contract.py`, `test_dialog_first_state.py`, `test_dialog_gate.py`, `test_guard_characterization.py`, `test_project_update.py`, `test_regenerate.py`, `test_review_unlimited.py`, `test_skills_surface.py`, `test_state_batch.py`, `test_state_characterization.py`, `test_state_dialog_route.py`, `test_state_gate.py`, `test_state_layout.py`, `test_state_review.py`, `test_update_characterization.py`, `test_update_layout.py`, `test_weight.py`

**WP7** · `--amend needs`, `scope unchanged:`, `start --amend`, `weight --files`

`fixtures/regenerate/v3.1.0-edited/.ai/AGENTS.md`, `fixtures/regenerate/v3.1.0-edited/.ai/policies/testing.md`, `fixtures/regenerate/v3.1.0/.ai/AGENTS.md`, `fixtures/regenerate/v3.1.0/.ai/policies/testing.md`, `fixtures/state/goldens/guarded.txt`, `fixtures/state/goldens/light.txt`, `test_ai_path_guard.py`, `test_ai_task_state.py`, `test_doc_texts.py`, `test_memory_risks.py`, `test_skills_surface.py`, `test_step_amend.py`

**WP2** · `is in flight: finish it`, `owner_runtime`, `close --abandon`

`fixtures/memory/legacy-reports/T-2026-09-21-001/state.json`, `fixtures/memory/legacy-reports/T-2026-09-23-001/state.json`, `fixtures/memory/legacy-reports/T-2026-10-15-001/state.json`, `fixtures/memory/legacy-reports/T-2026-10-25-004/state.json`, `fixtures/regenerate/v3.1.0/.ai/state/README.md`, `fixtures/state/goldens/dialog.txt`, `fixtures/state/goldens/full.txt`, `fixtures/state/goldens/guarded.txt`, `fixtures/state/goldens/light.txt`, `test_ai_task_state.py`, `test_end_to_end.py`, `test_state_gate.py`

**WP10** · `choice ask --kind architect`, `ARCHITECT_MODEL`, `doc check`

`test_choices.py`, `test_profiles.py`, `test_skills_surface.py`

**WP11** · `is in flight: finish it`, `close --abandon`, `updated_at`

`fixtures/memory/legacy-reports/T-2026-09-21-001/state.json`, `fixtures/memory/legacy-reports/T-2026-09-23-001/state.json`, `fixtures/memory/legacy-reports/T-2026-10-15-001/state.json`, `fixtures/memory/legacy-reports/T-2026-10-25-004/state.json`, `fixtures/regenerate/v3.1.0/.ai/state/README.md`, `fixtures/state/goldens/dialog.txt`, `fixtures/state/goldens/full.txt`, `fixtures/state/goldens/guarded.txt`, `fixtures/state/goldens/light.txt`, `test_ai_task_state.py`, `test_end_to_end.py`, `test_note_store.py`

**WP6** · `approve --by`, `git commit -m`, `Commit`, `dialog open`

`fixtures/codex-hooks/40-bash-state-approve.json`, `fixtures/dialog/ledger/chain-unused.jsonl`, `fixtures/dialog/ledger/chain.jsonl`, `fixtures/dialog/ledger/reoffer-expired.jsonl`, `fixtures/dialog/ledger/reoffer-session.jsonl`, `fixtures/dialog/ledger/reoffer-voided.jsonl`, `fixtures/dialog/ledger/settled.jsonl`, `fixtures/dialog/ledger/single.jsonl`, `fixtures/dialog/ledger/torn.jsonl`, `fixtures/dialog/ledger/used.jsonl`, `fixtures/dialog/ledger/voided.jsonl`, `fixtures/dialog/payload-golden/approval.json`, `fixtures/dialog/payload-golden/commit-push.json`, `fixtures/dialog/payload-golden/commit.json`, `fixtures/dialog/payload-golden/two-open.json`, `fixtures/git-guard/07-plain-commit.json`, `fixtures/git-guard/10-heredoc-mention.json`, `fixtures/git-guard/19-heredoc-body.json`, `fixtures/guard-characterization/golden.txt`, `fixtures/guard-port/ai-path-guard.sh`, `fixtures/guard-port/lib/ai-hook-common.sh`, `fixtures/install/non-tty.golden`, `fixtures/memory/legacy-reports/T-2026-10-28-009/task.md`, `fixtures/path-guard/29-bash-state-approve.json`, `fixtures/path-guard/30-bash-state-approve-var.json`, `fixtures/path-guard/37-bash-state-approve-abbrev.json`, `fixtures/path-guard/38-bash-state-approve-own-var.json`, `fixtures/path-guard/77-bash-commit-message-allowed.json`, `fixtures/regenerate/v3.1.0/.ai/policies/safety.md`, `fixtures/regenerate/v3.1.0/.ai/state/README.md`, `fixtures/state/goldens/dialog.txt`, `fixtures/state/goldens/full.txt`, `fixtures/state/goldens/light.txt`, `test_ai_git_guard.py`, `test_ai_path_guard.py`, `test_ai_status_root.py`, `test_antigravity_hooks.py`, `test_dialog_consent.py`, `test_dialog_contract.py`, `test_dialog_first_hooks.py`, `test_dialog_first_state.py`, `test_dialog_gate.py`, `test_dialog_human_verbs.py`, `test_guard_characterization.py`, `test_guard_differential.py`, `test_memory_migration.py`, `test_rr_store.py`, `test_setup.py`, `test_state_characterization.py`, `test_state_dialog_route.py`, `test_state_gate.py`, `test_unattended_parity.py`

**WP12** · `handoff --print`, `NEXT:`, `commit-message`, `a new thread`

`fixtures/guard-characterization/golden.txt`, `fixtures/guard-port/lib/ai-hook-common.sh`, `fixtures/regenerate/v3.1.0-edited/.ai/AGENTS.md`, `fixtures/regenerate/v3.1.0/.ai/AGENTS.md`, `fixtures/state/goldens/full.txt`, `fixtures/state/goldens/guarded.txt`, `fixtures/state/goldens/light.txt`, `test_skills_surface.py`

**WP4** · `writes the task's own control files`, `WRITE_WORD_RE`

`fixtures/guard-characterization/golden.txt`, `fixtures/guard-port/ai-path-guard.sh`
