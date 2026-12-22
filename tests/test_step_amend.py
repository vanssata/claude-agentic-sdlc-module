#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
R11: `state.py start --amend --step <id>` widens one step not yet done.

Every refusal exits 1 and leaves state.json, events.jsonl and task.md byte-identical.
"""
import json
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_ai_task_state import ZERO, Project  # noqa: E402  pylint: disable=wrong-import-position
from rr_state import task as rr_task  # noqa: E402  pylint: disable=wrong-import-position

FILES = "src/a.py,src/b.py,src/c.py,src/d.py"
PLAN = [{"id": "s1", "files": ["src/a.py"], "tests": ["tests/test_widget.py"]},
        {"id": "s2", "files": ["src/b.py"], "tests": [], "after": []},
        {"id": "s3", "files": ["src/c.py"], "tests": [], "after": ["s1", "s2"]}]


class TestStepAmend(unittest.TestCase):
    def setUp(self):
        self.p = Project(files={"src/a.py": "a\n", "src/b.py": "b\n", "src/c.py": "c\n", "src/d.py": "d\n",
                                "src/e.py": "e\n"})
        self.plan_path = os.path.join(self.p.tmp.name, "plan.json")

    def tearDown(self):
        self.p.close()

    def begin(self, plan=None, *extra, files=FILES):
        with open(self.plan_path, "w", encoding="utf-8") as fh:
            json.dump(PLAN if plan is None else plan, fh)
        return self.p.ok("start", "--goal", "g", "--workflow", "feature", "--files", files,
                         "--plan-file", self.plan_path, *ZERO, *extra)

    def task_id(self):
        return self.p.state()["task_id"]

    def snapshot(self):
        out = []
        tid = self.task_id()
        for path in (self.p.state_file(),
                     os.path.join(self.p.root, ".ai", "reports", tid, "events.jsonl"),
                     os.path.join(self.p.root, ".ai", "reports", tid, "task.md")):
            with open(path, "rb") as fh:
                out.append(fh.read())
        return out

    def step(self, step_id):
        return next(s for s in self.p.state()["steps"] if s["id"] == step_id)

    def refused(self, text, *args):
        before = self.snapshot()
        done = self.p.run(*args)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("state.py: " + text, done.stderr)
        self.assertEqual(self.snapshot(), before)

    def amend(self, *args):
        return self.p.run("start", "--amend", *args)

    def test_success_appends_and_journals(self):
        self.begin()
        done = self.p.ok("start", "--amend", "--step", "s2", "--files", "+src/e.py,+src/b.py",
                         "--tests", "+tests/test_e.py", "--after", "+s1", "--why", "s2 needs e")
        n = len(self.p.state()["approved_plan"]["steps"][0]["allowed_files"])
        self.assertEqual(done.stdout.strip(),
                         "step s2 amended: +files src/e.py · +tests tests/test_e.py · +after s1 (%d files in scope)" % n)
        s = self.p.state()
        step = self.step("s2")
        self.assertEqual((step["files"], step["tests"], step["after"]),
                         (["src/b.py", "src/e.py"], ["tests/test_e.py"], ["s1"]))
        self.assertEqual(step["status"], "pending")
        allowed = s["approved_plan"]["steps"][0]["allowed_files"]
        self.assertIn("src/e.py", allowed)
        self.assertIn("tests/test_e.py", allowed)
        data = [e for e in self.p.events(s["task_id"]) if e["event"] == "scope_change"][0]
        self.assertEqual(data["actor"], "agent")
        self.assertEqual(data["detail"], "s2: +files src/e.py · +tests tests/test_e.py · +after s1 — s2 needs e")
        self.assertEqual(data["data"], {"kind": "other", "added": ["src/e.py", "tests/test_e.py"], "why": "s2 needs e", "step": "s2",
                                        "files": ["src/e.py"], "tests": ["tests/test_e.py"], "after": ["s1"],
                                        "implied": []})
        self.assertEqual(s["amendments"][0]["step"], "s2")
        line = [ln for ln in self.p.task_md(s["task_id"]).split("\n") if ln.startswith("amended ")]
        self.assertEqual(len(line), 1)
        self.assertRegex(line[0], r"^amended \S+ step s2: \+files src/e\.py · \+tests tests/test_e\.py "
                                  r"· \+after s1 — s2 needs e$")

    def test_ready_follows_new_edge(self):
        self.begin()
        self.assertEqual(self.p.ok("steps", "--ready").stdout.split(), ["s1", "s2"])
        self.p.ok("start", "--amend", "--step", "s2", "--after", "+s1", "--why", "s2 reads what s1 writes")
        self.assertEqual(self.p.ok("steps", "--ready").stdout.split(), ["s1"])

    def test_batch_implied_edge_is_printed(self):
        self.begin([{"id": "s1", "files": ["src/a.py"]}, {"id": "s2", "files": ["src/b.py"]},
                    {"id": "s3", "files": ["src/c.py"]}], "--batch", "--by", "ivan")
        done = self.p.ok("start", "--amend", "--step", "s2", "--files", "+src/a.py", "--why", "shares a")
        self.assertIn("ordered: s2 after s1 (shares src/a.py)", done.stdout)
        self.assertEqual(self.step("s2")["after"], ["s1"])
        data = [e for e in self.p.events(self.task_id()) if e["event"] == "scope_change"][0]["data"]
        self.assertEqual(data["implied"], [["s2", "s1", "src/a.py"]])
        self.assertEqual(self.step("s3")["after"], [])             # a pair without the amended step is left alone
        # the earlier step amended: the later one is put after it
        done = self.p.ok("start", "--amend", "--step", "s1", "--files", "+src/c.py", "--why", "shares c")
        self.assertIn("ordered: s3 after s1 (shares src/c.py)", done.stdout)
        self.assertEqual(self.step("s3")["after"], ["s1"])

    def test_implied_edge_outside_batch(self):
        self.begin()
        done = self.p.ok("start", "--amend", "--step", "s2", "--files", "+src/a.py", "--why", "shares a")
        self.assertIn("ordered: s2 after s1", done.stdout)
        self.assertEqual(self.step("s2")["after"], ["s1"])

    def test_implied_edges_skip_done_steps(self):
        self.begin([{"id": "s1", "files": ["src/a.py"]}, {"id": "s2", "files": ["src/b.py"]}], "--batch", "--by", "ivan")
        self.p.ok("step-done", "s1")
        done = self.p.ok("start", "--amend", "--step", "s2", "--files", "+src/a.py", "--why", "w")
        self.assertNotIn("ordered:", done.stdout)
        self.assertEqual(self.step("s1")["after"], [])

    def test_refusals_leave_three_files_alone(self):
        self.begin()
        self.p.ok("step-done", "s1")
        cases = (
            (["--step", "s99", "--files", "+x", "--why", "w"], "no step s99 (have: s1, s2, s3)"),
            (["--step", "s1", "--files", "+x", "--why", "w"],
             "step s1 is done: a done step is not amended. Amend a step not yet done, or widen the task with "
             "'state.py start --amend --files \"+a\" --why \"…\"'"),
            (["--step", "s2", "--after", "+s3", "--why", "w"], "the steps' after form a cycle: "),
            (["--step", "s2", "--after", "+s2", "--why", "w"], "step s2 lists itself in after"),
            (["--step", "s2", "--after", "+s99", "--why", "w"],
             "step s2 is after s99, which is not a step (have: s1, s2, s3)"),
            (["--step", "s2", "--files=-src/b.py", "--why", "w"],
             "start --amend only adds: \"-src/b.py\" would remove — nothing on a step is ever removed"),
            (["--step", "s2", "--tests=-t", "--why", "w"],
             "start --amend only adds: \"-t\" would remove — nothing on a step is ever removed"),
            (["--step", "s2", "--after=-s1", "--why", "w"],
             "start --amend only adds: \"-s1\" would remove — nothing on a step is ever removed"),
            (["--step", "s2", "--files", "+x"],
             "--amend --step s2 needs --files, --tests or --after (\"+a,+b\"), and --why "
             "\"<why the step needs them>\""),
            (["--step", "s2", "--why", "w"],
             "--amend --step s2 needs --files, --tests or --after (\"+a,+b\"), and --why "
             "\"<why the step needs them>\""),
            (["--after", "+s1", "--why", "w"], "--after needs --step <id>: an after edge belongs to one step"),
        )
        for args, text in cases:
            with self.subTest(args=args):
                self.refused(text, "start", "--amend", *args)
        self.refused("--step and --after belong to 'start --amend --step <id>': they widen one step of the task "
                     "in flight", "start", "--step", "s2", "--files", "+x", "--why", "w")
        self.refused("--step and --after belong to 'start --amend --step <id>': they widen one step of the task "
                     "in flight", "start", "--after", "+s1", "--goal", "g")

    def test_cycle_through_an_implied_edge(self):
        self.begin([{"id": "s1", "files": ["src/a.py"], "after": ["s2"]}, {"id": "s2", "files": ["src/b.py"]}],
                   "--batch", "--by", "ivan")
        self.refused("the steps' after form a cycle: s1 -> s2 -> s1 (s2 after s1 is implied: they share src/a.py",
                     "start", "--amend", "--step", "s2", "--files", "+src/a.py", "--why", "w")

    def test_cycle_in_a_chained_task_names_the_waiting_rule(self):
        plan = [{"id": "s1", "files": ["src/a.py"], "after": ["s2"]}, {"id": "s2", "files": ["src/b.py"]}]
        with open(self.plan_path, "w", encoding="utf-8") as fh:
            json.dump(plan, fh)
        done = self.p.run("start", "--goal", "g", "--workflow", "feature", "--files", FILES,
                          "--plan-file", self.plan_path, *ZERO)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("the steps' after form a cycle: s1 -> s2 -> s1 (a step without after waits for the one "
                      "before it: write \"after\": [] or the real dependency)", done.stderr)
        self.assertFalse(self.p.in_flight())
        plan[1]["after"] = ["s1"]
        with open(self.plan_path, "w", encoding="utf-8") as fh:
            json.dump(plan, fh)
        done = self.p.run("start", "--goal", "g", "--workflow", "feature", "--files", FILES,
                          "--plan-file", self.plan_path, *ZERO, "--batch", "--by", "ivan")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("the steps' after form a cycle: s1 -> s2 -> s1", done.stderr)
        self.assertNotIn("waits for the one before it", done.stderr)

    def test_amend_cycle_in_a_chained_task_names_the_waiting_rule(self):
        self.begin([{"id": "s1", "files": ["src/a.py"]}, {"id": "s2", "files": ["src/b.py"]}])
        self.refused("the steps' after form a cycle: s1 -> s2 -> s1 (a step without after waits for the one "
                     "before it: write \"after\": [] or the real dependency)",
                     "start", "--amend", "--step", "s1", "--after", "+s2", "--why", "w")

    def test_start_amend_refuses_choice_and_from_topic(self):
        self.begin()
        way = "set a choice with 'state.py choice set <kind>=<value> --by <name> --why <text>'"
        for extra in (["--choice", "mode=light"], ["--from-topic", "t"]):
            for amend in (["--files", "+src/e.py"], ["--step", "s2", "--files", "+src/e.py"]):
                with self.subTest(extra=extra, amend=amend):
                    self.refused("%s belongs to the start of a task: --amend only widens the task in flight; "
                                 "%s" % (extra[0], way), "start", "--amend", *amend, "--why", "w", *extra)

    def test_order_shared_files_is_not_exponential(self):
        def plan(n):
            return [{"id": "s%d" % i, "files": ["own%d.py" % i, "common.py"], "tests": [], "after": []}
                    for i in range(1, n + 1)]
        small = plan(6)
        rr_task.order_shared_files(small, True)
        self.assertEqual([s["after"] for s in small],
                         [[], ["s1"], ["s1", "s2"], ["s1", "s2", "s3"], ["s1", "s2", "s3", "s4"],
                          ["s1", "s2", "s3", "s4", "s5"]])
        big = plan(24)
        began = time.monotonic()
        rr_task.order_shared_files(big, True)
        self.assertLess(time.monotonic() - began, 1.0)
        self.assertEqual(big[23]["after"], ["s%d" % i for i in range(1, 24)])

    def test_task_without_steps(self):
        self.p.start()
        self.refused("task %s has no steps: widen it with 'state.py start --amend --files \"+a\" --why \"…\"'"
                     % self.task_id(), "start", "--amend", "--step", "s1", "--files", "+x", "--why", "w")

    def test_rerun_is_unchanged_and_writes_nothing(self):
        self.begin()
        self.p.ok("start", "--amend", "--step", "s2", "--files", "+src/e.py", "--after", "+s1", "--why", "w")
        before = self.snapshot()
        done = self.p.ok("start", "--amend", "--step", "s2", "--files", "+src/e.py", "--after", "+s1", "--why", "w")
        self.assertEqual(done.stdout.strip(), "step s2 unchanged: src/e.py, after s1 already there")
        self.assertEqual(self.snapshot(), before)

    def test_in_progress_step_keeps_status_and_gets_a_note(self):
        self.begin()
        self.assertEqual(self.step("s1")["status"], "in_progress")
        before = self.step("s1")["tree_before"]
        done = self.p.ok("start", "--amend", "--step", "s1", "--after", "+s2", "--why", "w")
        self.assertIn("note: s1 is in progress and now waits for s2, which is not done: 'steps --ready' leaves it "
                      "out until s2 is done", done.stdout)
        self.assertEqual((self.step("s1")["status"], self.step("s1")["tree_before"]), ("in_progress", before))
        self.assertEqual(self.p.ok("steps", "--ready").stdout.split(), ["s2"])

    def test_file_form_is_unchanged(self):
        self.begin()
        done = self.p.ok("start", "--amend", "--files", "+src/e.py", "--why", "w")
        self.assertIn("scope amended: +src/e.py", done.stdout)
        data = [e for e in self.p.events(self.task_id()) if e["event"] == "scope_change"][0]["data"]
        self.assertEqual(data, {"kind": "other", "added": ["src/e.py"], "why": "w"})
        self.assertRegex(self.p.task_md(self.task_id()), r"(?m)^amended \S+: \+src/e\.py — w$")

    def test_success_and_different_cause_break_the_failure_sequence(self):
        self.p.write(".ai/policies/workers.json", '{"version":1,"adaptive":"on"}')
        self.begin()
        self.p.write(".ai/policies/verification.md", "step_test_command: python3 {files}\n")
        self.p.write("tests/test_widget.py", "import unittest\nclass Widget(unittest.TestCase):\n"
                     "    def test_widget(self): self.fail('regression')\nunittest.main()\n")
        verify = ("verify", "--scope", "step", "--step", "s1", "--files", "tests/test_widget.py")
        self.p.ok(*verify, "--expect", "fail")
        self.assertNotEqual(self.p.run("steps", "--diagnose", "s1", "--run", "1", "--cause", "x").returncode, 0)
        self.assertEqual(self.p.run(*verify).returncode, 1)
        self.p.ok("steps", "--diagnose", "s1", "--run", "2", "--cause", "x")
        self.p.write("tests/test_widget.py", "pass\n")
        self.p.ok(*verify)
        self.p.write(".ai/policies/verification.md", "step_test_command: python3 {files}\n")
        self.p.write("tests/test_widget.py", "import unittest\nclass Widget(unittest.TestCase):\n"
                     "    def test_widget(self): self.fail('regression')\nunittest.main()\n")
        self.assertEqual(self.p.run(*verify).returncode, 1)
        self.p.ok("steps", "--diagnose", "s1", "--run", "4", "--cause", "x")
        self.assertFalse(self.p.state().get("planner_request"))
        self.assertEqual(self.p.run(*verify).returncode, 1)
        self.p.ok("steps", "--diagnose", "s1", "--run", "5", "--cause", "different")
        self.assertFalse(self.p.state().get("planner_request"))

    def test_premise_answer_and_amendment_resolution(self):
        self.p.write(".ai/policies/workers.json", '{"version":1,"adaptive":"on"}')
        self.begin()
        ask = ("ask", "Does this premise hold?", "--option", "A: yes", "--option", "B: no",
               "--context", "run evidence", "--premise-step", "s1")
        self.p.ok(*ask)
        self.assertEqual(self.p.state()["planner_request"]["question_id"], "Q1")
        self.p.ok("answer", "Q1=B", "--via", "prose")
        self.assertFalse(self.p.state().get("planner_request"))
        self.p.ok(*ask)
        self.p.ok("start", "--amend", "--step", "s2", "--files", "+src/e.py", "--why", "unrelated")
        self.assertTrue(self.p.state().get("planner_request"))
        self.p.ok("start", "--amend", "--step", "s1", "--files", "+src/e.py", "--why", "related")
        self.assertFalse(self.p.state().get("planner_request"))

        self.assertEqual(self.p.state()["questions"]["pending"], [])
        self.assertIn("Superseded", self.p.task_md(self.task_id()))
        self.p.ok(*ask)
        self.p.ok("ask", "Other?", "--option", "A: yes", "--option", "B: no")
        self.p.ok("start", "--amend", "--step", "s1", "--files", "+src/f.py", "--why", "related")
        self.assertEqual(self.p.state()["questions"]["pending"], ["Q4"])
        self.assertEqual(json.loads(self.p.ok("steps", "--json").stdout)["dispatch"]["reason"], "pending_choice")
        self.p.ok("answer", "Q4=A", "--via", "prose")
        self.p.ok("choice", "set", "workers=on", "--by", "tester", "--why", "test")
        self.assertNotEqual(json.loads(self.p.ok("steps", "--json").stdout)["dispatch"]["reason"], "pending_choice")

    def test_no_failing_check_is_not_regression_evidence(self):
        self.p.write(".ai/policies/workers.json", '{"version":1,"adaptive":"on"}')
        self.p.write(".ai/policies/verification.md", "step_test_command: python3 {files}\n")
        self.begin()
        for n, body in enumerate(("raise SystemExit(1)", "import missing_dependency_for_test"), 1):
            self.p.write("tests/test_widget.py", body)
            self.assertEqual(self.p.run("verify", "--scope", "step", "--step", "s1",
                                        "--files", "tests/test_widget.py").returncode, 1)
            self.assertNotEqual(self.p.run("steps", "--diagnose", "s1", "--run", str(n), "--cause", "x").returncode, 0)

    def test_infrastructure_exit_and_empty_declared_checks_are_rejected(self):
        self.p.write(".ai/policies/workers.json", '{"version":1,"adaptive":"on"}')
        self.p.write(".ai/policies/verification.md", "step_test_command: sh -c 'exit 2' {files}\n")
        self.begin()
        self.assertNotEqual(self.p.run("verify", "--scope", "step", "--step", "s2", "--files", "x").returncode, 0)
        self.assertNotEqual(self.p.run("verify", "--scope", "step", "--step", "s1", "--files", "tests/test_widget.py").returncode, 0)
        self.assertEqual(self.p.state()["verify"]["runs"][-1]["exit"], 2)
        self.assertNotEqual(self.p.run("steps", "--diagnose", "s1", "--run", "1", "--cause", "x").returncode, 0)

    def test_premise_answer_sync_resolves_request(self):
        self.p.write(".ai/policies/workers.json", '{"version":1,"adaptive":"on"}')
        self.begin()
        self.p.ok("ask", "Premise?", "--option", "A: yes", "--option", "B: no",
                  "--context", "evidence", "--premise-step", "s1")
        path = os.path.join(self.p.root, ".ai", "reports", self.task_id(), "task.md")
        with open(path, encoding="utf-8") as fh:
            contents = fh.read()
        with open(path, "w", encoding="utf-8") as fh:
            at = contents.rindex("[Answer]:")
            fh.write(contents[:at] + contents[at:].replace("[Answer]:", "[Answer]: B", 1))
        self.p.ok("questions", "--sync")
        self.assertFalse(self.p.state().get("planner_request"))

    def test_revision_tracks_only_scope_and_transitive_dependencies(self):
        state = {"steps": [dict(step) for step in PLAN]}
        before = rr_task.step_revision(state, "s3")
        state["steps"][0]["status"] = "done"
        self.assertEqual(before, rr_task.step_revision(state, "s3"))
        state["steps"][0]["files"] = ["src/changed.py"]
        self.assertNotEqual(before, rr_task.step_revision(state, "s3"))
        self.assertIsNone(rr_task.step_revision(state, "missing"))

    def test_diagnosis_replay_and_two_attempts_across_a_fix(self):
        self.p.write(".ai/policies/workers.json", '{"version":1,"adaptive":"on"}')
        self.begin()
        self.p.write(".ai/policies/verification.md", "step_test_command: python3 {files}\n")
        self.p.write("tests/test_widget.py", "import unittest\nclass Widget(unittest.TestCase):\n"
                     "    def test_widget(self): self.fail('regression')\nunittest.main()\n")
        args = ("verify", "--scope", "step", "--step", "s1", "--files", "tests/test_widget.py")
        self.assertEqual(self.p.run(*args).returncode, 1)
        self.p.ok("steps", "--diagnose", "s1", "--run", "1", "--cause", "test/failure")
        self.p.ok("steps", "--diagnose", "s1", "--run", "1", "--cause", "test/failure")
        self.assertNotEqual(self.p.run("steps", "--diagnose", "s1", "--run", "1", "--cause", "other").returncode, 0)
        self.p.write("src/a.py", "a fix\n")
        self.assertEqual(self.p.run(*args).returncode, 1)
        self.p.ok("steps", "--diagnose", "s1", "--run", "2", "--cause", "test/failure")
        request = self.p.state()["planner_request"]
        self.assertEqual((request["reason"], request["run"]), ("repeated_failure", 2))
        handoff = os.path.join(self.p.root, ".ai", "state", "handoff.md")
        with open(handoff, encoding="utf-8") as fh:
            before = fh.read()
        self.p.ok("steps", "--diagnose", "s1", "--run", "2", "--cause", "test/failure")
        with open(handoff, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), before)
        self.assertEqual(before.count("Planner:"), 1)
        self.assertNotEqual(self.p.run("step-done", "s1").returncode, 0)


if __name__ == "__main__":
    unittest.main()
