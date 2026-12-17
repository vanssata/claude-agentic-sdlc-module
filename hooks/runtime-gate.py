#!/usr/bin/env python3
"""Runtime gate: one hook for both runtimes (Claude Code and Codex).

The most capable model of a plan can stop serving an account — a rate limit, a
used-up usage limit, a model the account cannot reach — and the runtime's own
fallback does not cover those: the agent ends with an error and the next launch
hits the same wall. The gate records the outage and, while the record lives,
sends launches of that model to the next tier down.

Claude Code (model: fable -> opus):
  StopFailure (rate_limit|model_not_found)  records that Fable is unavailable
  PostToolUse:Agent                         records a Fable agent that fell back (overload), briefly
  PreToolUse:Agent                          while a record is live, rewrites model fable -> opus
  statusline [--context] [--then <command>] records it when the weekly limit is nearly used, prints
                                            the model and the context use with --context, then runs
                                            the user's own statusline command on the same input

Codex (EXPERT model -> STRONG model); an agent launch is `spawn_agent`, or
`collaborationspawn_agent` under multi-agent v2:
  SubagentStop (rate limit / model unavailable)  records that EXPERT is unusable
  PostToolUse (same signals in the result)       records it too
  PreToolUse         while a record is live, reroutes an EXPERT launch to STRONG:
                     a role pinning EXPERT becomes its `<role>-strong` twin
                     (agent_type is rewritten: a role's pinned model beats the
                     call's), a launch no role pins gets `model` and
                     `reasoning_effort`; anything else, and MODE=context, is
                     explained as not rerouted
  SubagentStart      a child that resolved to EXPERT during an outage was missed:
                     journaled as `missed_reroute`, and the child is told

Budgets (from <home>/riskrails/profile.json; no profile, no budget):
  PreToolUse:Agent   an EXPERT launch without `expert.without_asking`, or past
                     `expert.max_per_task` for the task in flight, asks on Claude
                     Code; Codex cannot ask, so there — and under AI_UNATTENDED=1
                     or `claude -p` (CLAUDE_CODE_SESSION_ATTENDED=0) — it allows
                     and explains. Parallel agents are not counted: the fan-out
                     budget went with redesign 2.4, and Claude Code's
                     SubagentStart/SubagentStop reach the gate as no-ops
A rewrite made while a task is in flight is journaled as `model_fallback`
through that project's state.py.

Step binding (guard/step_bind.py; only while a step of the task in flight is dispatched):
  PreToolUse:Agent   a spawn naming its step (prompt line `RR-STEP: <id>` on Claude Code, task_name
                     `rr_step_<id>` on Codex) writes .ai/state/agent-pending.json; it is denied when the
                     step is unknown, done or not dispatched, or another spawn is still being bound
  SubagentStart      binds the agent: .ai/state/agent-<agent_id>.json, and adds the output of
                     `state.py worker-brief --step <id>` to the worker's context

A record expires on its own. The gate always exits 0, any error inside it fails open (the call
goes through unchanged), and it denies only a spawn that breaks the step binding.

  runtime-gate.py status | quota [--json] | clear | set <seconds> [reason]
                  | statusline [--context] [--then <cmd>]

Quota (advice only, it never refuses anything): Claude Code's comes from the
statusline payload, Codex's from the newest rollout's token_count event. Both
are stored in the state file; `quota --json` prints
{runtime, weekly_pct, five_hour_pct, resets_at, seen_at, source, stale}.

The runtime is the home the hook runs from (~/.codex/hooks -> Codex, anything
else -> Claude Code). State lives in <home>/state/runtime-gate.json.

Environment:
AI_RUNTIME_GATE=off disables every check;
AI_RUNTIME_GATE_STATE, _TTL, _NOT_FOUND_TTL, _OVERLOAD_TTL, _LAUNCH_WINDOW,
_WEEKLY_PCT, _FALLBACK, _EXPERT, _FALLBACK_EFFORT, _MODE tune it.

This file is the entry; the work lives in the guard/runtime_*.py modules beside it.
"""
import json
import os
import shutil
import subprocess
import sys
import time

try:
    if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from guard.runtime_budget import budget_pre_tool_use
    from guard.runtime_claude import claude_post_tool_use, claude_pre_tool_use, claude_stop_failure, statusline
    from guard.runtime_codex import codex_missed_reroute, codex_post_tool_use, codex_pre_tool_use, codex_subagent_stop
    from guard.runtime_conf import CFG, configure, detect_runtime, disabled
    from guard.runtime_line import SL_RESET, context_line, emit, second_line
    from guard.runtime_quota import quota
    from guard.runtime_store import RESPONSE, active, hhmm, load, locked, mark, save, subagent_start
    from guard.step_bind import bind_spawn, bind_start
except ImportError:                             # a partial copy without guard/runtime_*.py: fail open
    if __name__ == "__main__":
        sys.exit(0)
    raise

CFG.ENTRY = os.path.abspath(__file__)


def pre_tool_use(payload):
    """The step binding first (a denied spawn is neither rerouted nor counted), then the reroute and
    the budgets; each fails open on its own."""
    try:
        if bind_spawn(payload):
            return
    except Exception:  # pylint: disable=broad-exception-caught
        pass
    for step in (claude_pre_tool_use if CFG.RUNTIME == "claude" else codex_pre_tool_use, budget_pre_tool_use):
        try:
            step(payload)
        except Exception:  # pylint: disable=broad-exception-caught
            pass


def step_start(payload):
    """The step binding on SubagentStart; subagent_start does not guard its handlers, and a failure
    here must not stop the project rules from being added."""
    try:
        bind_start(payload)
    except Exception:  # pylint: disable=broad-exception-caught
        pass


# ------------------------------------------------------------------ entry points
HANDLERS = {
    "claude": {"PreToolUse": pre_tool_use, "PostToolUse": claude_post_tool_use,
               "StopFailure": claude_stop_failure,
               "SubagentStart": lambda payload: subagent_start(payload, step_start)},
    "codex": {"PreToolUse": pre_tool_use, "PostToolUse": codex_post_tool_use,
              "SubagentStart": lambda payload: subagent_start(payload, step_start, codex_missed_reroute),
              "SubagentStop": codex_subagent_stop},
}


def cli(argv):
    cmd = argv[0]
    if cmd == "status":
        rec = active()
        label = "Fable" if CFG.RUNTIME == "claude" else CFG.EXPERT
        if rec:
            print(f"active: {label} -> {CFG.FALLBACK} until {hhmm(float(rec['until']))} "
                  f"({rec.get('reason')}, from {rec.get('source')})")
        elif CFG.RUNTIME == "claude":
            print("inactive: model: fable agents run on Fable")
        else:
            print(f"inactive: EXPERT agents run on {CFG.EXPERT}")
        return 0
    if cmd == "quota":
        q = quota()
        if "--json" in argv[1:]:
            print(json.dumps(q))
        elif q["seen_at"]:
            def pct(v):
                return "?" if v is None else f"{v:.0f}%"
            print(f"quota ({CFG.RUNTIME}, from {q['source']}): weekly {pct(q['weekly_pct'])}, "
                  f"5-hour {pct(q['five_hour_pct'])}, seen {hhmm(q['seen_at'])}"
                  + (f", resets {hhmm(q['resets_at'])}" if q["resets_at"] else "")
                  + (" — stale" if q["stale"] else ""))
        else:
            print(f"quota ({CFG.RUNTIME}): unknown — no statusline or rollout seen yet")
        return 0
    if cmd == "clear":
        with locked():
            data = load()
            # running_agents and pending_launches: the agent count before
            # redesign 2.4, dropped from an older state file.
            for key in ("unavailable", "running_agents", "pending_launches"):
                data.pop(key, None)
            save(data)
        print("cleared")
        return 0
    if cmd == "set" and len(argv) >= 2 and argv[1].isdigit():
        mark(time.time() + int(argv[1]), " ".join(argv[2:]) or "manual", "cli")
        return cli(["status"])
    print("usage: runtime-gate.py status | quota [--json] | clear | set <seconds> [reason] | statusline [--context] [--then <cmd>] < json",
          file=sys.stderr)
    return 2


def statusline_main(argv):
    """`statusline [--context] [--line] [--then <command>]`: check the weekly limit,
    print the model, effort and context use with --context (cyan), the prompt line
    (user@host:cwd | branch | limits | cost) with --line, then hand the same input
    to the user's own statusline command and pass its output and exit code through.
    Neither the check nor the lines ever get in the way of the statusline."""
    data = sys.stdin.buffer.read()
    flags = set()
    while argv[1:2] in (["--context"], ["--line"]):
        flags.add(argv[1])
        argv = argv[:1] + argv[2:]
    show_context = "--context" in flags
    payload = None
    try:
        payload = json.loads(data.decode("utf-8", "replace"))
    except Exception:  # pylint: disable=broad-exception-caught  # fail open: a bad payload never breaks the statusline
        pass
    if isinstance(payload, dict) and not disabled() and CFG.RUNTIME == "claude":
        try:
            statusline(payload)
        except Exception:  # pylint: disable=broad-exception-caught  # fail open, as above
            pass
    if show_context and isinstance(payload, dict):
        try:
            line = context_line(payload)
            if line:
                emit("\033[36m%s%s" % (line, SL_RESET))
        except Exception:  # pylint: disable=broad-exception-caught  # fail open, as above
            pass
    if "--line" in flags and isinstance(payload, dict):
        try:
            emit(second_line(payload))
        except Exception:  # pylint: disable=broad-exception-caught  # fail open, as above
            pass
    if len(argv) >= 3 and argv[1] == "--then" and argv[2].strip():
        shell = shutil.which("bash") or "/bin/sh"
        sys.stdout.flush()
        return subprocess.run([shell, "-c", argv[2]], input=data, check=False).returncode
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    configure(detect_runtime())
    if argv and argv[0] == "statusline":
        return statusline_main(argv)
    if argv:
        return cli(argv)
    if disabled():
        return 0
    try:
        payload = json.load(sys.stdin)
        if not isinstance(payload, dict):
            return 0
        handler = HANDLERS[CFG.RUNTIME].get(payload.get("hook_event_name"))
        if handler:
            handler(payload)
        if RESPONSE:
            print(json.dumps(RESPONSE))
    except Exception:  # pylint: disable=broad-exception-caught
        pass                                    # fail open: never break an Agent call
    return 0


configure(detect_runtime())

if __name__ == "__main__":
    sys.exit(main())
