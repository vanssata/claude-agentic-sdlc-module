"""Installer isolation with synthetic logins."""
import json
import os
from pathlib import Path
import tempfile
import unittest

from install_harness import install
from test_install_routes import make_plugin_cache
from test_install_wizard_pty import ESC, Term
from test_profile_detect import jwt


class TestInstances(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = {"HOME": tmp.name, "PATH": tmp.name + os.pathsep + os.environ["PATH"]}

    def cli(self, *args, ok=True, **env):
        code, output = install(*map(str, args), "--yes", env={**self.env, **env})
        self.assertEqual(code == 0, ok, output[-1500:])
        return output

    def put(self, name, data):
        file = self.root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(data), encoding="utf-8")

    def test_isolation(self):
        self.put(".claude.json", {"oauthAccount": {"organizationType": "claude_max"}})
        self.put(".codex/auth.json", {"tokens": {"id_token": jwt("plus")}})
        for option in ("--home", "--codex-home"):
            self.cli(option, self.root / "empty", "--dry-run", ok=False)
        alt = self.root / "work account"
        self.put(alt / ".claude.json", {"oauthAccount": {"organizationType": "claude_pro"}})
        out = self.cli("--target", "claude", "--dry-run", CLAUDE_CONFIG_DIR=str(alt))
        self.assertIn("plan=pro", out)
        self.assertIn(str(alt), out)

    def test_lifecycle(self):
        plans = {".claude": "max", ".claude-team": "pro", ".codex": "plus", ".codex-work": "business"}
        for name, plan in plans.items():
            (self.root / name).mkdir()
            if "claude" in name:
                self.put((".claude.json" if name == ".claude" else name + "/.claude.json"),
                         {"oauthAccount": {"organizationType": "claude_" + plan}})
            else:
                self.put(name + "/auth.json", {"tokens": {"id_token": jwt(plan)}})
        (self.root / ".claude-alias").symlink_to(self.root / ".claude-team")
        profiles = {name: self.root / name / "riskrails/profile.json" for name in plans}
        preview = self.cli("--dry-run")
        self.assertFalse(any(p.exists() for p in profiles.values()))
        self.assertEqual(preview.count("== claude: target directory"), 2)
        for iteration in range(2):
            self.cli(*(["--all-instances"] if iteration else []))
            for name, profile in profiles.items():
                data = json.loads(profile.read_text())
                self.assertEqual(data["plan"], plans[name])
                if not iteration:
                    self.put(profile, dict(data, plugin_version="4.10.1"))
                    if "-" in name:
                        settings = "settings.json" if "claude" in name else "hooks.json"
                        config = self.root / name / settings
                        legacy = config.read_text().replace(str(config.parent), "$HOME/" + name.split("-")[0])
                        config.write_text(legacy)
                else:
                    self.assertNotEqual(data["plugin_version"], "4.10.1")
        for name, option, settings in ((".claude-team", "--home", "settings.json"),
                                       (".codex-work", "--codex-home", "hooks.json")):
            root = self.root / name
            config = root / settings
            self.assertIn(str(root), config.read_text())
            self.assertNotIn("$HOME/" + name.split("-")[0] + "/hooks/", config.read_text())
            self.cli("--uninstall", option, root)
            self.assertFalse(profiles[name].exists())
            self.assertNotIn("runtime-gate.py", config.read_text())
            self.assertTrue((root / (".claude.json" if option == "--home" else "auth.json")).exists())
        self.assertTrue(profiles[".claude"].exists() and profiles[".codex"].exists())

    def test_default_and_alternate(self):
        client = self.root / "claude"
        client.write_text("#!/bin/sh\nexit 0\n")
        client.chmod(0o755)
        self.put(".claude.json", {"oauthAccount": {"organizationType": "claude_max"}})
        self.put(".codex-work/auth.json", {"tokens": {"id_token": jwt("plus")}})
        # Only the CLI and the global login exist for the default client.
        out = self.cli("--dry-run", PATH=str(self.root) + os.pathsep + os.defpath)
        self.assertIn("== claude: plan=max", out)
        self.assertIn("== codex: plan=plus", out)

    def test_bound_hooks_with_native_plugin(self):
        base = self.root / "other"
        for runtime, flag, plan in (("claude", "--home", "pro"), ("codex", "--codex-home", "plus")):
            home = base / ("." + runtime)
            alias = self.root / (runtime + "-alias")
            home.mkdir(parents=True)
            alias.symlink_to(home)
            option = "--plan" if runtime == "claude" else "--codex-plan"
            self.cli(flag, alias, option, plan)
            config = home / ("settings.json" if runtime == "claude" else "hooks.json")
            self.assertIn(str(home), config.read_text())
            self.assertIn("ai-guard.py", config.read_text())
            make_plugin_cache(str(base), runtime)
            self.cli(flag, home, option, plan)
            self.assertNotIn("ai-guard.py", config.read_text())

    def test_discovered_instance_can_cancel(self):
        alt = self.root / ".claude-work"
        self.put(alt / ".claude.json", {"oauthAccount": {"organizationType": "claude_pro"}})
        term = Term(["--all-instances"], dict(self.env, TERM="xterm", NO_COLOR="1"))
        term.expect("step 1 of")
        term.send(ESC)
        code, _ = term.finish()
        self.assertEqual(code, 130)
        self.assertFalse((alt / "riskrails").exists())

    def test_native(self):
        agy = self.root / "agy"
        agy.write_text("""#!/bin/sh
set -eu
dir="$HOME/.gemini/config/plugins/riskrails"
case "$2" in
install) mkdir -p "$dir"; echo installed >>"$dir/count";;
uninstall) rm "$dir/count";;
*) exit 7;;
esac
""")
        agy.chmod(0o755)
        a, b = [self.root / name for name in (".gemini", ".gemini-work")]
        args = ("--antigravity-home", a, "--antigravity-home", b)
        self.cli(*args, "--dry-run")
        self.assertFalse(a.exists() or b.exists())
        self.cli(*args)
        self.cli(*args)
        self.cli("--uninstall", "--antigravity-home", b)
        marker = "config/plugins/riskrails/count"
        self.assertFalse((b / marker).exists())
        self.assertEqual((a / marker).read_text().splitlines(), ["installed"] * 2)
