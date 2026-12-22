#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
state.py's dialog and consent routes, split from tests/test_ai_task_state.py (R36 step 7c): decisions, the
consent ledger, the dialog route of the approval gate and the budgets, and deep JSON outside the state files.
The helpers are in tests/state_harness.py.
"""
import base64
import json
import os
import re
import shlex
import subprocess
import sys
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
from state_harness import CLEAN, DIALOG_SESSION, STATE, ZERO, DialogBase, DialogProject, stamp  # noqa: E402  pylint: disable=wrong-import-position
from rr_state import dialog as rr_dialog, fs as rr_fs, journal as rr_journal  # noqa: E402  pylint: disable=wrong-import-position
from rr_state import labels as rr_labels, ledger as rr_ledger, profile as rr_profile  # noqa: E402  pylint: disable=wrong-import-position
from rr_state import task as rr_task  # noqa: E402  pylint: disable=wrong-import-position


class TestDialogDecisions(DialogBase):  # pylint: disable=too-many-public-methods  # one test per case keeps failures named
    """R36.3, R36.4, R36.14, R36.15, R36.24: state.py alone prepares a decision;
    the ledger's lines settle it and are mirrored into the journal."""

    def test_decision_is_the_opening_sessions(self):
        """Q1 of T-2026-10-28-010: a decision records the session and runtime
        that opened it; `decision show` is that session's."""
        self.p.ok("decision", "open", "--kind", "commit", "--command", "git commit -m x")
        [opened] = self.p.decisions()
        self.assertEqual((opened["session"], opened["runtime"]), (DIALOG_SESSION, "claude"))
        self.assertIn("git commit -m x", self.p.ok("decision", "show").stdout)
        other = self.p.run("decision", "show", env={"CLAUDE_CODE_SESSION_ID": "another"})
        self.assertEqual(other.returncode, 1, other.stdout)
        self.assertIn("no open decision", other.stderr)

    def test_switch_off_falls_back(self):
        """R36.15: when the project turns the dialog off, an open decision falls
        back to the terminal route on the next run, journaled."""
        self.p.ok("decision", "open", "--kind", "commit", "--command", "git commit -m x")
        os.remove(os.path.join(self.p.root, ".ai", "policies", "dialog.json"))
        self.p.run("decision", "show")
        self.assertEqual(self.p.decisions(), [])
        self.assertEqual([(e["type"], e.get("effect")) for e in self.p.ledger()], [("settle", "fallback")])

    def read_only_ledger(self):
        path = os.path.join(self.p.root, ".ai", "state", "consent.jsonl")
        os.chmod(path, 0o444)
        if os.access(path, os.W_OK):
            self.skipTest("the ledger stays writable as root")

    def test_switch_off_keeps_the_decision_when_the_settle_cannot_be_written(self):
        """43ae-I4: a decision leaves decision.json only with its settle line."""
        self.p.ok("decision", "open", "--kind", "commit", "--command", "git commit -m x")
        self.p.append(type="use", id="C0", by="git-guard")
        self.read_only_ledger()
        os.remove(os.path.join(self.p.root, ".ai", "policies", "dialog.json"))
        self.p.run("decision", "show")
        self.assertEqual([d["id"] for d in self.p.decisions()], ["D1"])
        self.assertNotIn("settle", [e["type"] for e in self.p.ledger()])

    def test_used_picks_keep_the_decision_when_the_settle_cannot_be_written(self):
        self.p.ok("decision", "open", "--kind", "commit", "--command", "git commit -m x")
        cid = self.p.pick("D1", 2)
        self.p.append(type="use", id=cid, by="git-guard")
        self.read_only_ledger()
        self.p.run("decision", "show")
        self.assertEqual([d["id"] for d in self.p.decisions()], ["D1"])
        self.assertNotIn("settle", [e["type"] for e in self.p.ledger()])

    def test_decision_open_commit_validates_labels(self):
        for bad in ("git commit -m x; rm -rf ~", "git commit -m \"$(id)\"", "git commit -m a | tee x",
                    "git commit -m 'two\nlines'", "git commit -m a && git push origin main",
                    "git push --force origin main", "git push origin", "ls -la"):
            with self.subTest(label=bad):
                done = self.commit(bad)
                self.assertEqual(done.returncode, 6, done.stderr)
                self.assertIn("CONSENT_LABEL_INVALID", done.stderr)
        self.assertEqual(self.p.decisions(), [])
        other = self.p.run("decision", "open", "--kind", "approval", "--command", "git commit -m x")
        self.assertEqual(other.returncode, 1)
        self.assertIn("takes --kind commit", other.stderr)
        done = self.commit("git commit -m 'fix it' -- src/widget.py")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(done.stdout.startswith("DIALOG_PENDING D1 "), done.stdout)
        [question] = self.payload(done)["questions"]
        self.assertEqual((question["header"], question["multiSelect"]), ("Commit", False))
        self.assertEqual([o["label"] for o in question["options"]],
                         ["Not now — commit nothing", "git commit -m 'fix it' -- src/widget.py"])
        [decision] = self.p.decisions()
        self.assertEqual((decision["id"], decision["kind"], decision["opened_by"]), ("D1", "commit", "decision open"))
        self.assertLessEqual(len(decision["question"]), 1200)

    def test_the_switch_is_off_unless_everything_holds(self):
        rows = {"no session id": {"CLAUDE_CODE_SESSION_ID": ""},
                "unattended runtime": {"CLAUDE_CODE_SESSION_ATTENDED": "0"},
                "AI_UNATTENDED": {"AI_UNATTENDED": "1"}}
        for name, env in rows.items():
            with self.subTest(row=name):
                done = self.commit("git commit -m x", env=env)
                self.assertEqual(done.returncode, 1)
                self.assertIn("the dialog is off here", done.stderr)
        self.p.profile({"plan": "max", "dialog": {"tool": None}})
        self.assertIn("the dialog is off here", self.commit("git commit -m x").stderr)
        self.p.profile({"plan": "max", "dialog": {"tool": "AskUserQuestion"}})
        self.p.write(".ai/policies/dialog.json", json.dumps({"version": 1, "enabled": False}))
        self.assertIn("the dialog is off here", self.commit("git commit -m x").stderr)
        os.remove(os.path.join(self.p.root, ".ai", "policies", "dialog.json"))
        self.assertIn("the dialog is off here", self.commit("git commit -m x").stderr)
        self.assertEqual(self.p.decisions(), [])

    def test_two_opens_do_not_clobber(self):
        self.p.ok("decision", "open", "--kind", "commit", "--command", "git commit -m one")
        self.p.ok("decision", "open", "--kind", "commit", "--command", "git commit -m two")
        self.assertEqual([d["id"] for d in self.p.decisions()], ["D1", "D2"])
        shown = json.loads(self.p.ok("decision", "show", "--json").stdout)
        self.assertEqual([q["options"][1]["label"] for q in shown["questions"]],
                         ["git commit -m one", "git commit -m two"])
        only = json.loads(self.p.ok("decision", "show", "--id", "D2", "--json").stdout)
        self.assertEqual(len(only["questions"]), 1)

    def test_a_second_open_with_the_same_question_is_refused(self):
        """Risk afd2: two open decisions whose question text is one string can
        never be answered in the dialog, so the second open is refused."""
        self.p.ok("decision", "open", "--kind", "commit", "--command", "git commit -m one")
        done = self.commit("git commit -m one")
        self.assertEqual(done.returncode, 6, done.stdout + done.stderr)
        self.assertIn("DECISION_DUPLICATE", done.stderr)
        self.assertIn("D1", done.stderr)
        self.assertEqual([d["id"] for d in self.p.decisions()], ["D1"])

    def test_a_twin_ask_takes_the_file_route(self):
        """Risk 712d: a second ask with the same text opened a second decision
        the dialog could never answer; it now stays on the [Answer]: file route."""
        self.p.start()
        self.p.ok("ask", "Which cache?", "--option", "A: per locale", "--option", "B: global")
        done = self.p.run("ask", "Which cache?", "--option", "A: per locale", "--option", "B: global")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Q2 asked", done.stdout)
        self.assertNotIn("DIALOG_PENDING", done.stdout)
        self.assertIn("no dialog — DECISION_DUPLICATE", done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertEqual([d["id"] for d in self.p.decisions()], ["D1"])

    def test_a_twin_from_another_session_names_the_fallback(self):
        """Risk e3ae: decision show lists only this session's decisions, so a
        twin another session opened cannot be sent from here: the refusal names
        decision fallback --id and does not say to send it."""
        self.p.ok("decision", "open", "--kind", "commit", "--command", "git commit -m one")
        done = self.commit("git commit -m one", env={"CLAUDE_CODE_SESSION_ID": "another"})
        self.assertEqual(done.returncode, 6, done.stdout + done.stderr)
        self.assertIn("DECISION_DUPLICATE", done.stderr)
        self.assertIn("decision fallback --id D1", done.stderr)
        self.assertNotIn("send it", done.stderr)
        same = self.commit("git commit -m one")
        self.assertIn("send it", same.stderr, "the own session's twin can still be sent")
        self.assertEqual([d["id"] for d in self.p.decisions()], ["D1"])

    def test_four_open_max(self):
        self.p.ok("decision", "open", "--kind", "commit", "--command", "git commit -m a",
                  "--command", "git push origin main")
        for n in range(3):
            self.p.ok("decision", "open", "--kind", "commit", "--command", "git commit -m n%d" % n)
        done = self.commit("git commit -m five")
        self.assertEqual(done.returncode, 6)
        self.assertIn("DECISION_LIMIT", done.stderr)
        self.assertEqual(len(json.loads(self.p.ok("decision", "show", "--json").stdout)["questions"]), 4)

    def test_a_twin_at_the_limit_says_duplicate(self):
        """Risk 4f78: with four questions open, a twin of D2 said DECISION_LIMIT, and after
        settling one the retry said DECISION_DUPLICATE — the twin is named first."""
        self.p.ok("decision", "open", "--kind", "commit", "--command", "git commit -m a",
                  "--command", "git push origin main")
        for n in range(3):
            self.p.ok("decision", "open", "--kind", "commit", "--command", "git commit -m n%d" % n)
        done = self.commit("git commit -m n0")
        self.assertEqual(done.returncode, 6, done.stdout + done.stderr)
        self.assertIn("DECISION_DUPLICATE", done.stderr)
        self.assertIn("D2", done.stderr)
        self.assertNotIn("DECISION_LIMIT", done.stderr)
        self.assertEqual(len(json.loads(self.p.ok("decision", "show", "--json").stdout)["questions"]), 4)

    def test_show_with_nothing_open(self):
        done = self.p.run("decision", "show")
        self.assertEqual(done.returncode, 1)
        self.assertIn("no open decision", done.stderr)

    def test_decision_settle_choice(self):
        self.p.ok("decision", "open", "--kind", "commit", "--command", "git commit -m x")
        refused = self.p.run("decision", "settle", "--id", "D1")
        self.assertEqual(refused.returncode, 1)
        self.assertIn("nothing is recorded for D1", refused.stderr)
        cid = self.p.pick("D1", 1)
        out = self.p.ok("decision", "settle", "--id", "D1").stdout
        self.assertIn("D1 settled: Not now — commit nothing (defer)", out)
        self.assertEqual(self.p.decisions(), [])
        settle = self.p.ledger()[-1]
        self.assertEqual((settle["type"], settle["decision"], settle["pick"], settle["effect"]),
                         ("settle", "D1", cid, "defer"))
        self.assertFalse(os.path.exists(os.path.join(self.p.root, ".ai", "state", "decision.json")))

    def test_decision_show_survives_deep_decision_json(self):
        """A too-deep decision.json reads as a malformed one: die(), no traceback."""
        path = os.path.join(self.p.root, ".ai", "state", "decision.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        results = []
        for text in ("{not json", "[" * 200000):
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
            results.append(self.p.run("decision", "show"))
        malformed, deep = results  # pylint: disable=unbalanced-tuple-unpacking  # the loop above appends exactly two results
        self.assertNotIn("Traceback", deep.stderr)
        self.assertEqual(deep.returncode, malformed.returncode)
        self.assertIn("is unreadable", deep.stderr)

    def test_a_decline_settles_as_declined(self):
        self.p.ok("decision", "open", "--kind", "commit", "--command", "git commit -m x")
        self.p.append(type="decline", decision="D1", why="other_text")
        self.assertIn("declined", self.p.ok("decision", "settle", "--id", "D1").stdout)
        self.assertEqual(self.p.ledger()[-1]["effect"], "declined")

    def test_a_live_command_pick_is_run_not_settled(self):
        self.p.ok("decision", "open", "--kind", "commit", "--command", "git commit -m x")
        self.p.pick("D1", 2)
        done = self.p.run("decision", "settle", "--id", "D1")
        self.assertEqual(done.returncode, 1)
        self.assertIn("has a live pick: run it verbatim", done.stderr)
        self.assertIn("git commit -m x", done.stderr)

    def test_settle_pick_needs_terminal(self):
        self.p.ok("decision", "open", "--kind", "commit", "--command", "git commit -m x")
        done = self.p.run("decision", "settle", "--id", "D1", "--pick", "1")
        self.assertEqual(done.returncode, 5)
        self.assertIn("APPROVAL_REFUSED", done.stderr)
        command = self.in_pty("decision", "settle", "--id", "D1", "--pick", "2")
        self.assertEqual(command.returncode, 1, command.stdout)
        self.assertIn("run it in this terminal instead", command.stdout)
        human = self.in_pty("decision", "settle", "--id", "D1", "--pick", "1")
        self.assertEqual(human.returncode, 0, human.stdout)
        self.assertEqual(self.p.decisions(), [])
        self.assertEqual(self.p.ledger()[-1]["effect"], "defer")

    def test_fallback_prints_terminal_commands(self):
        self.p.ok("decision", "open", "--kind", "commit", "--command", "git commit -m x",
                  "--command", "git push origin main")
        self.assertEqual(self.p.run("decision", "fallback", "--id", "D1").returncode, 1)
        out = self.p.ok("decision", "fallback", "--id", "D1", "--why", "the recorder is not trusted").stdout
        self.assertIn("D1 falls back to the terminal", out)
        self.assertIn("\n  git commit -m x\n  git push origin main\n", out)
        self.assertEqual(self.p.decisions(), [])
        self.assertEqual(self.p.ledger()[-1]["effect"], "fallback")

    def test_used_picks_settle_the_decision(self):
        self.p.ok("decision", "open", "--kind", "commit", "--command", "git commit -m x")
        cid = self.p.pick("D1", 2)
        self.p.append(type="use", id=cid, by="git-guard")
        self.assertEqual(self.p.run("decision", "show").returncode, 1)
        self.assertEqual(self.p.decisions(), [])
        settle = self.p.ledger()[-1]
        self.assertEqual((settle["type"], settle["pick"], settle["effect"]), ("settle", cid, "approved"))

    def test_ledger_mirrored(self):
        self.p.start()
        self.p.ok("decision", "open", "--kind", "commit", "--command", "git commit -m x")
        self.assertEqual(self.journal("decision_opened")[0]["data"], {"decision": "D1", "kind": "commit",
                                                                       "options": 2})
        cid = self.p.pick("D1", 2)
        self.p.append(type="use", id=cid, by="git-guard")
        self.p.run("decision", "show")
        self.p.run("decision", "show")
        recorded, used, settled = (self.journal(e) for e in ("consent_recorded", "consent_used", "decision_settled"))
        self.assertEqual([len(recorded), len(used), len(settled)], [1, 1, 1])
        self.assertEqual(recorded[0]["data"]["id"], cid)
        self.assertEqual(recorded[0]["detail"], "git commit -m x")
        self.assertEqual(settled[0]["data"]["effect"], "approved")

    def test_a_task_mirrors_only_lines_after_its_start(self):
        self.p.append(type="decline", decision="D9", why="empty")
        self.p.start()
        self.p.append(type="decline", decision="D10", why="empty")
        self.p.run("decision", "show")
        self.assertEqual([e["data"]["decision"] for e in self.journal("decision_declined")], ["D10"])

    def test_consent_audit(self):
        transcript = os.path.join(self.p.tmp.name, "session.jsonl")
        with open(transcript, "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"type": "tool_use", "id": "toolu_real"}) + "\n")
        self.p.ok("decision", "open", "--kind", "commit", "--command", "git commit -m x",
                  "--command", "git push origin main")
        self.p.pick("D1", 2, tool_use_id="toolu_real", transcript=transcript)
        self.p.pick("D1", 3, order=2, tool_use_id="toolu_forged", transcript=transcript)
        self.p.pick("D1", 2, tool_use_id="toolu_nowhere")
        done = self.p.run("consent", "audit")
        self.assertEqual(done.returncode, 1)
        self.assertIn("C1 D1 ok\nC2 D1 mismatch\nC3 D1 unverifiable\n", done.stdout)
        rows = json.loads(self.p.run("consent", "audit", "--json").stdout)
        self.assertEqual([r["result"] for r in rows], ["ok", "mismatch", "unverifiable"])

    def test_consent_lists_live_picks(self):
        self.p.ok("decision", "open", "--kind", "commit", "--command", "git commit -m x")
        self.p.ok("decision", "open", "--kind", "commit", "--command", "git commit -m y")
        self.p.pick("D1", 2, session="another")
        self.p.pick("D2", 2)
        listed = json.loads(self.p.ok("consent", "--json").stdout)
        self.assertTrue(listed["dialog"])
        self.assertEqual([p["id"] for p in listed["live"]], ["C2"])
        self.assertIn("live picks: 1", self.p.ok("consent").stdout)

    def test_ask_opens_a_question_decision(self):
        self.p.start()
        done = self.p.ok("ask", "Which cache?", "--option", "A: per locale", "--option", "B: global",
                         "--recommend", "A")
        [question] = self.payload(done)["questions"]
        self.assertEqual(question["header"], "Q1")
        self.assertEqual([o["label"] for o in question["options"]],
                         ["Not now — leave it pending", "A — per locale", "B — global"])
        self.assertEqual(question["options"][1]["description"], "per locale (recommended)")
        [decision] = self.p.decisions()
        self.assertEqual((decision["kind"], decision["question_id"]), ("question", "Q1"))
        self.p.pick("D1", 2)
        out = self.p.ok("decision", "settle", "--id", "D1").stdout
        self.assertIn("Q1 answered", out)
        self.assertRegex(self.p.task_md(self.p.state()["task_id"]), r"\[Answer\]: A — by .+ via dialog at ")
        self.assertEqual(self.p.decisions(), [])
        self.assertNotIn("DIALOG_PENDING", self.p.ok("ask", "Four?", "--option", "A: a", "--option", "B: b",
                                                     "--option", "C: c", "--option", "D: d").stdout)

    def test_event_refuses_the_dialog_types(self):
        self.p.start()
        for event in ("decision_opened", "consent_recorded", "consent_used", "consent_voided",
                      "decision_declined", "decision_settled", "decision_fallback", "plan_drift"):
            with self.subTest(event=event):
                self.assertEqual(self.p.run("event", event).returncode, 5)


class TestDialogRoute(DialogBase):  # pylint: disable=too-many-public-methods  # one test per case keeps failures named
    """R36.10: human_route() takes the dialog when a live pick of this session is
    this very command; close and the budget refusals open the decisions (R36.3);
    the dialog off is today, byte for byte (R36.2)."""

    def full_gate(self, *extra):
        self.p.start("--mode", "full", "--by", "test")
        self.p.ok("verify", "--scope", "all")
        self.p.ok("review", "--verdict", "pass", "--tier", "STRONG", "--report", "-", stdin=CLEAN)
        return self.p.ok("close", *extra)

    def commit_preference(self, value):
        out = self.p.ok("choice", "session").stdout
        questions = json.loads(out.split(" ", 1)[1])["questions"]
        commit = next(q for q in questions if q["header"] == "Commit")
        letter = next(k for k, opt in zip("AB", commit["options"]) if opt["label"].startswith(value))
        self.p.ok("answer", "--session", "--via", "picker", commit["id"] + "=" + letter)

    def test_commit_never_opens_no_decision(self):
        self.commit_preference("never")
        self.p.start()
        self.p.ok("verify", "--scope", "all")
        command = "git commit -m 'fix it' -- src/widget.py"
        done = self.p.ok("close", "--commit-command", command)
        self.assertIn(command, done.stdout)
        self.assertNotIn("DIALOG_PENDING", done.stdout)
        self.assertEqual(self.p.decisions(), [])

    def test_commit_offer_after_close(self):
        self.commit_preference("offer")
        command = "git commit -m 'fix it' -- src/widget.py"
        args = ("--commit-command", command)
        ready = self.full_gate(*args)
        self.assertNotIn(command, ready.stdout)
        self.assertEqual([d["kind"] for d in self.p.decisions()], ["approval"])
        self.p.pick("D1", 2)
        self.p.ok(*self.argv(self.label("D1", 2)))
        done = self.p.ok("close", *args)
        self.assertFalse(self.p.in_flight())
        self.assertEqual(done.stdout.count("DIALOG_PENDING"), 1)
        self.assertLess(done.stdout.index(" closed "), done.stdout.index("DIALOG_PENDING"))
        [opened] = self.p.decisions()
        self.assertEqual((opened["kind"], opened["task"], self.label(opened["id"], 2)), ("commit", None, command))
        self.assertFalse(any(e.get("decision") == opened["id"] for e in self.p.ledger()))

    def test_failed_close_does_not_offer_commit(self):
        self.commit_preference("offer")
        self.p.start("--mode", "full", "--by", "test")
        for command in ("git push origin main", "git commit -m x && true", "git commit -m x"):
            done = self.p.run("close", "--commit-command", command)
            self.assertNotEqual(done.returncode, 0)
            self.assertTrue(self.p.in_flight())
            self.assertEqual(self.p.decisions(), [])
        self.p.ok("close", "--abandon", "--commit-command", "git commit -m x")
        self.assertEqual(self.p.decisions(), [])

    def test_close_rejects_non_commit_before_archive(self):
        self.p.start()
        self.p.ok("verify", "--scope", "all")
        done = self.p.run("close", "--commit-command", "git push origin main")
        self.assertEqual(done.returncode, 6)
        self.assertIn("CONSENT_LABEL_INVALID", done.stderr)
        self.assertTrue(self.p.in_flight())

    def test_task_scope_keeps_per_task_commit_dialog(self):
        self.commit_preference("never")
        self.p.write(".ai/policies/workers.json", json.dumps({"ask_scope": "task"}))
        self.p.start()
        self.p.ok("verify", "--scope", "all")
        done = self.p.ok("close", "--commit-command", "git commit -m x")
        self.assertEqual(done.stdout.count("DIALOG_PENDING"), 1)
        self.assertEqual([d["kind"] for d in self.p.decisions()], ["commit"])

    def test_oversized_command_can_close_without_offer(self):
        self.p.start()
        self.p.ok("verify", "--scope", "all")
        done = self.p.run("close", "--commit-command", "git commit -m " + "x" * 400)
        self.assertEqual(done.returncode, 6)
        self.assertTrue(self.p.in_flight())
        self.p.ok("close")
        self.assertFalse(self.p.in_flight())
        self.assertEqual(self.p.decisions(), [])

    def test_offer_without_dialog_is_a_suggestion(self):
        self.commit_preference("offer")
        self.p.start()
        self.p.ok("verify", "--scope", "all")
        done = self.p.ok("close", "--commit-command", "git commit -m x",
                         env={"CLAUDE_CODE_SESSION_ATTENDED": "0"})
        self.assertIn("Suggested commit: git commit -m x", done.stdout)
        self.assertEqual(self.p.decisions(), [])

    def name(self):
        return subprocess.run(["git", "-C", self.p.root, "config", "user.name"], capture_output=True, text=True,
                              check=False).stdout.strip() or os.environ.get("USER") or "human"

    def argv(self, label):
        """The label as the agent runs it: Project.run supplies interpreter, script and --root."""
        tokens = shlex.split(label)
        self.assertEqual(tokens[:4], ["python3", STATE, "--root", self.p.root])
        return tokens[4:]

    def label(self, decision_id, n):
        decision = next(d for d in self.p.decisions() if d["id"] == decision_id)
        return next(o["label"] for o in decision["options"] if o["n"] == n)

    def test_close_opens_approval_decision_when_dialog_on(self):
        done = self.full_gate()
        self.assertIn("ready for approval", done.stdout)
        self.assertNotIn("approve in your own terminal", done.stdout)
        self.assertIn("\nDIALOG_PENDING D1 — call AskUserQuestion", done.stdout)
        [question] = self.payload(done)["questions"]
        name = shlex.quote(self.name())
        self.assertEqual([o["label"] for o in question["options"]], [
            "Not now — leave the gate open",
            "python3 %s --root %s approve --by %s" % (STATE, self.p.root, name),
            "python3 %s --root %s reject --by %s --why 'rejected in the dialog'" % (STATE, self.p.root, name)])
        self.assertEqual((question["header"], question["multiSelect"]), ("Approve", False))
        self.assertIn("facts: (a) ", question["question"])
        [decision] = self.p.decisions()
        self.assertEqual((decision["kind"], decision["opened_by"], decision["task"]),
                         ("approval", "close", self.p.state()["task_id"]))
        self.assertIn("picks in the dialog (D1)", self.p.state()["next_action"])

    def test_close_prints_terminal_command_when_dialog_off(self):
        self.p.close()
        self.p = DialogProject(on=False)
        done = self.full_gate()
        self.assertIn("approve in your own terminal, then run close again:\n  python3 ", done.stdout)
        self.assertNotIn("DIALOG_PENDING", done.stdout)
        self.assertEqual(self.p.decisions(), [])

    def test_approve_via_dialog(self):
        self.full_gate()
        cid = self.p.pick("D1", 2)
        done = self.p.ok(*self.argv(self.label("D1", 2)))
        self.assertIn("(via dialog)", done.stdout)
        approved = self.journal("gate_approved")[-1]["data"]
        self.assertEqual((approved["via"], approved["consent"], approved["decision"], approved["tool_use_id"]),
                         ("dialog", cid, "D1", "toolu_%s" % cid))
        self.assertEqual([(e["type"], e.get("id") or e.get("effect")) for e in self.p.ledger()[-2:]],
                         [("use", cid), ("settle", "approved")])
        self.assertEqual(self.p.decisions(), [])
        self.p.ok("close")
        self.assertFalse(self.p.in_flight())

    def test_dialog_argv_must_equal_label(self):
        self.full_gate()
        self.p.pick("D1", 2)
        for args in (["approve", "--by", "someone else"], ["approve", "--by", self.name(), "--note", "x"]):
            with self.subTest(argv=args):
                done = self.p.run(*args)
                self.assertEqual(done.returncode, 5, done.stdout)
                self.assertIn("APPROVAL_REFUSED", done.stderr)
        argv = self.argv(self.label("D1", 2))
        for env in ({"CLAUDE_CODE_SESSION_ID": "another"}, {"CLAUDECODE": "1", "AI_RUNTIME": "codex"}):
            with self.subTest(env=env):
                self.assertEqual(self.p.run(*argv, env=env).returncode, 5)
        self.assertEqual([e["type"] for e in self.p.ledger()], ["pick"], "a refusal spends no pick")
        self.assertFalse(self.p.state()["human_approval"]["granted"])

    def test_a_deep_decision_json_counts_no_pick(self):
        """A live pick over a too-deep decision.json is no pick: valid_decisions
        reads it as a malformed one, the refusal, not a traceback."""
        self.full_gate()
        self.p.pick("D1", 2)
        self.p.pick("D1", 3)
        argvs = [self.argv(self.label("D1", n)) for n in (2, 3)]
        with open(os.path.join(self.p.root, ".ai", "state", "decision.json"), "w", encoding="utf-8") as fh:
            fh.write("[" * 200000)
        approve, reject = (self.p.run(*argv) for argv in argvs)
        self.assertNotIn("Traceback", approve.stderr)
        self.assertEqual(approve.returncode, 5, approve.stdout + approve.stderr)
        self.assertFalse(self.p.state()["human_approval"]["granted"])
        # a rejection needs no pick: it fails on the unreadable file as a malformed one does
        self.assertNotIn("Traceback", reject.stderr)
        self.assertIn("is unreadable", reject.stderr)

    def test_deep_state_files_read_as_malformed_ones(self):
        """A too-deep state.json, session.json or consent.jsonl line takes the
        path of a malformed one: no traceback."""
        self.full_gate()
        state_dir = os.path.join(self.p.root, ".ai", "state")
        for name, command in (("state.json", ("status",)),):
            path = os.path.join(state_dir, name)
            original = None
            if os.path.exists(path):
                with open(path, encoding="utf-8") as fh:
                    original = fh.read()
            try:
                results, left = [], []
                for text in ("{not json", "[" * 200000):
                    with open(path, "w", encoding="utf-8") as fh:
                        fh.write(text)
                    results.append(self.p.run(*command))
                    with open(path, encoding="utf-8") as fh:
                        left.append(fh.read() == text)
            finally:
                if original is None:
                    os.remove(path)
                else:
                    with open(path, "w", encoding="utf-8") as fh:
                        fh.write(original)
            with self.subTest(file=name):
                malformed, deep = results  # pylint: disable=unbalanced-tuple-unpacking  # the loop above appends exactly two results
                self.assertNotIn("Traceback", deep.stderr)
                self.assertEqual(deep.returncode, malformed.returncode)
                self.assertEqual(left, [True, True], "a corrupt %s is never replaced, deep or not" % name)

    def test_deep_session_json_reads_as_a_malformed_one(self):
        """Review M2 of T-2026-10-31-1529: read_session itself, not a command
        whose runtime marker skips it."""
        os.makedirs(os.path.join(self.p.root, ".ai", "state"), exist_ok=True)
        path = rr_fs.session_path(self.p.root)
        seen = []
        for text in ("{not json", "[" * 200000):
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
            seen.append(rr_fs.read_session(self.p.root))
        self.assertEqual(seen, [{}, {}])

    def test_deep_consent_line_reads_as_a_malformed_one(self):
        """Review L2 of T-2026-10-31-1529: a too-deep ledger line is skipped
        exactly as a torn one, between two good lines."""
        good = [json.dumps({"v": 1, "type": "use", "id": "C%d" % n, "by": "git", "at": stamp()}) for n in (1, 2)]
        path = os.path.join(self.p.tmp.name, "consent.jsonl")
        seen = []
        for bad in ("{not json", "[" * 200000):
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("\n".join([good[0], bad, good[1]]) + "\n")
            seen.append(rr_ledger.read_ledger(self.p.root, path))
        self.assertEqual(seen[1], seen[0])
        self.assertEqual([e["id"] for e in seen[1]], ["C1", "C2"])

    def test_deep_weight_table_reads_as_a_malformed_one(self):
        """Review M3 of T-2026-10-31-1529: weight, start and the handoff read
        .ai/policies/weight.json; deep takes the malformed path, no traceback."""
        commands = (("weight", "--files", "src/widget.py", "--goal", "g"),
                    ("start", "--goal", "g", "--workflow", "feature", "--files", "src/widget.py",
                     "--tests", "tests/test_widget.py") + tuple(ZERO))
        results = {}
        for text in ("{not json", "[" * 200000):
            self.p.write(".ai/policies/weight.project.json", text)
            results[text[:1]] = [self.p.run(*command) for command in commands]
        for n, command in enumerate(commands):
            with self.subTest(command=command[0]):
                malformed, deep = results["{"][n], results["["][n]
                self.assertNotIn("Traceback", deep.stderr)
                self.assertEqual(deep.returncode, malformed.returncode)
                self.assertIn("cannot read the weight table", malformed.stderr)
                self.assertIn("cannot read the weight table", deep.stderr)

    def test_reject_with_an_unreadable_decision_file_writes_nothing(self):
        """Risk 5580: reject reads decision.json before it records anything, so
        a malformed or too-deep file refuses the rejection whole."""
        self.full_gate()
        path = os.path.join(self.p.root, ".ai", "state", "decision.json")
        task_md = os.path.join(self.p.root, ".ai", "reports", self.p.state()["task_id"], "task.md")

        def recorded():
            with open(task_md, encoding="utf-8") as fh:
                return self.p.state()["human_approval"], fh.read()

        for text in ("{not json", "[" * 200000):
            with self.subTest(text=text[:2]):
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(text)
                before = recorded()
                done = self.p.run("reject", "--by", "agent", "--why", "redo")
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn("decision.json is unreadable", done.stderr)
                self.assertNotIn("Traceback", done.stderr)
                self.assertEqual(recorded(), before, "nothing is recorded before the refusal")

    def test_an_expired_pick_is_no_pick(self):
        self.full_gate()
        self.p.pick("D1", 2, ago=200)
        self.assertEqual(self.p.run(*self.argv(self.label("D1", 2))).returncode, 5)

    def test_a_pick_does_not_outlive_its_gate(self):
        """Review H1: an approve label is the same string for every gate, so the
        pick for D1 (gate G1, the first tree) must not sign gate G2 on a changed
        tree after the agent rejected and closed again."""
        self.full_gate()
        label = self.label("D1", 2)
        self.p.pick("D1", 2)
        self.p.ok("reject", "--by", "agent", "--why", "redo")
        self.assertEqual([d["id"] for d in self.p.decisions()], [], "the rejection settles D1")
        self.p.write("src/widget.py", "x = 3\n")
        self.p.ok("verify", "--scope", "suite")
        self.p.ok("verify", "--scope", "e2e")
        self.p.ok("close")
        self.assertEqual([d["id"] for d in self.p.decisions()], ["D2"])
        self.assertEqual(self.label("D2", 2), label, "the same string — only the decision tells them apart")
        done = self.p.run(*self.argv(label))
        self.assertEqual(done.returncode, 5, done.stdout)
        self.assertFalse(self.p.state()["human_approval"]["granted"])
        self.assertNotIn("use", [e["type"] for e in self.p.ledger()])

    def test_a_dropped_decision_spends_no_pick(self):
        self.full_gate()
        self.p.pick("D1", 2)
        os.remove(os.path.join(self.p.root, ".ai", "state", "decision.json"))
        self.assertEqual(self.p.run(*self.argv(self.label_from_ledger())).returncode, 5)

    def label_from_ledger(self):
        return next(e["label"] for e in self.p.ledger() if e["type"] == "pick")

    def test_a_reoffer_after_expiry_is_live(self):
        """Review M1/M2: an expired pick of an earlier round blocks neither the new
        pick nor the decision's settling."""
        self.full_gate()
        self.p.pick("D1", 2, ago=200)
        cid = self.p.pick("D1", 2)
        self.p.ok(*self.argv(self.label("D1", 2)))
        self.assertEqual(self.journal("gate_approved")[-1]["data"]["consent"], cid)
        self.assertEqual(self.p.decisions(), [])

    def test_terminal_approval_settles_the_decision(self):
        self.full_gate()
        done = self.in_pty("approve", "--by", "ivan")
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertEqual(self.p.decisions(), [])
        self.assertEqual(self.p.ledger()[-1]["effect"], "approved")

    def test_rollback_line_follows_reversibility(self):
        """Review M3: the question states what the weight says about rollback."""
        facts = rr_dialog.task_facts
        state = {"task_id": "T-1", "goal": "g", "mode": "full", "verify": {"runs": []}, "review": {},
                 "weight": {"w": 8, "axes": {"reversibility": 2}, "evidence": {"reversibility": "deploy/x.yaml"}}}
        self.assertIn("rollback: git revert is not enough — reversibility 2: deploy/x.yaml",
                      facts(self.p.root, state))
        state["weight"]["axes"]["reversibility"] = 0
        self.assertIn("rollback: git revert", facts(self.p.root, state))

    def test_a_refusal_at_exit_4_writes_nothing(self):
        """Review L1: the dialog sync runs after the questions guard."""
        self.p.start()
        self.p.ok("ask", "Which?", "--option", "A: a", "--option", "B: b", "--option", "C: c", "--option", "D: d")
        self.p.append(type="decline", decision="D9", why="empty")
        path = self.p.state_file()
        with open(path, encoding="utf-8") as fh:
            before = fh.read()
        self.assertEqual(self.p.run("verify", "--scope", "suite").returncode, 4)
        with open(path, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), before)

    def test_a_decline_after_a_choice_wins(self):
        """Review L4: the human's last answer decides."""
        self.p.ok("decision", "open", "--kind", "commit", "--command", "git commit -m x")
        self.p.pick("D1", 1)
        self.p.append(type="decline", decision="D1", why="other_text")
        self.assertIn("declined", self.p.ok("decision", "settle", "--id", "D1").stdout)

    def test_irreversible_stays_terminal(self):
        self.p.start("--mode", "full_irreversible", "--by", "test")
        self.p.ok("verify", "--scope", "all")
        self.p.ok("review", "--verdict", "pass", "--tier", "STRONG", "--report", "-", stdin=CLEAN)
        done = self.p.ok("close")
        self.assertIn("approve in your own terminal", done.stdout)
        self.assertNotIn("DIALOG_PENDING", done.stdout)
        argv = ["approve", "--by", "me", "--confirm", "it drops nothing"]
        self.p.append(type="pick", id="C1", decision="D1", option=2, order=1, session=DIALOG_SESSION,
                      label="python3 %s --root %s %s" % (STATE, self.p.root, shlex.join(argv)),
                      expires_at=stamp(time.time() + 120))
        refused = self.p.run(*argv)
        self.assertEqual(refused.returncode, 5, refused.stdout)
        self.assertFalse(self.p.state()["human_approval"]["granted"])

    def test_label_with_quotes_round_trips(self):
        subprocess.run(["git", "-C", self.p.root, "config", "user.name", "Ivan \"Vanko\" O'Neil"], check=True)
        self.full_gate()
        label = self.label("D1", 2)
        self.assertIsNone(rr_labels.validate_label(label))
        self.p.pick("D1", 2)
        self.p.ok(*self.argv(label))
        self.assertEqual(self.p.state()["human_approval"]["granted_by"], "Ivan \"Vanko\" O'Neil")

    def test_reject_via_dialog_settles_declined(self):
        self.full_gate()
        cid = self.p.pick("D1", 3)
        self.p.ok(*self.argv(self.label("D1", 3)))
        self.assertEqual(self.journal("gate_rejected")[-1]["data"]["consent"], cid)
        self.assertEqual(self.p.ledger()[-1]["effect"], "declined")
        self.assertIsNotNone(self.p.state()["human_approval"]["rejected_at"])

    def test_not_now_keeps_the_gate_open(self):
        self.full_gate()
        self.p.pick("D1", 1)
        self.p.ok("decision", "settle", "--id", "D1")
        self.assertEqual(self.p.decisions(), [])
        self.assertIsNotNone(self.p.state()["human_approval"]["requested_at"])
        self.assertFalse(self.p.state()["human_approval"]["granted"])

    def test_suite_budget_opens_human_set(self):
        self.p.write(".ai/policies/weight.project.json", '{"tests":{"budget":"count"}}')
        self.p.start()
        self.p.ok("verify", "--scope", "suite")
        self.p.ok("verify", "--scope", "suite")
        done = self.p.run("verify", "--scope", "suite")
        self.assertEqual(done.returncode, 6)
        self.assertIn("SUITE_BUDGET", done.stderr)
        [question] = self.payload(done)["questions"]
        self.assertEqual(question["options"][0]["label"], "Keep the budget — stop here")
        label = self.label("D1", 2)
        self.assertEqual(self.argv(label), ["verify", "--scope", "suite", "--by", self.name()])
        cid = self.p.pick("D1", 2)
        self.p.ok(*self.argv(label))
        human = [e for e in self.journal("human_set") if e["data"].get("field") == "suite_runs"][-1]["data"]
        self.assertEqual((human["via"], human["consent"]), ("dialog", cid))

    def test_review_budget_opens_human_set(self):
        self.p.start("--mode", "guarded", "--by", "test")
        for _ in range(2):
            self.p.ok("review", "--verdict", "blockers_open", "--tier", "BALANCED", "--report", "-", stdin=CLEAN)
        done = self.p.run("review", "--verdict", "pass", "--tier", "BALANCED", "--report", "-", stdin=CLEAN)
        self.assertEqual(done.returncode, 6)
        question, _limit = self.payload(done)["questions"]         # the limit's own cases: test_review_unlimited.py
        self.assertEqual(len(question["options"]), 4)
        label = self.label("D1", 2)
        self.assertEqual(self.argv(label), ["review", "--verdict", "pass", "--tier", "BALANCED", "--by", self.name()])
        self.p.pick("D1", 2)
        self.p.ok(*self.argv(label))
        self.assertEqual(self.journal("human_set")[-1]["data"]["via"], "dialog")
        self.assertEqual(self.p.state()["review"]["status"], "passed")

    def test_lowering_start_mode_opens_human_set(self):
        args = ["start", "--goal", "tweak the widget", "--workflow", "feature", "--files", "src/widget.py",
                "--tests", "tests/test_widget.py", "--declare", "behaviour=2:x", "--declare", "domain=2:x",
                "--declare", "novelty=0:x", "--mode", "light", "--by", "test"]
        done = self.p.run(*args)
        self.assertEqual(done.returncode, 5)
        self.assertIn("APPROVAL_REFUSED — lowering the mode", done.stderr)
        [decision] = self.p.decisions()
        self.assertEqual((decision["kind"], decision["opened_by"], decision["task"]), ("human_set", "start --mode", None))
        self.assertEqual(self.argv(self.label("D1", 2)), args)
        self.p.pick("D1", 2)
        self.p.ok(*args)
        self.assertEqual(self.p.state()["mode"], "light")
        self.assertEqual(self.journal("mode_set")[-1]["data"]["via"], "dialog")


class TestDeepJsonOutsideState(DialogBase):
    """A JSON file or argument nested past the parser's stack takes the path of
    a malformed one (RecursionError, not ValueError): same outcome, no traceback."""

    DEEP = "[" * 200000

    def same_outcome(self, malformed, deep):
        self.assertNotIn("Traceback", deep.stderr)
        self.assertEqual(deep.returncode, malformed.returncode)
        self.assertEqual(deep.stdout, malformed.stdout)
        reason = r"( \(|: )(Expecting|Stack overflow|maximum recursion).*"   # only the parser's words differ
        self.assertEqual(re.sub(reason, "", deep.stderr, flags=re.S), re.sub(reason, "", malformed.stderr, flags=re.S))

    def write_at(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_journal_line(self):
        self.p.start()
        task_id = self.p.state()["task_id"]
        path = os.path.join(self.p.root, ".ai", "reports", task_id, "events.jsonl")
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("{not json\n" + self.DEEP + "\n")
        events, skipped = rr_journal.read_journal(self.p.root, task_id)
        self.assertEqual(skipped, 2, "the malformed and the deep line are both skipped")
        self.assertTrue(events)

    def test_sealed_task_line(self):
        base = os.path.join(self.p.root, ".ai", "memory")
        good = json.dumps({"kind": "task", "task": "T-sealed"}, separators=(",", ":"))
        self.write_at(os.path.join(base, "a.jsonl"),
                      '{"kind":"task", not json\n{"kind":"task","x":' + self.DEEP + "\n" + good + "\n")
        self.assertEqual(rr_task.sealed_task_ids(self.p.root), {"T-sealed"})

    def test_quota_file(self):
        gate = os.path.join(self.p.home, "state", "runtime-gate.json")
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": self.p.home}):
            self.write_at(gate, "{not json")
            malformed = rr_profile.read_quota("claude")
            self.write_at(gate, self.DEEP)
            self.assertEqual(rr_profile.read_quota("claude"), malformed)
        self.assertIsNone(malformed)

    def test_json_object_file(self):
        path = os.path.join(self.p.tmp.name, "obj.json")
        self.write_at(path, "{not json")
        malformed = rr_profile.read_json_object(path)
        self.write_at(path, self.DEEP)
        self.assertEqual(rr_profile.read_json_object(path), malformed)
        self.assertIsNone(malformed)

    def test_jwt_payload(self):
        def token(text):
            return "h.%s.s" % base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")
        self.assertEqual(rr_profile.jwt_plan_type(token(self.DEEP)), rr_profile.jwt_plan_type(token("{not json")))
        self.assertEqual(rr_profile.jwt_plan_type(token(self.DEEP)), "")

    def test_event_data_argument(self):
        self.p.start()
        deep = "[" * 100000                # one argument is capped at 128 KiB; the parser fails from ~70000
        malformed = self.p.run("event", "note", "--data", "{not json")
        self.assertNotEqual(malformed.returncode, 0)
        self.same_outcome(malformed, self.p.run("event", "note", "--data", deep))

    def test_ask_batch_file(self):
        self.p.start()
        path = os.path.join(self.p.tmp.name, "batch.json")
        self.write_at(path, "{not json")
        malformed = self.p.run("ask", "--batch", path)
        self.assertNotEqual(malformed.returncode, 0)
        self.write_at(path, self.DEEP)
        self.same_outcome(malformed, self.p.run("ask", "--batch", path))

    def test_plan_file(self):
        path = os.path.join(self.p.tmp.name, "plan.json")
        outcomes = []
        for text in ("{not json", self.DEEP):
            self.write_at(path, text)
            outcomes.append(self.p.run("start", "--goal", "g", "--workflow", "feature", "--files", "src/widget.py",
                                       "--plan-file", path, *ZERO))
        self.assertNotEqual(outcomes[0].returncode, 0)
        self.same_outcome(outcomes[0], outcomes[1])

    def test_ledger_valid_deep_valid(self):
        """The deep line is skipped by both ledger readers and the valid lines around
        it count: read_ledger returns two entries, mirror_ledger journals two events
        and moves the cursor past all three lines, the settle sees the decline."""
        self.p.start()
        self.p.ok("decision", "open", "--kind", "commit", "--command", "git commit -m x")
        self.p.pick("D1", 1)
        ledger = os.path.join(self.p.root, ".ai", "state", "consent.jsonl")
        with open(ledger, "a", encoding="utf-8") as fh:
            fh.write(self.DEEP + "\n")
        self.p.append(type="decline", decision="D1", why="other_text")
        with open(ledger, "rb") as fh:
            size = len(fh.read())
        self.assertEqual([e["type"] for e in rr_ledger.read_ledger(self.p.root)], ["pick", "decline"])
        task_id = self.p.state()["task_id"]

        def mirrored():
            return [e["event"] for e in self.p.events(task_id) if e["event"] in ("consent_recorded", "decision_declined")]
        self.assertEqual(mirrored(), [])
        settled = self.p.run("decision", "settle", "--id", "D1")
        self.assertEqual(settled.returncode, 0, settled.stderr)
        self.assertNotIn("Traceback", settled.stderr)
        self.assertIn("declined", settled.stdout)
        self.assertEqual(mirrored(), ["consent_recorded", "decision_declined"])
        self.assertEqual(self.p.state()["dialog"]["ledger_pos"], size)
        self.assertEqual(self.p.decisions(), [])


if __name__ == "__main__":
    unittest.main()
