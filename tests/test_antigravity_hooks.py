#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
Antigravity PreToolUse hook adapter tests (ai-guard.py, cap-large-read.py, guard/common.py).
"""
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from guard_harness import PLUGIN, run  # noqa: E402  pylint: disable=wrong-import-position

HOOKS = os.path.join(PLUGIN, "hooks")
sys.path.insert(0, HOOKS)
from guard import common  # noqa: E402  pylint: disable=wrong-import-position

AI_GUARD = ["python3", "-I", "-S", os.path.join(HOOKS, "ai-guard.py")]
CAP_LARGE_READ = ["python3", "-I", "-S", os.path.join(HOOKS, "cap-large-read.py")]


def ag_payload(name, args=None, cwd=None, **extra):
    """Build an Antigravity camelCase PreToolUse hook payload."""
    body = {
        "hookEventName": "PreToolUse",
        "toolCall": {"name": name, "id": "call-1"},
    }
    if args is not None:
        body["toolCall"]["args"] = args
    if cwd is not None:
        body["cwd"] = cwd
    body.update(extra)
    return body


def ag_decision(out):
    """Parse Antigravity hook output: ('allow', None) or (decision, reason)."""
    if not out:
        return "allow", ""
    data = json.loads(out)
    self_keys = set(data.keys())
    if "hookSpecificOutput" in self_keys:
        return "claude_format", json.dumps(data)
    return data.get("decision", "malformed"), data.get("reason", "")


class TestAntigravityPayload(unittest.TestCase):
    def test_antigravity_fields_and_tool_mapping(self):
        cases = (
            ("run_command", {"CommandLine": "git status"}, "Bash", "git status"),
            ("run_command", {"command": "ls -la"}, "Bash", "ls -la"),
            ("read_file", {"Path": "src/a.py"}, "Read", ""),
            ("view_file", {"AbsolutePath": "/repo/src/a.py"}, "Read", ""),
            ("write_file", {"Path": "src/a.py"}, "Write", ""),
            ("write_to_file", {"TargetFile": "src/a.py"}, "Write", ""),
            ("edit_file", {"Path": "src/a.py"}, "Edit", ""),
            ("replace_file_content", {"TargetFile": "src/a.py"}, "Edit", ""),
            ("multi_replace_file_content", {"TargetFile": "src/a.py"}, "Edit", ""),
        )
        for raw_name, args, want_tool, want_cmd in cases:
            with self.subTest(raw_name=raw_name):
                raw = json.dumps(ag_payload(
                    raw_name, args,
                    workspacePaths=["/ws/proj"],
                    conversationId="conv-42",
                    transcriptPath="/tmp/t.jsonl",
                )).encode("utf-8")
                p = common.Payload(raw, "/pwd")
                self.assertTrue(p.is_antigravity)
                self.assertEqual(p.tool_raw, raw_name)
                self.assertEqual(p.tool, want_tool)
                self.assertEqual(p.cwd, "/ws/proj")
                self.assertEqual(p.session_id, "conv-42")
                self.assertEqual(p.transcript_path, "/tmp/t.jsonl")
                self.assertEqual(p.tool_use_id, "call-1")
                self.assertEqual(p.bash_command(), want_cmd)

    def test_claude_payload_leaves_is_antigravity_false(self):
        raw = json.dumps({
            "hook_event_name": "PreToolUse",
            "tool_name": "Bash",
            "cwd": "/repo",
            "tool_input": {"command": "git status"},
        }).encode("utf-8")
        p = common.Payload(raw, "/pwd")
        self.assertFalse(p.is_antigravity)
        self.assertEqual(p.tool, "Bash")
        self.assertEqual(p.bash_command(), "git status")

    def test_target_paths_variants(self):
        for key in ("Path", "TargetFile", "AbsolutePath", "file_path"):
            with self.subTest(key=key):
                raw = json.dumps(ag_payload("edit_file", {key: "/repo/a.py"}, cwd="/repo")).encode("utf-8")
                p = common.Payload(raw, "/pwd")
                self.assertEqual(p.target_paths(), ["/repo/a.py"])

    def test_deny_antigravity_json_and_claude_deny_json_unchanged(self):
        ag = json.loads(common.deny_antigravity_json("blocked\nline2").decode("utf-8"))
        self.assertEqual(ag, {"decision": "deny", "reason": "blocked\nline2"})
        cl = json.loads(common.deny_json("blocked").decode("utf-8"))
        self.assertIn("hookSpecificOutput", cl)


class TestAntigravityAiGuard(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = os.path.join(self.tmp, "project")
        os.makedirs(os.path.join(self.root, ".ai", "state"))
        os.makedirs(os.path.join(self.root, "src"))
        home = os.path.join(self.tmp, "home")
        os.makedirs(os.path.join(home, ".claude", "hooks"))
        self.env = dict(os.environ, HOME=home)
        with open(os.path.join(self.root, ".env"), "w", encoding="utf-8") as fh:
            fh.write("SECRET=1\n")
        with open(os.path.join(self.root, "src", "allowed.py"), "w", encoding="utf-8") as fh:
            fh.write("x = 1\n")
        self.write_state("implementation", "s1", ["src/allowed.py"])

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def write_state(self, stage, step_id, allowed):
        with open(os.path.join(self.root, ".ai", "state", "state.json"), "w", encoding="utf-8") as fh:
            json.dump({
                "task_id": "T-2026-12-14-001",
                "current_stage": stage,
                "approved_plan": {
                    "current_step_id": step_id,
                    "steps": [{"step_id": step_id, "allowed_files": allowed, "forbidden_files": []}],
                },
            }, fh)

    def run_guard(self, payload, env=None):
        return run(AI_GUARD, payload, env=env or self.env)

    def test_run_command_git_and_control_file(self):
        for cmd in ("git push --force", "rm .ai/state/state.json"):
            for key in ("CommandLine", "command"):
                with self.subTest(cmd=cmd, key=key):
                    rc, out = self.run_guard(ag_payload("run_command", {key: cmd}, cwd=self.root))
                    self.assertEqual(rc, 0)
                    dec, reason = ag_decision(out)
                    self.assertEqual(dec, "deny", out)
                    self.assertTrue(reason)
        rc, out = self.run_guard(ag_payload("run_command", {"CommandLine": "git status"}, cwd=self.root))
        self.assertEqual((rc, out), (0, ""))

    def test_read_file_and_view_file_secret_denied(self):
        for tool_name, path_key in (("read_file", "Path"), ("view_file", "AbsolutePath"),
                                    ("view_file", "TargetFile")):
            with self.subTest(tool_name=tool_name, path_key=path_key):
                rc, out = self.run_guard(ag_payload(
                    tool_name, {path_key: os.path.join(self.root, ".env")}, cwd=self.root))
                self.assertEqual(rc, 0)
                dec, _ = ag_decision(out)
                self.assertEqual(dec, "deny", out)

        rc, out = self.run_guard(ag_payload(
            "read_file", {"Path": os.path.join(self.root, "src", "allowed.py")}, cwd=self.root))
        self.assertEqual((rc, out), (0, ""))

    def test_write_and_edit_scope_enforcement(self):
        for tool_name, key in (("write_file", "Path"), ("write_to_file", "TargetFile"),
                               ("edit_file", "Path"), ("replace_file_content", "TargetFile"),
                               ("multi_replace_file_content", "TargetFile")):
            with self.subTest(case="outside", tool_name=tool_name):
                rc, out = self.run_guard(ag_payload(
                    tool_name, {key: os.path.join(self.root, "src", "other.py")}, cwd=self.root))
                self.assertEqual(rc, 0)
                dec, reason = ag_decision(out)
                self.assertEqual(dec, "deny", out)
                self.assertIn("SCOPE_CHANGE_REQUIRED", reason)

            with self.subTest(case="inside", tool_name=tool_name):
                rc, out = self.run_guard(ag_payload(
                    tool_name, {key: os.path.join(self.root, "src", "allowed.py")}, cwd=self.root))
                self.assertEqual((rc, out), (0, ""))

    def test_a_dispatched_step_leaves_the_task_wide_scope(self):
        state_path = os.path.join(self.root, ".ai", "state", "state.json")
        with open(state_path, encoding="utf-8") as fh:
            state = json.load(fh)
        state["owner_session"] = {"runtime": "codex", "id": "parent", "since": "t"}
        state["steps"] = [{"id": "s1", "files": ["src/other.py"], "tests": [], "status": "in_progress",
                           "started_at": "t"}]
        with open(state_path, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        for extra in ({}, {"agent_id": "ag1"}):
            payload = ag_payload("write_file", {"Path": os.path.join(self.root, "src", "allowed.py")}, cwd=self.root)
            payload.update(extra, conversationId="unverified")
            self.assertEqual(self.run_guard(payload), (0, ""))
            payload = ag_payload("write_file", {"Path": os.path.join(self.root, "src", "other.py")}, cwd=self.root)
            payload.update(extra)
            self.assertEqual(ag_decision(self.run_guard(payload)[1])[0], "deny")

    def test_workspace_paths_fallback_when_cwd_absent(self):
        rc, out = self.run_guard(ag_payload(
            "edit_file", {"Path": "src/other.py"}, workspacePaths=[self.root]))
        self.assertEqual(rc, 0)
        dec, reason = ag_decision(out)
        self.assertEqual(dec, "deny", out)
        self.assertIn("SCOPE_CHANGE_REQUIRED", reason)

    def test_ai_project_root_fallback_antigravity_only(self):
        worktree = os.path.join(self.tmp, "worktree")
        os.makedirs(os.path.join(worktree, "src"))
        env = dict(self.env, AI_PROJECT_ROOT=self.root)
        # Antigravity payload in worktree without .ai/ uses AI_PROJECT_ROOT to find .ai/
        rc, out = self.run_guard(ag_payload(
            "read_file", {"Path": os.path.join(self.root, ".env")}, cwd=worktree), env=env)
        self.assertEqual(rc, 0)
        self.assertEqual(ag_decision(out)[0], "deny")
        # Claude payload in worktree without .ai/ does NOT read AI_PROJECT_ROOT
        rc, out = self.run_guard({
            "hook_event_name": "PreToolUse",
            "tool_name": "Read",
            "cwd": worktree,
            "tool_input": {"file_path": os.path.join(self.root, ".env")},
        }, env=env)
        self.assertEqual((rc, out), (0, ""))

    def test_google_git_consent_requires_terminal(self):
        for command in ("git commit -m demo", "git push origin topic"):
            _, out = self.run_guard(ag_payload("run_command", {"command": command}, cwd=self.root))
            self.assertEqual(ag_decision(out)[0], "deny")
            self.assertIn("human terminal", out)

    def test_scope_in_linked_worktree(self):
        tree = os.path.join(self.tmp, "linked")
        git = ["git", "-C", self.root]
        subprocess.run(git + ["init", "-q"], check=True)
        subprocess.run(git + ["add", "src"], check=True)
        subprocess.run(git + ["-c", "user.name=test", "-c", "user.email=t@example.org",
                              "-c", "commit.gpgsign=false", "commit", "-qm", "base"], check=True)
        subprocess.run(git + ["worktree", "add", "--detach", "-q", tree], check=True)
        nested = os.path.join(self.root, ".worktrees", "linked")
        subprocess.run(git + ["worktree", "add", "--detach", "-q", nested], check=True)
        env = dict(self.env, AI_PROJECT_ROOT=self.root)
        for path, expected in ((os.path.join(self.tmp, "scratch.py"), "allow"),
                               (os.path.join(self.root, "src/other.py"), "deny"),
                               ("src/other.py", "deny")):
            with self.subTest(scratch_enabled=True, path=path):
                _, out = self.run_guard(ag_payload("edit_file", {"Path": path}, cwd=tree), env=env)
                self.assertEqual(ag_decision(out)[0], expected, out)
                if path == "src/other.py":
                    hint = ag_decision(out)[1].split("To add it: ")[-1]
                    self.assertEqual(shlex.split(hint), ["state.py", "--root", self.root, "start", "--amend",
                                                         "--files", "+src/other.py", "--why", "<why>"])
        # Pin the original worktree matrix with the external temp pass disabled.
        os.makedirs(os.path.join(self.root, ".ai/policies"))
        with open(os.path.join(self.root, ".ai/policies/scope.json"), "w", encoding="utf-8") as fh:
            json.dump({"scratch": {"temp": False}}, fh)
        for cwd, path, expected in (
                (nested, "src/allowed.py", "allow"),
                (nested, "src/other.py", "deny"),
                (tree, "src/allowed.py", "allow"),
                (os.path.join(tree, "src"), os.path.join(tree, "src/allowed.py"), "allow"),
                (tree, "src/other.py", "deny"),
                (tree, os.path.join(self.tmp, "src/allowed.py"), "deny"),
                (self.tmp, "src/allowed.py", "deny")):
            with self.subTest(cwd=cwd, path=path):
                _, out = self.run_guard(ag_payload("edit_file", {"Path": path}, cwd=cwd), env=env)
                self.assertEqual(ag_decision(out)[0], expected, out)

    def test_malformed_and_empty_antigravity_payloads_fail_open(self):
        bad_inputs = (
            "",
            "{not json",
            json.dumps({"hookEventName": "PreToolUse", "toolCall": "not-a-dict"}),
            json.dumps({"hookEventName": "PreToolUse", "toolCall": {}}),
            json.dumps({"hookEventName": "PreToolUse", "toolCall": {"name": 123}}),
            json.dumps({"hookEventName": "PreToolUse", "toolCall": {"name": ""}}),
            json.dumps(ag_payload("run_command", args=None, cwd=self.root)),
            json.dumps(ag_payload("run_command", args="bad", cwd=self.root)),
            json.dumps(ag_payload("edit_file", args={"Path": 42}, cwd=self.root)),
        )
        for raw in bad_inputs:
            with self.subTest(raw=raw[:80]):
                rc, out = self.run_guard(raw)
                self.assertEqual((rc, out), (0, ""))


class TestAntigravityCapLargeRead(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.big = os.path.join(self.tmp, "big.txt")
        self.small = os.path.join(self.tmp, "small.txt")
        with open(self.big, "w", encoding="utf-8") as fh:
            fh.write("line\n" * 4500)
        with open(self.small, "w", encoding="utf-8") as fh:
            fh.write("line\n" * 10)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_unbounded_vs_bounded_reads(self):
        for tool_name, path_key in (("read_file", "Path"), ("view_file", "TargetFile"),
                                    ("view_file", "AbsolutePath")):
            with self.subTest(case="unbounded_big", tool_name=tool_name, path_key=path_key):
                rc, out = run(CAP_LARGE_READ, ag_payload(tool_name, {path_key: self.big}))
                self.assertEqual(rc, 0)
                dec, reason = ag_decision(out)
                self.assertEqual(dec, "deny", out)
                self.assertIn("4500 lines", reason)

            with self.subTest(case="bounded_ok", tool_name=tool_name, path_key=path_key):
                rc, out = run(CAP_LARGE_READ, ag_payload(
                    tool_name, {path_key: self.big, "StartLine": 1, "EndLine": 200}))
                self.assertEqual((rc, out), (0, ""))

        # Explicit range larger than MAX_LINES is denied
        rc, out = run(CAP_LARGE_READ, ag_payload(
            "read_file", {"Path": self.big, "StartLine": 1, "EndLine": 4500}))
        self.assertEqual(rc, 0)
        self.assertEqual(ag_decision(out)[0], "deny")

        # Small file unbounded is allowed
        rc, out = run(CAP_LARGE_READ, ag_payload("read_file", {"Path": self.small}))
        self.assertEqual((rc, out), (0, ""))

        # Relative path resolved against cwd / workspacePaths
        rc, out = run(CAP_LARGE_READ, ag_payload("read_file", {"Path": "big.txt"}, cwd=self.tmp))
        self.assertEqual(rc, 0)
        self.assertEqual(ag_decision(out)[0], "deny")

    def test_start_end_edge_cases_fail_safely(self):
        # Missing one bound treats read as unbounded (denies big, allows small)
        for args in ({"Path": self.big, "StartLine": 10}, {"Path": self.big, "EndLine": 100}):
            with self.subTest(missing_bound=args):
                rc, out = run(CAP_LARGE_READ, ag_payload("read_file", args))
                self.assertEqual(rc, 0)
                self.assertEqual(ag_decision(out)[0], "deny")

        # Invalid ranges / non-int bounds fail open without crashing
        for args in (
            {"Path": self.big, "StartLine": 100, "EndLine": 50},
            {"Path": self.big, "StartLine": 0, "EndLine": 50},
            {"Path": self.big, "StartLine": -1, "EndLine": 50},
            {"Path": self.big, "StartLine": "1", "EndLine": 50},
            {"Path": self.big, "StartLine": True, "EndLine": 50},
            {"Path": self.big, "StartLine": 1.5, "EndLine": 50},
        ):
            with self.subTest(bad_range=args):
                rc, out = run(CAP_LARGE_READ, ag_payload("read_file", args))
                self.assertEqual((rc, out), (0, ""))

    def test_legacy_read_distinguishes_numeric_and_text_zero(self):
        for limit, allowed in ((0, False), ("0", True)):
            with self.subTest(limit=limit):
                rc, out = run(CAP_LARGE_READ, {"tool_name": "Read",
                    "tool_input": {"file_path": self.big, "limit": limit}})
                self.assertEqual(rc, 0)
                self.assertEqual(out == "", allowed)

    def test_claude_read_preserved_and_malformed_fails_open(self):
        rc, out = run(CAP_LARGE_READ, {
            "hook_event_name": "PreToolUse",
            "tool_name": "Read",
            "tool_input": {"file_path": self.big},
        })
        self.assertEqual(rc, 0)
        data = json.loads(out)
        self.assertEqual(data["hookSpecificOutput"]["permissionDecision"], "deny")

        for raw in (
            "",
            "{bad",
            "[]",
            json.dumps({"hookEventName": "PreToolUse", "toolCall": "bad"}),
            json.dumps(ag_payload("read_file", args=None)),
            json.dumps(ag_payload("run_command", args={"CommandLine": "ls"})),
        ):
            with self.subTest(raw=raw):
                rc, out = run(CAP_LARGE_READ, raw)
                self.assertEqual((rc, out), (0, ""))


if __name__ == "__main__":
    unittest.main()
