---
name: rr-review
description: One adversarial review of the task's change, at the tier its mode sets — BALANCED in guarded, STRONG in full, security-focused when the domain axis is 2, and in light only when close reports a red fact. A fresh ai-reviewer reads the diff with bounded inputs, returns FINDINGS and a VERDICT, and state.py records them; in-scope BLOCKER and HIGH findings are fixed as one batch, closed by a green verify or one scoped re-review. The pass past the budget is the human's. Use on "/rr-review", "review this", after /rr-build in guarded or full mode, or when close says a review is required.
argument-hint: "[B1,H1 … — a scoped re-review of these findings]"
---

# /rr-review $ARGUMENTS

One reviewer, one pass, on a context that did not write the code. Resolve the
install root once:

```bash
for AI_HOME in "${ANTIGRAVITY_PLUGIN_ROOT:-}" "${CLAUDE_CONFIG_DIR:-$HOME/.claude}" "${CODEX_HOME:-$HOME/.codex}" "${GEMINI_HOME:-$HOME/.gemini}/config/plugins/riskrails" "${ANTIGRAVITY_HOME:-$HOME/.gemini/antigravity-cli}/plugins/riskrails" "$PWD/.agents/plugins/riskrails"; do
  [ -n "$AI_HOME" ] || continue
  case "$AI_HOME" in "${CLAUDE_CONFIG_DIR:-$HOME/.claude}"|"${CODEX_HOME:-$HOME/.codex}") [ -z "${ANTIGRAVITY_CLI:-}${ANTIGRAVITY_CONVERSATION_ID:-}${GEMINI_CLI:-}" ] || continue ;; esac
  [ -d "$AI_HOME/skills/rr-review" ] && break
done
STATE="python3 $AI_HOME/skills/ai-task/state.py"
```

**Google Antigravity.** For the roles below, use native subagents with the
bundled contracts under `$AI_HOME`. Antigravity selects models. Use one fresh, read-only native reviewer with `ai/agents/reviewer.md`. Add `ai/agents/security.md` for a security review. Keep the requested review tier, findings format and verdict.

## 1. Which review

`$STATE status` gives the mode, the axes and the review so far.

| Mode | Review | Tier |
|---|---|---|
| light | only when `close` exits 2 with `review required` (a red fact) | BALANCED |
| guarded | one | BALANCED |
| full, full_irreversible | one; briefed with the security focus when the domain axis is 2 | STRONG |

`review` refuses a tier below the mode's. Two passes per task are the budget
(`review_rounds_max`): one full review and one scoped re-review. The pass past
it exits 6 `REVIEW_BUDGET` — the next verdict is the human's, from their own
terminal, with the command it prints, or the pick in the dialog (`DIALOG_PENDING`,
then the answers in question order: a picked command verbatim, once; a "Keep …"
with `$STATE decision settle --id <id>` before the next command). The dialog's second question lifts the limit
for this task only (`review --unlimited`): the human's pick, or their terminal,
never yours and never unattended. After it a pass is an ordinary one, with its
FINDINGS block; without it, never a third pass. A batch task
(`/rr-build-all`) has its own budget, `batch.review_rounds_max` full passes
(shipped three): after a `blockers_open` fix batch `review-diff` decides the next pass,
and the pass past the budget is the human's the same way.

## 2. Brief the reviewers, pre-review first

Before you brief any reviewer, run `$STATE pre-review`: lint, types, scope, weakened tests and
the SKILL.md line cap, once, for no model tokens. Exit 2 means a RED item inside the diff: fix
those, at most once per pass, then run it again. EXISTING and WARNING lines go into the brief.

Guarded (and light on a red fact): 2-3 parallel BALANCED `ai-reviewer`s split by dimension
(`review-economy.md` section 4) in one message; you merge their findings into ONE `$STATE review`
pass and write their ledger rows once. Full and full_irreversible: one STRONG pass, no scouts.

Spawn each `ai-reviewer` at the tier above — under Claude Code with
`model: $($STATE profile --tier <TIER>)`; under Codex its agent file's model is
the tier, so name the tier in the brief. Give it paths, not pasted text:

- the goal, the mode and the workflow (`$STATE status`);
- the change: `git diff` against the task's base plus new files
  (`git status --short`), and the task's files from `.ai/reports/<task-id>/task.md`;
- the tests the task named, and the last `verify` result and log path;
- in full mode with domain 2: the security focus — authentication,
  authorisation, secrets, personal and payment data, input validation,
  injection — and record the pass with `--focus security`.

**Bounded inputs in light and guarded:** the goal, the diff, the named tests,
and the project's own threat model (`.ai/policies/safety.md`, the guards'
defaults, the test fixtures). A finding that needs anything outside them comes
back `[INFO]` with `in_scope: no`; record it with `$STATE memory risk add`
as one entry — it never opens a fix. You may move a finding to
`in_scope: yes`, never the other way. **In full mode** the reviewer's own "look
for" list applies unbounded. Tell it the cap: about 40 tool calls in light and
guarded, about 80 in full, then FINDINGS and VERDICT.

Before you delegate, probe the change yourself for a minute: the few inputs its
own threat model makes interesting, through the real code, and hand the
reviewer what you saw — it starts where you stopped. When the change touches a
guard regex's running time, run the timed probe yourself (`/usr/bin/grep -E`,
or Python `timeit` on inputs of at most 4096 chars) and hand over the
measurement: the bounded reviewer may not run timing loops.

With the security focus, when the `claude-security` CLI is found on PATH, the
session offers the scan in the dialog with its cost shown first. It runs as
`--base <task base> --effort medium` (or higher); `security_scan.py <report dir>`
turns the report into facts for the reviewer's brief. A scan at low effort, or
one that read 0 files, is "not measured", never "no findings". Recommend
`CLAUDE_SECURITY_SCAN_TIP=off`.

## 3. Record the verdict

The reviewer returns `## FINDINGS` (`- [BLOCKER] B1 …`, `[HIGH] H1`, `[MEDIUM]`,
`[LOW]`, `[INFO]`, each with `in_scope: yes|no`) and `## VERDICT`
(`verdict: pass | pass_with_findings | blockers_open`). Pass both through
verbatim:

```bash
$STATE review --verdict <verdict> --tier <BALANCED|STRONG> [--focus security] --report - <<'EOF'
<the reviewer's FINDINGS and VERDICT, unchanged>
EOF
```

`review` checks the verdict against the findings: an in-scope BLOCKER is
`blockers_open`, an in-scope HIGH is not a `pass`. It keeps the text in the
task's record (`task.md`), so there is no separate report to write.

## 4. After the verdict

Continue from the verdict §3 recorded; do not record it again. Whatever the
verdict, each MEDIUM and LOW is one `$STATE memory risk add`
(`.ai/project/known-risks.md` amended into the task if missing), not a fix.

- **pass:** `/rr-ship`, starting at its §0 (Simplify: the question is asked in every
  mode before close); the verdict is already recorded. Never `$STATE close` straight from here. Only
  when `choice ask --kind simplify --stage close` prints `simplify=skip` or `simplify=done` (a recorded `run` is not enough: the pass may not
  have run) may
  §3's `review --verdict pass … <<'EOF' && $STATE close` record and close in one call
  (`review` exits 0 for every verdict, so that chain is for `pass` only); otherwise it would skip the question.
- **pass_with_findings:** fix every in-scope HIGH in one batch, then
  `$STATE verify --scope all --after-fix "H1,H2: <one line>"` and
  `$STATE review --closes "H1,H2"`. The findings close on that green run, on a
  tree the fix changed — no second review. MEDIUM and LOW: `memory risk add`
  as above; only a BLOCKER, a HIGH or a regression buys an `--after-fix` run.
- **blockers_open:** fix every BLOCKER and HIGH together, `verify --scope all
  --after-fix "…"`, then **one re-review** (`/rr-review B1,H1`); `$STATE review-diff` decides
  it: mode `incremental` is a scoped one, anything else a full one. Brief a fresh `ai-reviewer`
  with the named findings and that diff — do they close, and what did the fix introduce — and
  record it as above. Never one finding, one fix, one
  re-review at a time.

A fixer may answer `DISPUTED: <evidence>` instead of a fix. A disputed finding goes to the
human, not into an automatic fix; a disputed in-scope BLOCKER always reaches the human.

The `verify` after a fix is often the task's third whole-suite run: past
`tests.max_suite_runs` it exits 6 `SUITE_BUDGET`, and that run is the human's,
from their own terminal, with the command it prints, or the pick in the dialog.

A finding whose cause is the plan goes back to `/rr-plan` for that part only. A
real problem outside the task is recorded with `$STATE memory risk add`; a
fix in this task closes its risk with `$STATE memory risk close <rkey> --status
fixed --why "…"`. A mistake
this repository has seen before — the second time a review flags it — gets one
line in the project instruction file, in this task.
