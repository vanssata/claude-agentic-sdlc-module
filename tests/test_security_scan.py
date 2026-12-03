#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
F3: security_scan.py turns a claude-security report into facts; a low-effort or
0-files-read scan is "not measured", a broken report never raises.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "skills", "rr-review", "security_scan.py")
FIX = os.path.join(ROOT, "tests", "fixtures", "security_scan")
SKILL = os.path.join(ROOT, "skills", "rr-review", "SKILL.md")


def run(path):
    proc = subprocess.run([sys.executable, "-I", SCRIPT, path], capture_output=True, text=True, timeout=30, check=False)
    return proc.returncode, proc.stdout, proc.stderr


class TestSecurityScan(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def copy_fixture(self, name):
        dest = os.path.join(self.tmp, name)
        shutil.copytree(os.path.join(FIX, name), dest)
        return dest

    def test_zero_read_is_not_measured(self):
        code, out, err = run(os.path.join(FIX, "zero-read"))
        self.assertEqual((code, err), (0, ""))
        self.assertIn("not measured", out)
        self.assertIn("effort: low", out)
        self.assertIn("files read: unknown / unknown", out)
        self.assertNotIn("findings: 0\n", out + "\n")

    def test_zero_files_read_at_medium_is_not_measured(self):
        path = self.copy_fixture("one-finding")
        sarif = os.path.join(path, "CLAUDE-SECURITY-RESULTS.sarif")
        with open(sarif, encoding="utf-8") as handle:
            data = json.load(handle)
        data["runs"][0]["results"] = []
        data["runs"][0]["properties"]["claudeSecurityPlugin"]["run_shape"]["research_coverage"] = {"files_read": 0, "files_total": 1033}
        with open(sarif, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        code, out, _ = run(path)
        self.assertEqual(code, 0)
        self.assertIn("not measured: 0 files read", out)
        self.assertIn("files read: 0 / 1033", out)

    def _medium_without_coverage(self, mode):
        path = os.path.join(self.tmp, "cov-" + mode)
        shutil.copytree(os.path.join(FIX, "one-finding"), path)
        sarif = os.path.join(path, "CLAUDE-SECURITY-RESULTS.sarif")
        with open(sarif, encoding="utf-8") as handle:
            data = json.load(handle)
        data["runs"][0]["results"] = []
        shape = data["runs"][0]["properties"]["claudeSecurityPlugin"]["run_shape"]
        if mode == "null":
            shape["research_coverage"] = None
        else:
            shape.pop("research_coverage", None)
        with open(sarif, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        return path

    def test_unknown_coverage_at_medium_is_not_measured(self):
        for mode in ("null", "absent"):
            with self.subTest(mode=mode):
                code, out, err = run(self._medium_without_coverage(mode))
                self.assertEqual((code, err), (0, ""))
                self.assertIn("not measured: coverage unknown", out)
                self.assertNotIn("findings: 0\n", out + "\n")

    def test_one_finding_prints_file_and_line(self):
        code, out, err = run(os.path.join(FIX, "one-finding"))
        self.assertEqual((code, err), (0, ""))
        self.assertNotIn("not measured", out)
        self.assertIn("effort: medium", out)
        self.assertIn("files read: 12 / 12", out)
        self.assertIn("HIGH sql-injection src/Repository/UserRepository.php:42 ", out)

    def test_missing_directory(self):
        code, out, err = run(os.path.join(self.tmp, "absent"))
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith("not measured: "), out)

    def test_empty_directory(self):
        code, out, _ = run(self.tmp)
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("not measured: "), out)

    def test_broken_sarif(self):
        path = self.copy_fixture("one-finding")
        with open(os.path.join(path, "CLAUDE-SECURITY-RESULTS.sarif"), "w", encoding="utf-8") as handle:
            handle.write("{not json")
        code, out, err = run(path)
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.startswith("not measured: "), out)
        self.assertNotIn("Traceback", out)

    def test_wrong_shape_never_raises(self):
        path = self.copy_fixture("one-finding")
        with open(os.path.join(path, "CLAUDE-SECURITY-RESULTS.sarif"), "w", encoding="utf-8") as handle:
            json.dump({"runs": [{"results": [5, None, {"locations": "x", "message": []}], "properties": []}]}, handle)
        code, out, err = run(path)
        self.assertEqual((code, err), (0, ""))
        self.assertNotIn("Traceback", out)
        self.assertIn("UNKNOWN unknown unknown:0", out)

    def test_output_is_bounded(self):
        path = self.copy_fixture("one-finding")
        sarif = os.path.join(path, "CLAUDE-SECURITY-RESULTS.sarif")
        with open(sarif, encoding="utf-8") as handle:
            data = json.load(handle)
        item = data["runs"][0]["results"][0]
        item["message"]["text"] = "x" * 100000
        data["runs"][0]["results"] = [json.loads(json.dumps(item)) for _ in range(500)]
        with open(sarif, "w", encoding="utf-8") as handle:
            json.dump(data, handle)
        code, out, _ = run(path)
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertLessEqual(len(lines), 40)
        self.assertLessEqual(max(len(line) for line in lines), 500)
        self.assertIn("more not shown", out)


class TestSkillParagraph(unittest.TestCase):
    def test_phrases(self):
        with open(SKILL, encoding="utf-8") as handle:
            text = " ".join(handle.read().split())
        for phrase in ("`claude-security` CLI is found on PATH", "cost shown first", "--base <task base> --effort medium",
                       "security_scan.py <report dir>", "is \"not measured\", never \"no findings\"",
                       "CLAUDE_SECURITY_SCAN_TIP=off"):
            self.assertIn(phrase, text)
        self.assertLess(text.index("security_scan.py"), text.index("## 3. Record the verdict"))


if __name__ == "__main__":
    unittest.main()
