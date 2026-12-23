#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
state.py's batch loop, split from tests/test_ai_task_state.py: `after` on plan-file steps, the waves, the
batch budgets and switch, and the lines that show them. The helpers are in tests/state_harness.py.
"""
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))
from state_harness import CLEAN, ZERO, Base, Project  # noqa: E402  pylint: disable=wrong-import-position


class TestBatch(Base):  # pylint: disable=too-many-public-methods  # one test per case keeps failures named
    """The batch loop of /rr-build-all (docs/sdlc/specs/batch-build.md): `after`
    on plan-file steps, the next wave, the batch budgets, the switch, the lines."""

    PLAN = [{"id": "s1", "files": ["src/a.py"], "tests": ["tests/test_widget.py"]},
            {"id": "s2", "files": ["src/b.py"], "tests": [], "after": []},
            {"id": "s3", "files": ["src/c.py"], "tests": [], "after": ["s1", "s2"]},
            {"id": "s4", "files": ["src/a.py", "src/d.py"], "tests": [], "after": ["s3"]}]
    FILES = "src/a.py,src/b.py,src/c.py,src/d.py"
    BLOCK = "FINDINGS\n[BLOCKER] B1 the lock is not held\nin_scope: yes\nVERDICT blockers_open\n"

    def setUp(self):
        self.p = None

    def tearDown(self):
        if self.p:
            self.p.close()

    def _project(self, batch=None, table=True):
        """A scratch project whose own weight.json is the shipped table with its
        batch section replaced by `batch` (None: removed); table=False leaves the
        project without a table, so the shipped one applies."""
        if self.p:
            self.p.close()
        files = {"src/a.py": "a\n", "src/b.py": "b\n", "src/c.py": "c\n", "src/d.py": "d\n"}
        if table:
            with open(os.path.join(ROOT, "skills", "ai-init", "templates", ".ai", "policies", "weight.json"),
                      encoding="utf-8") as fh:
                policy = json.load(fh)
            if batch is None:
                del policy["batch"]
            else:
                policy["batch"] = dict(policy["batch"], **batch)
            files[".ai/policies/weight.project.json"] = json.dumps(policy)
        self.p = Project(files=files)
        return self.p

    def _plan(self, steps):
        path = os.path.join(self.p.tmp.name, "plan.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(steps, fh)
        return path

    def _start(self, *extra, steps=None):
        return self.p.start("--plan-file", self._plan(self.PLAN if steps is None else steps), *extra, files=self.FILES)

    def _try_start(self, steps, *extra):
        return self.p.run("start", "--goal", "g", "--workflow", "feature", "--files", self.FILES,
                          "--plan-file", self._plan(steps), *ZERO, *extra)

    def _ready(self):
        return self.p.ok("steps", "--ready").stdout.split()

    def _batch_events(self):
        return [e["data"] for e in self.p.events(self.task_id()) if e["event"] == "batch_set"]

    def test_after_unknown_self_cycle_and_shape_refused(self):
        self._project(table=False)
        cases = (([{"id": "s1", "files": ["src/a.py"], "after": ["nope"]}], "is not a step"),
                 ([{"id": "s1", "files": ["src/a.py"], "after": ["s1"]}], "lists itself"),
                 ([{"id": "s1", "files": ["src/a.py"], "after": ["s2"]},
                   {"id": "s2", "files": ["src/b.py"], "after": ["s1"]}], "form a cycle"),
                 ([{"id": "s1", "files": ["src/a.py"], "after": "s2"}], '"after" is a JSON list'))
        for steps, text in cases:
            with self.subTest(text=text):
                done = self._try_start(steps)
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn(text, done.stderr)
                self.assertFalse(self.p.in_flight())
        # In a batch task the shared file orders y after x, and x says it is after y: a cycle, with
        # the implied edge named (review L7).
        done = self._try_start([{"id": "x", "files": ["src/a.py"], "after": ["y"]}, {"id": "y", "files": ["src/a.py"]}],
                               "--batch", "--by", "ivan")
        self.assertEqual(done.returncode, 1)
        self.assertIn("form a cycle: x -> y -> x", done.stderr)
        self.assertIn("y after x is implied: they share src/a.py", done.stderr)

    def test_shared_file_orders_steps(self):
        self._project(table=False)
        out = self._start("--batch", "--by", "ivan").stdout
        self.assertIn("ordered: s4 after s1 (shares src/a.py)", out)
        steps = {s["id"]: s for s in self.p.state()["steps"]}
        self.assertEqual((steps["s4"]["after"], steps["s2"]["after"]), (["s3", "s1"], []))
        self.assertIn("- s3 · src/c.py · no tests · pending · after s1, s2", self.p.task_md(self.task_id()))

    def test_steps_ready_by_waves(self):
        self._project(table=False)
        self._start()
        self.assertEqual(self._ready(), ["s1", "s2"])
        listing = self.p.ok("steps").stdout
        self.assertIn("s1 · in_progress · after - · ready", listing)
        self.assertIn("s3 · pending · after s1, s2 · waiting", listing)
        self.assertIn("next: s2", self.p.ok("step-done", "s1").stdout)
        self.assertEqual(self._ready(), ["s2"])
        self.assertIn("next: s3", self.p.ok("step-done", "s2").stdout)
        self.assertEqual(self._ready(), ["s3"])
        self.p.ok("step-done", "s3")
        self.assertEqual(self._ready(), ["s4"])
        self.assertIn("all steps done", self.p.ok("step-done", "s4").stdout)
        self.assertEqual(self._ready(), [])
        shown = json.loads(self.p.ok("steps", "--json").stdout)
        self.assertEqual((shown["ready"], shown["batch"], len(shown["steps"])), ([], False, 4))
        self.assertEqual((shown["batch_policy"]["tier"], shown["batch_policy"]["parallel"]), ("BALANCED", 3))

    def _tier_steps(self):
        # Exercise the project and default caps independently of the developer's Claude profile.
        env = {"CLAUDE_CONFIG_DIR": os.path.join(self.p.tmp.name, ".claude"),
               "CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS": "20"}
        return json.loads(self.p.ok("steps", "--json", env=env).stdout)

    def _shown_tier(self, batch, workers_level=None):
        self._project(batch=batch)
        if workers_level:
            self.p.write(".ai/policies/workers.json", json.dumps({"version": 1, "workers_level": workers_level}))
        self._start()
        return self._tier_steps()

    def test_adaptive_dispatch_respects_mode_capacity_and_choice(self):
        self._project(table=False)
        self._start("--mode", "full", "--batch", "--by", "ivan")
        self.assertNotIn("dispatch", json.loads(self.p.ok("steps", "--json").stdout))
        self.p.write(".ai/policies/workers.json", json.dumps({"adaptive": "on", "workers": "off"}))
        def shown(slots):
            return json.loads(self.p.ok("steps", "--json", env={"RR_FREE_WORKER_SLOTS": slots}).stdout)["dispatch"]
        self.assertEqual(shown("0")["reason"], "capacity")
        self.assertEqual(shown("invalid")["reason"], "capacity")
        self.assertEqual(shown("3")["action"], "workers")
        self.assertEqual(shown("3")["steps"], ["s1", "s2"])
        path = self.p.state_file()
        with open(path, encoding="utf-8") as fh:
            state = json.load(fh)
        state["mode"] = "guarded"
        state["weight"]["w"] = 4
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        self.assertEqual(shown("3")["steps"], ["s1"])
        state["weight"]["w"] = 5
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        self.assertEqual(shown("3")["steps"], ["s1", "s2"])
        state["batch"]["on"] = False
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        self.assertEqual(shown("3")["reason"], "workers_off")

    def test_adaptive_does_not_redispatch_unfinished_parallel_edits(self):
        self._project(table=False)
        self.p.write(".ai/policies/workers.json", json.dumps({"adaptive": "on"}))
        self._start("--mode", "full", "--batch", "--by", "ivan")
        self.p.write("src/b.py", "unfinished\n")
        self.p.ok("step-done", "s1")
        dispatch = json.loads(self.p.ok("steps", "--json", env={"RR_FREE_WORKER_SLOTS": "3"}).stdout)["dispatch"]
        self.assertNotIn("s2", dispatch["steps"])

    def test_adaptive_reservations_survive_resume_and_count_once(self):
        self._project(table=False)
        self.p.write(".ai/policies/workers.json", json.dumps({"adaptive": "on", "workers_level": "low"}))
        self._start("--mode", "full", "--batch", "--by", "ivan")
        self.p.ok("step-start", "s1")
        env = {"RR_FREE_WORKER_SLOTS": "3"}
        for active in (None, "", "s1", "s2"):
            with self.subTest(active=active):
                if active is not None:
                    env["RR_ACTIVE_WORKER_STEPS"] = active
                shown = json.loads(self.p.ok("steps", "--json", env=env).stdout)
                self.assertEqual(shown["cap"]["n"], 2)
                self.assertEqual((shown["ready"], shown["in_progress"]), (["s2"], ["s1"]))
                dispatch = shown["dispatch"]
                expected = [] if active == "s2" else ["s2"]
                self.assertEqual((dispatch["steps"], dispatch["limit"]), (expected, len(expected)))

        # A resumed plan can contain overlapping scopes even without a live worker snapshot.
        with open(self.p.state_file(), encoding="utf-8") as fh:
            state = json.load(fh)
        state["steps"][0]["files"] = ["src/*.py"]
        with open(self.p.state_file(), "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        env = {"RR_FREE_WORKER_SLOTS": "3", "RR_ACTIVE_WORKER_STEPS": ""}
        dispatch = json.loads(self.p.ok("steps", "--json", env=env).stdout)["dispatch"]
        self.assertEqual(dispatch["steps"], [])

    def test_adaptive_reset_keeps_the_only_slot_until_done(self):
        self._project(table=False)
        self.p.write(".ai/policies/workers.json", json.dumps({"adaptive": "on"}))
        self._start("--mode", "guarded", "--batch", "--by", "ivan")

        def dispatch():
            return json.loads(self.p.ok("steps", "--json", env={"RR_FREE_WORKER_SLOTS": "3"}).stdout)["dispatch"]

        self.assertEqual(dispatch()["steps"], ["s1"])
        self.p.ok("step-start", "s1")
        self.assertEqual(dispatch()["reason"], "capacity")
        self.p.ok("step-start", "s1", "--reset")
        self.assertEqual(dispatch()["reason"], "capacity")
        self.p.ok("step-done", "s1")
        self.assertEqual(dispatch()["steps"], ["s2"])

    def test_adaptive_session_skips_reserved_and_runtime_active_steps(self):
        self._project(table=False)
        self.p.write(".ai/policies/workers.json", json.dumps({"adaptive": "on", "workers": "off"}))
        self._start("--mode", "full", "--no-batch", "--by", "ivan")
        self.p.ok("step-start", "s1")
        dispatch = json.loads(self.p.ok("steps", "--json").stdout)["dispatch"]
        self.assertEqual((dispatch["action"], dispatch["steps"]), ("session", ["s2"]))
        env = {"RR_ACTIVE_WORKER_STEPS": "s2"}
        dispatch = json.loads(self.p.ok("steps", "--json", env=env).stdout)["dispatch"]
        self.assertEqual((dispatch["action"], dispatch["steps"]), ("pause", []))

    def test_adaptive_session_respects_a_reserved_directory(self):
        self._project(table=False)
        self.p.write(".ai/policies/workers.json", json.dumps({"adaptive": "on", "workers": "off"}))
        steps = [{"id": "s1", "files": ["generated"], "tests": []},
                 {"id": "s2", "files": ["generated/b.py"], "tests": [], "after": []}]
        self.p.start("--plan-file", self._plan(steps), "--mode", "full", "--no-batch", "--by", "ivan",
                     files="generated,generated/b.py")
        self.p.ok("step-start", "s1")
        shown = json.loads(self.p.ok("steps", "--json").stdout)
        self.assertEqual(shown["ready"], ["s2"])
        self.assertEqual((shown["dispatch"]["action"], shown["dispatch"]["steps"]), ("pause", []))

    def test_adaptive_active_worker_is_not_redispatched(self):
        self._project(table=False)
        self.p.write(".ai/policies/workers.json", json.dumps({"adaptive": "on"}))
        self._start("--mode", "full", "--batch", "--by", "ivan")
        dispatch = json.loads(self.p.ok("steps", "--json", env={"RR_FREE_WORKER_SLOTS": "3", "RR_ACTIVE_WORKER_STEPS": "s1"}).stdout)["dispatch"]
        self.assertEqual(dispatch["steps"], ["s2"])
        path = self.p.state_file()
        with open(path, encoding="utf-8") as fh:
            state = json.load(fh)
        state["steps"][0]["files"] = ["src/*.py"]
        state["steps"][1]["files"] = ["lib/*.py"]
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        env = {"RR_FREE_WORKER_SLOTS": "3"}
        self.assertEqual(json.loads(self.p.ok("steps", "--json", env=env).stdout)["dispatch"]["steps"], ["s1", "s2"])
        state["mode"] = "light"
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        env["RR_ACTIVE_WORKER_STEPS"] = "s1"
        self.assertEqual(json.loads(self.p.ok("steps", "--json", env=env).stdout)["dispatch"]["reason"], "capacity")
        state["mode"] = "full"
        for first, second in (("src", "src/b.py"), ("src/*.py", "src/b.py"), ("src/*.py", "src/b*")):
            state["steps"][0]["files"] = [first]
            state["steps"][1]["files"] = [second]
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(state, fh)
            env = {"RR_FREE_WORKER_SLOTS": "3", "RR_ACTIVE_WORKER_STEPS": "s1"}
            dispatch = json.loads(self.p.ok("steps", "--json", env=env).stdout)["dispatch"]
            self.assertNotIn("s2", dispatch["steps"])
            env["RR_ACTIVE_WORKER_STEPS"] = ""
            dispatch = json.loads(self.p.ok("steps", "--json", env=env).stdout)["dispatch"]
            self.assertEqual(dispatch["steps"], ["s1"])

    def test_adaptive_single_scope_and_pending_question(self):
        self._project(table=False)
        self.p.write(".ai/policies/workers.json", json.dumps({"adaptive": "on", "workers": "on"}))
        self.p.start(files="src/a.py")
        def shown():
            return json.loads(self.p.ok("steps", "--json", env={"RR_FREE_WORKER_SLOTS": "1"}).stdout)["dispatch"]
        self.assertEqual((shown()["action"], shown()["steps"]), ("workers", []))
        active = json.loads(self.p.ok("steps", "--json", env={"RR_FREE_WORKER_SLOTS": "1", "RR_ACTIVE_WORKER_STEPS": "task"}).stdout)["dispatch"]
        self.assertNotEqual(active["action"], "workers")
        self.p.write("src/a.py", "unfinished\n")
        self.assertNotEqual(shown()["action"], "workers")
        self.p.ok("ask", "Who decides?", "--option", "A: yes", "--option", "B: no")
        self.assertEqual(shown()["reason"], "pending_choice")

    def test_adaptive_invalid_value_keeps_legacy_json(self):
        self._project(table=False)
        self._start()
        env = {"RR_FREE_WORKER_SLOTS": "3"}
        legacy = json.loads(self.p.ok("steps", "--json", env=env).stdout)
        for value in ("off", "bad", None):
            self.p.write(".ai/policies/workers.json", json.dumps({"adaptive": value}))
            self.assertEqual(json.loads(self.p.ok("steps", "--json", env=env).stdout), legacy)

    def test_steps_json_lowers_a_strong_batch_tier_when_the_cap_is_three_or_more(self):
        for tier in ("STRONG", "EXPERT"):
            with self.subTest(tier=tier):
                shown = self._shown_tier({"tier": tier, "parallel": 2})
                self.assertGreaterEqual(shown["cap"]["n"], 3)
                self.assertEqual(shown["batch_policy"]["tier"], "BALANCED")
        shown = self._shown_tier({"tier": "FAST", "parallel": 2})
        self.assertEqual(shown["batch_policy"]["tier"], "FAST")

    def test_steps_json_keeps_the_batch_tier_when_the_cap_is_one_or_two(self):
        shown = self._shown_tier({"tier": "STRONG", "parallel": 2}, workers_level="low")
        self.assertEqual((shown["cap"]["n"], shown["batch_policy"]["tier"]), (2, "STRONG"))

    def test_steps_without_after_wait_for_the_step_before(self):
        # B1: outside batch an omitted `after` is the step before; a step may be sent out in a wave
        # only when it is safe, so `steps --ready` is a wave of one for a plain list.
        self._project(table=False)
        self.p.start("--steps", "s1:src/a.py;s2:src/b.py", files=self.FILES)
        self.assertEqual(self._ready(), ["s1"])
        self.assertEqual([s["after"] for s in self.p.state()["steps"]], [[], ["s1"]])
        self.assertIn("next: s2", self.p.ok("step-done", "s1").stdout)
        self.assertEqual(self.p.state()["batch"], {"on": False, "by": None, "why": None, "since": None})
        self.assertNotIn("batch:", self.p.ok("status").stdout)
        self.assertNotIn("Batch:", self.p.ok("handoff", "--print").stdout)
        self.p.ok("close", "--abandon")
        out = self.p.start("--steps", "s1:src/a.py;s2:src/a.py;s3:src/b.py", files=self.FILES).stdout
        self.assertNotIn("ordered:", out)               # the chain already implies the shared file
        self.assertEqual([s["after"] for s in self.p.state()["steps"]], [[], ["s1"], ["s2"]])
        self.assertIn("next: s2", self.p.ok("step-done", "s1").stdout)
        self.assertIn("next: s3", self.p.ok("step-done", "s2").stdout)

    def test_explicit_after_and_shared_files_outside_batch(self):
        # B1: `"after": []` declares independence, but a shared file still orders the pair, at start
        # and at an amend; a pair the chain implies stays quiet.
        self._project(table=False)
        plan = [{"id": "s1", "files": ["src/a.py"]}, {"id": "s2", "files": ["src/b.py"], "after": []},
                {"id": "s3", "files": ["src/a.py"], "after": []}, {"id": "s4", "files": ["src/d.py"]}]
        out = self._start(steps=plan).stdout
        self.assertIn("ordered: s3 after s1 (shares src/a.py)", out)
        self.assertEqual({s["id"]: s["after"] for s in self.p.state()["steps"]},
                         {"s1": [], "s2": [], "s3": ["s1"], "s4": ["s3"]})
        self.assertEqual(self._ready(), ["s1", "s2"])
        amended = self.p.ok("start", "--amend", "--step", "s2", "--files", "+src/c.py", "--why", "w").stdout
        self.assertNotIn("ordered:", amended)
        self.p.ok("start", "--amend", "--step", "s4", "--files", "+src/b.py", "--why", "shares b")
        self.assertEqual(self._ready(), ["s1", "s2"])
        self.p.ok("start", "--amend", "--step", "s2", "--files", "+src/a.py", "--why", "shares a")
        self.assertEqual({s["id"]: s["after"] for s in self.p.state()["steps"]}["s2"], ["s1"])
        self.assertEqual(self._ready(), ["s1"])

    def test_flag_and_project_default(self):
        self._project(batch={"default": True})
        refused = self._try_start(self.PLAN, "--batch")
        self.assertEqual(refused.returncode, 1)
        self.assertIn("--batch needs --by", refused.stderr)
        both = self._try_start(self.PLAN, "--batch", "--by", "ivan", "--no-batch")
        self.assertEqual(both.returncode, 1)
        self.assertIn("exclude each other", both.stderr)
        out = self._start().stdout                                           # the project's default
        self.assertIn("batch: on by weight.json batch.default · review 3 passes · suite 8 runs · 3 at once on "
                      "BALANCED", out)
        batch = self.p.state()["batch"]
        self.assertEqual((batch["on"], batch["by"]), (True, "weight.json batch.default"))
        self.assertEqual(self._batch_events(), [{"on": True, "by": "weight.json batch.default", "why": None,
                                                "via": None, "review_passes": 0, "suite_runs": 0}])
        self.assertIn("batch loop:", self.p.state()["next_action"])
        self.p.ok("close", "--abandon")
        self._start("--mode", "full", "--by", "agent", "--why", "the mode's reason")   # review L5
        self.assertEqual(self.p.state()["batch"]["by"], "weight.json batch.default")
        self.assertIsNone(self._batch_events()[-1]["why"])
        self.p.ok("close", "--abandon")
        self._start("--no-batch")
        self.assertFalse(self.p.state()["batch"]["on"])
        self.p.ok("close", "--abandon")
        self._start("--batch", "--by", "ivan", "--why", "/rr-build-all")
        self.assertEqual(self.p.state()["batch"]["by"], "ivan")
        self.assertIn("batch: on by ivan at ", self.p.task_md(self.task_id()))
        self.assertIn("— /rr-build-all", self.p.task_md(self.task_id()))

    def test_three_passes_then_the_human(self):
        self._project(table=False)
        self._start("--mode", "guarded", "--batch", "--by", "ivan")
        self.p.ok("verify", "--scope", "all")
        for _ in range(3):
            self.p.ok("review", "--verdict", "blockers_open", "--tier", "BALANCED", "--report", "-", stdin=self.BLOCK)
        self.assertIn("then a full review pass again", self.p.state()["next_action"])
        owed = self.p.run("close")
        self.assertEqual(owed.returncode, 2)
        self.assertIn("a full review pass again", owed.stderr)                   # review L4: close_owed
        fourth = self.p.run("review", "--verdict", "pass", "--tier", "BALANCED", "--report", "-", stdin=CLEAN)
        self.assertEqual(fourth.returncode, 6)
        self.assertIn("REVIEW_BUDGET", fourth.stderr)
        self.assertIn("allows 3 (batch.review_rounds_max)", fourth.stderr)
        self.assertEqual(self.p.state()["review"]["passes"], 3)
        self.assertIn("review: blockers_open (3 of 3)", self.p.ok("status").stdout)
        # Off: the standard budget from here, counting what was spent — the next verdict is the human's.
        off = self.p.ok("batch", "off", "--by", "ivan", "--why", "the standard loop from here")
        self.assertIn("batch off by ivan · review 3/2 · suite 1/20", off.stdout)
        self.assertFalse(self.p.state()["batch"]["on"])
        self.assertEqual(self._batch_events()[-1], {"on": False, "by": "ivan", "why": "the standard loop from here",
                                                   "via": None, "review_passes": 3, "suite_runs": 1})
        self.assertIn("one scoped re-review", self.p.state()["next_action"])
        again = self.p.run("review", "--verdict", "pass", "--tier", "BALANCED", "--report", "-", stdin=CLEAN)
        self.assertEqual(again.returncode, 6)
        self.assertIn("allows 2 (review_rounds_max)", again.stderr)
        self.p.ok("review", "--verdict", "pass", "--tier", "BALANCED", "--report", "-", "--by", "ivan",
                  stdin=CLEAN, human=True)
        self.p.ok("close")
        self.assertFalse(self.p.in_flight())

    def test_suite_budget_is_eight(self):
        self._project(table=False)
        self._start("--batch", "--by", "ivan")
        for _ in range(8):
            self.p.ok("verify", "--scope", "suite")
        ninth = self.p.run("verify", "--scope", "suite")
        self.assertEqual(ninth.returncode, 6)
        self.assertIn("SUITE_BUDGET", ninth.stderr)
        self.assertIn("allows 8 (batch.max_suite_runs)", ninth.stderr)
        self.assertIn("suite 8/8", self.p.ok("status").stdout)

    def test_batch_on_is_the_humans(self):
        self._project(table=False)
        self._start()
        refused = self.p.run("batch", "on", "--by", "ivan")
        self.assertEqual(refused.returncode, 5)
        self.assertIn("APPROVAL_REFUSED", refused.stderr)
        self.assertIn("batch on --by", refused.stderr)
        self.assertFalse(self.p.state()["batch"]["on"])
        self.assertEqual(self.p.run("batch", "on").returncode, 1)                 # --by is required
        out = self.p.ok("batch", "on", "--by", "ivan", human=True).stdout
        self.assertIn("batch on by ivan · review 0/3 · suite 0/8", out)
        self.assertTrue(self.p.state()["batch"]["on"])
        self.assertIn("batch is already on", self.p.ok("batch", "on", "--by", "ivan", human=True).stdout)
        self.assertEqual((self._batch_events()[-1]["via"], self._batch_events()[-1]["on"]), ("unattended", True))
        self.assertEqual(self.p.run("batch", "off", "--by", "ivan").returncode, 1)  # --why is required
        self.p.ok("batch", "off", "--by", "ivan", "--why", "done with it")
        self.assertFalse(self.p.state()["batch"]["on"])

    def test_lines_show_batch(self):
        self._project(table=False)
        self._start("--batch", "--by", "ivan")
        status = self.p.ok("status").stdout.splitlines()
        self.assertLessEqual(len(status), 20)
        self.assertEqual(status[3], "batch: on by ivan · review 0/3 · suite 0/8 · ready s1, s2")
        handoff = self.p.ok("handoff", "--print").stdout.splitlines()
        self.assertLessEqual(len(handoff), 30)
        self.assertIn("Batch: on · ready s1, s2 · review 0/3 · suite 0/8", handoff)
        self.assertIn("batch loop: 'steps --ready'", handoff[2])
        md = self.p.task_md(self.task_id())
        self.assertIn("batch: on by ivan at ", md)
        self.assertIn("- s4 · src/a.py, src/d.py · no tests · pending · after s3, s1", md)

    def test_table_without_the_section_uses_the_defaults(self):
        self._project(batch=None)                     # the project's own table predates the section
        out = self._start("--batch", "--by", "ivan").stdout
        self.assertIn("review 3 passes · suite 8 runs · 3 at once on BALANCED", out)
        self._project(batch={"review_rounds_max": 1, "max_suite_runs": 1, "parallel": 2, "tier": "STRONG"})
        out = self._start("--batch", "--by", "ivan").stdout
        self.assertIn("review 1 passes · suite 1 runs · 2 at once on STRONG", out)
        self.p.ok("verify", "--scope", "suite")
        self.assertEqual(self.p.run("verify", "--scope", "suite").returncode, 6)
        # Review L1, L6: a malformed section is refused at start, whether or not the task is batch;
        # three or more parallel agents never run above BALANCED.
        for bad, text in (({"review_rounds_max": "three"}, "batch.review_rounds_max must be a whole number"),
                          ({"default": "false"}, "batch.default must be true or false"),
                          ({"tier": "LOCAL"}, "batch.tier must be one of"),
                          ({"tier": "STRONG", "parallel": 5}, "three or more parallel agents run at FAST or BALANCED")):
            with self.subTest(bad=bad):
                self._project(batch=bad)
                done = self._try_start(self.PLAN)
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn(text, done.stderr)
                self.assertIn("weight.json:", done.stderr)

    def test_batch_set_is_not_forgeable(self):
        self._project(table=False)
        self._start()
        self.assertEqual(self.p.run("event", "batch_set").returncode, 5)

    def test_a_pending_question_blocks_the_next_wave(self):
        self._project(table=False)
        self._start("--batch", "--by", "ivan")
        self.p.ok("ask", "G1 is yours: apply the staged policy edits", "--option", "A: done", "--option", "B: not yet")
        self.assertEqual(self.p.run("step-done", "s1").returncode, 4)
        self.assertEqual(self._ready(), ["s1", "s2"])                           # read-only: it still answers
        self.assertIn("Pending questions: Q1", self.p.ok("handoff", "--print").stdout)
        self.p.ok("answer", "Q1=A")
        self.p.ok("step-done", "s1")

    def test_full_mode_still_asks_the_human(self):
        self._project(table=False)
        self._start("--mode", "full", "--batch", "--by", "ivan")
        self.p.write("src/a.py", "a = 2\n")
        self.p.ok("verify", "--scope", "all")
        self.p.ok("review", "--verdict", "pass", "--tier", "STRONG", "--report", "-", stdin=CLEAN)
        self.assertIn("ready for approval", self.p.ok("close").stdout)
        self.p.ok("batch", "off", "--by", "ivan", "--why", "the standard loop from here")
        self.assertIn("the human approves", self.p.state()["next_action"])        # review L4: the gate's text stays
        self.assertEqual(self.p.run("approve", "--by", "ivan").returncode, 5)
        self.p.ok("approve", "--by", "ivan", human=True)
        self.p.ok("close")
        self.assertFalse(self.p.in_flight())

    def test_a_wave_is_recorded_in_any_order(self):
        """Review M2, M5, L3: a wave's steps are recorded in any order; the journal
        says what each step's diff held, and the summary never says done too early."""
        self._project(table=False)
        self._start("--batch", "--by", "ivan", steps=[{"id": "s1", "files": ["src/a.py"]},
                                                      {"id": "s2", "files": ["src/b.py"]},
                                                      {"id": "s3", "files": ["src/c.py"], "after": ["s1"]}])
        self.p.write("src/a.py", "a = 2\n")
        self.p.write("src/b.py", "b = 2\n")
        out = self.p.ok("step-done", "s2").stdout
        self.assertIn("step s2 done; 2 still open: s1, s3", out)
        self.assertIn("note: the diff also holds 1 file(s) outside this step's own — src/a.py", out)
        data = [e for e in self.p.events(self.task_id()) if e["event"] == "step_done"][-1]["data"]
        self.assertEqual((data["own"], data["others"], data["unready"]), (["src/b.py"], ["src/a.py"], []))
        out = self.p.ok("step-done", "s3").stdout                                 # before s1, which it is after
        self.assertIn("note: s3 was done before s1, which it is after", out)
        self.assertEqual([e for e in self.p.events(self.task_id()) if e["event"] == "step_done"][-1]["data"]["unready"],
                         ["s1"])
        self.assertIn("step s1 done; all steps done", self.p.ok("step-done", "s1").stdout)

    def test_shared_tests_and_patterns_order_steps(self):
        """Review M4: tests count, patterns count, ./a is a."""
        self._project(table=False)
        out = self._start("--batch", "--by", "ivan",
                          steps=[{"id": "a", "files": ["src/a.py"], "tests": ["tests/test_widget.py"]},
                                 {"id": "b", "files": ["src/b.py"], "tests": ["tests/test_widget.py"]},
                                 {"id": "c", "files": ["src/*.py"]},
                                 {"id": "d", "files": ["./src/d.py"]},
                                 {"id": "e", "files": ["src/d.py"]}]).stdout
        self.assertIn("ordered: b after a (shares tests/test_widget.py)", out)
        self.assertIn("ordered: c after a (shares src/*.py)", out)
        self.assertIn("ordered: e after d (shares src/d.py)", out)
        after = {s["id"]: s["after"] for s in self.p.state()["steps"]}
        self.assertEqual((after["b"], after["c"], after["d"], after["e"]), (["a"], ["a", "b"], ["c"], ["c", "d"]))

    def _tiers(self, tiers):
        self._start(steps=[dict(s, tier=t) for s, t in zip(self.PLAN, tiers)])
        return self._tier_steps()

    def test_step_tier_is_stored_upper_case_and_missing_is_null(self):
        self._project(table=False)
        self._start(steps=[{"id": "s1", "files": ["src/a.py"], "tier": "fast"},
                           {"id": "s2", "files": ["src/b.py"], "tier": "Balanced"},
                           {"id": "s3", "files": ["src/c.py"], "tier": None},
                           {"id": "s4", "files": ["src/d.py"]}])
        self.assertEqual([s["tier"] for s in self.p.state()["steps"]], ["FAST", "BALANCED", None, None])

    def test_step_tier_refused_names_the_step(self):
        self._project(table=False)
        for bad in ("STRONG", "expert", "turbo", "", 3, ["FAST"]):
            with self.subTest(tier=bad):
                res = self._try_start([{"id": "s1", "files": ["src/a.py"]},
                                       {"id": "sx", "files": ["src/b.py"], "tier": bad}])
                self.assertEqual(res.returncode, 1)
                self.assertIn("step sx", res.stderr + res.stdout)
                self.assertIn("tier", res.stderr + res.stdout)

    def test_effective_tier_falls_back_to_the_batch_tier(self):
        self._project(batch={"tier": "FAST", "parallel": 2})
        shown = self._tiers([None, "BALANCED", "FAST", None])
        self.assertEqual([s["effective_tier"] for s in shown["steps"]], ["FAST", "BALANCED", "FAST", "FAST"])
        self.assertEqual([s["tier"] for s in shown["steps"]], [None, "BALANCED", "FAST", None])

    def test_effective_tier_clamps_a_strong_batch_tier_with_the_cap(self):
        for tier in ("STRONG", "EXPERT"):
            with self.subTest(tier=tier):
                self._project(batch={"tier": tier, "parallel": 2})
                shown = self._tiers([None, "FAST", "BALANCED", None])
                self.assertGreaterEqual(shown["cap"]["n"], 3)
                self.assertEqual([s["effective_tier"] for s in shown["steps"]],
                                 ["BALANCED", "FAST", "BALANCED", "BALANCED"])
        self._project(batch={"tier": "STRONG", "parallel": 2})
        self.p.write(".ai/policies/workers.json", json.dumps({"version": 1, "workers_level": "low"}))
        shown = self._tiers([None, "FAST", "BALANCED", None])
        self.assertEqual(shown["cap"]["n"], 2)
        self.assertEqual([s["effective_tier"] for s in shown["steps"]], ["STRONG", "FAST", "BALANCED", "STRONG"])

    def test_a_schema_7_state_without_tier_loads_and_shows_null(self):
        self._project(table=False)
        self._start()
        state = self.p.state()
        for step in state["steps"]:
            del step["tier"]
        self.p.write(".ai/state/state.json", json.dumps(state, indent=2))
        shown = json.loads(self.p.ok("steps", "--json").stdout)
        self.assertEqual([s["tier"] for s in shown["steps"]], [None] * 4)
        self.assertTrue(all("effective_tier" in s for s in shown["steps"]))

    def test_steps_json_does_not_change_the_state_file(self):
        self._project(batch={"tier": "STRONG", "parallel": 2})
        self._start()
        path = self.p.state_file()
        with open(path, "rb") as fh:
            before = fh.read()
        self.p.ok("steps", "--json")
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), before)
        self.assertTrue(all("effective_tier" not in s for s in self.p.state()["steps"]))

    def test_the_fast_marker_shows_only_an_explicit_fast(self):
        self._project(batch={"tier": "FAST", "parallel": 2})
        self._tiers(["FAST", "BALANCED", None, None])
        lines = self.p.ok("steps").stdout.splitlines()
        self.assertTrue(lines[0].endswith(" · [FAST]"), lines[0])
        self.assertTrue(all("[FAST]" not in line for line in lines[1:]))

    def test_the_first_ready_step_starts(self):
        """Review L2: start opens the first step whose dependencies are done."""
        self._project(table=False)
        self._start("--batch", "--by", "ivan", steps=[{"id": "s1", "files": ["src/a.py"], "after": ["s2"]},
                                                      {"id": "s2", "files": ["src/b.py"]}])
        self.assertEqual([(s["id"], s["status"]) for s in self.p.state()["steps"]],
                         [("s1", "pending"), ("s2", "in_progress")])
        self.assertEqual(self._ready(), ["s2"])
        self.assertIn("current s2", self.p.ok("status").stdout)


class TestStepStart(Base):  # pylint: disable=too-many-public-methods  # one test per case keeps failures named
    """`step-start`: a step handed to a worker is marked, `steps --ready` stops listing it and
    `steps --json` shows the free slots."""

    def setUp(self):
        self.p = Project(files={"src/a.py": "a\n", "src/b.py": "b\n", "src/c.py": "c\n", "src/d.py": "d\n"})
        self.plan = os.path.join(self.p.tmp.name, "plan.json")
        with open(self.plan, "w", encoding="utf-8") as fh:
            json.dump(TestBatch.PLAN, fh)
        self.p.start("--plan-file", self.plan, files=TestBatch.FILES)

    def tearDown(self):
        self.p.close()

    def _step(self, step_id):
        return next(s for s in self.p.state()["steps"] if s["id"] == step_id)

    def _patch_state(self, change):
        state = self.p.state()
        change(state)
        self.p.write(".ai/state/state.json", json.dumps(state, indent=2))

    def _json(self):
        return json.loads(self.p.ok("steps", "--json").stdout)

    def _started(self):
        return [e for e in self.p.events(self.task_id()) if e["event"] == "step_started"]

    def test_a_step_whose_after_is_not_done_is_refused(self):
        done = self.p.run("step-start", "s3")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("s1, s2", done.stderr)
        self.assertIn("not done", done.stderr)
        self.assertIsNone(self._step("s3")["started_at"])

    def test_a_started_step_is_marked_journaled_and_leaves_ready(self):
        out = self.p.ok("step-start", "s2").stdout
        self.assertEqual(out.strip(), "step s2 started")
        step = self._step("s2")
        self.assertEqual(step["status"], "in_progress")
        self.assertTrue(step["started_at"] and step["tree_before"])
        self.assertEqual(self._started()[-1]["data"], {"step_id": "s2", "kind": "step"})
        self.assertEqual(self.p.ok("steps", "--ready").stdout.split(), ["s1"])
        self.assertIn("s2 · in_progress · after - · started", self.p.ok("steps").stdout)

    def test_a_second_start_is_refused_unless_reset(self):
        self.p.ok("step-start", "s2")
        done = self.p.run("step-start", "s2")
        self.assertEqual(done.returncode, 1)
        self.assertIn("already dispatched at %s" % self._step("s2")["started_at"], done.stderr)
        self.assertIn("--reset", done.stderr)

    def test_reset_renews_started_at_and_keeps_the_first_tree_before(self):
        self.p.ok("step-start", "s2")
        first = self._step("s2")["tree_before"]
        self._patch_state(lambda st: next(s for s in st["steps"] if s["id"] == "s2").update(
            started_at="2000-01-01T00:00:00Z"))
        self.p.write("src/b.py", "b = 2\n")
        self.p.ok("step-start", "s2", "--reset")
        step = self._step("s2")
        self.assertNotEqual(step["started_at"], "2000-01-01T00:00:00Z")
        self.assertEqual(step["tree_before"], first)
        self.assertTrue(self._started()[-1]["data"]["reset"])

    def test_reset_on_a_step_never_dispatched_starts_it_normally(self):
        self.p.ok("step-start", "s2", "--reset")
        self.assertTrue(self._step("s2")["started_at"])
        self.assertNotIn("reset", self._started()[-1]["data"])

    def test_an_auto_opened_step_is_dispatched_without_reset(self):
        self.assertEqual((self._step("s1")["status"], self._step("s1")["started_at"]), ("in_progress", None))
        self.p.ok("step-start", "s1")
        self.assertTrue(self._step("s1")["started_at"])

    def test_a_done_step_and_an_unknown_step_are_refused(self):
        self.p.ok("step-done", "s1")
        done = self.p.run("step-start", "s1")
        self.assertEqual(done.returncode, 1)
        self.assertIn("step s1 is already done", done.stderr)
        done = self.p.run("step-start", "nope")
        self.assertEqual(done.returncode, 1)
        self.assertIn("no step nope (have: s1, s2, s3, s4)", done.stderr)

    def test_a_task_without_steps_is_refused(self):
        self.p.ok("close", "--abandon")
        self.p.start()
        done = self.p.run("step-start", "s1")
        self.assertEqual(done.returncode, 1)
        self.assertIn("one scope", done.stderr)

    def test_a_pending_question_blocks_it_and_writes_nothing(self):
        self.p.ok("ask", "G1 is yours?", "--option", "A: yes", "--option", "B: no")
        journal = os.path.join(self.p.root, ".ai", "reports", self.task_id(), "events.jsonl")
        with open(self.p.state_file(), "rb") as fh, open(journal, "rb") as jh:
            before = (fh.read(), jh.read())
        self.assertEqual(self.p.run("step-start", "s2").returncode, 4)
        with open(self.p.state_file(), "rb") as fh, open(journal, "rb") as jh:
            self.assertEqual((fh.read(), jh.read()), before)

    def test_json_shows_in_progress_and_the_free_slots(self):
        shown = self._json()
        self.assertEqual((shown["ready"], shown["in_progress"]), (["s1", "s2"], []))
        cap = shown["cap"]["n"]
        self.assertEqual(shown["available_slots"], cap)
        self.p.ok("step-start", "s2")
        shown = self._json()
        self.assertEqual((shown["ready"], shown["in_progress"], shown["available_slots"]), (["s1"], ["s2"], cap - 1))

    def test_available_slots_never_go_below_zero(self):
        def dispatch_all(state):
            for step in state["steps"]:
                step.update(status="in_progress", started_at="2026-01-01T00:00:00Z")
        self._patch_state(dispatch_all)
        shown = self._json()
        self.assertEqual((shown["ready"], shown["in_progress"], shown["available_slots"]),
                         ([], ["s1", "s2", "s3", "s4"], 0))

    def test_step_done_leaves_the_next_step_undispatched(self):
        self.p.ok("step-done", "s1")
        self.p.ok("step-start", "s2")
        self.p.ok("step-done", "s2")
        self.assertEqual((self._step("s3")["status"], self._step("s3")["started_at"]), ("in_progress", None))
        self.assertEqual(self.p.ok("steps", "--ready").stdout.split(), ["s3"])

    def test_a_state_without_started_at_loads(self):
        self._patch_state(lambda st: [s.pop("started_at", None) for s in st["steps"]])
        self.assertEqual(self.p.ok("steps", "--ready").stdout.split(), ["s1", "s2"])
        self.p.ok("step-start", "s2")

    def test_the_batch_lines_name_dispatched_steps_only_when_there_are_some(self):
        self.p.ok("close", "--abandon")
        self.p.start("--plan-file", self.plan, "--batch", "--by", "ivan", files=TestBatch.FILES)
        self.assertIn("Batch: on · ready s1, s2 · review", self.p.ok("handoff", "--print").stdout)
        self.assertNotIn("dispatched", self.p.ok("handoff", "--print").stdout)
        self.assertNotIn("dispatched", self.p.ok("status").stdout)
        self.p.ok("step-start", "s2")
        self.assertIn("Batch: on · ready s1 · dispatched s2 · review", self.p.ok("handoff", "--print").stdout)
        self.assertIn("· ready s1 · dispatched s2", self.p.ok("status").stdout)

    def _agent_files(self):
        names = ("agent-s1.json", "agent-s2.json")
        for name in names:
            self.p.write(".ai/state/" + name, "{}")
        return [os.path.join(self.p.root, ".ai", "state", name) for name in names]

    def test_abandon_removes_the_agent_files(self):
        files = self._agent_files()
        self.p.ok("close", "--abandon")
        self.assertEqual([os.path.exists(f) for f in files], [False, False])

    def test_close_removes_the_agent_files(self):
        files = self._agent_files()
        self.p.write("src/a.py", "a = 2\n")
        self.p.ok("verify", "--scope", "all")
        self.p.ok("close")
        self.assertEqual([os.path.exists(f) for f in files], [False, False])


if __name__ == "__main__":
    unittest.main()
