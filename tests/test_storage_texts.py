#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
`state.py storage doc put|show`, the refusal of `questions --sync` in a db mode, the db reads of
rr-status and tools/journal-summary.py, and the exact phrases the agent and skill texts carry for a db mode
(docs/sdlc/specs/storage-modes.md F10, F11, Design 5). Every run is the real script on a scratch project.
"""
import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
from test_storage_db_mode import DB_LOCAL, ZERO, Case  # noqa: E402  # pylint: disable=wrong-import-position

STATUS = os.path.join(ROOT, "skills", "rr-status", "status.py")
JOURNAL = os.path.join(ROOT, "tools", "journal-summary.py")
TASK_ID = re.compile(r"T-\d{4}-\d{2}-\d{2}-\d+[\w.-]*")
ISO = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z?")


def started(case, mode):
    p = case.project(mode)
    p.ok("start", "--goal", "tweak the source", "--workflow", "feature", "--files", "src/a.py", "--tests", "t", *ZERO)
    p.ok("event", "note", "--detail", "a note", "--data", '{"k": 1}')
    return p, TASK_ID.search(p.ok("status").stdout).group(0)


def read(path):
    with open(os.path.join(ROOT, path), encoding="utf-8") as fh:
        return fh.read()


class TestDoc(Case):
    def test_files_mode_round_trip_writes_the_report_file(self):
        p, tid = started(self, None)
        p.ok("storage", "doc", "put", "--task", tid, "--name", "review-ledger.md", "--from", "-", stdin="| a | b |\n")
        with open(os.path.join(p.root, ".ai", "reports", tid, "review-ledger.md"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "| a | b |\n")
        self.assertEqual(p.ok("storage", "doc", "show", "--task", tid, "--name", "review-ledger.md").stdout, "| a | b |\n")

    def test_db_mode_round_trip_writes_a_docs_row_and_no_file(self):
        p, tid = started(self, DB_LOCAL)
        src = os.path.join(p.tmp, "ledger.md")
        with open(src, "w", encoding="utf-8") as fh:
            fh.write("row 1\n")
        p.ok("storage", "doc", "put", "--task", tid, "--name", "review-ledger.md", "--from", src)
        self.assertEqual(p.ok("storage", "doc", "show", "--task", tid, "--name", "review-ledger.md").stdout, "row 1\n")
        row = p.db().execute("SELECT body FROM docs WHERE task_id = ? AND name = ?", (tid, "review-ledger.md")).fetchone()
        self.assertEqual(bytes(row[0]), b"row 1\n")
        self.assertEqual(p.files_under(".ai/reports"), [])
        exported = p.ok("storage", "export", "--task", tid, "--what", "docs").stdout
        self.assertIn("row 1", exported)

    def test_names_are_refused_in_both_modes(self):
        for mode in (None, DB_LOCAL):
            p, tid = started(self, mode)
            for name in ("task.md", "events.jsonl", "../x", "/etc/x", "a/../b", ".", ""):
                done = p.state("storage", "doc", "put", "--task", tid, "--name", name, "--from", "-", stdin="x")
                self.assertNotEqual(done.returncode, 0, (mode, name))
                if name not in ("task.md", "events.jsonl"):
                    self.assertNotEqual(p.state("storage", "doc", "show", "--task", tid, "--name", name).returncode, 0)

    def test_show_of_a_missing_document_exits_1(self):
        p, tid = started(self, DB_LOCAL)
        self.assertEqual(p.state("storage", "doc", "show", "--task", tid, "--name", "nope.md").returncode, 1)


class TestQuestionsSync(Case):
    def test_sync_is_refused_in_db_local_and_names_answer(self):
        p, _ = started(self, DB_LOCAL)
        p.ok("ask", "Which key?", "--option", "A: one", "--option", "B: two", "--recommend", "A")
        done = p.state("questions", "--sync")
        self.assertEqual(done.returncode, 2)
        self.assertIn("answer", done.stderr)
        self.assertIn("dialog", done.stderr)
        p.ok("answer", "Q1=A", "--by", "ivan")

    def test_sync_still_works_in_files_mode(self):
        p, _ = started(self, None)
        p.ok("ask", "Which key?", "--option", "A: one", "--option", "B: two", "--recommend", "A")
        self.assertEqual(p.state("questions", "--sync").returncode, 0)


def normal(text, tid, root):
    text = text.replace(root, "ROOT").replace(tid, "ID")
    return ISO.sub("TS", re.sub(r"T-\d{4}-\d{2}-\d{2}-\d+[\w.-]*", "ID", text))


class TestReaders(Case):
    def status(self, p):
        done = subprocess.run([sys.executable, "-I", STATUS, "--root", p.root], capture_output=True, text=True,
                              env=p.env, cwd=p.root, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_rr_status_shows_the_same_lines_in_db_local_and_files(self):
        files, fid = started(self, None)
        db, did = started(self, DB_LOCAL)
        a, b = normal(self.status(files), fid, files.root), normal(self.status(db), did, db.root)
        self.assertEqual(a, b)
        self.assertIn("last event:", b)
        self.assertNotIn("last event: none", b)

    def test_rr_status_reads_the_db_when_state_py_cannot_answer(self):
        # the direct read (an older task, or a broken state.py) takes the state and the journal from the database
        sys.path.insert(0, os.path.dirname(STATUS))
        import status  # pylint: disable=import-outside-toplevel
        db, did = started(self, DB_LOCAL)
        lines, found = status.report(db.root)
        self.assertEqual(found, did)
        self.assertNotEqual(lines[-1], "last event: none")

    def test_journal_summary_reads_a_db_task(self):
        db, did = started(self, DB_LOCAL)
        done = subprocess.run([sys.executable, "-I", JOURNAL, db.root], capture_output=True, text=True, env=db.env,
                              check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("report dirs: 1", done.stdout)
        self.assertIn("== " + did, done.stdout)
        self.assertIn("journal:", done.stdout)
        self.assertIn("note", done.stdout)

    def test_journal_summary_still_reads_a_files_task(self):
        files, fid = started(self, None)
        done = subprocess.run([sys.executable, "-I", JOURNAL, files.root], capture_output=True, text=True,
                              env=files.env, check=False)
        self.assertIn("== " + fid + " events.jsonl", done.stdout)


class TestTexts(unittest.TestCase):
    def test_the_texts_carry_the_db_mode_phrases(self):
        reader = read("agents/log-reader.md.tmpl")
        self.assertIn("state.py storage export --task <task> --log <name> --grep <regex>", reader)
        reviewer = read("agents/ai-reviewer.md.tmpl")
        self.assertIn("state.py storage doc show --task <task-id> --name review-ledger.md", reviewer)
        self.assertIn("state.py storage doc put --task <task-id> --name review-ledger.md --from -", reviewer)
        self.assertIn("state.py storage export --task <task-id> --what task.md", reviewer)
        self.assertIn("storage doc show|put --task <task-id> --name review-ledger.md",
                      read("ai/policies/review-economy.md"))
        self.assertIn("$STATE storage export --task <task> --log <name> --grep <regex>", read("skills/rr-build/SKILL.md"))
        self.assertIn("`questions --sync` is refused", read("skills/rr-build/SKILL.md"))
        self.assertIn("storage export --task <task> --log <name>", read("skills/rr-build-all/SKILL.md"))


if __name__ == "__main__":
    unittest.main()
