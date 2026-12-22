---
name: rr-ship
description: Close a task after /rr-build or /rr-review, request full-mode approval and suggest the commit. Use on "/rr-ship", "close the task", "ship it" or "ready for approval".
argument-hint: "[--abandon]"
---

# /rr-ship $ARGUMENTS

Resolve the install root once:

```bash
for AI_HOME in "${ANTIGRAVITY_PLUGIN_ROOT:-}" "${CLAUDE_CONFIG_DIR:-$HOME/.claude}" "${CODEX_HOME:-$HOME/.codex}" "${GEMINI_HOME:-$HOME/.gemini}/config/plugins/riskrails" "${ANTIGRAVITY_HOME:-$HOME/.gemini/antigravity-cli}/plugins/riskrails" "$PWD/.agents/plugins/riskrails"; do
  [ -n "$AI_HOME" ] || continue
  case "$AI_HOME" in "${CLAUDE_CONFIG_DIR:-$HOME/.claude}"|"${CODEX_HOME:-$HOME/.codex}") [ -z "${ANTIGRAVITY_CLI:-}${ANTIGRAVITY_CONVERSATION_ID:-}${GEMINI_CLI:-}" ] || continue ;; esac
  [ -d "$AI_HOME/skills/rr-ship" ] && break
done
STATE="python3 $AI_HOME/skills/ai-task/state.py"
```

**Google Antigravity.** For the roles below, use native subagents with the
bundled contracts under `$AI_HOME`. Antigravity selects models. Use `ai/agents/simplifier.md` for simplification. Human approvals, commits and pushes run in a separate terminal.

`--abandon` drops the task: `$STATE close --abandon` archives it without the
checks. Say what was left unfinished, and stop.

## 0. Simplify

In every mode, after review and the last green verify, run `$STATE choice session`.
Handle remaining picker questions as in `/rr-build`, then resolve Simplify.
An offer preference gives no approval or permission to commit.

```bash
$STATE choice ask --kind simplify --stage close
```

With `simplify: off` the result is `simplify=skip`. CHOICE_ASK blocks verify and
close (exit 4) until the human answers. Skip → §1. For Run:

1. Claude Code: Skill tool `/simplify` (four agents). Otherwise including Codex:
   one BALANCED agent with `agents/simplifier.md`, task files and `git diff <base>`.
2. Check `git status --short`. Revert only this pass's own out-of-scope edits.
3. Run `$STATE verify --scope all` once. This is the only check after review.
   Stop on SUITE_BUDGET per `/rr-build` §4.
4. `$STATE choice set simplify=done --by "<name>" --why "<why>"`, then §1.

Resume by asking again, including after a budget stop. For `simplify=run` follow
the second line: "has not started" means steps 1–4, "was already started" means
3–4 only. The original tree, name and route stay recorded.

## 1. Close

Check §3 paths. Stage new task files only if authorized.
Set `command="git commit -m '…' -- <files>"` per §3.
Run `$STATE close --commit-command "$command"`. Retry unchanged.
For unstaged new files or invalid labels (one printable line, max 400
characters), use `$STATE close` and suggest manually. After `closed`
send the dialog for `offer` or `ask`. For `never` suggest only.

| Exit | Means | Do |
|---|---|---|
| 0, `closed` | archived: `task.md` holds the changes and the verdict | §3 |
| 0, `ready for approval` | full mode: the gate is requested | §2 |
| 2 `review required` whose text holds `only documents changed since run …` (read this row first) | a green suite, then documents only | `$STATE verify --scope step --files "<doc_tests>" && $STATE verify --scope e2e && $STATE close --commit-command "$command"` (same exceptions) |
| 2 `review required`, any other reason | light with a red fact, or guarded/full without its review | `/rr-review` |
| 2 `verify required` | e2e owed, or not on this tree | `$STATE verify --scope all` (or `--scope e2e`, or `--e2e not-applicable "<why>"`) |
| 4 | a question is pending | show it; §4 |
| 5 `APPROVAL_REFUSED` | rejected, and nothing changed since | address the rejection, `verify --scope all`, close again |

Before approval show `tests_weakened` and `not proven:` (e2e omitted, deleted
or heavily cut tests, untested paths). These are advisory. Verify again after edits.

## 2. The human's approval (full mode)

Check whether `close` printed a terminal approval command.
Before either dialog or terminal approval, show §3's summary, the review's
`READ FIRST` lines, the open findings, the rollback, and that command **verbatim**
if present (absolute quoted paths, no shell variables).
Then present any pending dialog unchanged and wait for the human.
Only their terminal or an exact dialog pick allows approval.
Never work around the stdin or path guard. An external launcher with
`AI_UNATTENDED=1` journals `unattended: true` as an audit mark.
For full_irreversible only the human's terminal works: they name every detected
operation in their own words with `--confirm "<what it does, naming DROP …>"`.

Approval covers only the presented tree. After edits the human rejects with
`reject --by "<name>" --why "the tree changed"`. Any rejection is journaled.
Address it before closing again. Once approved, repeat §1 to archive.

**Dialog protocol** (`.ai/policies/dialog.json` enabled): on `DIALOG_PENDING D<n>`
send exactly the printed JSON to AskUserQuestion (`$STATE decision show --json`
reprints it). Process answers in order. Run picked commands verbatim, once,
checked against the pick. For each decline, "Keep …" or non-command choice use
`$STATE decision settle --id D<n>` before continuing.
If unavailable, `$STATE decision fallback --id D<n> --why "…"` prints terminal
commands. Inspect picks with `$STATE consent [audit]`. Reject expired or changed picks.
For an explicit push use `$STATE decision open --kind commit --command "git push <remote> <branch>"`.

## 3. The commit message

Use `$STATE commit-message` for the body from task.md (`--task-id <id>` after close).
Keep it separate from the exact one-line command. Check invariants, rollback
(`git revert <commit>` and remaining steps) and risks by rkey.

Include `.ai/reports/<task-id>/` and in packages mode `.ai/memory/` only where
`git check-ignore -q <path>` exits 1 per path. Ignored by default, these are
shared in files-shared-full or after `state.py memory enable --share git`.
Packages pre-push then requires them. Never merge or deploy. Commit, push
and approval require the human's exact pick (§2).

## 4. Pending questions

Exit 4 blocks close until the human answers. Follow `/rr-build` §5.

## 5. After

Relay `NEXT:` after close. Start a new thread for the next task.
