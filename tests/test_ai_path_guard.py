#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
ai-path-guard: fixtures plus the "no .ai/ means no guard" property.

The sections run in the shell suite's order against one project tree, and each
moves the task state file as the shell one did: test_NN_ names keep the order.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from string import Template

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from guard_harness import (FIXTURES, HookAsserts, guard, bash, codex_fixtures,  # noqa: E402  pylint: disable=wrong-import-position
                           decision, fixtures, run)
import timing  # noqa: E402  pylint: disable=wrong-import-position

TWIN_OF = "test-ai-path-guard.sh"
# `pass "$name"` is decide()'s label parameter and `pass "and within $4 ms
# (${ms} ms)"` timed()'s budget line; the labels and budgets they were called
# with are the cases below.
SHELL_MECHANICS = ("$name", "and within $4 ms (${ms} ms)")

GUARD = guard("paths")  # the shim hooks/ai-path-guard.sh ran exactly this until 3.5
IMPLEMENTATION = '{"current_stage":"implementation","task_id":"T-1"}\n'
CONTROL_FILE = "removal of a RiskRails control file"
WORK_CAP = "names more paths than the guard can check"
LONG = "shell command that names a guarded path"


def pad_a(n):
    return "a" * n


def words(n):
    return "".join(" w%d" % i for i in range(1, n + 1))


def tool(cwd, name, path, **extra):
    return {"hook_event_name": "PreToolUse", "tool_name": name, "cwd": cwd,
            "tool_input": dict(file_path=path, **extra)}


class TestAiPathGuard(HookAsserts, unittest.TestCase):  # pylint: disable=too-many-public-methods
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp()
        cls.root = root = os.path.join(cls.tmp, "project")
        for d in (".ai/state", ".ai/policies", "src", "config", "var", "migrations", ".claude/agents",
                  ".claude/rules", ".codex", "vendor/acme/pkg", "node_modules/foo", ".ai/rules", "docs/sdlc"):
            os.makedirs(os.path.join(root, d))
        for rel, text in ((".env", "SECRET=1\n"), (".env.example", "SECRET=\n"),
                          (".ai/state/current.json", "{}\n"), (".ai/state/state.json", "{}\n"),
                          (".ai/policies/path-guard.json", "{}\n"),
                          ("src/Service.php", "x\n"), ("var/dump-2026-09-01.sql", "x\n"),
                          ("migrations/Version20260101.sql", "x\n"), (".claude/agents/ai-reviewer.md", "x\n"),
                          (".ai/rules/payment.md", "x\n"), (".claude/rules/payment.md", "x\n"),
                          ("docs/sdlc/constitution.md", "x\n"), ("vendor/acme/pkg/AGENTS.md", "x\n"),
                          ("vendor/acme/pkg/.cursorrules", "x\n"), ("node_modules/foo/CLAUDE.md", "x\n"),
                          ("node_modules/foo/index.js", "x\n")):
            cls.write(os.path.join(root, rel), text)
        os.symlink("../.env", os.path.join(root, "config", "link.txt"))
        cls.noai = os.path.join(cls.tmp, "no-ai-here")
        os.makedirs(cls.noai)
        cls.home_t = os.path.join(cls.tmp, "user")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @staticmethod
    def write(path, text):
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def state(self, text):
        """The task state file: its text, or None to remove it."""
        path = os.path.join(self.root, ".ai", "state", "state.json")
        if text is None:
            if os.path.exists(path):
                os.remove(path)
        else:
            self.write(path, text)

    def out(self, payload, env=None):
        return run(GUARD, payload, env=env)[1]

    def decide(self, label, expect, payload, env=None):
        with self.subTest(label):
            out = self.out(payload, env)
            self.assertEqual(decision(out), expect, "%s: %s" % (label, out[:200]))

    def says(self, label, needle, payload, env=None):
        with self.subTest(label):
            out = self.out(payload, env)
            self.assertIn(needle, out, "%s: %s" % (label, out[:200]))

    @staticmethod
    def measured(action):
        """ms of one run, and the slowdown of three reference runs around it (tests/timing.py)."""
        ref = [timing.reference_ms()]
        t0 = time.monotonic()
        action()
        ms = int((time.monotonic() - t0) * 1000)
        ref += [timing.reference_ms(), timing.reference_ms()]
        return ms, ref

    def timed(self, label, expect, payload, max_ms):
        ms, ref = self.measured(lambda: self.decide(label, expect, payload))
        limit = timing.budget_ms(max_ms, ref)
        with self.subTest("%s: within %d ms (%d ms)" % (label, max_ms, ms)):
            self.assertLess(ms, limit, "%s took %d ms, budget %.0f ms (slowdown %.2f)"
                            % (label, ms, limit, timing.slowdown(ref)))

    def within(self, template, payload, max_ms):
        ms, ref = self.measured(lambda: self.out(payload))
        limit = timing.budget_ms(max_ms, ref)
        with self.subTest(Template(template).substitute(ms=ms)):
            self.assertLess(ms, limit, "%d ms, budget %.0f ms (slowdown %.2f)" % (ms, limit, timing.slowdown(ref)))

    def b(self, command, cwd=None):
        return bash(command, cwd or self.root)

    def test_wp0_guarded_command_length_boundary(self):
        command = "cat .ai/state/state.json #".ljust(4096, "x")
        payload = dict(self.b(command), session_id="wp0-length")
        self.decide("at limit", "allow", payload)
        out = self.out(dict(self.b(command + "x"), session_id="wp0-length"))
        self.assertEqual(decision(out), "deny")
        self.assertIn("Refusing a 4097-character shell command", out)
        self.assertIn("write it to a file and run that, or split it", out)

    def test_long_command_exit_end_to_end(self):
        with tempfile.TemporaryDirectory(dir="/tmp") as private:
            project = os.path.join(private, "project")
            os.makedirs(os.path.join(project, ".ai/state"))
            step = {"step_id": "1", "allowed_files": ["src/a"]}
            self.write(os.path.join(project, ".ai/state/state.json"), json.dumps({
                "current_stage": "implementation", "approved_plan": {"current_step_id": "1", "steps": [step]}}))
            body = "echo ok # .ai/state/state.json " + pad_a(4096)
            out = self.out(bash(body, project))
            self.assertEqual(decision(out), "deny")
            self.assertIn("/tmp/", out)
            script = os.path.join(private, "check.sh")
            for call in (tool(project, "Write", script), bash("sh " + script, project)):
                for check in (GUARD, guard("scope")):
                    self.assertEqual(decision(run(check, call)[1]), "allow", call)
            self.write(script, body + "\n")
            self.assertEqual(subprocess.check_output(["sh", script], cwd=project), b"ok\n")
            os.makedirs(os.path.join(project, ".ai/policies"))
            self.write(os.path.join(project, ".ai/policies/scope.json"), '{"scratch":{"temp":false}}')
            disabled = self.out(bash(body, project))
            self.assertIn("split it", disabled)
            self.assertNotIn("/tmp/", disabled)

    def test_long_command_hint_outside_temp_checkout(self):
        # Exercise the root choice without putting project files directly in /tmp.
        probe = """from guard import scope
scope.scratch_policy = lambda root: (True, [])
print(scope.scratch_hint('/tmp'))
print(scope.scratch_hint('/'))
"""
        result = subprocess.check_output([sys.executable, "-S", "-c", probe],
                                         cwd=os.path.dirname(GUARD[3]), text=True)
        self.assertEqual(result.splitlines(), ["/var/tmp/", "None"])

    def test_wp0_interpreter_control_read_with_substitution(self):
        read = """python3 -c 'print(open(".ai/state/state.json").read())'"""
        self.decide("plain read", "allow", dict(self.b(read), session_id="wp0-read"))
        self.decide("read with pwd", "allow", dict(self.b(read + ' "$(pwd)"'), session_id="wp0-read"))

    def test_interp_read_with_ls_substitution_passes(self):
        for arg in ("$(ls .ai/state/)", "`ls .ai/reports/`", "$(ls | grep json) `pwd`", "$(cat file; /bin/ls)"):
            self.decide(arg, "allow", self.b("python3 -c 'print(1)' .ai/state/state.json " + arg))

    def test_interp_substitution_unknown_program_refused(self):
        for arg in ("$(unknown)", "`unknown`", "$(ls; unknown)", "$(git tag tagname)", "$(rg --pre tool x)",
                    "$(ls > file)", "`cat < file`", "$(ls | /bin/sh)", "$(ls | xargs bash)",
                    "$(ls) $(rm file)", "$(ls", "`ls", "$()", "$(ls ||)", "$(ls & pwd)",
                    "$(sudo ls)", "$(X=1 pwd)", "$(ls) | sh", "'$(ls)'", r"\$(ls)", "$(ls) > file"):
            self.decide(arg, "deny", self.b("python3 -c 'print(1)' .ai/state/state.json " + arg))

    def test_interp_configurable_search_refused(self):
        for tool in ("rg", "ack", "ag"):
            self.decide(tool, "deny", self.b("python3 -c 'print(1)' $(%s key .ai/state/)" % tool))

    def test_interp_substitution_as_code_refused(self):
        for cmd in ('python3 -c "$(cat script)"', 'perl -e `cat script`', 'ruby -e "puts $(ls)"',
                    "python -c 'print(1)'$(cat script)", "perl -e '1' -e $(cat script)"):
            self.decide(cmd, "deny", self.b(cmd + " .ai/state/state.json"))

    def test_interp_nested_substitution_refused(self):
        for arg in ("$(echo $(ls))", "$(echo `ls`)", "`echo $(ls)`", "$(ls (pwd))"):
            self.decide(arg, "deny", self.b("python3 -c 'print(1)' .ai/state/state.json " + arg))

    def test_interp_read_substitution_keeps_other_checks(self):
        for code in ('open(".ai/state/x", "w")', 'Path(".ai/reports/x").write_text("x")',
                     'subprocess.run(args, ".ai/state/x")', 'open(".ai/state/x").read()'):
            suffix = " > .ai/state/x" if code.endswith(".read()") else ""
            self.decide(code, "deny", self.b("python3 -c '%s' $(ls)%s" % (code, suffix)))
        for path in (".env", ".ai/local/riskrails.sqlite3", ".ai/local/notes.sqlite3", ".ai/local/notes/x"):
            self.decide(path, "deny", self.b("python3 -c 'print(1)' .ai/state/x $(ls) " + path))

    def test_interp_substitution_timed(self):
        prefix = "python3 -c 'print(1)' .ai/state/x "
        line = prefix + "$(ls)" * ((4096 - len(prefix)) // 5)
        self.timed("many reads", "allow", self.b(line), 1000)
        self.timed("unterminated final read", "deny", self.b(line[:-1]), 1000)
        self.timed("writer after reads", "deny", self.b(line[:-5] + "$(rm)"), 1000)

    def test_interp_read_route(self):
        path = ".ai/state/state.json"
        for cmd in ("eval 'cat " + path + "'", "python3 -c 'print(1)' " + path + ' "$(unknown)"'):
            out = self.out(self.b(cmd))
            self.assertEqual(decision(out), "deny")
            for hint in ("Read tool", "state.py status --json", "$(", "backtick"):
                self.assertIn(hint, out)
        self.decide("read control file", "allow", {"tool_name": "Read", "cwd": self.root,
                                                   "tool_input": {"file_path": os.path.join(self.root, path)}})
        cli = os.path.join(os.path.dirname(__file__), "../skills/ai-task/state.py")
        with tempfile.TemporaryDirectory() as root:
            os.makedirs(os.path.join(root, ".ai/state"))
            state = os.path.join(root, path)
            self.write(state, IMPLEMENTATION)
            result = subprocess.check_output([sys.executable, "-I", cli, "--root", root, "status", "--json"])
            self.assertEqual(json.loads(result)["task_id"], "T-1")
            with open(state, "rb") as fh:
                self.assertEqual(fh.read(), IMPLEMENTATION.encode())

    def env_home(self):
        """decide_home: HOME is the test home, no runtime home overrides."""
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_CONFIG_DIR", "CODEX_HOME")}
        env["HOME"] = self.home_t
        return env

    def decide_home(self, label, expect, command):
        self.decide(label, expect, self.b(command), env=self.env_home())

    def test_01_project_with_ai_fixtures(self):
        self.assertFixtures(GUARD, fixtures(os.path.join(FIXTURES, "path-guard"), self.root))

    def test_02_codex_payloads_apply_patch_and_shell(self):
        os.makedirs(os.path.join(self.root, ".codex", "hooks"), exist_ok=True)
        self.write(os.path.join(self.root, ".codex", "hooks", "ai-git-guard.json"), "{}\n")
        self.assertFixtures(GUARD, codex_fixtures("path", self.root))

    def test_03_malformed_input_fails_open(self):
        self.assertFailsOpen(GUARD, "empty payload is allowed", "")
        self.assertFailsOpen(GUARD, "payload that is not JSON is allowed", "not json at all")
        self.assertFailsOpen(GUARD, "apply_patch with no command is allowed",
                             {"hook_event_name": "PreToolUse", "tool_name": "apply_patch", "cwd": self.root,
                              "tool_input": {}})
        self.assertFailsOpen(GUARD, "a patch with no file headers is allowed",
                             {"hook_event_name": "PreToolUse", "tool_name": "apply_patch", "cwd": self.root,
                              "tool_input": {"command": "*** Begin Patch\n*** End Patch"}})

    def test_04_the_runtime_lock_is_tied_to_a_task(self):
        # The claude settings stay frozen in a task (R22), so they carry the lock's cases.
        edit_settings = tool(self.root, "Edit", self.root + "/.claude/settings.json")
        self.state(IMPLEMENTATION)
        self.decide("stage=implementation: editing the claude settings is denied", "deny", edit_settings)
        self.state('{"current_stage":"done","task_id":"T-1"}\n')
        self.decide("stage=done: the same edit is allowed again", "allow", edit_settings)
        self.state(None)
        self.decide("no task at all: the same edit is allowed", "allow", edit_settings)
        self.state("not json\n")
        self.decide("a state file that does not parse counts as a task in flight: denied", "deny",
                    edit_settings)
        self.state("{}\n")

    def test_05_approval_cannot_be_granted_from_an_agent_shell(self):
        # Not a fixture: the shared root always has a state file, and the point of
        # this rule is that it is armed by the task rather than standing permanently.
        approve = self.b("python3 /home/u/.claude/skills/ai-task/state.py --root . approve --by ivan")
        self.state(None)
        self.decide("no task in flight: state.py approve is none of the guard's business", "allow", approve)
        self.state('{"current_stage":"human_approval","task_id":"T-1"}\n')
        self.decide("with a task in flight the same call is denied", "deny", approve)
        with self.subTest("AI_UNATTENDED in the hook's own environment lets a launcher through"):
            self.assertEqual(self.out(approve, dict(os.environ, AI_UNATTENDED="1")), "")
            self.assertEqual(self.out(approve, dict(os.environ, AI_UNATTENDED="yes")), "")
        for value in ("0", "false", "No"):
            with self.subTest("risk 0587: AI_UNATTENDED=%r is not set" % value):
                self.assertNotEqual(self.out(approve, dict(os.environ, AI_UNATTENDED=value)), "")
        self.says("and the deny text teaches the human what to do", "Approval happens outside the agent", approve)
        self.says("including the unattended route and what it costs", "AI_UNATTENDED=1 in the launcher", approve)

    def test_park_human_only_with_empty_slot(self):
        for command in ("python3 state.py park --by Rita", "$STATE unpark --id T-1"):
            self.decide(command, "deny", self.b(command))
        self.timed("park after repeated state heads", "deny",
                   self.b("$S status; " * 350 + "$S park --by Rita"), 1000)

    def test_06_the_humans_by_routes_with_the_dialog_off(self):
        # E8/E11/E13: verify|review|reject --by and `start --mode light --by` are the human's whether
        # or not the dialog is on; the old `set … --by` rule guarded a verb state.py no longer has.
        st = "python3 /home/u/.claude/skills/ai-task/state.py --root ."
        self.state(IMPLEMENTATION)
        for c in [
            st + " verify --scope all --by ivan",
            st + " review --by ivan --verdict pass",
            st + " reject --by ivan --why no",
            st + " verify --by=ivan",
            st + " start --goal g --mode light --by ivan",
            st + " start --by ivan --mode light",
            st + " start --goal g --mode=light --by=ivan",
            st + " start --goal g --mode 'light' --by ivan",
            'S=/h/state.py; $S start --mode light --by ivan',
            st + " start --goal g --mo light --by ivan",
            st + " start --goal g --mod=light --by ivan",
            st + " start --m light --by ivan",
            st + " start --by ivan --mod light",
        ]:
            self.decide("denied: " + c, "deny", self.b(c))
        for c in [
            st + " set review_status passed --by ivan",
            st + " start --goal g --mode full --by ivan",
            st + " start --goal g --mode guarded --by ivan",
            st + " start --goal g --batch --by ivan --why p",
            st + " start --amend --by ivan",
            st + " batch off --by ivan --why w",
            st + " start --goal g --mode light",
            st + " start --goal g --mode lighter --by ivan",
            st + " start --goal g --mo lighter --by ivan",
            st + " verify --scope all",
            "echo 'state.py start --mode light' && git log --by-me",
        ]:
            self.decide("allowed: " + c, "allow", self.b(c))
        with self.subTest("AI_UNATTENDED lets a launcher through"):
            self.assertEqual(self.out(self.b(st + " verify --by ivan"), dict(os.environ, AI_UNATTENDED="1")), "")
        self.says("the deny text names the human's terminal", "own terminal",
                  self.b(st + " start --mode light --by ivan"))
        # HUMAN_BY_RE on long lines (measured with /usr/bin/grep -E: 4 KB of '--mode light' without
        # --by, 2 ms; 220 KB of '$S start --mode light' ending in --by, 32 ms; over 4096 characters a
        # state.py line is denied by the long-command rule before this one).
        self.timed("a 3.9 KB state.py start line of --mode light without --by is allowed", "allow",
                   self.b("python3 /h/state.py start " + "--mode light " * 300), 1000)
        self.timed("a 220 KB $S start --mode light … --by line is denied", "deny",
                   self.b("S=/h/state.py\n" + "$S start --mode light " * 10000 + "--by x"), 1000)
        self.timed("a 20 KB state.py verify line of --b padding ending in --by is denied", "deny",
                   self.b("python3 /h/state.py verify " + "--b " * 5000 + "--by x"), 1000)
        # START_LIGHT_VERB on the Python path (4096 characters or fewer never reach grep_q): 270
        # repeated `$S start --by ` heads and a trailing `xlight`, the dialog off (register #3).
        self.timed("a 3.8 KB line of repeated $S start --by heads ending in xlight is allowed", "allow",
                   self.b("S=/h/state.py; " + "$S start --by " * 270 + "xlight"), 1000)
        # register #42 I1: jq skips a leading UTF-8 BOM, so the payload decides as it does without one.
        denied = json.dumps(self.b(st + " verify --by ivan"))
        for label, raw in (("without a BOM", denied), ("with a leading BOM", "\ufeff" + denied)):
            with self.subTest("a denied payload " + label + " is denied"):
                self.assertEqual(decision(run(GUARD, raw)[1]), "deny", label)
        self.state("{}\n")

    def test_07_the_context_guard_is_the_runtimes_to_run(self):
        hookrun = self.b("python3 /home/u/.claude/hooks/context-guard.py")
        self.decide("with a task in flight, running it by hand is allowed since 3.4 (R22)", "allow", hookrun)
        with self.subTest("and AI_UNATTENDED lets a launcher through"):
            self.assertEqual(self.out(hookrun, dict(os.environ, AI_UNATTENDED="1")), "")
        self.state(None)
        self.decide("with no task it is none of the guard's business", "allow", hookrun)
        self.state(IMPLEMENTATION)
        # Reading, diffing, linting and testing these files is the ordinary work
        # of the repository they live in, and none of it may be refused.
        with self.subTest("reading, diffing, linting and testing the hook files stays allowed"):
            for c in [
                'grep -n APPROVE_RE /home/u/.claude/hooks/context-guard.py',
                'wc -l /home/u/.claude/hooks/context-guard.py',
                'pylint /home/u/.claude/hooks/context-guard.py',
                'git diff hooks/context-guard.py',
                'bash tests/test-ai-path-guard.sh',
                'diff hooks/context-guard.py /home/u/.claude/hooks/context-guard.py',
            ]:
                self.assertEqual(self.out(self.b(c))[:160], "", "'%s' must not be refused" % c)
        with self.subTest("and a writer's name in prose or a flag is not a write"):
            for c in [
                'grep -rn touch %s/.ai/policies/path-guard.json' % self.root,
                'echo touch %s/.ai/state/current.json' % self.root,
                'git log --grep chmod -- %s/.ai/state/current.json' % self.root,
            ]:
                self.assertEqual(self.out(self.b(c))[:160], "", "'%s' names a writer word, it does not run one" % c)
        self.state("{}\n")

    def test_08_confirm_delete_is_a_humans_not_an_agents(self):
        confirm = next(p for label, _, p in fixtures(os.path.join(FIXTURES, "path-guard"), self.root)
                       if label.startswith("45-bash-update-confirm-delete.json"))
        self.state(None)
        self.decide("no task in flight: still denied, a deletion needs no task to be irreversible", "deny", confirm)
        self.state("{}\n")
        with self.subTest("AI_UNATTENDED in the hook's own environment lets a launcher through"):
            self.assertEqual(self.out(confirm, dict(os.environ, AI_UNATTENDED="1")), "")
        with self.subTest("and the deny text names the terminal outside Claude Code or Codex"):
            out = self.out(confirm)
            self.assertIn("outside Claude Code or Codex", out)
            self.assertIn("terminal", out)
        # Spellings the review found one token away from the fixtures (T-2026-09-27-003 review).
        for c in [
            'python3 -m "update" . --apply --confirm-delete x',
            "python3 -m 'update' . --apply --confirm-delete x",
            'python3 -um update . --apply --confirm-delete x',
            'python3 -Bm update . --apply --confirm-delete x',
            'python3 skills/project-update/update.py . --apply 2>&1 --confirm-delete x',
            'python3 skills/project-update/update.py . --apply &>/tmp/o --confirm-delete x',
        ]:
            self.decide("denied: " + c, "deny", self.b(c))
        self.decide("but && still ends the segment", "allow",
                    self.b("python3 update.py . --apply && echo --confirm-delete"))
        # --confirm-cleanup is the same human gate (T-2026-10-30-0758 review H1); argparse takes any prefix.
        for c in [
            'python3 /h/skills/project-update/update.py . --apply --confirm-cleanup "Ivan"',
            'python3 /h/skills/project-update/update.py . --apply --confirm-cleanup=Ivan',
            'python3 /h/skills/project-update/update.py . --apply --confirm-c Ivan',
            'python3 /h/skills/project-update/update.py . --apply --confirm-cl Ivan',
            'python3 /h/skills/project-update/update.py . --apply --confirm-cleanu=Ivan',
            'python3 /h/skills/project-update/update.py . --confirm-cleanup Ivan --apply',
            'python3 /h/skills/project-update/update.py . --apply --confirm- Ivan',
            'python3 /h/skills/project-update/update.py . --apply --confirm Ivan',
            'AI_UNATTENDED=1 python3 /h/skills/project-update/update.py . --apply --confirm-cleanup "Ivan"',
            'U=/h/update.py; $U . --apply --confirm-cleanup Ivan',
            'python3 -m update . --apply --confirm-cleanup x',
        ]:
            self.decide("denied: " + c, "deny", self.b(c))
        self.decide("a --confirm-cleanup without --apply is not a deletion", "allow",
                    self.b("python3 /h/skills/project-update/update.py . --confirm-cleanup x"))
        # Measured on the Python path with /usr/bin/grep -E: a ~4000-character line of repeated
        # '--confirm-clean' padding before --apply takes a few ms.
        self.timed("a 4000-character update.py line of --confirm-c… padding is denied", "deny",
                   self.b("python3 /h/update.py " + "--confirm-clean " * 240 + "--apply --confirm-cleanup x"), 1000)
        # Reading the flag, running the dry runs, and every other --co… option stay allowed.
        for c in [
            'grep -n confirm-delete /home/u/.claude/skills/project-update/update.py',
            'grep -n -- --confirm-delete /home/u/.claude/skills/project-update/update.py',
            'python3 /home/u/.claude/skills/project-update/update.py . --adopt --cleanup',
            'python3 /home/u/.claude/skills/project-update/update.py . --apply',
            'ls --color',
            'foo --config x',
            'git commit -m "adopt: gate"',
            'cd "$ROOT" && pytest --co -q',
            '"$PY" -m pytest --co',
            'pytest tests/test_update.py --co',
            'python3 tools/db_update.py --confirm',
            'sed -n 1,5p update.py | grep -- --confirm-delete',
            'git commit -m "update.py: --confirm-delete"',
        ]:
            with self.subTest(Template("allowed: $c").substitute(c=c)):
                self.assertEqual(self.out(self.b(c))[:160], "", "'%s' must not be refused" % c)

    def test_09_a_backslash_newline_does_not_split_the_gate_rules(self):
        self.state('{"current_stage":"human_approval","task_id":"T-1"}\n')
        self.decide("state.py \\⏎approve --by x is denied", "deny",
                    self.b("python3 /home/u/.claude/skills/ai-task/state.py \\\napprove --by x"))
        self.decide("python3 \\⏎context-guard.py is allowed since 3.4 (R22: running the hook is not refused)", "allow",
                    self.b("python3 \\\n/home/u/.claude/hooks/context-guard.py"))
        # Spellings the T-2026-10-15-003 reviews found past APPROVE_RE.
        for c in [
            'python3 /h/state.py --root "/Store/Claude Plugins/p" approve --by x',
            "python3 /h/state.py --root '/a b' approve --by x",
            'python3 /h/state.py "approve" --by x',
            'python3 /h/state.py -- approve --by x',
            'S=/h/state.py; ($S approve --by x)',
            'echo $($S approve --by x)',
            'echo `$S approve --by x`',
        ]:
            self.decide("denied: " + c, "deny", self.b(c))
        for c in ['grep -n approve skills/ai-task/state.py', 'python3 /h/state.py get --field human_approval']:
            self.decide("allowed: " + c, "allow", self.b(c))
        self.decide("but grep x \\⏎context-guard.py is a read, not a run", "allow",
                    self.b("grep -n APPROVE_RE \\\nhooks/context-guard.py"))
        self.state("{}\n")

    def test_10_confirm_delete_is_denied_from_a_cwd_with_no_ai(self):
        noai = self.noai
        self.decide("update.py /abs/p --apply --confirm-delete x from a cwd without .ai/ is denied", "deny",
                    self.b("python3 /home/u/.claude/skills/project-update/update.py " + self.root
                           + " --apply --confirm-delete x", noai))
        for c in ['ls -la', 'python3 /home/u/.claude/skills/project-update/update.py %s --apply' % self.root,
                  'cat README.md']:
            self.decide("still allowed without .ai/: " + c, "allow", self.b(c, noai))
        # A variable head after ; & | ( or a backtick (T-2026-10-15-003 security review).
        for c in [
            'U=/x/update.py; true;$U --apply --confirm-delete bob',
            'true&&$U --apply --confirm-delete bob',
            '($U --apply --confirm-delete bob)',
            'echo $($U --apply --confirm-delete bob)',
            'echo `$U --apply --confirm-delete bob`',
        ]:
            self.decide("denied without .ai/: " + c, "deny", self.b(c, noai))
        self.decide("and a Write there stays none of the guard's business", "allow",
                    tool(noai, "Write", noai + "/x.txt"))

    def test_11_a_padded_line_cannot_outrun_the_hook_timeout(self):
        root, tmp = self.root, self.tmp
        for unit in ("a", "a "):
            pad = (unit * 200000)[:200000]
            long_hit = self.b("python3 update.py . --apply " + pad + " --co x")
            long_miss = self.b("echo " + pad[:20000])
            t0 = time.monotonic()
            self.decide("a 200 KB line ('%s' padding) holding update and --co is denied" % unit, "deny", long_hit)
            ms = int((time.monotonic() - t0) * 1000)
            with self.subTest(Template("and within a second (${ms} ms)").substitute(ms=ms)):
                self.assertLess(ms, 1000)
            self.decide("a 20 KB line ('%s' padding) without them is allowed" % unit, "allow", long_miss)
        # The variable head needs no `update` on the long line (security review).
        var_hit = self.b("U=/x/update.py\n" + "$U --co " * 8000 + "; $U --apply --confirm-delete bob")
        t0 = time.monotonic()
        self.decide("a 64 KB line of $U --co … --apply is denied", "deny", var_hit)
        ms = int((time.monotonic() - t0) * 1000)
        with self.subTest(Template("and within a second (${ms} ms)").substitute(ms=ms)):
            self.assertLess(ms, 1000)
        # A minified line full of --color and the word update is not a confirmed deletion (review).
        css = ("cat > dist/app.min.css <<'EOF'\n"
               + "".join("function update(){}:root{--color-%d:#fff}" % i for i in range(1, 601)) + "\nEOF")
        self.decide("a 25 KB minified CSS heredoc naming update and --color is allowed", "allow",
                    self.b(css, self.noai))
        # T-2026-10-15-004 (known-risks: "The path guard is quadratic on long lines"):
        # ere_match hands a line over 4096 characters to grep, and the forking work
        # per path and per token is capped, so no padded command outruns the timeout.
        b = self.b
        names = "".join(" file%d.txt" % i for i in range(1, 3001))
        self.timed("a 40 KB echo is allowed", "allow", b("echo " + pad_a(40000)), 1000)
        self.timed("a 40 KB sh -c string is allowed", "allow", b("sh -c '%s'" % pad_a(40000)), 1000)
        # R22, D3: past 4096 characters a verb the rules need is refused unread, fast.
        self.timed("a 20 KB sh -c string that runs state.py approve is denied by the 4 KB rule", "deny",
                   b("sh -c '%s; python3 state.py approve --by x'" % pad_a(20000)), 100)
        self.timed("a 200 KB echo followed by cat .env is denied", "deny", b("echo %s; cat .env" % pad_a(200000)), 1000)
        self.timed("rm -f of 3000 files and a task state file is denied", "deny",
                   b("rm -f%s .ai/state/current.json" % names), 5000)
        self.within("rm -f of 3000 ordinary files is decided within 5 s (${ms} ms)", b("rm -f" + names), 5000)
        self.timed("a 200 KB argument glued to a protected path is denied", "deny",
                   b("echo %s/.ai/state/current.json" % pad_a(200000)), 1000)
        self.timed("a 200 KB argument beside a frozen path, with no task, is denied by the 4 KB rule", "deny",
                   b("echo %s .claude/settings.json" % pad_a(200000)), 1000)
        self.state(None)
        # Since 3.4 (R22, D3) .claude/agents/ is not frozen, so no work cap is reached.
        cap = b("ls" + "".join(" .claude/agents/x%d.md" % i for i in range(1, 301)))
        self.decide("ls of 300 .claude/agents paths is allowed since 3.4 (R22: they are not frozen)", "allow", cap)
        # Prose is not counted (STRONG review): only tokens that hit the pre-filter.
        self.timed("a 300-word heredoc that mentions .env.example is allowed", "allow",
                   b("cat > docs/setup.md <<'EOF'\ncopy .env.example first.%s\nEOF" % words(300)), 3000)
        self.timed("a 300-word commit message that mentions .env.example is allowed", "allow",
                   b('git commit -m "copy .env.example%s"' % words(300)), 3000)
        # A padded mover operand (STRONG review BLOCKER: the operand grep was quadratic in UTF-8).
        self.timed("rm -f of a 200 KB operand and the task state file is denied", "deny",
                   b("rm -f %s/.ai/state/x.json .ai/state/current.json" % pad_a(200000)), 2000)
        # A deny reason over 128 KB still denies (review HIGH: jq --arg could not exec).
        self.timed("cp of a 140 KB-named file and another into .ai/state/ is denied", "deny",
                   b("cp %s.json x.json .ai/state/" % pad_a(140000)), 3000)
        # A long glob collapses to a short path (review HIGH).
        self.decide("a redirect into a 4200-character glob for current.json is denied", "deny",
                    b("echo hi > [%s]urrent.json; echo .env.example" % ("c" * 4200), root + "/.ai/state"))
        # One operand that does not resolve must not unresolve the rest (review HIGH).
        lnk = os.path.join(root, "lnk")
        os.makedirs(lnk, exist_ok=True)
        os.symlink(root + "/.ai/state", lnk + "/st")
        os.symlink("loopB", lnk + "/loopA")
        os.symlink("loopA", lnk + "/loopB")
        self.decide("mv into a symlinked state directory beside a symlink loop is denied", "deny",
                    b("mv current.json loopA/x .env.example st/", lnk))
        # Work nobody counts is on the clock too (re-review BLOCKER: 25000 plain operands, 14 s).
        many = "".join(" /f%d" % i for i in range(1, 25001))
        self.timed("mv of 25000 sources and the task state file is denied", "deny",
                   b("mv%s .ai/state/current.json /d" % many), 8000)
        self.within("mv of 25000 plain sources is decided within 8 s (${ms} ms)", b("mv%s /d" % many), 8000)
        # Inside every count the work is still bounded by the clock (review HIGH: 11.4 s).
        wc = os.path.join(tmp, "worst")
        os.makedirs(wc + "/.ai/policies")
        for i in range(1, 17):
            os.makedirs("%s/d%d/.claude/agents" % (wc, i))
            for j in range(1, 51):
                self.write("%s/d%d/.claude/agents/a%d.md" % (wc, i, j), "")
        worst = ("rm -f" + "".join(" .claude/agents/x%d.md" % i for i in range(1, 64))
                 + "; rm -rf" + "".join(" d%d" % i for i in range(1, 17)) + "; rm -f .ai/policies/path-guard.json")
        self.timed("63 frozen operands, 16 full directory scans and a policy file are denied", "deny",
                   b(worst, wc), 8000)
        self.timed("cat .env.example and 60 more tokens is allowed (the cap does not reach normal lines)", "allow",
                   b("cat .env.example" + words(60)), 3000)
        # The movers caps: 64 operands that need classify, 16 directory scans.
        # The claude settings stay frozen in a task (R22), so they still need classify.
        frozen = lambda n: "".join(" .claude/settings-x%d.json" % i for i in range(1, n + 1))  # noqa: E731
        self.state(None)
        self.decide("rm -f of 30 frozen paths with no task is allowed", "allow", b("rm -f" + frozen(30)))
        self.says("rm -f of 70 frozen paths is denied by the work cap", WORK_CAP, b("rm -f" + frozen(70)))
        for i in range(1, 21):
            os.makedirs("%s/scan/d%d" % (tmp, i))
        dirs = lambda n: "".join(" %s/scan/d%d" % (tmp, i) for i in range(1, n + 1))  # noqa: E731
        self.decide("rm -rf of 16 directories is allowed", "allow", b("rm -rf" + dirs(16)))
        self.says("rm -rf of 17 directories is denied by the work cap", WORK_CAP, b("rm -rf" + dirs(17)))
        # T-2026-10-20-001 (known-risks: padded sh -c segments): segments_of re-reads
        # at most 64 sh -c / eval strings, and every segment loop is on the clock.
        self.timed("6000 sh -c segments and rm of the task state file are denied", "deny",
                   b("sh -c x; " * 6000 + "rm -f .ai/state/current.json"), 2000)
        self.timed("6000 eval segments and rm of the task state file are denied", "deny",
                   b("eval x; " * 6000 + "rm -f .ai/state/current.json"), 2000)
        self.decide("64 sh -c segments and rm -f a.txt are allowed", "allow", b("sh -c x; " * 64 + "rm -f a.txt"))
        # Since 3.4 (R22, SQ13) no sh -c string is re-parsed, so none is counted either.
        self.decide("65 sh -c segments and rm -f a.txt are allowed since 3.4 (R22, SQ13: sh -c is not re-parsed)",
                    "allow", b("sh -c x; " * 65 + "rm -f a.txt"))
        self.decide("the 64th sh -c string's rm of the state file is allowed since 3.4 (R22, SQ13: sh -c is not "
                    "re-parsed)", "allow", b("sh -c x; " * 63 + "sh -c 'rm -f .ai/state/current.json'"))
        self.timed("100000 one-word segments and rm -f a.txt are allowed", "allow",
                   b("x;" * 100000 + "rm -f a.txt"), 3000)
        self.timed("100000 one-word segments and rm of the task state file are denied", "deny",
                   b("x;" * 100000 + "rm -f .ai/state/current.json"), 3000)
        # T-2026-10-21-001 (known-risks: many mover segments reach the 6 s clock): the
        # movers pass checks its segments in batches, one realpath and one loose_hits
        # per 32 KB of candidates, not one per segment, and every decision keeps its
        # reason and its place.
        self.timed("1000 rm segments and rm -f a.txt are allowed", "allow", b("rm x; " * 1000 + "rm -f a.txt"), 2000)
        pl = b("rm x; " * 1000 + "rm -f .ai/state/current.json")
        self.timed("1000 rm segments and rm of the task state file are denied", "deny", pl, 2000)
        self.says("and the deny is the 4 KB rule's, not the work cap", LONG, pl)
        globop = pad_a(4097) + "*"
        # Both lines are over 4 KB and name the state file: the 4 KB rule decides first.
        self.says("a control-file rm before a later segment's long glob operand is denied by the 4 KB rule", LONG,
                  b("rm -f .ai/state/current.json; rm -f " + globop))
        self.says("a long glob operand before a later segment's control-file rm is denied by the 4 KB rule", LONG,
                  b("rm -f %s; rm -f .ai/state/current.json" % globop))
        self.says("a later segment's mv destination is still a copy or move into, not a move of",
                  "copy or move into a RiskRails control file", b("rm x; mv a.txt .ai/state/current.json"))
        for c in ("mv loopA/x y; mv current.json .env.example st/", "mv current.json .env.example st/; mv loopA/x y"):
            self.says(Template("$c: a symlink loop in one segment does not hide a symlinked state directory in "
                               "another").substitute(c=c), "RiskRails control file", b(c, lnk))
        # Its STRONG review: one realpath for the whole line was a unit the clock could
        # not stop (400 segments of a symlink chain ran past 20 s; HEAD denied by the
        # clock in 5.1 s), and an early segment's deny waited for the whole line (HEAD
        # 0.2 s with the control-file reason, then 5.8 s with the work cap's).
        os.makedirs(root + "/chain", exist_ok=True)
        os.symlink(".", root + "/chain/c")
        chain = "chain/" + "c/" * 2000 + "x"
        self.timed("400 rm segments of a 4 KB symlink chain and rm of the task state file are denied", "deny",
                   b(("rm %s; " % chain) * 400 + "rm -f .ai/state/current.json"), 8000)
        pl = b("rm -f .ai/state/current.json; " + "rm x; " * 20000 + "rm y")
        self.timed("rm of the task state file before 20000 rm segments is denied", "deny", pl, 2000)
        self.says("and the deny is the 4 KB rule's, not the work cap", LONG, pl)
        # Its re-review: a batch was checked only when its candidates filled 32 KB, so
        # segments that add none (`rm -f;`) or one behind thousands of options left an
        # early deny waiting for the end of the line (HEAD 1.1 s with the control-file
        # reason, then 5 s with the work cap's). One segment past ARG_MAX, which HEAD
        # denied by the work cap once its realpath failed with E2BIG, is checked
        # candidate by candidate now: allowed when none of them is protected.
        pl = b("rm -f .ai/state/current.json; " + "rm -f; " * 150000 + "rm y")
        self.timed("rm of the task state file before 150000 rm segments with no operand is denied", "deny", pl, 3000)
        self.says("and the deny is the 4 KB rule's, not the work cap", LONG, pl)
        pl = b("rm -f .ai/state/current.json; " + ("rm %sy; " % ("-f " * 2000)) * 200)
        self.timed("rm of the task state file before 200 rm segments of 2000 options is denied", "deny", pl, 3000)
        self.says("and the deny is the 4 KB rule's, not the work cap", LONG, pl)
        deep = root + "/" + (pad_a(200) + "/") * 8
        os.makedirs(deep)
        self.decide("rm of 1500 files under a 1600-character cwd is allowed: past ARG_MAX, every candidate is checked",
                    "allow", b("rm" + words(1500), deep.rstrip("/")))
        # Its second re-review: a later segment slow to parse still held an early deny.
        # Stripping quotes one character at a time cost 0.27 s per 4 KB operand of
        # `""`: the state file before one 123 KB segment of 30 such operands was denied
        # by HEAD in 0.29 s with the control-file reason, by R2 in 6.0 s with the work
        # cap's. The strip is linear now, and a segment that would take the batch's text
        # past 32 KB is parsed only after the batch is checked.
        qop = "a" + '""' * 2047
        pl = b("rm -f .ai/state/current.json; rm" + (" " + qop) * 30)
        self.timed("rm of the task state file before a 123 KB segment of quote-padded operands is denied", "deny",
                   pl, 2000)
        self.says("and the deny is the 4 KB rule's, not the work cap", LONG, pl)
        pl = b(("rm %s; " % qop) * 16 + "rm -f .ai/state/current.json; " + ("rm %s; " % qop) * 8)
        self.timed("rm of the task state file among 24 quote-padded rm segments is denied", "deny", pl, 2000)
        self.says("and the deny is the 4 KB rule's, not the work cap", LONG, pl)
        self.decide("rm of the task state file inside runs of both quote kinds is denied", "deny",
                    b("rm \"'\".ai/state/current.json\"'\""))
        self.decide("cp -t into the state directory inside runs of both quote kinds is denied", "deny",
                    b("cp -t \"'\".ai/state\"'\" current.json"))
        self.decide("an operand of quotes only names no file", "allow", b("rm '\"\"' a.txt"))
        # Its third re-review: the batch was bounded by text, not by the absolute paths
        # a segment's candidates make. Under a 3.3 KB cwd one later `rm` of 5000 short
        # operands (29 KB of text) made 16 MB of them, built and resolved before the
        # earlier deny was checked (HEAD 0.11 s with the control-file reason, R3 5.6 s
        # with the work cap's). A destination multiplies every source the same way.
        deep2 = root + "/" + (pad_a(200) + "/") * 16
        os.makedirs(deep2)
        pl = b("rm -f %s/.ai/state/current.json; rm%s" % (root, words(5000)), deep2.rstrip("/"))
        self.timed("rm of the task state file before an rm of 5000 operands under a 3.3 KB cwd is denied", "deny",
                   pl, 2000)
        self.says("and the deny is the 4 KB rule's, not the work cap", LONG, pl)
        pl = b("rm -f .ai/state/current.json; mv" + words(3000) + " d/" + pad_a(4000))
        self.timed("rm of the task state file before an mv of 3000 sources into a 4 KB destination is denied",
                   "deny", pl, 2000)
        self.says("and the deny is the 4 KB rule's, not the work cap", LONG, pl)

    def test_12_sh_c_through_blanks_and_spellings(self):
        b = self.b
        # T-2026-10-20-002 (known-risks: the candidate filter and its regex ran in two
        # locales): both are bytewise, and the regex names the UTF-8 bytes of the 15
        # multibyte characters glibc's [[:space:]] matches, so a line that splits
        # /bin/sh, -c and the string on one of them through IFS is read in any locale.
        def sh_ifs(u, target):
            return "set -- '/bin/sh%s-c%srm -f %s'; IFS='%s'; $1" % (u, u, target, u)
        for cp in ("1680", "2000", "2001", "2002", "2003", "2004", "2005", "2006", "2008", "2009", "200A",
                   "2028", "2029", "205F", "3000"):
            u = chr(int(cp, 16))
            # Since 3.4 (R22, SQ13) a sh -c string is not re-parsed: the accepted bypass.
            self.decide("IFS=U+%s running /bin/sh -c 'rm of the task state file' is allowed since 3.4 (R22, SQ13)"
                        % cp, "allow", b(sh_ifs(u, ".ai/state/current.json")))
            self.decide("echo of /bin/sh -c 'rm of the task state file' with U+%s blanks is allowed since 3.4 "
                        "(R22, SQ13)" % cp, "allow", b("echo /bin/sh%s-c%s'rm -f .ai/state/current.json'" % (u, u)))
            self.decide("IFS=U+%s running /bin/sh -c 'rm -f a.txt' is allowed" % cp, "allow", b(sh_ifs(u, "a.txt")))
        self.decide("under LC_ALL=C, IFS=U+3000 running /bin/sh -c 'rm of the task state file' is allowed since 3.4 "
                    "(R22, SQ13)", "allow",
                    b(sh_ifs("　", ".ai/state/current.json")), env=dict(os.environ, LC_ALL="C"))
        # U+2007 is not in that set: like IFS=, it stays out of reach (known-risks).
        self.decide("IFS=U+2007 is not a blank: its /bin/sh -c split is allowed, as before", "allow",
                    b(sh_ifs(" ", ".ai/state/current.json")))
        # T-2026-10-20-003 (known-risks: sh -c spellings segments_of does not read): a
        # long option, -o/-O and its name, --, -, -e or a redirection beside -c, and a
        # quoted or backslashed command word all still run the string.
        for p in [
            'bash --norc -c', 'bash -o posix -c', 'bash +o posix -c', 'bash -O extglob -c',
            'bash -eo pipefail -c', 'bash --rcfile /dev/null -c', 'sh -c --', 'sh -c -', 'sh -c -e',
            'sh -c 2>/dev/null', 'sh -c 2> /dev/null', 'sh -c >/dev/null 2>&1', 'sh -c &>/dev/null',
            'sh </dev/null -c', "'sh' -c", '"bash" -c', '\\sh -c', "'/bin/sh' -c",
        ]:
            # Since 3.4 (R22, SQ13) the string is not re-parsed: every spelling is allowed.
            self.decide("%s 'rm of the task state file' is allowed since 3.4 (R22, SQ13)" % p, "allow",
                        b("%s 'rm -f .ai/state/current.json'" % p))
        for p in ['bash --norc -c', 'bash -o posix -c', 'sh -c --', 'sh -c 2>/dev/null', "'sh' -c", '\\sh -c']:
            self.decide("%s 'rm -f a.txt' is allowed" % p, "allow", b("%s 'rm -f a.txt'" % p))
        self.decide("sh -c 'x' 2>/dev/null is allowed", "allow", b("sh -c 'x' 2>/dev/null"))
        self.decide("sh -c echo -n hi is allowed", "allow", b("sh -c echo -n hi"))
        # Its review: a name after -c, a target of quoted and bare pieces, and a match
        # that begins at an argument (-exec is a cluster with a c) all still deny.
        for p in [
            'bash -c -o posix', 'bash -c +O extglob', 'bash -c -eo pipefail', 'bash -c -e -o pipefail',
            'bash -c 2>/dev/null -o posix', 'sh -c 2>"$HOME"/x', 'sh -c 2>/tmp/x\\ y',
            "find . -name 'sh' -exec sh -c", 'find . -name sh 2>/dev/null -exec sh -c',
            "find . -path '*/sh' -exec bash -c", "sudo -u 'sh' -c x bash -c",
        ]:
            # Since 3.4 (R22, SQ13) the string is not re-parsed: every spelling is allowed.
            self.decide("%s 'rm of the task state file' is allowed since 3.4 (R22, SQ13)" % p, "allow",
                        b("%s 'rm -f .ai/state/current.json'" % p))
        self.decide("a bash -c inside a sh -c string, rm of the task state file, is allowed since 3.4 (R22, SQ13)",
                    "allow",
                    b("sh -c 'echo; bash -c \"rm -f .ai/state/current.json\"'"))
        self.decide("bash -c -o posix 'rm -f a.txt' is allowed", "allow", b("bash -c -o posix 'rm -f a.txt'"))
        self.decide("find -name 'sh' -exec sh -c 'rm -f a.txt' is allowed", "allow",
                    b("find . -name 'sh' -exec sh -c 'rm -f a.txt' \\;"))
        self.timed("200 KB of ' sh 2>' words and rm of the task state file are denied", "deny",
                   b("echo" + " sh 2>" * 33333 + " X sh -c x; rm -f .ai/state/current.json"), 2000)
        # Its second pass: a flag that takes no word is not counted before -c, as on
        # HEAD; a word stops at a multibyte blank, not only at an ASCII one, and keeps
        # the other characters whose first byte a multibyte blank shares.
        for p in [
            'bash ' + '-e ' * 9 + '-c', 'bash -e -u -x -v -e -u -x -v -e -c', 'sh -a -b -e -f -h -m -u -v -x -c',
            'bash ' + '-e ' * 20 + '-c', 'bash -o posix ' + '-e ' * 9 + '-O extglob -c',
            'bash 2>/tmp/…あ→ᚁx -c',
        ]:
            # Since 3.4 (R22, SQ13) the string is not re-parsed: every spelling is allowed.
            self.decide("%s 'rm of the task state file' is allowed since 3.4 (R22, SQ13)" % p, "allow",
                        b("%s 'rm -f .ai/state/current.json'" % p))
        self.decide("bash with 9 -e before -c and 'rm -f a.txt' is allowed", "allow",
                    b("bash %s-c 'rm -f a.txt'" % ("-e " * 9)))
        u = "　"
        self.timed("140 KB of U+3000 ' sh -o x' words and rm of the task state file are denied", "deny",
                   b("echo" + (u + "sh" + u + "-o" + u + "x") * 10000 + " X sh -c x; rm -f .ai/state/current.json"),
                   2000)
        self.timed("140 KB of U+3000 ' sh 2>x' words and rm -f a.txt are allowed", "allow",
                   b("echo" + (u + "sh" + u + "2>x") * 13000 + " X sh -c x; rm -f a.txt"), 2000)
        # Its fourth pass: a quoted piece holds no blank. With one, ` sh 2>\''` (\' is
        # escaped outside a quote, closes '…', is literal in "…") kept every start's
        # target quoted to the end of the line: 11.4 s at 200 KB. A quoted target with
        # a blank is therefore not read, as on HEAD (known-risks).
        self.timed("200 KB of ' sh 2>' words each followed by \\'' and rm of the task state file are denied", "deny",
                   b("echo" + " sh 2>\\''" * 22000 + " X sh -c x; rm -f .ai/state/current.json"), 2000)
        self.timed("140 KB of the same with U+3000 blanks and rm -f a.txt are allowed", "allow",
                   b("echo" + (u + "sh" + u + "2>\\''") * 11000 + " X sh -c x; rm -f a.txt"), 2000)
        self.decide("bash 2>'/tmp/a b' -c 'rm of the task state file' is allowed, as on HEAD", "allow",
                    b("bash 2>'/tmp/a b' -c 'rm -f .ai/state/current.json'"))

    def test_13_the_installed_shared_tree_is_frozen_during_a_task(self):
        # T-2026-10-13-004, Q4=A: <home>/riskrails/ai/ and ai-path are the rules a
        # run is judged by, like the policies they replace. The installed tree is
        # anchored to the runtime's home (direct-mode-diet D4b): the guard is given
        # the test home as its own, and every expectation stands. The old home
        # name (claude-agentic) is a deny pattern and stays frozen too.
        env = dict(os.environ, HOME=self.home_t, CLAUDE_CONFIG_DIR="", CODEX_HOME="")
        root, tmp = self.root, self.tmp
        for home, name in ((h, n) for h in (".claude", ".codex") for n in ("riskrails", "claude-agentic")):
            sh = "%s/%s/%s" % (self.home_t, home, name)

            def t(label, expect, payload, home=home, name=name):
                self.decide("%s/%s %s" % (home, name, label), expect, payload, env=env)

            def bc(command):
                return self.b(command)
            self.state(IMPLEMENTATION)
            t("in a task: Write to the shared tree is denied", "deny", tool(root, "Write", sh + "/ai/policies/git.md"))
            t("in a task: Edit of the shared tree is denied", "deny", tool(root, "Edit", sh + "/ai/policies/git.md"))
            t("in a task: Write to ai-path is denied", "deny", tool(root, "Write", sh + "/ai-path"))
            t("in a task: Read of the shared tree is allowed", "allow", tool(root, "Read", sh + "/ai/policies/git.md"))
            t("in a task: running ai-path is allowed", "allow", bc(sh + "/ai-path policies/git.md"))
            t("in a task: a sibling file is not frozen by this rule", "allow", tool(root, "Write", sh + "/ai-path.notes"))
            # T-2026-10-15-001 (known-risks a): the whole tree, replaced or removed in
            # one shell command, with nothing inside ai/ named on the line.
            t("in a task: rm -rf of the bare shared tree is denied", "deny", bc("rm -rf %s/ai" % sh))
            t("in a task: the same rm followed by && is denied", "deny", bc("rm -rf %s/ai && echo done" % sh))
            t("in a task: and with no space before the && (review: patsub_replacement ate the &)", "deny",
              bc("rm -rf %s/ai&& echo done" % sh))
            t("in a task: and with a redirect glued to the path", "deny", bc("rm -rf %s/ai>/dev/null" % sh))
            t("in a task: mv over the bare shared tree is denied", "deny", bc("mv %s/new %s/ai" % (tmp, sh)))
            t("in a task: cp -r of a directory named ai into the home is denied", "deny",
              bc("cp -r %s/new/ai %s/" % (tmp, sh)))
            t("in a task: install into the shared tree is denied", "deny",
              bc("install -m 644 %s/x %s/ai/policies/git.md" % (tmp, sh)))
            t("in a task: cp to a sibling that merely starts with ai is allowed", "allow",
              bc("cp %s/x %s/ai-notes" % (tmp, sh)))
            self.state(None)
            t("no task: Write to the shared tree is allowed", "allow", tool(root, "Write", sh + "/ai/policies/git.md"))
            t("no task: Write to ai-path is allowed", "allow", tool(root, "Write", sh + "/ai-path"))
            t("no task: rm -rf of the shared tree is the guard's business only in a task", "allow",
              bc("rm -rf %s/ai" % sh))
        self.state("{}\n")

    def test_13b_the_statusline_record_is_protected(self):
        # Review I6 of T-2026-10-31-1841 (d7ec): riskrails/statusline.json holds the
        # user's replaced statusline command; an agent's tool call does not rewrite it,
        # in a task or not. The installer writes it through node, not through a tool.
        env = dict(os.environ, HOME=self.home_t, CLAUDE_CONFIG_DIR="", CODEX_HOME="")
        root = self.root
        for state in (IMPLEMENTATION, None):
            self.state(state)
            when = "in a task" if state else "no task"
            for name in ("riskrails", "claude-agentic"):
                rec = "%s/.claude/%s/statusline.json" % (self.home_t, name)
                self.decide("%s: Write of %s/statusline.json is denied" % (when, name), "deny",
                            tool(root, "Write", rec), env=env)
                self.decide("%s: Edit of %s/statusline.json is denied" % (when, name), "deny",
                            tool(root, "Edit", rec), env=env)
                self.decide("%s: Read of %s/statusline.json is allowed" % (when, name), "allow",
                            tool(root, "Read", rec), env=env)
                self.decide("%s: a sibling %s/statusline.json.bak is allowed" % (when, name), "allow",
                            tool(root, "Write", rec + ".bak"), env=env)
        self.state("{}\n")

    def test_14_ai_agents_is_an_override_path(self):
        # T-2026-10-15-001 (known-risks b): a project copy under .ai/agents/ shadows the
        # shared contract, so dropping one mid-task rewrites the reviewer's own rules.
        def agent_override(name):
            return tool(self.root, name, self.root + "/.ai/agents/reviewer.md")
        self.state(IMPLEMENTATION)
        self.decide("in a task: Write to .ai/agents/ is allowed since 3.4 (R22: no longer frozen)", "allow",
                    agent_override("Write"))
        self.decide("in a task: Read of .ai/agents/ is allowed", "allow", agent_override("Read"))
        self.state(None)
        self.decide("no task: Write to .ai/agents/ is allowed", "allow", agent_override("Write"))
        self.state("{}\n")

    def test_15_parent_directories_and_segmentation(self):
        # T-2026-10-15-002: a directory above a protected file is the file, for a removal
        # or a move; protected files count always, the frozen runtime only in a task.
        root, home_t = self.root, self.home_t
        self.write(root + "/.ai/state/session.json", "{}\n")
        os.makedirs(home_t + "/.claude/hooks", exist_ok=True)
        os.makedirs(home_t + "/.claude/claude-agentic/ai/policies", exist_ok=True)
        self.write(home_t + "/.claude/hooks/ai-path-guard.sh", "x\n")
        self.write(home_t + "/.claude/claude-agentic/ai/policies/git.md", "x\n")
        dh = self.decide_home
        self.state(IMPLEMENTATION)
        dh("in a task: rm -rf ~/.claude/claude-agentic/ is denied", "deny", 'rm -rf ~/.claude/claude-agentic/')
        dh("in a task: rm -rf $HOME/.claude/claude-agentic is denied", "deny", 'rm -rf $HOME/.claude/claude-agentic')
        dh("in a task: rm -rf ${HOME}/.claude is denied", "deny", 'rm -rf ${HOME}/.claude')
        dh("in a task: rm -rf of a path with ./ and // in it is denied", "deny", 'rm -rf ~/.claude/./claude-agentic//ai')
        dh("in a task: cp f.txt ~/ stays allowed", "allow", 'cp f.txt ~/')
        # The STRONG review of T-2026-10-15-002: each of these was denied before the
        # segmentation and must stay denied — a here-string or an arithmetic << is no
        # heredoc, and a shell's -c string runs wherever the shell sits in the segment.
        for c in [
            'read -r a b <<< "$x"\nrm -f .ai/state/current.json',
            'grep foo <<<bar\nrm -f .ai/state/current.json',
            'read -r a <<< "$x"\nmv src/a.txt .claude/settings.json',
            'read -r a <<< "$x"\nchmod 000 .ai/state/current.json',
            'echo $((1<<2))\nrm -f .ai/state/current.json',
            '(( x <<= 1 ))\nrm -f .ai/state/current.json',
        ]:
            dh("in a task: still denied: " + c.replace("\n", "⏎"), "deny", c)
        # Since 3.4 (R22, SQ13) a shell's -c string is not re-parsed: the accepted bypass.
        for c in [
            "/bin/sh -c 'cd /tmp; rm -f .ai/state/current.json'",
            "xargs sh -c 'true; rm -f .ai/state/current.json'",
            "find . -exec sh -c 'true; rm -f .ai/state/current.json' \\;",
            "nice -n 5 bash -c 'true; rm -f .ai/state/current.json'",
            "timeout 5 sh -c 'x; rm -f .ai/state/current.json'",
            "bash -c $'true; rm -f .ai/state/current.json'",
        ]:
            dh("in a task: allowed since 3.4 (R22, SQ13: sh -c is not re-parsed): " + c, "allow", c)
        # Since 3.4 everything under .ai/state/ is protected (R22), so the
        # directory is named before any file inside it is looked for.
        with self.subTest("in a task: the deny names the state directory"):
            out = self.out(self.b("rm -rf .ai/state"))
            self.assertRegex(out, r"control file: \.ai/state")
        self.state(None)
        dh("no task: rm -rf .ai/state/ is still denied, it holds a control file", "deny", 'rm -rf .ai/state/')
        dh("no task: { rm -f .ai/state/session.json; } is denied", "deny", '{ rm -f .ai/state/session.json; }')
        dh("no task: rm -rf ~/.claude is denied, it holds the guard's own hooks", "deny", 'rm -rf ~/.claude')
        dh("no task: rm -rf .claude is allowed, the runtime is frozen only in a task", "allow", 'rm -rf .claude')
        dh("no task: mv .claude /tmp/x is allowed", "allow", 'mv .claude /tmp/x')
        dh("no task: rm -rf ~/.claude/claude-agentic/ is allowed", "allow", 'rm -rf ~/.claude/claude-agentic/')
        dh("no task: rm -rf vendor node_modules is allowed", "allow", 'rm -rf vendor node_modules')
        os.remove(root + "/.ai/state/session.json")
        self.state("{}\n")

    def test_16_reads_and_roots(self):
        # §4a: a one-liner that names .ai/state/ or .ai/reports/ is denied only when the
        # command also shows a write indicator; an eval keeps the old rule. The state
        # file is {} here, so a task is in flight throughout this section.
        root, tmp, dh = self.root, self.tmp, self.decide_home
        os.makedirs(root + "/.ai/reports/T-1", exist_ok=True)
        for c in [
            'python3 -c "import json; print(json.load(open(\'.ai/state/current.json\'))[\'current_stage\'])"',
            'python3 -c "print(open(\'.ai/reports/T-1/events.jsonl\', \'r\').read().count(\'gate\'))"',
            'python3 -c "import pathlib; print(pathlib.Path(\'.ai/state/current.json\').read_text())"',
            'python3 -c "import json; print(json.dumps(json.load(open(\'.ai/state/current.json\')), indent=2))" | head -20',
            'perl -e \'open(my $f, "<", ".ai/state/current.json"); print <$f>\'',
            'node -e "console.log(require(\'fs\').readFileSync(\'.ai/state/current.json\', \'utf8\'))"',
            'ruby -e \'puts File.read(".ai/state/current.json")\'',
        ]:
            dh("a read-only one-liner is allowed: " + c, "allow", c)
        c = 'perl -e \'open(F, ">>.ai/reports/T-1/events.jsonl")\''
        dh("a writing one-liner is denied: " + c, "deny", c)
        for c in [
            'python3 -c "open(\'.ai/state/current.json\', \'w\').write(\'{}\')"',
            'python3 -c "open(\'.ai/reports/T-1/notes.md\', mode=\'a\').write(\'x\')"',
            'python3 -c "import pathlib; pathlib.Path(\'.ai/state/x.json\').open(\'w\').write(\'{}\')"',
            'python3 -c "open(\\".ai/state/x.json\\", \\"wb\\")"',
            'python3 -c "import os; os.open(\'.ai/state/x.json\', os.O_WRONLY | os.O_CREAT)"',
            'python3 -c "import pathlib; pathlib.Path(\'.ai/state/x.json\').write_text(\'{}\')"',
            'python3 -c "import pathlib; pathlib.Path(\'.ai/state/x.json\').write_bytes(b\'{}\')"',
            'python3 -c "import json; m=\'w\'; json.dump({}, open(\'.ai/state/x.json\', m))"',
            'python3 -c "import os; os.replace(\'/tmp/x\', \'.ai/state/current.json\')"',
            'python3 -c "import os; os.remove(\'.ai/state/current.json\')"',
            'python3 -c "import shutil; shutil.copy(\'/tmp/x\', \'.ai/state/current.json\')"',
            'python3 -c "import os; os.truncate(\'.ai/state/current.json\', 0)"',
            'python3 -c "import pathlib; pathlib.Path(\'.ai/state/x.json\').touch()"',
            'python3 -c "import os; os.unlink(\'.ai/state/current.json\')"',
            'python3 -c "import os; os.rename(\'/tmp/x\', \'.ai/state/current.json\')"',
            'python3 -c "import os; os.symlink(\'/tmp/x\', \'.ai/state/current.json\')"',
            'python3 -c "import subprocess; subprocess.run([\'rm\', \'.ai/state/current.json\'])"',
            'python3 -c "import os; os.system(\'rm .ai/state/current.json\')"',
            'perl -e \'open(my $f, ">", ".ai/state/current.json")\'',
            'perl -e \'open(F, "+<", ".ai/state/current.json")\'',
            'perl -e \'system("rm", ".ai/state/current.json")\'',
            "perl -e '`rm .ai/state/current.json`'",
            'ruby -e \'File.write(".ai/state/current.json", "{}")\'',
            'ruby -e \'File.delete(".ai/state/current.json")\'',
            'ruby -e \'IO.write(".ai/state/current.json", "{}")\'',
            'ruby -e \'require "fileutils"; FileUtils.rm(".ai/state/current.json")\'',
            'node -e "require(\'fs\').writeFileSync(\'.ai/state/current.json\', \'{}\')"',
            'node -e "const fs = require(\'fs\'); fs.appendFileSync(\'.ai/reports/T-1/events.jsonl\', \'x\')"',
            'node -e "const fs = require(\'fs\'); fs.rmSync(\'.ai/state/current.json\')"',
            'node -e "const fs = require(\'fs\'); fs.copyFileSync(\'/tmp/x\', \'.ai/state/current.json\')"',
            'node -e "const fs = require(\'fs\'); fs.mkdirSync(\'.ai/reports/T-9\')"',
            'node -e "require(\'child_process\').execSync(\'rm .ai/state/current.json\')"',
            'python3 -c \'print(1)\'; php -r \'file_put_contents(".ai/state/current.json", "{}");\'',
            'python3 -c \'print(1)\'; php -r \'copy("/tmp/x", ".ai/state/current.json");\'',
            'python3 -c \'print("{}")\' > .ai/reports/T-1/notes.md',
            'python3 -c \'print("{}")\' >> .ai/reports/T-1/notes.md',
            'python3 -c \'print("{}")\' | tee -a .ai/reports/T-1/notes.md',
            'eval "cat .ai/state/current.json"',
        ]:
            dh("a writing one-liner is denied: " + c, "deny", c)
        # The indicator regex runs in-process up to 4096 characters (ere_match): a
        # padded line of open( calls is the slow case for its [^)]* pieces.
        for unit in ("open(", "a"):
            pad = unit * (4000 // len(unit))
            self.timed("a 4 KB one-liner padded with '%s' that reads the state is allowed" % unit, "allow",
                       self.b("python3 -c \"print(open('.ai/state/current.json').read())\" # " + pad), 500)

        # §4b: the protected and task patterns are anchored to the project root and to
        # the runtime homes. The same basenames are denied under the root and allowed in
        # a tree outside it, in the plugin's templates and in a fixture tree.
        scratch = tmp + "/scratch"
        os.makedirs(scratch + "/.ai/state")
        os.makedirs(scratch + "/.ai/policies")
        self.write(scratch + "/.ai/state/current.json", "{}\n")
        self.write(scratch + "/.ai/policies/path-guard.json", "{}\n")

        def write_at(path, cwd=root):
            return tool(cwd, "Write", path, content="{}")
        unfrozen = ('.ai/workflows/t3.md', '.ai/AGENTS.md', '.claude/agents/x.md', 'docs/sdlc/constitution.md',
                    '.github/copilot-instructions.md', '.junie/guidelines.md', '.cursor/rules/x.mdc', '.cursorrules')
        for rel in [
            '.ai/state/current.json', '.ai/state/handoff.md', '.ai/reports/T-1/questions.md',
            '.ai/reports/T-1/events.jsonl', '.ai/policies/path-guard.json', '.ai/policies/risk-tiers.json',
            '.ai/workflows/t3.md', '.ai/AGENTS.md', '.claude/settings.json', '.claude/agents/x.md',
            '.claude/hooks/ai-x.sh', '.codex/config.toml', '.codex/hooks/ai-x.sh', 'docs/sdlc/constitution.md',
            '.github/copilot-instructions.md', '.junie/guidelines.md', '.cursor/rules/x.mdc', '.cursorrules',
        ]:
            # Since 3.4 (R22, D3) the instruction files are no longer frozen in a task.
            if rel in unfrozen:
                self.decide("in a task: Write to %s under the root is allowed since 3.4 (R22)" % rel, "allow",
                            write_at(root + "/" + rel))
            else:
                self.decide("in a task: Write to %s under the root is denied" % rel, "deny", write_at(root + "/" + rel))
            self.decide("in a task: Write to %s in a tree outside the root is allowed" % rel, "allow",
                        write_at(scratch + "/" + rel))
            self.decide("in a task: Write to %s under the ai-init templates is allowed" % rel, "allow",
                        write_at(root + "/skills/ai-init/templates/" + rel))
            self.decide("in a task: Write to %s under a fixture tree is allowed" % rel, "allow",
                        write_at(root + "/tests/fixtures/adopt/x/" + rel))
        self.decide("Write through src/.. to the root's policy file is denied", "deny",
                    write_at(root + "/src/../.ai/policies/risk-tiers.json"))
        self.decide("Write through //./ to the root's state file is denied", "deny",
                    write_at(root + "//.ai/./state/current.json"))
        self.decide("Write through ../ out of the root is allowed", "allow",
                    write_at(root + "/../scratch/.ai/policies/path-guard.json"))
        rootlink = tmp + "/rootlink"
        os.symlink(root, rootlink)
        self.decide("Write by the physical path while the cwd is a link to the root is denied", "deny",
                    tool(rootlink, "Write", root + "/.ai/policies/path-guard.json"))
        self.decide("Write of a new state file through a link to the root is denied", "deny",
                    write_at(rootlink + "/.ai/state/session-new.json"))
        self.decide("Edit from cwd=src of the root's policy file is denied", "deny",
                    tool(root + "/src", "Edit", root + "/.ai/policies/path-guard.json"))
        dh("cat of a policy file outside the root is allowed", "allow", "cat %s/.ai/policies/path-guard.json" % scratch)
        dh("cat of the root's policy file is allowed since 3.4 (R22: only secrets are read-denied)", "allow",
           'cat .ai/policies/path-guard.json')
        dh("cp into a state file outside the root is allowed", "allow", "cp /tmp/x %s/.ai/state/current.json" % scratch)
        dh("a redirect into a state file outside the root is allowed", "allow",
           "echo '{}' > %s/.ai/state/current.json" % scratch)
        dh("rm -rf of a .ai/ tree outside the root is allowed", "allow", "rm -rf %s/.ai" % scratch)
        dh("a redirect through src/.. into the root's policy file is denied", "deny",
           'echo x > src/../.ai/policies/path-guard.json')
        dh("cp through src/.. onto the root's policy file is denied", "deny",
           'cp /tmp/x src/../.ai/policies/risk-tiers.json')
        dh("rm -rf .ai/state is still denied", "deny", 'rm -rf .ai/state')
        # The home trees: ~/.claude/hooks/ai-* and the shared tree, by every spelling.
        home_t = self.home_t

        def write_home(label, config_dir, expect, path):
            env = dict(os.environ, HOME=home_t, CLAUDE_CONFIG_DIR=config_dir, CODEX_HOME="")
            self.decide(label, expect, write_at(path), env=env)
        write_home("Write to ~/.claude/hooks/ai-* is denied", "", "deny", home_t + "/.claude/hooks/ai-path-guard.sh")
        write_home("Write to ~/.codex/hooks/ai-* is denied", "", "deny", home_t + "/.codex/hooks/ai-git-guard.sh")
        write_home("in a task: Write to ~/.claude/settings.json is denied", "", "deny", home_t + "/.claude/settings.json")
        write_home("in a task: Write to ~/.claude/claude-agentic/ai/ is denied", "", "deny",
                   home_t + "/.claude/claude-agentic/ai/policies/git.md")
        write_home("Write to $CLAUDE_CONFIG_DIR/hooks/ai-* is denied", tmp + "/cfg", "deny",
                   tmp + "/cfg/hooks/ai-path-guard.sh")
        write_home("in a task: Write to $CLAUDE_CONFIG_DIR/settings.json is denied", tmp + "/cfg", "deny",
                   tmp + "/cfg/settings.json")
        write_home("Write to hooks/ai-* of a .claude/ that is no runtime home is allowed", "", "allow",
                   scratch + "/.claude/hooks/ai-x.sh")
        dh("rm ~/.claude/hooks/ai-x is denied", "deny", 'rm ~/.claude/hooks/ai-x')
        dh("rm -f \"$HOME\"/.claude/hooks/ai-path-guard.sh is denied", "deny",
           'rm -f "$HOME"/.claude/hooks/ai-path-guard.sh')
        dh("echo x > ~/.claude/hooks/ai-path-guard.sh is denied", "deny", 'echo x > ~/.claude/hooks/ai-path-guard.sh')
        dh("in a task: cp into ~/.claude/claude-agentic/ai/ is denied", "deny",
           'cp /tmp/x ~/.claude/claude-agentic/ai/policies/git.md')
        os.remove(rootlink)

    def test_17_nested_roots_reads_head_allowed_missed_writes(self):
        # B1: a cwd inside a nested .ai/ tree (a fixture, the ai-init templates, a
        # worktree) must not unprotect the outer project's control files: every
        # ancestor that holds .ai/ is a root. HEAD denied all of these.
        nest = self.tmp + "/nest"
        for d in (".ai/state", ".ai/policies", ".ai/reports/T-1", "sub/fix/.ai/policies"):
            os.makedirs(nest + "/" + d)
        self.write(nest + "/.ai/state/current.json", "{}\n")
        self.write(nest + "/.ai/policies/path-guard.json", "{}\n")
        cwd = nest + "/sub/fix"

        def nest_tool(name, path):
            return tool(cwd, name, path, content="{}")
        self.decide("cwd in a nested .ai/ tree: Write to the outer root's state file is denied", "deny",
                    nest_tool("Write", nest + "/.ai/state/current.json"))
        self.decide("cwd in a nested .ai/ tree: Write to the outer root's handoff is denied", "deny",
                    nest_tool("Write", nest + "/.ai/state/handoff.md"))
        self.decide("cwd in a nested .ai/ tree: Edit of the outer root's policy file is denied", "deny",
                    nest_tool("Edit", nest + "/.ai/policies/path-guard.json"))
        self.decide("cwd in a nested .ai/ tree: Write to the outer root's journal is denied", "deny",
                    nest_tool("Write", nest + "/.ai/reports/T-1/events.jsonl"))
        self.decide("cwd in a nested .ai/ tree: echo >> ../../.ai/state/handoff.md is denied", "deny",
                    self.b("echo x >> ../../.ai/state/handoff.md", cwd))
        self.decide("cwd in a nested .ai/ tree: cp onto the outer root's policy file is denied", "deny",
                    self.b("cp /tmp/x %s/.ai/policies/path-guard.json" % nest, cwd))
        self.decide("cwd in a nested .ai/ tree: its own policy file is still the nearest root's", "deny",
                    nest_tool("Write", nest + "/sub/fix/.ai/policies/path-guard.json"))
        self.decide("cwd in a nested .ai/ tree: an ordinary file of the outer root is allowed", "allow",
                    nest_tool("Write", nest + "/src.txt"))
        dh = self.decide_home
        # M1: reads of report files that HEAD allowed at the fast path stay allowed:
        # incidental words (a count('a'), sys.stdout.write, re.compile, .copy(), a '|')
        # are no write.
        for c in [
            'python3 -c "print(open(\'.ai/reports/T-1/notes.md\').read().count(\'a\'))"',
            'python3 -c "import sys; sys.stdout.write(open(\'.ai/reports/T-1/review-report.md\').read())"',
            'python3 -c "import re; r=re.compile(\'BLOCKER\'); print(len(r.findall(open(\'.ai/reports/T-1/review-report.md\').read())))"',
            'python3 -c "import json; d=json.load(open(\'.ai/reports/T-1/sensors.json\')).copy(); print(d)"',
            'python3 -c "print(\'|\'.join(open(\'.ai/reports/T-1/plan.md\').read().split()))"',
            'ls .ai/reports/T-1/ && python3 -c "import sys; sys.stdout.write(\'ok\')"',
        ]:
            dh("a read HEAD allowed stays allowed: " + c, "allow", c)
        # L1, L2: write spellings the first indicators missed.
        for c in [
            'ruby -e \'f = File.new(".ai/state/handoff.md", "w"); f.puts "x"\'',
            'python3 -c "from pathlib import Path; Path(\'/tmp/c.json\').replace(\'.ai/state/current.json\')"',
            'python3 -c "import fileinput; [print(l) for l in fileinput.input(\'.ai/state/handoff.md\', inplace=True)]"',
            'python3 -c "import io; io.FileIO(\'.ai/state/current.json\', \'w\')"',
            'perl -MFile::Slurp -e \'write_file(".ai/state/handoff.md", "x")\'',
            "perl -pi -e 's/a/b/' .ai/reports/T-1/notes.md",
            "perl -i -pe 's/a/b/' .ai/reports/T-1/notes.md",
            'ruby -i -pe \'sub(/a/, "b")\' .ai/reports/T-1/notes.md',
        ]:
            dh("a writing one-liner is denied: " + c, "deny", c)

    def test_18_m2_l4(self):
        dh = self.decide_home
        # M2: a switch that only starts with an in-place letter, a str.replace and a
        # quoted 'a' after any comma are reads. HEAD denied the first five.
        for c in [
            'ruby -rdigest -e \'puts Digest::SHA256.hexdigest(File.read(".ai/state/current.json"))\'',
            "perl -mio -e 'print 1' .ai/reports/T-1/notes.md",
            'python3 -c "from pathlib import Path; print(Path(\'.ai/state/current.json\').read_text().replace(\'a\',\'b\'))"',
            'python3 -c "import json; d=json.load(open(\'.ai/state/current.json\')); print(d.get(\'x\', \'a\'))"',
            'python3 -c "print(\'x\', \'|y\', open(\'.ai/state/current.json\').read())"',
            "perl -Mstrict -e 'print 1' .ai/reports/T-1/notes.md",
            'python3 -c "print(\', \'.join(open(\'.ai/state/current.json\').read().split()))"',
        ]:
            dh("a read is allowed: " + c, "allow", c)
        # L4: Path.copy, copy_into and move_into (Python 3.14) write their target.
        for c in [
            'python3 -c "from pathlib import Path; Path(\'/tmp/x\').copy(\'.ai/state/current.json\')"',
            'python3 -c "from pathlib import Path; t=\'.ai/state/current.json\'; Path(\'/tmp/x\').copy(t, follow_symlinks=False)"',
            'python3 -c "from pathlib import Path; Path(\'/tmp/x\').copy_into(\'.ai/state/\')"',
            'python3 -c "from pathlib import Path; Path(\'/tmp/x\').move_into(\'.ai/state/\')"',
        ]:
            dh("a writing one-liner is denied: " + c, "deny", c)
        # Writes that the tightened indicators must still see; ruby -r json -i is a
        # miss on HEAD, the separate argument ended the option loop.
        for c in [
            "perl -pie 's/a/b/' .ai/reports/T-1/notes.md",
            "perl -i.bak -pe 's/a/b/' .ai/reports/T-1/notes.md",
            "perl -0777 -pi -e 's/a/b/' .ai/reports/T-1/notes.md",
            "perl -I lib -i -pe 's/a/b/' .ai/reports/T-1/notes.md",
            'ruby -i2 -pe \'sub(/a/, "b")\' .ai/reports/T-1/notes.md',
            'ruby -r json -i -pe \'sub(/a/, "b")\' .ai/reports/T-1/notes.md',
            'python3 -c "import os; a=\'.ai/state/\'; b=\'handoff.md\'; print(\'x\', file=open(os.path.join(a, b), \'w\'))"',
            'node -e "const fs=require(\'fs\'); fs.openSync(\'.ai/state/current.json\', \'a\')"',
            'perl -e \'open my $fh, ">", ".ai/state/handoff.md"; print $fh "x"\'',
            'perl -e \'my $f=".ai/state/handoff.md"; open(F, ">>$f"); print F "x"\'',
            'python3 -c "from pathlib import Path; f=Path(\'.ai/state/handoff.md\').open(\'w\'); print(\'x\', file=f)"',
            'python3 -c "print(\'x\', file=open(\'.ai/state/handoff.md\', mode=\'w\'))"',
            'python3 -c "from pathlib import Path; p=Path(\'/tmp/c\'); t=Path(\'.ai/state/current.json\'); p.replace(str(t))"',
        ]:
            dh("a writing one-liner is denied: " + c, "deny", c)
        # Review of T-2026-10-25-001, H1, L1: the first-argument walk reads three
        # levels of parens, quoted strings and new Class(; HEAD denied all of these.
        for c in [
            'python3 -c "import os; open(os.path.join(os.getcwd(), \'.ai/state/current.json\'), \'w\').close()"',
            'python3 -c "from pathlib import Path; f=open(str(Path.cwd() / \'.ai/reports/T-1/notes.md\'), \'a\'); print(\'x\', file=f)"',
            'node -e "const fs=require(\'fs\'), path=require(\'path\'); const fd=fs.openSync(path.join(process.cwd(), \'.ai/state/current.json\'), \'w\'); fs.writeSync(fd, \'{}\')"',
            'ruby -e "File.open(File.expand_path(File.join(Dir.pwd, \'.ai/state/current.json\')), \'w\') { |f| f.puts \'x\' }"',
            'php -c x.ini -e "\\$h = fopen(dirname(getcwd()) . \'/.ai/reports/T-1/notes.md\', \'a\'); fprintf(\\$h, \'x\');"',
            'perl -MIO::File -e \'my $fh = new IO::File(".ai/reports/T-1/notes.md", "w"); print $fh "x"\'',
            'php -c x.ini -e "\\$f = new SplFileObject(\'.ai/state/current.json\', \'w\');"',
            'python3 -c "print(\'x\', file=open(\'.ai/reports/T-1/a,b.md\', \'w\'))"',
            'python3 -c "print(\'x\', file=open(\\".ai/reports/T-1/n.md\\", \\"a\\"))"',
            'python3 -c "import os; from pathlib import Path; p=Path(\'/tmp/a\'); p.replace(os.path.join(\'.ai/state/\', \'b\'))"',
            "perl -gpi -e 's/a/b/' .ai/reports/T-1/notes.md",
            "perl -tpi -e 's/a/b/' .ai/reports/T-1/notes.md",
            'ruby -vpi -e \'sub(/a/, "b")\' .ai/reports/T-1/notes.md',
            'ruby -E utf-8 -i -pe \'sub(/a/, "b")\' .ai/reports/T-1/notes.md',
        ]:
            dh("a writing one-liner is denied: " + c, "deny", c)
        # L2: a copy.copy and a str.replace whose string holds a paren are reads.
        for c in [
            'python3 -c "import copy, json; from pathlib import Path; d=copy.copy(json.loads(Path(\'.ai/state/current.json\').read_text())); print(d)"',
            'python3 -c "from pathlib import Path; print(Path(\'.ai/state/current.json\').read_text().replace(\')\', \'\'))"',
        ]:
            dh("a read is allowed: " + c, "allow", c)
        # The mode indicator walks the first argument with a nested group: a long line
        # of commas and parens goes to grep (ere_match), measured at 40 KB.
        self.timed("a 40 KB one-liner of commas and parens that reads the state is denied by the 4 KB rule", "deny",
                   self.b("python3 -c \"print(open('.ai/state/current.json').read())\" # open(" + "(a, b)," * 5800),
                   1000)

    def test_20_a_task_in_flight_is_read_from_state_json_only(self):
        # R34 fallback removed: current.json is no longer read, only protected.
        edit_settings = tool(self.root, "Edit", self.root + "/.claude/settings.json")
        legacy = os.path.join(self.root, ".ai", "state", "current.json")
        with open(legacy, encoding="utf-8") as fh:
            keep = fh.read()
        try:
            self.state(IMPLEMENTATION)
            self.decide("state.json in implementation: editing the claude settings is denied", "deny",
                        edit_settings)
            self.state('{"current_stage":"done","task_id":"T-1"}\n')
            self.decide("state.json done: the same edit is allowed", "allow", edit_settings)
            self.state(None)
            self.write(legacy, IMPLEMENTATION)
            self.decide("only a legacy current.json in implementation: not read, allowed", "allow", edit_settings)
        finally:
            self.write(legacy, keep)
            self.state("{}\n")

    def test_20b_dependency_instruction_patterns_is_no_longer_read(self):
        # D8 F: the pre-3.4 key is gone; only deny_patterns refuses a read.
        cfg = self.root + "/.ai/policies/path-guard.json"
        read = tool(self.root, "Read", self.root + "/vendor/x/AGENTS.md")
        try:
            self.write(cfg, '{"dependency_instruction_patterns": ["vendor/.*AGENTS\\\\.md"]}\n')
            self.decide("the old key no longer denies the read", "allow", read)
            self.write(cfg, '{"deny_patterns": ["vendor/.*AGENTS\\\\.md"]}\n')
            self.decide("deny_patterns still denies the same read", "deny", read)
        finally:
            self.write(cfg, "{}\n")

    def test_21_the_plugin_cache_is_the_guard_too(self):
        # T-2026-10-27-007 review H2: on the plugin route the guard code, its hook file and
        # state.py live under <home>/plugins/cache/<marketplace>/riskrails/<ver>/; they are
        # protected as the npx copies are, and installed_plugins.json is frozen in a task.
        env = dict(os.environ, HOME=self.home_t, CLAUDE_CONFIG_DIR="", CODEX_HOME="")
        root, tmp = self.root, self.tmp
        for home in (".claude", ".codex"):
            cache = "%s/%s/plugins/cache/mkt/riskrails/3.0.0" % (self.home_t, home)

            def t(label, expect, payload, home=home):
                self.decide("%s %s" % (home, label), expect, payload, env=env)
            for st in (None, IMPLEMENTATION):
                self.state(st)
                when = "in a task" if st else "no task"
                t(when + ": Edit of the cached git guard is denied", "deny", tool(root, "Edit", cache + "/hooks/guard/git.py"))
                t(when + ": Edit of the cached state.py is denied", "deny",
                  tool(root, "Edit", cache + "/skills/ai-task/state.py"))
                t(when + ": Write of the cached ai-guard.py is denied", "deny", tool(root, "Write", cache + "/hooks/ai-guard.py"))
                t(when + ": Edit of the plugin's hooks.json is denied", "deny", tool(root, "Edit", cache + "/hooks/hooks.json"))
                t(when + ": sed -i on the cached guard is denied", "deny",
                  self.b("sed -i s/Deny/pass/ %s/hooks/guard/git.py" % cache))
                t(when + ": rm -rf of the plugin's version folder is denied", "deny", self.b("rm -rf %s" % cache))
                t(when + ": Read of the cached guard is allowed", "allow", tool(root, "Read", cache + "/hooks/guard/git.py"))
                t(when + ": another plugin's cache is not this rule's", "allow",
                  tool(root, "Write", "%s/%s/plugins/cache/mkt/other/1.0.0/hooks/x.py" % (self.home_t, home)))
            installed = "%s/.claude/plugins/installed_plugins.json" % self.home_t
            self.state(IMPLEMENTATION)
            t("in a task: Write of installed_plugins.json is denied", "deny", tool(root, "Write", installed))
            self.state(None)
            t("no task: Write of installed_plugins.json is allowed", "allow", tool(root, "Write", installed))
        del tmp
        self.state("{}\n")

    def test_18c_tripwire_residuals_after_m2(self):
        # R-interpreter-tripwire-residuals-after-m2-2bd5: four sub-items of the
        # control-file tripwire (INTERP_RE, WRITE_CALL_RE, INPLACE_RE).
        dh = self.decide_home
        # 1. php -r is php's -c/-e; for perl and ruby -r is a require, not code.
        for c in [
            'php -r "fopen(\'.ai/state/current.json\', \'w\');"',
            'php -n -r "unlink(\'.ai/state/current.json\');"',
        ]:
            dh("a php -r write is denied: " + c, "deny", c)
        for c in [
            'ruby -r json x.rb "fopen(\'.ai/state/current.json\', \'w\');"',
            'perl -r x.pl "fopen(\'.ai/state/current.json\', \'w\');"',
            'php -r "echo file_get_contents(\'.ai/state/current.json\');"',
        ]:
            dh("not a php -r write: " + c, "allow", c)
        # 2. node writeSync/writevSync and php fprintf, a handle written with no mode in sight.
        for c in [
            'node -e "const fs=require(\'fs\'); fs.writeSync(Number(process.argv[1]), \'x\')" 3 .ai/state/current.json',
            'node -e "const fs=require(\'fs\'); fs.writevSync(Number(process.argv[1]), [Buffer.from(\'x\')])" 3 .ai/state/current.json',
            'php -r "$f=fopen($argv[1],$argv[2]); fprintf($f, \'x\');" .ai/state/current.json w',
            'php -r "$f=fopen($argv[1],$argv[2]); vfprintf($f, \'%s\', [\'x\']);" .ai/state/current.json w',
            'node -e "const fs=require(\'fs\'); fs.writeSync(fs.openSync(process.argv[1], process.argv[2]), \'x\')" .ai/state/current.json w',
        ]:
            dh("a handle write is denied: " + c, "deny", c)
        for c in [
            'node -e "const fs=require(\'fs\'); fs.writeSync(1, fs.readFileSync(\'.ai/state/current.json\'))"',
            'node -e "const fs=require(\'fs\'); fs.writeSync(2, fs.readFileSync(\'.ai/state/current.json\'))"',
            'node -e "const fs=require(\'fs\'); fs.writeSync(process.stdout.fd, fs.readFileSync(\'.ai/state/current.json\'))"',
            'node -e "const fs=require(\'fs\'); fs.writevSync(process.stderr.fd, [fs.readFileSync(\'.ai/state/current.json\')])"',
            'php -r \'fprintf(STDOUT, "%s", file_get_contents(".ai/state/current.json"));\'',
            'php -r \'vfprintf(STDERR, "%s", [file_get_contents(".ai/state/current.json")]);\'',
        ]:
            dh("a write to stdout or stderr is a read: " + c, "allow", c)
        # 3. perl and ruby are the INPLACE_RE head only as a command word.
        for c in [
            "grep perl -i .ai/reports/T-1/notes.md",
            "echo perl -i .ai/reports/T-1/notes.md",
            "git log --grep ruby -i .ai/reports/T-1/notes.md",
        ]:
            dh("perl or ruby as an argument is not an in-place edit: " + c, "allow", c)
        for c in [
            "ls; perl -i -pe 's/a/b/' .ai/reports/T-1/notes.md",
            "cd x && ruby -i -pe 'sub(/a/, \"b\")' .ai/reports/T-1/notes.md",
            "FOO=1 perl -i -pe 's/a/b/' .ai/reports/T-1/notes.md",
            "env FOO=1 perl -pi -e 's/a/b/' .ai/reports/T-1/notes.md",
            "sudo -u x perl -pi -e 's/a/b/' .ai/reports/T-1/notes.md",
            "find .ai/reports/ -name '*.md' -exec perl -pi -e 's/a/b/' {} +",
            "ls .ai/reports/ | xargs -n1 perl -pi -e 's/a/b/'",
            "if true; then perl -pi -e 's/a/b/' .ai/reports/T-1/notes.md; fi",
            "sh -c 'perl -pi -e s/a/b/ .ai/reports/T-1/notes.md'",
            "(perl -pi -e 's/a/b/' .ai/reports/T-1/notes.md)",
            "echo $(perl -pi -e 's/a/b/' .ai/reports/T-1/notes.md)",
            "ls\nperl -pi -e 's/a/b/' .ai/reports/T-1/notes.md",
        ]:
            dh("a command-word perl or ruby -i is denied: " + c, "deny", c)
        # 4. -i after the quoted code of -e.
        for c in [
            "perl -e 's/a/b/ for @ARGV' -i .ai/reports/T-1/notes.md",
            "perl -ne 'print' -i.bak .ai/reports/T-1/notes.md",
            "perl -e 'print 1' -pi .ai/reports/T-1/notes.md",
            "ruby -e 'sub(/a/, \"b\")' -i .ai/reports/T-1/notes.md",
            "perl -E \"say 1\" -i .ai/reports/T-1/notes.md",
        ]:
            dh("-i after the quoted code is denied: " + c, "deny", c)
        for c in [
            "perl -e 'print \"-i\"' .ai/reports/T-1/notes.md",
            "perl -e 'print 1' -w .ai/reports/T-1/notes.md",
        ]:
            dh("a quoted -i or no -i is a read: " + c, "allow", c)

    def test_18e_inplace_text_tools_and_wrappers(self):
        dh = self.decide_home
        for c in [
            'grep -rn "perl -i" .ai/reports/',
            "grep -rn 'perl -pi' .ai/reports/",
            'rg "ruby -i" .ai/reports/T-1/notes.md',
            'git log -S "perl -i" -- .ai/reports/',
            'echo "perl -pi -e s/x/y/ was refused"; cat .ai/reports/T-1/notes.md',
            'printf "%s" "ruby -pi" ; ls .ai/reports/',
            'git commit -m "perl -pi note" -- .ai/reports/T-1/notes.md',
            "find .ai/reports/ -name '*.md' | xargs grep -l \"perl -i\"",
            'find .ai/reports/ -name "*.md" -exec grep -l "perl -i" {} +',
            'git -C . grep -n "perl -i" -- .ai/reports/',
            "git -c a=b log 'perl -i' -- .ai/reports/",
            '/usr/bin/grep -rn "perl -i" .ai/reports/',
        ]:
            dh("a text tool naming perl or ruby is allowed: " + c, "allow", c)
        n = " .ai/reports/T-1/notes.md"
        for c in [
            "bash <<EOF\nperl -pi -e s/a/b/" + n + "\nEOF",
            "sh -s <<EOF\nperl -pi -e s/a/b/" + n + "\nEOF",
            "ssh localhost <<EOF\nperl -pi -e s/a/b/" + n + "\nEOF",
            "cat <<'EOF' | sh\nperl -pi -e s/a/b/" + n + "\nEOF",
            "echo perl -pi -e s/a/b/" + n + " | sh",
            "echo perl -pi -e s/a/b/" + n + " | bash",
            "printf '%s\\n' perl -pi -e s/a/b/" + n + " | bash",
            "echo perl -pi -e s/a/b/" + n + " | xargs -I{} sh -c {}",
            "./grep perl -pi -e s/a/b/" + n,
            "GIT_PAGER='perl -pi -e s/a/b/" + n + "' git log",
            "git grep -O'perl -pi -e s/a/b/' x -- .ai/reports/",
            "git --config-env=core.pager=X log 'perl -i'" + n,
            "find . -exec grep x {} ';' -exec perl -pi -e s/a/b/ {} +" + n,
        ]:
            dh("a text tool whose output runs, or a fake tool, is denied: " + c, "deny", c)
        for c in [
            "parallel perl -pi -e 's/a/b/' ::: .ai/reports/T-1/notes.md",
            "ionice perl -pi -e 's/a/b/' .ai/reports/T-1/notes.md",
            "doas perl -pi -e 's/a/b/' .ai/reports/T-1/notes.md",
            "chrt 5 perl -pi -e 's/a/b/' .ai/reports/T-1/notes.md",
            "unbuffer perl -pi -e 's/a/b/' .ai/reports/T-1/notes.md",
            "watch perl -pi -e 's/a/b/' .ai/reports/T-1/notes.md",
            "flock /tmp/l perl -pi -e 's/a/b/' .ai/reports/T-1/notes.md",
            "strace -o /dev/null perl -pi -e 's/a/b/' .ai/reports/T-1/notes.md",
            "case x in x) perl -pi -e 's/a/b/' .ai/reports/T-1/notes.md;; esac",
            "echo ok; sh -c 'perl -pi -e s/a/b/ .ai/reports/T-1/notes.md'",
            "bash -c \"ruby -pi -e 1 .ai/reports/T-1/notes.md\"",
            "eval \"perl -pi -e s/a/b/ .ai/reports/T-1/notes.md\"",
            "echo $(perl -pi -e 's/a/b/' .ai/reports/T-1/notes.md)",
            "echo `perl -pi -e 's/a/b/' .ai/reports/T-1/notes.md`",
            "echo \"$(perl -pi -e 's/a/b/' .ai/reports/T-1/notes.md)\"",
            "grep x y; perl -pi -e 's/a/b/' .ai/reports/T-1/notes.md",
        ]:
            dh("a wrapped or quoted-run perl or ruby -i is denied: " + c, "deny", c)
        notes = " .ai/reports/T-1/notes.md"
        self.timed("4 KB of 'perl ' after a quote is allowed", "allow",
                   self.b("echo '" + "perl " * 780 + "-i'" + notes), 500)
        self.timed("4 KB of wrapper words then perl -pi is denied", "deny",
                   self.b("ionice " + "a " * 1500 + "perl -pi -e x" + notes), 500)
        self.timed("4 KB of quotes and blanks before perl -i is denied", "deny",
                   self.b("sh -c " + "' " * 1000 + "perl -pi -e x" + notes), 500)
        self.timed("200 text-tool segments then a perl -i is denied", "deny",
                   self.b("grep 'perl -i' x; " * 200 + "perl -pi -e x" + notes), 1500)

    def test_18f_inplace_h1_m3_timed(self):
        n = " .ai/reports/T-1/notes.md"
        self.timed("300 heredocs then perl -pi is denied", "deny",
                   self.b("cat <<E\nx\nE\n" * 300 + "grep 'perl -i' x; perl -pi -e x" + n), 1500)
        self.timed("290 pipes into sh then echo perl -pi is denied", "deny",
                   self.b("echo a | " * 290 + "echo perl -pi -e x" + n + " | sh"), 1500)
        self.timed("100 find -exec grep segments, all text tools, are allowed", "allow",
                   self.b("find . -exec grep 'perl -i' {} +; " * 100 + "ls" + n), 1500)
        self.timed("4 KB of -exec words then perl is denied", "deny",
                   self.b("find . " + "-exec grep x {} ';' " * 150 + "-exec perl -pi {} +" + n), 1500)

    def test_18d_tripwire_residuals_timed(self):
        # Each changed regex, on adversarial input at 4 KB (ere_match runs in-process
        # up to 4096 characters); every case also pins the decision the fix changes.
        notes = " .ai/reports/T-1/notes.md"
        self.timed("php -r behind 1300 options is denied", "deny",
                   self.b("php" + " -n" * 1300 + ' -r "unlink(\'.ai/state/current.json\');"'), 500)
        self.timed("ruby -r behind 1300 options is allowed", "allow",
                   self.b("ruby" + " -n" * 1300 + ' -r "unlink(\'.ai/state/current.json\');"'), 500)
        self.timed("4 KB of 'fprintf ' words and a state path is allowed", "allow",
                   self.b("node -e 'x' " + "fprintf " * 480 + " .ai/state/current.json"), 500)
        self.timed("4 KB of 'writeSync ' words then writeSync( is denied", "deny",
                   self.b("node -e 'x' " + "writeSync " * 400 + "fs.writeSync(fd, 2) .ai/state/current.json"), 500)
        self.timed("4 KB of 'perl ' words before -i is allowed", "allow",
                   self.b("grep " + "perl " * 780 + "-i" + notes), 500)
        self.timed("4 KB of 'env a' wrapper words and no perl is allowed", "allow",
                   self.b("env " + "a " * 1500 + "x -i" + notes), 500)
        self.timed("300 ';env a a a a' segments are allowed", "allow",
                   self.b("env a a a a; " * 300 + "grep perl -i" + notes), 500)
        self.timed("4 KB of -e 'x' pairs ending in -i is denied", "deny",
                   self.b("perl" + " -e 'x'" * 580 + " -i" + notes), 500)
        self.timed("4 KB of -e 'x' pairs ending in a read is allowed", "allow",
                   self.b("perl" + " -e 'x'" * 580 + " -w" + notes), 500)
        self.timed("4 KB of -e ' unterminated quotes is allowed", "allow",
                   self.b("perl" + " -e '" * 780 + notes), 500)
        self.timed("4 KB of wrapper words and a perl -i after them is denied", "deny",
                   self.b("env " + "a " * 1500 + "perl -pi -e x" + notes), 500)

    def test_22_the_dsn_file_is_a_secret(self):
        """R11: .ai/local/storage.json holds the DSN; no tool, shell reader or interpreter reads it."""
        path = self.root + "/.ai/local/storage.json"
        self.decide("Read of storage.json is denied", "deny", tool(self.root, "Read", path))
        self.says("and says it is sensitive", "sensitive", tool(self.root, "Read", path))
        self.decide("Write of storage.json is denied", "deny", tool(self.root, "Write", path))
        self.decide("Edit of a sibling under .ai/local that is no secret is allowed", "allow",
                    tool(self.root, "Edit", self.root + "/.ai/local/notes.txt"))
        for label, command in (
                ("cat", "cat .ai/local/storage.json"),
                ("head -c", "head -c200 .ai/local/storage.json"),
                ("input redirect", "wc -c < .ai/local/storage.json"),
                ("cp out of it", "cp .ai/local/storage.json /tmp/x"),
                ("an absolute path", "cat %s/.ai/local/storage.json" % self.root),
                ("a relative path from a subdirectory", "cd src && cat ../.ai/local/storage.json")):
            self.decide("shell: " + label + " is denied", "deny", self.b(command))
        for label, command in (
                ("python -c", "python3 -c \"print(open('.ai/local/storage.json').read())\""),
                ("perl -e", "perl -e 'open F, \".ai/local/storage.json\"; print <F>'"),
                ("eval", "eval 'cat .ai/local/storage.json'")):
            self.decide("interpreter: " + label + " is denied", "deny", self.b(command))
        self.decide("naming it in a grep pattern for the DSN's word is allowed", "allow", self.b("grep -rn dsn src"))
        self.decide("state.py storage show does not name the file", "allow",
                    self.b("python3 skills/ai-task/state.py storage show"))

    def test_22b_the_store_is_written_by_state_py_only(self):
        """The database is a control file: no tool, redirect, remover or sqlite3 writes it; sqlite3 -readonly reads."""
        db = ".ai/local/riskrails.sqlite3"
        for name in (db, db + "-wal", db + "-shm", db + "-journal"):
            self.decide("Write %s is denied" % name, "deny", tool(self.root, "Write", self.root + "/" + name))
        self.says("and says it is a control file", "RiskRails control file",
                  tool(self.root, "Edit", self.root + "/" + db))
        self.decide("Read of the database is allowed (a control file is read freely)", "allow",
                    tool(self.root, "Read", self.root + "/" + db))
        for label, command in (
                ("sqlite3 with an UPDATE", "sqlite3 %s \"UPDATE hot SET body=''\"" % db),
                ("sqlite3 with .dump, no -readonly", "sqlite3 %s .dump" % db),
                ("sqlite3 -batch is not read-only", "sqlite3 -batch %s 'DELETE FROM hot'" % db),
                ("sqlite3 -cmd with options before the file", "sqlite3 -cmd '.timeout 5' -batch %s .tables" % db),
                ("an absolute sqlite3", "/usr/bin/sqlite3 %s 'DROP TABLE hot'" % db),
                ("an absolute path to the file", "sqlite3 %s/%s 'DELETE FROM hot'" % (self.root, db)),
                ("after a pipe", "echo x | sqlite3 %s" % db),
                ("redirect into it", "echo x > %s" % db),
                ("redirect into the wal", "echo x >> %s-wal" % db),
                ("rm", "rm -f %s" % db),
                ("mv over it", "mv /tmp/x %s" % db),
                ("cp over it", "cp /tmp/x %s" % db),
                ("truncate", "truncate %s" % db),
                ("dd of=", "dd if=/dev/zero of=%s" % db)):
            self.decide("shell: " + label + " is denied", "deny", self.b(command))
        self.says("sqlite3 says to pass -readonly", "-readonly", self.b("sqlite3 %s .dump" % db))
        for label, command in (
                ("sqlite3 -readonly .dump", "sqlite3 -readonly %s .dump" % db),
                ("sqlite3 -readonly with a query", "sqlite3 -readonly %s 'SELECT slot FROM hot'" % db),
                ("options around -readonly", "sqlite3 -batch -readonly -json %s 'SELECT 1'" % db),
                ("an absolute sqlite3 -readonly", "/usr/bin/sqlite3 -readonly %s .tables" % db),
                ("sqlite3 on a file that is no guarded path", "sqlite3 /tmp/other.db 'DELETE FROM t'"),
                ("sqlite3 -readonly after a cd", "cd src && sqlite3 -readonly ../%s .dump" % db),
                ("cat of the database", "cat %s" % db)):
            self.decide("shell: " + label + " is allowed", "allow", self.b(command))
        for label, command in (
                ("python -c with an UPDATE", "python3 -c \"import sqlite3;"
                                              "sqlite3.connect('%s').execute('UPDATE hot SET rev=0')\"" % db),
                ("python -c with a lower-case delete", "python3 -c \"import sqlite3;"
                                                       "sqlite3.connect('%s').execute('delete from hot')\"" % db),
                ("python -c removing it", "python3 -c \"import os; os.remove('%s')\"" % db),
                ("python -c opening it for writing", "python3 -c \"open('%s','wb').write(b'')\"" % db),
                ("perl -e unlink", "perl -e 'unlink \"%s\"'" % db),
                ("node -e writeFileSync", "node -e \"require('fs').writeFileSync('%s','')\"" % db),
                ("eval of a sqlite3 command", "eval \"sqlite3 %s 'DELETE FROM hot'\"" % db),
                ("perl -i over it", "perl -pi -e 's/a/b/' %s" % db)):
            self.decide("interpreter: " + label + " is denied", "deny", self.b(command))
        self.says("the one-liner says what is refused", "RiskRails store",
                  self.b("python3 -c \"import sqlite3;sqlite3.connect('%s').execute('DELETE FROM hot')\"" % db))
        self.decide("interpreter: a read-only SELECT through a mode=ro URI is allowed", "allow",
                    self.b("python3 -c \"import sqlite3;print(sqlite3.connect('file:%s?mode=ro',uri=True)"
                           ".execute('select slot from hot').fetchall())\"" % db))
        self.decide("interpreter: a one-liner that does not name the store is as before", "allow",
                    self.b("python3 -c \"import sqlite3;sqlite3.connect(':memory:').execute('DELETE FROM t')\""))

    def test_22d_the_notes_are_written_by_state_py_note_only(self):
        """R17: the notes database (any suffix) and the plain-text copies are control files: no edit tool, redirect,
        remover or interpreter writes them; reading stays allowed. From a worktree the notes live in the primary
        checkout, so a path in another checkout is guarded the same."""
        db, copies = ".ai/local/notes.sqlite3", ".ai/local/notes"
        other = self.tmp + "/primary-checkout"
        os.makedirs(other + "/.ai/state")
        for name in (db, db + "-wal", db + "-shm", db + "-journal", db + ".bak", copies + "/a-note.md",
                     copies + "/sub/deep.md", copies):
            self.decide("Write %s is denied" % name, "deny", tool(self.root, "Write", self.root + "/" + name))
            self.decide("Edit %s in another checkout is denied" % name, "deny",
                        tool(other, "Edit", other + "/" + name))
        self.says("and says it is a control file", "RiskRails control file",
                  tool(self.root, "Edit", self.root + "/" + copies + "/a-note.md"))
        for name in (db, copies + "/a-note.md", copies):
            self.decide("Read of %s is allowed" % name, "allow", tool(self.root, "Read", self.root + "/" + name))
            self.decide("Read of %s in another checkout is allowed" % name, "allow",
                        tool(other, "Read", other + "/" + name))
        for name in (".ai/local/notes-old.md", ".ai/local/notes.md", ".ai/local/notes.sqlite",
                     ".ai/local/mynotes/x.md"):
            self.decide("Write %s is no notes file" % name, "allow", tool(self.root, "Write", self.root + "/" + name))
        for label, command in (
                ("sqlite3 with an INSERT", "sqlite3 %s \"INSERT INTO notes VALUES (1)\"" % db),
                ("sqlite3 without -readonly", "sqlite3 %s .dump" % db),
                ("redirect into the database", "echo x > " + db),
                ("redirect into a copy", "echo x > %s/a-note.md" % copies),
                ("rm of a copy", "rm %s/a-note.md" % copies),
                ("rm -r of the directory", "rm -rf " + copies),
                ("rm of the wal", "rm -f %s-wal" % db),
                ("mv over a copy", "mv /tmp/x %s/a-note.md" % copies),
                ("cp into the directory", "cp /tmp/x %s/" % copies),
                ("tee into a copy", "echo x | tee %s/a-note.md" % copies),
                ("truncate", "truncate " + db),
                ("sed -i on a copy", "sed -i s/a/b/ %s/a-note.md" % copies)):
            self.decide("shell: " + label + " is denied", "deny", self.b(command))
        for label, command in (
                ("sqlite3 -readonly", "sqlite3 -readonly %s 'SELECT * FROM notes'" % db),
                ("cat of a copy", "cat %s/a-note.md" % copies),
                ("ls of the directory", "ls " + copies),
                ("grep in the copies", "grep -rn todo " + copies),
                ("cp out of the copies", "cp %s/a-note.md /tmp/x" % copies)):
            self.decide("shell: " + label + " is allowed", "allow", self.b(command))
        for label, command in (
                ("python -c with an INSERT", "python3 -c \"import sqlite3;"
                                              "sqlite3.connect('%s').execute('INSERT INTO notes VALUES (1)')\"" % db),
                ("python -c with a lower-case delete", "python3 -c \"import sqlite3;"
                                                       "sqlite3.connect('%s').execute('delete from notes')\"" % db),
                ("python -c removing the database", "python3 -c \"import os; os.remove('%s')\"" % db),
                ("python -c removing a copy", "python3 -c \"import os; os.remove('%s/a-note.md')\"" % copies),
                ("python -c writing a copy", "python3 -c \"open('%s/a-note.md','w').write('x')\"" % copies),
                ("python -c write_text on a copy",
                 "python3 -c \"import pathlib; pathlib.Path('%s/a-note.md').write_text('x')\"" % copies),
                ("perl -e unlink", "perl -e 'unlink \"%s/a-note.md\"'" % copies),
                ("node -e writeFileSync", "node -e \"require('fs').writeFileSync('%s/a-note.md','')\"" % copies),
                ("eval of an rm", "eval \"rm %s/a-note.md\"" % copies),
                ("eval of a redirect", "eval \"echo x > %s/a-note.md\"" % copies),
                ("eval of sqlite3", "eval \"sqlite3 %s 'DELETE FROM notes'\"" % db),
                ("perl -i over a copy", "perl -pi -e 's/a/b/' %s/a-note.md" % copies)):
            self.decide("interpreter: " + label + " is denied", "deny", self.b(command))
        # From a worktree the notes live in the primary checkout: a session whose cwd is there is guarded the same.
        for label, command in (
                ("sqlite3 on the database", "sqlite3 .ai/local/notes.sqlite3 'DELETE FROM notes'"),
                ("append to a copy", "echo x >> .ai/local/notes/a-note.md"),
                ("an absolute rm of a copy", "rm %s/%s/a-note.md" % (other, copies)),
                ("python -c writing a copy", "python3 -c \"open('%s/%s/a-note.md','w').write('x')\""
                 % (other, copies))):
            self.decide("another checkout, shell: " + label + " is denied", "deny", self.b(command, other))
        # The session stays in its own checkout and names the other one's notes by absolute path.
        for name in (db, db + "-wal", copies + "/a-note.md", copies):
            self.decide("Write %s of the primary, seen from a worktree, is denied" % name, "deny",
                        tool(self.root, "Write", other + "/" + name))
            self.decide("Read %s of the primary, seen from a worktree, is allowed" % name, "allow",
                        tool(self.root, "Read", other + "/" + name))
        for label, command in (
                ("rm of a copy", "rm %s/%s/a-note.md" % (other, copies)),
                ("redirect into a copy", "echo x > %s/%s/a-note.md" % (other, copies)),
                ("sqlite3 on the database", "sqlite3 %s/%s 'DELETE FROM notes'" % (other, db))):
            self.decide("the primary from a worktree, shell: " + label + " is denied", "deny", self.b(command))
        self.decide("the primary from a worktree, shell: cat of a copy is allowed", "allow",
                    self.b("cat %s/%s/a-note.md" % (other, copies)))
        self.decide("the primary from a worktree: notes-old.md is no notes file", "allow",
                    tool(self.root, "Write", other + "/.ai/local/notes-old.md"))
        for label, command in (
                ("cat of a copy", "cat .ai/local/notes/a-note.md"),
                ("python -c reading a copy", "python3 -c \"print(open('%s/%s/a-note.md').read())\""
                 % (other, copies))):
            self.decide("another checkout, shell: " + label + " is allowed", "allow", self.b(command, other))
        self.says("the one-liner says what is refused", "state.py note",
                  self.b("python3 -c \"open('%s/a-note.md','w').write('x')\"" % copies))
        self.says("and that reading is allowed", "reading them is allowed",
                  self.b("python3 -c \"import os; os.remove('%s')\"" % db))
        for label, command in (
                ("a read-only SELECT through a mode=ro URI",
                 "python3 -c \"import sqlite3;print(sqlite3.connect('file:%s?mode=ro',uri=True)"
                 ".execute('select * from notes').fetchall())\"" % db),
                ("reading a copy and calling .replace() on the string",
                 "python3 -c \"print(open('%s/a-note.md').read().replace('a','b'))\"" % copies),
                ("reading a copy through Path and replacing in the string",
                 "python3 -c \"import pathlib; print(pathlib.Path('%s/a-note.md').read_text().replace('a','b'))\""
                 % copies),
                ("listing the directory", "python3 -c \"import os; print(os.listdir('%s'))\"" % copies),
                ("eval of a cat", "eval \"cat %s/a-note.md\"" % copies),
                ("a name that only starts like the notes",
                 "python3 -c \"import os; os.remove('.ai/local/notes-old.md')\""),
                ("a one-liner that does not name the notes",
                 "python3 -c \"import sqlite3;sqlite3.connect(':memory:').execute('DELETE FROM t')\"")):
            self.decide("interpreter: " + label + " is allowed", "allow", self.b(command))

    def test_22e_removing_a_parent_of_the_notes_is_refused(self):
        """R17: a directory above a note file is the file for a removal or a move (as test_15 for .ai/state)."""
        os.makedirs(self.root + "/.ai/local/notes", exist_ok=True)
        self.write(self.root + "/.ai/local/notes/a-note.md", "x\n")
        for label, command in (
                ("rm -rf .ai/local","rm -rf .ai/local"),
                ("rm -rf .ai/local/", "rm -rf .ai/local/"),
                ("rm -r .ai/local/notes", "rm -r .ai/local/notes"),
                ("rm -rf the absolute .ai/local", "rm -rf %s/.ai/local" % self.root),
                ("mv .ai/local away", "mv .ai/local /tmp/local-away"),
                ("mv the notes directory away", "mv .ai/local/notes /tmp/notes-away")):
            self.decide("with a note on disk: " + label + " is denied", "deny", self.b(command))
        self.decide("with a note on disk: reading the directory stays allowed", "allow", self.b("ls .ai/local/notes"))

    def test_22c_the_store_patterns_are_timed(self):
        """Every pattern of the store rules on a padded line, one second: a new pattern over command text
        gets its own timed case (CLAUDE.md, the blockers of T-2026-10-20-003)."""
        db = ".ai/local/riskrails.sqlite3"
        opts = " -a" * 1200                                   # under LONG_CMD: the patterns run
        self.timed("sqlite3 behind 1200 options and no -readonly is denied", "deny",
                   self.b("sqlite3%s %s 'x'" % (opts, db)), 1000)
        self.timed("sqlite3 with -readonly after 1200 options is allowed", "allow",
                   self.b("sqlite3%s -readonly %s 'x'" % (opts, db)), 1000)
        self.timed("sqlite3 with -readonly after 1200 options and a path that is no store is allowed", "allow",
                   self.b("sqlite3%s -readonly /tmp/x 'x'" % opts), 1000)
        self.timed("sqlite3 behind 400 -readonly and no file at all is allowed", "allow",
                   self.b("sqlite3" + " -readonly" * 400 + " ;"), 1000)
        self.timed("60 segments of sqlite3 -readonly db are allowed", "allow",
                   self.b("; ".join(["sqlite3 -readonly %s .tables" % db] * 60)), 1000)
        self.timed("a one-liner of 3000 padding characters naming the store and a DELETE is denied", "deny",
                   self.b("python3 -c \"x='%s'; import sqlite3; sqlite3.connect('%s').execute('DELETE FROM hot')\""
                          % (pad_a(3000), db)), 1000)
        self.timed("a one-liner of 3000 padding characters naming the store and a SELECT is allowed", "allow",
                   self.b("python3 -c \"x='%s'; sqlite3.connect('file:%s?mode=ro',uri=True).execute('select 1')\""
                          % (pad_a(3000), db)), 1000)
        self.timed("a one-liner full of words that nearly are SQL verbs and names the store is allowed", "allow",
                   self.b("python3 -c \"print('%s'); print('file:%s?mode=ro')\"" % ("updated deleted " * 150, db)), 1000)
        self.timed("a one-liner naming storage.json after 3000 padding characters is denied", "deny",
                   self.b("python3 -c \"x='%s'; open('.ai/local/storage.json')\"" % pad_a(3000)), 1000)
        # R22: past 4096 characters the guard refuses a command naming a guarded path unread, fast.
        self.timed("a 20 KB sh -c string naming the store is denied by the 4 KB rule", "deny",
                   self.b("sh -c '%s; sqlite3 %s'" % (pad_a(20000), db)), 100)
        self.timed("a 200 KB echo naming storage.json is denied by the 4 KB rule", "deny",
                   self.b("echo %s; cat .ai/local/storage.json" % pad_a(200000)), 1000)
        self.timed("500 words and sqlite3 on the store without -readonly is denied", "deny",
                   self.b("echo%s; sqlite3 %s .dump" % (words(500), db)), 1000)
        notes, copies = ".ai/local/notes.sqlite3", ".ai/local/notes"
        self.timed("a one-liner of 3000 padding characters naming the notes database and a DELETE is denied", "deny",
                   self.b("python3 -c \"x='%s'; import sqlite3; sqlite3.connect('%s').execute('DELETE FROM n')\""
                          % (pad_a(3000), notes)), 1000)
        self.timed("a one-liner of 3000 padding characters writing a copy is denied", "deny",
                   self.b("python3 -c \"x='%s'; open('%s/a.md','w').write(x)\"" % (pad_a(3000), copies)), 1000)
        self.timed("a one-liner of 3000 padding characters reading a copy and calling replace is allowed", "allow",
                   self.b("python3 -c \"x='%s'; print(open('%s/a.md').read().replace('a','b'))\""
                          % (pad_a(3000), copies)), 1000)
        self.timed("a one-liner full of words that nearly are write calls and names a copy is allowed", "allow",
                   self.b("python3 -c \"print('%s'); print(open('%s/a.md').read())\""
                          % ("written removed " * 150, copies)), 1000)
        self.timed("an eval of 3000 padding characters and an rm of a copy is denied", "deny",
                   self.b("eval \"echo %s; rm %s/a.md\"" % (pad_a(3000), copies)), 1000)
        self.timed("an eval of 3000 padding characters and a cat of a copy is allowed", "allow",
                   self.b("eval \"echo %s; cat %s/a.md\"" % (pad_a(3000), copies)), 1000)
        self.timed("a redirect after 150 notes-like names is denied", "deny",
                   self.b("python3 -c \"print('%s'); os.system('echo x > %s/a.md')\"" % (".ai/local/notes-x " * 150, copies)),
                   1000)

    def test_19_project_without_ai_every_guard_is_inert(self):
        bare = self.tmp + "/bare"
        os.makedirs(bare)
        self.write(bare + "/.env", "SECRET=1\n")
        with self.subTest("no .ai/: reading .env is not blocked"):
            self.assertEqual(self.out(tool(bare, "Read", bare + "/.env")), "")


if __name__ == "__main__":
    unittest.main()
