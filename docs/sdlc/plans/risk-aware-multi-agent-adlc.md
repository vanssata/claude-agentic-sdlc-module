# Adaptive orchestration, model selection and updates

Revised 2026-12-21 · Released baseline and completed follow-ups · [Intent](../intent/risk-aware-multi-agent-adlc.md) · [Specification](../specs/risk-aware-multi-agent-adlc.md) · [Decisions Q1–Q7](../intent/risk-aware-multi-agent-adlc.questions.md)

## Current scope

The original s1–s9 programme shipped in v4.9.0 (`ee6172a`, task
`T-2026-12-15-1559-adaptive-orchestration`, G1). The catalog and profiles
landed together in that commit despite the proposed split. The original
sequence remains below for traceability. Its approval applies to that released
tree alone. The following separate changes are complete on main.

| Follow-up | Commit | Outcome |
|---|---|---|
| f1 · R4, R5, R7 | `d830c8a` | Adaptive dispatch excludes reserved work and counts active steps once. |
| R3 | `a16dc20` | Adaptive dispatch uses its BALANCED tier for selected workers. Without dispatch, each step uses its `effective_tier`. |
| R10 | `6cfc10b` | Claude dry-run preview shows the merged model list, including local entries. |
| R11 | `f320cdd` | Uninstall recognises untouched v4.8.0 agents and preserves agents of uncertain ownership. |

### f1 — Historical implementation record · R4, R5, R7

The change consumed no prior follow-up. It used the released selector and
sliding-window `step-start` (`cc90561`).

The commit changed `skills/ai-task/rr_state/steps.py` and
`tests/test_state_batch.py`. The planned partition regeneration produced no
committed delta. The following retains the original work and proof plan.

**Original order of work and proof**

1. Pin the observed failure in `TestBatch` first (C1–C2). Enable adaptive
   dispatch on a full batch with independent s1 and s2. Run `step-start s1`
   before any edit. With three free slots and empty `RR_ACTIVE_WORKER_STEPS`,
   `steps --json` previously printed `ready=["s2"]`, `in_progress=["s1"]`
   and `dispatch.steps=["s1","s2"]`. Expect only s2 and limit 1. Repeat
   with the variable absent, then with s1 reported by both sources.
2. In `steps.adaptive_dispatch`, use `task.dispatchable_steps` for numbered
   candidates and union `task.dispatched_steps` IDs with runtime active IDs.
   Exclude occupied work before session and worker selection. Count each ID
   once against mode and configured caps, then bound by the already-free
   runtime count. Include occupied scopes in `task.independent_steps`.
   Preserve `cmd_steps` JSON fields, question and replan precedence, single
   scope, dirty-file checks, tier policy and the disabled path (C3–C4).
3. Extend `TestBatch` and retain `TestStepStart` controls. Check a cap of two
   with one ID in both sources leaves one slot, overlapping scopes stay
   blocked, and an auto-opened step without `started_at` remains eligible.
   Check session selection, zero capacity, explicit reset, completion and
   repeated read-only queries after resume. Run
   `python3 -I tests/run_suite.py tests/test_state_batch.py`, then the
   full and end-to-end gates in **Proof**. Keep the global constraints below.

**Risks and review focus.** The highest risk is stranded work after a lost
worker. Reset renews the reservation. At cap one, simulate a lost worker,
confirm it has stopped and reconcile unfinished edits. Recheck permissions,
pending questions, dependencies, scope, budget and a free runtime slot.
The coordinator explicitly runs `step-start <id> --reset` and reassigns that
same ID in its reserved slot without waiting for a fresh recommendation.
Check that reset retains the first tree, a second launch stays excluded
and `step-done` releases the slot for the next eligible step. Confirm
that every numbered worker recommendation belongs to the ready list.

**Rollback.** Stop new launches, reconcile live workers with the handoff,
and revert f1 alone through the human-controlled workflow (C5). No installer,
profile, persistent schema or project setting changes are required.

## Original programme · historical record

Two changes can ship independently. The installer updates the selected home.
Adaptive scheduling is a project option, off by default. The Antigravity example
informs the division of work. Its native model selection stays unchanged.

**Decisions since the specification.** Q6 A confirms `gpt-6.3-astra` for a
separate [PLW-R14](../specs/parallel-light-workers.md#requirements) catalog
change before activation. Q7 A settles concerns 2–5. Pause ambiguous unattended
upgrades, preserve conflicting settings, limit automatic failover to eligible
children and test profile migration independently of scheduling. These answers
replace the earlier plan's assumed Pro 200 fallback and resolve both open
questions in the specification. They do not authorize an install or a release.

**Implementation weight.** `state.py weight` on the 75 proposed edit paths
returned **W = 6, guarded**. Scope 2 (shared entry points), behaviour 2 (changes
selection and migration), reversibility 0 (repository paths), domain 0 (no
customer data or authentication changes), novelty 1 (extends existing mechanisms)
and coverage 1 (9 of 16 code files mapped). The repository score cannot restore
an installed home. Use the recovery procedure below. C6 and the repository's
installer rule require **full** for the combined feature. Reweigh the actual
scope at registration, record the raise with `--mode full --by <name>` if needed,
retain any stronger result, and require accepted written scope, independent
STRONG review and the human gate. The documentation task remains W = 1, light.

## Files that change

Each numbered row below owns its **Files** and **Test edits**. Paths in both
lists are repository-relative. Only `bin/model-defaults.json` and
`bin/model-update.js` are new. No files are deleted. **Checks** adds suites to
the test edits. **References** records other literal matches from
`grep -rlF -- '<phrase>' tests/ tests/fixtures/`, including incidental matches
such as `dispatch`. Those are read-only controls. Keep the existing command
spelling and unrelated captures. Check new wording again before changing it.

| Test group | Expand to these paths in the row's tests |
|---|---|
| I | `tests/test_install_dry_run.py`, `tests/test_profiles.py`, `tests/test_codex_install.py`, `tests/test_dual_runtime_install.py`, `tests/test_shared_tree.py`, `tests/test_install_routes.py` |
| P | `tests/test_codex_agent_render.py`, `tests/test_shared_prompts_model_free.py`, `tests/test_instruction_budget.py`, `tests/test_skills_surface.py` |
| S | `tests/test_ai_task_state.py`, `tests/test_ai_status_root.py`, `tests/test_weight.py`, `tests/test_state_layout.py`, `tests/test_state_partition_write.py`, `tests/test_state_characterization.py` |
| U | `tests/test_project_update.py`, `tests/test_regenerate.py`, `tests/test_no_fallbacks.py`, `tests/test_scaffold_idempotency.py`, `tests/test_scaffold_differential.py`, `tests/test_setup.py`, `tests/test_update_characterization.py`, `tests/test_update_layout.py` |

Run the union of each row's test edits and checks once through
`state.py verify --scope step --files "<csv>"`. Deduplicate after expanding
the groups. Use installed commands until the new interface is available.
Use temporary homes and projects only. Every row must leave its checks green.
Review goldens for an intentional change before updating them. In s7 and s8
run `python3 tools/state-partition.py --write` for changed names and
`python3 tools/build-template-history.py` for `ai/workers.md` in that same row.
Inspect the partition, history index and all four update captures. Shared
files carry hashes only. Preserve unchanged captures byte for byte.

## Order of work

The earlier installer step is split into s1–s6. The extra row beyond the
usual eight isolates characterization from behaviour changes (C1–C3).
Keep s1 as a separately reviewable data change. Each row is one proposed
commit. For individual tasks carry `--from-topic risk-aware-multi-agent-adlc`
and remeasure each row. For an approved batch use each **Consumes** list as
`after`, register the union of edits and add
`docs/sdlc/specs/risk-aware-multi-agent-adlc.lessons.md` to the task scope.
The build coordinator owns that file. `task.order_shared_files` serializes
rows sharing either files or tests. With these checks the batch runs in
order even though s7 has no functional dependency on the premium profiles.

### s1 — Record the confirmed catalog ID · R8

**Consumes** none

Add only `gpt-6.3-astra` and update provenance in the catalog. Record
`ikakarov`, 2026-12-15, CLI 0.177.4, `codex debug models` and
`codex debug models --bundled`. Both listed the ID with visibility `list`
and supported `high` and `xhigh`. Keep Astra 6.2 and every existing ID.
Inspect the data diff for provenance because `test_profiles.py` checks
membership only. Resolve all profiles and compare with the prior renders.
No default, installer output or agent should change in this row.

- **Files** `profiles/codex-models.json`
- **Checks** I
- **References** `tests/fixtures/install/non-tty.golden`

### s2 — Capture the current release · R4, R7, R9–R11

**Consumes** none

Before changing production behaviour, use the existing install harness on
4.8.0 with isolated homes. Capture explicit and inferred plans, a recorded
legacy `pro`, generic Pro, drift, Team seats, Fable omitted versus explicit,
context modes, old array replacement, edited settings and both runtime orders.
Record the existing fallback in a characterization case. Keep the old input
as an upgrade fixture when s3 changes the expected decision.

Store only the known generated model fields, efforts, agent defaults and
owned block fingerprints by runtime, plan, Fable and context in the new
versioned baseline under `bin/`. Verify it against clean renders before use.
No installer reads it yet. Exclude user documents, credentials and machine
paths. Pin today's workers-off, ordinary and batch outputs, old records and
single-scope behaviour in tests. No production decision changes here.

- **Files** `bin/model-defaults.json`
- **Test edits** `tests/test_plan_characterization.py`, `tests/test_install_dry_run.py`, `tests/test_codex_install.py`, `tests/test_dual_runtime_install.py`, `tests/test_state_characterization.py`
- **Checks** `tests/test_install_non_tty.py`, `tests/test_profiles.py`, `tests/test_runtime_gate_characterization.py`, `tests/test_install_uninstall_plan.py`, `tests/test_state_batch.py`, `tests/test_workers_cap.py`

### s3 — Choose a plan before rendering · R8–R10

**Consumes** s2

In `bin/riskrails.js` follow `runWizard`, `prevPlan`, `detectPlan`,
`codexProposal`, `pickCodexPlan` and `codexRender`. Prefer an explicit valid
choice, then a compatible specific record, then unambiguous supported
detection. Preserve an existing Pro tier on a generic Pro login. Replace the
`using the pro-200 profile` warning and legacy split branch with a concrete
plan prompt. Without a choice, including `--yes`, exit before writes and name
`--codex-plan`. Preserve old tables and drift until resolved. A known mismatch
keeps the existing drift choices. Test the installer against `profile_detect`
and `cmd_profile_set`. Equivalent renders and accepted drift keep their
existing semantics.

In `pickClaudePlan` and `claudeRender` distinguish omission from explicit
`--fable auto` at argument parsing. Preserve recorded false, recompute on
explicit auto, validate yes and remove all managed Fable routes on no.
Retain Team Standard for unknown seats, Ultra aliases and the chosen context.
In `bin/wizard.js` keep `steps`, `flags` and `reviewLines` consistent with the
source of each selection, including a replayed command. Apply the
[version checks](../specs/risk-aware-multi-agent-adlc.md#evidence-for-the-targets--2026-12-15)
only to affected targets. Require Codex CLI 0.177.1 for Astra 6.3 with
ChatGPT sign-in and Claude Code 2.1.321 for Fable 5.2 when versions are known.
Report unavailable version or entitlement checks as unverified. Exercise
these branches with stubbed version output and prospective profiles before
s5 and s6 activate them.

- **Files** `bin/riskrails.js`, `bin/wizard.js`, `tests/fixtures/install/non-tty.golden`
- **Test edits** `tests/test_plan_characterization.py`, `tests/test_profile_detect.py`, `tests/test_install_menu.py`, `tests/test_install_wizard.py`, `tests/test_install_wizard_pty.py`, `tests/test_install_non_tty.py`, `tests/test_install_dry_run.py`, `tests/test_dual_runtime_install.py`
- **Checks** I
- **References** `tests/fixtures/profile/codex-cases.json`, `tests/test_context_guard.py`, `tests/test_runtime_gate_fable.py`

### s4 — Protect existing settings and recover interrupted writes · R9–R11 · Highest risk

**Consumes** s3

Use a single proposed change set per home. Add `planModelUpdate` in
`bin/model-update.js` and call it from the installer after resolving profiles.
Before the first mutation, validate **all** selected homes, including the second
home under `--target both`. Use `checkHomeJSON` and the TOML helper's `main`,
`set_in_span` and `flatten`. Propagate parse and merge errors to `claudeDryRun`
and `codexDryRun`. Under their plan and settings headings show runtime, plan
source, changed paths, old → proposed managed values, role efforts, both
architect choices and conflict keys. A preview must leave every target digest
and backup directory unchanged.

Compare the known old render, the current value and the proposal. Accept a
fresh install, known generated values and already-applied values. Use the
recorded runtime and selections with a matching release baseline. Without
proof of ownership keep conflicting keys, intentional removals and custom
`xhigh` intact, report them and stop before writing. Merge owned scalar keys,
per-model subkeys and allowed-list members individually. Preserve custom
members and policy restrictions. Treat the ordered fallback chain as one
unit. Check agent files and managed blocks for local edits as well.

In `claudeApply` and `codexApply` recheck preflight inputs before replacement.
Use `backupFile`, `installFile` and `managedBlock` with collision-free backups
and safe per-file replacement. Before changing a managed path, record its
relative name, prior existence and intended digest in a per-home manifest
under the backup stamp. Mark completed writes and preserve earlier manifests
on retry. Skip unchanged files. Stop on backup or manifest failure. Preserve unrelated
agents, hooks, status lines, settings, unmanaged text and credentials.
Read back managed results and publish `writeProfile` last per home. Only then
allow `claudeSummary` or `codexSummary` to print success. On failure return
nonzero with completed targets, failed path, last completed write and backup
location. A retry accepts mixtures of known old and new values. Check removal
through `recordedSnippet`, `runUninstall` and `bin/uninstall.js`
(`planSettings` and `dropSnippet`) against the same ownership rules.
Inject failures before and after the settings change, at metadata publication
and on the second home. Compare retry, reinstall and uninstall.

- **Files** `bin/riskrails.js`, `bin/model-update.js`, `bin/uninstall.js`, `scripts/merge-codex-config.py`, `tests/fixtures/install/non-tty.golden`
- **Test edits** `tests/test_install_dry_run.py`, `tests/test_install_backups.py`, `tests/test_codex_install.py`, `tests/test_dual_runtime_install.py`, `tests/test_install_uninstall.py`, `tests/test_install_uninstall_plan.py`, `tests/test_install_non_tty.py`
- **Checks** I, `tests/test_install_wizard_pty.py`
- **References** `tests/fixtures/memory/legacy-reports/T-2026-10-27-007/task.md`, `tests/fixtures/update/goldens/apply.txt`, `tests/fixtures/update/goldens/plan.txt`, `tests/test_ai_task_state.py`, `tests/test_codex_agent_render.py`, `tests/test_companions.py`, `tests/test_context_guard.py`, `tests/test_install_menu.py`, `tests/test_install_wizard.py`, `tests/test_runtime_gate.py`, `tests/test_runtime_gate_characterization.py`, `tests/test_runtime_gate_codex.py`

### s5 — Activate the three Codex Pro profiles · R1, R3, R7, R8, R12

**Consumes** s1, s4

Change the session, tiers and labels together on Pro 100, 200 and 500.
Keep each plan's concurrency and budgets. In `resolve` and `codex_tiers`,
`render-codex-agents.py`'s `render` and `codexRender` use the resolved profile
for config, agents, routing and metadata. Compare the dry run and
`codexSummary` to actual TOML and `riskrails/profile.json`.

| Responsibility | Codex ID | Effort |
|---|---|---|
| Session, planning and chosen strongest architect | `gpt-6.3-astra` | high |
| Explicit STRONG architect, triggered diagnosis or independent STRONG review | `gpt-6.2-sol` | high |
| Default worker and tests, dependency trace | `gpt-6.1-terra` | medium for edits, low for tracing |
| FAST lookup, log and test readers | `gpt-6-luna` | low |
| Separately authorized critical EXPERT check | `gpt-6.3-astra` | xhigh only when permitted |

In `rr-spec` section 4 and the architect instructions in `rr-plan`, exercise both
actual launch shapes. Use an unnamed launch with the architect brief and
resolved strongest model at high, since named `architect` pins STRONG.
Keep the named route for an explicit STRONG choice. Check `choices.architect_models`,
`tier_names` and `rr-status/status.py`'s `routing_table` against both launches.
Verify `runtime_conf.configure` reads installed tiers and preserves its
legacy fallback. Simulate `runtime_codex.classify`, `codex_pre_tool_use`
and `runtime_budget.launch_tier` with a missing or rate-limited EXPERT child.
Confirm the effective Sol route, expiry and debits. Preserve Free, Go, Plus,
Business and BalancedMax renders and the existing named guarded reviewer.

- **Files** `profiles/codex-pro-100.json`, `profiles/codex-pro-200.json`, `profiles/codex-pro-500.json`, `bin/riskrails.js`, `scripts/resolve-profile.py`, `scripts/render-codex-agents.py`, `instructions/routing.md`, `skills/rr-spec/SKILL.md`, `skills/rr-plan/SKILL.md`, `tests/fixtures/install/non-tty.golden`
- **Test edits** `tests/test_profiles.py`, `tests/test_codex_agent_render.py`, `tests/test_choices.py`, `tests/test_ai_status_root.py`, `tests/test_codex_install.py`, `tests/test_runtime_gate_codex.py`, `tests/test_install_dry_run.py`, `tests/test_plan_characterization.py`, `tests/test_install_non_tty.py`
- **Checks** I, P, `tests/test_profile_detect.py`, `tests/test_runtime_gate_layout.py`, `tests/test_runtime_gate.py`, `tests/test_runtime_gate_characterization.py`
- **References** `tests/fixtures/runtime-gate/golden.txt`, `tests/test_dialog_gate.py`, `tests/test_state_batch.py`, `tests/test_step_amend.py`

### s6 — Activate eligible Claude profiles · R2, R3, R7–R9, R12

**Consumes** s5

Resolve Max once, inherit it through `profiles/ultra.json` and map Team
Premium to `team-max`. Isolate BalancedMax from the changed parent, including
nested settings. Keep Pro and `team-pro` unchanged. Derive routing, session,
`availableModels`, `modelSettings`, agent frontmatter and preview from
`resolve` after the Fable decision. Remove duplicate post-resolution choices
from `claudeRender`. Use these values only on eligible profiles.

| Managed role or setting | Fable on | Fable off |
|---|---|---|
| Session at high | `fable[1m]` | `claude-opus-5-5[1m]` |
| Strongest architect at high | `fable[1m]` | Opus, same as STRONG |
| Explicit STRONG at high | `opus` | `opus` |
| BALANCED edits at medium and tracing at low | `sonnet` | `sonnet` |
| FAST at low | `haiku` | `haiku` |
| Critical EXPERT within the existing allowance | `fable` at xhigh | `opus` at high |
| Service fallback chain | `["opus"]` | `["sonnet"]` |

Use `claude-fable-5-2` and `claude-opus-5-5` at high,
`claude-sonnet-5-5` at medium and `claude-haiku-5-5` at low for per-model
defaults. Remove only superseded generated entries, including Fable 5.1,
Sonnet 5 and Haiku 4.5. Disabled means no managed Fable keys, including
`architect_model_with_fable`. Test explicit architect model and effort,
the single-choice case when both routes resolve to Opus and the displayed
choice versus the launch. Update `prettyModel`, the wizard's `steps`,
`claudeSummary`, launcher guidance and tier placeholders. Print unresolved
aliases literally and explain shared allowance use.

Exercise `runtime_claude.claude_pre_tool_use`, `claude_post_tool_use`,
`claude_stop_failure` and `statusline`. Distinguish outage, quota, missing
readings and wrong answers. Test an eligible child going to Opus, preserve
expiry, prompts, journal and budget. Never infer Fable capacity from overall
weekly usage. Neither runtime can promise a parent switch after a rate limit.

- **Files** `profiles/max.json`, `profiles/balanced-max.json`, `bin/riskrails.js`, `bin/wizard.js`, `bin/claude-1m`, `scripts/resolve-profile.py`, `instructions/routing.md`, `agents/architect.md.tmpl`, `skills/rr-spec/SKILL.md`, `skills/rr-plan/SKILL.md`, `tests/fixtures/install/non-tty.golden`
- **Test edits** `tests/test_profiles.py`, `tests/test_choices.py`, `tests/test_ai_status_root.py`, `tests/test_install_dry_run.py`, `tests/test_install_non_tty.py`, `tests/test_install_routes.py`, `tests/test_install_wizard.py`, `tests/test_plan_characterization.py`, `tests/test_dual_runtime_install.py`, `tests/test_runtime_gate_fable.py`, `tests/test_runtime_gate.py`
- **Checks** I, P, `tests/test_profile_detect.py`, `tests/test_runtime_gate_codex.py`, `tests/test_runtime_gate_layout.py`, `tests/test_install_uninstall.py`, `tests/test_install_menu.py`, `tests/test_install_wizard_pty.py`, `tests/test_runtime_gate_characterization.py`
- **References** `tests/fixtures/state/goldens/help.txt`, `tests/test_codex_usage_report.py`, `tests/test_usage_report.py`

### s7 — Select an independent wave from stored risk · R3–R5, R7

**Consumes** s2

Use `workers_values` and `cmd_workers` in `setup.py` for
`workers --set adaptive=on` and `adaptive=off` in the project's
`.ai/policies/workers.json`. Reject invalid writes, retain unrelated keys
and refuse updates during a task. Missing, invalid or off reads in
`policy.read_workers` keep legacy output, state and scheduling. Do not write
a default into existing projects.

In `steps.cmd_steps` combine the effective W and mode saved at start or by
`policy.rescore_v7`, `choices.resolve`, `policy.workers_cap` and
`task.ready_steps`. Read again on resume. Add only the enabled
[dispatch object](../specs/risk-aware-multi-agent-adlc.md#adaptive-dispatch)
to `steps --json`. Preserve `ready`, `cap`, `batch_policy` and `--ready`.
Return `action`, `mode`, `W`, ordered `steps`, `tier`, `limit` and `reason`.
A pending choice pauses. Honour `/rr-build`'s effective worker choice and
`/rr-build-all`'s batch permission. Session and pause use null tier and
zero worker slots. An unnumbered task has one scope and an empty ID list.

| Effective mode | Maximum implementation workers before other limits |
|---|---|
| light or guarded through W 4 | 1 |
| guarded above W 4 | 3 |
| full or full_irreversible, with approvals | Existing runtime and plan cap |

Filter ready steps for overlapping files and unfinished edits. Keep plan
order. Bound the wave by the smallest of that mode limit, `cap.n`, free
runtime slots and independent work. The configured cap alone cannot show
current occupancy. Have the coordinator pass a fresh free-slot count from
the runtime in `RR_FREE_WORKER_SLOTS` for that invocation only (proposed
internal input, a nonnegative integer that can only reduce the limit). If occupancy
is unknown, serialize only with one confirmed free slot, otherwise pause
for capacity. Recheck before each launch. In both build skills and the Waves
section of `ai/workers.md` consume the decision, pass files, dependencies and
tests to BALANCED workers, collect results and reread after `step-done` or a
failure. Keep the existing single-scope close path. Check dirty files on
resume before reassigning work. Never use W alone as an EXPERT trigger.

- **Files** `skills/rr-setup/setup.py`, `skills/ai-task/rr_state/policy.py`, `skills/ai-task/rr_state/steps.py`, `skills/ai-task/rr_state/task.py`, `skills/rr-build/SKILL.md`, `skills/rr-build-all/SKILL.md`, `ai/workers.md`, `skills/project-update/history/index.json`, `tests/fixtures/state/partition.json`, `tests/fixtures/update/goldens/apply.txt`, `tests/fixtures/update/goldens/errors.txt`, `tests/fixtures/update/goldens/help.txt`, `tests/fixtures/update/goldens/plan.txt`
- **Test edits** `tests/test_setup.py`, `tests/test_workers_cap.py`, `tests/test_state_batch.py`, `tests/test_step_amend.py`, `tests/test_weight.py`, `tests/test_state_characterization.py`
- **Checks** P, S, U, `tests/test_shared_tree.py`, `tests/test_choices.py`
- **References** `tests/fixtures/regenerate/v3.1.0/.ai/project/legacy.md`, `tests/fixtures/security_scan/one-finding/CLAUDE-SECURITY-RESULTS.sarif`, `tests/fixtures/security_scan/one-finding/CLAUDE-SECURITY-REVISION-000000000000.json`, `tests/fixtures/security_scan/zero-read/CLAUDE-SECURITY-RESULTS.sarif`, `tests/fixtures/security_scan/zero-read/CLAUDE-SECURITY-REVISION-000000000000.json`, `tests/fixtures/state/goldens/light.txt`, `tests/test_dialog_gate.py`, `tests/test_profiles.py`, `tests/test_release.py`

### s8 — Return a disproved plan to the coordinator once · R4–R7, R12

**Consumes** s7

In `cli.main` register `verify --scope step --step <id> --files <csv>`
and `steps --diagnose <id> --run <n> --cause <key>`. Treat the diagnosis
variant alone as a state mutation for owner checks, pending questions and
dialog synchronization. Keep ordinary `steps` read-only. In `cmd_verify`
and `run_v7` bind a check at measurement time to the declared tests, step
files and transitive dependency revisions. Use `task` for an unnumbered scope.
Store that identity with `verify.runs[].n`. Preserve the measured tree as
evidence for each attempt. A code fix between attempts may change the tree
without changing the plan revision.

In `cmd_steps` accept only a completed, measured, matching failed check with
a stable check-and-cause key matching `[A-Za-z0-9._/-]{1,128}` in full.
Reject wrong steps, absent evidence, a moving tree, stale revisions,
out-of-order runs and conflicting relabelling before mutation. Identical
replays are no-ops. Do not count expected failures, empty checks,
infrastructure, availability errors or unconfirmed worker claims. A success,
different diagnosis or changed relevant premise breaks the sequence.
Do not reset it for an unrelated amendment.

After the second distinct matching run, persist one planner request keyed
to the step revision and second run. One disproved premise takes the existing
question or amendment path immediately. Link the assumption and evidence
to the question ID through `cmd_ask` and reconcile through `cmd_answer`,
`sync_answers`, `start_amend` or `amend_one_step`. Use `apply_defaults_v7`
to read missing optional state as empty without rewriting old tasks.
Surface the reason once via `handoff_lines` and `set_resume_point`, and
return `replan` with `repeated_failure` or `premise_disproved`, zero slots
and no launch. An unrelated pending choice still blocks execution.
Both build paths recheck scope, approvals, budget, unfinished edits and
readiness after resolution. No synthetic second run, new budget or automatic
approval. Test replay and interruption in both file and database modes.

- **Files** `skills/ai-task/rr_state/cli.py`, `skills/ai-task/rr_state/verify.py`, `skills/ai-task/rr_state/steps.py`, `skills/ai-task/rr_state/handoff.py`, `skills/ai-task/rr_state/start.py`, `skills/ai-task/rr_state/task.py`, `skills/ai-task/rr_state/questions_cmd.py`, `skills/rr-build/SKILL.md`, `skills/rr-build-all/SKILL.md`, `ai/workers.md`, `skills/project-update/history/index.json`, `tests/fixtures/state/partition.json`, `tests/fixtures/update/goldens/apply.txt`, `tests/fixtures/update/goldens/errors.txt`, `tests/fixtures/update/goldens/help.txt`, `tests/fixtures/update/goldens/plan.txt`, `tests/fixtures/state/goldens/help.txt`
- **Test edits** `tests/test_state_batch.py`, `tests/test_step_amend.py`, `tests/test_state_gate.py`, `tests/test_state_review.py`, `tests/test_storage_db_mode.py`, `tests/test_state_characterization.py`, `tests/test_workers_cap.py`
- **Checks** P, S, U, `tests/test_shared_tree.py`, `tests/test_state_dialog_route.py`
- **References** `tests/fixtures/state/goldens/light.txt`, `tests/test_doc_texts.py`

### s9 — Document installation, opt-in and recovery · R1–R12

**Consumes** s1, s2, s3, s4, s5, s6, s7, s8

Update the installation examples, routing tables, eligibility, fallback
and recovery instructions, worker decision examples and FAQ. Distinguish
the client session from installed tiers and the configured cap from the
available slots. Show a raised low-W task and a high-W plan with one ready
step. Keep Google routing and the update notice independent of the catalog.
Use the final measured test count for the README when it changes.

Rehearse these previews from a pinned checkout in disposable homes.

```sh
node bin/riskrails.js --target codex --codex-plan pro-100 --dry-run
node bin/riskrails.js --target claude --plan team-max --fable no --dry-run
```

Compare with applying the same flags without `--dry-run` twice in those
homes. Restart before inspecting the client model, `state.py profile --tier`
for each tier and `/rr-status --routing`. A matching `profile detect` result
alone proves only plan compatibility. Describe the separate `/rr-setup --update`
project template operation. Between tasks use `setup.py workers --set adaptive=on`
to opt in. Explain manual parent recovery by switching to an available model
or waiting for reset and resuming the same task.

- **Files** `README.md`, `docs/installation.md`, `docs/routing.md`, `docs/faq.md`, `docs/weight.md`, `docs/workflows.md`, `docs/hooks.md`
- **Checks** `tests/test_doc_texts.py`, `tests/test_instruction_budget.py`, `tests/test_shared_tree.py`, `tests/test_skills_surface.py`, `tests/test_shared_prompts_model_free.py`, `tests/test_project_update.py`, `tests/test_memory_risks.py`, `tests/test_rename.py`, `tests/test_no_size_tokens.py`
- **References** `tests/fixtures/install/non-tty.golden`, `tests/fixtures/memory/goldens/files-mode.txt`, `tests/fixtures/memory/goldens/status-py.txt`, `tests/fixtures/profile/codex-cases.json`, `tests/fixtures/state/goldens/dialog.txt`, `tests/fixtures/state/goldens/full.txt`, `tests/fixtures/state/goldens/guarded.txt`, `tests/fixtures/state/goldens/light.txt`, `tests/fixtures/update/goldens/errors.txt`, `tests/fixtures/update/goldens/plan.txt`, `tests/test_ai_status_root.py`, `tests/test_install_dry_run.py`, `tests/test_install_wizard.py`, `tests/test_profile_detect.py`, `tests/test_profiles.py`, `tests/test_regenerate.py`, `tests/test_release.py`, `tests/test_runtime_gate_fable.py`, `tests/test_setup.py`, `tests/test_update_notice.py`

## Risks

- **s4 can overwrite local decisions.** It runs immediately after the old
  renders and plan selection are pinned, before either premium default changes.
  With ambiguous provenance, preserve the target and report the conflict.
  Exercise a changed file between preview and apply, a failed backup and a
  half-written pair of homes. There is no cross-home transaction.
- **The model printed can differ from the launch.** Check named-agent pins,
  inherited settings, aliases and context with both architect choices. Verify
  actual selected tiers in the hook payloads. An unavailable model and a weak
  answer require different responses. A more expensive coordinator can use
  quota faster. Do not promise cost or speed gains.
- **State can resume with stale authority.** A past worker choice, a cap
  computed before another launch or a success after a failure can invalidate
  a decision. Check the latest evidence at the point of use. Keep the existing
  `batch_policy` display separate from the size of the selected wave.
- **Regression fixtures can conceal a behaviour change.** Retain 4.8.0 inputs,
  old task transcripts and unrelated matches. Review changes to generated
  help separately from disabled dispatch. Check installed copies and the
  package contents, including both new files under `bin/`.

## Proof (tests)

The tests below are acceptance criteria for implementation. Names here
are relative to `tests/`. The row lists above define the actual run scope.

| Requirement | Rows | Observable result and proving check |
|---|---|---|
| R1 | s1, s5 | `test_profiles.py` and `test_codex_agent_render.py` compare all three Pro sessions, both architect launches, efforts and unchanged plan caps. |
| R2 | s5, s6 | `test_choices.py` and `test_install_dry_run.py` verify Max, Ultra and Team Premium on and off, explicit STRONG and the collapsed Opus choice. |
| R3 | s5–s7 | `test_codex_agent_render.py`, `test_profiles.py` and `test_state_batch.py` distinguish lookup, tracing, coding and independent review. Inspect one triggered STRONG diagnosis followed by a bounded BALANCED edit. |
| R4 | s2, s7, s8 | `test_weight.py` and `test_step_amend.py` cover W 2/3, 4/5 and 7/8, hard axes, manual raises, upward rescoring and resume with spent budgets. |
| R5 | s7, s8 | `test_workers_cap.py` and `test_state_batch.py` assert order, dependencies, shared files, cap, free slots including zero, pending questions, batch permission and single scope. |
| R6 | s8 | `test_step_amend.py`, `test_state_review.py` and `test_storage_db_mode.py` show one request after two distinct matching runs or one disproved premise, including repeated handoff reads. |
| R7 | s2, s5–s8 | `test_setup.py` and `test_state_characterization.py` compare disabled, absent and invalid settings with prior dispatch bytes. `test_dual_runtime_install.py` proves independent model upgrades. |
| R8 | s1, s3, s5, s6 | `test_profiles.py` rejects unknown IDs. `test_ai_status_root.py`, `test_choices.py` and `test_shared_prompts_model_free.py` compare resolved, rendered and reported roles without pinning IDs in prompts. |
| R9 | s2–s6 | `test_profile_detect.py`, `test_plan_characterization.py`, `test_install_menu.py` and `test_install_non_tty.py` prove no premium guess, opt-out persistence and explicit override. |
| R10 | s2–s6 | `test_install_dry_run.py` and `test_install_backups.py` compare preview, conflict exit, applied values and second install. Check hook count, settings digests and unique backups. |
| R11 | s2, s4–s6 | `test_codex_install.py` and `test_dual_runtime_install.py` inject malformed input and interrupted writes, then retry. Check untouched sentinels, last write, metadata and recovery. |
| R12 | s5, s6, s8, s9 | `test_runtime_gate.py`, `test_runtime_gate_codex.py`, `test_runtime_gate_fable.py` and `test_state_gate.py` cover missing models, overload, quota and poor answers. No false parent switch, budget reset or regression credit. |

After the last step of the implementation task run `state.py verify --scope all`
once to completion. Record the fast suite and the separate `e2e_command`
outcomes. Classify failures together and use the existing remediation budget.
Require the independent review and human approval on the verified tree.

## Global constraints

Copy this block verbatim into each implementer brief.

> Work only in the assigned files and tests. Stop with `SCOPE_CHANGE_REQUIRED`
> if the scope must change. Follow C1–C6. Preserve existing behaviour outside
> the named requirement. Characterize legacy paths first and pin each regression
> before its fix. Keep refactoring separate. Use the resolved tiers in shared
> prompts. FAST extracts at low. BALANCED traces at low and implements at medium.
> The coordinator alone writes task state, makes decisions and requests approvals.
> Respect the effective mode, hard axes, worker choice, dependencies, available
> slots, review independence and spent budgets. Use no new same-layer or upward
> `rr_state` imports. Keep all guards active. Use disposable homes and projects.
> Never expose secrets, call paid models to probe availability, alter live
> settings, change vendor dependencies, approve, commit, push, merge or deploy.

## Review focus

- `test_install_wizard_pty.py` and `test_install_non_tty.py` should distinguish
  an omitted option from explicit auto, generic Pro from an exact tier and
  an unknown Team seat from Premium. Exercise old, unknown and supported
  client versions at the specification's thresholds.
- `test_install_uninstall_plan.py` and `test_install_backups.py` should catch
  edited arrays, a custom per-model subkey, a removed default, a local agent
  edit, a backup collision and a failed final metadata write. Interrupt a
  first install and test rollback with both untouched and locally edited
  new files. Confirm only the unchanged installer-owned files are removed.
- `test_profiles.py` and `test_choices.py` should catch a Fable leak through
  BalancedMax inheritance and a named architect overriding the requested tier.
  Check a real launch shape alongside the displayed model.
- `test_workers_cap.py` should carry a prose workers-off answer across stages,
  shrink a wave after a slot disappears and reject a stale or invalid capacity
  reading. `test_state_batch.py` should preserve unfinished work on resume.
- `test_state_gate.py` and `test_storage_db_mode.py` should reject a stale,
  misbound or relabelled diagnosis, including after success. Check keys of
  length 0, 1, 128 and 129, invalid characters, expected failures and an
  unrelated step amendment. Check that plain `steps --json` never claims a task.

## Rollback

1. Stop dispatch and preserve the handoff, unfinished edits, evidence and
   budget. Between tasks use `setup.py workers --set adaptive=off`. Keep
   active-task rules frozen. This switch has no effect on installed models.
2. On interruption, inspect the reported target and backups. Reconcile
   conflicts and retry the same pinned release and flags. To undo, save
   post-install user edits and work backwards through the per-home manifests.
   Restore prior files from `<home>/backups/<stamp>/`. For a path previously
   absent, remove it only if installer ownership and the written digest still
   match. Preserve ambiguous or edited files for reconciliation. For upgrades
   reinstall the previous pinned version with the recorded plan, Fable and
   context. Verify each home separately after restart. Preserve credentials,
   unrelated files and project records.
3. For a source rollback, revert dependent changes in reverse order through
   the human-controlled workflow. Restore matching generated artifacts.
   Remove a catalog entry only after all profile references are gone.
   Recheck the old disabled transcript and installed routing before resuming.
