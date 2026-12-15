#!/usr/bin/env python3
"""Validate Antigravity native plugin manifest, root hooks.json, and package.json packaging."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXPECTED_MATCHERS = (
    ("read_file|view_file", "./hooks/cap-large-read.py"),
    (
        "run_command|read_file|view_file|write_file|write_to_file|"
        "edit_file|replace_file_content|multi_replace_file_content",
        "python3 -I -S ./hooks/ai-guard.py",
    ),
)


def read_json(path):
    """Read and parse a UTF-8 JSON file."""
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def extract_relative_hook_script(command):
    """Return the ./hooks/... script path referenced in a command string."""
    match = re.search(r"(\./hooks/[\w.-]+)", command)
    return match.group(1) if match else None


class TestAntigravityPlugin(unittest.TestCase):
    """Antigravity plugin manifest, root hooks.json, and npm file list."""

    def test_plugin_manifest_matches_package_metadata(self):
        manifest_path = os.path.join(ROOT, ".antigravity-plugin", "plugin.json")
        self.assertTrue(os.path.isfile(manifest_path), ".antigravity-plugin/plugin.json missing")
        manifest = read_json(manifest_path)
        pkg = read_json(os.path.join(ROOT, "package.json"))

        for key in ("name", "version", "description", "author", "homepage", "repository", "license"):
            self.assertIn(key, manifest, "missing key %r in plugin.json" % key)
            self.assertTrue(manifest[key], "empty key %r in plugin.json" % key)

        self.assertEqual(manifest["name"], pkg["name"])
        self.assertEqual(manifest["version"], pkg["version"])
        self.assertEqual(manifest["license"], pkg["license"])
        self.assertEqual(manifest["homepage"], pkg["homepage"])
        if isinstance(manifest["author"], dict):
            self.assertEqual(manifest["author"].get("name"), pkg["author"])
        else:
            self.assertEqual(manifest["author"], pkg["author"])

    def test_package_json_includes_antigravity_files(self):
        pkg = read_json(os.path.join(ROOT, "package.json"))
        files = pkg.get("files", [])
        self.assertIn(".antigravity-plugin/", files)
        self.assertIn("hooks.json", files)

    def test_root_hooks_json_schema_and_targets(self):
        hooks_path = os.path.join(ROOT, "hooks.json")
        self.assertTrue(os.path.isfile(hooks_path), "root hooks.json missing")
        doc = read_json(hooks_path)
        self.assertIn("riskrails-guards", doc)
        guard_spec = doc["riskrails-guards"]
        self.assertIsInstance(guard_spec, dict)
        pre_tool = guard_spec.get("PreToolUse")
        self.assertIsInstance(pre_tool, list)
        self.assertEqual(len(pre_tool), len(EXPECTED_MATCHERS))

        observed = []
        for entry in pre_tool:
            self.assertIsInstance(entry, dict)
            matcher = entry.get("matcher")
            handlers = entry.get("hooks")
            self.assertIsInstance(matcher, str)
            self.assertIsInstance(handlers, list)
            self.assertEqual(len(handlers), 1)
            handler = handlers[0]
            self.assertEqual(handler.get("type"), "command")
            command = handler.get("command", "")
            timeout = handler.get("timeout")
            self.assertIsInstance(timeout, int)
            self.assertGreater(timeout, 0)
            rel_script = extract_relative_hook_script(command)
            self.assertIsNotNone(rel_script, "command must use relative ./hooks/... path: %r" % command)
            abs_script = os.path.normpath(os.path.join(ROOT, rel_script))
            self.assertTrue(os.path.isfile(abs_script), "hook script missing: %s" % abs_script)
            self.assertTrue(os.access(abs_script, os.X_OK), "hook script not executable: %s" % abs_script)
            observed.append((matcher, command))

        self.assertEqual(tuple(observed), EXPECTED_MATCHERS)

    def test_agy_plugin_validate_on_staged_antigravity_files(self):
        agy = shutil.which("agy")
        if not agy:
            self.skipTest("agy CLI is not installed on PATH")
        with tempfile.TemporaryDirectory(prefix="agy-plugin-") as tmp:
            shutil.copytree(os.path.join(ROOT, ".antigravity-plugin"), os.path.join(tmp, ".antigravity-plugin"))
            shutil.copyfile(os.path.join(ROOT, "hooks.json"), os.path.join(tmp, "hooks.json"))
            shutil.copytree(os.path.join(ROOT, "hooks"), os.path.join(tmp, "hooks"),
                            ignore=shutil.ignore_patterns("__pycache__", "hooks.json", "codex-hooks.json"))
            res = subprocess.run([agy, "plugin", "validate", tmp, "--strict", "--json"],
                                 capture_output=True, text=True, check=False)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            report = json.loads(res.stdout)
            self.assertEqual(report.get("manifest"), ".antigravity-plugin/plugin.json")
            self.assertEqual(report.get("components", {}).get("hooks"), 1)
            bad = [f for f in report.get("findings", []) if f.get("severity") in ("error", "warning")]
            self.assertEqual(bad, [], report)

    def test_agy_plugin_validate_repo_accepts_manifest_and_root_hooks(self):
        agy = shutil.which("agy")
        if not agy:
            self.skipTest("agy CLI is not installed on PATH")
        res = subprocess.run([agy, "plugin", "validate", ROOT, "--json"],
                             capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        report = json.loads(res.stdout)
        self.assertEqual(report.get("manifest"), ".antigravity-plugin/plugin.json")
        self.assertEqual(report.get("components", {}).get("hooks"), 1)
        errors = [f for f in report.get("findings", []) if f.get("severity") == "error"]
        self.assertEqual(errors, [], report)
        owned_bad = [
            f for f in report.get("findings", [])
            if f.get("severity") in ("error", "warning")
            and f.get("file") in (".antigravity-plugin/plugin.json", "hooks.json")
        ]
        self.assertEqual(owned_bad, [], report)


if __name__ == "__main__":
    unittest.main()
