"""exec" python3 -I "$0" "$@"
AI_UNATTENDED is one rule in every reader (risk 0587; docs/sdlc/specs/shared-task-state.md R9).

The rule: set when the value is non-empty and not 0, false or no, case and blanks ignored. Six places
read it, in four packages that install apart:

- hooks/guard: unattended.ai_unattended (dialog and runtime_budget call it), and the path guard's
  approve rule, seen here through the hook itself;
- skills/ai-task rr_state/fs.ai_unattended;
- skills/project-update rr_update/gate.ai_unattended;
- skills/rr-setup setup.ai_unattended.

Each reader gets the same values, and all of them must give the same answer.
"""
import contextlib
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest

TESTS = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(TESTS)
sys.path.insert(0, TESTS)
from guard_harness import decision, guard, run  # noqa: E402  pylint: disable=wrong-import-position

# (value, set?) — None means the variable is absent.
VALUES = ((None, False), ("", False), ("0", False), ("false", False), ("FALSE", False), ("No", False),
          (" no ", False), (" 0 ", False), ("\t\n", False), (" ", False), (" 0 ", False),
          ("1", True), (" 1 ", True), ("yes", True), ("true", True), ("anything", True), ("nein", True),
          ("é", True))


def load(name, path, extra_path):
    """The module at `path`, imported as `name` with `extra_path` first on sys.path."""
    sys.path.insert(0, extra_path)
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path.remove(extra_path)


@contextlib.contextmanager
def env_value(value):
    old = os.environ.get("AI_UNATTENDED")
    if value is None:
        os.environ.pop("AI_UNATTENDED", None)
    else:
        os.environ["AI_UNATTENDED"] = value
    try:
        yield
    finally:
        if old is None:
            os.environ.pop("AI_UNATTENDED", None)
        else:
            os.environ["AI_UNATTENDED"] = old


class TestUnattendedParity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        hooks = os.path.join(PLUGIN, "hooks")
        sys.path.insert(0, hooks)
        from guard import dialog, runtime_budget  # pylint: disable=import-outside-toplevel
        cls.dialog, cls.runtime_budget = dialog, runtime_budget
        ai_task = os.path.join(PLUGIN, "skills", "ai-task")
        sys.path.insert(0, ai_task)
        from rr_state import fs  # pylint: disable=import-outside-toplevel
        cls.fs = fs
        update = os.path.join(PLUGIN, "skills", "project-update")
        sys.path.insert(0, update)
        from rr_update import gate  # pylint: disable=import-outside-toplevel
        cls.gate = gate
        cls.setup = load("rr_setup_for_parity", os.path.join(PLUGIN, "skills", "rr-setup", "setup.py"),
                         os.path.join(PLUGIN, "skills", "rr-setup"))
        cls.tmp = tempfile.mkdtemp()
        cls.root = os.path.join(cls.tmp, "project")
        os.makedirs(os.path.join(cls.root, ".ai", "state"))
        os.makedirs(os.path.join(cls.root, ".ai", "policies"))
        with open(os.path.join(cls.root, ".ai", "state", "state.json"), "w", encoding="utf-8") as fh:
            json.dump({"current_stage": "human_approval", "task_id": "T-1"}, fh)
        with open(os.path.join(cls.root, ".ai", "policies", "path-guard.json"), "w", encoding="utf-8") as fh:
            fh.write("{}\n")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def path_guard(self, value):
        """True when the path guard lets `state.py approve` through with a task in flight: its unattended route."""
        env = {k: v for k, v in os.environ.items()
               if k not in ("AI_UNATTENDED", "CLAUDE_CODE_SESSION_ATTENDED", "CLAUDECODE", "CODEX_THREAD_ID")}
        if value is not None:
            env["AI_UNATTENDED"] = value
        payload = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": self.root,
                   "tool_input": {"command": "python3 /home/u/.claude/skills/ai-task/state.py --root . approve --by ivan"}}
        out = run(guard("paths"), payload, env=env, cwd=self.root)[1]
        self.assertIn(decision(out), ("allow", "deny"), out[:300])
        return decision(out) == "allow"

    def readers(self):
        return (("hooks/guard/dialog", self.dialog.ai_unattended),
                ("hooks/guard/runtime_budget", self.runtime_budget.ai_unattended),
                ("rr_state/fs", self.fs.ai_unattended),
                ("rr_update/gate", self.gate.ai_unattended),
                ("rr-setup/setup", self.setup.ai_unattended))

    def test_every_reader_gives_the_same_answer(self):
        for value, want in VALUES:
            with env_value(value):
                for name, reader in self.readers():
                    with self.subTest(reader=name, value=value):
                        self.assertIs(reader(), want)
            with self.subTest(reader="hooks/guard/paths (the approve rule)", value=value):
                self.assertIs(self.path_guard(value), want)

    def test_the_hooks_have_one_definition(self):
        """hooks/guard keeps one ai_unattended; dialog and runtime_budget use it, paths calls it."""
        self.assertIs(self.dialog.ai_unattended, self.runtime_budget.ai_unattended)
        with open(os.path.join(PLUGIN, "hooks", "guard", "paths.py"), encoding="utf-8") as fh:
            source = fh.read()
        self.assertNotIn('"AI_UNATTENDED"', source)
        self.assertIn("ai_unattended()", source)


if __name__ == "__main__":
    unittest.main()
