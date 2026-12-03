#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
The template halves of the 4.3 lessons (R1, R2, R4, R6, R8, R10) are pinned.
"""
import glob
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def flat(text):
    return " ".join(text.split())


class TestLessonsTemplateTexts(unittest.TestCase):
    def test_r1_edit_rule_and_its_number(self):
        text = flat(read("ai/agents/implementer.md"))
        m = re.search(r"refuses a command over (\d+) characters naming a guarded path or a `state.py` verb", text)
        self.assertTrue(m, "the edit-tool rule is missing")
        self.assertIn("Edit under Claude Code, apply_patch under Codex", text)
        self.assertIn("one file per call; never a shell heredoc, `sed -i` or a batched edit script", text)
        src = read("hooks/guard/paths_bash.py")
        limit = re.search(r"^LONG_CMD\s*=\s*(\d+)", src, re.M)
        self.assertEqual(int(m.group(1)), int(limit.group(1)))

    def test_r1_other_bullets(self):
        text = flat(read("ai/agents/implementer.md"))
        self.assertIn("is adapted before the first run", text)
        self.assertIn("read the `file:line` the brief cites first", text)

    def test_r2_output(self):
        text = read("ai/agents/implementer.md")
        self.assertIn("observations:", text)
        self.assertIn("interfaces_for_<step>:", text)
        self.assertIn("exact names, signatures, texts", text)

    def test_r4_planner_rules(self):
        text = flat(read("ai/agents/planner.md"))
        self.assertIn("grep -rl '<fixed phrase>' tests/ tests/fixtures/", text)
        self.assertIn("Put every hit into that row's files.", text)
        self.assertIn("Name the function and the place the text is printed, not only the file.", text)

    def test_r6_spec_template(self):
        text = flat(read("skills/project-init/templates/spec.md"))
        self.assertIn("names its failure cases: it stops halfway, it runs twice, and what it never touches", text)

    def test_r8_testing_policy_outside_verification(self):
        text = read("skills/ai-init/templates/.ai/policies/testing.md")
        rule = "never sleeps"
        self.assertIn("A pty or interactive test waits for the output it expects, with a timeout", flat(text))
        self.assertIn(rule, flat(text))
        pos = text.index(rule)
        head = text.find("## Verification")
        if head >= 0:
            nxt = text.find("\n## ", head + 1)
            end = len(text) if nxt < 0 else nxt
            self.assertFalse(head <= pos < end)

    def test_r10_lessons_header(self):
        ref = read("docs/sdlc/specs/ui-first-approvals.lessons.md").splitlines()[7]
        self.assertTrue(ref.startswith("| step |"))
        tpl = read("skills/project-init/templates/lessons.md")
        self.assertIn(ref, tpl.splitlines())
        self.assertIn("no secrets, tokens or personal data in error text", tpl.lower())
        files = glob.glob(os.path.join(ROOT, "docs/sdlc/specs/*.lessons.md"))
        self.assertTrue(files)
        for path in files:
            with open(path, encoding="utf-8") as f:
                self.assertIn(ref, f.read().splitlines(), path)


if __name__ == "__main__":
    unittest.main()
