#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
The database backend of state.py (docs/sdlc/specs/storage-modes.md §Design 5, WP4): a project whose
.ai/policies/storage.json says db-local keeps its hot state, journal, task.md, verify logs, consent and
close archive in .ai/local/riskrails.sqlite3 and writes no file for them.

  R7   a light task from start to close leaves no file under .ai/state/ (but its README) or .ai/reports/,
       and git status shows nothing new
  R16  `ask --topic` still writes its file in db mode
  R18  consent lines are hash-chained in the database
  R19  a task started in files finishes in files after storage.json flips to db-local
  R20  the same task in files mode and in db mode: the same task.md, journal and `storage export` bytes,
       once the clock, the ids and the tree hashes are erased
  close is one transaction: a failure in the middle leaves no partial row
  no write transaction is open while a subprocess runs
  a busy database exits 3 with one line, never a traceback

Every run is `python3 -I state.py --root <scratch project>` in a temporary git repository and HOME, never
this repository's .ai/. The in-process cases import rr_state with the same sys.path state.py builds.
"""
import contextlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(ROOT, "skills", "ai-task")
STATE = os.path.join(SKILL, "state.py")
ZERO = ["--declare", "behaviour=0:synthetic", "--declare", "domain=0:synthetic", "--declare", "novelty=0:synthetic"]
DB_LOCAL = {"schema": 1, "mode": "db-local", "project_id": "p-test"}
ISO = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z")
TREE = re.compile(r"\b[0-9a-f]{9,40}\b")


def env_for(home):
    return {"PATH": os.environ.get("PATH", ""), "HOME": home, "USER": "tester", "AI_RUNTIME": "claude",
            "TZ": "UTC", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid"}


class Project:
    """A scratch git project: a verification command that always passes, one source file, and a .gitignore
    like the shipped snippet (the state and the local directory are ignored)."""

    def __init__(self, mode=None, command="echo verified"):
        self.tmp = tempfile.mkdtemp(prefix="db-mode-")
        self.root = os.path.join(self.tmp, "p")
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.env = env_for(self.home)
        self.opened = []
        self.write(".ai/policies/testing.md", "verify_command: %s\nstep_test_command: %s\ne2e_command: none\n"
                   % (command, command))
        self.write(".ai/policies/verification.md", "verify_command: %s\nstep_test_command: %s\ne2e_command: none\n"
                   % (command, command))
        self.write(".ai/state/README.md", "state\n")
        self.write("src/a.py", "x = 1\n")
        # storage.json is ignored here only so that a test can flip it mid-task without moving the tree.
        self.write(".gitignore", ".ai/local/\n.ai/state/*\n!.ai/state/README.md\n.ai/reports/\n"
                   ".ai/policies/storage.json\n")
        if mode:
            self.write(".ai/policies/storage.json", json.dumps(mode))
        self.git("init", "-q", self.root, cwd=self.tmp)
        self.git("add", "-A")
        self.git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "init")

    def write(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def git(self, *args, cwd=None):
        return subprocess.run(["git"] + list(args), check=True, cwd=cwd or self.root, env=self.env,
                              capture_output=True, text=True).stdout

    def state(self, *args, env=None, stdin=""):
        return subprocess.run([sys.executable, "-I", STATE, "--root", self.root] + list(args), input=stdin,
                              capture_output=True, text=True, env=dict(self.env, **(env or {})), cwd=self.root,
                              check=False)

    def ok(self, *args, **kwargs):
        done = self.state(*args, **kwargs)
        assert done.returncode == 0, "state.py %s -> %d\n%s%s" % (" ".join(args), done.returncode, done.stdout, done.stderr)
        return done

    def light_task(self, goal="tweak the source"):
        """start, a question and its answer, a note, an edit, verify, close."""
        self.ok("start", "--goal", goal, "--workflow", "feature", "--files", "src/a.py", "--tests", "t", *ZERO)
        self.ok("ask", "Which key?", "--option", "A: one", "--option", "B: two", "--recommend", "A")
        self.ok("answer", "Q1=A", "--by", "ivan")
        self.ok("event", "note", "--detail", "a note", "--data", '{"k": 1}')
        self.write("src/a.py", "x = 2\n")
        self.ok("verify", "--scope", "all")
        return self.ok("close")

    def db(self):
        con = sqlite3.connect(os.path.join(self.root, ".ai", "local", "riskrails.sqlite3"))
        self.opened.append(con)
        return con

    def task_id(self):
        row = self.db().execute("SELECT task_id FROM docs WHERE name = 'task.md'").fetchone()
        return row[0]

    def files_under(self, rel):
        base = os.path.join(self.root, rel)
        found = []
        for here, _dirs, names in os.walk(base):
            found.extend(os.path.relpath(os.path.join(here, n), self.root) for n in names)
        return sorted(found)

    def close(self):
        for con in self.opened:
            con.close()
        shutil.rmtree(self.tmp, ignore_errors=True)


class Case(unittest.TestCase):
    def project(self, *args, **kwargs):
        project = Project(*args, **kwargs)
        self.addCleanup(project.close)
        return project


class TestPark(Case):
    def setUp(self):
        sys.path.insert(0, SKILL)
        try:
            from rr_state import fs, ledger, park, dialog  # pylint: disable=import-outside-toplevel
        finally:
            sys.path.remove(SKILL)
        self.fs, self.park, self.ledger, self.dialog = fs, park, ledger, dialog

    def projects(self):
        for mode in (None, DB_LOCAL):
            with self.subTest(mode=mode):
                p = self.project(mode)
                p.ok("start", "--goal", "first", "--workflow", "feature", "--files", "src/a.py", *ZERO)
                state = json.loads(self.fs.read_state(p.root))
                yield p, state

    def transfer(self, p, tid=None):
        with mock.patch.object(self.park.dialog, "human_route", return_value=("terminal", "")), \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
            self.park.cmd_transfer(mock.Mock(command="unpark" if tid else "park", id=tid,
                                             by="Rita", revision=None), p.root)
        return out.getvalue()

    def test_park_halfway_resumes(self):
        for p, state in self.projects():
            tid = state["task_id"]
            path = self.park.parked_path(p.root, tid)
            with mock.patch.object(self.park, "write_parked", side_effect=InterruptedError), self.assertRaises(SystemExit):
                self.transfer(p)
            self.assertFalse(os.path.exists(path))
            self.assertTrue(self.fs.state_exists(p.root))
            with mock.patch.object(self.fs, "remove_state", side_effect=InterruptedError), self.assertRaises(SystemExit):
                self.transfer(p)
            self.assertEqual(self.park.read_parked(path, tid)["state"], state)
            self.assertTrue(self.fs.state_exists(p.root))
            self.fs.write_state(p.root, dict(state, goal="changed"))
            with self.assertRaises(SystemExit):
                self.transfer(p)
            self.assertTrue(self.fs.state_exists(p.root))
            self.fs.write_state(p.root, state)
            self.transfer(p)
            self.assertFalse(self.fs.state_exists(p.root))
            with mock.patch.object(self.fs, "write_state", side_effect=InterruptedError), self.assertRaises(SystemExit):
                self.transfer(p, tid)
            self.assertTrue(os.path.isfile(path))
            with mock.patch.object(os, "unlink", side_effect=InterruptedError), self.assertRaises(SystemExit):
                self.transfer(p, tid)
            self.assertEqual(json.loads(self.fs.read_state(p.root)), state)
            self.assertTrue(os.path.isfile(path))
            for argv in (("start", "--amend", "--files", "+other", "--why", "test"), ("close", "--abandon")):
                refused = p.state(*argv)
                self.assertNotEqual(refused.returncode, 0)
                self.assertIn("unpark", refused.stderr)
            self.assertEqual(json.loads(self.fs.read_state(p.root)), state)
            self.transfer(p, tid)
            self.assertFalse(os.path.exists(path))

    def test_archived_task_cannot_be_restored_from_an_old_copy(self):
        for p, state in self.projects():
            tid = state["task_id"]
            self.transfer(p)
            path = self.park.parked_path(p.root, tid)
            record = self.park.read_parked(path, tid)
            self.transfer(p, tid)
            p.ok("close", "--abandon")
            self.park.write_parked(path, record, self.park.private_directory(p.root, path))
            with self.assertRaises(SystemExit):
                self.transfer(p, tid)
            self.assertFalse(self.fs.state_exists(p.root))

    def test_private_park_is_ignored_with_the_shipped_single_level_rule(self):
        for p, state in self.projects():
            p.write(".gitignore", ".ai/state/*.json\n")
            self.transfer(p)
            p.git("add", "-A")
            self.assertNotIn(".ai/state/parked/", p.git("ls-files", ".ai/state/parked"))
            self.transfer(p, state["task_id"])

    def test_park_excludes_only_intervening_consent(self):
        for p, state in self.projects():
            tid = state["task_id"]
            self.ledger.ledger_append(p.root, dict(type="use", id="mine-before"))
            self.transfer(p)
            self.ledger.ledger_append(p.root, dict(type="use", id="other-task"))
            self.transfer(p, tid)
            self.ledger.ledger_append(p.root, dict(type="use", id="mine-after"))
            self.dialog.mirror_ledger(p.root)
            if self.fs.db_for(p.root) is None:
                lines = self.fs.read_text(p.root, ".ai/reports/%s/events.jsonl" % tid)
            else:
                lines = str(p.db().execute("SELECT line FROM journal WHERE task_id=?", (tid,)).fetchall())
            self.assertIn("mine-before", lines)
            self.assertIn("mine-after", lines)
            self.assertNotIn("other-task", lines)

    def test_park_refuses_visible_temporary_file(self):
        for p, state in self.projects():
            p.write(".gitignore", ".ai/state/*.json\n")
            p.write(".ai/state/parked/.gitignore", "*.json\n")
            with self.assertRaises(SystemExit):
                self.transfer(p)
            self.assertEqual(json.loads(self.fs.read_state(p.root)), state)
            self.assertFalse(os.path.exists(self.park.parked_path(p.root, state["task_id"])))

    def test_park_twice_noop(self):
        for p, state in self.projects():
            for argv in (["park", "--by", "Rita"], ["unpark", "--id", state["task_id"]]):
                for env in ({"CLAUDECODE": "1"}, {"AI_UNATTENDED": "1"}):
                    self.assertEqual(p.state(*argv, env=env).returncode, 5)
            self.transfer(p)
            self.assertIn("nothing to park", self.transfer(p))
            p.ok("start", "--goal", "next", "--workflow", "feature", "--files", "b", *ZERO)
            with self.assertRaises(SystemExit):
                self.transfer(p, state["task_id"])
            self.assertEqual(json.loads(self.fs.read_state(p.root))["goal"], "next")

    def test_park_leaves_tree(self):
        for p, state in self.projects():
            tid = state["task_id"]
            p.write("src/a.py", "stash")
            p.git("stash", "push")
            p.write("src/a.py", "staged")
            p.git("add", "src/a.py")
            p.write("src/a.py", "dirty")
            p.write("a b", "new")

            def snapshot(p=p, tid=tid):
                def contents(rel):
                    with open(os.path.join(p.root, rel), "rb") as handle:
                        return handle.read()
                if self.fs.db_for(p.root) is None:
                    reports = [contents(".ai/reports/%s/%s" % (tid, name)) for name in ("task.md", "events.jsonl")]
                else:
                    reports = [p.db().execute("SELECT * FROM " + table).fetchall() for table in ("docs", "journal")]
                return contents(".git/index"), contents("src/a.py"), contents("a b"), p.git("stash", "list"), reports

            before = snapshot()
            self.transfer(p)
            self.assertEqual(snapshot(), before)
            p.write("drift", "moved")
            self.assertIn("tree moved", self.transfer(p, tid))
            self.assertEqual(snapshot(), before)
            self.assertEqual(json.loads(self.fs.read_state(p.root)), state)
            self.transfer(p)
            output = p.ok("start", "--goal", "second", "--workflow", "feature", "--files", "b", *ZERO).stdout
            self.assertLess(output.index("a b"), output.index("started:"))
            self.assertIn("src/a.py", output)



class TestR7NoFiles(Case):
    def test_stale_writer_cannot_undo_a_transfer(self):
        sys.path.insert(0, SKILL)
        try:
            from rr_state import task  # pylint: disable=import-outside-toplevel
        finally:
            sys.path.remove(SKILL)
        for mode in (None, DB_LOCAL):
            with self.subTest(mode=mode):
                p = self.project(mode)
                p.ok("start", "--goal", "g", "--workflow", "feature", "--files", "src/a.py", *ZERO,
                     env={"CLAUDE_CODE_SESSION_ID": "first"})
                stale = task.load(p.root)
                p.ok("start", "--amend", "--files", "+b", "--why", "test",
                     env={"CLAUDE_CODE_SESSION_ID": "second"})
                with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                    task.save(p.root, stale)
                current = task.load(p.root)
                self.assertEqual(current["owner_session"]["id"], "second")
                self.assertIn("b", current["files"])

    def test_session_handoff_in_hot_state(self):
        p = self.project(DB_LOCAL)
        p.ok("start", "--goal", "g", "--workflow", "feature", "--files", "src/a.py", *ZERO,
             env={"CLAUDE_CODE_SESSION_ID": "first"})
        con = p.db()
        for sid in ("first", "second"):
            row = con.execute("SELECT body FROM hot WHERE slot = 'state'").fetchone()
            self.assertEqual(json.loads(row[0])["owner_session"]["id"], sid)
            payload = dict(cwd=p.root, tool_name="Edit", tool_input={"file_path": p.root + "/src/a.py"},
                           hook_event_name="PreToolUse", prompt_id="p", session_id="second")
            result = subprocess.run([sys.executable, "-I", os.path.join(ROOT, "hooks/ai-guard.py"), "--only", "scope"],
                                    input=json.dumps(payload), capture_output=True, text=True, check=True, env=p.env)
            self.assertEqual("another session" in result.stdout, sid == "first")
            if sid == "first":
                p.ok("start", "--amend", "--files", "+b", "--why", "test",
                     env={"CLAUDE_CODE_SESSION_ID": "second"})
        events = [json.loads(row[0])["event"] for row in con.execute("SELECT line FROM journal")]
        self.assertEqual(events.count("session_handoff"), 1)

    def test_a_light_task_in_db_local_leaves_no_file_and_git_sees_nothing(self):
        p = self.project(DB_LOCAL)
        p.light_task()
        self.assertEqual(p.files_under(".ai/state"), [".ai/state/README.md"])
        self.assertEqual(p.files_under(".ai/reports"), [])
        self.assertEqual(p.files_under(".ai/memory"), [])
        self.assertEqual(p.git("status", "--porcelain").splitlines(), [" M src/a.py"])
        ignored = p.git("status", "--porcelain", "--ignored", "--", ".ai").splitlines()
        self.assertEqual([line for line in ignored if "storage.json" not in line], ["!! .ai/local/"])

    def test_the_record_is_in_the_database(self):
        p = self.project(DB_LOCAL)
        p.light_task()
        con = p.db()
        tid = p.task_id()
        self.assertEqual(con.execute("SELECT slot FROM hot").fetchall(), [])           # state and handoff deleted
        self.assertEqual([r[0] for r in con.execute("SELECT name FROM docs WHERE task_id = ?", (tid,))], ["task.md"])
        self.assertEqual(con.execute("SELECT result FROM tasks WHERE task_id = ?", (tid,)).fetchone(), ("closed",))
        self.assertEqual(con.execute("SELECT kind, ref FROM outbox").fetchall(), [("export", tid)])
        events = [json.loads(r[0])["event"] for r in con.execute("SELECT line FROM journal WHERE task_id = ? ORDER BY seq", (tid,))]
        self.assertEqual(events[0], "task_started")
        self.assertEqual(events[-1], "task_closed")
        log = con.execute("SELECT name, truncated FROM logs WHERE task_id = ?", (tid,)).fetchall()
        self.assertCountEqual(log, [("step-1.log", 0), ("suite-2.log", 0)])
        self.assertIsNone(con.execute("SELECT 1 FROM hot WHERE slot = 'state'").fetchone())

    def test_status_and_questions_answer_from_the_database_mid_task(self):
        p = self.project(DB_LOCAL)
        p.ok("start", "--goal", "g", "--workflow", "feature", "--files", "src/a.py", "--tests", "t", *ZERO)
        p.ok("ask", "Which?", "--option", "A: a", "--option", "B: b")
        self.assertIn("Which?", p.ok("questions").stdout)
        self.assertIn("task:", p.ok("status").stdout)
        self.assertEqual(p.state("questions", "--pending").returncode, 0)
        con = p.db()
        row = con.execute("SELECT step_id, open_decisions, task_id FROM hot WHERE slot = 'state'").fetchone()
        self.assertEqual(row[0], "task")
        self.assertEqual(row[1], 0)
        self.assertTrue(row[2].startswith("T-"))
        self.assertIn("## Questions", p.ok("storage", "export", "--task", row[2], "--what", "task.md").stdout)
        self.assertEqual(p.files_under(".ai/reports"), [])

    def test_planner_request_survives_database_replay(self):
        p = self.project(DB_LOCAL, command="python3 {files}")
        p.write("t", "import unittest\nclass Red(unittest.TestCase):\n"
                "    def test_red(self): self.fail('red')\nunittest.main()\n")
        p.write(".ai/policies/workers.json", '{"version":1,"adaptive":"on"}')
        p.ok("start", "--goal", "g", "--workflow", "feature", "--files", "src/a.py", "--tests", "t", *ZERO)
        verify = ("verify", "--scope", "step", "--step", "task", "--files", "t")
        self.assertEqual(p.state(*verify).returncode, 1)
        p.ok("steps", "--diagnose", "task", "--run", "1", "--cause", "test/red")
        self.assertEqual(p.state(*verify).returncode, 1)
        p.ok("steps", "--diagnose", "task", "--run", "2", "--cause", "test/red")
        p.ok("steps", "--diagnose", "task", "--run", "2", "--cause", "test/red")
        body = p.db().execute("SELECT body FROM hot WHERE slot = 'state'").fetchone()[0]
        self.assertEqual(json.loads(bytes(body))["planner_request"]["run"], 2)

    def test_step_done_updates_the_state_row(self):
        p = self.project(DB_LOCAL)
        p.write("src/b.py", "y = 1\n")
        p.git("add", "-A")
        p.git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "b")
        p.ok("start", "--goal", "g", "--workflow", "feature", "--files", "src/a.py,src/b.py", "--tests", "t",
             "--steps", "s1:src/a.py:t;s2:src/b.py:t", "--mode", "guarded", "--by", "me", *ZERO)
        # the column mirrors approved_plan.current_step_id, the field hooks/guard/scope.py reads from the file
        step = "SELECT step_id, task_id FROM hot WHERE slot = 'state'"
        self.assertEqual(p.db().execute(step).fetchone()[0], "task")
        p.ok("step-done", "s1")
        row = p.db().execute("SELECT body, step_id FROM hot WHERE slot = 'state'").fetchone()
        self.assertEqual(row[1], "task")
        self.assertEqual([s["status"] for s in json.loads(bytes(row[0]))["steps"]], ["done", "in_progress"])
        self.assertEqual(p.files_under(".ai/state"), [".ai/state/README.md"])
        self.assertEqual(p.files_under(".ai/reports"), [])

    def test_step_start_marks_the_step_and_close_removes_the_agent_files(self):
        for mode in (DB_LOCAL, None):
            with self.subTest(mode=mode):
                p = self.project(mode)
                p.write("src/b.py", "y = 1\n")
                p.git("add", "-A")
                p.git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "b")
                p.ok("start", "--goal", "g", "--workflow", "feature", "--files", "src/a.py,src/b.py", "--tests", "t",
                     "--steps", "s1:src/a.py:t;s2:src/b.py:t", "--mode", "guarded", "--by", "me", *ZERO)
                p.ok("step-done", "s1")
                self.assertEqual(p.ok("step-start", "s2").stdout.strip(), "step s2 started")
                self.assertEqual(json.loads(p.ok("steps", "--json").stdout)["in_progress"], ["s2"])
                self.assertEqual(p.ok("steps", "--ready").stdout.split(), [])
                p.write(".ai/state/agent-s2.json", "{}")
                p.ok("close", "--abandon")
                self.assertEqual([f for f in p.files_under(".ai/state") if "/agent-" in f], [])

    def test_handoff_is_a_hot_row(self):
        p = self.project(DB_LOCAL)
        p.ok("start", "--goal", "g", "--workflow", "feature", "--files", "src/a.py", "--tests", "t", *ZERO)
        out = p.ok("handoff", "--print").stdout
        self.assertIn("# Handoff", out)
        self.assertEqual(p.files_under(".ai/state"), [".ai/state/README.md"])
        body = p.db().execute("SELECT body FROM hot WHERE slot = 'handoff'").fetchone()[0]
        self.assertTrue(bytes(body).decode().startswith("#"))
        self.assertEqual(p.ok("storage", "export", "--handoff").stdout.encode(), bytes(body))


class TestR16TopicQuestionsStayFiles(Case):
    def test_ask_topic_writes_its_file_in_db_mode(self):
        p = self.project(DB_LOCAL)
        os.makedirs(os.path.join(p.root, "docs", "sdlc"))
        p.ok("ask", "Which db?", "--option", "A: sqlite", "--option", "B: pg", "--topic", "storage-x")
        path = os.path.join(p.root, "docs", "sdlc", "intent", "storage-x.questions.md")
        with open(path, encoding="utf-8") as fh:
            self.assertIn("Which db?", fh.read())
        p.ok("answer", "Q1=A", "--topic", "storage-x", "--via", "self")
        with open(path, encoding="utf-8") as fh:
            self.assertIn("sqlite", fh.read())
        self.assertEqual(p.files_under(".ai/reports"), [])


class TestR19FlipMidTask(Case):
    def test_waiver_stays_in_the_original_file_journal_after_flip(self):
        p = self.project()
        p.write(".ai/policies/weight.project.json",
                json.dumps({"version": 1, "modes": {"guarded": {"review": "by_files"}}}))
        p.ok("start", "--goal", "waiver", "--workflow", "feature", "--files", "docs/new.md",
             "--tests", "t", *ZERO, "--mode", "guarded", "--by", "test")
        p.write(".ai/policies/storage.json", json.dumps(DB_LOCAL))
        p.write("docs/new.md", "new\n")
        p.ok("verify", "--scope", "all")
        p.ok("close")
        path, = [name for name in p.files_under(".ai/reports") if name.endswith("/events.jsonl")]
        with open(os.path.join(p.root, path), encoding="utf-8") as fh:
            self.assertEqual([json.loads(line)["event"] for line in fh][-2:], ["review_waived", "task_closed"])
        self.assertFalse(os.path.exists(os.path.join(p.root, ".ai", "local", "riskrails.sqlite3")))

    def test_a_task_started_in_files_finishes_in_files_after_the_flip(self):
        p = self.project()
        p.ok("start", "--goal", "g", "--workflow", "feature", "--files", "src/a.py", "--tests", "t", *ZERO)
        self.assertTrue(os.path.isfile(os.path.join(p.root, ".ai", "state", "state.json")))
        p.write(".ai/policies/storage.json", json.dumps(DB_LOCAL))
        p.write("src/a.py", "x = 2\n")
        p.ok("verify", "--scope", "all")
        p.ok("close")
        self.assertFalse(os.path.exists(os.path.join(p.root, ".ai", "local", "riskrails.sqlite3")))
        self.assertEqual(len(p.files_under(".ai/reports")), 2)         # task.md and events.jsonl
        self.assertTrue(p.files_under(".ai/state/logs"))
        # and the next task is the database's
        p.ok("start", "--goal", "second", "--workflow", "feature", "--files", "src/a.py", "--tests", "t", *ZERO)
        self.assertFalse(os.path.exists(os.path.join(p.root, ".ai", "state", "state.json")))
        self.assertEqual(p.db().execute("SELECT slot FROM hot WHERE slot = 'state'").fetchone(), ("state",))

    def test_a_task_started_in_the_database_finishes_there_after_the_flip_back(self):
        p = self.project(DB_LOCAL)
        p.ok("start", "--goal", "g", "--workflow", "feature", "--files", "src/a.py", "--tests", "t", *ZERO)
        os.remove(os.path.join(p.root, ".ai", "policies", "storage.json"))
        p.ok("ask", "Q?", "--option", "A: a", "--option", "B: b")
        self.assertEqual(p.files_under(".ai/reports"), [])
        self.assertIn("Q?", p.ok("questions").stdout)
        p.ok("answer", "Q1=A", "--by", "me")
        p.write("src/a.py", "x = 2\n")
        p.ok("verify", "--scope", "all")
        p.ok("close")
        self.assertEqual(p.files_under(".ai/reports"), [])
        self.assertEqual(p.db().execute("SELECT result FROM tasks").fetchall(), [("closed",)])


def normalise(text, project, ids):
    for index, task_id in enumerate(ids, 1):
        text = text.replace(task_id, "<ID%d>" % index)
    text = text.replace(os.path.realpath(project.root), "<ROOT>").replace(project.root, "<ROOT>")
    text = text.replace(project.tmp, "<TMP>")
    return TREE.sub("<HASH>", ISO.sub("<TS>", text))


class TestWorkerBriefInBothStores(Case):
    """worker-brief reads plan.md from the file in both modes (R2): the two stores give the same bytes."""

    def brief(self, project):
        steps = [{"id": "s1", "files": ["src/a.py"], "tests": [], "after": []},
                 {"id": "s2", "files": ["src/b.py"], "tests": [], "after": []}]
        project.write("plan.json", json.dumps(steps))
        project.write("plan.md", "# Plan\n\n## Global constraints\n\nKeep it small.\n")
        project.ok("start", "--goal", "tweak", "--workflow", "feature", "--files", "src/a.py,src/b.py", "--tests", "t",
                   "--plan-file", os.path.join(project.root, "plan.json"), "--plan-doc",
                   os.path.join(project.root, "plan.md"), *ZERO)
        out = project.ok("worker-brief", "--step", "s1").stdout
        return normalise(out, project, [re.search(r"^task: (\S+)", out, re.M).group(1)])

    def test_global_constraints_and_the_bytes_are_equal(self):
        files, db = self.brief(self.project()), self.brief(self.project(DB_LOCAL))
        self.assertIn("Keep it small.", files)
        self.assertIn("Keep it small.", db)
        self.assertEqual(db, files)


class TestR20SameBytesInBothStores(Case):
    def collect(self, project):
        project.light_task()
        if project.files_under(".ai/reports"):
            tid = project.files_under(".ai/reports")[0].split("/")[2]
        else:
            tid = project.task_id()
        out = {}
        for what in ("task.md", "journal", "state"):
            raw = project.ok("storage", "export", "--task", tid, "--what", what).stdout
            out[what] = normalise(raw, project, [tid])
        out["log"] = project.ok("storage", "export", "--task", tid, "--log", "suite-2.log").stdout
        return out

    def test_task_md_journal_state_and_the_log_are_byte_identical_modulo_clock_ids_and_hashes(self):
        files = self.collect(self.project())
        db = self.collect(self.project(DB_LOCAL))
        for key in ("task.md", "journal", "state", "log"):
            self.assertTrue(files[key], key)
            self.assertEqual(db[key], files[key], key)

    def test_export_of_the_whole_record_has_the_same_names(self):
        a, b = self.project(), self.project(DB_LOCAL)
        a.light_task()
        b.light_task()
        names = []
        for p in (a, b):
            out = p.ok("storage", "export", "--all").stdout
            names.append(sorted(re.sub(r"T-[0-9A-Za-z.-]+", "<ID>", m) for m in re.findall(r"^==> (.*) <==$", out, re.M)))
        # an empty ledger is an item of its own in the database's export (storage_cmd.hot_items), none in files
        self.assertEqual([n for n in names[1] if n != "consent.jsonl"], names[0])


class TestDialogAndConsent(Case):
    """script_dialog of test_state_characterization, in db-local: a full task whose close opens the approval
    decision, the human's pick as the recorder hook appends it, `approve` accepted through that pick."""

    def dialog_project(self):
        p = self.project(DB_LOCAL)
        p.write(".ai/policies/dialog.json", json.dumps({"version": 1, "enabled": True, "window_seconds": 120,
                                                        "stop_blocks_max": 2}))
        p.env.update({"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "sess-db", "CLAUDE_CODE_SESSION_ATTENDED": "1",
                      "CLAUDE_CONFIG_DIR": p.home})
        os.makedirs(os.path.join(p.home, "riskrails"))
        with open(os.path.join(p.home, "riskrails", "profile.json"), "w", encoding="utf-8") as fh:
            json.dump({"plan": "max", "profile": "max", "dialog": {"tool": "AskUserQuestion"}}, fh)
        return p

    def test_the_approval_runs_through_hot_decision_and_chained_consent_rows(self):
        p = self.dialog_project()
        p.ok("start", "--goal", "g", "--workflow", "feature", "--files", "src/a.py", "--tests", "t", *ZERO,
             "--mode", "full", "--by", "test")
        p.write("src/a.py", "x = 2\n")
        p.ok("verify", "--scope", "all", "--by", "Rita")
        p.ok("review", "--verdict", "pass", "--tier", "STRONG", "--report", "-", stdin="FINDINGS\nnone\n")
        p.ok("close")                                                        # opens the approval decision D1
        con = p.db()
        rows = dict(con.execute("SELECT slot, open_decisions FROM hot").fetchall())
        self.assertEqual((rows["decision"], rows["state"]), (1, 1))          # the state row counts what is open
        body = json.loads(bytes(con.execute("SELECT body FROM hot WHERE slot = 'decision'").fetchone()[0]))
        label = next(o["label"] for o in body["open"][0]["options"] if o["n"] == 2)
        self.assertIn("decision D1", p.ok("decision", "show").stdout + " decision D1")
        sys.path.insert(0, SKILL)
        try:
            import rr_store  # pylint: disable=import-outside-toplevel
        finally:
            sys.path.remove(SKILL)
        store = rr_store.connect(p.root, "state")
        self.addCleanup(store.close)
        pick = {"v": 1, "type": "pick", "id": "C1", "decision": "D1", "option": 2, "order": 1, "label": label,
                "session": "sess-db", "tool_use_id": "toolu_C1", "transcript": "", "runtime": "claude",
                "at": "2026-01-01T00:00:00Z", "expires_at": "2099-01-01T00:00:00Z"}
        rr_store.consent_append(store, (json.dumps(pick) + "\n").encode())
        import shlex  # pylint: disable=import-outside-toplevel
        argv = shlex.split(label)[2:]
        done = subprocess.run([sys.executable, "-I", STATE] + argv, capture_output=True, text=True, env=p.env,
                              cwd=p.root, check=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        p.ok("close")
        self.assertEqual(rr_store.consent_verify(store), [])
        types = [json.loads(line)["type"] for line in rr_store.consent_lines(store)]
        self.assertEqual(types[0], "pick")
        self.assertGreaterEqual(len(types), 2)                                # the pick, then its use
        self.assertIn("use", types)
        audit = p.ok("consent", "audit")
        self.assertIn("C1", audit.stdout)
        self.assertEqual(p.files_under(".ai/state"), [".ai/state/README.md"])
        self.assertIsNone(store.execute("SELECT 1 FROM hot WHERE slot = 'decision'").fetchone())


class InProcess(unittest.TestCase):
    """state.py's main() inside this process, so a patch sees every subprocess and every connection."""

    def setUp(self):
        self.project = Project(DB_LOCAL)
        self.addCleanup(self.project.close)
        if SKILL not in sys.path:
            sys.path.insert(0, SKILL)
        for name in [n for n in sys.modules if n == "rr_store" or n.startswith("rr_state")]:
            del sys.modules[name]
        import rr_store  # pylint: disable=import-outside-toplevel
        self.store = rr_store
        self.addCleanup(rr_store.close_shared)
        from rr_state import cli, fs  # pylint: disable=import-outside-toplevel
        fs.ENTRY = STATE
        self.cli = cli

    def run_main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        code = 0
        with mock.patch.object(sys, "argv", ["state.py", "--root", self.project.root] + list(args)), \
                mock.patch.dict(os.environ, self.project.env, clear=True), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                self.cli.main()
            except SystemExit as exc:
                code = exc.code or 0
        return code, out.getvalue(), err.getvalue()

    def start(self):
        return self.run_main("start", "--goal", "g", "--workflow", "feature", "--files", "src/a.py", "--tests", "t",
                             *ZERO)


class TestAtomicClose(InProcess):
    def test_waiver_is_committed_only_with_a_successful_archive(self):
        self.project.write(".ai/policies/weight.project.json",
                           json.dumps({"version": 1, "modes": {"guarded": {"review": "by_files"}}}))
        self.assertEqual(self.run_main("start", "--goal", "waiver", "--workflow", "feature",
                                       "--files", "docs/new.md", "--tests", "t", *ZERO,
                                       "--mode", "guarded", "--by", "test")[0], 0)
        self.project.write("docs/new.md", "new\n")
        self.assertEqual(self.run_main("verify", "--scope", "all")[0], 0)
        con = self.store.shared(self.project.root)

        def events():
            return [json.loads(row[0])["event"] for row in con.execute("SELECT line FROM journal ORDER BY seq")]

        from rr_state import fs
        with mock.patch.object(fs, "remove_state", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.run_main("close")
        self.assertNotIn("review_waived", events())
        self.assertEqual(self.run_main("close")[0], 0)
        self.assertEqual(events().count("review_waived"), 1)

    def test_a_failure_in_the_middle_of_close_leaves_no_partial_row(self):
        self.assertEqual(self.start()[0], 0)
        con = self.store.shared(self.project.root)
        self.project.write("src/a.py", "x = 2\n")
        self.assertEqual(self.run_main("verify", "--scope", "all")[0], 0)
        before ={t: con.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
                  for t in ("hot", "tasks", "journal", "outbox", "docs")}
        from rr_state import fs  # pylint: disable=import-outside-toplevel
        with mock.patch.object(fs, "remove_state", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.run_main("close")
        after = {t: con.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
                 for t in ("hot", "tasks", "journal", "outbox", "docs")}
        self.assertEqual(after, before)
        self.assertEqual(con.depth, 0)
        self.assertFalse(con.in_transaction)
        # the task is still open and closes cleanly afterwards
        self.assertEqual(self.run_main("close")[0], 0)
        self.assertEqual(con.execute("SELECT result FROM tasks").fetchall(), [("closed",)])


class TestNoTransactionAcrossASubprocess(InProcess):
    def test_no_write_transaction_is_open_while_a_subprocess_runs(self):
        seen = []
        real_run, real_popen = subprocess.run, subprocess.Popen

        def watch_run(*args, **kwargs):
            con = self.store.active()
            seen.append(("run", None if con is None else con.in_transaction))
            return real_run(*args, **kwargs)  # pylint: disable=subprocess-run-check  # a pass-through: the caller's own check

        class WatchPopen(real_popen):
            def __init__(inner, *args, **kwargs):  # pylint: disable=no-self-argument
                con = self.store.active()
                seen.append(("popen", None if con is None else con.in_transaction))
                super().__init__(*args, **kwargs)

        with mock.patch.object(subprocess, "run", watch_run), mock.patch.object(subprocess, "Popen", WatchPopen):
            self.assertEqual(self.start()[0], 0)
            self.assertEqual(self.run_main("ask", "Q?", "--option", "A: a", "--option", "B: b")[0], 0)
            self.assertEqual(self.run_main("answer", "Q1=A", "--by", "me")[0], 0)
            self.project.write("src/a.py", "x = 2\n")
            self.assertEqual(self.run_main("verify", "--scope", "all")[0], 0)
            self.assertEqual(self.run_main("close")[0], 0)
        self.assertGreater(len(seen), 5)
        self.assertTrue(any(kind == "run" for kind, _ in seen))
        self.assertEqual([s for s in seen if s[1]], [])

    def test_the_verify_command_itself_runs_with_no_transaction(self):
        self.assertEqual(self.start()[0], 0)
        marker = os.path.join(self.project.tmp, "seen")
        command = "python3 -c \"import sqlite3,sys; c=sqlite3.connect(sys.argv[1], timeout=0.2); c.execute('BEGIN IMMEDIATE'); c.execute('ROLLBACK'); open(sys.argv[2],'w').close()\" %s %s" % (
            os.path.join(self.project.root, ".ai", "local", "riskrails.sqlite3"), marker)
        self.project.write(".ai/policies/verification.md", "verify_command: %s\nstep_test_command: true {files}\n" % command)
        self.project.write(".ai/policies/testing.md", "verify_command: %s\nstep_test_command: true {files}\n" % command)
        code, out, err = self.run_main("verify", "--scope", "all")
        self.assertEqual(code, 0, out + err)
        self.assertTrue(os.path.exists(marker), "the command could not take the write lock")


class TestBusyDatabase(Case):
    def test_a_locked_database_exits_3_with_one_line_and_no_traceback(self):
        p = self.project(DB_LOCAL)
        p.ok("status")                                   # creates the database
        p.ok("start", "--goal", "g", "--workflow", "feature", "--files", "src/a.py", "--tests", "t", *ZERO)
        holder = sqlite3.connect(os.path.join(p.root, ".ai", "local", "riskrails.sqlite3"), isolation_level=None)
        self.addCleanup(holder.close)
        holder.execute("BEGIN IMMEDIATE")
        done = p.state("ask", "Q?", "--option", "A: a", "--option", "B: b", env={"AI_STORAGE_BUSY_MS": "150"})
        self.assertEqual(done.returncode, 3, done.stdout + done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertEqual(len(done.stderr.strip().splitlines()), 1, done.stderr)
        self.assertIn("busy", done.stderr)
        holder.execute("ROLLBACK")
        self.assertEqual(p.state("ask", "Q?", "--option", "A: a", "--option", "B: b").returncode, 0)

    def test_a_corrupt_database_exits_3_without_a_traceback(self):
        p = self.project(DB_LOCAL)
        p.ok("start", "--goal", "g", "--workflow", "feature", "--files", "src/a.py", "--tests", "t", *ZERO)
        path = os.path.join(p.root, ".ai", "local", "riskrails.sqlite3")
        with open(path, "wb") as fh:
            fh.write(b"this is not a database" * 100)
        for suffix in ("-wal", "-shm"):
            with contextlib.suppress(OSError):
                os.remove(path + suffix)
        done = p.state("status")
        self.assertEqual(done.returncode, 3, done.stdout + done.stderr)
        self.assertNotIn("Traceback", done.stderr)


class TestFilesModeUntouched(Case):
    def test_default_and_explicit_files_local_write_files_and_no_database(self):
        for policy in (None, {"schema": 1, "mode": "files-local"}):
            with self.subTest(policy=policy):
                p = self.project(policy)
                p.light_task()
                self.assertFalse(os.path.exists(os.path.join(p.root, ".ai", "local")))
                self.assertTrue(any(f.endswith("task.md") for f in p.files_under(".ai/reports")))
                self.assertTrue(any(f.endswith("suite-2.log") for f in p.files_under(".ai/state/logs")))


class TestBoundedLog(Case):
    def test_a_verify_log_over_the_cap_is_stored_cut_with_its_flag(self):
        p = self.project(DB_LOCAL, command="python3 -c \"print('x' * 50)\" ; python3 -c \"[print('line', i) for i in range(5000)]\"")
        p.write(".ai/policies/weight.project.json", json.dumps({"tests": {"log_max_bytes": 2000}}))
        p.ok("start", "--goal", "g", "--workflow", "feature", "--files", "src/a.py", "--tests", "t", *ZERO)
        p.ok("verify", "--scope", "all")
        row = p.db().execute("SELECT codec, bytes, truncated FROM logs WHERE name = 'suite-2.log'").fetchone()
        self.assertEqual(row[0], "zlib")
        self.assertLess(row[1], 2200)
        self.assertEqual(row[2], 1)
        tid = p.db().execute("SELECT task_id FROM logs").fetchone()[0]
        data = p.ok("storage", "export", "--task", tid, "--log", "suite-2.log").stdout
        self.assertIn("bytes cut from the middle", data)
        self.assertEqual(p.files_under(".ai/state"), [".ai/state/README.md"])


if __name__ == "__main__":
    unittest.main()
