#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
The workers cap (WP3, PLW-R1 loading, R10, R11): the reader of .ai/policies/workers.json, the cap's order
(workers_level -> overlay batch.parallel for a batch task -> profile level -> medium), the runtime clamp, and
the `cap` entry of `steps --json`. The batch.tier refusal keeps its input: the batch table only.
"""
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "skills", "ai-task"))
import state  # noqa: E402,F401  pylint: disable=wrong-import-position,unused-import  # sets rr_state.fs.ENTRY
from rr_state import policy as rr_policy  # noqa: E402  pylint: disable=wrong-import-position


def refusal(table):
    """The text batch_policy(strict) refuses `table` with, or None."""
    try:
        rr_policy.batch_policy(table, strict=True)
    except SystemExit:
        return True
    return None


class TestBatchTierRefusal(unittest.TestCase):
    """Characterization of today's refusal: its only input is the batch table."""

    def test_strong_with_three_parallel_is_refused(self):
        for tier in ("STRONG", "EXPERT"):
            for parallel in (3, 5):
                with self.subTest(tier=tier, parallel=parallel):
                    self.assertTrue(refusal({"batch": {"tier": tier, "parallel": parallel}}))

    def test_strong_with_two_parallel_and_fast_or_balanced_pass(self):
        for batch in ({"tier": "STRONG", "parallel": 2}, {"tier": "FAST", "parallel": 6}, {"tier": "BALANCED", "parallel": 6}):
            with self.subTest(batch=batch):
                self.assertIsNone(refusal({"batch": batch}))

    def test_a_workers_level_never_reaches_the_refusal(self):
        # The cap never feeds batch_policy: the same table gives the same answer whatever workers.json says.
        table = {"batch": {"tier": "STRONG", "parallel": 3}}
        with tempfile.TemporaryDirectory() as root:
            for level in ("low", "max"):
                os.makedirs(os.path.join(root, ".ai", "policies"), exist_ok=True)
                with open(os.path.join(root, ".ai", "policies", "workers.json"), "w", encoding="utf-8") as fh:
                    json.dump({"version": 1, "workers_level": level}, fh)
                rr_policy.read_workers(root)
                self.assertTrue(refusal(table))
        self.assertEqual(rr_policy.batch_policy({"batch": {"parallel": 3}}), rr_policy.BATCH_DEFAULTS)


class Scratch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with  # closed in tearDown
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, ".ai", "policies"))
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS", "CODEX_HOME")}
        env["CODEX_HOME"] = os.path.join(self.root, "codex-home")
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def put(self, name, text):
        path = os.path.join(self.root, ".ai", "policies", name)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text if isinstance(text, str) else json.dumps(text))

    def codex_config(self, text):
        os.makedirs(os.environ["CODEX_HOME"], exist_ok=True)
        with open(os.path.join(os.environ["CODEX_HOME"], "config.toml"), "w", encoding="utf-8") as fh:
            fh.write(text)


class TestReadWorkers(Scratch):
    def test_missing_file_is_ask_ask_ask_null(self):
        got, warnings = rr_policy.read_workers(self.root)
        self.assertEqual(got, {"version": 1, "workers": "ask", "research": "ask", "simplify": "ask", "architect": "ask",
                               "workers_level": None})
        self.assertEqual(warnings, [])

    def test_architect_is_read_and_an_old_file_without_it_asks(self):
        self.put("workers.json", {"version": 1, "workers": "on", "research": "off", "simplify": "on"})
        self.assertEqual(rr_policy.read_workers(self.root), (dict(rr_policy.WORKERS_DEFAULTS, workers="on", research="off",
                                                                  simplify="on"), []))
        self.put("workers.json", {"version": 1, "adaptive": "on"})
        got, warnings = rr_policy.read_workers(self.root)
        self.assertEqual(got.get("adaptive"), "on")
        self.assertEqual(warnings, [])
        for value in ("off", "invalid", None, [], True):
            self.put("workers.json", {"version": 1, "adaptive": value})
            got, warnings = rr_policy.read_workers(self.root)
            self.assertNotEqual(got.get("adaptive"), "on")
            self.assertEqual(warnings, [])
        self.put("workers.json", {"version": 1, "architect": "on"})
        got, warnings = rr_policy.read_workers(self.root)
        self.assertEqual((got["architect"], warnings), ("on", []))

    def test_a_bad_architect_value_falls_back_with_a_warning(self):
        self.put("workers.json", {"version": 1, "architect": "sometimes"})
        got, warnings = rr_policy.read_workers(self.root)
        self.assertEqual(got["architect"], "ask")
        self.assertEqual(warnings, ["workers.json: architect must be ask, on or off, not 'sometimes'; ask applies"])

    def test_good_file_is_read(self):
        self.put("workers.json", {"version": 1, "workers": "on", "research": "off", "simplify": "on", "workers_level": "xhigh"})
        got, warnings = rr_policy.read_workers(self.root)
        self.assertEqual((got["workers"], got["research"], got["simplify"], got["workers_level"]), ("on", "off", "on", "xhigh"))
        self.assertEqual(warnings, [])

    def test_bad_value_falls_back_with_a_warning(self):
        self.put("workers.json", {"version": 1, "workers": "maybe", "research": "on", "workers_level": "huge"})
        got, warnings = rr_policy.read_workers(self.root)
        self.assertEqual((got["workers"], got["research"], got["workers_level"]), ("ask", "on", None))
        self.assertEqual(len(warnings), 2)
        self.assertIn("workers.json: workers", warnings[0])

    def test_a_list_or_object_level_falls_back_with_a_warning(self):
        for bad in ([], ["low"], {}, {"a": 1}):
            with self.subTest(bad=bad):
                self.put("workers.json", {"version": 1, "workers_level": bad})
                settings, warnings = rr_policy.read_workers(self.root)
                self.assertIsNone(settings["workers_level"])
                self.assertEqual(len(warnings), 1)
                self.assertIn("workers_level must be", warnings[0])

    def test_unreadable_json_falls_back_with_a_warning(self):
        for text in ("{not json", "[1, 2]"):
            with self.subTest(text=text):
                self.put("workers.json", text)
                got, warnings = rr_policy.read_workers(self.root)
                self.assertEqual(got["workers"], "ask")
                self.assertEqual(len(warnings), 1)
                self.assertIn("workers.json", warnings[0])


class TestWorkersCap(Scratch):
    def cap(self, **kwargs):
        return rr_policy.workers_cap(self.root, **kwargs)

    def test_levels_low_medium_xhigh(self):
        for level, n in (("low", 2), ("medium", 4), ("xhigh", 6)):
            with self.subTest(level=level):
                self.put("workers.json", {"version": 1, "workers_level": level})
                got = self.cap(batch=False)
                self.assertEqual((got["n"], got["from"], got["clamped_by"]), (n, "project:" + level, None))

    def test_max_is_the_runtime_limit(self):
        self.put("workers.json", {"version": 1, "workers_level": "max"})
        self.assertEqual(self.cap(batch=False, runtime="claude")["n"], 20)
        os.environ["CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS"] = "9"
        got = self.cap(batch=False, runtime="claude")
        self.assertEqual((got["n"], got["from"]), (9, "project:max→runtime"))
        self.codex_config("[agents]\nmax_concurrent_threads_per_session = 5\n")
        self.assertEqual(self.cap(batch=False, runtime="codex")["n"], 5)

    def test_overlay_parallel_wins_for_a_batch_task_only(self):
        self.put("weight.project.json", {"batch": {"parallel": 5}})
        got = self.cap(batch=True)
        self.assertEqual((got["n"], got["from"]), (5, "project:batch.parallel"))
        got = self.cap(batch=False)
        self.assertEqual((got["n"], got["from"]), (4, "default:medium"))

    def test_overlay_loses_to_an_explicit_workers_level(self):
        self.put("weight.project.json", {"batch": {"parallel": 5}})
        self.put("workers.json", {"version": 1, "workers_level": "low"})
        self.assertEqual(self.cap(batch=True)["n"], 2)

    def test_the_shipped_default_parallel_is_not_an_overlay(self):
        self.put("weight.project.json", {"modes": {}})
        profile = {"plan": "ultra", "workers": {"level": "xhigh"}}
        got = self.cap(batch=True, profile=profile)
        self.assertEqual((got["n"], got["from"]), (6, "profile:ultra→xhigh"))

    def test_profile_level_and_an_old_profile(self):
        got = self.cap(batch=False, profile={"plan": "pro", "workers": {"level": "low"}})
        self.assertEqual((got["n"], got["from"]), (2, "profile:pro→low"))
        for old in ({}, {"plan": "max"}, None):
            with self.subTest(old=old):
                got = self.cap(batch=False, profile=old)
                self.assertEqual((got["n"], got["from"]), (4, "default:medium"))

    def test_profile_off_is_one_worker(self):
        got = self.cap(batch=False, profile={"plan": "free", "workers": {"level": "off"}}, runtime="codex")
        self.assertEqual(got["n"], 1)
        self.assertIn("off", got["from"])
        self.assertIn("no workers", got["from"])

    def test_codex_clamps_and_says_why(self):
        self.codex_config("[other]\nx = 1\n[agents]\nenabled = true\nmax_concurrent_threads_per_session = 3\n")
        self.put("workers.json", {"version": 1, "workers_level": "xhigh"})
        got = self.cap(batch=False, runtime="codex")
        self.assertEqual((got["n"], got["from"]), (3, "project:xhigh"))
        self.assertIn("agents.max_concurrent_threads_per_session 3", got["clamped_by"])
        self.assertIn("config.toml", got["clamped_by"])

    def test_codex_legacy_alias_and_profile_fallback(self):
        self.put("workers.json", {"version": 1, "workers_level": "xhigh"})
        self.codex_config("[agents]\nmax_threads = 2\n")
        self.assertEqual(self.cap(batch=False, runtime="codex")["n"], 2)
        os.remove(os.path.join(os.environ["CODEX_HOME"], "config.toml"))
        got = self.cap(batch=False, runtime="codex", profile={"agents": {"max_concurrent_threads_per_session": 4}})
        self.assertEqual(got["n"], 4)
        self.assertIn("installed profile", got["clamped_by"])
        self.assertEqual(self.cap(batch=False, runtime="codex")["n"], 6)      # nothing readable: no clamp

    def test_claude_clamps_every_value(self):
        os.environ["CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS"] = "3"
        self.put("workers.json", {"version": 1, "workers_level": "xhigh"})
        got = self.cap(batch=False, runtime="claude")
        self.assertEqual(got["n"], 3)
        self.assertIn("CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS", got["clamped_by"])
        self.put("weight.project.json", {"batch": {"parallel": 30}})
        self.assertEqual(self.cap(batch=True, runtime="claude")["n"], 3)

    def test_a_list_or_object_profile_level_gives_the_default(self):
        for bad in ([], ["low"], {}, {"a": 1}):
            with self.subTest(bad=bad):
                got = self.cap(batch=False, profile={"workers": {"level": bad}})
                self.assertEqual((got["n"], got["from"]), (4, "default:medium"))

    def test_a_bad_workers_json_gives_the_defaults_and_a_warning(self):
        self.put("workers.json", "{broken")
        got = self.cap(batch=False)
        self.assertEqual((got["n"], got["from"]), (4, "default:medium"))
        self.assertEqual(len(got["warnings"]), 1)


if __name__ == "__main__":
    unittest.main()
