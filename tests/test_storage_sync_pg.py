#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
The same push and pull as tests/test_storage_sync.py, against a real PostgreSQL and the real psycopg
(docs/sdlc/specs/storage-modes.md Design 8). Skipped unless RISKRAILS_TEST_PG_URL names a database the test may
create rr_* tables in; psycopg must be installed. Each run uses a fresh project_id and deletes its rows at the
end; the URL is passed to state.py through RISKRAILS_DB_URL and is never printed.
"""
import importlib
import json
import os
import sys
import unittest
import uuid

import test_storage_db_mode as dbm

URL = os.environ.get("RISKRAILS_TEST_PG_URL", "").strip()
try:
    psycopg = importlib.import_module("psycopg")      # by name: tests/test_imports.py allows the stdlib only
except ImportError:
    psycopg = None

TABLES = ("rr_entries", "rr_redactions", "rr_task_docs", "rr_journal", "rr_push_log")


@unittest.skipUnless(URL and psycopg, "RISKRAILS_TEST_PG_URL and psycopg are needed for a real Postgres")
class TestRealPostgres(unittest.TestCase):
    def setUp(self):
        self.project_id = str(uuid.uuid4())
        self.addCleanup(self.cleanup)

    def cleanup(self):
        with psycopg.connect(URL) as conn:
            for table in TABLES:
                conn.execute("DELETE FROM %s WHERE project_id = %%s::uuid" % table, (self.project_id,))

    def clone(self):
        project = dbm.Project({"schema": 1, "mode": "db-shared", "project_id": self.project_id})
        self.addCleanup(project.close)
        project.env["RISKRAILS_DB_URL"] = URL
        return project

    def remote(self, sql, *params):
        with psycopg.connect(URL) as conn:
            return conn.execute(sql, params).fetchall()

    def test_push_pull_and_idempotency(self):
        a, b = self.clone(), self.clone()
        done = a.light_task()
        self.assertIn("storage: pushed", done.stdout)
        entries = self.remote("SELECT count(*) FROM rr_entries WHERE project_id = %s::uuid", self.project_id)[0][0]
        self.assertGreater(entries, 0)
        self.assertEqual(self.remote("SELECT count(*) FROM rr_push_log WHERE project_id = %s::uuid", self.project_id)[0][0], 1)
        self.assertIn("push: 0 rows", a.ok("storage", "sync", "--push-only").stdout)
        self.assertIn("pull: %d entries" % entries, b.ok("storage", "sync", "--pull-only").stdout)
        self.assertIn("pull: 0 entries", b.ok("storage", "sync", "--pull-only").stdout)
        self.assertIn("push: 0 rows", b.ok("storage", "sync", "--push-only").stdout)

    def entry(self, **changes):
        """A valid entry of the project's pushed record, changed."""
        sys.path.insert(0, dbm.SKILL)
        mf = importlib.import_module("memory_format")
        base = self.remote("SELECT entry FROM rr_entries WHERE project_id = %s::uuid AND kind = 'note' LIMIT 1",
                           self.project_id)[0][0]
        base = json.loads(base) if isinstance(base, str) else base
        return mf.with_rid(dict(base, **changes))

    INSERT_ENTRY = ("INSERT INTO rr_entries(project_id, rid, key, kind, ts, author, clone_id, entry)"
                    " VALUES (%s::uuid, %s, %s, 'note', %s, 'carol', %s::uuid, %s::jsonb)")

    def params(self, entry):
        return (self.project_id, entry["rid"], "%s#%s" % (entry["task"], entry["inst"]), entry["ts"],
                str(uuid.uuid4()), json.dumps(entry))

    def test_a_row_that_commits_late_is_still_pulled(self):
        a, c = self.clone(), self.clone()                    # H1: the serial is given at insert, not at commit
        a.light_task()
        late, early = self.entry(text="inserted first, committed last"), self.entry(text="committed first")
        slow = psycopg.connect(URL)
        try:
            slow.execute(self.INSERT_ENTRY, self.params(late))               # holds the lower serial, uncommitted
            with psycopg.connect(URL) as fast:
                fast.execute(self.INSERT_ENTRY, self.params(early))          # the higher serial, committed
            c.ok("storage", "sync", "--pull-only")
            slow.commit()
        finally:
            slow.close()
        c.ok("storage", "sync", "--pull-only")
        for entry in (early, late):
            self.assertEqual(c.db().execute("SELECT COUNT(*) FROM entries WHERE rid = ?", (entry["rid"],)).fetchone()[0],
                             1, entry["text"])
        self.assertIn("pull: 0 entries", c.ok("storage", "sync", "--pull-only").stdout)

    def test_a_tombstone_without_its_redaction_entry_deletes_nothing(self):
        a, b = self.clone(), self.clone()                    # M2: any row in rr_redactions used to delete
        a.light_task()
        b.ok("storage", "sync", "--pull-only")
        old = self.remote("SELECT rid FROM rr_entries WHERE project_id = %s::uuid AND kind = 'note' LIMIT 1",
                          self.project_id)[0][0]
        with psycopg.connect(URL) as conn:
            conn.execute("INSERT INTO rr_redactions(project_id, old_rid, new_rid, field, why, by, at)"
                         " VALUES (%s::uuid, %s, %s, 'text', 'x', 'x', 'x')", (self.project_id, old, "r1-" + "0" * 24))
        out = b.ok("storage", "sync", "--pull-only").stdout
        self.assertIn("0 tombstones applied, 1 rejected", out)
        self.assertEqual(b.db().execute("SELECT COUNT(*) FROM entries WHERE rid = ?", (old,)).fetchone()[0], 1)

    def test_close_sends_at_most_its_row_cap(self):
        p = self.clone()                                     # M1: what close sends is capped, the rest stays pending
        p.write(".ai/local/storage.json", json.dumps({"schema": 1, "sync": {"at_close": True, "close_max_rows": 3}}))
        os.chmod(os.path.join(p.root, ".ai", "local", "storage.json"), 0o600)
        done = p.light_task()
        self.assertRegex(done.stdout, r"storage: sync pending \(\d+\)")
        self.assertLessEqual(self.remote("SELECT coalesce(sum(rows), 0) FROM rr_push_log WHERE project_id = %s::uuid",
                                         self.project_id)[0][0], 3)
        self.assertRegex(p.ok("storage", "sync", "--push-only").stdout, r"push: [1-9]\d* rows")

    def test_a_wrong_password_is_a_class_and_not_the_drivers_text(self):
        p = self.clone()
        p.env["RISKRAILS_DB_URL"] = "postgresql://nobody_zq7:wrong_pw_zq7@127.0.0.1:1/none?connect_timeout=1"
        done = p.state("storage", "sync")
        self.assertEqual(done.returncode, 3)
        self.assertRegex(done.stderr, r"sync failed: (connect|auth|timeout)")
        for secret in ("nobody_zq7", "wrong_pw_zq7"):
            self.assertNotIn(secret, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
