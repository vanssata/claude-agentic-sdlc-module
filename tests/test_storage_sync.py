#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
The Postgres push and pull of db-shared (docs/sdlc/specs/storage-modes.md Design 8, R10, R11, R12, WP9):
`state.py storage sync [--push-only|--pull-only|--status]` and the push after `close`, against a FAKE driver
injected in place of psycopg. The fake is a module written to a scratch directory; it answers the SQL the
plugin sends with a SQLite file that stands for the shared database, so two scratch projects (two clones)
share one remote. A real Postgres is tests/test_storage_sync_pg.py.

  push       close pushes entries, seals, task.md and the journal once; a second push sends 0 rows and opens
             no connection; an interrupted push leaves the remote empty and the outbox intact
  pull       another clone's entries arrive once; a second pull adds nothing; a tombstone removes the entry;
             two different seals for one key are a `conflicts` row
  offline    close exits 0 and prints the pending line; RISKRAILS_DB_SYNC=0 and a missing DSN make no attempt
  R11        the DSN, its host, user and password appear in no stdout, stderr, journal line, database byte,
             task.md or file of the project but .ai/local/storage.json, whatever the driver says
  R12        psycopg is not imported when the modules load; without it the sync fails with `psycopg-missing`
  errors     a fixed class and the SQLSTATE, never the driver's text
  modes      outside db-shared the verb exits 9 and close prints what it printed before

Every run is `python3 -I state.py` in a temporary git repository and HOME. The fake driver is put in place by
a runner passed to `python3 -I -c`, so nothing of the test reaches the plugin's code.
"""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import uuid

import test_storage_db_mode as dbm

ROOT = dbm.ROOT
SKILL = dbm.SKILL
STATE = dbm.STATE
PROJECT_ID = str(uuid.uuid4())
USER, PASSWORD, HOST = "pgusr_zq7", "pw_Zq7x9Lk", "pg-host-zq7.example.invalid"
DSN = "postgresql://%s:%s@%s:5432/riskdb_zq7?sslmode=require" % (USER, PASSWORD, HOST)
SECRETS = (DSN, USER, PASSWORD, HOST)
SHARED = {"schema": 1, "mode": "db-shared", "project_id": PROJECT_ID}
PENDING = "storage: sync pending (%d) — 'state.py storage sync' retries"

FAKE = r'''
import json, os, re, sqlite3, time

STATES = {"connect": "08006", "auth": "28P01", "timeout": "57014", "schema": "42P01"}
SERIAL = ("rr_entries", "rr_redactions", "rr_task_docs", "rr_journal")


class Error(Exception):
    def __init__(self, text, sqlstate=None):
        super().__init__(text)
        self.sqlstate = sqlstate


class OperationalError(Error):
    pass


def log(line):
    with open(os.environ["FAKE_PG_LOG"], "a") as fh:
        fh.write(line + "\n")


def translate(sql, xid=None):
    """xid: the transaction id stamped into rr_entries.txid, None while the table has no such column."""
    sql = sql.replace("DEFAULT (pg_current_xact_id()::text::bigint)", "DEFAULT 0")
    sql = re.sub(r"::\w+", "", sql).replace("%s", "?").replace("bigserial", "INTEGER")
    sql = sql.replace("now()", "CURRENT_TIMESTAMP")
    found = re.match(r"INSERT INTO (rr_\w+)\(([^)]*)\)\s+(VALUES \(|SELECT )", sql)
    if found and found.group(1) in SERIAL:
        table = found.group(1)
        serial = "(SELECT COALESCE(MAX(serial), 0) + 1 FROM %s), " % table
        cols = "serial, " + found.group(2)
        if table == "rr_entries" and xid is not None:
            cols, serial = "serial, txid, " + found.group(2), serial + "%d, " % xid
        sql = "INSERT INTO %s(%s) %s%s%s" % (table, cols, found.group(3), serial, sql[found.end():])
    return sql


class Cursor:
    def __init__(self, conn):
        self.conn, self.cur = conn, conn.db.cursor()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def xid(self, sql):
        """The transaction id of this connection's open transaction, drawn at its first rr_entries insert;
        None while rr_entries has no txid column (the code under test has not added it)."""
        conn = self.conn
        if not sql.startswith("INSERT INTO rr_entries"):
            return None
        cols = [r[1] for r in conn.db.execute("PRAGMA table_info(rr_entries)")]
        if "txid" not in cols:
            return None
        if conn.xid is None:
            conn.db.execute("UPDATE _fake SET v = v + 1 WHERE k = 'xid'")
            conn.xid = conn.db.execute("SELECT v FROM _fake WHERE k = 'xid'").fetchone()[0]
        return conn.xid

    def execute(self, sql, params=()):
        conn = self.conn
        if not conn.open:
            conn.open = True
            conn.xid = None
            conn.db.execute("BEGIN")
        if (sql.startswith("INSERT INTO rr_") and not sql.startswith("INSERT INTO rr_schema")) \
                or sql.startswith("DELETE"):
            conn.count += 1
            if os.environ.get("FAKE_PG_DIE_AT") and conn.count == int(os.environ["FAKE_PG_DIE_AT"]):
                raise OperationalError("connection lost while talking to %s" % conn.dsn, "08006")
            if os.environ.get("FAKE_PG_SLEEP"):
                time.sleep(float(os.environ["FAKE_PG_SLEEP"]))
        if "pg_snapshot_xmin" in sql:      # the oldest transaction still running, else the next one
            self.cur.execute("SELECT COALESCE((SELECT MIN(xid) FROM _inflight), (SELECT v FROM _fake WHERE k = 'xid') + 1)")
            return
        if "information_schema.columns" in sql:
            self.cur.execute("SELECT COUNT(*) FROM pragma_table_info('rr_entries') WHERE name = 'txid'")
            return
        self.cur.execute(translate(sql, self.xid(sql)), tuple(params))

    def executemany(self, sql, seq):
        with open(os.environ["FAKE_PG_LOG"] + ".many", "a") as fh:
            fh.write(sql.split("(")[0] + "\n")
        for params in seq:
            self.execute(sql, params)

    def fetchall(self):
        return self.cur.fetchall()


class Connection:
    def __init__(self, dsn):
        self.dsn, self.count, self.open, self.xid = dsn, 0, False, None
        self.db = sqlite3.connect(os.environ["FAKE_PG_FILE"], isolation_level=None, timeout=30)
        self.db.execute("CREATE TABLE IF NOT EXISTS _fake(k TEXT PRIMARY KEY, v INTEGER)")
        self.db.execute("INSERT OR IGNORE INTO _fake(k, v) VALUES ('xid', 0)")
        self.db.execute("CREATE TABLE IF NOT EXISTS _inflight(xid INTEGER)")

    def cursor(self):
        return Cursor(self)

    def commit(self):
        if self.open:
            self.db.execute("COMMIT")
            self.open = False

    def rollback(self):
        if self.open:
            self.db.execute("ROLLBACK")
            self.open = False

    def close(self):
        self.db.close()


def connect(dsn, **kwargs):
    log("connect")
    with open(os.environ["FAKE_PG_LOG"] + ".kw", "a") as fh:
        fh.write(json.dumps(sorted(kwargs)) + "\n")
    if os.environ.get("FAKE_PG_SLEEP_CONNECT"):
        time.sleep(float(os.environ["FAKE_PG_SLEEP_CONNECT"]))
    fail = os.environ.get("FAKE_PG_FAIL")
    if fail == "generic":
        raise RuntimeError('connection to server at "%s" failed: password=%s' % (dsn, dsn))
    if fail:
        raise OperationalError('connection to server at "%s" failed: FAKE_DRIVER_TEXT %s' % (dsn, dsn),
                               STATES[fail])
    return Connection(dsn)
'''

RUNNER = r'''
import runpy, sys
fake_dir, state, *rest = sys.argv[1:]
sys.path.insert(0, fake_dir)
import fakepg
import os
sys.modules["psycopg"] = None if os.environ.get("FAKE_PG_BLOCK") else fakepg
sys.argv = [state] + rest
runpy.run_path(state, run_name="__main__")
'''


class Pg:
    """The fake remote: a SQLite file all clones share, a log of the connections made, the driver module."""

    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="sync-pg-")
        self.file = os.path.join(self.tmp, "remote.sqlite3")
        self.log = os.path.join(self.tmp, "connects.log")
        self.lib = os.path.join(self.tmp, "lib")
        os.makedirs(self.lib)
        with open(os.path.join(self.lib, "fakepg.py"), "w", encoding="utf-8") as fh:
            fh.write(FAKE)
        open(self.log, "w", encoding="utf-8").close()

    def connects(self):
        with open(self.log, encoding="utf-8") as fh:
            return len(fh.read().splitlines())

    def lines(self, suffix):
        path = self.log + suffix
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as fh:
            return fh.read().splitlines()

    def put(self, entry, serial, txid=None, clone=None):
        """One more rr_entries row as another clone left it: the serial is the test's; the transaction id too, or
        else a fresh one (a push that commits now)."""
        if txid is None:
            self.execute("UPDATE _fake SET v = v + 1 WHERE k = 'xid'")
            txid = self.query("SELECT v FROM _fake WHERE k = 'xid'")[0][0]
        cols = "serial, project_id, rid, key, kind, ts, author, clone_id, entry"
        vals = [serial, PROJECT_ID, entry["rid"], "%s#%s" % (entry["task"], entry["inst"]), entry["kind"], entry["ts"],
                "carol", clone or str(uuid.uuid4()), json.dumps(entry)]
        if self.query("SELECT COUNT(*) FROM pragma_table_info('rr_entries') WHERE name = 'txid'")[0][0]:
            cols, vals = cols + ", txid", vals + [txid]
        self.execute("INSERT INTO rr_entries(%s) VALUES (%s)" % (cols, ", ".join("?" * len(vals))), *vals)

    def query(self, sql, *params):
        if not os.path.exists(self.file):
            return []
        con = sqlite3.connect(self.file)
        try:
            return con.execute(sql, params).fetchall()
        finally:
            con.close()

    def execute(self, sql, *params):
        con = sqlite3.connect(self.file)
        try:
            with con:
                con.execute(sql, params)
        finally:
            con.close()

    def close(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)


class Shared(dbm.Project):
    """A db-shared scratch project (one clone) whose DSN is in .ai/local/storage.json, and a state.py that
    runs with the fake driver in place of psycopg."""

    def __init__(self, pg, dsn=DSN, mode=SHARED, sync=None):
        super().__init__(mode)
        self.pg = pg
        self.outputs = []
        if dsn:
            self.write(".ai/local/storage.json", json.dumps({"schema": 1, "remote": {"url": dsn},
                                                             "sync": dict({"at_close": True, "timeout_s": 2},
                                                                          **(sync or {}))}))
            os.chmod(os.path.join(self.root, ".ai", "local", "storage.json"), 0o600)

    def fake(self, *args, env=None):
        extra = {"FAKE_PG_FILE": self.pg.file, "FAKE_PG_LOG": self.pg.log}
        done = subprocess.run([sys.executable, "-I", "-c", RUNNER, self.pg.lib, STATE, "--root", self.root] + list(args),
                              capture_output=True, text=True, cwd=self.root, check=False,
                              env=dict(self.env, **extra, **(env or {})))
        self.outputs.append(done.stdout + done.stderr)
        return done

    def fake_ok(self, *args, **kwargs):
        done = self.fake(*args, **kwargs)
        assert done.returncode == 0, "state.py %s -> %d\n%s%s" % (" ".join(args), done.returncode, done.stdout, done.stderr)
        return done

    def light_task(self, goal="tweak the source", env=None):
        self.ok("start", "--goal", goal, "--workflow", "feature", "--files", "src/a.py", "--tests", "t", *dbm.ZERO)
        self.ok("ask", "Which key?", "--option", "A: one", "--option", "B: two", "--recommend", "A")
        self.ok("answer", "Q1=A", "--by", "ivan")
        self.ok("event", "note", "--detail", "a note", "--data", '{"k": 1}')
        self.write("src/a.py", "x = 2\n")
        self.ok("verify", "--scope", "all")
        return self.fake_ok("close", env=env)

    def count(self, sql):
        return self.db().execute(sql).fetchone()[0]


class Case(unittest.TestCase):
    def setUp(self):
        self.pg = Pg()
        self.addCleanup(self.pg.close)

    def clone(self, **kwargs):                  # dsn=, mode=, sync= (settings merged into .ai/local/storage.json)
        project = Shared(self.pg, **kwargs)
        self.addCleanup(project.close)
        return project


class TestPush(Case):
    def test_close_pushes_the_record_once(self):
        p = self.clone()
        out = p.light_task().stdout
        self.assertIn("storage: pushed", out)
        tid = p.task_id()
        self.assertGreater(self.pg.query("SELECT COUNT(*) FROM rr_entries")[0][0], 0)
        self.assertEqual(self.pg.query("SELECT task_key, name FROM rr_task_docs"), [(tid, "task.md")])
        self.assertEqual(self.pg.query("SELECT COUNT(*) FROM rr_journal WHERE task_key = ?", tid)[0][0],
                         p.count("SELECT COUNT(*) FROM journal"))
        self.assertEqual(self.pg.query("SELECT COUNT(*) FROM rr_push_log")[0][0], 1)
        self.assertEqual(self.pg.query("SELECT DISTINCT project_id FROM rr_entries"), [(PROJECT_ID,)])
        self.assertEqual(p.count("SELECT COUNT(*) FROM outbox WHERE kind = 'push'"), 0)
        self.assertEqual(p.count("SELECT COUNT(*) FROM entries WHERE synced_at IS NULL"), 0)

    def test_a_second_push_sends_nothing_and_opens_no_connection(self):
        p = self.clone()
        p.light_task()
        seen = self.pg.connects()
        out = p.fake_ok("storage", "sync", "--push-only").stdout
        self.assertIn("push: 0 rows", out)
        self.assertEqual(self.pg.connects(), seen)
        self.assertEqual(self.pg.query("SELECT COUNT(*) FROM rr_push_log")[0][0], 1)

    def test_an_interrupted_push_leaves_the_remote_empty_and_the_outbox_intact(self):
        p = self.clone()
        offline = p.light_task(env={"FAKE_PG_DIE_AT": "3"})
        self.assertIn(PENDING.split("(")[0], offline.stdout)
        self.assertEqual(self.pg.query("SELECT COUNT(*) FROM rr_entries")[0][0], 0)
        self.assertEqual(self.pg.query("SELECT COUNT(*) FROM rr_journal")[0][0], 0)
        self.assertEqual(p.count("SELECT COUNT(*) FROM outbox WHERE kind = 'push'"), 1)
        self.assertGreater(p.count("SELECT COUNT(*) FROM entries WHERE synced_at IS NULL"), 0)
        again = p.fake_ok("storage", "sync", "--push-only").stdout
        self.assertRegex(again, r"push: [1-9]\d* rows")
        self.assertEqual(p.count("SELECT COUNT(*) FROM outbox WHERE kind = 'push'"), 0)
        self.assertEqual(self.pg.query("SELECT COUNT(*) FROM rr_push_log")[0][0], 1)

    def test_a_redaction_is_the_one_remote_mutation(self):
        p = self.clone()
        p.light_task()
        old = self.pg.query("SELECT rid FROM rr_entries WHERE kind != 'task' LIMIT 1")[0][0]
        con = p.db()
        con.execute("INSERT INTO redactions(old_rid, new_rid, field, why, by, at) VALUES (?, 'r1-new', 'text', 'secret', 'ivan', '2026-12-02T10:00:00Z')", (old,))
        con.commit()
        self.assertIn("push: 1 rows", p.fake_ok("storage", "sync", "--push-only").stdout)
        self.assertEqual(self.pg.query("SELECT COUNT(*) FROM rr_entries WHERE rid = ?", old)[0][0], 0)
        self.assertEqual(self.pg.query("SELECT old_rid, new_rid FROM rr_redactions"), [(old, "r1-new")])
        # a stale clone pushing the redacted entry again does not bring it back
        con.execute("UPDATE entries SET synced_at = NULL WHERE rid = ?", (old,))
        con.commit()
        p.fake_ok("storage", "sync", "--push-only")
        self.assertEqual(self.pg.query("SELECT COUNT(*) FROM rr_entries WHERE rid = ?", old)[0][0], 0)


class TestPull(Case):
    def two_clones(self):
        a, b = self.clone(), self.clone()
        a.light_task()
        return a, b

    def test_another_clones_record_arrives_once(self):
        a, b = self.two_clones()
        first = b.fake_ok("storage", "sync", "--pull-only").stdout
        remote = self.pg.query("SELECT COUNT(*) FROM rr_entries")[0][0]
        self.assertIn("pull: %d entries" % remote, first)
        self.assertEqual(b.count("SELECT COUNT(*) FROM entries WHERE origin = 'remote'"), remote)
        self.assertEqual(b.count("SELECT COUNT(*) FROM entries WHERE origin = 'remote' AND synced_at IS NULL"), 0)
        self.assertEqual(b.count("SELECT pulled_serial FROM sync_state"),
                         self.pg.query("SELECT MAX(serial) FROM rr_entries")[0][0])
        second = b.fake_ok("storage", "sync", "--pull-only").stdout
        self.assertIn("pull: 0 entries", second)
        self.assertEqual(b.count("SELECT COUNT(*) FROM entries"), remote)
        # what was pulled is not pushed back
        self.assertIn("push: 0 rows", b.fake_ok("storage", "sync", "--push-only").stdout)
        # the entries are the same rows, searchable
        self.assertIn("tweak the source", b.ok("memory", "search", "tweak").stdout)

    def entry_of(self, rid):
        return json.loads(self.pg.query("SELECT entry FROM rr_entries WHERE rid = ?", rid)[0][0])

    def a_note(self):
        return self.pg.query("SELECT rid FROM rr_entries WHERE kind = 'note' LIMIT 1")[0][0]

    def tombstone(self, old_rid, new_rid, serial):
        self.pg.execute("INSERT INTO rr_redactions(serial, project_id, old_rid, new_rid, field, why, by, at) "
                        "VALUES (?, ?, ?, ?, 'text', 'secret', 'ivan', '2026-12-02T10:00:00Z')",
                        serial, PROJECT_ID, old_rid, new_rid)

    def redaction_pair(self, old_rid, serial, new_changes=None):
        """The redaction entry and the redacted entry as the redacting clone pushes them; (note, new)."""
        sys.path.insert(0, SKILL)
        import memory_format as mf  # pylint: disable=import-outside-toplevel
        old = self.entry_of(old_rid)
        new = mf.with_rid(dict(old, **(new_changes or {"text": "[redacted]"})))
        note = mf.with_rid({"v": 1, "task": old["task"], "inst": old["inst"], "seq": old["seq"], "kind": "redaction",
                            "ts": old["ts"], "actor": "human", "by": None, "runtime": "unknown",
                            "src": ["state.py memory redact"], "target": old_rid, "field": "text", "why": "secret",
                            "replacement": new["rid"]})
        self.assertEqual((mf.validate(new), mf.validate(note)), ([], []))
        self.pg.put(new, serial)
        self.pg.put(note, serial + 1)
        return note, new

    def test_a_tombstone_removes_the_entry_locally(self):
        a, b = self.two_clones()
        b.fake_ok("storage", "sync", "--pull-only")
        old = self.a_note()
        _note, new = self.redaction_pair(old, 7001)
        self.tombstone(old, new["rid"], 1)
        self.assertIn("1 tombstones applied", b.fake_ok("storage", "sync", "--pull-only").stdout)
        self.assertEqual(b.count("SELECT COUNT(*) FROM entries WHERE rid = '%s'" % old), 0)
        self.assertEqual(b.count("SELECT COUNT(*) FROM entries WHERE rid = '%s'" % new["rid"]), 1)
        self.assertEqual(b.count("SELECT COUNT(*) FROM redactions"), 1)
        self.assertIn("0 tombstones applied", b.fake_ok("storage", "sync", "--pull-only").stdout)

    def test_a_tombstone_without_its_redaction_entry_is_rejected(self):
        a, b = self.two_clones()                                              # M2: an invented new_rid
        b.fake_ok("storage", "sync", "--pull-only")
        old = self.a_note()
        self.tombstone(old, "r1-" + "0" * 24, 1)
        out = b.fake_ok("storage", "sync", "--pull-only").stdout
        self.assertIn("0 tombstones applied, 1 rejected", out)
        self.assertEqual(b.count("SELECT COUNT(*) FROM entries WHERE rid = '%s'" % old), 1)
        self.assertEqual(b.count("SELECT COUNT(*) FROM redactions"), 0)

    def test_a_tombstone_whose_replacement_is_another_entry_is_rejected(self):
        a, b = self.two_clones()                                              # M2: new_rid is not old, redacted
        b.fake_ok("storage", "sync", "--pull-only")
        old = self.a_note()
        _note, other = self.redaction_pair(old, 7001, {"text": "something else entirely"})
        self.tombstone(old, other["rid"], 1)
        out = b.fake_ok("storage", "sync", "--pull-only").stdout
        self.assertIn("0 tombstones applied, 1 rejected", out)
        self.assertEqual(b.count("SELECT COUNT(*) FROM entries WHERE rid = '%s'" % old), 1)

    def test_a_supersedes_into_another_key_is_rejected(self):
        a, b = self.two_clones()                                              # M2: hides a decision of another task
        b.fake_ok("storage", "sync", "--pull-only")
        sys.path.insert(0, SKILL)
        import memory_format as mf  # pylint: disable=import-outside-toplevel
        victim = self.a_note()
        forged = mf.with_rid(dict(self.entry_of(victim), inst=2, supersedes=victim, text="not the victim"))
        self.assertEqual(mf.validate(forged), [])
        self.pg.put(forged, 7001)
        out = b.fake_ok("storage", "sync", "--pull-only").stdout
        self.assertIn("1 rejected", out)
        self.assertEqual(b.count("SELECT COUNT(*) FROM entries WHERE rid = '%s'" % forged["rid"]), 0)
        self.assertEqual(b.count("SELECT superseded FROM entries WHERE rid = '%s'" % victim), 0)

    def test_a_pulled_entry_this_clone_redacted_does_not_come_back(self):
        a, b = self.two_clones()                                              # a clone that still has the old entry
        old = self.a_note()
        b.fake_ok("storage", "sync", "--pull-only")
        con = b.db()
        con.execute("DELETE FROM entries WHERE rid = ?", (old,))
        con.execute("DELETE FROM meta WHERE key = 'pulled_txid'")              # the next pull reads it again
        con.execute("INSERT INTO redactions(old_rid, new_rid, field, why, by, at) VALUES (?, 'r1-new', 'text', 'secret',"
                    " 'ivan', '2026-12-02T10:00:00Z')", (old,))
        con.commit()
        out = b.fake_ok("storage", "sync", "--pull-only").stdout
        self.assertEqual(b.count("SELECT COUNT(*) FROM entries WHERE rid = '%s'" % old), 0)
        self.assertIn("0 rejected", out)

    def test_a_supersedes_inside_the_key_is_applied(self):
        a, b = self.two_clones()
        b.fake_ok("storage", "sync", "--pull-only")
        sys.path.insert(0, SKILL)
        import memory_format as mf  # pylint: disable=import-outside-toplevel
        old = self.a_note()
        newer = mf.with_rid(dict(self.entry_of(old), supersedes=old, text="the corrected note"))
        self.pg.put(newer, 7001)
        self.assertIn("pull: 1 entries", b.fake_ok("storage", "sync", "--pull-only").stdout)
        self.assertEqual(b.count("SELECT superseded FROM entries WHERE rid = '%s'" % old), 1)

    def test_a_row_that_commits_late_is_still_pulled(self):
        a, c = self.clone(), self.clone()                                     # H1: serials are given at insert
        a.light_task()
        sys.path.insert(0, SKILL)
        import memory_format as mf  # pylint: disable=import-outside-toplevel
        base = self.entry_of(self.a_note())
        early = mf.with_rid(dict(base, text="committed first, serial 5001"))
        late = mf.with_rid(dict(base, text="committed last, serial 100"))
        self.pg.execute("UPDATE _fake SET v = 3 WHERE k = 'xid'")
        self.pg.execute("INSERT INTO _inflight(xid) VALUES (2)")              # clone A's long push is still running
        self.pg.put(early, 5001, 3)
        c.fake_ok("storage", "sync", "--pull-only")
        self.pg.execute("DELETE FROM _inflight")                              # ... and now it commits
        self.pg.put(late, 100, 2)
        c.fake_ok("storage", "sync", "--pull-only")
        for entry in (early, late):
            self.assertEqual(c.count("SELECT COUNT(*) FROM entries WHERE rid = '%s'" % entry["rid"]), 1, entry["text"])
        again = c.fake_ok("storage", "sync", "--pull-only").stdout
        self.assertIn("pull: 0 entries", again)

    def test_two_seals_for_one_key_are_a_conflict(self):
        a, b = self.two_clones()
        b.fake_ok("storage", "sync", "--pull-only")
        sys.path.insert(0, SKILL)
        import memory_format as mf  # pylint: disable=import-outside-toplevel
        seal = json.loads(self.pg.query("SELECT entry FROM rr_entries WHERE kind = 'task'")[0][0])
        other = mf.with_rid(dict(seal, goal="another clone's reading of the same task"))
        self.assertEqual(mf.validate(other), [])
        self.pg.put(other, 9999)
        b.fake_ok("storage", "sync", "--pull-only")
        rows = b.db().execute("SELECT key, rid_a, rid_b FROM conflicts").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(sorted(rows[0][1:]), sorted([seal["rid"], other["rid"]]))
        self.assertEqual(b.count("SELECT COUNT(*) FROM seals"), 1)      # the first seal stays, side by side

    def test_a_forged_entry_is_rejected_not_stored(self):
        a, b = self.two_clones()
        self.pg.execute("INSERT INTO rr_entries(serial, project_id, rid, key, kind, ts, author, clone_id, entry) "
                        "VALUES (9999, ?, 'r1-forged', 'k#1', 'note', 't', 'x', ?, '{\"rid\": \"r1-forged\"}')",
                        PROJECT_ID, str(uuid.uuid4()))
        out = b.fake_ok("storage", "sync", "--pull-only").stdout
        self.assertIn("1 rejected", out)
        self.assertEqual(b.count("SELECT COUNT(*) FROM entries WHERE rid = 'r1-forged'"), 0)


class TestCloseIsBounded(Case):
    def test_close_stops_at_its_time_budget_and_leaves_the_rest_pending(self):
        p = self.clone(sync={"close_timeout_s": 1})                           # M1: no overall time limit
        done = p.light_task(env={"FAKE_PG_SLEEP_CONNECT": "1.5"})
        self.assertRegex(done.stdout, r"storage: sync pending \(\d+\)")
        self.assertEqual(self.pg.query("SELECT COUNT(*) FROM rr_entries")[0][0], 0)
        self.assertEqual(p.count("SELECT COUNT(*) FROM outbox WHERE kind = 'push'"), 1)
        self.assertRegex(p.fake_ok("storage", "sync", env={"FAKE_PG_SLEEP_CONNECT": "1.5"}).stdout, r"push: [1-9]\d* rows")

    def test_close_sends_at_most_its_row_cap_and_storage_sync_sends_the_rest(self):
        p = self.clone(sync={"close_max_rows": 3})                            # M1: close sends everything
        done = p.light_task()
        self.assertRegex(done.stdout, r"storage: pushed [1-3] rows")
        self.assertRegex(done.stdout, r"storage: sync pending \(\d+\)")
        self.assertLessEqual(self.pg.query("SELECT SUM(rows) FROM rr_push_log")[0][0], 3)
        self.assertEqual(p.count("SELECT COUNT(*) FROM outbox WHERE kind = 'push'"), 1)
        self.assertRegex(p.fake_ok("storage", "sync", "--push-only").stdout, r"push: [1-9]\d* rows")
        self.assertEqual(p.count("SELECT COUNT(*) FROM outbox WHERE kind = 'push'"), 0)
        self.assertEqual(p.count("SELECT COUNT(*) FROM entries WHERE synced_at IS NULL"), 0)

    def test_the_rows_go_in_batches(self):
        p = self.clone()                                                      # M1: one execute per row
        p.light_task()
        batches = self.pg.lines(".many")
        self.assertTrue(any("INSERT INTO rr_entries" in line for line in batches), batches)
        self.assertTrue(any("INSERT INTO rr_journal" in line for line in batches), batches)

    def test_the_connection_asks_for_keepalives_and_a_tcp_user_timeout(self):
        p = self.clone()                                                      # M1: a dead peer hangs the push
        p.light_task()
        names = json.loads(self.pg.lines(".kw")[0])
        for option in ("keepalives", "keepalives_idle", "keepalives_interval", "keepalives_count", "tcp_user_timeout"):
            self.assertIn(option, names)


class TestOffline(Case):
    def test_close_exits_zero_and_prints_the_pending_line(self):
        p = self.clone()
        done = p.light_task(env={"FAKE_PG_FAIL": "connect"})
        pending = p.count("SELECT COUNT(*) FROM entries WHERE synced_at IS NULL") + 1
        self.assertIn(PENDING % pending, done.stdout.splitlines())
        self.assertEqual(p.count("SELECT COUNT(*) FROM outbox WHERE kind = 'push'"), 1)
        down = {"FAKE_PG_FAIL": "connect"}
        self.assertIn("connect (SQLSTATE 08006)", p.fake("storage", "sync", env=down).stderr)
        self.assertEqual(p.fake("storage", "sync", env=down).returncode, 3)
        self.assertIn("last error: connect", p.fake_ok("storage", "sync", "--status").stdout)
        self.assertRegex(p.fake_ok("storage", "sync").stdout, r"push: [1-9]\d* rows")
        self.assertEqual(p.count("SELECT COUNT(*) FROM outbox WHERE kind = 'push'"), 0)

    def test_the_switch_turns_the_push_at_close_off(self):
        p = self.clone()
        done = p.light_task(env={"RISKRAILS_DB_SYNC": "0"})
        self.assertEqual(self.pg.connects(), 0)
        self.assertRegex(done.stdout, r"storage: sync pending \(\d+\) — 'state.py storage sync' retries")
        self.assertEqual(self.pg.query("SELECT COUNT(*) FROM rr_entries"), [])     # no remote file was even made
        p.fake_ok("storage", "sync")
        self.assertGreater(self.pg.query("SELECT COUNT(*) FROM rr_entries")[0][0], 0)

    def test_no_dsn_means_no_network_and_a_clear_message(self):
        p = self.clone(dsn=None)
        done = p.light_task()
        self.assertEqual(self.pg.connects(), 0)
        self.assertIn("sync pending", done.stdout)
        sync = p.fake("storage", "sync")
        self.assertEqual(sync.returncode, 1)
        self.assertIn("no remote is configured", sync.stderr)
        self.assertEqual(self.pg.connects(), 0)

    def test_a_dsn_file_others_can_read_is_refused(self):
        p = self.clone()
        os.chmod(os.path.join(p.root, ".ai", "local", "storage.json"), 0o644)
        sync = p.fake("storage", "sync")
        self.assertEqual(sync.returncode, 1)
        self.assertIn("chmod 600", sync.stderr)
        self.assertEqual(self.pg.connects(), 0)

    def test_the_env_var_wins_over_the_file(self):
        p = self.clone(dsn="postgresql://file-user@file-host/db")
        p.light_task(env={"RISKRAILS_DB_URL": DSN, "FAKE_PG_FAIL": "auth"})
        self.assertIn("auth (SQLSTATE 28P01)", p.fake("storage", "sync", env={"RISKRAILS_DB_URL": DSN,
                                                                             "FAKE_PG_FAIL": "auth"}).stderr)
        self.assertIn("configured via env", p.fake_ok("storage", "sync", "--status", env={"RISKRAILS_DB_URL": DSN}).stdout)


class TestErrorClasses(Case):
    def test_each_class_prints_its_name_and_sqlstate_and_none_of_the_drivers_text(self):
        for fail, state in (("connect", "08006"), ("auth", "28P01"), ("timeout", "57014"), ("schema", "42P01")):
            with self.subTest(fail=fail):
                p = self.clone()
                done = p.fake("storage", "sync", env={"FAKE_PG_FAIL": fail})
                self.assertEqual(done.returncode, 3)
                self.assertIn("%s (SQLSTATE %s)" % (fail, state), done.stderr)
                self.assertNotIn("FAKE_DRIVER_TEXT", done.stdout + done.stderr)
                self.assertNotIn("Traceback", done.stderr)

    def test_an_exception_without_a_sqlstate_is_a_class_too(self):
        p = self.clone()
        done = p.fake("storage", "sync", env={"FAKE_PG_FAIL": "generic"})
        self.assertEqual(done.returncode, 3)
        self.assertIn("sync failed: connect", done.stderr)
        self.assertNotIn("Traceback", done.stderr)

    def test_the_driver_missing_is_psycopg_missing(self):
        p = self.clone()
        done = p.light_task(env={"FAKE_PG_BLOCK": "1"})                       # close still exits 0
        self.assertRegex(done.stdout, r"storage: sync pending \(\d+\)")
        sync = p.fake("storage", "sync", env={"FAKE_PG_BLOCK": "1"})
        self.assertEqual(sync.returncode, 3)
        self.assertIn("psycopg-missing", sync.stderr)
        self.assertEqual(p.count("SELECT COUNT(*) FROM outbox WHERE kind = 'push'"), 1)

    def test_importing_the_module_does_not_import_psycopg(self):
        code = ("import sys; sys.path.insert(0, %r); sys.modules['psycopg'] = None; import memory_remote; "
                "assert 'psycopg' not in [m for m in sys.modules if sys.modules[m] is not None]; print('ok')" % SKILL)
        done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=False)
        self.assertEqual((done.returncode, done.stdout.strip()), (0, "ok"), done.stderr)
        with open(os.path.join(SKILL, "memory_remote.py"), encoding="utf-8") as fh:
            lines = [n for n in fh.read().splitlines() if 'import_module("psycopg")' in n]
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("        return "), lines)     # inside a function, never at top


class TestTheDsnStaysOut(Case):
    def scan(self, p):
        """Every byte of the scratch project but the one file allowed to hold the DSN, plus its outputs."""
        found = []
        keep = os.path.join(p.root, ".ai", "local", "storage.json")
        for here, dirs, names in os.walk(p.tmp):
            dirs[:] = [d for d in dirs if d != ".git"]
            for name in names:
                path = os.path.join(here, name)
                if path == keep:
                    continue
                with open(path, "rb") as fh:
                    data = fh.read()
                found += [(os.path.relpath(path, p.tmp), s) for s in SECRETS if s.encode() in data]
        found += [("output", s) for text in p.outputs for s in SECRETS if s in text]
        return found

    def test_no_secret_in_any_output_journal_row_file_or_database_byte(self):
        p = self.clone()
        steps = [{"FAKE_PG_FAIL": "connect"}, {"FAKE_PG_FAIL": "auth"}, {"FAKE_PG_FAIL": "generic"},
                 {"FAKE_PG_DIE_AT": "2"}, {"FAKE_PG_BLOCK": "1"}, {}]
        p.light_task(env=steps[0])
        for env in steps[1:]:
            p.fake("storage", "sync", env=env)
        p.fake("storage", "sync", "--status")
        p.fake("storage", "show")
        p.fake("storage", "show", "--json")
        p.fake("status")
        self.assertEqual(p.count("SELECT COUNT(*) FROM outbox WHERE kind = 'push'"), 0)   # the last one pushed
        con = p.db()
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        self.assertEqual(self.scan(p), [])
        self.assertIn("fingerprint", p.fake_ok("storage", "show").stdout)

    def test_the_env_route_leaks_nothing_either(self):
        p = self.clone(dsn=None)
        p.light_task(env={"RISKRAILS_DB_URL": DSN, "FAKE_PG_FAIL": "generic"})
        p.fake("storage", "sync", env={"RISKRAILS_DB_URL": DSN})
        p.fake("storage", "sync", "--status", env={"RISKRAILS_DB_URL": DSN})
        self.assertEqual(self.scan(p), [])

    def test_status_shows_counts_and_the_last_batch_but_no_dsn(self):
        p = self.clone()
        p.light_task()
        out = p.fake_ok("storage", "sync", "--status").stdout
        self.assertIn("pending: 0 entries, 0 redactions, 0 tasks", out)
        self.assertRegex(out, r"last batch: [0-9a-f]{8} \(\d+ rows, ")
        for secret in SECRETS:
            self.assertNotIn(secret, out)


class TestOtherModes(Case):
    def test_sync_outside_db_shared_exits_nine(self):
        for mode in (dbm.DB_LOCAL, None):
            with self.subTest(mode=mode):
                p = Shared(self.pg, dsn=None, mode=mode)
                self.addCleanup(p.close)
                done = p.fake("storage", "sync")
                self.assertEqual(done.returncode, 9)
                self.assertIn("STORAGE_REFUSED", done.stderr)
                self.assertEqual(self.pg.connects(), 0)

    def test_close_in_db_local_prints_no_storage_line_and_queues_no_push(self):
        p = Shared(self.pg, dsn=None, mode=dbm.DB_LOCAL)
        self.addCleanup(p.close)
        done = p.light_task()
        self.assertNotIn("storage:", done.stdout)
        self.assertEqual(p.db().execute("SELECT kind FROM outbox").fetchall(), [("export",)])
        self.assertEqual(self.pg.connects(), 0)


if __name__ == "__main__":
    unittest.main()
