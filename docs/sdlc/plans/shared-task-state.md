# Plan: Shared task state — continue a task in flight from another machine

Intent: `docs/sdlc/intent/shared-task-state.questions.md` · Spec: `docs/sdlc/specs/shared-task-state.md`

Each row below is one task through `/rr-build`, in the order given. WP0 is a refactor and runs as its own task (C3). WP1 and WP3 are behaviour 2: start them with `start --mode full --by <name> --from-topic shared-task-state` and `--declare behaviour=2:"<the effect in the row>"`.

## Files that change

| Row | Files | What and why |
|---|---|---|
| WP0 · s1 | `tests/test_unattended_parity.py` (**new**) | Characterization first (C2): the six readers over `"", "0", "false", "No", " no ", "1", "yes", " 1 ", "anything"` agree. Extends what `tests/test_dialog_contract.py:494` checks for the two dialog switches only |
| WP0 · s2 | `hooks/guard/unattended.py` (**new**), `hooks/guard/runtime_budget.py`, `hooks/guard/paths.py`, `hooks/guard/dialog.py`, `tests/fixtures/install/non-tty.golden` | `runtime_budget`, `dialog` and the inline rule at `paths.py:129` import `ai_unattended` from a new stdlib-only leaf, `guard/unattended.py`, so no import cycle and no extra load on the path guard. The path guard read the value as latin-1 bytes, so `AI_UNATTENDED=U+00A0` counted as set there and nowhere else; it now reads as unset everywhere. Behaviour 0: `tests/fixtures/guard-characterization/golden.txt` byte-identical |
| WP0 · s3 | `skills/rr-setup/setup.py` | The rule at `setup.py:1048` becomes a named `ai_unattended()`. `rr_update/gate.py:19` and `rr_state/fs.py:184` stay as they are, because their packages install apart (`gate.py:31-32`) |
| WP1 · s1 | `skills/ai-task/memory_remote.py`, `tests/test_storage_sync.py`, `tests/test_storage_sync_pg.py`, `tests/fixtures/memory/partition.json` | `rr_lease`, `rr_live` in `DDL`; `SCHEMA_VERSION` 1 → 2 with an upgrade from 1 (`CREATE TABLE IF NOT EXISTS`). `push_live(con, remote)` sends `hot.state`, `hot.decision`, the journal and the docs of the task in flight, conditional on the lease. Never reads `session`, `handoff` or `consent` |
| WP1 · s2 | `skills/ai-task/rr_store.py`, `tests/test_rr_store.py`, `docs/storage.md` | The outbox kind `live`; `meta` keys `lease_task`, `lease_epoch`, `lease_lost`; no DDL change (`PRAGMA user_version` stays) |
| WP1 · s3 | `skills/ai-task/rr_state/fs.py`, `skills/ai-task/rr_state/cli.py`, `tests/fixtures/state/partition.json`, `tests/test_storage_sync.py` | `fs.write_state` (`fs.py:150`) and the journal/doc choke points add the `live` outbox row in `db-shared`. `cli.main` (`cli.py:279`) makes one bounded push attempt after `args.func` returns, as `close` does through `memory_remote.attempt_at_close` (`memory_remote.py:626`) |
| WP2 · s1 | `skills/ai-task/memory_remote.py`, `skills/ai-task/rr_state/fs.py`, `skills/ai-task/rr_state/start.py`, `skills/ai-task/rr_state/close.py`, `tests/test_storage_sync.py`, `tests/test_storage_db_mode.py`, `tests/fixtures/state/partition.json` | The lease: `start` takes epoch 1; a push that updates no row writes `lease_lost` and prints `LEASE_LOST`; every writing command refuses with exit 10 while `lease_lost` is set; `close` deletes `rr_live` and `rr_lease` with its push. The `fs.die` docstring (`fs.py:61-63`) gets code 10 |
| WP3 · s1 | `skills/ai-task/rr_state/storage_cmd.py`, `skills/ai-task/rr_state/cli.py`, `tests/test_storage_resume.py` (**new**), `tests/test_storage_cli.py`, `tests/fixtures/state/goldens/help.txt`, `tests/fixtures/state/partition.json` | `storage resume --list` (read-only) and `storage resume --task <id>` through `dialog.human_route(allow_dialog=True)` (`dialog.py:18`), with its failure cases (spec R5) |
| WP3 · s2 | `skills/ai-task/rr_state/handoff.py`, `skills/ai-task/rr_state/cli.py` (the `handoff` parser, `cli.py:162`), `tests/test_ai_task_state.py`, `tests/fixtures/state/goldens/help.txt` | `handoff --push` (spec R11) |
| WP3 · s3 | `skills/ai-task/rr_state/labels.py`, `skills/ai-task/rr_state/dialog_cmd.py`, `hooks/guard/dialog.py`, `tests/test_dialog_contract.py` | `storage resume --task <id>` as a dialog label, the way `storage migrate --to <MODE> --apply` is one (storage-modes WP8); the twin rule in the hook stays equal |
| WP4 · s1 | `docs/storage.md`, `CONTRIBUTING.md`, `ROADMAP.md`, `.ai/project/known-risks.md`, `docs/sdlc/specs/storage-modes.md` | The stale Status table; "In a cloud session": `RISKRAILS_DB_URL`, psycopg, `storage resume`; one line in ROADMAP §1 (Hybrid and resume); the accepted risk (spec decision 11); a `Revised` line in storage-modes pointing here |

`tools/state-partition.py --write` runs in every step that touches `rr_state` (CLAUDE.md).

## Order of work

1. **WP0** — `AI_UNATTENDED` parity (s1 test first, then s2, s3). Behaviour 0. It goes first because WP3 relies on `human_route`, which reads `fs.ai_unattended`.
2. **WP1** — the live push (s1 → s2 → s3). **The riskiest row:** s3 puts a network attempt after every `state.py` command. It is split from the lease so that its latency and its offline path are measured alone (`TestTimed` in `test_storage_sync.py`: the attempt with an unreachable remote stays under `sync.timeout_s`).
3. **WP2** — the lease and `LEASE_LOST`. It consumes WP1.
4. **WP3** — `resume`, `handoff --push`, the dialog label. It consumes WP2.
5. **WP4** — the docs. It consumes WP3.

## Risks

| Risk | How it shows | Answer |
|---|---|---|
| The push after every command slows every `state.py` call, or hangs it offline | `TestTimed`; the hook timeouts do not apply, but a slow `step-done` is felt | One attempt, bounded by `sync.timeout_s` (default 5 s); `RISKRAILS_DB_SYNC=0` off; no attempt when the outbox has no `live` row |
| A byte changes in files mode or in `db-local` (spec R8) | the state, guard and update goldens | the `live` row is added only when `rr_store.mode(root)` is `db-shared` |
| `session`, `handoff` or `consent` reach the remote by mistake | the fake-driver test in `test_storage_sync.py` | the test asserts the bytes of those slots never appear in any statement sent |
| Code 10 already means something | `grep -rn ", 10)" skills/ai-task` | checked in WP2 s1 before the code is taken |
| `resume` stops halfway | `AI_STORAGE_CRASH_AT=R1..R3` (new) | the cases of spec R5, each a test |
| A clone loses the lease while a step is half done | `LEASE_LOST` on the next push | the local copy stays readable; `storage export` still works |
| Postgres schema 1 → 2 on a remote that other clones on 4.5.0 use | `test_storage_sync_pg.py` | additive tables only; an older clone ignores them |

## Proof (tests)

| Requirement | Test |
|---|---|
| R1 | `test_storage_sync.py` `TestLive`: a `step-done` adds a `live` row and pushes it; offline it waits and the exit code is the command's |
| R2, R3 | `TestLive.test_lease_lost`: a second clone takes over, the first gets exit 10 on its next write; `status` still works |
| R4, R5 | `test_storage_resume.py`: resume, run twice (`RESUME_CURRENT`), stop halfway, refused with another task in flight, refused outside a human route |
| R6 | `test_storage_resume.py`: `--list` writes nothing (sha256 of the SQLite before and after) |
| R7 | `TestLive.test_close_releases` |
| R8 | the existing goldens: `tests/fixtures/state/goldens/*.txt`, `tests/fixtures/guard-characterization/golden.txt`, `tests/fixtures/update/goldens/*.txt` — only `help.txt` changes |
| R9 | `test_unattended_parity.py` |
| R10 | `test_storage_texts.py`: no text of resume or the live push names the host, the user or the DSN |
| R11 | `test_ai_task_state.py`: `handoff` without `--push` sends nothing; with it, once |
| all | `verify_command` once, then `e2e_command` once (`.ai/policies/testing.md:38-39`). In a cloud session `AI_TIMED_FACTOR=3` and `git fetch --unshallow origin` first (CONTRIBUTING) |

## Global constraints

- Hooks stay stdlib-only under `python3 -I -S`, with no network.
- `memory_remote.py` never imports `rr_state`; psycopg is imported only inside `load_driver`.
- No driver text, DSN, host or user reaches stdout, stderr or a raise (`from None`).
- No write transaction spans a network call or a subprocess.
- `session`, `handoff` (outside `handoff --push`) and `consent` never reach the remote.
- Files mode, `db-local`, and `db-shared` with no task in flight stay byte-identical.
- An import from the same layer or a higher one in `rr_state` is `SCOPE_CHANGE_REQUIRED`.

## Review focus

- A remote that answers but has schema 1 → `test_storage_sync_pg.py`, upgrade case.
- `resume` of a task id that is closed on the remote → `test_storage_resume.py`, refused.
- `resume` while this clone has `lease_lost` for the same task → takes it back, a new epoch.
- `RISKRAILS_DB_SYNC=0` with a `live` row pending → nothing sent, `storage sync` sends it later.
- A `decision` written by a hook after the last command → pushed by the next command (spec concern 2).
- `AI_UNATTENDED=" No "` across all six readers → `test_unattended_parity.py`.

## Rollback

Each row is one commit: `git revert <sha>`. The Postgres tables `rr_lease` and `rr_live` are additive, so an older clone ignores them, and `DROP TABLE` removes them.
