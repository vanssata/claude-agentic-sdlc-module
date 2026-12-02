#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
rr_store, the storage core of the storage modes (docs/sdlc/specs/storage-modes.md, WP1): the mode
from storage.json, the schema and the connection per role, hot slots, the re-entrant write
transaction, the append-only journal and consent ledger with its hash chain (R18), documents and
logs, the managed .gitignore block per mode (R15), concurrent writers, and the hook-read cost
(R9) — the module loaded by path under `python3 -I -S`, as a hook loads it.
"""
import importlib.util
import json
import os
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODULE = os.path.join(ROOT, "skills", "ai-task", "rr_store.py")
SPEC = importlib.util.spec_from_file_location("rr_store", MODULE)
store = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(store)
FACTOR = float(os.environ.get("AI_TIMED_FACTOR") or 1)


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="rr-store-")
        self.addCleanup(shutil.rmtree, self.root, True)

    def con(self, role="state"):
        con = store.connect(self.root, role)
        self.addCleanup(con.close)
        return con

    def write_mode(self, data):
        path = os.path.join(self.root, store.MODE_REL)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(data if isinstance(data, str) else json.dumps(data))


class TestMode(StoreCase):
    def test_no_file_is_the_default_mode_with_todays_behaviour(self):
        got = store.mode(self.root)
        self.assertEqual((got["mode"], got["explicit"], got["store"], got["git"], got["remote"], got["problem"]),
                         ("default", False, "files", "light", False, None))

    def test_every_explicit_mode_maps_to_its_store_and_git_class(self):
        want = {"files-local": ("files", "local", False), "files-shared-light": ("files", "light", False),
                "files-shared-full": ("files", "full", False), "db-local": ("db", "local", False),
                "db-shared": ("db", "light", True)}
        self.assertEqual(set(want), set(store.MODES))
        for name, (st, git, remote) in want.items():
            self.write_mode({"schema": 1, "mode": name, "project_id": "p-1"})
            got = store.mode(self.root)
            self.assertEqual((got["mode"], got["explicit"], got["store"], got["git"], got["remote"],
                              got["project_id"], got["problem"]), (name, True, st, git, remote, "p-1", None))

    def test_a_garbled_or_unknown_mode_is_the_default_and_says_why(self):
        for data, needle in (("{not json", "unreadable"), ({"mode": "cloud"}, "unknown mode"), ("[1]", "not an object")):
            self.write_mode(data)
            got = store.mode(self.root)
            self.assertEqual((got["mode"], got["store"]), ("default", "files"), data)
            self.assertIn(needle, got["problem"])

    def test_mode_never_raises_and_keeps_only_a_string_project_id(self):
        """L6: a pathologically deep file is a problem, not an exception; project_id is a str or None."""
        self.write_mode("[" * 100000)
        got = store.mode(self.root)
        self.assertEqual(got["mode"], "default")
        self.assertIn("unreadable", got["problem"])
        self.write_mode({"mode": "db-local", "project_id": {"x": 1}})
        self.assertIsNone(store.mode(self.root)["project_id"])


class TestConnect(StoreCase):
    def test_the_state_role_creates_the_schema_in_wal(self):
        self.assertFalse(store.has_db(self.root))
        con = self.con()
        self.assertTrue(store.has_db(self.root))
        self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], store.SCHEMA)
        self.assertEqual(con.execute("PRAGMA journal_mode").fetchone()[0], "wal")
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.assertLessEqual({"meta", "hot", "consent", "tasks", "journal", "docs", "logs", "entries", "seals",
                              "entry_files", "conflicts", "redactions", "outbox", "sync_state", "migrations",
                              "migration_items"}, tables)
        meta = dict(con.execute("SELECT key, value FROM meta"))
        self.assertEqual(len(meta["clone_id"]), 36)
        self.assertEqual(store.quick_check(con), [])

    def test_a_second_connection_keeps_the_schema(self):
        clone = dict(self.con().execute("SELECT key, value FROM meta"))["clone_id"]
        self.assertEqual(dict(self.con().execute("SELECT key, value FROM meta"))["clone_id"], clone)

    def test_hook_roles_never_create_the_database(self):
        for role in ("hook-read", "hook-write"):
            with self.assertRaises(store.StoreError) as cm:
                store.connect(self.root, role)
            self.assertEqual(cm.exception.code, 3)
        self.assertFalse(os.path.exists(os.path.join(self.root, ".ai")))

    def test_the_files_are_private_to_the_owner(self):
        con = self.con()
        with store.write_txn(con):
            store.hot_put(con, "session", b'{"last_prompt": "x"}')
        con.close()
        again = self.con()
        with store.write_txn(again):
            store.hot_put(again, "handoff", b"h")
        local = os.path.join(self.root, ".ai", "local")
        self.assertEqual(os.stat(local).st_mode & 0o777, 0o700)
        names = [n for n in os.listdir(local) if n.startswith("riskrails.sqlite3")]
        self.assertIn("riskrails.sqlite3", names)
        self.assertIn("riskrails.sqlite3-wal", names)
        for name in names:
            self.assertEqual(os.stat(os.path.join(local, name)).st_mode & 0o777, 0o600, name)

    def test_an_existing_local_directory_keeps_its_mode(self):
        local = os.path.join(self.root, ".ai", "local")
        os.makedirs(local)
        os.chmod(local, 0o755)
        self.con()
        self.assertEqual(os.stat(local).st_mode & 0o777, 0o755)

    def test_a_hook_reader_cannot_write(self):
        store.hot_put(self.con(), "state", b"{}")
        reader = self.con("hook-read")
        self.assertEqual(store.hot_get(reader, "state"), b"{}")
        with self.assertRaises(sqlite3.Error):
            store.hot_put(reader, "state", b"{}")

    def test_a_foreign_schema_is_refused(self):
        self.con().execute("PRAGMA user_version=99")
        for role in ("state", "hook-read"):
            with self.assertRaises(store.StoreError) as cm:
                store.connect(self.root, role)
            self.assertEqual(cm.exception.code, 9)

    def test_a_root_with_uri_characters_still_reads(self):
        """M1: '#', '?' and '%' in the project root are part of the path, not URI syntax."""
        root = tempfile.mkdtemp(prefix="rr #store?%41-")
        self.addCleanup(shutil.rmtree, root, True)
        con = store.connect(root, "state")
        store.hot_put(con, "state", b"{}")
        con.close()
        reader = store.connect(root, "hook-read")
        self.assertEqual(store.hot_get(reader, "state"), b"{}")
        reader.close()

    def test_a_refused_create_leaves_no_file(self):
        """M2: where WAL cannot be switched on, nothing is left behind for has_db to find."""
        real = store._wal  # pylint: disable=protected-access
        store._wal = lambda con, sqlite3, busy: "delete"  # pylint: disable=protected-access
        self.addCleanup(setattr, store, "_wal", real)
        with self.assertRaises(store.StoreError) as cm:
            store.connect(self.root, "state")
        self.assertEqual(cm.exception.code, 9)
        self.assertFalse(store.has_db(self.root))

    def test_a_hook_meeting_an_uncreated_file_may_retry(self):
        """M2: a 0-byte or half-created file is 'not yet', code 3, never the schema refusal."""
        path = store.db_path(self.root)
        os.makedirs(os.path.dirname(path))
        with open(path, "wb"):
            pass
        for role in ("hook-read", "hook-write"):
            with self.assertRaises(store.StoreError) as cm:
                store.connect(self.root, role)
            self.assertEqual(cm.exception.code, 3, role)

    def test_one_connection_class_for_every_connect(self):
        """L7: no class is built per call."""
        self.assertIs(type(self.con()), type(self.con("hook-read")))

    def test_an_unknown_role_is_a_programming_error(self):
        with self.assertRaises(ValueError):
            store.connect(self.root, "admin")


class TestHotAndTxn(StoreCase):
    def test_put_get_rev_and_delete(self):
        con = self.con()
        self.assertIsNone(store.hot_get(con, "state"))
        self.assertEqual(store.hot_put(con, "state", '{"a": 1}', task_id="T-1", step_id="s1", open_decisions=2), 1)
        self.assertEqual(store.hot_put(con, "state", b'{"a": 2}', task_id="T-1", step_id="s2"), 2)
        self.assertEqual(store.hot_row(con, "state"), (b'{"a": 2}', 2, "T-1", "s2", 0))
        store.hot_del(con, "state")
        self.assertIsNone(store.hot_row(con, "state"))

    def test_expect_rev_refuses_a_lost_update(self):
        con = self.con()
        store.hot_put(con, "decision", b"1", expect_rev=0)
        with self.assertRaises(store.StoreError):
            store.hot_put(con, "decision", b"2", expect_rev=0)
        self.assertEqual(store.hot_put(con, "decision", b"2", expect_rev=1), 2)

    def test_an_unknown_slot_is_refused(self):
        with self.assertRaises(ValueError):
            store.hot_put(self.con(), "consent", b"x")

    def test_nested_transactions_commit_once_and_roll_back_together(self):
        con = self.con()
        with store.write_txn(con):
            store.hot_put(con, "state", b"inner")
            store.journal_append(con, "T-1", b'{"event": "start"}')
            self.assertEqual(con.depth, 1)
        self.assertEqual((con.depth, con.in_transaction), (0, False))
        with self.assertRaises(RuntimeError):
            with store.write_txn(con):
                store.hot_put(con, "state", b"lost")
                store.journal_append(con, "T-1", b'{"event": "lost"}')
                raise RuntimeError("boom")
        self.assertEqual((con.depth, con.in_transaction), (0, False))
        self.assertEqual(store.hot_get(con, "state"), b"inner")
        self.assertEqual(store.journal_lines(con, "T-1"), [b'{"event": "start"}'])


class FailingCommit:
    """A connection whose COMMIT fails, as on a full disk."""
    depth = 0

    def __init__(self):
        self.calls = []

    def execute(self, sql):
        self.calls.append(sql)
        if sql == "COMMIT":
            raise sqlite3.OperationalError("disk I/O error")


class TestTxnFailure(unittest.TestCase):
    def test_a_failed_commit_rolls_back_and_raises_the_commit_error(self):
        """L2: the transaction does not stay open after a COMMIT that raised."""
        con = FailingCommit()
        with self.assertRaises(sqlite3.OperationalError) as cm:
            with store.write_txn(con):
                pass
        self.assertIn("disk I/O", str(cm.exception))
        self.assertEqual(con.calls, ["BEGIN IMMEDIATE", "COMMIT", "ROLLBACK"])
        self.assertEqual(con.depth, 0)


class TestAppendOnly(StoreCase):
    def test_journal_lines_number_per_task_and_keep_their_bytes(self):
        con = self.con()
        lines = [json.dumps({"ts": "2026-12-02T10:00:0%dZ" % i, "event": "step"}).encode() for i in range(3)]
        self.assertEqual([store.journal_append(con, "T-1", line) for line in lines], [1, 2, 3])
        self.assertEqual(store.journal_append(con, "T-2", b"not json"), 1)
        self.assertEqual(store.journal_lines(con, "T-1"), lines)
        self.assertEqual(con.execute("SELECT ts, event FROM journal WHERE task_id = 'T-1' AND seq = 2").fetchone(),
                         ("2026-12-02T10:00:01Z", "step"))
        self.assertEqual(con.execute("SELECT event FROM journal WHERE task_id = 'T-2'").fetchone()[0], "line")

    def test_journal_and_consent_refuse_update_and_delete(self):
        con = self.con()
        store.journal_append(con, "T-1", b"{}")
        store.consent_append(con, b"{}")
        for stmt in ("UPDATE journal SET line = x'00'", "DELETE FROM journal",
                     "UPDATE consent SET line = x'00'", "DELETE FROM consent"):
            with self.assertRaises(sqlite3.IntegrityError, msg=stmt) as cm:
                con.execute(stmt)
            self.assertIn("append-only", str(cm.exception))

    def test_delete_is_allowed_only_in_maintenance(self):
        con = self.con()
        store.journal_append(con, "T-1", b"{}")
        con.execute("INSERT INTO meta(key, value) VALUES ('maintenance', 'migrate')")
        con.execute("DELETE FROM journal")
        self.assertEqual(store.journal_lines(con, "T-1"), [])

    def test_consent_is_hash_chained_and_a_tampered_line_is_found(self):
        con = self.con()
        lines = [json.dumps({"type": t, "n": i}).encode() for i, t in enumerate(("pick", "use", "pick"))]
        self.assertEqual([store.consent_append(con, line) for line in lines], [1, 2, 3])
        self.assertEqual(store.consent_lines(con), lines)
        self.assertEqual(store.consent_lines(con, since=2), lines[2:])
        self.assertEqual(store.consent_verify(con), [])
        self.assertEqual([r[0] for r in con.execute("SELECT type FROM consent ORDER BY seq")], ["pick", "use", "pick"])
        self.assertEqual(con.execute("SELECT prev FROM consent WHERE seq = 1").fetchone()[0], store.GENESIS)
        con.execute("DROP TRIGGER consent_no_update")      # someone with file access, inside the threat model
        con.execute("UPDATE consent SET line = ? WHERE seq = 2", (b'{"type": "pick", "n": 9}',))
        self.assertEqual(store.consent_verify(con), [2])

    def test_consent_append_leaves_synchronous_normal(self):
        con = self.con()
        store.consent_append(con, b"{}")
        self.assertEqual(con.execute("PRAGMA synchronous").fetchone()[0], 1)


class TestDocsLogsBlock(StoreCase):
    def test_documents_round_trip_with_their_sha(self):
        con = self.con()
        store.doc_put(con, "T-1", "task.md", "# Task\n")
        store.doc_put(con, "T-1", "task.md", "# Task\nv2\n")
        self.assertEqual(store.doc_get(con, "T-1", "task.md"), b"# Task\nv2\n")
        self.assertIsNone(store.doc_get(con, "T-1", "missing.md"))
        self.assertEqual(len(con.execute("SELECT sha256 FROM docs").fetchone()[0]), 64)

    def test_logs_compress_above_the_raw_limit_and_round_trip(self):
        con = self.con()
        small, big = b"ok\n", b"line of test output\n" * 2000
        store.log_put(con, "T-1", "suite-1", small)
        store.log_put(con, "T-1", "suite-2", big, truncated=True)
        self.assertEqual((store.log_get(con, "T-1", "suite-1"), store.log_get(con, "T-1", "suite-2")), (small, big))
        rows = dict((r[0], r[1:]) for r in con.execute("SELECT name, codec, bytes, truncated, length(body) FROM logs"))
        self.assertEqual(rows["suite-1"][:3], ("raw", 3, 0))
        self.assertEqual(rows["suite-2"][:3], ("zlib", len(big), 1))
        self.assertLess(rows["suite-2"][3], len(big) // 10)
        self.assertIsNone(store.log_get(con, "T-1", "none"))

    def test_gitignore_block_per_mode(self):
        self.assertEqual(store.gitignore_block("default"), [])
        lines = {m: store.gitignore_block(m)[1:-1] for m in store.MODES}
        self.assertEqual(lines["files-local"], ["docs/sdlc/intent/*.questions.md", ".ai/state/logs/"])
        self.assertEqual(lines["db-local"], lines["files-local"])
        self.assertEqual(lines["files-shared-light"], [".ai/state/logs/"])
        self.assertEqual(lines["db-shared"], [".ai/state/logs/"])
        self.assertEqual(lines["files-shared-full"], [".ai/state/logs/", "!.ai/memory/", "!.ai/reports/"])
        for name in store.MODES:
            block = store.gitignore_block(name)
            self.assertTrue(block[0].startswith("# riskrails storage %s " % name))
            self.assertEqual(block[-1], "# end riskrails storage")
        with self.assertRaises(ValueError):
            store.gitignore_block("cloud")


WRITER = """
import importlib.util, sys
spec = importlib.util.spec_from_file_location("rr_store", sys.argv[1])
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
con = m.connect(sys.argv[2], "state")
for i in range(int(sys.argv[4])):
    m.journal_append(con, "T-1", ("%s-%d" % (sys.argv[3], i)).encode())
    m.consent_append(con, ("%s-%d" % (sys.argv[3], i)).encode())
con.close()
"""


class TestConcurrency(StoreCase):
    def test_eight_writers_lose_no_line_and_keep_the_chain(self):
        # eight writers at once is the point, so no `with` that would wait for each in turn; a slow
        # disk gets a long busy budget, and a hung writer is killed, not orphaned (L1)
        env = dict(os.environ, AI_STORAGE_BUSY_MS="30000")
        procs = [subprocess.Popen(  # pylint: disable=consider-using-with
            [sys.executable, "-I", "-S", "-c", WRITER, MODULE, self.root, "w%d" % n, "25"], env=env)
            for n in range(8)]
        for proc in procs:
            self.addCleanup(proc.kill)
        self.assertEqual([p.wait(timeout=120) for p in procs], [0] * 8)
        con = self.con()
        lines = store.journal_lines(con, "T-1")
        self.assertEqual(len(lines), 200)
        self.assertEqual(len(set(lines)), 200)
        self.assertEqual([r[0] for r in con.execute("SELECT seq FROM journal ORDER BY seq")], list(range(1, 201)))
        self.assertEqual(len(store.consent_lines(con)), 200)
        self.assertEqual(store.consent_verify(con), [])


PROBE = """
import json, os, time, importlib.util
spec = importlib.util.spec_from_file_location("rr_store", %r)
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
root = %r
if m.has_db(root):
    con = m.connect(root, "hook-read"); m.hot_row(con, "state"); con.close()
"""
BASE = "import json, os, time, importlib.util"


class TestTimed(StoreCase):
    def median_ms(self, code, runs=25):
        times = []
        for _ in range(runs):
            t0 = time.perf_counter()
            subprocess.run([sys.executable, "-I", "-S", "-c", code], check=True)
            times.append((time.perf_counter() - t0) * 1000)
        return statistics.median(times)

    def test_a_hook_read_costs_little_over_the_interpreter(self):
        """The measured cost a DB-mode hook pays to load rr_store by path and read one hot slot, over
        an interpreter that already loads what every hook loads (docs/storage.md): 1.5–3 ms here."""
        store.hot_put(self.con(), "state", b'{"step": "s1"}' * 200, step_id="s1", open_decisions=1)
        overhead = self.median_ms(PROBE % (MODULE, self.root)) - self.median_ms(BASE)
        with self.subTest("hook read overhead %.1f ms" % overhead):
            self.assertLess(overhead, 8 * FACTOR)

    def test_reading_and_writing_in_process_are_sub_millisecond(self):
        con = self.con()
        store.hot_put(con, "state", b"{}")
        t0 = time.perf_counter()
        for _ in range(100):
            reader = store.connect(self.root, "hook-read")
            store.hot_row(reader, "state")
            reader.close()
        per_read = (time.perf_counter() - t0) * 10
        self.assertLess(per_read, 2 * FACTOR, "%.2f ms per connect+read" % per_read)


if __name__ == "__main__":
    unittest.main()
