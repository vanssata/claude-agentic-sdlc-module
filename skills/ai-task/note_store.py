#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
note_store, the notes database and its plain-text copies (docs/sdlc/specs/agent-notes.md, R2, R4, R6,
R7, R12-R16, R20). Every function takes `home`, the directory that holds `.ai/` (note_home.locate finds
it) and who may call what is the caller's decision. Under `<home>/.ai/local/`:

    notes.sqlite3          the notes, every revision, the rules, the erased names (mode 0600)
    notes/<name>.md        one readable copy per note, the latest revision (note_text.render)
    notes/session.json     what `rebuild` needs (grows with every retraction and erased name)
    notes/hook.json        what the session hook reads: the live count and the rules (bounded)
    notes/edited/          copies somebody edited by hand, moved aside, never deleted
    notes/.lock            the write lock

A write takes the lock, runs one transaction, commits, then makes the copies and session.json match
the database while still holding the lock; so after a crash the next write repairs them.

NoteStoreError.code: 1 invalid, not found or refused; 3 busy, changed since it was read, or
unreadable; 9 newer schema, or the rule cap is full.
AI_NOTES_CRASH_AT=<point> ends the process at once (exit 86) at: put:before-commit, put:after-commit,
copies:moved, copies:written, rebuild:built, rebuild:old-moved, rebuild:journal-moved,
rebuild:installed, erase:committed, erase:vacuumed, erase:copy-removed, erase:files-removed.
"""
import contextlib
import hashlib
import json
import os
import random
import re
import sqlite3
import stat
import sys
import tempfile
import time

import memory_io
import note_text

try:
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None

SCHEMA = 1
LOCK_SECONDS = 5
BUSY_MS = 5000
RULES_MAX = 1400
ACTORS = ("agent", "human", "import")
LOCAL = os.path.join(".ai", "local")
OLD = re.compile(r"notes\.sqlite3\.old-(\d+)(-journal)?")

DDL = (
    """CREATE TABLE notes (
  name TEXT PRIMARY KEY COLLATE NOCASE,
  head_seq INTEGER NOT NULL,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  retracted_at TEXT, retracted_why TEXT)""",
    """CREATE TABLE revs (
  name TEXT NOT NULL COLLATE NOCASE REFERENCES notes(name) ON DELETE CASCADE,
  seq INTEGER NOT NULL CHECK (seq > 0),
  rev TEXT NOT NULL,
  type TEXT NOT NULL CHECK (type IN ('user','feedback','project','reference')),
  description TEXT NOT NULL, body TEXT NOT NULL,
  files TEXT NOT NULL DEFAULT '[]',
  extra TEXT NOT NULL DEFAULT '{}',
  at TEXT NOT NULL,
  actor TEXT NOT NULL CHECK (actor IN ('agent','human','import')),
  runtime TEXT, session TEXT, task TEXT,
  source TEXT, source_sha256 TEXT,
  PRIMARY KEY (name, seq))""",
    """CREATE TABLE rules (
  name TEXT PRIMARY KEY COLLATE NOCASE REFERENCES notes(name),
  text TEXT NOT NULL, sha TEXT NOT NULL,
  log_id INTEGER NOT NULL REFERENCES rule_log(id))""",
    """CREATE TABLE rule_log (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, sha TEXT NOT NULL,
  action TEXT NOT NULL CHECK (action IN ('bind','unbind','restored')),
  at TEXT NOT NULL, via TEXT NOT NULL CHECK (via IN ('terminal','dialog')),
  human TEXT, decision TEXT, pick TEXT, session TEXT, checkout TEXT)""",
    "CREATE TABLE gone (name_sha TEXT PRIMARY KEY, at TEXT NOT NULL)",
)
HEAD = ("SELECT n.name, r.type, r.description, r.body, r.files, r.extra, r.rev, r.seq, n.created_at,"
        " n.updated_at, n.retracted_at, n.retracted_why FROM notes n"
        " JOIN revs r ON r.name = n.name AND r.seq = n.head_seq")


class NoteStoreError(Exception):
    """What failed and the way out; `code` is the exit code a caller should use."""

    def __init__(self, message, code=1):
        super().__init__(message)
        self.code = code


def _crash(point):
    if os.environ.get("AI_NOTES_CRASH_AT") == point:
        sys.stdout.flush()
        sys.stderr.flush()
        os._exit(86)  # pylint: disable=protected-access  # a crash, not an exit


# ------------------------------------------------------------------ paths and small helpers
def _local(home):
    return os.path.join(home, LOCAL)


def _db(home):
    return os.path.join(home, LOCAL, "notes.sqlite3")


def _notes(home):
    return os.path.join(home, LOCAL, "notes")


def _hash(name):
    return _sha(name.lower())


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _load(text, name):
    """The note in a copy's text; `name` when the text has none."""
    got = note_text.parse(text)
    return note_text.make(**{**got, "name": got["name"] or name})


def _note(row):
    return {"name": row[0], "type": row[1], "description": row[2], "body": row[3],
            "files": json.loads(row[4]), "extra": json.loads(row[5])}


def _rule_line(text, name):
    return "- %s [%s]\n" % (text, name)


def _copy_names(home):
    """The *.md files in notes/, sorted."""
    folder = _notes(home)
    try:
        names = os.listdir(folder)
    except (FileNotFoundError, NotADirectoryError):
        return []
    return sorted(n for n in names if n.endswith(".md") and os.path.isfile(os.path.join(folder, n)))


def _refuse(message, code=1):
    return NoteStoreError(message, code)


def _unreadable(exc, home):
    """The code 3 error for an OS or SQLite failure."""
    if isinstance(exc, OSError):
        where = exc.filename or _local(home)
        return NoteStoreError("cannot use %s (%s); check that it exists and that you may write there"
                              % (where, exc.strerror or exc.__class__.__name__), 3)
    text = str(exc)
    path = _db(home)
    if "locked" in text or "busy" in text:
        return NoteStoreError("the notes database %s is locked by another process; try again in a moment"
                              % path, 3)
    if "malformed" in text or "not a database" in text or "no such table" in text:
        return NoteStoreError("the notes database %s is damaged (%s); run `state.py note rebuild` in a "
                              "terminal, it restores the notes from the copies" % (path, text), 3)
    return NoteStoreError("the notes database %s cannot be used (%s); check the path and its "
                          "permissions" % (path, text), 3)


@contextlib.contextmanager
def _guarded(home):
    try:
        yield
    except (OSError, sqlite3.Error) as exc:
        raise _unreadable(exc, home) from exc


@contextlib.contextmanager
def _locked(home):
    folder = _notes(home)
    os.makedirs(_local(home), mode=0o700, exist_ok=True)
    os.makedirs(folder, mode=0o700, exist_ok=True)
    fd = os.open(os.path.join(folder, ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        deadline = time.monotonic() + LOCK_SECONDS
        while fcntl is not None:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise NoteStoreError("another process is writing notes (lock %s/.lock); try again in "
                                         "a moment" % folder, 3) from None
                time.sleep(random.uniform(0.005, 0.03))
        yield
    finally:
        os.close(fd)


def _connect(path):
    quoted = path.replace("%", "%25").replace("?", "%3f").replace("#", "%23")
    return sqlite3.connect("file:%s?mode=rw" % quoted, uri=True, timeout=BUSY_MS / 1000.0,
                           isolation_level=None)


def _pragmas(con):
    con.execute("PRAGMA busy_timeout=%d" % BUSY_MS)
    con.execute("PRAGMA journal_mode=DELETE")
    con.execute("PRAGMA synchronous=FULL")
    con.execute("PRAGMA secure_delete=ON")
    con.execute("PRAGMA foreign_keys=ON")


@contextlib.contextmanager
def _txn(con, schema=False):
    con.execute("BEGIN IMMEDIATE")
    try:
        if schema:
            for stmt in DDL:
                con.execute(stmt)
            con.execute("PRAGMA user_version=%d" % SCHEMA)
        yield
        con.execute("COMMIT")
    except BaseException:
        with contextlib.suppress(sqlite3.Error):
            con.execute("ROLLBACK")
        raise


# ------------------------------------------------------------------ session.json
def _rules(con):
    return [{"name": n, "text": t, "sha": s} for n, t, s in con.execute(
        "SELECT name, text, sha FROM rules ORDER BY name COLLATE NOCASE")]


def _session_bytes(con):
    retractions = [{"name": n, "at": a, "why": w} for n, a, w in con.execute(
        "SELECT name, retracted_at, retracted_why FROM notes WHERE retracted_at IS NOT NULL"
        " ORDER BY name COLLATE NOCASE")]
    gone = [h for (h,) in con.execute("SELECT name_sha FROM gone ORDER BY name_sha")]
    return _hook_bytes(con, retractions=retractions, gone=gone)


def _hook_bytes(con, **more):
    """What the session hook reads: the live count and the rules only, so it stays small however many
    notes are retracted or erased (session.json adds those as `more`, and the hook refuses a large file)."""
    live = con.execute("SELECT count(*) FROM notes WHERE retracted_at IS NULL").fetchone()[0]
    data = {"version": 1, "live": live, "rules": _rules(con), **more}
    return (json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode("utf-8")


def _write_if_different(path, want):
    try:
        with open(path, "rb") as fh:
            if fh.read() == want:
                return
    except FileNotFoundError:
        pass
    memory_io.atomic_write(path, want)


def _write_session(home, con):
    _write_if_different(os.path.join(_notes(home), "session.json"), _session_bytes(con))
    _write_if_different(os.path.join(_notes(home), "hook.json"), _hook_bytes(con))


def _read_session(home):
    """session.json as a dict; ValueError when it is not what _session_bytes writes."""
    with open(os.path.join(_notes(home), "session.json"), encoding="utf-8") as fh:
        data = json.load(fh)
    text = lambda row, keys: all(isinstance(row.get(k), str) for k in keys)  # noqa: E731
    ok = (isinstance(data, dict) and isinstance(data.get("live"), int)
          and all(isinstance(data.get(k), list) for k in ("rules", "retractions", "gone"))
          and all(isinstance(r, dict) and text(r, ("name", "text", "sha")) for r in data["rules"])
          and all(isinstance(r, dict) and text(r, ("name", "at", "why")) for r in data["retractions"])
          and all(isinstance(h, str) for h in data["gone"]))
    if not ok:
        raise ValueError("session.json does not have the expected shape")
    return data


def _session_has_content(home):
    try:
        data = _read_session(home)
    except FileNotFoundError:
        return False
    except (OSError, ValueError):
        return True
    return bool(data["live"] or data["rules"] or data["retractions"] or data["gone"])


# ------------------------------------------------------------------ copies
def _is_older(con, name, raw):
    """Does this file parse to an earlier stored revision of the note?"""
    try:
        note = _load(raw.decode("utf-8"), name)
    except (UnicodeDecodeError, note_text.NoteError, TypeError):
        return False
    return con.execute("SELECT 1 FROM revs r JOIN notes n ON n.name = r.name WHERE r.name = ? AND"
                       " r.rev = ? AND r.seq < n.head_seq", (name, note_text.rev_of(note))).fetchone() is not None


def _plan(home, con):
    """What the copies need, without touching them: tmp files, strays to move, copies to write
    ((file, text, 'missing'|'older'|'other')) and names whose erase is unfinished."""
    folder = _notes(home)
    gone = {h for (h,) in con.execute("SELECT name_sha FROM gone")}
    wanted = {}
    for row in con.execute(HEAD):
        wanted[row[0] + ".md"] = _note(row)
    plan = {"tmp": [], "move": [], "write": [], "pending": []}
    try:
        present = sorted(os.listdir(folder))
    except (FileNotFoundError, NotADirectoryError):
        present = []
    for fname in present:
        if not os.path.isfile(os.path.join(folder, fname)):
            continue
        if fname.startswith(".tmp-"):
            plan["tmp"].append(fname)
        elif fname.endswith(".md") and fname not in wanted:
            plan["pending" if _hash(fname[:-3]) in gone else "move"].append(fname)
    for fname, note in wanted.items():
        text = note_text.render(note)
        try:
            with open(os.path.join(folder, fname), "rb") as fh:
                raw = fh.read()
        except FileNotFoundError:
            plan["write"].append((fname, text, "missing"))
            continue
        if raw != text.encode("utf-8"):
            plan["write"].append((fname, text, "older" if _is_older(con, note["name"], raw) else "other"))
    return plan


def _aside(home, fname):
    """Move a copy to notes/edited/<name>~<n>.md; the path relative to home."""
    edited = os.path.join(_notes(home), "edited")
    os.makedirs(edited, exist_ok=True)
    stem = fname[:-3]
    n = 1
    while os.path.exists(os.path.join(edited, "%s~%d.md" % (stem, n))):
        n += 1
    target = os.path.join(edited, "%s~%d.md" % (stem, n))
    os.replace(os.path.join(_notes(home), fname), target)
    return os.path.relpath(target, home)


def _refresh(home, con):
    """Make the copies and session.json match the database; names what it moved and what is unfinished."""
    plan = _plan(home, con)
    folder = _notes(home)
    for fname in plan["tmp"]:
        with contextlib.suppress(FileNotFoundError):
            os.remove(os.path.join(folder, fname))
    moved = []
    for fname in plan["move"]:
        moved.append(_aside(home, fname))
        _crash("copies:moved")
    for fname, text, kind in plan["write"]:
        if kind == "other":
            moved.append(_aside(home, fname))
            _crash("copies:moved")
        memory_io.atomic_write(os.path.join(folder, fname), text)
    _crash("copies:written")
    _write_session(home, con)
    return {"moved": moved, "unfinished_erase": [f[:-3] for f in plan["pending"]]}


# ------------------------------------------------------------------ opening the database
def _absent(home, why):
    """The database holds nothing: 'empty' (writes stop) when copies or session.json say it should,
    else 'new' (the first write creates it)."""
    if _copy_names(home) or _session_has_content(home):
        return "empty", None, why
    return "new", None, why


def _truncated(path):
    """True when the file is shorter than its own header says."""
    with open(path, "rb") as fh:
        head = fh.read(100)
    if len(head) < 100 or head[:16] != b"SQLite format 3\x00":
        return False
    size = int.from_bytes(head[28:32], "big")
    page = int.from_bytes(head[16:18], "big")
    page = 65536 if page == 1 else page
    return bool(size) and os.path.getsize(path) < size * page


def _probe(home):
    """(state, con, why). State: ok (con open), new, empty (no notes where there should be some),
    damaged, newer."""
    path = _db(home)
    if not os.path.exists(path):
        if os.path.exists(path + "-journal"):
            return "damaged", None, "a journal is left and the database file is missing"
        return _absent(home, "the database file %s is missing" % path)
    con = None
    try:
        con = _connect(path)
        con.execute("BEGIN")
        version = con.execute("PRAGMA user_version").fetchone()[0]
        if version != SCHEMA:
            con.close()
            if version == 0:
                return _absent(home, "the database file %s has no schema" % path)
            return "newer", None, "schema %d, this plugin reads %d" % (version, SCHEMA)
        count = con.execute("SELECT count(*) FROM notes").fetchone()[0]
        gone = {h for (h,) in con.execute("SELECT name_sha FROM gone")}
        if _truncated(path):
            raise sqlite3.DatabaseError("database disk image is malformed (file shorter than its header)")
        con.execute("COMMIT")
    except sqlite3.Error as exc:
        if con is not None:
            con.close()
        text = str(exc)
        if "malformed" in text or "not a database" in text or "no such table" in text:
            return "damaged", None, "the database file %s is damaged: %s" % (path, text)
        raise
    if count == 0 and any(_hash(f[:-3]) not in gone for f in _copy_names(home)):
        con.close()
        return "empty", None, "the database holds no notes but copies exist"
    return "ok", con, ""


def _rebuild_hint(home, why):
    return ("the notes database cannot be trusted (%s) while copies or session.json exist in %s, so "
            "writes are stopped; run `state.py note rebuild` in a terminal, it restores the notes from "
            "the copies" % (why, _notes(home)))


@contextlib.contextmanager
def _read(home):
    """(con, warning): con None when the copies serve (warning says why) or nothing exists yet."""
    with _guarded(home):
        state, con, why = _probe(home)
        try:
            if state == "newer":
                raise _refuse("the notes database %s has %s; update the plugin" % (_db(home), why), 9)
            if con is not None:
                con.execute("PRAGMA query_only=1")
                con.execute("BEGIN")
            yield con, (_rebuild_hint(home, why) if state in ("empty", "damaged") else None)
        finally:
            if con is not None:
                con.close()


def _ensure_ignored(home):
    for probe in (".ai/local/notes.sqlite3", ".ai/local/notes/x.md"):
        try:
            code = memory_io.git(home, "check-ignore", "-q", "--no-index", "--", probe)[0]
        except OSError:
            return                                   # no git: nothing to protect from
        if code == 1:
            raise _refuse(".ai/local/ is not ignored by git, so notes could be committed; add `.ai/local/` "
                          "to .gitignore or .git/info/exclude, then write again")
        if code != 0:
            return                                   # not a git repository


@contextlib.contextmanager
def _write(home, name=None):
    """Lock, then (con, fresh). With a name the database must exist (code 1 when it does not)."""
    if not os.path.exists(_db(home)):
        if name is None:
            _ensure_ignored(home)
        elif not os.path.isdir(_notes(home)):
            raise _refuse("no note named %s" % name)
    with _guarded(home), _locked(home):
        state, con, why = _probe(home)
        try:
            if state == "newer":
                raise _refuse("the notes database %s has %s; update the plugin" % (_db(home), why), 9)
            if state in ("empty", "damaged"):
                raise NoteStoreError(_rebuild_hint(home, why), 3)
            if state == "new":
                if name is not None:
                    raise _refuse("no note named %s" % name)
                os.close(os.open(_db(home), os.O_CREAT | os.O_WRONLY, 0o600))
                con = _connect(_db(home))
            _pragmas(con)
            yield con, state == "new"
        finally:
            if con is not None:
                con.close()


# ------------------------------------------------------------------ put, retract
def _put_rows(con, home, note, rev, ts, actor, meta):  # pylint: disable=too-many-arguments,too-many-positional-arguments
    name = note["name"]
    row = con.execute("SELECT name, head_seq, retracted_at FROM notes WHERE name = ?", (name,)).fetchone()
    cells = (note["type"], note["description"], note["body"], json.dumps(note["files"], ensure_ascii=False),
             json.dumps(note["extra"], ensure_ascii=False))
    if row is None:
        if con.execute("SELECT 1 FROM gone WHERE name_sha = ?", (_hash(name),)).fetchone():
            if actor == "import":
                raise _refuse("%s was erased and is not imported again" % name)
            if any(f[:-3].lower() == name.lower() for f in _copy_names(home)):
                raise _refuse("the erase of %s is unfinished; run `state.py note erase %s` again first, or "
                              "its old text would end up in notes/edited/" % (name, name))
            con.execute("DELETE FROM gone WHERE name_sha = ?", (_hash(name),))
        seq, created, head = 1, True, 0
        con.execute("INSERT INTO notes(name, head_seq, created_at, updated_at) VALUES (?, 1, ?, ?)",
                    (name, ts, ts))
    else:
        created = False
        name, head, retracted = row
        note["name"] = name
        current = con.execute("SELECT rev FROM revs WHERE name = ? AND seq = ?", (name, head)).fetchone()[0]
        if note_text.rev_of(note) == current and retracted is None:
            return {"name": name, "rev": current, "seq": head, "created": False, "changed": False}
        if rev is None:
            raise _refuse("%s exists at revision %s; pass that revision with the update" % (name, current))
        if rev != current:
            raise NoteStoreError("%s changed since it was read: it is now at revision %s, not %s; read it "
                                 "again and redo the update" % (name, current, rev), 3)
        seq = head + (note_text.rev_of(note) != current)
        con.execute("UPDATE notes SET head_seq = ?, updated_at = ?, retracted_at = NULL, "
                    "retracted_why = NULL WHERE name = ?", (seq, ts, name))
    new_rev = note_text.rev_of(note)
    if seq != head:
        con.execute("INSERT INTO revs(name, seq, rev, type, description, body, files, extra, at, actor, "
                    "runtime, session, task, source, source_sha256) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
                    "?, ?, ?, ?, ?)", (name, seq, new_rev, *cells, ts, actor, *meta))
    return {"name": name, "rev": new_rev, "seq": seq, "created": created, "changed": True}


def put(home, note, rev=None, actor="agent", runtime=None, session=None, task=None,  # pylint: disable=too-many-arguments,too-many-positional-arguments
        source=None, source_sha256=None):
    """Add a note or a new revision. -> {name, rev, seq, created, changed, moved, unfinished_erase}.
    `note` is a dict with name, type, description, body, files, extra. An existing note needs `rev`, its
    current revision; identical content is a no-op that still repairs the copies."""
    if actor not in ACTORS:
        raise _refuse("actor must be one of %s" % ", ".join(ACTORS))
    try:
        note = note_text.make(**note)
    except (note_text.NoteError, TypeError) as exc:
        raise _refuse(str(exc)) from exc
    found = note_text.secrets(note)
    if found:
        raise _refuse("the note holds a recognisable secret (%s); remove it and put the note again, the "
                      "value is not shown" % "; ".join("%s line %d, %s" % f for f in found))
    with _write(home) as (con, fresh):
        with _txn(con, fresh):
            result = _put_rows(con, home, note, rev, memory_io.now(), actor,
                               (runtime, session, task, source, source_sha256))
            _crash("put:before-commit")
        _crash("put:after-commit")
        result.update(_refresh(home, con))
    return result


def retract(home, name, why):
    """Withdraw a note, keeping its history. -> {name, changed, moved, unfinished_erase}."""
    if not isinstance(why, str) or not why.strip():
        raise _refuse("say why the note is withdrawn")
    found = note_text.secrets({"description": why})
    if found:
        raise _refuse("the reason holds a recognisable secret (%s); remove it and try again, the value is "
                      "not shown" % ", ".join("line %d, %s" % (f[1], f[2]) for f in found))
    with _write(home, name) as (con, _):
        with _txn(con):
            row = con.execute("SELECT name, retracted_at FROM notes WHERE name = ?", (name,)).fetchone()
            if row is None:
                raise _refuse("no note named %s" % name)
            name = row[0]
            if con.execute("SELECT 1 FROM rules WHERE name = ?", (name,)).fetchone():
                raise _refuse("%s is a rule; unbind it first, then retract it" % name)
            if row[1] is None:
                ts = memory_io.now()
                con.execute("UPDATE notes SET retracted_at = ?, retracted_why = ?, updated_at = ? "
                            "WHERE name = ?", (ts, why, ts, name))
        out = {"name": name, "changed": row[1] is None}
        out.update(_refresh(home, con))
    return out


# ------------------------------------------------------------------ rules
def _sha_matches(given, real):
    if given is None:
        return
    if not re.fullmatch(r"[0-9a-fA-F]{12,64}", given):
        raise _refuse("a sha is 12 to 64 hex characters")
    if not real.startswith(given.lower()):
        raise NoteStoreError("the text changed since it was shown (%s is not %s...); read it again and "
                             "ask for the new sha" % (given, real[:12]), 3)


def _log(con, name, sha, action, ts, who):
    via = who.get("via", "terminal")
    if via not in ("terminal", "dialog"):
        raise _refuse("via must be terminal or dialog")
    cur = con.execute("INSERT INTO rule_log(name, sha, action, at, via, human, decision, pick, session, "
                      "checkout) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                      (name, sha, action, ts, via, who.get("human"), who.get("decision"), who.get("pick"),
                       who.get("session"), who.get("checkout")))
    return cur.lastrowid


def _candidate(con, name):
    """(name, text, digest, old) of the rule bind would make of this note; the refusals are bind's."""
    row = con.execute(HEAD + " WHERE n.name = ?", (name,)).fetchone()
    if row is None:
        raise _refuse("no note named %s" % name)
    if row[10] is not None:
        raise _refuse("%s is retracted; only a live note can be a rule" % row[0])
    if row[1] != "feedback":
        raise _refuse("%s is a %s note; only feedback notes can be rules" % (row[0], row[1]))
    try:
        text = note_text.rule_text(_note(row))
    except note_text.NoteError as exc:
        raise _refuse(str(exc)) from exc
    old = con.execute("SELECT text FROM rules WHERE name = ?", (row[0],)).fetchone()
    return row[0], text, _sha(text), old[0] if old else None


def _within_cap(con, name, text):
    others = [r for r in _rules(con) if r["name"].lower() != name.lower()]
    size = sum(len(_rule_line(r["text"], r["name"]).encode("utf-8")) for r in others)
    size += len(_rule_line(text, name).encode("utf-8"))
    if size > RULES_MAX:
        raise NoteStoreError("the rules would take %d bytes, the cap is %d; unbind one first. "
                             "Current rules: %s" % (size, RULES_MAX, "; ".join(
                                 "%s: %s" % (r["name"], r["text"]) for r in others) or "none"), 9)


def rule_plan(home, name):
    """What bind would do now, read-only and with bind's refusals, the cap included.
    -> {name, text, sha, old, changed}; old is the text now bound, or None."""
    with _read(home) as (con, warning):
        if con is None:
            if warning:
                raise NoteStoreError(warning, 3)
            raise _refuse("no note named %s" % name)
        name, text, digest, old = _candidate(con, name)
        if old != text:
            _within_cap(con, name, text)
    return {"name": name, "text": text, "sha": digest, "old": old, "changed": old != text}


def bind(home, name, sha=None, **who):
    """Make the description of a feedback note a rule. `who` may hold via ('terminal' or 'dialog'), human,
    decision, pick, session, checkout, for the log. `sha` is the first 12 or more hex characters of the
    text's SHA-256 that the human was shown. -> {name, text, sha, changed, rules, moved, unfinished_erase}."""
    with _write(home, name) as (con, _):
        with _txn(con):
            name, text, digest, old = _candidate(con, name)
            _sha_matches(sha, digest)
            changed = old != text
            if changed:
                _within_cap(con, name, text)
                log_id = _log(con, name, digest, "bind", memory_io.now(), who)
                con.execute("INSERT OR REPLACE INTO rules(name, text, sha, log_id) VALUES (?, ?, ?, ?)",
                            (name, text, digest, log_id))
        out = {"name": name, "text": text, "sha": digest, "changed": changed, "rules": _rules(con)}
        out.update(_refresh(home, con))
    return out


def unbind(home, name, sha=None, **who):
    """Remove a rule; `sha` is the sha of its current text. -> {name, changed, rules, moved,
    unfinished_erase}."""
    with _write(home, name) as (con, _):
        with _txn(con):
            row = con.execute("SELECT name, sha FROM notes n LEFT JOIN rules r USING (name) "
                              "WHERE n.name = ?", (name,)).fetchone()
            if row is None:
                raise _refuse("no note named %s" % name)
            name, digest = row
            changed = digest is not None
            if changed:
                _sha_matches(sha, digest)
                _log(con, name, digest, "unbind", memory_io.now(), who)
                con.execute("DELETE FROM rules WHERE name = ?", (name,))
        out = {"name": name, "changed": changed, "rules": _rules(con)}
        out.update(_refresh(home, con))
    return out


# ------------------------------------------------------------------ reads
def _copy_entries(home):
    """Every readable copy as an entry like _entry makes; the names that do not parse."""
    entries, bad = [], []
    for fname in _copy_names(home):
        try:
            with open(os.path.join(_notes(home), fname), encoding="utf-8") as fh:
                note = _load(fh.read(), fname[:-3])
        except (OSError, UnicodeDecodeError, note_text.NoteError, TypeError):
            bad.append(fname)
            continue
        entries.append({"note": note, "rev": note_text.rev_of(note), "seq": None, "created_at": None,
                        "updated_at": None, "retracted_at": None, "retracted_why": None})
    return entries, bad


def _copy_entry(home, name):
    return next((e for e in _copy_entries(home)[0] if e["note"]["name"].lower() == name.lower()), None)


def _entry(row):
    return {"note": _note(row), "rev": row[6], "seq": row[7], "created_at": row[8], "updated_at": row[9],
            "retracted_at": row[10], "retracted_why": row[11]}


def _source(con, warning):
    return {"source": "database" if con is not None or warning is None else "copies", "warning": warning}


def get(home, name, rev=None):
    """One note. -> {name, note, rev, seq, head, created_at, updated_at, retracted_at, retracted_why,
    rule, source, warning}; source is 'copies' when the database cannot be read."""
    with _read(home) as (con, warning):
        if con is None:
            entry = _copy_entry(home, name)
            if entry is not None and rev not in (None, entry["rev"]):
                entry = None
            rule, head = None, True
        else:
            row = con.execute(HEAD + " WHERE n.name = ?", (name,)).fetchone()
            entry = _entry(row) if row else None
            head = True
            if entry is not None and rev not in (None, entry["rev"]):
                row = con.execute("SELECT name, type, description, body, files, extra, rev, seq FROM revs "
                                  "WHERE name = ? AND rev = ?", (name, rev)).fetchone()
                head = False
                entry = {**entry, "note": _note(row), "rev": row[6], "seq": row[7]} if row else None
            rule = None
            if entry is not None:
                got = con.execute("SELECT text FROM rules WHERE name = ?", (name,)).fetchone()
                rule = got[0] if got else None
    if entry is None:
        raise _refuse("no note named %s%s" % (name, " at revision %s" % rev if rev else ""))
    return {"name": entry["note"]["name"], "head": head, "rule": rule, **entry, **_source(con, warning)}


def history(home, name):
    """Every revision, oldest first. -> {name, revisions: [{seq, rev, type, description, at, actor,
    runtime, session, task, source}], source, warning}."""
    with _read(home) as (con, warning):
        if con is None:
            entry = _copy_entry(home, name)
            if entry is None:
                raise _refuse("no note named %s" % name)
            found = entry["note"]["name"]
            revisions = [{"seq": None, "rev": entry["rev"], "type": entry["note"]["type"],
                          "description": entry["note"]["description"]}]
        else:
            rows = con.execute("SELECT name, seq, rev, type, description, at, actor, runtime, session, task, "
                               "source FROM revs WHERE name = ? ORDER BY seq", (name,)).fetchall()
            if not rows:
                raise _refuse("no note named %s" % name)
            found = rows[0][0]
            keys = ("seq", "rev", "type", "description", "at", "actor", "runtime", "session", "task", "source")
            revisions = [dict(zip(keys, r[1:])) for r in rows]
    return {"name": found, "revisions": revisions, **_source(con, warning)}


def search(home, words=(), type=None, all=False, limit=20, offset=0):  # pylint: disable=redefined-builtin
    """Notes whose name, description, body or files hold every word (any case); no words lists them.
    Retracted notes only with all=True. -> {total, notes: [{name, type, description, rev, updated_at,
    retracted}], source, warning}; name hits first, then newest."""
    want = [w.casefold() for w in words]
    with _read(home) as (con, warning):
        entries = _copy_entries(home)[0] if con is None else [_entry(r) for r in con.execute(HEAD)]
    found = []
    for entry in entries:
        note = entry["note"]
        if (type and note["type"] != type) or (entry["retracted_at"] and not all):
            continue
        name, desc = note["name"].casefold(), note["description"].casefold()
        rest = "%s\n%s" % (note["body"].casefold(), "\n".join(note["files"]).casefold())
        hay = "%s\n%s\n%s" % (name, desc, rest)
        if any(w not in hay for w in want):
            continue
        score = 2 * any(w in name for w in want) + any(w in desc for w in want)
        found.append((-score, entry["updated_at"] or "", entry))
    found.sort(key=lambda f: f[1], reverse=True)
    found.sort(key=lambda f: f[0])
    page = [{"name": e["note"]["name"], "type": e["note"]["type"], "description": e["note"]["description"],
             "rev": e["rev"], "updated_at": e["updated_at"], "retracted": e["retracted_at"] is not None}
            for _, _, e in found[offset:offset + limit]]
    return {"total": len(found), "notes": page, **_source(con, warning)}


# ------------------------------------------------------------------ import
MAX_SOURCE = 1 << 20
ARCHIVE_FILE = "archive.sqlite3"
NAME_COLUMNS =("file", "filename", "file_name", "path", "name", "slug", "title")


def _quote(text):
    return '"%s"' % text.replace('"', '""')


def _take(found, where, stem, raw):
    """Parse one source into found['items'], or name why not in found['problems'] or found['secrets']."""
    if len(raw) > MAX_SOURCE:
        found["problems"].append((where, "larger than %d bytes; not read" % MAX_SOURCE))
        return
    try:
        text = raw.decode("utf-8")
        note, guessed = note_text.from_source(text, stem)
    except UnicodeDecodeError:
        found["problems"].append((where, "not UTF-8 text; not read"))
        return
    except (note_text.NoteError, TypeError) as exc:
        found["problems"].append((where, str(exc)))
        return
    hits = note_text.secrets(note)
    if hits:
        found["secrets"].append((where, hits))
        return
    found["items"].append({"note": note, "where": where, "guessed": guessed, "source": where,
                           "sha": hashlib.sha256(raw).hexdigest()})


def _read_file(full):
    """The bytes of a regular file, without changing its access time where the system lets us; a reason when not."""
    if not stat.S_ISREG(os.stat(full).st_mode):
        return None, "not a regular file; not read"
    flags = os.O_RDONLY | os.O_NONBLOCK
    try:
        fd = os.open(full, flags | getattr(os, "O_NOATIME", 0))
    except PermissionError:
        fd = os.open(full, flags)
    with os.fdopen(fd, "rb") as fh:
        raw = fh.read(MAX_SOURCE + 1)
    return raw, None


def _dir_sources(path, found):
    try:
        real = os.path.realpath(path)
        names = sorted(os.listdir(path))
    except (FileNotFoundError, NotADirectoryError):
        raise _refuse("%s is not a directory" % path) from None
    except OSError as exc:
        raise NoteStoreError("cannot read the directory %s (%s)" % (path, exc.strerror), 3) from exc
    for fname in names:
        if not fname.lower().endswith(".md"):
            continue
        stem = fname[:-3]
        found["stems"].add(stem.casefold())
        if stem.casefold() == "memory":
            found["index"].append(fname)
            continue
        full = os.path.join(path, fname)
        if os.path.islink(full) and not os.path.realpath(full).startswith(real + os.sep):
            found["problems"].append((fname, "a link to a file outside the directory; not read"))
            continue
        try:
            raw, why = _read_file(full)
        except OSError as exc:
            raw, why = None, "cannot be read (%s)" % (exc.strerror or exc.__class__.__name__)
        if why:
            found["problems"].append((fname, why))
        else:
            _take(found, fname, stem, raw)
    for base, dirs, files in os.walk(path):
        dirs.sort()
        if base != path:
            found["subdirs"] += [os.path.relpath(os.path.join(base, f), path) for f in sorted(files)
                                 if f.lower().endswith(".md")]


def _archive_sources(path, found, tag=""):
    if not os.path.isfile(path):
        raise _refuse("the archive %s is not a file" % path)
    if any(os.path.exists(path + s) for s in ("-wal", "-journal")):
        raise NoteStoreError("the archive %s has an unfinished write (a -wal or -journal file beside it); close "
                             "the program that uses it and run import again" % path, 3)
    uri = "file:%s?mode=ro&immutable=1" % path.replace("%", "%25").replace("?", "%3f").replace("#", "%23")
    try:
        with contextlib.closing(sqlite3.connect(uri, uri=True)) as con:
            master = con.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table' ORDER BY name").fetchall()
            virtual = [n for n, sql in master if re.match(r"\s*CREATE\s+VIRTUAL\s", sql or "", re.IGNORECASE)]
            # a virtual table (the full-text index) and its shadow tables repeat the real one's columns
            tables = [n for n, _ in master if n not in virtual and not any(n.startswith(v + "_") for v in virtual)]
            with_body = {}
            for table in tables:
                cols = [c[1] for c in con.execute("PRAGMA table_info(%s)" % _quote(table))]
                if "body" in [c.lower() for c in cols]:
                    with_body[table] = cols
            if len(with_body) != 1:
                raise _refuse("the archive %s has %s; import needs exactly one table with a `body` column "
                              "that holds the whole source file" % (path, (
                                  "tables with a body column: %s" % ", ".join(with_body)) if with_body
                                  else "no table with a body column (tables: %s)" % (", ".join(tables) or "none")))
            table, cols = next(iter(with_body.items()))
            body = next(c for c in cols if c.lower() == "body")
            label = next((c for w in NAME_COLUMNS for c in cols if c.lower() == w), None)
            rows = con.execute("SELECT %s, %s FROM %s" % (_quote(label) if label else "NULL", _quote(body),
                                                          _quote(table))).fetchall()
    except sqlite3.Error as exc:
        raise NoteStoreError("the archive %s cannot be read as a SQLite database (%s)" % (path, exc), 3) from exc
    for k, (label, raw) in enumerate(rows, 1):
        stem = os.path.basename(label.replace("\\", "/")) if isinstance(label, str) and label.strip() else None
        where = "archive %s%s" % ("row %d" % k if stem is None else stem, tag)
        if stem and stem.lower().endswith(".md"):
            stem = stem[:-3]
        if stem and stem.casefold() == "memory":
            found["index"].append(where)
        elif stem and stem.casefold() in found["stems"]:
            found["superseded"].append(where)
        elif isinstance(raw, (str, bytes)):
            row = {"items": [], "problems": [], "secrets": []}
            _take(row, where, stem, raw.encode("utf-8") if isinstance(raw, str) else raw)
            if any(i["note"]["name"].casefold() in found["names"] for i in row["items"]):
                found["superseded"].append(where)      # the file on disk has the same note name
            else:
                for key in row:
                    found[key] += row[key]
        else:
            found["problems"].append((where, "the body is empty or not text; not read"))


def read_sources(directory=None, archive=None):
    """Read, parse and check the import sources; writes nothing and takes no lock. -> {items, problems,
    secrets, collisions, index, superseded}. An item is {note, where, guessed, source, sha}. A file on disk
    wins over its archive row by file name or note name (`superseded`); `archive.sqlite3` in `directory` is
    read when no archive is given (`archive_auto`); notes whose names differ only in case, or that map to one
    name, are all left out and named in `collisions`."""
    found = {"items": [], "problems": [], "secrets": [], "collisions": [], "index": [], "superseded": [],
             "subdirs": [], "stems": set(), "names": set(), "archive_auto": None}
    archives = []
    if directory:
        _dir_sources(directory, found)
        auto = os.path.join(directory, ARCHIVE_FILE)
        if os.path.lexists(auto):
            archives.append(auto)     # the archive tool keeps its database in the memory directory
            found["archive_auto"] = auto
    if archive and not any(os.path.realpath(archive) == os.path.realpath(a) for a in archives):
        archives.append(archive)
    found["names"] = {i["note"]["name"].casefold() for i in found["items"]}
    for path in archives:
        _archive_sources(path, found, " (%s)" % path if len(archives) > 1 else "")
    del found["stems"], found["names"]
    groups = {}
    for item in found["items"]:
        group = groups.setdefault(item["note"]["name"].casefold(), [])
        if not any(str(item["source"]).startswith("archive ") and str(g["source"]).startswith("archive ")
                   and note_text.rev_of(item["note"]) == note_text.rev_of(g["note"]) for g in group):
            group.append(item)         # the same text in two archives is one note
    found["items"] = [g[0] for g in groups.values() if len(g) == 1]
    found["collisions"] = [[i["where"] for i in g] for g in groups.values() if len(g) > 1]
    return found


def _judge(con, item):
    """What importing this note would do: {name, status[, rev, rule]}; status new, update, same, conflict,
    retracted (with stored: the source text is a stored revision), superseded or gone. An update needs the
    current revision to be an import's from a file or an archive: nobody edited it since, and a rebuild
    does not count as an import. An archive row never replaces a note imported from a file on disk."""
    note = item["note"]
    name = note["name"]
    row = con.execute(HEAD + " WHERE n.name = ?", (name,)).fetchone() if con is not None else None
    if row is None:
        gone = con is not None and con.execute("SELECT 1 FROM gone WHERE name_sha = ?", (_hash(name),)).fetchone()
        return {"name": name, "status": "gone" if gone else "new"}
    name, current = row[0], row[6]
    out = {"name": name, "rev": current, "rule": con.execute(
        "SELECT 1 FROM rules WHERE name = ?", (name,)).fetchone() is not None}
    wanted = note_text.rev_of({**note, "name": name})
    if row[10] is not None:
        out["status"] = "retracted"
        out["stored"] = con.execute("SELECT 1 FROM revs WHERE name = ? AND rev = ?", (name, wanted)).fetchone() \
            is not None
    elif wanted == current:
        out["status"] = "same"
    else:
        actor, source = con.execute("SELECT actor, source FROM revs WHERE name = ? AND seq = ?",
                                    (name, row[7])).fetchone()
        if actor != "import" or source == "rebuild":
            out["status"] = "conflict"          # an edit, or a note restored from its copy, which may hold one
        elif str(item["source"]).startswith("archive ") and source and not source.startswith("archive "):
            # imported from a file on disk, which wins over an archive row; but text that no revision holds
            # would be lost, so it is a conflict the human resolves
            kept = con.execute("SELECT 1 FROM revs WHERE name = ? AND rev = ?", (name, wanted)).fetchone()
            out["status"] = "superseded" if kept else "conflict"
        else:
            out["status"] = "update"
    return out


def import_notes(home, items, check=False):
    """Put each note of `items` (read_sources) in its own transaction and read it back. -> one
    {name, status} per item: created, updated, same, conflict, retracted, gone or mismatch (the read-back
    differs). A retracted or erased note is never brought back. With check=True nothing is written, not
    even the database: the statuses are what an import would do (new, update, ...)."""
    if check:
        with _read(home) as (con, warning):
            if warning:
                raise NoteStoreError(warning, 3)
            return [_judge(con, item) for item in items]
    out = []
    if not items:
        return out
    with _write(home) as (con, fresh):
        try:
            for item in items:
                res = {"name": item["note"]["name"], "status": "new"} if fresh else _judge(con, item)
                if res["status"] in ("new", "update"):
                    note = {**item["note"], "name": res["name"]}
                    with _txn(con, fresh):
                        _put_rows(con, home, note, res.get("rev"), memory_io.now(), "import",
                                  (None, None, None, item["source"], item["sha"]))
                        _crash("put:before-commit")
                    fresh = False
                    _crash("put:after-commit")
                    row = con.execute(HEAD + " WHERE n.name = ?", (res["name"],)).fetchone()
                    ok = row is not None and note_text.rev_of(_note(row)) == note_text.rev_of(note)
                    res["status"] = ("created" if res["status"] == "new" else "updated") if ok else "mismatch"
                out.append(res)
        finally:
            if not fresh:
                _refresh(home, con)
    return out


# ------------------------------------------------------------------ export
def _checkouts(home, root):
    """The real paths of the primary checkout, every worktree and the places this run works in."""
    found = {os.path.realpath(home), os.path.realpath(root)}
    for base in (home, root):
        try:
            code, text, _ = memory_io.git(base, "worktree", "list", "--porcelain")
        except OSError:
            continue
        if code == 0:
            found.update(os.path.realpath(ln[9:]) for ln in text.splitlines() if ln.startswith("worktree "))
    return sorted(found)


AGENT_DIRS = (".ai", ".claude", ".codex")


def _foreign_repo_warning(real):
    """One line when `real` lies in another git repository that does not ignore it; None when git ignores it,
    it is in no repository, or git cannot answer."""
    near = real
    while not os.path.isdir(near) and os.path.dirname(near) != near:
        near = os.path.dirname(near)
    try:
        code, top, _ = memory_io.git(near, "rev-parse", "--show-toplevel")
        if code != 0 or not top.strip():
            return None
        top = os.path.realpath(top.strip())
        probe = os.path.join(os.path.relpath(real, top), "x.md") if real != top else "x.md"
        if memory_io.git(top, "check-ignore", "-q", "--no-index", "--", probe)[0] != 1:
            return None
    except OSError:
        return None
    return ("warning: %s is in the git repository %s, which does not ignore it; the notes hold personal data "
            "and could be committed there" % (real, top))


def _check_place(real, roots):
    around = [top for top in roots if real == top or real.startswith(top + os.sep)]
    inner = max(around, key=len, default=None)     # a worktree may itself lie under .claude/ of the main checkout
    for top in around:
        for agent in AGENT_DIRS if top == inner else ():
            if real == os.path.join(top, agent) or real.startswith(os.path.join(top, agent) + os.sep):
                raise _refuse("%s is inside %s of the project, where the agent keeps its own files; choose "
                              "another directory" % (real, os.path.join(top, agent)))
        probe = os.path.join(os.path.relpath(real, top), "x.md") if real != top else "x.md"
        try:
            code = memory_io.git(top, "check-ignore", "-q", "--no-index", "--", probe)[0]
        except OSError:
            code = 128
        if code != 0:
            raise _refuse("%s is inside the project %s and git does not ignore it; export to a directory "
                          "outside every checkout of the project, or to one that .gitignore or "
                          ".git/info/exclude lists" % (real, top))


def _put_file(folder, fname, data):
    """Write a new file of mode 0600 without replacing one that appeared meanwhile; False when it did."""
    handle, tmp = tempfile.mkstemp(prefix=".tmp-", dir=folder)
    try:
        with os.fdopen(handle, "wb") as fh:
            os.fchmod(fh.fileno(), 0o600)
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        try:
            os.link(tmp, os.path.join(folder, fname))
        except FileExistsError:
            return False
        except OSError:
            if os.path.lexists(os.path.join(folder, fname)):
                return False
            os.replace(tmp, os.path.join(folder, fname))
        return True
    finally:
        with contextlib.suppress(OSError):
            os.remove(tmp)


def export(home, out, root):
    """One file per live note in `out`, in the Claude memory format, mode 0600. Only outside every checkout
    of the project, or where git ignores it. A file that exists and differs is left and named; a symlink
    is never written through. -> {count, written, same, skipped: [(file, why)]}."""
    with _read(home) as (con, warning):
        if con is None and warning:
            raise NoteStoreError(warning, 3)
        entries = [] if con is None else [_entry(r) for r in con.execute(HEAD)]
    notes = [e["note"] for e in entries if e["retracted_at"] is None]
    result = {"count": len(notes), "written": 0, "same": 0, "skipped": []}
    if not notes:
        return result
    if os.path.islink(out.rstrip(os.sep) or out):
        raise _refuse("%s is a symlink; name the directory itself" % out)
    real, roots = os.path.realpath(out), _checkouts(home, root)
    _check_place(real, roots)
    if not any(real == top or real.startswith(top + os.sep) for top in roots):
        result["warning"] = _foreign_repo_warning(real)
    try:
        os.makedirs(out, mode=0o700, exist_ok=True)
        for note in notes:
            fname, data = note["name"] + ".md", note_text.render(note).encode("utf-8")
            path = os.path.join(out, fname)
            if os.path.islink(path):
                result["skipped"].append((fname, "is a symlink; not written through"))
            elif os.path.lexists(path):
                try:
                    with open(path, "rb") as fh:
                        same = fh.read(len(data) + 1) == data
                except OSError:
                    same = False
                if same:
                    result["same"] += 1
                else:
                    result["skipped"].append((fname, "exists and differs; not overwritten"))
            elif _put_file(out, fname, data):
                result["written"] += 1
            else:
                result["skipped"].append((fname, "appeared meanwhile; not overwritten"))
    except OSError as exc:
        raise NoteStoreError("cannot write to %s (%s)" % (out, exc.strerror or exc.__class__.__name__), 3) from exc
    return result


# ------------------------------------------------------------------ status, verify
def _old_databases(home):
    try:
        names = os.listdir(_local(home))
    except FileNotFoundError:
        return []
    return sorted(n for n in names if OLD.fullmatch(n))


def status(home):
    """Never raises. -> {state, detail, path, notes, retracted, revisions, rules, gone, copies, edited,
    old_databases, notice}; state is ok, new, empty, damaged, newer or unreadable."""
    out = {"state": "unreadable", "detail": "", "path": _db(home), "notes": 0, "retracted": 0, "revisions": 0,
           "rules": 0, "gone": 0, "copies": 0, "edited": 0, "old_databases": [],
           "notice": "notes and their copies live only in %s; `git clean -fdx` or deleting the checkout "
                     "removes both" % _local(home)}
    try:
        out["copies"] = len(_copy_names(home))
        edited = os.path.join(_notes(home), "edited")
        out["edited"] = len(os.listdir(edited)) if os.path.isdir(edited) else 0
        out["old_databases"] = _old_databases(home)
        state, con, why = _probe(home)
        out.update(state=state, detail=why)
        if con is not None:
            with contextlib.closing(con):
                one = lambda sql: con.execute(sql).fetchone()[0]  # noqa: E731
                out.update(notes=one("SELECT count(*) FROM notes WHERE retracted_at IS NULL"),
                           retracted=one("SELECT count(*) FROM notes WHERE retracted_at IS NOT NULL"),
                           revisions=one("SELECT count(*) FROM revs"), rules=one("SELECT count(*) FROM rules"),
                           gone=one("SELECT count(*) FROM gone"))
    except (OSError, sqlite3.Error) as exc:
        out["detail"] = str(_unreadable(exc, home))
    return out


def _check_database(con, problems):  # pylint: disable=too-many-branches
    rows = [r[0] for r in con.execute("PRAGMA integrity_check")]
    if rows != ["ok"]:
        problems += ["integrity check: " + r for r in rows[:5]]
    for table, _, parent, _ in con.execute("PRAGMA foreign_key_check").fetchall()[:5]:
        problems.append("a row of %s points to a missing row of %s" % (table, parent))
    bad = 0
    for row in con.execute("SELECT name, type, description, body, files, extra, rev FROM revs"):
        if note_text.rev_of(_note(row)) != row[6]:
            bad += 1
            if bad <= 5:
                problems.append("revision %s of %s does not match its hash" % (row[6], row[0]))
    for (name,) in con.execute("SELECT name FROM notes WHERE head_seq NOT IN (SELECT seq FROM revs "
                               "WHERE revs.name = notes.name)"):
        problems.append("%s has no revision at its head" % name)
    latest = {}
    for log_id, name, action in con.execute("SELECT id, name, action FROM rule_log ORDER BY id"):
        latest[name.lower()] = (log_id, action)
    bound = set()
    for name, text, sha, log_id in con.execute("SELECT name, text, sha, log_id FROM rules"):
        log = con.execute("SELECT name, sha, action FROM rule_log WHERE id = ?", (log_id,)).fetchone()
        bound.add(name.lower())
        if sha != _sha(text) or log is None or log[0].lower() != name.lower() or log[1] != sha \
                or log[2] == "unbind" or latest[name.lower()][0] != log_id:
            problems.append("rule %s does not match its log" % name)
    for key, (_, action) in latest.items():
        if action != "unbind" and key not in bound:
            problems.append("the log says %s is a rule, but there is no rule" % key)


def _check_copies(home, con, problems):
    plan = _plan(home, con)
    problems += ["leftover temporary file notes/%s" % f for f in plan["tmp"]]
    problems += ["notes/%s has no note; the next write moves it to notes/edited/" % f for f in plan["move"]]
    problems += ["notes/%s.md is the copy of an erased note; run `state.py note erase %s` again" % (n, n)
                 for n in (f[:-3] for f in plan["pending"])]
    said = {"missing": "is missing", "older": "is an older revision (the next write repairs it)",
            "other": "was edited (the next write moves it to notes/edited/)"}
    problems += ["the copy notes/%s %s" % (f, said[k]) for f, _, k in plan["write"]]
    want = _session_bytes(con)
    path = os.path.join(_notes(home), "session.json")
    try:
        with open(path, "rb") as fh:
            have = fh.read()
    except FileNotFoundError:
        have = None
    data = json.loads(want)
    if have is None and (data["live"] or data["gone"] or data["rules"] or data["retractions"]):
        problems.append("notes/session.json is missing")
    elif have is not None and have != want:
        problems.append("notes/session.json does not match the database (the next write repairs it)")
    try:
        with open(os.path.join(_notes(home), "hook.json"), "rb") as fh:
            hook = fh.read()
    except FileNotFoundError:
        hook = None
    if hook != _hook_bytes(con) and (hook is not None or data["live"] or data["rules"]):
        problems.append("notes/hook.json (what the session start reads) is missing or does not match the "
                        "database (the next write repairs it)")


def verify(home):
    """Read-only; never raises for a damaged database. -> {ok, state, problems}."""
    problems = []
    state = "unreadable"
    try:
        state, con, why = _probe(home)
        if state in ("empty", "damaged", "newer"):
            problems.append(why + ("; run `state.py note rebuild` in a terminal" if state != "newer" else ""))
        elif con is not None:
            with contextlib.closing(con):
                con.execute("PRAGMA query_only=1")
                _check_database(con, problems)
                _check_copies(home, con, problems)
    except (OSError, sqlite3.Error, ValueError) as exc:
        problems.append(str(_unreadable(exc, home)))
    return {"ok": not problems, "state": state, "problems": problems}


# ------------------------------------------------------------------ rebuild
def _restore(home, session, ts):  # pylint: disable=too-many-locals
    """Build the new database file from the copies and session.json. -> (path, counts, not_restored)."""
    path = os.path.join(_local(home), "notes.sqlite3.new")
    for stale in (path, path + "-journal"):
        with contextlib.suppress(FileNotFoundError):
            os.remove(stale)
    os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
    gone = set(session["gone"]) if session else set()
    lost, counts = [], {"restored": 0, "retractions": 0, "rules": 0, "gone": 0}
    con = _connect(path)
    try:
        _pragmas(con)
        with _txn(con, True):
            for fname in _copy_names(home):
                stem = fname[:-3]
                if _hash(stem) in gone:
                    lost.append("%s: its erase was not finished, the copy is left; run `state.py note erase "
                                "%s` again" % (fname, stem))
                    continue
                try:
                    with open(os.path.join(_notes(home), fname), encoding="utf-8") as fh:
                        note = _load(fh.read(), stem)
                    if note["name"].lower() != stem.lower():
                        raise note_text.NoteError("it is named %s inside" % note["name"])
                    note["name"] = stem
                    con.execute("INSERT INTO notes(name, head_seq, created_at, updated_at) VALUES (?, 1, ?, ?)",
                                (stem, ts, ts))
                    con.execute("INSERT INTO revs(name, seq, rev, type, description, body, files, extra, at, "
                                "actor, source) VALUES (?, 1, ?, ?, ?, ?, ?, ?, ?, 'import', 'rebuild')",
                                (stem, note_text.rev_of(note), note["type"], note["description"], note["body"],
                                 json.dumps(note["files"], ensure_ascii=False),
                                 json.dumps(note["extra"], ensure_ascii=False), ts))
                    counts["restored"] += 1
                except (OSError, UnicodeDecodeError, note_text.NoteError, TypeError, sqlite3.IntegrityError) as exc:
                    lost.append("%s: the copy was not restored (%s)" % (fname, exc))
            for item in session["retractions"] if session else ():
                done = con.execute("UPDATE notes SET retracted_at = ?, retracted_why = ? WHERE name = ?",
                                   (item["at"], item["why"], item["name"]))
                counts["retractions"] += done.rowcount
                if not done.rowcount:
                    lost.append("the retraction of %s: the note is missing" % item["name"])
            for item in session["rules"] if session else ():
                if _sha(item["text"]) != item["sha"] or not con.execute(
                        "SELECT 1 FROM notes WHERE name = ?", (item["name"],)).fetchone():
                    lost.append("the rule %s: its note is missing or the text does not match its sha" % item["name"])
                    continue
                try:
                    _within_cap(con, item["name"], item["text"])
                except NoteStoreError:
                    lost.append("the rule %s: the rules would take more than the cap of %d bytes; bind it again "
                                "after unbinding another" % (item["name"], RULES_MAX))
                    continue
                log_id = _log(con, item["name"], item["sha"], "restored", ts, {})
                con.execute("INSERT INTO rules(name, text, sha, log_id) VALUES (?, ?, ?, ?)",
                            (item["name"], item["text"], item["sha"], log_id))
                counts["rules"] += 1
            for digest in sorted(gone):
                con.execute("INSERT OR IGNORE INTO gone(name_sha, at) VALUES (?, ?)", (digest, ts))
                counts["gone"] += 1
    finally:
        con.close()
    return path, counts, lost


def rebuild(home):
    """Build a new database from the copies and session.json; the old one is kept as
    notes.sqlite3.old-<n>. Refused on a healthy database (1) and a newer schema (9). The copies are not
    changed. -> {restored, retractions, rules, gone, not_restored, old}."""
    with _guarded(home), _locked(home):
        state, con, why = _probe(home)
        if con is not None:
            con.close()
        if state == "newer":
            raise _refuse("the notes database %s has %s; update the plugin" % (_db(home), why), 9)
        if state == "ok":
            raise _refuse("the notes database is healthy; there is nothing to rebuild (`state.py note verify` "
                          "checks it)")
        if state == "new":
            raise _refuse("nothing to rebuild: there is no database, no copy and no session.json")
        try:
            session, missing = _read_session(home), []
        except (OSError, ValueError) as exc:
            session = None
            missing = ["session.json is missing or unreadable (%s): retractions, erased names and rules "
                       "cannot be restored" % exc.__class__.__name__]
        path, counts, lost = _restore(home, session, memory_io.now())
        _crash("rebuild:built")
        db = _db(home)
        olds = [int(m.group(1)) for m in map(OLD.fullmatch, _old_databases(home)) if m]
        n = max(olds, default=0) + 1
        if not os.path.exists(db) and olds and os.path.exists(db + "-journal") \
                and not os.path.exists("%s.old-%d-journal" % (db, max(olds))):
            n = max(olds)                  # a crash moved the database but not its journal
        old = "%s.old-%d" % (db, n)
        moved = os.path.exists(db)
        if moved:
            os.replace(db, old)
        _crash("rebuild:old-moved")
        if os.path.exists(db + "-journal"):  # a stale journal beside the new file would be replayed into it
            os.replace(db + "-journal", old + "-journal")
        _crash("rebuild:journal-moved")
        os.replace(path, db)
        _crash("rebuild:installed")
        con = _connect(db)
        try:
            _write_session(home, con)
        finally:
            con.close()
    return {**counts, "not_restored": missing + lost,
            "old": os.path.basename(old) if moved else None}


# ------------------------------------------------------------------ erase
def erase(home, name, backups=False):
    """Remove a note, its revisions, rule, log rows, copy and edited copies, and the text from the
    database file; run it again after an interruption. Old databases kept by rebuild are named, and
    removed only with backups=True. -> {name, resumed, removed, old_databases, backups_removed}."""
    if not isinstance(name, str) or not note_text.NAME_RE.fullmatch(name):
        raise _refuse("%r is not a note name" % (name,))
    digest = _hash(name)
    with _write(home, name) as (con, _):
        row = con.execute("SELECT name FROM notes WHERE name = ?", (name,)).fetchone()
        if row is None and not con.execute("SELECT 1 FROM gone WHERE name_sha = ?", (digest,)).fetchone():
            raise _refuse("no note named %s was ever kept; nothing to erase" % name)
        with _txn(con):
            if row is not None:
                con.execute("DELETE FROM rules WHERE name = ?", (name,))
                con.execute("DELETE FROM rule_log WHERE lower(name) = ?", (name.lower(),))
                con.execute("DELETE FROM revs WHERE name = ?", (name,))
                con.execute("DELETE FROM notes WHERE name = ?", (name,))
            con.execute("INSERT OR IGNORE INTO gone(name_sha, at) VALUES (?, ?)", (digest, memory_io.now()))
        _crash("erase:committed")
        con.execute("PRAGMA temp_store=MEMORY")
        con.execute("VACUUM")
        _crash("erase:vacuumed")
        folder, removed = _notes(home), []
        for fname in os.listdir(folder):
            if fname.startswith(".tmp-") or (fname.endswith(".md") and fname[:-3].lower() == name.lower()):
                with contextlib.suppress(FileNotFoundError):
                    os.remove(os.path.join(folder, fname))
                    removed.append(os.path.relpath(os.path.join(folder, fname), home))
        _crash("erase:copy-removed")
        edited = os.path.join(folder, "edited")
        pattern = re.compile(re.escape(name) + r"~\d+\.md", re.IGNORECASE)
        for fname in os.listdir(edited) if os.path.isdir(edited) else ():
            if pattern.fullmatch(fname):
                os.remove(os.path.join(edited, fname))
                removed.append(os.path.relpath(os.path.join(edited, fname), home))
        _crash("erase:files-removed")
        _write_session(home, con)
        olds = _old_databases(home)
        if backups:
            for fname in olds:
                os.remove(os.path.join(_local(home), fname))
    return {"name": name, "resumed": row is None, "removed": removed, "old_databases": olds,
            "backups_removed": bool(backups and olds)}
