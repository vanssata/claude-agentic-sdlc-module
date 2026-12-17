#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
ai-scope-guard: fixtures plus the stage/state properties that must disarm it.
"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest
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
