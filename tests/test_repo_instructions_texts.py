#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
CLAUDE.md and AGENTS.md carry the same 4.3 lessons (R5, R16).

`step_test_command` hands every test path to bash; the line above makes bash
re-run this file under python3.
"""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILES = ("CLAUDE.md", "AGENTS.md")


def read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as fh:
        return fh.read()


def section(text, heading):
    """The body under `heading`, up to the next heading of the same or a higher level."""
    level = len(heading) - len(heading.lstrip("#"))
    m = re.search(r"^%s\s*$" % re.escape(heading), text, re.M)
    if not m:
        return None
    rest = text[m.end():]
    nxt = re.search(r"^#{1,%d} " % level, rest, re.M)
    return rest[:nxt.start()] if nxt else rest


class RepoInstructionsTexts(unittest.TestCase):
    def test_template_bullet_names_regenerate_tests_and_goldens(self):
        for name in FILES:
            with self.subTest(file=name):
                body = section(read(name), "### Changes under skills/")
                self.assertIsNotNone(body)
                bullet = next((b for b in body.splitlines()
                               if "build-template-history.py" in b), "")
                for needle in ("tests/test_regenerate.py",
                               "tests/test_update_characterization.py",
                               "tests/fixtures/update/goldens/*.txt"):
                    self.assertIn(needle, bullet)

    def test_rr_state_section_has_both_bullets(self):
        for name in FILES:
            with self.subTest(file=name):
                body = section(read(name), "### Changes under skills/ai-task/rr_state/")
                self.assertIsNotNone(body)
                bullets = [b for b in body.splitlines() if b.startswith("- ")]
                self.assertEqual(len(bullets), 2)
                self.assertIn("SCOPE_CHANGE_REQUIRED", bullets[0])
                self.assertIn("same layer or a higher one", bullets[0])
                self.assertIn("tools/state-partition.py --write", bullets[1])
                self.assertIn("tests/fixtures/state/partition.json", bullets[1])

    def test_agents_md_codex_lessons(self):
        body = section(read("AGENTS.md"), "## Things Codex gets wrong")
        self.assertIsNotNone(body)
        body = re.sub(r"<!--.*?-->", "", body, flags=re.S)
        self.assertTrue(body.strip())
        for key in ("T-2026-10-20-003", "LONG_CMD", "T-2026-10-21-001"):
            self.assertIn(key, body)

    def test_claude_md_lessons_are_in_agents_md(self):
        claude = section(read("CLAUDE.md"), "## Things Claude Code gets wrong")
        agents = section(read("AGENTS.md"), "## Things Codex gets wrong")
        for key in ("T-2026-10-20-003", "T-2026-10-21-001"):
            self.assertIn(key, claude)
            self.assertIn(key, agents)


if __name__ == "__main__":
    unittest.main()
