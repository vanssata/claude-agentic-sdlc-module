#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
note_home, the finder of the checkout whose `.ai/` holds the notes (docs/sdlc/specs/agent-notes.md,
R3): every git worktree shares the primary checkout's notes; a normal clone, a submodule, a
`--separate-git-dir` clone and a directory without git keep their own; a bare repository's worktree,
a primary without `.ai/` and a broken link keep their own with a reason. Real git repositories;
the module is loaded by path under `python3 -I -S`, as a hook loads it.
"""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODULE = os.path.join(ROOT, "skills", "ai-task", "note_home.py")
SPEC = importlib.util.spec_from_file_location("note_home", MODULE)
note_home = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(note_home)
IDENT = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "init.defaultBranch=main",
         "-c", "protocol.file.allow=always"]


def git(cwd, *args):
    subprocess.run(["git", *IDENT, *args], cwd=cwd, check=True, capture_output=True)


def tree(path):
    return sorted(os.path.join(d, n) for d, ds, fs in os.walk(path) for n in ds + fs)


class HomeCase(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="note-home-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def path(self, *parts):
        return os.path.join(self.tmp, *parts)

    def repo(self, name="primary", sub=None, ai=True):
        """A repository with one commit; `.ai/` at its top, or at `sub`."""
        top = self.path(name)
        os.makedirs(top)
        git(top, "init", "-q")
        where = os.path.join(top, sub) if sub else top
        os.makedirs(os.path.join(where, ".ai" if ai else "x"), exist_ok=True)
        with open(os.path.join(where, ".ai" if ai else "x", "f"), "w", encoding="utf-8"):
            pass
        git(top, "add", "-A")
        git(top, "commit", "-q", "-m", "c", "--allow-empty")
        return top

    def worktree(self, top, name="wt", flag="-q"):
        wt = self.path(name)
        git(top, "worktree", "add", flag, wt)
        return wt

    def check(self, root, home, reason=False):
        """Assert locate(root); reason False means None, True means some sentence."""
        before = tree(self.tmp)
        got_home, got_reason = note_home.locate(root)
        self.assertEqual(got_home, home)
        if reason:
            self.assertIn("notes stay in this checkout", got_reason or "")
        else:
            self.assertIsNone(got_reason)
        self.assertEqual(tree(self.tmp), before)


class TestOwnCheckout(HomeCase):
    def test_a_normal_clone_is_its_own_home(self):
        top = self.repo()
        self.check(top, top)

    def test_no_git_at_all_is_its_own_home(self):
        os.makedirs(self.path("plain", ".ai"))
        self.check(self.path("plain"), self.path("plain"))

    def test_a_submodule_is_its_own_home(self):
        sub = self.repo("lib")
        top = self.repo("super")
        git(top, "submodule", "add", "-q", sub, "vendor")
        self.assertTrue(os.path.isdir(os.path.join(top, "vendor", ".ai")))
        self.assertTrue(os.path.isfile(os.path.join(top, "vendor", ".git")))
        self.check(os.path.join(top, "vendor"), os.path.join(top, "vendor"))

    def test_a_separate_git_dir_clone_is_its_own_home(self):
        top = self.repo()
        clone = self.path("clone")
        git(self.tmp, "clone", "-q", "--separate-git-dir", self.path("elsewhere.git"), top, clone)
        self.assertTrue(os.path.isfile(os.path.join(clone, ".git")))
        self.check(clone, clone)

    def test_a_worktree_of_a_bare_repository_keeps_its_own_with_a_reason(self):
        top = self.repo()
        bare = self.path("bare.git")
        git(self.tmp, "clone", "-q", "--bare", top, bare)
        wt = self.path("wt")
        git(bare, "worktree", "add", "-q", wt)
        os.makedirs(os.path.join(wt, ".ai"), exist_ok=True)
        self.check(wt, wt, True)

    def test_a_primary_without_ai_keeps_the_worktree_with_a_reason(self):
        top = self.repo(ai=False)
        wt = self.worktree(top)
        os.makedirs(os.path.join(wt, ".ai"))
        self.check(wt, wt, True)


class TestWorktree(HomeCase):
    def test_a_worktree_resolves_to_the_primary(self):
        top = self.repo()
        wt = self.worktree(top)
        self.check(wt, top)

    def test_a_subdirectory_project_keeps_its_position(self):
        top = self.repo(sub="apps/x")
        wt = self.worktree(top)
        self.check(os.path.join(wt, "apps", "x"), os.path.join(top, "apps", "x"))

    def test_a_relative_gitdir_resolves(self):
        top = self.repo()
        wt = self.worktree(top, "wt", "--detach")
        git(top, "-c", "worktree.useRelativePaths=true", "worktree", "repair", wt)
        with open(os.path.join(wt, ".git"), encoding="utf-8") as fh:
            self.assertFalse(fh.read().split(":", 1)[1].strip().startswith("/"))
        self.check(wt, top)

    def test_a_worktree_reached_through_a_symlink_resolves(self):
        top = self.repo()
        wt = self.worktree(top)
        os.symlink(wt, self.path("link"))
        self.check(self.path("link"), top)

    def test_git_worktree_move_resolves(self):
        top = self.repo()
        wt = self.worktree(top)
        moved = self.path("moved")
        git(top, "worktree", "move", wt, moved)
        self.check(moved, top)

    def test_a_plain_mv_still_resolves(self):
        top = self.repo()
        wt = self.worktree(top)
        moved = self.path("moved")
        os.rename(wt, moved)
        self.check(moved, top)

    def test_a_primary_moved_away_keeps_the_worktree_with_a_reason(self):
        top = self.repo()
        wt = self.worktree(top)
        os.rename(top, self.path("gone"))
        self.check(wt, wt, True)


class TestBrokenLink(HomeCase):
    def link(self, text):
        wt = self.path("wt")
        os.makedirs(os.path.join(wt, ".ai"))
        with open(os.path.join(wt, ".git"), "wb") as fh:
            fh.write(text)
        return wt

    def test_a_missing_target_malformed_and_undecodable_files_keep_the_checkout(self):
        for text in (b"gitdir: /nowhere/at/all\n", b"nonsense\n", b"gitdir:\n", b"\xff\xfe\x00gitdir: x"):
            with self.subTest(text=text):
                wt = self.link(text)
                self.check(wt, wt, True)
                shutil.rmtree(wt)

    def test_an_unreadable_git_path_keeps_the_checkout(self):
        wt = self.path("wt")
        os.makedirs(os.path.join(wt, ".ai"))
        os.symlink("loop", os.path.join(wt, ".git"))
        self.check(wt, wt, True)


class TestLoad(unittest.TestCase):
    def test_it_loads_by_path_under_isolated_mode_without_site(self):
        code = ("import importlib.util as u,sys;s=u.spec_from_file_location('n',sys.argv[1]);"
                "m=u.module_from_spec(s);s.loader.exec_module(m);print(m.locate('/')[0])")
        out = subprocess.run([sys.executable, "-I", "-S", "-c", code, MODULE], check=True,
                             capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), "/")


if __name__ == "__main__":
    unittest.main()
