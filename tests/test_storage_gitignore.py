#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
The managed .gitignore block of the storage modes (docs/sdlc/specs/storage-modes.md R4-R6, R15; Design 9).

Every case runs the real `state.py storage set` in a scaffolded project in a temp directory with a pinned HOME:
the block of each mode and its place after the scaffold's lines, what `git check-ignore` says per record class,
what `git status --porcelain` lists after the files a light task writes (R4 to R6), the order against the
`memory enable --share` negations, CRLF kept, idempotence, a hand-edited block and a symlinked .gitignore
refused, and a project outside a git work tree saying that nothing was verified. The `--update` side is in
tests/test_project_update.py.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(ROOT, "skills", "ai-task")
STATE = os.path.join(SKILL, "state.py")
SCAFFOLD = os.path.join(ROOT, "skills", "ai-init", "scaffold-ai.sh")
sys.path.insert(0, SKILL)
import rr_store  # noqa: E402  # pylint: disable=wrong-import-position

MODES = rr_store.MODES
ENV_DROP = ("AI_UNATTENDED", "RISKRAILS_DB_URL", "AI_STORAGE_CRASH_AT", "AI_STORAGE_BUSY_MS", "CLAUDE_CONFIG_DIR",
            "CODEX_HOME")
# one path per record class (Design 1) and whether git ignores it, per mode
CLASSES = {
    "questions": "docs/sdlc/intent/x.questions.md",
    "logs": ".ai/state/logs/T/suite-1.log",
    "hot": ".ai/state/state.json",
    "memory": ".ai/memory/entries.jsonl",
    "reports": ".ai/reports/T/task.md",
    "local": ".ai/local/riskrails.sqlite3",
    "knowledge": ".ai/policies/testing.md",
    "specs": "docs/sdlc/specs/s.md",
}
LOCAL = {"questions": True, "logs": True, "hot": True, "memory": True, "reports": True, "local": True,
         "knowledge": False, "specs": False}
IGNORED = {
    "files-local": LOCAL,
    "db-local": LOCAL,
    "files-shared-light": dict(LOCAL, questions=False),
    "db-shared": dict(LOCAL, questions=False),
    "files-shared-full": dict(LOCAL, questions=False, memory=False, reports=False),
}
BLOCK_HEAD = "# riskrails storage "
SHARE = ["!.ai/memory/", "!.ai/reports/"]


class Project:
    def __init__(self, git=True):
        self.tmp = tempfile.mkdtemp(prefix="gitignore-")
        self.root = os.path.realpath(os.path.join(self.tmp, "p"))
        home = os.path.join(self.tmp, "home")
        os.makedirs(home)
        os.makedirs(self.root)
        self.env = {k: v for k, v in os.environ.items() if k not in ENV_DROP and not k.startswith("RISKRAILS_")}
        self.env.update(HOME=home, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", AI_RUNTIME="claude",
                        RISKRAILS_SHARED=os.path.join(ROOT, "ai"))
        subprocess.run(["bash", SCAFFOLD, self.root, "--runtime", "claude"], env=self.env, check=True,
                       capture_output=True)
        if git:
            subprocess.run(["git", "init", "-q", self.root], check=True, env=self.env)

    def path(self, rel):
        return os.path.join(self.root, *rel.split("/"))

    def write(self, rel, data):
        os.makedirs(os.path.dirname(self.path(rel)), exist_ok=True)
        with open(self.path(rel), "wb") as fh:
            fh.write(data if isinstance(data, bytes) else data.encode("utf-8"))

    def read(self, rel):
        with open(self.path(rel), "rb") as fh:
            return fh.read()

    def lines(self):
        return self.read(".gitignore").decode("utf-8").splitlines()

    def state(self, *args):
        env = dict(self.env, AI_UNATTENDED="1", AI_STORAGE_BUSY_MS="300")
        done = subprocess.run([sys.executable, "-I", STATE, "--root", self.root] + list(args), capture_output=True,
                              check=False, env=env, cwd=self.root, stdin=subprocess.DEVNULL)
        return done.returncode, done.stdout.decode("utf-8", "replace"), done.stderr.decode("utf-8", "replace")

    def git(self, *args):
        return subprocess.run(["git", "-C", self.root] + list(args), capture_output=True, text=True, check=False,
                              env=self.env)

    def ignored(self, rel):
        return self.git("check-ignore", "-q", "--no-index", "--", rel).returncode == 0

    def untracked(self):
        out = self.git("status", "--porcelain", "--untracked-files=all").stdout
        return {line[3:] for line in out.splitlines()}

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class Base(unittest.TestCase):
    def project(self, **kwargs):
        project = Project(**kwargs)
        self.addCleanup(project.close)
        return project

    def set_mode(self, project, mode):
        code, out, err = project.state("storage", "set", mode)
        self.assertEqual(code, 0, out + err)
        return out


class TestBlockPerMode(Base):
    def test_each_mode_writes_its_block_after_every_scaffold_line(self):
        """R15: the block is the last thing in .gitignore, the scaffold's lines above it are byte for byte as they were"""
        for mode in MODES:
            with self.subTest(mode=mode):
                p = self.project()
                before = p.read(".gitignore")
                self.set_mode(p, mode)
                after = p.read(".gitignore")
                block = rr_store.gitignore_block(mode)
                self.assertEqual(p.lines()[-len(block):], block)
                with open(os.path.join(ROOT, "skills", "ai-init", "templates", "gitignore.snippet"),
                          encoding="utf-8") as fh:
                    self.assertEqual(p.lines()[0], fh.readline().rstrip("\n"))
                self.assertTrue(after.startswith(before.rstrip(b"\n") + b"\n"))
                self.assertEqual(json.loads(p.read(rr_store.MODE_REL))["mode"], mode)

    def test_the_block_lines_follow_the_spec(self):
        """Design 9: 1.1 and 2 add the topic questions to the logs, 1.2 and 3 the logs, 1.3 the logs and two negations"""
        spec = {"files-local": ["docs/sdlc/intent/*.questions.md", ".ai/state/logs/"],
                "db-local": ["docs/sdlc/intent/*.questions.md", ".ai/state/logs/"],
                "files-shared-light": [".ai/state/logs/"], "db-shared": [".ai/state/logs/"],
                "files-shared-full": [".ai/state/logs/", "!.ai/memory/", "!.ai/reports/"]}
        for mode, body in spec.items():
            block = rr_store.gitignore_block(mode)
            self.assertEqual(block[1:-1], body)
            self.assertTrue(block[0].startswith(BLOCK_HEAD + mode + " "))
            self.assertEqual(block[-1], "# end riskrails storage")
        self.assertEqual(rr_store.gitignore_block("default"), [])


class TestWhatGitSays(Base):
    def test_check_ignore_per_class_and_mode(self):
        """R5/R6/R15: git honours each class of each mode, the last match wins over the scaffold's ignore lines"""
        for mode in MODES:
            p = self.project()
            self.set_mode(p, mode)
            for name, rel in CLASSES.items():
                with self.subTest(mode=mode, cls=name):
                    self.assertEqual(p.ignored(rel), IGNORED[mode][name], "%s in %s" % (rel, mode))

    def test_a_light_task_leaves_what_the_mode_says_in_git_status(self):
        """R4 (files-local: nothing riskrails wrote at runtime is listed), R5 (files-shared-light: the topic
        questions are), R6 (files-shared-full: the record is, hot state, logs and .ai/local/ never)"""
        wrote = {
            "docs/sdlc/intent/x.questions.md": "questions",
            ".ai/state/state.json": "hot", ".ai/state/handoff.md": "hot", ".ai/state/consent.jsonl": "hot",
            ".ai/state/logs/T/suite-1.log": "logs", ".ai/state/logs/T/state.json": "logs",
            ".ai/reports/T/task.md": "record", ".ai/reports/T/events.jsonl": "record",
            ".ai/memory/entries.jsonl": "record", ".ai/local/memory/config.json": "local",
        }
        listed_by_mode = {
            "files-local": set(),
            "files-shared-light": {"docs/sdlc/intent/x.questions.md"},
            "files-shared-full": {"docs/sdlc/intent/x.questions.md", ".ai/reports/T/task.md",
                                  ".ai/reports/T/events.jsonl", ".ai/memory/entries.jsonl"},
        }
        for mode, expected in listed_by_mode.items():
            with self.subTest(mode=mode):
                p = self.project()
                self.set_mode(p, mode)
                for rel in wrote:
                    p.write(rel, "x\n")
                self.assertEqual(p.untracked() & set(wrote), expected)


class TestOrderAgainstShareLines(Base):
    def test_share_lines_appended_later_stay_after_the_block_and_win(self):
        """`memory enable --share git` appends the negations (memory_hook.py:113-135): below the block they win
        over the scaffold's ignore lines; the block is not moved by them"""
        p = self.project()
        self.set_mode(p, "files-local")
        with open(p.path(".gitignore"), "ab") as fh:
            fh.write("\n".join(SHARE).encode() + b"\n")
        self.assertFalse(p.ignored(CLASSES["memory"]))
        self.assertFalse(p.ignored(CLASSES["reports"]))
        self.set_mode(p, "files-shared-light")
        self.assertEqual(p.lines()[-2:], SHARE, "the block is rewritten in place, the share lines stay below it")
        self.assertFalse(p.ignored(CLASSES["memory"]))
        self.assertTrue(p.ignored(CLASSES["logs"]))

    def test_share_lines_above_the_block_do_not_defeat_it(self):
        """a project that shared the record before choosing a mode: the new block lands below the negations,
        and the logs it adds are ignored while the record stays shared"""
        p = self.project()
        with open(p.path(".gitignore"), "ab") as fh:
            fh.write("\n".join(SHARE).encode() + b"\n")
        self.set_mode(p, "files-shared-full")
        lines = p.lines()
        head = next(i for i, line in enumerate(lines) if line.startswith(BLOCK_HEAD))
        self.assertLess(lines.index(SHARE[0]), head)
        self.assertFalse(p.ignored(CLASSES["memory"]))
        self.assertTrue(p.ignored(CLASSES["logs"]))


class TestWriteRules(Base):
    def test_crlf_is_kept(self):
        p = self.project()
        text = p.read(".gitignore").decode().replace("\n", "\r\n").encode()
        p.write(".gitignore", text)
        self.set_mode(p, "files-shared-full")
        data = p.read(".gitignore")
        self.assertEqual(data.count(b"\n"), data.count(b"\r\n"), "no bare LF")
        self.assertTrue(data.startswith(text))
        self.set_mode(p, "files-local")
        data = p.read(".gitignore")
        self.assertEqual(data.count(b"\n"), data.count(b"\r\n"))
        self.assertTrue(data.startswith(text))

    def test_the_second_run_writes_nothing(self):
        p = self.project()
        self.set_mode(p, "files-shared-light")
        first = p.read(".gitignore")
        self.assertEqual(rr_store.gitignore_plan(p.root, "files-shared-light"), ("same", None))
        self.assertEqual(rr_store.gitignore_apply(p.root, "files-shared-light"), False)
        self.assertEqual(p.read(".gitignore"), first)
        self.set_mode(p, "files-shared-light")  # the CLI: nothing to set
        self.assertEqual(p.read(".gitignore"), first)

    def test_a_flip_replaces_the_block_and_keeps_the_lines_outside(self):
        p = self.project()
        p.write(".gitignore", p.read(".gitignore") + b"build/\n")
        self.set_mode(p, "files-local")
        p.write(".gitignore", p.read(".gitignore") + b"after-block.log\n")
        self.set_mode(p, "files-shared-full")
        lines = p.lines()
        self.assertIn("build/", lines)
        self.assertEqual(lines[-1], "after-block.log")
        self.assertEqual(sum(1 for line in lines if line.startswith(BLOCK_HEAD)), 1)
        self.assertEqual(sum(1 for line in lines if line == "# end riskrails storage"), 1)

    def test_a_hand_edited_block_is_refused_with_the_expected_block(self):
        p = self.project()
        self.set_mode(p, "files-local")
        edited = p.read(".gitignore").replace(b".ai/state/logs/\n", b".ai/state/logs/**\n")
        p.write(".gitignore", edited)
        mode_file = p.read(rr_store.MODE_REL)
        code, out, err = p.state("storage", "set", "files-shared-light")
        self.assertNotEqual(code, 0, out)
        self.assertIn("edited by hand", out + err)
        self.assertIn("\n".join(rr_store.gitignore_block("files-shared-light")), out + err)
        self.assertEqual(p.read(".gitignore"), edited)
        self.assertEqual(p.read(rr_store.MODE_REL), mode_file)
        with self.assertRaises(rr_store.StoreError) as ctx:
            rr_store.gitignore_plan(p.root, "files-shared-light")
        self.assertEqual(ctx.exception.code, 9)

    def test_a_symlinked_gitignore_is_refused(self):
        p = self.project()
        real = p.path("real-ignore")
        os.rename(p.path(".gitignore"), real)
        os.symlink("real-ignore", p.path(".gitignore"))
        before = p.read("real-ignore")
        code, out, err = p.state("storage", "set", "files-local")
        self.assertNotEqual(code, 0, out)
        self.assertIn("symlink", out + err)
        self.assertEqual(p.read("real-ignore"), before)
        self.assertTrue(os.path.islink(p.path(".gitignore")))
        self.assertFalse(os.path.exists(p.path(rr_store.MODE_REL)))

    def test_outside_a_work_tree_nothing_is_verified(self):
        p = self.project(git=False)
        self.assertFalse(os.path.exists(p.path(".git")))
        out = self.set_mode(p, "files-shared-full")
        self.assertIn("not a git work tree — nothing verified about .gitignore", out)
        self.assertEqual(p.lines()[-5:], rr_store.gitignore_block("files-shared-full"))


if __name__ == "__main__":
    unittest.main()
