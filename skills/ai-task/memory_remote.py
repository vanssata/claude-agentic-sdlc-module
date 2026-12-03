"""The Postgres side of db-shared (docs/sdlc/specs/storage-modes.md Design 8, requirements R10, R11, R12).

`state.py storage sync` and the push after `close` run through here, and only here: psycopg is imported by
`load_driver`, inside a function, never when this module loads (R12). The local SQLite file is the working
copy; the remote is an append-only, content-addressed union (`INSERT ... ON CONFLICT DO NOTHING`), and a
redaction is its one mutation.

The DSN is a secret (R11). It lives in a `Config` whose repr hides it, it is passed to the driver and nowhere
else, and every failure leaves this module as a `SyncError` or a `ConfigError`: a fixed class, the SQLSTATE
and no `str(exc)` of the driver, whose text names the host, the user and sometimes the password. Each
`raise` of those is `from None`, so a traceback carries no driver exception either.

This module never imports rr_state. The reader of every text printed here is the human at the terminal, and
the model that ran the command (`storage sync`, `close`).
"""
import importlib
import json
import math
import os
import re
import time
import uuid

import memory_format as mf
import memory_store as ms
import rr_store

ENV_DSN = "RISKRAILS_DB_URL"
ENV_SYNC = "RISKRAILS_DB_SYNC"
DEFAULT_TIMEOUT = 5.0
PULL_BATCH = 2000
CLASSES = ("connect", "auth", "timeout", "schema", "psycopg-missing")
SQLSTATE_RE = re.compile(r"^[0-9A-Z]{5}$")
SCHEMA_VERSION = 1
# What close itself may send and for how long (the rest stays in the outbox for `storage sync`); both can be
# set in .ai/local/storage.json under "sync" (close_max_rows, close_timeout_s).
CLOSE_MAX_ROWS = 2000
CLOSE_SECONDS = 15.0
CHUNK = 200            # rows per executemany, the deadline is checked between chunks
KEEPALIVE_IDLE, KEEPALIVE_INTERVAL, KEEPALIVE_COUNT = 5, 2, 3

# The transaction that wrote a row. A bigserial is given at insert, not at commit, so a pull that walks the serials
# loses a row whose transaction commits after a later serial was seen; a pull walks the transaction ids instead
# and stops below the oldest transaction still running (pg_snapshot_xmin), where every row is committed.
TXID_COLUMN = "txid bigint NOT NULL DEFAULT (pg_current_xact_id()::text::bigint)"
SQL_HAS_TXID = ("SELECT count(*) FROM information_schema.columns"
                " WHERE table_name = 'rr_entries' AND column_name = 'txid' AND table_schema = current_schema()")
SQL_ADD_TXID = "ALTER TABLE rr_entries ADD COLUMN " + TXID_COLUMN
SQL_TXID_INDEX = "CREATE INDEX IF NOT EXISTS rr_entries_txid ON rr_entries(project_id, txid)"

# What storage sync creates on the remote (spec "Postgres DDL").
DDL = (
    "CREATE TABLE IF NOT EXISTS rr_schema(version int PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())",
    "CREATE TABLE IF NOT EXISTS rr_entries(serial bigserial UNIQUE, project_id uuid NOT NULL, rid text NOT NULL,"
    " key text, kind text NOT NULL, ts text, author text NOT NULL, clone_id uuid NOT NULL, entry jsonb NOT NULL,"
    " pushed_at timestamptz NOT NULL DEFAULT now(), " + TXID_COLUMN + ", PRIMARY KEY(project_id, rid))",
    "CREATE TABLE IF NOT EXISTS rr_redactions(serial bigserial UNIQUE, project_id uuid, old_rid text,"
    " new_rid text NOT NULL, field text, why text, by text, at text, PRIMARY KEY(project_id, old_rid))",
    "CREATE TABLE IF NOT EXISTS rr_task_docs(serial bigserial UNIQUE, project_id uuid, task_key text, name text,"
    " sha256 text, body bytea NOT NULL, clone_id uuid, PRIMARY KEY(project_id, task_key, name, sha256))",
    "CREATE TABLE IF NOT EXISTS rr_journal(serial bigserial UNIQUE, project_id uuid, task_key text,"
    " clone_id uuid, seq int, line bytea NOT NULL, PRIMARY KEY(project_id, task_key, clone_id, seq))",
    "CREATE TABLE IF NOT EXISTS rr_push_log(batch_id uuid PRIMARY KEY, project_id uuid, clone_id uuid,"
    " author text, rows int, at timestamptz DEFAULT now())",
    "INSERT INTO rr_schema(version) VALUES (%d) ON CONFLICT DO NOTHING" % SCHEMA_VERSION,
)

SQL_REDACTION = ("INSERT INTO rr_redactions(project_id, old_rid, new_rid, field, why, by, at)"
                 " VALUES (%s::uuid, %s::text, %s::text, %s::text, %s::text, %s::text, %s::text)"
                 " ON CONFLICT DO NOTHING")
SQL_REDACT = "DELETE FROM rr_entries WHERE project_id = %s::uuid AND rid = %s::text"
# A stale clone pushing an entry a redaction has removed must not bring it back.
SQL_ENTRY = ("INSERT INTO rr_entries(project_id, rid, key, kind, ts, author, clone_id, entry)"
             " SELECT %s::uuid, %s::text, %s::text, %s::text, %s::text, %s::text, %s::uuid, %s::jsonb"
             " WHERE NOT EXISTS (SELECT 1 FROM rr_redactions WHERE project_id = %s::uuid AND old_rid = %s::text)"
             " ON CONFLICT DO NOTHING")
SQL_DOC = ("INSERT INTO rr_task_docs(project_id, task_key, name, sha256, body, clone_id)"
           " VALUES (%s::uuid, %s::text, %s::text, %s::text, %s::bytea, %s::uuid) ON CONFLICT DO NOTHING")
SQL_JOURNAL = ("INSERT INTO rr_journal(project_id, task_key, clone_id, seq, line)"
               " VALUES (%s::uuid, %s::text, %s::uuid, %s::int, %s::bytea) ON CONFLICT DO NOTHING")
SQL_LOG = ("INSERT INTO rr_push_log(batch_id, project_id, clone_id, author, rows)"
           " VALUES (%s::uuid, %s::uuid, %s::uuid, %s::text, %s::int)")
SQL_HORIZON = "SELECT pg_snapshot_xmin(pg_current_snapshot())::text::bigint"
SQL_PULL = ("SELECT serial, rid, author, entry, txid FROM rr_entries"
            " WHERE project_id = %s::uuid AND txid >= %s::bigint AND txid < %s::bigint AND clone_id <> %s::uuid"
            " ORDER BY txid, serial LIMIT %s::int")
SQL_PULL_TXID = ("SELECT serial, rid, author, entry, txid FROM rr_entries"
                 " WHERE project_id = %s::uuid AND txid = %s::bigint AND clone_id <> %s::uuid ORDER BY serial")
SQL_PULL_REDACTIONS = ("SELECT old_rid, new_rid, field, why, by, at FROM rr_redactions"
                       " WHERE project_id = %s::uuid ORDER BY serial")


class SyncError(Exception):
    """A remote failure as a fixed class and the SQLSTATE, nothing the driver said."""

    def __init__(self, cls, sqlstate=None):
        text = cls if not sqlstate else "%s (SQLSTATE %s)" % (cls, sqlstate)
        super().__init__(text)
        self.cls = cls
        self.sqlstate = sqlstate


class ConfigError(Exception):
    """A local setup problem, in words that carry no DSN (the message is built here, from fixed text)."""


class Config:
    """The remote's settings. The repr shows neither the DSN nor anything of it."""
    __slots__ = ("dsn", "via", "timeout", "at_close", "close_rows", "close_seconds")

    def __init__(self, dsn, via, timeout, at_close, close_rows=CLOSE_MAX_ROWS, close_seconds=CLOSE_SECONDS):
        self.dsn, self.via, self.timeout, self.at_close = dsn, via, timeout, at_close
        self.close_rows, self.close_seconds = close_rows, close_seconds

    def __repr__(self):
        return "Config(via=%s)" % self.via


def read_config(root):
    """The DSN and the sync settings: RISKRAILS_DB_URL wins over .ai/local/storage.json, which is read only
    at mode 0600 (R11). Raises ConfigError when no DSN is set."""
    dsn, via, timeout, at_close = os.environ.get(ENV_DSN, "").strip(), "env", DEFAULT_TIMEOUT, True
    close_rows, close_seconds = CLOSE_MAX_ROWS, CLOSE_SECONDS
    path = os.path.join(root, rr_store.LOCAL_REL)
    try:
        info = os.stat(path)
    except FileNotFoundError:
        info = None
    except OSError:
        raise ConfigError("%s cannot be read" % rr_store.LOCAL_REL) from None
    if info is not None:
        if info.st_mode & 0o077:
            raise ConfigError("%s is readable by others: chmod 600 it, it holds the remote's URL"
                              % rr_store.LOCAL_REL)
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError, RecursionError) as exc:
            raise ConfigError("%s is unreadable (%s)" % (rr_store.LOCAL_REL, exc.__class__.__name__)) from None
        if isinstance(data, dict):
            url = (data.get("remote") or {}).get("url") if isinstance(data.get("remote"), dict) else None
            if not dsn and isinstance(url, str) and url.strip():
                dsn, via = url.strip(), "file"
            sync = data.get("sync") if isinstance(data.get("sync"), dict) else {}
            if isinstance(sync.get("timeout_s"), (int, float)) and not isinstance(sync["timeout_s"], bool) \
                    and sync["timeout_s"] > 0:
                timeout = float(sync["timeout_s"])
            at_close = sync.get("at_close") is not False
            rows, secs = sync.get("close_max_rows"), sync.get("close_timeout_s")
            if isinstance(rows, int) and not isinstance(rows, bool) and rows > 0:
                close_rows = rows
            if isinstance(secs, (int, float)) and not isinstance(secs, bool) and secs > 0:
                close_seconds = float(secs)
    if not dsn:
        raise ConfigError("no remote is configured: set RISKRAILS_DB_URL in your shell, or remote.url in %s"
                          % rr_store.LOCAL_REL)
    return Config(dsn, via, timeout, at_close, close_rows, close_seconds)


def load_driver():
    """psycopg, imported here and nowhere else (R12). By name, so that tests/test_imports.py's check of the
    plugin's own imports (standard library only) does not read an optional driver as a dependency."""
    try:
        return importlib.import_module("psycopg")
    except ImportError:
        raise SyncError("psycopg-missing") from None


def classify(exc):
    """(class, SQLSTATE or None) of a driver exception, from its attributes, never from text that is shown."""
    state = getattr(exc, "sqlstate", None)
    state = state if isinstance(state, str) and SQLSTATE_RE.match(state) else None
    if state:
        if state.startswith("28"):
            return "auth", state
        if state == "57014":
            return "timeout", state
        if state[:2] in ("42", "3F", "22", "23", "0A", "XX"):
            return "schema", state
        return "connect", state
    if isinstance(exc, TimeoutError) or "timeout" in exc.__class__.__name__.lower():
        return "timeout", None
    # A failed login carries no SQLSTATE when it fails inside libpq. The text is read here, never printed.
    if "authentication" in str(exc).lower():
        return "auth", None
    return "connect", None


def sync_error(exc):
    if isinstance(exc, SyncError):
        return exc
    cls, state = classify(exc)
    return SyncError(cls, state)


def seconds(timeout):
    return max(1, int(math.ceil(timeout)))


class Remote:
    """One connection to the remote, opened on the first use, with the schema ensured once, and closed at the
    end of the block. A failure of the driver surfaces as SyncError."""

    def __init__(self, cfg, timeout, budget=None):
        """budget: seconds the whole use of this connection may take (close), None for no overall limit."""
        self.cfg, self.timeout, self.conn = cfg, timeout, None
        self.deadline = time.monotonic() + budget if budget else None

    def check_deadline(self):
        if self.deadline is not None and time.monotonic() > self.deadline:
            raise SyncError("timeout")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if self.conn is not None:
            try:
                self.conn.close()
            except Exception:  # pylint: disable=broad-exception-caught  # a close after a failure says nothing new
                pass
            self.conn = None
        return False

    def connection(self):
        if self.conn is None:
            driver = load_driver()
            ms_timeout = int(self.timeout * 1000)
            try:
                # keepalives and tcp_user_timeout: a peer that went silent ends the call instead of hanging it
                self.conn = driver.connect(self.cfg.dsn, connect_timeout=seconds(self.timeout),
                                           keepalives=1, keepalives_idle=KEEPALIVE_IDLE,
                                           keepalives_interval=KEEPALIVE_INTERVAL, keepalives_count=KEEPALIVE_COUNT,
                                           tcp_user_timeout=ms_timeout,
                                           options="-c statement_timeout=%d -c lock_timeout=%d"
                                                   % (ms_timeout, ms_timeout))
                with self.conn.cursor() as cur:
                    for stmt in DDL:
                        cur.execute(stmt)
                    cur.execute(SQL_HAS_TXID)
                    if not cur.fetchall()[0][0]:       # a remote made before the column existed
                        cur.execute(SQL_ADD_TXID)
                    cur.execute(SQL_TXID_INDEX)
                self.conn.commit()
                self.check_deadline()
            except Exception as exc:  # pylint: disable=broad-exception-caught
                self.__exit__(None, None, None)
                raise sync_error(exc) from None
        return self.conn

    def run(self, work):
        """work(cursor) in one remote transaction: commit on success, rollback when it raises."""
        conn = self.connection()
        try:
            with conn.cursor() as cur:
                out = work(cur)
            conn.commit()
            return out
        except Exception as exc:  # pylint: disable=broad-exception-caught
            try:
                conn.rollback()
            except Exception:  # pylint: disable=broad-exception-caught
                pass
            raise sync_error(exc) from None


# ---------------------------------------------------------------- the local side
def meta_get(con, key):
    row = con.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None


def meta_put(con, key, value):
    con.execute("INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", (key, value))


def identity(root, con):
    """(project_id, clone_id), both uuids; ConfigError when storage.json carries none (set when the mode turned shared)."""
    ids = []
    for what, value in (("project_id", rr_store.mode(root).get("project_id")), ("clone_id", meta_get(con, "clone_id"))):
        try:
            ids.append(str(uuid.UUID(value)))
        except (ValueError, AttributeError, TypeError):
            raise ConfigError("%s is not a uuid (%s): run 'state.py storage set db-shared' again"
                              % (what, rr_store.MODE_REL if what == "project_id" else "the local database")) from None
    return ids[0], ids[1]


def enqueue_closed(con):
    """A closed task never pushed (closed before the mode turned shared) gets its outbox row."""
    have = {r[0] for r in con.execute("SELECT ref FROM outbox WHERE kind = 'push'")}
    rows = con.execute("SELECT task_id FROM tasks WHERE closed_at IS NOT NULL").fetchall()
    todo = [r[0] for r in rows if r[0] not in have and meta_get(con, "pushed:" + r[0]) is None]
    if todo:
        with rr_store.write_txn(con):
            for task_id in todo:
                rr_store.outbox_add(con, "push", task_id)


def pending(con):
    """{entries, redactions, tasks} not yet on the remote, counted locally; no network."""
    return {"entries": count_of(con, "SELECT COUNT(*) FROM entries WHERE origin != 'remote' AND synced_at IS NULL"),
            "redactions": count_of(con, "SELECT COUNT(*) FROM redactions WHERE synced_at IS NULL"),
            "tasks": count_of(con, "SELECT COUNT(*) FROM outbox WHERE kind = 'push'")}


def count_of(con, sql):
    return con.execute(sql).fetchone()[0]


def pending_total(con):
    return sum(pending(con).values())


def pending_line(count):
    return "storage: sync pending (%d) — 'state.py storage sync' retries" % count


def gather(con):
    """Everything the next push sends, read from the local file; no transaction is held while it is sent."""
    entries = [dict(zip(("rid", "key", "kind", "ts", "author", "json"), r)) for r in con.execute(
        "SELECT rid, key, kind, ts, author, json FROM entries WHERE origin != 'remote' AND synced_at IS NULL"
        " ORDER BY rowid")]
    redactions = [dict(zip(("old_rid", "new_rid", "field", "why", "by", "at"), r)) for r in con.execute(
        "SELECT old_rid, new_rid, field, why, by, at FROM redactions WHERE synced_at IS NULL ORDER BY old_rid")]
    tasks = []
    for oid, task_id in con.execute("SELECT id, ref FROM outbox WHERE kind = 'push' ORDER BY id").fetchall():
        docs = [(name, sha, bytes(body)) for name, sha, body in con.execute(
            "SELECT name, sha256, body FROM docs WHERE task_id = ? AND name = 'task.md'", (task_id,))]
        journal = [(seq, bytes(line)) for seq, line in con.execute(
            "SELECT seq, line FROM journal WHERE task_id = ? ORDER BY seq", (task_id,))]
        tasks.append({"outbox_id": oid, "task_id": task_id, "docs": docs, "journal": journal})
    return {"entries": entries, "redactions": redactions, "tasks": tasks}


def row_count(batch):
    return (len(batch["entries"]) + len(batch["redactions"])
            + sum(len(t["docs"]) + len(t["journal"]) for t in batch["tasks"]))


def many(cur, sql, rows, check):
    """One statement for many rows, CHUNK at a time; check() runs before each chunk and may raise."""
    for i in range(0, len(rows), CHUNK):
        check()
        cur.executemany(sql, rows[i:i + CHUNK])


def send(cur, batch, project, clone, batch_id, author, check=lambda: None):
    """The whole batch in the caller's one remote transaction, then its rr_push_log row. A raise from check()
    (the close budget) rolls the transaction back: nothing is half sent."""
    red = batch["redactions"]
    many(cur, SQL_REDACTION, [(project, r["old_rid"], r["new_rid"], r["field"], r["why"], r["by"], r["at"])
                              for r in red], check)
    many(cur, SQL_REDACT, [(project, r["old_rid"]) for r in red], check)
    many(cur, SQL_ENTRY, [(project, e["rid"], e["key"], e["kind"], e["ts"], e["author"] or author, clone, e["json"],
                           project, e["rid"]) for e in batch["entries"]], check)
    many(cur, SQL_DOC, [(project, t["task_id"], name, sha, body, clone) for t in batch["tasks"]
                        for name, sha, body in t["docs"]], check)
    many(cur, SQL_JOURNAL, [(project, t["task_id"], clone, seq, line) for t in batch["tasks"]
                            for seq, line in t["journal"]], check)
    check()
    cur.execute(SQL_LOG, (batch_id, project, clone, author, row_count(batch)))


def trim(batch, cap):
    """The part of the batch within `cap` rows: redactions first, then entries, then whole tasks (a task whose
    rows do not fit stays in the outbox, as does everything after it). cap None sends everything."""
    if cap is None:
        return batch
    left = cap
    out = {"redactions": batch["redactions"][:left]}
    left -= len(out["redactions"])
    out["entries"] = batch["entries"][:left]
    left -= len(out["entries"])
    out["tasks"] = []
    for t in batch["tasks"]:
        size = len(t["docs"]) + len(t["journal"])
        if size > left:
            break
        out["tasks"].append(t)
        left -= size
    return out


def mark_pushed(con, project, batch, batch_id, rows):
    """After the remote commit: the rows are synced, the outbox rows go, the last batch is remembered."""
    stamp = rr_store.now()
    with rr_store.write_txn(con):
        for e in batch["entries"]:
            con.execute("UPDATE entries SET synced_at = ? WHERE rid = ?", (stamp, e["rid"]))
        for r in batch["redactions"]:
            con.execute("UPDATE redactions SET synced_at = ? WHERE old_rid = ?", (stamp, r["old_rid"]))
        for t in batch["tasks"]:
            con.execute("DELETE FROM outbox WHERE id = ?", (t["outbox_id"],))
            meta_put(con, "pushed:" + t["task_id"], stamp)
        meta_put(con, "push:last", json.dumps({"batch_id": batch_id, "rows": rows, "at": stamp}, sort_keys=True))
        note_state(con, project, pushed_at=stamp, error_class=None)


def note_state(con, project, **fields):
    """Upsert the one sync_state row of this project (the key a pull needs too)."""
    con.execute("INSERT OR IGNORE INTO sync_state(project_id) VALUES (?)", (project,))
    for column, value in fields.items():
        con.execute("UPDATE sync_state SET %s = ? WHERE project_id = ?" % column, (value, project))


def note_failure(con, project, error):
    """A failed attempt keeps its outbox rows and records the class only."""
    cls = error.cls if isinstance(error, SyncError) else None
    with rr_store.write_txn(con):
        con.execute("UPDATE outbox SET attempts = attempts + 1, error_class = ? WHERE kind = 'push'", (cls,))
        note_state(con, project, error_class=cls)


def push(root, con, remote, author=None, max_rows=None):
    """One idempotent push: the unsynced entries, the redactions and the closed tasks' task.md and journal, in
    one remote transaction with a batch_id. Returns {"rows", "tasks", "batch_id"}; with nothing to send it
    opens no connection. The local marks follow the remote commit; a crash between them resends rows the
    remote ignores. max_rows caps what this call sends (close); the rest waits for the next push."""
    project, clone = identity(root, con)
    enqueue_closed(con)
    batch = trim(gather(con), max_rows)
    rows = row_count(batch)
    if not rows and not batch["tasks"]:
        return {"rows": 0, "tasks": 0, "batch_id": None}
    author = author or os.environ.get("USER") or "unknown"
    batch_id = str(uuid.uuid4())
    remote.run(lambda cur: send(cur, batch, project, clone, batch_id, author, remote.check_deadline))
    mark_pushed(con, project, batch, batch_id, rows)
    return {"rows": rows, "tasks": len(batch["tasks"]), "batch_id": batch_id}


def local_entry(con, rid):
    row = con.execute("SELECT json FROM entries WHERE rid = ?", (rid,)).fetchone()
    try:
        entry = json.loads(row[0]) if row else None
    except ValueError:
        return None
    return entry if isinstance(entry, dict) else None


def tombstone_ok(con, old_rid, new_rid, field):
    """Whether a remote tombstone may delete a local entry. Its redaction entry (kind redaction, target old_rid,
    replacement new_rid, the same field) must have arrived, the replacement must be an entry of that key with the
    field "[redacted]", and when the old entry is here, the replacement must be exactly it with that field
    redacted (the rid is the content hash). A row in rr_redactions alone, which anyone holding the DSN can write,
    deletes nothing."""
    if not isinstance(field, str) or not field or field in mf.ENVELOPE:
        return False
    new = local_entry(con, new_rid)
    if new is None or new.get("rid") != new_rid or new.get(field) != "[redacted]":
        return False
    for (raw,) in con.execute("SELECT json FROM entries WHERE kind = 'redaction'").fetchall():
        try:
            note = json.loads(raw)
        except ValueError:
            continue
        if isinstance(note, dict) and note.get("target") == old_rid and note.get("replacement") == new_rid \
                and note.get("field") == field and mf.key_of(note) == mf.key_of(new):
            break
    else:
        return False
    old = local_entry(con, old_rid)
    if old is None:
        return True                      # nothing local to delete
    return mf.key_of(old) == mf.key_of(new) and mf.with_rid(dict(old, **{field: "[redacted]"}))["rid"] == new_rid


def apply_redactions(con, redactions):
    """The tombstones from other clones that check out: the redacted entry goes, the redaction is remembered.
    Returns (applied, rejected)."""
    applied = rejected = 0
    fts = ms.fts_table(con)
    for old_rid, new_rid, field, why, by, at in redactions:
        if con.execute("SELECT 1 FROM redactions WHERE old_rid = ?", (old_rid,)).fetchone():
            continue
        if not tombstone_ok(con, old_rid, new_rid, field):
            rejected += 1
            continue
        if fts:
            con.execute("INSERT INTO entries_fts(entries_fts, rowid, text) SELECT 'delete', rowid, text"
                        " FROM entries WHERE rid = ?", (old_rid,))
        con.execute("DELETE FROM entries WHERE rid = ?", (old_rid,))
        con.execute("INSERT INTO redactions(old_rid, new_rid, field, why, by, at, synced_at) VALUES (?,?,?,?,?,?,?)",
                    (old_rid, new_rid, field or "", why or "", by or "", at or "", rr_store.now()))
        applied += 1
    return applied, rejected


def entry_of(raw):
    """The entry dict of a remote row, or None when it is not a valid entry whose rid is its content hash."""
    try:
        entry = json.loads(raw) if isinstance(raw, (str, bytes)) else raw
    except ValueError:
        return None
    if not isinstance(entry, dict) or mf.validate(entry) or entry.get("rid") != mf.make_rid(entry):
        return None
    return entry


def key_of_rid(con, rid):
    row = con.execute("SELECT key FROM entries WHERE rid = ?", (rid,)).fetchone()
    return row[0] if row else None


def accept(con, rows):
    """([(author, entry)], rejected) of one pulled batch. An entry must be valid with rid = its content hash, and
    its `supersedes` may name only an entry of its own key: another key's entry is never hidden or replaced
    from the remote (a target not seen yet cannot be hidden by it)."""
    found, rejected = [], 0
    for _serial, rid, author, raw, _txid in rows:
        entry = entry_of(raw)
        if entry is None or entry["rid"] != rid:
            rejected += 1
            continue
        if con.execute("SELECT 1 FROM redactions WHERE old_rid = ?", (rid,)).fetchone():
            continue                        # redacted here: a clone that still has it must not bring it back
        found.append((author, entry))
    keys = {e["rid"]: mf.key_of(e) for _, e in found}
    out = []
    for author, entry in found:
        target = entry.get("supersedes")
        if target:
            other = keys.get(target) or key_of_rid(con, target)
            if other is not None and other != mf.key_of(entry):
                rejected += 1
                continue
        out.append((author, entry))
    return out, rejected


def pull(root, con, remote):
    """The other clones' entries, then every tombstone, applied locally in one write transaction that also
    moves the watermark: both land or neither does. Returns counts.

    The watermark is a transaction id, not a serial: a bigserial is given at insert, so a long push's rows carry
    old serials and commit after a later serial was pulled. Only transactions below the oldest one still running
    (pg_snapshot_xmin, read first) are read, in (txid, serial) order, and the mark moves to that horizon, or, in a
    full batch, to the last whole transaction read. A transaction at or above the horizon is read by a later
    pull, once it is finished. Reading a row twice is harmless: the entries are content-addressed."""
    project, clone = identity(root, con)
    done = {"entries": 0, "rejected": 0, "redactions": 0}
    mark = int(meta_get(con, "pulled_txid") or 0)
    horizon = int(remote.run(lambda cur: fetch(cur, SQL_HORIZON, ()))[0][0])
    while mark < horizon:
        rows = remote.run(lambda cur: fetch(cur, SQL_PULL, (project, mark, horizon, clone, PULL_BATCH)))
        upto = horizon
        if len(rows) >= PULL_BATCH:
            last = rows[-1][4]
            if rows[0][4] == last:          # one transaction fills the batch: all of it, or the mark cannot move
                rows = remote.run(lambda cur: fetch(cur, SQL_PULL_TXID, (project, last, clone)))
                upto = last + 1
            else:                           # the last transaction may be cut: it is read again from its start
                rows = [r for r in rows if r[4] < last]
                upto = last
        accepted, rejected = accept(con, rows)
        with rr_store.write_txn(con):
            for author in dict.fromkeys(a for a, _ in accepted):
                done["entries"] += ms.db_append(con, [e for a, e in accepted if a == author], "remote", author)
            stamp = rr_store.now()
            for _, entry in accepted:
                con.execute("UPDATE entries SET synced_at = ? WHERE rid = ?", (stamp, entry["rid"]))
            note_state(con, project)
            meta_put(con, "pulled_txid", str(upto))
            con.execute("UPDATE sync_state SET pulled_serial = MAX(pulled_serial, ?), error_class = NULL"
                        " WHERE project_id = ?", (max([r[0] for r in rows] or [0]), project))
        done["rejected"] += rejected
        mark = upto
    tombstones = remote.run(lambda cur: fetch(cur, SQL_PULL_REDACTIONS, (project,)))
    if tombstones:
        with rr_store.write_txn(con):
            done["redactions"], refused = apply_redactions(con, tombstones)
            done["rejected"] += refused
    return done


def fetch(cur, sql, params):
    cur.execute(sql, params)
    return cur.fetchall()


def status_lines(con):
    """The local facts about the sync, for --status. No network, and nothing of the DSN."""
    count = pending(con)
    lines = ["pending: %d entries, %d redactions, %d tasks" % (count["entries"], count["redactions"], count["tasks"])]
    state = con.execute("SELECT pulled_serial, pushed_at, error_class FROM sync_state LIMIT 1").fetchone()
    lines.append("pulled serial: %d" % (state[0] if state else 0))
    lines.append("last push: %s" % ((state[1] if state and state[1] else None) or "never"))
    try:
        last = json.loads(meta_get(con, "push:last") or "null")
    except ValueError:
        last = None
    if isinstance(last, dict):
        lines.append("last batch: %s (%s rows, %s)" % (str(last.get("batch_id"))[:8], last.get("rows"), last.get("at")))
    else:
        lines.append("last batch: none")
    if state and state[2]:
        lines.append("last error: %s" % state[2])
    return lines


def failure_text(error):
    """The words printed for a failed attempt: the class and the SQLSTATE, fixed text around them."""
    return "storage: sync failed: %s — the records stay pending; 'state.py storage sync' retries" % error


def sync(root, con, cfg, timeout, do_push=True, do_pull=True):
    """Push then pull over one connection; returns the lines to print. Raises SyncError, ConfigError."""
    out = []
    with Remote(cfg, timeout) as remote:
        try:
            if do_push:
                sent = push(root, con, remote)
                out.append("push: %d rows, %d tasks%s" % (sent["rows"], sent["tasks"], " (batch %s)" % sent["batch_id"][:8]
                                                         if sent["batch_id"] else " — nothing to send"))
            if do_pull:
                got = pull(root, con, remote)
                out.append("pull: %d entries, %d tombstones applied, %d rejected"
                           % (got["entries"], got["redactions"], got["rejected"]))
        except SyncError as exc:
            note_failure(con, identity(root, con)[0], exc)
            raise
    return out


def attempt_at_close(root, con):
    """The push after close's local commit: the lines close prints. Any failure is the pending line, never a
    raise and never a different exit code. RISKRAILS_DB_SYNC=0 and sync.at_close=false make no attempt."""
    try:
        count = pending_total(con)
        if not count:
            return []
        if os.environ.get(ENV_SYNC) == "0":
            return [pending_line(count)]
        cfg = read_config(root)
        if not cfg.at_close:
            return [pending_line(count)]
        with Remote(cfg, cfg.timeout, cfg.close_seconds) as remote:
            try:
                sent = push(root, con, remote, max_rows=cfg.close_rows)
            except SyncError as exc:
                note_failure(con, identity(root, con)[0], exc)
                raise
        left = pending_total(con)
        return ["storage: pushed %d rows to the remote" % sent["rows"]] + ([pending_line(left)] if left else [])
    except Exception:  # pylint: disable=broad-exception-caught  # close committed already: it exits 0, what failed is no text
        try:
            return [pending_line(pending_total(con))]
        except Exception:  # pylint: disable=broad-exception-caught
            return ["storage: sync pending — 'state.py storage sync' retries"]
