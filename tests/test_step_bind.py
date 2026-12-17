#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
hooks/guard/step_bind.py through the real gate: a worker is bound to its step when it starts, and gets the step's brief.

Each test runs the hook as a subprocess from a scratch copy of the gate and its guard/ package (one home per
runtime), in a scratch project whose task has the steps s1 (dispatched), s2 (pending) and s3 (done). The
state.py beside the hook is a stub: `worker-brief` prints a fixed text (or fails, per STUB_MODE) and every
other call is appended to the journal file.
"""
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from guard_harness import PLUGIN  # noqa: E402  pylint: disable=wrong-import-position

SRC_GUARD = os.path.join(PLUGIN, "hooks", "guard")
BRIEF = "BRIEF OF THE STEP"
STUB = ("import os, sys, time\n"
        "mode = os.environ.get('STUB_MODE', 'ok')\n"
        "if 'worker-brief' in sys.argv:\n"
        "    if mode == 'fail':\n"
        "        sys.stderr.write('boom')\n"
        "        sys.exit(1)\n"
        "    if mode == 'slow':\n"
        "        time.sleep(30)\n"
        "    print('' if mode == 'empty' else '%s ' + sys.argv[sys.argv.index('--step') + 1], end='')\n"
        "else:\n"
        "    with open(os.environ['STUB_JOURNAL'], 'a', encoding='utf-8') as fh:\n"
        "        fh.write(' '.join(sys.argv[1:]) + '\\n')\n") % BRIEF
STEPS = [{"id": "s1", "status": "in_progress", "started_at": "t"}, {"id": "s2", "status": "pending"},
         {"id": "s3", "status": "done", "started_at": "t"}]


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def hso(out):
    try:
        return json.loads(out).get("hookSpecificOutput") or {}
    except (ValueError, AttributeError):
        return {}


class StepBindCase(unittest.TestCase):
    """One scratch home per runtime and one project, rebuilt for every test."""

    def setUp(self):
        self.tmp = tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(("AI_RUNTIME_GATE", "STUB_")) and k not in (
                        "CLAUDE_CONFIG_DIR", "CODEX_HOME", "CLAUDE_CODE_SESSION_ATTENDED", "AI_UNATTENDED")}
        self.env.update(HOME=tmp + "/home", STUB_JOURNAL=tmp + "/journal")
        self.gates = {}
        for runtime in ("claude", "codex"):
            base = "%s/home/.%s" % (tmp, runtime)
            os.makedirs(base + "/hooks")
            for name in ("runtime-gate.py", "notes_context.py"):
                shutil.copy(os.path.join(PLUGIN, "hooks", name), base + "/hooks/" + name)
            shutil.copytree(SRC_GUARD, base + "/hooks/guard", ignore=shutil.ignore_patterns("__pycache__"))
            for name in ("note_home.py", "rr_store.py"):
                os.makedirs(base + "/skills/ai-task", exist_ok=True)
                shutil.copy(os.path.join(PLUGIN, "skills", "ai-task", name), base + "/skills/ai-task/" + name)
            write(base + "/skills/ai-task/state.py", STUB)
            self.gates[runtime] = base + "/hooks/runtime-gate.py"
        self.proj = tmp + "/proj"
        self.state = self.proj + "/.ai/state"
        self.put_state(STEPS)

    def put_state(self, steps, task="T-1"):
        write(self.state + "/state.json", json.dumps({"task_id": task, "steps": steps}))

    def run_gate(self, runtime, payload, **env):
        proc = subprocess.run([sys.executable, self.gates[runtime]], input=json.dumps(payload), capture_output=True,
                              text=True, env=dict(self.env, **env), check=False)
        self.assertEqual((proc.returncode, proc.stderr), (0, ""))
        return proc.stdout

    def spawn(self, runtime="claude", step="s1", agent=None, extra=None, **env):
        """PreToolUse of a spawn that names `step` (None: names none); the hook's stdout."""
        if runtime == "claude":
            tool_input = {"prompt": ("RR-STEP: %s\nthe goal" % step) if step else "the goal"}
            if agent:
                tool_input["subagent_type"] = agent
            payload = {"tool_name": "Agent"}
        else:
            tool_input = {"message": "m"}
            if step:
                tool_input["task_name"] = "rr_step_" + step
            if agent:
                tool_input["agent_type"] = agent
            payload = {"tool_name": "collaborationspawn_agent"}
        payload.update(hook_event_name="PreToolUse", session_id="s", cwd=self.proj, tool_input=tool_input)
        payload.update(extra or {})
        return self.run_gate(runtime, payload, **env)

    def start(self, runtime="claude", agent_id="a1", agent_type=None, **env):
        """SubagentStart; the hook's additionalContext ('' when it adds none)."""
        payload = {"hook_event_name": "SubagentStart", "session_id": "s", "cwd": self.proj, "agent_id": agent_id,
                   "agent_type": agent_type or ("general-purpose" if runtime == "claude" else "default")}
        return hso(self.run_gate(runtime, payload, **env)).get("additionalContext", "")

    def files(self):
        return sorted(f for f in os.listdir(self.state) if f.startswith("agent-"))

    def read(self, name):
        with open(os.path.join(self.state, name), encoding="utf-8") as fh:
            return json.load(fh)

    def age_pending(self, seconds):
        data = self.read("agent-pending.json")
        data["at"] = time.time() - seconds
        write(self.state + "/agent-pending.json", json.dumps(data))

    def assert_unbound(self, text, why):
        """The conditional note an agent gets when a pending binding of this task could not be claimed."""
        self.assertIn("RR-STEP:", text)
        self.assertIn("rr_step_", text)
        self.assertIn("you were not bound to it (", text)
        self.assertIn(why, text)
        self.assertIn("Do not edit any file. Reply with BLOCKED", text)
        self.assertIn("Otherwise ignore this note.", text)

    def assert_denied(self, out, *texts):
        out = hso(out)
        self.assertEqual(out.get("permissionDecision"), "deny", out)
        self.assertNotIn("updatedInput", out)
        for text in texts:
            self.assertIn(text, out.get("permissionDecisionReason", ""))


class TestBinding(StepBindCase):
    def test_both_runtimes_bind_and_inject_the_brief(self):
        for runtime in ("claude", "codex"):
            with self.subTest(runtime):
                self.assertEqual(self.spawn(runtime), "")
                pending = self.read("agent-pending.json")
                self.assertEqual((pending["task_id"], pending["step_id"]), ("T-1", "s1"))
                self.assertEqual(pending["agent_type"], "general-purpose" if runtime == "claude" else "default")
                self.assertLess(abs(time.time() - pending["at"]), 60)
                self.assertEqual(self.start(runtime, "agent_1"), BRIEF + " s1")
                self.assertEqual(self.files(), ["agent-agent_1.json"])
                self.assertEqual(self.read("agent-agent_1.json"), {"task_id": "T-1", "step_id": "s1"})
                os.unlink(self.state + "/agent-agent_1.json")

    def test_a_named_agent_type_must_match_at_the_start(self):
        self.assertEqual(self.spawn("claude", agent="reviewer"), "")
        self.assert_unbound(self.start("claude", "a1", "other"), "not of type other")
        self.assertEqual(self.files(), ["agent-pending.json"])
        self.assertEqual(self.start("claude", "a1", "reviewer"), BRIEF + " s1")

    def test_a_codex_step_id_is_mapped_to_the_task_name(self):
        self.put_state([{"id": "Wp-1.A", "status": "in_progress", "started_at": "t"}])
        self.assertEqual(self.spawn("codex", "wp_1_a"), "")
        self.assertEqual(self.read("agent-pending.json")["step_id"], "Wp-1.A")
        self.assertEqual(self.start("codex"), BRIEF + " Wp-1.A")

    def test_file_modes(self):
        self.spawn()
        self.assertEqual(stat.S_IMODE(os.stat(self.state + "/agent-pending.json").st_mode), 0o600)
        self.start()
        self.assertEqual(stat.S_IMODE(os.stat(self.state + "/agent-a1.json").st_mode), 0o600)

    def test_nothing_changes_without_a_task_a_dispatched_step_or_a_step_name(self):
        for runtime in ("claude", "codex"):
            self.assertEqual(self.spawn(runtime, None), "")
        self.assertEqual(self.files(), [])
        self.assertEqual(self.start(), "", "no pending file: no binding, no brief")
        self.put_state([dict(s, started_at="") for s in STEPS])
        self.assertEqual(self.spawn("claude", "s1"), "", "no dispatched step: even a named spawn is not looked at")
        self.assertEqual(self.files(), [])
        os.unlink(self.state + "/state.json")
        self.assertEqual(self.spawn("claude", "s1"), "")
        self.assertEqual(self.files(), [])

    def test_the_task_is_read_from_the_database_in_db_mode(self):
        os.unlink(self.state + "/state.json")
        spec = importlib.util.spec_from_file_location("rr_store", os.path.join(PLUGIN, "skills", "ai-task", "rr_store.py"))
        store = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(store)
        con = store.connect(self.proj, "state")
        store.hot_put(con, "state", json.dumps({"task_id": "T-1", "steps": STEPS}), task_id="T-1")
        con.close()
        self.assert_denied(self.spawn("claude", "s2"), "not dispatched")
        self.assertEqual(self.spawn("claude", "s1"), "")
        self.assertEqual(self.start(), BRIEF + " s1")
        self.assertEqual(self.files(), ["agent-a1.json"])


class TestSpawnRules(StepBindCase):
    def test_a_step_that_is_unknown_done_or_not_dispatched_is_denied(self):
        for runtime in ("claude", "codex"):
            for step, why in (("nope", "is not a step of task T-1"), ("s3", "already done"), ("s2", "not dispatched")):
                with self.subTest("%s %s" % (runtime, step)):
                    self.assert_denied(self.spawn(runtime, step), why, "Dispatched steps: s1", "state.py step-start")
        self.assertEqual(self.files(), [])

    def test_colliding_codex_names_are_denied(self):
        self.put_state([{"id": "a-b", "status": "in_progress", "started_at": "t"},
                        {"id": "a_b", "status": "in_progress", "started_at": "t"}])
        self.assert_denied(self.spawn("codex", "a_b"), "a-b, a_b", "rr_step_a_b")
        self.assertEqual(self.spawn("claude", "a-b"), "", "Claude Code names the id itself: no collision")

    def test_two_overlapping_spawns_second_is_denied(self):
        self.assertEqual(self.spawn(), "")
        self.assert_denied(self.spawn(), "spawn it again")
        self.assertEqual(self.read("agent-pending.json")["step_id"], "s1")

    def test_the_next_spawn_passes_once_the_first_agent_started(self):
        self.put_state(STEPS[:1] + [{"id": "s2", "status": "in_progress", "started_at": "t"}])
        self.spawn(step="s1")
        self.start("claude", "a1")
        self.assertEqual(self.spawn(step="s2"), "")
        self.assertEqual(self.start("claude", "a2"), BRIEF + " s2")
        self.assertEqual((self.read("agent-a1.json")["step_id"], self.read("agent-a2.json")["step_id"]), ("s1", "s2"))

    def test_an_unrelated_agent_between_the_halves(self):
        self.spawn(agent="worker")
        self.assert_denied(self.spawn(step=None, agent="worker"), "spawn it again")
        self.assertEqual(self.spawn(step=None, agent="explorer"), "", "another type passes")
        self.assert_unbound(self.start("claude", "x1", "explorer"), "not of type explorer")
        self.assertEqual(self.files(), ["agent-pending.json"], "and does not take the binding")
        self.assertEqual(self.files(), ["agent-pending.json"])
        self.assertEqual(self.start("claude", "w1", "worker"), BRIEF + " s1")

    def test_a_stale_pending_file_is_replaced_by_a_named_spawn(self):
        self.spawn()
        self.age_pending(31)
        self.assertEqual(self.spawn(), "")
        self.assertLess(time.time() - self.read("agent-pending.json")["at"], 20)

    def test_a_stale_pending_file_is_removed_by_an_unnamed_spawn_of_its_type(self):
        self.spawn()
        self.age_pending(31)
        self.assertEqual(self.spawn(step=None), "")
        self.assertEqual(self.files(), [], "this agent cannot inherit the binding")
        self.assertEqual(self.start(), "")

    def test_a_retry_of_one_step_by_a_second_agent(self):
        self.spawn()
        self.start("claude", "a1")
        self.assertEqual(self.spawn(), "")
        self.assertEqual(self.start("claude", "a2"), BRIEF + " s1")
        self.assertEqual(self.files(), ["agent-a1.json", "agent-a2.json"])

    def test_a_nested_spawn_never_claims_a_step(self):
        for runtime in ("claude", "codex"):
            with self.subTest(runtime):
                self.assertEqual(self.spawn(runtime, "s1", extra={"agent_id": "w1"}), "")
                self.assertEqual(self.files(), [])
        self.assertEqual(self.spawn("claude", "s1"), "")
        self.assert_denied(self.spawn("claude", "s1", extra={"agent_id": "w1"}), "spawn it again")
        self.assertEqual(self.read("agent-pending.json")["agent_type"], "general-purpose")

    def test_a_corrupt_pending_file_wedges_nothing(self):
        for text in ("{not json", "[]", '{"at": "x"}', ""):
            with self.subTest(text):
                write(self.state + "/agent-pending.json", text)
                self.assertEqual(self.spawn(step=None), "")
                self.assertEqual(self.start(), "")
                self.assertEqual(self.spawn(), "")
                self.assertEqual(self.read("agent-pending.json")["step_id"], "s1")
                os.unlink(self.state + "/agent-pending.json")

    def test_a_denied_spawn_is_not_rerouted_journaled_or_counted(self):
        write(self.tmp + "/gate.json", json.dumps({"unavailable": {"until": time.time() + 600, "reason": "rate_limit"}}))
        out = self.run_gate("claude", {"hook_event_name": "PreToolUse", "tool_name": "Agent", "cwd": self.proj,
                                       "tool_input": {"model": "fable", "prompt": "RR-STEP: s2\ng"}},
                            AI_RUNTIME_GATE_STATE=self.tmp + "/gate.json")
        self.assert_denied(out, "not dispatched")
        self.assertNotIn("additionalContext", hso(out))
        self.assertFalse(os.path.exists(self.tmp + "/journal"), "no model_fallback line")
        out = self.run_gate("claude", {"hook_event_name": "PreToolUse", "tool_name": "Agent", "cwd": self.proj,
                                       "tool_input": {"model": "fable", "prompt": "RR-STEP: s1\ng"}},
                            AI_RUNTIME_GATE_STATE=self.tmp + "/gate.json")
        self.assertEqual(hso(out).get("updatedInput", {}).get("model"), "opus", "an allowed spawn is still rerouted")
        with open(self.tmp + "/journal", encoding="utf-8") as fh:
            self.assertIn("model_fallback", fh.read())


class TestStart(StepBindCase):
    def test_a_malformed_agent_id_creates_no_file(self):
        self.spawn()
        for bad in ("../x", "a/b", "a1\n", "a" * 65, "", None, 7, "a b"):
            with self.subTest(repr(bad)):
                self.assert_unbound(self.start("claude", bad), "agent id")
                self.assertEqual(self.files(), ["agent-pending.json"])
        self.assertEqual(self.start("claude", "a" * 64), BRIEF + " s1")

    def test_a_step_that_is_no_longer_dispatched_gets_no_binding(self):
        self.spawn()
        self.put_state([dict(s, status="done") for s in STEPS])
        self.assert_unbound(self.start(), "step s1 is no longer dispatched")
        self.assertEqual(self.files(), ["agent-pending.json"])

    def test_another_task_s_pending_file_is_not_taken(self):
        self.spawn()
        self.put_state(STEPS, task="T-2")
        self.assertEqual(self.start(), "")
        self.assertEqual(self.files(), ["agent-pending.json"])

    def test_a_failing_empty_or_slow_brief_says_blocked_and_keeps_the_rules(self):
        write(self.proj + "/.ai/local/notes/session.json", json.dumps({
            "version": 1, "live": 0, "rules": [{"name": "r", "text": "Keep it small.", "sha": "0" * 64}],
            "retractions": [], "gone": []}))
        for mode, why in (("fail", "exited 1"), ("empty", "printed nothing"), ("slow", "timed out")):
            for runtime in ("claude", "codex"):
                with self.subTest("%s %s" % (mode, runtime)):
                    self.spawn(runtime)
                    began = time.time()
                    text = self.start(runtime, "a1", STUB_MODE=mode)
                    self.assertLess(time.time() - began, 5)
                    self.assertIn("BLOCKED", text)
                    self.assertIn("Do not edit any file", text)
                    self.assertIn(why, text)
                    self.assertIn("Keep it small. [r]", text, "the project rules are still added")
                    self.assertEqual(self.files(), ["agent-a1.json"], "the worker is bound all the same")
                    os.unlink(self.state + "/agent-a1.json")

    def test_a_good_brief_comes_before_the_project_rules(self):
        write(self.proj + "/.ai/local/notes/session.json", json.dumps({
            "version": 1, "live": 0, "rules": [{"name": "r", "text": "Keep it small.", "sha": "0" * 64}],
            "retractions": [], "gone": []}))
        self.spawn("codex")
        text = self.start("codex")
        self.assertTrue(text.startswith(BRIEF + " s1 Rules the human"), text)
        self.assertTrue(text.endswith("Keep it small. [r]"), text)

    def test_an_internal_error_still_adds_the_project_rules(self):
        write(self.proj + "/.ai/local/notes/session.json", json.dumps({
            "version": 1, "live": 0, "rules": [{"name": "r", "text": "Keep it small.", "sha": "0" * 64}],
            "retractions": [], "gone": []}))
        self.spawn()
        os.chmod(self.state, 0o500)                 # the binding file cannot be written
        self.addCleanup(os.chmod, self.state, 0o700)
        text = self.start()
        self.assert_unbound(text, "the binding file could not be written")
        self.assertTrue(text.endswith("Rules the human picked for this project:\n- Keep it small. [r]"), text)

    def test_a_start_with_no_pending_binding_gets_no_note(self):
        self.assertEqual(self.start(), "", "no spawn was bound: nothing to say")
        self.spawn()
        self.assertEqual(self.start("claude", "w1"), BRIEF + " s1")
        self.assertEqual(self.start("claude", "x1"), "", "the binding was claimed: a later agent gets no note")


if __name__ == "__main__":
    unittest.main()
