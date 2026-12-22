---
name: rr-build
description: Resume or start one task under .ai/ via /rr-plan. Edit within scope, run step tests and verify, then hand off by mode. Use on "/rr-build", "do it", "continue" or "resume the task".
argument-hint: "[what you want done] | --resume"
---

# /rr-build $ARGUMENTS

You keep your own context small; who implements is the workers choice (§2). The same
under Claude Code and Codex; resolve the install root once:

```bash
for AI_HOME in "${ANTIGRAVITY_PLUGIN_ROOT:-}" "${CODEX_THREAD_ID:+${CODEX_HOME:-$HOME/.codex}}" "${CLAUDE_CONFIG_DIR:-$HOME/.claude}" "${CODEX_HOME:-$HOME/.codex}" "${GEMINI_HOME:-$HOME/.gemini}/config/plugins/riskrails" "${ANTIGRAVITY_HOME:-$HOME/.gemini/antigravity-cli}/plugins/riskrails" "$PWD/.agents/plugins/riskrails"; do
  [ -n "$AI_HOME" ] || continue
  case "$AI_HOME" in "${CLAUDE_CONFIG_DIR:-$HOME/.claude}"|"${CODEX_HOME:-$HOME/.codex}") [ -z "${ANTIGRAVITY_CLI:-}${ANTIGRAVITY_CONVERSATION_ID:-}${GEMINI_CLI:-}" ] || continue ;; esac
  [ -d "$AI_HOME/skills/rr-build" ] && break
done
# In the native Google plugin, use "$AI_HOME/scripts/ai-path" wherever this skill calls "$AI_HOME/riskrails/ai-path".
STATE="python3 $AI_HOME/skills/ai-task/state.py"
```

**Google Antigravity.** For the roles below, use native subagents with the
bundled contracts under `$AI_HOME`. Antigravity selects models. Use `ai/agents/implementer.md` for workers and `ai/agents/tester.md` for test analysis. Preserve file ownership and the worker limit.

Shared policies resolve through `"$AI_HOME/riskrails/ai-path" <path>`: a
project file at the same path under `.ai/` wins. Read `policies/safety.md` and
`using-riskrails.md` once per session.

## 1. Resume or start

```bash
$STATE handoff --print
```

- **No task in flight:** run `$STATE weight --goal "<goal>" --files "<paths>"`
  with the applicable declarations first. For light work give an inline plan,
  no plan document and no workers, research or architect questions. Use three
  calls after weighing, `start → verify --scope all → close`. Register the same
  files, tests and declarations, implement locally and follow any refusal or
  mode increase. For guarded or full, run `/rr-plan $ARGUMENTS` with that score.
- **`$STATE status` prints `old surface`:** the task was started before this
  plugin; the new commands refuse it and this skill cannot finish it. Say so and
  let the human decide whether to finish it with the version that started it,
  or to drop it.
- **A task in flight:** the handoff is the cheapest way back in — mode, step,
  files, decisions, pending questions, the resume point, in at most thirty lines.
  Trust it over a compaction summary; it is rendered from the state. If
  `$ARGUMENTS` asks for something else, run `$STATE start --check-stale` first.
  If still fresh, say what is in flight and ask whether to finish it or drop
  it with `$STATE close --abandon`. Never discard it silently.
  On `TASK_STALE`, present the Stale task dialog. Run the exact park pick once,
  then run /rr-plan for the new request (or retry its start) and show the parked dirty paths. For Resume it,
  settle and resume the existing task. For Keep and stop, settle and stop.
  Without a dialog the human parks in their terminal. Only they restore with
  `$STATE unpark --id <id>` when no task is active.
  A handoff line `Batch: on` means the task runs the loop of `/rr-build-all` —
  its own budgets — continue there.
- **`Handed to <the other runtime>`:** every state change exits 7 until that
  runtime resumes it. Say where to resume; take it back with
  `$STATE handoff --to <this runtime>` only when asked. `Handed to <this
  runtime>`: resume at its resume point.

`$STATE status` prints the same in twenty lines whenever you need it.

## 2. Edit, inside the task

Before the first edit, recall what the record already holds about the task's
files — open risks, residual findings, decisions and why, within a token budget,
read-only: `$STATE recall --files "<the task's files>" --goal "<the goal>"` (`memory show <id>` for
one task in full).

Outside the light route, run `$STATE choice session` before resolving who implements.
On `SESSION_CHOICES_ASK`, send the printed questions to the picker. Keep each
ID and option order. For Claude retain IDs locally and pass `multiSelect: false`
without the ID. Relay only actual picks with
`$STATE answer --session --via picker <id>=A <id>=B` (A first, B second).
Repeat only for remaining questions. Never supply `--by` or infer an answer.
If the picker is unavailable or dismissed, run `$STATE choice session --defer`.
On `SESSION_CHOICES_TASK` resolve existing picks and use the per-task questions
for anything unanswered. Do not retry the picker in this session. To forget the
preferences on request run `$STATE choice session --reset`. A commit preference
never authorizes a command. Resolve the effective build choice, including overrides:

```bash
$STATE choice ask --kind workers --stage build
```

`off` — you implement, in this session. `on` — `"$AI_HOME/riskrails/ai-path" workers.md`, sections
**Waves** and then **Fixers** for a red suite: the standard budgets stay, the session still calls
`state.py`. `CHOICE_ASK` means a question is pending: the human answers it, then go on.
For adaptive dispatch follow **Waves** before each launch and after failures,
including session, pause and replan decisions.

The scope guard refuses an edit to a file the task does
not name. That refusal is the plan being enforced, not an obstacle:

```
SCOPE_CHANGE_REQUIRED — say which file and why, then widen the task in place:
$STATE start --amend --files "+<path>" --why "<why the task needs it>"
```

The amendment is journaled; the task is not re-planned. One step not yet done widens with
`start --amend --step <id> [--files "+a"] [--tests "+t"] [--after "+s9"] --why "…"`. A file that belongs to
a different change is not amended in — it is recorded with `$STATE memory risk
add --title … --where "file:line" --label RISK --what …` (in files mode that
writes `.ai/project/known-risks.md`) and left for its own task.

Production behaviour is the source of truth: code that looks wrong may be
load-bearing. Change only what the task asked for; a refactoring never rides
along with a feature (`workflows.md#refactoring`).

## 3. Each step's own tests

After each piece of work run **only its own tests**, to the end, and fix their
failures there:

```bash
$STATE verify --scope step --files "<its tests>"
```

Never the full suite mid-edit, never e2e. **A bugfix shows its test failing
before the fix** (C2):

```bash
$STATE verify --scope step --files "<the new test>" --expect fail   # must bite
```

`expected fail: … it bites` is the proof; "does not bite yet" means the test
does not reproduce the bug — fix the test, not the code.

A task with steps (guarded or full, from the plan) closes each one:

```bash
$STATE step-done <step-id>
```

It measures what the step changed. Exit 6 `SCOPE_CHANGE_REQUIRED` names the
files outside the task and the `start --amend` that widens it. A step still open
at `close` is finished by `close`.

## 4. Verify once, to the end

After the last edit (after the last step: `$STATE step-done <id> && $STATE verify --scope all`):

```bash
$STATE verify --scope all
$STATE verify --scope all --e2e not-applicable "<why the change reaches no e2e flow>"
```

It runs `verify_command` from `.ai/policies/verification.md` with no fail-fast,
then — when the suite is green and the mode runs e2e — `e2e_command`, each to
the end, with the log under `.ai/state/logs/<task>/`. Exit 0 is green and
needs no agent to interpret. If the Verification block is empty, take the
command from the project instruction file or CI, say so, and ask the human to
write it into `testing.md` — it is theirs.

**Red: fix as one batch.** Read the log by path — `grep -n` for the failures,
`tail`, or `log-reader` (FAST) for a long one; never the log into this session. In a
database storage mode there is no path: `$STATE storage export --task <task> --log <name> --grep <regex>`.
Classify **every** failure first: new regression, existing failure, environment.
Fix all new regressions together, then run once more, naming what the batch
fixed:

```bash
$STATE verify --scope all --after-fix "<n> regressions: <one line each>"
```

- An existing failure is recorded with `$STATE memory risk add`, not fixed.
- An environment failure gets one more run, not a code change.
- Never edit a test to make it pass.
- Whole-suite limit: `tests.max_suite_runs` (default two), or `batch.max_suite_runs`
  for batch. Exit 6 `SUITE_BUDGET`: stop. The human runs the printed command in
  their terminal or picks it through `/rr-ship` §2.

`verify` re-scores reversibility and domain from the diff. A `re-score:` line
can raise the mode; the `next:` it prints is the path from here. A mode never
drops during a task.

## 5. Questions — only real blockers

The plan collected the questions. During the build only these stop you: a guard
refusal you cannot answer with `--amend`, a re-score to reversibility or domain
2, or a plan assumption the code proves false. Then:

```bash
$STATE ask "<one line>" --option "A: <text>" --option "B: <text>" \
  --recommend A --context "<file:line>"
$STATE ask --batch /path/questions.json   # a subagent's QUESTIONS_NEEDED, as a JSON list
```

The batch is `[{"question": "…", "options": [{"key": "A", "text": "…"}, …],
"recommend": "A", "context": "file:line"}]` — a QUESTIONS_NEEDED option
`"A: text"` becomes `{"key": "A", "text": "text"}`.

Option keys are single letters, A first, at least two; `--recommend` marks the
one you would pick. If `ask` printed `DIALOG_PENDING`, follow `/rr-ship` §2. With no
decision pending (a free question-tool call is denied while one is), put the
question through the question tool and record the pick with
`$STATE answer Q1=B --via picker`. Otherwise **stop** and show the questions: while one is pending,
`step-done` and `close` exit 4. The human answers in the conversation — record
it with `$STATE answer Q1=B Q2=X:"free text"` or `--prose "1B 2A"` — or fills the
`[Answer]:` line in `.ai/reports/<task-id>/task.md` §Questions; that file stays the
record (in a database storage mode there is no file: `questions --sync` is refused and the
human answers in the dialog or with `answer`). Never edit that file, and never answer on the human's behalf.

## 6. Hand over by mode

| Mode | Next |
|---|---|
| light | `/rr-ship` — `close` decides from the two facts whether a review is owed |
| guarded | Check `$STATE status --json`. If `next_action` says `review waived`, use `/rr-ship`. Otherwise run `/rr-review` (BALANCED), then `/rr-ship`. Close rechecks eligibility. |
| full | `/rr-review` (one pass, STRONG), then `/rr-ship`, which asks the human |

## Debugging

- Reproduce before fixing: first a command that can show red; no such command, no fix yet.
- Then 3 to 5 ranked hypotheses, each falsifiable, each with the observation that would refute it.
  Test the likeliest first.
- Debug logs carry one tag (`DEBUG-<task>`) and are removed before step-done.
- After three failed fixes, stop and question the design or the assumption; do not patch a fourth time.

## Keeping context small

- `grep -n`, then read the ranges that matched. A large file or a log goes to a
  FAST reader — `Explore` for code, `log-reader` for output — which returns
  `file:line` excerpts, never the file. A reader that must judge (where a
  behaviour really lives, whether two paths are coupled) is `ai-discovery` on
  BALANCED.
- Do not rediscover what `.ai/project/` records; if it is wrong, fix that file
  in this task.
- Between steps your context holds the goal, the mode, the current step and the
  last verdict. Everything else is on disk: `task.md`, the handoff, the logs.
- Tools and MCP servers the task does not need stay off.

## Rules

- No commit, push, merge or deploy. The task ends at `/rr-ship`, and approval is
  the human's.
- A refusal from a guard or from `state.py` names the way out; follow it, never
  reword the command to get past it.
- Failures are fixed in batches; one red test never restarts the task.
- Problems found outside the task are written down, not fixed.
