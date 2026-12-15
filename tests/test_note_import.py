#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
state.py note import and note export (docs/sdlc/specs/agent-notes.md, R10, R12, R15, R19, answers 6 and 7,
"Import mapping"): the mapping and what it guesses, a second run that changes nothing, a changed source and a
note edited since, `--check` that writes nothing and passes only for a verified import, erased and retracted
names that stay away, names that clash, secrets that never show, feedback notes that are listed and never
bound, sources that are never touched, unreadable sources, an archive of the stopgap, a crash between two
notes, and an export that round-trips. Every run is `python3 -I state.py` in a temporary git repository with a
temporary HOME; the notes in tests/fixtures/notes are invented and a secret-looking text is built here.
"""
import hashlib
import importlib.util
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS = os.path.join(ROOT, "skills", "ai-task")
STATE = os.path.join(SKILLS, "state.py")
FIXTURE = os.path.join(ROOT, "tests", "fixtures", "notes", "memory")
sys.path.insert(0, SKILLS)
SPEC = importlib.util.spec_from_file_location("note_store", os.path.join(SKILLS, "note_store.py"))
store = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(store)
FAKE = "gh" + "p_" + "a" * 24
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
NAMES = ["deploy-steps", "feedback-tests", "plain-note", "tricky"]


def run_git(cwd, *args):
    subprocess.run(GIT + list(args), cwd=cwd, check=True, capture_output=True)


def write(path, text):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def tree(path):
    """{relative path: (sha256, mode)} of every file under path."""
    out = {}
    for base, _, files in os.walk(path):
        for fname in files:
            full = os.path.join(base, fname)
            with open(full, "rb") as fh:
                out[os.path.relpath(full, path)] = (hashlib.sha256(fh.read()).hexdigest(), os.stat(full).st_mode)
    return out


def stats(path):
    """{relative path: (mtime_ns, atime_ns, size)}: what reading a file must not change."""
    out = {}
    # Record each directory after walking it, since traversal can advance its atime.
    for base, dirs, files in os.walk(path, topdown=False):
        for fname in files + dirs:
            full = os.path.join(base, fname)
            st = os.lstat(full)
            out[os.path.relpath(full, path)] = (st.st_mtime_ns, st.st_atime_ns, st.st_size)
    return out


class Case(unittest.TestCase):
    def setUp(self):
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="note-import-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        self.tmp = tmp
        self.home_dir = os.path.join(tmp, "home")
        os.makedirs(self.home_dir)
        self.proj = self.repo("proj")
        self.src = self.copy_fixture()

    def repo(self, name):
        path = os.path.join(self.tmp, name)
        os.makedirs(os.path.join(path, ".ai"))
        run_git(path, "init", "-q", ".")
        write(os.path.join(path, ".ai", ".keep"), "")
        write(os.path.join(path, ".git", "info", "exclude"), ".ai/local/\n")
        run_git(path, "add", "-A")
        run_git(path, "commit", "-q", "-m", "start")
        return path

    def copy_fixture(self, name="src"):
        dest = os.path.join(self.tmp, name)
        shutil.copytree(FIXTURE, dest)
        for fname in os.listdir(dest):             # atime == mtime: a plain read would move the atime (relatime)
            os.utime(os.path.join(dest, fname), (1_000_000_000, 1_000_000_000))
        return dest

    def env(self, **extra):
        env = {"PATH": os.environ.get("PATH") or "/usr/bin:/bin", "HOME": self.home_dir, "AI_RUNTIME": "claude",
               "TZ": "UTC", "COLUMNS": "200"}
        env.update(extra)
        return env

    def note(self, *args, root=None, env=None):
        done = subprocess.run([sys.executable, "-I", STATE, "--root", root or self.proj, "note", *args],
                              capture_output=True, text=True, env=env or self.env(), check=False,
                              stdin=subprocess.DEVNULL)
        return done.returncode, done.stdout, done.stderr

    def ok(self, *args, root=None, env=None):
        code, out, err = self.note(*args, root=root, env=env)
        self.assertEqual(code, 0, out + err)
        return out

    def imp(self, *args, root=None, env=None):
        return self.note("import", "--from", self.src, *args, root=root, env=env)

    def entry(self, name, root=None):
        return json.loads(self.ok("show", name, "--json", root=root))

    def status(self, root=None):
        return json.loads(self.ok("status", "--json", root=root))

    def local(self, root=None):
        return os.path.join(root or self.proj, ".ai", "local")

    def archive(self, rows, table="memories", columns="name TEXT, body TEXT"):
        path = os.path.join(self.tmp, "archive.sqlite3")
        with sqlite3.connect(path) as con:
            con.execute("CREATE TABLE %s (id INTEGER PRIMARY KEY, %s)" % (table, columns))
            for row in rows:
                con.execute("INSERT INTO %s (%s) VALUES (%s)" % (
                    table, ", ".join(c.split()[0] for c in columns.split(",")), ", ".join("?" * len(row))), row)
        os.utime(path, (1_000_000_000, 1_000_000_000))
        return path


class TestImportDirectory(Case):
    def test_needs_a_source(self):
        self.assertEqual(self.note("import")[0], 2)
        self.assertEqual(self.note("import", "--check")[0], 2)
        self.assertEqual(self.note("export")[0], 2)

    def test_missing_directory_is_refused(self):
        code, out, err = self.note("import", "--from", os.path.join(self.tmp, "nope"))
        self.assertEqual(code, 1, out + err)
        self.assertFalse(os.path.exists(self.local()))

    def test_mapping(self):
        out = self.ok("import", "--from", self.src)
        self.assertIn("4 created", out)
        self.assertIn("MEMORY.md", out)                              # named, not imported
        self.assertNotIn("memory.md", [n.lower() for n in os.listdir(os.path.join(self.local(), "notes"))
                                    if n.endswith(".md")])
        deploy = self.entry("deploy-steps")["note"]
        self.assertEqual((deploy["type"], deploy["files"]), ("project", ["deploy/run.sh", "docs/deploy/"]))
        self.assertIn("[[feedback-tests]]", deploy["body"])
        plain = self.entry("plain-note")["note"]                     # no frontmatter: both guessed, and said so
        self.assertEqual((plain["type"], plain["description"]), ("project", "The invented cache is cleared every night at two."))
        self.assertIn("plain-note: description: taken from the first line", out)
        self.assertIn("plain-note: type: none is given", out)
        self.assertNotIn("deploy-steps: description", out)           # a real description is not a guess
        tricky = self.entry("tricky")["note"]
        self.assertEqual(tricky["extra"], {"owner": "nobody", "metadata": {"origin": "invented"}})
        self.assertTrue(tricky["body"].startswith("---\nname: not-the-name\n"))
        history = json.loads(self.ok("show", "deploy-steps", "--history", "--json"))["revisions"]
        self.assertEqual([r["actor"] for r in history], ["import"])
        self.assertEqual(history[0]["source"], "deploy-steps.md")

    def test_feedback_is_listed_with_its_bind_command_and_never_bound(self):
        out = self.ok("import", "--from", self.src)
        self.assertIn("note bind feedback-tests", out)
        self.assertNotIn("note bind deploy-steps", out)
        text = " ".join(self.entry("feedback-tests")["note"]["description"].split())
        digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
        self.assertIn(text, out)
        self.assertIn("note bind feedback-tests --sha %s" % digest, out)
        self.assertEqual(self.status()["rules"], 0)
        self.assertIsNone(self.entry("feedback-tests")["rule"])

    def test_check_gives_a_bind_command_only_for_a_note_stored_as_the_source_has_it(self):
        self.assertNotIn("note bind", self.imp("--check")[1])          # not stored: no text to show yet
        self.ok("import", "--from", self.src)
        self.assertIn("note bind feedback-tests --sha", self.imp("--check")[1])
        path = next(os.path.join(self.src, f) for f in os.listdir(self.src) if "feedback" in f)
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        write(path, text.replace("description: ", "description: Changed. ", 1))
        out = self.imp("--check")[1]
        self.assertIn("would get a new revision", out)
        self.assertNotIn("note bind", out)

    def test_markdown_files_in_subdirectories_are_named_and_do_not_fail_check(self):
        os.makedirs(os.path.join(self.src, "sub", "deeper"))
        write(os.path.join(self.src, "sub", "inner.md"), doc("inner", "Inside."))
        write(os.path.join(self.src, "sub", "deeper", "Low.MD"), doc("low", "Lower."))
        write(os.path.join(self.src, "sub", "other.txt"), "x")
        out = self.ok("import", "--from", self.src)
        self.assertIn("in a subdirectory", out)
        self.assertIn(os.path.join("sub", "inner.md"), out)
        self.assertIn(os.path.join("sub", "deeper", "Low.MD"), out)
        self.assertNotIn("other.txt", out)
        self.assertIn("4 source notes read", out)
        self.assertEqual(self.note("show", "inner")[0], 1)
        code, out, err = self.imp("--check")
        self.assertEqual(code, 0, out + err)
        self.assertIn("in a subdirectory", out)
        self.assertEqual(out.splitlines()[-1], "note import --check: VERIFIED - all 4 source notes are imported and identical")

    def test_second_run_changes_nothing(self):
        self.ok("import", "--from", self.src)
        before = tree(self.local())
        out = self.ok("import", "--from", self.src)
        self.assertIn("4 same", out)
        self.assertEqual(tree(self.local()), before)
        self.assertEqual(self.status()["revisions"], 4)

    def test_a_changed_source_adds_a_revision_if_nobody_edited_the_note(self):
        self.ok("import", "--from", self.src)
        path = os.path.join(self.src, "plain-note.md")
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("A third line.\n")
        out = self.ok("import", "--from", self.src)
        self.assertIn("1 updated", out)
        self.assertIn("A third line.", self.entry("plain-note")["note"]["body"])
        self.assertEqual(self.status()["revisions"], 5)

    def test_a_note_edited_since_is_a_conflict_and_is_not_changed(self):
        self.ok("import", "--from", self.src)
        rev = self.entry("plain-note")["rev"]
        self.ok("put", "plain-note", "--rev", rev, "--description", "Edited by the agent")
        with open(os.path.join(self.src, "plain-note.md"), "a", encoding="utf-8") as fh:
            fh.write("A third line.\n")
        out = self.ok("import", "--from", self.src)
        self.assertIn("1 conflict", out)
        self.assertIn("plain-note", out.split("conflicts")[1])
        self.assertEqual(self.entry("plain-note")["note"]["description"], "Edited by the agent")
        self.assertEqual(self.status()["revisions"], 5)
        self.assertEqual(self.note("import", "--from", self.src, "--check")[0], 1)

    def test_erased_and_retracted_names_are_not_brought_back(self):
        self.ok("import", "--from", self.src)
        self.ok("retract", "deploy-steps", "--why", "outdated")
        store.erase(self.proj, "tricky")
        out = self.ok("import", "--from", self.src)
        self.assertIn("erased and is not brought back", out)
        self.assertIn("retracted and is not brought back", out)
        self.assertIn("  tricky", out)
        self.assertIn("  deploy-steps", out)
        self.assertEqual(self.note("show", "tricky")[0], 1)
        names = [n["name"] for n in json.loads(self.ok("search", "--json"))["notes"]]
        self.assertNotIn("deploy-steps", names)                     # still retracted
        self.assertEqual(self.entry("deploy-steps")["retracted_why"], "outdated")
        code, out, _ = self.imp("--check")                          # decided by the human: not a gap
        self.assertEqual(code, 0, out)

    def test_names_that_clash_are_listed_and_never_merged(self):
        write(os.path.join(self.src, "Alpha.md"), "---\nname: alpha\ndescription: one\n---\n\nFirst.\n")
        write(os.path.join(self.src, "alpha-copy.md"), "---\nname: ALPHA\ndescription: two\n---\n\nSecond.\n")
        write(os.path.join(self.src, "beta.md"), "---\nname: gamma\ndescription: three\n---\n\nThird.\n")
        write(os.path.join(self.src, "gamma.md"), "---\ndescription: four\n---\n\nFourth.\n")
        out = self.ok("import", "--from", self.src)
        self.assertIn("names that clash", out)
        self.assertIn("Alpha.md and alpha-copy.md", out)
        self.assertIn("beta.md and gamma.md", out)
        for name in ("alpha", "gamma"):
            self.assertEqual(self.note("show", name)[0], 1)
        self.assertEqual(self.imp("--check")[0], 1)

    def test_a_secret_is_refused_by_pattern_and_line_never_by_value(self):
        write(os.path.join(self.src, "leaky.md"),
              "---\nname: leaky\ndescription: has a token\n---\n\nfirst\nsecond\ntoken " + FAKE + "\n")
        code, out, err = self.imp()
        self.assertEqual(code, 0, out + err)
        self.assertIn("leaky.md: body line 3,", out)
        self.assertNotIn(FAKE, out + err)
        self.assertEqual(self.note("show", "leaky")[0], 1)
        self.assertIn("4 created", out)                              # the others went in
        code, out, err = self.imp("--check")
        self.assertEqual(code, 1)
        self.assertIn("NOT VERIFIED", out.splitlines()[-1])
        self.assertNotIn(FAKE, out + err)
        for base, _, files in os.walk(self.local()):                 # not in the database or the copies either
            for fname in files:
                with open(os.path.join(base, fname), "rb") as fh:
                    self.assertNotIn(FAKE.encode(), fh.read())

    def test_unusable_sources_are_listed_not_fatal(self):
        outside = os.path.join(self.tmp, "outside.md")
        write(outside, "---\nname: outside\ndescription: elsewhere\n---\n\nText.\n")
        os.symlink(outside, os.path.join(self.src, "link.md"))
        with open(os.path.join(self.src, "binary.md"), "wb") as fh:
            fh.write(b"\xff\xfe not text \x80")
        with open(os.path.join(self.src, "big.md"), "wb") as fh:
            fh.write(b"x" * (store.MAX_SOURCE + 1))
        write(os.path.join(self.src, "broken.md"), "---\nname: broken\ndescription: never closed\n")
        shut = os.path.join(self.src, "shut.md")
        write(shut, "---\nname: shut\ndescription: no access\n---\n\nText.\n")
        os.chmod(shut, 0)
        self.addCleanup(os.chmod, shut, 0o600)
        code, out, err = self.imp()
        self.assertEqual(code, 0, out + err)
        listed = out.split("not read:")[1]
        for fname in ("link.md", "binary.md", "big.md", "broken.md"):
            self.assertIn(fname, listed)
        self.assertIn("link.md: a link to a file outside", out)
        self.assertIn("binary.md: not UTF-8", out)
        self.assertIn("big.md: larger than", out)
        if os.geteuid() != 0:
            self.assertIn("shut.md: cannot be read", out)
        self.assertEqual(self.note("show", "outside")[0], 1)
        self.assertIn("4 created", out)
        self.assertEqual(self.imp("--check")[0], 1)

    def test_the_source_is_not_touched(self):
        # Hash the original fixture so the copy keeps its deliberately old atime.
        before_stats, before_tree = stats(self.src), tree(FIXTURE)
        self.ok("import", "--from", self.src)
        self.assertEqual(self.imp("--check")[0], 0)
        self.ok("import", "--from", self.src)
        self.assertEqual(stats(self.src), before_stats)
        self.assertEqual(tree(self.src), before_tree)

    def test_a_crash_between_two_notes_then_a_second_run(self):
        code, out, err = self.imp(env=self.env(AI_NOTES_CRASH_AT="put:after-commit"))
        self.assertEqual(code, 86, out + err)
        self.assertEqual(self.status()["notes"], 1)                  # the first is in, the rest are not
        self.assertEqual(self.imp("--check")[0], 1)
        out = self.ok("import", "--from", self.src)
        self.assertIn("3 created", out)
        self.assertIn("1 same", out)
        self.assertEqual(self.ok("verify").strip(), "notes: ok")
        self.assertEqual(self.imp("--check")[0], 0)
        before = tree(self.local())
        self.ok("import", "--from", self.src)
        self.assertEqual(tree(self.local()), before)

    def test_a_crash_before_the_commit_loses_that_note_only(self):
        code, out, err = self.imp(env=self.env(AI_NOTES_CRASH_AT="put:before-commit"))
        self.assertEqual(code, 86, out + err)
        self.assertEqual(self.status()["state"], "new")              # nothing was committed
        self.assertIn("4 created", self.ok("import", "--from", self.src))

    def test_many_notes_in_reasonable_time(self):
        for k in range(150):
            write(os.path.join(self.src, "many-%03d.md" % k), "---\nname: many-%03d\ndescription: d%d\n---\n\nText %d.\n" % (k, k, k))
        began = time.monotonic()
        self.assertIn("154 created", self.ok("import", "--from", self.src))
        self.assertLess(time.monotonic() - began, 60)


class TestCheck(Case):
    def test_check_writes_nothing_and_does_not_pass_before_an_import(self):
        before = stats(self.proj)
        code, out, err = self.imp("--check")
        self.assertEqual(code, 1, out + err)
        self.assertEqual(out.splitlines()[-1],
                         "note import --check: NOT VERIFIED - 4 source notes are not imported and identical (listed above)")
        self.assertIn("4 would be created", out)
        self.assertFalse(os.path.exists(self.local()))               # no database, no directory
        self.assertEqual(stats(self.proj), before)

    def test_check_passes_for_a_verified_import_and_writes_nothing(self):
        self.ok("import", "--from", self.src)
        before = tree(self.local())
        before_stats = stats(self.local())
        code, out, err = self.imp("--check")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(out.splitlines()[-1],
                         "note import --check: VERIFIED - all 4 source notes are imported and identical")
        self.assertEqual(tree(self.local()), before)
        self.assertEqual(stats(self.local()), before_stats)

    def test_check_fails_for_a_changed_source_and_for_an_empty_one(self):
        self.ok("import", "--from", self.src)
        with open(os.path.join(self.src, "tricky.md"), "a", encoding="utf-8") as fh:
            fh.write("More.\n")
        code, out, _ = self.imp("--check")
        self.assertEqual(code, 1)
        self.assertIn("1 would get a new revision", out)
        empty = os.path.join(self.tmp, "empty")
        os.makedirs(empty)
        code, out, _ = self.note("import", "--from", empty, "--check")
        self.assertEqual(code, 1)
        self.assertIn("no source notes found", out.splitlines()[-1])

    def test_check_refuses_when_the_database_cannot_be_trusted(self):
        self.ok("import", "--from", self.src)
        os.remove(os.path.join(self.local(), "notes.sqlite3"))
        code, out, err = self.imp("--check")
        self.assertEqual(code, 3, out + err)


class TestArchive(Case):
    ROWS = [("deploy-steps.md", "---\nname: deploy-steps\ndescription: from the archive\n---\n\nOld text.\n"),
            ("archived-only.md", "---\nname: archived-only\ndescription: only in the archive\nmetadata:\n  type: user\n---\n\nHello.\n"),
            ("MEMORY.md", "# index\n")]

    def test_rows_go_through_the_same_parser_and_a_file_on_disk_wins(self):
        archive = self.archive(self.ROWS)
        before, listing = stats(self.tmp), sorted(os.listdir(self.tmp))
        code, out, err = self.note("import", "--from", self.src, "--archive", archive)
        self.assertEqual(code, 0, out + err)
        self.assertIn("5 created", out)
        self.assertIn("archive deploy-steps.md", out.split("archive rows not used")[1])
        self.assertIn("archive MEMORY.md", out)
        self.assertEqual(self.entry("deploy-steps")["note"]["description"], "How the invented shop goes to its test server")
        archived = self.entry("archived-only")["note"]
        self.assertEqual((archived["type"], archived["body"]), ("user", "Hello."))
        self.assertEqual(sorted(os.listdir(self.tmp)), listing)      # no journal or wal beside the archive
        now = stats(self.tmp)["archive.sqlite3"]
        self.assertEqual((now[0], now[2]), (before["archive.sqlite3"][0], before["archive.sqlite3"][2]))   # a read may move the atime
        code, out, _ = self.note("import", "--from", self.src, "--archive", archive, "--check")
        self.assertEqual(code, 0, out)

    def test_archive_alone_with_a_file_name_column_and_a_row_without_a_name(self):
        archive = self.archive([("sub/alpha.md", "---\ndescription: a\n---\n\nA.\n", "x"),
                                (None, "---\nname: beta\ndescription: b\n---\n\nB.\n", "y"), (None, "no name at all", "z")], table="items", columns="filename TEXT, body TEXT, other TEXT")
        code, out, err = self.note("import", "--archive", archive)
        self.assertEqual(code, 0, out + err)
        self.assertIn("2 created", out)
        self.assertEqual(self.entry("alpha")["note"]["description"], "a")
        self.assertIn("archive row 3:", out)

    def test_an_archive_that_is_not_what_it_should_be(self):
        two = self.archive([("a.md", "x")])
        with sqlite3.connect(two) as con:
            con.execute("CREATE TABLE more (body TEXT)")
        code, out, err = self.note("import", "--archive", two)
        self.assertEqual(code, 1, out + err)
        self.assertIn("exactly one table", err + out)
        none = os.path.join(self.tmp, "none.sqlite3")
        with sqlite3.connect(none) as con:
            con.execute("CREATE TABLE t (name TEXT)")
        self.assertEqual(self.note("import", "--archive", none)[0], 1)
        junk = os.path.join(self.tmp, "junk.sqlite3")
        write(junk, "this is not a database at all, " * 10)
        self.assertEqual(self.note("import", "--archive", junk)[0], 3)
        self.assertEqual(self.note("import", "--archive", os.path.join(self.tmp, "missing.sqlite3"))[0], 1)
        self.assertFalse(os.path.exists(self.local()))

    def test_an_archive_with_an_unfinished_write_is_not_read(self):
        archive = self.archive(self.ROWS)
        write(archive + "-journal", "x")
        self.assertEqual(self.note("import", "--archive", archive)[0], 3)


REAL_DDL = ("CREATE TABLE notes(file text primary key, name text, type text, description text, "
            "body text not null, sha256 text not null, file_mtime text, archived_at text not null)")
REAL_FTS = "CREATE VIRTUAL TABLE notes_fts USING fts5(file, name, description, body, tokenize='unicode61')"


def real_archive(path, rows, fts=True):
    """An archive in the schema of claude-memory-archive: rows are (file, name, body)."""
    with sqlite3.connect(path) as con:
        con.execute(REAL_DDL)
        if fts:
            con.execute(REAL_FTS)
        for file, name, body in rows:
            con.execute("INSERT INTO notes VALUES (?, ?, 'project', 'd', ?, ?, '2026-01-01', '2026-02-02')",
                        (file, name, body, hashlib.sha256(body.encode()).hexdigest()))
            if fts:
                con.execute("INSERT INTO notes_fts(file, name, description, body) VALUES (?, ?, 'd', ?)",
                            (file, name, body))
    return path


def doc(name, text, desc="d"):
    return "---\nname: %s\ndescription: %s\n---\n\n%s\n" % (name, desc, text)


class TestRealArchive(Case):
    """B1, M1, M2, M3: the schema claude-memory-archive really writes, and what a disk file or an edit beats."""

    def archive_in_dir(self, rows, **kw):
        return real_archive(os.path.join(self.src, "archive.sqlite3"), rows, **kw)

    def test_the_real_schema_imports_with_its_fts_tables_ignored(self):
        path = real_archive(os.path.join(self.tmp, "real.sqlite3"),
                            [("feedback_testing.md", "testing-policy", doc("testing-policy", "From the archive."))])
        code, out, err = self.note("import", "--archive", path)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.entry("testing-policy")["note"]["body"], "From the archive.")
        self.assertEqual(self.note("import", "--archive", path, "--check")[0], 0)

    def test_the_real_schema_without_fts5(self):
        path = real_archive(os.path.join(self.tmp, "plain.sqlite3"), [("a.md", "a", doc("a", "A."))], fts=False)
        self.assertEqual(self.note("import", "--archive", path)[0], 0)

    def test_an_archive_in_the_from_directory_is_included_and_named(self):
        self.archive_in_dir([("only_archived.md", "only-archived", doc("only-archived", "Only here."))])
        code, out, err = self.imp()
        self.assertEqual(code, 0, out + err)
        self.assertIn("archive.sqlite3", out)
        self.assertIn("5 created", out)
        self.assertEqual(self.entry("only-archived")["note"]["body"], "Only here.")
        self.assertEqual(self.imp("--check")[0], 0)

    def test_both_archives_are_read_when_from_and_archive_are_given(self):
        self.archive_in_dir([("in_dir.md", "in-dir", doc("in-dir", "In the directory archive."))])
        other = real_archive(os.path.join(self.tmp, "other.sqlite3"),
                             [("in_other.md", "in-other", doc("in-other", "In the other archive."))])
        code, out, err = self.imp("--archive", other)
        self.assertEqual(code, 0, out + err)
        self.assertIn("archive included", out)
        self.assertEqual(self.entry("in-dir")["note"]["body"], "In the directory archive.")
        self.assertEqual(self.entry("in-other")["note"]["body"], "In the other archive.")
        self.assertEqual(self.imp("--archive", other, "--check")[0], 0)

    def test_check_is_not_verified_when_the_directory_archive_has_a_note_not_stored(self):
        other = real_archive(os.path.join(self.tmp, "other.sqlite3"),
                             [("in_other.md", "in-other", doc("in-other", "In the other archive."))])
        self.ok("import", "--from", self.src, "--archive", other)
        self.archive_in_dir([("in_dir.md", "in-dir", doc("in-dir", "Only in the directory archive."))])
        code, out, err = self.note("import", "--from", self.src, "--archive", other, "--check")
        self.assertEqual(code, 1, out + err)
        self.assertIn("NOT VERIFIED", out)

    def test_the_same_archive_named_twice_is_read_once(self):
        path = self.archive_in_dir([("in_dir.md", "in-dir", doc("in-dir", "Once."))])
        code, out, err = self.imp("--archive", path)
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("names that clash", out)
        self.assertEqual(len(json.loads(self.ok("show", "in-dir", "--history", "--json"))["revisions"]), 1)

    def test_one_note_in_both_archives_is_a_clash_only_when_the_text_differs(self):
        self.archive_in_dir([("x.md", "x", doc("x", "Same text."))])
        other = real_archive(os.path.join(self.tmp, "other.sqlite3"), [("x.md", "x", doc("x", "Same text."))])
        code, out, err = self.imp("--archive", other)
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("names that clash", out)
        self.assertEqual(self.entry("x")["note"]["body"], "Same text.")
        os.remove(other)
        other = real_archive(os.path.join(self.tmp, "other.sqlite3"), [("y.md", "x", doc("x", "Other text."))])
        code, out, err = self.imp("--archive", other, "--check")
        self.assertEqual(code, 1, out + err)
        self.assertIn("names that clash", out)
        self.assertEqual(self.entry("x")["note"]["body"], "Same text.")

    def test_check_fails_when_the_archive_in_the_directory_cannot_be_read(self):
        self.ok("import", "--from", self.src)
        write(os.path.join(self.src, "archive.sqlite3"), "this is not a database at all, " * 10)
        code, out, err = self.imp("--check")
        self.assertNotEqual(code, 0, out + err)
        self.assertNotIn("VERIFIED", out.replace("NOT VERIFIED", ""))

    def test_a_file_on_disk_wins_when_the_names_differ(self):
        write(os.path.join(self.src, "testing_x.md"), doc("testing-policy", "Newer, on disk."))
        path = real_archive(os.path.join(self.tmp, "real.sqlite3"),
                            [("feedback_testing.md", "testing-policy", doc("testing-policy", "Older, archived."))])
        code, out, err = self.imp("--archive", path)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.entry("testing-policy")["note"]["body"], "Newer, on disk.")
        self.assertNotIn("names that clash", out)
        self.assertEqual(self.imp("--archive", path, "--check")[0], 0)

    def test_an_archive_row_never_replaces_a_note_imported_from_disk(self):
        write(os.path.join(self.src, "testing_x.md"), doc("testing-policy", "Newer, on disk."))
        self.ok("import", "--from", self.src)
        path = real_archive(os.path.join(self.tmp, "real.sqlite3"),
                            [("feedback_testing.md", "testing-policy", doc("testing-policy", "Older, archived."))])
        code, out, err = self.note("import", "--archive", path)
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.entry("testing-policy")["note"]["body"], "Newer, on disk.")
        self.assertEqual(len(json.loads(self.ok("show", "testing-policy", "--history", "--json"))["revisions"]), 1)

    def test_newer_text_only_in_the_archive_is_a_conflict_not_verified(self):
        """H3: the file was imported, then edited and removed; the new text lives only in the archive."""
        write(os.path.join(self.src, "a.md"), doc("a", "first text"))
        self.ok("import", "--from", self.src)
        os.remove(os.path.join(self.src, "a.md"))
        path = real_archive(os.path.join(self.tmp, "real.sqlite3"), [("a.md", "a", doc("a", "newer, archive only"))])
        code, out, err = self.note("import", "--archive", path, "--check")
        self.assertEqual(code, 1, out + err)
        self.assertIn("NOT VERIFIED", out)
        self.assertIn("a", out.split("conflicts:", 1)[1])
        code, out, err = self.note("import", "--archive", path)
        self.assertIn("conflicts", out)
        self.assertEqual(self.entry("a")["note"]["body"], "first text")
        self.assertEqual(self.note("import", "--archive", path, "--check")[0], 1)
        # the way out the message names: store the archive text as a revision, then check again
        self.ok("put", "a", "--rev", self.entry("a")["rev"], "--body", "newer, archive only")
        code, out, err = self.note("import", "--archive", path, "--check")
        self.assertEqual(code, 0, out + err)
        self.assertIn("VERIFIED", out)

    def test_an_archive_text_that_is_a_stored_revision_is_superseded(self):
        write(os.path.join(self.src, "a.md"), doc("a", "first text"))
        self.ok("import", "--from", self.src)
        path = real_archive(os.path.join(self.tmp, "real.sqlite3"), [("a.md", "a", doc("a", "first text"))])
        write(os.path.join(self.src, "a.md"), doc("a", "second"))
        self.ok("import", "--from", self.src)
        os.remove(os.path.join(self.src, "a.md"))
        code, out, err = self.note("import", "--archive", path, "--check")
        self.assertEqual(code, 0, out + err)
        self.assertIn("VERIFIED", out)

    def test_a_note_restored_by_rebuild_counts_as_edited(self):
        write(os.path.join(self.src, "plain-note.md"), doc("plain-note", "source one"))
        self.ok("import", "--from", self.src)
        rev = self.entry("plain-note")["rev"]
        self.ok("put", "plain-note", "--rev", rev, "--body", "agent edit")
        os.remove(os.path.join(self.local(), "notes.sqlite3"))
        store.rebuild(self.proj)
        code, out, err = self.imp()
        self.assertEqual(code, 0, out + err)
        self.assertIn("conflict", out)
        self.assertEqual(self.entry("plain-note")["note"]["body"], "agent edit")
        self.assertEqual(self.imp("--check")[0], 1)

    def test_check_does_not_pass_a_retracted_name_whose_text_was_never_stored(self):
        self.ok("import", "--from", self.src)
        self.ok("retract", "deploy-steps", "--why", "outdated")
        write(os.path.join(self.src, "deploy-steps.md"), doc("deploy-steps", "A text the store never held."))
        code, out, err = self.imp("--check")
        self.assertEqual(code, 1, out + err)
        self.assertIn("NOT VERIFIED", out.splitlines()[-1])

    def test_check_counts_an_erased_name_apart_and_says_so(self):
        self.ok("import", "--from", self.src)
        store.erase(self.proj, "tricky")
        code, out, err = self.imp("--check")
        self.assertEqual(code, 0, out + err)
        last = out.splitlines()[-1]
        self.assertTrue(last.startswith("note import --check: VERIFIED"), last)
        self.assertNotIn("all 4", last)
        self.assertIn("3 source notes are imported and identical", last)
        self.assertIn("1 erased", last)


class TestExport(Case):
    def out_dir(self, name="out"):
        return os.path.join(self.tmp, name)

    def test_round_trip_gives_equal_notes(self):
        self.ok("import", "--from", self.src)
        out = self.out_dir()
        text = self.ok("export", "--out", out)
        self.assertIn("4 notes: 4 written", text)
        self.assertEqual(sorted(os.listdir(out)), sorted(n + ".md" for n in NAMES))
        for fname in os.listdir(out):
            self.assertEqual(os.stat(os.path.join(out, fname)).st_mode & 0o777, 0o600)
        other = self.repo("other")
        self.ok("import", "--from", out, root=other)
        for name in NAMES:
            self.assertEqual(self.entry(name, root=other)["note"], self.entry(name)["note"], name)
        self.assertEqual(self.entry("tricky")["note"]["extra"], {"owner": "nobody", "metadata": {"origin": "invented"}})
        self.assertIn("[[tricky-link]]", self.entry("tricky", root=other)["note"]["body"])
        self.assertIn("Пример с кирилица", self.entry("tricky", root=other)["note"]["body"])
        self.assertEqual(self.note("import", "--from", out, "--check", root=other)[0], 0)

    def test_export_is_repeatable_and_leaves_a_different_file_alone(self):
        self.ok("import", "--from", self.src)
        out = self.out_dir()
        self.ok("export", "--out", out)
        self.assertIn("4 already there and equal", self.ok("export", "--out", out))
        mine = os.path.join(out, "plain-note.md")
        write(mine, "my own text\n")
        code, text, err = self.note("export", "--out", out)
        self.assertEqual(code, 1, text + err)
        self.assertIn("plain-note.md: exists and differs", text)
        with open(mine, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "my own text\n")

    def test_export_does_not_write_through_a_symlink(self):
        self.ok("import", "--from", self.src)
        out = self.out_dir()
        os.makedirs(out)
        target = os.path.join(self.tmp, "target.txt")
        write(target, "keep\n")
        os.symlink(target, os.path.join(out, "tricky.md"))
        code, text, err = self.note("export", "--out", out)
        self.assertEqual(code, 1, text + err)
        self.assertIn("tricky.md: is a symlink", text)
        with open(target, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "keep\n")
        linked = self.out_dir("linked")
        os.symlink(out, linked)
        self.assertEqual(self.note("export", "--out", linked)[0], 1)

    def test_export_only_outside_the_project_or_where_git_ignores(self):
        self.ok("import", "--from", self.src)
        inside = os.path.join(self.proj, "exported")
        code, text, err = self.note("export", "--out", inside)
        self.assertEqual(code, 1, text + err)
        self.assertIn("git does not ignore it", err + text)
        self.assertFalse(os.path.exists(inside))
        self.assertEqual(self.note("export", "--out", self.proj)[0], 1)
        write(os.path.join(self.proj, ".git", "info", "exclude"), ".ai/local/\nscratch/\n")
        ignored = os.path.join(self.proj, "scratch", "exported")
        self.assertIn("4 written", self.ok("export", "--out", ignored))
        wt = os.path.join(self.tmp, "wt")
        run_git(self.proj, "worktree", "add", "-q", wt, "-b", "side")
        for where in (os.path.join(wt, "exported"), wt):             # every worktree is the project
            code, text, err = self.note("export", "--out", where)
            self.assertEqual(code, 1, text + err)
        self.assertEqual(self.note("export", "--out", os.path.join(wt, "exported"), root=wt)[0], 1)
        self.assertFalse(os.path.exists(os.path.join(wt, "exported")))

    def test_export_refuses_the_agent_directories_even_where_git_ignores_them(self):
        self.ok("import", "--from", self.src)
        wt = os.path.join(self.tmp, "wt")
        run_git(self.proj, "worktree", "add", "-q", wt, "-b", "side")
        write(os.path.join(self.proj, ".git", "info", "exclude"), ".ai/local/\n.claude/\n.codex/\n")
        link = os.path.join(self.tmp, "link")
        os.symlink(os.path.join(self.proj, ".claude"), link)
        os.makedirs(os.path.join(self.proj, ".claude"))
        targets = [os.path.join(self.proj, ".ai", "local", "exported"), os.path.join(self.proj, ".ai"),
                   os.path.join(self.proj, ".claude", "x"), os.path.join(self.proj, ".codex", "x", "y"),
                   os.path.join(wt, ".claude", "x"), os.path.join(link, "x")]
        for where in targets:
            code, text, err = self.note("export", "--out", where)
            self.assertEqual(code, 1, where + text + err)
            self.assertIn("choose another directory", err + text)
            self.assertFalse(os.path.exists(os.path.join(where, "tricky.md")), where)

    def test_export_into_an_ignored_directory_of_a_worktree_under_claude_is_allowed(self):
        self.ok("import", "--from", self.src)
        write(os.path.join(self.proj, ".git", "info", "exclude"), ".ai/local/\n.claude/\nscratch/\n")
        wt = os.path.join(self.proj, ".claude", "worktrees", "w1")
        run_git(self.proj, "worktree", "add", "-q", wt, "-b", "side")
        code, text, err = self.note("export", "--out", os.path.join(wt, "scratch", "x"))
        self.assertEqual(code, 0, text + err)
        code, text, err = self.note("export", "--out", os.path.join(wt, ".claude", "x"))
        self.assertEqual(code, 1, text + err)
        self.assertIn("choose another directory", err + text)

    def test_export_warns_when_another_repository_does_not_ignore_the_directory(self):
        self.ok("import", "--from", self.src)
        other = self.repo("other")
        loose = os.path.join(other, "notes-out")
        code, text, err = self.note("export", "--out", loose)
        self.assertEqual(code, 0, text + err)
        self.assertIn("4 written", text)
        self.assertEqual(len([ln for ln in (text + err).splitlines() if "personal data" in ln]), 1)
        write(os.path.join(other, ".git", "info", "exclude"), "kept/\n")
        code, text, err = self.note("export", "--out", os.path.join(other, "kept", "n"))
        self.assertEqual(code, 0, text + err)
        self.assertNotIn("personal data", text + err)
        code, text, err = self.note("export", "--out", os.path.join(self.tmp, "plain"))
        self.assertEqual(code, 0, text + err)
        self.assertNotIn("personal data", text + err)

    def test_export_still_runs_without_git(self):
        self.ok("import", "--from", self.src)
        other = self.repo("other")
        env = self.env(PATH=os.path.join(self.tmp, "nobin"))
        code, text, err = self.note("export", "--out", os.path.join(other, "notes-out"), env=env)
        self.assertEqual(code, 0, text + err)
        self.assertIn("4 written", text)
        self.assertNotIn("personal data", text + err)

    def test_export_of_nothing_creates_nothing(self):
        out = self.out_dir()
        self.ok("export", "--out", out)
        self.assertFalse(os.path.exists(out))

    def test_retracted_notes_are_not_exported(self):
        self.ok("import", "--from", self.src)
        self.ok("retract", "tricky", "--why", "wrong")
        out = self.out_dir()
        self.ok("export", "--out", out)
        self.assertEqual(sorted(os.listdir(out)), sorted(n + ".md" for n in NAMES if n != "tricky"))


if __name__ == "__main__":
    unittest.main()
