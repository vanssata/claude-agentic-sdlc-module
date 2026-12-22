#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
state.py's review and budget surface, split from tests/test_ai_task_state.py: the task.md sections, the
suite and review budgets, review verdicts and findings, the review passes of T-2026-10-25-008, and the
documents-only close. The helpers are in tests/state_harness.py.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
from state_harness import CLEAN, FINDINGS, HEADINGS, Base, Project  # noqa: E402  pylint: disable=wrong-import-position
from rr_state import close as rr_close  # noqa: E402  pylint: disable=wrong-import-position
from rr_state import fs as rr_fs, policy as rr_policy, task as rr_task  # noqa: E402  pylint: disable=wrong-import-position
import weight  # noqa: E402  pylint: disable=wrong-import-position


class TestGuardedWaiver(Base):
    def prepare(self, count, review="by_files", extra=()):
        overlay = {"version": 1, "modes": {"guarded": {"review": review, "review_free_max_files": 20}}}
        self.p.write(".ai/policies/weight.project.json", json.dumps(overlay))
        paths = ["docs/leaf-%d.md" % i for i in range(count)]
        self.p.start("--mode", "guarded", "--by", "test", files=",".join(paths + list(extra)))
        for path in paths:
            self.p.write(path, "new\n")
        self.p.ok("verify", "--scope", "all")
        return self.task_id()

    def waiver_events(self, task_id):
        return [e["data"] for e in self.p.events(task_id) if e["event"] == "review_waived"]

    def test_guarded_20_files_green_closes(self):
        tid = self.prepare(20, extra=["docs/not-changed.md"])
        self.assertIn("review waived", self.p.ok("status").stdout)
        status = json.loads(self.p.ok("status", "--json").stdout)
        self.assertIn("review waived", status["next_action"])
        self.assertEqual(self.waiver_events(tid), [])
        self.assertNotEqual(self.p.run("event", "review_waived").returncode, 0)
        self.p.ok("close")
        self.assertEqual(self.waiver_events(tid), [{"files": 20, "limit": 20, "tree": status["facts"]["tree"]}])

    def test_failed_file_archive_does_not_journal_a_waiver(self):
        tid = self.prepare(1)
        with mock.patch.object(rr_task, "archive_state", side_effect=OSError("archive failed")):
            with self.assertRaisesRegex(OSError, "archive failed"):
                rr_close.cmd_close_v7(mock.Mock(abandon=False), self.p.root)
        self.assertEqual(self.waiver_events(tid), [])
        self.p.ok("close")
        self.assertEqual(len(self.waiver_events(tid)), 1)

    def test_guarded_21_files_owes_review(self):
        tid = self.prepare(21)
        self.assertEqual(self.p.run("close").returncode, 2)
        self.assertEqual(self.waiver_events(tid), [])

    def test_review_one_keeps_today(self):
        self.prepare(1, review="one")
        self.assertEqual(self.p.run("close").returncode, 2)

    def test_waiver_off_when_tests_weakened(self):
        tid = self.prepare(1, extra=["tests/test_widget.py"])
        self.p.write("tests/test_widget.py", "pass\n")
        self.p.ok("verify", "--scope", "all", "--after-fix", "change test")
        self.assertNotIn("review waived", self.p.ok("status").stdout)
        self.assertEqual(self.p.run("close").returncode, 2)
        self.assertEqual(self.waiver_events(tid), [])

    def test_waiver_needs_facts_green(self):
        self.prepare(1)
        state = self.p.state()
        tree = state["verify"]["e2e_tree"]
        policy = rr_policy.weight_policy(self.p.root)
        facts = {"a": (True, ""), "b": (True, ""), "diff": [{"path": "a"}, {"path": "a"}]}

        def eligible(**changes):
            return rr_policy.review_waiver(dict(state, **changes), facts, tree, policy, [])

        waiver = eligible()
        self.assertEqual(waiver["files"], 1)
        self.assertEqual(rr_close.close_owed(state, facts, tree, policy, waiver), [])
        guarded = policy["modes"]["guarded"]
        for limit in (0, 21, True, "20", None):
            with mock.patch.dict(guarded, review_free_max_files=limit):
                self.assertIsNone(eligible())
        with mock.patch.dict(guarded, review_free_max_files=1):
            self.assertEqual(eligible()["limit"], 1)
            with mock.patch.dict(facts, diff=[{"path": "old"}, {"path": "new"}]):
                self.assertIsNone(eligible())
        for axis in weight.AXES:
            self.assertIsNone(eligible(weight=dict(state["weight"], axes=dict(state["weight"]["axes"], **{axis: 2}))))
        for mode in ("light", "full", "full_irreversible"):
            self.assertIsNone(eligible(mode=mode))
            if mode != "light":
                self.assertEqual(rr_close.close_owed(dict(state, mode=mode), facts, tree, policy, waiver)[0][0],
                                 "review")
        self.assertIsNone(eligible(batch={"on": True}))
        self.assertIsNone(eligible(review={"passes": 1, "status": "blockers_open"}))
        self.assertIsNone(eligible(weight=dict(state["weight"], unknown=["coverage"])))
        self.assertIsNone(eligible(verify=dict(state["verify"], e2e_tree="old")))
        self.assertIsNone(eligible(verify=dict(state["verify"], runs=[])))
        for key in ("a", "b"):
            with mock.patch.dict(facts, {key: (False, "red")}):
                self.assertIsNone(eligible())
        with mock.patch.dict(facts, {"diff": None}):
            self.assertIsNone(eligible())
        for evidence in (None, [{"path": "tests/t.py"}]):
            self.assertIsNone(rr_policy.review_waiver(state, facts, tree, policy, evidence))


class TestSurface(Base):  # pylint: disable=too-many-public-methods  # one test per case keeps failures named
    def test_size_is_reported_not_gated(self):
        # R4: a 2 000-line, 40-file change closes in light mode; size is only reported.
        self.p.start(files="src/gen/**")
        self.assertEqual(self.p.state()["mode"], "light")
        for i in range(40):
            self.p.write("src/gen/m%02d.py" % i, "".join("v%d = %d\n" % (n, n) for n in range(50)))
        self.p.ok("verify", "--scope", "all")
        task = self.task_id()
        self.p.ok("close")
        text = self.p.task_md(task)
        self.assertIn("+2000 −0 lines, 40 files", text)
        self.assertEqual(len(self.p.archived(task)["changes"]), 40)

    def test_task_md_sections(self):
        self.p.start("--mode", "guarded", "--by", "test")
        self.p.write("src/widget.py", "x = 2\n")
        self.p.ok("verify", "--scope", "all")
        self.p.ok("review", "--verdict", "pass_with_findings", "--tier", "BALANCED", "--report", "-",
                  stdin=FINDINGS)
        task = self.task_id()
        self.p.ok("close")
        text = self.p.task_md(task)
        self.assertTrue(text.startswith("# %s — tweak the widget\n" % task))
        positions = [text.index(h + "\n") for h in HEADINGS]
        self.assertEqual(positions, sorted(positions))
        weight_block = text.split("## Weight\n\n```\n", 1)[1].split("```", 1)[0].strip().split("\n")
        self.assertEqual(len(weight_block), 7)
        self.assertIn("override: light → guarded by test", text)
        self.assertIn("| 2 | suite | 0 |", text)
        self.assertIn("[HIGH] H1 the cache key ignores the locale", text)
        self.assertIn("| src/widget.py | +1 −1 | Edit |", text)
        self.assertIn("close: closed", text)
        # R8: the reports directory holds the journal and task.md, nothing else.
        self.assertEqual(sorted(os.listdir(os.path.join(self.p.root, ".ai", "reports", task))),
                         ["events.jsonl", "task.md"])
        logs = os.path.join(self.p.root, ".ai", "state", "logs")
        self.assertTrue(os.path.isfile(os.path.join(logs, task, "state.json")))
        with open(os.path.join(logs, ".gitignore"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "*\n")
        self.assertFalse(os.path.exists(os.path.join(self.p.root, ".ai", "state", "handoff.md")))

    def test_suite_budget(self):
        self.p.write(".ai/policies/weight.project.json", '{"tests":{"budget":"count"}}')
        # R20: the third suite run is the human's.
        self.p.start()
        self.p.ok("verify", "--scope", "suite")
        self.p.ok("verify", "--scope", "all")
        third = self.p.run("verify", "--scope", "suite")
        self.assertEqual(third.returncode, 6)
        self.assertTrue(third.stderr.startswith("state.py: SUITE_BUDGET"))
        self.assertEqual(self.p.run("verify", "--scope", "suite", "--by", "ivan").returncode, 5)
        self.p.ok("verify", "--scope", "suite", "--by", "ivan", human=True)
        events = self.p.events(self.task_id())
        self.assertEqual([e["data"]["by"] for e in events if e["event"] == "human_set"], ["ivan"])
        self.assertEqual(self.p.state()["verify"]["suite_runs"], 3)

    def test_review_budget(self):
        self.p.start("--mode", "guarded", "--by", "test")
        self.p.ok("review", "--verdict", "blockers_open", "--tier", "BALANCED", "--report", "-", stdin=CLEAN)
        self.p.ok("review", "--verdict", "blockers_open", "--tier", "BALANCED", "--report", "-", stdin=CLEAN)
        third = self.p.run("review", "--verdict", "pass", "--tier", "BALANCED", "--report", "-", stdin=CLEAN)
        self.assertEqual(third.returncode, 6)
        self.assertIn("REVIEW_BUDGET", third.stderr)
        self.p.ok("review", "--verdict", "pass", "--tier", "BALANCED", "--by", "ivan", human=True)
        self.assertEqual(self.p.state()["review"]["status"], "passed")

    def test_review_closes_findings_after_a_green_fix(self):
        self.p.start("--mode", "guarded", "--by", "test")
        self.p.ok("verify", "--scope", "all")
        self.p.ok("review", "--verdict", "pass_with_findings", "--tier", "BALANCED", "--report", "-",
                  stdin=FINDINGS)
        self.assertEqual(self.p.state()["review"]["findings"], ["H1"])      # L1 is not a HIGH
        early = self.p.run("review", "--closes", "H1")
        self.assertEqual(early.returncode, 1)                               # nothing fixed yet
        self.p.write("src/widget.py", "x = 2\n")
        self.p.ok("verify", "--scope", "suite", "--after-fix", "locale in the key")
        self.p.ok("review", "--closes", "H1")
        self.assertEqual(self.p.state()["review"]["status"], "passed")

    def test_amend(self):
        # R25: the scope grows in place and the journal says why.
        self.p.start()
        self.p.write("src/other.py", "y = 1\n")
        self.p.ok("start", "--amend", "--files", "+src/other.py", "--why", "the widget imports it")
        s = self.p.state()
        self.assertIn("src/other.py", s["files"])
        self.assertIn("src/other.py", s["approved_plan"]["steps"][0]["allowed_files"])
        self.assertEqual((s["current_stage"], s["stage"]), ("implementation", "build"))
        change = [e for e in self.p.events(s["task_id"]) if e["event"] == "scope_change"][0]["data"]
        self.assertEqual(change, {"kind": "other", "added": ["src/other.py"], "why": "the widget imports it"})
        self.p.ok("verify", "--scope", "all")
        task = s["task_id"]
        self.p.ok("close")
        self.assertIn("amended ", self.p.task_md(task))
        self.assertEqual(self.p.run("start", "--amend", "--files", "+x").returncode, 1)  # no task, and no --why

    def test_mode_override(self):
        # R27: raising is free; lowering needs a human, and both are journaled.
        self.p.start("--mode", "full", "--by", "lead")
        task = self.task_id()
        event = [e for e in self.p.events(task) if e["event"] == "mode_set"][0]["data"]
        self.assertEqual((event["from"], event["to"], event["by"]), ("light", "full", "lead"))
        self.p.ok("close", "--abandon")
        q = Project({"src/Payment/Pay.php": "<?php\n"})
        try:
            args = ["start", "--goal", "g", "--workflow", "feature", "--files", "src/Payment/Pay.php",
                    "--mode", "light", "--by", "ivan"]
            refused = q.run(*args)
            self.assertEqual(refused.returncode, 5)
            self.assertFalse(q.in_flight())
            q.ok(*args, human=True)
            s = q.state()
            self.assertEqual((s["mode"], s["mode_override"]["from"]), ("light", "full"))
            event = [e for e in q.events(s["task_id"]) if e["event"] == "mode_set"][0]
            self.assertEqual((event["actor"], event["data"]["to"]), ("human", "light"))
        finally:
            q.close()

    def test_expect_fail(self):
        # R33: the test shown failing before the fix is recorded as such.
        self.p.start()
        self.p.flag("stepred")
        done = self.p.ok("verify", "--scope", "step", "--files", "tests/test_widget.py", "--expect", "fail")
        self.assertIn("it bites", done.stdout)
        run = self.p.state()["verify"]["runs"][-1]
        self.assertEqual((run["expected_fail"], run["bites"]), (True, True))
        self.p.flag("stepred", on=False)
        self.assertEqual(self.p.run("verify", "--scope", "step", "--files", "tests/test_widget.py",
                                    "--expect", "fail").returncode, 1)
        self.assertEqual(self.p.run("verify", "--scope", "suite", "--expect", "fail").returncode, 1)
        self.assertEqual(self.p.state()["verify"]["suite_runs"], 0)       # a step run is not a suite run

    def test_expect_fail_a_runner_usage_error_is_not_a_bite(self):
        # Register E3: exit 2 is the runner's own usage error, not a failing test.
        self.p.write(".ai/policies/verification.md", "verify_command: true\nstep_test_command: sh -c 'exit 2' {files}\n"
                                                "e2e_command: true\n")
        self.p.start()
        done = self.p.run("verify", "--scope", "step", "--files", "tests/test_widget.py", "--expect", "fail")
        self.assertEqual(done.returncode, 1, done.stdout)
        self.assertIn("does not bite", done.stdout)
        self.assertFalse(self.p.state()["verify"]["runs"][-1]["bites"])

    def _bite_run(self, extra, code=2):
        self.p.write(".ai/policies/verification.md", "verify_command: true\nstep_test_command: sh -c 'exit %d' {files}\n"
                                                "e2e_command: true\n%s" % (code, extra))
        self.p.start()
        return self.p.run("verify", "--scope", "step", "--files", "tests/test_widget.py", "--expect", "fail")

    def test_bite_codes_default_is_exit_1_only(self):
        for extra in ("", "bite_codes:   # the template's comment, no value\n", "bite_codes: one,two\n"):
            self.assertEqual(self._bite_run(extra).returncode, 1, extra)
            self.assertFalse(self.p.state()["verify"]["runs"][-1]["bites"], extra)
            self.p.ok("close", "--abandon")

    def test_bite_codes_name_the_runners_failing_codes(self):
        done = self._bite_run("bite_codes: 1,2\n")
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn("it bites", done.stdout)
        self.assertTrue(self.p.state()["verify"]["runs"][-1]["bites"])
        self.p.ok("close", "--abandon")
        done = self._bite_run("bite_codes: 101  # cargo\n", code=101)
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertTrue(self.p.state()["verify"]["runs"][-1]["bites"])
        self.p.ok("close", "--abandon")
        self.assertEqual(self._bite_run("bite_codes: 101\n", code=1).returncode, 1)   # 1 is no longer listed

    def test_abandon_old_writes_the_archive_atomically(self):
        # Register #9: a failed write leaves no torn state.json at the target.
        target = os.path.join(self.p.root, ".ai", "state", "logs", "T-OLD", "state.json")
        for patched in (mock.patch.object(json, "dump", side_effect=OSError("disk full")),
                        mock.patch.object(os, "replace", side_effect=OSError("disk full"))):
            self.p.write(".ai/state/state.json", json.dumps({
                "task_id": "T-OLD", "goal": "g", "workflow": "feature", "risk_tier": "T2",
                "current_stage": "implementation", "approved_plan": {"ref": "inline", "steps": []}}))
            with patched, self.assertRaises(OSError):
                rr_task.abandon_old(None, self.p.root)
            self.assertFalse(os.path.exists(target))
        with mock.patch.object(os, "replace", wraps=os.replace) as replaced:
            rr_task.abandon_old(None, self.p.root)
        self.assertIn(target, [call.args[1] for call in replaced.call_args_list])
        self.assertEqual(self.p.archived("T-OLD")["result"], "abandoned")

    def test_event_note_is_the_agents_and_a_hook_event_stays_the_hooks(self):
        # Register E5: only the hooks write model_fallback; a note comes from the agent.
        self.p.start()
        self.p.ok("event", "note", "--data", '{"kind":"decision","text":"x"}')
        self.p.ok("event", "model_fallback", "--data", "{}")
        actors = {e["event"]: e["actor"] for e in self.p.events(self.task_id())}
        self.assertEqual((actors["note"], actors["model_fallback"]), ("agent", "hook"))

    def test_archive_writes_the_archived_state_atomically(self):
        # Register E7: temp file, then os.replace onto .ai/state/logs/<task>/state.json.
        self.p.start()
        state = self.p.state()
        target = os.path.join(self.p.root, ".ai", "state", "logs", state["task_id"], "state.json")
        with mock.patch.object(os, "replace", wraps=os.replace) as replaced:
            rr_close.archive_v7(self.p.root, state, rr_fs.current_tree(self.p.root), "abandoned")
        self.assertIn(target, [call.args[1] for call in replaced.call_args_list])
        self.assertEqual(self.p.archived(state["task_id"])["task_id"], state["task_id"])

    def test_status_rereads_a_filled_answer(self):
        # Register E10: a hand-filled [Answer]: is not pending, with no `questions --sync` between.
        self.p.start()
        self.p.ok("ask", "Which rule?", "--option", "A: a", "--option", "B: b", "--by", "planner")
        self.assertIn("questions: 1 pending", self.p.ok("status").stdout)
        path = os.path.join(self.p.root, ".ai", "reports", self.task_id(), "task.md")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(re.sub(r"(?m)^\[Answer\]:.*$", "[Answer]: B", text, count=1))
        self.assertIn("questions: 0 pending", self.p.ok("status").stdout)

    def test_drop_table_rescores_to_full_irreversible(self):
        # R26: the diff adds DROP TABLE to a migration; verify raises the mode.
        self.p.start(files="db/migrations/0002_drop.sql")
        self.assertEqual(self.p.state()["weight"]["axes"]["reversibility"], 1)
        self.p.write("db/migrations/0002_drop.sql", "DROP TABLE users;\n")
        out = self.p.ok("verify", "--scope", "suite").stdout
        self.assertIn("re-score: reversibility 1 → 2", out)
        s = self.p.state()
        self.assertEqual((s["mode"], s["weight"]["operations"]), ("full_irreversible", ["DROP"]))
        raised = [e["data"] for e in self.p.events(s["task_id"]) if e["event"] == "weight_raised"]
        self.assertEqual((raised[0]["axis"], raised[0]["mode_to"]), ("reversibility", "full_irreversible"))
        self.assertEqual([e["data"]["tier"] for e in self.p.events(s["task_id"]) if e["event"] == "tier_set"],
                         ["T2", "T6"])
        self.p.ok("verify", "--scope", "all", "--e2e", "not-applicable", "no flow reads the table")
        self.p.ok("review", "--verdict", "pass", "--tier", "STRONG", "--report", "-", stdin=CLEAN)
        self.p.ok("close")
        self.assertEqual(self.p.run("approve", "--by", "ivan", "--confirm", "yes", human=True).returncode, 5)
        self.p.ok("approve", "--by", "ivan", "--confirm", "DROP TABLE users", human=True)
        self.p.ok("close")
        self.assertFalse(self.p.in_flight())

    def test_step_done(self):
        self.p.start("--mode", "guarded", "--by", "test", "--steps", "s1:src/widget.py;s2:src/b.py")
        self.p.write("src/widget.py", "x = 2\n")
        self.assertIn("next: s2", self.p.ok("step-done", "s1").stdout)
        self.p.write("src/zzz.py", "z = 1\n")
        done = self.p.run("step-done", "s2")
        self.assertEqual(done.returncode, 6)
        self.assertTrue(done.stderr.startswith("state.py: SCOPE_CHANGE_REQUIRED"))
        self.assertIn("--amend", done.stderr)
        # --force is still accepted, as before 2.6, and still forces nothing
        done = self.p.run("step-done", "s2", "--force")
        self.assertEqual(done.returncode, 6)
        self.assertTrue(done.stderr.startswith("state.py: SCOPE_CHANGE_REQUIRED"))

    def test_status(self):
        self.assertIn("task: none", self.p.ok("status").stdout)
        self.p.start()
        out = self.p.ok("status").stdout.strip().split("\n")
        self.assertLessEqual(len(out), 20)
        self.assertTrue(any(line.startswith("mode: light") for line in out))
        data = json.loads(self.p.ok("status", "--json").stdout)
        self.assertEqual((data["schema"], data["mode"]), (7, "light"))
        self.assertFalse(data["facts"]["a"][0])
        # /rr-status hands a schema-7 task to state.py status.
        status_py = os.path.join(ROOT, "skills", "rr-status", "status.py")
        shown = subprocess.run([sys.executable, "-I", status_py, "--root", self.p.root], capture_output=True,
                               text=True, check=False).stdout
        self.assertIn("mode: light", shown)
        self.assertIn("facts: (a) RED", shown)

    def test_a_narrowed_suite_is_not_fact_a(self):
        self.p.start()
        self.p.ok("verify", "--scope", "suite", "--files", "tests/test_widget.py")
        done = self.p.run("close")
        self.assertEqual(done.returncode, 2)
        self.assertIn("no whole-suite", done.stderr)

    def test_a_rejection_is_answered_by_changing_the_work(self):
        self.p.start("--mode", "full", "--by", "test")
        self.p.ok("verify", "--scope", "all")
        self.p.ok("review", "--verdict", "pass", "--tier", "STRONG", "--report", "-", stdin=CLEAN)
        self.p.ok("close")
        self.p.ok("reject", "--by", "ivan", "--why", "the widget needs a test")
        same = self.p.run("close")
        self.assertEqual(same.returncode, 5)
        self.assertIn("nothing changed since", same.stderr)
        self.p.write("src/widget.py", "x = 222\n")
        self.p.ok("verify", "--scope", "suite")
        self.p.ok("verify", "--scope", "e2e")
        self.assertIn("ready for approval", self.p.ok("close").stdout)        # asked anew
        self.assertIsNone(self.p.state()["human_approval"]["rejected_at"])

    def test_rescore_keeps_a_human_lowering(self):
        q = Project({"src/Payment/Pay.php": "<?php\n"})
        try:
            q.ok("start", "--goal", "g", "--workflow", "feature", "--files", "src/Payment/Pay.php",
                 "--mode", "light", "--by", "ivan", human=True)
            q.write("src/Payment/Pay.php", "<?php // fee\n")
            q.ok("verify", "--scope", "all")
            self.assertEqual(q.state()["mode"], "light")
        finally:
            q.close()

    def test_red_then_green_across_runtimes_is_a_finding(self):
        self.p.start()
        self.p.flag("red")
        self.assertEqual(self.p.run("verify", "--scope", "suite", runtime="codex").returncode, 1)
        self.p.flag("red", on=False)
        out = self.p.ok("verify", "--scope", "suite").stdout
        self.assertIn("finding: red under codex on a tree green under claude", out)
        self.assertEqual(len(self.p.state()["findings"]), 1)

    def test_a_mode_the_weight_already_gives_is_no_override(self):
        self.p.start("--mode", "light", "--by", "lead")
        s = self.p.state()
        self.assertIsNone(s["mode_override"])
        self.assertNotIn("mode_set", [e["event"] for e in self.p.events(s["task_id"])])


class TestReviewPass1(Base):
    """The findings of T-2026-10-25-008's STRONG review, each pinned: every test
    here failed on the tree before remediation R3."""

    def full_at_gate(self, mode="full"):
        """A full task, verified and reviewed, whose close has opened the gate."""
        self.p.start("--mode", mode, "--by", "test", files="src/widget.py,db/migrations/**")
        self.p.ok("verify", "--scope", "all")
        self.p.ok("review", "--verdict", "pass", "--tier", "STRONG", "--report", "-", stdin=CLEAN)
        self.assertIn("ready for approval", self.p.ok("close").stdout)

    def test_an_approval_is_for_the_tree_close_put_up(self):
        # Review B1: a DROP written while the gate is open is never signed off by
        # an approval of the tree before it.
        self.full_at_gate()
        self.p.write("db/migrations/001.sql", "DROP TABLE users;\n")
        moved = self.p.run("approve", "--by", "ivan", human=True)
        self.assertEqual(moved.returncode, 5)
        self.assertIn("the tree changed after close asked", moved.stderr)
        self.p.ok("reject", "--by", "ivan", "--why", "the tree changed")
        self.p.ok("verify", "--scope", "suite")
        self.p.ok("verify", "--scope", "e2e")
        out = self.p.ok("close").stdout
        self.assertIn("full_irreversible ready for approval", out)
        self.assertIn('--confirm "<what it does, naming DROP>"', out)
        self.assertEqual(self.p.run("approve", "--by", "ivan", human=True).returncode, 5)
        self.p.ok("approve", "--by", "ivan", "--confirm", "drop the users table", human=True)
        task = self.task_id()
        self.p.ok("close")
        gate = self.p.archived(task)["gate"]
        self.assertEqual((gate["confirm"], gate["approved_tree"]), ("drop the users table", gate["tree"]))

    def test_confirm_names_an_alter_in_the_humans_words(self):
        # Review M6: operations are keywords, not the patterns' regex source.
        self.full_at_gate("full")
        self.p.ok("reject", "--by", "ivan", "--why", "add the column drop first")
        self.p.write("db/migrations/002.sql", "ALTER TABLE users DROP COLUMN email;\n")
        self.p.ok("verify", "--scope", "suite")
        self.p.ok("verify", "--scope", "e2e")
        self.p.ok("close")
        self.assertEqual(self.p.state()["weight"]["operations"], ["ALTER", "DROP"])
        self.p.ok("approve", "--by", "ivan", "--confirm", "ALTER TABLE users DROP COLUMN email", human=True)
        self.p.ok("close")
        self.assertFalse(self.p.in_flight())

    def test_the_questions_file_route_closes_a_full_task(self):
        # Review M5: [Answer]: A plus questions --sync grants the gate close asked for.
        self.full_at_gate()
        qpath = os.path.join(self.p.root, ".ai", "reports", self.task_id(), "task.md")
        with open(qpath, encoding="utf-8") as fh:
            text = fh.read()
        at = text.rindex("[Answer]:")                                    # G1's own line, not the header's
        with open(qpath, "w", encoding="utf-8") as fh:
            fh.write(text[:at] + "[Answer]: A" + text[at + len("[Answer]:"):])
        self.p.ok("questions", "--sync", "--by", "ivan", human=True)
        task = self.task_id()
        self.p.ok("close")
        self.assertEqual(self.p.archived(task)["gate"]["approved_by"], "ivan")

    def test_a_verdict_must_agree_with_its_findings(self):
        # Review H2.
        self.p.start("--mode", "guarded", "--by", "test")
        self.p.ok("verify", "--scope", "all")
        blocker = "FINDINGS\n[BLOCKER] B1 sql injection\nin_scope: yes\n"
        for verdict, report, why in (("pass", "", "FINDINGS block"),
                                     ("pass", blocker, "verdict is blockers_open"),
                                     ("pass", FINDINGS, "VERDICT line says pass_with_findings"),
                                     ("pass", "FINDINGS\n[HIGH] H1 x\n", "in-scope HIGH")):
            done = self.p.run("review", "--verdict", verdict, "--tier", "BALANCED", "--report", "-", stdin=report)
            self.assertEqual(done.returncode, 1, (verdict, report))
            self.assertIn(why, done.stderr)
        self.assertEqual(self.p.state()["review"]["passes"], 0)
        # Out of scope is not a blocker.
        self.p.ok("review", "--verdict", "pass", "--tier", "BALANCED", "--report", "-",
                  stdin="FINDINGS\n[BLOCKER] B1 elsewhere\nin_scope: no\n")

    def test_a_red_e2e_is_not_declared_away(self):
        # Review M1.
        self.p.start("--mode", "guarded", "--by", "test")
        self.p.flag("e2ered")
        self.assertEqual(self.p.run("verify", "--scope", "all").returncode, 1)
        done = self.p.run("verify", "--scope", "e2e", "--e2e", "not-applicable", "because I say so")
        self.assertEqual(done.returncode, 1)
        self.assertIn("red on this tree", done.stderr)
        self.assertEqual(self.p.state()["verify"]["e2e"], "failing")

    def test_a_run_whose_tree_moved_stands_for_no_tree(self):
        # Review M3: the suite edits a tracked file while it runs.
        self.p.start()
        self.p.flag("touch")
        out = self.p.ok("verify", "--scope", "all").stdout
        self.assertIn("tree moved during the run", out)
        self.assertIsNone(self.p.state()["verify"]["runs"][1]["tree"])
        self.assertEqual(self.p.run("close").returncode, 2)

    def test_a_moved_tree_names_the_untracked_file_the_suite_wrote(self):
        self.p.start()
        self.p.flag("untracked")
        out = self.p.ok("verify", "--scope", "all").stdout
        self.assertIn("tree moved during the run", out)
        self.assertIn("cov.dat (untracked)", out)
        self.assertIn(".gitignore", out)
        self.assertIsNone(self.p.state()["verify"]["runs"][1]["tree"])

    def test_a_moved_tree_escapes_a_path_name_with_a_newline_or_an_escape(self):
        # A name from `git diff -z` is data: a newline or ESC in it must not forge a verify line.
        self.p.start()
        self.p.flag("weird")
        out = self.p.ok("verify", "--scope", "all").stdout
        self.assertIn("tree moved during the run", out)
        self.assertIn("w\\nFAKE ok\\x1b[0mz.dat (untracked)", out)
        self.assertNotIn("\x1b", out)
        self.assertNotIn("\nFAKE ok", out)

    def test_a_red_under_claude_is_never_waived(self):
        # Review M4: only a Codex-only red is a finding.
        self.p.start()
        self.p.ok("verify", "--scope", "suite", runtime="codex")
        self.p.flag("red")
        out = self.p.run("verify", "--scope", "suite").stdout
        self.assertNotIn("finding:", out)
        done = self.p.run("close")
        self.assertEqual(done.returncode, 2)
        self.assertIn("went red on this tree after run 1 (run 2 under claude)", done.stderr)

    def test_start_refuses_an_empty_scope_and_a_tree_without_git(self):
        # Review M7, M8.
        done = self.p.run("start", "--goal", "g", "--workflow", "feature", "--files", " , ")
        self.assertEqual(done.returncode, 1)
        self.assertIn("at least one file", done.stderr)
        shutil.rmtree(os.path.join(self.p.root, ".git"))
        done = self.p.run("start", "--goal", "g", "--workflow", "feature", "--files", "src/widget.py")
        self.assertEqual(done.returncode, 1)
        self.assertIn("needs a git repository", done.stderr)
        self.assertFalse(self.p.in_flight())

    def test_task_md_fences_a_report_that_quotes_code(self):
        # Review L1.
        self.p.start("--mode", "guarded", "--by", "test")
        self.p.ok("verify", "--scope", "all")
        self.p.ok("review", "--verdict", "pass", "--tier", "BALANCED", "--report", "-",
                  stdin="FINDINGS\nnone; quoted:\n```\nx = 1\n```\n")
        text = self.p.task_md(self.task_id())
        self.assertIn("````\nFINDINGS\nnone; quoted:\n```\nx = 1\n```\n````", text)
        self.assertIn("## Questions\n\nnone", text)

    def test_abandon_skips_the_checks(self):
        self.p.start("--mode", "full", "--by", "test")
        task = self.task_id()
        self.p.ok("close", "--abandon")
        self.assertEqual(self.p.archived(task)["result"], "abandoned")


class TestReviewPass2(Base):
    """The findings of the scoped re-review of R3, each pinned: every test here
    failed on the tree before remediation R4."""

    def guarded(self):
        self.p.start("--mode", "guarded", "--by", "test")
        self.p.write("src/widget.py", "x = 2\n")

    def test_e2e_command_none_is_declared_on_every_tree(self):
        # Review N1: `none` is never run, so an edit after it is no dead end.
        with open(os.path.join(self.p.root, ".ai", "policies", "verification.md"), encoding="utf-8") as fh:
            text = fh.read()
        self.p.write(".ai/policies/verification.md", text.split("e2e_command:")[0] + "e2e_command: none\n")
        self.guarded()
        self.assertIn("e2e: not applicable", self.p.ok("verify", "--scope", "all").stdout)
        self.p.ok("review", "--verdict", "pass", "--tier", "BALANCED", "--report", "-", stdin=CLEAN)
        self.p.write("src/widget.py", "x = 3\n")
        self.p.ok("verify", "--scope", "suite")
        owed = self.p.run("close")
        self.assertEqual(owed.returncode, 2)
        self.assertIn("--e2e not-applicable", owed.stderr)
        self.assertIn("e2e: not applicable", self.p.ok("verify", "--scope", "e2e").stdout)
        self.assertEqual([r for r in self.p.state()["verify"]["runs"] if r["scope"] == "e2e"], [])
        self.p.ok("close")
        self.assertFalse(self.p.in_flight())

    def test_a_red_e2e_is_not_declared_away_after_an_edit(self):
        # Review M1 (pass 2): an edit and a suite run do not make a red e2e
        # declarable; the next e2e run decides.
        self.guarded()
        self.p.flag("e2ered")
        self.assertEqual(self.p.run("verify", "--scope", "all").returncode, 1)
        self.p.write("src/widget.py", "x = 2  \n")                        # whitespace only
        self.p.ok("verify", "--scope", "suite")
        done = self.p.run("verify", "--scope", "e2e", "--e2e", "not-applicable", "because I say so")
        self.assertEqual(done.returncode, 1)
        self.assertIn("no e2e run since has passed", done.stderr)
        self.assertEqual(self.p.state()["verify"]["e2e"], "failing")
        self.p.flag("e2ered", on=False)
        self.p.ok("verify", "--scope", "e2e")
        self.p.ok("review", "--verdict", "pass", "--tier", "BALANCED", "--report", "-", stdin=CLEAN)
        self.p.ok("close")

    def test_a_refused_declaration_runs_no_suite(self):
        # Review N3: the refusal comes before the suite, so no run is lost.
        self.guarded()
        self.p.flag("e2ered")
        self.assertEqual(self.p.run("verify", "--scope", "all").returncode, 1)
        done = self.p.run("verify", "--scope", "all", "--e2e", "not-applicable", "because I say so")
        self.assertEqual(done.returncode, 1)
        self.assertIn("red on this tree", done.stderr)
        verify = self.p.state()["verify"]
        self.assertEqual((verify["suite_runs"], len(verify["runs"])), (1, 3))
        # The unrecorded run's log is the trace of a suite that ran for nothing.
        logs = os.listdir(os.path.join(self.p.root, ".ai", "state", "logs", self.task_id()))
        self.assertNotIn("suite-4.log", logs)

    def test_a_green_under_codex_does_not_answer_a_red_under_claude(self):
        # Review M4 (pass 2) and N2: red under claude, then green under codex, on
        # one tree: recorded, and close is blocked until claude is green.
        self.p.start()
        self.p.flag("red")
        self.assertEqual(self.p.run("verify", "--scope", "suite").returncode, 1)
        self.p.flag("red", on=False)
        out = self.p.ok("verify", "--scope", "suite", runtime="codex").stdout
        self.assertIn("red under claude on a tree green under codex — recorded in task.md", out)
        self.assertEqual(len(self.p.state()["findings"]), 1)
        done = self.p.run("close")
        self.assertEqual(done.returncode, 2)
        self.assertIn("red on this tree under claude (run 1); green under codex (run 2) does not answer it",
                      done.stderr)
        self.p.ok("verify", "--scope", "suite", "--by", "ivan", human=True)    # run 3: past the budget
        self.p.ok("close")
        self.assertFalse(self.p.in_flight())

    def test_the_shipped_verdict_section_is_read(self):
        # Review N4: ai/agents/reviewer.md writes "## VERDICT" and "verdict: <x>".
        self.guarded()
        self.p.ok("verify", "--scope", "all")
        report = "FINDINGS\nnone\n\n## VERDICT\nverdict: pass_with_findings\nscope_assessment: inside\n"
        done = self.p.run("review", "--verdict", "pass", "--tier", "BALANCED", "--report", "-", stdin=report)
        self.assertEqual(done.returncode, 1)
        self.assertIn("VERDICT line says pass_with_findings", done.stderr)
        self.p.ok("review", "--verdict", "pass_with_findings", "--tier", "BALANCED", "--report", "-",
                  stdin=report)


class TestDocumentsOnly(unittest.TestCase):  # pylint: disable=too-many-public-methods  # one test per case keeps failures named
    """2b (docs/sdlc/specs/faster-task-cycle.md, D1-D5): after a green suite, a documents-only
    edit closes on a green run of `doc_tests`. Every project builds its own policy."""

    DOCUMENTS = {"globs": ["**/*.md", "docs/**/*.json", ".ai/**/*.json"],
                 "except": ["skills/**", "hooks/**", "agents/**", "instructions/**", "codex/**"]}
    FILES = "src/widget.py,README.md,docs/guide.md,skills/guide.md,.ai/policies/x.md,tests/test_docs.py"
    DOC_RUN = ("verify", "--scope", "step", "--files", "tests/test_docs.py")
    ACTIONABLE = 'only documents changed since run %d (%d files): \'verify --scope step --files "%s"\''
    OLD = "the tree changed after the last verify"

    def setUp(self):
        self.p = None

    def tearDown(self):
        if self.p:
            self.p.close()

    def project(self, documents=True, doc_tests="tests/test_docs.py"):
        """A scratch project; documents=False has no `documents` key, doc_tests=None no such line."""
        with open(os.path.join(ROOT, "skills", "ai-init", "templates", ".ai", "policies", "weight.json"),
                  encoding="utf-8") as fh:
            policy = json.load(fh)
        if documents:
            policy["documents"] = self.DOCUMENTS
        self.p = Project(files={".ai/policies/weight.project.json": json.dumps(policy), "README.md": "# r\n",
                                "docs/guide.md": "g\n", "skills/guide.md": "s\n", ".ai/policies/x.md": "x\n",
                                "tests/test_docs.py": "assert True\n"})
        if doc_tests is not None:
            with open(os.path.join(self.p.root, ".ai", "policies", "verification.md"), "a", encoding="utf-8") as fh:
                fh.write("doc_tests: %s\n" % doc_tests)
        return self.p

    def green_then(self, *edits, mode=()):
        """start, one green whole-suite run (G, run 2), then the edits (path, text)."""
        self.p.start(*mode, files=self.FILES)
        self.p.ok("verify", "--scope", "all")
        for rel, text in edits:
            self.p.write(rel, text)

    def close_refused(self, text):
        done = self.p.run("close")
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn(text, done.stderr)
        self.assertTrue(self.p.in_flight())

    # R10: without the key and the line, nothing changes (C2) — green before and after 2b.

    def test_without_the_key_a_document_edit_after_green_still_refuses(self):
        self.project(documents=False, doc_tests=None)
        self.green_then(("README.md", "# edited\n"))
        self.p.ok(*self.DOC_RUN)
        self.close_refused(self.OLD)

    def test_without_the_key_red_on_this_tree_refuses(self):
        self.project(documents=False, doc_tests=None)
        self.p.start(files=self.FILES)
        self.p.flag("red")
        self.assertEqual(self.p.run("verify", "--scope", "all").returncode, 1)
        self.close_refused("the suite is red on this tree")

    # D1

    def test_globs_without_doc_tests_is_off(self):
        self.project(doc_tests=None)
        self.green_then(("README.md", "# edited\n"))
        self.p.ok(*self.DOC_RUN)
        self.close_refused(self.OLD)

    def test_doc_tests_none_is_off(self):
        self.project(doc_tests="none")
        self.green_then(("README.md", "# edited\n"))
        self.p.ok(*self.DOC_RUN)
        self.close_refused(self.OLD)

    def test_doc_tests_without_globs_is_off(self):
        self.project(documents=False)
        self.green_then(("README.md", "# edited\n"))
        self.p.ok(*self.DOC_RUN)
        self.close_refused(self.OLD)

    # D2

    def test_no_green_full_run_is_off(self):
        self.project()
        self.p.start(files=self.FILES)
        self.p.flag("red")
        self.assertEqual(self.p.run("verify", "--scope", "all").returncode, 1)
        self.p.flag("red", False)
        self.p.write("README.md", "# edited\n")
        self.p.ok(*self.DOC_RUN)
        self.close_refused(self.OLD)

    def test_red_full_run_on_g_tree_under_another_runtime_refuses(self):
        self.project()
        self.p.start(files=self.FILES)
        self.p.flag("red")
        self.assertEqual(self.p.run("verify", "--scope", "suite", runtime="codex").returncode, 1)
        self.p.flag("red", False)
        self.p.ok("verify", "--scope", "all")               # G: green, on a tree that also has a red run
        self.p.write("README.md", "# edited\n")
        self.p.ok(*self.DOC_RUN)
        self.close_refused(self.OLD)

    def test_a_red_run_after_g_is_not_g(self):
        self.project()
        self.green_then()
        self.p.flag("red")
        self.assertEqual(self.p.run("verify", "--scope", "suite", runtime="codex").returncode, 1)
        self.p.flag("red", False)
        self.p.write("README.md", "# edited\n")
        self.p.ok(*self.DOC_RUN)
        self.close_refused(self.OLD)

    # D3, D4

    def test_a_code_file_in_the_diff_refuses(self):
        self.project()
        self.green_then(("README.md", "# edited\n"), ("src/widget.py", "x = 2\n"))
        self.p.ok(*self.DOC_RUN)
        self.close_refused(self.OLD)

    def test_a_test_file_in_the_diff_refuses(self):
        self.project()
        self.green_then(("README.md", "# edited\n"), ("tests/test_docs.py", "assert 1\n"))
        self.p.ok(*self.DOC_RUN)
        self.close_refused(self.OLD)

    def test_a_policy_path_refuses_even_when_globs_match(self):
        self.project()
        self.green_then((".ai/policies/x.md", "changed\n"))
        self.p.ok(*self.DOC_RUN)
        self.close_refused(self.OLD)

    def test_a_rules_path_refuses_even_when_globs_match(self):
        self.project()
        self.p.start(files=self.FILES + ",.ai/rules/x.md")
        self.p.ok("verify", "--scope", "all")
        self.p.write(".ai/rules/x.md", "changed\n")
        self.p.ok(*self.DOC_RUN)
        self.close_refused(self.OLD)

    def test_the_documents_refusal_is_a_review_required_line(self):
        # rr-ship's table matches this line by its `review required (` start. close writes it
        # through die(), so it is on stderr behind the `state.py: ` prefix.
        self.project()
        self.green_then(("README.md", "# edited\n"))
        done = self.p.run("close")
        self.assertEqual(done.returncode, 2, done.stderr)
        lines = [ln for ln in (done.stdout + done.stderr).splitlines() if "only documents changed since run" in ln]
        self.assertEqual(len(lines), 1, done.stdout + done.stderr)
        self.assertRegex(lines[0], r"^(state\.py: )?review required \(\w+ mode\) — .*only documents changed since run")

    def test_except_glob_refuses(self):
        self.project()
        self.green_then(("skills/guide.md", "changed\n"))
        self.p.ok(*self.DOC_RUN)
        self.close_refused(self.OLD)

    def test_rename_py_to_md_refuses(self):
        self.project()
        self.green_then()
        os.rename(os.path.join(self.p.root, "src", "widget.py"), os.path.join(self.p.root, "docs", "widget.md"))
        self.p.ok(*self.DOC_RUN)
        self.close_refused(self.OLD)

    def test_is_document_is_one_predicate(self):
        policy = dict(weight.load_policy(ROOT)[0], documents=self.DOCUMENTS)
        paths = ("README.md", "docs/a/b.md", "docs/x.json", ".ai/state/x.json", ".ai/policies/weight.json",
                 ".ai/policies/x.md", "skills/a.md", "src/a.py", "tests/test_a.py", "notes.txt")
        self.assertEqual([p for p in paths if rr_policy.is_document(p, policy)],
                         ["README.md", "docs/a/b.md", "docs/x.json", ".ai/state/x.json"])
        self.assertFalse(rr_policy.is_document("README.md", {}), "no `documents` key: nothing is a document")
        self.assertEqual(rr_policy.NEVER_DOCUMENTS, (".ai/policies/**", ".ai/rules/**"))

    def test_a_red_full_run_after_g_with_no_tree_is_off(self):
        # Register E2: a red whole-suite run whose tree moved (tree None) after G still stops the rule.
        self.project()
        self.green_then(("README.md", "# edited\n"))
        self.p.ok(*self.DOC_RUN)
        state = self.p.state()
        state["verify"]["runs"].append({"n": 4, "scope": "suite", "exit": 1, "tree": None})
        with open(self.p.state_file(), "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        self.close_refused(self.OLD)

    def test_a_glob_beside_documents_does_not_start_light(self):
        # Register E4: README.md,src/** — the glob can hold code, so P fails and the task is not light.
        self.project()
        start = ("start", "--goal", "fix a typo", "--workflow", "feature", "--tests", "tests/test_docs.py")
        self.p.ok(*start, "--files", "README.md")
        self.assertEqual(self.p.state()["mode"], "light")
        self.p.ok("close", "--abandon")
        self.p.ok(*start, "--files", "README.md,src/**")
        self.assertNotEqual(self.p.state()["mode"], "light")

    # D5

    def test_without_a_scoped_run_the_refusal_names_the_command(self):
        self.project()
        self.green_then(("README.md", "# edited\n"))
        self.close_refused(self.ACTIONABLE % (2, 1, "tests/test_docs.py"))

    def test_scoped_run_missing_a_doc_test_refuses(self):
        self.project(doc_tests="tests/test_docs.py tests/test_more.py")
        self.green_then(("README.md", "# edited\n"))
        self.p.ok(*self.DOC_RUN)
        self.close_refused(self.ACTIONABLE % (2, 1, "tests/test_docs.py,tests/test_more.py"))

    def test_scoped_run_naming_every_doc_test_closes(self):
        self.project(doc_tests="tests/test_docs.py tests/test_more.py")
        self.green_then(("README.md", "# edited\n"))
        self.p.ok("verify", "--scope", "step", "--files", "tests/test_docs.py,tests/test_more.py")
        self.p.ok("close")
        self.assertFalse(self.p.in_flight())

    def test_red_scoped_run_refuses(self):
        self.project()
        self.green_then(("README.md", "# edited\n"))
        self.p.flag("stepred")
        self.assertEqual(self.p.run(*self.DOC_RUN).returncode, 1)
        self.close_refused(self.ACTIONABLE % (2, 1, "tests/test_docs.py"))

    def test_scoped_run_expected_fail_refuses(self):
        self.project()
        self.green_then(("README.md", "# edited\n"))
        self.assertEqual(self.p.run(*self.DOC_RUN, "--expect", "fail").returncode, 1)   # exit 0 inside: no bite
        self.assertTrue(self.p.state()["verify"]["runs"][-1]["expected_fail"])
        self.close_refused(self.ACTIONABLE % (2, 1, "tests/test_docs.py"))

    def test_scoped_run_before_g_refuses(self):
        self.project()
        self.p.start(files=self.FILES)
        self.p.write("README.md", "# edited\n")
        self.p.ok(*self.DOC_RUN)                             # run 1, on the edited tree
        self.p.write("README.md", "# r\n")
        self.p.ok("verify", "--scope", "all")                # G is run 3, on the unedited tree
        self.p.write("README.md", "# edited\n")              # the tree of run 1 again: n <= G.n
        self.close_refused(self.ACTIONABLE % (3, 1, "tests/test_docs.py"))

    def test_scoped_run_on_another_tree_refuses(self):
        self.project()
        self.green_then(("README.md", "# edited\n"))
        self.p.ok(*self.DOC_RUN)
        self.p.write("README.md", "# edited again\n")
        self.close_refused(self.ACTIONABLE % (2, 1, "tests/test_docs.py"))

    # the green path and what must not move

    def test_green_doc_tests_after_g_closes(self):
        self.project()
        self.green_then(("README.md", "# edited\n"), ("docs/guide.md", "g2\n"))
        self.p.ok(*self.DOC_RUN)
        task = self.p.state()["task_id"]
        self.p.ok("close")
        self.assertFalse(self.p.in_flight())
        archived = self.p.archived(task)
        self.assertEqual(archived["facts"]["documents"],
                         {"since_run": 2, "since_tree": archived["verify"]["runs"][1]["tree"], "run": 3,
                          "paths": ["README.md", "docs/guide.md"], "tests": ["tests/test_docs.py"]})
        self.assertTrue(archived["facts"]["a"][0])
        self.assertIn("documents only since run 2", archived["facts"]["a"][1])
        self.assertIn("documents only since run 2", self.p.task_md(task))

    def test_e2e_is_still_owed_on_this_tree(self):
        self.project()
        self.green_then(mode=("--mode", "guarded", "--by", "test"))
        self.p.write("README.md", "# edited\n")
        self.p.ok("review", "--verdict", "pass", "--tier", "BALANCED", "--report", "-", stdin=CLEAN)
        self.p.ok(*self.DOC_RUN)
        done = self.p.run("close")
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertTrue(done.stderr.startswith("state.py: verify required"), done.stderr)
        self.assertIn("e2e on this tree", done.stderr)

    def test_review_closes_still_needs_a_full_suite(self):
        self.project()
        self.green_then(mode=("--mode", "guarded", "--by", "test"))
        self.p.ok("review", "--verdict", "pass_with_findings", "--tier", "BALANCED", "--report", "-", stdin=FINDINGS)
        self.p.write("README.md", "# edited\n")
        self.p.ok(*self.DOC_RUN)
        done = self.p.run("review", "--closes", "H1")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("stay open", done.stderr)


if __name__ == "__main__":
    unittest.main()
