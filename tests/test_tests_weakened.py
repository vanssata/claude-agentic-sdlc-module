#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
R2 and R3: the `tests_weakened` sensor lists test files a task deleted or cut by more than a
quarter; `close` shows that fact and the "not proven" lines and never refuses because of them.
Every project is a scratch git repository in a temp directory.
"""
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "ai-task"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import sensors  # noqa: E402  pylint: disable=wrong-import-position
from rr_state import close as rr_close  # noqa: E402  pylint: disable=wrong-import-position
from test_ai_task_state import CLEAN, Project  # noqa: E402  pylint: disable=wrong-import-position

TEN = "".join("line %d\n" % i for i in range(10))


class Repo:
    """A scratch git repository; tree() is the worktree as sensors.py snapshots it."""

    def __init__(self, files):
        self.tmp = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with
        self.root = self.tmp.name
        subprocess.run(["git", "init", "-q", self.root], check=True)
        for rel, text in files.items():
            self.write(rel, text)

    def write(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def remove(self, rel):
        os.remove(os.path.join(self.root, rel))

    def tree(self):
        return sensors.snapshot_tree(self.root)


class TestSensor(unittest.TestCase):
    def setUp(self):
        self.repo = Repo({"tests/test_a.py": TEN, "tests/test_b.py": TEN, "tests/test_c.py": TEN,
                          "src/code.py": TEN, "docs/x.md": TEN})
        self.addCleanup(self.repo.tmp.cleanup)
        self.before = self.repo.tree()

    def weakened(self):
        return {w["path"]: w["reason"] for w in sensors.tests_weakened(self.repo.root, self.before, self.repo.tree())}

    def test_a_deleted_test_file_is_listed(self):
        self.repo.remove("tests/test_a.py")
        self.assertEqual(self.weakened(), {"tests/test_a.py": "deleted"})

    def test_a_test_file_changed_by_more_than_a_quarter_is_listed(self):
        self.repo.write("tests/test_b.py", "".join("line %d\n" % i for i in range(7)))   # 3 of 10 lines gone
        got = self.weakened()
        self.assertEqual(list(got), ["tests/test_b.py"])
        self.assertIn("3 of 10 lines", got["tests/test_b.py"])

    def test_a_small_edit_and_an_addition_are_not_listed(self):
        self.repo.write("tests/test_b.py", TEN.replace("line 1\n", "line one\n"))         # 1 of 10
        self.repo.write("tests/test_c.py", TEN + "".join("more %d\n" % i for i in range(30)))   # only added
        self.assertEqual(self.weakened(), {})

    def test_two_lines_of_ten_are_not_listed(self):
        self.repo.write("tests/test_b.py", TEN.replace("line 1\n", "one\n").replace("line 2\n", "two\n"))
        self.assertEqual(self.weakened(), {})                                             # 20% is under the 25% edge

    def test_a_renamed_but_unchanged_test_is_not_listed(self):
        self.repo.remove("tests/test_a.py")
        self.repo.write("tests/unit/test_a.py", TEN)
        self.assertEqual(self.weakened(), {})

    def test_a_non_test_file_is_never_listed(self):
        self.repo.remove("src/code.py")
        self.repo.write("docs/x.md", "")
        self.assertEqual(self.weakened(), {})

    def test_broken_input_never_raises(self):
        root = self.repo.root
        self.assertEqual(sensors.tests_weakened(root, None, None), [])
        self.assertEqual(sensors.tests_weakened(root, self.before, None), [])
        self.assertEqual(sensors.tests_weakened(root, "0" * 40, "1" * 40), [])
        self.assertEqual(sensors.tests_weakened(root, self.before, self.before), [])
        self.assertEqual(sensors.tests_weakened(os.path.join(root, "missing"), self.before, self.before), [])
        self.assertEqual(sensors.tests_weakened(root, self.before, "not a tree", test_globs=7), [])
        with tempfile.TemporaryDirectory() as plain:
            self.assertEqual(sensors.tests_weakened(plain, "a", "b"), [])


class TestCost(unittest.TestCase):
    """The git spawns of tests_weakened do not grow with the number of added files."""

    def setUp(self):
        self.repo = Repo({"tests/test_a.py": TEN, "src/code.py": TEN})
        self.addCleanup(self.repo.tmp.cleanup)
        self.before = self.repo.tree()

    def spawns(self):
        real, calls = subprocess.run, []

        def counting(*args, check=False, **kwargs):
            calls.append(args)
            return real(*args, check=check, **kwargs)

        after = self.repo.tree()
        with mock.patch.object(sensors.subprocess, "run", counting):
            out = sensors.tests_weakened(self.repo.root, self.before, after)
        return out, len(calls)

    def test_many_added_files_and_no_deleted_test_cost_a_constant(self):
        for i in range(300):
            self.repo.write("src/gen/f%d.py" % i, "x = %d\n" % i)
        out, spawns = self.spawns()
        self.assertEqual(out, [])
        self.assertLessEqual(spawns, 5)

    def test_many_added_files_and_a_deleted_test_still_cost_a_constant_and_see_the_rename(self):
        for i in range(300):
            self.repo.write("src/gen/f%d.py" % i, "x = %d\n" % i)
        self.repo.remove("tests/test_a.py")
        self.repo.write("tests/unit/test_a.py", TEN)
        out, spawns = self.spawns()
        self.assertEqual(out, [])
        self.assertLessEqual(spawns, 6)

    def test_a_deleted_test_without_a_copy_is_listed_among_many_added_files(self):
        for i in range(50):
            self.repo.write("src/gen/f%d.py" % i, "x = %d\n" % i)
        self.repo.remove("tests/test_a.py")
        out, spawns = self.spawns()
        self.assertEqual(out, [{"path": "tests/test_a.py", "reason": "deleted"}])
        self.assertLessEqual(spawns, 6)


class TestNotProven(unittest.TestCase):
    def test_the_lines_are_empty_when_there_is_nothing_to_say(self):
        state = {"verify": {"e2e": "passing"}, "review": {"log": [{"text": "FINDINGS\nnone\n"}]}}
        self.assertEqual(rr_close.not_proven_lines(state, []), [])

    def test_each_line_names_its_source(self):
        text = "[MEDIUM] M1 the retry branch is untested (test-coverage) (`a.py:3`)\n[LOW] L1 naming\n"
        state = {"verify": {"e2e": "not_applicable", "e2e_why": "no flow"}, "review": {"log": [{"text": text}]}}
        lines = rr_close.not_proven_lines(state, [{"path": "tests/t.py", "reason": "deleted"}])
        self.assertEqual(len(lines), 3)
        self.assertIn("e2e was not run (no flow)", lines[0])
        self.assertIn("1 test file(s) weakened", lines[1])
        self.assertIn("M1 the retry branch is untested", lines[2])
        self.assertNotIn("L1", lines[2])

    def test_broken_state_never_raises(self):
        for state in ({}, {"verify": None, "review": None}, {"review": {"log": []}}, {"review": {"log": [None]}}):
            with self.subTest(state=state):
                self.assertEqual(rr_close.not_proven_lines(state, []), [])


class TestClose(unittest.TestCase):
    def setUp(self):
        self.p = Project()
        self.addCleanup(self.p.close)

    def guarded(self):
        self.p.start("--mode", "guarded", "--by", "test")
        self.p.write("src/widget.py", "x = 2\n")

    def test_a_clean_close_prints_nothing_extra(self):
        self.guarded()
        self.p.ok("verify", "--scope", "all")
        self.p.ok("review", "--verdict", "pass", "--tier", "BALANCED", "--report", "-", stdin=CLEAN)
        out = self.p.ok("close").stdout
        self.assertNotIn("tests_weakened", out)
        self.assertNotIn("not proven", out)

    def test_close_shows_the_fact_and_the_not_proven_lines_and_still_closes(self):
        with open(os.path.join(self.p.root, ".ai", "policies", "verification.md"), encoding="utf-8") as fh:
            text = fh.read()
        self.p.write(".ai/policies/verification.md", text.split("e2e_command:")[0] + "e2e_command: none\n")
        self.guarded()
        os.remove(os.path.join(self.p.root, "tests", "test_widget.py"))
        self.p.ok("verify", "--scope", "all")
        self.p.ok("review", "--verdict", "pass", "--tier", "BALANCED", "--report", "-",
                  stdin="FINDINGS\n[MEDIUM] M1 the error branch is untested (test-coverage)\nin_scope: yes\n")
        done = self.p.run("close")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("tests_weakened: tests/test_widget.py (deleted)", done.stdout)
        self.assertIn("not proven: e2e was not run", done.stdout)
        self.assertIn("not proven: 1 test file(s) weakened", done.stdout)
        self.assertIn("not proven: untested paths the reviewer named", done.stdout)
        self.assertIn("M1 the error branch is untested", done.stdout)
        self.assertFalse(self.p.in_flight())


if __name__ == "__main__":
    unittest.main()
