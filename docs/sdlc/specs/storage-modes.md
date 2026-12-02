# Spec: Storage modes — where a project's riskrails record lives

## Intent

**Problem.** riskrails writes its runtime record as files in the project tree: state, logs, task reports, journal, questions and memory packages. In new-shop-2019 (session 9e82f4eb, 2026-12-02) the user asked "all logs into the local sqlite, so git is cleaned of the unneeded logs … also the questions and the states" and "do not write to disk, only to the database". That could not be done:
- the plugin writes about 200 sites in about 35 modules directly to files;
- `.ai/local/memory/index.sqlite3` is only a derived index (`skills/ai-task/memory_store.py` `SqliteHistory`), and the files stay the source of truth;
- `.ai/memory/*.jsonl` had grown to 1.3 MB;
- `docs/sdlc/**/*.questions.md` and `.ai/state/logs/` were not git-ignored.

Only a manual cleanup was possible. Today nothing stores the share state: it is derived from `git check-ignore` (`skills/ai-task/memory_io.py:92-98`).

**Outcome.** In `/rr-setup` (and `--options`) a user picks one of five storage modes. Each mode is testable by what `git status` and the file tree show after a task:

| # | mode key | what goes to git | where the runtime record lives |
|---|---|---|---|
| 1.1 | `files-local` | nothing riskrails writes at runtime | files, ignored |
| 1.2 | `files-shared-light` | knowledge only: policies, rules, `.ai/project/`, constitution, specs, plans, intent | files; state and logs ignored |
| 1.3 | `files-shared-full` | knowledge plus the record (reports, memory) | files |
| 2 | `db-local` | knowledge only | local SQLite, no state or log files on disk |
| 3 | `db-shared` | knowledge only | local SQLite, plus a push to a shared PostgreSQL |

**Affected.**
- Users of riskrails in any project, in both runtimes (Claude Code, Codex).
- `state.py` and its `rr_state` modules, the memory modules, the hooks and their guards, and `/rr-setup`, together with update and `.gitignore` management.

**Constraints and non-goals.**
- The default for new and existing projects stays byte-identical to today.
- Hooks stay stdlib-only under `python3 -I -S`, with no network on the hook path.
- Nothing is migrated without an explicit command.
- Specs, plans, intent, the constitution, policies, rules and `.ai/project/` stay files in every mode.
- Not in this change:
  - a store per developer (one developer on the DB while another stays on files);
  - merging `memory enable --share` into the new block;
  - logs in Postgres beyond excerpts.

**Open questions.** See §Open questions; none blocks the plan.

### Decisions taken

From `docs/sdlc/intent/storage-modes.questions.md`, in the order they were asked:

1. **Q1 = A.** In DB modes all hot state lives in the local SQLite: `state.json`, `session.json`, `decision.json`, `consent.jsonl` and `handoff.md`. Hooks read and write it with stdlib `sqlite3`, and no state file stays on disk.
2. **Q2 = A.** The remote is PostgreSQL. The local SQLite stays the working copy, and `state.py` pushes the record through an outbox. psycopg is an optional dependency, used only by the sync. Hooks never touch the network.
3. **Q3 = B.** Plans and intent stay files in every mode, because people edit them. Only the runtime record goes into the database.
4. **Q4 = B.** The `/rr-setup` dialog may pick any mode, including the sharing ones (1.3 and 3). This is a behaviour 2 change.
5. **Q5 = A.** `state.py storage migrate --to <mode>`:
   - runs as a dry run first;
   - takes a backup;
   - is idempotent and resumes where it stopped;
   - removes an original only after a verified copy.
6. **Q6 = A.** The remote DSN comes from `RISKRAILS_DB_URL` or `.ai/local/storage.json` (git-ignored, mode 0600). It never goes into git and never into model context.
7. **Q7 = A (F2).** The default for a new project stays today's behaviour, which is 1.2-like. It is shown as `default`, and `files-local` is an explicit pick.
8. **Q8 = A (F9).** `db-shared` pushes automatically at close. Picking the mode is standing consent, and the option's description says so.

### Which database, and why

- **Local: SQLite.** It is in the stdlib, so the hooks under `-I -S` can load it. The plugin already uses it (`memory_store.py`), it needs no server, and it works offline.
  - In WAL mode, readers never block the single writer, which suits many short hook reads plus one `state.py` writer.
  - Postgres cannot be the local store, because the hooks cannot import a driver: `-S` hides site-packages.
- **Shared: PostgreSQL.** It is a standard server and can be self-hosted. It has real transactions and `ON CONFLICT DO NOTHING`, which gives an idempotent append-only union across developers. `jsonb` holds the entries.
  - It is reached only from `state.py`, at close or through `storage sync`; offline, records wait in the outbox.
  - Rejected:
    - libSQL/Turso: one hosted vendor and its own dialect.
    - `psql` as a subprocess: still a client to install, SQL passed through the shell, fragile transactions, and the DSN in argv.
    - Postgres in the hooks: the network on every tool call, and a network blip would turn the guards off.

## Requirements

- **R1 (default unchanged).**
  - A project with no `.ai/policies/storage.json` writes the same paths and bytes as today, and its scaffolded `.gitignore` is the current snippet.
  - Every existing golden and characterization test stays byte-identical.
  - Pinned by `tests/test_setup.py:489`, `tests/test_scaffold_idempotency.py:128` and the guard golden.
- **R2 (existing projects).**
  - `/rr-setup --update` never creates `storage.json` and never moves a record.
  - Files and packages modes, with or without the index, keep working with no migration.
- **R3 (the mode).**
  - The mode is one of `files-local | files-shared-light | files-shared-full | db-local | db-shared`, stored in `.ai/policies/storage.json`, which is committed.
  - Only `storage set` and `storage migrate --apply` write the file.
  - An agent's edit is denied by the existing policy-json pattern (`hooks/ai-path-guard-defaults.json:31`).
- **R4 (1.1).** After a light task under `files-local`, `git status --porcelain --untracked-files=all` lists no path that riskrails wrote at runtime, topic questions included.
- **R5 (1.2).** Knowledge is tracked, including the topic questions. State, logs, reports, memory and `.ai/local/` are ignored.
- **R6 (1.3).** The record (`.ai/reports/`, `.ai/memory/`) is tracked and checked by the existing pre-push validator. Hot state, `.ai/state/logs/` and `.ai/local/` are never tracked; V6 already refuses them.
- **R7 (2).** A light task from `start` to `close` under `db-local`:
  - leaves no file under `.ai/state/` (except the shipped README), `.ai/reports/`, `.ai/memory/` or `.ai/local/memory/`;
  - changes only `.ai/local/riskrails.sqlite3` and its `-wal` and `-shm` files;
  - prints the same lines from `recall`, `memory search|show|risks`, `status`, `handoff --print` and `questions` as files mode does for the same task (an equivalence test).
- **R8 (hooks, Q1).**
  - In DB modes the hooks read and write hot state through stdlib `sqlite3` only. They never import `rr_state` (`docs/architecture.md:125-127`) and never use the network.
  - Every files-mode guard golden record is unchanged, and the new DB-mode records equal their files-mode twins.
- **R9 (latency).**
  - `TestTimed` gains DB-mode cases, with budgets fixed by a measurement in WP1.
  - Any budget above today's table (`docs/hook-performance.md:33-39`) needs the human's acceptance.
- **R10 (3, Q2).**
  - `db-shared` pushes the record of closed tasks idempotently: entries, seals, redactions, and each closed task's `task.md` and journal.
  - Offline, the push waits in the outbox and `close` still exits 0.
  - Never pushed: hot state, the consent ledger, session data, full logs, and a task still in flight.
- **R11 (secrets, Q6).**
  - The DSN never appears in git, stdout, stderr, a journal line, a SQLite row or model context.
  - `.ai/local/storage.json` is read only at mode 0600.
  - The path guard denies an agent reading it.
- **R12 (optional driver).**
  - psycopg is imported only by `memory_remote.py`.
  - Without psycopg, `db-shared` works locally, the sync stays pending, and `storage show` prints the install hint.
- **R13 (migrate, Q5).** `storage migrate`:
  - is a dry run by default;
  - with `--apply`, takes a backup first, is idempotent and resumes where it stopped;
  - removes an original only after a sha256-verified copy, and only by leaving it in the backup;
  - never removes a file git tracks;
  - refuses while a task is in flight or a decision is open.

  The failure cases are in §Design 7.
- **R14 (dialog, Q4).**
  - `/rr-setup` and `--options` reach all five modes within the dialog caps: 4 decisions per call (`rr_state/dialog.py:121`) and 2 to 4 options each.
  - The pick runs as a dialog command option.
  - Declared behaviour 2.
- **R15 (.gitignore).**
  - The mode's lines are one managed block. Writing it is idempotent.
  - The block is placed after every riskrails line, because in git the last match wins.
  - Each class is checked with `git check-ignore` after the write.
  - Lines outside the block are never rewritten.
- **R16 (topic questions, Q3).** Topic questions stay files in every mode. Only their git status depends on the mode (table in §Design 1).
- **R17 (Codex parity).** `tests/test_end_to_end.py` drives one task through both runtimes in `db-local`.
- **R18 (consent).**
  - In the DB the consent ledger is append-only (triggers) and hash-chained.
  - `consent audit` gives the same verdicts as in files mode.
- **R19 (mode flip mid-task).** A mode change, including one that arrives through `git pull`, never disarms a guard for a task in flight: the hooks read the store the task lives in.
- **R20 (export).** `storage export` renders `task.md`, the journal, the logs, the handoff and the archived state byte-identical to files mode (a round-trip test).

## Design

### 1. Record classes by mode

| Class (paths today) | default (no file) | 1.1 | 1.2 | 1.3 | 2 | 3 |
|---|---|---|---|---|---|---|
| Knowledge and config: `.ai/{policies,rules,project}/`, `.ai/AGENTS.md`, `VERSION`, `docs/sdlc/{constitution,specs,plans,intent}` | tracked | tracked | tracked | tracked | tracked | tracked |
| Topic questions `docs/sdlc/intent/<slug>.questions.md` | tracked | **ignored** | tracked | tracked | **ignored** | tracked |
| Hot state `.ai/state/{state,session,decision}.json`, `consent.jsonl`, `handoff.md` | file, ignored | file, ignored | file, ignored | file, ignored | **DB** | **DB**, never synced |
| Record `.ai/reports/<id>/*`, `.ai/memory/*.jsonl` | file, ignored | file, ignored | file, ignored | file, **tracked** | **DB** | **DB**, pushed |
| Logs `.ai/state/logs/<id>/` | file, ignored | file, ignored | file, ignored | file, ignored | **DB** (zlib) | **DB**, excerpts pushed |
| `.ai/local/` | ignored | ignored | ignored | ignored | holds the DB file; the outbox becomes a table | same |

Notes on the table:

- **"Everything" in 1.3 means the record.** Hot state is per clone, and consent must never travel.
- **Topic questions stay files.** `ask --topic` also runs without `.ai/` (`rr_state/fs.py:111-136`), and humans fill their `[Answer]:` lines. The local modes ignore them, which answers the new-shop-2019 complaint.

### 2. Where the mode lives and how each reader learns it

- **The two config files:**
  - `.ai/policies/storage.json` is project-wide and committed. It holds the mode, the `project_id` for the remote, and how the mode was set.
  - `.ai/local/storage.json` is per developer, 0600 and git-ignored. It holds the DSN and the sync settings.

  This mirrors `memory.json` plus `.ai/local/memory/config.json`.
- **`state.py`** resolves the mode once per process through `rr_store.mode(root)`.
- **Hook readers don't parse the mode.**
  - They keep today's file stat first (`hooks/guard/decision.py:35`, `hooks/guard/scope.py:336-339`).
  - Only when the file is absent and `.ai/local/riskrails.sqlite3` exists do they load `rr_store` by path and query it.
  - This survives a mode flip by `git pull`, a garbled `storage.json`, and a task still in flight in the old store (R19).
  - Files mode pays one extra failed stat.
- **Hook writers follow their source.** `dialog-gate` and the decision gate append consent to the store the decision came from. `context-guard` writes the session to the mode's store.
- **Rejected:**
  - The mode per developer in `.ai/local/`: the git effects are project-wide, so teammates would disagree.
  - A key in `memory.json`: it would mix two switches.
  - Deriving the mode from git, as `memory_io.shared()` does: that cannot express "db", and a git subprocess per hook call is too slow.

### 3. Components

| Component | Responsibility |
|---|---|
| `skills/ai-task/rr_store.py` (new) | Stdlib only, no riskrails imports. Mode resolution, DDL, connection settings per role, hot slots, append streams, docs and logs, the write transaction, the gitignore block text. Imported by `rr_state/fs.py`; loaded **by path** in hooks and `rr_update`, as `weight.py` is |
| `rr_state` choke points | `task.load/save`, `fs.read_session`, `journal.append_journal/read_journal`, ledger, `handoff`, `report` (task.md), `questions` (task mode), `verify` log, `close` archive, `locks`. Each gets a db branch; the files branch keeps today's code |
| `rr_state/storage_cmd.py` (new) | `storage show / set / migrate / sync / export` |
| Memory in the DB | `memory_store.DbHistory` (entries are authoritative), a `DbReader` for `memory_compact`, export at close into tables, risks, status. `open_history` picks `DbHistory` when the store is db |
| `skills/ai-task/memory_remote.py` (new) | Postgres push and pull, psycopg loaded lazily, fixed error classes. Kept apart from `memory_sync.py`, which stays the pre-push validator |
| Hooks | `guard/{decision,scope,paths,dialog}.py`, `dialog-gate.py`, `context-guard.py` and `runtime-gate.py`, each with a DB branch behind "files first, then DB" |
| `skills/rr-setup/setup.py` | `storage_option`, plus the storage and share rounds (§6) |

**Rejected:**
- Duplicating the DB code inside the hooks, the house style for the ledger: two code bases writing one SQLite schema can corrupt it, and a parity test does not catch that.
- A full rewrite into FileStore and DbStore classes: it risks R1's byte-identity.
- A daemon that owns the DB: `docs/hook-performance.md` rules out a daemon.

### 4. SQLite: one file, bytes not rows

- **One file, `.ai/local/riskrails.sqlite3`.** The snippet's `.ai/local/` line already ignores it. Because hot state and record share the file, `close` is one atomic transaction.
  - Rejected: separate hot and record files, because ATTACH gives no atomic commit across WAL databases.
  - Rejected: one file per task.
- **The DB stores each file's bytes as a BLOB**, plus the columns the hooks need: `step_id` and `open_decisions`.
  - Existing parsers and goldens run on the same bytes.
  - Migration is verified by sha256, and export is byte-identical.
  - Rejected: normalised tables, which would rewrite every parser and break R20.
- **Settings:**
  - `journal_mode=WAL`, set once by `state.py` when it creates the file.
  - `synchronous=NORMAL`, except `FULL` for the consent append and the migrate flip.
  - `busy_timeout`: `state.py` 5000 ms (`AI_STORAGE_BUSY_MS`); hook readers 200 ms; hook consent writers 2000 ms; the `context-guard` session write 500 ms, after which it skips and fails open as today.
  - Every write runs in `BEGIN IMMEDIATE`.
  - Hook readers open `?mode=ro` with `query_only=1`.
  - The questions lock (`locks.py`) becomes a re-entrant depth counter around one transaction.
- **Rule:** no write transaction spans a subprocess (verify, git). A test patches `subprocess.run` to check it.
- **Refusals:** DB modes are refused where WAL does not work (NFS, SMB, `/mnt/c`) and where `python3 -I -S -c "import sqlite3"` fails.

### 5. Data flow under `db-local`

- **`start`, `step-done`, `ask`, `answer`, `gate`** go through the `fs` and `task` primitives, then `rr_store.write_txn` and the `hot`, `journal` and `docs` tables.
- **`verify`** streams the command's output into a bounded buffer (`log_max_bytes`) and stores it zlib-compressed in `logs`. Readers use `storage export --task T --log suite-2 [--grep RE | --tail N]`; `log-reader` has Bash.
- **`close`** is one transaction:
  1. the archived state goes to `tasks`;
  2. `task.md` goes to `docs`;
  3. the journal gets its close line;
  4. the hot rows for state and handoff are deleted;
  5. the entries and the seal are written;
  6. an outbox row is added.

  After the commit, `db-shared` makes one push attempt.
- **A hook call:** `find_ai_root` → files check → `has_db` → load `rr_store` → one read-only query returning `(open_decisions, step_id, body)`. The decision and scope checks of one guard process share that connection.
- **Memory packages and the DB merge.**
  - In DB modes the index tables of `memory_store.py` become the authoritative store; the index's `tasks` table is renamed `seals`.
  - Rids are content hashes, so they serve as idempotency keys for migration and the remote.
  - Files modes are unchanged, packages mode included.
  - Rejected: packages as files in DB modes (the 1.3 MB jsonl stays), and writing both files and DB (two sources of truth).

### 6. Setup dialog under the caps (Q4)

The setup call already uses all 4 decisions: memory, runtime, survey and verify (`tests/test_setup.py:417`). Storage therefore gets its own round **S**, opened before the options call.

- **Round S, mode unset or 1.1:** `[Files, local — today's default (keep) | Database, local | Shared with the team ▸]`.
- **Round S, otherwise:** `[Keep — <current> | Files, local | Database, local | Shared with the team ▸]`, with the current mode's own entry removed.
- **Round S2**, opened only after `SETUP_PICK storage=share`: `[Knowledge through git (1.2) | Everything through git (1.3) | Everything through a shared PostgreSQL (3) | Back — keep <current>]`.

Each non-keep option is a command option that runs `python3 <state.py> --root <project> storage migrate --to <mode> --apply`. Every sharing mode sits behind a second, deliberate pick.

- In DB modes the memory decision reports `unavailable`, because DB modes always compact the record.
- Without a dialog (`OPTIONS_FALLBACK`), the storage command is printed for the human's terminal, as memory's is today.
- Rejected: a fifth decision, a five-option decision (both over the cap), and keeping the mode through the free-text "Other" answer.

### 7. Migration phases and failure cases

**The phases:**

| Phase | What it does |
|---|---|
| M1 preflight | Checks that no task is in flight, no decision is open, and no unfinished migration targets another mode; that sqlite3 loads under `-I -S` and WAL works; that free space is at least 2× the source; and runs `quick_check` |
| M2 backup | Tars the source set into `.ai/local/backup/storage-<ts>.tar` |
| M3 copy | Copies each item with `INSERT OR IGNORE` and records `copied_at` |
| M4 verify | Checks that the row's sha256 equals the source file, and records `verified_at` |
| M5 flip | Writes `storage.json` and the gitignore block |
| M6 move | Removes each verified, **untracked** original (it is already in the backup) and records `moved_at`; removes directories once they are empty |
| M7 done | Sets `finished_at` on the migration row |

**Failure cases:**

- **It stops halfway.**
  - Before M5: the mode is unchanged and the files are intact, and the DB is at most partly filled. A rerun skips the items already copied.
  - After M5: the DB is verified complete, and a rerun finishes M6.
  - An item that changed between M3 and M4 fails its sha check and is copied again; a journal gets its missing lines appended.
  - Fault injection: `AI_STORAGE_CRASH_AT=M2..M7`.
- **It runs twice.**
  - After M7 it prints `nothing to migrate — mode already <m>` and exits 0 with no writes.
  - A different target while a migration is unfinished exits 9 and names `--resume` or `--abort`.
- **A task is in flight or a decision is open.**
  - It exits 9: `STORAGE_REFUSED — task T-… is in flight in the files store: 'state.py close' (or 'close --abandon') first; a task finishes in the store it started in`.
  - The session is not migrated; the next prompt recreates it.
  - `consent.jsonl` is copied with `origin='migrated'` and its original bytes.
- **The DB is locked.** A busy wait past 5 s exits 3, nothing is flipped, and a rerun continues.
- **The DB is corrupt.**
  - `quick_check` fails at M1 or in `storage show --check`.
  - `state.py` writes exit 3 and print the restore command from the newest backup.
  - The hooks fail open, and `context-guard` warns at SessionStart.
- **It never touches:**
  - `docs/sdlc/**`;
  - `.ai/policies/**`, except `storage.json`;
  - `.ai/rules/**`;
  - `.ai/project/**`;
  - `.ai/AGENTS.md`, `.ai/VERSION` and `.ai/state/README.md`;
  - the root `CLAUDE.md` and `AGENTS.md`, `.claude/` and `.codex/`;
  - `.git/` (no `git rm`, no hook writes);
  - any tracked file: it is copied and listed with `git rm -r --cached …` for the human;
  - `.ai/local/memory/config.json` and `.ai/local/plugin-update/`;
  - `~/.claude` and `$CODEX_HOME`;
  - existing backups.
- **The `.gitignore` edit.**
  - It writes a temp file in the same directory, then replaces the original.
  - An identical block means no write.
  - A hand-edited block exits 9 and prints the expected block.
  - A symlinked `.gitignore` is refused.
  - CRLF line endings are kept.
  - An override found by `check-ignore -v` exits 1 and names the file and line.
  - Outside a git work tree it says "nothing verified".

### 8. Postgres sync (3)

- **Push set:** the entries (seals and risks included), redaction tombstones, and each closed task's `task.md` and journal.
- **Pull set:** entries and tombstones from other clones.
- **Conflicts:** an append-only, content-addressed union.
  - `INSERT … ON CONFLICT DO NOTHING`, keyed by `(project_id, rid)`, `(project_id, task_key, clone_id, seq)` and `(project_id, task_key, name, sha256)`.
  - Two seals for one key go to `conflicts`, as V3 records them today.
  - A redaction is the only remote mutation.
- **Idempotency.**
  - Each push is one transaction with a `batch_id` recorded in `rr_push_log`.
  - The outbox row is deleted only after the commit.
  - The pull watermark (`serial`) advances only after the local commit.
- **Offline.**
  - `close` prints `storage: sync pending (N) — 'state.py storage sync' retries` and exits 0.
  - `RISKRAILS_DB_SYNC=0` turns the push at close off.

### 9. The `.gitignore` block

`storage set` and `storage migrate` rewrite exactly one block:

```
# riskrails storage <mode> (managed: 'state.py storage set' rewrites this block)
…
# end riskrails storage
```

- **Block contents:**
  - 1.1 and 2: `docs/sdlc/intent/*.questions.md` and `.ai/state/logs/`;
  - 1.2 and 3: `.ai/state/logs/`;
  - 1.3: `.ai/state/logs/`, `!.ai/memory/` and `!.ai/reports/`.
- `memory enable --share` stays append-only (C3); merging it into the block is a follow-up.
- Rejected: append-only toggles, and `.git/info/exclude` (per clone, and invisible to CI).

## Interfaces

### Files

```json
// .ai/policies/storage.json (committed)
{"schema": 1, "mode": "db-shared", "project_id": "<uuid4, set when the mode turns shared>",
 "set_at": "2026-12-02T10:00:00Z", "set_by": "<git user.name>", "via": "dialog C12/D4" | "terminal" | "unattended"}
// .ai/local/storage.json (per developer, 0600, git-ignored, deny-read for agents)
{"schema": 1, "remote": {"url": "postgresql://user@host:5432/db?sslmode=require"}, "sync": {"at_close": true, "timeout_s": 5}}
```

- The env var wins over the file.
- The recommended DSN carries no password; the password goes in `~/.pgpass` or `PGPASSFILE`.
- `storage show` warns when the DSN carries a password.

### CLI

**Exit codes:**

| Code | Meaning |
|---|---|
| 0 | ok |
| 1 | validation or verify mismatch |
| 2 | usage |
| 3 | aborted, retry (locked, remote) |
| 5 | `APPROVAL_REFUSED` |
| 9 | `STORAGE_REFUSED` (new) |

```
state.py storage show [--json] [--check]
state.py storage set <mode>                        human route; only when no data moves, else 9 naming migrate
state.py storage migrate --to <mode>               dry run: manifest, counts, bytes, refusals
state.py storage migrate --to <mode> --apply       human route: terminal | AI_UNATTENDED | dialog pick
state.py storage migrate --resume | --abort        human route
state.py storage sync [--push-only|--pull-only|--status] [--timeout S]     db-shared only
state.py storage export (--task ID [--what task.md|journal|state|docs|all] [--log NAME [--grep RE] [--tail N]]
                        | --handoff | --consent | --all) [--out DIR|-]      read-only; --out inside the tree only if ignored
```

### Setup option

- `setup.py options --json` gains `{"key":"storage","state":"set|unset","current":<mode>,"explicit":bool,"move":{"tasks":N,"logs":N,"bytes":N},"sqlite_hooks":bool,"wal":bool,"remote_configured":bool}`.
- New flag: `options --open --share` opens round S2.
- `SETUP_VALUES` gains `"storage": ("keep","share")` and `"share": ("keep",)`.
- `setup_command_why` (`rr_state/dialog_cmd.py`) and `labels.state_label_ok` (`rr_state/labels.py`) accept exactly `storage migrate --to <MODE> --apply`. Their twin in `hooks/guard/dialog.py` stays equal (`tests/test_dialog_contract.py`).
- The plain-words description: "Switch where the project's task record is kept, and what of it git sees."

### Env vars

| Var | Meaning |
|---|---|
| `RISKRAILS_DB_URL` | The DSN |
| `RISKRAILS_DB_SYNC=0` | No push at close |
| `AI_STORAGE_BUSY_MS` | `state.py`'s busy timeout |
| `AI_STORAGE_CRASH_AT=M1..M7` | Fault injection |

### `rr_store` API

```python
SCHEMA = 1; DB_REL = ".ai/local/riskrails.sqlite3"; MODE_REL = ".ai/policies/storage.json"; LOCAL_REL = ".ai/local/storage.json"
MODES = ("files-local", "files-shared-light", "files-shared-full", "db-local", "db-shared")
HOT = ("state", "session", "decision", "handoff")
class StoreError(Exception): code: int
def mode(root) -> dict        # {"mode","explicit","store":"files|db","git":"local|light|full","remote":bool,"project_id","problem"}; never raises
def has_db(root) -> bool      # one stat
def connect(root, role) -> sqlite3.Connection    # role: state | hook-read | hook-write | migrate; DDL only for state/migrate
@contextmanager
def write_txn(con)            # re-entrant; BEGIN IMMEDIATE at depth 0
def hot_get(con, slot) -> bytes | None
def hot_put(con, slot, body, *, task_id=None, step_id=None, open_decisions=0, expect_rev=None) -> int
def hot_del(con, slot) -> None
def consent_append(con, line: bytes) -> int      # synchronous=FULL, hash chain; returns seq
def consent_lines(con, since=0) -> list[bytes]
def journal_append(con, task_id, line: bytes) -> int
def journal_lines(con, task_id) -> list[bytes]
def doc_put(con, task_id, name, body); def doc_get(con, task_id, name) -> bytes | None
def log_put(con, task_id, name, data, truncated); def log_get(con, task_id, name) -> bytes
def gitignore_block(mode) -> list[str]           # pure; shared by storage_cmd and rr_update
def quick_check(con) -> list[str]
```

### SQLite DDL (`PRAGMA user_version=1`)

```sql
CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE hot(slot TEXT PRIMARY KEY CHECK(slot IN ('state','session','decision','handoff')), body BLOB NOT NULL,
  rev INTEGER NOT NULL, task_id TEXT, step_id TEXT, open_decisions INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL);
CREATE TABLE consent(seq INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, type TEXT NOT NULL, line BLOB NOT NULL,
  prev TEXT NOT NULL, sha256 TEXT NOT NULL UNIQUE, origin TEXT NOT NULL DEFAULT 'live');
CREATE TABLE tasks(task_id TEXT PRIMARY KEY, started_at TEXT, closed_at TEXT, result TEXT, archived_state BLOB);
CREATE TABLE journal(task_id TEXT NOT NULL, seq INTEGER NOT NULL, ts TEXT NOT NULL, event TEXT NOT NULL, line BLOB NOT NULL,
  origin TEXT NOT NULL DEFAULT 'live', PRIMARY KEY(task_id, seq));
CREATE TABLE docs(task_id TEXT NOT NULL, name TEXT NOT NULL, body BLOB NOT NULL, sha256 TEXT NOT NULL, updated_at TEXT NOT NULL,
  PRIMARY KEY(task_id, name));
CREATE TABLE logs(task_id TEXT NOT NULL, name TEXT NOT NULL, codec TEXT NOT NULL CHECK(codec IN ('raw','zlib')),
  bytes INTEGER NOT NULL, truncated INTEGER NOT NULL, body BLOB NOT NULL, created_at TEXT NOT NULL, PRIMARY KEY(task_id, name));
CREATE TABLE entries(rid TEXT PRIMARY KEY, key TEXT, seq INTEGER, kind TEXT NOT NULL, ts TEXT NOT NULL, actor TEXT, by TEXT,
  runtime TEXT, status TEXT, superseded INTEGER NOT NULL DEFAULT 0, text TEXT NOT NULL, json TEXT NOT NULL, author TEXT,
  period TEXT, origin TEXT NOT NULL CHECK(origin IN ('local','migrated','remote')), synced_at TEXT);
CREATE TABLE seals(key TEXT PRIMARY KEY, task_id TEXT NOT NULL, inst INTEGER NOT NULL, started_at TEXT, closed_at TEXT,
  result TEXT, mode TEXT, w INTEGER, workflow TEXT, goal TEXT, seal_rid TEXT NOT NULL);
CREATE TABLE entry_files(rid TEXT NOT NULL REFERENCES entries(rid) ON DELETE CASCADE, path TEXT NOT NULL, own INTEGER NOT NULL,
  PRIMARY KEY(rid, path));
CREATE TABLE conflicts(key TEXT, rid_a TEXT, rid_b TEXT, reason TEXT, PRIMARY KEY(key, rid_a, rid_b));
CREATE TABLE redactions(old_rid TEXT PRIMARY KEY, new_rid TEXT NOT NULL, field TEXT NOT NULL, why TEXT NOT NULL,
  by TEXT NOT NULL, at TEXT NOT NULL, synced_at TEXT);
CREATE TABLE outbox(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL CHECK(kind IN ('export','push')), ref TEXT NOT NULL,
  created_at TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, error_class TEXT, UNIQUE(kind, ref));
CREATE TABLE sync_state(project_id TEXT PRIMARY KEY, pulled_serial INTEGER NOT NULL DEFAULT 0, pushed_at TEXT, error_class TEXT);
CREATE TABLE migrations(id INTEGER PRIMARY KEY AUTOINCREMENT, from_mode TEXT NOT NULL, to_mode TEXT NOT NULL, phase TEXT NOT NULL,
  started_at TEXT NOT NULL, finished_at TEXT, backup TEXT);
CREATE TABLE migration_items(migration_id INTEGER NOT NULL, rel TEXT NOT NULL, kind TEXT NOT NULL, sha256 TEXT NOT NULL,
  bytes INTEGER NOT NULL, tracked INTEGER NOT NULL, copied_at TEXT, verified_at TEXT, moved_at TEXT, PRIMARY KEY(migration_id, rel));
-- journal, consent: BEFORE UPDATE -> RAISE(ABORT,'append-only'); BEFORE DELETE unless meta 'maintenance' -> RAISE.
-- entries_fts: memory_store.py's FTS_DDL when fts5_available().
```

### Postgres DDL (created by the first `storage sync`)

```sql
CREATE TABLE IF NOT EXISTS rr_schema(version int PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now());
CREATE TABLE IF NOT EXISTS rr_entries(serial bigserial UNIQUE, project_id uuid NOT NULL, rid text NOT NULL, key text,
  kind text NOT NULL, ts text, author text NOT NULL, clone_id uuid NOT NULL, entry jsonb NOT NULL,
  pushed_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(project_id, rid));
CREATE TABLE IF NOT EXISTS rr_redactions(serial bigserial UNIQUE, project_id uuid, old_rid text, new_rid text NOT NULL,
  field text, why text, by text, at text, PRIMARY KEY(project_id, old_rid));
CREATE TABLE IF NOT EXISTS rr_task_docs(serial bigserial UNIQUE, project_id uuid, task_key text, name text, sha256 text,
  body bytea NOT NULL, clone_id uuid, PRIMARY KEY(project_id, task_key, name, sha256));
CREATE TABLE IF NOT EXISTS rr_journal(serial bigserial UNIQUE, project_id uuid, task_key text, clone_id uuid, seq int,
  line bytea NOT NULL, PRIMARY KEY(project_id, task_key, clone_id, seq));
CREATE TABLE IF NOT EXISTS rr_push_log(batch_id uuid PRIMARY KEY, project_id uuid, clone_id uuid, author text, rows int,
  at timestamptz DEFAULT now());
```

### Who reads each text

| Text | Human | Model | The DSN |
|---|---|---|---|
| Round S and S2 options | the dialog UI | yes | never; the `db-shared` option says "set RISKRAILS_DB_URL or .ai/local/storage.json in your own shell" |
| `storage show` | yes | yes | `remote: configured via env\|file (fingerprint <8 hex>)`; never the host, user or db |
| `STORAGE_REFUSED`, `APPROVAL_REFUSED`, sqlite3 missing | yes | yes | none |
| Sync errors | yes | yes | fixed classes only (`connect`, `auth`, `timeout`, `schema`, `psycopg-missing`) plus the SQLSTATE; never `str(exc)` |
| SessionStart health warning | transcript | injected | none |
| `.ai/local/storage.json` | its owner (0600) | denied by a new path-guard pattern | there |

### Tests and goldens

**Existing tests that move:**

| Test or golden | What changes |
|---|---|
| `tests/test_memory_pre_push.py:615` | The assertion stays; the docstring "the opt-in stays the human's own terminal" becomes false, and a sibling test shows a dialog pick sharing the record |
| `tests/test_setup.py` (`ask` lists, the memory question text, open order) | Storage is added |
| `tests/test_dialog_gate.py`, `tests/test_dialog_consent.py` | The decision order |
| `tests/test_dialog_contract.py` | Storage label parity |
| `tests/test_skills_surface.py` | The SKILL.md phrases |
| `tests/fixtures/state/goldens/help.txt` | The `storage` verbs |
| `tests/test_project_update.py` | New cases; `test_history_covers_every_template` after the template edits |
| `tests/fixtures/update/goldens/{plan,apply}.txt` | Only if the update output changes |
| The partitions and the layout tests | The new modules |
| The guard golden | The files records stay byte-identical; DB records are added |
| `tests/test_ai_path_guard.py` | The DB file, a `storage.json` read, a `sqlite3` CLI write |
| `tests/test_end_to_end.py` | A db-local variant |

**New tests:**

| Test | Covers |
|---|---|
| `test_rr_store.py` | DDL, the append-only triggers, the hash chain, 8 concurrent writers, the re-entrant transaction, no transaction across a subprocess, a `timed` hook read |
| `test_storage_cli.py` | `show`, `set` and `export` |
| `test_storage_migrate.py` | A crash in every phase, two runs, a task in flight, a locked DB, a corrupt DB, tracked files untouched, the never-touch tree hash |
| `test_storage_gitignore.py` | The block, its order against the `--share` lines, `check-ignore` |
| `test_storage_db_mode.py` | R7 and R20 |
| `test_storage_sync.py` | A fake driver: an idempotent re-push, the offline outbox, a tombstone, the DSN absent everywhere |
| `test_storage_sync_pg.py` | A real Postgres; skipped without `RISKRAILS_TEST_PG_URL` |

### Work packages

This is a programme, not one task. The design counts about 69 write primitives in 21 files under `skills/ai-task`, 16 in 5 hook files, and 57 direct `.ai` path joins. ∥ marks packages that are file-disjoint and can run in parallel worktrees under `/Store/claude-agentic-wt`.

| WP | Scope | Behaviour | After |
|---|---|---|---|
| 1 | `rr_store.py` core plus the latency measurement, `tests/test_rr_store.py`, `docs/storage.md` | 0 | — |
| 2 | `rr_state` choke-point refactor, files only, byte-identical (C3); split into 2a hot state and 2b journal, report and logs | 0 | 1 |
| 3 | `storage show/export` (read-only), `storage_cmd.py`, `cli.py`, the help golden | 0 | 2 |
| 4 | The DB backend plus `storage set/migrate` on the terminal route | 1; reversibility raised | 3 |
| 5 | The hooks' DB branch plus the new denies | 1 (2 if the reviewer counts F6) | 4 ∥ 6 |
| 6 | Memory in the DB (`DbHistory`, export, `DbReader`, risks, status) | 0–1 | 4 ∥ 5 |
| 7 | The `.gitignore` block plus `/rr-setup --update` awareness | **2**: `--declare behaviour=2:"update re-applies the storage block"` | 5, 6 |
| 8 | The setup dialog route (Q4) and the policy texts | **2**: `--declare behaviour=2:"the /rr-setup dialog may switch storage, including sharing modes"` | 7 |
| 9 | The Postgres sync (`memory_remote.py`) | 1; domain raised (secrets, network); security review | 8 |
| 10 | Agent and skill texts for DB mode | 0 (1 for `storage doc put`) | 4 ∥ 9 |

Start WP4, WP7, WP8 and WP9 with `start --mode full --by <name>`.

## Policy conformance

| Policy | How the design honours it |
|---|---|
| **C1** production behaviour | Default and existing projects stay byte-identical (R1, R2); migration happens only on command |
| **C2** failing test first | Each WP brings its own tests; WP2 is pinned by the existing goldens before any DB branch exists |
| **C3** no refactor with a feature | WP2, the choke points with files only, is a pure refactor and lands before WP4, the DB branch; `memory enable --share` is left untouched |
| **C4** scope per step | The WPs above name their files; `/rr-plan` gives each one its exact file list |
| **C5** no agent commits or pushes on its own | The migration never runs `git rm`; tracked files are listed for the human. The Postgres push at close is a concern, F9 |
| **C6** weight by effect | WP7 and WP8 are declared behaviour 2, and WP4 and WP9 raise reversibility and domain |
| **`safety.md`**, the record is the human's to switch | It changes under Q4 for storage switches only (F1); `memory` verbs keep their routes |
| **`security.md:23`**, a new dependency is a decision | psycopg is optional, loaded lazily only in `memory_remote.py`; this spec is the decision record (F8) |
| **Hooks stdlib-only (R15, `docs/architecture.md:125-127`)** | `rr_store` is stdlib-only, loaded by path, and imports nothing from riskrails |
| **Hook budgets (`docs/hook-performance.md`)** | DB reads are lazy and read-only, one query per call; new budgets need the human (R9) |
| **CLAUDE.md, template changes** | WP7 and WP8 run `tools/build-template-history.py` |

## Flagged concerns

- **F1 — Q4 = B contradicts today's policy (behaviour 2).**
  - These texts all say the record is shared only from the human's own terminal:
    - `.ai/policies/safety.md:30-35` and its template;
    - `docs/glossary.md`, `docs/local-memory.md` and `docs/architecture.md`;
    - `skills/rr-setup/setup.py:605-612` and `skills/rr-setup/SKILL.md`;
    - `rr_state/memory_cmd.py:121-122`, `labels.py` and `dialog_cmd.py`;
    - the twin rule in `hooks/guard/dialog.py`;
    - the docstring of `tests/test_memory_pre_push.py:615`.
  - WP8 changes them deliberately, under a STRONG review and the gate.
  - "An irreversible deletion keeps the terminal" (`docs/glossary.md`) stays true: the dialog route only moves originals into a backup and never deletes, and only the human deletes backups.
- **F2 — The default's label.** By this spec's own definitions today's default is 1.2-like: knowledge and topic questions are tracked, and the record is local. It is not 1.1. The design keeps the behaviour and shows it as `default`; choosing 1.1 explicitly is what takes topic questions out of git. Decided by Q7 = A: the default stays as it is.
- **F3 — The dialog caps.** Storage needs its own round, and sharing a sub-round, which adds one dialog round trip to setup.
- **F4 — Consent in the DB rather than an append-only file (Q1 = A).**
  - Gained: transactional appends with no torn lines, a hash chain, and triggers.
  - Lost: one corrupt file takes the ledger with it, and a careless `sqlite3` call is a new write path, which gets a deny (behaviour 1).
  - Dropping a trigger is the same as editing the file today, which is inside the threat model (`safety.md`).
- **F5 — Hook latency.** The budget is already at the interpreter floor. `import sqlite3`, connect and select are estimated at 2–6 ms, which is not measured until WP1. If the DB-mode budget rows exceed today's table, they need your approval.
- **F6 — New ways for the guards to fail open in DB modes.**
  - The causes: a Python built without `sqlite3`, a busy DB, or a corrupt DB.
  - The mitigations:
    - `storage set` refuses DB modes unless `import sqlite3` works under `-I -S`;
    - a warning at SessionStart;
    - a 200 ms busy retry.
  - A reviewer may count this fail-open as behaviour 2 for WP5.
- **F7 — Scale.** About 200 write sites make this a programme of 10 WPs, not one task.
- **F8 — psycopg** is an optional dependency, a decision under `security.md:23`.
  - It cannot be reached from the hooks, because they run with `-S`.
  - Codex's default sandbox likely has no network, so under Codex the push waits in the outbox until the human runs `storage sync`.
- **F9 — C5 tension.** The automatic push to Postgres at close sends the record without a pick for each push. The proposal treats picking `db-shared` as standing consent and says so in the option text. Decided by Q8 = A: the push is automatic at close, and the option text says so.
- **F10 — Agent-authored files under `.ai/reports/`** (`review-ledger.md`, from `ai-reviewer`) need `state.py storage doc put|show` and new agent text in DB mode (WP10). Until then, they stay files.
- **F11 — Answering in DB mode.** In DB mode there is no `task.md` file whose `[Answer]:` lines a human can fill. v1 refuses `questions --sync` in DB modes and names `answer` and the dialog (behaviour 1). Supporting `--sync --from <exported file>` would change the approval path (behaviour 2).
- **F12 — Filesystems.** On NFS, SMB or `/mnt/c`, WAL is unsafe, so DB modes are refused there.
- **F13 — One mode per project.** A store per developer is deferred.
- **F14 — Secrets in logs and env.**
  - Logs go to Postgres as excerpts only, because test output can carry secrets.
  - A DSN in an env var is printed by any agent's `env` command, so the recommended setup is the file plus `~/.pgpass`.
- **F15 — Backups are files on disk** (`.ai/local/backup/`), despite "only the database". They are a deliberate safety copy, git-ignored, and `storage show` lists them with their size.

## Open questions

| Question | Owner |
|---|---|
| F5: the DB-mode hook budgets, measured in WP1 | WP1, then the human |
| F11: is `questions --sync --from <export>` wanted later | human, after v1 |
