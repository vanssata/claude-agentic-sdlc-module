---
name: rr-review
description: Run an adversarial review after /rr-build, on "review this", or when close requires it. Record findings, fix in-scope blockers and highs together and check remediation.
argument-hint: "[B1,H1 … — a scoped re-review of these findings]"
---

# /rr-review $ARGUMENTS

Use fresh reviewers who did not implement the change. Resolve the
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
bundled contracts under `$AI_HOME`. Antigravity selects models. Use one fresh, read-only native reviewer with `ai/agents/reviewer.md`. For a security review, follow its `## Security` section. Keep the requested review tier, findings format and verdict.

## 1. Which review

`$STATE status` gives the mode, the axes and the review so far.

| Mode | Review | Tier |
|---|---|---|
| light | only when `close` exits 2 with `review required` (a red fact) | BALANCED |
| guarded | one | BALANCED |
| full, full_irreversible | one; briefed with the security focus when the domain axis is 2 | STRONG |

Never go below that tier. Standard `review_rounds_max`: one full pass and one
re-review. Batch uses `batch.review_rounds_max` (three by default).
Exit 6 REVIEW_BUDGET: stop and show open findings. The human supplies the next verdict
in their terminal or through `/rr-ship` §2 (DIALOG_PENDING). Only their pick on the dialog's second question
or their terminal command `review --unlimited` permits further ordinary passes with FINDINGS
for this task. Never lift it unattended.

## 2. Brief the reviewers, pre-review first

Before you brief any reviewer, run `$STATE pre-review` (lint, types, scope,
weakened tests, skill line cap). Exit 2 means a RED item inside the diff:
fix once per pass and rerun. EXISTING and WARNING lines go into the brief.

Guarded and light on red: launch 2-3 parallel BALANCED `ai-reviewer`s split by dimension
(`review-economy.md` §4) in one message. Then you merge their findings into ONE `$STATE review`
pass and write their ledger rows once. Full/full_irreversible: one STRONG pass without scouts.

First spend a minute probing likely inputs through real code. For guard regex timing
measure with `/usr/bin/grep -E` or Python timeit (≤4096 characters). Give reviewers
your observations and measurements. Bounded reviewers cannot run timing loops.

Claude Code uses `model: $($STATE profile --tier <TIER>)`. Codex uses the agent
file's model, so name the tier in the brief. Supply paths:

- Goal, mode and workflow from `$STATE status`, task files from `.ai/reports/<task-id>/task.md`,
  `git diff` against task base plus new files (`git status --short`), named tests,
  last verify result and log path.
- Light/guarded: restrict to goal, diff, named tests and project threat model
  (`.ai/policies/safety.md`, guard defaults, fixtures). Outside inputs yield
  [INFO] with `in_scope: no` and one `$STATE memory risk add`, never a fix.
  You may promote to in_scope: yes, never demote. Full uses the whole checklist.
  Allow about 40 tool calls in light/guarded, 80 in full, then FINDINGS and VERDICT.
- Full domain 2: security focus (authentication, authorisation, secrets, personal
  and payment data, validation, injection). Record with `--focus security`.
  When the `claude-security` CLI is found on PATH, offer the scan via dialog with cost shown first.
  Use `--base <task base> --effort medium` or higher and feed `security_scan.py <report dir>`
  facts into the brief. A low-effort or zero-file scan is "not measured", never "no findings". Recommend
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

Only in-scope findings decide: any BLOCKER requires blockers_open,
otherwise any HIGH requires pass_with_findings, else pass. The task record
holds the report. Never record a verdict twice.

## 4. After the verdict

- **pass:** start `/rr-ship` §0 in every mode. Only if `choice ask --kind simplify --stage close`
  prints `simplify=skip` or `simplify=done` (run alone is insufficient) may §3 use
  `review --verdict pass … <<'EOF' && $STATE close` for `pass` only. All verdicts exit 0.
- **pass_with_findings:** fix all in-scope HIGHs together. Record each MEDIUM and LOW
  with `memory risk add` for every verdict (amend in `.ai/project/known-risks.md` if needed).
  Only a BLOCKER, HIGH or regression permits `--after-fix`. Run
  `$STATE verify --scope all --after-fix "H1,H2: <one line>"`, then on a changed green
  tree `$STATE review --closes "H1,H2"` without another pass. Proceed to ship.
- **blockers_open:** fix in-scope BLOCKERs and HIGHs together, verify as above,
  then one fresh re-review (`/rr-review B1,H1`). `$STATE review-diff` decides the pass:
  mode `incremental` is a scoped one, otherwise full. Give the named findings and diff.
  Check closure and new defects, then record per §3. Batch follows `/rr-build-all` §5.

Escalate `DISPUTED: <evidence>` without automatic repair. A disputed in-scope BLOCKER always reaches the human.
Suite limits follow `/rr-build` §4.
Return only faulty plan sections to `/rr-plan`. Record unrelated problems with
`$STATE memory risk add`, close fixed risks with `$STATE memory risk close <rkey> --status fixed --why "…"`.
On the second review flag for the same mistake add one line to the project instruction file now.
