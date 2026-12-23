# Installation

For a pinned checkout, preview each target in a disposable home before applying:

```sh
node bin/riskrails.js --target codex --codex-plan pro-100 --dry-run
node bin/riskrails.js --target claude --plan team-max --fable no --dry-run
```

Apply the same flags without `--dry-run`, repeat to check idempotence, then
restart the client. Inspect its session model, `state.py profile --tier` for
each tier and `/rr-status --routing`. `profile detect` establishes plan
compatibility only; it does not prove the installed routes or client model.
Updating installed profiles is separate from `/rr-setup --update`, which updates
the project templates. If an install is interrupted, retry the same pinned
release and flags, or restore its backups with the previous installer version.

For [Google Antigravity with Gemini](#google-antigravity-with-gemini), use the native plugin below.

One command installs RiskRails into Claude Code, Codex, or both. Pin the
version: `npx riskrails` alone runs whatever was published last, and the hooks
it installs see every command an agent runs.

```bash
npx riskrails@4.10.2                       # detects Claude Code, Codex, or both, and updates each
npx riskrails@4.10.2 --target codex        # auto | claude | codex | both
npx riskrails@4.10.2 --dry-run             # print what would be written, write nothing
npx riskrails@4.10.2 --home ~/alt-claude   # another Claude home (--codex-home for Codex)
npx riskrails@4.10.2 --all-instances --dry-run
npx riskrails@4.10.2 --all-instances --yes

# Claude-side options. The plan is detected from ~/.claude.json (organizationRateLimitTier
# tells Max 5x from 20x; a Team account by its seat) and, on a terminal, proposed for you
# to confirm with Enter; --yes takes the detection, or the plan recorded last time, without asking:
npx riskrails@4.10.2 --plan pro            # Pro: opusplan session, opus pinned for STRONG and EXPERT
npx riskrails@4.10.2 --plan team-pro       # Team, Standard seat: the pro profile with the Team label
npx riskrails@4.10.2 --plan team-max       # Team, Premium seat: the max profile, Fable session when enabled
npx riskrails@4.10.2 --plan max            # Max 5x: Fable [1m] session when enabled
npx riskrails@4.10.2 --plan ultra          # Ultra (was Max 20x; max20 still works): max's settings, EXPERT twice per task without asking
npx riskrails@4.10.2 --plan max --fable no # no Fable anywhere; architect inherits the Opus session
npx riskrails@4.10.2 --plan balanced-max   # BalancedMax: only the session is strong (Opus 5.5, 200k); readers on Haiku,
                                          # judgement on Sonnet, reviews on Opus, EXPERT at high, no Fable, no xhigh;
                                          # also picks the Codex balanced-max profile (Sol session, readers on Luna)

# Codex options. If the saved plan and ~/.codex/auth.json cannot identify the tier,
# the installer asks you to choose. With --yes it stops before writing.
npx riskrails@4.10.2 --codex-plan plus     # Plus: Sol at medium, three agent threads, Astra at high, no xhigh
npx riskrails@4.10.2 --codex-plan pro-200  # Pro 200: Astra 6.3 at high, six agent threads, Astra at xhigh; pro-100 and pro-500 share its budgets;
                                          # free, go and business have profiles too; plain `pro` is refused (pick the tier)
npx riskrails@4.10.2 --codex-plan balanced-max  # Pro's budgets, Sol session, FAST readers on Luna, Astra at high

# Context (both runtimes):
npx riskrails@4.10.2 --context economy     # the plan's compaction window (800 000 Max, 300 000 Pro); the guard also blocks
npx riskrails@4.10.2 --context default     # the default: each runtime's own window and compaction; the guard only warns
npx riskrails@4.10.2 --statusline-context no  # no model and context line in the statusline (default yes)
npx riskrails@4.10.2 --statusline own         # Claude: keep your own statusline command (from 3.2.1; default riskrails: the plugin's)
```

**Menus on a terminal (from 4.1.0).** Each question is a menu in this order:
runtime, plan, Fable, context, statusline, Codex plan. The proposal is highlighted
— the detected or recorded runtime, plan, statusline and Codex plan; Fable `yes`
and context `default`. ↑/↓ (or k/j), Home/End or 1–9 move, Enter confirms, and
Esc, q or Ctrl-C stop with nothing written (exit 130). Enter through every menu
installs what detection proposes; with no detected Claude plan that is `pro`
(`team-pro` for a Team org). A flag skips its menu. `--yes` or no terminal asks
nothing; `RISKRAILS_MENU=off` (or `TERM=dumb`) brings back the typed plan
question, where Enter on an undetected plan exits as in 4.0.

**The wizard (from 4.3.0).** On a terminal the menus above are one wizard, drawn
with colour: a stepper line (`step 3 of 6 · runtimes › plan › [context] ›
statusline › codex plan › review`), the choices with a one-line note each, and
the keys at the bottom. The steps are runtimes (Space toggles each, nothing
checked asks again), plan, Fable (only on Max, Ultra and Team Max), context,
statusline, Codex plan, then the review; the steps a choice makes irrelevant
are left out. A flag you pass only pre-selects its answer; the wizard still asks. Keys: ↑/k and ↓/j move, Home/End, 1–9 jump, Space toggles
(runtimes), Enter or → confirms, ←, h or Backspace goes back one step, and Esc, q
or Ctrl-C stop with nothing written (exit 130).

The last step is the review: "Review — nothing is written until you pick
Install", the text `--dry-run` prints for these choices, and
`same as: <command>`, then Install, Back or Cancel. Only Install writes. When it
is done a box ends the output with the next step (`/rr-setup` in a project) and
the same command again, for the next machine:

```bash
npx riskrails@<version> --target <t> [--plan P --fable F --statusline S] [--codex-plan P] --context C --yes
```

The wizard does not start, and today's menus and typed prompts apply, with
`--yes`, with no terminal on stdin, with `RISKRAILS_MENU=off` or `0`, with
`TERM=dumb`, with `--dry-run` and with `--uninstall`. Without a terminal or with
`--yes` the output is the same as in 4.2.0.

**Colour.** `NO_COLOR` set to anything non-empty, `TERM=dumb` or a stderr that
is not a terminal turn it off. Colour is written to stderr only; what goes to
stdout is plain.

Node 18 or newer and `python3` (Python 3.11 or newer) on `PATH` are required;
the installer stops with one line when either is missing. From a checkout, `node bin/riskrails.js`
takes the same flags. `./install.sh` only prints the `npx` line and exits 2.

### Multiple instances

A plain install or update discovers named directories such as `~/.claude-team`,
`~/.codex-work` and `~/.gemini-work` beside the defaults. Discovery checks
direct children of `HOME` for account files, a RiskRails profile, or the
Antigravity CLI directory or plugin. It skips symlink entries. Use
`--all-instances --dry-run` to preview the marked homes and
`--all-instances --target codex` to limit discovery to Codex.
For a standard Claude or Codex setup the installer still checks the CLI on PATH.
`--target both` selects Claude and Codex.

Explicit paths select only those instances. Repeat a flag for arbitrary names.
The installer also reads `CLAUDE_CONFIG_DIR`, `CODEX_HOME` and `GEMINI_HOME`.
The legacy overrides `CLAUDE_DIR` and `CODEX_DIR` take precedence over the
native variables. A home flag takes precedence over both.

```bash
npx riskrails@4.10.2 --home ~/.claude --home ~/.claude-team
npx riskrails@4.10.2 --uninstall --codex-home ~/.codex-work
npx riskrails@4.10.2 --uninstall --antigravity-home ~/.gemini-work
```

Claude reads `~/.claude.json` for the default home and `.claude.json` inside
each alternate home. Codex reads only that home's `auth.json`. If a login
is missing or a Pro tier is ambiguous, choose the plan for that home explicitly.
Antigravity manages subscriptions and model selection. Its home flag names
the Gemini directory containing `config/plugins`. RiskRails runs `agy plugin
install` or `agy plugin uninstall riskrails` with an isolated temporary HOME.

Each instance has its own update. If one fails, the command reports the path,
continues with the others and exits nonzero. Retry just that path after fixing it.

**Updating.** The same command updates in place: it backs up what it replaces
under `<home>/backups/<stamp>/`, never duplicates a hook entry, and never
overwrites your edits to `ai-git-guard.json`. The short form, for a machine
that already has a plan recorded:

```bash
npx -y riskrails@latest --yes              # in a terminal
! npx -y riskrails@latest --yes            # inside Claude Code or the Codex CLI
```

`--yes` keeps the recorded plan without a prompt; `-y` skips npx's own install
prompt. Then `/rr-setup --update` in each project ([project-update.md](project-update.md)).

The stamp names one run in one home: `backups/<YYYY-MM-DD>/` when that folder
does not exist, else `backups/<YYYY-MM-DD>T<HHMMSS>/`, else the same with `-2`,
`-3`. A backup never overwrites another.

Restart the runtime afterwards.

- **Claude Code**: `/skills` lists `rr-setup`, `rr-spec`, `rr-plan`,
  `rr-build`, `rr-build-all`, `rr-review`, `rr-ship` and `rr-status`;
  `/hooks` lists `ai-guard.py`, the one guard command.
- **Codex**: `/hooks` shows the hooks — **and you must review and trust them
  there before they run.** Codex does not execute a non-managed hook until it
  has been trusted, so until you do, nothing is being enforced.

## Uninstalling

```bash
npx riskrails@<version> --uninstall [--target T] [--home DIR] [--codex-home DIR] [--antigravity-home DIR] [--all-instances] [--dry-run] [--yes]
```

Only those flags go with `--uninstall` (any other exits 2). Without a terminal
it needs `--yes` or `--dry-run`; on a terminal it prints the plan and asks
`[y/N]`. `--dry-run` prints the plan and writes nothing.

For Claude and Codex, these are **moved** under `<home>/backups/<stamp>/`: the
agents, the hook files, the skills, `riskrails/` and `bin/claude-1m` (and the
`~/.local/bin/claude-1m` link, when it points at this home). These are
**edited**, after a copy of each goes to the same folder: our hook entries are
removed from `settings.json` (`hooks.json` on Codex); `statusLine` is put back
to your own command from `riskrails/statusline.json`; any other settings key is
removed only where it still equals what the recorded plan wrote; the managed
block is removed from `CLAUDE.md` (`AGENTS.md`). The edits come first, then the
moves, so a run that stops at a move leaves no setting pointing at a moved
hook. Our hook entries are found by the shipped file names, so they go even when
the hook files are already gone. Every settings key it removes is printed as
`removed: settings.json: <key>`, with one `earlier:` line that names the oldest
`settings.json` under `backups/`: a value of yours that the install replaced may
be there; nothing is restored for you.

A move that fails stops the run with one message (the path, the system's error,
what was done, what is left), exit 1. Move the rest by hand, or run
`--uninstall` again once the cause is gone: it finishes what is left.

These are **kept**, and printed as `kept:`: a settings key that differs from
what the plan wrote, the Codex `config.toml` values (the merge script has no
remove mode), the riskrails plugin, and every project's `.ai/`. The moved hook
directories can leave `__pycache__` folders behind.

A second run finds nothing to do and says so. Exits: 0 done, 1 error (for
example a settings file that is not valid JSON), 2 usage, 130 cancelled with
nothing written.

## Supported systems

The test suite runs on Linux (`ubuntu-latest`) in CI, on Python 3.11 to 3.13
and Node 22; the installer needs Node 18 or newer. The installer writes hook commands that use `$HOME` and
symlinks under `~/.local/bin`. No other operating system is tested.

## The plugin route

`/plugin install riskrails` (Claude Code) or the Codex plugin directory
installs the skills and the hooks from `hooks/hooks.json`. Run `npx riskrails`
as well: the plugin format cannot carry the agents, the plan profile, the
managed block or the settings. When the runtime records the plugin as installed
and enabled (Claude Code: `installed_plugins.json` at user scope and
`enabledPlugins`; Codex: `[plugins."riskrails@<marketplace>"] enabled = true`
in `config.toml`), `npx` registers none of the plugin's hooks and installs the
skills without their `SKILL.md`, so nothing loads or runs twice and the skills
still find their scripts under `~/.claude/skills/`. A plugin cache folder by
itself changes nothing: `npx` installs everything. With the plugin alone there
is no `ai-reviewer` agent, so a task whose mode needs a review has nothing to
run it with.

## Google Antigravity with Gemini

Use the Antigravity CLI (`agy`) and Python 3.11 or newer. From the root of
a RiskRails 4.10.2 checkout or the extracted npm package, run these commands.

```bash
agy plugin validate . --json
agy plugin install .
agy plugin list --json
```

Look for `riskrails`, eight skills and one hook group. The checkout can
produce warnings about `AGENTS.md` and `hooks/hooks.json`. These files serve
other clients. Antigravity reads `.antigravity-plugin/plugin.json` and the
top-level `hooks.json`. Check for errors before installing.

Open the project in Antigravity and run `/rr-status`. For a new project,
start with `/rr-setup` and use `--runtime gemini` for both scaffold commands.
This creates `GEMINI.md` and `.gemini/`. To remove the plugin run `agy plugin uninstall riskrails`.

### Coverage and limits

- Before a command, read, write or edit, `ai-guard.py` checks the mapped
  tool call against Git, path and task scope rules.
  `cap-large-read.py` checks `read_file` and `view_file`. Supply both
  `StartLine` and `EndLine` to request a bounded range.
- Antigravity manages model choice, context, dialogs and subagents.
  The npm installer targets and `/rr-status --routing` profiles remain
  specific to Claude Code and Codex. Explicit handoff targets also remain
  Claude Code and Codex. Google sessions have no RiskRails pending-decision
  hook or dialog recorder. Run approvals, commits and pushes in a human terminal.
- For review, delegate to a fresh native subagent using `ai/agents/reviewer.md`
  from the plugin. Discovery and design use `discovery.md` and `planner.md`
  in the same directory.
- The state command recognizes `ANTIGRAVITY_CLI`,
  `ANTIGRAVITY_CONVERSATION_ID` and `GEMINI_CLI`. Gemini support here
  runs through Antigravity. There is no standalone Gemini CLI extension.
- The default plugin location is `~/.gemini/config/plugins/riskrails`.
  Set `ANTIGRAVITY_PLUGIN_ROOT` to the installed plugin directory for
  a custom location. In an isolated worktree without `.ai/`, set
  `AI_PROJECT_ROOT` to the primary project directory. Git must confirm the linked checkout
  belongs to that repository for relative scope rules to apply.

## What it installs

| Source | Claude target | Codex target |
|---|---|---|
| `profiles/*.json` + `settings.common.json` | the plan's settings deep-merged into `settings.json` (model, effort, fallback, limits, hooks) | six managed keys in `config.toml` |
| `profiles/*.json`, resolved by `scripts/resolve-profile.py` | `~/.claude/riskrails/profile.json`: the tier table, the budgets, the dialog tool | `~/.codex/riskrails/profile.json` |
| `instructions/stub.md` | a managed block in `~/.claude/CLAUDE.md` | a managed block in `~/.codex/AGENTS.md` |
| `instructions/routing.md` | `~/.claude/riskrails/routing.md`, read on demand | `~/.codex/riskrails/routing.md` |
| `agents/*.md.tmpl` | `~/.claude/agents/*.md`, each tier's model and effort baked in from the plan | `~/.codex/agents/*.toml`, rendered by `scripts/render-codex-agents.py`, model and effort pinned per role |
| `hooks/*` | `~/.claude/hooks/`: `ai-guard.py` and `guard/`, `cap-large-read.py`, `context-guard.py`, `runtime-gate.py`, `dialog-gate.py`, `project-scaffold.sh`, `memory-pre-push.py`, the two defaults files, `ai-git-guard.json` seeded once | `~/.codex/hooks/` (no `cap-large-read.py`, no scaffold hook) + `hooks.json` |
| `skills/*/` | `~/.claude/skills/` | `~/.codex/skills/` |
| `ai/` | `~/.claude/riskrails/ai/`, the shared tree, and `riskrails/ai-path`, the resolver | `~/.codex/riskrails/ai/`, `riskrails/ai-path` |
| `bin/claude-1m` | `~/.claude/bin/claude-1m` on Max, linked from `~/.local/bin` when that exists | — |

The Codex install is a strict subset in one place: `cap-large-read.py` is not
installed there, because Codex's read tool is not on the hook path; the read
rule is prose in `AGENTS.md`. `context-guard.py`, `runtime-gate.py`,
`dialog-gate.py` and the guard are installed on both — Codex has
`UserPromptSubmit`, `PreCompact`, `SessionStart`, the agent events and `Stop`
too, so the handoff, the pending questions and the picks cross unchanged. One
file serves both; it reads its own location to know which runtime it is in.

`profiles/codex-{plus,pro,balanced-max}.json` is the machine-readable routing
contract, one file per ChatGPT plan — session model and effort, thread cap,
`[agents]` defaults, the four tiers and every role's tier and sandbox mode.
Both the agent renderer and the config merge read it, so there is one place to
change a Codex routing decision. [routing.md](routing.md) has the tables.

## Project survey files

On a new project, `/rr-setup` writes the survey to `.ai/project/context.md`,
`rules.md` and `known-risks.md`. The initial assessment remains separate.
Existing projects can keep their ten files. Preview the optional migration
with `/rr-setup --consolidate`. Applying it backs up the originals under
`.ai/local/backup/project-<ts>/`. See [how to migrate and resume](project-update.md#consolidating-a-legacy-survey).

## What loads on every turn

Context length is the running cost: an always-loaded instruction file is
re-read on every turn of every task. So the plugin keeps exactly one
always-loaded file per runtime, and it is short.

| Where | What it is | Budget |
|---|---|---|
| `~/.claude/CLAUDE.md`, `~/.codex/AGENTS.md` | the managed block: the rules an agent is unsafe without | 2 560 B |
| a project's `CLAUDE.md`, `AGENTS.md`, `GEMINI.md`, `.junie/guidelines.md` | the same block, project scope | 2 048 B |
| `~/.claude/riskrails/routing.md` | the model ladder, the context-guard thresholds, the guard list — read when a routing question comes up | — |
| a project's `.ai/AGENTS.md` | a router: one row per job, pointing at the policy that answers it | advisory 4 096 B |
| `docs/sdlc/constitution.md` | the principles the project does not negotiate, cited as `C<n>` | 15 lines, 4 096 B |
| `.ai/rules/<slug>.md` | a rule scoped to the directories it names, rendered into their instruction files by `/rr-setup --update` | — |

All of the block text comes from one source, `instructions/stub.md`, rendered
per scope and runtime by `skills/project-update/render_instructions.py`; the
committed templates are build artefacts and `render_instructions.py build
--check` fails the suite on drift. The installer prints what the block costs
after every install (`managed block 1 903 B (budget 2 560), file 8 457 B — the
rest is yours`) and never touches the rest of the file; `/rr-status` prints the
same line for a project. The budget is advisory downstream — the plugin
measures, it does not refuse a file it does not own.

## Editing `config.toml` safely

There is no comment-preserving TOML writer in the standard library, so
`scripts/merge-codex-config.py` edits the managed keys line by line, then
parses the file before and after and refuses to write unless the *only* keys
that differ are the ones it manages. Your comments, `[projects.*]`,
`[mcp_servers.*]`, `[marketplaces.*]` and every other setting survive; a
malformed file aborts the merge and is left untouched. The previous version is
kept under `backups/<date>/`.

**One accepted change to your defaults:** the Codex session is set to Sol
(`high` on Pro, `medium` on Plus), not Astra. Astra stays available as the
EXPERT escalation. The session model is the largest single cost, and it should
not be the most expensive model by default.

## Limits it sets

| Limit | Value | Default |
|---|---|---|
| `bashOutputMaxChars` (Claude) | 75 000 | 30 000 |
| `taskOutputMaxChars` (Claude) | 80 000 | — |
| `MAX_MCP_OUTPUT_TOKENS` (Claude) | 40 000 | 25 000 |
| `cap-large-read.py` (Claude) | refuses an unbounded `Read` over 4 000 lines or 250 KB; a `limit` up to 4 000 passes | no limit |
| `enableAllProjectMcpServers` (Claude) | `false` — a project enables the servers it needs | all |
| `autoCompactWindow` (Claude) | not set by default: each runtime keeps its own compaction, near 167k on a 200k model and near 967k on a `[1m]` one. With `--context economy`: 800 000 on Max and Team Max, 300 000 on Pro and Team Pro, capped by Claude Code at the model's own window. A re-install without economy removes the value it wrote, only when it still equals the plan's | the model window |
| `claude-1m [opus\|fable]` (Claude, Max and Team Max) | pins one session to `opus[1m]` or `fable[1m]` at launch. `CLAUDE_1M_COMPACT_WINDOW` exports `CLAUDE_CODE_AUTO_COMPACT_WINDOW` for that process alone, to compact earlier | `/model` only |
| `context-guard.py` (both) | warns from 80% of the compaction point — 133k on a 200k session, 773k on a `[1m]` one — and never holds a prompt back. With `--context economy`, or a window you set yourself, it also holds a prompt back once from 120% | no guard |
| statusline (both) | Claude Code, `--statusline riskrails` (the default): the plugin's two lines, rewritten on every install and update — the model, effort and context use in cyan (`Opus 5.5 [1m] high · 123k/1000k (12%)`), then `user@host:cwd \| branch \| 5h:12% (↻14:00) 7d:41% (↻Fri 03:04) \| $1.23`, each part after the prompt skipped when the payload lacks it. A statusline command of your own is replaced; the install prints it and `riskrails/statusline.json` keeps it. `--statusline own` keeps your command and prints only the context line before it, and brings a replaced command back. The choice is recorded in `riskrails/statusline.json`, so an update without `--statusline` (the notice's `npx -y riskrails@latest --yes`) keeps it. `--statusline-context no` leaves out the first line and is not recorded. In Codex `model-with-reasoning` and `context-used` appended to a `[tui] status_line` you set; there `--statusline-context no` adds nothing | the runtime's own |
| `model` (Claude) | `opusplan` on Pro and Team Pro; `fable[1m]` on Max, Ultra and Team Max when enabled, Opus [1m] otherwise; Opus 5.5 (200k) on BalancedMax | Sonnet on Pro |
| `effortLevel` (Claude) | `high` on eligible Max, Ultra and Team Max; `medium` on Pro | — |
| `model` (Codex) | `gpt-6.3-astra` at `high` on Pro, Sol at `medium` on Plus; FAST agents Luna on Pro and Terra on Plus | — |
| `max_concurrent_threads_per_session` (Codex) | 6 on Pro and BalancedMax, 3 on Plus | runtime default |
| `expert.max_per_task` | 1 on Pro, Max and BalancedMax, asked every time; 2 on Ultra and on Codex Pro 100, 200, 500 and Business, without asking | — |

The Read guard is a guardrail, not a cage: an explicit `limit` within the
budget goes through, so reading something large stays possible but has to be
deliberate.

## Upgrading from 2.x or 3.0

riskrails 4.0 no longer renames the 2.x home to `<home>/riskrails/`
and converts no project. From a home or a project last updated before 3.1.0, install
`npx riskrails@3.1.0` first, run `/rr-setup --update` in each project with it,
then install 4.0 and run `/rr-setup --update` again.

The installer still does these home-side steps, because a settings file
written before the runtime gate would otherwise keep a hook that points at a
retired file:

- the hook entries that named `ai-git-guard.sh`, `ai-path-guard.sh`,
  `ai-scope-guard.sh`, `fable-gate.py` or `codex-model-gate.py` are replaced
  by `ai-guard.py` and `runtime-gate.py`; the old files are retired to
  `backups/<date>/`; the statusline becomes the plugin's (a command of your own
  is replaced and kept in `riskrails/statusline.json`, `--statusline own` brings it
  back); stale `*.bak` files are swept into the same backup folder;
- the alias skills `status`, `ai-status`, `sdlc-intent`, `sdlc-plan` and
  `sdlc-spec` are moved from `<home>/skills/` to `backups/<date>/skills/`
  (the dry run prints a `retire:` line first);
- a hand-written model-routing section outside the managed block is reported
  as superseded.

Every other hook, agent and settings key you have is kept, including ones no
plugin owns. The project side is `/rr-setup --update`: [README.md](../README.md),
"Upgrade to 4.0".
