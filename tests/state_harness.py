"""The scratch-project helpers of the state.py tests (tests/test_ai_task_state.py and the four
tests/test_state_*.py files split from it): Project, DialogProject, the base test cases and the
constants. tests/test_ai_task_state.py re-exports every name, so `import test_ai_task_state as tas`
keeps working.

Every project is a scratch git repository in a temp directory. The suite's red/green switch is a
flag file outside the repository, so flipping it never changes the tree the two facts are measured on.

Building a Project costs about 7 ms (one git init, add and commit) against about 60 ms for each
state.py call a test makes, so there is no template copy here: it would save ~1% of the time and
would have to rewrite the verification.md paths and the initial commit per instance."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.join(ROOT, "skills", "ai-task", "state.py")
sys.path.insert(0, os.path.join(ROOT, "skills", "ai-task"))
import state  # noqa: E402,F401  pylint: disable=wrong-import-position,unused-import  # sets rr_state.fs.ENTRY
from rr_state import runtime as rr_runtime  # noqa: E402  pylint: disable=wrong-import-position

TWIN_OF = "test-ai-task-state.sh"
# The default entry: state.py imported from its cached bytecode, about half the
# start-up of running it as a script; state_py=STATE keeps the script entry.
SHIM = "import sys; sys.argv[0] = %r; sys.path.insert(0, %r); import state; state.main()" % (
    STATE, os.path.dirname(STATE))

ZERO = ["--declare", "behaviour=0:synthetic", "--declare", "domain=0:synthetic",
        "--declare", "novelty=0:synthetic"]
HEADINGS = ["## Weight", "## Plan", "## Questions", "## Verify", "## Review", "## Changes", "## Verdict"]
CLEAN = "FINDINGS\nnone\n"
FINDINGS = "FINDINGS\n[HIGH] H1 the cache key ignores the locale\nin_scope: yes\n[LOW] L1 naming\nVERDICT pass_with_findings\n"


class Project:
    """A scratch project with .ai/, a verification.md whose commands read flag files,
    one code file and its test, committed."""

    def __init__(self, files=None, name="p"):
        self.tmp = tempfile.TemporaryDirectory()  # pylint: disable=consider-using-with  # close() ends it
        self.root = os.path.join(self.tmp.name, name)
        self.flags = os.path.join(self.tmp.name, "flags")
        os.makedirs(self.flags)
        os.makedirs(os.path.join(self.root, ".ai", "policies"))
        red, e2e = os.path.join(self.flags, "red"), os.path.join(self.flags, "e2ered")
        # flags/touch makes the suite edit a tracked file while it runs.
        touch = ("test -e %s && echo touched >> src/moved.txt; test -e %s && echo x > cov.dat; "
                 "test -e %s && echo x > \"$(printf \"w\\nFAKE ok\\033[0mz.dat\")\"; "
                 % (os.path.join(self.flags, "touch"), os.path.join(self.flags, "untracked"),
                    os.path.join(self.flags, "weird")))
        self.write(".ai/policies/verification.md",
                   "verify_command: sh -c '%stest ! -e %s' {files}\nstep_test_command: sh -c 'test ! -e %s' {files}\n"
                   "e2e_command: test ! -e %s\n" % (touch, red, os.path.join(self.flags, "stepred"), e2e))
        base = {"src/widget.py": "x = 1\n", "tests/test_widget.py": "assert True\n"}
        base.update(files or {})
        for rel, text in base.items():
            self.write(rel, text)
        subprocess.run(["git", "init", "-q", self.root], check=True)
        subprocess.run(["git", "-C", self.root, "add", "-A"], check=True)
        subprocess.run(["git", "-C", self.root, "-c", "user.email=t@t", "-c", "user.name=t",
                        "commit", "-qm", "init"], check=True)

    def write(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def flag(self, name, on=True):
        path = os.path.join(self.flags, name)
        if on:
            open(path, "w", encoding="utf-8").close()  # pylint: disable=consider-using-with
        elif os.path.exists(path):
            os.remove(path)

    def run(self, *args, runtime="claude", human=False, stdin=None, env=None, state_py=None):
        """runtime=None leaves AI_RUNTIME unset, so detection decides; env adds
        variables after the agent markers are removed; state_py=None runs SHIM."""
        base = {k: v for k, v in os.environ.items()
                if k not in rr_runtime.AGENT_MARKERS and k not in ("AI_UNATTENDED", "AI_RUNTIME",
                                                                   "AI_HANDOFF_NO_PROMPT")}
        if runtime:
            base["AI_RUNTIME"] = runtime
        if human:
            base["AI_UNATTENDED"] = "1"
        base.update(env or {})
        env = base
        entry = ["-c", SHIM] if state_py is None else [state_py]
        return subprocess.run([sys.executable, "-I"] + entry + ["--root", self.root] + list(args),
                              input=stdin if stdin is not None else "", capture_output=True, text=True,
                              env=env, check=False)

    def ok(self, *args, **kwargs):
        done = self.run(*args, **kwargs)
        assert done.returncode == 0, (args, done.returncode, done.stdout, done.stderr)
        return done

    def start(self, *extra, files="src/widget.py", **kwargs):
        return self.ok("start", "--goal", "tweak the widget", "--workflow", "feature", "--files", files,
                       "--tests", "tests/test_widget.py", *ZERO, *extra, **kwargs)

    def state_file(self):
        """The file the task sits in: state.json."""
        return os.path.join(self.root, ".ai", "state", "state.json")

    def state(self):
        with open(self.state_file(), encoding="utf-8") as fh:
            return json.load(fh)

    def archived(self, task_id):
        with open(os.path.join(self.root, ".ai", "state", "logs", task_id, "state.json"), encoding="utf-8") as fh:
            return json.load(fh)

    def events(self, task_id):
        with open(os.path.join(self.root, ".ai", "reports", task_id, "events.jsonl"), encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]

    def task_md(self, task_id):
        with open(os.path.join(self.root, ".ai", "reports", task_id, "task.md"), encoding="utf-8") as fh:
            return fh.read()

    def in_flight(self):
        return os.path.exists(self.state_file())

    def close(self):
        self.tmp.cleanup()


DIALOG_SESSION = "sess-7c"
DIALOG_ON = json.dumps({"version": 1, "enabled": True, "window_seconds": 120, "stop_blocks_max": 2})


def stamp(at=None):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() if at is None else at))


class DialogProject(Project):
    """A Project with the dialog on (R36): the test writes dialog.json itself —
    the template lands in 7f (D4) — a plan profile whose dialog tool is
    AskUserQuestion, and the agent session a pick is bound to. pick() and
    append() stand in for the recorder hook of 7d1."""

    def __init__(self, files=None, name="p", on=True):
        files = dict(files or {})
        if on:
            files[".ai/policies/dialog.json"] = DIALOG_ON
        super().__init__(files, name)
        # The labels name the repository's git user as --by: fixed here, so a
        # golden does not depend on the machine's global config.
        subprocess.run(["git", "-C", self.root, "config", "user.name", "Rita Human"], check=True)
        self.home = os.path.join(self.tmp.name, "home")
        self.profile({"plan": "max", "profile": "max", "dialog": {"tool": "AskUserQuestion"}})
        self.picks = 0

    def profile(self, data):
        os.makedirs(os.path.join(self.home, "riskrails"), exist_ok=True)
        with open(os.path.join(self.home, "riskrails", "profile.json"), "w", encoding="utf-8") as fh:
            json.dump(data, fh)

    def run(self, *args, env=None, **kwargs):  # pylint: disable=arguments-differ
        base = {"CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": DIALOG_SESSION, "CLAUDE_CONFIG_DIR": self.home,
                "CLAUDE_CODE_SESSION_ATTENDED": "1"}
        base.update(env or {})
        return super().run(*args, env=base, **kwargs)

    def decisions(self):
        path = os.path.join(self.root, ".ai", "state", "decision.json")
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)["open"]

    def ledger(self):
        path = os.path.join(self.root, ".ai", "state", "consent.jsonl")
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]

    def append(self, **line):
        line = dict({"v": 1}, **line)
        line.setdefault("at", stamp())
        os.makedirs(os.path.join(self.root, ".ai", "state"), exist_ok=True)
        with open(os.path.join(self.root, ".ai", "state", "consent.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(line) + "\n")

    def pick(self, decision_id, option, order=1, session=DIALOG_SESSION, ago=0, window=120, tool_use_id=None,
             transcript=""):
        """The line the recorder writes when the human picks `option` of a decision;
        one tool_use_id is one dialog call, so a multi-pick passes the same one."""
        decision = next(d for d in self.decisions() if d["id"] == decision_id)
        label = next(o["label"] for o in decision["options"] if o["n"] == option)
        self.picks += 1
        cid, at = "C%d" % self.picks, time.time() - ago
        self.append(type="pick", id=cid, decision=decision_id, option=option, order=order, label=label,
                    session=session, tool_use_id=tool_use_id or "toolu_%s" % cid, transcript=transcript,
                    runtime="claude", at=stamp(at), expires_at=stamp(at + window))
        return cid


class Base(unittest.TestCase):
    def setUp(self):
        self.p = Project()

    def tearDown(self):
        self.p.close()

    def task_id(self):
        return self.p.state()["task_id"]


def git_tree(root):
    subprocess.run(["git", "-C", root, "add", "-A"], check=True)
    return subprocess.run(["git", "-C", root, "write-tree"], check=True,
                          capture_output=True, text=True).stdout.strip()


# Ported in redesign 2.6 from tests/test-ai-task-state.sh: the cases whose
# subject outlives the old surface (the journal, runtime ownership, questions,
# the gate and its file route, handoff.md, WP5), set up with start and close
# instead of init, stage and get. The old file keeps only what needs no task.

PTY_RUN = """
import os, pty, sys
env = dict(os.environ)
for name in sys.argv[3].split(","):
    env.pop(name, None)
for pair in sys.argv[4].split(",") if sys.argv[4] else []:
    key, _, value = pair.partition("=")
    env[key] = value
os.environ.clear(); os.environ.update(env)
status = pty.spawn([sys.executable, "-I", sys.argv[1], "--root", sys.argv[2]] + sys.argv[5:])
sys.exit(os.waitstatus_to_exitcode(status))
"""


class Ported(Base):
    def qpath(self, task_id=None):
        return os.path.join(self.p.root, ".ai", "reports", task_id or self.task_id(), "task.md")

    def qtext(self, task_id=None):
        with open(self.qpath(task_id), encoding="utf-8") as fh:
            return fh.read()

    def fill(self, qid, answer, task_id=None):
        """The human's hand edit: the [Answer]: line of block <qid>."""
        lines = self.qtext(task_id).split("\n")
        start = next(i for i, line in enumerate(lines) if line.startswith("## %s." % qid))
        end = next(i for i in range(start, len(lines)) if lines[i].startswith("[Answer]:"))
        lines[end] = ("[Answer]: " + answer).rstrip()
        with open(self.qpath(task_id), "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines))

    def questions(self):
        return json.loads(self.p.ok("questions", "--format", "json").stdout)

    def of(self, event, task_id=None):
        return [e for e in self.p.events(task_id or self.task_id()) if e["event"] == event]

    def session(self, **data):
        self.p.write(".ai/state/session.json", json.dumps(data))

    def approval(self):
        return self.p.state()["human_approval"]

    def open_gate(self):
        """A full task, verified and reviewed, whose close has opened the gate."""
        self.p.start("--mode", "full", "--by", "test")
        self.p.ok("verify", "--scope", "all")
        self.p.ok("review", "--verdict", "pass", "--tier", "STRONG", "--report", "-", stdin=CLEAN)
        self.assertIn("ready for approval", self.p.ok("close").stdout)

    def reopen_gate(self, text):
        """After a rejection: change the work, verify it, and close asks again."""
        self.p.write("src/widget.py", text)
        self.p.ok("verify", "--scope", "suite")
        self.p.ok("verify", "--scope", "e2e")
        self.assertIn("ready for approval", self.p.ok("close").stdout)

    def unattended(self, *args):
        return self.p.run(*args, runtime=None, env={"AI_UNATTENDED": "1"})

    def in_pty(self, *args, set_env=""):
        """state.py from a pseudo-terminal, every agent marker removed, then set_env set."""
        markers = ",".join(list(rr_runtime.AGENT_MARKERS) + ["AI_RUNTIME", "AI_UNATTENDED"])
        return subprocess.run([sys.executable, "-c", PTY_RUN, STATE, self.p.root, markers, set_env] + list(args),
                              capture_output=True, text=True, check=False)


# R36 step 7c: decisions, the consent ledger, the dialog route.

class DialogBase(unittest.TestCase):
    def setUp(self):
        self.p = DialogProject()

    def tearDown(self):
        self.p.close()

    def commit(self, *commands, **kwargs):
        args = ["decision", "open", "--kind", "commit"]
        for command in commands:
            args += ["--command", command]
        return self.p.run(*args, **kwargs)

    def payload(self, done):
        """The dialog JSON an opener printed under its DIALOG_PENDING line."""
        lines = done.stdout.split("\n")
        at = next(i for i, line in enumerate(lines) if line.startswith("DIALOG_PENDING "))
        return json.loads(lines[at + 1])

    def journal(self, event):
        return [e for e in self.p.events(self.p.state()["task_id"]) if e["event"] == event]

    def in_pty(self, *args):
        markers = ",".join(list(rr_runtime.AGENT_MARKERS) + ["AI_RUNTIME", "AI_UNATTENDED"])
        return subprocess.run([sys.executable, "-c", PTY_RUN, STATE, self.p.root, markers, ""] + list(args),
                              capture_output=True, text=True, check=False)
