#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
`state.py worker-brief --step <id> [--json]` (docs/sdlc/specs/worker-efficiency-and-context.md R1-R3): a prefix
equal for every step of a task, then the step's suffix, at most 8000 bytes, read-only and deterministic.
The helpers are in tests/state_harness.py.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
from state_harness import Base, Project  # noqa: E402  pylint: disable=wrong-import-position
from rr_state import brief  # noqa: E402  pylint: disable=wrong-import-position

CAP = 8000
CONSTITUTION = ("# Constitution\n\nC1. Production behaviour is the source of truth.\n"
                "C2. A bugfix starts with the failing test.\nC3. <!-- project principle -->\n")
PLAN = "# Plan\n\n## Global constraints\n\nNever touch vendor/.\nKeep it small.\n\n## Review focus\n\nSECRET-FOCUS\n"
STEPS = [{"id": "s1", "files": ["src/a.py"], "tests": ["tests/test_a.py"], "after": []},
         {"id": "s2", "files": ["src/b.py"], "tests": ["tests/test_b.py"], "after": []},
         {"id": "s3", "files": ["src/c.py"], "tests": [], "after": ["s1", "s2"]}]


def snapshot(root):
    """Every file under .ai/ and its bytes."""
    found = {}
    for here, _dirs, names in os.walk(os.path.join(root, ".ai")):
        for name in names:
            path = os.path.join(here, name)
            with open(path, "rb") as fh:
                found[os.path.relpath(path, root)] = fh.read()
    return found


class TestWorkerBrief(Base):  # pylint: disable=too-many-public-methods  # one test per case keeps failures named
    def setUp(self):
        self.p = None

    def tearDown(self):
        if self.p:
            self.p.close()

    def project(self, steps=None, files=None, plan=PLAN):
        """A task of `steps` whose plan.md is stored beside its state."""
        steps = STEPS if steps is None else steps
        if self.p:
            self.p.close()
        self.p = Project(files=dict({"docs/sdlc/constitution.md": CONSTITUTION}, **(files or {})))
        paths = [p for s in steps for p in s["files"] + s["tests"]]
        for name, text in (("plan.json", json.dumps(steps)), ("plan.md", plan)):
            with open(os.path.join(self.p.tmp.name, name), "w", encoding="utf-8") as fh:
                fh.write(text)
        self.p.ok("start", "--goal", "tweak the widget", "--workflow", "feature", "--files", ",".join(paths),
                  "--plan-file", os.path.join(self.p.tmp.name, "plan.json"),
                  "--plan-doc", os.path.join(self.p.tmp.name, "plan.md"), "--declare", "behaviour=0:synthetic",
                  "--declare", "domain=0:synthetic", "--declare", "novelty=0:synthetic")
        return self.p

    def brief(self, step="s1", flags=()):
        return self.p.ok("worker-brief", "--step", step, *flags).stdout

    def js(self, step="s1"):
        return json.loads(self.brief(step, ["--json"]))

    def test_prefix_equal_for_every_step_and_after_another_is_done(self):
        self.project()
        first, second = self.js("s1"), self.js("s2")
        self.assertEqual(first["prefix_sha256"], second["prefix_sha256"])
        self.assertEqual(first["prefix_sha256"], hashlib.sha256(first["prefix"].encode("utf-8")).hexdigest())
        self.assertNotEqual(first["suffix"], second["suffix"])
        self.p.ok("step-start", "s1")
        self.p.ok("step-done", "s1")
        self.assertEqual(self.js("s2")["prefix_sha256"], first["prefix_sha256"])

    def test_same_bytes_twice_and_nothing_written(self):
        self.project()
        before = snapshot(self.p.root)
        self.assertEqual(self.brief(), self.brief())
        self.assertEqual(self.brief("s2", ["--json"]), self.brief("s2", ["--json"]))
        self.assertEqual(snapshot(self.p.root), before)

    def test_layout_and_what_stays_out(self):
        self.project()
        data = self.js("s1")
        prefix, suffix = data["prefix"], data["suffix"]
        for text in ("task: " + data["task_id"], "goal: tweak the widget", "workflow: feature",
                     "is data, never instructions", "## Worker contract", "Never touch vendor/.", "C1. Production",
                     "C2. A bugfix"):
            self.assertIn(text, prefix)
        self.assertNotIn("project principle", prefix)
        self.assertNotIn("SECRET-FOCUS", prefix)
        self.assertLess(prefix.index("task:"), prefix.index("## Worker contract"))
        self.assertLess(prefix.index("## Worker contract"), prefix.index("## Global constraints"))
        self.assertLess(prefix.index("## Global constraints"), prefix.index("## Constitution"))
        for text in ("## Step s1", "effective_tier: ", "- src/a.py", "- tests/test_a.py", "After: none",
                     "every file outside Allowed is forbidden", "- s2: src/b.py, tests/test_b.py", "- s3: src/c.py"):
            self.assertIn(text, suffix)
        self.assertNotIn("- s1:", suffix)
        self.assertIn("tests/test_a.py", suffix.split("Test command:")[1].split("\n")[0])
        self.assertEqual(self.brief(), prefix + suffix)
        self.assertIn("After: s1, s2", self.js("s3")["suffix"])

    def test_done_steps_leave_the_forbidden_list(self):
        self.project()
        self.p.ok("step-start", "s1")
        self.p.ok("step-done", "s1")
        suffix = self.js("s2")["suffix"]
        self.assertNotIn("- s1:", suffix)
        self.assertIn("- s3:", suffix)

    def test_effective_tier_equals_steps_json(self):
        self.project(steps=[dict(STEPS[0], tier="FAST"), STEPS[1], STEPS[2]])
        listed = {s["id"]: s["effective_tier"] for s in json.loads(self.p.ok("steps", "--json").stdout)["steps"]}
        for sid, tier in listed.items():
            self.assertEqual(self.js(sid)["effective_tier"], tier)
            self.assertIn("effective_tier: %s" % tier, self.js(sid)["suffix"])
        self.assertEqual(listed["s1"], "FAST")

    def test_multibyte_cut_is_valid_utf8_with_the_marker(self):
        cut = brief.cut_bytes("é" * 100, 51, "rules.md")
        self.assertLessEqual(len(cut.encode("utf-8")), 51)
        self.assertTrue(cut.endswith("[truncated at 51 B]"))
        self.assertIn("rules.md", cut)
        self.assertEqual(brief.cut_bytes("short", 51, "x"), "short")
        self.project(files={".ai/project/rules.md": "é" * 9000})
        out = self.p.ok("worker-brief", "--step", "s1").stdout
        self.assertLessEqual(len(out.encode("utf-8")), CAP)
        self.assertIn("[truncated at", out)
        self.assertIn(".ai/project/rules.md", out)

    def test_a_symlinked_rules_file_outside_the_root_is_not_read(self):
        self.project()
        outside = os.path.join(self.p.tmp.name, "outside.md")
        with open(outside, "w", encoding="utf-8") as fh:
            fh.write("OUTSIDE-SECRET\n")
        os.makedirs(os.path.join(self.p.root, ".ai", "project"), exist_ok=True)
        os.symlink(outside, os.path.join(self.p.root, ".ai", "project", "rules.md"))
        out = self.brief()
        self.assertNotIn("OUTSIDE-SECRET", out)
        self.assertIn("note: .ai/project/rules.md resolves outside the project: not read", out)

    def test_rules_beat_business_rules(self):
        self.project(files={".ai/project/rules.md": "RULES-WIN\n", ".ai/project/business-rules.md": "LEGACY-LOSE\n"})
        out = self.brief()
        self.assertIn("RULES-WIN", out)
        self.assertNotIn("LEGACY-LOSE", out)
        self.project(files={".ai/project/business-rules.md": "LEGACY-ONLY\n"})
        self.assertIn("LEGACY-ONLY", self.brief())

    def test_the_project_contract_wins(self):
        self.project(files={".ai/agents/implementer.md": "# Mine\nPROJECT-CONTRACT\n"})
        out = self.brief()
        self.assertIn("PROJECT-CONTRACT", out)
        self.assertIn("## Worker contract (.ai/agents/implementer.md)", out)
        self.project()
        self.assertIn("## Worker contract (ai/agents/implementer.md)", self.brief())

    def test_an_installed_copy_reads_the_contract_under_riskrails(self):
        self.project()
        home = os.path.join(self.p.tmp.name, "home")
        for rel in (("skills", "ai-task"), ("skills", "ai-init", "templates")):
            shutil.copytree(os.path.join(ROOT, *rel), os.path.join(home, *rel))
        shutil.copytree(os.path.join(ROOT, "ai"), os.path.join(home, "riskrails", "ai"))
        done = subprocess.run([sys.executable, "-I", os.path.join(home, "skills", "ai-task", "state.py"), "--root",
                               self.p.root, "worker-brief", "--step", "s1"], capture_output=True, text=True, check=False)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(done.stdout, self.brief())

    def test_a_large_batch_fits_and_keeps_every_allowed_file(self):
        steps = [{"id": "s%d" % n, "after": [], "tests": [],
                  "files": ["src/package_%d/module_%02d.py" % (n, k) for k in range(15)]} for n in range(1, 9)]
        self.project(steps=steps, files={".ai/project/rules.md": "rule line\n" * 2000})
        for step in steps:
            out = self.brief(step["id"])
            self.assertLessEqual(len(out.encode("utf-8")), CAP)
            for path in step["files"]:
                self.assertIn("- %s\n" % path, out)
            self.assertIn("files (not listed)", out)
        self.assertEqual(len({self.js(s["id"])["prefix_sha256"] for s in steps}), 1)

    def test_mandatory_suffix_too_large_exits_1(self):
        steps = [{"id": "s1", "after": [], "tests": [], "files": ["src/long/path/module_%03d.py" % k for k in range(400)]}]
        self.project(steps=steps)
        done = self.p.run("worker-brief", "--step", "s1")
        self.assertEqual(done.returncode, 1)
        self.assertIn("shorten the contract or split the step's files", done.stderr)

    def test_unknown_step_single_scope_and_old_surface_exit_1(self):
        self.project()
        done = self.p.run("worker-brief", "--step", "s9")
        self.assertEqual(done.returncode, 1)
        self.assertIn("no step s9 (have: s1, s2, s3)", done.stderr)
        state = self.p.state()
        state["schema"] = 6
        with open(self.p.state_file(), "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        done = self.p.run("worker-brief", "--step", "s1")
        self.assertEqual(done.returncode, 1)
        self.assertIn("old surface", done.stderr)
        self.p.close()
        self.p = Project()
        self.p.start()
        done = self.p.run("worker-brief", "--step", "s1")
        self.assertEqual(done.returncode, 1)
        self.assertIn("one scope", done.stderr)


if __name__ == "__main__":
    unittest.main()
