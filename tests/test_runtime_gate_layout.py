"""Layout of the runtime gate after WP6: hooks/runtime-gate.py is the entry, hooks/guard/runtime_*.py hold the work.

Pins the shape, not the behaviour (test_runtime_gate_characterization.py does that): the entry's five names and size,
the layer order of the imports, one home per name, no global, no __file__ and no CFG read at import time outside the
places that own them, and a hook copied without its guard/runtime_*.py modules failing open.
"""
import ast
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
LAYER = {"conf": 0, "store": 1, "task": 1, "quota": 2, "line": 2, "claude": 3, "codex": 3, "budget": 4}
ENTRY_NAMES = {"pre_tool_use", "HANDLERS", "cli", "statusline_main", "main"}


def parse(path):
    with open(path, encoding="utf-8") as fh:
        return ast.parse(fh.read())


def defined(tree):
    """Names bound at the top level by a def, a class or an assignment."""
    names = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.append(node.name)
        elif isinstance(node, ast.Assign):
            names += [n.id for t in node.targets for n in ast.walk(t)
                      if isinstance(n, ast.Name) and not isinstance(t, ast.Attribute)]
    return names


def modules():
    return {m: parse(os.path.join(HOOKS, "guard", "runtime_%s.py" % m)) for m in LAYER}


class TestRuntimeGateLayout(unittest.TestCase):
    def test_entry_defines_only_its_five_names_and_stays_small(self):
        self.assertEqual(set(defined(parse(ENTRY))), ENTRY_NAMES)
        with open(ENTRY, encoding="utf-8") as fh:
            self.assertLess(len(fh.read().splitlines()), 260)

    def test_imports_go_only_to_lower_layers(self):
        for name, tree in modules().items():
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("guard.runtime_"):
                    target = node.module[len("guard.runtime_"):]
                    self.assertLess(LAYER[target], LAYER[name], "%s imports %s" % (name, target))
                elif isinstance(node, (ast.Import, ast.ImportFrom)):
                    for alias in node.names if isinstance(node, ast.Import) else [ast.alias(node.module or "")]:
                        self.assertFalse(alias.name.split(".")[0] in ("rr_state", "state"),
                                         "%s imports %s" % (name, alias.name))

    def test_each_top_level_name_has_one_home(self):
        homes = {}
        for name, tree in modules().items():
            for item in defined(tree):
                homes.setdefault(item, []).append(name)
        for item, where in homes.items():
            self.assertEqual(len(where), 1, "%s defined in %s" % (item, where))

    def test_no_global_statement(self):
        for name, tree in modules().items():
            self.assertFalse([n for n in ast.walk(tree) if isinstance(n, ast.Global)], name)

    def test_file_is_read_only_in_the_entry_and_the_cfg_initialiser(self):
        for name, tree in modules().items():
            uses = [n for n in ast.walk(tree) if isinstance(n, ast.Name) and n.id == "__file__"]
            self.assertEqual(len(uses), 1 if name == "conf" else 0, name)

    def test_cfg_is_not_read_at_import_time(self):
        for name, tree in modules().items():
            early = []
            for node in tree.body:
                if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "CFG" for t in node.targets):
                    continue
                parts = [node]
                if isinstance(node, ast.FunctionDef):       # only what runs when the def statement does
                    parts = node.args.defaults + [d for d in node.args.kw_defaults if d] + node.decorator_list
                for part in parts:
                    early += [n for n in ast.walk(part) if isinstance(n, ast.Name) and n.id == "CFG"]
            self.assertEqual(early, [], "%s reads CFG at import time" % name)

    def test_no_module_has_a_deny_path(self):
        for name in LAYER:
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
