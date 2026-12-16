# Spec: Worker efficiency, mechanical scope isolation and lean context

Intent: this file's `## Intent` section (brainstorm record: `docs/sdlc/intent/worker-efficiency-and-context.questions.md`).

## Intent

**Problem.** Multi-step runs pay avoidable tokens and wall-clock on three fronts:
1. Worker briefs are hand-assembled prose (`ai/workers.md:34-52`), share no byte-identical prefix, and every worker defaults to BALANCED even for mechanical edits. Sessions and subagents also read duplicated prose: 3573 lines across `skills/rr-*/SKILL.md`, `ai/**/*.md`, `agents/*.tmpl` (e.g. the 16-line `## QUESTIONS_NEEDED` block ×10), plus ten `.ai/project/*.md` files of which seven have no code reader.
2. Parallel steps run in barrier waves (`task.ready_steps` keeps an in-progress step "ready", `skills/ai-task/rr_state/task.py:398-405`), share one tree, and are fenced only by the task-wide union scope (`arm_scope`, `start.py:86-93`). Reviews re-read the whole diff after a fix, and lint/typecheck are parsed but never run (`sensors.py:208`, `:211-212`).
3. In a linked git worktree under Claude/Codex the scope guard finds no `.ai/` and disarms (`hooks/guard/scope.py:345-347`; `linked_root` only for Antigravity, `:362-363`).

**Outcomes** (balanced across all three, Q3):
- **O1 tokens/context:** a shared cache prefix (`state.py worker-brief`), per-step FAST tier, 0-token `pre-review`, incremental `review-diff`, `.ai/project/` 10 → 3 files, and about 15% less instruction text in what one task loads (R22).
- **O2 wall-clock:** sliding-window dispatch (`step-start`), S0 contract-first plans, parallel BALANCED dimension review in guarded.
- **O3 focus/isolation:** an in-session worker, recognised by the hook payload's `agent_id`, can edit only its own step's files; an unbound subagent is refused while a step is dispatched; without `agent_id` or a dispatched step, behaviour and goldens are byte-identical.

**Affected.** Plugin maintainers and every user project running `/rr-build`, `/rr-build-all`, `/rr-review`, `/rr-setup`; `hooks/guard/scope.py`; `skills/ai-task/rr_state/`; `skills/project-update`; `ai/`, `agents/`, `skills/ai-init/templates/.ai/`.

**Constraints / non-goals.** STRONG review in full/full_irreversible is unchanged (`ai/policies/review-economy.md:209`, `review.py:167-170`). No `sensors.py` CLI change (`TestSensorsSurface`, `tests/test_ai_task_state.py:786-794`). Guard stays ≤25 ms median (`TestTimed`). Existing user `.ai/project/*.md` are never deleted or overwritten by `--update`. The 6-line `AI_HOME` loop stays in every skill. Non-goals: schema 8, a worktree lifecycle manager in `state.py`, any commit/merge by an agent (C5).

**Open questions.** None blocking. Non-blocking, owner = planner: (a) persist `review.pre_review_tree` in `apply_defaults_v7` or rely on the ledger + journal event (recommended: ledger + journal only); (b) delete `ai/agents/security.md` and point `rr-review` at `reviewer.md ## Security` (recommended) or keep a short checklist.

### Decisions taken

Picks (keyed, recorded by `state.py`): Q1 workers = A (workers for the whole task) · Q2 research(intent) = A (on) · Q12 research(spec) = B (off; facts were gathered by three read-only research passes before design).

- Q3 outcome: A — balanced across tokens, wall-clock and isolation.
- Q4 per-step scope: picked A (env + linked-worktree marker), **revised by ikakarov on 2026-12-16** after a live test in Claude Code and Codex: a hook sees neither the variable a worker sets nor the worktree it changes into, but it gets a distinct `agent_id` per subagent. Binding by `agent_id`, made by the hooks when the worker starts, replaces both selectors.
- Q5 per-step tier: A — optional `tier` FAST|BALANCED per step, one-shot FAST→BALANCED retry, STRONG/EXPERT refused.
- Q6 review vs STRONG: A — STRONG kept in full/full_irreversible; guarded/light use 2–3 parallel BALANCED dimension reviewers as one pass; in full, pre-review and then one STRONG pass. The optional BALANCED scouts were dropped by ikakarov on 2026-12-16.
- Q7 pre-review: A — `state.py pre-review` + `state.py review-diff`; incremental re-review in `/rr-review` and `/rr-build-all` §5 unless the fix leaves the finding areas.
- Q8 DAG: A — `step-start`, sliding window, S0 contract-first, no lifecycle manager. The optional worktree and the generalized `linked_root` were dropped with the Q4 revision.
- Q9 `.ai/project/` layout: C — three new names `context.md`, `rules.md`, `known-risks.md`, setup sentinel moves to `context.md` with `overview.md` fallback, opt-in migration.
- Q10 dedup: A — in-place single source of truth + remove unreferenced `ai/` files, ≥30% fewer lines. The 30% target was replaced on 2026-12-16 by byte ceilings on what a task loads (R22).
- Q11 migration trigger: A — opt-in `/rr-setup --consolidate`, originals backed up to `.ai/local/backup/project-<ts>/`.

## Requirements

### WP1 — shared cache prefix
- **R1 [O1,O3]** `state.py worker-brief --step <id> [--json]` prints a **prefix** identical for all steps of a task (task id, goal, mode, workflow, constitution `C<n>` lines, plan `## Global constraints` ≤2048 B, `rules.md` (else legacy `business-rules.md`), worker contract with the untrusted-data line) followed by a **suffix** (step id, effective tier, allowed files = files+tests, forbidden = other open steps' files, expanded `step_test_command`, `after`). Test: steps s1 and s2 give equal `prefix_sha256`; suffixes differ only by their own data. The whole is at most 8000 bytes. The SubagentStart hook adds it to the worker's context, so neither the worker nor the session runs or relays it.
- **R2 [O1]** Read-only and deterministic: no timestamps, no state/journal/file writes, same bytes on a second call, works in files and DB storage. Unknown step: exit 1 listing step ids. Test: `.ai/` snapshot unchanged; db-local twin.
- **R3 [O1]** Truncation at the byte caps is UTF-8 safe and marked `[truncated at N B]`; nothing outside the project root is read. Test: oversized `rules.md`.

### WP2 — per-step scope (`hooks/guard/scope.py`, `common.py`)
- **R4 [O3]** The spawn names its step: the prompt's first line `RR-STEP: <id>` in Claude Code, `task_name` `rr_step_<id>` in Codex. PreToolUse of the spawn writes `.ai/state/agent-pending.json`, created exclusively, if that step is dispatched; SubagentStart renames it to `.ai/state/agent-<agent_id>.json` when the `agent_type` matches. A spawn while another is pending is denied with a request to retry; a pending file older than 30 s is replaced. An `agent_id` outside `[A-Za-z0-9_-]{1,64}` is never used as a file name.
- **R5 [O3]** A bound agent may edit only `files+tests` of its step; other open steps' files are forbidden with reason `owned by another step (<ids>)`; an empty allow list denies. Files and DB (`hot` slot `state`) give identical decisions. Test: 2-step task as in the intent.
- **R6 [O3]** Fail closed while any step is dispatched: an unbound subagent, an unreadable binding or one of another task, an unknown step, or a `done` step ⇒ `SCOPE_CHANGE_REQUIRED` deny that gives the spawn form of R4, never the task union.
- **R7 [O3]** With no `agent_id` (the main session, Antigravity) or no dispatched step the legacy path runs unchanged: `golden.txt`, `test_guard_differential.py` byte-identical, no added subprocess, `TestTimed` ≤25 ms.
- **R8** Withdrawn with the Q4 revision: linked worktrees behave as today, and a worker in its own worktree is not fenced.

### WP3 — per-step tier
- **R9 [O1]** Optional `"tier"` in `--plan-file` steps, stored upper-case, `FAST|BALANCED` only (STRONG/EXPERT/other refused at `start`, exit 1, naming the step); missing = `null`, old schema-7 tasks load unchanged.
- **R10 [O1]** `steps --json` adds `effective_tier` = step tier, else `batch.tier`, clamped to BALANCED when `cap.n ≥ 3` (`model-routing.md:94-96`); human output marks only explicit FAST.
- **R11 [O1,O2]** `ai/workers.md` and `rr-plan` say: FAST for mechanical steps; a FAST worker that returns BLOCKED/NEEDS_CONTEXT/red tests is retried once at BALANCED before it counts toward the one-third wave-failure stop; a BALANCED failure is never retried lower (`model-routing.md:88-89`).

### WP4 — pre-review, dimension review, incremental re-review
- **R12 [O1,O2]** `state.py pre-review [--json]`: runs `lint_command`, `typecheck_command` (`none` ⇒ not applicable, missing ⇒ unavailable), the scope check, `tests_weakened`, the 300-line skill cap on changed skills; writes `| claim | verified by | outcome | pass |` rows (`pass: pre-review`, tree id) to `review-ledger.md` in files or DB mode, replacing earlier pre-review rows of the same tree; journals `pre_review`; exit 0 with no RED, exit 2 with any RED. `lint_command` may hold `{files}` or `{files:<glob>}`, replaced by the task's changed files; without it the command runs whole, and `typecheck_command` always does. Only a failure that names a file of the task's diff is RED; the rest is `EXISTING`, recorded as one `known-risks.md` entry with its count; output that names no file does not block and warns the reviewer (decided by ikakarov on 2026-12-16). Test: green, red lint, `none`, rerun on same tree, db-local.
- **R13 [O1,O2]** `state.py review-diff [--json] [--max-bytes N=65536]`: read-only diff from `review.tree` to the current tree with `mode: incremental|full`; falls back to `full` when no earlier pass, tree unchanged, diff unavailable, or the fix touched files outside the open findings' files/directories (and their tests). Test: confined fix ⇒ incremental; unrelated module ⇒ full with `outside_finding_areas`.
- **R14 [O1,O2,O3]** `/rr-review`, `/rr-build-all` §5 and `review-economy.md`: run `pre-review` first and fix RED before any reviewer; guarded (and light on a red fact) = 2–3 parallel BALANCED reviewers by dimension (`review-economy.md:127-143`) merged by the session into **one** `state.py review` pass; full/full_irreversible = one STRONG pass (security focus when domain=2), without scouts; after `blockers_open`, `review-diff` decides scoped vs full re-review in both skills. Test: BALANCED in full is still refused (`review.py:167-170`).

### WP5 — sliding window, S0
- **R15 [O2]** `state.py step-start <id> [--reset]` (blocking and mutating like `step-done`): the step must exist, not be done, have all `after` done; a second start without `--reset` is refused; sets `in_progress`, `started_at`, `tree_before`; journals `step_started`. A pending question blocks it (exit 4). `close` removes the bindings.
- **R16 [O2]** `steps --ready` lists ready steps **without** `started_at`; `steps --json` adds `in_progress`, `available_slots = max(0, cap.n − in_progress)`, per-step `effective_tier`, `started_at`. `start` and `step-done` leave `started_at` unset, so callers that never use `step-start` see today's output (`tests/test_state_batch.py` unchanged).
- **R17 [O2]** `rr-plan`, `ai/agents/planner.md`, `ai/workers.md`: S0 contract-first (shared interfaces/types/fixtures in `s0`, `after: []`, others `after: ["s0"]`); the sliding-window loop (`steps --json` → `step-start` → spawn with the step named; on any completion `step-done` and refill).

### WP6a — `.ai/project/` 10 → 3
- **R18 [O1]** Templates become `context.md` (Overview, Architecture & Entry Points, Modules & Dependencies, Integrations, Legacy Hotspots, Glossary), `rules.md` (Business Rules, Domain & Operational Invariants), `known-risks.md` (unchanged name/format, so `memory_*.py` and `test_memory_risks.py` stay untouched); `.ai/AGENTS.md:59`, `rr-setup`, the template history (`tools/build-template-history.py`) and goldens follow. `initial-assessment.md` stays written by `rr-setup` step 8 and is untouched by migration.
- **R19 [O1]** `setup.py surveyed()` checks `context.md` first, then falls back to legacy `overview.md`. `update.py` never touches an existing `.ai/project/*.md`; on a legacy layout (`overview.md` present, `context.md` absent) it suppresses `create` rows for `context.md`/`rules.md` and prints one hint naming `/rr-setup --consolidate`. Test: `--apply` on a v3.1.0 tree leaves all ten files, creates neither new file, prints the hint.
- **R20 [O1]** `setup.py consolidate [--apply] [--resume] [--confirm-replace <name>]` (`/rr-setup --consolidate`), dry-run by default. Legacy sources → `context.md`: overview, architecture, modules, dependencies, integrations, legacy, glossary (fixed order; unedited shipped-hash copies omitted and listed); `business-rules.md` → `rules.md`; user text and evidence labels preserved verbatim under section headings. Phases: (1) validate, read-only; (2) copy to `.ai/local/backup/project-<ts>/` + `manifest.json` (`phase: backed_up`, sha256 per file); (3) write `context.md`/`rules.md` via temp + `os.replace`, `phase: written`; (4) unlink a legacy file only if its sha256 still equals the manifest, else keep and report; `phase: done`. A target that already exists and is no shipped copy is shown as `replace?`; without a confirmation `--apply` exits 3 `TARGET_EXISTS` and writes nothing. `--confirm-replace` is the human's, like `--confirm-delete`: the original is copied into the backup first (decided by ikakarov on 2026-12-16). Whether there is anything to do is read from the layout, never from a manifest.
  - **Stops halfway:** crash in 1 touches nothing; in 2 `.ai/project/` is untouched and a partial backup dir is kept; in 3 originals and backup are intact; in 4 new files are complete, originals are in the backup, `--resume` finishes the unlinks.
  - **Runs twice:** after `done` a rerun prints `already consolidated; nothing to do`, exit 0, no files, no new backup; after a crash `--apply` refuses (exit 3 `PARTIAL_CONSOLIDATION`) without overwriting, and `--resume` completes from the manifest and is a no-op after `done`.
  - **Never touches:** `known-risks.md`, `initial-assessment.md`, any other file under `.ai/project/`, any symlink there (refused, exit 3), existing backups, anything outside `.ai/project/` and the new backup dir; refuses with a task in flight (exit 3 `TASK_IN_FLIGHT`).

### WP6b — dedup and dead files (separate refactoring task, C3)
- **R21 [O1]** Remove unreferenced shared files: `ai/agents/{context,release,risk,security}.md`, `ai/templates/*.md` (6), shrinking `SHARED_SET` (`skills/project-update/rr_update/paths.py:68-79`) 27 → 17 and updating `test_shared_tree.py`, the install golden `riskrails/ai (27 files)`, `READERS` in `test_doc_texts.py`, history blobs retained. Each file is first re-grepped for live callers.
- **R22 [O1]** Single source of truth for `## QUESTIONS_NEEDED`, the untrusted-data lines, reviewer↔`ai-reviewer`, discovery↔`ai-discovery`, and the budget/dialog/verdict prose repeated across `rr-*` skills; `agents/*.tmpl` stay self-contained for Codex rendering. Ceilings (decided by ikakarov on 2026-12-16, replacing ≤2501 lines): what a guarded task loads (`skills/{rr-plan,rr-build,rr-review,rr-ship}/SKILL.md`) ≤32000 bytes, baseline 37976; what a batch task loads (`skills/{rr-plan,rr-build-all,rr-review,rr-ship}/SKILL.md`, `ai/workers.md`, `ai/agents/implementer.md`) ≤40000, baseline 47079; all of `skills/rr-*/SKILL.md`, `ai/`, `agents/*.tmpl` ≤166630; enforced by a test in `tests/test_instruction_budget.py`; every pinned phrase and the `AI_HOME` loop keep passing.

## Design

```mermaid
flowchart TD
    Plan["rr-plan: S0 plus per-step tier"] --> Ready["steps --ready / --json"]
    Ready --> Start["step-start id"]
    Start --> Brief["spawn names the step; SubagentStart binds and adds worker-brief"]
    Brief --> Worker["worker FAST or BALANCED, bound by agent_id"]
    Worker --> Guard["scope.py per-step scope"]
    Worker --> Done["step-done, refill slots"]
    Done --> Ready
    Done --> Verify["verify --scope all"]
    Verify --> Pre["pre-review, 0 tokens"]
    Pre --> Rev["guarded: parallel BALANCED / full: one STRONG"]
    Rev --> Diff["review-diff, incremental re-review"]
    Diff --> Ship["rr-ship"]
```

**Layers** (`tests/fixtures/state/partition.json`, strictly downward, no new classes; run `tools/state-partition.py --write` with the fixture in the step's files): `fs` L0 gains `read_task_doc`/`write_task_doc` (files or DB `doc_get`/`doc_put`); `journal` L2 gains event `pre_review`; `task` L3 gains `STEP_TIERS`, `dispatchable_steps`, `tier` parsing/defaults; `steps` L7 gains `cmd_step_start`, extended `cmd_steps`/`step-done`; new `brief` L7 (`cmd_worker_brief`) and `prereview` L7 (`cmd_pre_review`, `cmd_review_diff`) import only layers below 7 — `prereview` must not import `review` (same layer), so it parses finding paths from the stored report with its own regex; `cli` L9 registers the four commands.

**Hot path of the guard.** Without an `agent_id` nothing is added. With one, a `Bash` call costs a substring test and an edit costs one small file read. No subprocess.

**Binding** lives in `.ai/state/agent-<agent_id>.json`, a file in both storage modes: ignored by git through `.ai/state/*.json`, removed by `close`, and void for any other `task_id`.

**Rejected alternatives.**

| Area | Rejected | Why |
|---|---|---|
| WP1 | inline whole `task.md`/`plan.md` per worker; brief files under `.ai/state/briefs/` | mutable text breaks the cache prefix; new disk state and DB sync |
| WP2 | env `RR_STEP_ID`; a marker in the worktree's git dir | measured 2026-12-16: a hook sees neither for an in-session worker |
| WP3 | infer FAST from globs; allow `tier: STRONG` per step | misclassifies policy/spec text; breaks the ≥3-parallel rule |
| WP4 | three BALANCED reviewers instead of STRONG in full; new `sensors.py` subcommands | contradicts `review-economy.md:209`, behaviour 2; breaks `TestSensorsSurface` |
| WP5 | make `ready_steps` skip `in_progress`; a worktree manager in `state.py` | breaks `test_state_batch.py`; crosses the C5 git boundary |
| WP6 | auto-migrate in `--update`; an `{{INCLUDE}}` preprocessor for skills | violates KEPT and user edits; premature abstraction (`coding.md:12`) |

Overall: *minimal* (text only) misses O3; *clean* (schema 8, worktree manager) breaks goldens and migrations; **pragmatic** (additive schema-7 fields, two layer-7 modules, opt-in migration, dedup as its own task) is chosen.

## Interfaces

| Command | Flags | Exit |
|---|---|---|
| `state.py worker-brief` | `--step <id>`, `--json` | 0; 1 no task/unknown step |
| `state.py step-start <id>` | `--reset` | 0; 1 invalid/unmet/started; 4 pending question |
| `state.py steps` | `--ready`, `--json` (extended) | 0; 1 no task |
| `state.py pre-review` | `--json` | 0 no RED; 2 any RED; 1 no task |
| `state.py review-diff` | `--json`, `--max-bytes N` | 0; 1 no task/bad value |
| `setup.py consolidate` | `--root`, `--apply`, `--resume`, `--confirm-replace` | 0; 2 usage; 3 `TASK_IN_FLIGHT`/symlink/`PARTIAL_CONSOLIDATION` |

- Plan-file step: `{"id":"s1","files":[…],"tests":[…],"after":["s0"],"tier":"FAST"}`; stored with `tier`, `started_at` (null by default).
- `steps --json` adds `in_progress`, `available_slots`, per-step `effective_tier`.
- `worker-brief --json`: `{task_id, step_id, effective_tier, prefix_sha256, prefix, suffix}`.
- Binding file `.ai/state/agent-<agent_id>.json`, mode 0600: `{"task_id": …, "step_id": …}`.
- Ledger row: `| lint clean on <tree[:9]> | pre-review (<cmd>) | CONFIRMED | pre-review |` (outcomes CONFIRMED, RED, EXISTING, NOT_APPLICABLE, UNAVAILABLE).
- `review-diff --json`: `{mode, from_tree, to_tree, files, open_findings, outside_finding_areas, reason, truncated, diff}`.
- Manifest `.ai/local/backup/project-<ts>/manifest.json`: `{schema:1, created_at, phase, files:{<name>:{sha256, edited, target}}}`.

**Who reads what.** `worker-brief`: the SubagentStart hook and, through it, the worker model; JSON parsers. Scope deny text: the harness (parser) and the worker. Binding files: `step_bind.py`, `scope.py` and `close` only. Ledger rows: the reviewers and the session. Consolidation output and manifest: the human and `--resume`. Skills/`ai/`/agents: session and subagent models, `render-codex-agents.py`, `test_antigravity_runtime.py`.

**Tests and goldens that pin each change.** WP1/3/4/5: `tests/test_state_layout.py`, `tests/fixtures/state/partition.json`, `tests/test_state_batch.py`, `tests/test_ai_task_state.py` (incl. `TestSensorsSurface`), `tests/test_state_review.py`, `tests/test_state_gate.py`, `tests/test_storage_texts.py`; new `tests/test_worker_brief.py`, `tests/test_prereview.py`. WP2: `tests/test_guard_characterization.py` (`golden.txt`, DB twins, `TestTimed`), `tests/test_guard_differential.py`, `tests/test_ai_scope_guard.py`, `tests/test_antigravity_hooks.py`. WP6a: `tests/test_setup.py`, `tests/test_skills_surface.py`, `tests/test_scaffold_idempotency.py`, `tests/test_scaffold_differential.py`, `tests/test_regenerate.py`, `tests/test_update_characterization.py` + `tests/fixtures/update/goldens/*.txt`, `tests/test_project_update.py`, `tests/test_instruction_budget.py`, `tests/test_memory_risks.py`. WP6b: `tests/test_shared_tree.py`, `tests/test_doc_texts.py`, `tests/test_skills_surface.py`, `tests/test_antigravity_runtime.py`, `tests/test_codex_agent_render.py`, `tests/test_install_dry_run.py` + `tests/fixtures/install/non-tty.golden`.

## Policy conformance

- Constitution C1: the guard path without an `agent_id`, `known-risks.md` and unmigrated ten-file projects behave as today. C2: characterization suites pin the baselines before edits. C3: WP6b (dedup, deletions) is its own task, after the feature work. C4: WP2 makes step scope mechanical. C5: no agent commits, merges or approves. C6: weighed by effect on user projects, see concerns 2.
- `.ai/policies/safety.md`: backup before move, backups never deleted, symlinks refused, evidence labels kept. `coding.md`: pure core + edge shell, no class added, error messages say what/expected/found/way out. `testing.md`/`verification.md`: three test scopes, `lint_command` pylint stays 10.00/10. `weight.md`/`weight.project.json`: modes below. `security.md`, `toolbox.md`: no new secret/path exposure; `worker-brief` reads only project files under byte caps.
- `ai/policies/review-economy.md` and `model-routing.md`: STRONG kept in full (`:209`), parallel agents ≤ BALANCED when ≥3, CONFIRMED ledger rows inherited, FAST escalates only upward.
- `CLAUDE.md`/`AGENTS.md` (project rules for hooks/skills/`rr_state/`): partition fixture regenerated, template history rebuilt, update goldens re-recorded, behaviour declarations below. No ADRs exist (`docs/sdlc/adr/` absent). Skills' descriptions were read; none overrides the above.

## Flagged concerns

1. **C3 split.** WP6b must run as a separate refactoring task after WP1–WP6a; the R22 ceilings are measured on the final surface. Mixing it with features would violate C3.
2. **Mode/behaviour declarations.** WP2 only adds denies (a bound worker outside its step, an unbound subagent during a wave): behaviour 1. WP6a (new templates, `update.py` hint, `--consolidate` migration) and WP6b (shrinks `SHARED_SET` that `project-update` installs) are install/migration changes, behaviour 2 each (`AGENTS.md:55`, `CLAUDE.md:35`). WP1/3/4/5: behaviour 1 (new checks/commands), re-record goldens as needed.
3. **Guard latency/differential.** `scope.py` must stay byte-identical to the frozen shell guard on every case without an `agent_id` and ≤25 ms median; any `git` subprocess on the primary path is forbidden (R7, R8).
4. **`TestSensorsSurface`.** New review commands live in `rr_state/prereview.py`; `sensors.py` gains no subcommand or banned name.
5. **`steps --ready` compatibility.** Seven tests in `tests/test_state_batch.py` expect the auto-started step to remain listed; hence `started_at` (set only by `step-start`) rather than filtering on `in_progress`.
6. **Worker identity (decided 2026-12-16).** The binding rests on the runtime's `agent_id`, confirmed live in Claude Code 2.1.348 and Codex 0.177.4; Antigravity is not measured and keeps the task-wide scope. The guard is a backstop against mistakes, not a boundary (`safety.md` threat model). A worker in a separate worktree is not fenced.
7. **Pinning churn.** WP6a/6b touch literals pinned in `test_doc_texts.py`, `test_skills_surface.py:215-216,251-252`, `test_shared_tree.py` (27-file list), `test_setup.py`, and the update/install goldens; every plan row touching them must list those tests and goldens in its files.
8. **Stale reference.** `ai/workers.md:44` and `rr_state/verify.py:83` still point commands at `testing.md`, while `testing.md:93-96` moves them to `verification.md`; the managed blocks of `CLAUDE.md`/`AGENTS.md` repeat it. Not part of this task; record as a risk. `CLAUDE.md` and `AGENTS.md` otherwise agree (differences: Codex `apply_patch` sentence, empty skeleton headings).
9. **`lint_command` is parsed but never run** today (`sensors.py:208,211-212`); `pre-review` is the first runner, so a project's lint config may surface failures that were never gated. Needs a timeout (≤600 s) and the `none`/unavailable semantics of R12. **Decided 2026-12-16:** only failures in the task's own files block, and lint can run over the changed files alone (R12).
10. **Assumption left open by the intent:** no measured baseline of token spend exists; O1 is verified by line counts, prefix equality and the absence of reviewer calls on RED pre-review, not by a token metric. **Decided 2026-12-16:** a baseline from the local records is in the plan; it indicates, it does not prove.