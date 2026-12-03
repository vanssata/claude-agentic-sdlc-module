#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
PLW-R15: `state.py start --plan-doc PATH|-` copies the written plan to .ai/reports/<task-id>/plan.md and
records state `plan_doc` {path, sha256, from}. A bad source is refused before any state is written.
"""
import hashlib
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_ai_task_state import ZERO, Project  # noqa: E402  pylint: disable=wrong-import-position

PLAN = "# Plan\n\n1. do the thing — с кирилица\n"


class TestPlanDoc(unittest.TestCase):
    def setUp(self):
        self.p = Project(files={"src/a.py": "a\n"})
        self.outside = tempfile.mkdtemp()
        self.src = os.path.join(self.outside, "plan.md")
        with open(self.src, "w", encoding="utf-8") as fh:
            fh.write(PLAN)

    def tearDown(self):
        shutil.rmtree(self.outside, ignore_errors=True)
        self.p.close()

    def start(self, *extra, stdin=None):
        return self.p.run("start", "--goal", "g", "--workflow", "feature", "--files", "src/a.py", *ZERO, *extra,
                          stdin=stdin)

    def refused(self, text, *extra, stdin=None):
        done = self.start(*extra, stdin=stdin)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn(text, done.stderr)
        self.assertFalse(os.path.exists(self.p.state_file()), "a refused start wrote state")

    def test_file_outside_the_repository_is_copied_not_moved(self):
        done = self.start("--plan-doc", self.src)
        self.assertEqual(done.returncode, 0, done.stderr)
        state = self.p.state()
        entry = state["plan_doc"]
        self.assertEqual(entry["path"], ".ai/reports/%s/plan.md" % state["task_id"])
        self.assertEqual(entry["from"], self.src)
        self.assertEqual(entry["sha256"], hashlib.sha256(PLAN.encode()).hexdigest())
        with open(os.path.join(self.p.root, entry["path"]), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), PLAN)
        self.assertTrue(os.path.isfile(self.src))
        self.assertIn("plan: %s" % entry["path"], done.stdout)

    def test_stdin(self):
        done = self.start("--plan-doc", "-", stdin=PLAN)
        self.assertEqual(done.returncode, 0, done.stderr)
        entry = self.p.state()["plan_doc"]
        self.assertEqual(entry["from"], "stdin")
        with open(os.path.join(self.p.root, entry["path"]), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), PLAN)

    def test_absent_is_null(self):
        self.assertEqual(self.start().returncode, 0)
        self.assertIsNone(self.p.state()["plan_doc"])

    def test_missing_source_refused(self):
        self.refused("--plan-doc %sx: cannot be read" % self.src, "--plan-doc", self.src + "x")

    def test_empty_source_refused(self):
        self.refused("the plan is empty", "--plan-doc", "-", stdin=" \n")

    def test_non_utf8_source_refused(self):
        with open(self.src, "wb") as fh:
            fh.write(b"\xff\xfe\x00bad")
        self.refused("not UTF-8 text", "--plan-doc", self.src)

    def test_source_that_is_the_destination_is_not_truncated(self):
        task_id = "T-2026-01-01-0000-same"
        dest = os.path.join(self.p.root, ".ai", "reports", task_id, "plan.md")
        os.makedirs(os.path.dirname(dest))
        with open(dest, "w", encoding="utf-8") as fh:
            fh.write(PLAN)
        done = self.start("--task-id", task_id, "--plan-doc", dest)
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(dest, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), PLAN)
        self.assertEqual(self.p.state()["plan_doc"]["sha256"], hashlib.sha256(PLAN.encode()).hexdigest())

    def test_amend_refuses_it(self):
        self.assertEqual(self.start().returncode, 0)
        done = self.p.run("start", "--amend", "--files", "+src/b.py", "--why", "w", "--plan-doc", self.src)
        self.assertEqual(done.returncode, 1)
        self.assertIn("--plan-doc belongs to the start of a task", done.stderr)


if __name__ == "__main__":
    unittest.main()
