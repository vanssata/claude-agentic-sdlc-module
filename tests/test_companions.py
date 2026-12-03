"""F1/R17: `setup.py survey` lists the companion plugins of both runtimes, writes nothing, and
reports a missing or broken file as unknown."""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETUP = os.path.join(ROOT, "skills", "rr-setup", "setup.py")


def tree_sha(top):
    digest = hashlib.sha256()
    for base, dirs, files in os.walk(top):
        dirs.sort()
        for name in sorted(files):
            path = os.path.join(base, name)
            digest.update(os.path.relpath(path, top).encode())
            with open(path, "rb") as fh:
                digest.update(fh.read())
    return digest.hexdigest()


class Companions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = tmp.name
        self.root = os.path.join(self.top, "project")
        self.claude = os.path.join(self.top, "claude")
        self.codex = os.path.join(self.top, "codex")
        for path in (self.root, self.claude, self.codex):
            os.makedirs(path)

    def put(self, base, rel, text):
        path = os.path.join(base, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def survey(self):
        before = tree_sha(self.top)
        env = dict(os.environ, CLAUDE_CONFIG_DIR=self.claude, CODEX_HOME=self.codex)
        done = subprocess.run([sys.executable, "-I", SETUP, "survey", "--root", self.root],
                              capture_output=True, text=True, env=env, check=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(tree_sha(self.top), before)
        return done.stdout

    def claude_enabled(self, **plugins):
        self.put(self.claude, "settings.json", json.dumps({"enabledPlugins": plugins}))

    def test_claude_only(self):
        self.claude_enabled(**{"commit-commands@m": True, "semgrep@m": True})
        out = self.survey()
        self.assertRegex(out, r"(?m)^\s+conflict\s+commit-commands — claude enabled")
        self.assertRegex(out, r"(?m)^\s+use\s+semgrep — claude enabled")
        self.assertLess(out.index("commit-commands"), out.index("semgrep"))
        self.assertRegex(out, r"(?m)^\s+unknown\s+codex — unknown")

    def test_codex_only(self):
        self.put(self.codex, "config.toml", '[plugins."superpowers@claude-plugins-official"]\nenabled = true\n'
                 '[plugins."serena@x"]\n')
        out = self.survey()
        self.assertRegex(out, r"(?m)^\s+conflict\s+superpowers — codex enabled in .*config\.toml")
        self.assertRegex(out, r"(?m)^\s+use\s+serena — codex enabled")
        self.assertRegex(out, r"(?m)^\s+unknown\s+claude — unknown")

    def test_codex_disabled_is_not_listed(self):
        self.put(self.codex, "config.toml", '[plugins."hookify@x"]\nenabled = false\n')
        self.assertNotIn("hookify", self.survey())

    def test_both(self):
        self.claude_enabled(**{"ralph-loop@m": True})
        self.put(self.codex, "config.toml", '[plugins."hookify@x"]\n')
        out = self.survey()
        self.assertRegex(out, r"(?m)^\s+conflict\s+ralph-loop — claude enabled")
        self.assertRegex(out, r"(?m)^\s+conflict\s+hookify — codex enabled")
        self.assertNotIn("unknown", out)

    def test_installed_plugins_json(self):
        self.put(self.claude, "plugins/installed_plugins.json",
                 json.dumps({"version": 2, "plugins": {"code-modernization@m": [{}]}}))
        out = self.survey()
        self.assertRegex(out, r"(?m)^\s+separate checkout\s+code-modernization — claude installed")

    def test_neither(self):
        out = self.survey()
        self.assertIn("companions:", out)
        self.assertRegex(out, r"(?m)^\s+unknown\s+claude — unknown")
        self.assertRegex(out, r"(?m)^\s+unknown\s+codex — unknown")
        self.assertNotRegex(out, r"(?m)^\s+(conflict|use)\s")

    def test_broken_files_are_unknown(self):
        self.put(self.claude, "settings.json", "{not json")
        self.put(self.claude, "plugins/installed_plugins.json", "[[")
        self.put(self.codex, "config.toml", "[plugins.\n=")
        out = self.survey()
        self.assertIn("settings.json is not valid JSON", out)
        self.assertIn("installed_plugins.json is not valid JSON", out)
        self.assertIn("config.toml is not valid TOML", out)

    def test_ui_signal_twig(self):
        self.put(self.root, "templates/base.html.twig", "<html>")
        self.assertRegex(self.survey(), r"(?m)^\s+recommend\s+frontend-design")

    def test_ui_signal_package_json(self):
        self.put(self.root, "package.json", json.dumps({"dependencies": {"vue": "3"}}))
        self.assertRegex(self.survey(), r"(?m)^\s+recommend\s+frontend-design")

    def test_no_ui_signal(self):
        self.put(self.root, "package.json", json.dumps({"dependencies": {"left-pad": "1"}}))
        self.assertNotIn("frontend-design", self.survey())

    def test_agent_sdk_signal(self):
        self.put(self.root, "package.json", json.dumps({"dependencies": {"@anthropic-ai/claude-agent-sdk": "1"}}))
        self.assertRegex(self.survey(), r"(?m)^\s+recommend\s+agent-sdk-dev")


if __name__ == "__main__":
    unittest.main()
