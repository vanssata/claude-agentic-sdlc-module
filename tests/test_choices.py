#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
WP4a of parallel-light-workers (PLW-R1, R3-R6, R11, R18, R20, R21, R24): `state.py choice`, keyed questions,
`start --from-topic/--choice`. The pick lives in state.choices (a task) or in the topic's questions file; every
answer route records it through choices.record_answer; an `X:` answer leaves the key unresolved."""

import json
import os
import sys
import unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
sys.path.insert(0, os.path.join(ROOT, "skills", "ai-task"))
import test_ai_task_state as tas  # noqa: E402  pylint: disable=wrong-import-position
import state  # noqa: E402,F401  pylint: disable=wrong-import-position,unused-import  # sets rr_state.fs.ENTRY
from rr_state import questions as rr_questions  # noqa: E402  pylint: disable=wrong-import-position

WHO = ("--by", "Rita", "--why", "test")


class Base(unittest.TestCase):
    def setUp(self):
        self.p = tas.DialogProject(on=False)
        self.addCleanup(self.p.close)

    def defaults(self, **kwargs):
        self.p.write(".ai/policies/workers.json", json.dumps(dict({"version": 1}, **kwargs)))

    def ask(self, kind, stage, *extra):
        return self.p.ok("choice", "ask", "--kind", kind, "--stage", stage, *extra)

    def first(self, done):
        return done.stdout.split("\n")[0]

    def answer(self, *assignment, via="prose"):
        return self.p.ok("answer", *assignment, "--by", "Rita", "--via", via)

    def choices(self):
        return self.p.state().get("choices")

    def questions(self):
        return rr_questions.parse_questions(os.path.join(self.p.root, ".ai", "reports", self.p.state()["task_id"], "task.md"))[1]


class TestSessionChoices(Base):
    def picker(self, **kwargs):
        out = self.p.ok("choice", "session", **kwargs).stdout
        self.assertTrue(out.startswith("SESSION_CHOICES_ASK "), out)
        return json.loads(out.split(" ", 1)[1])["questions"]

    def test_session_pick_asked_once(self):
        self.defaults(preselect={"workers": "on"}, commit="never")
        questions = self.picker()
        self.assertEqual([q["header"] for q in questions], ["Workers", "Research", "Simplify", "Commit"])
        self.assertEqual([q["options"][0]["label"] for q in questions],
                         [v + " (Recommended)" for v in ("on", "off", "skip", "never")])
        ids = [q["id"] + "=A" for q in questions]
        self.assertNotEqual(self.p.run("answer", "--session", *ids).returncode, 0)
        self.p.ok("answer", "--session", "--via", "picker", *ids[:2])
        self.assertEqual(self.picker(), questions[2:])
        self.p.ok("answer", "--session", "--via", "picker", *ids[2:])
        self.assertIn("SESSION_CHOICES workers=on research=off simplify=skip commit=never",
                      self.p.ok("choice", "session").stdout)
        path, = Path(self.p.root, ".ai/state/sessions").glob("*.json")
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.p.decisions())
        self.p.start()
        self.assertIn("source=session:" + tas.DIALOG_SESSION, self.ask("workers", "build").stdout)
        self.assertEqual(self.choices()["session"]["values"]["workers"], "on")
        self.p.ok("choice", "set", "workers=off", *WHO)
        self.assertIn("workers=off source=pick", self.ask("workers", "build").stdout)
        self.p.ok("choice", "session", "--reset")
        self.assertFalse(path.exists())
        self.assertNotEqual(questions[0]["id"], self.picker()[0]["id"])
        self.assertNotEqual(self.p.run("answer", "--session", "--via", "picker", *ids).returncode, 0)

    def test_closing_preferences_expire_and_reset(self):
        questions = self.picker()
        self.p.ok("answer", "--session", "--via", "picker", *(q["id"] + "=A" for q in questions))
        self.p.start()
        self.p.ok("verify", "--scope", "all")
        self.p.ok("close")
        env = {"CLAUDE_CODE_SESSION_ID": "second"}
        self.p.ok("handoff", "--print", "--reason", "session-start", env=env)
        self.assertIn("SESSION_CHOICES workers=", self.p.ok("choice", "session", env=env).stdout)
        records = Path(self.p.root, ".ai/state/sessions")
        path, = [p for p in records.glob("*.json") if "closed_at" in json.loads(p.read_text())]
        data = json.loads(path.read_text())
        data["closed_at"] = "2020-01-01T00:00:00Z"
        path.write_text(json.dumps(data))
        self.assertEqual(len(self.picker(env=env)), 4)
        self.p.ok("choice", "session", "--reset", env=env)
        self.assertFalse(path.exists())

    def test_only_valid_new_thread_consumes_reference(self):
        questions = self.picker()
        self.p.ok("answer", "--session", "--via", "picker", *(q["id"] + "=A" for q in questions))
        self.p.start()
        self.p.ok("verify", "--scope", "all")
        self.p.ok("close")
        args = ("handoff", "--print", "--reason", "session-start")
        for sid in ("", "../escape"):
            self.assertFalse(self.p.ok(*args, env={"CLAUDE_CODE_SESSION_ID": sid}).stdout)
        dest = {"runtime": "codex", "env": {"CODEX_THREAD_ID": "codex-next"}}
        self.assertIn("Closing handoff", self.p.ok(*args, **dest).stdout)
        self.assertIn("SESSION_CHOICES workers=", self.p.ok("choice", "session", **dest).stdout)

    def test_closing_reference_respects_source_reset_and_destination_picks(self):
        for reset in (True, False):
            with self.subTest(reset=reset):
                self.p.ok("choice", "session", "--reset")
                questions = self.picker()
                self.p.ok("answer", "--session", "--via", "picker", *(q["id"] + "=A" for q in questions))
                self.p.start()
                self.p.ok("verify", "--scope", "all")
                self.p.ok("close")
                receipt = Path(self.p.root, ".ai/state/sessions/closing.json")
                self.assertFalse({"values", "commands", "picks", "approval"} & json.loads(receipt.read_text()).keys())
                env = {"CLAUDE_CODE_SESSION_ID": "second"}
                if reset:
                    self.p.ok("choice", "session", "--reset")
                else:
                    existing = self.picker(env=env)
                self.p.ok("handoff", "--print", "--reason", "session-start", env=env)
                if reset:
                    self.assertEqual(len(self.picker(env=env)), 4)
                else:
                    self.assertEqual(self.picker(env=env), existing)

    def test_session_runtime_and_fallback(self):
        for sid in ("", "../escape"):
            self.assertIn("SESSION_CHOICES_TASK", self.p.ok("choice", "session",
                          env={"CLAUDE_CODE_SESSION_ID": sid}).stdout)
        self.assertFalse(Path(self.p.root, ".ai/state/sessions").exists())
        env = {"CODEX_THREAD_ID": tas.DIALOG_SESSION}
        first = self.picker(runtime="codex", env=env)
        self.assertEqual(len(first), 3)
        self.p.ok("answer", "--session", "--via", "picker", *(q["id"] + "=B" for q in first),
                  runtime="codex", env=env)
        self.assertEqual([q["header"] for q in self.picker(runtime="codex", env=env)], ["Commit"])
        self.assertEqual(len(self.picker()), 4)

    def test_dispatch_reads_only_the_current_session(self):
        self.defaults(adaptive="on")
        questions = self.picker()
        self.p.ok("answer", "--session", "--via", "picker", *(q["id"] + "=A" for q in questions))
        self.p.start()
        self.ask("workers", "build")

        def reason(sid):
            output = self.p.ok("steps", "--json", env={"CLAUDE_CODE_SESSION_ID": sid}).stdout
            return json.loads(output)["dispatch"]["reason"]

        self.assertEqual(reason(tas.DIALOG_SESSION), "workers_off")
        self.assertEqual(reason(tas.DIALOG_SESSION + "-other"), "pending_choice")
        self.p.ok("choice", "session", "--reset")
        self.assertEqual(reason(tas.DIALOG_SESSION), "pending_choice")

    def test_dispatch_honors_explicit_runtime(self):
        self.defaults(adaptive="on")
        env = {"CODEX_THREAD_ID": "codex-123"}
        for runtime, letter in (("claude", "B"), ("codex", "A")):
            questions = self.picker(runtime=runtime, env=env)
            self.p.ok("answer", "--session", "--via", "picker", questions[0]["id"] + "=" + letter,
                      runtime=runtime, env=env)
        self.p.start()
        out = self.p.ok("--runtime", "codex", "steps", "--json", env=env).stdout
        self.assertEqual(json.loads(out)["dispatch"]["reason"], "workers_off")

    def test_session_picker_fallback(self):
        self.picker()
        self.p.ok("choice", "session", "--defer")
        self.assertIn("SESSION_CHOICES_TASK", self.p.ok("choice", "session").stdout)
        self.p.start()
        self.assertEqual(self.first(self.ask("workers", "build")), "CHOICE_ASK Q1 workers")
        self.assertFalse(self.p.decisions())

    def test_preference_transfer_expires_without_refresh(self):
        from datetime import datetime, timezone
        from rr_state.policy import preference_transfer
        root = self.p.root
        closed = "2026-12-21T12:00:00Z"
        values = dict(workers="on", research="off", simplify="skip", commit="offer")
        data = dict(project=os.path.realpath(root), values=values, decision="never copy", approval=True)
        now = datetime(2026, 12, 21, 15, 59, tzinfo=timezone.utc)
        carried = preference_transfer(root, data, closed, now)
        self.assertEqual(carried, dict(project=os.path.realpath(root), values=values, closed_at=closed))
        self.assertEqual(preference_transfer(root + "/other", data, closed, now), {})
        self.assertEqual(preference_transfer(root, carried, now.isoformat(), now.replace(hour=16, minute=0)), {})
        self.assertEqual(preference_transfer(root, data, "bad", now), {})

    def test_session_rejects_mixed_answers_and_untrusted_records(self):
        questions = self.picker()
        key = questions[0]["id"]
        for args in ((key + "=A", "other=B"), (key + "=B", "--by", "agent"), (key + "=X",)):
            self.assertNotEqual(self.p.run("answer", "--session", "--via", "picker", *args).returncode, 0)
            self.assertEqual(self.picker(), questions)
        path, = Path(self.p.root, ".ai/state/sessions").glob("*.json")
        doc = json.loads(path.read_text(encoding="utf-8"))
        doc["values"] = {"commit": "approve"}
        path.write_text(json.dumps(doc), encoding="utf-8")
        self.assertNotEqual(self.picker()[0]["id"], key)
        self.assertFalse(Path(self.p.root, ".ai/state/consent.jsonl").exists())

    def test_ask_scope_task_is_unchanged(self):
        self.p.start()
        before = self.p.ok("choice", "show", "--json").stdout
        self.defaults(ask_scope="task")
        self.assertEqual(self.p.ok("choice", "show", "--json").stdout, before)
        self.assertIn("SESSION_CHOICES_TASK", self.p.ok("choice", "session").stdout)
        self.assertEqual(self.first(self.ask("workers", "build")), "CHOICE_ASK Q1 workers")

    def test_resolve_order_with_session(self):
        from rr_state.choices import resolve
        session = {"values": {"workers": "on"}, "source": "session:12345678", "by": "Rita"}
        for entry, upgrade, free, source in (
                ({"stages": {"build": "off"}, "value": "on"}, True, True, "pick:build"),
                ({"value": "off"}, True, True, "pick"), ({}, True, True, "upgrade"),
                ({}, False, True, "plan:free"), ({}, False, False, "session:12345678")):
            res = resolve("workers", "build", {"workers": "off"}, {"workers": entry, "upgrade": upgrade},
                          free, session=session)
            self.assertEqual(res["source"], source)


class TestResolveOrder(unittest.TestCase):
    def test_wp0_workers_precedence(self):
        from rr_state.choices import resolve  # pylint: disable=import-outside-toplevel

        for entry, upgrade, free, setting, value, source, ask in (
                ({"stages": {"build": "off"}, "value": "on"}, True, True, "on", "off", "pick:build", None),
                ({"value": "on"}, True, True, "off", "on", "pick", None),
                ({"value": "every"}, True, True, "off", None, "pick:every", "workers.build"),
                ({}, True, True, "on", "off", "upgrade", None),
                ({}, False, True, "on", "off", "plan:free", None),
                ({}, False, False, "on", "on", "project:on", None),
                ({}, False, False, "ask", None, "ask", "workers")):
            with self.subTest(source=source):
                box = {"workers": entry, "upgrade": upgrade}
                result = resolve("workers", "build", {"workers": setting}, box, plan_free=free)
                self.assertEqual((result["value"], result["source"], result["ask"]), (value, source, ask))


class TestWorkersMatrix(Base):
    """PLW-R3, R4: project default x pick x stage."""

    def test_on_and_off_print_one_line_and_ask_nothing(self):
        for setting in ("on", "off"):
            with self.subTest(setting=setting):
                self.defaults(workers=setting)
                if not self.p.in_flight():
                    self.p.start()
                for stage in ("plan", "build"):
                    done = self.ask("workers", stage)
                    lines = done.stdout.strip().split("\n")
                    self.assertEqual(lines[0], "CHOICE workers=%s source=project:%s by=workers.json" % (setting, setting))
                    self.assertTrue(lines[1].startswith("change: python3 "), lines)
                    self.assertEqual(len(lines), 2)
                self.assertEqual(self.questions(), [])

    def test_ask_first_stage_asks_four_options_then_a_pick_is_one_line(self):
        self.p.start()
        self.assertEqual(self.first(self.ask("workers", "plan")), "CHOICE_ASK Q1 workers")
        question = self.questions()[0]
        self.assertEqual(question["key"], "workers")
        self.assertEqual([k for k, _ in question["options"]], ["A", "B", "C", "D"])
        self.assertIn("Up to 4 parallel light-model workers", question["question"])
        self.assertEqual(self.first(self.ask("workers", "plan")), "CHOICE_ASK Q1 workers")      # pending: not asked twice
        self.assertEqual(len(self.questions()), 1)
        self.answer("Q1=A")
        done = self.ask("workers", "build")
        self.assertEqual(self.first(done), "CHOICE workers=on source=pick by=Rita")
        self.assertEqual(len(done.stdout.strip().split("\n")), 2)
        self.assertEqual(self.choices()["workers"]["value"], "on")

    def test_every_asks_three_options_at_each_stage(self):
        self.p.start()
        self.ask("workers", "plan")
        self.answer("Q1=C")
        self.assertEqual(self.first(self.ask("workers", "plan")), "CHOICE_ASK Q2 workers")
        self.assertEqual([k for k, _ in self.questions()[1]["options"]], ["A", "B", "C"])
        self.assertEqual(self.questions()[1]["key"], "workers.plan")
        self.answer("Q2=B")
        self.assertEqual(self.first(self.ask("workers", "plan")), "CHOICE workers=off source=pick:plan by=Rita")
        self.assertEqual(self.first(self.ask("workers", "build")), "CHOICE_ASK Q3 workers")
        self.answer("Q3=C")                                          # on for the rest of the task
        self.assertEqual(self.first(self.ask("workers", "close")), "CHOICE workers=on source=pick by=Rita")

    def test_option_d_records_the_request_and_prints_the_command_without_writing_the_file(self):
        self.p.start()
        self.ask("workers", "plan")
        done = self.answer("Q1=D")
        self.assertIn("DEFAULT_REQUESTED workers=on — run it after the task closes: python3 ", done.stdout)
        self.assertIn("rr-setup/setup.py workers --set workers=on", done.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.p.root, ".ai", "policies", "workers.json")))
        self.assertTrue(self.choices()["workers"]["default_requested"])
        self.assertEqual(self.choices()["workers"]["value"], "on")


class TestResearchAndTogether(Base):
    def test_research_is_asked_at_every_stage_under_ask(self):
        self.p.start()
        for number, stage in enumerate(("intent", "spec", "plan"), 1):
            self.assertEqual(self.first(self.ask("research", stage)), "CHOICE_ASK Q%d research" % number)
            self.answer("Q%d=%s" % (number, "AB"[number % 2]))
        self.assertEqual([q["key"] for q in self.questions()], ["research.intent", "research.spec", "research.plan"])
        self.assertEqual(self.choices()["research"]["stages"], {"intent": "off", "spec": "on", "plan": "off"})
        self.assertEqual(self.first(self.ask("research", "spec")), "CHOICE research=on source=pick:spec by=Rita")

    def test_on_and_off_print_one_line(self):
        self.defaults(research="off")
        self.p.start()
        self.assertEqual(self.first(self.ask("research", "spec")), "CHOICE research=off source=project:off by=workers.json")

    def test_both_owed_are_created_together_and_share_one_dialog_call(self):
        self.p = tas.DialogProject()
        self.addCleanup(self.p.close)
        self.p.start()
        done = self.ask("workers,research", "plan")
        lines = done.stdout.split("\n")
        self.assertEqual(lines[:2], ["CHOICE_ASK Q1 workers", "CHOICE_ASK Q2 research"])
        self.assertEqual(len([line for line in lines if line.startswith("DIALOG_PENDING ")]), 1)
        payload = json.loads(lines[next(i for i, line in enumerate(lines) if line.startswith("DIALOG_PENDING ")) + 1])
        self.assertEqual(len(payload["questions"]), 2)
        self.assertEqual(len(payload["questions"][0]["options"]), 4)
        self.assertIn("Deep research before the plan of", payload["questions"][1]["question"])


class TestRoutesAndUnresolved(Base):
    def test_the_file_route_records_the_pick(self):
        self.p.start()
        self.ask("workers", "plan")
        path = os.path.join(self.p.root, ".ai", "reports", self.p.state()["task_id"], "task.md")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        self.p.write(os.path.relpath(path, self.p.root), text.replace("[Answer]:\n", "[Answer]: B\n", 1))
        self.p.ok("questions", "--sync", "--by", "Rita")
        self.assertEqual(self.choices()["workers"]["value"], "off")
        event = [e for e in self.p.events(self.p.state()["task_id"]) if e["event"] == "choice_set"][0]
        self.assertEqual((event["data"]["via"], event["actor"]), ("file", "human"))

    def test_the_picker_route_records_the_pick(self):
        self.p.start()
        self.ask("workers", "plan")
        self.answer("Q1=A", via="picker")
        self.assertEqual(self.choices()["workers"]["via"], "picker")

    def test_a_free_text_answer_leaves_the_key_unresolved_until_choice_set(self):
        self.p.start()
        self.ask("workers", "plan")
        self.answer("Q1=X:only for the build")
        self.assertIsNone((self.choices().get("workers") or {}).get("value"))
        done = self.ask("workers", "build")
        self.assertEqual(self.first(done), "CHOICE workers=unresolved source=unresolved by=-")
        self.assertEqual(len(self.questions()), 1)                  # not asked again
        done = self.p.ok("choice", "set", "workers=on", *WHO)
        self.assertEqual(done.stdout.strip(), "CHOICE workers=on source=choice set by=Rita")
        self.assertEqual(self.first(self.ask("workers", "build")), "CHOICE workers=on source=pick by=Rita")

    def test_choice_set_needs_a_name_a_reason_and_a_known_value(self):
        self.p.start()
        self.assertNotEqual(self.p.run("choice", "set", "workers=on").returncode, 0)
        done = self.p.run("choice", "set", "workers=maybe", *WHO)
        self.assertEqual(done.returncode, 2)
        self.assertIn("workers takes on, off, every", done.stderr)
        self.assertEqual(self.p.run("choice", "set", "workers=on", "--by", " ", "--why", "x").returncode, 2)

    def test_choice_set_cannot_be_forged_through_event(self):
        self.p.start()
        done = self.p.run("event", "choice_set", "--detail", "workers=on")
        self.assertEqual(done.returncode, 5)

    def test_a_stage_pick_by_choice_set(self):
        self.p.start()
        self.p.ok("choice", "set", "research=on", "--stage", "spec", *WHO)
        self.assertEqual(self.choices()["research"]["stages"], {"spec": "on"})
        self.assertEqual(self.first(self.ask("research", "spec")), "CHOICE research=on source=pick:spec by=Rita")

    def test_an_old_questions_file_parses_as_before(self):
        self.p.start()
        self.p.ok("ask", "Pick one", "--option", "A: one", "--option", "B: two")
        question = self.questions()[0]
        self.assertIsNone(question["key"])
        shown = json.loads(self.p.ok("questions", "--format", "json").stdout)
        self.assertNotIn("key", shown[0])
        self.assertNotIn("key:", self.p.task_md(self.p.state()["task_id"]))
        self.assertEqual(self.p.ok("answer", "Q1=A").returncode, 0)
        self.assertNotIn("choices", {k for k, v in (self.choices() or {}).items() if v})


class TestUpgradeAndPlan(Base):
    def test_a_task_started_before_the_picks_resolves_off_and_is_never_asked(self):
        self.p.start()
        data = self.p.state()
        del data["choices"]
        self.p.write(".ai/state/state.json", json.dumps(data))
        for kind, value in (("workers", "off"), ("research", "off"), ("simplify", "skip")):
            done = self.ask(kind, "close")
            self.assertEqual(self.first(done), "CHOICE %s=%s source=upgrade by=-" % (kind, value))
        self.assertEqual(self.questions(), [])
        self.assertNotIn("choices", self.p.state())

    def test_a_new_task_is_distinguishable(self):
        self.p.start()
        self.assertEqual(self.choices(), {})

    def test_a_pick_on_an_upgraded_task_keeps_its_other_kinds_off(self):
        self.p.start()
        data = self.p.state()
        del data["choices"]
        self.p.write(".ai/state/state.json", json.dumps(data))
        self.p.ok("choice", "set", "workers=on", *WHO)
        self.assertEqual(self.first(self.ask("workers", "build")), "CHOICE workers=on source=pick by=Rita")
        self.assertEqual(self.first(self.ask("research", "build")), "CHOICE research=off source=upgrade by=-")

    def test_codex_free_asks_neither_and_says_why(self):
        self.p.profile({"plan": "free", "profile": "free", "workers": {"level": "off"}, "tiers": {}})
        self.p.start(runtime="codex")
        for kind in ("workers", "research"):
            done = self.p.ok("choice", "ask", "--kind", kind, "--stage", "plan", runtime="codex",
                             env={"CODEX_HOME": self.p.home})
            lines = done.stdout.strip().split("\n")
            self.assertEqual(lines[0], "CHOICE %s=off source=plan:free by=profile" % kind)
            self.assertIn("no workers or research on this plan", lines[1])
        self.assertEqual(self.questions(), [])

    def test_no_task_and_no_topic_is_unrecorded(self):
        done = self.ask("workers,research", "plan")
        self.assertEqual(done.stdout.strip().split("\n"), ["CHOICE_UNRECORDED workers", "CHOICE_UNRECORDED research"])
        self.defaults(workers="on")
        self.assertEqual(self.first(self.ask("workers", "plan")), "CHOICE workers=on source=project:on by=workers.json")


class TestTopicAndStart(Base):
    SLUG = "demo"

    def topic_ask(self, kind, stage):
        return self.p.ok("choice", "ask", "--kind", kind, "--stage", stage, "--topic", self.SLUG)

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.p.root, "docs", "sdlc", "intent"))

    def test_a_topic_question_is_keyed_and_its_answers_carry_to_every_row_task(self):
        self.assertEqual(self.first(self.topic_ask("workers,research", "intent")), "CHOICE_ASK Q1 workers")
        self.p.ok("answer", "Q1=A", "Q2=B", "--topic", self.SLUG, "--via", "prose", "--by", "claude")
        self.assertEqual(self.first(self.topic_ask("workers", "spec")), "CHOICE workers=on source=pick by=claude")
        for _ in range(2):                                            # a second row-task of the same programme
            done = self.p.ok("start", "--from-topic", self.SLUG, "--goal", "row", "--workflow", "feature",
                             "--files", "src/widget.py", *tas.ZERO, "--mode", "light", "--by", "test", "--by", "test")
            picks = self.choices()
            self.assertEqual((picks["workers"]["value"], picks["workers"]["via"]), ("on", "topic"))
            self.assertEqual(picks["research"]["stages"], {"intent": "off"})
            self.assertIn("started", done.stdout)
            [event] = [e for e in self.p.events(self.p.state()["task_id"]) if e["event"] == "choice_set"][:1]
            self.assertEqual(event["data"]["source"], "topic:demo")
            self.p.ok("close", "--abandon")

    def test_choice_set_on_a_topic_answers_its_question(self):
        self.topic_ask("workers", "intent")
        self.p.ok("answer", "Q1=X:later", "--topic", self.SLUG, "--via", "prose")
        self.p.ok("choice", "set", "workers=off", "--topic", self.SLUG, *WHO)
        self.assertEqual(self.first(self.topic_ask("workers", "spec")), "CHOICE workers=off source=pick by=Rita")

    def test_start_choice_flags(self):
        self.p.start("--choice", "workers=every", "--choice", "research=off")
        picks = self.choices()
        self.assertEqual((picks["workers"]["value"], picks["research"]["value"]), ("every", "off"))
        self.assertEqual(picks["workers"]["via"], "start")

    def test_start_refuses_a_bad_choice_or_a_missing_topic(self):
        for extra, text in ((("--choice", "workers=maybe"), "--choice takes workers=on|off|every"),
                            (("--choice", "simplify=run"), "--choice takes"), (("--choice", "workers"), "--choice takes"),
                            (("--from-topic", "nope"), "--from-topic nope: there is no docs/sdlc/intent/nope.questions.md")):
            with self.subTest(extra=extra):
                done = self.p.run("start", "--goal", "g", "--workflow", "feature", "--files", "src/widget.py", *tas.ZERO, *extra)
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertIn(text, done.stderr)
                self.assertFalse(self.p.in_flight())

    def test_topic_mode_works_without_ai(self):
        import shutil  # pylint: disable=import-outside-toplevel
        shutil.rmtree(os.path.join(self.p.root, ".ai"))
        done = self.p.ok("choice", "ask", "--kind", "workers", "--stage", "intent", "--topic", self.SLUG)
        self.assertEqual(self.first(done), "CHOICE_ASK Q1 workers")


class TestSimplify(Base):
    def test_ask_blocks_close_with_exit_4_until_answered(self):
        self.p.start()
        self.assertEqual(self.first(self.ask("simplify", "close")), "CHOICE_ASK Q1 simplify")
        question = self.questions()[0]
        self.assertEqual((question["key"], [k for k, _ in question["options"]]), ("simplify", ["A", "B"]))
        done = self.p.run("close")
        self.assertEqual(done.returncode, 4, done.stdout + done.stderr)
        self.assertIn("QUESTIONS_PENDING", done.stderr)
        self.answer("Q1=B")
        self.assertEqual(self.choices()["simplify"]["value"], "skip")
        self.assertEqual(self.first(self.ask("simplify", "close")), "CHOICE simplify=skip source=pick by=Rita")

    def test_off_asks_nothing_and_on_runs_without_asking(self):
        self.defaults(simplify="off")
        self.p.start()
        self.assertEqual(self.first(self.ask("simplify", "close")), "CHOICE simplify=skip source=project:off by=workers.json")
        self.defaults(simplify="on")
        done = self.ask("simplify", "close")
        self.assertEqual(self.first(done), "CHOICE simplify=run source=project:on by=workers.json")
        self.assertEqual(self.questions(), [])
        self.assertIsNotNone(self.choices()["simplify"]["tree_before"])

    def test_a_run_pick_records_the_tree_and_done_records_the_files(self):
        self.p.start("--files", "src/widget.py,src/other.py")
        self.ask("simplify", "close")
        self.answer("Q1=A")
        simplify = self.choices()["simplify"]
        self.assertEqual(simplify["value"], "run")
        self.assertTrue(simplify["tree_before"])
        self.p.write("src/widget.py", "x = 2\n")
        self.p.ok("choice", "set", "simplify=done", *WHO)
        simplify = self.choices()["simplify"]
        self.assertEqual((simplify["value"], simplify["files_changed"]), ("done", ["src/widget.py"]))
        self.assertNotEqual(simplify["tree_after"], simplify["tree_before"])

    def test_done_without_run_is_refused(self):
        self.p.start()
        done = self.p.run("choice", "set", "simplify=done", *WHO)
        self.assertEqual(done.returncode, 1)
        self.assertIn("simplify=done follows simplify=run", done.stderr)


class TestDisplays(Base):
    def test_nothing_extra_without_a_pick(self):
        self.p.start()
        self.assertNotIn("choices", self.p.ok("status").stdout)
        self.assertNotIn("Choices", self.p.ok("handoff", "--print").stdout)
        self.assertNotIn("choices", self.p.task_md(self.p.state()["task_id"]))

    def test_picks_cap_and_simplify_show_in_status_handoff_and_task_md(self):
        self.p.start()
        self.ask("workers", "plan")
        self.answer("Q1=A")
        self.ask("workers", "build")
        for text in (self.p.ok("status").stdout, self.p.ok("handoff", "--print").stdout,
                     self.p.task_md(self.p.state()["task_id"])):
            self.assertIn("workers on by Rita · cap 4 (default:medium)", text)

    def test_choice_show_lists_each_kind_and_the_cap(self):
        self.p.start()
        text = self.p.ok("choice", "show").stdout
        self.assertIn("workers: ask · source ask", text)
        self.assertIn("cap: 4 (default:medium)", text)
        shown = json.loads(self.p.ok("choice", "show", "--json").stdout)
        self.assertEqual((shown["cap"]["n"], shown["legacy"]), (4, False))


class TestReviewFixes(Base):
    """Review 1: the printed change command works as printed (H1), a second simplify ask keeps the record (H2), an
    unattended run never stops on the shipped default (M3)."""

    def change(self, done, value):
        """Run the `change:` line of an ask's output, its `<a|b>` values narrowed to `value`."""
        line = next(l for l in done.stdout.split("\n") if l.startswith("change: "))
        words = line.split()
        words = words[words.index("set") + 2:words.index("--by")]
        kind = line.split(" set ")[1].split("=")[0]
        return self.p.ok("choice", "set", "%s=%s" % (kind, value), *words, *WHO)

    def test_a_stage_pick_is_changed_by_the_printed_command(self):
        self.p.start()
        self.ask("workers", "build")
        self.answer("Q1=C")
        self.ask("workers", "build")
        self.answer("Q2=A")                                        # workers for this stage
        done = self.ask("workers", "build")
        self.assertEqual(self.first(done), "CHOICE workers=on source=pick:build by=Rita")
        self.change(done, "off")
        self.assertEqual(self.first(self.ask("workers", "build")), "CHOICE workers=off source=pick:build by=Rita")

    def test_a_research_pick_is_changed_by_the_printed_command(self):
        self.p.start()
        self.ask("research", "spec")
        self.answer("Q1=A")
        done = self.ask("research", "spec")
        self.change(done, "off")
        self.assertEqual(self.first(self.ask("research", "spec")), "CHOICE research=off source=pick:spec by=Rita")

    def test_an_unscoped_set_clears_the_stage_values_it_supersedes(self):
        self.p.start()
        self.ask("workers", "build")
        self.answer("Q1=C")
        self.ask("workers", "build")
        self.answer("Q2=A")
        self.p.ok("choice", "set", "workers=off", *WHO)
        self.assertEqual(self.first(self.ask("workers", "build")), "CHOICE workers=off source=pick by=Rita")

    def test_a_topic_pick_is_changed_by_the_printed_command_and_the_newest_wins(self):
        os.makedirs(os.path.join(self.p.root, "docs", "sdlc", "intent"))

        def topic(kind, stage):
            return self.p.ok("choice", "ask", "--kind", kind, "--stage", stage, "--topic", "demo")

        topic("workers", "intent")
        self.p.ok("answer", "Q1=C", "--topic", "demo", "--via", "prose", "--by", "Rita")
        topic("workers", "spec")
        self.p.ok("answer", "Q2=C", "--topic", "demo", "--via", "prose", "--by", "Rita")     # on for the rest
        done = topic("workers", "plan")
        self.assertEqual(self.first(done), "CHOICE workers=on source=pick by=Rita")
        self.change(done, "off")
        self.assertEqual(self.first(topic("workers", "plan")), "CHOICE workers=off source=pick by=Rita")
        topic("research", "spec")
        self.p.ok("answer", "Q4=A", "--topic", "demo", "--via", "prose", "--by", "Rita")
        done = topic("research", "spec")
        self.change(done, "off")
        self.assertEqual(self.first(topic("research", "spec")), "CHOICE research=off source=pick:spec by=Rita")

    def test_asking_simplify_again_keeps_the_recorded_pass(self):
        self.p.start("--files", "src/widget.py")
        self.ask("simplify", "close")
        self.answer("Q1=A")
        before = dict(self.choices()["simplify"])
        self.p.write("src/widget.py", "x = 2\n")
        done = self.ask("simplify", "close")
        self.assertIn("already started", done.stdout)
        self.assertIn("choice set simplify=done", done.stdout)
        self.assertEqual({k: self.choices()["simplify"][k] for k in ("tree_before", "via", "by", "at")},
                         {k: before[k] for k in ("tree_before", "via", "by", "at")})
        self.p.ok("choice", "set", "simplify=done", *WHO)
        simplify = self.choices()["simplify"]
        self.assertEqual((simplify["value"], simplify["tree_before"], simplify["files_changed"]),
                         ("done", before["tree_before"], ["src/widget.py"]))

    def test_unattended_ask_resolves_off_without_a_question(self):
        self.p.start()
        done = self.p.ok("choice", "ask", "--kind", "workers,research", "--stage", "build", env={"AI_UNATTENDED": "1"})
        lines = done.stdout.split("\n")
        self.assertEqual(lines[0], "CHOICE workers=off source=unattended by=-")
        self.assertIn("unattended", lines[1])
        self.assertIn("CHOICE research=off source=unattended by=-", lines)
        done = self.p.ok("choice", "ask", "--kind", "simplify", "--stage", "close", env={"AI_UNATTENDED": "1"})
        self.assertEqual(self.first(done), "CHOICE simplify=skip source=unattended by=-")
        self.assertEqual(self.questions(), [])
        self.assertEqual(self.p.run("close", env={"AI_UNATTENDED": "1"}).returncode, self.p.run("close").returncode)
        self.defaults(workers="on")
        done = self.p.ok("choice", "ask", "--kind", "workers", "--stage", "build", env={"AI_UNATTENDED": "1"})
        self.assertEqual(self.first(done), "CHOICE workers=on source=project:on by=workers.json")


MAX = {"plan": "max", "tiers": {"STRONG": {"model": "opus"}, "EXPERT": {"model": "opus[1m]", "architect_model_with_fable": "fable[1m]"}}}
SAME = {"plan": "pro", "tiers": {"STRONG": {"model": "opus"}, "EXPERT": {"model": "opus"}}}
CODEX = {"plan": "pro", "tiers": {"STRONG": {"model": "gpt-6.2-sol"}, "EXPERT": {"model": "gpt-6.3-astra"}}}


class TestArchitect(Base):
    SLUG = "demo"

    def test_architect_hold_on_pending(self):
        self.p.write("docs/sdlc/intent/demo.md", "intent")
        self.p.profile(MAX)
        for question in ("First?", "Second?"):
            self.p.ok("ask", question, "--topic", self.SLUG, "--option", "A: Yes", "--option", "B: No")
        out = self.arch("--topic", self.SLUG).stdout
        self.assertIn("ARCHITECT_RUN no — pending questions: Q1,Q2", out)
        self.assertNotIn("CHOICE_ASK", out)
        self.p.ok("answer", "--topic", self.SLUG, "Q1=A", "Q2=B", "--by", "Rita")
        out = self.arch("--topic", self.SLUG).stdout
        self.assertIn("CHOICE_ASK Q3 architect", out)
        self.assertIn("ARCHITECT_RUN no — pending questions: Q3", out)

    def test_architect_skip_unchanged_input(self):
        intent = "docs/sdlc/intent/demo.md"
        facts = "docs/sdlc/specs/demo.facts.md"
        self.p.write(intent, "first")
        self.p.write(facts, "evidence")
        topic = ("--topic", self.SLUG)

        def launch():
            out = self.arch(*topic).stdout
            self.assertIn("ARCHITECT_RUN yes", out)
            return out.split("ARCHITECT_INPUT ")[1].splitlines()[0]

        def complete(token):
            self.p.ok("choice", "complete", *topic, "--input", token)
            self.assertIn("ARCHITECT_RUN no — input unchanged since", self.arch(*topic).stdout)

        first = launch()
        self.assertEqual(first, launch())
        complete(first)
        self.p.write(intent, "second")
        second = launch()
        self.assertNotEqual(first, second)
        self.assertNotEqual(self.p.run("choice", "complete", *topic, "--input", first).returncode, 0)
        complete(second)
        self.p.write(facts, "more evidence")
        complete(launch())
        self.p.ok("ask", "Which?", *topic, "--option", "A: Yes", "--option", "B: No")
        self.p.ok("answer", *topic, "Q1=A", "--by", "Rita")
        complete(launch())
        self.p.ok("answer", *topic, "Q1=B", "--by", "Rita")
        complete(launch())

    def test_architect_embedded_intent_and_work_key(self):
        spec = "docs/sdlc/specs/demo.md"
        self.p.write(spec, "# Demo\n## Intent\nFirst\n## Design\nDraft")
        topic = ("--topic", self.SLUG, "--work", "s1")
        token = self.arch(*topic).stdout.split("ARCHITECT_INPUT ")[1].splitlines()[0]
        self.p.write(spec, "# Demo\n## Intent\nFirst\n## Design\nDone")
        self.p.ok("choice", "complete", *topic, "--input", token)
        self.assertIn("input unchanged", self.arch(*topic).stdout)
        self.assertIn("ARCHITECT_RUN yes", self.arch("--topic", self.SLUG, "--work", "s2").stdout)
        self.p.write(spec, "# Demo\n## Intent\nSecond\n## Design\nDone")
        self.assertIn("ARCHITECT_RUN yes", self.arch(*topic).stdout)

    def test_architect_project_mandate_preserves_model_and_completion(self):
        self.p.profile(CODEX)
        codex = {"runtime": "codex", "env": {"CODEX_HOME": self.p.home}}
        self.p.write("docs/sdlc/intent/demo.md", "intent")
        topic = ("--topic", self.SLUG)
        args = (*topic, "--mode", "guarded", "--novelty", "1", "--project-requires-architect")
        prompt = self.arch(*args, **codex).stdout
        self.assertIn("CHOICE_ASK Q1 architect", prompt)
        self.assertIn("ARCHITECT_MODEL on=gpt-6.3-astra off=gpt-6.2-sol", prompt)
        self.assertIn("pending questions: Q1", self.arch(*args, **codex).stdout)
        self.p.ok("answer", *topic, "Q1=B", "--by", "Rita", **codex)
        out = self.arch(*args, **codex).stdout
        self.assertIn("ARCHITECT_RUN yes", out)
        token = out.split("ARCHITECT_INPUT ")[1].splitlines()[0]
        self.p.ok("choice", "complete", *topic, "--input", token, **codex)
        self.assertIn("input unchanged", self.arch(*args, **codex).stdout)

    def test_architect_spec_completion_after_rendering_decisions(self):
        path = "docs/sdlc/specs/demo.md"
        self.p.write(path, "## Intent\nExport records\n")
        args = ("--stage", "spec", "--topic", self.SLUG)
        out = self.p.ok("choice", "ask", "--kind", "architect", *args).stdout
        token = out.split("ARCHITECT_INPUT ")[1].splitlines()[0]
        self.p.write(path, "# Demo\n## Intent\nExport records\n\n### Decisions taken\n- CSV\n## Design\nStream")
        self.p.ok("choice", "complete", *args, "--input", token)
        self.assertIn("input unchanged", self.p.ok("choice", "ask", "--kind", "architect", *args).stdout)

    def test_architect_codex_guarded_no(self):
        self.p.write("docs/sdlc/intent/demo.md", "intent")
        self.defaults(architect="on")
        for mode, novelty, expected in (("guarded", 1, "no — codex: guarded, novelty 1"),
                                        ("light", 0, "no"), ("full", 0, "yes"), ("guarded", 2, "yes")):
            out = self.arch("--topic", self.SLUG, "--mode", mode, "--novelty", str(novelty), runtime="codex").stdout
            self.assertIn("ARCHITECT_RUN " + expected, out)
        self.p.start(runtime="codex")
        self.assertIn("ARCHITECT_RUN no", self.arch(runtime="codex").stdout)

    def test_codex_pro_choice_reports_both_resolved_models(self):
        self.p.profile(CODEX)
        self.p.start()
        self.assertIn("ARCHITECT_MODEL on=gpt-6.3-astra off=gpt-6.2-sol", self.arch().stdout)

    def arch(self, *extra, **kwargs):
        return self.p.ok("choice", "ask", "--kind", "architect", "--stage", "plan", *extra, **kwargs)

    def test_ask_asks_once_and_remembers_the_answer_at_another_stage(self):
        self.p.profile(MAX)
        self.p.start()
        done = self.arch()
        self.assertEqual(done.stdout.split("\n")[:2], ["CHOICE_ASK Q1 architect", "ARCHITECT_MODEL on=fable off=opus"])
        self.assertIn("Which model designs", done.stdout)
        self.assertIn("runs on fable (the plan's strongest) or on opus (STRONG)", self.questions()[0]["question"])
        question = self.questions()[0]
        self.assertEqual((question["key"], [k for k, _ in question["options"]]), ("architect", ["A", "B", "C"]))
        self.assertEqual(self.first(self.arch()), "CHOICE_ASK Q1 architect")
        self.assertEqual(len(self.questions()), 1)
        self.answer("Q1=B")
        later = self.p.ok("choice", "ask", "--kind", "architect", "--stage", "build")
        self.assertEqual(later.stdout.split("\n")[:2], ["CHOICE architect=off source=pick by=Rita", "ARCHITECT_MODEL on=fable off=opus"])
        self.assertEqual(len(self.questions()), 1)

    def test_a_project_setting_asks_nothing(self):
        self.p.profile(MAX)
        self.p.start()
        for setting in ("on", "off"):
            self.defaults(architect=setting)
            done = self.arch()
            self.assertEqual(self.first(done), "CHOICE architect=%s source=project:%s by=workers.json" % (setting, setting))
            self.assertIn("ARCHITECT_MODEL on=fable off=opus", done.stdout)
            self.assertIn("choice set architect=on|off", done.stdout)
        self.assertEqual(self.questions(), [])

    def test_equal_models_ask_nothing_even_with_the_setting_on(self):
        self.p.profile(SAME)
        self.p.start()
        self.defaults(architect="on")
        lines = self.arch().stdout.strip().split("\n")
        self.assertEqual(lines[:2], ["CHOICE architect=off source=plan:same by=profile", "ARCHITECT_MODEL on=opus off=opus"])
        self.assertIn("this plan's strongest model is the STRONG one", lines[2])
        self.assertFalse([line for line in lines if line.startswith("change:")])
        self.assertEqual(self.questions(), [])

    def test_no_profile_asks_nothing_about_models(self):
        self.p.start()
        done = self.arch()
        self.assertEqual(done.stdout.split("\n")[:2], ["CHOICE architect=off source=plan:same by=profile",
                                                       "ARCHITECT_MODEL on=STRONG off=STRONG"])
        self.assertEqual(self.questions(), [])

    def test_unattended_gives_off(self):
        self.p.profile(MAX)
        self.p.start()
        done = self.arch(env={"AI_UNATTENDED": "1"})
        self.assertEqual(done.stdout.split("\n")[:2], ["CHOICE architect=off source=unattended by=-", "ARCHITECT_MODEL on=fable off=opus"])
        self.assertEqual(self.questions(), [])

    def test_answer_c_requests_the_default_and_writes_no_workers_json(self):
        self.p.profile(MAX)
        self.p.start()
        self.arch()
        done = self.answer("Q1=C")
        self.assertRegex(done.stdout, r"DEFAULT_REQUESTED architect=on — run it after the task closes: python3 \S*setup\.py workers --set architect=on")
        self.assertEqual((self.choices()["architect"]["value"], self.choices()["architect"]["default_requested"]), ("on", True))
        self.assertFalse(os.path.exists(os.path.join(self.p.root, ".ai", "policies", "workers.json")))
        self.assertNotIn("DEFAULT_REQUESTED", self.answer("Q1=A").stdout)

    def test_models_of_the_max_and_codex_profiles(self):
        self.p.profile(MAX)
        self.p.start()
        self.assertIn("ARCHITECT_MODEL on=fable off=opus", self.arch().stdout.split("\n"))
        self.p.profile(CODEX)
        done = self.arch(runtime="codex", env={"CODEX_HOME": self.p.home})
        self.assertIn("ARCHITECT_MODEL on=gpt-6.3-astra off=gpt-6.2-sol", done.stdout.split("\n"))

    def test_new_claude_profile_keeps_the_context_suffix_in_the_choice(self):
        from rr_state import choices
        profile = {"routing_version": 2, "tiers": {
            "STRONG": {"model": "opus"},
            "EXPERT": {"model": "fable", "architect_model_with_fable": "fable[1m]"},
        }}
        self.assertEqual(choices.architect_models(profile), {"on": "fable[1m]", "off": "opus"})

    def test_an_upgraded_task_is_off_and_not_asked(self):
        self.p.profile(MAX)
        self.p.start()
        data = self.p.state()
        del data["choices"]
        self.p.write(".ai/state/state.json", json.dumps(data))
        done = self.arch()
        self.assertEqual(done.stdout.split("\n")[:2], ["CHOICE architect=off source=upgrade by=-", "ARCHITECT_MODEL on=fable off=opus"])
        self.assertEqual(self.questions(), [])

    def test_no_task_and_no_topic_is_unrecorded(self):
        self.p.profile(MAX)
        self.assertEqual(self.arch().stdout.strip().split("\n"), ["CHOICE_UNRECORDED architect", "ARCHITECT_MODEL on=fable off=opus", "ARCHITECT_RUN yes"])

    def test_it_is_asked_alone_and_takes_no_stage(self):
        self.p.start()
        done = self.p.run("choice", "ask", "--kind", "architect,workers", "--stage", "plan")
        self.assertEqual(done.returncode, 2)
        self.assertIn("architect", done.stderr)
        done = self.p.run("choice", "set", "architect=on", "--stage", "plan", *WHO)
        self.assertEqual(done.returncode, 2)
        self.assertIn("architect", done.stderr)

    def test_choice_set_and_show(self):
        self.p.profile(MAX)
        self.p.start()
        self.assertEqual(self.p.ok("choice", "set", "architect=on", *WHO).stdout.strip(),
                         "CHOICE architect=on source=choice set by=Rita")
        self.assertIn("architect: on · source pick by Rita", self.p.ok("choice", "show").stdout)
        self.assertEqual(self.first(self.arch()), "CHOICE architect=on source=pick by=Rita")

    def test_topic_pick_carries_to_a_task_and_start_choice_records_it(self):
        os.makedirs(os.path.join(self.p.root, "docs", "sdlc", "intent"))
        self.p.profile(MAX)
        done = self.p.ok("choice", "ask", "--kind", "architect", "--stage", "intent", "--topic", self.SLUG)
        self.assertEqual(done.stdout.split("\n")[:2], ["CHOICE_ASK Q1 architect", "ARCHITECT_MODEL on=fable off=opus"])
        self.p.ok("answer", "Q1=C", "--topic", self.SLUG, "--via", "prose", "--by", "claude")
        self.p.start("--from-topic", self.SLUG)
        picks = self.choices()["architect"]
        self.assertEqual((picks["value"], picks["via"], picks["default_requested"]), ("on", "topic", True))

    def test_topic_choice_set(self):
        os.makedirs(os.path.join(self.p.root, "docs", "sdlc", "intent"))
        self.p.ok("choice", "set", "architect=off", "--topic", self.SLUG, *WHO)
        self.p.start("--from-topic", self.SLUG)
        self.assertEqual(self.choices()["architect"]["value"], "off")

    def test_start_choice_flag(self):
        done = self.p.run("start", "--goal", "g", "--workflow", "feature", "--files", "src/widget.py", *tas.ZERO,
                          "--choice", "architect=maybe")
        self.assertEqual(done.returncode, 2)
        self.assertIn("--choice takes workers=on|off|every", done.stderr)
        self.assertIn("architect=on|off", done.stderr)
        self.p.start("--choice", "architect=on")
        picks = self.choices()["architect"]
        self.assertEqual((picks["value"], picks["via"]), ("on", "start"))


class TestChoiceFixes(Base):
    """The nine fixes of the choice commands: handoff claim, keyed --via self, choice set answering its question,
    the project-default command, the simplify line, the upgrade line and the equal-models architect."""
    SLUG = "demo"

    def topic_dir(self):
        os.makedirs(os.path.join(self.p.root, "docs", "sdlc", "intent"), exist_ok=True)

    def topic_ask(self, kind, stage):
        return self.p.ok("choice", "ask", "--kind", kind, "--stage", stage, "--topic", self.SLUG)

    def topic_text(self):
        with open(os.path.join(self.p.root, "docs", "sdlc", "intent", self.SLUG + ".questions.md"), encoding="utf-8") as fh:
            return fh.read()

    def by_id(self):
        return {q["id"]: q for q in self.questions()}

    def test_1_ask_on_a_handed_off_task_exits_7_and_writes_nothing(self):
        self.p.start()
        self.p.write(os.path.join(self.p.home, "skills", "ai-task", "state.py"), "")
        self.p.ok("handoff", "--to", "codex", "--why", "quota", env={"CODEX_HOME": self.p.home})
        before = self.p.state()
        done = self.p.run("choice", "ask", "--kind", "workers", "--stage", "plan")
        self.assertEqual(done.returncode, 7, done.stdout + done.stderr)
        self.assertIn("RUNTIME_HANDOFF_PENDING", done.stderr)
        self.assertEqual(self.p.state(), before)
        self.assertEqual(self.questions(), [])
        shown = self.p.run("choice", "show")
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertEqual(self.p.state(), before)

    def test_2_keyed_answer_via_self_is_refused_before_anything_is_written(self):
        self.topic_dir()
        self.topic_ask("workers", "intent")
        before = self.topic_text()
        done = self.p.run("answer", "Q1=A", "--topic", self.SLUG, "--via", "self", "--by", "claude")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("--via picker", done.stderr)
        self.assertIn("--via prose", done.stderr)
        self.assertEqual(self.topic_text(), before)

    def test_2_keyed_and_unkeyed_in_one_call_write_nothing_and_unkeyed_alone_is_accepted(self):
        self.topic_dir()
        self.topic_ask("workers", "intent")
        self.p.ok("ask", "Pick one", "--option", "A: one", "--option", "B: two", "--topic", self.SLUG)
        before = self.topic_text()
        done = self.p.run("answer", "Q2=A", "Q1=B", "--topic", self.SLUG, "--via", "self", "--by", "claude")
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(self.topic_text(), before)
        self.p.ok("answer", "Q2=A", "--topic", self.SLUG, "--via", "self", "--by", "claude")
        self.assertNotEqual(self.topic_text(), before)

    def test_3_a_whole_task_set_answers_every_pending_question_of_its_kind(self):
        self.p.start()
        self.ask("workers", "plan")
        self.p.ok("choice", "set", "workers=every", *WHO)
        first = self.by_id()["Q1"]
        self.assertEqual((first["choice"], first["answered_by"], first["via"]), ("C", "Rita", "prose"))
        self.assertEqual(self.choices()["workers"]["value"], "every")
        self.ask("workers", "build")                                        # Q2, key workers.build
        self.ask("research", "spec")                                        # Q3
        self.p.ok("choice", "set", "workers=on", *WHO)
        self.assertEqual(self.by_id()["Q2"]["choice"], "C")                  # on for the rest of the task
        self.assertIsNone(self.by_id()["Q3"]["choice"])                      # another kind stays open
        self.p.ok("choice", "set", "research=off", *WHO)
        self.assertEqual(self.by_id()["Q3"]["choice"], "B")
        events = [e for e in self.p.events(self.p.state()["task_id"]) if e["event"] == "question_answered"]
        self.assertEqual([e["data"]["id"] for e in events], ["Q1", "Q2", "Q3"])
        self.assertEqual(events[0]["actor"], "agent")
        picks = [e for e in self.p.events(self.p.state()["task_id"]) if e["event"] == "choice_set"]
        self.assertEqual(len(picks), 3)                                      # recorded once per set, not again as an answer

    def test_3_a_stage_set_answers_only_its_own_question(self):
        self.p.start()
        self.ask("workers", "plan")                                         # Q1 key workers
        self.p.ok("choice", "set", "workers=every", *WHO)
        self.ask("workers", "build")                                        # Q2 key workers.build
        self.ask("research", "build")                                       # Q3 key research.build
        self.p.ok("choice", "set", "research=on", "--stage", "build", *WHO)
        self.assertEqual(self.by_id()["Q3"]["choice"], "A")
        self.assertIsNone(self.by_id()["Q2"]["choice"])
        self.p.ok("choice", "set", "workers=off", "--stage", "build", *WHO)
        self.assertEqual(self.by_id()["Q2"]["choice"], "B")

    def test_3_a_stage_set_leaves_a_whole_task_question_open(self):
        self.p.start()
        self.ask("workers", "plan")
        self.p.ok("choice", "set", "workers=on", "--stage", "plan", *WHO)
        self.assertIsNone(self.by_id()["Q1"]["choice"])

    def test_3_simplify_and_architect_picks_answer_their_question(self):
        self.p.profile(MAX)
        self.p.start()
        self.ask("simplify", "close")
        self.p.ok("choice", "set", "simplify=run", *WHO)
        self.assertEqual(self.by_id()["Q1"]["choice"], "A")
        self.p.ok("choice", "ask", "--kind", "architect", "--stage", "plan")
        self.p.ok("choice", "set", "architect=off", *WHO)
        self.assertEqual(self.by_id()["Q2"]["choice"], "B")
        self.assertEqual(self.p.state()["questions"]["pending"], [])

    def test_3_an_open_dialog_decision_of_the_question_is_settled(self):
        self.p.close()
        self.p = tas.DialogProject(on=True)
        self.addCleanup(self.p.close)
        self.p.start()
        self.ask("workers", "plan")
        self.assertTrue([d for d in self.p.decisions() if d.get("question_id") == "Q1"])
        self.p.ok("choice", "set", "workers=off", *WHO)
        self.assertEqual(self.p.decisions(), [])
        self.assertEqual(self.first(self.ask("workers", "plan")), "CHOICE workers=off source=pick by=Rita")
        self.assertNotEqual(self.p.run("close").returncode, 4)

    def test_4_choice_set_on_a_topic_stores_via_prose(self):
        self.topic_dir()
        self.p.ok("choice", "set", "workers=on", "--topic", self.SLUG, *WHO)
        self.assertIn("by Rita via prose", self.topic_text())
        self.assertNotIn("(self)", self.topic_text())

    def test_5_the_default_command_carries_the_root(self):
        self.p.start()
        self.ask("workers", "plan")
        done = self.answer("Q1=D")
        self.assertIn("setup.py workers --set workers=on --root %s" % self.p.root, done.stdout)

    def test_6_sync_of_a_topic_announces_a_default_request(self):
        self.topic_dir()
        self.topic_ask("workers", "intent")
        self.p.write("docs/sdlc/intent/%s.questions.md" % self.SLUG, self.topic_text().replace("[Answer]:\n", "[Answer]: D\n", 1))
        done = self.p.ok("questions", "--sync", "--topic", self.SLUG, "--by", "Rita")
        self.assertRegex(done.stdout, r"DEFAULT_REQUESTED workers=on — run it now: python3 \S*setup\.py workers --set workers=on")

    def test_7_simplify_before_any_file_changed_says_to_run_it_now(self):
        self.p.start()
        self.ask("simplify", "close")
        self.answer("Q1=A")
        done = self.ask("simplify", "close")
        self.assertEqual(done.stdout.split("\n")[1],
                         "the simplify pass has not started: no file changed since the pick, so run it now")
        self.p.write("src/widget.py", "x = 3\n")
        done = self.ask("simplify", "close")
        self.assertIn("the simplify pass was already started", done.stdout.split("\n")[1])

    def test_8_an_upgraded_task_prints_no_change_line(self):
        self.p.start()
        data = self.p.state()
        del data["choices"]
        self.p.write(".ai/state/state.json", json.dumps(data))
        done = self.ask("workers", "build")
        self.assertEqual(done.stdout.strip(), "CHOICE workers=off source=upgrade by=-")

    def test_9_equal_models_resolve_off_even_with_an_architect_on_pick(self):
        self.p.profile(SAME)
        self.p.start()
        self.p.ok("choice", "set", "architect=on", *WHO)
        done = self.arch()
        self.assertEqual(self.first(done), "CHOICE architect=off source=plan:same by=profile")

    def arch(self):
        return self.p.ok("choice", "ask", "--kind", "architect", "--stage", "plan")


if __name__ == "__main__":
    unittest.main()
