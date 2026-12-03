#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
The build-side texts of the official-plugins lessons (R4, R10, R11, F2): each text
is in the file that carries it.
"""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return re.sub(r"\s+", " ", fh.read())


class TestOfficialBuildTexts(unittest.TestCase):
    def test_r10_status_in_result(self):
        t = read("ai/agents/implementer.md")
        self.assertIn("status: DONE | DONE_WITH_CONCERNS | BLOCKED | NEEDS_CONTEXT", t)
        self.assertIn("Escalating is a legal answer", t)
        self.assertIn("## SCOPE_CHANGE_REQUIRED", t)
        self.assertIn("## QUESTIONS_NEEDED", t)

    def test_f2_frontend_design(self):
        t = read("ai/agents/implementer.md")
        self.assertIn("`frontend-design` skill is available, load it", t)
        self.assertIn("design system outranks the skill's aesthetic direction", t)

    def test_r11_disputed(self):
        for rel in ("skills/rr-review/SKILL.md", "skills/rr-build-all/SKILL.md",
                    "ai/policies/review-economy.md"):
            t = read(rel)
            self.assertIn("`DISPUTED: <evidence>`", t, rel)
            self.assertIn("disputed in-scope BLOCKER always reaches the human", t, rel)

    def test_r4_agent_count_and_third(self):
        t = read("skills/rr-build-all/SKILL.md")
        self.assertIn("show the number of agents the batch will start", t)
        self.assertIn("more than a third of a wave's steps come back failed", t)
        self.assertIn("stop fanning out", t)
        self.assertIn("a better brief, not more agents", t)


if __name__ == "__main__":
    unittest.main()
