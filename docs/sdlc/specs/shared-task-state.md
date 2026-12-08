# Spec: Shared task state — continue a task in flight from another machine

Revised 2026-12-08: review of the flagged concerns (R1, R4, R11, Interfaces, Flagged concerns).

## Intent

**Problem.** The project's goal is to run riskrails "remotely". The person put it this way (2026-12-08): knowledge, states and so on are shared through one central place, for now a database. `db-shared` (`docs/sdlc/specs/storage-modes.md`, released in 4.5.0) already pushes the record of **closed** tasks to PostgreSQL. By design it never pushes a task still in flight. Hot state is "DB, never synced" (`storage-modes.md:97`, Design 1). That causes two problems:
- A task started on one machine cannot be continued on another one, such as a laptop and then a Claude Code on the web session.
- In a cloud session the local SQLite (`.ai/local/riskrails.sqlite3`) is lost along with the container. Every step of a task that did not reach `close` is lost with it.

**Outcome.**
- A user can start a task on machine A, run `state.py storage resume --task <id>` on machine B, and continue at the same step, with the same `task.md` and journal, and with the handoff when it was pushed (R11).
- When the container of a cloud session is reclaimed, the task loses at most the work since the last `state.py` command.
- Two machines never write the same task at the same time. The one that lost the task is told so, and it stops writing.

**Affected.**
- Users of `db-shared`, in both runtimes. The person who asked for this works alone, across their own machines and cloud sessions (Q4).
- `state.py` (`rr_state/storage_cmd.py`, `close.py`, `task.py`, `handoff.py`), `rr_store.py`, `memory_remote.py`, the Postgres schema, `docs/storage.md`, and the "In a cloud session" part of `CONTRIBUTING.md`.
- The hooks themselves do not change. They keep reading the local SQLite.

**Constraints and non-goals.**
- Hooks stay stdlib-only under `python3 -I -S`, with no network on the hook path. This is the same rule as in storage-modes.
- The modes `files-*`, `db-local`, and `db-shared` with no task in flight stay byte-identical to today.
- The consent ledger and `session.json` never travel (Q5, Q7).
- Not in this change:
  - teams passing a task from person to person (Q4 = A);
  - real-time co-editing;
  - pushing full logs;
  - a mode for teams that does not use Postgres.

**Open questions.** See §Open questions. None of them blocks the plan.

### Decisions taken

From `docs/sdlc/intent/shared-task-state.questions.md`. The person delegated Q3 to Q10 on 2026-12-08 ("do it as you see fit"), and the recommended option was recorded for each.

1. **Q1 = B.** Workers: the current model for the whole task.
2. **Q2 = B.** No deep research before the intent.
3. **Q3 = A.** `state`, `decision` and `handoff` travel. `session.json` and `consent.jsonl` stay local.
4. **Q4 = A.** The user is one person, moving between their machines and cloud sessions.
5. **Q5 = A.** A lease in Postgres. One clone holds the task, and another takes it over only with an explicit command. The old holder then stops.
6. **Q6 = A.** `state.py` pushes after every transition, and the hooks never reach the network. See Flagged concern 2 about the Stop hook.
7. **Q7 = A.** Approvals do not travel. Each machine gets its own.
8. **Q8 = A.** `state.py storage resume --task <id>`, with the DSN coming from the environment.
9. **Q9 = A.** The cloud session passes the human checks through the dialog. `AI_UNATTENDED` stays only for runs with no human. One `ai_unattended()` per installed package comes first, with a test that the copies agree.
10. **Q10 = B.** No research at the spec stage.

### Review of the flagged concerns (Vanssa, 2026-12-08)

11. **Concern 1.** Anyone with write access to the Postgres is trusted. Remote state is taken as the local file is, and the risk is recorded in `.ai/project/known-risks.md` (WP4).
12. **Concern 2.** Losing the hook writes made after the last `state.py` command is an acceptable risk.
13. **Concern 3.** The reversal of storage-modes is accepted as the current state and requirements.
14. **Concern 4.** The handoff leaves the machine, but only when needed. This spec reads that as an explicit command, `state.py handoff --push`, and never as part of the live push (R11). That narrows Q3.

## Requirements

- **R1 (live push, outcome 1 and 2).** In `db-shared`, every `state.py` command that commits a write to the `hot` rows `state` or `decision`, or to the journal or docs of the task in flight, adds one outbox row of kind `live`. After the commit it makes one push attempt, bounded by `sync.timeout_s`, the same as the push at close (`rr_state/close.py:198-200`).
  - Offline, the row waits in the outbox, and the command still exits with its own code.
  - The push sends the latest body of each slot, plus the journal lines and docs that are not pushed yet.
  - The `session` and `handoff` slots and the `consent` table are never read by the live pusher. A test asserts that their bytes never reach the fake driver. The handoff travels only through R11.
- **R2 (lease).** A task in flight in `db-shared` has one row in `rr_lease(project_id, task_key)`, holding `holder_clone` and `epoch`.
  - `start` creates the row with epoch 1 when the remote can be reached. Otherwise it creates the row at its first successful push.
  - Every live push is conditional: `... WHERE holder_clone = <this clone> AND epoch = <local epoch>`.
- **R3 (lease lost, outcome 3).** When a conditional push updates no row, the clone records `lease_lost` in `meta`, prints `LEASE_LOST — task <id> was taken over by clone <short> at <time>; this clone no longer writes it`, and exits 10.
  - From then on, every `state.py` command that writes the task refuses with the same line and exit 10.
  - `status`, `handoff --print` and `storage export` still work, so nothing local is lost.
  - `close --abandon` drops the local copy without touching the remote.
- **R4 (resume).** `state.py storage resume --task <id>` is the human's. It uses `dialog.human_route(allow_dialog=True)`: a terminal, the dialog pick, or `AI_UNATTENDED`. It:
  1. refuses when this clone has another task in flight (exit 9), and writes nothing;
  2. in one Postgres transaction, increments `epoch` and sets `holder_clone` to this clone;
  3. in one local `write_txn`, writes the `hot` rows (`handoff` only when the remote has one), the journal lines and the docs of the task, and puts `lease_epoch` and `lease_task` in `meta`;
  4. writes the journal line `resumed from clone <short> epoch <n>`.
- **R5 (resume failure cases).**
  - **Stops halfway after step 2.** The lease is held but the local copy is empty. Running it again sees this clone as the holder, skips step 2 and redoes step 3, because step 3 writes nothing until its single commit.
  - **Runs twice.** When this clone already holds the lease and the local hot rows exist, it is a no-op that exits 0 with `RESUME_CURRENT`.
  - **Never touches:** the consent table, the `session` slot, closed tasks, files outside `.ai/local/`.
- **R6 (list).** `state.py storage resume --list` is read-only and is not the human's. It prints one line per task in flight on the remote: the task id, step, holder, the last push, and `(this clone)` where that applies.
- **R7 (close).** `close` in `db-shared` deletes the task's `rr_live` and `rr_lease` rows in the same remote transaction as the push of the closed record, conditional on the lease. Offline, the delete waits in the outbox with the push.
- **R8 (no regression).** With no task in flight, or in any mode other than `db-shared`, the output of every command and every hook is byte-identical. The existing characterization tests and goldens are the proof.
- **R9 (`AI_UNATTENDED`, WP0).** Each installed package has one `ai_unattended()`: `hooks/guard`, `rr_state`, `rr_update` and `rr-setup`.
  - `hooks/guard/runtime_budget.py:57` and `hooks/guard/paths.py:129` import it from `hooks/guard/dialog.py:234`.
  - `skills/rr-setup/setup.py:1048` gets a named function.
  - A new test, `tests/test_unattended_parity.py`, runs the four functions over `"", "0", "false", "No", " no ", "1", "yes", " 1 "` and asserts that they agree.
  - This is behaviour 0: no guard decision moves.
- **R11 (handoff, on demand).** `state.py handoff --push` sends the current handoff to `rr_live` once, with the same conditional write as R1. It is the agent's own command, because pushing is the reason `db-shared` was chosen. Without `--push`, `handoff` stays local, as today.
  - Pushing again replaces the remote handoff, and `close` deletes it (R7).
  - With no remote, it prints `storage: sync pending` and exits 0. The row waits in the outbox.
- **R10 (secrets).** The rules of storage-modes R11 still apply. The DSN comes only from `RISKRAILS_DB_URL` or `.ai/local/storage.json`. No text printed by resume or by the live push names the host, the user or the DSN.

## Design

### 1. What travels

| Slot or table (local SQLite) | Today in `db-shared` | With this change |
|---|---|---|
| `hot.state`, `hot.decision` | never synced | pushed live to `rr_live` (latest body, with `rev`) |
| `hot.handoff` | never synced | pushed only by `state.py handoff --push` (R11) |
| journal and docs of the task in flight | pushed at close | pushed live, with the same keys as at close (`rr_journal`, `rr_task_docs`) |
| `hot.session` | never synced | never synced |
| `consent` | never synced | never synced |
| logs | excerpts at close | unchanged |

The journal and docs reuse the append-only, content-addressed tables and keys that already exist (`memory_remote.py:59-62`). Only the three hot slots need a mutable table, and the lease guards that table.

### 2. Lease

- The lease uses an epoch, not a lock with a timeout. A clone that disappears, such as a reclaimed container, holds the lease until another clone runs `resume`. Nothing expires on its own, so two writers can never overlap.
- The take-over is explicit, and it is the human's (R4). This is the same route as `storage set`.
- The old holder finds out at its next push (R3). Until that push it can still write locally. Those writes are kept local and are never pushed: the conditional `UPDATE` refuses them.

### 3. Data flow

```
state.py <cmd>  -> write_txn(local)  -> outbox(live, task)
                -> commit
                -> push attempt (bounded) -> PG txn: UPDATE rr_live ... WHERE holder=me AND epoch=e
                                             + INSERT rr_journal / rr_task_docs ON CONFLICT DO NOTHING
                                             0 rows -> LEASE_LOST (R3)
hooks           -> local SQLite only (unchanged)
storage resume  -> PG txn: epoch+1, holder=me -> local write_txn: hot + journal + docs + meta
close           -> local txn (unchanged) -> push: record + DELETE rr_live/rr_lease WHERE holder=me
```

### 4. A cloud session

1. The environment holds `RISKRAILS_DB_URL` as a secret, and the setup script installs `psycopg`. The repository's committed `.ai/policies/storage.json` already says `db-shared`.
2. At start, a fresh clone has no SQLite. `state.py` creates it, as it does today.
3. The person, or the environment's setup script, runs `state.py storage resume --list`, then `storage resume --task <id>` through the dialog.
4. Each later `state.py` command pushes live. When the container is reclaimed, at most the hook writes since the last command are lost (Flagged concern 2).

### 5. Rejected alternatives

- **Copying the whole SQLite file to object storage or to git.** The consent ledger and the session would travel with it, there is no concurrency control, and V6 refuses hot state in git.
- **Postgres as the live store, read by the hooks.** That puts the network on every tool call, and a network blip would turn the guards off. It was already rejected in storage-modes.
- **Last writer wins (Q5 B).** A reclaimed container that comes back, or a second laptop, would silently overwrite a newer step.
- **A lease with a timeout.** Clocks across machines and the cost of a heartbeat, with no gain for one person who takes over explicitly.

## Interfaces

### CLI

```
state.py storage resume --list                 read-only; one line per task in flight
state.py storage resume --task <id>            the human's; RESUME_DONE | RESUME_CURRENT; exit 9 on refusal
state.py handoff --push                        sends the handoff once (R11); HANDOFF_PUSHED | storage: sync pending
```

### Exit codes

- `10 LEASE_LOST` is new. The docstring of `fs.die` (`rr_state/fs.py:61-63`) gets the line, keeping one meaning per code.

### Postgres DDL (added to `memory_remote.DDL`; `SCHEMA_VERSION` + 1)

```sql
CREATE TABLE IF NOT EXISTS rr_lease(project_id uuid, task_key text, holder_clone uuid NOT NULL,
  epoch bigint NOT NULL, taken_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(project_id, task_key));
CREATE TABLE IF NOT EXISTS rr_live(project_id uuid, task_key text,
  slot text CHECK (slot IN ('state','decision','handoff')), body bytea NOT NULL, rev bigint NOT NULL,
  step_id text, updated_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(project_id, task_key, slot));
```

### SQLite

- `meta` gets the keys `lease_task`, `lease_epoch` and `lease_lost`. The schema does not change.
- The outbox kind `live` is new.

### Env vars

- `RISKRAILS_DB_SYNC=0` turns off the live push as well. No new variable is added.

### Tests and goldens

| Change | Pinned by |
|---|---|
| R1 and R3, the live push, LEASE_LOST, session and consent never sent | `tests/test_storage_sync.py` (fake driver), new class `TestLive` |
| R4 to R6, resume, run twice, stop halfway, list | new `tests/test_storage_resume.py`; the real-Postgres cases behind `RISKRAILS_TEST_PG_URL` in `test_storage_sync_pg.py` |
| R8, no regression | the existing goldens unchanged: `tests/fixtures/state/goldens/help.txt` gets only the new `resume` line |
| R9, `AI_UNATTENDED` | new `tests/test_unattended_parity.py`; the guard golden byte-identical |
| The partition | `tools/state-partition.py --write`, `tests/fixtures/state/partition.json` (CLAUDE.md, rr_state) |

### Work packages

| WP | What | Behaviour (CLAUDE.md) |
|---|---|---|
| WP0 | R9, one `ai_unattended()` per package and the parity test | 0, refactor only (C3) |
| WP1 | The Postgres DDL, the outbox kind `live`, the live push (R1, R10) | 2: hot state leaves the clone |
| WP2 | The lease and LEASE_LOST (R2, R3, R7) | 1: adds a refusal |
| WP3 | `storage resume` and `--list`, `handoff --push` (R4 to R6, R11) | 2: a new human route through the dialog |
| WP4 | Docs: `docs/storage.md` (also fixes the stale Status table), `CONTRIBUTING.md` "In a cloud session", a line in `ROADMAP.md` §1 pointing Hybrid at resume, the accepted risk in `.ai/project/known-risks.md` | 0 |

## Policy conformance

- **C1.** Today's `db-shared` stays the behaviour for closed tasks, and the record tables keep their keys.
- **C2.** WP0 begins with the parity test, which pins the copies as they are today.
- **C3.** WP0, the refactor, is separate from WP1 to WP3, the feature.
- **C4.** Each WP names its files above. `/rr-plan` makes the lists exact.
- **C5.** `resume` goes through `human_route`, and nothing merges or deploys.
- **C6.** The weight is given by the effect on a user project: hot state leaves the clone, and a new approval route. That makes it behaviour 2, declared as `--declare behaviour=2:"hot state of a task in flight is pushed to the shared Postgres, and storage resume takes a task over through the dialog"` and started with `start --mode full`.
- **`CLAUDE.md`, rr_state.** No new import from the same or a higher layer. `resume` lives in `storage_cmd.py`, and the push lives in `memory_remote.py`, which never imports `rr_state`.
- **`.ai/policies/safety.md` threat model.** See Flagged concern 1.
- **storage-modes constraints.** No network in the hooks. psycopg stays optional: without it the live push waits in the outbox, and `resume` says to install it.

## Flagged concerns

1. **Remote state is trusted like the local file.** Anyone who can write to the Postgres with the DSN can change `rr_live.state`, for example marking a review as passed, and a `resume` would load it. Approvals for git (`hooks/guard/git.py:288`) need a live pick of this session, which does not travel, so commits and pushes stay protected. A step or review status that only `state.json` records does not.
   - Proposal: `resume` checks the pulled `state.json` with the same validator as `task.load`, and writes the journal line with the sha256 of every slot. `rr-status` shows "resumed from".
   - Whether the guards should go further than an agent's mistakes is for the person to decide, under `safety.md`.
   - **Accepted (decision 11):** anyone with write access is trusted. The validator and the journal line stay, as a check against a broken row, not an attacker.
2. **"Push at Stop" (Q6 = A) contradicts "hooks never reach the network".** The Stop hook can only add to the outbox. The push happens at the next `state.py` command. This design follows the constraint: what a hook writes after the last `state.py` command, such as `decision` counters, can be lost when a container is reclaimed. **Accepted (decision 12).**
3. **This reverses a decision of storage-modes.** "Never pushed: … a task still in flight" (`storage-modes.md:97`) and "Hot state is per clone" (line 145). This spec replaces them for `db-shared`, so that spec needs a `Revised` line pointing here when WP1 lands. **Accepted (decision 13).**
4. **Handoff text leaves the machine.** `handoff.md` can contain paths, code excerpts, or text the person typed. Today it stays local. In `db-shared` it gets the same exposure as `task.md` already has at close. The description of the mode in `/rr-setup` should say so (WP4). **Resolved (decision 14):** only `handoff --push` sends it (R11).
5. **The design was written by this session, which runs on the STRONG model.** No separate `architect` agent was used: `choice ask --kind architect` printed `architect=off`, and the STRONG model was the same.

## Open questions

- Does a team mode (Q4 B or C) need a per-person lease or an approval of the take-over by the old holder? Owner: Vanssa. It does not block this change.
- Should Hybrid mode (`ROADMAP.md` §1) let a cloud run take over a task by itself through `--via self`? Owner: Vanssa, in the Hybrid spec.
