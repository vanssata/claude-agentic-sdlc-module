# Adaptive orchestration, model selection and updates

Revised 2026-12-15 · Q1–Q7

Phase one · Draft for review · [Intent](../intent/risk-aware-multi-agent-adlc.md) · [Decision record](../intent/risk-aware-multi-agent-adlc.questions.md)

## Intent

RiskRails already scores a task, resolves a subscription profile and finds independent
steps. A plan update can change the model used by the session while leaving workers,
instructions or the next install on different defaults. Users need to see what will
run, keep their choices across upgrades and pay for a stronger model only where its
role calls for one.

| Outcome | What the user can observe |
|---|---|
| A. Predictable routing | The preview, installed defaults and role definitions agree for the selected plan. Users can distinguish a configured model from the model that actually ran. |
| B. Lightweight execution | With workers enabled, bounded code and tests go to lightweight models. The coordinator retains decisions and hands an invalid premise back to planning. |
| C. Stable safeguards | The same task evidence produces the same weight, effective mode and approval requirements across plans and model versions. |
| D. Repeatable updates | An operator can preview, install, verify and recover a model update without losing a disabled option, unrelated configuration or task history. |

This affects maintainers of the shipped profiles, people installing Codex or Claude
Code, and projects using `/rr-build` or `/rr-build-all`. Google Antigravity supplies
the planning example and keeps its native model selection. Worktree isolation,
general retry history, cross-vendor reviews and a performance dashboard remain
[deferred](../intent/risk-aware-multi-agent-adlc.md#deferred-scope-for-later-phases).

### Decisions taken

| Question | Recorded choice | Consequence |
|---|---|---|
| Q1 | A · Strongest architect for this task | The installed design profile resolved to `gpt-6.2-astra`. A later upgrade leaves this historical choice intact. |
| Q2 | A · Workers for the whole task | Use lightweight implementers within the effective cap. The coordinator owns all decisions. |
| Q3 | A · Research before the specification | Check model capabilities, client support and the current installer. |
| Q4 | A · Research before the plan | Check affected paths, tests and upgrade risks before planning implementation. |
| Q5 | A · Include model changes and their update path | Specify both the target versions and the migration of existing installations. |
| Q6 | A · Confirm `gpt-6.3-astra` | Record the catalog evidence separately before changing Pro profiles. |
| Q7 | A · Accept concerns 2–5 | Pause ambiguous upgrades, preserve custom settings, limit automatic fallback to eligible children and test migration independently of scheduling. |

## Requirements

| ID | Outcome | Acceptance criterion |
|---|---|---|
| R1 | A | A resolved Codex Pro 100, 200 or 500 profile sets the session, planning and strongest architect to the confirmed Astra target at `high`. An explicit STRONG architect uses Sol at `high`. |
| R2 | A | On Claude Max, Ultra and Team Premium, Fable enabled selects Fable for coordination and the strongest architect. Disabled selects Opus for both. STRONG always selects Opus. These roles use `high`. |
| R3 | B | With workers on, use FAST for literal extraction, BALANCED for tracing dependencies and scoped edits, and a single STRONG agent only on an existing trigger. Review remains independent. |
| R4 | C | At start, rescore and resume, read the stored six-axis W and effective mode. Retain hard-axis escalation, manual raises, scope, approvals, review requirements and remaining budgets. |
| R5 | B, C | With adaptive scheduling on, select ready independent steps in plan order within permission, scope and capacity. A pending question pauses dispatch. |
| R6 | B, C | One disproved premise or two distinct verified attempts with the same diagnosed regression in one step revision return control to the planner once. Replaying a run or handoff adds no attempt. |
| R7 | C, D | Adaptive scheduling defaults off. With it off, scheduling, task state and command output for dispatch retain their existing behaviour. Profile updates apply separately at installation. |
| R8 | A, D | A Codex release uses only confirmed IDs. Claude displays aliases honestly. The session, both architect routes, tiers, named agents and installer text derive from one resolved profile per runtime. |
| R9 | A, D | A plan guess cannot activate a new premium default. Reinstallation preserves the selected tier and a recorded Fable opt-out. An explicit eligible selection can change them. |
| R10 | D | A dry run lists old and proposed values, source of the choice, files and conflicts without changing the target. Applying twice yields the same effective configuration without duplicate hooks or backup collisions. |
| R11 | D | A failed update identifies the affected runtime, last completed write and recovery path. Preserve unrelated settings, credentials, project state and the unselected runtime. Publish success only for a consistent target. |
| R12 | A, C | Distinguish quota, missing model, overload and a poor answer. Show the actual fallback when known. No model failure grants permission, resets a budget or counts as a code regression. |

## Design

### Model selection by role

The targets below apply to **Codex `pro-100`, `pro-200`, `pro-500`** and
**Claude `max`, `ultra`, `team-max`**. Version numbers describe the intended
release. Codex requires the catalog step below. Claude aliases can resolve
differently across providers.

| Responsibility | Codex | Claude with Fable | Claude without Fable | Effort |
|---|---|---|---|---|
| Coordinator and planning in the main session | Astra 6.3 | Fable 5.2 | Opus 5.5 | high |
| Strongest architect when selected | Astra 6.3 | Fable 5.2 | Opus 5.5 | high |
| Explicit STRONG architect, qualifying diagnosis or STRONG review | Sol 6.2 | Opus 5.5 | Opus 5.5 | high |
| BALANCED implementation and tests | Terra 6.1 | Sonnet 5.5 | Sonnet 5.5 | medium |
| BALANCED discovery across callers | Terra 6.1 | Sonnet 5.5 | Sonnet 5.5 | low |
| FAST lookups, logs and test output | Luna 6 | Haiku 5.5 | Haiku 5.5 | low |
| Separate critical EXPERT check on an existing trigger | Astra 6.3 | Fable 5.2 | Opus 5.5 | xhigh where permitted, otherwise high |

The coordinator plans in the session. A second architect requires the existing
choice or design trigger. A high W alone never starts a second expert. Respect
the existing per-plan EXPERT allowance and the one-at-a-time rule. With Fable
off, keep Opus at `high` where the plan forbids `xhigh`.

A dependency trace stays on BALANCED at `low`. If a data-integrity issue,
concurrency bug or failed BALANCED diagnosis meets the STRONG policy, one agent
investigates. The coordinator turns the result into bounded edits for BALANCED.
FAST extracts evidence. The coordinator interprets it. Review follows the
effective mode, including the existing Codex named reviewer pinned to STRONG
for a guarded review.

Keep the current policy on Codex Free, Go, Plus, Business and BalancedMax and
on Claude Pro, Team Standard (`team-pro`) and BalancedMax. Test these explicitly
because Claude BalancedMax inherits Max. Keep the existing Ultra aliases and
the mapping of Team Premium to `team-max`.

### Upgrade examples

These are expected changes to previously generated defaults. A preview reads
the actual home before showing the differences.

| Existing installation | Change shown before applying the release |
|---|---|
| Codex Pro 100 with [the previous defaults](../../../profiles/codex-pro-100.json) | Session Sol 6.2 → Astra 6.3 at high. FAST Terra 6.1 → Luna 6 at low. EXPERT Astra 6.2 → 6.3. The default coding worker stays on Terra 6.1 at medium. |
| Claude Max with [Fable enabled for architecture](../../../profiles/max.json) | The session moves from Opus at medium to Fable at high. The preview calls out the additional use of the shared Fable allowance. Use `--fable no` to keep the coordinator on Opus. |
| Claude Max with a recorded Fable opt-out | Reinstalling without a Fable flag retains Opus and sets the coordinator to high. No managed agent requests Fable. |
| A manually selected model or effort | Show the specific conflict and preserve it until the operator reconciles the setting. Do not silently replace a manually configured `xhigh` with `high`. |

### From catalog to installed profile

1. **Maintainer checks the candidate.** Compare `codex debug models` with
   `codex debug models --bundled` on the intended account. Record only the
   relevant IDs, visibility, supported effort, CLI version, source and date.
   A new ID enters [the catalog](../../../profiles/codex-models.json) in a
   separate human-confirmed data change under [PLW-R14](parallel-light-workers.md#requirements).
   Keep IDs that other profiles still reference. Never pick the largest version
   string or install a model from an update notice.
2. **Maintainer updates the release.** After confirmation, change the three
   Pro sources together. Use the same ID in session and EXPERT, with separate
   efforts. Update FAST, labels and rendered agent expectations. For Claude,
   review provider aliases, model-specific effort settings, fallbacks and
   disabled branches together. Repeat the same review on every future refresh.
3. **Installer resolves the target.** Resolve one profile per requested home,
   including inheritance, plan, Fable selection and context. Use the same result
   for the preview, settings, agents, routing instructions, installed profile
   and summary. The profile supplies concrete IDs. Shared skills and prompts use
   tiers. An installer run uses its packaged data and performs no paid model calls.
4. **Operator applies the update.** Preview the chosen release, run the same
   command without `--dry-run` and restart the runtime. Check `/rr-status --routing`
   and the client's selected model. Update project-owned templates separately
   with `/rr-setup --update` when needed. A project update cannot change the
   home profile. An existing conversation keeps its current model.

### Plan selection and upgrade rules

| Input | Result |
|---|---|
| Explicit valid runtime flag or confirmed menu choice | Apply that choice to the selected runtime. Validate the plan and eligibility before writes. |
| Existing specific Pro tier and generic Pro login | Retain the recorded tier and its worker limits. A Pro login alone cannot distinguish the three tiers. |
| Fresh unknown account, ambiguous Pro without a specific record, or legacy `pro` | Request a concrete plan interactively. Without a choice, explain `--codex-plan` and leave the target untouched. An old `pro` keeps its installed tables and drift indication. |
| Specific recorded plan conflicts with known account | Show the existing drift choices. Keep the installed configuration until the operator selects a supported plan or keeps it. |
| Eligible Claude install, flag omitted | Reuse a recorded boolean, including `false`. With no prior selection, use the existing plan default. |
| Explicit `--fable auto`, `yes` or `no` | `auto` recomputes the plan default. `yes` enables Fable only on eligible profiles. `no` excludes it from every managed route. Ineligible profiles stay off and explain an incompatible request. |
| Team seat unknown | Keep the existing Team Standard handling. Never infer Premium from the organization name. |

`--yes` suppresses prompts. It supplies neither a missing plan nor a new
catalog confirmation. The new defaults take effect when the operator installs
the updated release for an eligible plan. Where the client is known to be too
old for the target, show the required version and leave that target unchanged.
An unavailable version check or provider entitlement is reported as unverified.
A catalog listing alone cannot guarantee runtime access.

### Ownership, interruption and recovery

The preview compares each managed role and effort, including the default
worker and both architect choices. Identify a changed manual setting before
overwriting it. A known previous generated value can migrate automatically.
For an unrecognised conflicting model setting, show the key, keep the target
unchanged and let the operator reconcile it before retrying. Do not print a
settings document, authorization token or raw catalog.

- **Codex** manages the model, reasoning effort and owned `[agents]` keys in
  `config.toml`, rendered agent TOML files, the managed `AGENTS.md` block,
  RiskRails hook entries, `riskrails/routing.md` and `riskrails/profile.json`.
- **Claude** manages the corresponding `settings.json` model fields, agent
  frontmatter, managed `CLAUDE.md` block, hook entries and routing/profile files.
  Before deep merge, remove only superseded defaults that match the old release.
  Preserve unrelated `modelSettings` subkeys and custom allowed models. Produce
  one eligible fallback chain. An edited fallback that conflicts with the
  requested routing requires reconciliation. Never widen an organization policy.
- **Both** preserve text outside owned blocks, unrelated agents, tools, hooks,
  settings and previous backups. A routing update leaves credentials, project
  policies, task state and the unselected home untouched. Scope this guarantee
  to model changes. Other installer assets follow their existing update rules.

Validate the rendered settings for every requested target before mutation.
Back up changed user files under `<home>/backups/<stamp>/` using the existing
non-colliding naming scheme. A failed backup stops that write. Replace each
file safely and publish `riskrails/profile.json` last for that target. The
profile is regenerated metadata. Success requires agreement with the installed
files. On failure return nonzero, report completed and incomplete targets, the
affected path and backup location. An interrupted update can contain a mix of
old and new managed values. Accept both known sets on retry. Do not claim a
transaction across homes. Recovery uses the same pinned release and flags,
or the original backups and previous installer version for rollback.

### Runtime availability

The [Claude agent hook](../../../hooks/guard/runtime_claude.py) and
[Codex agent hook](../../../hooks/guard/runtime_codex.py) can reroute eligible
child launches on availability failures. Keep the existing outage timers, tier
budgets, prompts and journal events. A Codex EXPERT child can fall back to Sol
and a Fable child to Opus. A reasoning failure follows the normal escalation
rules. Never retry a failed diagnosis on a cheaper model.

The session model is independent. A parent that reaches a limit may need the
operator to switch models or resume after reset. Give the relevant recovery
instruction without claiming that the session switched. Preserve task identity,
scope, evidence and approvals on resume. A missing model, old client or exhausted
quota provides no evidence about the code.

### Evidence for the targets · 2026-12-15

- Codex CLI 0.177.4 listed the four proposed IDs and Astra 6.2 in both catalogs
  with the required efforts. The repository catalog still contains Astra 6.2.
  ChatGPT sign-in requires CLI 0.177.1 or later for Astra 6.3.
  [Codex access and usage](https://help.openai.com/en/articles/20001275-chatgpt-work-and-codex)
- OpenAI recommends Sol for everyday coding and Terra at medium for focused
  fixes with a clear check. In one local lookup, Luna and Terra at low each
  returned ten correct values and line numbers. This measures extraction only.
  [Model selection](https://developers.openai.com/api/docs/guides/model-selection)
  and [Codex subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents).
- The local Claude Code version was 2.1.347. Fable 5.2 requires 2.1.321 or
  later. Aliases vary with provider, gateway and user overrides. Fable can use
  up to half of included weekly usage on the eligible plans. The overall
  weekly reading cannot establish the remaining Fable allowance. Claude's
  fallback chain excludes rate limits.
  [Claude Code configuration](https://code.claude.com/docs/en/model-config)
  and [Fable usage](https://support.claude.com/en/articles/15424964-claude-fable-models-on-your-plan).
- In Anthropic's large defect-search evaluation, Fable 5.2 coordinating Sonnet
  cost 19% more than Opus 5.5 for a similar score. This supports retaining
  the Opus option. It does not predict RiskRails cost or acceptance rates.
  [Anthropic orchestration measurements](https://platform.claude.com/docs/en/about-claude/models/optimizing-for-cost-and-intelligence)

### Alternatives considered

- A version-only edit leaves the installer labels, inherited profiles, disabled
  branches and agent pins free to disagree. Resolve once per target instead.
- A background service that adopts the newest visible model would bypass
  PLW-R14 and introduce a second writer. Use the existing release and installer.
- Delegating every step to the coordinator model would multiply its cost and
  remove the requested division between decisions and lightweight execution.

### Dispatch

The main session is the sole writer of the task record. It obtains the existing
worker choice, effective mode, W, ready step list and runtime cap. Each enabled
worker receives the step's files, tests and dependencies. In `/rr-build`,
workers off keeps execution in the session. Choosing `/rr-build-all` grants
its existing batch worker permission. A pending question pauses dispatch.
A plan with a single scope has at most one executor. The task-wide scope
guard and the worker's narrower instructions both apply.

| Effective mode | Execution when workers are permitted |
|---|---|
| light | One lightweight executor for an effective workers-on choice, including the project default. Workers off keeps the work in the session. |
| guarded, W up to 4 | Planner and one executor |
| guarded, W above 4 | Planner and up to three independent executors |
| full or full_irreversible | Coordinator controls decisions and delegates ready, scoped implementation within the runtime cap and approved plan |

Use the effective mode first, including a manual raise or a hard-axis escalation at
low W. The split inside guarded affects concurrency alone. Take the smallest of
the mode limit, `cap.n`, free runtime slots and the number of disjoint ready
steps. A single-scope task counts as one unit. After each wave, record
completed steps through `step-done` and read the next ready set. A single-scope
task uses the existing verify and close path. Check for unfinished edits on
resume before reassigning a step.

### Returning to the planner

The session compares the step, plan revision, test or interface, and diagnosed
cause. For each enabled step the coordinator keeps the most recent confirmed
failure in the existing task state. Record the step ID, the relevant scope and
dependency revision, a short diagnosis key, and the verification run number.
The task's verification runs supply the distinct attempt IDs. A worker's report
alone triggers investigation. The coordinator confirms the result through the
step verification command before counting it. Persist the planner request with
the second run number so that reading the handoff twice yields one request.
Two failing exit codes alone cannot establish that the same defect recurred.
Exclude expected failures, unavailable models, environmental errors and checks with
inconclusive evidence. A new successful check or revised premise ends the sequence.
Older records without this optional state start with an empty sequence.

On a confirmed trigger, pause the affected work and present the planner with the
failed assumption, evidence and remaining budget. The planner uses the existing
amendment or human-question path and rechecks readiness. Reuse the task record
and handoff. Preserve unfinished steps and every prior budget debit.

## Interfaces

### Installation and inspection

The existing installer accepts `--target codex|claude|both`, `--codex-plan`,
`--plan`, `--fable auto|yes|no`, `--dry-run` and `--yes`. For example, preview
the selected release from its checkout with these commands.

```sh
node bin/riskrails.js --target codex --codex-plan pro-100 --dry-run
node bin/riskrails.js --target claude --plan team-max --fable no --dry-run
```

For the proposed Pro profiles, the generated Codex settings have this shape.
Keep the plan's existing concurrency limit and remaining managed fields.

```toml
model = "gpt-6.3-astra"
model_reasoning_effort = "high"

[agents]
default_subagent_model = "gpt-6.1-terra"
default_subagent_reasoning_effort = "medium"
```

The Codex tier IDs in order FAST, BALANCED, STRONG, EXPERT are `gpt-6-luna`,
`gpt-6.1-terra`, `gpt-6.2-sol` and `gpt-6.3-astra`. Keep `architect` pinned
to STRONG for an explicit STRONG selection. The strongest selection uses
the existing unnamed launch with the architect brief, a concrete model and
`high` effort. Named agent settings take precedence over a requested model.

Claude's managed settings on the three eligible plans resolve as follows.

| Field | Fable enabled | Fable disabled |
|---|---|---|
| `model` / `effortLevel` | `fable[1m]` / `high` | `claude-opus-5-5[1m]` / `high` |
| `fallbackModel` for supported service failures | `["opus"]` | `["sonnet"]` |
| `tiers.FAST.model` / `tiers.BALANCED.model` / `tiers.STRONG.model` in the installed profile | `haiku` / `sonnet` / `opus` | Same |
| `tiers.EXPERT.model` / `tiers.EXPERT.effort` | `fable` / `xhigh` | `opus` / `high` |
| `tiers.EXPERT.architect_model_with_fable` | `fable[1m]` | Absent |

Derive `availableModels` and `modelSettings.<id>.effortLevel` from the same
choice. The [direct Claude targets](https://platform.claude.com/docs/en/about-claude/models/overview)
are `claude-fable-5-2`, `claude-opus-5-5`, `claude-sonnet-5-5` and
`claude-haiku-5-5`. Use high, high, medium and low respectively. Omit managed
Fable entries when disabled. Check for old Fable 5.1, Sonnet 5 and Haiku 4.5
entries left by a deep merge. Print an unresolved alias verbatim. Give the
Claude architect the selected model and `high` explicitly. When both choices
resolve to Opus, retain the existing single-choice behaviour.

`state.py profile --tier <TIER>` and `/rr-status --routing` describe installed
tiers. Compare the session separately with the runtime settings. A plan match
from `state.py profile detect` does not prove a model upgrade was applied.
`profile set` stays limited to equivalent renders. Route changes that alter
settings or agents through the installer. Preserve accepted drift decisions.

### Adaptive dispatch

`setup.py workers --set adaptive=on` enables the feature in
`.ai/policies/workers.json`. `adaptive=off` disables it. Reject invalid writes,
preserve other keys and retain the active-task freeze. Missing or invalid
stored values behave as off.

When enabled, `state.py steps --json` adds one read-only `dispatch` object.
For example, with three independent steps and two available slots it emits

```json
{
  "dispatch": {
    "action": "workers",
    "mode": "guarded",
    "W": 6,
    "steps": ["s1", "s2"],
    "tier": "BALANCED",
    "limit": 2,
    "reason": "ready"
  }
}
```

`action` is `workers`, `session`, `pause` or `replan`. `mode` is the effective
mode. `W` is the stored integer score. `steps` lists selected plan IDs in
order. A task without numbered steps uses its declared single scope and an
empty list. `tier` is `BALANCED` for implementers and `null` otherwise.
`limit` counts authorized worker slots, zero for non-worker actions. Reasons
are `ready`, `workers_off`, `pending_choice`, `no_ready_step`, `capacity`,
`repeated_failure` or `premise_disproved`. Keep existing `ready`, `cap` and
`batch_policy` fields. Both build skills check the decision before launching
and after a failure. No ready work ends the wave and returns to the existing
completion or dependency checks.

### Evidence for replanning

Proposed `state.py verify --scope step --step <id> --files <csv>` binds a
step check to its current files, tests and dependencies. For a single scope
use `task` as the ID. Store this association with the existing run number.
The proposed `state.py steps --diagnose <id> --run <n> --cause <key>` attaches
a diagnosis to that completed check. Accept only a stable nonempty key of at
most 128 characters from `[A-Za-z0-9._/-]`. It identifies the failing check
and the diagnosed cause. Reject a stale revision, wrong step, moving tree,
missing evidence or contradictory relabelling. Repeating the same association
is idempotent. Only the coordinator writes it through `state.py`.

For a disproved premise the coordinator records the specific assumption and
evidence reference through the existing question or amendment path. The
handoff shows the unresolved reason once. A resolved question or amended
premise releases the pause after the ordinary scope and approval checks.
No additional suite run is introduced to generate a second failure.

## Acceptance checks

Use isolated runtime homes and local fixtures for both clients. Characterize
the shipped behaviour before changing it. Paths below are relative to `tests/`.

| Requirements | Cases and evidence |
|---|---|
| R1–R3, R8 | Check the matrix, both architect choices, FAST versus discovery, inherited plans, disabled Fable and unknown catalog IDs in `test_profiles.py`, `test_choices.py`, `test_codex_agent_render.py` and `test_ai_status_root.py`. |
| R8–R10 | Exercise explicit, detected, recorded, unknown and legacy plans, context and Fable changes, manual overrides and identical reinstalls with `test_profile_detect.py`, `test_plan_characterization.py`, `test_install_menu.py`, `test_install_dry_run.py` and `test_install_non_tty.py`. Review intended changes to `fixtures/install/non-tty.golden`. |
| R10–R11 | Seed an old home and an unrelated sentinel. Compare preview to apply. Interrupt a write, retry, verify independent backups and compare the second installation. Cover broken TOML/JSON and both runtimes in `test_install_backups.py`, `test_codex_install.py` and `test_dual_runtime_install.py`. |
| R12 | Simulate missing models, overload, rate limits, disabled Fable, missing quota readings and a wrong answer in `test_runtime_gate.py`, `test_runtime_gate_codex.py` and `test_runtime_gate_fable.py`. Verify no parent-switch claim. |
| R4–R7 | Exercise W 2/3, 4/5 and 7/8, hard axes, manual raises, workers off, a pending pick, no steps, shared files, cap limits, resume and duplicate evidence in `test_weight.py`, `test_workers_cap.py`, `test_state_batch.py`, `test_step_amend.py` and `test_state_characterization.py`. |
| R7–R8 | Check disabled-path compatibility, model-free shared prompts, instruction budgets, installed templates and project updates in `test_setup.py`, `test_shared_prompts_model_free.py`, `test_instruction_budget.py`, `test_project_update.py`, `test_regenerate.py` and `test_update_characterization.py`. |

## Policy conformance

- **[Constitution](../constitution.md) C1–C3.** Characterize current installs, pin regressions with a failing test and keep unrelated refactors out.
- **C4–C6 and repository instructions.** Name each step's files. Keep release actions human-controlled. Declare installer changes as behaviour 2 and raise implementation to full with STRONG review and the human gate.
- **`safety.md`.** Keep one state writer, existing scope checks and recorded choices. No autonomous release or change to a running task's rules.
- **`security.md`.** Validate flags, IDs and paths. Keep secrets and raw catalogs out of diagnostics. Preserve required security reviews.
- **`coding.md`.** Extend the resolver and scheduler through existing entry points. Leave dependencies untouched.
- **`weight.md` and `weight.project.json`.** Read the stored score and effective mode. Keep ordinary and batch budgets distinct.
- **`testing.md`.** Run each step's named checks, characterize upgrade failures and fix regressions together.
- **`verification.md`.** Use `state.py verify --scope all` and the required separate end-to-end command for implementation. Report both outcomes.
- **`toolbox.md` and `path-guard.json`.** Retain all installed guards and protected paths. No new exceptions.
- **`dialog.json` and `memory.json`.** Keep decisions in the existing dialog and state records. Leave memory storage and cleanup unchanged.
- **Shared model routing and worker rules.** Resolve tiers from each profile. Keep named triggers, read-only roles, runtime caps and independent review.
- **Project structure.** Respect the `rr_state` layer boundaries, regenerate its partition for changed names and update template history and affected goldens for shipped templates. No accepted ADR was present.

## Open questions

None. Q6 and Q7 resolved the catalog and installer questions on 2026-12-15.

## Flagged concerns

The [plan](../plans/risk-aware-multi-agent-adlc.md) incorporates all five concerns.

1. **Catalog approval.** Under PLW-R14, the release maintainer records the confirmed ID, source and date in a separate catalog change. Keep existing profile IDs until then.
2. **Unattended installs.** The installer can render Pro 200 for an unknown plan or legacy `pro`. Pause before upgrading and test the new non-interactive output.
3. **Ownership of existing settings.** The Claude installer currently replaces entire arrays and deep-merges per-model settings. Old homes may lack provenance for a manual override. R10–R11 require a visible conflict when ownership cannot be established.
4. **Provider limits.** Fable and Astra availability varies by account. A child fallback cannot guarantee a parent switch. The overall weekly usage signal is insufficient to predict Fable exhaustion.
5. **Compatibility and scope.** The off switch covers scheduling. Test profile migration with scheduling both off and on. Claude and Codex share the same review and scope obligations.
