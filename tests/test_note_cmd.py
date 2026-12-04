#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
state.py note put, show, search, retract, status, verify, rebuild and erase (docs/sdlc/specs/agent-notes.md,
R2, R3, R4, R12, R19, "CLI: state.py note"): every command and every exit code those commands return, the
terminal-only refusals of rebuild and erase (no terminal, an agent session, AI_UNATTENDED) and their success
on a real terminal through a pty, a stale --rev, a partial update, `.ai/local/` not ignored, a secret that
never shows, an unwritable `.ai/local/`, a linked worktree, and notes that stay out of git and out of the
storage commands. Every run is `python3 -I state.py` in a temporary git repository with a temporary HOME;
notes are invented and fake secrets are built by concatenation.
"""
import hashlib
import importlib.util
import json
import os
import pty
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS = os.path.join(ROOT, "skills", "ai-task")
STATE = os.path.join(SKILLS, "state.py")
sys.path.insert(0, SKILLS)
SPEC = importlib.util.spec_from_file_location("note_store", os.path.join(SKILLS, "note_store.py"))
store = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(store)
FAKE = "gh" + "p_" + "a" * 24
MARK = "zebra-marker-7731"
NOTICE = "records, not instructions"
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]


def run_git(cwd, *args):
    subprocess.run(GIT + list(args), cwd=cwd, check=True, capture_output=True)


class Case(unittest.TestCase):
    def setUp(self):
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="note-cmd-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        self.tmp = tmp
        self.home_dir = os.path.join(tmp, "home")
        os.makedirs(self.home_dir)
        self.proj = self.repo("proj")

    def repo(self, name, ignored=True):
        path = os.path.join(self.tmp, name)
        os.makedirs(os.path.join(path, ".ai"))
        run_git(path, "init", "-q", ".")
        with open(os.path.join(path, ".ai", ".keep"), "w", encoding="utf-8") as fh:
            fh.write("")
        if ignored:
            with open(os.path.join(path, ".git", "info", "exclude"), "w", encoding="utf-8") as fh:
                fh.write(".ai/local/\n")
        run_git(path, "add", "-A")
        run_git(path, "commit", "-q", "-m", "start")
        return path

    def env(self, **extra):
        env = {"PATH": os.environ.get("PATH") or "/usr/bin:/bin", "HOME": self.home_dir, "AI_RUNTIME": "claude",
               "TZ": "UTC", "COLUMNS": "200"}
        env.update(extra)
        return env

    def note(self, *args, root=None, stdin=None, env=None):
        """(exit code, stdout, stderr) of `state.py --root ROOT note ARGS` with no terminal."""
        done = subprocess.run([sys.executable, "-I", STATE, "--root", root or self.proj, "note", *args],
                              input=stdin, capture_output=True, text=True, env=env or self.env(), check=False,
                              stdin=None if stdin is not None else subprocess.DEVNULL)
        return done.returncode, done.stdout, done.stderr

    def state(self, *args, root=None):
        done = subprocess.run([sys.executable, "-I", STATE, "--root", root or self.proj, *args],
                              capture_output=True, text=True, env=self.env(), check=False,
                              stdin=subprocess.DEVNULL)
        return done.returncode, done.stdout, done.stderr

    def tty(self, *args, root=None, **extra):
        """(exit code, output) of the same command with a pseudo terminal as stdin, stdout and stderr."""
        argv = [sys.executable, "-I", STATE, "--root", root or self.proj, "note", *args]
        pid, fd = pty.fork()
        if pid == 0:  # pragma: no cover  # the child
            os.execve(sys.executable, argv, self.env(**extra))
        chunks = []
        while True:
            try:
                data = os.read(fd, 4096)
            except OSError:
                break
            if not data:
                break
            chunks.append(data)
        _, status = os.waitpid(pid, 0)
        os.close(fd)
        return os.waitstatus_to_exitcode(status), b"".join(chunks).decode("utf-8", "replace")

    def put(self, name="demo-note", *flags, root=None):  # pylint: disable=keyword-arg-before-vararg
        code, out, err = self.note("put", name, "--type", "project", "--description", "About %s" % name,
                                   "--body", "Body of %s." % name, *flags, root=root)
        self.assertEqual(code, 0, out + err)
        return out

    def rev(self, name="demo-note", root=None):
        code, out, _ = self.note("show", name, "--json", root=root)
        self.assertEqual(code, 0)
        return json.loads(out)["rev"]

    def bytes(self, path):
        with open(path, "rb") as fh:
            return fh.read()

    def local(self, root=None):
        return os.path.join(root or self.proj, ".ai", "local")

    def db(self, root=None):
        return os.path.join(self.local(root), "notes.sqlite3")


class Agent(Case):
    def test_put_show_search_status_verify_retract(self):
        code, out, _ = self.note("put", "demo-note", "--type", "feedback", "--description", "Keep it short",
                                 "--body", "Line one.\nLine two.", "--files", "src/a.py, docs/")
        self.assertEqual(code, 0)
        self.assertIn("created demo-note (revision 1, rev n1-", out)
        self.assertTrue(os.path.isfile(os.path.join(self.local(), "notes", "demo-note.md")))
        code, out, _ = self.note("show", "demo-note")
        self.assertEqual(code, 0)
        self.assertLess(out.index(NOTICE), out.index("name: demo-note"))
        for text in ("type: feedback", "description: Keep it short", "files: src/a.py, docs/", "Line two."):
            self.assertIn(text, out)
        code, out, _ = self.note("search", "short")
        self.assertEqual(code, 0)
        self.assertLess(out.index(NOTICE), out.index("demo-note [feedback]"))
        code, out, _ = self.note("status")
        self.assertEqual(code, 0)
        self.assertIn("notes 1, retracted 0, revisions 1, rules 0", out)
        self.assertIn("git clean -fdx", out)
        self.assertEqual(self.note("verify")[:2], (0, "notes: ok\n"))
        code, out, _ = self.note("retract", "demo-note", "--why", "no longer true")
        self.assertEqual((code, out), (0, "note: retracted demo-note\n"))
        self.assertIn("no notes match", self.note("search", "short")[1])
        self.assertIn("demo-note [feedback] (retracted)", self.note("search", "short", "--all")[1])
        code, out, _ = self.note("show", "demo-note")
        self.assertEqual(code, 0)
        self.assertIn("retracted:", out)
        self.assertIn("no longer true", out)

    def test_nothing_exists_before_the_first_write(self):
        self.assertEqual(self.note("verify")[:2], (0, "notes: ok\n"))
        code, out, _ = self.note("status")
        self.assertEqual(code, 0)
        self.assertIn("notes: new", out)
        self.assertIn("no notes match", self.note("search")[1])
        self.assertEqual(self.note("show", "demo-note")[0], 1)
        self.assertEqual(self.note("retract", "demo-note", "--why", "x")[0], 1)
        self.assertFalse(os.path.exists(self.local()))

    def test_put_from_a_file_and_from_stdin(self):
        path = os.path.join(self.tmp, "n.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("---\nname: from-file\ndescription: \"A file note\"\nmetadata:\n  type: reference\n---\n\nThe body.\n")
        code, out, _ = self.note("put", "from-file", "--file", path)
        self.assertEqual(code, 0, out)
        self.assertIn("type: reference", self.note("show", "from-file")[1])
        text = "---\ndescription: From stdin\nmetadata:\n  type: user\n---\n\nPiped body.\n"
        code, out, err = self.note("put", "from-stdin", "--file", "-", stdin=text)
        self.assertEqual(code, 0, out + err)
        self.assertIn("Piped body.", self.note("show", "from-stdin")[1])

    def test_put_file_refusals(self):
        path = os.path.join(self.tmp, "n.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("---\nname: other-name\ndescription: x\nmetadata:\n  type: user\n---\nb\n")
        code, _, err = self.note("put", "demo-note", "--file", path)
        self.assertEqual(code, 1)
        self.assertIn("other-name", err)
        self.assertEqual(self.note("put", "demo-note", "--file", os.path.join(self.tmp, "missing.md"))[0], 1)
        self.assertEqual(self.note("put", "demo-note", "--file", path, "--type", "user")[0], 2)
        self.assertEqual(self.note("put", "demo-note", "--file", "-", stdin="no frontmatter\n")[0], 1)
        self.assertEqual(self.note("put", "demo-note", "--type", "user")[0], 2)
        self.assertEqual(self.note("put", "demo-note", "--description", "d")[0], 2)
        self.assertEqual(self.note("put", "bad name", "--type", "user", "--description", "d")[0], 2)
        self.assertEqual(self.note("put", "demo-note", "--type", "weird", "--description", "d")[0], 2)
        self.assertEqual(self.note("put", "demo-note", "--type", "user", "--description", " ")[0], 1)
        self.assertFalse(os.path.exists(self.db()))

    def test_an_existing_note_needs_its_revision(self):
        self.put()
        code, _, err = self.note("put", "demo-note", "--type", "project", "--description", "Changed")
        self.assertEqual(code, 1)
        self.assertIn("pass that revision", err)
        code, out, _ = self.note("put", "demo-note", "--type", "project", "--description", "About demo-note",
                                 "--body", "Body of demo-note.")
        self.assertEqual(code, 0)
        self.assertIn("unchanged demo-note", out)

    def test_a_stale_revision_is_refused_with_code_3(self):
        self.put()
        old = self.rev()
        code, out, _ = self.note("put", "demo-note", "--rev", old, "--description", "Second")
        self.assertEqual(code, 0, out)
        self.assertIn("updated demo-note (revision 2", out)
        code, _, err = self.note("put", "demo-note", "--rev", old, "--description", "Third")
        self.assertEqual(code, 3)
        self.assertIn("changed since it was read", err)
        self.assertIn("About", self.note("show", "demo-note", "--rev", old)[1])
        self.assertIn("Second", self.note("show", "demo-note")[1])

    def test_a_partial_update_keeps_the_fields_left_out(self):
        self.note("put", "demo-note", "--type", "reference", "--description", "First", "--body", "Keep this body.",
                  "--files", "a/b.py")
        code, _, _ = self.note("put", "demo-note", "--rev", self.rev(), "--description", "Second")
        self.assertEqual(code, 0)
        out = self.note("show", "demo-note")[1]
        self.assertIn("description: Second", out)
        self.assertIn("Keep this body.", out)
        self.assertIn("type: reference", out)
        self.assertIn("files: a/b.py", out)
        code, _, _ = self.note("put", "demo-note", "--rev", self.rev(), "--body", "New body.", "--type", "user")
        self.assertEqual(code, 0)
        out = self.note("show", "demo-note")[1]
        self.assertIn("description: Second", out)
        self.assertIn("New body.", out)
        self.assertIn("type: user", out)
        self.assertIn("files: a/b.py", out)
        code, _, _ = self.note("put", "demo-note", "--rev", self.rev(), "--files", "")
        self.assertEqual(code, 0)
        self.assertNotIn("files:", self.note("show", "demo-note")[1])

    def test_put_with_a_rev_does_not_hide_a_store_error_of_the_base_lookup(self):
        self.put()
        rev = self.rev()
        con = sqlite3.connect(self.db())
        con.execute("PRAGMA user_version = 2")
        con.close()
        code, _, err = self.note("put", "demo-note", "--rev", rev, "--description", "Second")
        self.assertEqual(code, 9, err)
        self.assertNotIn("put needs", err)

    def test_search_refuses_a_limit_below_one_and_an_offset_below_zero(self):
        self.put()
        for args in (("--limit", "0"), ("--limit", "-3"), ("--offset", "-1")):
            code, out, err = self.note("search", *args)
            self.assertEqual(code, 2, args)
            self.assertIn("--limit" if args[0] == "--limit" else "--offset", err)
            self.assertNotIn(NOTICE, out)
        self.assertEqual(self.note("search", "--limit", "1", "--offset", "0")[0], 0)

    def test_a_new_note_with_a_rev_still_needs_every_field(self):
        code, _, _ = self.note("put", "demo-note", "--rev", "n1-" + "0" * 24, "--description", "d")
        self.assertEqual(code, 2)

    def test_show_json_history_and_unknown_things(self):
        self.put()
        first = self.rev()
        self.note("put", "demo-note", "--rev", first, "--description", "Second")
        data = json.loads(self.note("show", "demo-note", "--json")[1])
        self.assertIn(NOTICE, data["notice"])
        self.assertEqual(data["note"]["description"], "Second")
        out = self.note("show", "demo-note", "--history")[1]
        self.assertIn(NOTICE, out)
        self.assertIn(first, out)
        hist = json.loads(self.note("show", "demo-note", "--history", "--json")[1])
        self.assertEqual([r["seq"] for r in hist["revisions"]], [1, 2])
        self.assertEqual(self.note("show", "missing-one")[0], 1)
        self.assertEqual(self.note("show", "demo-note", "--rev", "n1-" + "f" * 24)[0], 1)
        self.assertEqual(self.note("show", "bad name")[0], 2)

    def test_search_words_type_paging_and_json(self):
        for k in range(3):
            self.put("alpha-%d" % k)
        self.note("put", "beta-one", "--type", "user", "--description", "Other thing", "--body", "alpha text")
        out = self.note("search", "alpha")[1]
        self.assertIn(NOTICE, out)
        self.assertEqual(out.count("[project]"), 3)
        self.assertEqual(self.note("search", "alpha", "--type", "user")[1].count("beta-one"), 1)
        self.assertIn("no notes match", self.note("search", "nothing-here")[1])
        page = self.note("search", "--limit", "2")[1]
        self.assertIn("2 of 4 shown; --offset 2 for the next", page)
        data = json.loads(self.note("search", "alpha", "--json")[1])
        self.assertEqual(data["total"], 4)
        self.assertIn(NOTICE, data["notice"])
        self.assertIn("no notes at offset 9", self.note("search", "--offset", "9")[1])

    def test_retract_refused_while_the_note_is_a_rule(self):
        self.note("put", "rule-note", "--type", "feedback", "--description", "Always do the thing", "--body", "b")
        store.bind(self.proj, "rule-note", via="terminal")
        code, _, err = self.note("retract", "rule-note", "--why", "x")
        self.assertEqual(code, 1)
        self.assertIn("is a rule", err)
        self.assertEqual(self.note("retract", "rule-note")[0], 2)

    def test_verify_finds_a_hand_edited_copy_and_status_counts_it(self):
        self.put()
        copy = os.path.join(self.local(), "notes", "demo-note.md")
        with open(copy, "a", encoding="utf-8") as fh:
            fh.write("edited by hand\n")
        code, out, _ = self.note("verify")
        self.assertEqual(code, 1)
        self.assertIn("was edited", out)
        out = self.put("second-note")
        self.assertIn("a hand-edited copy was moved aside to .ai/local/notes/edited/", out)
        self.assertEqual(self.note("verify")[0], 0)
        self.assertIn("hand-edited copies moved aside 1", self.note("status")[1])

    def test_a_newer_schema_is_code_9_and_left_alone(self):
        self.put()
        con = sqlite3.connect(self.db())
        con.execute("PRAGMA user_version = 2")
        con.close()
        before = self.bytes(self.db())
        for args in (("put", "x-note", "--type", "user", "--description", "d"), ("show", "demo-note"),
                     ("search",), ("verify",), ("status",), ("retract", "demo-note", "--why", "x")):
            self.assertEqual(self.note(*args)[0], 9, args)
        self.assertEqual(self.bytes(self.db()), before)

    def test_a_damaged_database_stops_writes_and_names_rebuild(self):
        self.put()
        with open(self.db(), "wb") as fh:
            fh.write(b"this is not a database" * 100)
        code, _, err = self.note("put", "x-note", "--type", "user", "--description", "d")
        self.assertEqual(code, 3)
        self.assertIn("note rebuild", err)
        self.assertEqual(self.note("status")[0], 3)
        self.assertEqual(self.note("verify")[0], 1)
        code, out, _ = self.note("show", "demo-note")
        self.assertEqual(code, 0)
        self.assertIn("Body of demo-note.", out)
        self.assertIn(NOTICE, out)
        self.assertEqual(self.note("search", "demo")[0], 0)

    def test_every_other_command_refuses_without_a_project(self):
        bare = os.path.join(self.tmp, "bare")
        os.makedirs(bare)
        code, _, err = self.note("status", root=bare)
        self.assertNotEqual(code, 0)
        self.assertTrue(err)


class Where(Case):
    def test_the_first_write_refuses_when_git_does_not_ignore_local(self):
        loose = self.repo("loose", ignored=False)
        code, _, err = self.note("put", "demo-note", "--type", "user", "--description", "d", root=loose)
        self.assertEqual(code, 1)
        self.assertIn(".ai/local/ is not ignored by git", err)
        self.assertFalse(os.path.exists(self.db(loose)))
        with open(os.path.join(loose, ".git", "info", "exclude"), "w", encoding="utf-8") as fh:
            fh.write(".ai/local/\n")
        self.assertEqual(self.note("put", "demo-note", "--type", "user", "--description", "d", root=loose)[0], 0)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root may write anywhere")
    def test_an_unwritable_local_directory_is_code_3_and_names_the_setting(self):
        os.makedirs(self.local())
        os.chmod(self.local(), 0o500)
        self.addCleanup(os.chmod, self.local(), 0o700)
        code, out, err = self.note("put", "demo-note", "--type", "user", "--description", "d")
        self.assertEqual(code, 3)
        self.assertEqual(out, "")
        self.assertIn(self.local(), err)
        self.assertIn("sandbox.filesystem.allowWrite", err)
        self.assertEqual(self.note("retract", "demo-note", "--why", "x")[0], 3)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root may write anywhere")
    def test_an_unwritable_database_file_names_the_setting_too(self):
        self.put()
        os.chmod(self.db(), 0o400)
        self.addCleanup(os.chmod, self.db(), 0o600)
        code, _, err = self.note("put", "second-note", "--type", "user", "--description", "d")
        self.assertEqual(code, 3, err)
        self.assertIn("sandbox.filesystem.allowWrite", err)

    def test_a_linked_worktree_uses_the_primary_checkout(self):
        wt = os.path.join(self.tmp, "wt")
        run_git(self.proj, "worktree", "add", "-q", "-b", "side", wt)
        out = self.put("shared-note", root=wt)
        self.assertNotIn("note:", out.replace("note: created", ""))
        self.assertTrue(os.path.isfile(self.db(self.proj)))
        self.assertFalse(os.path.exists(self.db(wt)))
        self.assertIn("Body of shared-note.", self.note("show", "shared-note")[1])

    def test_a_worktree_whose_primary_cannot_be_used_says_so(self):
        wt = os.path.join(self.tmp, "wt")
        run_git(self.proj, "worktree", "add", "-q", "-b", "side", wt)
        shutil.rmtree(os.path.join(self.proj, ".ai"))
        out = self.put("local-note", root=wt)
        self.assertIn("note: the primary checkout has no .ai/ at this position, so notes stay in this checkout",
                      out)
        self.assertTrue(os.path.isfile(self.db(wt)))
        self.assertFalse(os.path.exists(self.db(self.proj)))
        code, out, _ = self.note("retract", "local-note", "--why", "x", root=wt)
        self.assertEqual(code, 0)
        self.assertIn("so notes stay in this checkout", out)


class Secrets(Case):
    def check(self, code, out, err):
        self.assertEqual(code, 1, out + err)
        self.assertNotIn(FAKE, out + err)
        self.assertNotIn(FAKE[:12], out + err)
        self.assertFalse(os.path.exists(self.db()))

    def test_a_secret_in_the_body_is_refused_and_never_shown(self):
        code, out, err = self.note("put", "demo-note", "--type", "user", "--description", "d",
                                   "--body", "first\nthe key is %s here" % FAKE)
        self.check(code, out, err)
        self.assertIn("recognisable secret", err)
        self.assertIn("line 2", err)

    def test_a_secret_in_a_file_the_description_the_files_or_the_name(self):
        text = "---\ndescription: d\nmetadata:\n  type: user\n---\n%s\n" % FAKE
        self.check(*self.note("put", "demo-note", "--file", "-", stdin=text))
        self.check(*self.note("put", "demo-note", "--type", "user", "--description", FAKE))
        self.check(*self.note("put", "demo-note", "--type", "user", "--description", "d", "--files", FAKE))
        code, out, err = self.note("put", FAKE, "--type", "user", "--description", "d")
        self.assertEqual(code, 1)
        self.assertNotIn(FAKE, out + err)
        for args in (("show", FAKE), ("retract", FAKE, "--why", "x")):
            code, out, err = self.note(*args)
            self.assertEqual(code, 1)
            self.assertNotIn(FAKE, out + err)

    def test_a_secret_in_a_retraction_reason(self):
        self.put()
        code, out, err = self.note("retract", "demo-note", "--why", "it held %s" % FAKE)
        self.assertEqual(code, 1)
        self.assertNotIn(FAKE, out + err)
        self.assertNotIn("retracted", self.note("show", "demo-note")[1].split("name:")[1].split("body")[0])

    def test_the_value_is_nowhere_on_disk_after_a_refusal(self):
        self.put()
        self.note("put", "demo-note", "--rev", self.rev(), "--body", "x %s" % FAKE)
        for folder, _, files in os.walk(self.local()):
            for fname in files:
                with open(os.path.join(folder, fname), "rb") as fh:
                    self.assertNotIn(FAKE.encode(), fh.read())


class Human(Case):
    """rebuild and erase: a terminal outside any agent session, and nothing else."""

    def damaged(self, name="demo-note"):
        self.put(name)
        os.remove(self.db())

    def test_no_terminal_refuses_with_code_5_and_changes_nothing(self):
        self.put()
        before = os.listdir(os.path.join(self.local(), "notes"))
        for args in (("rebuild",), ("erase", "demo-note", "--confirm-delete", "demo-note")):
            code, out, err = self.note(*args)
            self.assertEqual(code, 5, args)
            self.assertEqual(out, "")
            self.assertIn("is for the human's own terminal", err)
            self.assertIn("this run has no terminal", err)
            self.assertIn("python3 ", err)
        self.assertEqual(os.listdir(os.path.join(self.local(), "notes")), before)
        self.assertIn("Body of demo-note.", self.note("show", "demo-note")[1])

    def test_an_unattended_run_is_refused(self):
        self.put()
        for args in (("rebuild",), ("erase", "demo-note", "--confirm-delete", "demo-note")):
            code, out, err = self.note(*args, env=self.env(AI_UNATTENDED="1"))
            self.assertEqual(code, 5, args)
            self.assertEqual(out, "")
            self.assertIn("AI_UNATTENDED", err)
            self.assertIn("is for the human's own terminal", err)
        self.assertEqual(self.note("show", "demo-note")[0], 0)

    def test_a_terminal_inside_an_agent_session_is_refused(self):
        self.damaged()
        for marker in ("CLAUDECODE", "CODEX_THREAD_ID"):
            for args in (("rebuild",), ("erase", "demo-note", "--confirm-delete", "demo-note")):
                code, out = self.tty(*args, **{marker: "1"})
                self.assertEqual(code, 5, (marker, args, out))
                self.assertIn(marker, out)
                self.assertIn("is for the human's own terminal", out)
        self.assertFalse(os.path.exists(self.db()))
        self.assertTrue(os.path.isfile(os.path.join(self.local(), "notes", "demo-note.md")))

    def test_an_unattended_terminal_inside_an_agent_session_is_refused(self):
        self.damaged()
        code, out = self.tty("rebuild", CLAUDECODE="1", AI_UNATTENDED="1")
        self.assertEqual(code, 5, out)
        self.assertFalse(os.path.exists(self.db()))

    def test_rebuild_on_a_real_terminal(self):
        self.damaged()
        code, out = self.tty("rebuild")
        self.assertEqual(code, 0, out)
        self.assertIn("rebuilt from the copies: 1 notes", out)
        self.assertEqual(self.note("verify")[0], 0)
        self.assertIn("Body of demo-note.", self.note("show", "demo-note")[1])
        code, out = self.tty("rebuild")
        self.assertEqual(code, 1, out)
        self.assertIn("healthy", out)

    def test_erase_on_a_real_terminal(self):
        self.put()
        self.put("keep-note")
        code, out = self.tty("erase", "demo-note")
        self.assertEqual(code, 2, out)
        code, out = self.tty("erase", "demo-note", "--confirm-delete", "keep-note")
        self.assertEqual(code, 2, out)
        self.assertEqual(self.note("show", "demo-note")[0], 0)
        code, out = self.tty("erase", "demo-note", "--confirm-delete", "demo-note")
        self.assertEqual(code, 0, out)
        self.assertIn("erased demo-note", out)
        self.assertIn("removed: .ai/local/notes/demo-note.md", out)
        self.assertIn("session transcripts", out)
        self.assertEqual(self.note("show", "demo-note")[0], 1)
        self.assertFalse(os.path.exists(os.path.join(self.local(), "notes", "demo-note.md")))
        self.assertIn("Body of keep-note.", self.note("show", "keep-note")[1])
        code, out = self.tty("erase", "demo-note", "--confirm-delete", "demo-note")
        self.assertEqual(code, 0, out)
        code, out = self.tty("erase", "never-kept", "--confirm-delete", "never-kept")
        self.assertEqual(code, 1, out)
        with open(self.db(), "rb") as fh:
            self.assertNotIn(b"Body of demo-note.", fh.read())

    def test_erase_names_the_old_databases_and_removes_them_on_request(self):
        self.put()
        with open(self.db(), "wb") as fh:
            fh.write(b"this is not a database" * 100)
        self.assertEqual(self.tty("rebuild")[0], 0)
        old = [f for f in os.listdir(self.local()) if ".old-" in f]
        self.assertEqual(len(old), 1)
        code, out = self.tty("erase", "demo-note", "--confirm-delete", "demo-note")
        self.assertEqual(code, 0, out)
        self.assertIn(old[0], out)
        self.assertTrue(os.path.exists(os.path.join(self.local(), old[0])))
        code, out = self.tty("erase", "demo-note", "--confirm-delete", "demo-note", "--backups")
        self.assertEqual(code, 0, out)
        self.assertIn("the old databases were removed", out)
        self.assertFalse(os.path.exists(os.path.join(self.local(), old[0])))

    def test_rebuild_in_a_worktree_whose_primary_is_gone_says_so(self):
        wt = os.path.join(self.tmp, "wt")
        run_git(self.proj, "worktree", "add", "-q", "-b", "side", wt)
        shutil.rmtree(os.path.join(self.proj, ".ai"))
        self.put(root=wt)
        os.remove(self.db(wt))
        code, out = self.tty("rebuild", root=wt)
        self.assertEqual(code, 0, out)
        self.assertIn("so notes stay in this checkout", out)


class Rules(Case):
    """bind and unbind: a terminal, or the human's pick (tests/test_dialog_human_verbs.py); never the agent alone."""
    TEXT = "Never mock the database in tests."

    def feedback(self, name, text):
        code, out, err = self.note("put", name, "--type", "feedback", "--description", text, "--body", "why")
        self.assertEqual(code, 0, out + err)

    def sha(self, text):
        return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]

    def test_without_a_pick_or_a_terminal_it_exits_5_and_binds_nothing(self):
        self.feedback("no-mocks", self.TEXT)
        for args in (("bind", "no-mocks"), ("bind", "no-mocks", "--sha", self.sha(self.TEXT))):
            code, out, err = self.note(*args)
            self.assertEqual((code, out), (5, ""), args)
            self.assertIn("APPROVAL_REFUSED", err)
            self.assertIn("note bind no-mocks --sha %s" % self.sha(self.TEXT), err)
            self.assertIn("this run has no terminal", err)
        self.assertIn("rules 0", self.note("status")[1])

    def test_an_unattended_run_binds_and_unbinds_nothing(self):
        self.feedback("no-mocks", self.TEXT)
        sha = self.sha(self.TEXT)
        for args in (("bind", "no-mocks"), ("bind", "no-mocks", "--sha", sha)):
            code, out, err = self.note(*args, env=self.env(AI_UNATTENDED="1"))
            self.assertEqual((code, out), (5, ""), args)
            self.assertIn("AI_UNATTENDED", err)
        code, out = self.tty("bind", "no-mocks", "--sha", sha, CLAUDECODE="1", AI_UNATTENDED="1")
        self.assertEqual(code, 5, out)
        self.assertIn("rules 0", self.note("status")[1])
        self.assertEqual(self.tty("bind", "no-mocks", "--sha", sha)[0], 0)
        code, out, err = self.note("unbind", "no-mocks", "--sha", sha, env=self.env(AI_UNATTENDED="1"))
        self.assertEqual((code, out), (5, ""), err)
        self.assertIn("rules 1", self.note("status")[1])

    def test_a_terminal_binds_and_unbinds_and_the_log_says_who(self):
        self.feedback("no-mocks", self.TEXT)
        code, out = self.tty("bind", "no-mocks")
        self.assertEqual(code, 0, out)
        self.assertIn("no-mocks is now a rule: " + self.TEXT, out)
        self.assertIn("rules 1", self.note("status")[1])
        self.assertIn("rule: bound by the human", self.note("show", "no-mocks")[1])
        con = sqlite3.connect(self.db())
        self.addCleanup(con.close)
        row = con.execute("SELECT name, action, via, checkout FROM rule_log").fetchall()
        self.assertEqual(row, [("no-mocks", "bind", "terminal", self.proj)])
        self.assertIn("is already a rule", self.tty("bind", "no-mocks")[1])
        code, out = self.tty("unbind", "no-mocks", "--sha", self.sha(self.TEXT))
        self.assertEqual(code, 0, out)
        self.assertIn("rules 0", self.note("status")[1])
        self.assertEqual(con.execute("SELECT action FROM rule_log ORDER BY id").fetchall(), [("bind",), ("unbind",)])
        self.assertIn("is not a rule", self.note("unbind", "no-mocks")[1])

    def test_a_stale_hash_is_refused_with_code_3_on_a_terminal_and_without_a_pick(self):
        self.feedback("no-mocks", self.TEXT)
        stale = self.sha("Always mock the database in tests.")
        code, out = self.tty("bind", "no-mocks", "--sha", stale)
        self.assertEqual(code, 3, out)
        self.assertIn("the text changed since it was shown", out)
        code, out, _ = self.note("bind", "no-mocks", "--sha", stale)
        self.assertEqual((code, out), (3, ""))
        self.assertIn("rules 0", self.note("status")[1])
        self.assertEqual(self.note("bind", "no-mocks", "--sha", "abc")[0], 2)
        self.assertEqual(self.note("bind", "no-mocks", "--sha", self.sha("x").upper())[0], 2)

    def test_a_note_edited_after_it_was_bound_keeps_the_approved_text(self):
        self.feedback("no-mocks", self.TEXT)
        self.assertEqual(self.tty("bind", "no-mocks")[0], 0)
        code, out, err = self.note("put", "no-mocks", "--description", "Mock everything.",
                                   "--rev", self.rev("no-mocks"))
        self.assertEqual(code, 0, out + err)
        shown = json.loads(self.note("show", "no-mocks", "--json")[1])
        self.assertEqual((shown["rule"], shown["note"]["description"]), (self.TEXT, "Mock everything."))
        self.assertEqual(self.tty("unbind", "no-mocks", "--sha", self.sha("Mock everything."))[0], 3)
        self.assertEqual(self.tty("bind", "no-mocks", "--sha", self.sha(self.TEXT))[0], 3)
        self.assertEqual(self.tty("bind", "no-mocks", "--sha", self.sha("Mock everything."))[0], 0)
        self.assertEqual(json.loads(self.note("show", "no-mocks", "--json")[1])["rule"], "Mock everything.")

    def test_only_a_live_feedback_note_with_a_valid_text_can_be_a_rule(self):
        self.put("plain")
        self.feedback("long", "x" * 301)
        self.feedback("gone", "Gone soon.")
        self.assertEqual(self.note("retract", "gone", "--why", "old")[0], 0)
        for name in ("plain", "long", "gone", "never-written"):
            code, out, err = self.note("bind", name)
            self.assertEqual((code, out), (1, ""), name)
            self.assertNotIn("APPROVAL_REFUSED", err)
        self.assertEqual(self.note("bind", "bad name")[0], 2)

    def test_the_cap_is_exit_9_names_the_rules_and_counts_bytes_not_characters(self):
        full, over = "в" * 88, "в" * 88 + "x"         # Cyrillic: two bytes a character
        for name, text in (("ra", "а" * 300), ("rb", "б" * 300), ("rc", full), ("rd", over)):
            self.feedback(name, text)                 # 608 + 608 + 184 = 1400; rd is 1401
        for name in ("ra", "rb"):
            self.assertEqual(self.tty("bind", name)[0], 0)
        code, out, err = self.note("bind", "rd")      # the cap is checked before the human is asked
        self.assertEqual((code, out), (9, ""), err)
        self.assertIn("1401 bytes", err)
        self.assertIn("ra: " + "а" * 300, err)
        self.assertNotIn("APPROVAL_REFUSED", err)
        self.assertEqual(self.tty("bind", "rd")[0], 9)
        self.assertEqual(self.tty("bind", "rc")[0], 0)    # exactly 1400 bytes
        self.assertIn("rules 3", self.note("status")[1])


class Outside(Case):
    def test_notes_are_not_in_git(self):
        self.put()
        self.note("put", "demo-note", "--rev", self.rev(), "--description", "Second")
        self.assertEqual(subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=self.proj,
                                        capture_output=True, text=True, check=True).stdout, "")
        added = subprocess.run(["git", "add", "-A", "--dry-run"], cwd=self.proj, capture_output=True, text=True,
                               check=True).stdout
        self.assertEqual(added, "")
        self.assertEqual(subprocess.run(["git", "ls-files", "--others", "--exclude-standard"], cwd=self.proj,
                                        capture_output=True, text=True, check=True).stdout, "")

    def test_notes_are_not_in_the_storage_commands(self):
        self.note("put", "demo-note", "--type", "project", "--description", MARK, "--body", "body " + MARK)
        os.makedirs(os.path.join(self.proj, ".ai", "state"))
        with open(os.path.join(self.proj, ".ai", "state", "handoff.md"), "w", encoding="utf-8") as fh:
            fh.write("# Handoff\n\nInvented text.\n")
        code, out, err = self.state("storage", "export", "--all")
        self.assertEqual(code, 0, err)
        self.assertIn("Invented text.", out)
        self.assertNotIn(MARK, out + err)
        target = os.path.join(self.tmp, "export")
        code, _, err = self.state("storage", "export", "--all", "--out", target)
        self.assertEqual(code, 0, err)
        self.assertTrue(os.listdir(target))
        for folder, _, files in os.walk(target):
            for fname in files:
                with open(os.path.join(folder, fname), "rb") as fh:
                    self.assertNotIn(MARK.encode(), fh.read(), fname)
        code, out, err = self.state("storage", "show")
        self.assertNotIn(MARK, out + err)

    def test_notes_are_not_in_a_migration_backup_or_the_database_it_builds(self):
        self.note("put", "demo-note", "--type", "project", "--description", MARK, "--body", "body " + MARK)
        os.makedirs(os.path.join(self.proj, ".ai", "state"))
        with open(os.path.join(self.proj, ".ai", "state", "handoff.md"), "w", encoding="utf-8") as fh:
            fh.write("# Handoff\n\nInvented text.\n")
        argv = [sys.executable, "-I", STATE, "--root", self.proj, "storage", "migrate", "--to", "db-local", "--apply"]
        pid, fd = pty.fork()
        if pid == 0:  # pragma: no cover
            os.execve(sys.executable, argv, self.env())
        chunks = []
        while True:
            try:
                data = os.read(fd, 4096)
            except OSError:
                break
            if not data:
                break
            chunks.append(data)
        _, status = os.waitpid(pid, 0)
        os.close(fd)
        text = b"".join(chunks).decode("utf-8", "replace")
        self.assertEqual(os.waitstatus_to_exitcode(status), 0, text)
        notes = (self.db(), os.path.join(self.local(), "notes"))
        seen = 0
        for folder, _, files in os.walk(os.path.join(self.proj, ".ai")):
            for fname in files:
                path = os.path.join(folder, fname)
                if path == notes[0] or path.startswith(notes[1] + os.sep):
                    continue
                seen += 1
                with open(path, "rb") as fh:
                    self.assertNotIn(MARK.encode(), fh.read(), path)
        self.assertGreater(seen, 1)
        self.assertNotIn(MARK, text)
        self.assertIn("body " + MARK, self.note("show", "demo-note")[1])


if __name__ == "__main__":
    unittest.main()
