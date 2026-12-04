# Plan: Small OOP modules — WP6, `hooks/runtime-gate.py` becomes an entry and sibling `runtime_*` modules

## Context

WP6 is the last row of `docs/sdlc/plans/small-oop-modules.md`. `hooks/runtime-gate.py` is 1 395 lines
and grew from 1 214 since the spec. It was conditional on two things, and both are settled:

- **Q19, Codex in use: yes.** 27 Codex session files since 2026-11-01 (`~/.codex/sessions`), about half
  of them `codex exec`, the rest TUI, desktop or IDE.
- **OQ1, trust: a shim works.** Probe on codex-cli 0.166.0 (`app-server`, `hooks/list`, throwaway
  `CODEX_HOME`): the entry's `currentHash` stayed the same when the script's content changed
  (`c16e9358…`), and changed when the `hooks.json` entry changed (`44c223b7…`). The entry lines stay
  as they are, so nobody re-approves anything in `/hooks`.

Kind: **refactoring** (C3). Same stdin, arguments and environment give the same stdout, exit code and
state file. Bugs found while moving are recorded, not fixed (R12). Weight: W 4, **guarded**
(scope 2, behaviour 1 from a keyword hint, coverage 1).

## Decisions

- **D1 Modules live in `hooks/guard/`** as `runtime_*.py`. Both installers copy that directory by glob
  (`bin/riskrails.js`), and the path guard already protects it. No installer, hook-entry or policy edit.
- **D2 `hooks/runtime-gate.py` stays the entry**, same path and executable bit. It keeps the docstring,
  puts its own directory on `sys.path` (tests run it with `-I -S`), sets `ENTRY`, and holds
  `pre_tool_use`, `HANDLERS`, `cli`, `statusline_main` and `main`. No re-exports (Q25).
- **D3 The 14 settings that `configure()` rebinds with `global` become one object, `CFG`**
  (`types.SimpleNamespace`) in `runtime_conf`. Moved code reads `CFG.STATE` instead of `STATE`. This is
  the only rewrite inside moved bodies, besides D4. R4 allows no `global`.
- **D4 `ENTRY` replaces the three `__file__` uses** (`detect_runtime`, `store_dialog`, `state_script`),
  as R6a did for `state.py`. Otherwise `state_script` would look for `skills/` one directory too deep.
- **D5 A missing module fails open.** If the imports fail (a partial copy, or the moment during an
  update), the entry exits 0 with no output. The user's own `--then` statusline is blank until the
  install is complete. This is the one new state, and it goes in `docs/known-risks.md`.
- **D6 Less test scaffolding than WP5.** One small layout test, and a one-shot AST comparison against
  `HEAD` whose output goes in `task.md`. No partition fixture (WP5's layout test is 1 445 lines).

## Modules

| Layer | Module | Holds |
|---|---|---|
| 0 | `runtime_conf` | `CFG`, `ENTRY`, `setting`, `number_setting`, the model tests, `profile*`, `configure`, `detect_runtime`, `disabled` |
| 1 | `runtime_store` | `load`, `save`, `locked`, `active`, `mark`, launches, `hhmm`, `transcript_tail`, `RESPONSE`, `respond` |
| 1 | `runtime_task` | `project_task`, `store_dialog`, `store_json`, `state_script`, the journal functions |
| 2 | `runtime_quota` | `reset_epoch`, `number`, `record_quota`, the Codex rollout readers, `quota` |
| 3 | `runtime_claude` | the Claude Code handlers, `agent_model`, `statusline` |
| 3 | `runtime_codex` | the Codex handlers, role files, `launch_model`, `codex_missed_reroute` |
| 4 | `runtime_budget` | tiers, `launch_tier`, `unattended`, `ask_or_explain`, `budget_pre_tool_use` |
| 2 | `runtime_line` | `context_line`, `second_line`, `task_segment`, `emit` |
| 5 | `runtime-gate.py` | D2 |

Imports go downward only.

## Order of work (one task, `/rr-build-all`)

| Step | Files | Tests | After |
|---|---|---|---|
| s0 golden | new `tests/test_runtime_gate_characterization.py`, `tests/fixtures/runtime-gate/golden.txt`: about 60 cases over both runtimes (every event, `status`/`quota`/`set`/`clear`, the statusline flags, malformed stdin), recording stdout, exit code and state file, on the unsplit hook | itself | — |
| s1 modules | new `hooks/guard/runtime_*.py` (8), copied by script with D3 and D4 applied; the entry is not touched | `pylint` on the eight, `tests/test_guard_layout.py` | — |
| **s2 cut-over ⚠** | `hooks/runtime-gate.py`; new `tests/test_runtime_gate_layout.py`; `tests/test_runtime_gate.py`, `test_runtime_gate_codex.py`, `test_runtime_gate_fable.py`, `test_guard_characterization.py`, `test_statusline_task.py`, `test_install_dry_run.py`, `test_codex_install.py` | all of these and the s0 golden | s0, s1 |
| s3 docs | `docs/architecture.md`, `CONTRIBUTING.md`, `docs/known-risks.md`, `.ai/project/modules.md`, `.ai/project/architecture.md` | `tests/test_instruction_budget.py`, `tests/test_skills_surface.py` | s1 |

s0 and s1 run in parallel, then s2 and s3. Implementers run on BALANCED. After the last step: the whole
suite and e2e once, fixes as one batch, one review, then `/rr-ship`.

Test edits in s2 are limited to imports, qualified names, patch targets, the installed-file lists, and
copying `guard/` beside the hook where a test copies it. `test_statusline_task.py` runs `HEAD`'s hook
from one extracted file, which would break after the commit, so it extracts `hooks/guard/` too. No
assertion changes.

Before `start`, this plan is saved as `docs/sdlc/plans/small-oop-modules-wp6.md`.

## Risks

- **A moved name that does not resolve fails open silently**: `main` swallows exceptions, so a reroute
  would just stop. Closed by `pylint` (undefined names), the AST comparison and the golden.
- **A `CFG` value bound too early**: code that copies a setting at import time would keep the value from
  before `configure()`. The layout test refuses `CFG.<name>` at module level.
- **Statusline speed**: it runs often. Medians of 20 runs before and after, within 10 % (R8), in `task.md`.
- `.pylintrc:28` says the hook "must run as a single file". That becomes untrue; the file is yours, so I
  leave it and report it.

## Verification

- The s0 golden is byte-identical before and after s2; the AST comparison against `HEAD` is empty.
- The existing runtime-gate, statusline, guard and install suites are green; `pylint` has no new messages.
- `verify --scope all` once, e2e included.

## Rollback

`git revert` of the task's commit. No state, schema or installer change; leftover module files in an
installed copy are imported by nothing.
