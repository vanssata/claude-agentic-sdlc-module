#!/usr/bin/env python3
"""WP7 of parallel-light-workers (PLW-R19, D8, D12): `review --unlimited --by` lifts REVIEW_BUDGET for one task.

The lift is the human's: only past the budget, only from their own terminal or as the command they picked in the
dialog, never in an unattended run. After it a pass is an ordinary one, checked against its FINDINGS block;
SUITE_BUDGET stays."""

import json
import os
import shlex
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
import guard_harness  # noqa: E402  pylint: disable=wrong-import-position
import test_ai_task_state as tas  # noqa: E402  pylint: disable=wrong-import-position

LIFT = ("review", "--unlimited", "--by", "Rita Human")
BLOCKER = "FINDINGS\n[BLOCKER] B1 it loses data\nin_scope: yes\nVERDICT blockers_open\n"


class UnlimitedBase(tas.DialogBase):
    def review(self, verdict="blockers_open", report=tas.CLEAN, by=()):
        return self.p.run("review", "--verdict", verdict, "--tier", "BALANCED", "--report", "-", *by, stdin=report)

    def spend(self, passes=2, start=()):
        self.p.start("--mode", "guarded", "--by", "test", *start)
        for _ in range(passes):
            done = self.review()
            self.assertEqual(done.returncode, 0, done.stderr)

    def unlimited(self):
        return self.p.state()["review"].get("unlimited")

    def label(self, decision_id, n):
        decision = next(d for d in self.p.decisions() if d["id"] == decision_id)
        return next(o["label"] for o in decision["options"] if o["n"] == n)

    def argv(self, label):
        tokens = shlex.split(label)
        self.assertEqual(tokens[:4], ["python3", tas.STATE, "--root", self.p.root])
        return tokens[4:]

    def gate(self, command):
        """What the installed PreToolUse hook says to this command in the dialog's session."""
        env = {k: v for k, v in os.environ.items() if k not in ("AI_UNATTENDED", "AI_RUNTIME")}
        env.update(CLAUDECODE="1", CLAUDE_CODE_SESSION_ID=tas.DIALOG_SESSION, CLAUDE_CONFIG_DIR=self.p.home,
                   CLAUDE_CODE_SESSION_ATTENDED="1")
        payload = dict(guard_harness.bash(command, self.p.root), session_id=tas.DIALOG_SESSION, tool_use_id="toolu_run",
                       transcript_path="t.jsonl")
        _, out = guard_harness.run(["python3", "-I", "-S", os.path.join(ROOT, "hooks", "ai-guard.py")], payload, env=env,
                                   cwd=self.p.root)
        return guard_harness.decision(out)

    def lift(self):
        """The budget refusal, the human's pick of its second question, the picked command."""
        self.assertEqual(self.review().returncode, 6)
        self.assertEqual([d["id"] for d in self.p.decisions()], ["D1", "D2"])
        argv = self.argv(self.label("D2", 2))
        self.p.pick("D2", 2)
        return self.p.ok(*argv)


class TestBudgetAsToday(UnlimitedBase):
    """C2: what holds before and after the change."""

    def test_the_pass_past_the_budget_is_refused(self):
        self.spend()
        done = self.review("pass")
        self.assertEqual(done.returncode, 6)
        self.assertIn("REVIEW_BUDGET — 2 review passes; weight.json allows 2", done.stderr)
        self.assertEqual(self.p.state()["review"]["passes"], 2)

    def test_the_humans_verdict_needs_the_human(self):
        self.spend()
        self.assertEqual(self.review("pass", by=("--by", "ivan")).returncode, 5)

    def test_the_guard_denies_the_lift_without_a_pick(self):
        self.spend()
        env = {k: v for k, v in os.environ.items() if k != "AI_UNATTENDED"}
        for tail in (" review --unlimited --by ivan", " review --by=ivan --unlimited", " review --unl --b ivan"):
            for command in ("python3 %s --root %s%s" % (tas.STATE, self.p.root, tail), "S=%s; $S%s" % (tas.STATE, tail)):
                with self.subTest(command=command):
                    payload = guard_harness.bash(command, self.p.root)
                    _, out = guard_harness.run(guard_harness.guard("paths"), payload, env=env)
                    self.assertEqual(guard_harness.decision(out), "deny", out)


class TestLiftRefusals(UnlimitedBase):
    def refused(self, done, code, text):
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        self.assertIn(text, done.stdout + done.stderr)
        self.assertIsNone(self.unlimited())

    def test_before_the_budget_is_spent(self):
        self.spend(1)
        self.refused(self.in_pty(*LIFT), 1, "not spent")

    def test_without_a_pick(self):
        self.spend()
        self.refused(self.p.run(*LIFT), 5, "APPROVAL_REFUSED")

    def test_a_pick_for_another_command_does_not_lift(self):
        self.spend()
        self.review()
        self.p.pick("D1", 2)                                     # the human's own verdict
        self.refused(self.p.run(*LIFT), 5, "APPROVAL_REFUSED")

    def test_an_unattended_run(self):
        self.spend()
        self.refused(self.p.run(*LIFT, human=True), 5, "unattended")

    def test_an_unattended_run_with_a_terminal(self):
        """Review M1: a tty does not make an unattended run the human's."""
        self.spend()
        markers = ",".join(list(tas.rr_runtime.AGENT_MARKERS) + ["AI_RUNTIME"])
        self.refused(subprocess.run([sys.executable, "-c", tas.PTY_RUN, tas.STATE, self.p.root, markers,
                                     "AI_UNATTENDED=1", *LIFT], capture_output=True, text=True, check=False),
                     5, "unattended")

    def test_without_a_name_or_with_a_verdict(self):
        self.spend()
        self.refused(self.in_pty("review", "--unlimited"), 1, "--by")
        for extra in (("--verdict", "pass"), ("--tier", "STRONG"), ("--closes", "H1"), ("--report", "x"),
                      ("--focus", "security")):
            with self.subTest(extra=extra):
                self.refused(self.in_pty(*LIFT, *extra), 1, "--unlimited")

    def test_the_event_cannot_be_forged(self):
        self.spend()
        done = self.p.run("event", "review_budget_lifted","--detail", "x")
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(self.journal("review_budget_lifted"), [])


class TestLift(UnlimitedBase):
    def test_the_dialog_asks_two_questions(self):
        self.spend()
        done = self.review()
        self.assertEqual(done.returncode, 6)
        self.assertIn("DIALOG_PENDING D1 D2 ", done.stdout)
        self.assertEqual(done.stdout.count("DIALOG_PENDING"), 1)
        verdict, limit = self.payload(done)["questions"]
        self.assertEqual(len(verdict["options"]), 4)
        self.assertEqual(limit["options"][0]["label"], "Keep the limit — the next verdict stays mine")
        self.assertEqual(self.argv(limit["options"][1]["label"]), list(LIFT))
        self.assertIn("review limit for this task only", limit["options"][1]["description"])

    def test_a_pick_lifts_it_and_later_passes_are_ordinary(self):
        self.spend()
        self.lift()
        lifted = self.unlimited()
        self.assertEqual((lifted["by"], lifted["via"], lifted["at_pass"], lifted["budget_name"], lifted["pick"]),
                         ("Rita Human", "dialog", 2, "review_rounds_max", "C1"))
        [event] = self.journal("review_budget_lifted")
        self.assertEqual({k: event["data"][k] for k in ("by", "via", "at_pass", "budget_name", "rounds", "consent")},
                         {"by": "Rita Human", "via": "dialog", "at_pass": 2, "budget_name": "review_rounds_max",
                          "rounds": 2, "consent": "C1"})
        # An ordinary verdict is the reviewer's: no block, or a block that says otherwise, is refused.
        self.assertIn("FINDINGS block", self.review("pass", "").stderr)
        self.assertIn("blockers_open, not pass", self.review("pass", "FINDINGS\n[BLOCKER] B1 x\nin_scope: yes\n").stderr)
        for n in (3, 4, 5):
            done = self.review("blockers_open", BLOCKER)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn("pass %d of 2 · limit lifted by Rita Human at pass 2" % n, done.stdout)
        self.assertEqual(self.p.state()["review"]["passes"], 5)
        self.assertEqual(self.journal("human_set"), [])

    def test_keep_the_verdict_open_and_lift_through_the_gate(self):
        """Review H1: both answers are recorded; the guard takes them in question order, as the refusal prints."""
        self.spend()
        done = self.review()
        command = self.label("D2", 2)
        for decision_id, option in (("D1", 1), ("D2", 2)):
            self.p.pick(decision_id, option, tool_use_id="toolu_both")
        self.p.ok("decision", "settle", "--id", "D1")
        self.assertEqual(self.gate(command), "allow")
        self.p.ok(*self.argv(command))
        self.assertEqual((self.unlimited()["via"], self.p.decisions()), ("dialog", []))
        self.assertIn("in this order: D1, D2", done.stdout)

    def test_from_the_humans_terminal(self):
        self.spend()
        done = self.in_pty(*LIFT)
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertEqual(self.unlimited()["via"], "terminal")
        self.assertEqual(self.journal("review_budget_lifted")[0]["actor"], "human")
        self.assertEqual(self.review().returncode, 0)

    def test_both_questions_picked(self):
        """The human's verdict and the lift, in either order: each pick is spent, the verdict stays the human's."""
        for order in (("D1", "D2"), ("D2", "D1")):
            with self.subTest(order=order):
                self.p.close()
                self.p = tas.DialogProject()
                self.spend()
                self.review()
                commands = {d: self.argv(self.label(d, 2)) for d in order}
                for n, d in enumerate(order, 1):
                    self.p.pick(d, 2, order=n, tool_use_id="toolu_both")
                for d in order:
                    self.p.ok(*commands[d])
                self.assertEqual(self.p.decisions(), [])
                self.assertEqual(self.p.state()["review"]["status"], "passed")
                self.assertEqual(self.p.state()["review"]["log"][-1]["by"], "Rita Human")
                self.assertTrue(self.unlimited())

    def test_a_verdict_by_the_human_still_needs_the_human_after_the_lift(self):
        self.spend()
        self.lift()
        self.assertEqual(self.review("pass", by=("--by", "ivan")).returncode, 5)

    def test_the_batch_budget_is_lifted_too(self):
        self.spend(3, ("--batch",))
        self.lift()
        self.assertEqual(self.unlimited()["budget_name"], "batch.review_rounds_max")
        self.assertEqual(self.review().returncode, 0)
        self.p.ok("batch", "off", "--by", "ivan", "--why", "the standard loop from here")
        self.assertEqual(self.review().returncode, 0)           # the lift is the task's, not the loop's

    def test_the_suite_budget_is_unchanged(self):
        self.p.write(".ai/policies/weight.project.json", '{"tests":{"budget":"count"}}')
        self.spend()
        self.lift()
        for _ in range(2):
            self.p.ok("verify", "--scope", "suite")
        done = self.p.run("verify", "--scope", "suite")
        self.assertEqual(done.returncode, 6)
        self.assertIn("SUITE_BUDGET", done.stderr)

    def test_a_task_from_before_the_lift_existed(self):
        self.spend()
        state = self.p.state()
        state["review"].pop("unlimited", None)
        self.p.write(".ai/state/state.json", json.dumps(state))
        self.assertEqual(self.review().returncode, 6)
        self.p.ok("status")


class TestShown(UnlimitedBase):
    def test_status_handoff_and_record_name_the_lift(self):
        line = "limit lifted by Rita Human at pass 2"
        self.spend()
        self.p.ok("handoff")
        self.assertNotIn("limit lifted", self.p.ok("status").stdout + self.p.ok("handoff", "--print").stdout
                         + self.p.task_md(self.p.state()["task_id"]))
        self.lift()
        self.assertIn("review: blockers_open (2 of 2 · %s)" % line, self.p.ok("status").stdout)
        handoff = self.p.ok("handoff", "--print").stdout
        self.assertIn(line, handoff)
        self.assertLessEqual(len(handoff.splitlines()), 30)
        self.assertIn(line, self.p.task_md(self.p.state()["task_id"]))

    def test_batch_lines_name_the_lift(self):
        self.spend(3, ("--batch",))
        self.lift()
        line = "review 3/3 · limit lifted by Rita Human at pass 3"
        self.assertIn(line, self.p.ok("status").stdout)
        self.assertIn(line, self.p.ok("handoff", "--print").stdout)
        self.assertIn("review 3/2 · limit lifted", self.p.ok("batch", "off", "--by", "i", "--why", "w").stdout)


if __name__ == "__main__":
    unittest.main()
