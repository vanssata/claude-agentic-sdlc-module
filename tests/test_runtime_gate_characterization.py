#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
Characterization of hooks/runtime-gate.py: what the hook does today, byte for byte, so that the
split of its code into modules (small-oop-modules WP6) can be proved to change nothing.

Each case runs the real hook as a subprocess, from a scratch copy of hooks/runtime-gate.py and the
whole hooks/guard/ package under <tmp>/home/.claude/hooks and <tmp>/home/.codex/hooks (the hook
imports its siblings from guard/), and records the exit code, stdout, stderr, the resulting
<home>/state/runtime-gate.json (sorted, or "absent") and the argv of the state.py stub the hook
journals through (a script at <home>/skills/ai-task/state.py, or at <install home>/skills/ai-task
when CLAUDE_CONFIG_DIR / CODEX_HOME points elsewhere: the two lookups). Nothing is shared between
cases: each starts from the same home, project and environment (HOME, TZ=UTC, USER, PATH, locale).

The golden is tests/fixtures/runtime-gate/golden.txt, one "### <name>" record per case.
  UPDATE_GOLDENS=1 python3 -I tests/run_suite.py tests/test_runtime_gate_characterization.py
re-records it; the diff shows what moved.

NORMALISE, the only text rewritten before the comparison (each rule is narrow on purpose):
  TMP   the scratch root (as given and as resolved) -> <TMP>
  NOW   a ten-digit epoch, or a "YYYY-MM-DD HH:MM" stamp (read as UTC), within an hour before and
        two days after the run -> <now+N>, N the distance rounded to 300 s. The fixed epochs the
        cases use (year 2100) never match, so a changed TTL still shows.
  HOST  the machine name in the statusline prompt "user@host:" -> <HOST>
"""
import difflib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from guard_harness import PLUGIN  # noqa: E402  pylint: disable=wrong-import-position
from install_harness import write  # noqa: E402  pylint: disable=wrong-import-position

GOLDEN = os.path.join(PLUGIN, "tests", "fixtures", "runtime-gate", "golden.txt")
UPDATE = bool(os.environ.get("UPDATE_GOLDENS"))
FAR = 4102444800                                # 2100-01-01T00:00:00Z
FAR_ISO = "2100-01-01T00:00:00Z"
STAMP = re.compile(r"\b\d{10}\b|\b\d{4}-\d\d-\d\d \d\d:\d\d\b")
STUB = ("import os, sys\n"
        "with open(os.environ['GATE_JOURNAL'], 'a', encoding='utf-8') as fh:\n"
        "    fh.write(' '.join(sys.argv[1:]) + '\\n')\n")
AGENTS = {
    "claude": {"agents/architect.md": "---\nname: architect\nmodel: fable[1m]\n---\nbody\n",
               "agents/plain.md": "---\nname: plain\nmodel: sonnet\n---\nbody\n"},
    "codex": {"agents/ai-expert.toml": 'name = "ai-expert"\nmodel = "gpt-6.2-astra"\nmodel_reasoning_effort = "xhigh"\n',
              "agents/ai-expert-strong.toml": 'name = "ai-expert-strong"\nmodel = "gpt-6.2-sol"\nmodel_reasoning_effort = "high"\n',
              "agents/ai-lone.toml": 'name = "ai-lone"\nmodel = "gpt-6.2-astra"\n',
              "agents/ai-terra.toml": 'name = "ai-terra"\nmodel = "gpt-6.1-terra"\n',
              "config.toml": 'model = "gpt-6.2-sol"\n\n[agents]\ndefault_subagent_model = "gpt-6.1-terra"\n'},
}
HOME_DIRS = ("state", "riskrails", "sessions")
TASK = {"task_id": "T-1", "mode": "guarded", "stage": "build"}
LIVE = {"unavailable": {"until": FAR, "reason": "rate_limit", "source": "StopFailure", "set_at": 1}}
WAIT = {"decision.json": {"open": [{"id": "D3", "options": [{"n": 1, "kind": "command"}]}, {"id": "D4"}]},
        "state.json": dict(TASK, questions={"pending": ["Q2", "G1"]})}
ROLLOUT = {"timestamp": FAR_ISO, "payload": {"type": "token_count", "rate_limits": {
    "primary": {"used_percent": 12.5, "window_minutes": 300, "resets_at": FAR},
    "secondary": {"used_percent": 40, "window_minutes": 10080, "resets_at": FAR}}}}


def profile(without, limit=0):
    tiers = {"EXPERT": {"model": "gpt-6.2-astra", "agents": ["ai-expert", "ai-lone"]},
             "STRONG": {"model": "gpt-6.2-sol", "effort": "high", "agents": ["ai-strong"]},
             "BALANCED": {"model": "gpt-6.1-terra", "agents": []},
             "FAST": {"model": "gpt-6.1-terra", "agents": ["ai-runner"]}}
    return {"riskrails/profile.json": {"label": "Test plan", "tiers": tiers,
                                       "budgets": {"expert": {"without_asking": without, "max_per_task": limit}}}}


def case(name, rt, argv=(), stdin=None, env=None, state=None, files=None, proj=None):
    return dict(name=f"{rt}: {name}", rt=rt, argv=list(argv), stdin=stdin, env=env or {},
                state=state, files=files or {}, proj=proj)


def ev(event, **kw):
    return dict(hook_event_name=event, cwd="{PROJ}", **kw)


def cl_agent(model=None, subagent_type="reviewer"):
    tool_input = {"subagent_type": subagent_type, "prompt": "x", **({"model": model} if model else {})}
    return ev("PreToolUse", tool_name="Agent", tool_input=tool_input)


def cx_agent(tool="spawn_agent", event="PreToolUse", **tool_input):
    return ev(event, tool_name=tool, tool_input=dict({"message": "x"}, **tool_input))


def cases():
    cl, cx = [], []
    A = cl.append
    ask = {"AI_UNATTENDED": "0"}
    A(case("pre fable, no record", "claude", stdin=cl_agent("fable")))
    A(case("pre fable, live record", "claude", stdin=cl_agent("fable[1m]"), state=LIVE))
    A(case("pre fable, live record, task in flight (journal, home lookup)", "claude", stdin=cl_agent("fable"), state=LIVE, proj=TASK))
    A(case("pre fable, live record, task in flight (journal, parent-of-hooks lookup)", "claude", stdin=cl_agent("fable"), state=LIVE,
           proj=TASK, env={"CLAUDE_CONFIG_DIR": "{OTHER}"}))
    A(case("pre fable, live record, no task: no journal", "claude", stdin=cl_agent("fable", subagent_type="a b"), state=LIVE))
    A(case("pre agent file pins fable", "claude", stdin=cl_agent(subagent_type="architect"), state=LIVE))
    A(case("pre agent file pins sonnet", "claude", stdin=cl_agent(subagent_type="plain"), state=LIVE))
    A(case("pre sonnet, live record", "claude", stdin=cl_agent("sonnet"), state=LIVE))
    A(case("pre fork ignored", "claude", stdin=cl_agent("fable", subagent_type="fork"), state=LIVE))
    A(case("pre not an Agent call", "claude", stdin=ev("PreToolUse", tool_name="Bash", tool_input={"command": "ls"}), state=LIVE))
    A(case("pre env subagent model sonnet over a fable call", "claude", stdin=cl_agent("fable"), state=LIVE,
           env={"CLAUDE_CODE_SUBAGENT_MODEL": "sonnet"}))
    A(case("pre fable, FALLBACK env", "claude", stdin=cl_agent("fable"), state=LIVE, env={"AI_RUNTIME_GATE_FALLBACK": "sonnet"}))
    A(case("pre fable, expired record", "claude", stdin=cl_agent("fable"), state={"unavailable": {"until": 1, "reason": "x"}}))
    A(case("post fell back from fable", "claude", stdin=ev("PostToolUse", tool_name="Agent", tool_input={"model": "fable"},
                                                          tool_response={"resolvedModel": "claude-opus-5"})))
    A(case("post stayed on fable", "claude", stdin=ev("PostToolUse", tool_name="Agent", tool_input={"model": "fable"},
                                                    tool_response={"resolvedModel": "fable", "modelsUsed": ["fable"]})))
    A(case("post modelsUsed has opus", "claude", stdin=ev("PostToolUse", tool_name="Agent", tool_input={"model": "fable"},
                                                        tool_response={"modelsUsed": ["fable", "opus"]})))
    A(case("stop rate_limit, fable named", "claude", stdin=ev("StopFailure", error="rate_limit", model="fable")))
    A(case("stop model_not_found, fable in the text", "claude", stdin=ev("StopFailure", error="model_not_found", error_details="Fable is gone")))
    A(case("stop rate_limit, recent launch", "claude", stdin=ev("StopFailure", error="rate_limit"), state={"last_expert_launch": FAR}))
    A(case("stop rate_limit, no fable", "claude", stdin=ev("StopFailure", error="rate_limit", model="opus")))
    A(case("stop other error", "claude", stdin=ev("StopFailure", error="authentication_failed", model="fable")))
    A(case("subagent start is a no-op", "claude", stdin=ev("SubagentStart", model="fable"), state=LIVE))
    A(case("subagent stop is a no-op", "claude", stdin=ev("SubagentStop", last_assistant_message="rate limit"), state=LIVE))
    A(case("budget: expert not without asking", "claude", stdin=cl_agent("fable"), files=profile(False), env=ask))
    A(case("budget: expert not without asking, tier by name", "claude", stdin=cl_agent(subagent_type="ai-expert"), files=profile(False), env=ask))
    A(case("budget: within max_per_task counts the launch", "claude", stdin=cl_agent("fable"), files=profile(True, 2), proj=TASK, env=ask))
    A(case("budget: max_per_task reached, task in flight", "claude", stdin=cl_agent("fable"), files=profile(True, 2), proj=TASK, env=ask,
           state={"expert_launches": {"T-1": 2}}))
    A(case("budget: reached, AI_UNATTENDED=1", "claude", stdin=cl_agent("fable"), files=profile(True, 2), proj=TASK,
           env={"AI_UNATTENDED": "1"}, state={"expert_launches": {"T-1": 2}}))
    A(case("budget: reached, CLAUDE_CODE_SESSION_ATTENDED=0", "claude", stdin=cl_agent("fable"), files=profile(True, 2), proj=TASK,
           env={"CLAUDE_CODE_SESSION_ATTENDED": "0", "AI_UNATTENDED": "no"}, state={"expert_launches": {"T-1": 2}}))
    A(case("budget: reached, no task: no count", "claude", stdin=cl_agent("fable"), files=profile(True, 2), env=ask))
    A(case("budget: not expert", "claude", stdin=cl_agent("opus"), files=profile(False), env=ask))
    A(case("budget: fork skipped", "claude", stdin=cl_agent("fable", subagent_type="fork"), files=profile(False), env=ask))
    A(case("budget: live record and not without asking", "claude", stdin=cl_agent("fable"), files=profile(False), state=LIVE, env=ask))
    A(case("budget: profile without budgets", "claude", stdin=cl_agent("fable"), files={"riskrails/profile.json": {"label": "x"}}, env=ask))
    A(case("cli status inactive", "claude", argv=["status"]))
    A(case("cli status active", "claude", argv=["status"], state=LIVE))
    A(case("cli quota unknown", "claude", argv=["quota"]))
    A(case("cli quota --json unknown", "claude", argv=["quota", "--json"]))
    q = {"quota": {"weekly_pct": 41.5, "five_hour_pct": 12, "resets_at": FAR, "seen_at": FAR, "source": "statusline"}}
    A(case("cli quota seen", "claude", argv=["quota"], state=q))
    A(case("cli quota --json seen", "claude", argv=["quota", "--json"], state=q))
    A(case("cli quota stale", "claude", argv=["quota"], state={"quota": dict(q["quota"], seen_at=1000000000, resets_at=0)}))
    A(case("cli set with reason", "claude", argv=["set", "7200", "manual", "test"]))
    A(case("cli set keeps a longer record", "claude", argv=["set", "60"], state=LIVE))
    A(case("cli set without seconds: usage", "claude", argv=["set", "soon"]))
    A(case("cli clear", "claude", argv=["clear"], state=dict(LIVE, running_agents=3, pending_launches=[1], keep="me")))
    A(case("cli unknown command: usage", "claude", argv=["bogus"]))
    sl = {"rate_limits": {"five_hour": {"used_percentage": 12.4, "resets_at": FAR}, "seven_day": {"used_percentage": 41, "resets_at": FAR_ISO}},
          "model": {"display_name": "Opus 5.5 [1m]"}, "effort": {"level": "high"}, "cost": {"total_cost_usd": 1.234},
          "context_window": {"context_window_size": 1000000, "current_usage": {"input_tokens": 100000, "cache_read_input_tokens": 23000}},
          "workspace": {"current_dir": "{PROJ}"}}
    A(case("statusline plain", "claude", argv=["statusline"], stdin=sl))
    A(case("statusline --context", "claude", argv=["statusline", "--context"], stdin=sl))
    A(case("statusline --line", "claude", argv=["statusline", "--line"], stdin=sl))
    A(case("statusline --line, git branch", "claude", argv=["statusline", "--line"], stdin=sl, proj=dict(TASK, _git=1)))
    A(case("statusline --line --context, task waiting on you", "claude", argv=["statusline", "--line", "--context"], stdin=sl,
           proj=dict(TASK, _files=WAIT)))
    A(case("statusline --then passes input and exit code", "claude", argv=["statusline", "--then", "cat; echo; exit 3"], stdin=sl))
    A(case("statusline --context --line --then", "claude", argv=["statusline", "--context", "--line", "--then", "echo then"], stdin=sl))
    A(case("statusline --then blank", "claude", argv=["statusline", "--then", "  "], stdin=sl))
    A(case("statusline weekly limit records", "claude", argv=["statusline"], stdin=dict(sl, rate_limits={
        "seven_day": {"used_percentage": 95, "resets_at": FAR}, "five_hour": {"used_percentage": 3}})))
    A(case("statusline weekly limit, no reset time", "claude", argv=["statusline"], stdin={"rate_limits": {"seven_day": {"used_percentage": 99}}}))
    A(case("statusline weekly limit, profile fable false", "claude", argv=["statusline"], files={"riskrails/profile.json": {"fable": False}},
           stdin={"rate_limits": {"seven_day": {"used_percentage": 99, "resets_at": FAR}}}))
    A(case("statusline WEEKLY_PCT env", "claude", argv=["statusline"], env={"AI_RUNTIME_GATE_WEEKLY_PCT": "40"},
           stdin={"rate_limits": {"seven_day": {"used_percentage": 41, "resets_at": FAR}}}))
    A(case("statusline gate off", "claude", argv=["statusline", "--context"], env={"AI_RUNTIME_GATE": "off"},
           stdin={"rate_limits": {"seven_day": {"used_percentage": 99, "resets_at": FAR}}, "model": {"id": "m"}}))
    A(case("statusline malformed stdin", "claude", argv=["statusline", "--line", "--context"], stdin="not json"))
    A(case("gate off: no reroute", "claude", stdin=cl_agent("fable"), state=LIVE, env={"AI_RUNTIME_GATE": "off"}))
    A(case("malformed stdin", "claude", stdin="{nope"))
    A(case("non-dict stdin", "claude", stdin=[1, 2]))
    A(case("empty stdin", "claude", stdin=""))
    A(case("unknown event", "claude", stdin=ev("Notification"), state=LIVE))
    A(case("state file is not an object", "claude", stdin=cl_agent("fable"), state=[1]))

    B = cx.append
    B(case("pre role, no record", "codex", stdin=cx_agent(agent_type="ai-expert")))
    B(case("pre role with twin, live record", "codex", stdin=cx_agent(agent_type="ai-expert"), state=LIVE))
    B(case("pre role with twin, task in flight (journal, home lookup)", "codex", stdin=cx_agent(agent_type="ai-expert"), state=LIVE, proj=TASK))
    B(case("pre no role, task in flight (journal, parent-of-hooks lookup)", "codex", stdin=cx_agent(model="gpt-6.2-astra"),
           state=LIVE, proj=TASK, env={"CODEX_HOME": "{OTHER}"}))
    B(case("pre role without twin, live record", "codex", stdin=cx_agent(agent_type="ai-lone"), state=LIVE))
    B(case("pre no role, model on the call, live record", "codex", stdin=cx_agent(model="gpt-6.2-astra", reasoning_effort="xhigh"), state=LIVE))
    B(case("pre no role, model on the call, FALLBACK_EFFORT env", "codex", stdin=cx_agent(model="gpt-6.2-astra", model_reasoning_effort="x"),
           state=LIVE, env={"AI_RUNTIME_GATE_FALLBACK_EFFORT": "medium"}))
    B(case("pre no role, config default is not expert", "codex", stdin=cx_agent(), state=LIVE))
    B(case("pre role of another model, live record", "codex", stdin=cx_agent(agent_type="ai-terra", model="gpt-6.2-astra"), state=LIVE))
    B(case("pre MODE=context, role with twin", "codex", stdin=cx_agent(agent_type="ai-expert"), state=LIVE, env={"AI_RUNTIME_GATE_MODE": "context"}))
    B(case("pre namespaced spawn_agent, subagent_type", "codex", stdin=cx_agent("collaborationspawn_agent", subagent_type="ai-expert"), state=LIVE))
    B(case("pre not an agent tool", "codex", stdin=ev("PreToolUse", tool_name="shell", tool_input={"command": "ls"}), state=LIVE))
    B(case("pre project agent file wins", "codex", stdin=cx_agent(agent_type="mine"), state=LIVE, proj=dict(TASK, _files={}, _agents={
        "mine.toml": 'name = "mine"\nmodel = "gpt-6.2-astra"\n', "mine-strong.toml": 'name = "mine-strong"\nmodel = "gpt-6.1-terra"\n'})))
    B(case("post rate limit in the result", "codex", stdin=cx_agent(event="PostToolUse", agent_type="ai-expert") | {"tool_response": "429 Too Many Requests"}))
    B(case("post model unavailable (long ttl)", "codex", stdin=cx_agent(event="PostToolUse", model="gpt-6.2-astra") | {"tool_response": {"error": "model not found"}}))
    B(case("post overloaded", "codex", stdin=cx_agent(event="PostToolUse", model="gpt-6.2-astra") | {"tool_response": "service unavailable"}))
    B(case("post no signal", "codex", stdin=cx_agent(event="PostToolUse", model="gpt-6.2-astra") | {"tool_response": "I failed to fix the test"}))
    B(case("post not expert", "codex", stdin=cx_agent(event="PostToolUse", agent_type="ai-terra") | {"tool_response": "rate limit"}))
    B(case("stop rate limit, expert model", "codex", stdin=ev("SubagentStop", model="gpt-6.2-astra", last_assistant_message="usage limit reached")))
    B(case("stop quota error, role pins expert", "codex", stdin=ev("SubagentStop", agent_type="ai-expert", error="insufficient_quota")))
    B(case("stop rate limit, terra agent", "codex", stdin=ev("SubagentStop", agent_type="ai-terra", model="gpt-6.1-terra", error="rate limit")))
    B(case("stop rate limit, recent launch", "codex", stdin=ev("SubagentStop", error="rate limit"), state={"last_fable_launch": FAR}))
    B(case("stop no signal", "codex", stdin=ev("SubagentStop", model="gpt-6.2-astra", last_assistant_message="done")))
    B(case("start on expert during an outage", "codex", stdin=ev("SubagentStart", model="gpt-6.2-astra", agent_type="ai-lone"), state=LIVE, proj=TASK))
    B(case("start on expert, no task", "codex", stdin=ev("SubagentStart", model="gpt-6.2-astra"), state=LIVE))
    B(case("start on expert, MODE=context", "codex", stdin=ev("SubagentStart", model="gpt-6.2-astra"), state=LIVE, env={"AI_RUNTIME_GATE_MODE": "context"}))
    B(case("start on expert, no record", "codex", stdin=ev("SubagentStart", model="gpt-6.2-astra")))
    B(case("budget: expert not without asking explains", "codex", stdin=cx_agent(agent_type="ai-expert"), files=profile(False), env=ask))
    B(case("budget: reached, task in flight", "codex", stdin=cx_agent(agent_type="ai-lone"), files=profile(True, 1), proj=TASK, state={"expert_launches": {"T-1": 1}}))
    B(case("budget: rerouted launch is rated by its twin", "codex", stdin=cx_agent(agent_type="ai-expert"), files=profile(False), state=LIVE))
    B(case("budget: reached, AI_UNATTENDED=1", "codex", stdin=cx_agent(agent_type="ai-expert"), files=profile(True, 1), proj=TASK,
           env={"AI_UNATTENDED": "1"}, state={"expert_launches": {"T-1": 1}}))
    B(case("budget: within max counts the launch", "codex", stdin=cx_agent(agent_type="ai-expert"), files=profile(True, 3), proj=TASK))
    B(case("budget: non-expert role", "codex", stdin=cx_agent(agent_type="ai-terra"), files=profile(False)))
    B(case("cli status inactive", "codex", argv=["status"]))
    B(case("cli status active", "codex", argv=["status"], state=LIVE))
    B(case("cli set with reason", "codex", argv=["set", "7200", "why"]))
    B(case("cli clear", "codex", argv=["clear"], state=LIVE))
    B(case("cli usage", "codex", argv=["set"]))
    B(case("cli quota, no rollout", "codex", argv=["quota"]))
    roll = {"sessions/2100/01/01/rollout-a.jsonl": [{"type": "session_meta"}, ROLLOUT]}
    B(case("cli quota from a rollout", "codex", argv=["quota"], files=roll))
    B(case("cli quota --json from a rollout", "codex", argv=["quota", "--json"], files=roll))
    B(case("cli quota, rollout already read this minute", "codex", argv=["quota", "--json"], files=roll, state={"quota_checked_at": FAR}))
    B(case("cli quota, rollout without limits", "codex", argv=["quota", "--json"], files={"sessions/2100/01/01/rollout-a.jsonl": [{"type": "x"}]}))
    B(case("pre refreshes the quota from a rollout", "codex", stdin=cx_agent(agent_type="ai-terra"), files=roll))
    B(case("statusline codex: no weekly check", "codex", argv=["statusline", "--context"], stdin=dict(sl, model={"id": "gpt"}) | {
        "rate_limits": {"seven_day": {"used_percentage": 99, "resets_at": FAR}}}))
    B(case("gate off", "codex", stdin=cx_agent(agent_type="ai-expert"), state=LIVE, env={"AI_RUNTIME_GATE": "0"}))
    B(case("malformed stdin", "codex", stdin="[["))
    B(case("unknown event", "codex", stdin=ev("Stop"), state=LIVE))
    return cl + cx


class Rig:
    """Two installed homes and one scratch project; run() resets them and runs one case."""

    def __init__(self, tmp):
        self.tmp, self.proj, self.other = tmp, os.path.join(tmp, "proj"), os.path.join(tmp, "other")
        self.journal, self.work = os.path.join(tmp, "journal.log"), os.path.join(tmp, "work")
        self.homes = {rt: os.path.join(tmp, "home", "." + rt) for rt in ("claude", "codex")}
        os.makedirs(self.work)
        guard = os.path.join(PLUGIN, "hooks", "guard")
        for rt, home in self.homes.items():
            shutil.copytree(guard, os.path.join(home, "hooks", "guard"), ignore=shutil.ignore_patterns("__pycache__"))
            shutil.copy(os.path.join(PLUGIN, "hooks", "runtime-gate.py"), os.path.join(home, "hooks"))
            self.put(os.path.join(home, "skills", "ai-task", "state.py"), STUB)
            for rel, text in AGENTS[rt].items():
                self.put(os.path.join(home, rel), text)
        self.env = {"HOME": os.path.join(tmp, "home"), "TZ": "UTC", "USER": "tester", "LOGNAME": "tester",
                    "PATH": "/usr/local/bin:/usr/bin:/bin", "LC_ALL": "C.UTF-8", "LANG": "C.UTF-8", "PYTHONUTF8": "1",
                    "PYTHONDONTWRITEBYTECODE": "1", "GATE_JOURNAL": self.journal, "GIT_CEILING_DIRECTORIES": tmp,
                    "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}

    @staticmethod
    def put(path, data):
        write(path, data if isinstance(data, str) else json.dumps(data))

    def fill(self, text):
        return text.replace("{PROJ}", self.proj).replace("{OTHER}", self.other).replace("{TMP}", self.tmp)

    def reset(self, c):
        for path in [self.proj, self.other, self.journal] + [os.path.join(h, d) for h in self.homes.values() for d in HOME_DIRS]:
            shutil.rmtree(path, ignore_errors=True)
            if os.path.isfile(path):
                os.remove(path)
        proj = dict(c["proj"] or {})
        if c["proj"] is not None:
            files, agents = proj.pop("_files", {}), proj.pop("_agents", {})
            if proj.pop("_git", None):
                for sub in ("objects", "refs"):
                    os.makedirs(os.path.join(self.proj, ".git", sub))
                self.put(os.path.join(self.proj, ".git", "HEAD"), "ref: refs/heads/feature\n")
            self.put(os.path.join(self.proj, ".ai", "state", "state.json"), proj)
            for rel, data in files.items():
                self.put(os.path.join(self.proj, ".ai", "state", rel), data)
            for rel, text in agents.items():
                self.put(os.path.join(self.proj, ".codex", "agents", rel), text)

    def run(self, c):
        self.reset(c)
        env = dict(self.env, **{k: self.fill(v) for k, v in c["env"].items()})
        home = env.get("CLAUDE_CONFIG_DIR") or env.get("CODEX_HOME") or self.homes[c["rt"]]
        if c["state"] is not None:
            self.put(os.path.join(home, "state", "runtime-gate.json"), c["state"])
        for rel, data in c["files"].items():
            if rel.endswith(".jsonl"):
                data = "".join(json.dumps(line) + "\n" for line in data)
            self.put(os.path.join(home, rel), data)
        stdin = c["stdin"]
        stdin = "" if stdin is None else stdin if isinstance(stdin, str) else json.dumps(stdin)
        hook = os.path.join(self.homes[c["rt"]], "hooks", "runtime-gate.py")
        done = subprocess.run([sys.executable, hook] + [self.fill(a) for a in c["argv"]], input=self.fill(stdin), env=env,
                              cwd=self.work, capture_output=True, text=True, timeout=60, check=False)
        return done.returncode, done.stdout, done.stderr, self.read(os.path.join(home, "state", "runtime-gate.json")), self.read(self.journal)

    @staticmethod
    def read(path):
        try:
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
        except OSError:
            return None
        try:
            return json.dumps(json.loads(text), sort_keys=True)
        except ValueError:
            return text


class Normaliser:
    """The NORMALISE rules of the module docstring."""

    def __init__(self, tmp):
        self.tmp, self.now = tmp, time.time()
        self.host = socket.gethostname().split(".")[0]

    def stamp(self, match):
        text = match.group(0)
        value = float(text) if text.isdigit() else datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc).timestamp()
        offset = value - self.now
        return "<now%+d>" % (round(offset / 300) * 300) if -3600 <= offset <= 172800 else text

    def __call__(self, text):
        for root in sorted({self.tmp, os.path.realpath(self.tmp)}, key=len, reverse=True):
            text = text.replace(root, "<TMP>")
        text = text.replace("tester@%s" % self.host, "tester@<HOST>")
        return STAMP.sub(self.stamp, text)


class TestRuntimeGateCharacterization(unittest.TestCase):
    def test_every_case_is_byte_identical_to_the_golden(self):
        tmp = tempfile.mkdtemp()
        try:
            rig, norm, out = Rig(tmp), Normaliser(tmp), []
            for c in cases():
                code, stdout, stderr, state, journal = rig.run(c)
                out.append("### %s\nexit: %d\nstdout: %s\nstderr: %s\nstate: %s\njournal: %s\n" % (
                    c["name"], code, json.dumps(stdout), json.dumps(stderr), "absent" if state is None else state,
                    json.dumps((journal or "").splitlines())))
            got = norm("\n".join(out))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        self.assertGreaterEqual(got.count("### "), 60)
        if UPDATE:
            os.makedirs(os.path.dirname(GOLDEN), exist_ok=True)
            with open(GOLDEN, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(got)
            return
        self.assertTrue(os.path.exists(GOLDEN), "no golden; UPDATE_GOLDENS=1 writes it")
        with open(GOLDEN, encoding="utf-8", newline="") as fh:
            want = fh.read()
        if got != want:
            diff = difflib.unified_diff(want.split("\n"), got.split("\n"), "golden", "now", lineterm="", n=0)
            self.fail("runtime-gate behaviour moved:\n" + "\n".join(list(diff)[:60]))


if __name__ == "__main__":
    unittest.main()
