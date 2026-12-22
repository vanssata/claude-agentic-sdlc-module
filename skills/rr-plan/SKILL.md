---
name: rr-plan
description: Plan a spec into a programme or weigh and start one task before editing. Use on "/rr-plan", "plan this", "plan the implementation", "make the plan from the spec", or when /rr-build finds no task.
argument-hint: <task in one sentence> | <path to docs/sdlc/specs/<slug>.md>
---

# /rr-plan $ARGUMENTS

Plan, never edit: this skill reads code and writes a plan, and the first edit
belongs to `/rr-build`. Resolve the install root once:

```bash
for AI_HOME in "${ANTIGRAVITY_PLUGIN_ROOT:-}" "${CODEX_THREAD_ID:+${CODEX_HOME:-$HOME/.codex}}" "${CLAUDE_CONFIG_DIR:-$HOME/.claude}" "${CODEX_HOME:-$HOME/.codex}" "${GEMINI_HOME:-$HOME/.gemini}/config/plugins/riskrails" "${ANTIGRAVITY_HOME:-$HOME/.gemini/antigravity-cli}/plugins/riskrails" "$PWD/.agents/plugins/riskrails"; do
  [ -n "$AI_HOME" ] || continue
  case "$AI_HOME" in "${CLAUDE_CONFIG_DIR:-$HOME/.claude}"|"${CODEX_HOME:-$HOME/.codex}") [ -z "${ANTIGRAVITY_CLI:-}${ANTIGRAVITY_CONVERSATION_ID:-}${GEMINI_CLI:-}" ] || continue ;; esac
  [ -d "$AI_HOME/skills/rr-plan" ] && break
done
# In the native Google plugin, use "$AI_HOME/scripts/ai-path" wherever this skill calls "$AI_HOME/riskrails/ai-path".
STATE="python3 $AI_HOME/skills/ai-task/state.py"
```

**Google Antigravity.** For the roles below, use native subagents with the
bundled contracts under `$AI_HOME`. Antigravity selects models. Use `ai/agents/discovery.md` for discovery and `ai/agents/planner.md` for the architect. Keep design separate from implementation.

Read `docs/sdlc/constitution.md`, cite applicable C<n> or note its absence.
Check `$STATE status`. Finish or abandon any current task before starting another.

## A spec → the programme plan

For a spec (default newest `docs/sdlc/specs/*.md`):

1. Missing constitution? Run `/rr-setup`. Have the human resolve or explicitly
   accept each unresolved **Flagged concern** before planning.
2. Use `docs/sdlc/plans/TEMPLATE.md` or, by default,
   `$AI_HOME/skills/project-init/templates/plan.md`. If `docs/sdlc/plans/<slug>.md`
   already exists, revise it instead of copying the template over it.
3. **Files that change** and **Order of work**: map requirements with `grep -n`
   (use Explore if several calls miss). For each command, refusal or text a row changes,
   run `grep -rl '<fixed phrase>' tests/ tests/fixtures/` and put every hit into that row's files.
   Name the function and the place the text is printed. Each working step is about
   one commit. Give each row its files and *Consumes* dependencies. Each row becomes
   a task unless the developer or `batch.default` selects `/rr-build-all` (one step per row).
4. **Risks**: check callers, migrations, config and other environments. Mark the
   riskiest step and consider splitting or moving it earlier. **Proof** maps each R<n>
   to a command or test. Include **Rollback**, **Review focus** (likely uncovered inputs
   and their tests) and **Global constraints** copied verbatim into each implementer brief.
   Allow one correction round and suggest `plan: <title>`.

## A task → weight, mode, plan, start

**1. Classify** and explain feature, bugfix, refactoring, hotfix or investigation
(`"$AI_HOME/riskrails/ai-path" using-riskrails.md`, `workflows.md#<kind>`).
Keep refactoring separate from features.

**2. Confirm files** with `grep -n`. Use open risks, residual findings and decisions
from `$STATE recall --files "<a>,<b>" --goal "<the goal>"` in scoring and planning.

```bash
$STATE weight --files "<a>,<b>" --goal "<one sentence>" \
  --declare behaviour=<0-2>:"<evidence>" --declare novelty=<0-2>:"<evidence>" --declare domain=<0-2>:"<evidence>"
```

Score effects on project decisions. Scope, reversibility, coverage and hints are measured.
Unknown scores 1. Declarations require evidence and cannot lower hints
(`.ai/policies/weight.json`, mirrored in `weight.md`).

**3. Use the resulting mode.** Raise with `start --mode <m> --by "<name>"`.
Only the human lowers it by terminal or dialog pick.

- Light: proceed with 1–5 inline lines (files, test, rollback).
- Guarded: plan mode, numbered steps with files and tests.
- Full: also write down invariants, risks and rollback. Use an architect for open design.

After weighing in an initialized project run `$STATE choice session` and relay
pending picker answers as in `/rr-build`. For guarded and full, before plan mode,
run `$STATE choice ask --kind research --stage plan [--topic <slug>]` and resolve the dialog.
Claude Code: `EnterPlanMode` or request Shift+Tab or `/plan`. Codex: ask for `/plan` in one
line. Otherwise use a read-only message accepted through the question. Claim only observed modes.
Research on: follow `ai/workers.md` §Research.

With measured scores run `$STATE choice ask --kind architect --stage plan --mode <mode> --novelty <score> [--topic <slug> --work <step>]`.
Follow /rr-spec §§2,4 for ARCHITECT_RUN, conflicts, CHOICE_ASK, dispatch and completion
after saving (stage plan, same work key). CHOICE_UNRECORDED: offer ARCHITECT_MODEL
A on, B off, C on plus project default. Name both models. Equal means STRONG, no ask.
Record `start --choice architect=on|off`. For C show the human
`python3 "$AI_HOME/skills/rr-setup/setup.py" workers --set architect=on --root <project>`
before start or after close only.

Start bugfixes with a failing test (C2), untested legacy changes with characterization.
Give a one-line rollback (usually `git revert`). Prefer at most eight steps to reduce handoffs.

**4. Resolve all dependencies** in conversation or via `$STATE ask --topic <slug> …`
and `$STATE answer --topic <slug> …` per `/rr-spec`. Never accept open **(blocking)**
questions. In guarded/full submit the draft with `ExitPlanMode`, mentioning that acceptance
also switches to the chosen permission mode. Revise rejected plans. Start only after acceptance.

**5. Start** and arm the scope guard:

```bash
$STATE start --goal "<one sentence>" --workflow <kind> --files "<a>,<b>" \
  --tests "<t>" [--declare …] [--plan-file /path/steps.json] [--mode <m> --by "<name>"]
```

Include all step files and task tests (bugfix: failing test). Light needs no steps.
Guarded/full `--plan-file` takes `[{"id":"s1","files":[...],"tests":[...]}]`.
Store the approved plan with `--plan-doc <path>` (full: ExitPlanMode path or `-` if none).
Use `--from-topic <slug>` for recorded intent/spec picks and every programme row.
Without a topic, pass CHOICE_UNRECORDED picker answers as `--choice workers=<on|off|every>`.

`--batch --by "<name>"` or `--no-batch` overrides `weight.json` batch.default.
Omitted `after` means previous step (batch: none). Explicit `"after": []` declares
independence. Shared files always serialize. S0, contract first: put shared types,
interfaces or fixtures in independent `s0`, consumers get `"after": ["s0"]` for parallel
work. Omit s0 without shared contracts. Use FAST for mechanical steps (rename, move,
regeneration, copying planned text) via `"tier": "FAST"`, or BALANCED. Default is the
batch tier. STRONG and EXPERT are refused.

Continue with `/rr-build` now or next session.
