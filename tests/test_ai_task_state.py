#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
state.py's schema-7 surface (redesign 2.2a): start, verify, review, close,
step-done, status, approve --confirm, task.md, and the re-score.

This file keeps start, the re-score, the journal, ownership, questions, handoff.md and the cases that need
no task; the review, gate, dialog route and batch classes are in tests/test_state_review.py,
tests/test_state_gate.py, tests/test_state_dialog_route.py and tests/test_state_batch.py. The helpers live
in tests/state_harness.py and are re-exported here under their old names, because other test files do
`import test_ai_task_state` for them.

Every project here is a scratch git repository in a temp directory. The suite's
red/green switch is a flag file outside the repository, so flipping it never
changes the tree the two facts are measured on.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
# The helpers, re-exported under their old names for the files that import them from here.
from state_harness import (  # noqa: E402,F401  pylint: disable=wrong-import-position,unused-import
    CLEAN, DIALOG_ON, DIALOG_SESSION, FINDINGS, HEADINGS, PTY_RUN, SHIM, STATE, TWIN_OF, ZERO, Base, DialogBase,
    DialogProject, Ported, Project, git_tree, rr_runtime, stamp)
from rr_state import gate as rr_gate, journal as rr_journal, policy as rr_policy  # noqa: E402  pylint: disable=wrong-import-position
import sensors  # noqa: E402  pylint: disable=wrong-import-position
import weight  # noqa: E402  pylint: disable=wrong-import-position


def __getattr__(name):
    """TestDialogRoute lives in test_state_dialog_route.py; test_dialog_consent borrows its helpers as
    `test_ai_task_state.TestDialogRoute`. Resolved on access, so unittest does not collect it here too."""
    if name == "TestDialogRoute":
        import test_state_dialog_route  # pylint: disable=import-outside-toplevel
        return test_state_dialog_route.TestDialogRoute
    raise AttributeError("module %r has no attribute %r" % (__name__, name))


class TestDocCheck(Base):
    def test_doc_check_cap(self):
        path = "docs/sdlc/specs/demo.md"
        args = ("doc", "check", "--kind", "spec", path)
        spec = "## Not in version 1\n- Export\n" + "line\n" * 248
        self.p.write(path, spec)
        self.assertIn("SPEC_SIZE ok 250/250", self.p.ok(*args).stdout)
        self.p.write(path, spec + "last")
        over = self.p.run(*args)
        self.assertEqual(over.returncode, 3)
        self.assertIn("SPEC_SIZE over 251/250", over.stdout)
        self.assertIn("demo.facts.md", over.stdout)
        self.p.write(path, "## Not in version 1\n## Next\n- unrelated")
        bad = self.p.run(*args, "--research")
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("Not in version 1", bad.stdout)
        self.assertIn("demo.facts.md", bad.stdout)
        self.p.write(path, spec)
        self.p.write("docs/sdlc/specs/demo.facts.md", "evidence")
        self.p.ok(*args, "--research")
        self.p.write(".ai/policies/weight.project.json", '{"docs":{"spec_max_lines":249}}')
        self.assertEqual(self.p.run(*args).returncode, 3)


class TestProcessAuditBaseline(Base):
    def test_close_owed_by_mode(self):
        from rr_state.close import close_owed  # pylint: disable=import-outside-toplevel

        policy = rr_policy.weight_policy(self.p.root)
        facts = {"a": (True, ""), "b": (True, "")}
        for mode, reviewer in (("light", None), ("guarded", "BALANCED"), ("full", "STRONG")):
            with self.subTest(mode=mode):
                state = {"mode": mode, "review": {"passes": 0, "status": "pending"},
                         "verify": {"e2e": "passing", "e2e_tree": "tree"}}
                expected = [("review", "one review verdict (%s mode: %s)" % (mode, reviewer))] if reviewer else []
                self.assertEqual(close_owed(state, facts, "tree", policy), expected)
                state["verify"]["e2e"] = "pending"
                owed = close_owed(state, facts, "tree", policy)
                self.assertEqual([kind for kind, _ in owed], ["review", "verify"] if reviewer else [])

    def test_count_budget_ignores_elapsed_seconds(self):
        self.p.write(".ai/policies/weight.project.json", '{"tests":{"budget":"count"}}')
        env = {"CLAUDE_CODE_SESSION_ID": "wp0-count"}
        self.p.start(env=env)
        for count, seconds in enumerate((601, 1), 1):
            self.p.ok("verify", "--scope", "suite", env=env)
            state = self.p.state()
            self.assertEqual(state["verify"]["suite_runs"], count)
            state["verify"]["runs"][-1]["duration_s"] = seconds
            self.p.write(".ai/state/state.json", json.dumps(state))
        refused = self.p.run("verify", "--scope", "suite", env=env)
        self.assertEqual(refused.returncode, 6)
        self.assertIn("SUITE_BUDGET", refused.stderr)
        self.assertEqual(self.p.state()["verify"]["suite_runs"], 2)


class TestSuiteBudget(Base):
    def clock(self, *durations):
        """Keep real commands and replace only their measured seconds. None interrupts the next run."""
        path = os.path.join(self.p.tmp.name, "clock.py")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(SHIM.replace("state.main()", """
import sensors
original = sensors.run_command
durations = iter(%r)
def timed(*args, **kwargs):
    seconds = next(durations)
    if seconds is None:
        raise KeyboardInterrupt
    return dict(original(*args, **kwargs), duration_s=seconds)
sensors.run_command = timed
state.main()
""" % (durations,)))
        return path

    def test_time_budget_refuses_at_limit(self):
        self.p.start()
        self.p.flag("red")
        self.assertEqual(self.p.run("verify", "--scope", "suite", state_py=self.clock(599)).returncode, 1)
        self.p.flag("red", False)
        self.p.ok("verify", "--scope", "suite", "--after-fix", "fixed", state_py=self.clock(1))
        refused = self.p.run("verify", "--scope", "all")
        self.assertEqual(refused.returncode, 6)
        self.assertIn("600s of suite time in 2 runs", refused.stderr)
        self.assertIn("600s (tests.suite_seconds_max)", refused.stderr)
        self.assertEqual(self.p.run("verify", "--scope", "suite", "--by", "ivan").returncode, 5)
        self.p.ok("verify", "--scope", "suite", "--by", "ivan", human=True)
        self.assertEqual(self.p.state()["verify"]["suite_runs"], 3)

    def test_cheap_runs_not_refused(self):
        self.p.start()
        for seconds in (100, 112):
            self.p.ok("verify", "--scope", "suite", state_py=self.clock(seconds))
        self.p.ok("verify", "--scope", "step", "--files", "tests/test_widget.py", state_py=self.clock(700))
        used = "suite time used: 212s of 600s · runs 3 of 20"
        self.assertIn(used, self.p.ok("verify", "--scope", "suite", state_py=self.clock(0)).stdout)
        self.assertIn(used, self.p.ok("handoff", "--print").stdout)
        self.assertIn(used, self.p.ok("status").stdout)
        self.assertEqual(json.loads(self.p.ok("status", "--json").stdout)["verify"]["suite_seconds"], 212)
        with open(os.path.join(self.p.root, ".ai", "reports", self.task_id(), "task.md"), encoding="utf-8") as fh:
            self.assertIn(used, fh.read())

    def test_ceiling_breaks_loop(self):
        self.p.start()
        for _ in range(20):
            self.p.ok("verify", "--scope", "suite")
        refused = self.p.run("verify", "--scope", "suite")
        self.assertEqual(refused.returncode, 6)
        self.assertIn("tests.suite_runs_ceiling", refused.stderr)
        self.assertEqual(self.p.state()["verify"]["suite_runs"], 20)

    def test_budget_count_is_today(self):
        self.p.write(".ai/policies/weight.project.json", '{"tests":{"max_suite_runs":1}}')
        self.p.start()
        first = self.p.ok("verify", "--scope", "suite")
        self.assertEqual(first.stderr.count("tests.max_suite_runs"), 1)
        self.assertNotIn("tests.max_suite_runs", self.p.ok("verify", "--scope", "suite").stderr)
        self.p.write(".ai/policies/weight.project.json", '{"tests":{"budget":"count","max_suite_runs":2}}')
        self.assertEqual(self.p.run("verify", "--scope", "suite").returncode, 6)

    def test_step_red_skips_suite_uncharged(self):
        self.p.start("--mode", "guarded", "--by", "test", "--steps",
                     "s1:src/widget.py:tests/test_widget.py;s2:src/other.py:tests/other.py",
                     files="src/widget.py,src/other.py")
        self.p.ok("step-done", "s1")
        self.p.flag("stepred")
        self.p.flag("touch")
        red = self.p.run("verify", "--scope", "all")
        self.assertEqual(red.returncode, 1)
        self.assertIn("step check: red — suite not run, nothing charged", red.stdout)
        self.assertIn("suite time used: 0s of 600s · runs 0 of 20", red.stdout)
        verify = self.p.state()["verify"]
        self.assertEqual(verify["suite_runs"], 0)
        self.assertEqual([(r["scope"], r["files"]) for r in verify["runs"]], [("step", ["tests/other.py"])])
        self.assertFalse(os.path.exists(os.path.join(self.p.root, "src", "moved.txt")))
        self.p.flag("stepred", False)
        self.p.flag("touch", False)
        self.p.ok("verify", "--scope", "all")
        self.assertEqual([r["scope"] for r in self.p.state()["verify"]["runs"]], ["step", "step", "suite", "e2e"])

    def test_inline_red_skips_suite_uncharged(self):
        self.p.start()
        self.p.flag("stepred")
        self.p.flag("touch")
        red = self.p.run("verify", "--scope", "all")
        self.assertEqual(red.returncode, 1)
        self.assertIn("step check: red — suite not run, nothing charged", red.stdout)
        verify = self.p.state()["verify"]
        self.assertEqual(verify["suite_runs"], 0)
        self.assertEqual([(r["scope"], r["step_id"], r["files"]) for r in verify["runs"]],
                         [("step", "task", ["tests/test_widget.py"])])
        self.assertFalse(os.path.exists(os.path.join(self.p.root, "src", "moved.txt")))

    def test_interrupted_e2e_keeps_suite_charge(self):
        self.p.start("--mode", "guarded", "--by", "test")
        interrupted = self.p.run("verify", "--scope", "all", state_py=self.clock(0, 600, None))
        self.assertIn("KeyboardInterrupt", interrupted.stderr)
        self.assertEqual(self.p.state()["verify"]["suite_runs"], 1)
        self.assertEqual(self.p.run("verify", "--scope", "suite").returncode, 6)


class TestStart(Base):
    def test_start_pins_tests_and_goldens(self):
        paths = ["snap/__snapshots__/a", "tests/test_extra.py", "widget.golden.txt"]
        for path in paths:
            self.p.write(path, "src/widget.py widget.py")
        self.p.write("docs/example", "widget.py")
        self.p.write("tests/test_negative.py", "widgetXpy")
        self.p.write("tests/test_*.py", "widget.py")
        preview = self.p.ok("weight", "--files", "src/widget.py", "--json").stdout
        self.assertEqual(json.loads(preview)["scope_pins"], paths)
        out = self.p.start("--steps", "a:src/widget.py;b:src/other.py").stdout
        self.assertIn("scope: +3 pinned (" + ", ".join(paths) + ")", out)
        state = self.p.state()
        self.assertEqual(state["steps"][0]["files"], ["src/widget.py"] + paths)
        self.assertEqual(state["steps"][1]["files"], ["src/other.py"])
        self.assertEqual(state["amendments"][0]["kind"], "pin")
        self.assertTrue(set(paths) <= set(state["approved_plan"]["steps"][0]["allowed_files"]))
        events = [e["data"]["added"] for e in self.p.events(state["task_id"]) if e["event"] == "scope_pins"]
        self.assertEqual(events, [paths])

    def test_glob_step_owns_exact_pins(self):
        self.p.write("tests/ref", "widget.py")
        self.p.write("tests/explicit", "widget.py")
        self.p.start("--steps", "a:src/**", files="src/widget.py,./tests/explicit")
        state = self.p.state()
        self.assertEqual(state["scope_pins"], ["tests/ref"])
        self.assertIn("tests/ref", state["steps"][0]["files"])
        self.assertEqual(state["approved_plan"]["steps"][0]["forbidden_files"], ["tests/ref/*"])
        os.unlink(os.path.join(self.p.root, "tests/ref"))
        self.p.write("tests/ref/unrelated", "new")
        self.assertEqual(self.p.run("step-done", "a").returncode, 6)

    def test_pins_over_cap_adds_none(self):
        for i in range(40):
            self.p.write("tests/%03d" % i, "widget.py")
        self.assertIn("+40 pinned", self.p.ok("weight", "--files", "src/widget.py").stdout)
        self.p.write("tests/41", "widget.py")
        self.assertEqual(self.p.start().stdout.count("scope: pins skipped — over 40 matches"), 1)
        self.assertEqual(self.p.state()["files"], ["src/widget.py"])

    def test_pins_not_weighed(self):
        path = "snapshot.golden"
        self.p.write(path, "widget.py")
        policy = {"axes": {"domain": {"modules": [path]}}}
        self.p.write(".ai/policies/weight.project.json", json.dumps(policy))
        self.p.start()
        self.assertEqual(self.p.state()["scope_pins"], [path])
        self.p.write(path, "changed")
        self.p.ok("verify", "--scope", "all")
        self.assertEqual(self.p.state()["weight"]["w"], 0)

    def test_amend_human_kind(self):
        self.p.write(".ai/state/session.json", json.dumps(dict(prompt_count=6)))
        self.p.start("--steps", "a:src/widget.py")
        amend = ("start", "--amend", "--files", "+extra", "--human")
        self.assertNotEqual(self.p.run(*amend).returncode, 0)
        session = dict(prompt_count=7, last_prompt_session="here", runtime="claude", last_prompt_at=stamp(0))
        self.p.write(".ai/state/session.json", json.dumps(session))
        self.assertNotEqual(self.p.run(*amend).returncode, 0)
        session.update(last_prompt_at=stamp())
        self.p.write(".ai/state/session.json", json.dumps(session))
        for sid in ("", "elsewhere"):
            self.assertNotEqual(self.p.run(*amend, env={"CLAUDE_CODE_SESSION_ID": sid}).returncode, 0)
        self.p.write(".ai/state/session.json", json.dumps(dict(session, prompt_count=6)))
        self.assertNotEqual(self.p.run(*amend, env={"CLAUDE_CODE_SESSION_ID": "here"}).returncode, 0)
        self.p.write(".ai/state/session.json", json.dumps(session))
        self.p.ok(*amend, env={"CLAUDE_CODE_SESSION_ID": "here"})
        self.p.ok("start", "--amend", "--files", "+another", "--why", "needed")
        state = self.p.state()
        self.assertEqual([a["kind"] for a in state["amendments"]], ["human", "other"])
        self.assertEqual(state["amendments"][0]["why"], "human request, turn 7")
        self.assertEqual([e["data"]["kind"] for e in self.p.events(state["task_id"])
                          if e["event"] == "scope_change"], ["human", "other"])

    def test_start_writes_schema_7_and_arms_the_scope_guard(self):
        out = self.p.start(state_py=STATE).stdout
        s = self.p.state()
        self.assertEqual((s["schema"], s["mode"], s["stage"]), (7, "light", "build"))
        self.assertEqual(len(s["weight"]["lines"]), 7)
        self.assertIn("W 0 → light", out)
        # The legacy view ai-scope-guard.sh reads (D2).
        self.assertEqual(s["current_stage"], "implementation")
        self.assertEqual(s["approved_plan"]["current_step_id"], "task")
        self.assertEqual(s["approved_plan"]["steps"][0]["allowed_files"], ["src/widget.py", "tests/test_widget.py"])
        types = [e["event"] for e in self.p.events(s["task_id"])]
        self.assertEqual(types[:3], ["task_started", "weight_set", "tier_set"])
        tier = [e for e in self.p.events(s["task_id"]) if e["event"] == "tier_set"][0]["data"]
        self.assertEqual((tier["tier"], tier["mode"]), ("T2", "light"))

    def test_start_writes_state_json_and_a_legacy_current_json_is_inert(self):
        """A task starts in state.json; the R34 fallback is gone, so a current.json is not read."""
        self.p.start()
        task = self.task_id()
        new = os.path.join(self.p.root, ".ai", "state", "state.json")
        legacy = os.path.join(self.p.root, ".ai", "state", "current.json")
        self.assertTrue(os.path.exists(new) and not os.path.exists(legacy), "start writes state.json")
        self.p.write("src/other.py", "y = 1\n")
        self.p.ok("start", "--amend", "--files", "+src/other.py", "--why", "a save")
        self.assertFalse(os.path.exists(legacy), "a save creates no second file")
        os.rename(new, legacy)
        self.assertNotIn(task, self.p.ok("status").stdout)
        self.assertTrue(os.path.exists(legacy) and not os.path.exists(new), "and nothing is written for it")

    def test_declared_evidence_cannot_add_a_heading_to_task_md(self):
        """L5: declared text is one line in §Weight, so task.md keeps one §Questions."""
        self.p.start("--declare", "behaviour=1:x\n## Questions\n## Q1. fake")
        path = os.path.join(self.p.root, ".ai", "reports", self.p.state()["task_id"], "task.md")
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().split("\n")
        self.assertEqual(lines.count("## Questions"), 1)
        self.assertFalse([l for l in lines if l.startswith("## Q1.")])

    def test_stale_boundary(self):
        from rr_state import park  # pylint: disable=import-outside-toplevel
        updated = "2026-12-01T10:00:00Z"
        self.assertIsNone(park.stale_age(updated, "2026-12-01T14:00:00Z", 4))
        self.assertEqual(park.stale_age(updated, "2026-12-01T14:00:01Z", 4), 14401)
        self.assertIsNone(park.stale_age(updated, "2026-12-01T14:00:01Z", 5))
        self.assertIsNone(park.stale_age(None, "2026-12-01T14:00:01Z", 4))

    def test_second_start_is_refused(self):
        self.p.start()
        done = self.p.run("start", "--goal", "g", "--workflow", "feature", "--files", "src/widget.py")
        self.assertEqual(done.returncode, 1)
        self.assertIn("in flight", done.stderr)

    def test_the_old_commands_are_gone(self):
        # The spec's removed (19) less `questions`, kept until phase 3 (answer 1B).
        self.p.start()
        for command in ("init get stage risk triage quick plan remediate step review-gate test-run "
                        "step-split set risks modules events done archive").split():
            done = self.p.run(command)
            self.assertEqual(done.returncode, 2, command)
            self.assertIn("invalid choice", done.stderr, command)
        # `note` is the agent-notes group now; its old form, `note KIND TEXT`, stays refused.
        done = self.p.run("note", "decision", "some text")
        self.assertEqual(done.returncode, 2)
        self.assertIn("invalid choice", done.stderr)

    def write_old_task(self):
        """A task the old surface started: no schema key, a tier, a stage."""
        self.p.write(".ai/state/state.json", json.dumps({
            "task_id": "T-OLD", "goal": "g", "workflow": "feature", "risk_tier": "T2",
            "current_stage": "implementation", "approved_plan": {"ref": "inline", "steps": []}}))

    def test_step_start_is_refused_on_an_old_task(self):
        self.write_old_task()
        done = self.p.run("step-start", "s1")
        self.assertEqual(done.returncode, 1)
        self.assertIn("old surface", done.stderr)
        self.assertIn("close --abandon", done.stderr)

    def test_an_old_task_is_read_or_abandoned(self):
        self.write_old_task()
        for args in (("verify", "--scope", "suite"), ("close",), ("step-done", "s1"),
                     ("ask", "q", "--option", "A: a", "--option", "B: b"), ("questions", "--sync"),
                     ("review", "--verdict", "pass", "--tier", "BALANCED", "--report", "-"),
                     ("answer", "Q1=A"), ("reject", "--by", "ivan", "--why", "no")):
            done = self.p.run(*args)
            self.assertEqual(done.returncode, 1, args)
            self.assertIn("old surface", done.stderr, args)
            self.assertIn("close --abandon", done.stderr, args)
        self.assertEqual(self.p.run("approve", "--by", "ivan", human=True).returncode, 1)
        self.assertIn("old surface", self.p.ok("status").stdout)
        self.p.ok("handoff", "--print")
        self.p.ok("questions")
        out = self.p.ok("close", "--abandon").stdout
        self.assertIn("T-OLD abandoned (old surface)", out)
        self.assertFalse(self.p.in_flight())
        self.assertEqual(self.p.archived("T-OLD")["result"], "abandoned")
        self.assertEqual(self.p.events("T-OLD")[-1]["event"], "task_closed")


class TestRescore(unittest.TestCase):
    """state.rescore_weight and sensors.diff_files: reversibility and domain from the
    diff, only upward."""

    def setUp(self):
        self.policy = weight.load_policy("/nonexistent")[0]
        self.p = Project({"db/migrations/0001_init.sql": "CREATE TABLE users (id int);\nDROP TABLE old;\n"})
        self.base = git_tree(self.p.root)

    def tearDown(self):
        self.p.close()

    def rescore(self, files, current=None):
        return rr_policy.rescore_weight(self.p.root, self.base, files, current or dict.fromkeys(weight.AXES, 0),
                                 self.policy)

    def test_content_already_there_never_raises_past_needs_step(self):
        self.p.write("db/migrations/0001_init.sql", "CREATE TABLE users (id int);\nDROP TABLE old;\n-- n\n")
        got = self.rescore(["db/migrations/0001_init.sql"])
        self.assertEqual((got["axes"]["reversibility"], got["irreversible"]), (1, False))

    def test_only_upward_and_only_two_axes(self):
        current = dict(dict.fromkeys(weight.AXES, 0), reversibility=2, scope=1)
        got = self.rescore(["db/migrations/0001_init.sql", "src/Payment/Pay.php"], current)
        self.assertEqual((got["axes"]["reversibility"], got["axes"]["domain"], got["axes"]["scope"]), (2, 2, 1))
        self.assertEqual([r["axis"] for r in got["raised"]], ["domain"])

    def test_lowercase_is_not_a_keyword(self):
        self.p.write("db/migrations/0003.py", "def rename(): drop = 1\n")
        self.assertFalse(self.rescore(["db/migrations/0003.py"])["irreversible"])

    def test_mode_for_matches_compute(self):
        for axes, mode in (({}, "light"), ({"scope": 2, "behaviour": 1}, "guarded"),
                           ({"domain": 2}, "full"), ({"domain": 2, "reversibility": 2}, "full_irreversible")):
            self.assertEqual(rr_policy.mode_for(axes, self.policy), mode)

    def test_an_irreversible_pattern_that_starts_with_a_blank_is_nameable(self):
        # Register #46: the keyword is the first run of letters, so no IndexError and a confirm can name it.
        with open(os.path.join(ROOT, "skills", "ai-init", "templates", ".ai", "policies", "weight.json"),
                  encoding="utf-8") as fh:
            table = json.load(fh)
        table["axes"]["reversibility"]["irreversible_content"] = [r"[;\s]+PURGE", r"\s\s"]
        p = Project(files={".ai/policies/weight.project.json": json.dumps(table), "db/migrations/0002.sql": "-- x\n"})
        self.addCleanup(p.close)
        p.ok("start", "--goal", "g", "--workflow", "feature", "--files", "db/migrations/0002.sql",
             "--tests", "tests/test_widget.py")
        p.write("db/migrations/0002.sql", "SELECT 1; PURGE t;\n")
        p.ok("verify", "--scope", "suite")
        self.assertEqual(p.state()["weight"]["operations"], ["PURGE"])
        self.assertTrue(rr_gate.confirm_names("PURGE the table", ["PURGE"]))
        p.write("db/migrations/0002.sql", "a  b\n")          # only the blank-only pattern matches
        p.ok("verify", "--scope", "suite")
        self.assertIn("IRREVERSIBLE", p.state()["weight"]["operations"])

    def documents_project(self):
        """A scratch project whose own table has the `documents` key, and a task over README.md alone."""
        with open(os.path.join(ROOT, "skills", "ai-init", "templates", ".ai", "policies", "weight.json"),
                  encoding="utf-8") as fh:
            table = json.load(fh)
        table["documents"] = {"globs": ["**/*.md"], "except": ["skills/**", "hooks/**"]}
        p = Project(files={".ai/policies/weight.project.json": json.dumps(table), "README.md": "# r\n"})
        self.addCleanup(p.close)
        p.ok("start", "--goal", "fix a typo", "--workflow", "feature", "--files", "README.md",
             "--tests", "tests/test_widget.py")
        s = p.state()
        self.assertEqual((s["mode"], s["weight"]["w"], s["weight"]["documents_only"]["zeroed"]),
                         ("light", 0, {"behaviour": 1, "domain": 1, "novelty": 1}))
        p.ok("start", "--amend", "--files", "+src/widget.py", "--why", "the typo is in a docstring")
        p.write("src/widget.py", "x = 2\n")
        return p

    def test_a_non_document_after_amend_raises_the_zeroed_axes(self):
        # R13: start --amend does not re-weigh; verify restores what the documents rule zeroed.
        p = self.documents_project()
        out = p.ok("verify", "--scope", "all").stdout
        for axis in ("behaviour", "domain", "novelty"):
            self.assertIn("re-score: %s 0 → 1" % axis, out)
        self.assertIn("a non-document changed (src/widget.py)", out)
        s = p.state()
        self.assertEqual((s["mode"], s["weight"]["w"]), ("guarded", 3))
        raised = [e["data"] for e in p.events(s["task_id"]) if e["event"] == "weight_raised"]
        self.assertEqual([(r["axis"], r["mode_to"]) for r in raised],
                         [(a, "guarded") for a in ("behaviour", "domain", "novelty")])
        self.assertIn("a non-document changed (src/widget.py)", raised[0]["evidence"])

    def test_a_non_document_after_amend_raises_the_zeroed_axes_at_close(self):
        # The same raise when only close sees the diff: it re-scores before it names what is owed.
        p = self.documents_project()
        done = p.run("close")
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("re-score: behaviour 0 → 1", done.stdout)
        self.assertIn("a non-document changed (src/widget.py)", done.stdout)
        s = p.state()
        self.assertEqual((s["mode"], s["weight"]["w"]), ("guarded", 3))
        self.assertEqual(len([e for e in p.events(s["task_id"]) if e["event"] == "weight_raised"]), 3)

    def test_documents_only_still_light_when_only_documents_changed(self):
        with open(os.path.join(ROOT, "skills", "ai-init", "templates", ".ai", "policies", "weight.json"),
                  encoding="utf-8") as fh:
            table = json.load(fh)
        table["documents"] = {"globs": ["**/*.md"], "except": []}
        p = Project(files={".ai/policies/weight.project.json": json.dumps(table), "README.md": "# r\n"})
        self.addCleanup(p.close)
        p.ok("start", "--goal", "fix a typo", "--workflow", "feature", "--files", "README.md",
             "--tests", "tests/test_widget.py")
        p.write("README.md", "# r2\n")
        self.assertNotIn("re-score", p.ok("verify", "--scope", "all").stdout)
        self.assertEqual(p.state()["mode"], "light")

    def test_snapshot_sees_a_same_size_edit_made_in_the_index_second(self):
        # Racy git: an edit that keeps the size, made in the second the index was
        # written, must not vanish from a snapshot taken a second later. The copy
        # of the index has to keep its mtime, or git trusts the stale stat.
        p = Project()
        try:
            subprocess.run(["git", "-C", p.root, "add", "-A"], check=True)
            p.write("src/widget.py", "x = 9\n")                      # same size as "x = 1\n"
            time.sleep(1.2)
            expected = git_tree(p.root)                              # a real add re-reads the file
            subprocess.run(["git", "-C", p.root, "reset", "-q"], check=True)
            p.write("src/widget.py", "x = 1\n")
            subprocess.run(["git", "-C", p.root, "add", "-A"], check=True)
            p.write("src/widget.py", "x = 9\n")
            time.sleep(1.2)
            self.assertEqual(sensors.snapshot_tree(p.root), expected)
        finally:
            p.close()

    def test_diff_files_names_every_status(self):
        os.remove(os.path.join(self.p.root, "src/widget.py"))
        self.p.write("src/new.py", "y = 2\n")
        self.p.write("db/migrations/0001_init.sql", "changed\n")
        got = sensors.diff_files(self.p.root, self.base, git_tree(self.p.root))
        self.assertEqual(sorted((d["path"], d["status"]) for d in got),
                         [("db/migrations/0001_init.sql", "M"), ("src/new.py", "A"), ("src/widget.py", "D")])
        self.assertIsNone(sensors.diff_files(self.p.root, None, self.base))


# ---------------------------------------------------------------------------
# Ported in redesign 2.6 from tests/test-ai-task-state.sh: the cases whose
# subject outlives the old surface (the journal, runtime ownership, questions,
# the gate and its file route, handoff.md, WP5), set up with start and close
# instead of init, stage and get. The old file keeps only what needs no task.

class TestJournal(Ported):
    def test_start_opens_the_journal_with_a_typed_line(self):
        self.p.run("start", "--goal", "journal core", "--workflow", "feature", "--files", "src/widget.py",
                   *ZERO, runtime=None)
        first = self.p.events(self.task_id())[0]
        self.assertEqual((first["event"], first["task"], first["data"]["workflow"]),
                         ("task_started", self.task_id(), "feature"))
        self.assertEqual((first["runtime"], first["actor"]), ("unknown", "agent"))
        self.assertRegex(first["ts"], r"\.[0-9]{3}Z$")

    def test_a_journal_that_cannot_be_written_never_fails_the_command(self):
        self.p.start()
        journal = os.path.join(self.p.root, ".ai", "reports", self.task_id(), "events.jsonl")
        os.remove(journal)
        os.makedirs(journal)                                # a directory: os.open fails for every user
        self.p.ok("verify", "--scope", "step", "--files", "tests/test_widget.py")
        self.assertEqual(len(self.p.state()["verify"]["runs"]), 1)    # the state write is the contract

    def test_an_oddly_shaped_state_still_answers(self):
        self.p.start()
        s = self.p.state()
        s["human_approval"] = None
        self.p.write(".ai/state/state.json", json.dumps(s))
        self.p.ok("status")
        self.p.ok("handoff", "--print")

    def test_hook_events_and_what_event_refuses(self):
        self.p.start()
        self.p.ok("event", "handoff_written", "--detail", "precompact", "--data", '{"reason":"precompact","lines":21}')
        line = self.of("handoff_written")[-1]
        self.assertEqual((line["actor"], line["data"]["lines"]), ("hook", 21))
        self.assertIn("unknown event type", self.p.run("event", "not_a_type").stderr)
        forged = self.p.run("event", "gate_approved", "--detail", "granted by the human via terminal",
                            "--data", '{"by":"the human","via":"terminal","tty":true}')
        self.assertEqual(forged.returncode, 5)
        self.assertIn("not by 'event'", forged.stderr)
        self.assertEqual(self.of("gate_approved"), [])
        for kind in ("gate_requested", "gate_rejected", "task_started", "task_closed", "session_handoff"):
            self.assertEqual(self.p.run("event", kind, "--detail", "x").returncode, 5, kind)
        self.p.ok("event", "model_fallback", "--detail", "fable overloaded", "--data", '{"agent":"architect"}')
        self.p.ok("event", "missed_reroute", "--detail", "gpt-6-astra reached during an outage",
                  "--data", '{"agent":"ai-expert","model":"gpt-6-astra","reason":"rate_limit"}')

    def test_task_id_is_a_directory_name(self):
        for bad in ("../../../outside/evil", "T-1/../.."):
            done = self.p.run("start", "--goal", "g", "--workflow", "feature", "--files", "src/widget.py",
                              "--task-id", bad, *ZERO)
            self.assertEqual(done.returncode, 1, bad)
            self.assertIn("--task-id takes a directory name", done.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.p.tmp.name, "outside")))
        self.p.ok("start", "--goal", "g", "--workflow", "feature", "--files", "src/widget.py",
                  "--task-id", "T-2026.09-a_b", *ZERO)


class TestOwnership(Ported):
    """R10, I10: the first mutating command owns the task; another runtime's
    change hands it over before the work it covers."""

    def test_mutating_verb_takes_over_and_journals(self):
        second = {"CODEX_THREAD_ID": "second"}
        self.p.start(runtime="codex", env={"CODEX_THREAD_ID": "first"})
        owner = self.p.state()["owner_session"]
        self.assertEqual((owner["runtime"], owner["id"]), ("codex", "first"))
        self.assertTrue(owner["since"])
        self.session(runtime="codex", session_id="unrelated")
        self.p.ok("status", runtime="codex", env=second)
        self.assertNotEqual(self.p.run("start", "--amend", "--files", "+b", runtime="codex",
                                       env=second).returncode, 0)
        self.assertEqual(self.p.state()["owner_session"], owner)
        self.assertFalse(self.of("session_handoff"))
        for path, env in (("b", second), ("c", second), ("d", {})):
            self.p.ok("start", "--amend", "--files", "+" + path, "--why", "test", runtime="codex", env=env)
        self.assertEqual(self.p.state()["owner_session"]["id"], "second")
        self.assertEqual(len(self.of("session_handoff")), 1)
        self.p.ok("start", "--amend", "--files", "+e", "--why", "test",
                  env={"CLAUDE_CODE_SESSION_ID": "second"})
        self.assertEqual(self.p.state()["owner_session"]["runtime"], "claude")
        self.assertEqual(len(self.of("session_handoff")), 2)

    def test_human_terminal_transfer(self):
        self.p.start()
        tid = self.task_id()
        self.assertEqual(self.in_pty("park", "--by", "Rita", set_env="CLAUDECODE=1").returncode, 5)
        self.assertEqual(self.in_pty("park", "--by", "Rita").returncode, 0)
        self.assertFalse(self.p.in_flight())
        self.assertNotEqual(self.in_pty("unpark", "--id", "../bad").returncode, 0)
        duplicate = self.p.run("start", "--goal", "second", "--workflow", "feature",
                               "--files", "other", "--task-id", tid)
        self.assertIn("is parked", duplicate.stderr)
        self.assertEqual(self.in_pty("unpark", "--id", tid).returncode, 0)
        self.assertEqual(self.task_id(), tid)

    def test_start_in_flight_routes(self):
        self.p.start(runtime="antigravity", env={"ANTIGRAVITY_CONVERSATION_ID": "unverified"})
        self.assertIsNone(self.p.state()["owner_session"]["id"])
        args = ("start", "--goal", "second", "--workflow", "feature", "--files", "other", *ZERO)
        refused = self.p.run(*args)
        self.assertNotEqual(refused.returncode, 0)
        for word in ("worktree", "resume", self.task_id()):
            self.assertIn(word, refused.stderr)
        self.assertIn("from your terminal with 'state.py park --by <name>'", refused.stderr)
        self.assertNotIn("TASK_STALE", refused.stderr)
        other = os.path.join(self.p.tmp.name, "other")
        subprocess.run(["git", "-C", self.p.root, "worktree", "add", "--detach", other], check=True,
                       capture_output=True)
        self.p.ok("--root", other, *args)
        self.assertEqual(self.p.state()["goal"], "tweak the widget")

    def test_direct_archive_records_transfer_before_close(self):
        self.p.start(env={"CLAUDE_CODE_SESSION_ID": "one"})
        tid = self.task_id()
        self.p.ok("close", "--abandon", env={"CLAUDE_CODE_SESSION_ID": "two"})
        self.assertEqual([e["event"] for e in self.p.events(tid)][-2:], ["session_handoff", "task_closed"])

    def test_a_change_from_another_runtime_hands_the_task_over(self):
        self.p.start()
        self.assertEqual(self.p.state()["owner_runtime"], "claude")
        self.p.ok("verify", "--scope", "step", "--files", "tests/test_widget.py")
        self.assertEqual(self.of("runtime_handoff"), [])
        self.p.ok("status", runtime="codex")
        self.assertEqual(self.of("runtime_handoff"), [])              # a read hands nothing off
        self.p.ok("verify", "--scope", "step", "--files", "tests/test_widget.py", runtime="codex")
        moved = self.of("runtime_handoff")
        self.assertEqual([(e["data"]["from"], e["data"]["to"], e["data"]["via"]) for e in moved],
                         [("claude", "codex", "resume")])
        self.assertEqual(self.p.state()["owner_runtime"], "codex")
        events = [e["event"] for e in self.p.events(self.task_id())]
        # by position, not by timestamp: events inside one command share a millisecond
        self.assertLess(events.index("runtime_handoff"), len(events) - 1, events)
        self.assertIn("--runtime", self.p.ok("--help").stdout)

    def test_detection_precedence(self):
        self.p.start()
        ask = ("ask", "q", "--option", "A: a", "--option", "B: b")
        self.session(runtime="codex", session_id="s1")
        self.p.ok(*ask, runtime=None)
        self.assertEqual(self.p.state()["owner_runtime"], "codex")    # session.json when nothing else
        self.p.ok(*ask, runtime=None, env={"CLAUDECODE": "1"})
        self.assertEqual(self.p.state()["owner_runtime"], "claude")   # CLAUDECODE outranks session.json
        self.p.ok("--runtime", "codex", *ask, runtime=None, env={"CLAUDECODE": "1"})
        self.assertEqual(self.p.state()["owner_runtime"], "codex")    # --runtime outranks CLAUDECODE
        os.remove(os.path.join(self.p.root, ".ai", "state", "session.json"))
        self.p.ok(*ask, runtime=None, env={"CLAUDECODE": "1"})
        self.assertEqual(self.p.state()["owner_runtime"], "claude")   # CLAUDECODE before unknown

    def test_the_copy_under_codex_home_is_codex(self):
        home = os.path.join(self.p.tmp.name, "codex-home")
        shutil.copytree(os.path.dirname(STATE), os.path.join(home, "skills", "ai-task"),
                        ignore=shutil.ignore_patterns("__pycache__"))
        copy = os.path.join(home, "skills", "ai-task", "state.py")
        self.p.start()
        self.session(runtime="claude", session_id="s2")
        ask = ("ask", "q", "--option", "A: a", "--option", "B: b")
        self.p.ok(*ask, runtime=None, env={"CODEX_HOME": home}, state_py=copy)
        self.assertEqual(self.p.state()["owner_runtime"], "codex")
        self.p.ok(*ask)
        self.p.ok(*ask, runtime=None, env={"CODEX_HOME": home, "CLAUDECODE": "1"}, state_py=copy)
        self.assertEqual(self.p.state()["owner_runtime"], "codex")    # an inherited CLAUDECODE does not win

    def test_two_appenders_lose_and_interleave_nothing(self):
        pids = []
        for worker in ("a", "b"):
            pid = os.fork()
            if pid == 0:
                for i in range(200):
                    rr_journal.append_journal(self.p.root, "T-concurrent", rr_journal.journal_line(
                        "T-concurrent", "note", "agent", "test", "%s-%03d" % (worker, i),
                        {"kind": "decision", "text": "x" * 300}))
                os._exit(0)                               # pylint: disable=protected-access
            pids.append(pid)
        for pid in pids:
            os.waitpid(pid, 0)
        with open(os.path.join(self.p.root, ".ai", "reports", "T-concurrent", "events.jsonl"), encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        self.assertEqual(len(lines), 400)
        self.assertEqual(len([json.loads(line) for line in lines]), 400)

    def test_a_journal_line_stays_under_the_cap(self):
        cut = json.loads(rr_journal.journal_line("T-x", "note", "agent", "plan", "d" * 5000, {"error": "e" * 9000}))
        self.assertEqual((len(cut["detail"]), len(cut["data"]["error"])), (500, 1000))
        huge = rr_journal.journal_line("T-x", "note", "agent", "plan", "d", {"text": "x" * 9000})
        self.assertLessEqual(len(huge.encode()), 4096)
        self.assertEqual(json.loads(huge)["data"], {"truncated": True})


class TestQuestions(Ported):
    """R1-R5: ask writes the file, never the model; the file is the record."""

    def setUp(self):
        super().setUp()
        self.p.start()

    def ask_rounding(self):
        self.p.ok("ask", "Which rounding rule applies to the per-line fee?",
                  "--option", "A: Round half up per line", "--option", "B: Round half even per order total",
                  "--recommend", "A", "--context", "src/Payment/FeeCalculator.php:42",
                  "--by", "ai-planner via main session")

    def test_ask_writes_the_file(self):
        self.ask_rounding()
        q = self.questions()[0]
        self.assertEqual((q["id"], q["question"], [o["key"] for o in q["options"]], q["recommend"], q["pending"]),
                         ("Q1", "Which rounding rule applies to the per-line fee?", ["A", "B"], "A", True))
        self.assertIn("FeeCalculator.php:42", q["context"])
        self.assertRegex(self.qtext(), r"(?m)^X\. Other — answer as")
        self.assertEqual(self.p.state()["questions"]["pending"], ["Q1"])
        self.assertEqual(self.of("question_asked")[0]["data"]["recommended"], "A")

    def test_a_hand_edited_answer_round_trips(self):
        self.ask_rounding()
        before = [line for line in self.qtext().split("\n") if not line.startswith("[Answer]")]
        self.fill("Q1", "B")
        self.p.ok("questions", "--sync", "--by", "ivan")
        self.assertEqual([line for line in self.qtext().split("\n") if not line.startswith("[Answer]")], before)
        self.assertEqual(len(re.findall(r"(?m)^\[Answer\]: B — by ivan via file at ", self.qtext())), 1)
        answered = self.of("question_answered")
        self.assertEqual([(e["data"]["via"], e["data"]["choice"], e["actor"]) for e in answered],
                         [("file", "B", "human")])
        synced = self.qtext()
        self.p.ok("questions", "--sync")
        self.assertEqual((self.qtext(), len(self.of("question_answered"))), (synced, 1))   # idempotent

    def test_the_questions_live_in_task_md(self):
        """R7, R8: §Questions holds the blocks, the other sections stay, no questions.md."""
        self.ask_rounding()
        text = self.qtext()
        self.assertEqual([h for h in HEADINGS if ("\n%s\n" % h) in text], HEADINGS)
        section = text[text.index("## Questions\n"):text.index("\n## Verify\n")]
        self.assertIn("## Q1. Which rounding rule", section)
        self.assertNotIn("\nnone\n", section)
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(self.qpath()), "questions.md")))

    def test_a_filled_answer_survives_a_rerender(self):
        """D1: task.md is rewritten from the state after every change, §Questions is read back."""
        self.ask_rounding()
        self.fill("Q1", "B")
        self.p.ok("verify", "--scope", "step", "--files", "tests/test_widget.py")   # rewrites task.md
        self.assertRegex(self.qtext(), r"(?m)^\| 1 \| step \|")
        self.assertRegex(self.qtext(), r"(?m)^\[Answer\]: B$")
        self.p.ok("questions", "--sync", "--by", "ivan")
        self.assertEqual([(e["data"]["via"], e["data"]["choice"]) for e in self.of("question_answered")],
                         [("file", "B")])
        self.assertEqual(self.p.state()["questions"]["pending"], [])

    def test_a_task_started_before_the_fold_keeps_its_questions_md(self):
        """A task in flight with a legacy questions.md: read, answered, carried into task.md; the file stays."""
        legacy = os.path.join(os.path.dirname(self.qpath()), "questions.md")
        with open(legacy, "w", encoding="utf-8") as fh:
            fh.write("# Questions — %s\n<!-- Written by state.py. -->\n\n## Q1. Which rounding rule?\n"
                     "asked: 2026-10-20T10:00:00Z · stage: planning\nA. Half up (recommended)\nB. Half even\n"
                     "X. Other — answer as `X: <text>`\n[Answer]:\n" % self.task_id())
        self.assertEqual([(q["id"], q["pending"]) for q in self.questions()], [("Q1", True)])
        self.p.ok("answer", "Q1=A", "--by", "ivan")
        self.assertRegex(self.qtext(), r"(?m)^## Q1\. Which rounding rule\?\n(?:.*\n)*?\[Answer\]: A — by ivan ")
        self.assertTrue(os.path.isfile(legacy))
        self.assertEqual([(q["id"], q["pending"]) for q in self.questions()], [("Q1", False)])

    def test_an_answer_that_is_not_an_option_stays_pending(self):
        self.ask_rounding()
        self.fill("Q1", "F")
        self.assertIn("Q1: invalid choice 'F'", self.p.ok("questions", "--sync").stderr)
        self.assertTrue(self.questions()[0]["pending"])
        self.p.ok("answer", "Q1=B", "--by", "ivan", "--via", "picker")
        self.assertEqual((self.questions()[0]["pending"], self.questions()[0]["choice"]), (False, "B"))
        last = self.of("question_answered")[-1]
        self.assertEqual((last["actor"], last["data"]["via"]), ("agent", "picker"))
        self.assertIn("--via {picker,prose,self}", self.p.ok("answer", "--help").stdout)

    def test_free_text_and_the_prose_reply(self):
        self.ask_rounding()
        self.p.ok("ask", "--batch", "/dev/stdin", stdin=json.dumps([
            {"question": "Which gateway?", "options": [{"key": "A", "text": "Stripe"}, {"key": "B", "text": "Adyen"}],
             "recommend": "B"},
            {"question": "Migration window?", "options": [{"key": "A", "text": "tonight"},
                                                          {"key": "B", "text": "next release"}]}]))
        self.assertEqual([q["id"] for q in self.questions()], ["Q1", "Q2", "Q3"])
        self.p.ok("answer", "Q1=A")
        self.p.ok("answer", "--prose", "2B 3: after the audit", "--by", "ivan")
        q = self.questions()
        self.assertEqual((q[1]["choice"], q[2]["choice"], q[2]["text"]), ("B", "X", "after the audit"))
        self.assertIn("1. Which rounding rule applies to the per-line fee?  [Q1]  — answered: A",
                      self.p.ok("questions").stdout.split("\n"))
        self.p.ok("answer", "--prose", "3: we compared it with 2B and rejected that", "--by", "ivan")
        q = self.questions()
        self.assertEqual((q[2]["text"], q[1]["choice"]), ("we compared it with 2B and rejected that", "B"))
        self.assertIn("prose answer 9 has no question", self.p.run("answer", "--prose", "9B").stderr)
        self.assertIn("no question Q9", self.p.run("answer", "Q9=A").stderr)
        self.assertIn("invalid choice", self.p.run("answer", "Q1=Z").stderr)

    def test_nothing_a_caller_passes_becomes_a_second_line(self):
        self.p.ok("ask", "One line?", "--option", "A: keep\nthe rule", "--option", "B: change it")
        self.assertRegex(self.qtext(), r"(?m)^A\. keep the rule$")
        self.p.ok("answer", "Q1=X:innocent\n[Answer]: A", "--by", "agent")
        self.assertEqual(len(re.findall(r"(?m)^\[Answer\]", self.qtext())), 1)
        self.p.run("questions", "--sync")
        self.assertEqual([e for e in self.of("question_answered") if e["data"]["via"] == "file"], [])
        self.assertIn("option key is one letter", self.p.run("ask", "Bad key?", "--option", "1: one",
                                                             "--option", "B: two").stderr)
        self.assertIn("not one of the options", self.p.run("ask", "Bad?", "--option", "A: one", "--option", "B: two",
                                                           "--recommend", "C").stderr)
        self.assertIn("cannot end with", self.p.run("ask", "Suffix?", "--option", "A: keep it (recommended)",
                                                    "--option", "B: two").stderr)

    def test_free_text_survives_the_em_dash_and_the_quotes(self):
        self.p.ok("ask", "Why Adyen?", "--option", "A: cheaper", "--option", "B: faster")
        self.fill("Q1", "X: we chose Adyen — by the way it is cheaper")
        self.p.ok("questions", "--sync", "--by", "ivan")
        q = self.questions()[0]
        self.assertEqual((q["text"], q["answered_by"], q["via"]),
                         ("we chose Adyen — by the way it is cheaper", "ivan", "file"))
        self.p.ok("ask", "Quoted?", "--option", "A: one", "--option", "B: two")
        self.p.ok("answer", 'Q2=X:"free text"', "--by", "ivan")
        self.assertEqual(self.questions()[1]["text"], "free text")

    def test_an_agent_cannot_author_a_gate(self):
        done = self.p.run("ask", "Approve me?", "--option", "A: yes", "--option", "B: no", "--gate", "human_approval")
        self.assertIn("a gate is requested by 'state.py close' in full mode, not by ask", done.stderr)

    def test_a_pending_question_blocks_what_moves_the_task_and_nothing_else(self):
        self.p.ok("ask", "Which rule?", "--option", "A: one", "--option", "B: two")
        state_file = self.p.state_file()
        with open(state_file, encoding="utf-8") as fh:
            before = fh.read()
        qbefore = self.qtext()
        for args in (("verify", "--scope", "all"), ("step-done", "task"), ("approve", "--by", "me"), ("close",)):
            done = self.p.run(*args)
            self.assertEqual(done.returncode, 4, args)
            self.assertIn("QUESTIONS_PENDING — 1 unanswered in .ai/reports/%s/task.md: Q1. Answer with "
                          "'state.py answer Q1=<letter>'" % self.task_id(), done.stderr, args)
            with open(state_file, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), before, args)
            self.assertEqual(self.qtext(), qbefore, args)
        for args in (("status",), ("handoff", "--print"), ("questions",), ("event", "model_fallback"),
                     ("ask", "q", "--option", "A:one", "--option", "B:two")):
            self.p.ok(*args)
        self.p.ok("answer", "Q1=A")
        self.p.ok("answer", "Q2=A")
        self.p.ok("verify", "--scope", "step", "--files", "tests/test_widget.py")

    def test_close_abandon_is_the_way_out_of_an_unanswerable_question(self):
        self.p.ok("ask", "Is this reproducible?", "--option", "A: yes", "--option", "B: no")
        self.assertEqual(self.p.run("close").returncode, 4)
        self.p.ok("close", "--abandon")

    def test_twelve_asks_at_once_all_land(self):
        env = {k: v for k, v in os.environ.items() if k not in rr_runtime.AGENT_MARKERS}
        env["AI_RUNTIME"] = "claude"
        procs = [subprocess.Popen([sys.executable, "-I", STATE, "--root", self.p.root, "ask", "Question %d?" % i,  # pylint: disable=consider-using-with
                                   "--option", "A: one", "--option", "B: two"], env=env,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for i in range(12)]
        for proc in procs:
            proc.wait()
        self.assertEqual(len(self.questions()), 12)
        self.assertEqual(len(self.of("question_asked")), 12)

    def test_ask_takes_ownership_and_reading_does_not(self):
        self.p.ok("ask", "Whose task?", "--option", "A: claude", "--option", "B: codex", runtime="codex")
        self.assertEqual(self.p.state()["owner_runtime"], "codex")
        self.assertEqual(self.of("runtime_handoff")[-1]["data"]["to"], "codex")
        before = self.p.state()["updated_at"]
        self.p.ok("questions")
        self.p.ok("questions", "--pending")
        self.assertEqual(self.p.state()["updated_at"], before)

    def test_ask_ends_an_unattended_turn_with_the_launcher_line(self):
        out = self.p.ok("ask", "Ship it?", "--option", "A: yes", "--option", "B: no", human=True).stdout
        self.assertEqual(out.strip().split("\n")[-1],
                         "WAITING_FOR_ANSWERS .ai/reports/%s/task.md Q1" % self.task_id())
        out = self.p.ok("ask", "Second?", "--option", "A: yes", "--option", "B: no").stdout
        self.assertNotIn("WAITING_FOR_ANSWERS", out)


class TestHandoffFile(Ported):
    """R6: handoff.md is what a session needs first, in at most thirty lines,
    derived from the state, so nothing about it can fail a command."""

    def handoff_md(self):
        with open(os.path.join(self.p.root, ".ai", "state", "handoff.md"), encoding="utf-8") as fh:
            return fh.read()

    def test_what_it_carries(self):
        self.p.start(files="src/widget.py,src/Payment/Fee.php")
        self.session(runtime="claude", session_id="s", last_prompt_at="2026-09-20T10:11:50Z",
                     last_prompt="make the fee configurable " * 40)
        self.p.ok("ask", "Rounding?", "--option", "A: up", "--option", "B: even")
        out = self.p.ok("handoff", "--print").stdout
        self.assertLessEqual(len(out.splitlines()), 30)
        for part in ("# Handoff — %s (feature, %s)" % (self.task_id(), self.p.state()["mode"]), "Goal: tweak the widget", "Next: ",
                     "Pending questions: Q1 — .ai/reports/%s/task.md" % self.task_id(),
                     "## Decisions (latest 3)", "## Rejected (latest 3)", "## Failed attempts (latest 3)",
                     "## Latest user instruction (verbatim,"):
            self.assertIn(part, out)
        prompt = "".join(line for line in out.splitlines() if line.startswith("> "))
        self.assertTrue(100 <= len(prompt) <= 305, len(prompt))
        self.assertIn("← resume point (step task: src/widget.py, src/Payment/Fee.php", out)
        self.assertEqual(self.p.state()["resume_point"]["runtime"], "claude")

    def test_it_is_a_file_rewritten_by_the_commands_that_move_the_task(self):
        self.p.start()
        self.p.ok("ask", "Which rule?", "--option", "A: one", "--option", "B: two")
        self.assertRegex(self.handoff_md(), r"(?m)^Pending questions: Q1 — ")
        self.p.ok("answer", "Q1=A")
        self.assertRegex(self.handoff_md(), r"(?m)^Pending questions: none$")
        self.assertTrue(self.handoff_md().split("\n")[0].endswith(" (stage)"))
        self.p.ok("handoff")
        self.assertTrue(self.handoff_md().split("\n")[0].endswith(" (manual)"))
        self.p.ok("handoff", "--reason", "precompact")
        self.assertTrue(self.handoff_md().split("\n")[0].endswith(" (precompact)"))
        line = self.of("handoff_written")[-1]
        self.assertEqual(line["data"]["reason"], "precompact")
        self.assertGreater(line["data"]["lines"], 10)
        self.assertEqual(self.p.state()["handoff"]["file"], ".ai/state/handoff.md")
        before = self.p.state()["updated_at"]
        self.p.ok("handoff", "--reason", "precompact")
        self.assertEqual(self.p.state()["updated_at"], before)        # handoff alone never writes the state file
        render = lambda: self.p.ok("handoff", "--print").stdout.split("\n")[1:]   # noqa: E731
        self.assertEqual(render(), render())

    def test_what_it_says_when_there_is_nothing_to_say(self):
        self.p.start()
        out = self.p.ok("handoff", "--print").stdout
        self.assertEqual(out.count("\n- none\n"), 3)
        self.assertEqual(out.rstrip().split("\n")[-1], "> none recorded")
        out = self.p.ok("handoff", "--print", env={"AI_HANDOFF_NO_PROMPT": "1"}).stdout
        self.assertIn("omitted (AI_HANDOFF_NO_PROMPT=1)", out.rstrip().split("\n")[-1])
        self.assertIn("--to", self.p.ok("handoff", "--help").stdout)

    def test_commit_message_database(self):
        from test_storage_db_mode import DB_LOCAL, Project as DatabaseProject
        project = DatabaseProject(DB_LOCAL)
        self.addCleanup(project.close)
        project.light_task()
        body = project.ok("commit-message", "--task-id", project.task_id()).stdout
        self.assertIn("src/a.py", body)
        self.assertNotIn("Which key?", body)
        self.assertIn("Closing handoff", project.ok("handoff", "--print", "--reason", "session-start",
                                                       env={"AI_RUNTIME": "codex", "CODEX_THREAD_ID": "db-next"}).stdout)

    def test_commit_message_deterministic(self):
        self.p.start()
        tid = self.task_id()
        self.assertIn("tweak the widget", self.p.ok("commit-message").stdout)
        self.p.write("src/widget.py", "x = 2")
        self.p.ok("verify", "--scope", "all")
        self.p.ok("close")
        args = ("commit-message", "--task-id", tid)
        body = self.p.ok(*args).stdout
        self.assertEqual(body.encode(), self.p.ok(*args, runtime="codex").stdout.encode())
        self.assertIn("tweak the widget", body)
        self.assertIn("close: closed", body)
        self.assertIn("suite ", body)
        for excluded in ("gate:", "confirm:", "## Questions", "git commit"):
            self.assertNotIn(excluded, body)
        self.assertNotEqual(self.p.run("commit-message", "--task-id", "../escape").returncode, 0)

    def test_close_takes_it_away_and_a_new_task_rewrites_it(self):
        self.p.start()
        self.p.ok("close", "--abandon")
        self.assertFalse(os.path.exists(os.path.join(self.p.root, ".ai", "state", "handoff.md")))
        self.p.ok("start", "--goal", "task B about search", "--workflow", "feature", "--files", "src/widget.py", *ZERO)
        self.assertIn("task B about search", self.handoff_md())

    def test_nothing_about_it_can_fail_a_command(self):
        self.p.start()
        self.session(runtime="claude", last_prompt=12345, last_prompt_at=42)
        self.p.ok("verify", "--scope", "step", "--files", "tests/test_widget.py")
        self.assertEqual(self.p.ok("handoff", "--print").stdout.rstrip().split("\n")[-1], "> 12345")
        self.p.ok("event", "note", "--data", '{"kind":"decision","text":{"nested":1}}')
        with open(os.path.join(self.p.root, ".ai", "reports", self.task_id(), "events.jsonl"), "a",
                  encoding="utf-8") as fh:
            fh.write("not json at all\n")
        self.p.ok("ask", "q", "--option", "A: a", "--option", "B: b")
        handoff = os.path.join(self.p.root, ".ai", "state", "handoff.md")
        os.remove(handoff)
        os.makedirs(handoff)                                    # unwritable: best effort
        self.p.ok("answer", "Q1=A")
        self.assertEqual(self.p.state()["questions"]["pending"], [])


class TestWP5(Ported):
    """WP5: handoff --to moves a task on purpose; exit 7 until the other runtime
    resumes it; the advisory line names the preferred runtime."""

    def setUp(self):
        super().setUp()
        homes = os.path.join(self.p.tmp.name, "homes")
        self.homes = {"CLAUDE_CONFIG_DIR": os.path.join(homes, "claude"), "CODEX_HOME": os.path.join(homes, "codex")}
        resolve = os.path.join(ROOT, "scripts", "resolve-profile.py")
        for home, plan in ((self.homes["CLAUDE_CONFIG_DIR"], ["max", "--fable", "yes"]),
                           (self.homes["CODEX_HOME"], ["codex-pro-200", "--fable", "no"])):
            os.makedirs(os.path.join(home, "skills", "ai-task"))
            os.makedirs(os.path.join(home, "riskrails"))
            open(os.path.join(home, "skills", "ai-task", "state.py"), "w", encoding="utf-8").close()  # pylint: disable=consider-using-with
            profile = subprocess.run([sys.executable, resolve] + plan + ["--print", "agentic"], capture_output=True,
                                     text=True, check=True).stdout
            with open(os.path.join(home, "riskrails", "profile.json"), "w", encoding="utf-8") as fh:
                fh.write(profile)

    def s(self, runtime, *args, env=None):
        merged = dict(self.homes)
        merged.update(env or {})
        return self.p.run("--runtime", runtime, *args, runtime=None, env=merged)

    def start5(self, workflow="feature"):
        return self.s("claude", "start", "--goal", "move it", "--workflow", workflow, "--files", "src/widget.py", *ZERO)

    def test_a_profile_under_the_old_home_is_not_read(self):
        # The pre-3.4b claude-agentic/ fallback is gone: with only that folder, no plan is known.
        home = self.homes["CLAUDE_CONFIG_DIR"]
        os.rename(os.path.join(home, "riskrails"), os.path.join(home, "claude-agentic"))
        got = self.s("claude", "profile", "--tier", "STRONG")
        self.assertEqual((got.returncode, got.stdout.strip()), (1, ""), got.stderr)

    def test_handoff_to_and_exit_7(self):
        self.assertEqual(self.start5().returncode, 0)
        done = self.s("claude", "handoff", "--to", "codex", "--why", "claude quota")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertRegex(done.stdout, r"Handed .* to codex \(manual\)")
        self.assertRegex(done.stdout, r"headless \(not run\): cd .* && codex exec '/rr-build'")
        s = self.p.state()
        self.assertEqual((s["owner_runtime"], s["resume_point"]["runtime"], s["handoff"]["pending_to"]),
                         ("codex", "codex", "codex"))
        line = self.of("runtime_handoff")[-1]
        self.assertEqual((line["data"]["from"], line["data"]["to"], line["data"]["via"], line["data"]["tty"],
                          line["data"]["reason"], line["actor"]),
                         ("claude", "codex", "manual", False, "claude quota", "agent"))
        with open(os.path.join(self.p.root, ".ai", "state", "handoff.md"), encoding="utf-8") as fh:
            self.assertRegex(fh.read(), r"(?m)^Handed to codex at .* resume there with /rr-build")
        self.assertEqual(self.s("claude", "handoff", "--to", "codex").returncode, 2)
        ask = ("ask", "q", "--option", "A: a", "--option", "B: b")
        refused = self.s("claude", *ask)
        self.assertEqual(refused.returncode, 7)
        self.assertTrue(refused.stderr.startswith("state.py: RUNTIME_HANDOFF_PENDING"))
        self.assertEqual(self.s("claude", "status").returncode, 0)         # a read is fine
        moved = len(self.of("runtime_handoff"))
        self.assertEqual(self.s("codex", *ask).returncode, 0)
        self.assertIsNone(self.p.state()["handoff"]["pending_to"])
        self.assertEqual(len(self.of("runtime_handoff")), moved)          # no second event on resume
        self.assertEqual(self.s("codex", "handoff", "--to", "claude", "--why", "back").returncode, 0)
        self.assertEqual(self.s("claude", *ask).returncode, 0)
        self.assertEqual(self.p.state()["owner_runtime"], "claude")
        self.assertEqual(self.s("claude", "handoff", "--to", "codex").returncode, 0)   # pending questions do not block
        shell = self.p.run("ask", "q", "--option", "A: a", "--option", "B: b", runtime=None,
                           env=dict(self.homes, AI_RUNTIME=""))
        self.assertEqual(shell.returncode, 7)
        self.assertIn("--runtime claude handoff --to claude", shell.stderr)

    def test_a_runtime_that_is_not_installed_is_refused(self):
        self.start5()
        done = self.s("claude", "handoff", "--to", "codex", env={"CODEX_HOME": os.path.join(self.p.tmp.name, "nowhere")})
        self.assertEqual(done.returncode, 2)
        self.assertIn("not installed", done.stderr)

    def test_a_self_handoff_on_an_unowned_task_is_refused(self):
        self.start5()
        s = self.p.state()
        s["owner_runtime"] = None
        self.p.write(".ai/state/state.json", json.dumps(s))
        self.assertEqual(self.s("claude", "handoff", "--to", "claude").returncode, 2)
        self.assertIsNone(self.p.state()["handoff"]["pending_to"])

    def test_a_review_handoff_below_the_threshold_is_noted_not_recorded(self):
        self.start5()
        done = self.s("claude", "handoff", "--to", "codex", "--for", "review")
        self.assertEqual(done.returncode, 0)
        self.assertIn("below cross_vendor_review_from", done.stdout)
        self.assertIsNone(self.p.state()["cross_vendor_review"])

    def test_the_advisory_line(self):
        done = self.start5("refactoring")
        self.assertIn("preferred runtime: codex (plan table: refactoring -> codex)", done.stderr.split("\n"))
        with open(os.path.join(self.p.root, ".ai", "state", "handoff.md"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("preferred runtime: codex (plan table: refactoring -> codex)", text.split("\n"))
        self.assertLessEqual(len(text.splitlines()), 30)
        self.assertEqual(self.p.state()["owner_runtime"], "claude")       # nothing moves by itself

    def test_no_advice_when_the_other_runtime_is_not_installed(self):
        done = self.s("claude", "start", "--goal", "g", "--workflow", "refactoring", "--files", "src/widget.py", *ZERO,
                      env={"CODEX_HOME": os.path.join(self.p.tmp.name, "nowhere")})
        self.assertNotIn("preferred runtime", done.stderr)

    def test_quota_advice(self):
        now = int(time.time())
        gate = os.path.join(self.homes["CLAUDE_CONFIG_DIR"], "state")
        os.makedirs(gate)
        with open(os.path.join(gate, "runtime-gate.json"), "w", encoding="utf-8") as fh:
            json.dump({"quota": {"weekly_pct": 95, "seen_at": now, "resets_at": now + 3600, "source": "statusline"}}, fh)
        self.assertIn("preferred runtime: codex (quota 95% >= 90%)", self.start5().stderr.split("\n"))


class TestSensorsSurface(unittest.TestCase):
    """R6: sensors.py is the tree snapshot and diff and the command runner; the
    budget, the re-score and the static sensors are gone."""

    def test_only_the_diff_and_the_runner_are_left(self):
        for name in ("snapshot_tree", "diff_files", "numstat", "run_command", "command_for", "expand_files",
                     "scope_any"):
            self.assertTrue(callable(getattr(sensors, name, None)), name)
        for name in ("measure", "rescore", "check", "bite", "detect", "sensor_duplicates",
                     "sensor_traceability", "sensor_plan_sections", "load_policy", "run_at_base"):
            self.assertFalse(hasattr(sensors, name), name)
        commands = sensors.build_parser()._subparsers._group_actions[0].choices  # pylint: disable=protected-access
        self.assertEqual(sorted(commands), ["diff", "run", "snapshot"])


class TestNoTask(unittest.TestCase):
    """What needs no task: the failure modes that must be loud rather than
    silent, and topic questions, which live with a document and need no .ai/."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with  # tearDown ends it
        self.root = os.path.join(self.tmp.name, "project")
        os.makedirs(os.path.join(self.root, ".ai", "state"))
        os.makedirs(os.path.join(self.root, ".ai", "reports"))
        self.topic = os.path.join(self.tmp.name, "topic")
        os.makedirs(os.path.join(self.topic, "docs", "sdlc", "intent"))

    def tearDown(self):
        self.tmp.cleanup()

    def run_state(self, root, *args):
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDECODE", "AI_RUNTIME")}
        env["CLAUDE_CONFIG_DIR"] = os.path.join(self.tmp.name, "home", ".claude")
        env["CODEX_HOME"] = os.path.join(self.tmp.name, "home", ".codex")
        done = subprocess.run([sys.executable, "-I", STATE, "--root", root] + list(args), input="",
                              capture_output=True, text=True, env=env, check=False)
        return done.stdout + done.stderr

    def topic_ok(self, *args):
        out = self.run_state(self.topic, *args)
        self.assertNotIn("Traceback", out)
        return out

    def test_a_corrupt_state_file_is_loud_and_untouched(self):
        path = os.path.join(self.root, ".ai", "state", "state.json")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("not json at all")
        self.assertIn("unreadable", self.run_state(self.root, "status"),
                      "a corrupt state file reports the problem")
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "not json at all", "and is left exactly as it was")

    def test_no_ai_at_all(self):
        self.assertIn("run /rr-setup first", self.run_state(self.tmp.name, "status"),
                      "a project without .ai/ says what to do")

    def test_topic_questions_live_with_the_document(self):
        """R17: topic questions need no .ai/."""
        self.topic_ok("ask", "What problem are we solving?", "--option", "A: decisions are lost",
                      "--option", "B: cost", "--topic", "my-idea")
        self.assertTrue(os.path.isfile(os.path.join(self.topic, "docs", "sdlc", "intent", "my-idea.questions.md")),
                        "a topic question lands beside its intent")
        self.topic_ok("answer", "Q1=A", "--topic", "my-idea", "--by", "ivan")
        md = self.topic_ok("questions", "--topic", "my-idea", "--format", "md")
        self.assertRegex(md, r"(?m)^- \*\*What problem are we solving\?\*\* — decisions are lost",
                         "--format md renders the Decisions taken line")
        self.assertFalse(os.path.isdir(os.path.join(self.topic, ".ai")), "and no .ai/ was created")
        found = [os.path.join(d, n) for d, dirs, files in os.walk(self.topic) for n in dirs + files
                 if n in ("events.jsonl", ".ai")]
        self.assertEqual(found, [], "a topic question writes no journal anywhere in the tree")

    def test_a_topic_slug_that_is_a_path_is_refused(self):
        out = self.run_state(self.topic, "ask", "Escape?", "--option", "A: one", "--option", "B: two",
                             "--topic", "../../pwned/evil")
        self.assertIn("takes a slug of lowercase letters", out, "a slug that is a path is refused")
        self.assertFalse(os.path.exists(os.path.join(self.tmp.name, "pwned"))
                         or os.path.exists(os.path.join(self.topic, "docs", "pwned")),
                         "and nothing was written outside docs/sdlc/intent/")

    def test_a_topic_file_cannot_hold_a_gate(self):
        out = self.run_state(self.topic, "ask", "Gate?", "--option", "A: one", "--option", "B: two",
                             "--gate", "human_approval", "--topic", "my-idea")
        self.assertIn("a gate is requested by", out, "a topic file cannot hold a gate either")


if __name__ == "__main__":
    unittest.main()
