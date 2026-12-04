"""Codex side of the runtime gate: the signals of an unusable EXPERT model, the agent-launch
rewrite to the STRONG twin, and the SubagentStop, PostToolUse and missed-reroute records.

Moved from hooks/runtime-gate.py in WP6 (small-oop-modules), unchanged.
"""
import json
import os
import re
import time
from guard.runtime_conf import CFG
from guard.runtime_store import active, hhmm, last_launch, mark, note_launch, respond
from guard.runtime_task import fallback_reason, journal_event, journal_fallback
from guard.runtime_quota import refresh_codex_quota


# Explicit capacity and availability signals only. Each one names a condition
# under which the model could not run at all; none of them describes an answer
# the model gave. `error`/`failed` alone is not enough on purpose.
SIGNALS = (
    (re.compile(r"rate[ _-]?limit|429\b|too many requests|usage limit reached|"
                r"quota (?:exceeded|exhausted)|insufficient_quota", re.I), "rate_limit", "TTL"),
    (re.compile(r"model[ _-]?not[ _-]?found|unknown model|unsupported model|"
                r"model_unavailable|model is (?:currently )?unavailable|"
                r"does not have access to (?:the )?model|no access to model", re.I),
     "model_unavailable", "NOT_FOUND_TTL"),
    (re.compile(r"\b(?:overloaded|capacity (?:exceeded|unavailable)|service unavailable|503)\b", re.I),
     "overloaded", "TTL"),
)


# Codex multi-agent v1 calls the tool `spawn_agent`; v2 puts it in the
# `collaboration` namespace and hooks see `collaborationspawn_agent` (namespace +
# name, no separator), so a name is an agent launch when it ends in spawn_agent.
AGENT_TOOLS = {"agent", "task"}


AGENT_NAME_KEYS = ("agent_type", "subagent_type", "agent", "agent_name", "name", "type")


# The values SpawnAgentArgs.reasoning_effort accepts; anything else fails the spawn.
EFFORTS = {"minimal", "low", "medium", "high", "xhigh"}


def is_expert(model):
    return isinstance(model, str) and CFG.EXPERT.lower() in model.lower()


def toml_field(text, key):
    match = re.search(r"(?m)^\s*%s\s*=\s*[\"']([^\"']+)[\"']" % re.escape(key), text or "")
    return match.group(1) if match else None


def agent_files(name, cwd=None):
    """The text of each custom agent file Codex could load for `name`, nearest
    first: `.codex/agents` at cwd and every directory above it, then the
    personal one — project agents win over personal ones, the way Codex layers
    config. The walk stops at the first directory holding `.git`."""
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.-]+", name or ""):
        return
    here = os.path.abspath(cwd) if isinstance(cwd, str) and cwd else os.getcwd()
    roots = []
    while True:                                 # up to the project root, as Codex layers it
        roots.append(os.path.join(here, ".codex", "agents"))
        parent = os.path.dirname(here)
        if parent == here or os.path.exists(os.path.join(here, ".git")):
            break
        here = parent
    roots.append(os.path.join(CFG.HOME, "agents"))
    for root in dict.fromkeys(roots):
        try:
            with open(os.path.join(root, f"{name}.toml"), encoding="utf-8") as fh:
                yield fh.read(16384)
        except OSError:
            continue


def agent_file_model(name, cwd=None):
    """The `model` pinned by a custom agent file, or None when there is none."""
    return next((m for m in map(lambda t: toml_field(t, "model"), agent_files(name, cwd)) if m), None)


def strong_twin(name, cwd=None):
    """(`<name>-strong`, its pinned model) when that twin exists as Codex would
    register it — its file declares that name — and pins a model below EXPERT;
    else None. Rewriting agent_type to a role Codex does not know fails the spawn."""
    twin = f"{name}-strong"
    for text in agent_files(twin, cwd):
        model = toml_field(text, "model")
        if toml_field(text, "name") == twin and model and not is_expert(model):
            return twin, model
        return None
    return None


def config_default_model():
    try:
        with open(os.path.join(CFG.HOME, "config.toml"), encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return ""
    match = re.search(r"(?m)^\s*default_subagent_model\s*=\s*[\"']([^\"']+)[\"']", text)
    return match.group(1) if match else ""


def agent_name_key(tool_input):
    """(the key the call named its agent with, the name), or (None, "")."""
    for key in AGENT_NAME_KEYS:
        value = tool_input.get(key)
        if isinstance(value, str) and value:
            return key, value
    return None, ""


def agent_name(tool_input):
    return agent_name_key(tool_input)[1]


def launch_model(tool_input, cwd=None):
    """The model a Codex spawn will run on, in Codex's own order: the named
    role's pinned model (applied after the call's, so it wins), else the call's
    `model`, else the configured subagent default."""
    own = tool_input.get("model")
    return (agent_file_model(agent_name(tool_input), cwd)
            or (own if isinstance(own, str) and own else "")
            or config_default_model())


def is_agent_event(payload):
    name = (payload.get("tool_name") or "").lower()
    return name in AGENT_TOOLS or name.endswith("spawn_agent")


def classify(text):
    """(reason, ttl) for an explicit availability failure, or None."""
    if not text:
        return None
    for pattern, reason, ttl in SIGNALS:
        if pattern.search(text):
            return reason, (CFG.NOT_FOUND_TTL if ttl == "NOT_FOUND_TTL" else CFG.LIMIT_TTL)
    return None


def texts(*values):
    out = []
    for value in values:
        if isinstance(value, str):
            out.append(value)
        elif isinstance(value, (dict, list)):
            try:
                out.append(json.dumps(value))
            except (TypeError, ValueError):
                pass
    return " ".join(out)


def codex_pre_tool_use(payload):
    """While EXPERT is out, move an EXPERT launch to STRONG in the one way Codex
    honours: (a) a role that pins EXPERT becomes its `-strong` twin (agent_type
    is rewritten; the call's `model` could not beat the role's pin); (b) a launch
    no role pins gets `model` and `reasoning_effort`; (c) anything else is
    explained, not rewritten — and says so."""
    tool_input = payload.get("tool_input")
    if not is_agent_event(payload) or not isinstance(tool_input, dict):
        return
    try:
        refresh_codex_quota()
    except (OSError, ValueError):
        pass
    cwd = payload.get("cwd")
    key, name = agent_name_key(tool_input)
    pinned = agent_file_model(name, cwd)
    model = launch_model(tool_input, cwd)
    if not is_expert(model):
        return

    rec = active()
    if rec is None:
        note_launch()
        return

    label = name or "the expert agent"
    why = f"{CFG.EXPERT} is unavailable ({rec.get('reason', 'unknown')}) until {hhmm(float(rec['until']))}"
    rest = {k: v for k, v in tool_input.items() if k != "model_reasoning_effort"}
    twin = strong_twin(name, cwd) if pinned else None
    updated = to = via = not_why = None
    if CFG.MODE != "rewrite":
        not_why = f"AI_RUNTIME_GATE_MODE={CFG.MODE}"
    elif pinned and twin:
        updated, to, via = {**rest, key: twin[0]}, twin[1], f" as {twin[0]}"
    elif pinned:
        not_why = (f"{name} pins {pinned} in its agent file, which Codex applies over the call's model, "
                   f"and there is no usable {name}-strong twin: one whose file declares that name and pins a model below {CFG.EXPERT}")
    else:
        updated, to, via = {**rest, "model": CFG.FALLBACK}, CFG.FALLBACK, ""
        updated.pop("reasoning_effort", None)
        if CFG.FALLBACK_EFFORT in EFFORTS:
            updated["reasoning_effort"] = CFG.FALLBACK_EFFORT

    out = {"hookSpecificOutput": {"hookEventName": "PreToolUse"}}
    if updated is not None:
        journal_fallback(payload, label, model, to, rec)
        out["hookSpecificOutput"]["permissionDecision"] = "allow"
        out["hookSpecificOutput"]["updatedInput"] = updated
        context = (f"runtime-gate: {why}. {label} runs on {to}{via} instead, so its answer is "
                   f"{to}'s, not {CFG.EXPERT}'s. Say so when you report it. ")
    else:
        context = (f"runtime-gate: {why}. {label} is not rerouted ({not_why}): it runs on {CFG.EXPERT} "
                   "and may fail the same way. Say so when you report it. ")
    out["hookSpecificOutput"]["additionalContext"] = context + "`runtime-gate.py clear` re-enables the expert model early."
    respond(out)


def codex_post_tool_use(payload):
    tool_input = payload.get("tool_input")
    if not is_agent_event(payload) or not isinstance(tool_input, dict):
        return
    if not is_expert(launch_model(tool_input, payload.get("cwd"))):
        return
    hit = classify(texts(payload.get("tool_response")))
    if hit:
        mark(time.time() + hit[1], hit[0], "PostToolUse")


def codex_subagent_stop(payload):
    text = texts(payload.get("last_assistant_message"), payload.get("error"),
                 payload.get("error_details"), payload.get("stopReason"))
    hit = classify(text)
    if not hit:
        return
    # Attribute the failure before acting on it: a rate limit reported by a Terra
    # agent says nothing about the expert model.
    agent_type = payload.get("agent_type")
    involved = (
        CFG.EXPERT.lower() in text.lower()
        or is_expert(payload.get("model"))
        or is_expert(agent_file_model(agent_type, payload.get("cwd")) or "")
        or time.time() - last_launch() <= CFG.LAUNCH_WINDOW
    )
    if involved:
        mark(time.time() + hit[1], hit[0], "SubagentStop")


def codex_missed_reroute(payload):
    """Backstop: a child that resolved to EXPERT while EXPERT is out was not
    rerouted (an untrusted hook entry, a missing twin, a shape the gate does not
    know). SubagentStart cannot stop it; it can only tell the child, and the
    journal keeps the miss."""
    model = payload.get("model")
    rec = active() if is_expert(model) and CFG.MODE == "rewrite" else None   # context mode chose not to reroute
    if rec is None:
        return
    name = payload.get("agent_type") or "this agent"
    journal_event(payload, "missed_reroute", {"agent": name, "model": model, "reason": fallback_reason(rec)})
    respond({"hookSpecificOutput": {"hookEventName": "SubagentStart", "additionalContext": (
        f"runtime-gate: you run on {model}, which is unavailable ({rec.get('reason', 'unknown')}) until "
        f"{hhmm(float(rec['until']))}; this launch was not rerouted to {CFG.FALLBACK}. If you hit a rate limit "
        "or an unavailable model, stop and say so instead of retrying.")}})
