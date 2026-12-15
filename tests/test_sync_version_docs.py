"""R15: tools/sync-version.py sets and checks the version in three docs (temporary copies only)."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "sync-version.py")
MANIFESTS = ("package.json", ".claude-plugin/plugin.json", ".claude-plugin/marketplace.json",
             ".codex-plugin/plugin.json", ".antigravity-plugin/plugin.json")
DOCS = ("README.md", "docs/installation.md", "docs/getting-started.md")
OLD = "4.3.0"


def doc_text(version):
    """A doc with the three anchored forms and one history line with an older version."""
    return (
        "[![Version](https://img.shields.io/badge/version-%s-d2f878)]"
        "(https://example.org/releases/tag/v%s)\n"
        "npx riskrails@%s --dry-run\n"
        "history: `npx riskrails@3.1.0` first\n" % (version, version, version)
    )


def run(*args):
    """The tool through the current interpreter, isolated."""
    return subprocess.run([sys.executable, "-I", TOOL, *args], capture_output=True, text=True, check=False)


def read(root, name):
    """A file's text."""
    with open(os.path.join(root, name), encoding="utf-8", newline="") as fh:
        return fh.read()


def write(root, name, text):
    """Write text, creating directories."""
    path = os.path.join(root, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)


class SyncVersionDocs(unittest.TestCase):
    """The three docs follow package.json."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="syncdocs-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        for name in MANIFESTS:
            write(self.tmp, name, '{\n  "version": "%s"\n}\n' % OLD)
        write(self.tmp, ".claude-plugin/marketplace.json",
              '{"version": "%s", "plugins": [{"version": "%s"}]}\n' % (OLD, OLD))
        for name in DOCS:
            write(self.tmp, name, doc_text(OLD))

    def test_setter_rewrites_three_forms_and_keeps_history(self):
        self.assertEqual(run("4.4.0", "--root", self.tmp).returncode, 0)
        for name in DOCS:
            text = read(self.tmp, name)
            self.assertIn("badge/version-4.4.0-", text)
            self.assertIn("releases/tag/v4.4.0", text)
            self.assertIn("npx riskrails@4.4.0 --dry-run", text)
            self.assertIn("npx riskrails@3.1.0", text)
            self.assertNotIn(OLD, text)
        self.assertEqual(run("--check", "--root", self.tmp).returncode, 0)

    def test_setter_rewrites_a_doc_without_a_badge(self):
        """docs/installation.md and docs/getting-started.md carry only the npx form."""
        plain = "npx riskrails@%s --dry-run\nhistory: `npx riskrails@3.1.0` first\n"
        for name in DOCS[1:]:
            write(self.tmp, name, plain % OLD)
        self.assertEqual(run("4.4.0", "--root", self.tmp).returncode, 0)
        for name in DOCS[1:]:
            self.assertEqual(read(self.tmp, name), plain % "4.4.0")
        self.assertEqual(run("--check", "--root", self.tmp).returncode, 0)

    def test_setter_skips_prerelease(self):
        self.assertEqual(run("4.4.0-rc.1", "--root", self.tmp).returncode, 0)
        for name in DOCS:
            self.assertEqual(read(self.tmp, name), doc_text(OLD))

    def test_check_reports_mismatch(self):
        write(self.tmp, "docs/installation.md", doc_text("4.2.0"))
        done = run("--check", "--root", self.tmp)
        self.assertEqual(done.returncode, 1)
        self.assertIn("docs/installation.md", done.stdout)

    def test_check_passes_after_prerelease_set(self):
        self.assertEqual(run("4.5.0-rc.1", "--root", self.tmp).returncode, 0)
        done = run("--check", "--root", self.tmp)
        self.assertEqual(done.returncode, 0, done.stdout)

    def test_prerelease_then_release_rewrites_docs(self):
        self.assertEqual(run("4.4.0-rc.1", "--root", self.tmp).returncode, 0)
        self.assertEqual(run("4.4.0", "--root", self.tmp).returncode, 0)
        for name in DOCS:
            self.assertEqual(read(self.tmp, name), doc_text("4.4.0"))
            self.assertIn("npx riskrails@3.1.0", read(self.tmp, name))
        self.assertEqual(run("--check", "--root", self.tmp).returncode, 0)

    def test_check_skips_missing_doc(self):
        os.remove(os.path.join(self.tmp, "docs/getting-started.md"))
        self.assertEqual(run("--check", "--root", self.tmp).returncode, 0)


if __name__ == "__main__":
    unittest.main()
