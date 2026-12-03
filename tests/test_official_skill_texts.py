#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
Official-plugins lessons R12, R13, R14, F4: each text is in the file that carries it.
"""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return re.sub(r"\s+", " ", fh.read())


class TestOfficialSkillTexts(unittest.TestCase):
    def test_r12_debugging(self):
        text = read("skills/rr-build/SKILL.md")
        i = text.index("## Debugging")
        s = text[i:text.index("## Keeping context small")]
        for phrase in ("Reproduce before fixing", "3 to 5 ranked hypotheses", "refute",
                       "one tag", "removed before step-done", "After three failed fixes",
                       "do not patch a fourth time"):
            self.assertIn(phrase, s)
        wf = read("ai/workflows.md")
        for phrase in ("reproduce with a command that can show red", "falsifiable", "after three failed fixes"):
            self.assertIn(phrase, wf)

    def test_r13_review_focus_and_global_constraints(self):
        for rel in ("skills/rr-plan/SKILL.md", "ai/agents/planner.md"):
            with self.subTest(rel):
                text = read(rel)
                self.assertIn("**Review focus**", text)
                self.assertIn("**Global constraints**", text)
                self.assertIn("verbatim", text)
        tpl = read("skills/project-init/templates/plan.md")
        self.assertIn("## Review focus", tpl)
        self.assertIn("## Global constraints", tpl)

    def test_r14_batch_with_recommendations(self):
        text = read("skills/rr-spec/SKILL.md")
        for phrase in ("in one batch by default", "ask --batch", "each with a recommended answer",
                       "looked up", "not asked", "questions --sync" if "questions --sync" in text else "--recommend"):
            self.assertIn(phrase, text)

    def test_f4_no_superpowers(self):
        for rel in ("skills/rr-build/SKILL.md", "ai/workflows.md", "skills/rr-plan/SKILL.md",
                    "skills/project-init/templates/plan.md", "ai/agents/planner.md",
                    "skills/rr-spec/SKILL.md"):
            with self.subTest(rel):
                self.assertNotIn("superpowers:", read(rel))


if __name__ == "__main__":
    unittest.main()
