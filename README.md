# RiskRails

[![Version](https://img.shields.io/badge/version-4.10.2-d2f878?labelColor=101210)](https://github.com/vanssata/claude-agentic-sdlc-module/releases/tag/v4.10.2)
[![Runtimes](https://img.shields.io/badge/runtimes-Claude%20Code%20%7C%20Codex%20%7C%20Antigravity-d2f878?labelColor=101210)](docs/routing.md)
[![Known risks](https://img.shields.io/badge/known%20risks-documented-d2f878?labelColor=101210)](docs/known-risks.md)
[![License: MIT](https://img.shields.io/badge/license-MIT-d2f878?labelColor=101210)](LICENSE)

**Let an AI agent work on your legacy production code without the agent
widening its scope silently, reading a production secret, force-pushing or
deploying.**

**RiskRails** (`riskrails`) is a plugin for **Claude Code, Codex and Google Antigravity with Gemini**, built for
codebases with undocumented business rules, old workarounds and behaviour
customers rely on today. Each change is **weighed** on six axes and runs in one
of three modes — light, guarded, full — so a typo fix stays a one-line edit and
a payment change gets a written plan, an adversarial review and a human's
approval. Risky actions are stopped by a hook, not by a polite request in a
prompt.

```bash
npx riskrails@4.10.2   # detects Claude Code, Codex or both (Node 18+, Python 3.11+)
```

For **Google Antigravity with Gemini**, run `agy plugin validate . --json`
and `agy plugin install .` from the 4.10.2 release directory. The native
plugin includes eight skills and checks commands, edits and reads.
Antigravity manages model selection and dialogs. See [installation and
limits](docs/installation.md#google-antigravity-with-gemini) for details.

Then, in any project: `/rr-setup` once, and `/rr-build <what you want>` for
every change.

**What you get**

- **Guards, not guidelines.** One hook on every tool call refuses an edit
  outside the task's files, a read of a production secret, a force push, a
  push to a protected branch, a deploy command, `npm publish`. No agent merges
  or deploys; a commit, a push or an approval runs only as the command you
  picked in the runtime's own dialog, verbatim, once — or you run it yourself.
- **Weight, not ceremony.** Scope, reversibility and coverage are measured
  from the tree; behaviour, domain and novelty are declared with evidence. The
  sum picks the mode, the mode picks who plans, who reviews and whether you
  sign off. The mode only rises during a task; lowering it is yours.
- **Deterministic gates.** `state.py` measures and refuses; no model decides
  whether a step stayed in scope, whether the suite is green on this tree, or
  whether a budget is spent. Every decision is in a journal a human can read.
- **Cheap by default.** Readers on the cheapest model, the session on the one
  that thinks, the top tier only on a named trigger, one short always-loaded
  file per runtime. `/rr-status --cost` shows where the tokens went, at zero
  model cost.
- **One shared `.ai/` tree.** Start a task in Claude Code and finish
  it in Codex; the knowledge base, the policies, the task state and the compact
  record of every closed task are shared.

Tuned for **one developer who knows the codebase**, on a Claude Pro, Max or
Team plan, or a ChatGPT Plus or Pro plan, following the
[AI-native SDLC playbook](https://claude.com/blog/the-ai-native-sdlc-playbook).

**New in [4.10.2](CHANGELOG.md#4102--2026-12-23)** — Preview all local
instances with `npx riskrails@4.10.2 --all-instances --dry-run`. Claude and
Codex read each account separately. You can [update or remove one instance](docs/installation.md#multiple-instances)
without touching its siblings.

With [adaptive dispatch](docs/workflows.md#who-implements)
enabled, RiskRails chooses how many workers to run as independent steps
become ready. You still decide whether workers may run and set the cap.

Codex Pro now uses Astra 6.3 for the session and Luna for FAST agents.
Claude Max, Ultra and Team Max use Fable 5.2 when enabled. Run
`/rr-status --routing` to check your installed profile before starting a task.

The guards have limits: read [Known risks](docs/known-risks.md)
before relying on them. What is decided but not built is in [ROADMAP.md](ROADMAP.md).

## Upgrade to 4.0

4.0 converts nothing any more: the one-version fallbacks, the migrations and
the adopt command are gone, and `/rr-setup --update` regenerates a project's files from
the plugin. Step by step, in this order:

1. **Come from 3.1.0 or later.** 4.0 refuses a tree that still holds an old
   shape it detects, naming the file, and regenerates any other older tree
   without the conversions it missed. So a project last updated by an older
   riskrails goes through the version that still converts it: install it
   (`npx riskrails@3.1.0`), run `/rr-setup --update` with it, then install 4.0.
2. **Commit every project's `.ai/`** first; `git restore` is the rollback. From
   4.2 that commit holds the configuration: `.ai/memory/` and `.ai/reports/` are
   git-ignored, so copy them aside if you want them back.
3. **Update the home** on every machine, for every runtime: `npx riskrails@4.10.2`
   (the plugin route and the npm route are separate installs: reinstall both
   if you use both). Restart the runtime. In Codex, open `/hooks` and trust the
   changed entries.
4. **Run `/rr-setup --update` in each project right away.** Until you do, the
   project's old shapes are not read: the weight lacks its `domain.modules`, no
   `verify_command` is found, and a task in the old state file is not scope-guarded.
   Dry run first, then `--apply`; a `regenerate?` or `delete?` row is confirmed
   by you in a terminal of your own.
5. **Check**: `/rr-status` shows schema 12 and no task in flight.

The alias commands (the `/ai-*`, `/sdlc-*`, `/project-*` and usage-report names)
are removed; use the `/rr-*` commands. Details are in
[docs/project-update.md](docs/project-update.md), the home-side ones in
[docs/installation.md](docs/installation.md).

## Install

```bash
npx riskrails@4.10.2                       # detects Claude Code, Codex, or both; proposes the detected plan
npx riskrails@4.10.2 --target codex        # auto | claude | codex | both
npx riskrails@4.10.2 --plan max --fable no # pro | team-pro | team-max | max | ultra | balanced-max
npx riskrails@4.10.2 --codex-plan plus     # free | go | plus | pro-100 | pro-200 | pro-500 | business | balanced-max
npx riskrails@4.10.2 --context economy     # the plan's compaction window; the context guard also blocks
npx riskrails@4.10.2 --statusline own      # keep your own statusline command (from 3.2.1; default: the plugin's two-line statusline)
npx riskrails@4.10.2 --dry-run             # print what would be written, write nothing
npx -y riskrails@latest --yes             # update in place, keeping the recorded plan
```

On a terminal each question is a menu — runtime, plan, Fable, context,
statusline, Codex plan — with the proposal highlighted (the detected or
recorded runtime, plan, statusline and Codex plan; Fable `yes`, context `default`):
↑/↓ (or k/j), Home/End or 1–9 to move, Enter to confirm, Esc, q or Ctrl-C to
stop with nothing written. Enter through every menu installs what detection
proposes. A flag skips its menu; `--yes` or no terminal asks nothing, and
`RISKRAILS_MENU=off` (or `TERM=dumb`) brings back the typed plan question.

<!-- wizard recording: placeholder until the human records docs/media/wizard.tape (`vhs docs/media/wizard.tape`) and puts the GIF here -->
*A recording of the installer wizard goes here.*

Pin the version: the hooks it installs see every command an agent runs. It
installs the managed block, the plan's settings and limits, the five agents
with their tiers baked in, the hooks, the skills, the shared tree at
`<home>/riskrails/ai/` and the resolved profile; re-running it updates in
place with dated backups. The plugin route (`/plugin install riskrails`)
carries the skills and hooks only — run `npx` as well. Every option, every
limit it sets and what loads on every turn: [docs/installation.md](docs/installation.md).

## Use

The eight shared skills are available in all three clients.

| You want to | Run |
|---|---|
| set up `.ai/` in a project, or bring it up to the installed plugin | `/rr-setup`, `/rr-setup --update` |
| score the repository against the twelve plays | `/rr-setup --audit` |
| turn an idea into intent, requirements and design | `/rr-spec <idea>` |
| plan a spec into tasks, or one task into a mode and a start | `/rr-plan <spec or task>` |
| do the work, or resume it | `/rr-build <request>` (no task in flight: it runs `/rr-plan` first) |
| run a whole plan as one task | `/rr-build-all docs/sdlc/plans/<slug>.md` |
| review the change | `/rr-review` — guarded and full, or when `close` asks |
| close the task, get the human's approval | `/rr-ship` |
| check both installed plans, models and effort by tier | `/rr-status --routing` |
| see where the task stands, or what it cost | `/rr-status`, `/rr-status --cost` |

### Three modes

`state.py weight` scores six axes 0–2 — scope, behaviour, reversibility,
domain, novelty, coverage — and the sum W picks the mode. The table is the
project's `.ai/policies/weight.json`; reversibility or domain at 2 is full
whatever W is ([docs/weight.md](docs/weight.md)).

| Mode | When | Plan | Review | Human stops |
|---|---|---|---|---|
| **light** | W ≤ 2 | inline: files, test, rollback | only when a fact at close is red | none |
| **guarded** | W 3–7 | plan mode, which you accept | one pass on BALANCED | the plan |
| **full** | W ≥ 8, or reversibility or domain = 2 | written; `architect` on STRONG when the design is open | one pass on STRONG, security focus when domain = 2 | the plan, and the tree at close |

A `full_irreversible` task (both hard axes at 2, or `DROP`, `TRUNCATE`,
`DELETE FROM` in the diff) is approved with `approve --confirm <operation>` in
your own terminal. `verify` and `close` re-score the two hard axes from the
real diff; a mode never drops during a task.

### The two facts

`close` measures, never asks: (a) a green whole-suite `verify` on the tree as
it is now; (b) every changed file inside the task's files. Green and green in
light mode closes the task. Tests run once, to the end, with the log under
`.ai/state/logs/`, and every failure is fixed as one batch; two whole-suite
runs are the budget, and the third is your decision.

### Workers, plan mode and Simplify

From 4.6, `/rr-build` asks who implements: the session, or parallel
workers, one per step, on steps that share no file (Codex Free has none).
Guarded and full tasks are planned in the runtime's plan mode, and `/rr-ship` offers a simplify pass before
close. `.ai/policies/workers.json` holds the project's defaults (`ask`, `on` or
`off`); `/rr-setup` writes it ([docs/workflows.md](docs/workflows.md#who-implements)).

Adaptive dispatch is off by default. Between tasks, run the following from
your project root on Codex (use `~/.claude` for Claude Code).

```bash
python3 ~/.codex/skills/rr-setup/setup.py workers --set adaptive=on
```

For example, if the task mode allows three workers but only two independent
steps are ready, at most two workers start. The configured cap and free slots
can lower that number. An unanswered question pauses new launches. Use
`adaptive=off` to switch back.

### The dialog

With `.ai/policies/dialog.json` on (the default), the approval at close, a
budget refusal and a guarded `git commit` or `git push` come to you as a
question in the runtime's own dialog. The pick is recorded by a hook and the
command runs once, verbatim; a command that is not the pick is refused as
`CONSENT_REQUIRED`. Off, the same decisions are commands you run in your own
terminal.

### Batch — one task for a whole plan

`/rr-build-all docs/sdlc/plans/<slug>.md` runs every row of a programme plan as
the steps of one task: the ready rows go to parallel implementers on
BALANCED (a step's `after` serializes the dependent ones), the suite runs once,
every failure is fixed by parallel fixers as one batch, one review at the
mode's tier, its findings fixed as one batch, then tests and the review again
until it passes. After three failed review passes the next verdict is yours.

### The record

A closed task's who, what, how and why are kept as a compact record: `state.py
memory enable` (yours, in a terminal, or as your pick in the `/rr-setup`
dialog) switches a project to packages mode, in
which `close` appends the task's entries to a per-developer batch under
`.ai/memory/`. From 4.2 the record is local by default (`.ai/memory/` and
`.ai/reports/` are git-ignored); `state.py memory enable --share git`, in your
own terminal, shares it through git and installs a pre-push hook that validates
it, and `--share local` takes it back. `state.py recall --files …`
gives an agent what the record holds about the files it is about to touch,
within a token budget. Task ids are `T-YYYY-MM-DD-HHMM-<slug>`
([docs/local-memory.md](docs/local-memory.md)).

## The guards

| Hook | Where | Does |
|---|---|---|
| `ai-guard.py` — **git** | all three clients, on matched tools | refuses force push, remote branch delete, history rewrite, push or merge to a protected branch, `gh pr merge`, `--no-verify`, staging a secret, production deploy commands, `npm publish`; unapproved commits and pushes. Antigravity requires a human terminal for both |
| `ai-guard.py` — **paths** | where `.ai/` exists | refuses reading or writing `.env`, `secrets/`, keys, dumps, production logs; writing the task state, the journal, `task.md`, the policies' JSON, the compact record, the installed guards; the human-only `state.py` and `update.py` commands from an agent |
| `ai-guard.py` — **scope** | during an implementation step | refuses editing a file the step does not name, with `SCOPE_CHANGE_REQUIRED` |
| `ai-guard.py` — **decision** | Claude Code and Codex | holds every tool until the dialog is answered or settled in the terminal |
| `cap-large-read.py` | Claude Code and Antigravity | refuses an unbounded `Read` over 4 000 lines or 250 KB; a `limit` within the budget passes |
| `context-guard.py` | Claude Code and Codex | warns from 80% of the compaction point, snapshots before a compaction, injects the handoff at session start, checks plan drift |
| `runtime-gate.py` | Claude Code and Codex | reroutes eligible child launches during an outage; asks before an EXPERT launch past the budget |
| `dialog-gate.py` | Claude Code and Codex | records your picks from the runtime's dialog; holds the turn while a decision is open |

Every path of a Codex `apply_patch` is checked on its own. The guards are
regex over a command line or a path — a tripwire for the honest mistake, **not
a security boundary**; the real backstops are branch protection, secrets off
the developer machine and human review. Every rule, its configuration and
how a change is proved behaviour-preserving: [docs/hooks.md](docs/hooks.md).

## Model tiers

The prompts name tiers; the installed profile says which model each tier is on
your plan and runtime (`state.py profile --tier STRONG`).

| Tier | Claude Code | Codex | Does |
|---|---|---|---|
| FAST | `haiku`, low | Luna on Pro, Terra on Plus, low | reading and running: `Explore`, `log-reader` |
| BALANCED | `sonnet` | Terra, medium | discovery with judgement (`ai-discovery`), the guarded review, batch implementers |
| STRONG | `opus`, high | Sol, high | the full review, security review, `architect` in `/rr-spec` |
| EXPERT | Fable 5.2 on eligible plans; Opus without Fable | Astra | what STRONG could not settle |

The session coordinates — Fable on eligible Claude plans when enabled,
`opusplan` on Claude Pro, Astra on Codex Pro and Sol on Plus — and the
expensive tiers run one at a time on a named trigger. Plans,
budgets, the runtime gate and the Codex differences: [docs/routing.md](docs/routing.md).

## Known risks

What 3.0 knowingly does not protect against, each with why it stays and what
to do: [docs/known-risks.md](docs/known-risks.md).

| Risk | In one line |
|---|---|
| The guards are a tripwire, not a sandbox | a determined process gets past a regex |
| Human approval can be forged by a determined process | a pty, or a written ledger, can approve; every approval is journalled |
| The deletion gate stops a command, not a script | run `--confirm-delete` in a terminal of your own |
| `AI_UNATTENDED=1` turns the human gates off | export it only in a launcher, never in a shell |
| Three hooks are less protected than the guards | review hook diffs by hand |
| The compaction snapshot runs `git` in the working directory | do not run agents in repositories you do not trust |
| Codex runs only hooks you re-approved | open `/hooks` after every upgrade |
| Codex facts are observed, not guaranteed | grep the journals for `missed_reroute` after a Codex upgrade |
| The dialog switch is read in two places | when the dialog and the terminal disagree, use the terminal |
| Budgets and quota are advice, not limits | read the quota with its `stale` field |
| The usage report's parse cache trusts mtime and size | `--no-cache` when a number surprises you |

## Tests

```bash
python3 -I tests/run_suite.py --serial test_guard_characterization.TestTimed --serial test_dialog_gate.TestGateFastPath --serial test_statusline_task.TestStatuslineTask.test_cost_with_100_decisions --serial test_rr_store.TestTimed --serial test_ai_path_guard.TestAiPathGuard.test_11_a_padded_line_cannot_outrun_the_hook_timeout --serial test_ai_path_guard.TestAiPathGuard.test_22c_the_store_patterns_are_timed --serial test_note_store.TestTimed
python3 -I -m unittest discover -s tests -p 'test_*.py'      # CI's serial oracle, same test ids
AI_E2E=1 python3 -I -m unittest discover -s tests -p test_end_to_end.py
```

Guard tests exercise
Claude Code and Codex against JSON fixtures, compare recorded decisions byte for byte
and check timing budgets. Other suites cover task state, weight, the batch
loop, dialogs, the documents rule, the compact record and its pre-push validator.

Installer tests cover every plan and `--target`, Codex agent rendering,
merging third-party `config.toml` settings and updating hand-edited projects
from the oldest shipped templates. The separate end-to-end run installs both
runtimes in scratch directories and checks that Claude and Codex see the same
task state. No suite reads or writes the developer's real `~/.claude` or
`~/.codex`.

The adaptive orchestration build ran 2,354 tests in 205.692 seconds with
11 skipped. All six end-to-end tests passed in 6.765 seconds.

The [suite measurements](docs/sdlc/specs/slim-test-suite.lessons.md#measurements)
below used 20 jobs on the same host with the CI timing multiplier. Times are
in seconds. The earlier checkout had one setup failure, so these runs give
an approximate comparison. The final run passed with 11 skips, followed by
six passing end-to-end tests in 5.689 s.

| Measurement | Before (`fc7b8f1`) | After |
|---|---:|---:|
| Tests discovered | 2425 | 2266 |
| Full suite, wall time | 247.285 | 173.308 |
| Slowest state file | 232.6 | 130.1 |
| `test_install_menu.py` | 195.2 | 159.4 |
| `test_guard_characterization.py` | 90.2 | 47.4 |
| `test_guard_differential.py` | 53.6 | 24.1 |

## Documentation

| File | About |
|---|---|
| [docs/getting-started.md](docs/getting-started.md) | the first hour: install, `/rr-setup`, a light and a full task, a batch build, the update, the bill |
| [docs/installation.md](docs/installation.md) | every installer option, what it installs per runtime, what loads on every turn, the limits it sets, the 2.x home-side upgrade |
| [docs/project-update.md](docs/project-update.md) | shared versus project-owned files, how a file is regenerated, what is kept, the rollback |
| [docs/architecture.md](docs/architecture.md) | how the pieces fit: the installed home, `.ai/`, the pipeline, the state, the hooks, the two adapters |
| [docs/weight.md](docs/weight.md) | the six axes, the three modes, what is measured and what is declared, tuning the table |
| [docs/workflows.md](docs/workflows.md) | feature, bugfix, refactoring, hotfix, investigation |
| [docs/agents.md](docs/agents.md) | the five agents, their contracts, the escalation ladder |
| [docs/routing.md](docs/routing.md) | the tiers per plan and runtime, the runtime gate, the Codex differences |
| [docs/hooks.md](docs/hooks.md) | every rule the guards enforce, their configuration and limits |
| [docs/hook-performance.md](docs/hook-performance.md) | the hot path's budget and how a change is proved behaviour-preserving |
| [docs/local-memory.md](docs/local-memory.md) | the compact record: task ids, packages, recall, the pre-push check, migration |
| [docs/notes.md](docs/notes.md) | agent notes: the `state.py note` commands, where notes live, the sandbox setting, recovery, `erase` |
| [docs/known-risks.md](docs/known-risks.md) | what the guards do not protect against, and what to do about it |
| [docs/companions.md](docs/companions.md) | plugins that work beside riskrails, those that conflict, and what `/rr-setup` prints |
| [docs/faq.md](docs/faq.md) | why something was blocked, and how to change it |
| [docs/glossary.md](docs/glossary.md) | the words the dialog, the statusline and `/rr-status` use, and what still needs a terminal |
| [docs/dialog-probe.md](docs/dialog-probe.md) | the checklist for Remote Control, the desktop app and the web — not yet filled |
| [CHANGELOG.md](CHANGELOG.md) | what changed in each release, and the upgrade notes |
| [docs/sdlc/README.md](docs/sdlc/README.md) | the spec → plan → build artefacts in a project |
| [ROADMAP.md](ROADMAP.md) | what is decided but not built; the open rows |

## Contributing, security and license

- [CONTRIBUTING.md](CONTRIBUTING.md): setup, tests, how a guard change is proved, how a change gets merged
- [SECURITY.md](SECURITY.md): what counts as a vulnerability and how to report one privately
- [LICENSE](LICENSE): MIT
