#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
Cleanup, restore, redact and pack (spec §D4, §D6, §D13, R8, R16, R20, R21,
R22, A9 B6, A10): cleanup ships off and runs only on the R22 conditions; it
moves, never deletes; a fresh clone shows every task from packages alone;
restore brings a directory back, or a marked reconstruction; a redaction is
the one change V2 accepts; pack keeps the rid set; all of them but restore
are the human's.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import memory_harness as mh  # noqa: E402  pylint: disable=wrong-import-position
import memory_format as mf  # noqa: E402  pylint: disable=wrong-import-position
import memory_config as mcfg  # noqa: E402  pylint: disable=wrong-import-position
import memory_compact as mc  # noqa: E402  pylint: disable=wrong-import-position
import memory_export as mexp  # noqa: E402  pylint: disable=wrong-import-position

USAGE = os.path.join(mh.ROOT, "skills", "usage-report", "usage-report.py")


def package_entries(p):
    out = []
    for name in sorted(os.listdir(p.path(".ai/memory"))):
        _, entries, errors = mf.parse_package(p.read(".ai/memory/" + name, binary=True), name)
        assert not errors, errors
        out += entries
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self.p = mh.copy_project()
        self.addCleanup(self.p.close)
        self.p.ok("memory", "enable", "--author", "dev", human=True)
        self.task, _ = self.p.rich_task("decide the key")
        self.p.commit("one task")

    def cleanup_on(self):
        self.p.memory_json(cleanup=True)

    def usage(self, root, task):
        tmp = tempfile.mkdtemp()
        self.addCleanup(lambda: subprocess.run(["rm", "-rf", tmp], check=False))
        return subprocess.run([sys.executable, "-I", USAGE, "--task", task, "--project", root], capture_output=True,
                              text=True, check=False, env=mh.clean_env({"HOME": tmp})).stdout


class TestCleanup(Base):
    def test_refusals(self):
        human = ("memory", "cleanup", "--all", "--confirm-delete", "dev")
        self.assertEqual(self.p.run(*human).returncode, 5)
        done = self.p.run(*human, human=True)
        self.assertEqual(done.returncode, 2)
        self.assertIn("cleanup is off", done.stderr)
        self.cleanup_on()
        self.assertEqual(self.p.run("memory", "cleanup", "--all", "--confirm-delete", "x", human=True).returncode, 2)
        self.assertEqual(self.p.run("memory", "cleanup", "--all", human=True).returncode, 2)

    def test_cleanup_moves_and_show_is_unchanged(self):
        before = self.p.ok("memory", "show", self.task).stdout
        window = self.usage(self.p.root, self.task)
        self.cleanup_on()
        out = self.p.ok("memory", "cleanup", "--all", "--confirm-delete", "dev", human=True).stdout
        self.assertIn(".ai/reports/%s → .ai/state/logs/%s/report" % (self.task, self.task), out)
        self.assertFalse(self.p.exists(".ai/reports/" + self.task))
        self.assertTrue(self.p.exists(".ai/state/logs/%s/report/events.jsonl" % self.task))
        self.assertEqual(self.p.ok("memory", "show", self.task).stdout, before)              # R21
        self.assertEqual(self.usage(self.p.root, self.task).splitlines()[0], window.splitlines()[0])  # R20
        self.p.commit("cleaned up")
        self.assertEqual(self.p.run("memory", "verify", "--fresh-clone").returncode, 0)

    def test_a_record_that_misses_a_line_blocks_cleanup(self):
        with open(self.p.path(".ai/reports/%s/events.jsonl" % self.task), "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": "2026-10-28T23:00:00.000Z", "task": self.task, "event": "note",
                                 "actor": "agent", "runtime": "claude", "stage": "done", "detail": "late",
                                 "data": {"kind": "decision", "text": "late"}}) + "\n")
        self.cleanup_on()
        done = self.p.run("memory", "cleanup", "--all", "--confirm-delete", "dev", human=True)
        self.assertEqual(done.returncode, 1)
        self.assertIn("V5", done.stderr)
        self.assertTrue(self.p.exists(".ai/reports/" + self.task))

    def test_across_filesystems_copy_verify_remove(self):
        self.cleanup_on()
        self.p.ok("memory", "cleanup", self.task, "--confirm-delete", "dev", human=True,
                  env={"AI_MEMORY_FORCE_EXDEV": "1"})
        self.assertFalse(self.p.exists(".ai/reports/" + self.task))
        self.assertTrue(self.p.exists(".ai/state/logs/%s/report/task.md" % self.task))

    def test_close_cleans_up_its_own_task_and_b6_crash_deletes_nothing(self):
        self.cleanup_on()
        self.p.commit("cleanup on")
        task = self.p.start("second", files="src/widget.py")
        self.p.write("src/widget.py", "x = 11\n")
        self.p.ok("verify", "--scope", "all")
        done = self.p.run("close", env={"AI_MEMORY_CRASH_AT": "B6"})
        self.assertEqual(done.returncode, 70)
        self.assertTrue(self.p.exists(".ai/reports/%s/events.jsonl" % task))           # not deleted early
        self.assertIn(task, {e["task"] for e in package_entries(self.p)})
        self.p.ok("memory", "cleanup", task, "--confirm-delete", "dev", human=True)
        self.assertFalse(self.p.exists(".ai/reports/" + task))
        third = self.p.start("third", files="src/widget.py")
        self.p.write("src/widget.py", "x = 12\n")
        self.p.ok("verify", "--scope", "all")
        out = self.p.ok("close").stdout
        self.assertIn("cleanup: .ai/reports/%s → .ai/state/logs/%s/report" % (third, third), out)


class TestRestore(Base):
    def test_restore_from_the_raw_store(self):
        self.cleanup_on()
        self.p.ok("memory", "cleanup", "--all", "--confirm-delete", "dev", human=True)
        out = self.p.ok("memory", "restore", self.task).stdout
        self.assertIn("restored from .ai/state/logs/%s/report" % self.task, out)
        self.assertTrue(self.p.exists(".ai/reports/%s/events.jsonl" % self.task))

    def test_restore_from_the_record_in_a_clone_without_raw_files(self):
        self.cleanup_on()
        self.p.ok("memory", "cleanup", "--all", "--confirm-delete", "dev", human=True)
        self.p.commit("cleaned")
        q = mh.Project("clone", tmp=self.p.tmp, clone_of=self.p.root)
        self.assertIn("(no journal: the window is the record's seal for %s)" % self.task,
                      self.usage(q.root, self.task))                                # R20 in a clone
        out = q.ok("memory", "restore", "--all").stdout
        self.assertIn("%s restored from record" % self.task, out)
        md = q.read(".ai/reports/%s/task.md" % self.task)
        self.assertTrue(md.startswith("<!-- restored from record "))
        events = [json.loads(line) for line in q.read(".ai/reports/%s/events.jsonl" % self.task).splitlines()]
        self.assertTrue(all(e["data"]["restored"] for e in events))
        self.assertEqual({e["actor"] for e in events} - {"agent", "human", "hook", "migration", "unknown"}, set())


class TestRedact(Base):
    def test_redaction_is_the_humans_and_v2_accepts_it(self):
        note = [e for e in package_entries(self.p) if e["kind"] == "note"][0]
        self.assertEqual(self.p.run("memory", "redact", note["rid"], "--field", "text", "--why", "a secret")
                         .returncode, 5)
        old = self.p.git("rev-parse", "HEAD").stdout.strip()
        out = self.p.ok("memory", "redact", note["rid"], "--field", "text", "--why", "a secret", human=True).stdout
        self.assertIn("redacted: text", out)
        entries = package_entries(self.p)
        self.assertNotIn(note["rid"], {e["rid"] for e in entries})
        rewritten = [e for e in entries if e["kind"] == "note" and e["text"] == "[redacted]"]
        self.assertEqual(len(rewritten), 1)
        redaction = [e for e in entries if e["kind"] == "redaction"][0]
        self.assertEqual((redaction["target"], redaction["field"], redaction["why"]), (note["rid"], "text",
                                                                                      "a secret"))
        self.assertEqual(self.p.ok("memory", "verify").stdout.splitlines()[-1], "memory verify: ok")
        new = self.p.commit("redacted")
        done = mh.hook_run(self.p.root, "--range", "%s..%s" % (old, new))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.p.run("memory", "redact", note["rid"], "--field", "text", "--why", "again",
                                    human=True).returncode, 1)

    def test_a_stuck_oversized_seal_is_shortened_by_redacting_its_changes(self):
        """GitHub #74: a seal line over the cap blocked the push and `redact` found no entry."""
        name = os.listdir(self.p.path(".ai/memory"))[0]
        header, entries, errors = mf.parse_package(self.p.read(".ai/memory/" + name, binary=True), name)
        self.assertEqual(errors, [])
        seal = [mf.strip_private(e) for e in entries if e["kind"] == "task"][0]
        rows = [{"path": "bulk/module_%04d/a_rather_long_directory_name/generated_file_%04d.txt" % (i, i),
                 "status": "A", "added": 1, "deleted": 0, "binary": False} for i in range(1500)]
        big = mf.with_rid(dict({k: v for k, v in seal.items() if k != "rid"}, changes=rows))
        rest = [mf.strip_private(e) for e in entries if e["kind"] != "task"]
        self.p.write(".ai/memory/" + name, mf.render_package(header, rest + [big]), mode="wb")
        archived = ".ai/state/logs/%s/state.json" % self.task
        state = json.loads(self.p.read(archived))
        state["changes"] = rows                    # the local sources still compact to the oversized seal
        self.p.write(archived, json.dumps(state))
        base = self.p.git("rev-parse", "HEAD").stdout.strip()
        old = self.p.commit("the stuck seal")
        mexp.write_outbox(self.p.root, mc.Compaction(rest, big, {}, []))
        outbox = self.p.path(".ai/local/memory/outbox")
        self.assertTrue(os.listdir(outbox))
        self.p.run("memory", "export", "--pending")
        self.assertEqual(os.listdir(outbox), [])
        self.p.commit("export pending")
        done = mh.hook_run(self.p.root, "--range", "%s..HEAD" % base)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertRegex(done.stdout + done.stderr, r"V1.*state\.py memory redact %s --field changes" % big["rid"])
        out = self.p.ok("memory", "redact", big["rid"], "--field", "changes", "--why", "x", human=True).stdout
        self.assertIn("redacted: changes", out)
        self.assertEqual(self.p.ok("memory", "verify").stdout.splitlines()[-1], "memory verify: ok")
        new = self.p.commit("shortened")
        done = mh.hook_run(self.p.root, "--range", "%s..%s" % (old, new))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.p.run("memory", "show", self.task).returncode, 0)


class TestPack(unittest.TestCase):
    def test_pack_a_closed_period_keeps_the_rid_set(self):
        p = mh.Project()
        self.addCleanup(p.close)
        ids = [p.light_task("task %d" % i, change="x = %d\n" % i)[0] for i in range(3)]
        p.ok("memory", "enable", "--author", "dev", "--period", "month", human=True)
        cfg = mcfg.load_config(p.root)
        for i, task in enumerate(ids):
            p.git("checkout", "-q", "-B", "branch-%d" % i)
            mexp.export(p.root, [task], cfg, stamp="2025-03-1%dT00:00:00Z" % i)
        batches = sorted(os.listdir(p.path(".ai/memory")))
        self.assertEqual(len(batches), 3)
        rids = {e["rid"] for e in package_entries(p)}
        self.assertEqual(p.run("memory", "pack", "--period", "2025-03", "--confirm-delete", "dev").returncode, 5)
        self.assertEqual(p.run("memory", "pack", "--period", "2999-01", "--confirm-delete", "dev",
                               human=True).returncode, 2)
        old = p.commit("batches")
        out = p.ok("memory", "pack", "--period", "2025-03", "--confirm-delete", "dev", human=True).stdout
        self.assertIn("pack: .ai/memory/2025-03.dev.jsonl", out)
        self.assertEqual(os.listdir(p.path(".ai/memory")), ["2025-03.dev.jsonl"])
        self.assertEqual({e["rid"] for e in package_entries(p)}, rids)
        new = p.commit("packed")
        done = mh.hook_run(p.root, "--range", "%s..%s" % (old, new))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(p.read(".ai/local/memory/batches.json"))["open"], {})


class TestRedactInTheDatabase(unittest.TestCase):
    """H2: in a database mode `memory redact` works, mirroring files mode: the field becomes "[redacted]", the
    line gets a new rid, a redaction entry and a redactions row name the old one."""

    HUMAN = {"AI_UNATTENDED": "1"}

    def redact(self, p, rid):
        return p.state("memory", "redact", rid, "--field", "text", "--why", "a secret", env=self.HUMAN)

    def test_db_local_redacts_the_field_and_forgets_the_old_rid(self):
        import test_storage_db_mode as dbm  # pylint: disable=import-outside-toplevel
        p = dbm.Project(dbm.DB_LOCAL)
        self.addCleanup(p.close)
        p.light_task()
        con = p.db()
        old = con.execute("SELECT rid FROM entries WHERE kind = 'note'").fetchone()[0]
        self.assertEqual(p.state("memory", "redact", old, "--field", "text", "--why", "x").returncode, 5)
        done = self.redact(p, old)
        self.assertEqual(done.returncode, 0, "H2: " + done.stdout + done.stderr)
        self.assertIn("redacted: text", done.stdout)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM entries WHERE rid = ?", (old,)).fetchone()[0], 0)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM entry_files WHERE rid = ?", (old,)).fetchone()[0], 0)
        new = json.loads(con.execute("SELECT json FROM entries WHERE kind = 'note'").fetchone()[0])
        self.assertEqual(new["text"], "[redacted]")
        self.assertNotEqual(new["rid"], old)
        self.assertEqual(new["rid"], mf.make_rid(new))
        note = json.loads(con.execute("SELECT json FROM entries WHERE kind = 'redaction'").fetchone()[0])
        self.assertEqual((note["target"], note["field"], note["why"], note["replacement"]),
                         (old, "text", "a secret", new["rid"]))
        self.assertEqual(note["task"], new["task"])
        row = con.execute("SELECT old_rid, new_rid, field, why, by, at, synced_at FROM redactions").fetchall()
        self.assertEqual(len(row), 1)
        self.assertEqual(row[0][:4], (old, new["rid"], "text", "a secret"))
        self.assertTrue(row[0][4] and row[0][5])
        self.assertIsNone(row[0][6])
        found = p.state("memory", "search", "note").stdout
        self.assertIn("[redacted]", found)
        self.assertNotIn("a note", found)
        self.assertNotIn(old, found)
        self.assertEqual(self.redact(p, old).returncode, 1)
        for verb in ("export", "verify", "rebuild"):
            self.assertEqual(p.state("memory", verb).returncode, 2)

    def test_db_shared_pushes_the_redaction_and_removes_the_old_entry(self):
        import test_storage_sync as sync  # pylint: disable=import-outside-toplevel
        pg = sync.Pg()
        self.addCleanup(pg.close)
        p = sync.Shared(pg)
        self.addCleanup(p.close)
        p.light_task()
        con = p.db()
        old = con.execute("SELECT rid FROM entries WHERE kind = 'note'").fetchone()[0]
        self.assertEqual(pg.query("SELECT COUNT(*) FROM rr_entries WHERE rid = ?", old)[0][0], 1)
        done = p.fake("memory", "redact", old, "--field", "text", "--why", "a secret", env=self.HUMAN)
        self.assertEqual(done.returncode, 0, "H2: " + done.stdout + done.stderr)
        new = con.execute("SELECT new_rid FROM redactions").fetchone()[0]
        p.fake_ok("storage", "sync", "--push-only")
        self.assertEqual(pg.query("SELECT COUNT(*) FROM rr_entries WHERE rid = ?", old)[0][0], 0)
        self.assertEqual(pg.query("SELECT old_rid, new_rid, field FROM rr_redactions"), [(old, new, "text")])
        self.assertEqual(pg.query("SELECT COUNT(*) FROM rr_entries WHERE rid = ?", new)[0][0], 1)
        self.assertEqual(pg.query("SELECT COUNT(*) FROM rr_entries WHERE kind = 'redaction'")[0][0], 1)


if __name__ == "__main__":
    unittest.main()
