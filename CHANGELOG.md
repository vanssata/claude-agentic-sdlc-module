# Changelog

Notable changes to RiskRails (npm package `riskrails`). Format: [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow [SemVer](https://semver.org/).

## [Unreleased]

## [4.10.2] — 2026-12-23

### Fixed
- Claude and Codex now read the selected account during installation and plan checks. A missing login no longer borrows the default account's subscription.
- Alternate homes run their own hooks. Review changed Codex hooks in `/hooks`.

### Added
- Preview installation and updates with `npx riskrails@4.10.2 --all-instances --dry-run`. Repeat home flags to select specific instances, including native Antigravity installations managed by `agy`.
- Remove a single instance with `--uninstall` and its home flag. See [multiple instances](docs/installation.md#multiple-instances).

## [4.10.1] — 2026-12-23

### Upgrade
- Upgrade directly from 4.9.0 to 4.10.1 on npm. This package includes the 4.10.0 changes, which shipped on GitHub only.
- Run `npx riskrails@4.10.1`, then `/rr-setup --update` in each project. On Codex, trust changed hooks again in `/hooks`.
- Fresh projects can skip guarded review for eligible changes of up to 20 files. Existing projects keep one review by default. See [the review conditions](docs/weight.md#when-guarded-work-can-skip-review).

### Fixed
- Batch tier and update notice tests now run independently of local Claude profiles, concurrency limits and active Codex sessions.

## [4.10.0] — 2026-12-22

### Changed
- Fresh projects can skip guarded review for up to 20 changed files when all
  [verification and risk checks](docs/weight.md#when-guarded-work-can-skip-review)
  pass. Existing projects keep one review. To opt in, set `modes.guarded.review`
  to `by_files` in `.ai/policies/weight.project.json`.

### Removed
- Retired four agent files (context, release, risk and security) and six templates, reducing `riskrails/ai` from 27 files to 17. Updates preserve local copies. Security reviews now use `## Security` in `ai/agents/reviewer.md`.

### Added
- New surveys use `.ai/project/context.md`, `rules.md` and `known-risks.md`. Existing projects keep their layout until they opt in with `/rr-setup --consolidate` (preview), `--apply` (back up originals in `.ai/local/backup/project-<ts>/` and migrate), or `--resume` after an interruption. The initial assessment stays separate.

- A step of the plan file may carry `"tier": "FAST"` for mechanical work or `"BALANCED"` (any case); `state.py steps` shows each step's `effective_tier` and marks an explicit FAST with `[FAST]`, and `start` refuses any other value (`step <id>: "tier" is FAST or BALANCED, not <value>`). Workers run on that tier; a FAST step that returns `BLOCKED`, `NEEDS_CONTEXT` or red tests is sent again once on BALANCED before it counts toward the one-third wave stop, and a BALANCED failure is never retried lower.

- `state.py step-start <id> [--reset]` records that a step was given to a worker (`in_progress`, `started_at`). It refuses an unknown step, a done step, an unfinished `after` and a step already started (exit 1; `--reset` renews `started_at` and keeps the first `tree_before`), and exits 4 while a question is pending. `steps --json` adds `in_progress`, `available_slots` and each step's `started_at`; the `steps` table prints `started`; the batch line of `status` and the handoff adds `· dispatched <ids>`.
- The planner and `/rr-plan` rule S0, contract first: interfaces, types or fixtures shared by two or more steps go in a step `s0` with `"after": []`, and the steps that use them wait on `["s0"]`, so they run in parallel.
- `state.py worker-brief --step <id>` prints the brief of one step's worker, at most 8000 bytes: the project's `.ai/agents/implementer.md` (else the installed copy), the project rules and constitution clauses, then the step's allowed files, test command, `after` and the other steps' files as forbidden. It changes no file and prints the same bytes twice.
- The runtime gate binds a worker to its step. While a step is dispatched, a spawn that names it (Claude Code: first prompt line `RR-STEP: <id>`; Codex: `task_name` `rr_step_<id>`) is recorded in `.ai/state/agent-pending.json`; when the worker starts, `.ai/state/agent-<agent_id>.json` is written and the step's brief is added to its context. A spawn is denied when the named step is unknown, done or not dispatched, when two dispatched steps map to one Codex task name, or while another spawn is still being bound (`spawn it again`; a pending file older than 30 s is replaced). A worker whose brief could not be built is told to return `BLOCKED`. A spawn that names no step is denied only while an agent of the same type is still being bound. Spawns with no step dispatched and `AI_RUNTIME_GATE=off` are unchanged, and an internal error lets the spawn through. The scope guard reads the binding (see per-step scope by `agent_id`); `Bash` writes are not fenced.
- Per-step scope by `agent_id`. While a step is dispatched, an edit from a subagent is checked against its binding `.ai/state/agent-<agent_id>.json` and may touch only its own step's files and tests. A file of another open step is refused with `owned by another step (<ids>)`, any other file with `SCOPE_CHANGE_REQUIRED` and the step's list. An unbound subagent, an unusable agent id, an unreadable binding, a binding of another task, and an unknown or done step are refused too, naming the spawn form. The main session, Antigravity and a task with no dispatched step keep the task-wide scope. `Bash` writes are not fenced, and a worker in its own linked worktree is not fenced.

- `state.py pre-review [--json]` runs the project's lint and type-check commands on the task's changed files, the scope check, the weakened-test check and the 300-line cap on changed `skills/rr-*/SKILL.md`, before any reviewer is briefed; it writes `pre-review` rows to the review ledger (replacing its earlier rows of the same tree) and exits 2 on a RED item inside the diff. `state.py review-diff [--json] [--max-bytes N]` is read-only and says whether a re-review covers the incremental diff or the whole one. `/rr-review` and `/rr-build-all` run `pre-review` first, split a guarded review into 2-3 parallel dimension reviewers merged into one pass whose ledger rows the session writes once, and let `review-diff` decide the re-review.

### Changed
- The session no longer writes a worker's brief. It sends the step id (Claude Code: `RR-STEP: <id>` on the first line of the prompt; Codex: `task_name` `rr_step_<id>`) and the row's goal; the hook adds the brief. Antigravity has no hook: the session pastes the output of `state.py worker-brief --step <id>` into the prompt. The rules for a worker (run its own tests directly, never call `state.py`, record a golden from `git archive HEAD`, name the readers of each text) moved from `ai/workers.md` into `ai/agents/implementer.md`. Fixers still get a hand-written brief.
- Workers run in a sliding window: the session calls `step-start` before it spawns a worker, and when any worker finishes it records `step-done` and fills up to `available_slots` instead of waiting for the slowest worker of a wave. `steps --ready` and `ready` no longer list a started step. Resuming reads `in_progress` and `started_at` instead of `git status`; a lost worker, the FAST to BALANCED retry and a step sent again after `SCOPE_CHANGE_REQUIRED` go through `step-start <id> --reset`. `close` and `close --abandon` delete `.ai/state/agent-*.json`.
- The timed guard test allows 30 ms instead of 25 ms for an `Edit`, `Write` or `Read` inside the step. The guards did not change.

### Fixed
- The refusal for a missing test command, the instruction-file blocks, the worker rules and `/rr-build` named `.ai/policies/testing.md` as the place for the test commands; they are read only from `.ai/policies/verification.md`, and the texts now say so.
- While a dialog decision was open, the decision gate let `state.py decision show|settle|fallback` through only as a bare command. An agent that ran it as `cd <dir>; … decision settle --id D<n> 2>&1 | tail -3` was denied with the text that names settle as the way out, and every tool stayed locked until the human settled it from their own terminal. The human's pick had been recorded. The gate now strips one leading `cd <dir>` (`;` or `&&`), a trailing `2>&1` and one trailing `| tail` or `| head` (`-N` or `-n N`) before it checks the command. The `cd` is stripped only when its target is in the same project, the one whose `.ai/` holds the open decision. Anything else beside the command is still denied.

## [4.9.0] — 2026-12-16

### Added
- [Adaptive dispatch](docs/workflows.md#who-implements) is opt-in. Between tasks, run `setup.py workers --set adaptive=on` to let the coordinator choose how many permitted workers to launch. The task mode, configured cap, free slots and independent steps limit concurrency. A pending question pauses dispatch.

### Changed
- Codex Pro profiles use Astra 6.3 at high effort for the session and Luna for FAST agents. Plus uses Sol at medium effort and Terra for FAST agents.
- Eligible Claude Max, Ultra and Team Max installations use Fable 5.2 for the session and EXPERT tier when enabled. Choose `--fable no` to use Opus. The runtime gate can reroute eligible child launches to Opus while the parent session stays on its current model.
- The installer keeps a previously selected Pro tier when the login reports only `pro`. If it cannot determine the plan, it asks for one or stops before writing in `--yes` mode. Pass `--codex-plan` to choose explicitly.
- **Upgrade** with `npx riskrails@4.9.0` to update installed profiles. Run `/rr-setup --update` for project templates. On Codex, trust changed hooks again in `/hooks`.

### Fixed
- Installer tests now isolate Claude CLI detection from the host’s installed tools and decode UTF-8 menu markers across terminal reads. The wizard test reads one byte at a time to reproduce the split. Installer behavior is unchanged.

## [4.8.0] — 2026-12-14

This release includes the changes since 4.6.0. The 4.7.0 release did not reach npm.

Agents keep short notes about a project in a local store of their own, and the human decides which ones become rules. A project without notes sees no change: no notes file, no notes output.

### Added
- [Google Antigravity with Gemini](docs/installation.md#google-antigravity-with-gemini) can load the eight skills and two pre-tool checks via `agy plugin install .`. The state command recognizes Google sessions. Antigravity handles model selection, scheduling and dialogs.
- `/rr-status --routing` shows the installed Claude Code and Codex plans, models and effort for each tier. It reads local profiles and works without an active task.
- `state.py note`, the agent notes (see `docs/notes.md`): `put`, `show`, `search`, `retract`, `status`, `verify`, `import` and `export` for the agent; `bind` and `unbind` by the human's pick in the dialog or from a terminal; `rebuild` and `erase` from a terminal only. Every change adds a revision, a stale `--rev` is refused, a note with a recognisable secret is refused, and `import --check` says VERIFIED or NOT VERIFIED.
- Notes live in `.ai/local/` of the primary checkout (`notes.sqlite3` and a readable copy per note) and are never shared: not in git, the storage archives, the migration backup, the Postgres sync or `storage export`. Worktrees use the primary checkout's notes.
- Session text. At a session start the context guard prints a pointer to the notes and the bound rules (up to 1,400 bytes of rules); a subagent gets the rules without the pointer. Only a feedback note the human has bound is a rule.
- `state.py recall --goal` also lists the notes that touch the task's files or the goal's words.
- New denies in the guards: a tool, redirect or interpreter one-liner that writes `.ai/local/notes.sqlite3` or `.ai/local/notes/` is refused in every checkout; `note bind` and `note unbind` are human-only verbs and appear in the dialog only as `note bind|unbind NAME --sha <12 hex>`; `AI_UNATTENDED` never binds.
- `setup.py notes --auto-memory off|on` (Claude Code): `off` sets `autoMemoryEnabled` to `false` in `.claude/settings.local.json` of the primary checkout, and only after `note import --check` is VERIFIED for the project's memory directory; `on` removes the key. `/rr-setup` offers it.
- A choice for the model `architect` designs on. `/rr-spec` and `/rr-plan` run `state.py choice ask --kind architect`: the plan's strongest model for this task, STRONG for this task, or the strongest as the project default (the human then gets `setup.py workers --set architect=on`, refused while a task runs). The setting is `architect` = `ask` | `on` | `off` in `.ai/policies/workers.json`. The default `ask` means a new question for plans whose strongest model is above STRONG; nothing is asked when the two are equal, and `off` stops the question and keeps STRONG. The runtime gate is unchanged, so an EXPERT launch may still need a permission confirmation, also with `on`.

### Changed
- The test suite reuses installer fixtures and consolidates duplicate cases. See the [measurements](docs/sdlc/specs/slim-test-suite.lessons.md#measurements).
- `hooks/runtime-gate.py` is split into an entry and `hooks/guard/runtime_*.py` modules (refactor only: the behaviour is unchanged, no speed claim).
- `safety.md` and `security.md` in the shipped templates name the notes store.
- **Upgrade:** run `npx riskrails@4.8.0`; `/rr-setup --update` brings the new `safety.md` and `security.md`. On Codex a changed hook is skipped until you trust it again in `/hooks`.

### Fixed
- Release checks now supply their own Codex installation marker, avoid changing access times while checking imported notes and disable background Git maintenance in temporary regeneration repositories.
- `choice ask` no longer writes to a task handed to the other runtime (exit 7).
- `answer --via self` is refused for the workers, research and architect picks on a topic: they are the human's. A script must use `--via prose` or `--via picker`.
- `choice set` also answers the pending question and closes its dialog, so `verify` and `close` no longer stop on it. A topic pick is recorded as relayed, not as the model's own.
- The printed "project default" command carries `--root`, `questions --sync --topic` announces it too, and `setup.py workers --set` refuses a root without `.ai/`.
- Simplify: a pass that was picked but not started is reported as such, and after a passing review the next action names `/rr-ship`. `/rr-review` runs the one-call `review --verdict pass … && close` only when the simplify question prints `simplify=skip` or `simplify=done`.
- `start` no longer hangs on a large plan whose steps share a file; the cycle refusal explains the implied order; `start --amend` refuses `--choice` and `--from-topic`.
- A malformed `workers_level` falls back to the default instead of crashing; `steps --json` lowers the workers' tier to BALANCED when three or more may run at once.
- `architect=on` without a plan profile resolves to `off`; a task started before 4.6 is no longer offered the command that turns workers on.
- `/rr-plan` asks the research question before entering plan mode, and `/rr-build-all` points to `workers.md` for the waves and fixers instead of repeating them.

## [4.6.0] — 2026-12-03

You choose who implements: the session, or parallel light workers on file-disjoint steps. Planning runs in the runtime's plan mode, a simplify pass is offered before close, and the plan names follow the current Claude and ChatGPT plans.

### Added
- `state.py review --unlimited --by <name>`: past `REVIEW_BUDGET` the human can lift the review limit for one task, from their own terminal or as the second question of the same dialog. Later passes are ordinary reviewer verdicts, checked against their FINDINGS block. An unattended run cannot lift it, and `SUITE_BUDGET` is unchanged. The lift is journaled as `review_budget_lifted` and shown in `status`, the handoff and `task.md`.
- Parallel light workers, optional. `.ai/policies/workers.json` (missing = `ask`) says whether workers implement file-disjoint steps or the session does, whether research readers run before a stage, and whether a simplify pass runs before close; `setup.py workers --set …` and a new round of `/rr-setup` write it. `state.py choice show|ask|set` resolves and records the pick for a task or a topic, and `start --from-topic` / `--choice` carry it over. A task in flight at the upgrade keeps running without workers.
- The number of workers at once comes from a level (`low` 2, `medium` 4, `xhigh` 6, `max` the runtime's limit): the project's, else the plan profile's. `steps --json` prints it as `cap`, with its source and any clamp.
- `/rr-plan` plans guarded and full tasks, and `/rr-spec` brainstorms, in the runtime's plan mode. `start --plan-doc PATH|-` stores the approved plan with the task.
- `/rr-ship` offers Simplify or Skip before close (`simplify: off` removes the question).

### Changed
- Plan ids follow the current plan names. Claude: `pro | team-pro | team-max | max | ultra | balanced-max`; the Max 20x plan is now `ultra` (label "Ultra"), and `max20`, `max-20x` and `max_20x` stay as aliases wherever a plan is given or read — `--plan`, `profile.json`, `drift-ack.json`, `state.py profile set`. An install recorded as `max20` on an Ultra account reports `same`, not drift. `profiles/max20.json` is now `profiles/ultra.json`.
- Codex: `free | go | plus | pro-100 | pro-200 | pro-500 | business | balanced-max`. `profiles/codex-pro.json` is now `profiles/codex-pro-200.json`, with `codex-pro-100.json` and `codex-pro-500.json` on the same token budgets, and new `codex-go.json`, `codex-free.json` and `codex-business.json` (the team, business, enterprise and edu logins, which used the Pro profile before). `--codex-plan pro` is refused — the account's login does not say which Pro it is — and an install recorded as `pro` reports drift: `state.py profile detect`, the installer and the drift dialog offer pro-100, pro-200 and pro-500, and the tables stay today's until you pick. A Codex `free` or `go` login is recognised instead of reading as unknown.
- Every profile carries `riskrails.workers.level` (Claude pro low, max medium, ultra xhigh; Codex go and plus low, pro-100 and business medium, pro-200 and pro-500 xhigh, free off).
- Codex profiles name the current models: `gpt-6.1-terra`, `gpt-6.2-sol`, `gpt-6.2-astra` and, for FAST on BalancedMax, `gpt-6-luna`. `profiles/codex-models.json` lists the confirmed ids with their source and date, and a test refuses a profile that names any other.
- **Upgrade:** run `npx riskrails@4.6.0`; on Codex pick your Pro tier. One flag value no longer works: `--codex-plan pro` is refused, so a script that passes it names `pro-100`, `pro-200` or `pro-500`. The old Claude names (`max20`, `max-20x`, `max_20x`) still work.

## [4.5.0] — 2026-12-02

A project chooses where its riskrails record lives and what of it git sees: files as before, or one SQLite database, kept local or shared through PostgreSQL. A project with no `.ai/policies/storage.json` behaves byte for byte as in 4.4.0.

### Added
- Five storage modes in `.ai/policies/storage.json`: `files-local`, `files-shared-light`, `files-shared-full`, `db-local` and `db-shared`. They differ in what git sees (the knowledge under `.ai/policies/`, `.ai/rules/`, `.ai/project/` and `docs/sdlc/`, with or without topic questions and the record); the hot state (the current task, the session, decisions, the consent ledger, the handoff) is never tracked.
- `state.py storage show|export|set|migrate|sync|doc`. `show` prints the mode, the store, the database, the backups and the remote; `export` reads the record out of the active store byte for byte; `set` changes the mode when no data moves and otherwise exits 9 naming `migrate`; `migrate` is a dry run, or `--apply`, and moves the originals into `.ai/local/backup/` without deleting anything; `doc` puts in or shows a file an agent authors under `.ai/reports/<id>/`.
- In the DB modes the hot state, journal, `task.md`, verify logs, consent ledger and close archive live in `.ai/local/riskrails.sqlite3` (Python standard library only) and a light task leaves no file under `.ai/state/` or `.ai/reports/`. The consent lines are hash-chained.
- The memory record lives in the database in a DB mode, and the hooks read it there.
- Postgres sync for `db-shared`: `state.py storage sync [--push-only | --pull-only | --status]`. `psycopg` is optional and loaded only when a sync runs. The connection string comes from `RISKRAILS_DB_URL` or from `.ai/local/storage.json` (mode `0600`) and is never printed. `RISKRAILS_DB_SYNC=0` turns off the push at close.
- A managed `.gitignore` block for the chosen mode. `/rr-setup --update` keeps your `storage.json` and re-applies the block only when that file exists.
- `/rr-setup` asks the storage question in its own rounds: round S (keep, or a local mode) and, behind a second deliberate pick, round S2 (the sharing modes).

### Changed
- A storage switch, including a sharing mode, may now be the exact command the human picked in the `/rr-setup` dialog, run verbatim and once (`.ai/policies/safety.md`). `storage set` and `storage migrate --resume|--abort` have no dialog route, and the `memory` verbs keep their terminal-only routes.
- In a DB mode every hook reads the hot state from the database. Each hook call adds one stat of the database file and, when it exists, one read of about 1.5 to 3 ms; the files modes pay one failed stat.

### Security
- New denies: reading `.ai/local/storage.json`, which can hold the connection string, and writing the database through the `sqlite3` command line or an interpreter one-liner.
- The database and its `-wal` and `-shm` files are `0600`, and a `.ai/local/` the plugin creates is `0700`, because the database holds the session prompt and the handoff.
- **Upgrade:** the skills and hooks come with the plugin update (`npx riskrails@4.5.0`); `/rr-setup --update` brings the new `.ai/policies/safety.md`, and an edited copy waits for you. Switching to a DB mode is your choice: `state.py storage migrate --to db-local --apply` from your terminal, or the `/rr-setup` dialog.

## [4.4.0] — 2026-11-30

The lessons of the 4.3.0 build go into the base workflow: each brief carries the rule that would have saved a round, a wrong step can be widened in place, and the model's own pick is recorded as its own.

### Added
- `state.py start --amend --step <id> [--files "+a"] [--tests "+t"] [--after "+s9"] --why "…"` widens one step that is not done yet: files, tests and `after` edges are appended, never removed. A done or unknown step, a cycle, a self edge or an entry starting with `-` is refused, and a refusal writes nothing. In batch, an implied edge is printed as `ordered:`. The file-only `start --amend --files` is unchanged.
- `state.py answer --topic SLUG Q1=B --via self` records the model's own pick on a topic question as `by <runtime> via self`; `questions --sync` keeps the line. A task's question keeps today's routes, and `--via self` without `--topic` is refused.
- A standing lessons file: `/rr-build-all` copies `skills/project-init/templates/lessons.md` to `docs/sdlc/specs/<slug>.lessons.md`, adds one row per step and a totals row before `/rr-ship`; `/rr-spec` reads the last one before its first question.
- `/rr-spec` has a refine path for an existing spec, and reads `.ai/policies/`, the constitution and the ADRs first; `/rr-plan` revises an existing plan instead of copying the template over it.
- `tools/state-partition.py --write` fills `kind`, `signature` and `value_hash` from `rr_state/*.py` and appends new names, printing `added:` and `PROBLEM:`; it never deletes. `tools/sync-version.py` also sets and checks the version in `README.md`, `docs/installation.md` and `docs/getting-started.md`.

### Changed
- `state.py ask` prints only the questions it added, then `N pending: Q1, Q3`; the full list stays on `state.py questions`.
- The implementer contract: edit with the runtime's file tool, one file per call, never a heredoc or `sed -i` (the Bash guard refuses a command over 4096 characters naming a guarded path or a `state.py` verb); pinning tests are adapted before the first run; the RESULT gains `interfaces_for_<step>:`.
- The planner and `/rr-plan` grep `tests/` and `tests/fixtures/` for every text a row changes and put every hit into that row's files. A `/rr-build-all` fixer writes its test first and reports `failing_before:`.
- The spec template asks a requirement that moves, overwrites or deletes a user's files for its failure cases; the `testing.md` template says a pty test waits for its output with a timeout and never sleeps.
- **Upgrade:** the spec and lessons templates and the skills come with the plugin update (`npx riskrails@4.4.0`); `/rr-setup --update` brings the new `.ai/policies/testing.md`, and an edited copy waits for you.

## [4.3.0] — 2026-11-15

A user without a terminal takes a task's routine decisions from the question dialog and sees what waits on them; the installer is one step wizard with a review before it writes, and an uninstall.

### Added
- `batch on` through the dialog: `state.py batch on --by` without a pick opens a "Batch" decision, and the command the human picks runs verbatim, once, in the same session; the `batch_set` event records the consent.
- `state.py decision open --kind install --command "npx riskrails@X.Y.Z --yes"` offers an update in the dialog. It is refused with the dialog off and, as `INSTALL_DURING_TASK`, while a task is in flight. With the dialog on the update notice reads `Say "update RiskRails" and the session asks you in the dialog`, and the session's own context names the command.
- Every command a dialog offers has a description in plain words — what an approval, a commit, a push, a run past the budget or an install does — where it read "the session runs exactly this, once"; the budget questions say how many runs or passes the task allows.
- What waits on you: the statusline shows the task, its mode and stage and `waiting on you: D3 Q2 G1`; `/rr-status` and `state.py status` open with `waiting on you: …` or `waiting on the agent: …`, and `status --json` has a `waiting` key. With no task and no open decision both are as before.
- The installer's wizard on a terminal: one screen per step with a stepper, back, a description of the highlighted option and runtime checkboxes; a review screen with the dry run's text and the equivalent flag command before anything is written; a final box with the next step. Colour goes to a terminal's stderr only and `NO_COLOR` turns it off; `TERM=dumb` and `RISKRAILS_MENU=off` give the typed prompts.
- `npx riskrails --uninstall`: its hook entries and the settings keys that still equal what it wrote are removed first — each removed key is printed, with the oldest settings backup, where an earlier value of yours may be — then what the installer shipped moves under `backups/<stamp>/`. The earlier statusline comes back, and what stays is printed: changed settings keys, Codex `config.toml`, the plugin, every project's `.ai/`. Nothing is deleted; a move that fails stops the run with what was done and what is left, and a second run finishes it.
- Tight code: the implementer contract asks for the simplest version that passes the step's tests and gives no leave to add a dependency; both reviewer lists name padding — last, MEDIUM at most, three findings — and a dependency without its line in the plan; a full-mode review ends with `## READ FIRST`, which `/rr-ship` shows before the approval; the coding policy template has three lines on what a function is. From a reading of `LearnPrompt/andrej-karpathy-skills` (MIT): the ideas, reworded, no text copied.
- `docs/glossary.md`, and `docs/dialog-probe.md`: the checklist for Remote Control, the desktop app and the web, not filled yet.

### Changed
- With the dialog on, a refusal names the dialog before the terminal: the Stop hook's fallback ("Reply in this chat …"), `CONSENT_REQUIRED`, the `approve` refusal of the guard and of `state.py`, the mode, batch, suite-budget and review-budget refusals, the gate and its questions. With the dialog off, and under `AI_UNATTENDED`, every text is the one of 4.2.0.
- `/rr-build` and `/rr-spec` put a question through the runtime's question tool when no decision is pending, and record the pick with `answer --via picker`.
- A second backup of a day goes to `backups/<date>T<HHMMSS>/` (then `-2`, `-3`), where it used to share the first one's directory.
- On a terminal a flag such as `--plan max` selects the answer of its wizard step and the step is still shown. Without a terminal, and with `--yes`, the installer's output is byte for byte that of 4.2.0.
- **Upgrade:** `/rr-setup --update` replaces an unedited `.ai/policies/coding.md` with the new template; an edited copy waits for you.

### Fixed
- An `npx riskrails@… --yes` pick stayed unspent after it ran, so its decision stayed pending and held every tool. The decision gate now records its use, as it does for a git pick.

## [4.2.0] — 2026-11-13

A task seal that changed many files fits one line again (#74), the agent record is local by default, and a version bump merged to `main` is tagged, published and released by CI.

### Fixed
- `memory export` wrote the seal of a task that changed many files over `LINE_MAX_BYTES`, which `memory redact` could not reach and which blocked every push (#74). A seal whose `changes` list makes it too long now keeps the longest prefix of `changes` that fits and says so in `changes_truncated {rows, added, deleted}` and `truncated`; only `changes` is capped, so a seal whose other fields (a huge `files` list) are over the limit still needs a redact. An over-long line already in a package is read and kept, so V1 names it with the `state.py memory redact <rid> --field <field>` that shortens it.

### Changed
- The agent record is local by default: a new project's `.gitignore` ignores `.ai/memory/` and `.ai/reports/`; `.ai/project/` stays in git. The record is shared exactly when git does not ignore `.ai/memory/`. `state.py memory enable --share git` (the human's own terminal, no dialog route) opts in and installs the pre-push hook; `--share local` opts out. For a local record the pre-push hook exits 0 and `memory verify --fresh-clone` exits 2; `--range` and `--tree` (the CI form) still validate what the checked commits carry.
- **Upgrade:** `/rr-setup --update` appends the two ignore lines to an existing project, unless the negations are already there, and prints a hint. Files git already tracks stay tracked, and while the ignore lines are in, the pre-push hook no longer checks pushes of them: untrack them with `git rm -r --cached --ignore-unmatch .ai/memory .ai/reports` (yours to run; on every other clone, copy the two directories aside before pulling that commit), or keep sharing with `state.py memory enable --share git`.

### Added
- Automatic release: a version bump (`package.json`) merged to `main` is tested, tagged `vX.Y.Z`, published to npm and released on GitHub, with this file's section for the version as the notes (`tools/changelog-section.py`; a missing or empty section fails the release). Pushing a tag by hand still works. The header of `.github/workflows/npm-publish.yml` says how to recover after a red verify.

## [4.1.0] — 2026-11-11

The installer asks with arrow-key menus on a terminal, and `/rr-setup` asks its choices — project memory and its SQLite index among them — in one dialog.

### Added
- On a terminal the installer asks each question as a menu — runtime, plan, Fable, context, statusline, Codex plan — with the proposal highlighted: the detected or recorded runtime, plan, statusline and Codex plan, and the defaults Fable `yes` and context `default`; ↑/↓ (or k/j), Home/End or 1–9 move, Enter confirms, Esc, q or Ctrl-C stop with nothing written (exit 130). A flag skips its menu; `--yes` or no terminal asks nothing and prints what 4.0.1 printed; `RISKRAILS_MENU=off` (or `TERM=dumb`) brings back the typed plan question. New `bin/menu.js`, no npm dependency.
- `/rr-setup` asks its choices in one dialog before any work: runtime, survey depth, `verify_command` and project memory, only the ones not set yet; `/rr-setup --options` asks them all again. With the dialog off, an unattended run or an unverified Codex tool the questions stay prose. New: `setup.py options --json|--open [--all] [--skip KEY]`, and `state.py decision open --kind setup --spec FILE|-`, which opens all of a round's decisions or none; settling one prints `SETUP_PICK key=value`.
- Project memory from setup: off, packages, or packages with the SQLite index. A picked `state.py memory enable` runs through the dialog route — verbatim, once, inside the pick window, in the same session — and prints `memory: via dialog (consent C<n>, decision D<n>)`. `disable`, `cleanup`, `pack`, `redact` and `migrate --move-logs` have no dialog route.
- `scaffold-ai.sh --runtime none`: `.ai/` and its `.gitignore` lines, no instruction file.

### Changed
- On a terminal with the menu on and no detected Claude plan, Enter installs the highlighted plan (`team-pro` for a Team org, else `pro`) instead of exiting. Without a terminal, or with `RISKRAILS_MENU=off`, it still exits as before.
- The consent-label allowlists (`rr_state/labels.py`, `hooks/guard/dialog.py`) accept `state.py memory enable [--author S] [--period P] [--index none|sqlite]` and no other `memory` verb; `docs/local-memory.md`, the `safety.md` template and the R36 spec say so.

## [4.0.1] — 2026-11-11

The first 4.0 on npm. `v4.0.0` was tagged but never published: its release verify failed on a clean checkout. Everything under 4.0.0 below applies; install `npx riskrails@4.0.1`.

### Fixed
- Three fixture files of `tests/fixtures/regenerate/v3.1.0-edited/` were hidden by the fixture's own `.gitignore` and never committed, so `test_regenerate` failed on a fresh clone. They are tracked now, and `tests/test_fixtures_tracked.py` fails when any fixture file is ignored by git.

## [4.0.0] — 2026-11-04 [not published]

Breaking. riskrails regenerates a project's files from the plugin and converts nothing. **Run `/rr-setup --update` in each project right after installing 4.0** (install 4.0.1: this version was not published): until then the project's old shapes are not read, so a project weighs without its `domain.modules` (lighter), finds no `verify_command`, and a task still in the old `current.json` is not scope-guarded. Reinstall both routes you use, `npx riskrails@4.0.0` and the plugin install: they are separate copies.

A tree that still holds an old shape (`current.json` without `state.json`, `risk-tiers.json` without a weight table, an old `claude-agentic` or `Codex-agentic` marker) is refused (`KEPT_UNREADABLE`, exit 6, naming the file); any other older tree is regenerated without the conversions it missed. So a project last updated before 3.1.0 goes through 3.1.0 first: install `npx riskrails@3.1.0`, run `/rr-setup --update` with it, then install 4.0.0 and run it again.

### Removed
- `/rr-setup --adopt`, `adopt.py`, `adopt-map.json` and the `--mode`, `--tool`, `--split-request`, `--split`, `--diff` and `--cleanup` flags of `update.py` (they exit 2). A project's own toolbox is no longer inventoried into `policies/toolbox.md`.
- The migrations `0001` to `0011` and the schema ladder. `.ai/VERSION` is 12.
- The one-version fallbacks: the `current.json` reads, the `CLAUDE_AGENTIC_*` environment names, the old `claude-agentic` home and markers, `dependency_instruction_patterns`, the runtime-gate `LEGACY` and `--as` names and the `CLAUDE_FABLE_GATE*` variables, and the claude-routing / "Model allocation" block migration.
- The alias skills `ai-status`, `sdlc-intent`, `sdlc-plan` and `sdlc-spec`, and the `SKILL.md` of `ai-task`, `project-update`, `ai-init`, `project-init`, `usage-report` and `ai-audit` (their code and templates stay: the `rr-*` skills read them). Use `/rr-setup`, `/rr-setup --update`, `/rr-setup --audit`, `/rr-build`, `/rr-spec`, `/rr-plan`, `/rr-status` and `/rr-status --cost`. The installer moves `skills/{status,ai-status,sdlc-intent,sdlc-plan,sdlc-spec}` out of the home into `backups/<date>/skills/` (the dry run prints a `retire:` line first).
- `skills/project-update/migrations/**` from the weight hints.

### Changed
- `/rr-setup --update` regenerates: a file that is a version the plugin once shipped is replaced; an edited one is a `regenerate?` row that waits for `--confirm-delete` (exit 5, `CONFIRM_REFUSED`, without a human), and its original is copied to `.ai/reports/project-update-<date>/original/` first.
- The weight is the plugin's table plus `.ai/policies/weight.project.json`, the project's own changes laid over it; `weight.md` is rendered from both. `.ai/policies/verification.md` is the only source of `verify_command`, `step_test_command` and `e2e_command`. A project that still has the mixed `weight.json` and `testing.md` gets the two files split out of them once, by the first `/rr-setup --update`.
- The shared stubs `ai/workflows/{feature,bugfix,hotfix,investigation,refactoring}.md` and `ai/agents/manager.md` are removed; the shared set is 25 files.
- The template history is rebuilt; the README test count and the router template (`weight.md` and `weight.project.json`) follow.

### Kept
- The installer's fable-gate sites stay: the statusline wrapper rewrite, the replacement of fable-gate hook entries by runtime-gate, and the retirement of the `fable-gate.py` shim. A settings file written before the runtime gate would otherwise keep a hook that points at a retired file, an error on every tool call. The `fable-gate=` label of the dry run stays with them.

## [3.2.2] — 2026-11-02

### Changed
- CI and release workflows use `actions/checkout@v7`, `actions/setup-node@v7` and `actions/setup-python@v7`, which run on Node.js 24 (GitHub deprecated Node.js 20 for actions). Nothing shipped in the package changed.

## [3.2.1] — 2026-11-02

3.2.0 was tagged but never published: its release job failed before the publish step. 3.2.1 is the first published version with the changes listed under 3.2.0.

### Fixed
- The full test suite is green again on Python 3.12, the release Python. Three state.py tests depended on the Python version or the checkout path: the partition's value hashes (now `ast.unparse`), argparse's usage wrapping, and the byte offset `ledger_pos`. Nothing shipped changed.

### Changed
- The smoke gate on every pull request also runs `test_state_layout.py` and `test_state_characterization.py` on Python 3.11, 3.12 and 3.13.

## [3.2.0] — 2026-11-01 (not published)

### Changed
- The plugin's two-line statusline replaces your statusline command by default. The replaced command is printed, kept in `~/.claude/riskrails/statusline.json` and in the dated settings.json backup; `--statusline own` restores it once, on the run that switches to own.

### Fixed
- `decision open` names an open twin (DECISION_DUPLICATE) before the four-question limit, so a twin at the limit takes one round trip, not two; `update --apply` reads a too-deep `migration.json`, and a too-deep policy unchanged since install, as malformed instead of tracebacking.
- Installer: `--statusline own` restores the replaced command only on the switch to own; a `--then` you removed by hand no longer comes back on the next update.
- Installer: a malformed `--then` tail is no longer recorded over the command already kept in `riskrails/statusline.json`.
- Path guard: `.claude/riskrails/statusline.json` is protected config — an agent's Write or Edit is denied, in a task or not.
- Statusline: a NaN or infinite percentage, cost or context size skips that part only; the rest of both lines is still printed.
- Quota record: a NaN or infinite weekly or 5-hour percentage is no reading; it is no longer stored in `runtime-gate.json`.
- Dialog: a second open decision with the same question text is refused in every opener, not only `decision open` — a repeated `state.py ask` stays on the `[Answer]:` file route instead of opening a twin the dialog cannot answer. A twin another session opened names `decision fallback --id` instead of saying to send it.
- `/rr-setup --update` and `--adopt`: a JSON file nested too deeply to parse takes the same path as malformed JSON (skipped, a conflict, or a refusal that names the file) instead of a traceback.

## [3.1.0] — 2026-10-30

Project schema 10 → 11: run `/rr-setup --update` after upgrading.

### Changed
- `/rr-setup --update` re-renders `.ai/policies/weight.md` from `weight.json` instead of merging it — no more conflict on every update.
- `/rr-setup --update` proposes cleanup of closed-task logs and stale task records (`[cleanup]` rows); nothing is deleted without `--apply --confirm-cleanup NAME`.
- The SDLC `TEMPLATE.md` files (intent, spec, plan, ADR) come from the plugin; a project's own copy still wins.
- `testing.md` gains `bite_codes` (default `1`) so `verify --expect fail` works with pytest, phpunit, cargo.
- CI in two tiers: smoke on pull requests, the full suite on release tags; lint fails on errors or a score under 9.9.
- Texts speak of modes instead of T0–T6 and name the `/rr-*` commands. Python 3.11 is the stated floor.

### Fixed
- Path guard: human-only `--by` forms (`verify`, `review`, `reject`, `start --mode light`) and `--confirm-cleanup` are denied to the agent; `--mode` abbreviations and a leading BOM no longer slip past.
- `state.py`: the documents rule, light weighing of non-document globs, atomic writes on abandon and archive, `status` re-reading questions.
- `update.py`: router sections stay in place, symlinked targets are re-checked before delete, bad `RISKRAILS_NOW` exits 2.
- `sensors.py` handles a project below the git top level; `setup.py` skips links that resolve outside the project.
- The update notice records `checked_at` before fetching and caps the read.
- Deterministic CI: directory order, bash 5.2 output and timing budgets (`AI_TIMED_FACTOR`).

### Removed
- `.ai/policies/risk-tiers.json` and `risk-tiers.md`. Migration 0011 proposes deleting your copies (originals kept under `.ai/reports/project-update-<date>/original/`); confirm each with `--apply --confirm-delete NAME` in your own terminal.

## [3.0.1] — 2026-10-30

- Releases run from a `vX.Y.Z` tag: tests, npm publish with provenance, GitHub Release; `tools/sync-version.py` keeps the manifests in step.
- A SessionStart notice reports a newer `riskrails` on npm.
- pylint errors and fresh-checkout test failures fixed.

## [3.0.0]

- Renamed from `claude-agentic` to `riskrails`.
- Risk tiers replaced by the weight and three modes (light, guarded, full); `/ai-*` and `/sdlc-*` become `/rr-*` (old names kept as aliases).
- Guards in one Python process; task state in `.ai/state/state.json`. See "Upgrade to 3.0" in the README.

[4.10.2]: https://github.com/vanssata/claude-agentic-sdlc-module/compare/v4.10.1...v4.10.2
[4.10.1]: https://github.com/vanssata/claude-agentic-sdlc-module/compare/v4.10.0...v4.10.1
[4.10.0]: https://github.com/vanssata/claude-agentic-sdlc-module/compare/v4.9.0...v4.10.0
[4.9.0]: https://github.com/vanssata/claude-agentic-sdlc-module/compare/v4.8.0...v4.9.0
[4.8.0]: https://github.com/vanssata/claude-agentic-sdlc-module/compare/v4.6.0...v4.8.0
[4.6.0]: https://github.com/vanssata/claude-agentic-sdlc-module/compare/v4.5.0...v4.6.0
[4.5.0]: https://github.com/vanssata/claude-agentic-sdlc-module/compare/v4.4.0...v4.5.0
[4.4.0]: https://github.com/vanssata/claude-agentic-sdlc-module/compare/v4.3.0...v4.4.0
[4.3.0]: https://github.com/vanssata/claude-agentic-sdlc-module/compare/v4.2.0...v4.3.0
[4.2.0]: https://github.com/vanssata/claude-agentic-sdlc-module/compare/v4.1.0...v4.2.0
[4.1.0]: https://github.com/vanssata/claude-agentic-sdlc-module/compare/v4.0.1...v4.1.0
[4.0.1]: https://github.com/vanssata/claude-agentic-sdlc-module/compare/v3.2.2...v4.0.1
[4.0.0]: https://github.com/vanssata/claude-agentic-sdlc-module/compare/v3.2.2...v4.0.0
[3.2.2]: https://github.com/vanssata/claude-agentic-sdlc-module/compare/v3.2.1...v3.2.2
[3.2.1]: https://github.com/vanssata/claude-agentic-sdlc-module/compare/v3.2.0...v3.2.1
[3.2.0]: https://github.com/vanssata/claude-agentic-sdlc-module/compare/v3.1.0...v3.2.0
[3.1.0]: https://github.com/vanssata/claude-agentic-sdlc-module/compare/v3.0.1...v3.1.0
[3.0.1]: https://github.com/vanssata/claude-agentic-sdlc-module/compare/v2.0.2...v3.0.1
