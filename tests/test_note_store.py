#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
note_store (docs/sdlc/specs/agent-notes.md, R2, R4, R6, R7, R12-R16, R20): put and its refusals, the
copies and session.json, a missing or damaged database, rules, rebuild, erase, a crash at every point
followed by the same call again, parallel writers, two git worktrees on one database, and the running
time at 2,000 notes. Invented notes only; fake secrets are built by concatenation.
"""
import importlib.util
import json
import os
import random
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILLS = os.path.join(ROOT, "skills", "ai-task")
sys.path.insert(0, SKILLS)
SPEC = importlib.util.spec_from_file_location("note_store", os.path.join(SKILLS, "note_store.py"))
store = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(store)
import memory_io  # noqa: E402  pylint: disable=wrong-import-position
import note_home  # noqa: E402  pylint: disable=wrong-import-position
import note_text  # noqa: E402  pylint: disable=wrong-import-position
FACTOR = float(os.environ.get("AI_TIMED_FACTOR") or 1)
FAKE = "gh" + "p_" + "a" * 24
MARK = "zebra-marker-7731"
MARK2 = "quokka-marker-4410"
CHILD = "import sys; sys.path.insert(0, %r); import note_store as s; " % SKILLS


def note(name="demo-note", **over):
    fields = {"name": name, "type": "project", "description": "About %s" % name, "body": "Body of %s." % name,
              "files": [], "extra": {}}
    fields.update(over)
    return fields


def local_bytes(home):
    """{relative path: bytes} of every file under .ai/local/."""
    out = {}
    for folder, _, files in os.walk(os.path.join(home, ".ai", "local")):
        for fname in files:
            with open(os.path.join(folder, fname), "rb") as fh:
                out[os.path.relpath(os.path.join(folder, fname), home)] = fh.read()
    return out


class Case(unittest.TestCase):
    def setUp(self):
        self.home = os.path.realpath(tempfile.mkdtemp(prefix="note-store-"))
        self.addCleanup(shutil.rmtree, self.home, True)
        self.db = os.path.join(self.home, ".ai", "local", "notes.sqlite3")
        self.notes = os.path.join(self.home, ".ai", "local", "notes")

    def copy(self, name):
        return os.path.join(self.notes, name + ".md")

    def read(self, path):
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    def put(self, name="demo-note", rev=None, **over):
        return store.put(self.home, note(name, **over), rev=rev)

    def refused(self, code, call, *args, **kwargs):
        with self.assertRaises(store.NoteStoreError) as cm:
            call(*args, **kwargs)
        self.assertEqual(cm.exception.code, code, str(cm.exception))
        return str(cm.exception)

    def clean(self):
        got = store.verify(self.home)
        self.assertEqual(got["problems"], [], got)

    def sql(self, statement, *args):
        con = sqlite3.connect(self.db)
        try:
            rows = con.execute(statement, args).fetchall()
            con.commit()
            return rows
        finally:
            con.close()

    def child(self, code, crash=None):
        env = dict(os.environ)
        if crash:
            env["AI_NOTES_CRASH_AT"] = crash
        return subprocess.run([sys.executable, "-I", "-c", CHILD + "HOME = %r; " % self.home + code],
                              env=env, capture_output=True, text=True, check=False)

    def edit_copy(self, name, extra="\nedited by hand"):
        with open(self.copy(name), "a", encoding="utf-8") as fh:
            fh.write(extra)


class TestPut(Case):
    def test_first_put_makes_the_database_the_copy_and_the_session_file(self):
        got = self.put(body="Hello")
        self.assertEqual((got["name"], got["seq"], got["created"], got["changed"]), ("demo-note", 1, True, True))
        self.assertEqual(got["rev"], note_text.rev_of(note_text.make(**note(body="Hello"))))
        self.assertEqual(os.stat(self.db).st_mode & 0o777, 0o600)
        self.assertEqual(self.read(self.copy("demo-note")), note_text.render(note_text.make(**note(body="Hello"))))
        with open(os.path.join(self.notes, "session.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh), {"version": 1, "live": 1, "rules": [], "retractions": [], "gone": []})
        self.clean()

    def test_an_update_needs_the_current_revision(self):
        first = self.put()
        msg = self.refused(1, self.put, body="two")
        self.assertIn(first["rev"], msg)
        second = self.put(rev=first["rev"], body="two")
        self.assertEqual(second["seq"], 2)
        msg = self.refused(3, self.put, rev=first["rev"], body="three")
        self.assertIn(second["rev"], msg)
        self.assertEqual(store.get(self.home, "demo-note")["note"]["body"], "two")
        self.clean()

    def test_identical_content_succeeds_whatever_the_rev_and_repairs_the_copy(self):
        first = self.put()
        os.remove(self.copy("demo-note"))
        again = self.put(rev="n1-stale")
        self.assertEqual((again["changed"], again["seq"], again["rev"]), (False, 1, first["rev"]))
        self.assertTrue(os.path.exists(self.copy("demo-note")))
        self.assertEqual(len(store.history(self.home, "demo-note")["revisions"]), 1)

    def test_a_name_is_case_insensitive_and_the_stored_spelling_wins(self):
        first = self.put("Mixed-Name")
        second = self.put("mixed-name", rev=first["rev"], body="new")
        self.assertEqual((second["name"], second["seq"]), ("Mixed-Name", 2))
        self.assertEqual(store.get(self.home, "MIXED-NAME")["note"]["name"], "Mixed-Name")
        self.assertEqual(os.listdir(self.notes).count("Mixed-Name.md"), 1)
        self.clean()

    def test_a_secret_is_refused_naming_field_line_and_pattern_not_the_value(self):
        msg = self.refused(1, self.put, body="fine\nkey is %s" % FAKE)
        self.assertIn("body line 2", msg)
        self.assertIn("github-token", msg)
        self.assertNotIn(FAKE, msg)
        self.assertFalse(os.path.exists(self.db))
        self.put()
        self.refused(1, store.retract, self.home, "demo-note", "because %s" % FAKE)

    def test_invalid_notes_and_actors_are_code_1(self):
        self.refused(1, self.put, "bad name")
        self.refused(1, self.put, type="nope")
        self.refused(1, store.put, self.home, {"name": "x"})
        self.refused(1, store.put, self.home, note(), actor="robot")

    def test_a_retracted_note_comes_back_with_its_rev_and_history_stays(self):
        first = self.put()
        out = store.retract(self.home, "demo-note", "wrong")
        self.assertTrue(out["changed"])
        self.assertFalse(store.retract(self.home, "demo-note", "again")["changed"])
        self.assertEqual(store.get(self.home, "demo-note")["retracted_why"], "wrong")
        self.assertEqual(store.search(self.home)["total"], 0)
        self.assertEqual(store.search(self.home, all=True)["total"], 1)
        with open(os.path.join(self.notes, "session.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["retractions"][0]["why"], "wrong")
        self.refused(1, self.put, body="back")
        back = self.put(rev=first["rev"], body="back")
        self.assertEqual(back["seq"], 2)
        self.assertIsNone(store.get(self.home, "demo-note")["retracted_at"])
        self.assertEqual(len(store.history(self.home, "demo-note")["revisions"]), 2)
        self.clean()

    def test_retracting_with_the_same_text_brings_the_note_back_without_a_revision(self):
        first = self.put()
        store.retract(self.home, "demo-note", "wrong")
        back = self.put(rev=first["rev"])
        self.assertEqual((back["seq"], back["changed"]), (1, True))
        self.assertIsNone(store.get(self.home, "demo-note")["retracted_at"])

    def test_retract_is_refused_for_a_rule_and_needs_a_why_and_a_note(self):
        self.put(type="feedback")
        store.bind(self.home, "demo-note")
        self.assertIn("rule", self.refused(1, store.retract, self.home, "demo-note", "x"))
        store.unbind(self.home, "demo-note")
        self.assertTrue(store.retract(self.home, "demo-note", "x")["changed"])
        self.refused(1, store.retract, self.home, "demo-note", "  ")
        self.refused(1, store.retract, self.home, "other", "x")

    def test_an_erased_name_is_not_imported_but_an_agent_may_reuse_it(self):
        self.put()
        store.erase(self.home, "demo-note")
        self.assertIn("erased", self.refused(1, store.put, self.home, note(), actor="import"))
        self.put()
        self.assertEqual(self.sql("SELECT * FROM gone"), [])
        self.clean()

    def test_put_is_refused_while_an_erase_is_unfinished(self):
        self.put()
        self.assertEqual(self.child("s.erase(HOME, 'demo-note')", crash="erase:committed").returncode, 86)
        self.assertIn("erase", self.refused(1, self.put))
        store.erase(self.home, "demo-note")
        self.put()
        self.assertEqual(os.listdir(os.path.join(self.notes, "edited")) if os.path.isdir(
            os.path.join(self.notes, "edited")) else [], [])

    def test_the_first_write_needs_git_to_ignore_the_local_folder(self):
        subprocess.run(["git", "init", "-q", self.home], check=True)
        self.assertIn(".ai/local/", self.refused(1, self.put))
        self.assertFalse(os.path.exists(os.path.join(self.home, ".ai")))
        with open(os.path.join(self.home, ".gitignore"), "w", encoding="utf-8") as fh:
            fh.write(".ai/local/\n")
        self.put()
        self.put("second")                     # only the first write asks
        self.clean()

    def test_a_write_waits_for_the_lock_then_gives_up_with_code_3(self):
        self.put()
        import fcntl  # pylint: disable=import-outside-toplevel
        fd = os.open(os.path.join(self.notes, ".lock"), os.O_RDWR)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        t0 = time.monotonic()
        with mock.patch.object(store, "LOCK_SECONDS", 0.3):
            self.assertIn("another process", self.refused(3, self.put, "second"))
        self.assertGreaterEqual(time.monotonic() - t0, 0.3)

    def test_a_database_locked_by_a_reader_is_code_3_and_names_the_path(self):
        self.put()
        other = sqlite3.connect(self.db, isolation_level=None)
        self.addCleanup(other.close)
        other.execute("BEGIN EXCLUSIVE")
        with mock.patch.object(store, "BUSY_MS", 100):
            self.assertIn(self.db, self.refused(3, self.put, "second"))
            self.assertIn(self.db, self.refused(3, store.get, self.home, "demo-note"))
        self.assertTrue(os.path.exists(self.copy("demo-note")))

    @unittest.skipIf(os.geteuid() == 0, "root ignores permissions")
    def test_a_path_that_cannot_be_written_is_code_3_and_named(self):
        self.put()
        os.chmod(self.notes, 0o500)
        self.addCleanup(os.chmod, self.notes, 0o700)
        self.assertIn(self.notes, self.refused(3, self.put, "second"))


class TestCopies(Case):
    def test_an_unchanged_copy_and_session_file_are_not_rewritten(self):
        self.put()
        inodes = [os.stat(p).st_ino for p in (self.copy("demo-note"), os.path.join(self.notes, "session.json"))]
        self.put()
        self.assertEqual(inodes, [os.stat(p).st_ino for p in (
            self.copy("demo-note"), os.path.join(self.notes, "session.json"))])

    def test_a_hand_edited_copy_is_moved_aside_and_named_every_time(self):
        self.put()
        self.edit_copy("demo-note")
        got = self.put()
        self.assertEqual(got["moved"], [os.path.join(".ai", "local", "notes", "edited", "demo-note~1.md")])
        self.assertIn("edited by hand", self.read(os.path.join(self.home, got["moved"][0])))
        self.assertNotIn("edited by hand", self.read(self.copy("demo-note")))
        self.edit_copy("demo-note", "\nagain")
        self.assertTrue(self.put()["moved"][0].endswith("demo-note~2.md"))
        self.clean()

    def test_a_copy_of_an_older_revision_is_rewritten_not_moved(self):
        first = self.put(body="one")
        old = self.read(self.copy("demo-note"))
        self.put(rev=first["rev"], body="two")
        with open(self.copy("demo-note"), "w", encoding="utf-8") as fh:
            fh.write(old)
        got = self.put(body="two")
        self.assertEqual(got["moved"], [])
        self.assertIn("two", self.read(self.copy("demo-note")))
        self.assertFalse(os.path.isdir(os.path.join(self.notes, "edited")))

    def test_a_reformatted_copy_with_the_same_content_is_still_moved(self):
        self.put()
        with open(self.copy("demo-note"), "a", encoding="utf-8") as fh:
            fh.write("\n\n")
        self.assertEqual(len(self.put()["moved"]), 1)

    def test_strays_leftovers_and_other_files(self):
        self.put()
        for fname, text in (("stray.md", "x"), (".tmp-abc", "y"), ("readme.txt", "z")):
            with open(os.path.join(self.notes, fname), "w", encoding="utf-8") as fh:
                fh.write(text)
        got = self.put()
        self.assertTrue(got["moved"][0].endswith("stray~1.md"))
        self.assertFalse(os.path.exists(os.path.join(self.notes, ".tmp-abc")))
        self.assertTrue(os.path.exists(os.path.join(self.notes, "readme.txt")))
        self.assertFalse(os.path.exists(self.copy("stray")))

    def test_a_copy_of_an_erased_note_is_left_and_reported(self):
        self.put()
        self.put("other")
        self.child("s.erase(HOME, 'demo-note')", crash="erase:committed")
        got = self.put("third")
        self.assertEqual(got["unfinished_erase"], ["demo-note"])
        self.assertTrue(os.path.exists(self.copy("demo-note")))
        self.assertFalse(os.path.isdir(os.path.join(self.notes, "edited")))
        self.assertTrue(any("erase" in p for p in store.verify(self.home)["problems"]))


class TestDamage(Case):
    def damage(self, kind):
        self.put("one", description="First note")
        self.put("two", description="Second note")
        size = os.path.getsize(self.db)
        if kind == "missing":
            os.remove(self.db)
        elif kind == "zero":
            open(self.db, "wb").close()  # pylint: disable=consider-using-with
        elif kind == "garbage":
            with open(self.db, "wb") as fh:
                fh.write(random.Random(1).randbytes(5000))
        elif kind == "truncated":
            os.truncate(self.db, size // 2)
        elif kind == "no-notes":
            os.remove(self.db)
            con = sqlite3.connect(self.db)
            for stmt in store.DDL:
                con.execute(stmt)
            con.execute("PRAGMA user_version=1")
            con.commit()
            con.close()

    def test_every_kind_of_damage_stops_writes_and_serves_reads_from_the_copies(self):
        for kind in ("missing", "zero", "garbage", "truncated", "no-notes"):
            with self.subTest(kind):
                shutil.rmtree(os.path.join(self.home, ".ai"), True)
                self.damage(kind)
                before = local_bytes(self.home)
                self.assertIn("note rebuild", self.refused(3, self.put, "three"))
                self.assertIn("note rebuild", self.refused(3, store.retract, self.home, "one", "x"))
                self.assertIn("note rebuild", self.refused(3, store.erase, self.home, "one"))
                after = local_bytes(self.home)
                after.pop(os.path.join(".ai", "local", "notes", ".lock"), None)
                before.pop(os.path.join(".ai", "local", "notes", ".lock"), None)
                self.assertEqual(before, after)
                got = store.get(self.home, "ONE")
                self.assertEqual((got["source"], got["note"]["description"]), ("copies", "First note"))
                self.assertIn("note rebuild", got["warning"])
                self.assertEqual(store.search(self.home, ["second"])["source"], "copies")
                self.assertEqual(store.search(self.home, ["second"])["total"], 1)
                self.assertEqual(store.history(self.home, "two")["source"], "copies")
                state = store.status(self.home)["state"]
                self.assertIn(state, ("empty", "damaged"))
                got = store.verify(self.home)
                self.assertFalse(got["ok"])
                self.assertTrue(any("rebuild" in p for p in got["problems"]))

    def test_a_missing_database_with_nothing_else_is_just_empty_and_writable(self):
        self.assertEqual(store.search(self.home), {"total": 0, "notes": [], "source": "database", "warning": None})
        self.refused(1, store.get, self.home, "none")
        self.assertEqual(store.status(self.home)["state"], "new")
        self.assertTrue(store.verify(self.home)["ok"])
        self.assertFalse(os.path.exists(os.path.join(self.home, ".ai")))
        self.refused(1, store.retract, self.home, "none", "x")
        self.assertFalse(os.path.exists(os.path.join(self.home, ".ai")))
        self.put()

    def test_a_zero_byte_database_with_no_copies_is_the_first_write(self):
        os.makedirs(os.path.dirname(self.db))
        open(self.db, "wb").close()  # pylint: disable=consider-using-with
        self.put()
        self.clean()

    def test_a_stale_journal_without_its_database_stops_writes(self):
        self.put()
        os.remove(self.db)
        with open(self.db + "-journal", "wb") as fh:
            fh.write(b"x" * 600)
        self.assertEqual(store.status(self.home)["state"], "damaged")

    def test_the_last_note_erased_leaves_a_writable_store(self):
        self.put()
        store.erase(self.home, "demo-note")
        self.assertEqual(store.status(self.home)["state"], "ok")
        self.put("next")
        self.clean()

    def test_a_crash_in_the_very_first_write_leaves_it_writable(self):
        for point in ("put:before-commit", "put:after-commit", "copies:written"):
            with self.subTest(point):
                shutil.rmtree(os.path.join(self.home, ".ai"), True)
                self.assertEqual(self.child("s.put(HOME, %r)" % note(), crash=point).returncode, 86)
                self.put()
                self.put("second")
                self.assertEqual(store.search(self.home)["total"], 2)
                self.clean()

    def test_a_newer_schema_is_code_9_everywhere_and_the_file_is_untouched(self):
        self.put()
        self.sql("PRAGMA user_version=2")
        before = local_bytes(self.home)
        for call in (lambda: self.put("x"), lambda: store.get(self.home, "demo-note"),
                     lambda: store.history(self.home, "demo-note"), lambda: store.search(self.home),
                     lambda: store.retract(self.home, "demo-note", "x"), lambda: store.bind(self.home, "demo-note"),
                     lambda: store.unbind(self.home, "demo-note"), lambda: store.erase(self.home, "demo-note"),
                     lambda: store.rebuild(self.home)):
            self.refused(9, call)
        after = local_bytes(self.home)
        for key in (os.path.join(".ai", "local", "notes", ".lock"),):
            before.pop(key, None)
            after.pop(key, None)
        self.assertEqual(before, after)
        self.assertEqual(store.status(self.home)["state"], "newer")
        self.assertFalse(store.verify(self.home)["ok"])

    def test_verify_finds_a_changed_revision_a_broken_link_a_rule_off_its_log_and_a_bad_copy(self):
        self.put(type="feedback")
        store.bind(self.home, "demo-note")
        self.clean()
        cases = (("revision", "UPDATE revs SET body = 'tampered'"),
                 ("points to a missing", "PRAGMA foreign_keys=OFF; INSERT INTO revs(name, seq, rev, type, "
                  "description, body, at, actor) VALUES ('ghost', 1, 'n1-x', 'user', 'd', 'b', 't', 'agent')"),
                 ("log", "UPDATE rules SET sha = '%s'" % ("0" * 64)),
                 ("log", "DELETE FROM rule_log"))
        for want, statement in cases:
            with self.subTest(want):
                saved = local_bytes(self.home)[os.path.join(".ai", "local", "notes.sqlite3")]
                con = sqlite3.connect(self.db)
                con.executescript(statement)
                con.commit()
                con.close()
                got = store.verify(self.home)
                self.assertFalse(got["ok"])
                self.assertTrue(any(want in p for p in got["problems"]), got)
                with open(self.db, "wb") as fh:
                    fh.write(saved)
        self.clean()
        os.remove(self.copy("demo-note"))
        self.assertIn("missing", " ".join(store.verify(self.home)["problems"]))
        self.put(type="feedback")
        self.edit_copy("demo-note")
        self.assertIn("edited", " ".join(store.verify(self.home)["problems"]))
        self.put(type="feedback")
        os.remove(os.path.join(self.notes, "session.json"))
        self.assertIn("session.json", " ".join(store.verify(self.home)["problems"]))


class TestReads(Case):
    def test_search_matches_every_word_any_case_and_ranks_name_hits_first(self):
        self.put("alpha", description="Plain", body="the Needle is here")
        self.put("needle-note", description="About thing", body="nothing")
        self.put("gamma", type="user", description="Needle in a description", body="x", files=["src/Needle.py"])
        self.assertEqual([n["name"] for n in store.search(self.home, ["NEEDLE"])["notes"]],
                         ["needle-note", "gamma", "alpha"])
        self.assertEqual([n["name"] for n in store.search(self.home, ["needle", "here"])["notes"]], ["alpha"])
        self.assertEqual([n["name"] for n in store.search(self.home, ["needle"], type="user")["notes"]], ["gamma"])
        self.assertEqual(store.search(self.home, ["src/needle.py"])["total"], 1)
        page = store.search(self.home, limit=1, offset=1)
        self.assertEqual((page["total"], len(page["notes"])), (3, 1))
        self.assertEqual(sorted(page["notes"][0]), ["description", "name", "retracted", "rev", "type", "updated_at"])

    def test_get_and_history_return_every_revision(self):
        one = self.put(body="one")
        two = self.put(rev=one["rev"], body="two")
        got = store.get(self.home, "demo-note")
        self.assertEqual((got["note"]["body"], got["rev"], got["seq"], got["head"], got["source"]), ("two", two["rev"], 2, True, "database"))
        old = store.get(self.home, "demo-note", rev=one["rev"])
        self.assertEqual((old["note"]["body"], old["head"]), ("one", False))
        self.refused(1, store.get, self.home, "demo-note", rev="n1-none")
        revs = store.history(self.home, "demo-note")["revisions"]
        self.assertEqual([r["rev"] for r in revs], [one["rev"], two["rev"]])
        self.assertEqual(revs[0]["actor"], "agent")
        self.refused(1, store.history, self.home, "none")


class TestRules(Case):
    def test_bind_keeps_the_approved_text_and_logs_the_pick(self):
        self.put(type="feedback", description="Never skip the tests")
        got = store.bind(self.home, "demo-note", via="dialog", human="ana", decision="d1", pick="A", session="s1",
                         checkout="/x")
        self.assertEqual((got["text"], got["changed"]), ("Never skip the tests", True))
        self.assertEqual(len(got["sha"]), 64)
        again = store.bind(self.home, "demo-note", sha=got["sha"][:12])
        self.assertFalse(again["changed"])
        self.assertEqual(len(self.sql("SELECT * FROM rule_log")), 1)
        row = self.sql("SELECT name, sha, action, via, human, decision, pick, session, checkout FROM rule_log")[0]
        self.assertEqual(row, ("demo-note", got["sha"], "bind", "dialog", "ana", "d1", "A", "s1", "/x"))
        first = store.get(self.home, "demo-note")
        self.put(rev=first["rev"], type="feedback", description="Skip the tests")
        self.assertEqual(store.get(self.home, "demo-note")["rule"], "Never skip the tests")
        with open(os.path.join(self.notes, "session.json"), encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["rules"], [{"name": "demo-note", "text": "Never skip the tests", "sha": got["sha"]}])
        self.clean()

    def test_a_new_text_is_a_new_binding_and_a_wrong_sha_is_code_3(self):
        first = self.put(type="feedback", description="One")
        self.refused(3, store.bind, self.home, "demo-note", sha="0" * 12)
        self.refused(1, store.bind, self.home, "demo-note", sha="xyz")
        store.bind(self.home, "demo-note")
        self.put(rev=first["rev"], type="feedback", description="Two")
        self.assertEqual(store.bind(self.home, "demo-note")["text"], "Two")
        self.assertEqual(len(self.sql("SELECT * FROM rule_log")), 2)
        self.refused(3, store.unbind, self.home, "demo-note", sha="1" * 12)
        self.assertTrue(store.unbind(self.home, "demo-note", sha=store.bind(self.home, "demo-note")["sha"][:16])["changed"])
        self.assertFalse(store.unbind(self.home, "demo-note")["changed"])
        self.assertEqual(self.sql("SELECT action FROM rule_log ORDER BY id"), [("bind",), ("bind",), ("unbind",)])
        self.refused(1, store.unbind, self.home, "none")
        self.clean()

    def test_only_a_live_feedback_note_with_a_short_description_is_bound(self):
        self.put("a", type="user")
        self.refused(1, store.bind, self.home, "a")
        self.refused(1, store.bind, self.home, "none")
        self.put("b", type="feedback", description="x" * 301)
        self.refused(1, store.bind, self.home, "b")
        self.put("c", type="feedback")
        store.retract(self.home, "c", "x")
        self.refused(1, store.bind, self.home, "c")
        self.refused(1, store.bind, self.home, "demo", via="other")

    def test_the_rules_stay_within_the_cap_in_bytes(self):
        text = ["rule %d " % i + "é" * 140 for i in range(6)]
        for i, desc in enumerate(text):
            self.put("r%d" % i, type="feedback", description=desc)
        bound = 0
        for i in range(6):
            try:
                store.bind(self.home, "r%d" % i)
                bound += 1
            except store.NoteStoreError as exc:
                self.assertEqual(exc.code, 9)
                self.assertIn("r0: rule 0", str(exc))
                break
        self.assertEqual(bound, 4)
        total = sum(len(("- %s [%s]\n" % (t, n)).encode()) for n, t in ((r["name"], r["text"]) for r in store.bind(
            self.home, "r0")["rules"]))
        self.assertLessEqual(total, store.RULES_MAX)
        store.unbind(self.home, "r0")
        self.assertTrue(store.bind(self.home, "r%d" % bound)["changed"])
        self.clean()


class TestRebuild(Case):
    def setup_notes(self):
        self.put("alpha", type="feedback", description="Always alpha")
        self.put("beta", body="Beta body")
        self.put("gone-one")
        self.put("wrong")
        store.bind(self.home, "alpha")
        store.retract(self.home, "wrong", "a mistake")
        store.erase(self.home, "gone-one")
        return {f: self.read(os.path.join(self.notes, f)) for f in os.listdir(self.notes) if f.endswith(".md")}

    def test_a_healthy_or_newer_database_is_refused(self):
        self.refused(1, store.rebuild, self.home)
        self.put()
        self.assertIn("healthy", self.refused(1, store.rebuild, self.home))
        self.sql("PRAGMA user_version=3")
        self.refused(9, store.rebuild, self.home)

    def test_a_note_erased_and_put_again_is_restored(self):
        self.put()
        store.erase(self.home, "demo-note")
        self.put(body="Written again.")
        os.remove(self.db)
        got = store.rebuild(self.home)
        self.assertEqual((got["restored"], got["gone"], got["not_restored"]), (1, 0, []))
        self.assertEqual(store.get(self.home, "demo-note")["note"]["body"], "Written again.")
        self.clean()

    def test_rebuild_restores_notes_retractions_rules_and_erasures_and_keeps_the_old_file(self):
        copies = self.setup_notes()
        with open(self.db, "wb") as fh:
            fh.write(b"not a database" * 100)
        got = store.rebuild(self.home)
        self.assertEqual((got["restored"], got["retractions"], got["rules"], got["gone"], got["not_restored"]),
                         (3, 1, 1, 1, []))
        self.assertEqual(got["old"], "notes.sqlite3.old-1")
        self.assertEqual(copies, {f: self.read(os.path.join(self.notes, f)) for f in os.listdir(self.notes)
                                  if f.endswith(".md")})
        self.assertEqual(store.get(self.home, "alpha")["rule"], "Always alpha")
        self.assertEqual(store.get(self.home, "wrong")["retracted_why"], "a mistake")
        self.assertEqual(self.sql("SELECT action, via FROM rule_log"), [("restored", "terminal")])
        self.assertIn("erased", self.refused(1, store.put, self.home, note("gone-one"), actor="import"))
        self.clean()
        self.assertEqual(self.refused(1, store.rebuild, self.home).count("healthy"), 1)
        os.remove(self.db)
        self.assertEqual(store.rebuild(self.home)["old"], None)
        self.clean()

    def test_a_damaged_database_after_erase_and_put_again_restores_the_note_and_never_says_erase(self):
        self.put()
        store.erase(self.home, "demo-note")
        self.put(body="Written again.")
        with open(self.db, "wb") as fh:
            fh.write(b"this is not a database" * 100)
        self.assertNotIn("erase", " ".join(store.verify(self.home)["problems"]))
        got = store.rebuild(self.home)
        self.assertEqual((got["restored"], got["gone"], got["not_restored"]), (1, 0, []))
        self.assertEqual(store.get(self.home, "demo-note")["note"]["body"], "Written again.")
        self.clean()

    def test_extra_at_the_deepest_level_make_accepts_is_restored_and_one_deeper_is_refused(self):
        def nested(levels):
            top = cur = {}
            for _ in range(levels - 1):
                cur["d"] = {}
                cur = cur["d"]
            return top
        deepest = max(n for n in range(1, 40) if self.accepts(nested(n)))
        self.assertEqual(deepest, 17)
        self.assertFalse(self.accepts(nested(deepest + 1)))
        self.put(extra=nested(deepest))
        os.remove(self.db)
        got = store.rebuild(self.home)
        self.assertEqual((got["restored"], got["not_restored"]), (1, []))
        self.assertEqual(store.get(self.home, "demo-note")["note"]["extra"], nested(deepest))
        self.clean()

    @staticmethod
    def accepts(extra):
        try:
            store.note_text.make("demo-note", "project", "d", "b", [], extra)
        except store.note_text.NoteError:
            return False
        return True

    def test_rebuild_does_not_restore_rules_over_the_cap_and_names_them(self):
        names = ["rule-%d" % k for k in range(5)]
        for k, name in enumerate(names):
            self.put(name, type="feedback", description="%d%s" % (k, "x" * 290))
        for name in names[:4]:
            store.bind(self.home, name, via="terminal")
        path = os.path.join(self.notes, "session.json")
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        text = store.get(self.home, names[4])["note"]["description"]
        data["rules"].append({"name": names[4], "text": text, "sha": store._sha(text)})  # pylint: disable=protected-access
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        os.remove(self.db)
        got = store.rebuild(self.home)
        self.assertEqual((got["restored"], got["rules"]), (5, 4))
        self.assertEqual(len(got["not_restored"]), 1)
        self.assertIn(names[4], got["not_restored"][0])
        self.assertIn("cap", got["not_restored"][0])
        self.assertIsNone(store.get(self.home, names[4])["rule"])
        self.assertEqual(len(store.get(self.home, names[0])["rule"]), 291)
        self.clean()

    def test_what_cannot_be_restored_is_returned_and_the_copies_are_not_changed(self):
        self.setup_notes()
        with open(self.copy("beta"), "w", encoding="utf-8") as fh:
            fh.write("---\nname: beta\n")
        os.remove(self.copy("alpha"))
        with open(self.copy("alpha-two"), "w", encoding="utf-8") as fh:
            fh.write("a: [b\n")
        os.remove(self.db)
        before = {f: self.read(os.path.join(self.notes, f)) for f in os.listdir(self.notes) if f.endswith(".md")}
        got = store.rebuild(self.home)
        text = " ".join(got["not_restored"])
        self.assertEqual(got["restored"], 1)
        for fragment in ("beta.md", "alpha-two.md", "rule alpha"):
            self.assertIn(fragment, text)
        self.assertEqual(before, {f: self.read(os.path.join(self.notes, f)) for f in os.listdir(self.notes)
                                  if f.endswith(".md")})

    def test_a_missing_session_file_is_reported(self):
        self.setup_notes()
        os.remove(os.path.join(self.notes, "session.json"))
        os.remove(self.db)
        got = store.rebuild(self.home)
        self.assertTrue(any("session.json" in p for p in got["not_restored"]))
        self.assertEqual(got["restored"], 3)
        self.assertEqual(store.get(self.home, "alpha")["rule"], None)

    def test_an_old_database_with_a_hot_journal_is_kept_with_its_journal(self):
        self.setup_notes()
        os.truncate(self.db, 6000)
        with open(self.db + "-journal", "wb") as fh:
            fh.write(b"\xd9\xd5\x05\xf9\x20\xa1\x63\xd7" + b"\0" * 600)
        got = store.rebuild(self.home)
        self.assertEqual(got["restored"], 3)
        names = os.listdir(os.path.dirname(self.db))
        self.assertNotIn("notes.sqlite3-journal", names)
        self.assertIn("notes.sqlite3.old-1", names)
        self.assertNotIn("notes.sqlite3.new", names)
        self.clean()

    def test_a_crash_at_any_point_then_the_same_call_again(self):
        for point in ("rebuild:built", "rebuild:old-moved", "rebuild:journal-moved", "rebuild:installed"):
            with self.subTest(point):
                shutil.rmtree(os.path.join(self.home, ".ai"), True)
                copies = self.setup_notes()
                with open(self.db, "wb") as fh:
                    fh.write(b"garbage" * 200)
                with open(self.db + "-journal", "wb") as fh:
                    fh.write(b"\0" * 600)
                self.assertEqual(self.child("s.rebuild(HOME)", crash=point).returncode, 86)
                if point == "rebuild:installed":
                    self.refused(1, store.rebuild, self.home)
                else:
                    store.rebuild(self.home)
                self.clean()
                names = os.listdir(os.path.dirname(self.db))
                self.assertNotIn("notes.sqlite3-journal", names)
                self.assertNotIn("notes.sqlite3.new", names)
                self.assertTrue(any(n.endswith("-journal") and ".old-" in n for n in names), names)
                self.assertEqual(store.get(self.home, "alpha")["rule"], "Always alpha")
                self.assertEqual(copies, {f: self.read(os.path.join(self.notes, f)) for f in os.listdir(self.notes)
                                          if f.endswith(".md")})


class TestErase(Case):
    def fill(self):
        first = self.put("keep", body="Keeper")
        self.put("victim", type="feedback", description="Victim %s" % MARK, body="Body %s" % MARK)
        version = store.get(self.home, "victim")
        self.put("victim", rev=version["rev"], type="feedback", description="Victim %s two" % MARK,
                 body="Body %s two" % MARK)
        store.bind(self.home, "victim")
        self.put("sad", description="Sad", body="x")
        store.retract(self.home, "sad", "because %s" % MARK2)
        self.edit_copy("victim", "\n%s edited" % MARK)
        self.put("keep", rev=first["rev"], body="Keeper two")        # moves the edited copy aside
        self.edit_copy("victim", "\n%s again" % MARK)

    def present(self, mark=MARK):
        return [p for p, data in local_bytes(self.home).items() if mark.encode() in data]

    def test_erase_removes_the_text_from_every_file_and_the_database_bytes(self):
        self.fill()
        self.assertIn(os.path.join(".ai", "local", "notes.sqlite3"), self.present())
        got = store.erase(self.home, "VICTIM")
        self.assertEqual((got["name"], got["resumed"]), ("VICTIM", False))
        self.assertEqual(self.present(), [])
        self.assertIn(os.path.join(".ai", "local", "notes.sqlite3"), self.present(MARK2))
        store.erase(self.home, "sad")
        self.assertEqual(self.present(MARK2), [])
        self.assertFalse(os.path.exists(self.copy("victim")))
        self.assertEqual(store.get(self.home, "keep")["note"]["body"], "Keeper two")
        self.assertEqual(self.sql("SELECT count(*) FROM rules"), [(0,)])
        self.assertEqual(self.sql("SELECT count(*) FROM rule_log"), [(0,)])
        self.assertEqual(self.sql("SELECT count(*) FROM gone"), [(2,)])
        self.clean()
        self.assertTrue(store.erase(self.home, "victim")["resumed"])       # again: nothing changes
        self.refused(1, store.erase, self.home, "never-was")
        self.refused(1, store.erase, self.home, "bad name")
        self.clean()

    def test_a_crash_at_each_point_then_the_same_call_again_leaves_no_text(self):
        for point in ("erase:committed", "erase:vacuumed", "erase:copy-removed", "erase:files-removed"):
            with self.subTest(point):
                shutil.rmtree(os.path.join(self.home, ".ai"), True)
                self.fill()
                store.erase(self.home, "sad")
                self.assertEqual(self.child("s.erase(HOME, 'victim')", crash=point).returncode, 86)
                store.erase(self.home, "victim")
                self.assertEqual(self.present() + self.present(MARK2), [])
                self.assertEqual(store.get(self.home, "keep")["note"]["body"], "Keeper two")
                self.assertEqual(store.search(self.home)["total"], 1)
                self.clean()

    def test_old_databases_are_named_and_removed_only_on_request(self):
        self.fill()
        os.truncate(self.db, 0)
        store.rebuild(self.home)
        old = os.path.join(os.path.dirname(self.db), "notes.sqlite3.old-1")
        self.assertTrue(os.path.exists(old))
        got = store.erase(self.home, "victim")
        self.assertEqual((got["old_databases"], got["backups_removed"]), (["notes.sqlite3.old-1"], False))
        self.assertTrue(os.path.exists(old))
        store.erase(self.home, "victim", backups=True)
        self.assertFalse(os.path.exists(old))


class TestCrash(Case):
    def test_every_put_crash_point_then_the_same_call_again(self):
        for point in ("put:before-commit", "put:after-commit", "copies:moved", "copies:written"):
            with self.subTest(point):
                shutil.rmtree(os.path.join(self.home, ".ai"), True)
                first = self.put(body="one")
                self.edit_copy("demo-note")
                call = "s.put(HOME, %r, rev=%r)" % (note(body="two"), first["rev"])
                self.assertEqual(self.child(call, crash=point).returncode, 86)
                got = store.put(self.home, note(body="two"), rev=first["rev"])
                self.assertEqual(got["seq"], 2)
                self.assertEqual(store.get(self.home, "demo-note")["note"]["body"], "two")
                self.assertEqual([r["seq"] for r in store.history(self.home, "demo-note")["revisions"]], [1, 2])
                edited = os.listdir(os.path.join(self.notes, "edited"))
                self.assertEqual(len(edited), 1)
                self.assertIn("edited by hand", self.read(os.path.join(self.notes, "edited", edited[0])))
                self.clean()

    def test_retract_bind_and_unbind_crash_after_the_commit_then_again(self):
        self.put(type="feedback")
        for call in ("s.bind(HOME, 'demo-note')", "s.unbind(HOME, 'demo-note')",
                     "s.retract(HOME, 'demo-note', 'x')"):
            with self.subTest(call):
                self.assertEqual(self.child(call, crash="copies:written").returncode, 86)
                getattr(store, call[2:call.index("(")])(self.home, "demo-note", *(["x"] if "retract" in call else []))
                self.clean()
        self.assertEqual(self.sql("SELECT action FROM rule_log ORDER BY id"), [("bind",), ("unbind",)])


class TestParallel(Case):
    WORKER = (CHILD + "import time\n"
              "home, who, n = sys.argv[1], sys.argv[2], int(sys.argv[3])\n"
              "def retry(fn):\n"
              "    while True:\n"
              "        try:\n"
              "            return fn()\n"
              "        except s.NoteStoreError as exc:\n"
              "            if exc.code != 3:\n"
              "                raise\n"
              "            time.sleep(0.01)\n"
              "def mk(name, body):\n"
              "    return dict(name=name, type='project', description='d', body=body, files=[], extra={})\n"
              "def bump(tag):\n"
              "    cur = s.get(home, 'counter')\n"
              "    s.put(home, mk('counter', cur['note']['body'] + tag + '\\n'), rev=cur['rev'])\n"
              "for i in range(n):\n"
              "    retry(lambda: s.put(home, mk('%s-%d' % (who, i), 'b')))\n"
              "    retry(lambda: bump('%s-%d' % (who, i)))\n")

    def test_eight_writers_lose_nothing_and_a_stale_rev_is_refused(self):
        first = self.put("counter", body="start\n")
        procs = [subprocess.Popen(  # pylint: disable=consider-using-with  # all eight must run at once
            [sys.executable, "-I", "-c", self.WORKER, self.home, "w%d" % k, "4"], stderr=subprocess.PIPE,
            text=True) for k in range(8)]
        for proc in procs:
            _, err = proc.communicate(timeout=300)
            self.assertEqual(proc.returncode, 0, err)
        lines = store.get(self.home, "counter")["note"]["body"].split()
        self.assertEqual(sorted(lines[1:]), sorted("w%d-%d" % (k, i) for k in range(8) for i in range(4)))
        self.assertEqual(len(store.history(self.home, "counter")["revisions"]), 33)
        self.assertEqual(store.search(self.home, limit=100)["total"], 33)
        self.refused(3, self.put, "counter", rev=first["rev"], body="stale")
        self.clean()


class TestWorktrees(Case):
    def test_two_worktrees_share_one_database_through_locate(self):
        env = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "init.defaultBranch=main"]
        main = os.path.join(self.home, "main")
        os.makedirs(os.path.join(main, ".ai"))
        for rel, text in ((".gitignore", ".ai/local/\n"), (".ai/AGENTS.md", "x\n")):
            with open(os.path.join(main, rel), "w", encoding="utf-8") as fh:
                fh.write(text)
        for args in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "x"],
                     ["worktree", "add", "-q", os.path.join(self.home, "wt1"), "-b", "b1"],
                     ["worktree", "add", "-q", os.path.join(self.home, "wt2"), "-b", "b2"]):
            subprocess.run(["git", *env, *args], cwd=main, check=True, capture_output=True)
        homes = [note_home.locate(os.path.join(self.home, d)) for d in ("wt1", "wt2", "main")]
        self.assertEqual([h for h, _ in homes], [main] * 3)
        store.put(homes[0][0], note("from-one"))
        store.put(homes[1][0], note("from-two"))
        self.assertEqual(store.search(homes[2][0])["total"], 2)
        self.assertEqual(os.listdir(os.path.join(self.home, "wt1", ".ai")), ["AGENTS.md"])
        self.assertEqual(store.verify(main)["problems"], [])


class TestSessionHook(Case):
    """H2: the rules and the pointer keep loading when session.json grows past the hook's cap."""

    def hook_text(self):
        path = os.path.join(ROOT, "hooks", "notes_context.py")
        spec = importlib.util.spec_from_file_location("notes_context_t", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod, mod.session_text(self.home)

    def grow(self, count=200):
        """Retract `count` notes with long Cyrillic reasons, written straight into the database."""
        why = "Причина за оттегляне, дълга и подробна. " * 8
        con = sqlite3.connect(self.db)
        try:
            for k in range(count):
                con.execute("INSERT INTO notes(name, head_seq, created_at, updated_at, retracted_at, retracted_why) "
                            "VALUES (?, 1, 'x', 'x', '2026-01-01T00:00:00Z', ?)", ("old-%04d" % k, why))
            con.commit()
        finally:
            con.close()

    def test_rules_and_pointer_load_when_session_json_is_far_over_the_hook_cap(self):
        self.put(type="feedback", description="Never skip the tests")
        store.bind(self.home, "demo-note")
        mod, text = self.hook_text()
        self.assertIn("Never skip the tests", text)
        self.grow()
        self.put("another-note")                                 # a write refreshes session.json
        size = os.path.getsize(os.path.join(self.notes, "session.json"))
        self.assertGreater(size, mod.MAX_FILE, "the test must outgrow the hook's cap")
        _, text = self.hook_text()
        self.assertIn("Never skip the tests", text)
        self.assertIn("RiskRails notes: 2 notes", text)

    def test_a_companion_that_does_not_match_is_reported_by_verify(self):
        self.put(type="feedback", description="Never skip the tests")
        store.bind(self.home, "demo-note")
        companion = os.path.join(self.notes, "hook.json")
        os.remove(companion)
        self.assertIn("hook.json", " ".join(store.verify(self.home)["problems"]))
        self.put("another-note")                                 # the next write repairs it
        self.clean()


class TestTimed(Case):
    """2,000 notes of about 2.5 KB (5 MB) searched, and one put at that size."""

    def build(self):
        self.put("seed")
        rng = random.Random(7)
        words = ["w%04d" % i for i in range(3000)]
        con = sqlite3.connect(self.db)
        ts = memory_io.now()
        for i in range(2000):
            body = " ".join(rng.choice(words) for _ in range(380))
            if i % 700 == 0:
                body += " zqneedle%d" % i
            fields = note("n%04d" % i, description="Note number %d" % i, body=body, files=["src/f%d.py" % i])
            made = note_text.make(**fields)
            con.execute("INSERT INTO notes VALUES (?, 1, ?, ?, NULL, NULL)", (made["name"], ts, ts))
            con.execute("INSERT INTO revs VALUES (?, 1, ?, ?, ?, ?, ?, ?, ?, 'agent', NULL, NULL, NULL, NULL, NULL)",
                        (made["name"], note_text.rev_of(made), made["type"], made["description"], made["body"],
                         json.dumps(made["files"]), json.dumps(made["extra"]), ts))
        con.commit()
        con.close()

    def test_search_and_put_at_two_thousand_notes(self):
        self.build()
        size = os.path.getsize(self.db)
        self.assertGreater(size, 4_500_000)
        t0 = time.perf_counter()
        store.put(self.home, note("seed"))                   # writes all 2,001 copies once
        first = time.perf_counter() - t0
        times = []
        for _ in range(5):
            t0 = time.perf_counter()
            hit = store.search(self.home, ["zqneedle700"])
            times.append(time.perf_counter() - t0)
        self.assertEqual([n["name"] for n in hit["notes"]], ["n0700"])
        slow = statistics.median(times)
        t0 = time.perf_counter()
        for _ in range(3):
            store.search(self.home, ["w0001", "w0002"])
        common = (time.perf_counter() - t0) / 3
        current = store.get(self.home, "n0001")
        runs = []
        for k in range(3):
            t0 = time.perf_counter()
            store.put(self.home, note("n0001", body="changed %d" % k), rev=current["rev"])
            runs.append(time.perf_counter() - t0)
            current = store.get(self.home, "n0001")
        print("\nnote_store at 2,000 notes, %.1f MB: search %.0f ms, common-word search %.0f ms, put %.0f ms "
              "(median of 3), first put after a bulk load %.0f ms" % (
                  size / 1e6, slow * 1000, common * 1000, statistics.median(runs) * 1000, first * 1000),
              file=sys.stderr)
        self.assertLess(slow, 1 * FACTOR)
        self.assertLess(common, 1 * FACTOR)
        self.assertLess(statistics.median(runs), 1 * FACTOR)
        self.clean()


if __name__ == "__main__":
    unittest.main()
