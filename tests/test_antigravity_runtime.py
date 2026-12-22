#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
Antigravity runtime detection, $AI_HOME lookup, and AGENT_MARKERS coverage.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "ai-task"))
sys.path.insert(0, os.path.join(ROOT, "tests"))
from state_harness import Project  # pylint: disable=wrong-import-position
import state  # noqa: E402,F401  pylint: disable=wrong-import-position,unused-import  # sets rr_state.fs.ENTRY
from rr_state import fs as rr_fs  # noqa: E402  pylint: disable=wrong-import-position
from rr_state import runtime as rr_runtime  # noqa: E402  pylint: disable=wrong-import-position

SKILLS = ("rr-setup", "rr-spec", "rr-plan", "rr-build", "rr-build-all", "rr-review", "rr-ship", "rr-status")
ANTIGRAVITY_MARKERS = ("ANTIGRAVITY_CLI", "ANTIGRAVITY_CONVERSATION_ID", "GEMINI_CLI")


def clean_env(**overrides):
    """Environment stripped of agent markers and runtime overrides."""
    drop = set(rr_runtime.AGENT_MARKERS) | {
        "AI_RUNTIME", "CLAUDE_CONFIG_DIR", "CODEX_HOME",
        "ANTIGRAVITY_HOME", "ANTIGRAVITY_PLUGIN_ROOT", "GEMINI_HOME",
    }
    env = {k: v for k, v in os.environ.items() if k not in drop}
    env.update(overrides)
    return env


def extract_ai_home_loop(skill):
    """Extract the `for AI_HOME in ... done` snippet from skills/<skill>/SKILL.md."""
    path = os.path.join(ROOT, "skills", skill, "SKILL.md")
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    match = re.search(r"(for AI_HOME in .*?\ndone)", text, re.DOTALL)
    return match.group(1) if match else ""


class TestAntigravityRuntime(unittest.TestCase):
    """Runtime detection, home resolution, and markers for antigravity."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def write_session(self, runtime_name):
        state_dir = os.path.join(self.tmp, ".ai", "state")
        os.makedirs(state_dir, exist_ok=True)
        with open(os.path.join(state_dir, "session.json"), "w", encoding="utf-8") as handle:
            json.dump({"runtime": runtime_name}, handle)

    def test_google_handoff_refused_without_writes(self):
        project = Project()
        self.addCleanup(project.close)
        project.start()
        before = project.state()
        journal = project.events(before["task_id"])
        done = project.run("handoff", "--to", "antigravity", env={"ANTIGRAVITY_PLUGIN_ROOT": ROOT})
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("invalid choice", done.stderr)
        self.assertEqual(before, project.state())
        self.assertEqual(journal, project.events(before["task_id"]))

    def test_google_has_no_installer_profile(self):
        cmd = [sys.executable, "-I", os.path.join(ROOT, "skills", "ai-task", "state.py")]
        for args in (["--runtime", "antigravity", "profile", "detect"], ["profile", "detect"]):
            result = subprocess.run(cmd + args, env=clean_env(HOME=self.tmp, GEMINI_CLI="1"),
                                    text=True, capture_output=True, check=False)
            self.assertEqual(result.returncode, 2)
            self.assertIn("Antigravity", result.stderr)

    def test_runtimes_and_other_runtime_preserved(self):
        self.assertEqual(rr_runtime.RUNTIMES, ["claude", "codex", "antigravity"])
        self.assertEqual(rr_runtime.other_runtime("claude"), "codex")
        self.assertEqual(rr_runtime.other_runtime("codex"), "claude")
        self.assertEqual(rr_runtime.own_runtime("antigravity"), "antigravity")

    def test_own_runtime_from_install_entry(self):
        for entry, expected in (
            (os.path.join(self.tmp, ".gemini", "antigravity-cli", "plugins", "riskrails", "skills", "ai-task", "state.py"),
             "antigravity"),
            (os.path.join(self.tmp, ".codex", "skills", "ai-task", "state.py"), "codex"),
            (os.path.join(self.tmp, "checkout", "skills", "ai-task", "state.py"), "claude"),
        ):
            with self.subTest(entry=entry), mock.patch.object(rr_fs, "ENTRY", entry):
                self.assertEqual(rr_runtime.own_runtime(), expected)

    def test_runtime_home_antigravity(self):
        with mock.patch.dict(os.environ, clean_env(HOME=self.tmp), clear=True):
            self.assertEqual(rr_runtime.runtime_home("antigravity"),
                             os.path.join(self.tmp, ".gemini", "antigravity-cli"))
            self.assertEqual(rr_runtime.runtime_home("claude"), os.path.join(self.tmp, ".claude"))
            self.assertEqual(rr_runtime.runtime_home("codex"), os.path.join(self.tmp, ".codex"))
        custom = os.path.join(self.tmp, "custom-ag")
        with mock.patch.dict(os.environ, clean_env(HOME=self.tmp, ANTIGRAVITY_HOME=custom), clear=True):
            self.assertEqual(rr_runtime.runtime_home("antigravity"), custom)

    def test_installed_runtime_and_installed(self):
        ag_home = os.path.join(self.tmp, "ag-home")
        plugin_root = os.path.join(self.tmp, "plugin-root")
        gemini_home = os.path.join(self.tmp, "gemini-home")
        gemini_plugin = os.path.join(gemini_home, "config", "plugins", "riskrails")

        with mock.patch.dict(os.environ, clean_env(
            HOME=self.tmp, ANTIGRAVITY_HOME=ag_home,
            ANTIGRAVITY_PLUGIN_ROOT=plugin_root, GEMINI_HOME=gemini_home,
        ), clear=True):
            self.assertFalse(rr_runtime.installed("antigravity"))
            for base in (
                os.path.join(ag_home, "plugins", "riskrails"),
                plugin_root,
                gemini_plugin,
            ):
                entry = os.path.join(base, "skills", "ai-task", "state.py")
                os.makedirs(os.path.dirname(entry), exist_ok=True)
                with open(entry, "w", encoding="utf-8") as handle:
                    handle.write("# stub\n")
                with mock.patch.object(rr_fs, "ENTRY", entry):
                    self.assertEqual(rr_runtime.installed_runtime(), "antigravity")
                self.assertTrue(rr_runtime.installed("antigravity"))
                os.remove(entry)

    def test_agent_markers_and_detect_runtime(self):
        for marker in ANTIGRAVITY_MARKERS:
            self.assertIn(marker, rr_runtime.AGENT_MARKERS)

        checkout_entry = os.path.join(self.tmp, "repo", "skills", "ai-task", "state.py")
        with mock.patch.object(rr_fs, "ENTRY", checkout_entry):
            with mock.patch.dict(os.environ, clean_env(HOME=self.tmp), clear=True):
                self.assertEqual(rr_runtime.detect_runtime(None, self.tmp), "unknown")
                self.assertEqual(rr_runtime.detect_runtime("antigravity", self.tmp), "antigravity")

            with mock.patch.dict(os.environ, clean_env(HOME=self.tmp, AI_RUNTIME="antigravity"), clear=True):
                self.assertEqual(rr_runtime.detect_runtime(None, self.tmp), "antigravity")

            self.write_session("codex")
            for marker in ANTIGRAVITY_MARKERS:
                with self.subTest(marker=marker), mock.patch.dict(
                    os.environ, clean_env(HOME=self.tmp, **{marker: "1"}), clear=True
                ):
                    self.assertIn(marker, rr_runtime.agent_markers())
                    self.assertEqual(rr_runtime.detect_runtime(None, self.tmp), "antigravity")

            # Install location outranks inherited CLAUDECODE and session.json
            plugin_entry = os.path.join(self.tmp, ".gemini", "antigravity-cli", "plugins", "riskrails",
                                        "skills", "ai-task", "state.py")
            with mock.patch.object(rr_fs, "ENTRY", plugin_entry), mock.patch.dict(
                os.environ, clean_env(HOME=self.tmp, CLAUDECODE="1"), clear=True
            ):
                self.assertEqual(rr_runtime.detect_runtime(None, self.tmp), "antigravity")


class TestSkillsAiHomeLookup(unittest.TestCase):
    """All 8 rr-* skills resolve Antigravity $AI_HOME candidates and stay <= 300 lines."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    @staticmethod
    def make_skill_tree(base, skill):
        if skill == "rr-status":
            target = os.path.join(base, "skills", "rr-status", "status.py")
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, "w", encoding="utf-8") as handle:
                handle.write("# status\n")
        else:
            os.makedirs(os.path.join(base, "skills", skill), exist_ok=True)

    def run_lookup(self, snippet, cwd, env):
        cmd = snippet + '\nprintf "%s" "$AI_HOME"\n'
        done = subprocess.run(["bash", "-c", cmd], cwd=cwd, env=env, capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_mixed_install_uses_active_google_home(self):
        for skill in SKILLS:
            home = os.path.join(self.tmp, skill)
            google = os.path.join(home, ".gemini", "config", "plugins", "riskrails")
            claude = os.path.join(home, ".claude")
            for path in (google, claude, os.path.join(home, ".codex")):
                self.make_skill_tree(path, skill)
            loop = extract_ai_home_loop(skill)
            env = clean_env(HOME=home)
            self.assertEqual(self.run_lookup(loop, home, env), claude)
            if skill in ("rr-build", "rr-plan"):
                codex = os.path.join(home, ".codex")
                self.assertEqual(self.run_lookup(loop, home, dict(env, CODEX_THREAD_ID="thread")), codex)
                self.assertEqual(self.run_lookup(loop, home, dict(env, CLAUDE_CODE_SESSION_ID="session")), claude)
            for marker in ANTIGRAVITY_MARKERS:
                with self.subTest(skill=skill, marker=marker):
                    self.assertEqual(self.run_lookup(loop, home, dict(env, **{marker: "1"})), google)

    def test_all_eight_skills_under_300_lines_and_resolve_antigravity(self):
        for skill in SKILLS:
            path = os.path.join(ROOT, "skills", skill, "SKILL.md")
            with open(path, encoding="utf-8") as handle:
                lines = handle.read().rstrip("\n").split("\n")
            self.assertLessEqual(len(lines), 300, "%s has %d lines" % (skill, len(lines)))
            snippet = extract_ai_home_loop(skill)
            self.assertTrue(snippet, "%s missing AI_HOME loop" % skill)

            candidates = (
                ("ANTIGRAVITY_PLUGIN_ROOT", lambda r: os.path.join(r, "ag-plugin"),
                 lambda p: {"ANTIGRAVITY_PLUGIN_ROOT": p}),
                ("GEMINI_HOME", lambda r: os.path.join(r, "gem", "config", "plugins", "riskrails"),
                 lambda p: {"GEMINI_HOME": os.path.dirname(os.path.dirname(os.path.dirname(p)))}),
                ("antigravity-cli", lambda r: os.path.join(r, "home", ".gemini", "antigravity-cli", "plugins", "riskrails"),
                 lambda _p: {}),
                ("project .agents", lambda r: os.path.join(r, "proj", ".agents", "plugins", "riskrails"),
                 lambda _p: {}),
            )
            for label, path_fn, extra_env in candidates:
                case_root = os.path.join(self.tmp, skill, label.replace(" ", "_"))
                home_dir = os.path.join(case_root, "home")
                proj_dir = os.path.join(case_root, "proj")
                os.makedirs(home_dir, exist_ok=True)
                os.makedirs(proj_dir, exist_ok=True)
                target_root = path_fn(case_root)
                self.make_skill_tree(target_root, skill)
                env = clean_env(HOME=home_dir, PATH=os.environ.get("PATH", "/usr/bin:/bin"))
                env.update(extra_env(target_root))
                with self.subTest(skill=skill, candidate=label):
                    resolved = self.run_lookup(snippet, proj_dir, env)
                    self.assertEqual(resolved, target_root)


if __name__ == "__main__":
    unittest.main()
