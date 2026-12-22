#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
sensors.py: tree snapshots, tree diffs and the project's own commands (R6).

The scratch project lives under a path containing a space on purpose — every
path this module hands to git or to a project command must survive one.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from string import Template
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SENSORS = os.path.join(ROOT, "skills", "ai-task", "sensors.py")
sys.path.insert(0, os.path.join(ROOT, "skills", "ai-task"))
import sensors  # noqa: E402  pylint: disable=wrong-import-position

TWIN_OF = "test-ai-task-sensors.sh"

TESTING_MD = """# Testing policy
verify_command:      printf 'ok\\n'; exit ${FAKE_EXIT:-0}
step_test_command:   printf 'step %s\\n' {files}
e2e_command:         none
single_test:         # the template's comment, not a value
"""

# run_command from a pseudo-terminal: what does the command see on stdin?
PTY_PROBE = """
import importlib.util, os, pty, subprocess, sys
sensors, log = sys.argv[1], sys.argv[2]
code = ("import importlib.util, sys; s = importlib.util.spec_from_file_location('sensors', sys.argv[1]); "
        "m = importlib.util.module_from_spec(s); s.loader.exec_module(m); "
        "m.run_command('.', 'if [ -t 0 ]; then echo tty; else echo notty; fi; read -r x; echo read=$?', sys.argv[2], 10)")
master, slave = pty.openpty()
done = subprocess.run([sys.executable, "-c", code, sensors, log], stdin=slave, timeout=30, check=False)
os.close(slave); os.close(master)
print(done.returncode, open(log).read().replace("\\n", " ").strip())
"""


class TestSensors(unittest.TestCase):  # pylint: disable=too-many-public-methods  # one test per case keeps failures named
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with  # tearDown ends it
        self.root = os.path.join(self.tmp.name, "with space", "project")
        for d in (".ai/state", ".ai/reports", ".ai/policies", "src/Payment", "tests", "docs"):
            os.makedirs(os.path.join(self.root, d))
        self.git("init", "-q")
        self.git("config", "user.email", "t@example.com")
        self.git("config", "user.name", "Test")
        self.write("src/app.php", "base\n")
        self.write("composer.lock", "lock\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args):
        return subprocess.run(["git", "-C", self.root] + list(args), capture_output=True, text=True,
                              check=True).stdout

    def write(self, rel, text, mode="w"):
        with open(os.path.join(self.root, rel), mode, encoding="utf-8") as fh:
            fh.write(text)

    def read(self, path):
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    def n(self, *args, env=None):
        """sensors.py on the scratch project: (exit code, stdout)."""
        full = dict(os.environ)
        full.pop("FAKE_EXIT", None)
        full.update(env or {})
        done = subprocess.run([sys.executable, "-I", SENSORS, "--root", self.root] + list(args),
                              capture_output=True, text=True, env=full, check=False)
        return done.returncode, done.stdout.rstrip("\n")

    def snapshot(self):
        rc, out = self.n("snapshot")
        self.assertEqual(rc, 0, out)
        return out

    def changed(self):
        """Section 2's change: two edits, a lock file among them, and a new file."""
        base = self.snapshot()
        self.write("src/app.php", "base\nchanged\nagain\n")
        self.write("composer.lock", "newline in a lock file\n", "a")
        self.write("docs/guide.md", "# docs\n")
        return base, self.snapshot()

    # section 1: snapshot

    def test_strict_weakening_measurement(self):
        args = (self.root, "old", "new", ["tests/**"])
        with mock.patch.object(sensors, "diff_files", return_value=None):
            self.assertIsNone(sensors.tests_weakened(*args, strict=True))
            self.assertEqual(sensors.tests_weakened(*args), [])
        diff = [{"path": "tests/t", "status": "M"}]
        for counts in (None, [], [{"path": "tests/t", "binary": True}], [{"path": "tests/t", "deleted": 2}]):
            with mock.patch.object(sensors, "numstat", return_value=counts):
                self.assertIsNone(sensors.tests_weakened(*args, strict=True, diff=diff))

    def test_scope_pins_fail_closed(self):
        self.write("tests/ref", "app.php")
        args = (self.root, ["src/app.php"], [], {"test_globs": ["tests/**"]})
        self.assertEqual(sensors.scope_pins(*args), ({"tests/ref": []}, ""))
        with mock.patch.object(sensors.subprocess, "run", side_effect=subprocess.TimeoutExpired("git", 2)):
            self.assertEqual(sensors.scope_pins(*args), ({}, "timeout (2 s)"))
        with mock.patch.object(sensors.subprocess, "run", side_effect=OSError):
            self.assertEqual(sensors.scope_pins(*args), ({}, "search failed"))

    def test_scope_pins_stalled_scan_after_listing(self):
        self.write("tests/ref", "app.php")
        self.write("weight.py", "import time\ndef match(path, patterns):\n"
                   "    open('entered', 'w').close()\n    time.sleep(20)\n")
        script = os.path.join(self.root, "sensors.py")
        shutil.copyfile(SENSORS, script)
        with mock.patch.object(sensors, "__file__", script):
            result = sensors.scope_pins(self.root, ["src/app.php"], [], {"test_globs": ["tests/**"]})
        self.assertEqual(result, ({}, "timeout (2 s)"))
        self.assertTrue(os.path.isfile(os.path.join(self.root, "entered")))

    def test_snapshot(self):
        base = self.snapshot()
        self.assertRegex(base, r"^[0-9a-f]{2,}$", "snapshot prints a tree hash")
        self.assertEqual(base, self.git("rev-parse", "HEAD^{tree}").strip(),
                         "a clean worktree snapshots to HEAD's tree")

    def test_the_developers_index_is_untouched(self):
        """The real index must come out of a snapshot exactly as it went in: the
        module copies it, and a developer who had staged work keeps it staged."""
        self.write("src/staged.php", "staged\n")
        self.git("add", "src/staged.php")
        before = self.git("diff", "--cached", "--name-only")
        self.snapshot()
        self.assertEqual(self.git("diff", "--cached", "--name-only"), before, "the developer's index is untouched")

    def test_untracked_files_and_the_tasks_own_state(self):
        base = self.snapshot()
        self.write(".ai/state/state.json", "state\n")
        self.write("src/new.php", "untracked\n")
        tree = self.snapshot()
        self.assertNotEqual(tree, base, "an untracked source file is in the tree, as git diff HEAD would not show")
        names = self.git("ls-tree", "-r", "--name-only", tree).split("\n")
        self.assertEqual([n for n in names if n.startswith(".ai/state/")], [],
                         "the task's own state is dropped from the snapshot")

    # section 2: the diff is a file list between two trees

    def test_the_diff_is_a_file_list(self):
        base, after = self.changed()
        rc, out = self.n("diff", "--from", base, "--to", after)
        self.assertEqual((rc, out), (0, "M\tcomposer.lock\nA\tdocs/guide.md\nM\tsrc/app.php"),
                         "every changed file is listed with its status, a lock file included")
        _, out = self.n("diff", "--from", base, "--to", after, "--format", "json")
        self.assertEqual(len(json.loads(out)["files"]), 3, "--format json carries the same list")
        # git's own list is the reference; a sensor that disagrees with git is wrong.
        self.assertEqual(len(self.git("diff", "--name-only", base, after).splitlines()), 3,
                         "the list matches git diff --name-only")

    def test_no_base_tree(self):
        _, after = self.changed()
        rc, out = self.n("diff", "--to", after)
        self.assertEqual(rc, 3, out)
        self.assertIn("no base tree recorded", out, "no base tree is unavailable, never an empty diff")

    def test_a_plan_glob_reads_as_the_scope_guard_reads_it(self):
        """The scope guard's reading of a plan glob, not a stricter one: a file the
        hook allows must never be refused by state.py's step-done."""
        got = (bool(sensors.scope_any("src/Payment/Fee.php", ["src/*.php"])),
               bool(sensors.scope_any("src/a/b.php", ["src"])),
               bool(sensors.scope_any("tests/x.php", ["src/**"])))
        self.assertEqual(got, (True, True, False),
                         "a plan glob reads as the scope guard reads it (* crosses /, a directory prefixes)")

    # section 3: run is the project's own command, to the end, into a log

    def test_run(self):
        self.write(".ai/policies/verification.md", TESTING_MD)
        suite_log = os.path.join(self.tmp.name, "suite.log")
        rc, out = self.n("run", "--scope", "suite", "--log", suite_log)
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r"(?m)^suite *green")
        self.assertEqual(self.read(suite_log), "ok\n", "a green run exits 0 and its output is in the log")
        rc, out = self.n("run", "--scope", "suite", "--log", suite_log, env={"FAKE_EXIT": "1"})
        self.assertEqual(rc, 2, out)
        self.assertIn("RED", out, "a red run exits 2")
        step_log = os.path.join(self.tmp.name, "step.log")
        self.n("run", "--scope", "step", "--files", "tests/a b.php", "--log", step_log)
        self.assertEqual(self.read(step_log), "step tests/a b.php\n", "{files} takes the step's paths, quoted")
        rc, out = self.n("run", "--scope", "e2e")
        self.assertEqual(rc, 0, out)
        self.assertIn("n/a", out, "a command written as none is not applicable")
        rc, out = self.n("run", "--scope", "single", "--test", "x")
        self.assertEqual(rc, 3, out)
        self.assertIn("not written down", out, "a comment-only line is not written down yet, which is not none")

    def test_the_project_command_never_gets_the_humans_terminal(self):
        """A human runs 'verify --by' past the budget from their own terminal. The
        suite must not inherit it: an installer that prompts when stdin is a tty,
        or a test of the terminal-only approve route, behaves differently there
        (T-2026-10-26-001 run 17)."""
        log = os.path.join(self.tmp.name, "tty.log")
        done = subprocess.run([sys.executable, "-c", PTY_PROBE, SENSORS, log], capture_output=True, text=True,
                              check=False)
        self.assertEqual(done.stdout.strip(), "0 notty read=1",
                         "run_command gives the command /dev/null, not a terminal, as stdin")

    def test_read_commands_strips_a_trailing_comment_only_for_none_and_bite_codes(self):
        self.write(".ai/policies/verification.md", TESTING_MD + "doc_tests: none  # no docs suite\n"
                   "lint_command: make lint  # all of it\nbite_codes: 1, 2  # pytest\n")
        commands = sensors.read_commands(self.root)
        self.assertEqual(commands["doc_tests"], "none")
        self.assertEqual(commands["lint_command"], "make lint  # all of it")
        self.assertEqual(sensors.bite_codes(self.root), (1, 2))

    def test_bite_codes_default_and_invalid(self):
        self.assertEqual(sensors.bite_codes(self.root), (1,))
        for text in ("bite_codes: x\n", "bite_codes: 1,,2\n", "bite_codes:\n",
                     "bite_codes: 0\n", "bite_codes: -1\n", "bite_codes: 256\n", "bite_codes: 1,0\n",
                     "bite_codes: 1,256\n", "bite_codes: 1,-2\n", "bite_codes: 1;2\n"):
            self.write(".ai/policies/verification.md", TESTING_MD + text)
            self.assertEqual(sensors.bite_codes(self.root), (1,), text)
        self.write(".ai/policies/verification.md", TESTING_MD + "bite_codes: 101\n")
        self.assertEqual(sensors.bite_codes(self.root), (101,))
        self.write(".ai/policies/verification.md", TESTING_MD + "bite_codes: 1, 255\n")
        self.assertEqual(sensors.bite_codes(self.root), (1, 255))

    def test_bite_codes_says_on_stderr_when_a_value_is_unusable(self):
        import contextlib, io  # pylint: disable=import-outside-toplevel
        for raw in ("1 2", "0", "x", "1,256"):
            self.write(".ai/policies/verification.md", TESTING_MD + "bite_codes: %s\n" % raw)
            err, out = io.StringIO(), io.StringIO()
            with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
                self.assertEqual(sensors.bite_codes(self.root), (1,), raw)
            self.assertIn('sensors: bite_codes "%s" is not a list of 1-255 exit codes - using 1' % raw,
                          err.getvalue(), raw)
            self.assertEqual(out.getvalue(), "", raw)
        for text in ("", "bite_codes:\n", "bite_codes: 1, 255\n", "bite_codes: 101  # c\n"):
            self.write(".ai/policies/verification.md", TESTING_MD + text)
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                sensors.bite_codes(self.root)
            self.assertEqual(err.getvalue(), "", text)

    def test_bite_codes_escapes_control_characters_in_the_stderr_line(self):
        import contextlib, io  # pylint: disable=import-outside-toplevel
        raw = "x\rFAKE\x1b[0m"
        # a text-mode read turns a file's \r into \n, so the value is injected as read_commands returns it
        original = sensors.read_commands
        sensors.read_commands = lambda root: {"bite_codes": raw}
        self.addCleanup(setattr, sensors, "read_commands", original)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(sensors.bite_codes(self.root), (1,))
        text = err.getvalue()
        self.assertIn('bite_codes "x\\rFAKE\\x1b[0m" is not a list', text)
        self.assertNotIn("\r", text)
        self.assertNotIn("\x1b", text)

    def test_read_commands_reads_doc_tests(self):
        self.write(".ai/policies/verification.md", TESTING_MD + "doc_tests:          tests/test_a.py tests/test_b.py\n")
        self.assertEqual(sensors.read_commands(self.root)["doc_tests"], "tests/test_a.py tests/test_b.py")

    # section 4: the old sensors are gone (R6)

    def test_the_old_sensors_are_gone(self):
        base, after = self.changed()
        for c in ("rescore", "check", "report", "bite", "detect"):
            with self.subTest(Template("sensors.py $c is gone").substitute(c=c)):
                self.assertEqual(self.n(c)[0], 2)
        for f in ("--tier", "--allowed", "--scope"):
            with self.subTest(Template("diff takes no $f: size is not measured").substitute(f=f)):
                self.assertEqual(self.n("diff", "--from", base, "--to", after, f, "x")[0], 2)


class TestVerificationFile(unittest.TestCase):
    """R10: .ai/policies/verification.md is the only source of the eight fields; testing.md is not read."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with  # cleanup ends it
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, ".ai", "policies"))

    def put(self, name, text):
        with open(os.path.join(self.root, ".ai", "policies", name), "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_the_eight_fields_come_from_verification_md(self):
        self.put("verification.md", "# Verification\n" + "".join(
            "%s: value-%s\n" % (f, f) for f in sensors.TESTING_FIELDS if f != "bite_codes") + "bite_codes: 1,2\n")
        got = sensors.read_commands(self.root)
        self.assertEqual(sorted(got), sorted(sensors.TESTING_FIELDS))
        self.assertEqual((got["verify_command"], got["bite_codes"]), ("value-verify_command", "1,2"))
        self.assertEqual(sensors.bite_codes(self.root), (1, 2))

    def test_testing_md_is_not_a_fallback(self):
        self.put("testing.md", TESTING_MD)
        self.assertEqual(sensors.read_commands(self.root), {})
        self.put("verification.md", "# Verification\nverify_command:      \n")
        self.assertEqual(sensors.read_commands(self.root), {"verify_command": ""})

    def test_run_names_verification_md_when_the_command_is_missing(self):
        self.put("testing.md", TESTING_MD)
        done = subprocess.run([sys.executable, "-I", SENSORS, "--root", self.root, "run", "--scope", "suite"],
                              capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 3, done.stdout)
        self.assertIn("verification.md", done.stdout)


class TestProjectBelowGitTop(unittest.TestCase):
    """E14: with .ai/ in a subdirectory, diff paths are relative to the project
    root (as task files and globs are) and a change outside it is left out."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with  # tearDown ends it
        self.top = os.path.join(self.tmp.name, "with space", "top")
        self.sub = os.path.join(self.top, "sub")
        os.makedirs(os.path.join(self.sub, ".ai", "state"))
        for args in (["init", "-q"], ["config", "user.email", "t@example.com"],
                     ["config", "user.name", "Test"]):
            subprocess.run(["git", "-C", self.top] + args, check=True, capture_output=True)
        self.put("sub/a.py", "base\n")
        self.put("outer.py", "base\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, rel, text):
        with open(os.path.join(self.top, rel), "w", encoding="utf-8") as fh:
            fh.write(text)

    def git(self, *args):
        return subprocess.run(["git", "-C", self.top] + list(args), capture_output=True, text=True,
                              check=True).stdout

    def test_subdirectory_project_gets_root_relative_paths(self):
        for root, expect in ((self.sub, ["a.py"]), (self.top, ["outer.py", "sub/a.py"])):
            with self.subTest(root=os.path.relpath(root, self.top)):
                before = sensors.snapshot_tree(root)
                self.put("sub/a.py", "changed %s\n" % expect[0])
                self.put("outer.py", "changed %s\n" % expect[0])
                after = sensors.snapshot_tree(root)
                names = sorted(f["path"] for f in sensors.diff_files(root, before, after))
                stats = sorted(f["path"] for f in sensors.numstat(root, before, after))
                self.assertEqual(names, expect)
                self.assertEqual(stats, expect)


if __name__ == "__main__":
    unittest.main()
