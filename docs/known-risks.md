# Known risks

What version 4.9 knowingly does **not** protect against. Each entry says what
can happen, why it was left that way, what limits the damage and what you
should do. None is a secret. Each was found in a review or a spec, then
accepted or deferred with a written reason in the record named under
**Source**. The project's own open findings, sixty-odd on 2026-10-30, are in
the compact record: `state.py memory risks` lists them.

## The guards are a tripwire, not a sandbox

**Risk.** Every guard rule is a regex over a command line or a path. A process
that wants to get past it can do so: read `.env` through a Python one-liner
the scanner does not recognise, build a command from variables, pipe base64
into a shell, or use a tool that is not on the hook path at all.
**Why it stays.** A real boundary needs an OS-level sandbox. A hook that runs
before a tool call cannot be one. The guards exist to stop the *honest
mistake* — reading `.env` to check a value, editing one file too many.
**Limits.** The scanner catches the common obfuscations: quoted flags,
`--opt=value`, top-level `sh -c` and `eval`, interpreter one-liners that
mention a secret or a control file, and commands over 4 KB that name a guarded
path.
**What to do.** Keep production secrets off the developer machine, turn on
server-side branch protection, and review every diff before merge. Those are
the real backstops.
**Source.** `docs/hooks.md`, "What these guards are, and are not";
`.ai/policies/safety.md`, the threat model.

## Human approval can be forged by a determined process

**Risk.** `state.py approve` refuses to run without a terminal on stdin, and
the path guard refuses it from an agent session. An obfuscated invocation that
gets past the regex and also allocates a pseudo-terminal can still grant the
approval. With the dialog on, the approval is the human's pick in the runtime's
own question tool; the gate records that pick in `.ai/state/consent.jsonl` and
runs the command once — a process that writes the ledger itself is past the
same regex.
**Why it stays.** The same regex limit as above. The check makes self-approval
deliberate and visible, not impossible.
**Limits.** `approve` refuses when no gate was requested, and a changed tree
invalidates an approval. Every approval is journalled with who, when and how
(`via: terminal`, `dialog` or `unattended`); the ledger is write-protected by
the path guard and dropped from the compact record, so the pick id survives
only on the approval it produced.
**What to do.** Read the task's `task.md` §Verdict, or `state.py consent
audit`, before you merge a full-mode change. An approval you do not remember
giving is a finding.
**Source.** WP2 security review; `docs/sdlc/specs/command-choice-dialog.md`
§Open questions; `hooks/guard/paths_human.py`, `hooks/guard/paths_bash.py`,
`hooks/guard/dialog.py`.

## The deletion gate stops an agent's command, not an agent's script

**Risk.** `--confirm-delete` of `update.py` (`--apply`) is refused two ways: the path guard denies an agent `Bash` command
that runs `update.py` with `--apply` and any prefix of `--confirm-delete`, in
every directory; and `update.py` itself refuses the flag (exit 5, `CONFIRM_REFUSED`) whenever an agent-session
marker (`CLAUDECODE`, or Codex's `CODEX_THREAD_ID`, `CODEX_SESSION_ID`,
`CODEX_CI`, `CODEX_SANDBOX`, `CODEX_SANDBOX_NETWORK_DISABLED`,
`CODEX_VERSION`) is in its environment, even with a terminal on stdin. The hook
matches spellings, so a script file written with the Write tool, arguments held
in a variable, command substitution, `xargs`, inline `-c` code that imports
`update.py`, or a renamed copy of it are past it. Each still needs the markers
unset plus a pty, or `AI_UNATTENDED=1`, to pass `update.py`, which is
deliberate, not an honest mistake.
**Why it stays.** The hook sees a command line, not what a file it runs will do.
**Limits.** The record says why the gate passed: the `via` of a deletion in the update's
report is `terminal` or `unattended`. A human
typing through Claude Code's `!` prefix, or in a shell started from an agent
session, is refused too — that shell carries the markers.
**What to do.** Run `--confirm-delete` in a terminal of your own. A `via:
unattended` on a run nobody launched unattended is a finding.
**Source.** WP6 finding F3, `.ai/reports/T-2026-09-27-003/`;
`hooks/guard/paths_human.py`, `skills/project-update/update.py` (the confirm gate).

## `AI_UNATTENDED=1` turns the human gates off

**Risk.** With `AI_UNATTENDED=1` in its environment, any process passes the
human-present check: the approval gate, the dialog gate, the deletion gates of
`update.py`, the human-only `state.py` routes. Those can then approve a task or
delete files with no human at the keyboard.
**Why it stays.** CI jobs, cron and scripted batches have no human to take a
turn. Without the variable they could not run at all.
**Limits.** It never hides. The approval is recorded as `unattended` in the
state and the journal, `migration.json` records `via: unattended` before the
first file is removed, and `/rr-status` names every such
event.
**What to do.** Export it only in the environment of a launcher, never in an
interactive shell, where it silently disables the gates for every session the
shell starts. Check `/rr-status` after an unattended run.
**Source.** `.ai/reports/T-2026-09-21-001/release.md`, "Residual accepted
risk"; `skills/rr-ship/SKILL.md`.

## Three hooks are less protected than the guards

**Risk.** The path guard refuses writes to the guard engine (`hooks/ai-*`,
`hooks/guard/`, `hooks/lib/`), to `runtime-gate.py` and to `skills/ai-task/`
under `.claude/` or `.codex/`. It does **not** protect `context-guard.py`,
`dialog-gate.py` or `cap-large-read.py` by name. An agent could edit those and
so change the compaction snapshot, the session record, what a pick records, or
the read cap.
**Why it stays.** The three guards were frozen first so the characterization
golden could prove the port moved no decision; protection for the rest is an
additive rule of its own.
**Limits.** The installed copies live under `~/.claude` or `~/.codex`, outside
any project, and a change to them shows up in `npx riskrails --dry-run`. On
Codex an edited hook entry loses its trust and stops running until you
re-approve it. `dialog-gate.py` never denies, so editing it cannot lift a rule.
**What to do.** Treat an unexpected diff under `hooks/` like a change to CI
configuration.
**Status.** Open; `ROADMAP.md` §2.
**Source.** WP5 OQ3; `hooks/ai-path-guard-defaults.json`.

## MCP tools pass the git, path and scope checks

**Risk.** An MCP tool (any `mcp__…` tool a project connects) runs through
`ai-guard.py`, but only the decision check reads it. The git consent rule, the
path guard and the scope guard read the built-in tools only
(`hooks/ai-guard.py:35-40`). An MCP server that can write files, run commands,
merge or deploy is not stopped by them.
**Why it stays.** The checks read the payload shape of the built-in tools (a
command line, a file path); an MCP tool's arguments have no fixed shape, and a
project chooses its own servers. The threat model is the one of the first
entry, "The guards are a tripwire, not a sandbox" (`.ai/policies/safety.md`).
**Limits.** `close` still measures every changed file against the task's files,
so a file an MCP tool changed inside the repository shows up at close. While a
decision is open, the decision check holds MCP tools too.
**What to do.** Keep deploy and merge MCP servers off, or read-only, in
projects run under RiskRails.
**Status.** Open; `ROADMAP.md` §2.
**Source.** The 2026-12-17 survey (task
T-2026-12-17-1949-bring-stale-docs-in-line); `hooks/ai-guard.py`,
`settings.common.json`.

## The compaction snapshot runs `git` in the working directory

**Risk.** Before a compaction, `context-guard.py` runs `git branch
--show-current` and `git status --short` in the session's directory. A hostile
repository can make those calls run its own code through its local git
configuration (`core.fsmonitor`, for example).
**Why it stays.** It is the same exposure as any shell prompt that shows the git
branch.
**Limits.** Only under Claude Code, only on compaction, with your own user
rights. It gives no more than opening the repository in a git-aware shell.
**What to do.** Do not run agent sessions inside repositories you do not trust.
**Source.** WP2 security review; `hooks/context-guard.py` (`build_snapshot`).

## Codex runs only hooks you re-approved

**Risk.** Codex keeps each hook approval as a hash of the whole `hooks.json`
entry. After an upgrade changes an entry — a new matcher, a renamed command —
Codex **skips that hook** until you approve it again in `/hooks`. Until then
the guard, the runtime gate, the dialog gate or the context guard is simply not
running under Codex, and nothing on screen says so.
**Why it stays.** This is Codex's trust model. A plugin cannot and should not
approve itself.
**What to do.** After every `npx riskrails` that touches Codex, open `/hooks`
in Codex and approve the changed entries. The installer ends with that
reminder.
**Source.** `docs/hooks.md`, "Two runtimes, one set of rules".

## Codex facts are observed, not guaranteed

**Risk.** Codex's multi-agent v2 launches agents as `collaborationspawn_agent`;
a role's pinned model beats a model given at launch; a Codex hook cannot ask
the user a question; the question tool is `request_user_input`. All were
established by live probes and one documentation page, and Codex changes
quickly. A future release can make the reroute, the budget check or the dialog
silently miss.
**Limits.** On Codex these rules degrade to "allow and explain" by design,
never to a block, and the dialog falls back to the terminal route. The
`SubagentStart` backstop journals `missed_reroute` when an EXPERT agent starts
during an outage anyway.
**What to do.** After a Codex upgrade, grep the journals for `missed_reroute`;
any line means the reroute stopped matching. `docs/dialog-spike.md` holds the
recorded Codex payloads to compare against.
**Source.** WP5 spec, accepted concern 6; `docs/sdlc/specs/command-choice-dialog.md`.

## The dialog switch is read in two places

**Risk.** The hooks read `.ai/policies/dialog.json` and the installed
`profile.json` to decide whether the dialog is on; `state.py` reads the same
files on its own. Across sessions, and on a Codex install whose profile names
no question tool, the two can disagree: `close` prints `DIALOG_PENDING` while
the gate treats the decision as off, or the reverse. With the dialog off there
is no route to "Keep" a mode a re-score raised. Since 4.3.0 the same two
readers also cover the install decision (`decision open --kind install`) and
`batch on`.
**Why it stays.** Found by the STRONG review of the dialog tasks and recorded
as C1 risks; the fix is a spec question (one switch, one reader).
**Limits.** The fallback is still the terminal: the command `close` prints, or
the one the refusal names after the dialog; a pick never lifts a git rule; an
unanswered offer falls back within one tool call.
**What to do.** When `DIALOG_PENDING` and the terminal command disagree, use
the terminal. `"enabled": false` in `dialog.json` turns the dialog off for the
project.
**Source.** `state.py memory risks`, the dialog entries of 2026-10-28.

## The install decision is an offer, not a gate

**Risk.** `npx riskrails@… --yes` is not a guarded command. With no decision
pending any session can run it, and a subagent can run it at any time, because
the pending gate does not bind a subagent (`hooks/guard/dialog.py`, a payload
with an `agent_id` is not bound to a session). The install decision
(`decision open --kind install`) offers the update in the dialog; it does not
stop the same command typed by an agent.
**Why it stays.** The guards defend against an agent's mistakes, not a
constructed command (`.ai/policies/safety.md`); an install is also what a user
runs on purpose, in a terminal, outside any task.
**Limits.** The offer is refused with the dialog off and while a task is in
flight (`INSTALL_DURING_TASK`); an `npx` pick is spent when it runs. The hooks
the install writes are the ones this guard is made of, so read the diff of a
reinstall like any other.
**What to do.** Pin the version, and look at `backups/<stamp>/` after an
install you did not run yourself.
**Source.** `docs/sdlc/specs/ui-first-approvals.md`, "Flagged concerns".

## Uninstall keeps the Codex `config.toml` values

**Risk.** `--uninstall` moves the files the installer wrote and edits the
shared ones, but `scripts/merge-codex-config.py` has no remove mode, so the
Codex `config.toml` keeps the six managed keys. The run prints them as `kept:`.
It also leaves `__pycache__` directories under the hook directories it moved.
**Why it stays.** Removing a value from a file the user edits needs a TOML
writer the standard library does not have; the merge refuses to touch any key
it does not manage.
**Limits.** The values name a model and a thread cap; with the hooks gone they
enforce nothing. The `__pycache__` folders are inert.
**What to do.** Edit `config.toml` by hand if you want the old model back;
the install that replaced your model saved the old one in
`backups/<stamp>/config.toml`. Delete the leftover folders when you wish.
**Source.** `docs/installation.md`, "Uninstalling"; `bin/uninstall.js`.

## Remote Control is unverified

**Risk.** No one has run the approval dialog under Claude Code Remote Control,
the desktop app or the web. If such a session is reported unattended
(`CLAUDE_CODE_SESSION_ATTENDED=0`) or carries no session id, the dialog is off
there, and the decisions of this release do not reach that user. "Reply in this
chat" assumes a reply reaches the same session.
**Why it stays.** It can only be seen by running it on each surface.
**Limits.** Off means the terminal route, as before; nothing is lost, but the
user without a terminal has no route.
**What to do.** Fill [dialog-probe.md](dialog-probe.md) after the release. A
"no" becomes the next spec, not a fix.
**Source.** `docs/sdlc/specs/ui-first-approvals.md`, "Flagged concerns" 2.

## Budgets and quota are advice, not limits

**Risk.** Several numbers can be off, and none of them ever blocks work.
Codex quota comes only from the rollouts of a past or running session; Claude's
only while a session with the statusline runs. A `SubagentStop` lost to a crash
leaves a running-agent entry behind for up to 30 minutes. The EXPERT launch
count per task never shrinks, and declined launches count too. The per-task
token figures in `profile.json` are reported by `/rr-status --cost`, never
enforced.
**What to do.** `runtime-gate.py clear` empties the count after a crash. Read
the quota with its `stale` and `resets_at` fields, not as a hard figure.
**Source.** WP5 spec, accepted concerns 1, 3 and 4; `hooks/runtime-gate.py`.

## A missing runtime module silences the runtime gate

**Risk.** When a `hooks/guard/runtime_*.py` module is missing (a hand copy of
`runtime-gate.py`, or the moment during an update), `runtime-gate.py` does
nothing and exits 0. The statusline, including the user's own `--then`
command, is blank until the install is complete. The same happens when the hook
is a symlink without `guard/` beside it and runs under `python3 -I`; no shipped
hook entry does that.
**What to do.** Reinstall with `npx riskrails`.
**Source.** WP6 plan, D5; its review, L4.

## The usage report's parse cache trusts mtime and size

**Risk.** `usage-report.py` keeps each transcript's parse state on disk, keyed
by path, mtime and size, and folds only the bytes past the offset it stopped
at. A file rewritten rather than appended to — same path, larger, same first
256 bytes — would be resumed from a stale offset and double-counted.
**Why it stays.** The alternative is hashing every transcript on every run,
the work the cache exists to avoid. Transcripts are append-only in both
runtimes.
**Limits.** A shrunk file, one whose first block changed, or one whose stored
state is not the shape this version folds, is parsed from zero. The cache is a
report's cache: a wrong number is a wrong number in a report, not a wrong
change to a repository.
**What to do.** `--no-cache` reports without it. Deleting
`~/.cache/riskrails/usage-report.json` rebuilds it.
**Source.** `skills/rr-status/SKILL.md`, the `--cost` section; the code is `skills/usage-report/usage-report.py`.

## Simplify can touch lines the task did not write

**Risk.** The simplify pass runs after the last green verify and review. Only
its brief limits it to what the task added: the scope guard is per file, not per
hunk, so it can rewrite a pre-existing line in a step's file and mix a
refactoring into the feature (C3). Its edits land after the review, so the
reviewer never sees them; the rerun `verify` is the only check on them.
**Why it stays.** A per-hunk guard would need a diff parser in the hot path,
and the pass is optional (`simplify=off`, or answer Skip).
**What to do.** Read the simplify diff before closing; `simplify=skip` on a
change where a stray refactoring would cost.
**Source.** Parallel-light-workers spec, FC6 and FC7.

## Topic mode reads `workers.json`

**Risk.** A topic (a brainstorm or plan before a task exists) never touches
`.ai/` state, yet its workers and research questions resolve the project
default, so it reads `.ai/policies/workers.json`. The read is read-only and
writes nothing; an unreadable or invalid file falls back to the defaults with a
warning.
**What to do.** Nothing; edit the file only through `setup.py workers --set`.
**Source.** Parallel-light-workers spec, FC9.

## The session does not read a worker's diff

**Risk.** With workers on, the session "integrates and decides" from
`diff --stat` and each worker's RESULT, not from the diff itself; a worker's
RESULT that overstates its change is caught only by the reviewer, who reads the
diff, and in light mode there is none unless a fact is red.
**Limits.** The two facts (a green whole-suite verify, every changed file inside
the task's files) are measured from the tree, not reported by a worker.
**What to do.** Raise the weight or run `/rr-review` when a worker's result
surprises you.
**Source.** Parallel-light-workers spec, FC12; `skills/rr-build-all/SKILL.md`.
