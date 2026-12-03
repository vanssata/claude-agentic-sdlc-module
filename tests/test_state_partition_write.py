#!/usr/bin/env python3
"""Phase 2 of `tools/state-partition.py --write` (R14), on a synthetic package.

Once state.py is the shim, --write reads `<package>/<mod>.py` for every module of the
partition: it refreshes kind, signature and value_hash of the records it has, appends the
names it has no record for (`added:`), prints `PROBLEM:` for a name that is missing or owned
by another module, never deletes, and writes only when at least one module file was read.
"""
import ast
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "state-partition.py")
SHIM = "def other():\n    return 1\n"


def sha(expr):
    return hashlib.sha1(ast.unparse(ast.parse(expr).body[0].value).encode()).hexdigest()[:12]


def record(kind="const", signature="", value_hash=None, label="core"):
    return {"kind": kind, "signature": signature, "refs": [], "global_writes": [], "lazy": [],
            "value_hash": value_hash, "inferred": label, "label": label}


def partition():
    return {"schema": 1, "optional": [], "params_added": ["rt"],
            "modules": {"low": {"layer": 0, "defs": ["LIMIT", "helper", "NOHASH"]},
                        "high": {"layer": 1, "defs": ["use"]}},
            "globals": {},
            "defs": {"LIMIT": record("const", "", "000000000000"),
                     "helper": record("const"),
                     "NOHASH": record("const"),
                     "use": record("function", "(root)")}}


class TestWritePhase2(unittest.TestCase):

    def run_case(self, files, part=None, write=True):
        """(exit, stdout, partition text before, partition text after, partition after)."""
        with tempfile.TemporaryDirectory() as tmp:
            pkg = os.path.join(tmp, "rr_state")
            os.mkdir(pkg)
            for name, text in files.items():
                with open(os.path.join(pkg, name + ".py"), "w", encoding="utf-8") as handle:
                    handle.write(text)
            src, out = os.path.join(tmp, "state.py"), os.path.join(tmp, "partition.json")
            with open(src, "w", encoding="utf-8") as handle:
                handle.write(SHIM)
            with open(out, "w", encoding="utf-8") as handle:
                json.dump(part or partition(), handle)
            with open(out, encoding="utf-8") as handle:
                before = handle.read()
            cmd = [sys.executable, "-I", TOOL, "--source", src, "--partition", out, "--package", pkg]
            done = subprocess.run(cmd + (["--write"] if write else []), capture_output=True,
                                  text=True, check=False, timeout=60)
            with open(out, encoding="utf-8") as handle:
                after = handle.read()
        return done.returncode, done.stdout + done.stderr, before, after, json.loads(after)

    LOW = "LIMIT = 5\nNOHASH = 7\n\ndef helper(a, b=1, rt=None):\n    return a\n"
    HIGH = "def use(root, rt=None):\n    return root\n"

    def test_a_record_is_refreshed(self):
        code, out, _, _, after = self.run_case({"low": self.LOW, "high": self.HIGH})
        self.assertEqual(code, 0, out)
        defs = after["defs"]
        self.assertEqual(defs["helper"]["kind"], "function")
        self.assertEqual(defs["helper"]["signature"], "(a, b=1, rt=None)")
        self.assertEqual(defs["LIMIT"]["value_hash"], sha("5"))
        self.assertIsNone(defs["NOHASH"]["value_hash"])

    def test_a_signature_differing_only_by_params_added_stays_byte_stable(self):
        code, out, _, _, after = self.run_case({"low": self.LOW, "high": self.HIGH})
        self.assertEqual(code, 0, out)
        self.assertEqual(after["defs"]["use"]["signature"], "(root)")

    def test_a_new_name_is_appended_and_printed(self):
        code, out, _, _, after = self.run_case({"low": self.LOW + "\ndef fresh(x):\n    return x\n", "high": self.HIGH})
        self.assertEqual(code, 0, out)
        self.assertIn("added: fresh", out)
        self.assertEqual(after["modules"]["low"]["defs"][-1], "fresh")
        rec = after["defs"]["fresh"]
        self.assertEqual((rec["kind"], rec["signature"], rec["inferred"], rec["label"]),
                         ("function", "(x)", "shell", "shell"))

    def test_a_missing_name_is_a_problem_and_is_kept(self):
        code, out, _, _, after = self.run_case({"low": "LIMIT = 5\nNOHASH = 7\n", "high": self.HIGH})
        self.assertEqual(code, 1, out)
        self.assertIn("PROBLEM: ", out)
        self.assertIn("helper", out)
        self.assertIn("helper", after["modules"]["low"]["defs"])
        self.assertIn("helper", after["defs"])

    def test_a_name_owned_by_another_module_is_a_problem_and_is_not_moved(self):
        code, out, _, _, after = self.run_case({"low": self.LOW + "\ndef use(root):\n    return 1\n", "high": self.HIGH})
        self.assertEqual(code, 1, out)
        self.assertTrue(any(l.startswith("PROBLEM:") and "use" in l and "high" in l for l in out.splitlines()), out)
        self.assertNotIn("use", after["modules"]["low"]["defs"])
        self.assertIn("use", after["modules"]["high"]["defs"])

    def test_nothing_is_written_when_no_module_file_was_read(self):
        code, out, before, after, _ = self.run_case({})
        self.assertEqual(code, 0, out)
        self.assertEqual(before, after)

    def test_without_write_nothing_changes(self):
        _, out, before, after, _ = self.run_case({"low": self.LOW + "\nNEW = 1\n", "high": self.HIGH}, write=False)
        self.assertEqual(before, after)
        self.assertNotIn("added:", out)

    def test_a_second_write_changes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            pkg = os.path.join(tmp, "rr_state")
            os.mkdir(pkg)
            for name, text in {"low": self.LOW + "\nNEW = 1\n", "high": self.HIGH}.items():
                with open(os.path.join(pkg, name + ".py"), "w", encoding="utf-8") as handle:
                    handle.write(text)
            src, out = os.path.join(tmp, "state.py"), os.path.join(tmp, "partition.json")
            with open(src, "w", encoding="utf-8") as handle:
                handle.write(SHIM)
            with open(out, "w", encoding="utf-8") as handle:
                json.dump(partition(), handle)
            cmd = [sys.executable, "-I", TOOL, "--source", src, "--partition", out, "--package", pkg, "--write"]
            subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=60)
            with open(out, encoding="utf-8") as handle:
                first = handle.read()
            done = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=60)
            with open(out, encoding="utf-8") as handle:
                second = handle.read()
        self.assertEqual(first, second)
        self.assertNotIn("added:", done.stdout)


if __name__ == "__main__":
    unittest.main()
