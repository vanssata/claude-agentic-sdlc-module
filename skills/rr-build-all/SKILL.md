---
name: rr-build-all
description: Run a whole programme plan as one task with parallel workers and fixers, verification and repeated review. Use on "/rr-build-all", "run the whole plan", "all points in one task", "sdlc-lite" or "batch build".
argument-hint: "[<path to docs/sdlc/plans/<slug>.md>] | --resume"
---

# /rr-build-all $ARGUMENTS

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

1. Map agent rows in **Order of work** to steps `{"id", "files", "tests", "after"}`.
   Use row files, named tests and dependencies (*Consumes*, stated or implied).
   Leave refactorings for separate tasks and say so (C3). A human row is a barrier:
   every later step depends on all earlier steps. Ask its question per point 3.
2. Follow `/rr-plan` "A task" on the union of files. Start with:

   ```bash
   $STATE start --goal "<the plan's title>" --workflow feature --files "<every file of every step>" \
     --tests "<every test>" [--declare …] --plan-file /path/steps.json \
     --batch --by "<the human's name>" --why "/rr-build-all docs/sdlc/plans/<slug>.md" \
     [--from-topic <slug>] [--mode <higher> --by "<name>"]
   ```

   `--from-topic <slug>` imports intent/spec picks (workers, research, architect),
   not simplify (asked at `/rr-ship` §0). Batch authorizes workers without another question.
   Dependencies must exist and be acyclic. Shared files serialize automatically.
   Use the accepted programme plan as the full-mode written plan.
   With `batch.default` true the flag is implied (`--no-batch` opts out).
   Copy `$AI_HOME/skills/project-init/templates/lessons.md` to
   `docs/sdlc/specs/<slug>.lessons.md` and include it in the task's own `--files`.
3. As soon as all steps before a human row finish, before dispatch:
   `$STATE ask "G1 is yours: <what>" --option "A: done" --option "B: not yet" --recommend A`.
   Stop until answered. Pending questions block `step-start`, `step-done` and `close`
   (exit 4) even if `steps --ready` answers. Continue with `/rr-build-all --resume`.

## 3. Implement, in a sliding window

Read `"$AI_HOME/riskrails/ai-path" workers.md`, section **Waves**, and follow it. Nothing ready and
nothing in progress: §4.
Follow the adaptive `dispatch` and `replan` checks there before each launch
and after failures. This command grants batch worker permission.

## 4. Tests once, failures fixed as one parallel batch

After the last wave, `$STATE step-done <id> && $STATE verify --scope all`. Then read
`"$AI_HOME/riskrails/ai-path" workers.md`, section **Fixers**, and follow it. Green: §5. Exit 6
`SUITE_BUDGET` — past `batch.max_suite_runs` — is the human's run. **Stop.**

## 5. Review, findings fixed as one parallel batch, again until it passes

Follow `/rr-review` §§1–4 for tier, brief, ledger, verbatim verdict and risk handling.
Run `$STATE pre-review` first, fix the RED items inside the diff once and rerun.
Include EXISTING and WARNING lines. For each fix batch group in-scope findings
by file, one parallel fixer per group within the worker limit.

- **pass** → §6.
- **pass_with_findings** → fix HIGHs, then `$STATE verify --scope all --after-fix "H1,H2: …"`
  and `$STATE review --closes "H1,H2"` → §6. Each MEDIUM and LOW gets `memory risk add`
  for every verdict. Only a BLOCKER, HIGH or regression permits an after-fix run.
- **blockers_open** → fix all BLOCKERs and HIGHs together, verify as above (red: §4),
  then repeat §5. `$STATE review-diff` decides a scoped (incremental) or a full pass.

Number the fixer brief: (1) write the test that pins the finding,
(2) run it, put its failing line in RESULT as `failing_before:`,
(3) fix the code, (4) run it green. A RESULT without `failing_before:` goes back (C2).
Follow `/rr-review` §4 for `DISPUTED: <evidence>`. A disputed in-scope BLOCKER always reaches the human.

Exit 6 REVIEW_BUDGET at `batch.review_rounds_max`: stop per `/rr-review` §1.
After a human `review --unlimited` each further pass is full.
SUITE_BUDGET follows §4.

## 6. Ship

First add the totals row to the lessons file, ranked by cost. Then `/rr-ship` — `close` measures the two facts and, in full mode, asks the human to approve,
exactly as for any task; for a documents-only change since the green suite, `/rr-ship` §0 (the
Simplify question) first, then
`$STATE verify --scope step --files "<doc_tests>" && $STATE verify --scope e2e && $STATE close`. Suggest `/clear` after it.

## Switching

- Standard: anyone may raise rigor with `$STATE batch off --by "<name>" --why "<why>"`.
  Count prior runs against standard budgets (two passes spent: next verdict is the human's).
  Session implements remaining steps via `/rr-build`, `/rr-review`, `/rr-ship`.
- Mid-task batch lowers rigor: only the human in their terminal runs
  `python3 <AI_HOME>/skills/ai-task/state.py --root <project> batch on --by "<name>"`.
  Never use a tool call (APPROVAL_REFUSED).
- `/rr-setup --update` adds batch policy in `.ai/policies/weight.json`.
  Only humans change it, outside tasks.

## Rules

Keep the weighted mode or raise it. Guard, facts, gate and three nevers stand.
For `batch.parallel` ≥3, start refuses `batch.tier` above BALANCED.
The session alone writes conclusions and state, including steps, runs and verdicts.
Fix in batches. Never weaken tests. Record unrelated problems without fixing them.
