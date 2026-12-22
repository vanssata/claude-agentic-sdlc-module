#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
ai-scope-guard: fixtures plus the stage/state properties that must disarm it.
"""
import importlib.util
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from string import Template

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from guard_harness import (FIXTURES, HookAsserts, decision, guard, codex_fixtures, fixtures,  # noqa: E402  pylint: disable=wrong-import-position
                           run)

TWIN_OF = "test-ai-scope-guard.sh"

GUARD = guard("scope")  # the shim hooks/ai-scope-guard.sh ran exactly this until 3.5


def edit(cwd, path):
    return {"hook_event_name": "PreToolUse", "tool_name": "Edit", "cwd": cwd, "tool_input": {"file_path": path}}


class TestAiScopeGuard(HookAsserts, unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = os.path.join(self.tmp, "project")
        os.makedirs(os.path.join(self.root, ".ai", "state"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def put_state(self, state, name="state.json"):
        with open(os.path.join(self.root, ".ai", "state", name), "w", encoding="utf-8") as fh:
            json.dump(state, fh)

    def write_state(self, stage, step="1", name="state.json"):
        self.put_state({
            "task_id": "T-2026-09-09-001",
            "goal": "add a fee to the payment gateway",
            "workflow": "feature",
            "risk_tier": "T4",
            "current_stage": stage,
            "approved_plan": {
                "ref": ".ai/reports/T-2026-09-09-001/implementation-plan.md",
                "current_step_id": step,
                "steps": [
                    {"step_id": "1",
                     "description": "add the fee calculation",
                     "allowed_files": ["src/Payment/*.php", "tests/Payment/*.php"],
                     "forbidden_files": ["src/Payment/LegacyGateway.php"],
                     "forbidden_reason": "legacy gateway behaviour is frozen for this task",
                     "status": "in_progress",
                     "required_tests": ["tests/Payment/GatewayTest.php"]},
                ],
            },
        }, name)

    def out(self, payload):
        return run(GUARD, payload)[1]

    def test_stage_implementation(self):
        self.write_state("implementation", "1")
        self.assertFixtures(GUARD, fixtures(os.path.join(FIXTURES, "scope-guard"), self.root))

    def owned(self, path="src/Payment/Fee.php"):
        self.write_state("implementation")
        state = json.loads(Path(self.root, ".ai/state/state.json").read_text(encoding="utf-8"))
        self.put_state(dict(state, owner_session={"runtime": "codex", "id": "owner", "since": "t"}))
        return dict(edit(self.root, self.root + "/" + path), session_id="other", turn_id="turn")

    def test_other_session_repo_write_refused(self):
        call = self.owned()
        self.assertIn("another session", self.out(call))
        self.assertEqual(decision(self.out(dict(call, session_id="owner"))), "allow")
        del call["turn_id"]
        self.assertIn("another session", self.out(dict(call, prompt_id="p", session_id="owner")))
        self.assertIn("explicitly forbidden", self.out(self.owned("src/Payment/LegacyGateway.php")))
        self.policy()
        Path(self.root, ".ai/policies/scope.json").write_text('{"session_binding":"off"}', encoding="utf-8")
        self.assertEqual(decision(self.out(call)), "allow")
        self.assertEqual(decision(self.out(self.owned("outside"))), "deny")

    def test_other_session_scratch_passes(self):
        call = self.owned()
        call["tool_input"]["file_path"] = self.tmp + "/note"
        self.assertEqual(decision(self.out(call)), "allow")
        call["tool_name"] = "MultiEdit"
        call["tool_input"]["edits"] = [{"file_path": "src/Payment/Fee.php"}]
        self.assertIn("another session", self.out(call))

    def test_unknown_session_is_todays_check(self):
        for sid in (None, "", 42, "unknown"):
            self.assertEqual(decision(self.out(dict(self.owned(), session_id=sid))), "allow")
            self.assertEqual(decision(self.out(dict(self.owned("outside"), session_id=sid))), "deny")
        call = self.owned()
        state = json.loads(Path(self.root, ".ai/state/state.json").read_text(encoding="utf-8"))
        self.put_state(dict(state, owner_runtime="claude", handoff={"pending_to": "claude"}))
        self.assertEqual(decision(self.out(dict(call, prompt_id="p"))), "allow")
        state["owner_session"]["id"] = None
        self.put_state(state)
        self.assertEqual(decision(self.out(call)), "allow")

    def test_scope_amend_text(self):
        self.write_state("implementation")
        rel = "src/Иван's $file; echo.php"
        out = self.out(edit(self.root, self.root + "/" + rel))
        self.assertEqual(decision(out), "deny")
        reason = json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertEqual(shlex.split(reason.split("To add it: ")[-1]),
                         ["state.py", "start", "--amend", "--files", "+" + rel, "--why", "<why>"])
        for path in ("src/Payment/LegacyGateway.php", "src/a,b", "src/*.py", "src/x\ny"):
            out = self.out(edit(self.root, self.root + "/" + path))
            self.assertEqual(decision(out), "deny")
            self.assertNotIn("--amend", out)

    def policy(self, **scratch):
        path = Path(self.root, ".ai/policies/scope.json")
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps({"scratch": scratch}), encoding="utf-8")

    def git(self, *args):
        subprocess.run(["git", "-C", self.root, *args], check=True, capture_output=True)

    def test_scratch_checkout_at_filesystem_root(self):
        # Simulate /.ai without requiring a root-mounted test checkout.
        probe = """from guard import scope
scope.find_ai_root = lambda *_: '/'
scope.is_file = lambda *_: True
scope.read_state = lambda *_: ('1', 'task', 'src/a', '', '', {})
scope.scratch_policy = lambda *_: (True, [], True)
from types import SimpleNamespace
p = SimpleNamespace(tool='Write', cwd='/', agent_id='', is_antigravity=False,
                    target_paths=lambda: ['/tmp/outside'])
try:
    scope.check(SimpleNamespace(payload=p, pwd='/', loc=SimpleNamespace(utf8=True)))
except scope.Deny:
    print('denied')
"""
        result = subprocess.check_output([sys.executable, "-S", "-c", probe],
                                         cwd=os.path.dirname(GUARD[3]), text=True)
        self.assertEqual(result.strip(), "denied")

    def test_scratch_inaccessible_policy(self):
        self.write_state("implementation")
        # A non-directory ancestor yields ENOTDIR even for privileged test users.
        path = Path(self.root, ".ai/policies")
        path.touch()
        call = edit(self.root, self.tmp + "/note")
        self.assertEqual(decision(self.out(call)), "deny")
        path.unlink()
        (path / "scope.json").mkdir(parents=True)
        self.assertEqual(decision(self.out(call)), "deny")

    def test_scratch_tmp_passes(self):
        self.write_state("implementation")
        for name in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
            key = "notebook_path" if name == "NotebookEdit" else "file_path"
            for path, want in ((self.tmp + "/note", "allow"), (self.root + "/note", "deny"),
                               ("/var/tmp/note", "allow")):
                with self.subTest(name=name, path=path):
                    call = dict(edit(self.root, path), tool_name=name, tool_input={key: path})
                    self.assertEqual(decision(self.out(call)), want)
        payload = dict(edit(self.root, self.tmp + "/note"), tool_name="MultiEdit")
        payload["tool_input"]["edits"] = [{"file_path": "src/other"}]
        self.assertIn("src/other is outside", self.out(payload))
        custom = edit(self.root, "/custom-temp/note")
        env = dict(os.environ, TMPDIR="/custom-temp")
        self.assertEqual(decision(run(GUARD, custom, env=env)[1]), "allow")
        self.assertEqual(decision(run(GUARD, edit(self.root, "/custom-temp2/note"), env=env)[1]), "deny")

    def test_scratch_symlink_into_repo_refused(self):
        self.write_state("implementation")
        Path(self.tmp, "link").symlink_to(self.root)
        Path(self.tmp, "leaf").symlink_to(Path(self.root, ".ai/state/state.json"))
        for path in ("link/note", "leaf", "link/../project/note"):
            for name in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
                call = dict(edit(self.root, self.tmp + "/" + path), tool_name=name)
                self.assertEqual(decision(self.out(call)), "deny", (name, path))

    def test_scratch_project_dir_needs_ignore(self):
        self.write_state("implementation")
        self.git("init", "-q")
        directory = Path(self.root, ".ai/local/scratch")
        directory.mkdir(parents=True)
        tracked = directory / "tracked"
        tracked.touch()
        self.git("add", "-f", str(tracked))
        note = edit(self.root, ".ai/local/scratch/note")
        self.assertEqual(decision(self.out(note)), "deny")
        Path(self.root, ".gitignore").write_text(".ai/local/\nnotes/\n", encoding="utf-8")
        self.assertEqual(decision(self.out(note)), "allow")
        self.assertEqual(decision(run(guard("paths"), note)[1]), "allow")
        self.assertEqual(decision(self.out(edit(self.root, "./.ai/local/scratch/note"))), "allow")
        (directory / "outside").symlink_to(self.tmp)
        (directory / "alias").symlink_to(tracked)
        for rel in ("tracked", "alias", "outside/note", "../other"):
            self.assertEqual(decision(self.out(edit(self.root, str(directory / rel)))), "deny", rel)
        self.assertEqual(decision(self.out(edit(self.root, ".ai/local/scratchpad/x"))), "deny")
        self.policy(project_dirs=["notes/"])
        self.assertEqual(decision(self.out(note)), "deny")
        self.assertEqual(decision(self.out(edit(self.root, "notes/new"))), "allow")
        Path(self.root, "notes").symlink_to(directory)
        self.assertEqual(decision(self.out(edit(self.root, "notes/new"))), "deny")

    def test_scratch_live_list_refused(self):
        self.write_state("implementation")
        self.git("init", "-q")
        Path(self.root, ".gitignore").write_text("*\n", encoding="utf-8")
        live = [".git", ".ai", ".claude", ".codex", ".agents", "vendor", "node_modules"]
        self.policy(project_dirs=live + [".ai/local", "notes"])
        for rel in live + [".ai/local", "notes/node_modules"]:
            self.assertEqual(decision(self.out(edit(self.root, rel + "/file"))), "deny", rel)

    def test_scratch_forbidden_wins(self):
        self.write_state("implementation")
        path = Path(self.root, ".ai/state/state.json")
        state = json.loads(path.read_text(encoding="utf-8"))
        state["approved_plan"]["steps"][0]["forbidden_files"] = [self.tmp + "/*.py"]
        self.put_state(state)
        self.assertIn("explicitly forbidden", self.out(edit(self.root, self.tmp + "/a.py")))
        self.assertEqual(decision(run(guard("paths"), edit(self.root, self.tmp + "/.env"))[1]), "deny")

    def test_scratch_git_timeout_fails_closed(self):
        self.write_state("implementation")
        call = edit(self.root, ".ai/local/scratch/x")
        fake = Path(self.tmp, "git")
        env = dict(os.environ, PATH=self.tmp)
        Path(self.tmp, "python3").symlink_to(sys.executable)
        for script in (None, "exit 128", "/bin/sleep 3; exit 0", "exit 0"):
            if script:
                fake.write_text("#!/bin/sh\n" + script + "\n", encoding="utf-8")
                fake.chmod(0o700)
            want = "allow" if script == "exit 0" else "deny"
            self.assertEqual(decision(run(GUARD, call, env=env)[1]), want, script)

    def test_scratch_git_deadline_is_shared_by_multi_edit(self):
        self.write_state("implementation")
        fake = Path(self.tmp, "git")
        fake.write_text("#!/bin/sh\nexec /bin/sleep 1.2\n", encoding="utf-8")
        fake.chmod(0o700)
        env = dict(os.environ, PATH=self.tmp + os.pathsep + os.environ["PATH"])
        call = dict(edit(self.root, ".ai/local/scratch/a"), tool_name="MultiEdit")
        call["tool_input"]["edits"] = [{"file_path": ".ai/local/scratch/b"}]
        start = time.monotonic()
        self.assertEqual(decision(run(GUARD, call, env=env)[1]), "deny")
        self.assertLess(time.monotonic() - start, 5)

    def test_wp0_write_outside_project_is_out_of_scope(self):
        self.policy(temp=False)
        self.write_state("implementation")
        path = os.path.join(self.tmp, "scratch.py")
        payload = dict(edit(self.root, path), tool_name="Write", session_id="wp0-scope")
        out = self.out(payload)
        self.assertEqual(decision(out), "deny")
        self.assertIn("SCOPE_CHANGE_REQUIRED", out)
        self.assertIn(path + " is outside the approved scope", out)

    def test_codex_apply_patch_payloads(self):
        self.write_state("implementation", "1")
        self.assertFixtures(GUARD, codex_fixtures("scope", self.root))
        out_of_scope = next(p for label, _, p in codex_fixtures("scope", self.root)
                            if label.startswith("21-scope-apply-patch-out-of-scope.json"))
        with self.subTest("an out-of-scope patch is refused with the SCOPE_CHANGE_REQUIRED signal"):
            self.assertIn("SCOPE_CHANGE_REQUIRED", self.out(out_of_scope))
        self.assertFailsOpen(GUARD, "a malformed Codex payload fails open", "{ not json")

    def test_disarmed_states(self):
        payload = edit(self.root, self.root + "/src/Order/OrderProcessor.php")
        self.write_state("plan", "1")
        self.assertEqual(self.out(payload), "", "stage=plan: out-of-scope edit is not blocked")
        self.write_state("implementation", "")
        self.assertEqual(self.out(payload), "", "no current_step_id: not blocked")
        self.write_state("implementation", "99")
        self.assertEqual(self.out(payload), "", "unknown step id: fails open")
        os.remove(os.path.join(self.root, ".ai", "state", "state.json"))
        self.assertEqual(self.out(payload), "", "no state file: not blocked")
        bare = os.path.join(self.tmp, "bare")
        os.makedirs(os.path.join(bare, "src"))
        self.assertEqual(self.out(edit(bare, bare + "/src/x.php")), "", "no .ai/: not blocked")
        # The deny message must carry the literal signal the manager parses for.
        self.write_state("implementation", "1")
        self.assertIn("SCOPE_CHANGE_REQUIRED", self.out(payload),
                      "deny message contains the SCOPE_CHANGE_REQUIRED signal")

    def test_only_state_json_arms_the_guard(self):
        # The R34 fallback is gone: a legacy current.json is not read.
        payload = edit(self.root, self.root + "/src/Order/OrderProcessor.php")
        self.write_state("implementation", "1")
        self.assertIn("SCOPE_CHANGE_REQUIRED", self.out(payload), "state.json arms the guard")
        os.remove(os.path.join(self.root, ".ai", "state", "state.json"))
        self.write_state("implementation", "1", name="current.json")
        self.assertEqual(self.out(payload), "", "a legacy current.json alone is not read")

    def test_a_step_id_used_twice(self):
        # Every step carrying the current id contributes — not just the first one
        # found. A plan should never reissue a step id, but when it does (an
        # amendment that reuses one, a bug in state.py) the rules of all of them
        # apply. The case that matters: an unrestricted first duplicate must not
        # cancel what a later one forbids, because a guard with empty lists allows
        # everything.
        def dup_state(first):
            self.put_state({"task_id": "T-1", "current_stage": "implementation", "approved_plan": {
                "current_step_id": "1", "steps": [
                    {"step_id": "1", "allowed_files": first, "forbidden_files": [],
                     "forbidden_reason": "first reason"},
                    {"step_id": "1", "allowed_files": ["tests/x.php"], "forbidden_files": ["src/secret.php"],
                     "forbidden_reason": "second reason"}]}})

        def edit_of(rel):
            return self.out(edit(self.root, self.root + "/" + rel))
        for first in (["src/a.php"], []):
            dup_state(first)
            label = json.dumps(first, separators=(",", ":"))
            with self.subTest(Template("first step allowed_files=$first: the second step's forbidden_files still bite")
                              .substitute(first=label)):
                self.assertIn("explicitly forbidden", edit_of("src/secret.php"))
            with self.subTest(Template("first step allowed_files=$first: the second step's allowed_files count too")
                              .substitute(first=label)):
                self.assertEqual(edit_of("tests/x.php"), "")
        dup_state(["src/a.php"])
        self.assertEqual(edit_of("src/a.php"), "", "the first step's allowed_files count as well")
        self.assertIn("SCOPE_CHANGE_REQUIRED", edit_of("src/nowhere.php"), "a file in neither step is still out of scope")


def _store():
    """skills/ai-task/rr_store.py, loaded by path as a hook loads it."""
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "skills", "ai-task", "rr_store.py")
    spec = importlib.util.spec_from_file_location("rr_store", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestPerStepScope(unittest.TestCase):
    """WP2: a subagent bound to a step (.ai/state/agent-<id>.json) edits only that step's files."""

    TASK = "T-2026-12-17-001"

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.root = os.path.join(self.tmp, "project")
        os.makedirs(os.path.join(self.root, ".ai", "state"))
        self.state = self.make_state()
        self.put(self.state)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make_state(self, s1=None, s2=None):
        every = ["src/a.php", "src/b.php", "src/c.php", "tests/ta.php"]
        return {
            "task_id": self.TASK, "current_stage": "implementation",
            "approved_plan": {"current_step_id": "task", "steps": [
                {"step_id": "task", "allowed_files": every, "forbidden_files": [], "forbidden_reason": "r"}]},
            "steps": [
                s1 or {"id": "s1", "files": ["src/a.php"], "tests": ["tests/ta.php"], "status": "in_progress",
                       "started_at": "t"},
                s2 or {"id": "s2", "files": ["src/b.php"], "tests": [], "status": "pending", "started_at": None}]}

    def put(self, state):
        with open(os.path.join(self.root, ".ai", "state", "state.json"), "w", encoding="utf-8") as fh:
            json.dump(state, fh)

    def bind(self, agent="ag1", task=None, step="s1", raw=None):
        path = os.path.join(self.root, ".ai", "state", "agent-%s.json" % agent)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(raw if raw is not None else json.dumps({"task_id": task or self.TASK, "step_id": step}))

    def go(self, rel, agent="ag1"):
        payload = edit(self.root, self.root + "/" + rel)
        if agent is not None:
            payload["agent_id"] = agent
        out = run(GUARD, payload)[1]
        return decision(out), out

    def assertDenied(self, rel, *needles, agent="ag1"):
        dec, out = self.go(rel, agent)
        self.assertEqual(dec, "deny", out)
        self.assertIn("SCOPE_CHANGE_REQUIRED", out)
        for needle in needles:
            self.assertIn(needle, out)
        return out

    def test_pin_descendants_are_forbidden_for_task_and_step(self):
        self.bind()
        self.state["approved_plan"]["steps"][0]["forbidden_files"] = ["tests/ta.php/*"]
        self.put(self.state)
        for agent in ("ag1", None):
            self.assertEqual(self.go("tests/ta.php", agent)[0], "allow")
            self.assertEqual(self.go("tests/ta.php/unrelated", agent)[0], "deny")

    def test_bound_scope_amend_text(self):
        self.put(self.make_state())
        self.bind()
        rel = "src/it's new.php"
        out = self.assertDenied(rel)
        reason = json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"]
        self.assertEqual(shlex.split(reason.split("To add it: ")[-1]),
                         ["state.py", "start", "--amend", "--step", "s1", "--files", "+" + rel, "--why", "<why>"])
        self.assertNotIn("--amend", self.assertDenied("src/b.php"))

    def test_subagent_of_owner(self):
        self.bind()
        self.put(dict(self.state, owner_session={"runtime": "claude", "id": "parent", "since": "t"}))
        call = dict(edit(self.root, self.root + "/src/a.php"), agent_id="ag1", prompt_id="p")
        for payload in (call, dict(call, session_id="parent")):
            self.assertEqual(decision(run(GUARD, payload)[1]), "allow")
            other = dict(payload, tool_input={"file_path": self.root + "/src/b.php"})
            self.assertIn("another step", run(GUARD, other)[1])
        self.assertIn("another session", run(GUARD, dict(call, session_id="foreign"))[1])
        scratch = dict(call, agent_id="unbound", session_id="foreign", tool_input={"file_path": self.tmp + "/note"})
        self.assertEqual(decision(run(GUARD, scratch)[1]), "allow")

    def test_bound_step_scratch(self):
        self.bind()
        call = dict(edit(self.root, self.tmp + "/a.py"), agent_id="ag1")
        self.assertEqual(decision(run(GUARD, call)[1]), "allow")
        self.state["approved_plan"]["steps"][0]["forbidden_files"] = [self.tmp + "/*"]
        self.put(self.state)
        self.assertIn("explicitly forbidden", run(GUARD, call)[1])

    def test_bound_agent_edits_its_step_only(self):
        self.bind()
        self.assertEqual(self.go("src/a.php")[0], "allow")
        self.assertEqual(self.go("tests/ta.php")[0], "allow")
        self.assertDenied("src/b.php", "owned by another step (s2)")
        out = self.assertDenied("src/c.php", "outside step s1", "  - src/a.php")
        self.assertNotIn("src/b.php", out)

    def test_step_without_files_denies_every_edit(self):
        self.put(self.make_state(s1={"id": "s1", "files": [], "tests": [], "status": "in_progress", "started_at": "t"}))
        self.bind()
        self.assertDenied("src/a.php", "this step names no files")
        self.assertDenied("src/b.php", "owned by another step (s2)")

    def test_unbound_agent_is_refused_with_the_spawn_form(self):
        self.assertDenied("src/a.php", "RR-STEP:", "rr_step_", "agent-ag1.json", "s1")

    def test_bad_bindings_are_refused(self):
        self.put(self.make_state(s2={"id": "s2", "files": ["src/b.php"], "tests": [], "status": "done",
                                     "started_at": "t"}))
        for label, kwargs in (("other task", {"task": "T-other"}), ("unknown step", {"step": "zz"}),
                              ("done step", {"step": "s2"}), ("not json", {"raw": "{nope"}),
                              ("not an object", {"raw": "[1]"})):
            with self.subTest(label):
                self.bind(**kwargs)
                self.assertDenied("src/a.php", "RR-STEP:")

    def test_non_ascii_names_decide_like_ascii_ones(self):
        every = ["src/Привет.php", "src/é.php", "src/Файл.php", "src/z.php"]
        state = self.make_state(
            s1={"id": "s1", "files": ["src/Привет.php", "src/é.php"], "tests": [], "status": "in_progress",
                "started_at": "t"},
            s2={"id": "s2", "files": ["src/Файл.php"], "tests": [], "status": "pending", "started_at": None})
        state["approved_plan"]["steps"][0]["allowed_files"] = every
        self.put(state)
        self.bind()
        with self.subTest("a Cyrillic step file is allowed to its owner"):
            self.assertEqual(self.go("src/Привет.php")[0], "allow")
        with self.subTest("an accented step file is allowed to its owner"):
            self.assertEqual(self.go("src/é.php")[0], "allow")
        with self.subTest("a file outside the step is denied, not allowed by a failed deny encoding"):
            out = self.assertDenied("src/z.php", "outside step s1")
            self.assertIn("src/Привет.php", json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"])
        with self.subTest("another step's Cyrillic file names its owner"):
            self.assertDenied("src/Файл.php", "owned by another step (s2)")

    def test_a_rejected_agent_id_is_refused_and_never_a_path(self):
        before = sorted(os.listdir(self.tmp))
        for agent in ("агент", "a" * 65, "../x", "a/b", "a b"):
            with self.subTest(agent):
                if agent.isalnum() and agent.isascii():
                    self.bind(agent=agent)          # a valid binding at an id the pattern rejects is not read
                self.assertDenied("src/a.php", "RR-STEP:", agent=agent)
        self.assertEqual(sorted(os.listdir(self.tmp)), before)

    def test_the_agent_id_pattern_is_the_binders(self):
        hooks = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "hooks", "guard")

        def pattern(name, var):
            with open(os.path.join(hooks, name), encoding="utf-8") as fh:
                line = next(ln for ln in fh if ln.startswith(var + " = re.compile("))
            return line.split("re.compile(", 1)[1].split(")", 1)[0]

        self.assertEqual(pattern("scope.py", "_AGENT_ID"), pattern("step_bind.py", "AGENT_ID"))

    def test_unchanged_without_a_binding_scope(self):
        self.assertEqual(self.go("src/c.php", agent=None)[0], "allow", "no agent_id: task-wide list")
        self.assertDenied("src/z.php", agent=None)
        state = self.make_state(s1={"id": "s1", "files": ["src/a.php"], "status": "pending", "started_at": None})
        self.put(state)
        self.assertEqual(self.go("src/c.php")[0], "allow", "no dispatched step: legacy result")
        self.assertDenied("src/z.php")
        del state["steps"]
        self.put(state)
        self.assertEqual(self.go("src/c.php")[0], "allow", "no steps: legacy result")
        state["steps"] = "junk"
        self.put(state)
        self.assertEqual(self.go("src/c.php")[0], "allow", "junk steps: legacy result")

    def test_database_mode_gives_the_same_decisions(self):
        os.remove(os.path.join(self.root, ".ai", "state", "state.json"))
        store = _store()
        con = store.connect(self.root, "state")
        try:
            store.hot_put(con, "state", json.dumps(self.state) + "\n", task_id=self.TASK, step_id="task")
        finally:
            con.close()
        self.assertDenied("src/a.php", "RR-STEP:")
        self.bind()
        self.assertEqual(self.go("src/a.php")[0], "allow")
        self.assertDenied("src/b.php", "owned by another step (s2)")
        self.assertDenied("src/c.php", "outside step s1")
        self.assertEqual(self.go("src/c.php", agent=None)[0], "allow")


if __name__ == "__main__":
    unittest.main()
