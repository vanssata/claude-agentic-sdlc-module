---
name: rr-ship
description: Close the task — state.py close measures the two facts (a green whole-suite verify on the tree as it is now; every changed file inside the task's files), applies the mode table and either archives the task or, in full mode, requests the human's approval and prints the exact approve command for their own terminal. Writes the commit message body and suggests the commit; never merges or deploys, and commits, pushes or approves only as the command the human picked in the dialog, verbatim, once. Use on "/rr-ship", "close the task", "ship it", "ready for approval", after /rr-build or /rr-review.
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

In every mode, before close, after the review and the last green verify:

```bash
$STATE choice ask --kind simplify --stage close
```

With `simplify: off` in the project settings it prints `simplify=skip` and asks nothing. `CHOICE_ASK` means a question is pending: it blocks `verify` and `close`
(exit 4), so the human answers it first. **Skip** goes straight to §1. **Run:**

1. Under Claude Code call `/simplify` through the Skill tool (it starts four agents itself).
   Otherwise, or under Codex, start one BALANCED agent briefed from `agents/simplifier.md` with
   the task's files and the base for `git diff <base>`.
2. `git status --short` against the task's files: revert only the simplify pass's own edits to
   files outside them, never the task's work.
3. `$STATE verify --scope all`, once.
4. `$STATE choice set simplify=done --by "<name>" --why "<why>"`. Then §1.

The edits land after the review, so the suite is the only check on them. A spent suite budget
(`SUITE_BUDGET`, exit 6) is the human's run, as in `/rr-build` §4; stop there.

**Resume.** Asking again after a stop (also after `SUITE_BUDGET`) prints `simplify=run` and a second
line, one of two. The pass "has not started" (no file changed since the pick): run steps 1-4. Or it
"was already started": what remains is `verify --scope all` and `choice set simplify=done`; do not
simplify again. The ask never touches the
recorded tree, name or route of the first pick.

## 1. Close

```bash
$STATE close
```

It finishes an open step, re-scores reversibility and domain from the diff, and
measures the two facts: **(a)** a green whole-suite `verify` on the tree as it is
now; **(b)** every file changed since the task began is inside the task's files.
Then the mode table decides:

| Exit | Means | Do |
|---|---|---|
| 0, `closed` | archived: `task.md` holds the changes and the verdict | §3 |
| 0, `ready for approval` | full mode: the gate is requested | §2 |
| 2 `review required` whose text holds `only documents changed since run …` (read this row first) | a green suite, then documents only | `$STATE verify --scope step --files "<doc_tests>" && $STATE verify --scope e2e && $STATE close` — `close` prints the files comma-joined; use its text |
| 2 `review required`, any other reason | light with a red fact, or guarded/full without its review | `/rr-review` |
| 2 `verify required` | e2e owed, or not on this tree | `$STATE verify --scope all` (or `--scope e2e`, or `--e2e not-applicable "<why>"`) |
| 4 | a question is pending | show it; §4 |
| 5 `APPROVAL_REFUSED` | rejected, and nothing changed since | address the rejection, `verify --scope all`, close again |

`close` also prints `tests_weakened` and `not proven:` lines, what a green result does not prove (e2e not run, test files deleted or heavily cut, untested paths the reviewer named); the human reads them before approving, and they never refuse the close.

An edit after `verify` moves the tree: fact (a) goes red and `close` says so.
Run `verify --scope all` once more rather than arguing with it.

## 2. The human's approval (full mode)

`close` prints the facts and the command, with absolute paths:

```
approve in your own terminal, then run close again:
  python3 /home/…/skills/ai-task/state.py --root /path/to/project approve --by "<name>"
```

Show the human the summary (§3), the review's `READ FIRST` lines, the open
findings, the rollback, and that command **verbatim** — paths absolute and quoted, because they paste it into
their own shell, where `$AI_HOME` is not set. Then **stop**.

- **You approve only through the dialog.** With `.ai/policies/dialog.json`
  `enabled: true`, `close` offers the `approve` command in the runtime's dialog;
  once the human picks it, run exactly that command, verbatim and once. With the
  switch off, or no pick, you cannot approve: `approve` refuses without a terminal
  on stdin or `AI_UNATTENDED` in its own environment — neither of which a tool
  call from this session has — and the path guard denies it. Never try another
  route.
- **full_irreversible:** the command carries
  `--confirm "<what it does, naming DROP …>"`; the human names every operation
  the re-score found, in their own words.
- The approval covers the tree `close` presented. An edit after it means the
  human rejects (`reject --by "<name>" --why "the tree changed"`) and the next
  `close` asks again.
- An unattended launcher that exports `AI_UNATTENDED=1` approves as an audit
  mark (`unattended: true` in the journal), not as a quieter gate.

When the human says they approved: `$STATE close` again archives the task. A
rejection is theirs too (`reject --by … --why …`); the reason is journaled, and
the work changes before the next `close`.

**When the dialog is on** (`.ai/policies/dialog.json`), `close` prints
`DIALOG_PENDING D<n>` and a JSON instead of the terminal command:

- Call the dialog tool (AskUserQuestion) with exactly that JSON — `$STATE decision
  show --json` prints it again. Then run the command the human picked,
  **verbatim, once**; `approve` checks it against the pick, and
  `full_irreversible` stays in the terminal.
- "Not now", a decline or any choice: `$STATE decision settle --id D<n>`.
- A commit after the task: `$STATE decision open --kind commit --command "git
  commit -m '…' -- <files>" [--command "git push <remote> <branch>"]`.
- The dialog cannot be used: `$STATE decision fallback --id D<n> --why "…"`
  prints the terminal commands. `$STATE consent [audit]` lists the picks.

## 3. The commit message

Write the body from `.ai/reports/<task-id>/task.md` — no new opinion:

- what changed, and what was deliberately left as it was;
- the verification command and its result (suite and e2e);
- the review verdict, with any finding left open and why;
- the rollback: `git revert <commit>`, plus anything a revert does not undo;
- open risks: the ones this task recorded or closed with `state.py memory risk
  add|close`, by rkey (`state.py memory risks` lists them).

Suggest the commit command for the human to run: `git add` of the task's files,
plus `.ai/reports/<task-id>/` (in packages mode also `.ai/memory/`) only where git
does not ignore it — `git check-ignore -q <path>`, one path at a time, exits 1.
Both are ignored by default, and `git add` of an ignored path fails. They are
shared in the `files-shared-full` storage mode or after `state.py memory enable
--share git`; then, in packages mode, the pre-push check refuses a closed task
without them. Then `git commit` with that body. You never merge or deploy; you commit, push or
approve only as the command the human picked in the dialog (§2), verbatim, once.

## 4. Pending questions

A pending question blocks `close` (exit 4). The human answers in the
conversation — record it with `$STATE answer Q1=B` or `--prose "1B"` — or fills
the `[Answer]:` line in `.ai/reports/<task-id>/task.md` §Questions themselves, which
is then the record. Never edit that file, never answer for them.

## 5. After

Suggest `/clear` before the next task: what this one needs later is in
`task.md` and the journal, not in the conversation.
