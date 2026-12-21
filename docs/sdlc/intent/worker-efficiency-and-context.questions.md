# Questions — worker-efficiency-and-context
<!-- Written by state.py. Answer with `state.py answer Q1=B`, or fill the [Answer]: lines and run
     `state.py questions --sync`. Do not edit the questions themselves. -->

## Q1. Workers for worker-efficiency-and-context? Up to 4 parallel light-model workers (BALANCED writes code, FAST reads) do the work; every decision stays with this session.
asked: 2026-12-16T12:25:41Z · stage: intent · by: choice ask
key: workers
A. Workers for the whole task
B. Current model for the whole task
C. Ask me at every stage
D. Workers for the whole task, and make it this project's default
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-16T12:26:19Z

## Q2. Deep research before the intent of worker-efficiency-and-context? Up to 4 parallel FAST readers; this session writes the conclusions.
asked: 2026-12-16T12:25:41Z · stage: intent · by: choice ask
key: research.intent
A. Run deep research for this stage
B. Skip it
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-16T12:26:19Z

## Q3. Primary measurable outcome for multi-step/worker optimization?
asked: 2026-12-16T12:26:20Z · stage: intent
A. Balanced across all three axes: lower subagent token cost (shared cache prefix, FAST steps, 0-token pre-review, incremental re-review, leaner instructions), faster wall-clock (sliding window, parallel review, worktrees), and strict per-step isolation (RR_STEP_ID) (recommended)
B. Cost and context first: token cost and .ai/project + skills/ai reduction are primary; sliding window and worktrees secondary
C. Speed and isolation first: DAG sliding window, parallel review, RR_STEP_ID and worktrees are primary; instruction shrinking minimal
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-16T12:26:25Z

## Q4. How should RR_STEP_ID per-step scope enforcement work in hooks/guard/scope.py across runtimes?
asked: 2026-12-16T12:26:20Z · stage: intent
A. Env RR_STEP_ID + automatic linked-worktree marker fallback: a valid active step enforces its files+tests and forbids sibling steps' exclusive files; unknown/done step fails closed (deny); unset falls back to the task union (golden byte-identical) (recommended)
B. Env RR_STEP_ID only (no worktree marker fallback): valid narrows to the step, unknown/done fails closed, unset falls back to the task union
C. Strict per-step everywhere: refuse edits without RR_STEP_ID on any multi-step task, even in the main session
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-16T12:26:25Z

## Q5. Where should per-step tier (FAST/BALANCED) be declared and how should retries behave?
asked: 2026-12-16T12:26:20Z · stage: intent
A. Optional tier field (FAST|BALANCED) per step in --plan-file and state.steps (default BALANCED or batch.tier); FAST for mechanical steps with one-shot automatic fallback to BALANCED on BLOCKED/NEEDS_CONTEXT/red tests; STRONG/EXPERT refused at >=3 parallel (recommended)
B. Optional tier field per step + heuristic default in /rr-plan (docs/tests/small mechanical steps default to FAST), no automatic retry escalation
C. No new field in state.steps; prose guidance only in ai/workers.md and /rr-plan
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-16T12:26:25Z

## Q6. How should parallel BALANCED review interact with review-economy.md:209 and the full-mode STRONG requirement?
asked: 2026-12-16T12:26:20Z · stage: intent
A. Preserve STRONG in full/full_irreversible: guarded/light use 2-3 parallel BALANCED dimension reviewers (counted as 1 pass); in full, 0-token pre-review + optional BALANCED dimension scouts fill review-ledger.md before one STRONG pass (recommended)
B. Parallel BALANCED reviewers replace STRONG in full when domain<2 and reversibility<2 (revises review-economy.md:209 and review.py, behaviour=2)
C. Parallel BALANCED everywhere including full; STRONG only for --focus security and full_irreversible (behaviour=2)
D. Parallel BALANCED in guarded; in full pass 1 stays STRONG while the incremental re-review after a fix runs at BALANCED (except security/domain=2 BLOCKER)
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-16T12:26:25Z

## Q7. How should 0-token pre-review and incremental re-review work?
asked: 2026-12-16T12:26:20Z · stage: intent
A. New 0-token state.py pre-review (lint_command, typecheck_command, diff/scope, tests_weakened; CONFIRMED/RED rows in review-ledger.md) + state.py review-diff (review.tree to current tree), enabling incremental re-review in /rr-review and /rr-build-all unless the fix touches files outside the finding areas (recommended)
B. pre-review as a hard gate blocking reviewer dispatch on red lint/typecheck; incremental re-review always replaces the full re-review in /rr-build-all
C. Minimal state.py wrapper for lint/typecheck + diff without touching sensors.py; /rr-build-all keeps its full pass on multi-file fix batches
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-16T12:26:25Z

## Q8. How deep should DAG sliding window, S0 contract-first and optional git worktree support go?
asked: 2026-12-16T12:26:20Z · stage: intent
A. state.py step-start <id> + steps --ready excluding started steps (sliding window up to cap.n) + S0 contract-first rule in /rr-plan and ai/workers.md + optional per-step git worktree with linked_root generalized for Claude/Codex and a merge-back/cleanup workflow in workers.md (recommended)
B. Full state.py worktree create/merge/clean lifecycle + step-start + sliding window + S0 + linked_root for all runtimes
C. Sliding window (step-start + steps --ready) and S0 contract-first only; git worktree out of scope
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-16T12:26:25Z

## Q9. Which file layout and migration strategy should .ai/project/ consolidation (10 -> 2-3 files) use?
asked: 2026-12-16T12:26:20Z · stage: intent
A. 2 files for new setups (overview.md keeping the setup sentinel + known-risks.md); existing projects' 10 files stay KEPT with optional consolidation (recommended)
B. 3 files for new setups (overview.md + known-risks.md + initial-assessment.md); existing projects stay KEPT
C. 3 new filenames (context.md, rules.md, known-risks.md), replacing the setup.py sentinel (with overview.md fallback) and adding opt-in migration of legacy files
X. Other — answer as `X: <text>`
[Answer]: C — by ikakarov via picker at 2026-12-16T12:26:25Z

## Q10. What level of instruction deduplication and dead-file cleanup should apply to skills/ and ai/?
asked: 2026-12-16T12:26:20Z · stage: intent
A. In-place deduplication to a single source of truth (QUESTIONS_NEEDED, untrusted-data, reviewer/ai-reviewer, budget/dialog blocks; keep the AI_HOME loop in each skill) + remove unreferenced ai/agents/{context,release,risk,security}.md and ai/templates/*.md, updating SHARED_SET and goldens; target >=30% fewer lines (recommended)
B. Deduplicate content only, keeping all 27 ai/ filenames and SHARED_SET unchanged
C. Aggressive rewrite: delete unreferenced ai/ files + extract the AI_HOME loop into an external helper script + rewrite skills/ and ai/
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-16T12:26:25Z

## Q11. Confirm the exact 3 filenames under .ai/project/ and the migration trigger for existing repos:
asked: 2026-12-16T12:26:20Z · stage: intent
A. context.md (overview+architecture+modules+dependencies+integrations+legacy+glossary) + rules.md (business-rules+invariants) + known-risks.md (preserves memory_*); opt-in migration via /rr-setup --consolidate, originals backed up to .ai/local/backup/project-<ts>/, edited files never deleted without backup (recommended)
B. Same 3 names, auto-consolidated during /rr-setup --update --apply with backup in .ai/local/backup/
C. system.md + rules.md + known-risks.md with opt-in migration and backup
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-16T12:26:25Z

## Q12. Deep research before the spec of worker-efficiency-and-context? Up to 4 parallel FAST readers; this session writes the conclusions.
asked: 2026-12-16T12:26:25Z · stage: intent · by: choice ask
key: research.spec
A. Run deep research for this stage
B. Skip it
X. Other — answer as `X: <text>`
[Answer]: B — by ikakarov via picker at 2026-12-16T12:26:33Z

## Q13. Deep research before the plan of worker-efficiency-and-context? Up to 4 parallel haiku readers; this session writes the conclusions.
asked: 2026-12-16T15:01:48Z · stage: intent · by: choice ask
key: research.plan
A. Run deep research for this stage
B. Skip it
X. Other — answer as `X: <text>`
[Answer]: B — by ikakarov via picker at 2026-12-16T15:02:05Z

## Q14. Which model designs worker-efficiency-and-context? The architect agent runs on gpt-6.3-astra (the plan's strongest) or on gpt-6.2-sol (STRONG).
asked: 2026-12-21T10:59:40Z · stage: intent · by: choice ask
key: architect
A. The strongest model for this task
B. The STRONG model for this task
C. The strongest model for this task, and make it this project's default
X. Other — answer as `X: <text>`
[Answer]: C — by ikakarov via picker at 2026-12-21T11:00:32Z
