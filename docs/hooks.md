# The hooks

Runtime availability hooks can reroute eligible child launches; they do not
switch the parent session. After a parent limit, switch to an available model
or wait for reset and resume the same task. See [routing](routing.md).

Every rule the hooks enforce, where each one runs, and how a project tunes it.
The hooks are what makes a rule a rule: an instruction file asks, a hook
refuses.

| Hook | Runtimes | Events | Does |
|---|---|---|---|
| `ai-guard.py` | both | `PreToolUse` on every tool (Claude matcher `*`, Codex `.*`) | one process, four checks in order — **decision**, **git**, **paths**, **scope**; the first refusal wins |
| `cap-large-read.py` | Claude | `PreToolUse:Read` | refuses an unbounded `Read` of a large file |
| `context-guard.py` | both | `UserPromptSubmit`, `PreCompact`, `SessionStart` (`startup\|resume\|clear\|compact`); Claude also `Notification:auth_success` | measures the context, snapshots before a compaction, injects the handoff at session start, records the session, checks plan drift |
| `runtime-gate.py` | both | `PreToolUse` / `PostToolUse` on `Agent` (Codex `^Agent$\|spawn_agent$`), `SubagentStart`, `SubagentStop`; Claude with Fable also `StopFailure`; the statusline | reroutes the top model during an outage, asks before an EXPERT launch or past the fan-out, records the quota; binds a worker to its step and adds the step's brief |
| `dialog-gate.py` | both | `PostToolUse:AskUserQuestion` (Codex `request_user_input`), `Stop` | records the human's picks from the runtime's own dialog; holds the turn while a decision is open |
| `project-scaffold.sh` | Claude | `Setup:init` | creates `docs/sdlc/` and the runtime layout on `/init`; never overwrites |
| `memory-pre-push.py` | both | a git `pre-push` hook, not a runtime hook | validates the compact record before it travels (`docs/local-memory.md`) |

All of them read the tool payload on stdin and print nothing when they allow.
A refusal is a JSON decision on stdout with exit 0, so the runtime shows the
reason and the agent can answer it. Every hook fails **open** on an internal
error — a broken hook never locks a session. These deliberate exceptions fail
closed:

- the git consent rule, when the consent ledger cannot be read;
- `state.py approve` from an agent;
- spawning a worker bound to a step, when its binding file cannot be created;
- `memory-pre-push.py`, a git `pre-push` hook, not a runtime hook: it exits 3
  and stops the push when the validator itself fails.

The hooks run with `python3 -I -S`, so a
module planted in the working directory is never imported.

## Two runtimes, one set of rules

The same files are installed under `~/.claude/hooks/` and `~/.codex/hooks/`
(`hooks/hooks.json` and `hooks/codex-hooks.json` carry the registrations; the
installer merges them into `settings.json` and Codex's `hooks.json`). The guard
normalises the payload first: Codex's `apply_patch` becomes an `Edit`,
`shell` / `exec_command` / `local_shell` become `Bash`. One `apply_patch` can
touch many files, so every `*** Add/Update/Delete File:` and `*** Move to:`
path in the patch is checked on its own — a single refused path rejects the
whole patch; split the patch rather than widening the step.

Two differences stay. Codex's read tool is not on the hook path, so
`cap-large-read.py` is Claude-only and the read rule is prose there. And Codex
runs a hook only after you have **reviewed and trusted it in `/hooks`**; after
an upgrade changes an entry, that entry is skipped until you trust it again,
and nothing on screen says so.

## What these guards are, and are not

A guard is a regular expression over a command line or a path, run on every
matching tool call. That makes it defence-in-depth against an ordinary mistake:
reading `.env` to check a value, editing one file too many, a `--force` typed
out of habit. It is **not a security boundary**. A process that wants to get
past it can build the command from variables, pipe through base64 or use a tool
that is not on the hook path. An MCP tool is on the hook path, but the git,
path and scope checks skip it; only the decision check reads it (see
[known-risks.md](known-risks.md), "MCP tools pass the git, path and scope
checks"). The real backstops are server-side branch
protection, secrets kept off the developer machine and human review of every
diff. Each accepted gap is written down in [known-risks.md](known-risks.md).

## The git check — every repository

Runs on `Bash` in every repository, with or without `.ai/`. A cheap prefilter
(`git`, `gh`, `argocd`, `helm`, `kubectl`, `terraform`, `dep`, `deployer`,
`cap`, `flyctl`, `fly`, `vercel`, `netlify`, `npm`) keeps every other command
off the path. Prose is stripped before matching, so a commit message that
mentions `--force` is not a force push. The rules, in order:

1. **Staging a secret.** `git add` of a path matching
   `sensitive_staging_patterns` — `.env` and its `.local|prod|production|staging|live`
   variants, `secrets/`, `credentials/`, `id_rsa|dsa|ecdsa|ed25519`,
   `*.pem|p12|pfx|jks|keystore`, `.aws/credentials`, `auth.json`, dumps and
   exports in `.sql|.sql.gz|.csv`. `git add .`, `-A`, `--all` and `*` ask
   `git status --porcelain --untracked-files=all` what they would stage.
2. **Force push**: `-f`, `--force`, `--force-with-lease`, `--force-if-includes`.
   A repository listed in `allow_force_push_repos` (by directory name) is exempt.
3. **Remote branch delete**: `push --delete` / `-d`, or `push origin :branch`.
4. **History rewrite**: `filter-branch`, `filter-repo`, `push --mirror`.
5. **Push to a protected branch** — the target from the refspec, or the current
   branch for a bare `git push`; `protected_branches` defaults to `main`,
   `master`, `production`, `prod`, `stable`, `release/*`, `hotfix/*`.
   `allow_protected_push_repos` exempts a repository.
6. **Merge while on a protected branch**, `gh pr merge`, and `git reset --hard`
   on a protected branch.
7. **`--no-verify`** (or `-n`) on `commit` and `push`.
8. **Production deploy commands** (`deploy_patterns`): `argocd app
   sync|rollback|delete`; `helm upgrade|install|rollback|uninstall|delete …`
   naming `prod`, `production` or `live`; `kubectl --context …prod|production|live`;
   `kubectl delete|drain|cordon namespace|node|deployment`; `dep|deployer deploy
   prod`; `cap production deploy`; `terraform apply|destroy`; `fly|flyctl
   deploy`; `vercel|netlify deploy|--prod`.
9. **`npm publish`** and **`npm version`** — a release is a human's command.
10. **Consent.** With the dialog switch on (`.ai/policies/dialog.json`), a
    `git commit` or `git push` runs only as the next live pick the human made
    in the runtime's dialog, verbatim; anything else is refused as
    `CONSENT_REQUIRED`. A pick never lifts rules 1–9.

**Configuration.** The installer copies `hooks/ai-git-guard-defaults.json` to
`~/.claude/hooks/ai-git-guard.json` and `~/.codex/hooks/ai-git-guard.json`
once and never overwrites them, so a local edit survives a re-install; each
runtime has its own copy. The tunables are `protected_branches`,
`deploy_patterns`, `sensitive_staging_patterns`, `allow_force_push_repos` and
`allow_protected_push_repos`. An empty list falls back to the shipped default
for that key. The shared policy `policies/git.md` says the same rules in prose
for the agent.

## The path check — where `.ai/` exists

Runs on `Read`, `Edit`, `Write`, `MultiEdit`, `NotebookEdit` and `Bash`, and
is inert outside a project with `.ai/` above the working directory — with one
exception, the `--confirm-delete` rule below, which holds everywhere. Patterns
are POSIX extended regular expressions over the absolute path, both the literal
path and its resolved one, so a symlink to a secret is caught, and creating one
(`ln -s`) is refused too.

Four lists, from `hooks/ai-path-guard-defaults.json` unioned with the
project's `.ai/policies/path-guard.json`; `allow_patterns` wins over every other
list:

| List | On | Shipped default |
|---|---|---|
| `deny_patterns` — secrets | read **and** write | `.env` and its `.local|prod|production|staging|live` variants, `secrets/`, `credentials/`, `.ssh/`, `id_rsa|dsa|ecdsa|ed25519`, `*.pem|p12|pfx|jks|keystore`, `.aws/credentials`, `.docker/config.json`, `kubeconfig` / `.kube/config`, dumps and exports in `.sql|.sql.gz|.sql.bz2|.csv|.xlsx`, any `*.sql|*.sql.gz`, production logs under `var/log/`, `auth.json` |
| `allow_patterns` | lifts a deny | `.env.dist|example|sample|test|template`, docs and templates under `secrets/`, `migrations/*.sql|.php`, `tests/*.sql`, `fixtures/*.sql|.csv` |
| `protected_config_patterns` — the pipeline's own files | write refused, read allowed | `.ai/state/` (the task state, the handoff, the consent ledger), `.ai/reports/<id>/task.md`, `questions.md`, `events.jsonl`; `.ai/policies/*.json`; the compact record `.ai/memory/` and `.ai/local/memory/`; the agent notes `.ai/local/notes.sqlite3*` and `.ai/local/notes/`, in every checkout ([notes.md](notes.md)); the installed guards and their configuration (`.claude/hooks/ai-*`, `.codex/hooks/ai-*`, `runtime-gate.py`, `hooks/guard/`, `hooks/lib/`), `skills/ai-task/` (where `state.py` lives) and the plugin cache `plugins/cache/*/riskrails` |
| `task_protected_patterns` — the rules a run is judged by | write refused only while a task is in flight (`.ai/state/state.json` exists and has not reached `done`) | `.claude/settings*.json`, `.codex/config.toml`, `.claude/plugins/installed_plugins.json`, `.ai/policies/`, the shared tree `<home>/riskrails/ai/` and its `ai-path` resolver |

A project's `dependency_instruction_patterns`, from an older policy file, is
read as `deny_patterns`.

**Shell commands.** A `Bash` command is scanned as text once a loose match
says it names a guarded path or a `state.py` / `update.py` verb. Top-level
`sh -c '…'` and `eval` segments are split and each one checked; interpreter
one-liners (`python3|perl|ruby|node|php -c|-e`) are scanned for a secret
reference or a write to a control file. For control files, a simple shell
substitution such as `$(ls .ai/state/)` or its backtick equivalent is allowed
in arguments after a literal, quoted interpreter program when every command
inside it is a recognized read tool. Use plain `grep` for searches. Tools with
configurable executors such as `rg` are excluded. Nested substitutions,
redirects, unknown programs, shell sinks and ambiguous syntax are refused.
Other signs of a write still count, and the store and notes checks remain
stricter. Use the Read tool for file contents or `state.py status --json`
for a read-only task summary. A command over 4 096 characters that
names a guarded path or such a verb is refused outright ("Refusing a
N-character shell command …"), as is a single token over 4 096 characters that
carries a glob or an expansion, and a `--co…` / `--ap…` line over 16 384
characters. For a long script, use a private directory under `/tmp/` or `/var/tmp/` outside
the checkout when temporary scratch is enabled, or split the command.
A shell `mv`, `cp` or `rm` of a directory that holds a control
file or a runtime configuration is refused as a whole.

**Human-only commands.** These are refused from an agent session and pass
only as the dialog's pick, or under `AI_UNATTENDED=1`:

- `state.py approve …` while a task is in flight;
- `state.py profile set …` and any `state.py … --by <name>` verdict while the
  dialog is on and no pick covers it;
- `update.py --apply --confirm-delete …` — in every directory, `.ai/` or not;
  the script refuses it a second time when an agent marker is in
  the environment;
- running `hooks/dialog-gate.py` from a shell, unconditionally.

**Fast path.** A path that matches none of the lists exits in one in-process
regex pass; the timed cases in `tests/test_guard_characterization.py` keep an
`Edit`, `Write` or `Read` inside the step under 30 ms and a 1 KB `Bash`
command under 40 ms ([hook-performance.md](hook-performance.md)).

## The hooks in the database storage modes

In a project whose record is in `.ai/local/riskrails.sqlite3` (the `db-local` and
`db-shared` modes of `state.py storage set`) the hooks read and write the same
bytes there, through stdlib `sqlite3` loaded by `skills/ai-task/rr_store.py`'s
path (`hooks/guard/decision.py`: `has_db`, `store_module`, `connection`, `hot`). They
never import `rr_state` and never touch the network. The rule is one for every
reader: **the file first**. Only when `state.json` (for the session: `state.json` alone) or `decision.json`
is absent and the database exists is the row asked (`hot` slots `state`, `decision`, `session`; one read-only query on a
connection the whole guard process shares, `?mode=ro`, `query_only=1`, 200 ms busy). So a mode flipped by
`git pull`, a garbled `storage.json` and a task still in flight in the old store keep their guards: the
hooks never parse the mode, and a state file that exists is the task.

- **Consent follows its source.** With the decision in the database (no `decision.json`, no
  `consent.jsonl`), the gate, `dialog-gate.py` and the git consent rule read the `consent` table and append to it:
  the lock is one write transaction (`BEGIN IMMEDIATE`, 2 s busy, `synchronous=FULL`), the re-read and the
  `use` line inside it, so no file and no lock file appear under `.ai/state/`.
- **The session sidecar** is the `session` row when the database file exists, no `state.json` does, and the
  mode is `db` or the database holds the task (`hooks/guard/dialog.py:102` `session_in_db`; a `session.json` file
  does not decide it). `context-guard.py` writes it only while a task is in flight or a decision is open
  (`hooks/context-guard.py:674-686`), which in a database mode means the database already exists (a hook never
  creates it: only `state.py` does), with a 500 ms busy wait and a skipped write after
  (`hooks/guard/dialog.py:125` `session_update`). `state.py storage migrate` does not move the session: it puts
  `.ai/state/session.json` in the backup and removes it, unless git tracks it, and the next prompt recreates it
  in the database (`skills/ai-task/rr_state/storage_cmd.py` `phase_backup`, `drop_session`).
- **A store the hooks cannot read** (no `sqlite3` under `python3 -I -S`, a busy or corrupt file, a schema
  they do not read) answers as a missing file does: no task, nothing open. That is a way for the guards to fail
  open that files mode does not have (spec F6), and `context-guard.py` says so at `SessionStart`, in the
  transcript and in the model's context: "the guards cannot read this project's store …", with the reason
  and `state.py storage show --check`. It names no DSN and no path.
- **New refusals** (path check): `.ai/local/storage.json` holds the remote store's DSN and is a secret —
  no read, no write, not through `cat`, an interpreter one-liner or an `eval`;
  `.ai/local/riskrails.sqlite3` and its `-wal`, `-shm` and `-journal` files are control files — no tool, redirect,
  `rm`, `mv`, `cp` over it, no interpreter one-liner or `eval` that names it with an SQL write verb or a write
  call, and no `sqlite3` command that names it without `-readonly` (the shell cannot be told a read from a
  write by its SQL). Read it with `sqlite3 -readonly <db> …` or `state.py storage export`.
  The statusline (`runtime-gate.py`) and its task lookup read the same rows.
- **New refusals, agent notes** (path check): `.ai/local/notes.sqlite3` (with any suffix) and
  `.ai/local/notes/` are control files, written by `state.py note` only. The pattern matches the absolute
  path, so it protects the notes of every checkout, including the primary checkout seen from a worktree. No tool or
  redirect writes them. An interpreter one-liner or an `eval` that names the database with an SQL write verb or a
  write call is refused; one that names the copies is refused when it writes through a write call, an in-place
  edit, a redirect or `tee`, or (in an `eval`) a shell verb such as `rm`, `mv`, `cp` or `touch`. Reading stays allowed.

## The scope check — during an implementation step

Runs on `Edit`, `Write`, `MultiEdit` and `NotebookEdit` (an `apply_patch`
arrives as an `Edit`). It reads `.ai/state/state.json` (or, with no such file, the `state` row of the
database) and acts only while `current_stage` is `implementation` and a
step is current: a write to an ordinary file the step does not name in `allowed_files`,
or names in `forbidden_files`, is refused with `SCOPE_CHANGE_REQUIRED` in the
reason. Globs use extended-glob syntax. The answer is never to reword the
write: widen the task in place with `state.py start --amend --files "+<path>"
--why "…"`, which is journaled, or leave the file for its own task.
For ordinary missing paths the refusal includes a shell-quoted command.
Replace `<why>` with the reason for adding the file. A bound worker reports
the suggested `--step` command to the planner. Forbidden files and files owned
by another step get no such suggestion.

Scratch files are the exception to the allow list. Each target is checked
separately, including in a patch. Forbidden globs and the sensitive-path
guard still apply. The project controls `.ai/policies/scope.json`. Its
defaults also apply when the file is absent.

- `scratch.temp` defaults to `true`. A temporary file must resolve under
  `/tmp/`, `/var/tmp/` or an absolute `$TMPDIR`, outside the checkout.
  A checkout under a temporary directory still has normal project scope.
- `scratch.project_dirs` defaults to `[".ai/local/scratch/"]`. Use project-relative
  directories. Only canonical paths inside them qualify. Links cannot redirect
  the write. Git must confirm the file is ignored and untracked within two
  seconds shared across the call. Missing Git, an error or a timeout leaves ordinary scope in force.
  The guard excludes `.git`, `.claude`, `.codex`, `.agents`, `vendor`,
  `node_modules` and all of `.ai` except `.ai/local/scratch/`.

Set `scratch.temp` to `false` and `scratch.project_dirs` to `[]` to disable both.

Each checkout has one active task. A second session can use scratch or start
its own task in a separate Git worktree. Even a file on the active task's
allow list is denied to a different known session. Set `session_binding` to
`"off"` in `.ai/policies/scope.json` to keep the ordinary scope checks alone.

To resume, run `/rr-build`. The first command that saves a task mutation
takes ownership and records a known session change as `session_handoff`.
Reading status or failing validation before a save leaves ownership unchanged.
The task's `owner_session` records the runtime, ID and time of acquisition.
The hook compares the runtime and payload `session_id` with that record.
Missing IDs leave the usual task and subagent checks in force.

The [runtime probes](dialog-spike.md) matched Claude Code's
`CLAUDE_CODE_SESSION_ID` and Codex's `CODEX_THREAD_ID` to parent hook IDs.
Claude Code's recorded child PreToolUse matched the parent. Codex child
SubagentStop matched, but a child PreToolUse was unavailable. A child
carrying its parent's ID still needs its own step binding when applicable.
Antigravity has no verified shell match for `conversationId`, so its
session ID remains unknown. SessionStart never supplies the owner ID.

Per step, by agent. While a step of the task is dispatched (`started_at` set,
not done), an edit from a subagent (its payload carries `agent_id`) is checked
against the agent's binding `.ai/state/agent-<agent_id>.json`, which the runtime
gate writes when the worker starts (see Step binding). A bound worker may edit
its own step's `files` and `tests` plus eligible scratch files. A non-scratch file of another open step is refused
with `owned by another step (<ids>)`; any other file is refused with
`SCOPE_CHANGE_REQUIRED` and the step's list. A step with no files allows only
scratch. It fails closed: an unbound subagent, an unusable agent id, an unreadable
binding, a binding of another task, and an unknown or done step all give
`SCOPE_CHANGE_REQUIRED`, which names the spawn form (`RR-STEP: <id>` as the
first prompt line in Claude Code, `task_name` `rr_step_<id>` in Codex). The
main session (no `agent_id`), Antigravity and a task with no dispatched step
keep the task-wide scope above. Limits:
`Bash` writes are not read by the scope check, and a worker in its own linked
worktree is not fenced.

## The decision check — while a decision is open

The first check `ai-guard.py` runs, on every tool, and only when the dialog
switch is on and `.ai/state/decision.json` holds a decision of this session.
While it does, every tool is refused with `DECISION_PENDING …` except: the
dialog tool itself, when its questions are the ones `state.py` prepared; a
`Bash` command equal to the next live pick (a git pick is handed to the git
check); and `state.py decision show|settle|fallback`. A guarded command that is
not the next live pick voids the picks (`CONSENT_MISMATCH`). An offer the human
never answered makes the gate run `state.py decision fallback` and refuse once.

## dialog-gate — the human's picks

`state.py` opens a decision — the approval at close, a budget refusal, a
guarded git command — by writing `.ai/state/decision.json`; the runtime's own
question tool (`AskUserQuestion` on Claude, `request_user_input` on Codex) shows
it. `dialog-gate.py` on `PostToolUse` records the answer as a pick or a decline
in `.ai/state/consent.jsonl` and prints nothing. On `Stop`, while a decision is
open, it blocks the turn with `DECISION_PENDING <ids> — call <tool> with exactly
this JSON, then run the picked command verbatim`, at most `stop_blocks_max`
times (default and maximum 2) per decision per human turn, then ends the turn
with a `systemMessage` naming the terminal command (`state.py decision settle
--id … --pick <n>`, or `decision fallback`). It never denies a tool and exits 0
always.

The switch is `.ai/policies/dialog.json` (`enabled`, `window_seconds` 120
clamped to 30–600, `stop_blocks_max`), written on by `/rr-setup --update`
and off by setting `"enabled": false`. The gate is inert under
`AI_UNATTENDED=1`, when `CLAUDE_CODE_SESSION_ATTENDED=0` (a background job,
`claude -p`, the SDK) unless `dialog.json` says `"background_sessions": true`
— the project's opt-in for background jobs of the CLI a human is still
chatting in; it never covers an SDK entrypoint (`CLAUDE_CODE_ENTRYPOINT`
`sdk-*`: `claude -p`, an SDK host), where nobody answers the dialog; with
nobody there the Stop hook ends the turn on the terminal route after
`stop_blocks_max` — inside a subagent,
without a session id, or when the installed profile's `dialog.tool` is not the
runtime's question tool. The opt-in is the dialog's only: the runtime gate
still treats `CLAUDE_CODE_SESSION_ATTENDED=0` as unattended. `AI_UNATTENDED`
counts as set when it is non-empty and not `0`, `false` or `no` (case and
blanks ignored) — one rule in every hook and and in `state.py`;
`AI_UNATTENDED=0` is attended. `decision open` refuses a second commit
decision whose question text equals an open one (`DECISION_DUPLICATE`, exit 6):
the dialog cannot tell two equal questions apart. Option labels are at most 400 characters and may not
contain `; & | $( < >`, a backtick or a newline, so a pick can be run verbatim.

## cap-large-read — Claude only

Refuses an unbounded `Read` of a file over 4 000 lines or 250 KB
(`AI_READ_MAX_LINES`, `AI_READ_MAX_BYTES`; the older `CLAUDE_READ_MAX_*` names
still work). An explicit `limit` up to the line budget passes; a larger one is
refused too, naming the budget. Images, PDFs and notebooks are skipped. The
rule exists because a large file read into the context is paid for on every
later turn; the cheap reader (`Explore`, `log-reader`) returns the `file:line`
excerpts instead.

## context-guard — context, compaction, session

One file for both runtimes; it reads its own location to know which one it is
in.

- **`UserPromptSubmit`**: reads the context size from the transcript and warns
  once per 10k tokens from 80% of the point where compaction fires (133k on a
  200k session, 773k on a `[1m]` one). With `--context economy`, or a window
  you set yourself, it also holds a prompt back once from 120% — sending the
  same prompt again goes through. By default it never blocks.
  `AI_CONTEXT_WARN_TOKENS` / `AI_CONTEXT_BLOCK_TOKENS` set the thresholds in
  tokens; `0` turns one off. When the prompt starts a different task, it says
  so and suggests `/clear`.
- **`PreCompact`**: writes a snapshot — edited files, the latest instructions
  verbatim, the todo list, the git state, the `.ai/` task state — and tells the
  summary what to keep; after the compaction the snapshot comes back as
  "Session state before compaction", which a resumed session trusts over the
  summary. The snapshot is built from a Claude transcript and is Claude-only.
- **`SessionStart`**: writes `.ai/state/session.json` (runtime, prompt count,
  last human turn) and, with a task in flight, injects `handoff.md` and the
  pending questions. Codex has the same three events, so the handoff crosses.
  With notes, `notes_context.py` puts a block first in the injected text: a
  pointer to the `state.py note` commands with the count of live notes, then
  the rules the human picked (`note bind`), at most 1,900 bytes, rules at most
  1,400. Over that, whole rules load up to the cap and a `Not loaded` line
  names the rest. The block is taken off the handoff's 8,000-character limit
  (and off the snapshot's 12,000 after a compaction), so the total stays put.
  It reads only `.ai/local/notes/hook.json` of the primary checkout (`session.json` if that is absent) — never
  the database — prints only rule text and names (cut to one printable line),
  and creates nothing. With no notes, or a missing, corrupt, oversized or
  newer-version file, nothing is added and the output is as before.
- **`SubagentStart`** (`runtime-gate.py`, both runtimes): a subagent gets the
  same rules without the pointer, and a worker bound to a step also gets its
  brief (see "Step binding" under runtime-gate). On Codex the "model unavailable" message
  and the rules are sent together.
- **`Notification:auth_success`** (Claude): after a login, checks whether the
  account's plan drifted from the installed profile and opens the
  `profile set` decision; `drift-ack.json` silences a known drift: the
  dialog's Keep, or `state.py profile ack` in a terminal.

Before a compaction it runs `git branch --show-current` and `git status
--short` in the working directory — see [known-risks.md](known-risks.md).

## runtime-gate — the model ladder, enforced

One hook for both runtimes, registered on the agent-launch events and wrapped
around the statusline: `runtime-gate.py statusline --context --line` by default
(`--context` the model, effort and context line; `--line` the prompt line
`user@host:cwd | branch | 5h/7d limits | cost`), or
`runtime-gate.py statusline --context --then '<your command>'` after
`npx riskrails --statusline own`.

- **Reroute.** While the top model is rate-limited or unreachable, a launch
  that asks for it goes one tier down: Fable → Opus on Claude; on Codex an
  EXPERT launch is rewritten to STRONG — to a `<role>-strong` twin when one is
  installed, otherwise by setting the model and effort on the call — because a
  Codex agent file's pinned model beats the model asked for at launch. The
  outage is learned from `StopFailure`
  (`rate_limit|model_not_found`, Claude with Fable) or from the error text at
  `PostToolUse` / `SubagentStop`, and held for a TTL: 1 h after a rate limit,
  6 h after a model-not-found, 15 min after an overload
  (`AI_RUNTIME_GATE_TTL`, `_NOT_FOUND_TTL`, `_OVERLOAD_TTL`). Every reroute is
  journaled as `model_fallback`; an EXPERT child that starts during an outage
  anyway is journaled as `missed_reroute`.
- **Budgets.** Before an EXPERT launch, or a launch past the plan's fan-out,
  it asks on Claude and explains on Codex (a Codex hook cannot ask).
  `expert.max_per_task` and the agent counts come from
  `<home>/riskrails/profile.json`; a running-agent entry expires after 30
  minutes (`AI_RUNTIME_GATE_AGENT_TTL`) if its `SubagentStop` was lost.
- **Quota.** The statusline payload (Claude) and the newest rollout (Codex)
  record weekly usage; the overall reading cannot establish the remaining
  Fable allowance. `runtime-gate.py status`
  shows the gate, `clear` re-enables the top model early and empties the agent
  count, `quota --json` prints the record with its `stale` and `resets_at`
  fields.
- **Step binding** (`hooks/guard/step_bind.py`), only while a step of the
  task in flight is dispatched (`started_at` set, not done). The session names
  the step in the spawn: on Claude Code the first line of the prompt is
  `RR-STEP: <id>`; on Codex `task_name` is `rr_step_<id>` (the id lower-cased,
  every other character `_`). `PreToolUse` of the spawn writes
  `.ai/state/agent-pending.json` (`task_id`, `step_id`, `agent_type`, `at`);
  `SubagentStart` turns it into `.ai/state/agent-<agent_id>.json` (`task_id`,
  `step_id`) and adds the output of `state.py worker-brief --step <id>` to the
  worker's context. If the brief cannot be built, the worker is told to reply
  `BLOCKED` with the reason. If a pending binding of the task cannot be
  claimed (another agent type, an unusable agent id, the step no longer
  dispatched, the binding file not written), the starting agent gets a note:
  if it was sent to do a step, it replies `BLOCKED`; otherwise it ignores it. A spawn is denied when: the named step is not a
  step of the task; it is done or not dispatched; two dispatched steps map to
  one Codex task name; another spawn is still being bound (a pending file
  younger than 30 s: "spawn it again"); or the pending file cannot be created.
  An older pending file is replaced. A spawn that names no step, or is made by
  a subagent, is never bound; it is denied only while an agent of the same type
  is still being bound. With no step dispatched every spawn passes, without a
  brief. Any internal error fails open, and `AI_RUNTIME_GATE=off`
  turns the binding off with the rest. The scope check reads the binding
  (see "The scope check"); `Bash` writes are not fenced.
- State lives in `<home>/state/runtime-gate.json`; `AI_RUNTIME_GATE=off`
  disables the hook. Only the `AI_RUNTIME_GATE*` names are read; the 3.x
  gate variables of the Fable and Codex hooks are ignored.

Codex has no `StopFailure`, so a failure there is attributed at
`SubagentStop`, and only when the evidence points at an EXPERT agent: its name
in the text, an explicit expert `model`, an agent file pinned to the expert
model, or an expert launch inside the last five minutes.

## Turning a guard off for one repository

- A git rule: edit `~/.claude/hooks/ai-git-guard.json` (and the Codex copy) —
  `allow_force_push_repos`, `allow_protected_push_repos`, or a narrower
  pattern list.
- A path rule: the project's `.ai/policies/path-guard.json` adds
  `allow_patterns`; it cannot remove a shipped deny, because the lists are
  unioned.
- The dialog: `"enabled": false` in `.ai/policies/dialog.json`.
- The scope guard: it is the plan; widen the task with `start --amend`.

A hook removed from `settings.json` or `hooks.json` is simply gone — the
installer puts it back on the next run.

## Testing them

```bash
python3 -I tests/run_suite.py tests/test_ai_git_guard.py tests/test_ai_path_guard.py tests/test_ai_scope_guard.py
python3 -I -m unittest discover -s tests -p test_guard_characterization.py
python3 -I tools/golden-diff.py            # which golden records moved against HEAD
```

The fixtures under `tests/fixtures/{git,path,scope}-guard/` and
`tests/fixtures/codex-hooks/` are JSON payloads for both runtimes.
`tests/fixtures/guard-characterization/golden.txt` holds 1 341 recorded
decisions — exit code and full deny text — and
`test_guard_characterization.py` compares the guard against it byte for byte,
so a performance change or a port proves it moved no decision. A deliberate
rule change re-records with `tools/golden-diff.py --record` and the diff is
read record by record; `hooks/CLAUDE.md` says how such a change is weighed.
`tests/test_dialog_gate.py`, `test_dialog_consent.py`, `test_context_guard.py`
and `test_runtime_gate_{fable,codex}.py` cover the other hooks; no suite reads
or writes the real `~/.claude` or `~/.codex`.
