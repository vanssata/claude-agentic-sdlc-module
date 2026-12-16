#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
R19: a backup never overwrites another. The stamp of a run is backups/<date> when that is free in
the home, else backups/<date>T<HHMMSS>, else the same with -2, -3; each home has its own. The
installer's clock is RISKRAILS_NOW, so no case reads the wall clock and none waits for a second.
"""
import fcntl
import hashlib
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from install_harness import ScratchCase, env_with, install, read, write  # noqa: E402  pylint: disable=wrong-import-position

CLOCK = "2026-03-04T05:06:07"


def run(home, clock, *args):
    """One install into home at the given time; the exit code must be 0."""
    env = env_with(HOME=home, RISKRAILS_NOW=clock)
    code, out = install("--yes", "--home", home, *args, env=env)
    assert code == 0, out
    return out


def tree(path):
    """{relative path: sha256} of every file under path."""
    found = {}
    for top, _dirs, names in os.walk(path):
        for name in names:
            full = os.path.join(top, name)
            with open(full, "rb") as fh:
                found[os.path.relpath(full, path)] = hashlib.sha256(fh.read()).hexdigest()
    return found


class BackupStamp(ScratchCase):

    def test_concurrent_writer_cannot_touch_a_locked_home(self):
        home = self.home("busy")
        fd = os.open(home, os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            code, out = install("--yes", "--home", home, "--target", "claude", "--plan", "pro",
                                env=env_with(HOME=home, RISKRAILS_NOW=CLOCK))
            self.assertNotEqual(code, 0)
            self.assertIn("lock", out)
            self.assertFalse(os.path.exists(os.path.join(home, "backups")))
        finally:
            os.close(fd)
        run(home, CLOCK, "--target", "claude", "--plan", "pro")

    def test_manifest_records_successful_managed_writes(self):
        home = self.home("manifest")
        run(home, CLOCK, "--target", "claude", "--plan", "pro")
        manifest = os.path.join(home, "backups", "2026-03-04", "manifest.json")
        data = json.loads(read(manifest))
        for name in ("agents/architect.md", "settings.json", "CLAUDE.md", "riskrails/profile.json"):
            self.assertTrue(data["writes"][name]["completed"], name)
            self.assertEqual(len(data["writes"][name]["sha256"]), 64)

    def test_settings_edited_between_plan_and_digest_are_preserved(self):
        home = self.home("snapshot")
        run(home, CLOCK, "--target", "claude", "--plan", "pro")
        injector = self.path("edit-snapshot.cjs")
        write(injector, "const fs = require('fs'); const read = fs.readFileSync; let changed = false; "
              "fs.readFileSync = (p, ...args) => {const data = read(p, ...args); "
              "if (!changed && p === process.env.HOME + '/settings.json' && "
              "new Error().stack.includes('prepareModelUpdate')) { changed = true; "
              "const d = JSON.parse(data); d.model = 'local'; fs.writeFileSync(p, JSON.stringify(d)); } "
              "return data; };")
        env = env_with(HOME=home, RISKRAILS_NOW=CLOCK, NODE_OPTIONS="--require " + injector)
        code, out = install("--yes", "--home", home, "--target", "claude", "--plan", "max", "--fable", "no", env=env)
        self.assertNotEqual(code, 0, out)
        self.assertEqual(json.loads(read(os.path.join(home, "settings.json")))["model"], "local")

    def test_uninstall_recovers_completed_writes_before_first_profile(self):
        home = self.home("recovery")
        injector = self.path("reject-profile.cjs")
        write(injector, "const fs = require('fs'); const rename = fs.renameSync; "
              "fs.renameSync = (a, b) => { if (b.endsWith('/riskrails/profile.json')) "
              "throw Error('profile interrupted'); return rename(a, b); };")
        env = env_with(HOME=home, RISKRAILS_NOW=CLOCK, NODE_OPTIONS="--require " + injector)
        args = ("--yes", "--home", home, "--target", "claude")
        code, out = install(*args, "--plan", "pro", env=env)
        self.assertIn("profile interrupted", out)
        self.assertNotEqual(code, 0)
        edited = os.path.join(home, "agents/Explore.md")
        write(edited, "local edits")
        settings = os.path.join(home, "settings.json")
        write(settings, json.dumps(dict(json.loads(read(settings)), effortLevel="custom")))
        code, out = install(*args, "--uninstall", env=env_with(HOME=home, RISKRAILS_NOW=CLOCK))
        self.assertEqual(code, 0, out)
        self.assertFalse(os.path.exists(os.path.join(home, "agents/architect.md")))
        self.assertEqual(read(edited), "local edits")
        self.assertEqual(read(os.path.join(home, "CLAUDE.md")).strip(), "my notes")
        self.assertNotIn("model", json.loads(read(settings)))
        self.assertEqual(json.loads(read(settings))["effortLevel"], "custom")

    def test_metadata_failure_keeps_manifest_and_retry_succeeds(self):
        home = self.home("interrupted")
        injector = self.path("fail-profile.cjs")
        write(injector, "const fs = require('fs'); const rename = fs.renameSync; "
              "fs.renameSync = (a, b) => { if (b.endsWith('/riskrails/profile.json')) "
              "throw Error('injected profile failure'); return rename(a, b); };\n")
        env = env_with(HOME=home, RISKRAILS_NOW=CLOCK, NODE_OPTIONS="--require " + injector)
        code, out = install("--yes", "--home", home, "--target", "claude", "--plan", "pro", env=env)
        self.assertNotEqual(code, 0)
        self.assertIn("last completed write", out)
        self.assertIn("riskrails/profile.json", out)
        manifest = os.path.join(home, "backups", "2026-03-04", "manifest.json")
        before = read(manifest)
        self.assertFalse(json.loads(before)["writes"]["riskrails/profile.json"]["completed"])
        run(home, CLOCK, "--target", "claude", "--plan", "pro")
        self.assertEqual(read(manifest), before)
        self.assertTrue(os.path.isfile(os.path.join(home, "riskrails", "profile.json")))

    def test_interruption_before_and_after_settings_retries(self):
        for label, suffix in (("before-settings", "/settings.json"), ("after-settings", "/CLAUDE.md")):
            with self.subTest(label=label):
                home = self.home(label)
                injector = self.path(label + ".cjs")
                write(injector, "const fs = require('fs'); const rename = fs.renameSync; "
                      "fs.renameSync = (a, b) => { if (b.endsWith(" + json.dumps(suffix) + ")) "
                      "throw Error('injected write failure'); return rename(a, b); };\n")
                env = env_with(HOME=home, RISKRAILS_NOW=CLOCK, NODE_OPTIONS="--require " + injector)
                code, out = install("--yes", "--home", home, "--target", "claude", "--plan", "pro", env=env)
                self.assertNotEqual(code, 0)
                self.assertIn("last completed write", out)
                manifest = os.path.join(home, "backups", "2026-03-04", "manifest.json")
                before = read(manifest)
                entry = json.loads(before)["writes"][suffix[1:]]
                self.assertFalse(entry["completed"])
                run(home, CLOCK, "--target", "claude", "--plan", "pro")
                self.assertEqual(read(manifest), before)
                self.assertTrue(os.path.isfile(os.path.join(home, "riskrails", "profile.json")))

    def test_failed_manifest_or_backup_stops_and_retry_succeeds(self):
        for label in ("manifest", "backup"):
            with self.subTest(label=label):
                home = self.home("failed-" + label)
                if label == "backup":
                    run(home, CLOCK, "--target", "claude", "--plan", "pro")
                before = read(os.path.join(home, "CLAUDE.md"))
                injector = self.path("fail-" + label + ".cjs")
                method = "renameSync" if label == "manifest" else "copyFileSync"
                suffix = "/manifest.json" if label == "manifest" else "/settings.json"
                write(injector, "const fs = require('fs'); const original = fs." + method + "; "
                      "fs." + method + " = (a, b) => { if (b.endsWith(" + json.dumps(suffix) + ")) "
                      "throw Error('injected failure'); return original(a, b); };\n")
                env = env_with(HOME=home, RISKRAILS_NOW=CLOCK, NODE_OPTIONS="--require " + injector)
                code, out = install("--yes", "--home", home, "--target", "claude", "--plan", "max", "--fable", "no", env=env)
                self.assertNotEqual(code, 0)
                self.assertIn("last completed write", out)
                self.assertEqual(read(os.path.join(home, "CLAUDE.md")), before)
                run(home, CLOCK, "--target", "claude", "--plan", "max", "--fable", "no")

    def test_settings_changed_after_preflight_are_not_overwritten(self):
        home = self.home("concurrent-change")
        run(home, CLOCK, "--target", "claude", "--plan", "pro")
        injector = self.path("change-settings.cjs")
        write(injector, "const fs = require('fs'); const rename = fs.renameSync; let changed = false; "
              "fs.renameSync = (a, b) => { if (!changed && b.endsWith('/agents/architect.md')) { "
              "changed = true; const p = process.env.CLAUDE_DIR + '/settings.json'; "
              "const d = JSON.parse(fs.readFileSync(p, 'utf8')); d.model = 'manual-change'; "
              "fs.writeFileSync(p, JSON.stringify(d)); } return rename(a, b); };\n")
        env = env_with(HOME=home, CLAUDE_DIR=home, RISKRAILS_NOW=CLOCK, NODE_OPTIONS="--require " + injector)
        code, out = install("--yes", "--home", home, "--target", "claude", "--plan", "max", "--fable", "no", env=env)
        self.assertNotEqual(code, 0)
        self.assertIn("changed after preflight", out)
        self.assertEqual(json.loads(read(os.path.join(home, "settings.json")))["model"], "manual-change")

    def home(self, name):
        home = self.path(name)
        write(os.path.join(home, "CLAUDE.md"), "my notes\n")
        return home

    def backups(self, home):
        return sorted(os.listdir(os.path.join(home, "backups")))

    def test_01_the_first_run_of_a_day_keeps_backups_date(self):
        home = self.home("first")
        out = run(home, CLOCK, "--target", "claude", "--plan", "pro")
        self.assertEqual(self.backups(home), ["2026-03-04"])
        self.assertIn("backup: CLAUDE.md -> backups/2026-03-04/CLAUDE.md", out)
        self.assertEqual(read(os.path.join(home, "backups", "2026-03-04", "CLAUDE.md")), "my notes\n")

    def test_02_later_runs_get_the_time_then_a_counter_and_no_run_writes_into_another(self):
        home = self.home("later")
        run(home, CLOCK, "--target", "claude", "--plan", "pro")
        expected = ["2026-03-04"]
        for stamp, plan in zip(("2026-03-04T050607", "2026-03-04T050607-2", "2026-03-04T050607-3"), ("max", "pro", "max")):
            before = {name: tree(os.path.join(home, "backups", name)) for name in expected}
            out = run(home, CLOCK, "--target", "claude", "--plan", plan, "--fable", "no")
            expected.append(stamp)
            self.assertEqual(self.backups(home), sorted(expected))
            self.assertIn("backup: CLAUDE.md -> backups/%s/CLAUDE.md" % stamp, out)
            self.assertEqual({name: tree(os.path.join(home, "backups", name)) for name in before}, before,
                             "an earlier backup directory was written into by the run at %s" % stamp)

    def test_03_a_new_day_starts_again_at_backups_date(self):
        home = self.home("newday")
        run(home, CLOCK, "--target", "claude", "--plan", "pro")
        run(home, "2026-03-05T09:00:00", "--target", "claude", "--plan", "max", "--fable", "no")
        self.assertEqual(self.backups(home), ["2026-03-04", "2026-03-05"])

    def test_04_each_home_has_its_own_stamp(self):
        claude, codex = self.home("both-claude"), self.path("both-codex")
        write(os.path.join(codex, "AGENTS.md"), "codex notes\n")
        run(claude, CLOCK, "--target", "claude", "--plan", "pro")
        env = env_with(HOME=claude, RISKRAILS_NOW=CLOCK)
        code, out = install("--yes", "--target", "both", "--plan", "max", "--fable", "no", "--codex-plan", "pro-200",
                            "--home", claude, "--codex-home", codex, env=env)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.backups(claude), ["2026-03-04", "2026-03-04T050607"])
        self.assertEqual(self.backups(codex), ["2026-03-04"])
        self.assertIn("backup: AGENTS.md -> backups/2026-03-04/AGENTS.md", out)


if __name__ == "__main__":
    unittest.main()
