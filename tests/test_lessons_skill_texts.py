#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
The skill halves of the 4.3 lessons (R2, R3, R4, R7, R9, R10, R17): each text the
spec asks for is in the skill that carries it, in the order the spec gives.
"""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def flat(text):
    return re.sub(r"\s+", " ", text)


def section(text, heading):
    """The text from `## <heading>` to the next `## `."""
    m = re.search(r"^## %s.*?(?=^## \d|^## Fixers|^## Rules|^## Switching|\Z)" % re.escape(heading), text, re.S | re.M)
    assert m, heading
    return m.group(0)


class TestBuildAll(unittest.TestCase):
    def setUp(self):
        self.text = read("skills/rr-build-all/SKILL.md")
        self.workers = read("ai/workers.md")

    def test_lessons_file_copied_in_section_2(self):
        s = flat(section(self.text, "2."))
        self.assertIn("project-init/templates/lessons.md", s)
        self.assertIn("docs/sdlc/specs/<slug>.lessons.md", s)
        self.assertRegex(s, r"task's own `--files`")

    def test_brief_names_readers_pins_and_archive(self):
        s = flat(section(self.workers, "Waves"))
        self.assertRegex(s, r"who reads each text")
        self.assertIn("`file:line`", s)
        self.assertIn("adapt them before the first run", s)
        self.assertIn("git archive HEAD", s)
        self.assertRegex(s, r"own scratch directory")
        self.assertRegex(s, r"another step of the same wave")

    def test_observations_sorted_and_lessons_row(self):
        s = flat(section(self.workers, "Waves"))
        self.assertRegex(s, r"every `observations` entry .{0,40}follow-up, a `memory risk add` or none")
        self.assertRegex(s, r"step-done <id>` for each step, then one row in the lessons file")

    def test_step_amend_form_and_in_progress_note(self):
        s = flat(section(self.workers, "Waves"))
        self.assertIn('start --amend --step <id> [--files "+a"] [--tests "+t"] [--after "+s9"] --why', s)
        self.assertRegex(s, r"in progress that gains an unfinished `after` gets a `note:`, not a stop")

    def test_fixer_brief_test_first(self):
        s = flat(section(self.text, "5."))
        for step in ("(1) write the test that pins the finding",
                     "(2) run it, put its failing line in RESULT as `failing_before:`",
                     "(3) fix the code", "(4) run it green",
                     "A RESULT without `failing_before:` goes back (C2)."):
            self.assertIn(step, s)

    def test_totals_row_before_ship(self):
        s = section(self.text, "6.")
        self.assertRegex(flat(s), r"totals row to the lessons file, ranked by cost")
        self.assertLess(s.index("totals row"), s.index("/rr-ship"))


class TestPlan(unittest.TestCase):
    def setUp(self):
        self.text = flat(read("skills/rr-plan/SKILL.md"))

    def test_three_r4_rules(self):
        self.assertIn("grep -rl '<fixed phrase>' tests/ tests/fixtures/", self.text)
        self.assertRegex(self.text, r"command, refusal or text a row changes")
        self.assertRegex(self.text, r"every hit into that row's files")
        self.assertRegex(self.text, r"function and the place the text is printed")

    def test_revises_an_existing_plan(self):
        self.assertRegex(self.text, r"already exists, revise it instead of copying the template over it")


class TestSpec(unittest.TestCase):
    def setUp(self):
        self.raw = read("skills/rr-spec/SKILL.md")
        self.text = flat(self.raw)

    def test_section_1_order_policies_lessons_first_question(self):
        s = flat(section(self.raw, "1."))
        a = s.index("`.ai/policies/`")
        b = s.index("last lessons file")
        c = s.index("first question")
        self.assertLess(s.index("first question"), b)  # "Before the first question, read ..."
        self.assertLess(a, b)
        self.assertLess(c, a)
        self.assertIn("totals row first", s)
        self.assertIn("git log -1 --name-only --format= -- 'docs/sdlc/specs/*.lessons.md'", s)

    def test_refine_path(self):
        s = flat(section(self.raw, "1."))
        self.assertIn("`ask --topic`", s)
        self.assertRegex(s, r"never edited, and a reversed decision is a new question")
        self.assertRegex(s, r"only the touched sections are redesigned")
        self.assertIn("`Revised <date>: Q<n>` line goes under the title", s)

    def test_section_3_lists_policies(self):
        self.assertIn(".ai/policies/", section(self.raw, "3."))

    def test_architect_brief_r17_and_r6(self):
        s = flat(section(self.raw, "4."))
        self.assertIn("which tests and goldens pin each change", s)
        self.assertIn("who reads each text", s)
        self.assertRegex(s, r"stops halfway, it runs twice, and what it never touches")

    def test_section_5_greps_file_line(self):
        self.assertRegex(flat(section(self.raw, "5.")), r"Every `file:line` written into the spec is grepped when written")

    def test_via_self(self):
        self.assertIn("answer --topic <slug> Q1=B --via self", self.text)
        # Review M2: attribution only; who may self-answer stays open (Q4).
        self.assertRegex(flat(self.text), r"`--via self` is attribution only: which questions a run may answer itself is not settled")
        self.assertNotIn("When the model's own pick answers a topic question", self.text)


class TestAmendMention(unittest.TestCase):
    def test_build_and_faq_name_the_step_form(self):
        for rel in ("skills/rr-build/SKILL.md", "docs/faq.md"):
            with self.subTest(rel):
                self.assertIn('start --amend --step <id> [--files "+a"] [--tests "+t"] [--after "+s9"] --why',
                              flat(read(rel)))


if __name__ == "__main__":
    unittest.main()
