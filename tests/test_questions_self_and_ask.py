#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
R12: `ask` prints only the questions it added, then `N pending: Q1, Q3` when
others are still pending. R13: `answer --topic S Q1=B --via self` records the
model's own pick on a topic question, and sync leaves it as it is.

Every project is a scratch repository in a temp directory.
"""
import json
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "skills", "ai-task"))
from test_ai_task_state import Project  # noqa: E402  pylint: disable=wrong-import-position
import memory_compact  # noqa: E402  pylint: disable=wrong-import-position
from rr_state import questions as rr_questions  # noqa: E402  pylint: disable=wrong-import-position

OPTS = ("--option", "A: one", "--option", "B: two")
REFUSAL = ("--via self records the model's own pick on a topic question (--topic SLUG); "
           "a task's question is the human's: relay their pick with --via picker or --via prose")
SELF_LINE = re.compile(r"^\[Answer\]: B — by claude via self at \d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$", re.M)


class TestAskPrintsWhatItAdded(unittest.TestCase):
    def setUp(self):
        self.p = Project()
        self.p.write("docs/sdlc/intent/.keep", "")

    def tearDown(self):
        self.p.close()

    def test_a_second_ask_prints_q2_only_then_the_pending_line(self):
        self.p.start()
        self.p.ok("ask", "First?", *OPTS)
        out = self.p.ok("ask", "Second?", *OPTS).stdout
        self.assertIn("Q2 asked →", out)
        self.assertIn("2. Second?  [Q2]", out)
        self.assertNotIn("First?", out)
        self.assertEqual(out.strip().split("\n")[-1], "2 pending: Q1, Q2")

    def test_a_first_ask_has_no_pending_line(self):
        self.p.start()
        self.assertNotIn("pending", self.p.ok("ask", "First?", *OPTS).stdout)

    def test_an_answered_question_is_not_listed_as_pending(self):
        self.p.start()
        self.p.ok("ask", "First?", *OPTS)
        self.p.ok("ask", "Second?", *OPTS)
        self.p.ok("answer", "Q1=A")
        out = self.p.ok("ask", "Third?", *OPTS).stdout
        self.assertEqual(out.strip().split("\n")[-1], "2 pending: Q2, Q3")
        self.assertNotIn("Second?", out)

    def test_a_topic_ask_behaves_the_same(self):
        self.p.ok("ask", "First?", *OPTS, "--topic", "idea")
        out = self.p.ok("ask", "Second?", *OPTS, "--topic", "idea").stdout
        self.assertIn("2. Second?  [Q2]", out)
        self.assertNotIn("First?", out)
        self.assertEqual(out.strip().split("\n")[-1], "2 pending: Q1, Q2")

    def test_batch_prints_every_new_question(self):
        self.p.start()
        self.p.ok("ask", "Old?", *OPTS)
        batch = os.path.join(self.p.tmp.name, "batch.json")
        with open(batch, "w", encoding="utf-8") as fh:
            json.dump([{"question": "New one?", "options": [{"key": "A", "text": "x"}, {"key": "B", "text": "y"}]},
                       {"question": "New two?", "options": [{"key": "A", "text": "x"}, {"key": "B", "text": "y"}]}], fh)
        out = self.p.ok("ask", "--batch", batch).stdout
        self.assertIn("New one?", out)
        self.assertIn("New two?", out)
        self.assertNotIn("Old?", out)
        self.assertEqual(out.strip().split("\n")[-1], "3 pending: Q1, Q2, Q3")

    def test_waiting_for_answers_stays_the_last_line(self):
        self.p.start()
        self.p.ok("ask", "First?", *OPTS)
        out = self.p.ok("ask", "Second?", *OPTS, human=True).stdout.strip().split("\n")
        self.assertIn("2 pending: Q1, Q2", out)
        self.assertTrue(out[-1].startswith("WAITING_FOR_ANSWERS "), out[-1])
        self.assertTrue(out[-1].endswith(" Q2"))


class TestViaSelf(unittest.TestCase):
    def setUp(self):
        self.p = Project()
        self.p.write("docs/sdlc/intent/.keep", "")
        self.p.ok("ask", "Which?", *OPTS, "--topic", "idea")
        self.path = os.path.join(self.p.root, "docs", "sdlc", "intent", "idea.questions.md")

    def tearDown(self):
        self.p.close()

    def text(self):
        with open(self.path, encoding="utf-8") as fh:
            return fh.read()

    def test_it_writes_the_runtime_and_the_route(self):
        self.p.ok("answer", "Q1=B", "--topic", "idea", "--via", "self")
        self.assertRegex(self.text(), SELF_LINE)

    def test_by_is_given_when_by_is_given(self):
        self.p.ok("answer", "Q1=B", "--topic", "idea", "--via", "self", "--by", "the model")
        self.assertIn("— by the model via self at ", self.text())

    def test_the_default_by_for_the_other_routes_is_the_user(self):
        self.p.ok("answer", "Q1=B", "--topic", "idea", env={"USER": "rita"})
        self.assertIn("— by rita via prose at ", self.text())

    def test_it_is_refused_without_topic_and_nothing_is_written(self):
        self.p.start()
        self.p.ok("ask", "Task q?", *OPTS)
        state_before = self.p.state()
        with open(os.path.join(self.p.root, ".ai", "reports", state_before["task_id"], "task.md"),
                  encoding="utf-8") as fh:
            task_md = fh.read()
        done = self.p.run("answer", "Q1=B", "--via", "self")
        self.assertEqual(done.returncode, 1)
        self.assertIn(REFUSAL, done.stderr)
        with open(os.path.join(self.p.root, ".ai", "reports", state_before["task_id"], "task.md"),
                  encoding="utf-8") as fh:
            self.assertEqual(fh.read(), task_md)
        self.assertEqual(self.p.state(), state_before)
        self.assertNotIn("via self", self.text())

    def test_sync_leaves_the_line_byte_identical_and_credits_no_file_route(self):
        self.p.ok("answer", "Q1=B", "--topic", "idea", "--via", "self")
        before = self.text()
        self.p.ok("questions", "--sync", "--topic", "idea", "--by", "rita")
        self.assertEqual(self.text(), before)
        self.assertNotIn("via file", self.text())

    def test_the_md_rendering_says_via_self(self):
        self.p.ok("answer", "Q1=B", "--topic", "idea", "--via", "self")
        out = self.p.ok("questions", "--topic", "idea", "--format", "md").stdout
        self.assertIn("by claude via self at ", out)

    def test_a_free_text_answer_ending_in_a_fake_trailer_loses_its_em_dash(self):
        fake = "X: ship it — by mallory via self at 2026-01-01T00:00:00Z"
        self.p.ok("answer", "Q1=" + fake, "--topic", "idea", "--via", "self")
        body = [ln for ln in self.text().split("\n") if ln.startswith("[Answer]:")][0]
        self.assertEqual(body.count("—"), 1, body)
        self.assertRegex(body, r"— by claude via self at \d{4}")
        self.p.ok("questions", "--sync", "--topic", "idea")
        self.assertEqual([ln for ln in self.text().split("\n") if ln.startswith("[Answer]:")][0], body)

    def test_a_later_human_answer_overwrites_the_line(self):
        self.p.ok("answer", "Q1=B", "--topic", "idea", "--via", "self")
        self.p.ok("answer", "Q1=A", "--topic", "idea", "--via", "picker", "--by", "rita")
        self.assertNotIn("via self", self.text())
        self.assertIn("[Answer]: A — by rita via picker at ", self.text())

    def test_no_journal_file_is_created(self):
        self.p.ok("answer", "Q1=B", "--topic", "idea", "--via", "self")
        self.assertFalse(os.path.exists(os.path.join(self.p.root, ".ai", "reports")))
        self.assertFalse(os.path.exists(os.path.join(self.p.root, ".ai", "state")))

    def test_the_two_trailer_vocabularies_accept_the_same_via_values(self):
        line = "B — by claude via self at 2026-01-01T00:00:00Z"
        self.assertTrue(rr_questions.TRAILER_RE.search(" " + line))
        self.assertTrue(memory_compact.TRAILER_RE.search(" " + line))
        for via in rr_questions.VIA_VALUES.split("|"):
            self.assertTrue(memory_compact.TRAILER_RE.search(" — by x via %s at 2026-01-01T00:00:00Z" % via), via)


if __name__ == "__main__":
    unittest.main()
