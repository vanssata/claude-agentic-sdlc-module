#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
R1: a verify run that exits 0 but executed zero tests, or only skipped ones, is not green.

`ran_pattern` in verification.md measures it; guarded and full record the run red with
a reason, light stays green and warns; no pattern or an unmatched log is not measured.
"""
import os
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "ai-task"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sensors  # noqa: E402  pylint: disable=wrong-import-position
from test_ai_task_state import Project  # noqa: E402  pylint: disable=wrong-import-position

UNITTEST = r"Ran (\d+) tests?"
PYTEST = r"(\d+) passed"
NORMAL = "....\n" + "-" * 70 + "\nRan 12 tests in 0.1s\n\nOK\n"
ZERO = "\n" + "-" * 70 + "\nRan 0 tests in 0.000s\n\nNO TESTS RAN\n"
SKIPPED = "sss\n" + "-" * 70 + "\nRan 3 tests in 0.0s\n\nOK (skipped=3)\n"


class TestTestsRan(unittest.TestCase):
    def test_measures(self):
        cases = [
            (NORMAL, UNITTEST, ("ran", 12)),
            (ZERO, UNITTEST, ("zero", 0)),
            (SKIPPED, UNITTEST, ("all_skipped", 3)),
            ("Ran 5 tests in 1s\n\nOK (skipped=2)\n", UNITTEST, ("ran", 5)),
            ("== 5 passed, 5 skipped in 1s ==\n", PYTEST, ("ran", 5)),
            ("== 3 skipped in 0.1s ==\n", PYTEST, ("all_skipped", 3)),
            ("== 4 passed in 0.1s ==\n", PYTEST, ("ran", 4)),
            ("nothing of the sort\n", UNITTEST, ("not_measured", None)),
            (NORMAL, "", ("not_measured", None)),
            (NORMAL, "(unclosed", ("not_measured", None)),
        ]
        for text, pattern, want in cases:
            with self.subTest(pattern=pattern, text=text[-40:]):
                self.assertEqual(sensors.tests_ran(text, pattern), want)

    def test_timed_large_log(self):
        """A 30 MB log, and one 20 MB line, are measured on the tail: bounded, and still right."""
        big = ("x" * 99 + "\n") * 300000 + ZERO
        line = "y" * 20000000 + "\n" + SKIPPED
        for label, text, want in (("30 MB log", big, "zero"), ("20 MB line", line, "all_skipped")):
            t0 = time.monotonic()
            got = sensors.tests_ran(text, UNITTEST)
            ms = int((time.monotonic() - t0) * 1000)
            with self.subTest("%s within 500 ms (%d ms)" % (label, ms)):
                self.assertEqual(got[0], want)
                self.assertLess(ms, 500)


class TestVerifyZeroRan(unittest.TestCase):
    def project(self, log, pattern=UNITTEST):
        p = Project()
        self.addCleanup(p.tmp.cleanup)
        out = os.path.join(p.flags, "out.txt")
        with open(out, "w", encoding="utf-8") as fh:
            fh.write(log)
        lines = "verify_command: cat %s\ne2e_command: none\n" % out
        if pattern:
            lines += "ran_pattern: %s\n" % pattern
        p.write(".ai/policies/verification.md", lines)
        return p

    def run_suite(self, p, mode):
        p.start("--mode", mode, "--by", "test") if mode != "light" else p.start()
        done = p.run("verify", "--scope", "suite")
        return done, p.state()["verify"]["runs"][-1]

    def test_zero_is_red_in_guarded_and_full(self):
        for mode in ("guarded", "full"):
            with self.subTest(mode):
                done, run = self.run_suite(self.project(ZERO), mode)
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertEqual(run["exit"], 1)
                self.assertEqual(run["reason"], "zero tests ran")
                self.assertIn("zero tests ran", done.stdout)

    def test_all_skipped_is_red(self):
        done, run = self.run_suite(self.project(SKIPPED), "guarded")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertEqual(run["reason"], "all tests skipped")

    def test_zero_is_red_in_db_mode(self):
        """In a database mode the log is a row, not a file; the check reads the captured output."""
        p = self.project(ZERO)
        p.ok("storage", "set", "db-local", human=True)
        p.start("--mode", "guarded", "--by", "test")
        done = p.run("verify", "--scope", "suite")
        self.assertFalse(os.path.exists(p.state_file()), "the task is in the database")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("red: zero tests ran", done.stdout)

    def test_light_warns_and_stays_green(self):
        done, run = self.run_suite(self.project(ZERO), "light")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(run["exit"], 0)
        self.assertNotIn("reason", run)
        self.assertIn("warning: zero tests ran", done.stdout)

    def test_missing_command_names_verification_md(self):
        """The refusal points at the file the commands are read from, not at testing.md."""
        p = Project()
        self.addCleanup(p.tmp.cleanup)
        p.write(".ai/policies/verification.md", "verify_command: true\ne2e_command: none\n")
        p.start()
        done = p.run("verify", "--scope", "step")
        self.assertNotEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("no command for scope 'step' in .ai/policies/verification.md", done.stderr)

    def test_normal_run_is_green(self):
        done, run = self.run_suite(self.project(NORMAL), "guarded")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotIn("reason", run)

    def test_no_pattern_is_not_measured(self):
        done, run = self.run_suite(self.project(ZERO, pattern=""), "guarded")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(run["exit"], 0)
        self.assertNotIn("reason", run)

    def test_unmatched_log_is_not_measured(self):
        done, run = self.run_suite(self.project("all fine\n"), "guarded")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertNotIn("reason", run)


if __name__ == "__main__":
    unittest.main()
