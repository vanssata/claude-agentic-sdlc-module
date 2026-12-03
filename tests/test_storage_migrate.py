#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
`state.py storage set` and `storage migrate` (docs/sdlc/specs/storage-modes.md, Design 7 and 9; Interfaces, CLI).

Every case runs the real `state.py` in a throwaway git project: a crash in each of M2..M7 finished by
--resume with no row lost or doubled, two runs, a task in flight, an open decision, a locked and a corrupt
database, tracked files left in place, the paths the migration never touches hashed before and after, the
files -> db -> files round trip byte for byte, the agent route refused (exit 5) and the unattended route, the
.gitignore edit rules, and `set` refusing when data would move. The cases that patch a function run
state.py's main() inside this process.
"""
import contextlib
import hashlib
import io
import json
import os
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(ROOT, "skills", "ai-task")
STATE = os.path.join(SKILL, "state.py")
sys.path.insert(0, SKILL)
import memory_store  # noqa: E402  # pylint: disable=wrong-import-position
import rr_store  # noqa: E402  # pylint: disable=wrong-import-position

TASK = "T-2026-12-02-0001-demo"
LIVE = "T-2026-12-02-0002-live"
BIG_LOG = "".join("line %04d of a verify log that is long enough to be compressed\n" % i for i in range(60))
BLOCK_END = "# end riskrails storage"
ENV_DROP = ("AI_UNATTENDED", "RISKRAILS_DB_URL", "AI_STORAGE_CRASH_AT", "AI_STORAGE_BUSY_MS")
RECORD = {
    ".ai/reports/%s/task.md" % TASK: "# task\nline\n",
    ".ai/reports/%s/events.jsonl" % TASK: '{"ts":"2026-12-02T10:00:00Z","event":"a"}\n{"ts":"2026-12-02T10:00:01Z","event":"b"}\n',
    ".ai/reports/%s/review.md" % TASK: "findings\n",
    ".ai/reports/%s/notes/deep.md" % TASK: "a note in a subdirectory\n",
    ".ai/state/logs/%s/state.json" % TASK: '{"task_id": "%s", "created": "2026-12-02T09:00:00Z", '
                                           '"closed_at": "2026-12-02T10:30:00Z", "result": "closed"}\n' % TASK,
    ".ai/state/logs/%s/suite-1.log" % TASK: BIG_LOG,
    ".ai/state/logs/%s/step-1.log" % TASK: "ok\n",
    ".ai/state/handoff.md": "handoff body\n",
    ".ai/state/consent.jsonl": '{"type":"offer","id":"D1"}\n{"type":"use","id":"D1"}\n',
}
# The session sidecar is not migrated (spec Design 7): a move to the database backs it up and removes it, the
# next prompt recreates it.
SESSION_REL = ".ai/state/session.json"
SESSION = '{"last_prompt_at": "2026-12-02T09:00:00Z", "last_prompt": "the last verbatim prompt"}\n'
ZERO = ["--declare", "behaviour=0:synthetic", "--declare", "domain=0:synthetic", "--declare", "novelty=0:synthetic"]
# What a migration never touches (spec Design 7): knowledge, config, the other local files.
UNTOUCHED = {
    "docs/sdlc/specs/x.md": "spec\n", "docs/sdlc/constitution.md": "constitution\n",
    ".ai/policies/testing.md": "verify_command: true\n", ".ai/rules/r.md": "rule\n", ".ai/project/p.md": "project\n",
    ".ai/AGENTS.md": "agents\n", ".ai/VERSION": "4.4.0\n", ".ai/state/README.md": "state\n",
    "CLAUDE.md": "claude\n",
    "AGENTS.md": "agents\n", ".claude/settings.json": "{}\n", ".codex/config.toml": "x = 1\n",
    ".ai/local/memory/config.json": "{}\n", ".ai/local/plugin-update/u.json": "{}\n",
    ".ai/local/backup/storage-20200101T000000Z.tar": "an older backup, kept as it is\n",
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Project:
    def __init__(self, git=True):
        self.tmp = tempfile.mkdtemp(prefix="migrate-")
        self.root = os.path.realpath(os.path.join(self.tmp, "p"))
        os.makedirs(os.path.join(self.root, ".ai", "policies"))
        self.env = {k: v for k, v in os.environ.items() if k not in ENV_DROP}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="Ivan Test",
                        GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="Ivan Test",
                        GIT_COMMITTER_EMAIL="t@example.invalid", AI_RUNTIME="claude")
        self.has_git = git
        if git:
            subprocess.run(["git", "init", "-q", self.root], check=True, env=self.env)
            subprocess.run(["git", "-C", self.root, "config", "user.name", "Ivan Test"], check=True, env=self.env)
            self.write(".gitignore", ".ai/local/\n.ai/state/\n.ai/reports/\n")

    def path(self, rel):
        return os.path.join(self.root, *rel.split("/"))

    def write(self, rel, data):
        path = self.path(rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as fh:
            fh.write(data if isinstance(data, bytes) else data.encode("utf-8"))

    def read(self, rel):
        with open(self.path(rel), "rb") as fh:
            return fh.read()

    def exists(self, rel):
        return os.path.exists(self.path(rel))

    def record(self, extra=None):
        for rel, data in dict(RECORD, **(extra or {})).items():
            self.write(rel, data)
        for rel, data in UNTOUCHED.items():
            self.write(rel, data)
        self.write(SESSION_REL, SESSION)

    def git(self, *args):
        return subprocess.run(["git", "-C", self.root] + list(args), check=True, capture_output=True, text=True,
                              env=self.env).stdout

    def run(self, *args, env=None):
        full = dict(self.env, **(env or {}))
        done = subprocess.run([sys.executable, "-I", STATE, "--root", self.root] + list(args), capture_output=True,
                              check=False, env=full, cwd=self.root, stdin=subprocess.DEVNULL)
        return done.returncode, done.stdout.decode("utf-8", "replace"), done.stderr.decode("utf-8", "replace")

    def human(self, *args, env=None):
        return self.run(*args, env=dict({"AI_UNATTENDED": "1", "AI_STORAGE_BUSY_MS": "300"}, **(env or {})))

    def db(self):
        return sqlite3.connect(self.path(rr_store.DB_REL))

    def count(self, table):
        con = self.db()
        try:
            return con.execute("SELECT COUNT(*) FROM %s" % table).fetchone()[0]
        finally:
            con.close()

    def files_under(self, *tops):
        found = []
        for top in tops:
            base = self.path(top)
            if os.path.isfile(base):
                found.append(top)
            for here, _dirs, names in os.walk(base):
                found.extend(os.path.relpath(os.path.join(here, n), self.root).replace(os.sep, "/") for n in names)
        return sorted(found)

    def hashes(self, *tops):
        return {rel: sha(self.read(rel)) for rel in self.files_under(*tops)}

    def everything(self):
        """Every file of the project outside .git, hashed."""
        found = {}
        for here, dirs, names in os.walk(self.root):
            dirs[:] = [d for d in dirs if d != ".git"]
            for name in names:
                rel = os.path.relpath(os.path.join(here, name), self.root).replace(os.sep, "/")
                found[rel] = sha(self.read(rel))
        return found

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class Base(unittest.TestCase):
    def project(self, **kwargs):
        project = Project(**kwargs)
        self.addCleanup(project.close)
        return project

    def recorded(self):
        project = self.project()
        project.record()
        return project

    def assertRecordInDb(self, project):
        """The database holds the record, each row once, and `storage export` returns the files' bytes."""
        self.assertEqual(project.count("journal"), 2)
        self.assertEqual(project.count("consent"), 2)
        self.assertEqual(project.count("tasks"), 1)
        self.assertEqual(project.count("docs"), 3)          # task.md, review.md, notes/deep.md
        self.assertEqual(project.count("logs"), 2)
        out = tempfile.mkdtemp(prefix="export-")
        self.addCleanup(shutil.rmtree, out, True)
        code, _, err = project.run("storage", "export", "--all", "--out", out)
        self.assertEqual(code, 0, err)
        for rel, data in RECORD.items():
            parts = rel.split("/")
            if rel in (".ai/state/handoff.md", ".ai/state/consent.jsonl"):
                name = parts[-1]
            elif parts[:2] == [".ai", "reports"] or parts[-1] == "state.json":
                name = "%s/%s" % (parts[2] if parts[1] == "reports" else parts[3], "/".join(parts[3:])
                                  if parts[1] == "reports" else "state.json")
            else:
                name = "%s/logs/%s" % (parts[3], "/".join(parts[4:]))
            with open(os.path.join(out, name), "rb") as fh:
                self.assertEqual(fh.read(), data.encode("utf-8"), name)


class TestDryRunAndRoutes(Base):
    def test_a_dry_run_writes_nothing_and_lists_the_manifest(self):
        p = self.recorded()
        before = p.everything()
        code, out, _ = p.run("storage", "migrate", "--to", "db-local")
        self.assertEqual(code, 0, out)
        self.assertIn("dry run: nothing is written", out)
        self.assertIn("manifest: 9 item(s)", out)
        self.assertIn("journal: 1", out)
        self.assertEqual(p.everything(), before)
        self.assertFalse(p.exists(rr_store.DB_REL))

    def test_the_agent_route_is_refused_with_exit_5_and_the_command(self):
        p = self.recorded()
        before = p.everything()
        for args in (("migrate", "--to", "db-local", "--apply"), ("migrate", "--resume"), ("migrate", "--abort"),
                     ("set", "files-local")):
            code, _, err = p.run("storage", *args)
            self.assertEqual(code, 5, args)
            self.assertIn("APPROVAL_REFUSED", err)
            self.assertIn("python3", err)
            self.assertIn("storage %s" % args[0], err)
        self.assertEqual(p.everything(), before)

    def test_the_unattended_route_records_via_unattended(self):
        p = self.recorded()
        self.assertEqual(p.human("storage", "migrate", "--to", "db-local", "--apply")[0], 0)
        data = json.loads(p.read(rr_store.MODE_REL))
        self.assertEqual((data["schema"], data["mode"], data["via"], data["set_by"]),
                         (1, "db-local", "unattended", "Ivan Test"))
        self.assertNotIn("project_id", data)

    def test_a_dialog_pick_of_the_exact_apply_command_is_the_human_route(self):
        """WP8 (storage-modes F1): the command the human picked in /rr-setup's round S or S2, verbatim, lets
        `migrate --to <mode> --apply` run once, and prints which consent it ran under; `set`, `--resume`,
        `--abort`, another mode and a second run of the spent pick stay the terminal's (exit 5)."""
        p = self.project()
        home = os.path.join(p.tmp, "home")
        os.makedirs(os.path.join(home, "riskrails"))
        with open(os.path.join(home, "riskrails", "profile.json"), "w", encoding="utf-8") as fh:
            json.dump({"plan": "max", "dialog": {"tool": "AskUserQuestion"}}, fh)
        p.write(".ai/policies/dialog.json", json.dumps({"version": 1, "enabled": True, "window_seconds": 120,
                                                        "stop_blocks_max": 2}))
        env = {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "sess-1", "CLAUDE_CONFIG_DIR": home,
               "CLAUDE_CODE_SESSION_ATTENDED": "1"}
        label = "python3 %s --root %s storage migrate --to db-local --apply" % (shlex.quote(STATE), shlex.quote(p.root))
        stamp, now = "%Y-%m-%dT%H:%M:%SZ", time.time()
        pick = {"v": 1, "type": "pick", "id": "C1", "decision": "D1", "option": 2, "order": 1, "label": label,
                "session": "sess-1", "tool_use_id": "toolu_forged", "transcript": "", "runtime": "claude",
                "at": time.strftime(stamp, time.gmtime(now)), "expires_at": time.strftime(stamp, time.gmtime(now + 120))}
        decision = {"id": "D1", "kind": "setup", "task": None, "runtime": "claude", "session": "sess-1", "tree": "",
                    "opened_at": pick["at"], "opened_by": "the test", "header": "Storage", "multi_select": False,
                    "question": "Storage?", "setup_key": "storage",
                    "options": [{"kind": "choice", "label": "Keep", "value": "keep", "effect": "set", "n": 1},
                                {"kind": "command", "label": label, "n": 2}]}
        p.write(".ai/state/decision.json", json.dumps({"version": 1, "open": [decision]}))
        p.write(".ai/state/consent.jsonl", json.dumps(pick) + "\n")
        for args in (("set", "files-local"), ("migrate", "--resume"), ("migrate", "--abort"),
                     ("migrate", "--to", "files-shared-light", "--apply"), ("migrate", "--to", "db-local", "--apply", "--resume")):
            with self.subTest(args=args):
                code, _, err = p.run("storage", *args, env=env)
                self.assertIn(code, (2, 5), err)
                self.assertFalse(p.exists(rr_store.MODE_REL))
        for args in (("set", "files-local"), ("migrate", "--resume"), ("migrate", "--abort"),
                     ("migrate", "--to", "files-shared-light", "--apply")):
            self.assertEqual(p.run("storage", *args, env=env)[0], 5, args)
        code, out, err = p.run("storage", "migrate", "--to", "db-local", "--apply", env=env)
        self.assertEqual(code, 0, err)
        self.assertIn("storage: via dialog (consent C1, decision D1)", out)
        self.assertEqual(json.loads(p.read(rr_store.MODE_REL))["via"], "dialog")
        self.assertEqual(p.run("storage", "migrate", "--to", "files-local", "--apply", env=env)[0], 5)
        again = p.run("storage", "migrate", "--to", "db-local", "--apply", env=env)
        self.assertNotEqual(again[0], 0, "the pick is spent")

    def test_usage_errors_exit_2(self):
        p = self.recorded()
        self.assertEqual(p.run("storage", "migrate")[0], 2)
        self.assertEqual(p.run("storage", "migrate", "--to", "nope")[0], 2)
        self.assertEqual(p.run("storage", "migrate", "--resume", "--abort")[0], 2)
        self.assertEqual(p.human("storage", "set", "nope")[0], 2)


class TestFilesToDbAndBack(Base):
    def test_files_to_db_moves_the_record_and_flips_the_mode(self):
        p = self.recorded()
        code, out, err = p.human("storage", "migrate", "--to", "db-local", "--apply")
        self.assertEqual(code, 0, out + err)
        self.assertRecordInDb(p)
        self.assertEqual(p.files_under(".ai/reports", ".ai/state/logs", ".ai/state/handoff.md",
                                       ".ai/state/consent.jsonl"), [])
        self.assertIn("# riskrails storage db-local", p.read(".gitignore").decode())
        con = p.db()
        self.assertEqual({r[0] for r in con.execute("SELECT origin FROM consent")}, {"migrated"})
        self.assertEqual(con.execute("SELECT started_at, result FROM tasks").fetchone(),
                         ("2026-12-02T09:00:00Z", "closed"))
        self.assertEqual(con.execute("SELECT COUNT(*), COUNT(finished_at) FROM migrations").fetchone(), (1, 1))
        self.assertEqual(con.execute("SELECT COUNT(*) FROM migration_items WHERE moved_at IS NULL").fetchone()[0], 0)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM hot WHERE slot = 'session'").fetchone()[0], 0)
        con.close()
        self.assertTrue(any(n.startswith("storage-2") for n in os.listdir(p.path(".ai/local/backup"))))

    def test_the_backup_tar_holds_the_original_files(self):
        p = self.recorded()
        p.human("storage", "migrate", "--to", "db-local", "--apply")
        names = [n for n in os.listdir(p.path(".ai/local/backup")) if n.endswith(".tar")
                 and n != "storage-20200101T000000Z.tar"]
        self.assertEqual(len(names), 1)
        with tarfile.open(p.path(".ai/local/backup/" + names[0])) as tar:
            members = {m.name: tar.extractfile(m).read() for m in tar.getmembers() if m.isfile()}
        for rel, data in RECORD.items():
            self.assertEqual(members[rel], data.encode("utf-8"), rel)
        self.assertIn(rr_store.DB_REL, members)

    def test_the_session_is_backed_up_removed_and_never_copied(self):
        p = self.recorded()
        self.assertEqual(p.human("storage", "migrate", "--to", "db-local", "--apply")[0], 0)
        self.assertFalse(p.exists(SESSION_REL))
        names = [n for n in os.listdir(p.path(".ai/local/backup")) if n.endswith(".tar")
                 and n != "storage-20200101T000000Z.tar"]
        with tarfile.open(p.path(".ai/local/backup/" + names[0])) as tar:
            self.assertEqual(tar.extractfile(SESSION_REL).read(), SESSION.encode("utf-8"))
        con = p.db()
        self.assertEqual(con.execute("SELECT COUNT(*) FROM hot WHERE slot = 'session'").fetchone()[0], 0)
        con.close()
        self.assertEqual(p.human("storage", "migrate", "--to", "files-local", "--apply")[0], 0)
        self.assertFalse(p.exists(SESSION_REL))

    def test_a_tracked_session_is_left_in_place(self):
        p = self.recorded()
        p.git("add", "-f", SESSION_REL)
        p.git("commit", "-qm", "track the session")
        self.assertEqual(p.human("storage", "migrate", "--to", "db-local", "--apply")[0], 0)
        self.assertEqual(p.read(SESSION_REL), SESSION.encode("utf-8"))

    def prompt(self, p):
        payload = {"hook_event_name": "UserPromptSubmit", "session_id": "s1", "cwd": p.root, "prompt": "hello"}
        subprocess.run([os.path.join(ROOT, "hooks", "context-guard.py")], input=json.dumps(payload), text=True,
                       capture_output=True, env=dict(p.env, AI_CONTEXT_GUARD_STATE=p.path(".ai/local/cg")),
                       cwd=p.root, check=False)

    def test_the_hook_writes_the_session_to_the_database_after_a_move(self):
        p = self.recorded()
        self.assertEqual(p.human("storage", "migrate", "--to", "db-local", "--apply")[0], 0)
        code, out, err = p.human("start", "--goal", "g", "--workflow", "feature", "--files", "a.py", "--tests", "t",
                                 *ZERO)
        self.assertEqual(code, 0, out + err)
        self.prompt(p)
        self.assertFalse(p.exists(SESSION_REL))
        con = p.db()
        row = con.execute("SELECT body FROM hot WHERE slot = 'session'").fetchone()
        con.close()
        self.assertEqual(json.loads(bytes(row[0]))["last_prompt"], "hello")

    def test_a_files_task_in_flight_keeps_the_session_in_the_file(self):
        p = self.project()
        code, out, err = p.human("start", "--goal", "g", "--workflow", "feature", "--files", "a.py", "--tests", "t",
                                 *ZERO)
        self.assertEqual(code, 0, out + err)
        self.prompt(p)
        self.assertEqual(json.loads(p.read(SESSION_REL))["last_prompt"], "hello")

    def test_running_it_twice_says_so_and_writes_nothing(self):
        p = self.recorded()
        p.human("storage", "migrate", "--to", "db-local", "--apply")
        before = p.everything()
        code, out, _ = p.human("storage", "migrate", "--to", "db-local", "--apply")
        self.assertEqual(code, 0)
        self.assertIn("nothing to migrate — mode already db-local", out)
        self.assertEqual(p.everything(), before)
        self.assertEqual(p.count("migrations"), 1)

    def test_the_round_trip_files_db_files_is_byte_identical(self):
        p = self.recorded()
        names = (".ai/reports", ".ai/state/logs", ".ai/state/handoff.md", ".ai/state/consent.jsonl")
        before = p.hashes(*names)
        self.assertEqual(p.human("storage", "migrate", "--to", "db-local", "--apply")[0], 0)
        self.assertEqual(p.human("storage", "migrate", "--to", "files-local", "--apply")[0], 0)
        self.assertEqual(p.hashes(*names), dict(before, **{".ai/state/logs/.gitignore": sha(b"*\n")}))
        self.assertEqual(oct(os.stat(p.path(".ai/state/handoff.md")).st_mode & 0o777), "0o600")
        self.assertEqual(oct(os.stat(p.path(".ai/state/consent.jsonl")).st_mode & 0o777), "0o600")
        self.assertEqual(json.loads(p.read(rr_store.MODE_REL))["mode"], "files-local")
        self.assertEqual(p.human("storage", "migrate", "--to", "files-local", "--apply")[1].strip().splitlines()[-1],
                         "nothing to migrate — mode already files-local")

    def test_a_journal_without_a_final_newline_gets_one(self):
        p = self.project()
        p.write(".ai/reports/%s/events.jsonl" % TASK, '{"event":"a"}\n{"event":"b"}')
        self.assertEqual(p.human("storage", "migrate", "--to", "db-local", "--apply")[0], 0)
        self.assertEqual(p.count("journal"), 2)
        self.assertEqual(p.human("storage", "migrate", "--to", "files-local", "--apply")[0], 0)
        self.assertEqual(p.read(".ai/reports/%s/events.jsonl" % TASK), b'{"event":"a"}\n{"event":"b"}\n')

    def test_going_to_files_over_a_different_file_is_refused(self):
        p = self.recorded()
        p.human("storage", "migrate", "--to", "db-local", "--apply")
        p.write(".ai/reports/%s/task.md" % TASK, "someone wrote this since\n")
        code, _, err = p.human("storage", "migrate", "--to", "files-local", "--apply")
        self.assertEqual(code, 9)
        self.assertIn("differs from the database's copy", err)
        self.assertEqual(p.read(".ai/reports/%s/task.md" % TASK), b"someone wrote this since\n")


class TestNeverTouches(Base):
    def test_the_never_touch_tree_is_identical_after_both_moves(self):
        p = self.recorded()
        p.git("add", "-A")
        keep = {rel: sha(p.read(rel)) for rel in UNTOUCHED}
        git_before = {rel: sha(p.read(rel)) for rel in p.files_under(".git") if not rel.endswith(("/index", ".lock"))}
        for target in ("db-local", "files-shared-light"):
            self.assertEqual(p.human("storage", "migrate", "--to", target, "--apply")[0], 0)
            self.assertEqual({rel: sha(p.read(rel)) for rel in UNTOUCHED}, keep, target)
        git_after = {rel: sha(p.read(rel)) for rel in p.files_under(".git") if not rel.endswith(("/index", ".lock"))}
        self.assertEqual(git_after, git_before)
        self.assertTrue(p.exists(".ai/local/backup/storage-20200101T000000Z.tar"))
        self.assertEqual(set(p.files_under(".ai/policies")), {".ai/policies/testing.md", rr_store.MODE_REL})

    def test_tracked_files_are_copied_listed_and_left_in_place(self):
        p = self.recorded()
        tracked = (".ai/reports/%s/task.md" % TASK, ".ai/reports/%s/review.md" % TASK)
        p.git("add", "-f", *tracked)
        p.git("commit", "-qm", "track two")
        code, out, err = p.human("storage", "migrate", "--to", "db-local", "--apply")
        self.assertEqual(code, 0, err)
        for rel in tracked:
            self.assertEqual(p.read(rel), RECORD[rel].encode("utf-8"))
        self.assertIn("git rm -r --cached -- .ai/reports/%s" % TASK, out)
        self.assertFalse(p.exists(".ai/reports/%s/events.jsonl" % TASK))
        self.assertEqual(p.git("status", "--porcelain", "--", ".ai/reports").strip(), "")
        self.assertRecordInDb(p)
        con = p.db()
        self.assertEqual(con.execute("SELECT COUNT(*) FROM migration_items WHERE tracked = 1").fetchone()[0], 2)
        con.close()


class TestRefusals(Base):
    def test_a_task_in_flight_is_refused_with_the_spec_text(self):
        p = self.recorded()
        p.write(".ai/state/state.json", json.dumps({"task_id": LIVE, "current_stage": "build"}))
        before = p.everything()
        code, _, err = p.human("storage", "migrate", "--to", "db-local", "--apply")
        self.assertEqual(code, 9)
        self.assertIn("STORAGE_REFUSED — task %s is in flight in the files store: 'state.py close' (or 'close "
                      "--abandon') first; a task finishes in the store it started in" % LIVE, err)
        self.assertEqual(p.everything(), before)
        self.assertFalse(p.exists(rr_store.DB_REL))
        self.assertEqual(p.human("storage", "migrate", "--to", "db-local")[0], 9)
        self.assertEqual(p.human("storage", "set", "files-local")[0], 9)

    def test_an_open_decision_is_refused(self):
        p = self.recorded()
        p.write(".ai/policies/dialog.json", json.dumps({"enabled": True}))
        p.write(".ai/state/decision.json", json.dumps({"schema": 1, "open": [{"id": "D7", "kind": "plain", "options": []}]}))
        code, _, err = p.human("storage", "migrate", "--to", "db-local", "--apply")
        self.assertEqual(code, 9)
        self.assertIn("decision D7 is open", err)
        self.assertFalse(p.exists(rr_store.DB_REL))

    def test_a_task_in_flight_in_the_database_is_refused_going_back(self):
        p = self.recorded()
        self.assertEqual(p.human("storage", "migrate", "--to", "db-local", "--apply")[0], 0)
        con = rr_store.connect(p.root, "state")
        rr_store.hot_put(con, "state", json.dumps({"task_id": LIVE}), task_id=LIVE)
        con.close()
        code, _, err = p.human("storage", "migrate", "--to", "files-local", "--apply")
        self.assertEqual(code, 9)
        self.assertIn("task %s is in flight in the db store" % LIVE, err)
        self.assertEqual(json.loads(p.read(rr_store.MODE_REL))["mode"], "db-local")

    def test_a_locked_database_exits_3_and_flips_nothing(self):
        p = self.recorded()
        rr_store.connect(p.root, "state").close()
        locker = sqlite3.connect(p.path(rr_store.DB_REL), isolation_level=None)
        self.addCleanup(locker.close)
        locker.execute("BEGIN IMMEDIATE")
        before = {rel: sha(p.read(rel)) for rel in RECORD}
        code, _, err = p.human("storage", "migrate", "--to", "db-local", "--apply")
        self.assertEqual(code, 3, err)
        self.assertNotIn("Traceback", err)
        self.assertFalse(p.exists(rr_store.MODE_REL))
        self.assertEqual({rel: sha(p.read(rel)) for rel in RECORD}, before)
        locker.execute("ROLLBACK")
        self.assertEqual(p.human("storage", "migrate", "--to", "db-local", "--apply")[0], 0)
        self.assertRecordInDb(p)

    def test_a_corrupt_database_exits_3_and_prints_the_restore_command(self):
        p = self.recorded()
        p.write(rr_store.DB_REL, b"this is not a sqlite file at all" * 40)
        code, _, err = p.human("storage", "migrate", "--to", "db-local", "--apply")
        self.assertEqual(code, 3)
        self.assertIn("corrupt", err)
        self.assertIn("tar -xf", err)
        self.assertIn("storage-20200101T000000Z.tar", err)
        self.assertFalse(p.exists(rr_store.MODE_REL))
        self.assertTrue(p.exists(".ai/reports/%s/task.md" % TASK))

    def test_a_target_other_than_the_unfinished_one_names_resume_and_abort(self):
        p = self.recorded()
        self.assertEqual(p.human("storage", "migrate", "--to", "db-local", "--apply",
                                 env={"AI_STORAGE_CRASH_AT": "M3"})[0], 86)
        code, _, err = p.human("storage", "migrate", "--to", "files-shared-full", "--apply")
        self.assertEqual(code, 9)
        self.assertIn("--resume", err)
        self.assertIn("--abort", err)

    def test_a_python_without_sqlite_refuses_a_database_mode(self):
        p = self.recorded()
        with InProcessRun(p) as run:
            with mock.patch.object(run.storage_cmd, "sqlite_problem", return_value="no sqlite3 here"):
                code, _, err = run.main("storage", "migrate", "--to", "db-local", "--apply")
        self.assertEqual(code, 9)
        self.assertIn("no sqlite3 here", err)
        self.assertFalse(p.exists(rr_store.DB_REL))

    def test_wal_is_refused_on_a_network_file_system(self):
        p = self.project()
        with InProcessRun(p) as run:
            with mock.patch.object(run.storage_cmd, "mount_fstype", return_value="nfs4"):
                code, _, err = run.main("storage", "set", "db-local")
            self.assertEqual(code, 9)
            self.assertIn("WAL", err)
            self.assertFalse(p.exists(rr_store.MODE_REL))
            self.assertIn("WAL", run.storage_cmd.wal_problem("/mnt/c/work/p") or "")


class TestCrashAndResume(Base):
    def crash_then_resume(self, phase):
        p = self.recorded()
        code, _, _ = p.human("storage", "migrate", "--to", "db-local", "--apply", env={"AI_STORAGE_CRASH_AT": phase})
        self.assertEqual(code, 86, phase)
        return p

    def test_a_crash_in_each_phase_is_finished_by_resume_without_loss_or_doubling(self):
        for phase in ("M2", "M3", "M4", "M5", "M6", "M7"):
            with self.subTest(phase=phase):
                p = self.crash_then_resume(phase)
                self.assertIn("migration: unfinished default -> db-local", p.run("storage", "show")[1])
                self.assertEqual(json.loads(p.run("storage", "show", "--json")[1])["migration"]["to_mode"], "db-local")
                code, out, err = p.human("storage", "migrate", "--resume")
                self.assertEqual(code, 0, out + err)
                self.assertRecordInDb(p)
                self.assertEqual(json.loads(p.read(rr_store.MODE_REL))["mode"], "db-local")
                self.assertEqual(p.files_under(".ai/reports", ".ai/state/handoff.md", ".ai/state/consent.jsonl"), [])
                self.assertNotIn("migration:", p.run("storage", "show")[1])
                con = p.db()
                self.assertEqual(con.execute("SELECT COUNT(*) FROM migration_items").fetchone()[0], 9)
                self.assertEqual(con.execute("SELECT COUNT(*) FROM migrations WHERE finished_at IS NULL").fetchone()[0],
                                 0)
                con.close()
                self.assertIn("nothing to migrate", p.human("storage", "migrate", "--to", "db-local", "--apply")[1])

    def test_a_crash_going_back_to_files_is_finished_by_resume_and_the_bytes_are_the_files(self):
        names = (".ai/reports", ".ai/state/logs", ".ai/state/handoff.md", ".ai/state/consent.jsonl")
        for phase in ("M2", "M3", "M4", "M5", "M6", "M7"):
            with self.subTest(phase=phase):
                p = self.recorded()
                before = p.hashes(*names)
                self.assertEqual(p.human("storage", "migrate", "--to", "db-local", "--apply")[0], 0)
                self.assertEqual(p.human("storage", "migrate", "--to", "files-shared-light", "--apply",
                                         env={"AI_STORAGE_CRASH_AT": phase})[0], 86)
                code, out, err = p.human("storage", "migrate", "--resume")
                self.assertEqual(code, 0, out + err)
                self.assertEqual(p.hashes(*names), dict(before, **{".ai/state/logs/.gitignore": sha(b"*\n")}))
                self.assertEqual(json.loads(p.read(rr_store.MODE_REL))["mode"], "files-shared-light")
                self.assertEqual(p.count("journal"), 2)
                self.assertEqual(p.count("migrations"), 2)

    def test_a_crash_in_the_preflight_leaves_no_trace_and_a_rerun_works(self):
        p = self.recorded()
        before = {rel: sha(p.read(rel)) for rel in list(RECORD) + list(UNTOUCHED)}
        self.assertEqual(p.human("storage", "migrate", "--to", "db-local", "--apply",
                                 env={"AI_STORAGE_CRASH_AT": "M1"})[0], 86)
        self.assertEqual({rel: sha(p.read(rel)) for rel in before}, before)
        self.assertFalse(p.exists(rr_store.MODE_REL))
        self.assertEqual(p.count("migrations"), 0)
        self.assertNotIn("migration:", p.run("storage", "show")[1])
        self.assertEqual(p.human("storage", "migrate", "--to", "db-local", "--apply")[0], 0)
        self.assertRecordInDb(p)

    def test_a_file_that_changed_between_the_copy_and_the_check_is_copied_again(self):
        p = self.crash_then_resume("M3")
        p.write(".ai/reports/%s/task.md" % TASK, "# task\nedited after the copy\n")
        with open(p.path(".ai/reports/%s/events.jsonl" % TASK), "ab") as fh:
            fh.write(b'{"ts":"2026-12-02T10:00:02Z","event":"c"}\n')
        self.assertEqual(p.human("storage", "migrate", "--resume")[0], 0)
        con = p.db()
        self.assertEqual(con.execute("SELECT body FROM docs WHERE name = 'task.md'").fetchone()[0],
                         b"# task\nedited after the copy\n")
        self.assertEqual(con.execute("SELECT COUNT(*) FROM journal").fetchone()[0], 3)
        con.close()

    def test_a_file_changed_after_the_check_is_kept_not_removed(self):
        p = self.crash_then_resume("M5")
        p.write(".ai/reports/%s/review.md" % TASK, "written after the copy was verified\n")
        code, out, _ = p.human("storage", "migrate", "--resume")
        self.assertEqual(code, 0)
        self.assertIn("kept, changed after it was verified: .ai/reports/%s/review.md" % TASK, out)
        self.assertEqual(p.read(".ai/reports/%s/review.md" % TASK), b"written after the copy was verified\n")

    def test_abort_before_the_flip_leaves_every_original_and_the_mode(self):
        p = self.crash_then_resume("M4")
        before = {rel: sha(p.read(rel)) for rel in RECORD}
        code, out, err = p.human("storage", "migrate", "--abort")
        self.assertEqual(code, 0, err)
        self.assertIn("aborted", out)
        self.assertEqual({rel: sha(p.read(rel)) for rel in RECORD}, before)
        self.assertFalse(p.exists(rr_store.MODE_REL))
        self.assertNotIn("migration:", p.run("storage", "show")[1])
        self.assertEqual(p.human("storage", "migrate", "--to", "db-local", "--apply")[0], 0)
        self.assertRecordInDb(p)

    def test_abort_after_the_flip_is_refused_and_names_resume(self):
        p = self.crash_then_resume("M5")
        code, _, err = p.human("storage", "migrate", "--abort")
        self.assertEqual(code, 9)
        self.assertIn("--resume", err)

    def test_nothing_to_resume_or_abort(self):
        p = self.recorded()
        self.assertIn("nothing to resume", p.human("storage", "migrate", "--resume")[1])
        self.assertIn("nothing to abort", p.human("storage", "migrate", "--abort")[1])


class TestSetCommand(Base):
    def test_set_writes_the_mode_file_and_the_block_when_no_data_moves(self):
        p = self.project()
        code, out, err = p.human("storage", "set", "files-shared-full")
        self.assertEqual(code, 0, err)
        data = json.loads(p.read(rr_store.MODE_REL))
        self.assertEqual((data["schema"], data["mode"], data["via"], data["set_by"]),
                         (1, "files-shared-full", "unattended", "Ivan Test"))
        self.assertRegex(data["set_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertNotIn("project_id", data)
        self.assertEqual(p.read(".gitignore").decode().splitlines()[-5:], rr_store.gitignore_block("files-shared-full"))
        self.assertIn("files-shared-full", out)
        self.assertEqual(p.human("storage", "set", "files-shared-full")[1].strip(),
                         "nothing to set — mode already files-shared-full")

    def test_a_shared_database_mode_gets_a_project_id(self):
        p = self.project()
        self.assertEqual(p.human("storage", "set", "db-shared")[0], 0)
        pid = json.loads(p.read(rr_store.MODE_REL))["project_id"]
        self.assertRegex(pid, r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$")
        self.assertEqual(p.human("storage", "set", "files-local")[0], 0)
        self.assertEqual(json.loads(p.read(rr_store.MODE_REL))["project_id"], pid)

    def test_set_refuses_when_data_would_move_and_names_migrate(self):
        p = self.recorded()
        before = p.everything()
        code, _, err = p.human("storage", "set", "db-local")
        self.assertEqual(code, 9)
        self.assertIn("storage migrate --to db-local", err)
        self.assertIn("moves no data", err)
        self.assertEqual(p.everything(), before)

    def test_set_between_two_files_modes_moves_nothing_even_with_a_record(self):
        p = self.recorded()
        self.assertEqual(p.human("storage", "set", "files-shared-full")[0], 0)
        self.assertEqual(p.hashes(".ai/reports")[".ai/reports/%s/task.md" % TASK], sha(RECORD[
            ".ai/reports/%s/task.md" % TASK].encode()))


class TestGitignoreBlock(Base):
    def block(self, p):
        return p.read(".gitignore").decode("utf-8")

    def test_an_identical_block_is_not_written_again(self):
        p = self.project()
        self.assertEqual(p.human("storage", "set", "files-local")[0], 0)
        os.remove(p.path(rr_store.MODE_REL))
        stamp = os.stat(p.path(".gitignore")).st_mtime_ns
        before = p.read(".gitignore")
        code, out, _ = p.human("storage", "set", "files-local")
        self.assertEqual(code, 0)
        self.assertIn("already in place", out)
        self.assertEqual((p.read(".gitignore"), os.stat(p.path(".gitignore")).st_mtime_ns), (before, stamp))

    def test_a_managed_block_of_another_mode_is_replaced_in_place(self):
        p = self.project()
        p.write(".gitignore", ".ai/local/\n")
        p.human("storage", "set", "files-local")
        p.write(".gitignore", self.block(p) + "after.txt\n")
        p.human("storage", "set", "files-shared-full")
        text = self.block(p)
        self.assertEqual(text.count("# riskrails storage "), 1)
        self.assertIn("# riskrails storage files-shared-full", text)
        self.assertTrue(text.endswith("after.txt\n"))
        self.assertLess(text.index(BLOCK_END), text.index("after.txt"))

    def test_a_hand_edited_block_exits_9_and_prints_the_expected_block(self):
        p = self.project()
        p.human("storage", "set", "files-local")
        os.remove(p.path(rr_store.MODE_REL))
        p.write(".gitignore", self.block(p).replace(".ai/state/logs/", ".ai/state/logs/\nmy-own-line"))
        before = p.read(".gitignore")
        code, _, err = p.human("storage", "set", "files-shared-full")
        self.assertEqual(code, 9)
        self.assertIn("edited by hand", err)
        self.assertIn("# riskrails storage files-shared-full", err)
        self.assertIn(BLOCK_END, err)
        self.assertEqual(p.read(".gitignore"), before)
        self.assertFalse(p.exists(rr_store.MODE_REL))

    def test_a_symlinked_gitignore_is_refused(self):
        p = self.project()
        real = os.path.join(p.tmp, "elsewhere-ignore")
        with open(real, "w", encoding="utf-8") as fh:
            fh.write(".ai/local/\n")
        os.remove(p.path(".gitignore"))
        os.symlink(real, p.path(".gitignore"))
        code, _, err = p.human("storage", "set", "files-local")
        self.assertEqual(code, 9)
        self.assertIn("symlink", err)
        with open(real, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), ".ai/local/\n")

    def test_crlf_line_endings_are_kept(self):
        p = self.project()
        p.write(".gitignore", b".ai/local/\r\n.ai/state/\r\n")
        self.assertEqual(p.human("storage", "set", "files-local")[0], 0)
        data = p.read(".gitignore")
        self.assertEqual(data.count(b"\n"), data.count(b"\r\n"))
        self.assertIn(b"# end riskrails storage\r\n", data)
        self.assertEqual(p.human("storage", "set", "files-shared-full")[0], 0)
        data = p.read(".gitignore")
        self.assertEqual(data.count(b"\n"), data.count(b"\r\n"))
        self.assertIn(b"!.ai/reports/\r\n", data)

    def test_an_override_found_by_check_ignore_exits_1_and_names_the_file_and_line(self):
        p = self.project()
        p.write("docs/sdlc/intent/.gitignore", "!*.questions.md\n")
        before = p.read(".gitignore")
        code, _, err = p.human("storage", "set", "db-local")
        self.assertEqual(code, 1, err)
        self.assertIn("docs/sdlc/intent/.gitignore:1", err)
        self.assertEqual(p.read(".gitignore"), before)
        self.assertFalse(p.exists(rr_store.MODE_REL))

    def test_the_written_block_is_honoured_by_git(self):
        p = self.project()
        p.write(".gitignore", "")
        self.assertEqual(p.human("storage", "set", "files-shared-full")[0], 0)
        p.write(".ai/reports/x/task.md", "x\n")
        p.write(".ai/state/logs/x/x.log", "x\n")
        status = p.git("status", "--porcelain", "-uall")
        self.assertIn(".ai/reports/x/task.md", status)
        self.assertNotIn(".ai/state/logs/x/x.log", status)

    def test_outside_a_git_work_tree_it_says_nothing_was_verified(self):
        p = self.project(git=False)
        code, out, err = p.human("storage", "set", "files-local")
        self.assertEqual(code, 0, err)
        self.assertIn("nothing verified", out)
        self.assertIn("# riskrails storage files-local", self.block(p))


class InProcessRun:
    """state.py's main() inside this process, so a patch sees what the command calls."""

    def __init__(self, project):
        self.project = project
        self.storage_cmd = self.cli = None

    def __enter__(self):
        for name in [n for n in sys.modules if n == "rr_store" or n.startswith("rr_state")]:
            del sys.modules[name]
        from rr_state import cli, fs, storage_cmd  # pylint: disable=import-outside-toplevel
        fs.ENTRY = STATE
        self.cli, self.storage_cmd = cli, storage_cmd
        return self

    def __exit__(self, *exc):
        sys.modules["rr_store"] = rr_store
        return False

    def main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        code = 0
        env = dict(self.project.env, AI_UNATTENDED="1", AI_STORAGE_BUSY_MS="300")
        with mock.patch.object(sys, "argv", ["state.py", "--root", self.project.root] + list(args)), \
                mock.patch.dict(os.environ, env, clear=True), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                self.cli.main()
            except SystemExit as exc:
                code = exc.code or 0
        return code, out.getvalue(), err.getvalue()


class TestNoTransactionAcrossASubprocess(Base):
    def test_no_write_transaction_is_open_while_git_tar_or_python_runs(self):
        p = self.recorded()
        p.git("add", "-f", ".ai/reports/%s/task.md" % TASK)
        seen, connections = [], []
        with InProcessRun(p) as run:
            real_run, real_connect = subprocess.run, run.storage_cmd.rr_store.connect

            def watch_connect(root, role):
                con = real_connect(root, role)
                connections.append(con)
                return con

            def watch_run(*args, **kwargs):
                seen.append([c.depth for c in connections if not _closed(c)])    # write_txn's nesting depth
                return real_run(*args, **kwargs)  # pylint: disable=subprocess-run-check  # a pass-through

            with mock.patch.object(run.storage_cmd.rr_store, "connect", watch_connect), \
                    mock.patch.object(run.storage_cmd.subprocess, "run", watch_run):
                code, _, err = run.main("storage", "migrate", "--to", "db-local", "--apply")
        self.assertEqual(code, 0, err)
        self.assertGreaterEqual(len(seen), 3)
        self.assertFalse(any(any(flags) for flags in seen), seen)


def _closed(con):
    try:
        con.execute("SELECT 1")
        return False
    except sqlite3.ProgrammingError:
        return True


class TestMemoryPackages(Base):
    """The memory record's packages (.ai/memory/*.jsonl) move with the rest: entries and seals in the database,
    the files byte for byte on the way back."""

    def with_packages(self, bad=False):
        legacy = tempfile.mkdtemp(prefix="migrate-legacy-")
        self.addCleanup(shutil.rmtree, legacy, True)
        src = os.path.join(ROOT, "tests", "fixtures", "memory", "legacy-reports")
        for name in os.listdir(src):
            shutil.copytree(os.path.join(src, name), os.path.join(legacy, ".ai", "reports", name))
        entries = memory_store.FileHistory(legacy).all_entries()
        half = len(entries) // 2
        header = memory_store.mf.package_header("2026-Q4", "vanssa", "aaa1", "2026-11-01T00:00:00Z")
        p = self.recorded()
        names = ("2026-Q4.vanssa.aaa1.jsonl", "2026-Q4.vanssa.aaa2.jsonl")
        raw = {names[0]: memory_store.mf.render_package(header, entries[:half]),
               names[1]: memory_store.mf.render_package(dict(header, batch="aaa2"), entries[half:])}
        for name, data in raw.items():
            p.write(".ai/memory/" + name, data)
        if bad:
            p.write(".ai/memory/2026-Q4.vanssa.bad.jsonl", "not a package\n")
        return p, raw, len(entries)

    def packages_on_disk(self, p):
        if not p.exists(".ai/memory"):
            return {}
        return {n: p.read(".ai/memory/" + n) for n in sorted(os.listdir(p.path(".ai/memory")))}

    def test_files_to_db_moves_both_packages_and_removes_the_files(self):
        p, _, total = self.with_packages()
        code, out, err = p.human("storage", "migrate", "--to", "db-local", "--apply")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.packages_on_disk(p), {})
        self.assertEqual(p.count("entries"), total)
        self.assertGreater(p.count("seals"), 0)
        self.assertEqual(p.count("migration_items"), 9 + 2)
        self.assertTrue(p.exists(".ai/local/memory/config.json"))
        backup = os.path.join(p.path(".ai/local/backup"), sorted(os.listdir(p.path(".ai/local/backup")))[-1])
        with tarfile.open(backup) as tar:
            self.assertIn(".ai/memory/2026-Q4.vanssa.aaa1.jsonl", tar.getnames())

    def test_the_round_trip_gives_the_package_bytes_back(self):
        p, raw, _ = self.with_packages()
        self.assertEqual(p.human("storage", "migrate", "--to", "db-local", "--apply")[0], 0)
        code, out, err = p.human("storage", "migrate", "--to", "files-shared-light", "--apply")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.packages_on_disk(p), raw)

    def test_a_crash_at_m3_or_m6_is_finished_by_resume_without_duplicates(self):
        for phase in ("M3", "M6"):
            with self.subTest(phase=phase):
                p, raw, total = self.with_packages()
                code, _, _ = p.human("storage", "migrate", "--to", "db-local", "--apply",
                                     env={"AI_STORAGE_CRASH_AT": phase})
                self.assertEqual(code, 86)
                code, out, err = p.human("storage", "migrate", "--resume")
                self.assertEqual(code, 0, out + err)
                self.assertEqual(self.packages_on_disk(p), {})
                self.assertEqual(p.count("entries"), total)
                self.assertEqual(p.human("storage", "migrate", "--to", "files-shared-light", "--apply")[0], 0)
                self.assertEqual(self.packages_on_disk(p), raw)

    def test_a_package_with_a_bad_line_is_refused_at_the_dry_run(self):
        p, _, _ = self.with_packages(bad=True)
        before = p.everything()
        code, out, err = p.human("storage", "migrate", "--to", "db-local")
        self.assertEqual(code, 9, out + err)
        self.assertIn(".ai/memory/2026-Q4.vanssa.bad.jsonl line 1", out + err)
        self.assertEqual(p.human("storage", "migrate", "--to", "db-local", "--apply")[0], 9)
        self.assertEqual(p.everything(), before)

    def test_a_tracked_package_is_copied_listed_and_left_in_place(self):
        p, raw, total = self.with_packages()
        p.git("add", "-f", ".ai/memory")
        p.git("commit", "-qm", "track memory")
        code, out, err = p.human("storage", "migrate", "--to", "db-local", "--apply")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.packages_on_disk(p), raw)
        self.assertIn("git rm -r --cached --", out)
        self.assertIn(".ai/memory/2026-Q4.vanssa.aaa1.jsonl", out)
        self.assertEqual(p.count("entries"), total)


class TestShowAndExport(Base):
    def test_export_of_a_db_project_without_consent_skips_the_empty_item(self):
        p = self.project()
        p.write(".ai/reports/%s/task.md" % TASK, "# task\n")
        self.assertEqual(p.human("storage", "migrate", "--to", "db-local", "--apply")[0], 0)
        code, out, _ = p.run("storage", "export", "--all")
        self.assertEqual(code, 0)
        self.assertNotIn("consent.jsonl", out)
        self.assertEqual(p.run("storage", "export", "--consent")[0], 1)


if __name__ == "__main__":
    unittest.main()
