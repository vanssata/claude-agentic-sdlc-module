"""Characterization of the plan detection and drift behaviour (WP2 s1, C2).

Pins what `state.py profile detect` and `profile set` do with the plan ids WP2 renamed
(`max20` -> `ultra`, Codex `pro` -> `pro-100|200|500`, Codex free/go/business). Written
green on the unchanged tree (s1); s3 moved the pinned values on purpose, and each move is
marked "WP2:" below, so the diff of this file shows exactly what changed.
"""
import concurrent.futures
import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_profile_detect import Home, write  # noqa: E402  pylint: disable=wrong-import-position,import-error

MAX20_ACCOUNT = {"oauthAccount": {"organizationType": "claude_max", "organizationRateLimitTier": "default_claude_max_20x"}}
MAX5_ACCOUNT = {"oauthAccount": {"organizationType": "claude_max", "organizationRateLimitTier": "default_claude_max_5x"}}


def capture_release_render(runtime, plan, fable, context):
    """Capture only managed model settings and hashes from an isolated clean install."""
    root = pathlib.Path(__file__).resolve().parent.parent
    with tempfile.TemporaryDirectory() as tmp:
        home = pathlib.Path(tmp)
        target = home / runtime
        env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": tmp,
               "CLAUDE_DIR": str(home / "claude"), "CODEX_DIR": str(home / "codex")}
        args = ["node", str(root / "bin/riskrails.js"), "--target", runtime, "--context", context, "--yes"]
        args += ["--plan", plan, "--fable", fable] if runtime == "claude" else ["--codex-plan", plan]
        subprocess.run(args, cwd=tmp, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True)
        if runtime == "claude":
            settings = json.loads((target / "settings.json").read_text(encoding="utf-8"))
            keys = ("model", "availableModels", "fallbackModel", "effortLevel", "modelSettings", "autoCompactWindow")
            block = target / "CLAUDE.md"
        else:
            settings = tomllib.loads((target / "config.toml").read_text(encoding="utf-8"))
            keys = ("model", "model_reasoning_effort", "agents")
            block = target / "AGENTS.md"

        def digest(data):
            return hashlib.sha256(data.replace(tmp.encode(), b"<HOME>")).hexdigest()

        content = block.read_bytes()
        start, end = b"<!-- riskrails:start -->", b"<!-- riskrails:end -->"
        content = content[content.index(start):content.index(end) + len(end)]
        agents = {}
        for p in sorted((target / "agents").iterdir()):
            if not p.is_file():
                continue
            data = p.read_bytes()
            if runtime == "codex":
                fields = tomllib.loads(data.decode())
                defaults = {k: fields[k] for k in ("model", "model_reasoning_effort") if k in fields}
            else:
                frontmatter = data.decode().split("---", 2)[1]
                defaults = dict(line.split(":", 1) for line in frontmatter.splitlines()
                                if line.startswith(("model:", "effort:")))
                defaults = {k: v.strip() for k, v in defaults.items()}
            agents[p.name] = {"sha256": digest(data), "defaults": defaults}
        return {"settings": {k: settings[k] for k in keys if k in settings},
                "block_sha256": digest(content), "agents": agents}


def capture_release_baseline():
    entries = {}
    plans = (("claude", ("pro", "team-pro", "team-max", "max", "ultra", "balanced-max")),
             ("codex", ("free", "go", "plus", "pro-100", "pro-200", "pro-500", "business", "balanced-max")))
    for runtime, names in plans:
        for plan in names:
            fables = ("yes", "no") if runtime == "claude" and plan in ("team-max", "max", "ultra") else ("no",)
            for fable in fables:
                for context in ("default", "economy"):
                    entries["/".join((runtime, plan, fable, context))] = capture_release_render(runtime, plan, fable, context)
    return {"version": 1, "release": "4.8.0",
            "normalization": "Replace the disposable HOME path with <HOME> before SHA-256; block hashes include markers but exclude surrounding text.",
            "entries": entries}


class ReleaseBaseline(unittest.TestCase):
    def test_old_pro_homes_upgrade_from_verified_legacy_fingerprints(self):
        root = pathlib.Path(__file__).resolve().parent.parent
        baseline = json.loads((root / "bin/model-defaults.json").read_text())
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            source = base / "old-source"
            source.mkdir()
            for name in ("bin", "profiles", "scripts", "skills", "agents", "hooks", "instructions", "ai", "codex", ".claude-plugin", ".codex-plugin"):
                shutil.copytree(root / name, source / name, ignore=shutil.ignore_patterns("__pycache__"))
            for name in ("package.json", "settings.common.json", "settings.gate.json", "hooks.json"):
                shutil.copy2(root / name, source / name)
            for plan in ("pro-100", "pro-200", "pro-500"):
                profile_path = source / "profiles" / ("codex-" + plan + ".json")
                profile = json.loads(profile_path.read_text())
                profile["session"]["model"] = "gpt-6.2-sol"
                profile["tiers"]["FAST"]["model"] = "gpt-6.1-terra"
                profile["tiers"]["EXPERT"]["model"] = "gpt-6.2-astra"
                profile["labels"] = {"gpt-6.1-terra": "Terra", "gpt-6.2-sol": "Sol", "gpt-6.2-astra": "Astra"}
                profile_path.write_text(json.dumps(profile))
                home = base / plan
                home.mkdir()
                target = home / "codex"
                env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(home), "CODEX_DIR": str(target)}
                args = ["--target", "codex", "--codex-plan", plan, "--yes"]
                subprocess.run(["node", str(source / "bin/riskrails.js"), *args], cwd=home, env=env, capture_output=True, check=True)
                old = baseline["entries"]["codex/" + plan + "/no/default"]
                def digest(data):
                    return hashlib.sha256(data.replace(str(home).encode(), b"<HOME>")).hexdigest()
                block = (target / "AGENTS.md").read_bytes()
                start, end = b"<!-- riskrails:start -->", b"<!-- riskrails:end -->"
                block = block[block.index(start):block.index(end) + len(end)]
                self.assertEqual(digest(block), old["block_sha256"], plan)
                # An agent's text may change after the release; its model and effort may not.
                for name, record in old["agents"].items():
                    fields = tomllib.loads((target / "agents" / name).read_text())
                    defaults = {k: fields[k] for k in ("model", "model_reasoning_effort") if k in fields}
                    self.assertEqual(defaults, record["defaults"], (plan, name))
                installed_profile = target / "riskrails/profile.json"
                installed = json.loads(installed_profile.read_text())
                installed["plugin_version"] = baseline["release"]
                installed.pop("managed", None)
                installed_profile.write_text(json.dumps(installed))
                upgraded = subprocess.run(["node", str(root / "bin/riskrails.js"), *args], cwd=home, env=env, capture_output=True, text=True, check=False)
                self.assertEqual(upgraded.returncode, 0, upgraded.stderr)
                self.assertEqual(tomllib.loads((target / "config.toml").read_text())["model"], "gpt-6.3-astra")
                self.assertEqual(tomllib.loads((target / "agents/Explore.toml").read_text())["model"], "gpt-6-luna")

    def test_baseline_matches_clean_installs(self):
        path = pathlib.Path(__file__).resolve().parent.parent / "bin/model-defaults.json"
        legacy = json.loads(path.read_text(encoding="utf-8"))
        current = capture_release_baseline()
        self.assertEqual({k: v for k, v in legacy.items() if k != "entries"},
                         {k: v for k, v in current.items() if k != "entries"})
        for key, old in legacy["entries"].items():
            new = current["entries"][key]
            runtime, plan, fable, _context = key.split("/")
            if runtime == "claude" and plan in ("max", "ultra", "team-max"):
                self.assertEqual(old["settings"]["model"], "claude-opus-5-5[1m]", key)
                self.assertEqual(new["settings"]["model"], "fable[1m]" if fable == "yes" else "claude-opus-5-5[1m]", key)
                self.assertEqual(new["agents"]["architect.md"]["defaults"],
                                 {"model": "fable[1m]" if fable == "yes" else "opus", "effort": "high"}, key)
                continue
            if key.split("/")[0:2] not in [["codex", p] for p in ("pro-100", "pro-200", "pro-500")]:
                # An agent's text may change after the release, so its file hash is not compared.
                def without_hashes(entry):
                    return dict(entry, agents={n: {k: v for k, v in a.items() if k != "sha256"}
                                               for n, a in entry["agents"].items()})
                self.assertEqual(without_hashes(old), without_hashes(new), key)
                continue
            self.assertEqual(old["settings"]["model"], "gpt-6.2-sol", key)
            self.assertEqual(new["settings"]["model"], "gpt-6.3-astra", key)
            self.assertEqual(old["agents"]["Explore.toml"]["defaults"]["model"], "gpt-6.1-terra", key)
            self.assertEqual(new["agents"]["Explore.toml"]["defaults"]["model"], "gpt-6-luna", key)

    def test_old_claude_homes_upgrade_from_verified_legacy_fingerprints(self):
        root = pathlib.Path(__file__).resolve().parent.parent
        baseline = json.loads((root / "bin/model-defaults.json").read_text())
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            for plan in ("max", "ultra", "team-max"):
                for fable in ("yes", "no"):
                    home = base / (plan + "-" + fable)
                    home.mkdir()
                    target = home / ".claude"
                    env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": str(home), "CLAUDE_DIR": str(target)}
                    args = ["--target", "claude", "--plan", plan, "--fable", fable, "--yes"]
                    subprocess.run(["node", str(root / "bin/riskrails.js"), *args], cwd=home, env=env, capture_output=True, check=True)
                    old = baseline["entries"]["claude/" + plan + "/" + fable + "/default"]
                    settings = json.loads((target / "settings.json").read_text())
                    settings.update(old["settings"])
                    (target / "settings.json").write_text(json.dumps(settings))
                    installed_profile = target / "riskrails/profile.json"
                    installed = json.loads(installed_profile.read_text())
                    installed["plugin_version"] = baseline["release"]
                    installed.pop("managed", None)
                    installed_profile.write_text(json.dumps(installed))
                    upgraded = subprocess.run(["node", str(root / "bin/riskrails.js"), *args], cwd=home, env=env, capture_output=True, text=True, check=False)
                    self.assertEqual(upgraded.returncode, 0, upgraded.stderr)
                    settings = json.loads((target / "settings.json").read_text())
                    self.assertEqual(settings["model"], "fable[1m]" if fable == "yes" else "claude-opus-5-5[1m]")
                    self.assertNotIn("claude-fable-5-1", settings["modelSettings"])
                    self.assertNotIn("claude-sonnet-5", settings["modelSettings"])
                    self.assertNotIn("claude-haiku-4-5-20251001", settings["modelSettings"])


class InstallerLegacyCharacterization(unittest.TestCase):
    def test_codex_known_drift_preserves_existing_record_until_choice(self):
        root = pathlib.Path(__file__).resolve().parent.parent
        home = Home("codex", {"auth": {"auth_mode": "chatgpt", "tokens": {"id_token": "<jwt:plus>"}},
                              "installed": {"plan": "pro-100", "plugin_version": "4.3.0"}})
        self.addCleanup(home.close)
        path = pathlib.Path(home.codex) / "riskrails/profile.json"
        before = path.read_bytes()
        env = dict(home.env, CODEX_DIR=home.codex)
        cmd = ["node", str(root / "bin/riskrails.js"), "--target", "codex", "--yes"]
        done = subprocess.run(cmd, env=env, cwd=home.home, capture_output=True, text=True, check=False)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("drift", done.stderr)
        self.assertIn("--codex-plan", done.stderr)
        self.assertEqual(path.read_bytes(), before)
        detected = json.loads(home.run("profile", "detect", "--runtime", "codex", "--json").stdout)
        self.assertEqual(detected["status"], "drift")
        write(str(path.parent / "drift-ack.json"), {"codex": {"fingerprint": detected["live"]["fingerprint"], "kept": "pro-100"}})
        accepted = subprocess.run(cmd + ["--dry-run"], env=env, cwd=home.home, capture_output=True, text=True, check=False)
        self.assertEqual(accepted.returncode, 0, accepted.stderr)
        self.assertIn("plan=pro-100", accepted.stdout)

    def test_claude_equivalent_and_non_equivalent_drift_follow_detection(self):
        root = pathlib.Path(__file__).resolve().parent.parent
        for installed, expected in (("max", 0), ("pro", 1)):
            with self.subTest(installed=installed):
                home = Home("claude", {"account": MAX20_ACCOUNT, "installed": {"plan": installed}})
                self.addCleanup(home.close)
                env = dict(home.env, CLAUDE_DIR=home.claude)
                done = subprocess.run(["node", str(root / "bin/riskrails.js"), "--target", "claude", "--yes", "--dry-run"],
                                      env=env, cwd=home.home, capture_output=True, text=True, check=False)
                self.assertEqual(done.returncode, expected, done.stderr)
                self.assertIn("plan=ultra" if expected == 0 else "drift", done.stdout if expected == 0 else done.stderr)

    def test_target_versions_are_checked_only_for_prospective_models(self):
        root = pathlib.Path(__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as tmp:
            base = pathlib.Path(tmp)
            source = base / "source"
            source.mkdir()
            for name in ("bin", "profiles", "scripts", "skills", "agents", "hooks", "instructions", "ai", "codex",
                         ".claude-plugin", ".codex-plugin"):
                shutil.copytree(root / name, source / name, ignore=shutil.ignore_patterns("__pycache__"))
            for name in ("package.json", "settings.common.json", "settings.gate.json", "hooks.json"):
                shutil.copy2(root / name, source / name)
            profile_path = source / "profiles/codex-pro-200.json"
            profile = json.loads(profile_path.read_text())
            profile["session"]["model"] = "gpt-6.3-astra"
            profile_path.write_text(json.dumps(profile))
            stub = base / "bin"
            stub.mkdir()
            executable = stub / "codex"
            executable.write_text("#!/bin/sh\necho 'codex-cli 0.177.0'\n")
            executable.chmod(0o755)
            env = {"PATH": str(stub) + os.pathsep + os.environ.get("PATH", os.defpath), "HOME": tmp,
                   "CODEX_DIR": str(base / "codex")}
            cmd = ["node", str(source / "bin/riskrails.js"), "--target", "codex", "--codex-plan", "pro-200", "--yes"]
            old = subprocess.run(cmd, env=env, cwd=tmp, capture_output=True, text=True, check=False)
            self.assertNotEqual(old.returncode, 0)
            self.assertIn("0.177.1", old.stderr)
            self.assertFalse((base / "codex/config.toml").exists())
            executable.write_text("#!/bin/sh\necho 'codex-cli 0.177.1'\n")
            current = subprocess.run(cmd + ["--dry-run"], env=env, cwd=tmp, capture_output=True, text=True, check=False)
            self.assertEqual(current.returncode, 0, current.stderr)
            self.assertIn("entitlement unverified", current.stderr)
            executable.write_text("#!/bin/sh\nexit 1\n")
            unknown = subprocess.run(cmd + ["--dry-run"], env=env, cwd=tmp, capture_output=True, text=True, check=False)
            self.assertEqual(unknown.returncode, 0, unknown.stderr)
            self.assertIn("version and entitlement unverified", unknown.stderr)
            max_path = source / "profiles/max.json"
            maximum = json.loads(max_path.read_text())
            maximum["modelSettings"]["claude-fable-5-2"] = {"effortLevel": "high"}
            max_path.write_text(json.dumps(maximum))
            executable = stub / "claude"
            executable.write_text("#!/bin/sh\necho '2.1.320 (Claude Code)'\n")
            executable.chmod(0o755)
            env["CLAUDE_DIR"] = str(base / "claude")
            cmd = ["node", str(source / "bin/riskrails.js"), "--target", "claude", "--plan", "max", "--fable", "yes", "--yes"]
            old = subprocess.run(cmd, env=env, cwd=tmp, capture_output=True, text=True, check=False)
            self.assertNotEqual(old.returncode, 0)
            self.assertIn("2.1.321", old.stderr)
            self.assertFalse((base / "claude/settings.json").exists())
            executable.write_text("#!/bin/sh\necho '2.1.321 (Claude Code)'\n")
            current = subprocess.run(cmd + ["--dry-run"], env=env, cwd=tmp, capture_output=True, text=True, check=False)
            self.assertEqual(current.returncode, 0, current.stderr)
            self.assertIn("entitlement unverified", current.stderr)

    def test_fable_omitted_preserves_opt_out_and_explicit_auto_recomputes(self):
        root = pathlib.Path(__file__).resolve().parent.parent
        for extra in ([], ["--fable", "auto"]):
            with self.subTest(extra=extra), tempfile.TemporaryDirectory() as tmp:
                env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": tmp,
                       "CLAUDE_DIR": str(pathlib.Path(tmp) / "claude")}
                cmd = ["node", str(root / "bin/riskrails.js"), "--target", "claude", "--plan", "max", "--yes"]
                subprocess.run(cmd + ["--fable", "no"], env=env, cwd=tmp, stdout=subprocess.DEVNULL, check=True)
                subprocess.run(cmd + extra, env=env, cwd=tmp, stdout=subprocess.DEVNULL, check=True)
                profile = json.loads((pathlib.Path(tmp) / "claude/riskrails/profile.json").read_text())
                self.assertIs(profile["fable"], bool(extra))

    def test_separate_runtime_install_orders_keep_both_profiles(self):
        root = pathlib.Path(__file__).resolve().parent.parent
        for order in (("claude", "codex"), ("codex", "claude")):
            with self.subTest(order=order), tempfile.TemporaryDirectory() as tmp:
                env = {"PATH": os.environ.get("PATH", os.defpath), "HOME": tmp,
                       "CLAUDE_DIR": str(pathlib.Path(tmp) / "claude"), "CODEX_DIR": str(pathlib.Path(tmp) / "codex")}
                for runtime in order:
                    args = ["--plan", "pro"] if runtime == "claude" else ["--codex-plan", "pro-200"]
                    subprocess.run(["node", str(root / "bin/riskrails.js"), "--target", runtime, "--yes"] + args,
                                   env=env, cwd=tmp, stdout=subprocess.DEVNULL, check=True)
                for runtime, plan in (("claude", "pro"), ("codex", "pro-200")):
                    profile = json.loads((pathlib.Path(tmp) / runtime / "riskrails/profile.json").read_text())
                    self.assertEqual(profile["plan"], plan)


def detect(case, runtime="claude"):
    home = Home(runtime, case)
    return home, json.loads(home.run("profile", "detect", "--runtime", runtime, "--json").stdout)


class ClaudeToday(unittest.TestCase):
    def detect(self, case):
        home, out = detect(case)
        self.addCleanup(home.close)
        return home, out

    def test_old_max20_install_on_an_ultra_account_is_same_not_drift(self):
        # WP2 (PLW-R12): the old plan id is an alias, never a drift
        for alias in ("max20", "max-20x", "max_20x"):
            with self.subTest(alias):
                _home, out = self.detect({"account": MAX20_ACCOUNT, "installed": {"plan": alias}})
                self.assertEqual((out["status"], out["live"]["plan"]), ("same", "ultra"))
                self.assertIsNone(out["command"])

    def test_old_max20_install_on_a_max_account_is_drift_by_profile_set(self):
        _home, out = self.detect({"account": MAX5_ACCOUNT, "installed": {"plan": "max20"}})
        self.assertEqual((out["status"], out["live"]["plan"], out["render"]), ("drift", "max", "profile"))

    def test_pro_installed_on_ultra_account_needs_the_installer(self):
        _home, out = self.detect({"account": MAX20_ACCOUNT, "installed": {"plan": "pro", "plugin_version": "4.3.0"}})
        self.assertEqual((out["status"], out["render"]), ("drift", "installer"))

    def test_ack_kept_max20_is_acknowledged(self):
        # WP2: a drift-ack written before the rename says kept "max20"; it matches the plan
        # that alias names, and "max" is still not "ultra".
        for kept, installed, status in (("max20", "ultra", "acknowledged"), ("ultra", "max20", "acknowledged"),
                                        ("max20", "max20", "acknowledged"), ("max", "ultra", "drift")):
            with self.subTest("kept %s, installed %s" % (kept, installed)):
                home, out = self.detect({"account": MAX5_ACCOUNT, "installed": {"plan": installed, "plugin_version": "4.3.0"}})
                self.assertEqual(out["status"], "drift", "an ultra install on a max account drifts")
                write(os.path.join(home.claude, "riskrails", "drift-ack.json"),
                      {"version": 1, "claude": {"fingerprint": out["live"]["fingerprint"], "kept": kept, "at": "t", "via": "dialog"},
                       "codex": None})
                after = json.loads(home.run("profile", "detect", "--runtime", "claude", "--json").stdout)
                self.assertEqual(after["status"], status)

    def test_profile_set_max20_resolves_to_ultra(self):
        # WP2: was "writes max20"
        home = Home("claude", {"account": MAX20_ACCOUNT, "installed": {"plan": "max", "plugin_version": "4.3.0"},
                               "env": {"AI_UNATTENDED": "1"}})
        self.addCleanup(home.close)
        done = home.run("profile", "set", "max20", "--runtime", "claude", stdin=subprocess.DEVNULL)
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(os.path.join(home.claude, "riskrails", "profile.json"), encoding="utf-8") as fh:
            prof = json.load(fh)
        self.assertEqual((prof["plan"], prof["label"]), ("ultra", "Ultra"))


class CodexToday(unittest.TestCase):
    def auth(self, plan_type):
        return {"auth_mode": "chatgpt", "tokens": {"id_token": "<jwt:%s>" % plan_type}}

    def detect(self, raw, installed):
        home, out = detect({"auth": self.auth(raw), "installed": installed}, "codex")
        self.addCleanup(home.close)
        return home, out

    def test_old_codex_pro_install_reports_drift_and_offers_three_choices(self):
        # WP2 (PLW-R13, D15): was ("pro", "same"); `pro` has no alias, the human picks the tier
        home, out = self.detect("pro", {"plan": "pro", "plugin_version": "4.3.0"})
        self.assertEqual((out["status"], out["render"]), ("drift", "installer"))
        self.assertEqual(sorted(c["plan"] for c in out["choices"]), ["pro-100", "pro-200", "pro-500"])
        for choice in out["choices"]:
            self.assertIn("--codex-plan %s " % choice["plan"], choice["command"])
        self.assertEqual(out["command"], out["choices"][0]["command"])
        text = home.run("profile", "detect", "--runtime", "codex").stdout
        for plan in ("pro-100", "pro-200", "pro-500"):
            self.assertIn("fix (%s): " % plan, text)

    def test_every_pro_tier_install_on_a_pro_account_is_same(self):
        for plan in ("pro-100", "pro-200", "pro-500"):
            with self.subTest(plan):
                _home, out = self.detect("pro", {"plan": plan})
                self.assertEqual(out["status"], "same")
                self.assertNotIn("choices", out)

    def test_business_family_is_the_business_profile(self):
        # WP2: was the pro profile
        for raw in ("team", "business", "enterprise", "edu"):
            with self.subTest(raw):
                _home, out = self.detect(raw, {"plan": "business"})
                self.assertEqual((out["live"]["plan"], out["status"]), ("business", "same"))

    def test_every_codex_change_is_the_installers(self):
        _home, out = self.detect("pro", {"plan": "plus", "plugin_version": "4.3.0"})
        self.assertEqual((out["status"], out["render"]), ("drift", "installer"))
        self.assertIn("--codex-plan pro-200", out["command"])


class OlderInstall(unittest.TestCase):
    """Review of WP2 (B1, H1, H2): the plugin route runs this code beside what an older npx install wrote."""

    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    CODEX_PRO = {"auth_mode": "chatgpt", "tokens": {"id_token": "<jwt:pro>"}}

    def home(self, runtime, case):
        home = Home(runtime, case)
        self.addCleanup(home.close)
        return home

    def version(self, runtime):
        with open(os.path.join(self.ROOT, ".%s-plugin" % runtime, "plugin.json"), encoding="utf-8") as fh:
            return json.load(fh)["version"]

    def test_b1_a_new_plan_id_is_never_offered_with_the_recorded_older_release(self):
        _home, out = detect({"auth": self.CODEX_PRO, "installed": {"plan": "pro", "plugin_version": "4.3.0"}}, "codex")
        self.addCleanup(_home.close)
        for command in [out["command"]] + [c["command"] for c in out["choices"]]:
            self.assertIn("npx riskrails@%s " % self.version("codex"), command)
        _home, out = detect({"account": MAX20_ACCOUNT, "installed": {"plan": "pro", "plugin_version": "4.3.0"}})
        self.addCleanup(_home.close)
        self.assertIn("npx riskrails@%s --target claude --plan ultra" % self.version("claude"), out["command"])

    def test_b1_a_record_newer_than_the_running_code_keeps_its_release(self):
        _home, out = detect({"account": MAX20_ACCOUNT, "installed": {"plan": "pro", "plugin_version": "99.0.0"}})
        self.addCleanup(_home.close)
        self.assertIn("npx riskrails@99.0.0 ", out["command"])

    def test_h1_an_update_without_a_dialog_leaves_the_old_pro_for_the_human(self):
        for auth, status in ((self.CODEX_PRO, "drift"), (None, "unknown")):
            with self.subTest(status):
                home = self.home("codex", {"auth": auth, "installed": {"plan": "pro", "plugin_version": "4.3.0"}})
                env = dict(home.env, CLAUDE_DIR=home.claude, CODEX_DIR=home.codex)
                done = subprocess.run(["node", os.path.join(self.ROOT, "bin", "riskrails.js"), "--target", "codex", "--yes"],
                                      env=env, cwd=home.home, capture_output=True, text=True, check=False,
                                      stdin=subprocess.DEVNULL)
                self.assertNotEqual(done.returncode, 0, done.stderr)
                self.assertIn("--codex-plan", done.stderr)
                with open(os.path.join(home.codex, "riskrails", "profile.json"), encoding="utf-8") as fh:
                    prof = json.load(fh)
                self.assertEqual(prof["plan"], "pro")
                out = json.loads(home.run("profile", "detect", "--runtime", "codex", "--json").stdout)
                self.assertEqual(out["status"], status)

    def test_h2_profile_set_skips_an_installed_resolver_without_the_plan(self):
        for account, installed, target in ((MAX20_ACCOUNT, "max", "ultra"), (MAX5_ACCOUNT, "max20", "max")):
            with self.subTest(target):
                home = self.home("claude", {"account": account, "env": {"AI_UNATTENDED": "1"},
                                            "installed": {"plan": installed, "plugin_version": "4.3.0"}})
                base = os.path.join(home.claude, "riskrails")       # as npx 4.5.0 wrote it: max20.json, no ultra.json
                for folder in ("scripts", "profiles"):
                    shutil.copytree(os.path.join(self.ROOT, folder), os.path.join(base, folder))
                os.rename(os.path.join(base, "profiles", "ultra.json"), os.path.join(base, "profiles", "max20.json"))
                done = home.run("profile", "set", target, "--runtime", "claude", stdin=subprocess.DEVNULL)
                self.assertEqual(done.returncode, 0, done.stderr)
                with open(os.path.join(base, "profile.json"), encoding="utf-8") as fh:
                    self.assertEqual(json.load(fh)["plan"], target)


class AliasMapsAgree(unittest.TestCase):
    """One alias map in three places (spec Design "Rename"): they must stay equal."""

    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    def test_resolver_profile_py_and_installer_share_the_map(self):
        import importlib.util  # pylint: disable=import-outside-toplevel
        import re  # pylint: disable=import-outside-toplevel
        spec = importlib.util.spec_from_file_location("resolve_profile", os.path.join(self.ROOT, "scripts", "resolve-profile.py"))
        resolver = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(resolver)
        sys.path.insert(0, os.path.join(self.ROOT, "skills", "ai-task"))
        from rr_state import profile  # pylint: disable=import-outside-toplevel,import-error
        self.assertEqual(resolver.ALIASES, profile.PLAN_ALIASES)
        with open(os.path.join(self.ROOT, "bin", "riskrails.js"), encoding="utf-8") as fh:
            source = fh.read()
        found = re.search(r"const PLAN_ALIASES = \{([^}]*)\}", source).group(1)
        pairs = dict((k.strip().strip("'\""), v.strip().strip("'\"")) for k, v in
                     (item.split(":") for item in found.split(",") if item.strip()))
        self.assertEqual(pairs, resolver.ALIASES)


class InstallerAgrees(unittest.TestCase):
    """The installer reads the plan through `state.py profile detect`; on every fixture case it
    prints the plan detect reports (WP2: the two cannot disagree on a renamed id)."""

    INSTALLER = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "riskrails.js")

    def run_cases(self, runtime, flag, label):
        from test_profile_detect import cases  # pylint: disable=import-outside-toplevel
        wanted = [case for case in cases(runtime) if case["expect"]["status"] != "unsupported" and case["expect"].get("plan")]

        def dry_run(case):
            home = Home(runtime, dict(case, installed=None))
            self.addCleanup(home.close)
            env = dict(home.env, CLAUDE_DIR=home.claude, CODEX_DIR=home.codex)
            return subprocess.run(["node", self.INSTALLER, "--target", runtime, "--dry-run", "--yes"], env=env,
                                  cwd=home.home, capture_output=True, text=True, check=False, stdin=subprocess.DEVNULL)

        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            done_all = list(pool.map(dry_run, wanted))
        for case, done in zip(wanted, done_all):
            with self.subTest(case["name"]):
                if runtime == "codex" and (case["expect"].get("raw", "").lower() == "pro" or case["name"] == "plus installed, pro account"):
                    self.assertNotEqual(done.returncode, 0)
                    self.assertIn("--codex-plan", done.stderr)
                    continue
                self.assertIn("%s: %s (" % (label, case["expect"]["plan"]), done.stderr, done.stderr + done.stdout)

    def test_claude_cases(self):
        self.run_cases("claude", "--plan", "detected plan")

    def test_codex_cases(self):
        self.run_cases("codex", "--codex-plan", "detected codex plan")


if __name__ == "__main__":
    unittest.main()
