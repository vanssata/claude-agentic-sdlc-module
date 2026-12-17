# Storage modes

Where a project's riskrails record lives, and what of it git sees. The full design is in
`docs/sdlc/specs/storage-modes.md`; the work is planned in `docs/sdlc/plans/storage-modes.md`.
This page describes the modes as built in 4.5.0.

## Status

| Part | State |
|---|---|
| `skills/ai-task/rr_store.py`, the storage core (WP1) | built; released in 4.5.0 |
| `state.py storage show\|export\|set\|migrate\|sync\|doc`, the DB backend, the hooks, memory, the `.gitignore` block, `/rr-setup` rounds S and S2, Postgres sync (WP2–WP10) | built; released in 4.5.0 |

A project with no `.ai/policies/storage.json` runs the default mode, which behaves as before 4.5.0
(byte for byte as in 4.4.0).

## The modes

| Mode | Store | What git sees |
|---|---|---|
| *default* (no `.ai/policies/storage.json`) | files | knowledge and topic questions; the record is local (today's behaviour) |
| `files-local` | files | knowledge; no runtime record, no topic questions |
| `files-shared-light` | files | knowledge and topic questions |
| `files-shared-full` | files | knowledge and the record (`.ai/reports/`, `.ai/memory/`) |
| `db-local` | `.ai/local/riskrails.sqlite3` | knowledge; no runtime record, no topic questions |
| `db-shared` | the same file, pushed to a shared PostgreSQL | knowledge and topic questions |

Knowledge means `.ai/policies/`, `.ai/rules/`, `.ai/project/` and `docs/sdlc/`, including the
constitution, specs, plans and intent. Hot state is never tracked in any mode: the current task,
the session, decisions, the consent ledger and the handoff.

## `rr_store`

`rr_store` uses only the standard library and imports nothing from riskrails. `state.py` imports it
directly; the hooks, which run as `python3 -I -S`, load it by path.

- **`mode(root)`** reads `.ai/policies/storage.json`. It never raises: a missing file is the
  default mode, and an unreadable file or an unknown mode is also the default, with `problem`
  saying why.
- **`connect(root, role)`** takes one of four roles:

  | Role | Busy timeout | Access | Creates the file and schema |
  |---|---|---|---|
  | `state`, `migrate` | `AI_STORAGE_BUSY_MS`, default 5000 ms | read-write | yes |
  | `hook-read` | 200 ms | read-only (`mode=ro`, `query_only`) | no |
  | `hook-write` | 2000 ms | read-write | no |

  A hook role on a missing database raises `StoreError` with code 3. A schema other than
  `SCHEMA` raises code 9.
- **The files are private to the owner.** A `.ai/local/` that `rr_store` creates is `0700`, the
  database and its `-wal`/`-shm` files are `0600` (the database holds the session prompt and the
  handoff); an existing `.ai/local/` keeps its mode.
- **The file runs in WAL mode**, so readers never block the writer. `synchronous` is `NORMAL`,
  except `FULL` for a consent append. Where WAL cannot be switched on, creating the file is
  refused with code 9.
- **Writes go through `write_txn`.** It is re-entrant: `BEGIN IMMEDIATE` at the outermost level,
  then one `COMMIT`, or a `ROLLBACK` when the block raises. Never hold one across a subprocess.
- **Hot slots** are `state`, `session`, `decision` and `handoff`. Each stores the file's bytes,
  plus the columns a hook needs: `step_id` and `open_decisions`. `hot_row` is the hooks' single
  query. `expect_rev` makes a write conditional.
- **The journal and the consent ledger are append-only.** Triggers refuse `UPDATE` and `DELETE`;
  a `DELETE` is allowed only while `meta` holds a `maintenance` row, which `migrate` sets.
  - Consent lines are hash-chained: `sha256 = H(prev || line)`.
  - `consent_verify` returns the sequence numbers whose link does not hold.
- **Documents and logs** are stored as bytes. A log over 1 KB is zlib-compressed.
- **`gitignore_block(mode)`** returns the managed block for an explicit mode, and `[]` for the
  default.

### Known limits (review of WP1)

- **Never nest `consent_append` in a larger `write_txn`.** On its own it commits with
  `synchronous=FULL`. Nested, the outer commit runs with `NORMAL`, and the consent line is not
  fsynced.
- **`hot_del` restarts a slot's `rev` at 1.** A writer holding `expect_rev` from before the delete
  can match the slot that replaced it. Callers that delete a slot must not reuse an `expect_rev`
  read before the delete.
- **The consent chain covers `prev` and `line` only.** `at`, `type` and `origin` are columns derived
  from the line, outside the hash. Dropping the newest rows leaves the chain intact, because
  there is no head anchor. Both need file access and a dropped trigger, which is inside the
  threat model (`.ai/policies/safety.md`).
- **An inner block that raises, if the outer block catches it, still lets the outer block commit**
  what it wrote before. The primitives write once, after their checks, so they never leave half a
  row.
- **A Python without `sqlite3`** raises `ImportError` from `connect`, not `StoreError`. `storage
  set` checks `python3 -I -S -c "import sqlite3"` before it allows a DB mode (WP4).
- **A database file that exists but was never created** (`user_version` 0) is "not yet" for the
  hook roles: code 3, never the schema refusal. Where WAL is refused, the empty file the attempt
  made is removed, so `has_db` stays false.

## Hook-read cost (WP1 measurement, spec F5)

A hook in a DB mode stats `.ai/local/riskrails.sqlite3`. Only when the file exists does it load
`rr_store` by path, open a `hook-read` connection and run one `hot_row` query. Measured on
2026-12-02 (Python 3.14.4, Linux, local disk), as the median of 80 runs of `python3 -I -S -c …`:

| Run | Median |
|---|---|
| Interpreter loading what a hook already loads (`json`, `os`, `time`, `importlib.util`) | 13.9–14.6 ms |
| The same, plus loading `rr_store` and one hot-slot read | 15.4–17.6 ms |
| **Added per hook call in DB mode** | **1.5–3 ms** |
| `connect` + `hot_row` + `close`, inside one process | 0.16–0.19 ms |

The first cut cost 11.5 ms: it imported `hashlib`, `uuid` and `contextlib` at the top. They now
load only on write paths, and `write_txn` is a class. A hook that only reads pays for `sqlite3`
alone. Files modes pay one extra failed `stat`.

`tests/test_rr_store.py` `TestTimed` pins the added cost below 8 ms × `AI_TIMED_FACTOR`, and
the in-process read below 2 ms. The DB-mode budget rows for `docs/hook-performance.md` are fixed
when the hooks are wired (WP5); per the spec they need the human's acceptance if they exceed
today's table.
