#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
`state.py pre-review [--json]` (docs/sdlc/specs/worker-efficiency-and-context.md R12, plan decision P6): lint,
typecheck, scope, weakened tests and the skill cap, run before any reviewer; rows in review-ledger.md, one
`pre_review` journal event, exit 0 with no RED and 2 with any RED. The helpers are in tests/state_harness.py.
"""
import contextlib
import io
import json
import os
import sys
import unittest
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
from state_harness import Base, Project  # noqa: E402  pylint: disable=wrong-import-position
from rr_state import fs  # noqa: E402  pylint: disable=wrong-import-position
from rr_state import prereview  # noqa: E402  pylint: disable=wrong-import-position
from rr_state import runtime as rr_runtime  # noqa: E402  pylint: disable=wrong-import-position

RISKS = ".ai/project/known-risks.md"
DB_LOCAL = json.dumps({"schema": 1, "mode": "db-local", "project_id": "p-test"})


class PreReviewBase(Base):
    def setUp(self):
        self.p = None

    def tearDown(self):
        if self.p:
            self.p.close()

    def project(self, lint=None, typecheck=None, files=None, task_files="src/widget.py", extra=()):
        """A project whose verification.md names `lint` and `typecheck`, with a task started over `task_files`."""
        self.p = Project(files=files)
        lines = ["verify_command: true", "step_test_command: true", "e2e_command: none"]
        if lint is not None:
            lines.append("lint_command: %s" % lint)
        if typecheck is not None:
            lines.append("typecheck_command: %s" % typecheck)
        self.p.write(".ai/policies/verification.md", "\n".join(lines) + "\n")
        self.p.start(*extra, files=task_files)
        return self.p

    def edit(self, rel="src/widget.py", text="x = 2\n"):
        self.p.write(rel, text)

    def task_id(self):
        if self.p.in_flight():
            return self.p.state()["task_id"]
        return json.loads(self.p.ok("status", "--json").stdout)["task_id"]

    def pre(self, *flags, code=0):
        done = self.p.run("pre-review", *flags)
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done

    def js(self, code=0):
        return json.loads(self.pre("--json", code=code).stdout)

    def outcome(self, report, name):
        return [c["outcome"] for c in report["checks"] if c["check"] == name]

    def ledger(self):
        path = os.path.join(self.p.root, ".ai", "reports", self.task_id(), "review-ledger.md")
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    def rows(self):
        return [ln for ln in self.ledger().split("\n") if ln.endswith("| pre-review |")]


class TestChecks(PreReviewBase):  # pylint: disable=too-many-public-methods  # one test per case keeps failures named
    def test_green(self):
        self.project(lint="true", typecheck="true")
        self.edit()
        report = self.js()
        self.assertEqual((report["red"], report["existing"], report["warnings"]), (0, 0, []))
        self.assertEqual(self.outcome(report, "lint"), ["CONFIRMED"])
        self.assertEqual(self.outcome(report, "typecheck"), ["CONFIRMED"])
        rows = self.rows()
        self.assertTrue(rows and all("| CONFIRMED | pre-review |" in r and " on %s |" % report["tree"][:9] in r
                                     for r in rows), rows)
        self.assertIn("| claim | verified by | outcome | pass |\n|---|---|---|---|", self.ledger())
        events = [e for e in self.p.events(self.task_id()) if e["event"] == "pre_review"]
        self.assertEqual([e["data"]["red"] for e in events], [0])

    def test_text_output_has_one_line_per_check(self):
        self.project(lint="true")
        self.edit()
        out = self.pre().stdout.strip().split("\n")
        self.assertEqual([ln.split(":")[0] for ln in out], ["lint", "typecheck", "scope", "tests_weakened", "skill_cap"])

    def test_red_lint_naming_a_file_of_the_diff(self):
        self.project(lint="sh -c 'echo src/widget.py:1: E501 too long; exit 1'")
        self.edit()
        report = self.js(code=2)
        self.assertEqual((report["red"], self.outcome(report, "lint")), (1, ["RED"]))
        self.assertTrue(any("| RED | pre-review |" in r and "src/widget.py" in r for r in self.rows()))

    def test_failure_outside_the_diff_is_existing_and_one_risk_after_two_runs(self):
        self.project(lint="sh -c 'echo src/other.py:3: E1 old; exit 1'",
                     files={"src/other.py": "y = 1\n", RISKS: "# Known risks\n"},
                     task_files="src/widget.py,%s" % RISKS)
        self.edit()
        first = self.js()
        self.assertEqual((first["red"], first["existing"], self.outcome(first, "lint")), (0, 1, ["EXISTING"]))
        self.edit(text="x = 3\n")
        self.js()
        with open(os.path.join(self.p.root, RISKS), encoding="utf-8") as fh:
            text = fh.read()
        self.assertEqual(text.count("## %s" % prereview.TITLE), 1, text)
        self.assertIn("1 file outside the task's diff still fail", text)
        self.assertIn("src/other.py", text)

    def test_existing_not_recorded_when_the_task_does_not_name_known_risks(self):
        self.project(lint="sh -c 'echo src/other.py:3: E1; exit 1'", files={"src/other.py": "y = 1\n"})
        self.edit()
        report = self.js()
        self.assertEqual(report["existing"], 1)
        self.assertTrue(any("not recorded" in w for w in report["warnings"]), report)
        self.assertFalse(os.path.exists(os.path.join(self.p.root, RISKS)))

    def test_output_naming_no_file_warns_and_does_not_block(self):
        self.project(lint="sh -c 'echo boom; exit 3'")
        self.edit()
        report = self.js()
        self.assertEqual(report["red"], 0)
        self.assertTrue(any("named no file" in w for w in report["warnings"]), report)
        self.assertEqual([r for r in self.rows() if "lint" in r], [])

    def test_none_is_not_applicable(self):
        self.project(lint="none", typecheck="none")
        self.edit()
        report = self.js()
        self.assertEqual((self.outcome(report, "lint"), self.outcome(report, "typecheck")),
                         (["NOT_APPLICABLE"], ["NOT_APPLICABLE"]))

    def test_an_absent_command_is_unavailable(self):
        self.project()
        self.edit()
        report = self.js()
        self.assertEqual(self.outcome(report, "lint"), ["UNAVAILABLE"])
        self.assertEqual(report["red"], 0)

    def test_a_timeout_is_red(self):
        self.project(lint="exec sleep 5")
        self.edit()
        saved = prereview.TIMEOUT
        prereview.TIMEOUT = 1
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as caught:
                prereview.cmd_pre_review(SimpleNamespace(json=True), self.p.root,
                                         rr_runtime.Runtime(name="claude", mutating=True))
        finally:
            prereview.TIMEOUT = saved
        self.assertEqual(caught.exception.code, 2)
        report = json.loads(out.getvalue())
        self.assertEqual(self.outcome(report, "lint"), ["RED"])
        self.assertIn("timed out", json.dumps(report))

    def test_a_command_that_rewrites_a_file_is_red(self):
        self.project(lint="sh -c 'echo more >> src/widget.py'")
        self.edit()
        report = self.js(code=2)
        self.assertEqual(self.outcome(report, "tree"), ["RED"])

    def test_scope_red_for_a_file_outside_the_task(self):
        self.project(lint="true")
        self.edit("src/elsewhere.py", "z = 1\n")
        report = self.js(code=2)
        self.assertEqual(self.outcome(report, "scope"), ["RED"])
        self.assertTrue(any("src/elsewhere.py" in c["detail"] for c in report["checks"]))

    def test_a_deleted_test_is_red(self):
        self.project(lint="true")
        os.remove(os.path.join(self.p.root, "tests", "test_widget.py"))
        report = self.js(code=2)
        self.assertEqual(self.outcome(report, "tests_weakened"), ["RED"])

    def test_skill_cap_of_300_lines(self):
        skill = "skills/rr-demo/SKILL.md"
        self.project(lint="true", task_files="src/widget.py,%s" % skill, files={skill: "a\n" * 10})
        self.edit(skill, "line\n" * 301)
        report = self.js(code=2)
        self.assertEqual(self.outcome(report, "skill_cap"), ["RED"])
        self.edit(skill, "line\n" * 300)
        self.assertEqual(self.outcome(self.js(), "skill_cap"), ["CONFIRMED"])

    def test_the_same_tree_replaces_its_rows_and_keeps_the_others(self):
        self.project(lint="true")
        self.edit()
        path = os.path.join(self.p.root, ".ai", "reports", self.task_id(), "review-ledger.md")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        foreign = "| the cache key is stable | probe | CONFIRMED | 1 |"
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("| claim | verified by | outcome | pass |\n|---|---|---|---|\n%s\n" % foreign)
        self.pre()
        first = self.rows()
        self.pre()
        self.assertEqual(self.rows(), first)
        self.assertEqual(self.ledger().count(foreign), 1)
        self.assertEqual(self.ledger().count("| claim | verified by |"), 1)
        self.edit(text="x = 5\n")
        self.pre()
        self.assertEqual(len(self.rows()), 2 * len(first))
        self.assertEqual(self.ledger().count(foreign), 1)

    def test_no_task_exits_one(self):
        self.p = Project()
        done = self.p.run("pre-review")
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("no task in flight", done.stderr)

    def test_a_task_of_the_old_surface_is_refused(self):
        self.project(lint="true")
        state = self.p.state()
        state["schema"] = 6
        with open(self.p.state_file(), "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        done = self.p.run("pre-review")
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("old surface", done.stderr)


class TestFilesPlaceholder(PreReviewBase):
    out = ""

    def project_args(self, placeholder, files=None, task_files="src/widget.py"):
        self.p = Project(files=files)
        self.out = os.path.join(self.p.flags, "args")
        lint = "sh -c 'printf \"%%s\\n\" \"$@\" > %s' sh %s" % (self.out, placeholder) if placeholder else \
            "sh -c 'echo ran > %s'" % self.out
        self.p.write(".ai/policies/verification.md", "verify_command: true\nlint_command: %s\ne2e_command: none\n" % lint)
        self.p.start(files=task_files)

    def args(self):
        if not os.path.exists(self.out):
            return None
        with open(self.out, encoding="utf-8") as fh:
            return fh.read().split("\n")[:-1]

    def test_a_path_with_a_space_is_one_argument(self):
        self.project_args("{files}", files={"my dir/a b.py": "x = 1\n"}, task_files="src/widget.py,my dir/a b.py")
        self.edit("my dir/a b.py", "x = 2\n")
        self.pre()
        self.assertEqual(self.args(), ["my dir/a b.py"])

    def test_a_deleted_file_is_not_passed(self):
        self.project_args("{files}", files={"src/gone.py": "x = 1\n"}, task_files="src/widget.py,src/gone.py")
        self.edit()
        os.remove(os.path.join(self.p.root, "src", "gone.py"))
        self.pre()
        self.assertEqual(self.args(), ["src/widget.py"])

    def test_a_glob_keeps_the_matching_files(self):
        self.project_args("{files:*.py}", files={"docs/n.txt": "a\n"}, task_files="src/widget.py,docs/n.txt")
        self.edit()
        self.edit("docs/n.txt", "b\n")
        self.pre()
        self.assertEqual(self.args(), ["src/widget.py"])

    def test_a_glob_without_a_match_is_not_applicable_and_not_run(self):
        self.project_args("{files:*.py}", files={"docs/n.txt": "a\n"}, task_files="docs/n.txt")
        self.edit("docs/n.txt", "b\n")
        report = self.js()
        self.assertEqual(self.outcome(report, "lint"), ["NOT_APPLICABLE"])
        self.assertIsNone(self.args())

    def test_without_a_placeholder_the_command_runs_whole(self):
        self.project_args("", task_files="src/widget.py")
        self.edit()
        self.pre()
        self.assertEqual(self.args(), ["ran"])

    def test_expand_lint_is_a_pure_function(self):
        self.assertEqual(prereview.expand_lint("ruff {files:*.py}", ["a.py", "b c.py", "d.txt"]), "ruff a.py 'b c.py'")
        self.assertIsNone(prereview.expand_lint("ruff {files:*.py}", ["d.txt"]))
        self.assertEqual(prereview.expand_lint("ruff .", []), "ruff .")


class TestDbLocal(PreReviewBase):
    def test_rows_and_event_in_the_database(self):
        self.p = Project(files={".ai/policies/storage.json": DB_LOCAL, ".gitignore": ".ai/local/\n"})
        self.p.write(".ai/policies/verification.md", "verify_command: true\nlint_command: true\ne2e_command: none\n")
        self.p.start()
        self.edit()
        first = json.loads(self.pre("--json").stdout)
        self.assertEqual(first["red"], 0)
        self.pre()
        shown = self.p.ok("storage", "doc", "show", "--task", self.task_id(), "--name", "review-ledger.md").stdout
        rows = [ln for ln in shown.split("\n") if ln.endswith("| pre-review |")]
        self.assertTrue(rows)
        self.assertEqual(len(rows), len(set(rows)))
        self.assertFalse(os.path.exists(os.path.join(self.p.root, ".ai", "reports", self.task_id(),
                                                     "review-ledger.md")))


class TestReviewDiff(PreReviewBase):  # pylint: disable=too-many-public-methods
    FILES = {"src/mod.py": "a = 1\n", "src/other.py": "b = 1\n", "tests/test_mod.py": "assert 1\n",
             "lib/util.py": "c = 1\n"}
    TEXT = "FINDINGS\n[HIGH] H1 the cache key ignores the locale\nin_scope: yes\nsrc/mod.py:1\n[LOW] L1 naming\nVERDICT pass_with_findings\n"

    def started(self, text=TEXT, findings=("H1",), reviewed=True):
        self.project(files=self.FILES, task_files="src/*.py,tests/*.py,lib/*.py")
        if reviewed:
            state = self.p.state()
            state["review"].update(status="passed_with_findings", findings=list(findings), tree=fs.current_tree(self.p.root))
            state["review"]["log"] = [{"n": 1, "text": text, "tree": state["review"]["tree"]}]
            with open(self.p.state_file(), "w", encoding="utf-8") as fh:
                json.dump(state, fh)

    def rd(self):
        return json.loads(self.p.ok("review-diff", "--json").stdout)

    def test_a_confined_fix_is_incremental(self):
        self.started()
        self.edit("src/mod.py", "a = 2\n")
        self.edit("tests/test_mod.py", "assert 2\n")
        before = self.p.state()
        report = self.rd()
        self.assertEqual((report["mode"], report["outside_finding_areas"], report["open_findings"]),
                         ("incremental", [], ["H1"]))
        self.assertEqual(sorted(report["files"]), ["src/mod.py", "tests/test_mod.py"])
        self.assertIn("+a = 2", report["diff"])
        self.assertFalse(report["truncated"])
        self.assertEqual(self.p.state(), before)

    def test_an_unrelated_module_is_full(self):
        self.started()
        self.edit("src/mod.py", "a = 2\n")
        self.edit("lib/util.py", "c = 2\n")
        report = self.rd()
        self.assertEqual((report["mode"], report["outside_finding_areas"]), ("full", ["lib/util.py"]))

    def test_prose_in_a_finding_is_not_an_area(self):
        # H1 of the review: "e.g." or "v2.0" in a finding made every root file and most tests its area.
        text = ("FINDINGS\n[HIGH] H1 the key ignores the locale, e.g. when empty, since v2.0 and Node.js\n"
                "in_scope: yes\nsrc/mod.py:1\nVERDICT pass_with_findings\n")
        self.started(text=text)
        self.edit("src/mod.py", "a = 2\n")
        self.edit("README.md", "x\n")
        self.edit("tests/test_other.py", "assert 3\n")
        report = self.rd()
        self.assertEqual((report["mode"], report["outside_finding_areas"]),
                         ("full", ["README.md", "tests/test_other.py"]))

    def test_no_prior_pass_is_full(self):
        self.started(reviewed=False)
        self.edit("src/mod.py", "a = 2\n")
        report = self.rd()
        self.assertEqual((report["mode"], report["reason"]), ("full", "no earlier review pass"))

    def test_an_unchanged_tree_is_full(self):
        self.started()
        report = self.rd()
        self.assertEqual(report["mode"], "full")
        self.assertIn("unchanged", report["reason"])

    def test_a_finding_without_a_recoverable_path_is_full(self):
        self.started(text="[HIGH] H1 something vague\nVERDICT pass_with_findings\n")
        self.edit("src/mod.py", "a = 2\n")
        report = self.rd()
        self.assertEqual(report["mode"], "full")
        self.assertIn("H1", report["reason"])

    def test_max_bytes_cuts_the_diff(self):
        self.started()
        self.edit("src/mod.py", "a = 2\n" * 50)
        out = json.loads(self.p.ok("review-diff", "--json", "--max-bytes", "40").stdout)
        self.assertTrue(out["truncated"])
        self.assertLessEqual(len(out["diff"].encode("utf-8")), 40)

    def test_text_mode_prints_header_and_diff(self):
        self.started()
        self.edit("src/mod.py", "a = 2\n")
        out = self.p.ok("review-diff").stdout
        self.assertTrue(out.startswith("mode: incremental\nreason:"), out)
        self.assertIn("+a = 2", out)

    def test_bad_max_bytes_exits_one(self):
        self.started()
        for bad in ("0", "-5", "abc"):
            done = self.p.run("review-diff", "--max-bytes", bad)
            self.assertEqual(done.returncode, 1, (bad, done.stderr))

    def test_no_task_exits_one(self):
        self.p = Project()
        self.assertEqual(self.p.run("review-diff").returncode, 1)

    def test_old_surface_is_refused(self):
        self.started()
        state = self.p.state()
        state["schema"] = 6
        with open(self.p.state_file(), "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        done = self.p.run("review-diff")
        self.assertEqual(done.returncode, 1)
        self.assertIn("old surface", done.stderr)


if __name__ == "__main__":
    unittest.main()
