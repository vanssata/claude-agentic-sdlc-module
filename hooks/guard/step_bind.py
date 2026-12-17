"""Binds a worker to its step when it starts, and adds the step's brief to its context.

The session names the step in the spawn: Claude Code, the first line of the prompt is `RR-STEP: <id>`;
Codex, `task_name` is `rr_step_<id>` (the message itself reaches the hook encrypted).

PreToolUse of the spawn (bind_spawn) checks that the step is dispatched and writes
.ai/state/agent-pending.json {task_id, step_id, agent_type, at}. SubagentStart (bind_start) turns it
into .ai/state/agent-<agent_id>.json {task_id, step_id} and runs `state.py worker-brief --step <id>`.
Both halves run under the gate's own state lock (runtime_store.locked(), not re-entrant: never nested).
With no task, no dispatched step or no step named, a spawn passes as before (except rule 4 below).
"""
import json
import os
import re
import subprocess
import sys
import time
from guard.runtime_codex import agent_name, is_agent_event
from guard.runtime_conf import CFG
from guard.runtime_store import locked, respond
from guard.runtime_task import project_task, state_script, store_json

PENDING = "agent-pending.json"
FRESH = 30                                      # seconds a pending file blocks the next spawn
BRIEF_TIMEOUT = 3.5                             # the hook's own limit is 5 s
AGENT_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
STEP_LINE = re.compile(r"RR-STEP:[ \t]*(\S+)[ \t]*\Z")
TASK_NAME = "rr_step_"


def read_state(root):
    """The task state: state.json, else the database `hot` slot; {} when neither is readable."""
    try:
        with open(os.path.join(root, ".ai", "state", "state.json"), encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        data = store_json(root, "state")
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def step_list(root):
    steps = read_state(root).get("steps")
    return [s for s in steps if isinstance(s, dict) and isinstance(s.get("id"), str)] if isinstance(steps, list) else []


def dispatched(step):
    return bool(step.get("started_at")) and step.get("status") != "done"


def task_name(step_id):
    return TASK_NAME + re.sub(r"[^a-z0-9]", "_", step_id.lower())


def is_spawn(payload):
    if CFG.RUNTIME == "claude":
        return payload.get("tool_name") == "Agent"
    return is_agent_event(payload)


def spawn_type(tool_input):
    """The agent type of a spawn: the named agent, else the runtime's default one."""
    if CFG.RUNTIME == "claude":
        return tool_input.get("subagent_type") or "general-purpose"
    return agent_name(tool_input) or "default"


def start_type(payload):
    # Codex names an agent spawned without a type `default` at SubagentStart (seen live in 0.178.0).
    return payload.get("agent_type") or ("general-purpose" if CFG.RUNTIME == "claude" else "default")


def named_step(payload, tool_input):
    """The step name a spawn claims ('' for none). A spawn made by a subagent claims nothing."""
    if payload.get("agent_id"):
        return ""
    if CFG.RUNTIME == "claude":
        prompt = tool_input.get("prompt")
        first = prompt.split("\n", 1)[0].rstrip("\r") if isinstance(prompt, str) else ""
        match = STEP_LINE.match(first)
        return match.group(1) if match else ""
    name = tool_input.get("task_name")
    return name if isinstance(name, str) and name.startswith(TASK_NAME) and len(name) > len(TASK_NAME) else ""


def read_pending(path):
    """(record or None, fresh): a missing, unreadable or malformed file is no record."""
    try:
        with open(path, encoding="utf-8") as fh:
            rec = json.load(fh)
        at = float(rec["at"])
        return rec, 0 <= time.time() - at < FRESH
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return None, False


def deny(reason):
    respond({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                    "permissionDecisionReason": "step-bind: " + reason}})
    return True


def resolve(name, steps, task):
    """(step id, None) for a dispatched step, else (None, the reason to deny)."""
    if CFG.RUNTIME == "claude":
        found = [s for s in steps if s["id"] == name]
    else:
        found = [s for s in steps if task_name(s["id"]) == name]
    live = [s["id"] for s in steps if dispatched(s)]
    fix = "Dispatched steps: %s. Dispatch the step with `state.py step-start <id>`, then spawn again." \
          % (", ".join(live) or "none")
    if not found:
        return None, "%s is not a step of task %s. %s" % (name, task, fix)
    ready = [s for s in found if dispatched(s)]
    if len(ready) > 1:
        return None, "dispatched steps %s map to the one task name %s; finish one of them first." \
                     % (", ".join(s["id"] for s in ready), name)
    if not ready:
        return None, "step %s is %s. %s" % (found[0]["id"], "already done" if found[0].get("status") == "done"
                                            else "not dispatched", fix)
    return ready[0]["id"], None


def bind_spawn(payload):
    """PreToolUse of a spawn. True when it was denied (the caller then skips the reroute and the budgets)."""
    tool_input = payload.get("tool_input")
    if not is_spawn(payload) or not isinstance(tool_input, dict):
        return False
    root, task = project_task(payload.get("cwd"))
    if not root:
        return False
    steps = step_list(root)
    if not any(dispatched(s) for s in steps):
        return False
    name = named_step(payload, tool_input)
    agent = spawn_type(tool_input)
    path = os.path.join(root, ".ai", "state", PENDING)
    if not name and not os.path.lexists(path):
        return False                            # nothing is being bound: no lock needed
    with locked():
        rec, fresh = read_pending(path)
        if not name:
            if rec is None or rec.get("agent_type") != agent:
                return False
            if fresh:
                return deny("another %s agent is being bound to step %s; spawn it again in a moment."
                            % (agent, rec.get("step_id")))
            remove(path)                        # this agent must not inherit the stale binding
            return False
        step_id, why = resolve(name, steps, task)
        if why:
            return deny(why)
        if fresh:
            return deny("another agent is being bound to step %s; spawn it again in a moment."
                        % rec.get("step_id"))
        remove(path)
        try:
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except OSError:
            return deny("the binding file could not be created; spawn it again.")
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"task_id": task, "step_id": step_id, "agent_type": agent, "at": time.time()}, fh)
    return False


def remove(path):
    try:
        os.unlink(path)
    except OSError:
        pass


def claim(root, task, payload):
    """Under the lock: (step id, None) when the pending file binds this agent (its file is written);
    (None, why) when a pending binding of this task could not be claimed; (None, None) when there is none."""
    agent_id = payload.get("agent_id")
    agent = start_type(payload)
    state = os.path.join(root, ".ai", "state")
    steps = step_list(root)
    with locked():
        rec, _ = read_pending(os.path.join(state, PENDING))
        if not isinstance(rec, dict) or rec.get("task_id") != task:
            return None, None
        step_id = rec.get("step_id")
        if rec.get("agent_type") != agent:
            return None, "step %s waits for an agent of type %s, not of type %s" % (step_id, rec.get("agent_type"), agent)
        if not isinstance(agent_id, str) or not AGENT_ID.fullmatch(agent_id):
            return None, "the agent id is not usable"
        if not any(s["id"] == step_id and dispatched(s) for s in steps):
            return None, "step %s is no longer dispatched" % step_id
        try:
            fd = os.open(os.path.join(state, "agent-%s.json" % agent_id), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"task_id": task, "step_id": step_id}, fh)
        except OSError:
            return None, "the binding file could not be written"
        remove(os.path.join(state, PENDING))
    return step_id, None


def brief(root, step_id):
    """(the brief, None), or (None, the short reason it could not be built)."""
    here = os.path.join(os.path.dirname(os.path.abspath(CFG.ENTRY)), "..", "skills", "ai-task", "state.py")
    script = next((p for p in (here, state_script()) if p and os.path.isfile(p)), None)
    if script is None:
        return None, "state.py was not found"
    try:
        run = subprocess.run([sys.executable, script, "--root", root, "worker-brief", "--step", step_id],
                             stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=BRIEF_TIMEOUT,
                             check=False)
    except subprocess.TimeoutExpired:
        return None, "worker-brief timed out"
    except (OSError, ValueError, subprocess.SubprocessError):
        return None, "worker-brief could not run"
    if run.returncode != 0:
        return None, "worker-brief exited %d" % run.returncode
    if not run.stdout.strip():
        return None, "worker-brief printed nothing"
    return run.stdout, None


def bind_start(payload):
    """SubagentStart: bind the agent to the pending step and add the step's brief to its context."""
    root, task = project_task(payload.get("cwd"))
    if not root:
        return
    step_id, why = claim(root, task, payload)
    if step_id is None:
        if why:                                 # an agent of another type may start between the halves
            respond({"hookSpecificOutput": {"hookEventName": "SubagentStart", "additionalContext": (
                "If you were sent to do a step of task %s (the first line of your prompt is `RR-STEP: <id>`, "
                "or you were spawned as `rr_step_<id>`), you were not bound to it (%s). Do not edit any file. "
                "Reply with BLOCKED and this reason. Otherwise ignore this note." % (task, why))}})
        return
    text, why = brief(root, step_id)
    if why:
        text = ("The brief of step %s could not be built (%s). Do not edit any file. "
                "Reply with BLOCKED and this reason." % (step_id, why))
    respond({"hookSpecificOutput": {"hookEventName": "SubagentStart", "additionalContext": text}})
