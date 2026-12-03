"""Characterization of the plan detection and drift behaviour (WP2 s1, C2).

Pins what `state.py profile detect` and `profile set` do with the plan ids WP2 renamed
(`max20` -> `ultra`, Codex `pro` -> `pro-100|200|500`, Codex free/go/business). Written
green on the unchanged tree (s1); s3 moved the pinned values on purpose, and each move is
marked "WP2:" below, so the diff of this file shows exactly what changed.
"""
import json
import os
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_profile_detect import Home, write  # noqa: E402  pylint: disable=wrong-import-position,import-error

MAX20_ACCOUNT = {"oauthAccount": {"organizationType": "claude_max", "organizationRateLimitTier": "default_claude_max_20x"}}
MAX5_ACCOUNT = {"oauthAccount": {"organizationType": "claude_max", "organizationRateLimitTier": "default_claude_max_5x"}}


def detect(case, runtime="claude"):
    home = Home(runtime, case)
    return home, json.loads(home.run("profile", "detect", "--runtime", runtime, "--json").stdout)


class ClaudeToday(unittest.TestCase):
    def detect(self, case):
        home, out = detect(case)
        self.addCleanup(home.close)
        return home, out

    def test_max_20x_account_is_ultra(self):
        # WP2: was "max20"
        _home, out = self.detect({"account": MAX20_ACCOUNT, "installed": {"plan": "max"}})
        self.assertEqual(out["live"]["plan"], "ultra")
        self.assertEqual((out["status"], out["render"]), ("drift", "profile"))

    def test_max_5x_account_is_max(self):
        _home, out = self.detect({"account": MAX5_ACCOUNT, "installed": {"plan": "max"}})
        self.assertEqual((out["live"]["plan"], out["status"]), ("max", "same"))

    def test_installed_ultra_on_ultra_account_is_same(self):
        _home, out = self.detect({"account": MAX20_ACCOUNT, "installed": {"plan": "ultra"}})
        self.assertEqual(out["status"], "same")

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

    def test_balanced_max_on_an_ultra_account_is_same(self):
        _home, out = self.detect({"account": MAX20_ACCOUNT, "installed": {"plan": "balanced-max"}})
        self.assertEqual(out["status"], "same")

    def test_pro_installed_on_ultra_account_needs_the_installer(self):
        _home, out = self.detect({"account": MAX20_ACCOUNT, "installed": {"plan": "pro", "plugin_version": "4.3.0"}})
        self.assertEqual((out["status"], out["render"]), ("drift", "installer"))

    def test_ack_of_the_installed_plan_is_acknowledged(self):
        home, out = self.detect({"account": MAX20_ACCOUNT, "installed": {"plan": "max"}})
        write(os.path.join(home.claude, "riskrails", "drift-ack.json"),
              {"version": 1, "claude": {"fingerprint": out["live"]["fingerprint"], "kept": "max", "at": "t", "via": "dialog"},
               "codex": None})
        after = json.loads(home.run("profile", "detect", "--runtime", "claude", "--json").stdout)
        self.assertEqual(after["status"], "acknowledged")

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

    def test_free_and_go_are_recognised(self):
        # WP2: free was unknown
        for raw in ("free", "go"):
            with self.subTest(raw):
                _home, out = self.detect(raw, {"plan": raw})
                self.assertEqual((out["live"]["plan"], out["status"]), (raw, "same"))

    def test_an_unrecognised_plan_type_stays_unknown(self):
        _home, out = self.detect("galaxy", {"plan": "pro-200"})
        self.assertEqual((out["live"]["plan"], out["status"]), (None, "unknown"))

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
                self.assertEqual(done.returncode, 0, done.stderr)
                with open(os.path.join(home.codex, "riskrails", "profile.json"), encoding="utf-8") as fh:
                    prof = json.load(fh)
                want = json.loads(subprocess.run(
                    [sys.executable, "-I", os.path.join(self.ROOT, "scripts", "resolve-profile.py"), "codex-pro-200",
                     "--print", "agentic"], capture_output=True, text=True, check=True).stdout)
                self.assertEqual((prof["plan"], prof["tiers"], prof["budgets"]), ("pro", want["tiers"], want["budgets"]))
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
        for case in cases(runtime):
            want = case["expect"]
            if want["status"] == "unsupported" or not want.get("plan"):
                continue
            with self.subTest(case["name"]):
                home = Home(runtime, dict(case, installed=None))
                self.addCleanup(home.close)
                env = dict(home.env, CLAUDE_DIR=home.claude, CODEX_DIR=home.codex)
                done = subprocess.run(["node", self.INSTALLER, "--target", runtime, "--dry-run", "--yes"], env=env,
                                      cwd=home.home, capture_output=True, text=True, check=False, stdin=subprocess.DEVNULL)
                self.assertIn("%s: %s (" % (label, want["plan"]), done.stderr, done.stderr + done.stdout)

    def test_claude_cases(self):
        self.run_cases("claude", "--plan", "detected plan")

    def test_codex_cases(self):
        self.run_cases("codex", "--codex-plan", "detected codex plan")


if __name__ == "__main__":
    unittest.main()
