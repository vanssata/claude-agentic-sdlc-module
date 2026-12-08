#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
The History interface (spec §D7, R11, A2, M10): FileHistory over legacy
report directories answers tasks, entries, raw_journal, task_window and
risks; SqliteHistory with and without FTS5 gives byte-identical recall and
search on a few seeded file sets; a busy index falls back to files and says
so; a deleted index loses nothing.
"""
import importlib.util
import os
import random
import shutil
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import memory_harness as mh  # noqa: E402  pylint: disable=wrong-import-position
import memory_store  # noqa: E402  pylint: disable=wrong-import-position
import memory_export  # noqa: E402  pylint: disable=wrong-import-position
import rr_store  # noqa: E402  pylint: disable=wrong-import-position
import memory_config as mcfg  # noqa: E402  pylint: disable=wrong-import-position

SPEC = importlib.util.spec_from_file_location("benchmark_memory", os.path.join(mh.ROOT, "tools",
                                                                               "benchmark-memory.py"))
bench = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bench)
LEGACY = os.path.join(mh.FIXTURES, "legacy-reports")


def body(text):
    """Recall without its header's index field: the one byte that names the backend."""
    lines = text.split("\n")
    lines[0] = " · ".join(part for part in lines[0].split(" · ") if not part.startswith("index "))
    return "\n".join(lines)


class TestFileHistoryOverLegacy(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="ai-memory-store-")
        self.addCleanup(shutil.rmtree, self.root, True)
        for task in os.listdir(LEGACY):
            shutil.copytree(os.path.join(LEGACY, task), os.path.join(self.root, ".ai", "reports", task))
        self.history = memory_store.open_history(self.root)

    def test_the_interface(self):
        tasks = self.history.tasks()
        self.assertEqual(len({s["task"] for s in tasks}), 7)
        self.assertEqual(len(tasks), 8)                                    # T-2026-10-15-001 has two instances
        entries = self.history.entries("T-2026-10-28-009")
        self.assertEqual(entries[-1]["kind"], "task")
        self.assertEqual(self.history.entries("T-2026-10-15-001#1")[-1]["result"], "restarted")
        raw = self.history.raw_journal("T-2026-10-28-009")
        self.assertTrue(raw.startswith(b'{"ts": "2026-10-28T17:06:11.616Z"'))
        self.assertEqual(self.history.task_window("T-2026-10-28-009"),
                         ("2026-10-28T17:06:11.616Z", "2026-10-28T18:17:20.461Z"))
        self.assertIsNone(self.history.task_window("T-1999-01-01-001"))
        self.assertEqual(self.history.risks(), [])
        self.assertEqual(self.history.source()["legacy"], 7)

    def test_the_index_answers_the_same(self):
        index = memory_store.SqliteHistory(self.root)
        for files in (["hooks/**"], ["skills/ai-task/state.py"], ["tests/**", "bin/riskrails.js"]):
            self.assertEqual(body(index.recall(files, 1500)[0]), body(self.history.recall(files, 1500)[0]))
        self.assertEqual(index.search("review"), self.history.search("review"))


class TestDifferential(unittest.TestCase):
    """R11, A2: FileHistory, SqliteHistory, SqliteHistory without FTS5."""

    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix="ai-memory-diff-")
        os.makedirs(os.path.join(cls.root, ".ai"))
        cls.tasks = bench.generate(40, seed=21, journal_kb=1)
        bench.write_packages(cls.root, cls.tasks)
        legacy = bench.generate(4, seed=22, journal_kb=1)
        bench.write_legacy(cls.root, legacy)
        with open(os.path.join(cls.root, ".ai", "project-risks.tmp"), "w", encoding="utf-8"):
            pass
        os.makedirs(os.path.join(cls.root, ".ai", "project"))
        with open(os.path.join(cls.root, ".ai", "project", "known-risks.md"), "w", encoding="utf-8") as fh:
            fh.write("# Known risks\n\n## A risk on mod01\n\n- **Where**: `src/mod01/x.py`\n- **Status**: open\n")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.root, ignore_errors=True)

    def backends(self):
        plain = memory_store.FileHistory(self.root)
        fts = memory_store.SqliteHistory(self.root)
        os.environ["AI_MEMORY_NO_FTS"] = "1"
        try:
            nofts = memory_store.SqliteHistory(self.root)
            nofts.path = nofts.path + ".nofts"
            nofts.data()
        finally:
            del os.environ["AI_MEMORY_NO_FTS"]
        return plain, fts, nofts

    def test_seeded_file_sets_answer_the_same_on_all_three_backends(self):
        plain, fts, nofts = self.backends()
        self.assertTrue(memory_store.fts5_available())
        self.assertFalse(nofts.fts)
        pool = bench.file_pool(random.Random(21))
        rng = random.Random(5)
        for n in range(14):
            files = rng.sample(pool, rng.randint(1, 3))
            if n % 7 == 0:
                files.append("src/mod%02d/**" % rng.randint(0, 39))
            budget = rng.choice((300, 1500, 5000))
            want = body(plain.recall(files, budget)[0])
            self.assertEqual(body(fts.recall(files, budget)[0]), want, files)
            self.assertEqual(body(nofts.recall(files, budget)[0]), want, files)
        for query in ("cache", "cache loc", "guard path", "risk", "bench", "Ключ", "", "nothing-here"):
            want = plain.search(query, limit=50)
            self.assertEqual(fts.search(query, limit=50), want, query)
            self.assertEqual(nofts.search(query, limit=50), want, query)
        self.assertEqual(fts.search("", {"kind": "risk"}, limit=500), plain.search("", {"kind": "risk"}, limit=500))

    def test_a_deleted_index_is_rebuilt_to_the_same_answers(self):
        index = memory_store.SqliteHistory(self.root)
        first = index.recall(["src/mod01/**"], 1500)[0]
        os.remove(index.path)
        self.assertEqual(memory_store.SqliteHistory(self.root).recall(["src/mod01/**"], 1500)[0], first)

    def test_a_layout_mismatch_rebuilds(self):
        index = memory_store.SqliteHistory(self.root)
        index.data()
        con = sqlite3.connect(index.path)
        con.execute("PRAGMA user_version=99")
        con.commit()
        con.close()
        again = memory_store.SqliteHistory(self.root)
        self.assertEqual(len(again.all_entries()), len(index.all_entries()))


class TestFallback(unittest.TestCase):
    def test_a_busy_writer_falls_back_to_files_and_says_so(self):
        p = mh.copy_project()
        self.addCleanup(p.close)
        p.ok("memory", "enable", "--author", "dev", "--index", "sqlite", human=True)
        task, _ = p.light_task("indexed")
        header = p.ok("recall", "--files", "src/widget.py").stdout.splitlines()[0]
        self.assertTrue(header.endswith("· index sqlite"), header)
        p.light_task("second", change="x = 4\n")
        p.write(".ai/project/known-risks.md", "# Known risks\n")             # a new source: the index is behind
        con = sqlite3.connect(p.path(".ai/local/memory/index.sqlite3"), timeout=0, isolation_level=None)
        con.execute("BEGIN EXCLUSIVE")
        try:
            out = p.ok("recall", "--files", "src/widget.py", env={"AI_MEMORY_BUSY_MS": "50"}).stdout
        finally:
            con.execute("ROLLBACK")
            con.close()
        self.assertIn("index sqlite (fallback: files)", out.splitlines()[0])
        self.assertIn(task, out)
        status = p.ok("memory", "status").stdout
        self.assertIn("index: sqlite", status)
        self.assertIn("fts5: yes", status)
        rebuilt = p.ok("memory", "rebuild").stdout
        self.assertIn("index: rebuilt", rebuilt)
        self.assertEqual(mcfg.load_config(p.root).index, "sqlite")

    def test_fts5_unavailable_is_reported(self):
        p = mh.copy_project()
        self.addCleanup(p.close)
        p.ok("memory", "enable", "--index", "sqlite", human=True)
        status = p.ok("memory", "status", env={"AI_MEMORY_NO_FTS": "1"}).stdout
        self.assertIn("FTS5 unavailable in this SQLite", status)
        self.assertIn("results identical, slower", status)


class TestDbHistory(unittest.TestCase):
    """db modes (storage-modes WP6): the entries table is the record; no .ai/memory/ file is ever written."""

    def setUp(self):
        self.p = mh.copy_project()
        self.addCleanup(self.p.close)
        self.p.write(".ai/policies/storage.json", '{"schema": 1, "mode": "db-local", "project_id": "p-test"}\n')
        self.addCleanup(rr_store.close_shared)
        self.legacy = tempfile.mkdtemp(prefix="ai-memory-dbh-")
        self.addCleanup(shutil.rmtree, self.legacy, True)
        for task in os.listdir(LEGACY):
            shutil.copytree(os.path.join(LEGACY, task), os.path.join(self.legacy, ".ai", "reports", task))
        self.files = memory_store.FileHistory(self.legacy)
        self.entries = self.files.all_entries()
        self.db = memory_store.open_history(self.p.root)

    def test_open_history_picks_db_only_in_a_db_mode(self):
        self.assertIsInstance(self.db, memory_store.DbHistory)
        self.assertIsInstance(memory_store.open_history(self.legacy), memory_store.FileHistory)

    def test_append_read_idempotent_and_seals(self):
        self.assertEqual(self.db.append(self.entries), len(self.entries))
        self.assertEqual(self.db.append(self.entries), 0)                          # rids are the idempotency keys
        con = self.db.con()
        self.assertEqual(con.execute("SELECT COUNT(*) FROM entries").fetchone()[0], len(self.entries))
        self.assertEqual(con.execute("SELECT COUNT(*) FROM seals").fetchone()[0], 8)   # 7 tasks, one with 2 instances
        row = con.execute("SELECT task_id, result, seal_rid FROM seals WHERE key='T-2026-10-15-001#1'").fetchone()
        self.assertEqual(row[1:], ("restarted", self.files.entries("T-2026-10-15-001#1")[-1]["rid"]))
        self.assertEqual({r[0] for r in con.execute("SELECT origin FROM entries")}, {"local"})
        self.assertEqual([s["rid"] for s in self.db.tasks()], [s["rid"] for s in self.files.tasks()])
        self.assertEqual(self.db.entries("T-2026-10-28-009"), self.files.entries("T-2026-10-28-009"))
        self.assertEqual(self.db.task_window("T-2026-10-28-009"), self.files.task_window("T-2026-10-28-009"))
        self.assertEqual(self.db.source()["index"], "db")
        self.assertFalse(self.p.exists(".ai/memory"))
        self.assertFalse(self.p.exists(".ai/local/memory"))

    def test_recall_and_search_equal_the_files_answers(self):
        self.db.append(self.entries)
        for files in (["hooks/**"], ["skills/ai-task/state.py"], ["tests/**", "bin/riskrails.js"]):
            mine, theirs = self.db.recall(files, 1500, exclude=None), self.files.recall(files, 1500, exclude=None)
            self.assertEqual([i["rid"] for i in mine[1]["items"]], [i["rid"] for i in theirs[1]["items"]])
            self.assertTrue(mine[1]["items"])
        for query in ("review", "hook", "scope", "rev", "no-such-word"):
            self.assertEqual(self.db.search(query), self.files.search(query))

    def test_fts_narrows_when_available_and_scans_without(self):
        self.db.append(self.entries)
        if memory_store.fts5_available():
            self.assertTrue(memory_store.fts_table(self.db.con()))
            self.assertTrue(self.db.source()["fts5"])
            tokens = memory_store.mf.tokenize("review")
            narrowed = self.db.candidates(tokens, None)
            self.assertLess(len(narrowed), len(self.db.all_entries()))
            self.assertEqual(self.db.search("review"), self.files.search("review"))
        else:
            self.assertFalse(memory_store.fts_table(self.db.con()))
        os.environ["AI_MEMORY_NO_FTS"] = "1"
        try:
            other = mh.Project("q")
            self.addCleanup(other.close)
            other.write(".ai/policies/storage.json", '{"schema": 1, "mode": "db-local"}\n')
            rr_store.close_shared()
            scan = memory_store.open_history(other.root)
            scan.append(self.entries)
            self.assertFalse(memory_store.fts_table(scan.con()))
            self.assertEqual(scan.search("review"), self.files.search("review"))
        finally:
            del os.environ["AI_MEMORY_NO_FTS"]

    def test_a_second_seal_for_a_key_is_a_conflict_not_a_merge(self):
        self.db.append(self.entries)
        seal = dict(self.files.entries("T-2026-10-28-009")[-1])
        seal["goal"] = "another goal"
        other = memory_store.mf.with_rid(seal)
        self.assertEqual(self.db.append([other]), 1)
        con = self.db.con()
        self.assertEqual(con.execute("SELECT COUNT(*) FROM conflicts WHERE key='T-2026-10-28-009#1'").fetchone()[0], 1)
        self.assertEqual(con.execute("SELECT seal_rid FROM seals WHERE key='T-2026-10-28-009#1'").fetchone()[0],
                         self.files.entries("T-2026-10-28-009")[-1]["rid"])
        self.assertEqual(list(self.db.conflicts()), ["T-2026-10-28-009#1"])

    def test_packages_import_idempotently_and_export_byte_identical(self):
        header = memory_store.mf.package_header("2026-Q4", "vanssa", "aaa1", "2026-11-01T00:00:00Z")
        half = len(self.entries) // 2
        raw = {"2026-Q4.vanssa.aaa1.jsonl": memory_store.mf.render_package(header, self.entries[:half]),
               "2026-Q4.vanssa.aaa2.jsonl": memory_store.mf.render_package(
                   dict(header, batch="aaa2"), self.entries[half - 3:])}            # the second repeats three rids
        for name, data in raw.items():
            self.p.write(".ai/memory/" + name, data.decode("utf-8"))
        self.p.write(".ai/memory/2026-Q4.vanssa.bad.jsonl", "not a package\n")
        con = self.db.con()
        imported, added, problems = memory_store.import_packages(con, self.p.root)
        self.assertEqual((imported, added), (2, len(self.entries)))
        self.assertEqual({name for name, _, _ in problems}, {"2026-Q4.vanssa.bad.jsonl"})
        self.assertEqual(memory_store.import_packages(con, self.p.root)[:2], (2, 0))
        self.assertEqual({r[0] for r in con.execute("SELECT origin FROM entries")}, {"migrated"})
        self.assertEqual(memory_store.export_packages(con), raw)

    def test_pending_lists_a_closed_task_without_a_seal(self):
        self.assertEqual(self.db.pending(), [])
        con = self.db.con()
        con.execute("INSERT INTO tasks(task_id, started_at, closed_at, result) VALUES('T-2026-12-01-001', 'a', 'b', "
                    "'closed')")
        self.assertEqual(self.db.pending(), ["T-2026-12-01-001"])


class TestDbClose(unittest.TestCase):
    """A real task closed in db-local mode, then compacted from the database's own rows."""

    def test_export_to_db_seals_the_task_once_and_writes_no_file(self):
        p = mh.copy_project()
        self.addCleanup(p.close)
        p.write(".ai/policies/storage.json", '{"schema": 1, "mode": "db-local", "project_id": "p-test"}\n')
        p.write(".ai/project/known-risks.md", "# Known risks\n")
        p.commit("risks")
        task, _ = p.light_task()
        self.assertFalse(p.exists(".ai/memory"))
        con = rr_store.connect(p.root, "state")
        self.addCleanup(con.close)
        with rr_store.write_txn(con):
            lines = memory_export.export_to_db(con, p.root, {"task_id": task})
        self.assertEqual(len(lines), 1)
        self.assertIn("%s#1 (+" % task, lines[0])
        self.assertIn("in the database", lines[0])
        seal = con.execute("SELECT result, mode, goal FROM seals WHERE task_id = ?", (task,)).fetchone()
        self.assertEqual(seal, ("closed", "light", "tweak the widget"))
        count = con.execute("SELECT COUNT(*) FROM entries").fetchone()[0]
        self.assertGreater(count, 1)
        with rr_store.write_txn(con):
            again = memory_export.export_to_db(con, p.root, {"task_id": task})
        self.assertIn("(+0 entries", again[0])
        self.assertEqual(con.execute("SELECT COUNT(*) FROM entries").fetchone()[0], count)
        shown = p.ok("memory", "show", task).stdout
        self.assertIn(task, shown)
        self.assertFalse(p.exists(".ai/memory"))
        self.assertFalse(p.exists(".ai/reports"))


class TestDbHistoryOverMigratedFiles(unittest.TestCase):
    """H1: a default files project migrated to db-local keeps answering for its history and known-risks.md."""

    def setUp(self):
        self.p = mh.copy_project()
        self.addCleanup(self.p.close)
        self.addCleanup(rr_store.close_shared)
        self.first, _ = self.p.light_task("first change", "x = 2\n")
        self.second, _ = self.p.light_task("second change", "x = 3\n")
        self.p.ok("memory", "risk", "add", "--title", "stale cache", "--where", "src/widget.py", "--label", "KNOWN FACT",
                  "--what", "the cache is never dropped", "--likely", "medium", "--fix", "drop it")
        self.assertTrue(self.p.exists(".ai/project/known-risks.md"))
        self.assertIn("stale cache", self.p.ok("memory", "risks").stdout)
        self.p.ok("storage", "migrate", "--to", "db-local", "--apply", human=True)

    def test_recall_risks_and_status_after_migration(self):
        self.assertIn("stale cache", self.p.ok("memory", "risks").stdout)
        self.assertIn("first change", self.p.ok("memory", "show", self.first).stdout)
        self.assertIn(self.second, self.p.ok("memory", "search", "widget").stdout)
        status = self.p.ok("memory", "status").stdout
        self.assertNotIn(self.first, status)
        self.assertNotIn(self.second, status)
        self.assertIn("closed, not exported: none", status)


class TestMemoryFollowsTheTaskStore(unittest.TestCase):
    """M1: a task in flight finishes in the store it began in; a read never creates the database (R19)."""

    DB = ".ai/local/riskrails.sqlite3"
    RISK = ("memory", "risk", "add", "--where", "src/widget.py", "--label", "KNOWN FACT", "--what", "found mid-task",
            "--likely", "medium", "--fix", "none", "--title")

    def setUp(self):
        self.p = mh.copy_project()
        self.addCleanup(self.p.close)
        self.addCleanup(rr_store.close_shared)

    def flip(self, mode):
        self.p.write(".ai/policies/storage.json", '{"schema": 1, "mode": "%s", "project_id": "p-test"}\n' % mode)

    def reads(self):
        for args in (("recall", "--files", "src/widget.py"), ("memory", "risks"), ("memory", "status"),
                     ("memory", "search", "widget")):
            self.p.ok(*args)
            self.assertFalse(self.p.exists(self.DB), "%s created the database" % " ".join(args))

    def test_files_task_then_db_mode_keeps_the_files_register(self):
        self.p.start("a files task")
        self.flip("db-local")
        self.p.ok(*self.RISK, "late risk")
        self.assertIn("late risk", self.p.read(".ai/project/known-risks.md"))
        self.reads()

    def test_a_memory_read_in_db_mode_never_creates_the_database(self):
        """memory's own choice; state.py's entry (read_session -> task_db) is the state layer's, not memory's."""
        self.flip("db-local")
        self.assertFalse(memory_store.db_store(self.p.root, read=True))
        self.assertIsInstance(memory_store.open_history(self.p.root, read=True), memory_store.FileHistory)
        self.assertFalse(self.p.exists(self.DB))
        self.assertTrue(memory_store.db_store(self.p.root))

    def test_db_task_then_files_mode_keeps_the_database(self):
        self.flip("db-local")
        self.p.ok("start", "--goal", "a db task", "--workflow", "feature", "--files", "src/widget.py",
                  "--tests", "tests/test_widget.py", *mh.ZERO)
        self.flip("files-local")
        self.p.ok(*self.RISK, "db risk")
        self.assertFalse(self.p.exists(".ai/project/known-risks.md"))
        con = sqlite3.connect(self.p.path(self.DB))
        self.addCleanup(con.close)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM journal WHERE CAST(line AS TEXT) LIKE '%db risk%'")
                         .fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
