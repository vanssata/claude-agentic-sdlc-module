#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
usage-report.py (R15): cache breaks (a call with over 100k uncached input
tokens) and top prompts with the tokens of the subagents they spawned.
Transcripts are synthetic, written to a temp dir.
"""
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "skills", "usage-report", "usage-report.py")
TWIN_OF = None


def user(ts, text, sid="s1"):
    return {"type": "user", "timestamp": ts, "sessionId": sid,
            "message": {"role": "user", "content": text}}


def call(ts, mid, inp=10, cw=0, cr=0, out=5, sid="s1"):
    return {"type": "assistant", "timestamp": ts, "sessionId": sid,
            "message": {"id": mid, "model": "claude-sonnet-4-5", "role": "assistant",
                        "usage": {"input_tokens": inp, "output_tokens": out,
                                  "cache_creation_input_tokens": cw,
                                  "cache_read_input_tokens": cr}}}


class TestCacheBreaks(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with  # tearDown ends it
        self.root = os.path.join(self.tmp.name, "claude")
        os.makedirs(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, rel, records, raw=None):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            for rec in records:
                fh.write(json.dumps(rec) + "\n")
            if raw:
                fh.write(raw)

    def run_report(self, *args):
        env = {"HOME": self.tmp.name, "USAGE_REPORT_CACHE": ""}
        done = subprocess.run([sys.executable, "-I", SCRIPT, "--root", self.root,
                               "--provider", "claude", "--no-cache"] + list(args),
                              env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True, check=False)
        return done.returncode, done.stdout

    def test_uncached_call_is_one_break(self):
        self.write("s1.jsonl", [user("2026-01-01T10:00:00Z", "hello"),
                                call("2026-01-01T10:00:01Z", "m1", inp=20_000, cw=100_000)])
        rc, out = self.run_report()
        self.assertEqual(rc, 0, out)
        self.assertIn("CACHE BREAKS  1 call(s)", out)

    def test_cache_read_is_not_a_break(self):
        self.write("s1.jsonl", [user("2026-01-01T10:00:00Z", "hello"),
                                call("2026-01-01T10:00:01Z", "m1", inp=10, cr=120_000)])
        rc, out = self.run_report()
        self.assertEqual(rc, 0, out)
        self.assertIn("CACHE BREAKS  0 call(s)", out)

    def test_subagent_tokens_go_to_the_spawning_prompt(self):
        self.write("s1.jsonl", [
            user("2026-01-01T10:00:00Z", "first request"),
            call("2026-01-01T10:00:01Z", "m1", inp=100, out=0),
            user("2026-01-01T11:00:00Z", "second request"),
            call("2026-01-01T11:00:01Z", "m2", inp=100, out=0)])
        self.write("s1/subagents/agent-a1.jsonl", [
            call("2026-01-01T10:05:00Z", "a1", inp=5000, out=0, sid="s1")])
        rc, out = self.run_report()
        self.assertEqual(rc, 0, out)
        lines = [ln for ln in out.splitlines() if "request" in ln]
        self.assertEqual(len(lines), 2, out)
        self.assertIn("5,100", lines[0])
        self.assertIn("first request", lines[0])
        self.assertIn("second request", lines[1])

    def test_malformed_transcript_does_not_crash(self):
        self.write("s1.jsonl", [call("2026-01-01T10:00:01Z", "m1", inp=10)],
                   raw="not json\n[1,2]\n{\"type\": \"user\", \"message\": 5}\n")
        self.write("agent-x.jsonl", [], raw="{broken\n")
        rc, out = self.run_report()
        self.assertEqual(rc, 0, out)
        self.assertNotIn("Traceback", out)

    def test_codex_only_says_not_measured(self):
        codex = os.path.join(self.tmp.name, "codex")
        os.makedirs(codex)
        rec = {"type": "token_usage_record", "timestamp": "2026-01-01T10:00:00Z",
               "payload": {"response_id": "r1", "turn_id": "t1",
                           "usage": {"input_tokens": 200_000, "cached_input_tokens": 0,
                                     "output_tokens": 5}}}
        with open(os.path.join(codex, "rollout-1.jsonl"), "w", encoding="utf-8") as fh:
            fh.write(json.dumps(rec) + "\n")
        env = {"HOME": self.tmp.name, "USAGE_REPORT_CACHE": ""}
        done = subprocess.run([sys.executable, "-I", SCRIPT, "--root", codex, "--provider", "codex",
                               "--no-cache"], env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn("CACHE BREAKS  1 call(s)", done.stdout)
        self.assertIn("not measured", done.stdout)
    def test_session_filter_limits_top_prompts(self):
        self.write("s1.jsonl", [user("2026-01-01T10:00:00Z", "alpha prompt"),
                                call("2026-01-01T10:00:01Z", "m1", inp=100, out=0)])
        self.write("s2.jsonl", [user("2026-01-01T10:00:00Z", "beta prompt", sid="s2"),
                                call("2026-01-01T10:00:01Z", "m2", inp=100, out=0, sid="s2")])
        rc, out = self.run_report("--session", "s2")
        self.assertEqual(rc, 0, out)
        self.assertIn("beta prompt", out)
        self.assertNotIn("alpha prompt", out)

    def load_module(self, name):
        import importlib.util  # pylint: disable=import-outside-toplevel
        spec = importlib.util.spec_from_file_location(name, SCRIPT)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_prompt_excerpt_is_bounded_at_ingest(self):
        import types  # pylint: disable=import-outside-toplevel
        self.write("s1.jsonl", [user("2026-01-01T10:00:00Z", "x" * 1_000_000)])
        mod = self.load_module("usage_report_mod")
        prompts, _ = mod.scan_prompts(self.root, types.SimpleNamespace(today=False, session=None))
        texts = [t for lst in prompts.values() for _, t in lst]
        self.assertEqual(len(texts), 1)
        self.assertLessEqual(len(texts[0]), mod.EXCERPT_CHARS)

    def test_scan_failure_is_not_reported_as_none_found(self):
        import contextlib  # pylint: disable=import-outside-toplevel
        import io  # pylint: disable=import-outside-toplevel
        import types  # pylint: disable=import-outside-toplevel
        mod = self.load_module("usage_report_mod2")

        def boom(_root, _args):
            raise ValueError("boom")
        mod.scan_prompts = boom
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            mod.print_breaks_and_prompts([], ["claude"], self.root,
                                         types.SimpleNamespace(today=False, session=None))
        self.assertIn("top prompts: not measured (ValueError)", buf.getvalue())
        self.assertNotIn("none found", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
