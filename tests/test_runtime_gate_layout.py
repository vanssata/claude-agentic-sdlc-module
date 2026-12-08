"""Two guarantees of the runtime gate's split (hooks/runtime-gate.py is the entry, hooks/guard/runtime_*.py hold the work).

No module under hooks/guard/runtime_*.py has a deny path of its own, and a hook copied without its
guard/runtime_*.py modules fails open. The module layout itself (names, layers, one home) is no longer pinned:
test_runtime_gate_characterization.py pins the behaviour.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from guard_harness import PLUGIN  # noqa: E402  pylint: disable=wrong-import-position

HOOKS = os.path.join(PLUGIN, "hooks")
ENTRY = os.path.join(HOOKS, "runtime-gate.py")
MODULES = ("conf", "store", "task", "quota", "line", "claude", "codex", "budget")


class TestRuntimeGateLayout(unittest.TestCase):
    def test_no_module_has_a_deny_path(self):
        for name in MODULES:
            with open(os.path.join(HOOKS, "guard", "runtime_%s.py" % name), encoding="utf-8") as fh:
                self.assertNotIn('"deny"', fh.read(), name)

    def test_a_partial_install_exits_zero_silently(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        hooks = os.path.join(tmp, "hooks")
        os.makedirs(hooks)
        shutil.copy(ENTRY, hooks)
        env = {"PATH": os.environ.get("PATH", ""), "HOME": tmp}
        payload = json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Agent",
                              "tool_input": {"model": "fable", "prompt": "p"}})
        line = json.dumps({"model": {"display_name": "Opus"}})
        for guard in (False, True):
            if guard:                                       # a guard/ without the runtime_*.py files
                shutil.copytree(os.path.join(HOOKS, "guard"), os.path.join(hooks, "guard"),
                                ignore=shutil.ignore_patterns("__pycache__", "runtime_*.py"))
            for args, stdin in (([], payload), (["statusline", "--line"], line)):
                proc = subprocess.run([sys.executable, "-I", "-S", os.path.join(hooks, "runtime-gate.py")] + args,
                                      input=stdin, capture_output=True, text=True, env=env, check=False)
                self.assertEqual((proc.returncode, proc.stdout, proc.stderr), (0, "", ""), "%s guard=%s" % (args, guard))


if __name__ == "__main__":
    unittest.main()
