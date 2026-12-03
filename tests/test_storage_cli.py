#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
`state.py storage show` and `storage export` (docs/sdlc/specs/storage-modes.md, Interfaces, CLI).

Both are read-only. Every case runs the real `state.py` in a throwaway project with its own git
repository, so the "inside the tree and not ignored" refusal is the real one.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, "skills", "ai-task", "state.py")
sys.path.insert(0, os.path.join(ROOT, "skills", "ai-task"))
import rr_store  # noqa: E402  # pylint: disable=wrong-import-position

TASK = "T-2026-12-02-0001-demo"
SECRET = ("sekrit-user", "sekrit-pw", "db.sekrit-host.example", "sekritdb")


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data if isinstance(data, bytes) else data.encode("utf-8"))


class Project:
    def __init__(self):
        self.tmp = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with  # closed by close()
        self.root = os.path.realpath(self.tmp.name)
        subprocess.run(["git", "init", "-q", self.root], check=True)
        write(os.path.join(self.root, ".gitignore"), ".ai/local/\n.ai/state/\n.ai/reports/\n")
        os.makedirs(os.path.join(self.root, ".ai", "policies"))

    def path(self, *parts):
        return os.path.join(self.root, *parts)

    def set_mode(self, name):
        write(self.path(rr_store.MODE_REL), json.dumps({"schema": 1, "mode": name}))

    def run(self, *args, env=None):
        full = {k: v for k, v in os.environ.items() if k != "RISKRAILS_DB_URL"}
        full.update(env or {})
        proc = subprocess.run([sys.executable, "-I", STATE, "--root", self.root] + list(args), capture_output=True,
                              check=False, env=full, cwd=self.root)
        return proc.returncode, proc.stdout, proc.stderr

    def record(self):
        write(self.path(".ai", "reports", TASK, "task.md"), "# task\nline\n")
        write(self.path(".ai", "reports", TASK, "events.jsonl"), '{"event":"a"}\n{"event":"b"}\n')
        write(self.path(".ai", "reports", TASK, "review.md"), "findings\n")
        write(self.path(".ai", "state", "logs", TASK, "state.json"), '{"task_id": "%s"}\n' % TASK)
        write(self.path(".ai", "state", "logs", TASK, "verify.log"), "ok 1\nFAIL 2\nok 3\nFAIL 4\n")
        write(self.path(".ai", "state", "handoff.md"), "handoff body\n")
        write(self.path(".ai", "state", "consent.jsonl"), '{"type":"offer"}\n')

    def close(self):
        self.tmp.cleanup()


class Base(unittest.TestCase):
    def setUp(self):
        self.p = Project()
        self.addCleanup(self.p.close)


class TestShow(Base):
    def test_default_mode(self):
        code, out, _ = self.p.run("storage", "show")
        text = out.decode()
        self.assertEqual(code, 0)
        self.assertIn("mode: default (no .ai/policies/storage.json", text)
        self.assertIn("store: files", text)
        self.assertIn("database: .ai/local/riskrails.sqlite3 not present", text)
        self.assertIn("backups: none", text)
        self.assertIn("remote: not configured", text)

    def test_each_mode(self):
        want = {"files-local": ("files", "local"), "files-shared-light": ("files", "light"),
                "files-shared-full": ("files", "full"), "db-local": ("db", "local"), "db-shared": ("db", "light")}
        for name, (store, git) in want.items():
            self.p.set_mode(name)
            code, out, _ = self.p.run("storage", "show", "--json")
            data = json.loads(out)
            self.assertEqual((code, data["mode"], data["store"], data["git"], data["explicit"]),
                             (0, name, store, git, True), name)

    def test_unreadable_mode_file_is_a_problem_not_a_crash(self):
        write(self.p.path(rr_store.MODE_REL), "{not json")
        code, out, _ = self.p.run("storage", "show", "--json")
        data = json.loads(out)
        self.assertEqual((code, data["mode"]), (0, "default"))
        self.assertIn("unreadable", data["problem"])

    def test_database_and_backups(self):
        self.p.set_mode("db-local")
        rr_store.connect(self.p.root, "state").close()
        write(self.p.path(".ai", "local", "backup", "pre-migrate", "files.tar"), b"x" * 10)
        write(self.p.path(".ai", "local", "backup", "old.sqlite3"), b"y" * 7)
        data = json.loads(self.p.run("storage", "show", "--json")[1])
        self.assertTrue(data["database"]["exists"])
        self.assertGreater(data["database"]["bytes"], 0)
        self.assertEqual(data["backups"], [{"name": "old.sqlite3", "bytes": 7}, {"name": "pre-migrate", "bytes": 10}])
        text = self.p.run("storage", "show")[1].decode()
        self.assertIn("backups: 2 under .ai/local/backup/", text)
        self.assertIn("  old.sqlite3 (7 bytes)", text)

    def test_remote_from_env_names_only_a_fingerprint(self):
        dsn = "postgresql://%s@%s:5432/%s?sslmode=require" % (SECRET[0], SECRET[2], SECRET[3])
        code, out, err = self.p.run("storage", "show", env={"RISKRAILS_DB_URL": dsn})
        text = out.decode()
        self.assertEqual(code, 0)
        self.assertRegex(text, r"remote: configured via env \(fingerprint [0-9a-f]{8}\)\n")
        self.assertNotIn("warning", text)
        for word in SECRET + (dsn,):
            self.assertNotIn(word, text)
            self.assertNotIn(word, err.decode())

    def test_remote_from_file_warns_on_a_password_and_never_prints_it(self):
        dsn = "postgresql://%s:%s@%s/%s" % (SECRET[0], SECRET[1], SECRET[2], SECRET[3])
        write(self.p.path(rr_store.LOCAL_REL), json.dumps({"schema": 1, "remote": {"url": dsn}}))
        outputs = []
        for extra in ((), ("--json",)):
            code, out, err = self.p.run("storage", "show", *extra)
            self.assertEqual(code, 0)
            outputs.append(out.decode() + err.decode())
        self.assertRegex(outputs[0], r"remote: configured via file \(fingerprint [0-9a-f]{8}\)")
        self.assertIn("warning: the DSN carries a password", outputs[0])
        self.assertTrue(json.loads(self.p.run("storage", "show", "--json")[1])["remote"]["password"])
        for text in outputs:
            for word in SECRET + (dsn,):
                self.assertNotIn(word, text)

    def test_group_readable_dsn_file_is_a_problem_in_show_and_sync_status(self):
        dsn = "postgresql://%s:%s@%s/%s" % (SECRET[0], SECRET[1], SECRET[2], SECRET[3])
        path = self.p.path(rr_store.LOCAL_REL)
        write(path, json.dumps({"schema": 1, "remote": {"url": dsn}}))
        self.p.set_mode("db-shared")
        rr_store.connect(self.p.root, "state").close()
        for mode, fixed in ((0o644, False), (0o600, True)):
            os.chmod(path, mode)
            for args in (("storage", "show"), ("storage", "show", "--json"), ("storage", "sync", "--status")):
                code, out, err = self.p.run(*args)
                text = out.decode() + err.decode()
                self.assertEqual(code, 0, (args, text))
                if fixed:
                    self.assertNotIn("chmod 600", text, args)
                else:
                    self.assertIn("chmod 600", text, args)
                    if "--json" not in args:
                        self.assertRegex(text, r"problem: .*0644.*chmod 600")
                for word in SECRET + (dsn,):
                    self.assertNotIn(word, text, args)

    def test_env_wins_over_file_and_fingerprint_follows_the_dsn(self):
        write(self.p.path(rr_store.LOCAL_REL), json.dumps({"remote": {"url": "postgresql://a@h/one"}}))
        file_fp = json.loads(self.p.run("storage", "show", "--json")[1])["remote"]
        env_fp = json.loads(self.p.run("storage", "show", "--json",
                                       env={"RISKRAILS_DB_URL": "postgresql://a@h/two"})[1])["remote"]
        again = json.loads(self.p.run("storage", "show", "--json",
                                      env={"RISKRAILS_DB_URL": "postgresql://a@h/two"})[1])["remote"]
        self.assertEqual((file_fp["via"], env_fp["via"]), ("file", "env"))
        self.assertNotEqual(file_fp["fingerprint"], env_fp["fingerprint"])
        self.assertEqual(env_fp["fingerprint"], again["fingerprint"])

    def test_garbled_local_file_is_not_echoed(self):
        write(self.p.path(rr_store.LOCAL_REL), "{%s" % SECRET[1])
        code, out, err = self.p.run("storage", "show")
        self.assertEqual(code, 0)
        self.assertIn("remote: not configured", out.decode())
        self.assertNotIn(SECRET[1], out.decode() + err.decode())

    def test_check_on_a_healthy_database(self):
        self.p.set_mode("db-local")
        rr_store.connect(self.p.root, "state").close()
        code, out, _ = self.p.run("storage", "show", "--check")
        self.assertEqual(code, 0)
        self.assertIn("check: ok", out.decode())

    def test_check_without_a_database_is_not_a_failure(self):
        code, out, _ = self.p.run("storage", "show", "--check")
        self.assertEqual(code, 0)
        self.assertIn("check: not run, no database", out.decode())

    def test_check_on_a_corrupt_database_exits_3(self):
        self.p.set_mode("db-local")
        con = rr_store.connect(self.p.root, "state")
        with rr_store.write_txn(con):
            for i in range(200):
                con.execute("INSERT INTO meta(key, value) VALUES (?, ?)", ("k%d" % i, "v" * 400))
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        con.close()
        path = self.p.path(rr_store.DB_REL)
        with open(path, "r+b") as fh:
            fh.seek(4096 * 2)
            fh.write(b"\xff" * 4096)
        for extra in ((), ("--json",)):
            code, out, _ = self.p.run("storage", "show", "--check", *extra)
            self.assertEqual(code, 3, out)
        self.assertNotIn(SECRET[1], out.decode())

    def test_show_changes_nothing(self):
        self.p.record()
        before = sorted(os.listdir(self.p.path(".ai")))
        self.p.run("storage", "show", "--check")
        self.assertEqual(sorted(os.listdir(self.p.path(".ai"))), before)
        self.assertFalse(os.path.exists(self.p.path(rr_store.DB_REL)))


class TestExport(Base):
    def setUp(self):
        super().setUp()
        self.p.record()

    def test_single_documents_are_byte_identical(self):
        for what, rel in (("task.md", ".ai/reports/%s/task.md" % TASK), ("journal", ".ai/reports/%s/events.jsonl" % TASK),
                          ("state", ".ai/state/logs/%s/state.json" % TASK)):
            code, out, _ = self.p.run("storage", "export", "--task", TASK, "--what", what)
            with open(self.p.path(rel), "rb") as fh:
                self.assertEqual((code, out), (0, fh.read()), what)

    def test_all_prints_a_header_before_each_document(self):
        code, out, _ = self.p.run("storage", "export", "--task", TASK)
        self.assertEqual(code, 0)
        text = out.decode()
        for name in ("task.md", "events.jsonl", "state.json", "review.md"):
            self.assertIn("==> %s <==\n" % name, text)
        self.assertIn("findings\n", text)

    def test_docs_is_the_other_files_of_the_task(self):
        code, out, _ = self.p.run("storage", "export", "--task", TASK, "--what", "docs")
        self.assertEqual((code, out), (0, b"findings\n"))

    def test_log_whole_grep_and_tail(self):
        log = "ok 1\nFAIL 2\nok 3\nFAIL 4\n".encode()
        self.assertEqual(self.p.run("storage", "export", "--task", TASK, "--log", "verify.log")[1], log)
        self.assertEqual(self.p.run("storage", "export", "--task", TASK, "--log", "verify.log", "--grep", "FAIL")[1],
                         b"FAIL 2\nFAIL 4\n")
        self.assertEqual(self.p.run("storage", "export", "--task", TASK, "--log", "verify.log", "--tail", "2")[1],
                         b"ok 3\nFAIL 4\n")
        self.assertEqual(self.p.run("storage", "export", "--task", TASK, "--log", "verify.log", "--grep", "FAIL",
                                    "--tail", "1")[1], b"FAIL 4\n")
        self.assertEqual(self.p.run("storage", "export", "--task", TASK, "--log", "verify.log", "--tail", "0")[0], 0)

    def test_handoff_and_consent(self):
        self.assertEqual(self.p.run("storage", "export", "--handoff")[1], b"handoff body\n")
        self.assertEqual(self.p.run("storage", "export", "--consent")[1], b'{"type":"offer"}\n')

    def test_all_to_an_ignored_directory(self):
        out_dir = self.p.path(".ai", "local", "export")
        code, _, err = self.p.run("storage", "export", "--all", "--out", out_dir)
        self.assertEqual(code, 0, err)
        for rel in ("handoff.md", "consent.jsonl", "%s/task.md" % TASK, "%s/events.jsonl" % TASK,
                    "%s/state.json" % TASK, "%s/review.md" % TASK, "%s/logs/verify.log" % TASK):
            self.assertTrue(os.path.isfile(os.path.join(out_dir, rel)), rel)
        with open(os.path.join(out_dir, "handoff.md"), "rb") as fh:
            self.assertEqual(fh.read(), b"handoff body\n")
        self.assertEqual(os.stat(os.path.join(out_dir, "consent.jsonl")).st_mode & 0o777, 0o600)

    def test_out_outside_the_tree_is_free(self):
        with tempfile.TemporaryDirectory() as other:
            code, _, _ = self.p.run("storage", "export", "--task", TASK, "--what", "task.md", "--out", other)
            self.assertEqual(code, 0)
            self.assertTrue(os.path.isfile(os.path.join(other, "task.md")))

    def test_out_inside_the_tree_and_tracked_is_refused(self):
        for target in (self.p.path("export"), self.p.path("docs", "x"), self.p.root):
            code, out, err = self.p.run("storage", "export", "--task", TASK, "--out", target)
            self.assertEqual(code, 1, target)
            self.assertEqual(out, b"")
            self.assertIn("not git-ignored", err.decode())
        self.assertFalse(os.path.exists(self.p.path("export")))

    def test_nothing_to_export_exits_1(self):
        self.assertEqual(self.p.run("storage", "export", "--task", "T-nope")[0], 1)
        self.assertEqual(self.p.run("storage", "export", "--task", TASK, "--log", "missing.log")[0], 1)

    def test_usage_errors_exit_2(self):
        cases = (("storage",), ("storage", "export"), ("storage", "show", "--bogus"),
                 ("storage", "export", "--handoff", "--consent"),
                 ("storage", "export", "--task", TASK, "--what", "nope"),
                 ("storage", "export", "--task", TASK, "--grep", "x"),
                 ("storage", "export", "--task", TASK, "--tail", "3"),
                 ("storage", "export", "--task", TASK, "--log", "verify.log", "--what", "docs"),
                 ("storage", "export", "--task", TASK, "--log", "verify.log", "--grep", "("),
                 ("storage", "export", "--task", TASK, "--log", "verify.log", "--tail", "-1"),
                 ("storage", "export", "--task", TASK, "--log", "../x"),
                 ("storage", "export", "--handoff", "--what", "task.md"),
                 ("storage", "export", "--handoff", "--log", "x"))
        for args in cases:
            self.assertEqual(self.p.run(*args)[0], 2, args)

    def test_a_task_id_that_is_a_path_is_refused(self):
        self.assertEqual(self.p.run("storage", "export", "--task", "../x")[0], 1)


class TestExportFromTheDatabase(Base):
    def setUp(self):
        super().setUp()
        self.p.set_mode("db-local")
        con = rr_store.connect(self.p.root, "state")
        rr_store.doc_put(con, TASK, "task.md", b"db task\n")
        rr_store.doc_put(con, TASK, "review.md", b"db review\n")
        rr_store.journal_append(con, TASK, b'{"ts":"t","event":"a"}')
        rr_store.log_put(con, TASK, "verify.log", b"ok\n" + b"FAIL x\n" * 400)
        rr_store.hot_put(con, "handoff", b"db handoff\n")
        rr_store.consent_append(con, b'{"type":"offer"}\n')
        con.close()

    def test_documents_journal_logs_and_hot_state(self):
        run = self.p.run
        self.assertEqual(run("storage", "export", "--task", TASK, "--what", "task.md")[1], b"db task\n")
        self.assertEqual(run("storage", "export", "--task", TASK, "--what", "journal")[1], b'{"ts":"t","event":"a"}\n')
        self.assertEqual(run("storage", "export", "--task", TASK, "--what", "docs")[1], b"db review\n")
        self.assertEqual(run("storage", "export", "--task", TASK, "--log", "verify.log", "--tail", "1")[1], b"FAIL x\n")
        self.assertEqual(run("storage", "export", "--handoff")[1], b"db handoff\n")
        self.assertEqual(run("storage", "export", "--consent")[1], b'{"type":"offer"}\n')
        code, out, _ = run("storage", "export", "--all")
        self.assertEqual(code, 0)
        self.assertIn(b"==> %s/task.md <==\n" % TASK.encode(), out)


if __name__ == "__main__":
    unittest.main()
