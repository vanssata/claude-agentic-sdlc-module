"""The storage core of the storage modes (docs/sdlc/specs/storage-modes.md §Interfaces).

Standard library only and no riskrails import: `state.py` imports it, and the hooks, which run
as `python3 -I -S`, load it by path. It knows the five modes, the one SQLite file
`.ai/local/riskrails.sqlite3`, its schema, and the primitives every store user needs: hot slots,
the append-only journal and consent ledger, task documents, logs and the managed .gitignore block.
Nothing here decides a guard question; callers do.

Import cost is a hook budget (docs/storage.md): hashlib and uuid load only on the paths that write,
and write_txn is a class, so a hook that only reads pays for sqlite3 alone.
"""
import json
import os
import time
import zlib

SCHEMA = 1
DB_REL = ".ai/local/riskrails.sqlite3"
MODE_REL = ".ai/policies/storage.json"
LOCAL_REL = ".ai/local/storage.json"
MODES = ("files-local", "files-shared-light", "files-shared-full", "db-local", "db-shared")
HOT = ("state", "session", "decision", "handoff")
DEFAULT = "default"
LOG_RAW_MAX = 1024                        # a log up to this size stays raw; above it, zlib
GENESIS = "0" * 64                        # the `prev` of the first consent line

# store, git class, remote — per mode. The default (no storage.json) is today's behaviour:
# files, knowledge tracked, the record local (spec F2, Q7).
_MODE_TABLE = {
    DEFAULT: ("files", "light", False),
    "files-local": ("files", "local", False),
    "files-shared-light": ("files", "light", False),
    "files-shared-full": ("files", "full", False),
    "db-local": ("db", "local", False),
    "db-shared": ("db", "light", True),
}

# role → (busy timeout ms, read only, may create the schema)
_ROLES = {
    "state": (None, False, True),         # None: AI_STORAGE_BUSY_MS, default 5000
    "migrate": (None, False, True),
    "hook-read": (200, True, False),
    "hook-write": (2000, False, False),
}

DDL = (
    "CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL)",
    "CREATE TABLE hot(slot TEXT PRIMARY KEY CHECK(slot IN ('state','session','decision','handoff')),"
    " body BLOB NOT NULL, rev INTEGER NOT NULL, task_id TEXT, step_id TEXT,"
    " open_decisions INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL)",
    "CREATE TABLE consent(seq INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, type TEXT NOT NULL,"
    " line BLOB NOT NULL, prev TEXT NOT NULL, sha256 TEXT NOT NULL UNIQUE, origin TEXT NOT NULL DEFAULT 'live')",
    "CREATE TABLE tasks(task_id TEXT PRIMARY KEY, started_at TEXT, closed_at TEXT, result TEXT,"
    " archived_state BLOB)",
    "CREATE TABLE journal(task_id TEXT NOT NULL, seq INTEGER NOT NULL, ts TEXT NOT NULL, event TEXT NOT NULL,"
    " line BLOB NOT NULL, origin TEXT NOT NULL DEFAULT 'live', PRIMARY KEY(task_id, seq))",
    "CREATE TABLE docs(task_id TEXT NOT NULL, name TEXT NOT NULL, body BLOB NOT NULL, sha256 TEXT NOT NULL,"
    " updated_at TEXT NOT NULL, PRIMARY KEY(task_id, name))",
    "CREATE TABLE logs(task_id TEXT NOT NULL, name TEXT NOT NULL, codec TEXT NOT NULL"
    " CHECK(codec IN ('raw','zlib')), bytes INTEGER NOT NULL, truncated INTEGER NOT NULL, body BLOB NOT NULL,"
    " created_at TEXT NOT NULL, PRIMARY KEY(task_id, name))",
    "CREATE TABLE entries(rid TEXT PRIMARY KEY, key TEXT, seq INTEGER, kind TEXT NOT NULL, ts TEXT NOT NULL,"
    " actor TEXT, by TEXT, runtime TEXT, status TEXT, superseded INTEGER NOT NULL DEFAULT 0, text TEXT NOT NULL,"
    " json TEXT NOT NULL, author TEXT, period TEXT,"
    " origin TEXT NOT NULL CHECK(origin IN ('local','migrated','remote')), synced_at TEXT)",
    "CREATE TABLE seals(key TEXT PRIMARY KEY, task_id TEXT NOT NULL, inst INTEGER NOT NULL, started_at TEXT,"
    " closed_at TEXT, result TEXT, mode TEXT, w INTEGER, workflow TEXT, goal TEXT, seal_rid TEXT NOT NULL)",
    "CREATE TABLE entry_files(rid TEXT NOT NULL REFERENCES entries(rid) ON DELETE CASCADE, path TEXT NOT NULL,"
    " own INTEGER NOT NULL, PRIMARY KEY(rid, path))",
    "CREATE TABLE conflicts(key TEXT, rid_a TEXT, rid_b TEXT, reason TEXT, PRIMARY KEY(key, rid_a, rid_b))",
    "CREATE TABLE redactions(old_rid TEXT PRIMARY KEY, new_rid TEXT NOT NULL, field TEXT NOT NULL,"
    " why TEXT NOT NULL, by TEXT NOT NULL, at TEXT NOT NULL, synced_at TEXT)",
    "CREATE TABLE outbox(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL"
    " CHECK(kind IN ('export','push')), ref TEXT NOT NULL, created_at TEXT NOT NULL,"
    " attempts INTEGER NOT NULL DEFAULT 0, error_class TEXT, UNIQUE(kind, ref))",
    "CREATE TABLE sync_state(project_id TEXT PRIMARY KEY, pulled_serial INTEGER NOT NULL DEFAULT 0,"
    " pushed_at TEXT, error_class TEXT)",
    "CREATE TABLE migrations(id INTEGER PRIMARY KEY AUTOINCREMENT, from_mode TEXT NOT NULL,"
    " to_mode TEXT NOT NULL, phase TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT, backup TEXT)",
    "CREATE TABLE migration_items(migration_id INTEGER NOT NULL, rel TEXT NOT NULL, kind TEXT NOT NULL,"
    " sha256 TEXT NOT NULL, bytes INTEGER NOT NULL, tracked INTEGER NOT NULL, copied_at TEXT,"
    " verified_at TEXT, moved_at TEXT, PRIMARY KEY(migration_id, rel))",
) + tuple(
    stmt
    for table in ("journal", "consent")
    for stmt in (
        "CREATE TRIGGER %s_no_update BEFORE UPDATE ON %s BEGIN"
        " SELECT RAISE(ABORT, 'append-only'); END" % (table, table),
        "CREATE TRIGGER %s_no_delete BEFORE DELETE ON %s"
        " WHEN NOT EXISTS(SELECT 1 FROM meta WHERE key = 'maintenance') BEGIN"
        " SELECT RAISE(ABORT, 'append-only'); END" % (table, table),
    )
)


class StoreError(Exception):
    """A store problem with the exit code a caller should use: 3 retry (locked, missing), 9 refused."""

    def __init__(self, message, code=3):
        super().__init__(message)
        self.code = code


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def db_path(root):
    return os.path.join(root, DB_REL)


def has_db(root):
    """One stat: the hooks call this before they load anything else of the store."""
    return os.path.isfile(db_path(root))


def mode(root):
    """The project's storage mode, from .ai/policies/storage.json. Never raises: a missing file is the
    default mode, an unreadable or unknown one is the default with `problem` saying why."""
    out = {"mode": DEFAULT, "explicit": False, "project_id": None, "problem": None}
    path = os.path.join(root, MODE_REL)
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        data = None
    except (OSError, ValueError, RecursionError) as exc:
        data = None
        out["problem"] = "%s unreadable: %s" % (MODE_REL, exc.__class__.__name__)
    if isinstance(data, dict):
        if data.get("mode") in MODES:
            pid = data.get("project_id")
            out.update(mode=data["mode"], explicit=True, project_id=pid if isinstance(pid, str) else None)
        else:
            out["problem"] = "%s: unknown mode %r" % (MODE_REL, data.get("mode"))
    elif data is not None:
        out["problem"] = "%s: not an object" % MODE_REL
    store, git, remote = _MODE_TABLE[out["mode"]]
    out.update(store=store, git=git, remote=remote)
    return out


def _busy_ms(role):
    busy = _ROLES[role][0]
    if busy is None:
        try:
            busy = int(os.environ.get("AI_STORAGE_BUSY_MS", "5000"))
        except ValueError:
            busy = 5000
    return busy


_CONNECTION = []                          # the one Connection subclass, built on first connect


def _connection_class(sqlite3):
    if not _CONNECTION:
        class Connection(sqlite3.Connection):
            """A connection that remembers how deep write_txn is nested."""
            depth = 0
        _CONNECTION.append(Connection)
    return _CONNECTION[0]


def _uri(path):
    """A read-only SQLite URI for a path: '%', '?' and '#' are path characters, not URI syntax."""
    return "file:%s?mode=ro" % path.replace("%", "%25").replace("?", "%3f").replace("#", "%23")


def connect(root, role):
    """A connection for one role (state, migrate, hook-read, hook-write), in autocommit mode: writes
    go through write_txn. Only state and migrate create the file and its schema. A hook role on a
    missing or not yet created database raises StoreError(3), on a foreign schema StoreError(9); a
    create refused here removes the file it made, so has_db stays false."""
    import sqlite3  # pylint: disable=import-outside-toplevel
    if role not in _ROLES:
        raise ValueError("unknown role %r" % role)
    _, read_only, creates = _ROLES[role]
    busy = _busy_ms(role)
    path = db_path(root)
    existed = os.path.isfile(path)
    if not creates and not existed:
        raise StoreError("no store database at %s" % DB_REL)
    if creates:
        os.makedirs(os.path.dirname(path), exist_ok=True)
    con = None
    try:
        con = sqlite3.connect(_uri(path) if read_only else path, uri=read_only, timeout=busy / 1000.0,
                              isolation_level=None, factory=_connection_class(sqlite3))
        con.execute("PRAGMA busy_timeout=%d" % busy)
        version = con.execute("PRAGMA user_version").fetchone()[0]
        if read_only:
            con.execute("PRAGMA query_only=1")
        if version == 0 and creates:
            _create(con, sqlite3, busy)
        elif version == 0:
            raise StoreError("the store database at %s is not created yet" % DB_REL)
        elif version != SCHEMA:
            raise StoreError("store schema %d, this plugin reads %d" % (version, SCHEMA), code=9)
        if not read_only:
            con.execute("PRAGMA synchronous=NORMAL")
        if creates:
            con.execute("PRAGMA foreign_keys=ON")
        return con
    except (sqlite3.Error, StoreError) as exc:
        if con is not None:
            con.close()
        if creates and not existed and getattr(exc, "code", 0) == 9:
            _remove_empty(path)           # WAL refused: nobody can have built on this file
        if isinstance(exc, StoreError):
            raise
        raise StoreError("store database: %s" % exc.__class__.__name__) from exc


def _remove_empty(path):
    """Remove a database file this call created and left empty. A file with content may be a racing
    creator's, so it stays."""
    try:
        if os.path.getsize(path) == 0:
            os.remove(path)
    except OSError:
        pass


def _wal(con, sqlite3, busy):
    """Switch to WAL. The switch takes an exclusive lock and does not wait on busy_timeout, so a
    second creator racing the first retries until the busy budget is spent."""
    deadline = time.monotonic() + busy / 1000.0
    while True:
        try:
            return con.execute("PRAGMA journal_mode=WAL").fetchone()[0]
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc) or time.monotonic() >= deadline:
                raise StoreError("store database: locked while it was created") from exc
            time.sleep(0.01)


def _create(con, sqlite3, busy):
    mode_now = _wal(con, sqlite3, busy)
    if str(mode_now).lower() != "wal":
        raise StoreError("WAL is not available on this filesystem (journal_mode=%s)" % mode_now, code=9)
    with write_txn(con):
        if con.execute("PRAGMA user_version").fetchone()[0] != 0:
            return                        # another process created it while we waited
        for stmt in DDL:
            con.execute(stmt)
        import uuid  # pylint: disable=import-outside-toplevel
        con.executemany("INSERT INTO meta(key, value) VALUES (?, ?)",
                        (("clone_id", str(uuid.uuid4())), ("created_at", now())))
        con.execute("PRAGMA user_version=%d" % SCHEMA)


class write_txn:  # pylint: disable=invalid-name  # used as a function: `with write_txn(con):`
    """One write transaction, re-entrant: BEGIN IMMEDIATE at depth 0, COMMIT when the outermost
    block ends, ROLLBACK when it raises. Never hold one across a subprocess."""

    def __init__(self, con):
        self.con = con

    def __enter__(self):
        if self.con.depth == 0:
            self.con.execute("BEGIN IMMEDIATE")
        self.con.depth += 1
        return self.con

    def __exit__(self, exc_type, exc, tb):
        self.con.depth -= 1
        if self.con.depth:
            return False
        if exc_type is None:
            try:
                self.con.execute("COMMIT")
                return False
            except Exception:             # a failed COMMIT (disk full, I/O) must not leave it open
                self._rollback()
                raise
        self._rollback()                  # the block's own exception propagates
        return False

    def _rollback(self):
        try:
            self.con.execute("ROLLBACK")
        except Exception:  # pylint: disable=broad-exception-caught  # never mask the error that got us here
            pass


def _blob(body):
    return body.encode("utf-8") if isinstance(body, str) else bytes(body)


def hot_get(con, slot):
    row = con.execute("SELECT body FROM hot WHERE slot = ?", (slot,)).fetchone()
    return bytes(row[0]) if row else None


def hot_row(con, slot):
    """(body, rev, task_id, step_id, open_decisions) of one slot, or None: the hooks' one query."""
    row = con.execute("SELECT body, rev, task_id, step_id, open_decisions FROM hot WHERE slot = ?",
                      (slot,)).fetchone()
    return (bytes(row[0]),) + tuple(row[1:]) if row else None


def hot_put(con, slot, body, *, task_id=None, step_id=None, open_decisions=0, expect_rev=None):
    """Store one slot; returns its new rev. expect_rev (0 for a slot that must not exist yet) makes
    the write conditional: another writer in between raises StoreError(code 3)."""
    if slot not in HOT:
        raise ValueError("unknown hot slot %r" % slot)
    with write_txn(con):
        row = con.execute("SELECT rev FROM hot WHERE slot = ?", (slot,)).fetchone()
        rev = row[0] if row else 0
        if expect_rev is not None and rev != expect_rev:
            raise StoreError("hot slot %s changed (rev %d, expected %d)" % (slot, rev, expect_rev))
        con.execute("INSERT OR REPLACE INTO hot(slot, body, rev, task_id, step_id, open_decisions, updated_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (slot, _blob(body), rev + 1, task_id, step_id, int(open_decisions), now()))
    return rev + 1


def hot_del(con, slot):
    with write_txn(con):
        con.execute("DELETE FROM hot WHERE slot = ?", (slot,))


def _line_field(line, key, default):
    try:
        value = json.loads(line).get(key)
    except (ValueError, AttributeError):
        return default
    return value if isinstance(value, str) and value else default


def _sha256(data):
    import hashlib  # pylint: disable=import-outside-toplevel
    return hashlib.sha256(data).hexdigest()


def _chain(prev, line):
    return _sha256(prev.encode("ascii") + line)


def consent_append(con, line, origin="live"):
    """Append one consent line, hash-chained to the one before; returns its seq. Written with
    synchronous=FULL when it is its own transaction."""
    line = _blob(line)
    full = con.depth == 0
    if full:
        con.execute("PRAGMA synchronous=FULL")
    try:
        with write_txn(con):
            row = con.execute("SELECT sha256 FROM consent ORDER BY seq DESC LIMIT 1").fetchone()
            prev = row[0] if row else GENESIS
            cur = con.execute("INSERT INTO consent(at, type, line, prev, sha256, origin) VALUES (?, ?, ?, ?, ?, ?)",
                              (now(), _line_field(line, "type", "line"), line, prev, _chain(prev, line), origin))
            seq = cur.lastrowid
    finally:
        if full:
            con.execute("PRAGMA synchronous=NORMAL")
    return seq


def consent_lines(con, since=0):
    return [bytes(r[0]) for r in con.execute("SELECT line FROM consent WHERE seq > ? ORDER BY seq", (since,))]


def consent_verify(con):
    """The seqs whose chain link does not hold: [] for an intact ledger."""
    bad, prev = [], GENESIS
    for seq, line, row_prev, sha in con.execute("SELECT seq, line, prev, sha256 FROM consent ORDER BY seq"):
        if row_prev != prev or sha != _chain(prev, bytes(line)):
            bad.append(seq)
        prev = sha
    return bad


def journal_append(con, task_id, line):
    """Append one journal line of a task; returns its seq (1, 2, … per task)."""
    line = _blob(line)
    with write_txn(con):
        seq = con.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM journal WHERE task_id = ?", (task_id,)).fetchone()[0]
        con.execute("INSERT INTO journal(task_id, seq, ts, event, line) VALUES (?, ?, ?, ?, ?)",
                    (task_id, seq, _line_field(line, "ts", now()), _line_field(line, "event", "line"), line))
    return seq


def journal_lines(con, task_id):
    return [bytes(r[0]) for r in con.execute("SELECT line FROM journal WHERE task_id = ? ORDER BY seq", (task_id,))]


def doc_put(con, task_id, name, body):
    body = _blob(body)
    with write_txn(con):
        con.execute("INSERT OR REPLACE INTO docs(task_id, name, body, sha256, updated_at) VALUES (?, ?, ?, ?, ?)",
                    (task_id, name, body, _sha256(body), now()))


def doc_get(con, task_id, name):
    row = con.execute("SELECT body FROM docs WHERE task_id = ? AND name = ?", (task_id, name)).fetchone()
    return bytes(row[0]) if row else None


def log_put(con, task_id, name, data, truncated=False):
    data = _blob(data)
    codec, body = ("zlib", zlib.compress(data, 6)) if len(data) > LOG_RAW_MAX else ("raw", data)
    with write_txn(con):
        con.execute("INSERT OR REPLACE INTO logs(task_id, name, codec, bytes, truncated, body, created_at)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)", (task_id, name, codec, len(data), int(truncated), body, now()))


def log_get(con, task_id, name):
    row = con.execute("SELECT codec, body FROM logs WHERE task_id = ? AND name = ?", (task_id, name)).fetchone()
    if row is None:
        return None
    return zlib.decompress(bytes(row[1])) if row[0] == "zlib" else bytes(row[1])


BLOCK_START = "# riskrails storage %s (managed: 'state.py storage set' rewrites this block)"
BLOCK_END = "# end riskrails storage"
_BLOCK_LINES = {
    "files-local": ("docs/sdlc/intent/*.questions.md", ".ai/state/logs/"),
    "db-local": ("docs/sdlc/intent/*.questions.md", ".ai/state/logs/"),
    "files-shared-light": (".ai/state/logs/",),
    "db-shared": (".ai/state/logs/",),
    "files-shared-full": (".ai/state/logs/", "!.ai/memory/", "!.ai/reports/"),
}


def gitignore_block(mode_name):
    """The managed .gitignore block of an explicit mode, first and last line included; [] for the
    default mode, which keeps today's snippet and writes no block."""
    if mode_name == DEFAULT:
        return []
    if mode_name not in MODES:
        raise ValueError("unknown mode %r" % mode_name)
    return [BLOCK_START % mode_name] + list(_BLOCK_LINES[mode_name]) + [BLOCK_END]


def quick_check(con):
    """[] when PRAGMA quick_check passes, else its messages."""
    rows = [r[0] for r in con.execute("PRAGMA quick_check")]
    return [] if rows == ["ok"] else rows
