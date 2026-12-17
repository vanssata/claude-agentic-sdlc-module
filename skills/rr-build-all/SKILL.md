---
name: rr-build-all
description: Run a whole programme plan as one task in a repository that has .ai/ — every row of docs/sdlc/plans/<slug>.md becomes a step with its files, tests and dependencies; the ready steps go to parallel implementer subagents on the BALANCED tier, serialized where one depends on another; after the last step the suite runs once to the end, every failure is recorded and fixed by parallel fixers as one batch, then one review at the mode's tier, its findings fixed by parallel fixers as one batch, then tests and the review again until it passes; the pass past the batch budget (three failed reviews) is the human's. Use on "/rr-build-all", "run the whole plan", "all points in one task", "sdlc-lite", "batch build".
argument-hint: "[<path to docs/sdlc/plans/<slug>.md>] | --resume"
---

# /rr-build-all $ARGUMENTS

One task for the whole plan — the loop a developer otherwise runs by hand: implement every
row, test once, fix everything, review, fix everything, again, until the review passes. The
mode (light, guarded, full) is still the weight's; batch only changes who implements, how
failures are fixed, and how many rounds run before the human. Resolve the install root once:

```bash
for AI_HOME in "${ANTIGRAVITY_PLUGIN_ROOT:-}" "${CLAUDE_CONFIG_DIR:-$HOME/.claude}" "${CODEX_HOME:-$HOME/.codex}" "${GEMINI_HOME:-$HOME/.gemini}/config/plugins/riskrails" "${ANTIGRAVITY_HOME:-$HOME/.gemini/antigravity-cli}/plugins/riskrails" "$PWD/.agents/plugins/riskrails"; do
  [ -n "$AI_HOME" ] || continue
  case "$AI_HOME" in "${CLAUDE_CONFIG_DIR:-$HOME/.claude}"|"${CODEX_HOME:-$HOME/.codex}") [ -z "${ANTIGRAVITY_CLI:-}${ANTIGRAVITY_CONVERSATION_ID:-}${GEMINI_CLI:-}" ] || continue ;; esac
  [ -d "$AI_HOME/skills/rr-build-all" ] && break
done
# In the native Google plugin, use "$AI_HOME/scripts/ai-path" wherever this skill calls "$AI_HOME/riskrails/ai-path".
STATE="python3 $AI_HOME/skills/ai-task/state.py"
```

**Google Antigravity.** For the roles below, use native subagents with the
bundled contracts under `$AI_HOME`. Antigravity selects models. Use `ai/agents/implementer.md` for workers and `ai/agents/tester.md` for test analysis. Preserve file ownership and the worker limit.

Shared files resolve through `"$AI_HOME/riskrails/ai-path" <path>`. Read `policies/safety.md`
and `using-riskrails.md` once per session. Every rule of `/rr-build` holds here: nothing outside
the task's files, no commit, a refusal names the way out and is never reworded around.

## 1. Resume or start

```bash
$STATE handoff --print
```

- **A task in flight whose handoff says `Batch: on`:** continue at its stage — §3 while
  `steps --json` shows a ready or an `in_progress` step (a started step whose worker is lost:
  `step-start <id> --reset`), §4 after the last `step-done`, §5 after a green verify.
- **A task in flight without that line:** it runs the standard way — say so and hand over to
  `/rr-build`. Only the human turns the loop on mid-task (`batch on`, §Switching).
- **No task in flight:** §2.

## 2. The plan → one task

`$ARGUMENTS` is a programme plan (default: the newest `docs/sdlc/plans/*.md`). Its spec's
**Flagged concerns** are resolved or accepted, as `/rr-plan` demands; a plan with an open
blocking question is not started.

1. **Rows → steps.** Every row of **Order of work** that an agent does becomes one step
   `{"id", "files", "tests", "after"}`: the row's files, the tests it names, and in `after` the
   rows it depends on — its *Consumes* line, a stated dependency, or an earlier row it builds
   on. A refactoring row stays its own task (C3): leave it out and say so. A human row (G1, …)
   is not a step: every row after it names in `after` every step before it, so nothing past
   the human row is ready until the rows before it are done — and its question (3.) answered.
2. **Weigh and start** — `/rr-plan`'s "A task" section, on the union of the steps' files, then:

   ```bash
   $STATE start --goal "<the plan's title>" --workflow feature --files "<every file of every step>" \
     --tests "<every test>" [--declare …] --plan-file /path/steps.json \
     --batch --by "<the human's name>" --why "/rr-build-all docs/sdlc/plans/<slug>.md" \
     [--from-topic <slug>] [--mode <higher> --by "<name>"]
   ```

   `--from-topic <slug>` takes the picks (workers, research, architect) the programme's intent or
   spec already recorded, not simplify: that one is asked at `/rr-ship` §0. Asking for this loop is itself the workers choice — it always fans
   out — so there is no workers question here.

   An `after` id must exist and form no cycle; two steps that name one file are ordered by
   `start` itself (`ordered: s4 after s1 (shares …)`), so two implementers never hold one file.
   In full mode the written plan is the programme plan the human already accepted. With
   `batch.default` true in `.ai/policies/weight.json` the flag is implied; `--no-batch` opts out.
   The lessons file: copy `skills/project-init/templates/lessons.md` (under `$AI_HOME`) to
   `docs/sdlc/specs/<slug>.lessons.md`, and put that path in the task's own `--files`.
3. **A human row** becomes a question the moment every step before it is done — asked
   **before** the next step is dispatched:
   `$STATE ask "G1 is yours: <what>" --option "A: done" --option "B: not yet" --recommend A`,
   then **stop**. Never dispatch while a question is pending (`step-start`, `step-done` and `close` exit 4;
   `steps --ready` still answers); `/rr-build-all --resume` goes on once the human answered.

## 3. Implement, in a sliding window

Read `"$AI_HOME/riskrails/ai-path" workers.md`, section **Waves**, and follow it. Nothing ready and
nothing in progress: §4.
When adaptive dispatch is enabled, consume its `dispatch` decision before each
launch and after a failure; this command grants the existing batch worker permission.
For `replan`, follow **Waves** to resolve the recorded failure or premise, then
recheck scope, approvals, budget, unfinished edits and readiness before launch.

## 4. Tests once, failures fixed as one parallel batch

After the last wave, `$STATE step-done <id> && $STATE verify --scope all`. Then read
`"$AI_HOME/riskrails/ai-path" workers.md`, section **Fixers**, and follow it. Green: §5. Exit 6
`SUITE_BUDGET` — past `batch.max_suite_runs` — is the human's run. **Stop.**

## 5. Review, findings fixed as one parallel batch, again until it passes

`$STATE pre-review` first: exit 2, fix the RED items inside the diff once, run it again; EXISTING
and WARNING lines go into the brief. Then one `ai-reviewer` at the mode's tier (guarded: 2-3
parallel by dimension, merged by the session into one pass), briefed as `/rr-review` §2 says: the whole diff since the
task's base, the task's files, the tests, the last verify log; unbounded "look for" in full
mode, the security focus when the domain axis is 2. Record it verbatim:

```bash
$STATE review --verdict <pass|pass_with_findings|blockers_open> --tier <BALANCED|STRONG> \
  [--focus security] --report - <<'EOF'
<the reviewer's FINDINGS and VERDICT, unchanged>
EOF
```

- **pass** → §6.
- **pass_with_findings** → the in-scope HIGHs, grouped by file, one fixer per group in
  parallel; `$STATE verify --scope all --after-fix "H1,H2: …"`; `$STATE review --closes "H1,H2"`
  → §6. MEDIUM and LOW: `memory risk add` as `/rr-review` §4 says, for every verdict; only a
  BLOCKER, a HIGH or a regression buys an `--after-fix` run.
- **blockers_open** → every in-scope BLOCKER and HIGH, grouped by file, one fixer per group in
  parallel; `$STATE verify --scope all --after-fix "B1,H1: …"` (red: §4's batch); then
  **§5 again**: `$STATE review-diff` decides a scoped (incremental) or a full pass — a fix batch
  across many files is usually a new change, which it reports as full.

The fixer brief makes "test first" numbered steps: (1) write the test that pins the finding;
(2) run it, put its failing line in RESULT as `failing_before:`; (3) fix the code; (4) run it
green. A RESULT without `failing_before:` goes back (C2).
A fixer may answer `DISPUTED: <evidence>` instead of a fix: that finding goes to the human, not
into an automatic fix, and a disputed in-scope BLOCKER always reaches the human.

Exit 6 `REVIEW_BUDGET` after `batch.review_rounds_max` passes (shipped 3 — three failed
reviews) — the next verdict is the human's: the pick in the dialog, or the command it prints,
in their own terminal. Show the open findings and **stop**. Only if they lift the review limit
there (`review --unlimited`, this task only) does §5 go on, each pass a full one. A `verify` past its budget inside
this loop is `SUITE_BUDGET`, handled the same way.

## 6. Ship

First add the totals row to the lessons file, ranked by cost. Then `/rr-ship` — `close` measures the two facts and, in full mode, asks the human to approve,
exactly as for any task; for a documents-only change since the green suite, `/rr-ship` §0 (the
Simplify question) first, then
`$STATE verify --scope step --files "<doc_tests>" && $STATE verify --scope e2e && $STATE close`. Suggest `/clear` after it.

## Switching

- **To the standard loop ("full" from here):** `$STATE batch off --by "<name>" --why "<why>"`.
  The standard budgets apply from now, counting what was spent — with two passes behind you,
  the next verdict is already the human's. The session implements the remaining steps itself;
  continue with `/rr-build`, `/rr-review`, `/rr-ship`. Anyone may do this: it raises the rigor.
- **To batch, mid-task:** lowers the rigor — the human's, in their own terminal:
  `python3 <AI_HOME>/skills/ai-task/state.py --root <project> batch on --by "<name>"`. Never
  from a tool call; the refusal (`APPROVAL_REFUSED`) prints that command.
- **The project's default:** `batch.default` in `.ai/policies/weight.json`, beside
  `batch.review_rounds_max`, `batch.max_suite_runs`, `batch.parallel` and `batch.tier`
  (`/rr-setup --update` adds the section). A policy is the human's and is frozen during a task.

## Rules

- The mode is the weight's and only rises; the scope guard, the two facts, the gate and the
  three nevers are untouched by batch.
- Three or more parallel agents run at BALANCED, never above — `start` refuses `batch.tier`
  above it when `batch.parallel` is three or more; one reviewer per pass, at the mode's tier;
  the session writes every conclusion (`model-routing.md`).
- One writer of the state: a subagent never calls `state.py`; this session records every step,
  run and verdict.
- Failures and findings are fixed as batches, never one at a time; a test is never edited to
  make it pass; what is outside the task is written down, not fixed.
- No commit, push, merge or deploy. The task ends at `/rr-ship`; approval is the human's.
