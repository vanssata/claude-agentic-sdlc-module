# Plan: Storage modes — where a project's riskrails record lives

Intent: `docs/sdlc/intent/storage-modes.questions.md` · Spec: `docs/sdlc/specs/storage-modes.md`

The spec's flagged concerns F1–F15 were accepted by the human on 2026-12-02, with F2 and F9 decided as Q7 and Q8. The open budget question F5 is settled inside WP1.

Each row below is one task (`/rr-plan` → `/rr-build`), in this order. A row's files are the task's starting scope. The task's own plan confirms them with `grep -n`; an addition is a `start --amend`, not a silent widening (C4). The goldens named per row came from `grep -rl` over `tests/fixtures`. Before a row's `start`, run `grep -rl '<fixed phrase>' tests/ tests/fixtures/` again for every text the row changes.

All paths are relative to the repository root. `A/` = `skills/ai-task/`, `S/` = `skills/ai-task/rr_state/`.

## Files that change

| Row | Path | Change |
|---|---|---|
| WP1 | `A/rr_store.py` | **new**. Stdlib only: modes, DDL, `connect(role)`, `write_txn`, hot, consent, journal, docs and logs, `gitignore_block`, `quick_check` |
| WP1 | `tests/test_rr_store.py` | **new**. DDL, triggers, hash chain, 8 concurrent writers, re-entrant txn, a `timed` hook read |
| WP1 | `docs/storage.md` | **new**. The modes, the file, the measured latency (decides F5) |
| WP1 | `tests/fixtures/state/partition.json` | `rr_store` added as a leaf module |
| WP2a | `S/fs.py`, `S/task.py`, `S/handoff.py`, `S/ledger.py`, `S/locks.py`, `S/dialog.py` | **refactor, files only.** The reads and writes of state, session, decision, consent and handoff go through one choke point each. Byte-identical |
| WP2b | `S/journal.py`, `S/report.py`, `S/report_cmd.py`, `S/questions.py`, `S/close.py`, `S/start.py`, `S/verify.py`, `S/gate_cmd.py` | **refactor, files only.** Journal, task.md, logs and the close archive go through choke points. Byte-identical |
| WP2 | `tests/fixtures/state/partition.json` | The changed signatures (`tools/state-partition.py --write`) |
| WP3 | `S/storage_cmd.py` | **new**: `storage show`, `storage export` (read-only) |
| WP3 | `S/cli.py`, `tests/fixtures/state/goldens/help.txt`, `tests/test_storage_cli.py` (**new**) | The `storage` verb |
| WP4 | the WP2 files, `S/storage_cmd.py`, `A/rr_store.py`, `A/sensors.py` | A db branch at every choke point; `storage set`; `storage migrate` (M1–M7, terminal and `AI_UNATTENDED` route) |
| WP4 | `tests/test_storage_migrate.py`, `tests/test_storage_db_mode.py` (**new**) | The failure cases of spec §Design 7; R7 and R20 |
| WP5 | `hooks/guard/decision.py`, `hooks/guard/scope.py`, `hooks/guard/paths.py`, `hooks/guard/dialog.py`, `hooks/dialog-gate.py`, `hooks/context-guard.py`, `hooks/runtime-gate.py` | Files first, then DB. `rr_store` is loaded by path; read-only connection for readers |
| WP5 | `hooks/ai-path-guard-defaults.json`, `hooks/guard/paths_interp.py`, `hooks/guard/paths_bash.py` | New denies: read of `.ai/local/storage.json`, write to `riskrails.sqlite3` through the `sqlite3` CLI or an interpreter one-liner |
| WP5 | `tests/test_ai_path_guard.py`, `tests/test_guard_characterization.py`, `tests/fixtures/guard-characterization/golden.txt`, `tests/fixtures/guard/partition.json`, `docs/hooks.md`, `docs/hook-performance.md` | Files records byte-identical; DB records added; `TestTimed` DB cases |
| WP6 | `A/memory_store.py`, `A/memory_export.py`, `A/memory_compact.py`, `A/memory_risks.py`, `A/memory_status.py`, `A/memory_config.py`, `S/memory_cmd.py` | `DbHistory`, `DbReader`, export at close into tables, risks and status from the DB |
| WP6 | `tests/test_memory_store.py`, `tests/test_memory_risks.py`, `tests/fixtures/memory/partition.json`, `docs/local-memory.md` | Memory in DB mode |
| WP7 | `S/storage_cmd.py`, `skills/project-update/rr_update/{hints,paths,kept}.py` | The managed `.gitignore` block (R15); `--update` keeps `storage.json` and re-applies the block only when it exists |
| WP7 | `tests/test_storage_gitignore.py` (**new**), `tests/test_project_update.py`, `tests/fixtures/update/goldens/{plan,apply}.txt`, `tests/fixtures/update/partition.json`, the template history (`tools/build-template-history.py`) | — |
| WP8 | `skills/rr-setup/setup.py`, `skills/rr-setup/SKILL.md` | Rounds S and S2; `storage_option` |
| WP8 | `S/dialog_cmd.py`, `S/labels.py`, `hooks/guard/dialog.py` | `storage migrate --to <MODE> --apply` as a label; the twin rule stays equal |
| WP8 | `.ai/policies/safety.md`, `skills/ai-init/templates/.ai/policies/safety.md`, `docs/glossary.md`, `docs/local-memory.md`, `docs/architecture.md`, `S/memory_cmd.py` | Every text that says sharing is only from the human's terminal (F1) |
| WP8 | `tests/test_setup.py`, `tests/test_dialog_gate.py`, `tests/test_dialog_consent.py`, `tests/test_dialog_contract.py`, `tests/test_skills_surface.py`, `tests/test_memory_pre_push.py`, `tests/test_regenerate.py`, `tests/fixtures/regenerate/v3.1.0/.ai/policies/safety.md` (only if the regenerate test needs it), the template history | — |
| WP9 | `A/memory_remote.py` (**new**), `S/storage_cmd.py` (`sync`), `S/close.py` (the push attempt after commit) | The Postgres push and pull; psycopg loaded lazily |
| WP9 | `tests/test_storage_sync.py`, `tests/test_storage_sync_pg.py` (**new**), `tests/fixtures/memory/partition.json` | Fake driver; a real Postgres behind `RISKRAILS_TEST_PG_URL` |
| WP10 | `agents/log-reader.md.tmpl`, `agents/ai-reviewer.md.tmpl`, `ai/policies/review-economy.md`, `skills/rr-build/SKILL.md`, `skills/rr-build-all/SKILL.md`, `skills/rr-status/status.py`, `tools/journal-summary.py`, `S/storage_cmd.py` (`doc put/show`), `S/questions_cmd.py` (`--sync` refused in DB modes) | DB-mode texts for agents (F10, F11) |
| end | the four version files, `CHANGELOG.md`, `README.md` | The version and the changelog (`tools/sync-version.py`) |

## Order of work

Each row leaves the repository working; the default path stays byte-identical until a row says otherwise. ∥ marks rows that are file-disjoint and can run in parallel worktrees under `/Store/claude-agentic-wt`.

| # | Row | Consumes | Kind | Weight hint | Proof that closes it |
|---|---|---|---|---|---|
| 1 | **WP1** rr_store core + latency measurement | — | feature | behaviour 0 (nothing calls it) | `tests/test_rr_store.py`; the measured numbers in `docs/storage.md` |
| 2 | **WP2a** choke points, hot state, files only | WP1 | refactoring (C3) | behaviour 0 | the whole suite and every golden unchanged |
| 3 | **WP2b** choke points, journal, report and logs, files only | WP2a | refactoring (C3) | behaviour 0 | same |
| 4 | **WP3** `storage show/export`, read-only | WP2b | feature | behaviour 0 | `tests/test_storage_cli.py`, the help golden |
| 5 | **WP4** DB backend + `storage set/migrate` — **riskiest row** | WP3 | feature | behaviour 1, reversibility raised; `--mode full` | `tests/test_storage_migrate.py` (a crash in each phase), `tests/test_storage_db_mode.py` |
| 6 | **WP5** hooks' DB branch + denies | WP4 | feature | behaviour 1 (2 if the reviewer counts F6) | the guard golden (files records identical), `TestTimed` DB cases, `tests/test_ai_path_guard.py` |
| 6 ∥ | **WP6** memory in the DB | WP4 | feature | behaviour 0–1 | the memory suites in DB mode |
| 7 | **WP7** `.gitignore` block + `--update` | WP5, WP6 | feature | **behaviour 2**: `--declare behaviour=2:"update re-applies the storage block"`; `--mode full` | `tests/test_storage_gitignore.py`, `tests/test_project_update.py` |
| 8 | **WP8** setup dialog route + policy texts | WP7 | feature | **behaviour 2**: `--declare behaviour=2:"the /rr-setup dialog may switch storage, including sharing modes"`; `--mode full`, STRONG review | `tests/test_setup.py`, the dialog suites, `tests/test_memory_pre_push.py` |
| 9 | **WP9** Postgres sync | WP8 | feature | behaviour 1, domain raised (secrets, network); `--mode full`, security review | `tests/test_storage_sync.py` (DSN absent everywhere), `tests/test_storage_sync_pg.py` |
| 9 ∥ | **WP10** agent and skill texts for DB mode | WP4 | feature | behaviour 0 (1 for `--sync` refused) | `tests/test_skills_surface.py`, a `--sync` refusal test |
| 10 | version + CHANGELOG, then `e2e_command` with a `db-local` variant of `tests/test_end_to_end.py` (R17) | all | chore | — | `verify_command` once, then `e2e_command` once |

**Why WP4 is the riskiest row.** It is the first time the files and DB branches split at about 70 write sites, and `migrate` moves user files. It cannot move earlier, because it needs WP2's choke points. It is already split from the hooks (WP5) and from memory (WP6). Within WP4, `migrate` goes in its own step after the db branch, so a red migrate does not block the equivalence test.

## Risks

| Risk | How we would notice | Where it is handled |
|---|---|---|
| WP2 changes a byte on the default path (R1) | any golden or characterization test red | WP2 is a pure refactor; the whole suite runs before its close |
| The DB-mode hook latency exceeds today's budgets (F5) | `TestTimed` in WP1 and WP5 | WP1 measures; the human accepts new rows before WP5 |
| The guards fail open on a missing `sqlite3`, a busy DB or a corrupt DB (F6) | `tests/test_rr_store.py` busy and corrupt cases; the SessionStart warning | `storage set` preflight; the 200 ms retry; the reviewer of WP5 decides behaviour 1 or 2 |
| `migrate` loses or duplicates data halfway | `AI_STORAGE_CRASH_AT=M2..M7` cases | Backup first, sha256 verify, originals only moved into the backup, tracked files never touched |
| A mode flip through `git pull` mid-task disarms a guard (R19) | a test that flips `storage.json` with a task in flight | Files-first, then DB in the hooks |
| The DSN leaks into output, journal, DB or model context (R11) | `tests/test_storage_sync.py` greps every output for the DSN | Fixed error classes; a fingerprint only; a deny-read on `.ai/local/storage.json` |
| The policy texts of WP8 drift from the label rule | `tests/test_dialog_contract.py` parity | One row owns all the texts of F1 |
| A template change leaves `test_regenerate` or `test_update_characterization` red (lessons of ui-first-approvals, s17) | the step's own test run | WP7 and WP8 run both suites in their steps, plus `tools/build-template-history.py` |
| A partition or layer edge breaks (R10) | `tests/test_state_layout.py`, `tests/test_memory_layout.py` | Every row that adds a module updates its partition in the same row |
| Codex parity (R17) | `tests/test_end_to_end.py` db-local variant | Row 10 |

## Proof (tests)

| Requirement | Test or command |
|---|---|
| R1 default unchanged | `tests/test_setup.py:489`, `tests/test_scaffold_idempotency.py:128`, every golden unchanged after WP2–WP10 |
| R2 existing projects | `tests/test_project_update.py`, new cases: `storage.json` kept, never created |
| R3 the mode | `tests/test_storage_cli.py`; `tests/test_ai_path_guard.py` policy-json deny |
| R4 1.1 / R5 1.2 / R6 1.3 | `tests/test_storage_gitignore.py`: `git status --porcelain` after a light task per mode |
| R7 db-local leaves no files | `tests/test_storage_db_mode.py` |
| R8 hooks in DB mode | the guard golden: files records identical, DB twins equal |
| R9 latency | `TestTimed` DB cases (WP1, WP5) |
| R10 push idempotent and offline | `tests/test_storage_sync.py` |
| R11 DSN never shown | `tests/test_storage_sync.py`, `tests/test_storage_cli.py`, `tests/test_ai_path_guard.py` |
| R12 psycopg optional | `tests/test_storage_sync.py` with the import blocked |
| R13 migrate | `tests/test_storage_migrate.py` |
| R14 dialog reaches all modes | `tests/test_setup.py`, `tests/test_dialog_contract.py` |
| R15 `.gitignore` block | `tests/test_storage_gitignore.py` |
| R16 topic questions stay files | `tests/test_storage_db_mode.py` |
| R17 Codex parity | `tests/test_end_to_end.py` db-local variant (`e2e_command`) |
| R18 consent | `tests/test_rr_store.py` triggers and chain; `consent audit` in `tests/test_storage_db_mode.py` |
| R19 mode flip mid-task | `tests/test_storage_db_mode.py` |
| R20 export byte-identical | `tests/test_storage_db_mode.py` round trip |

## Rollback

Each row is one commit, or one PR, on its own branch: `git revert <sha>` undoes it.
- Before WP7, nothing user-visible changes for a project with no `storage.json`.
- A project already migrated to a DB mode gets back with `state.py storage migrate --to files-local --apply`. The backup tar in `.ai/local/backup/` is the last resort.
