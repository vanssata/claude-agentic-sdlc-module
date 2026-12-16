"""Claude Code side of the runtime gate: the Agent launch rewrite (fable -> opus), the StopFailure and
PostToolUse records, and the statusline hook.

Moved from hooks/runtime-gate.py in WP6 (small-oop-modules), unchanged.
"""
import json
import os
import re
import time
from guard.runtime_conf import CFG, profile_fable
from guard.runtime_store import active, hhmm, last_launch, mark, note_launch, respond, transcript_tail
from guard.runtime_task import journal_fallback
from guard.runtime_quota import record_quota, reset_epoch


# Until this Claude Code version CLAUDE_CODE_SUBAGENT_MODEL overrode the call's own
# `model` and the frontmatter; since it, the variable is only the fallback after them.
ENV_FIRST_BEFORE = (2, 1, 251)


def is_fable(model):
    return isinstance(model, str) and "fable" in model.lower()


def frontmatter_model(path):
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read(8192)
    except OSError:
        return None
    if not text.startswith("---"):
        return ""
    head = text.split("\n---", 1)[0]
    m = re.search(r"(?m)^model:\s*([^\s#]+)", head)
    return m.group(1) if m else ""


def claude_code_version(path):
    """The Claude Code version that wrote the transcript, as a tuple, or None.
    Hooks get no version field and no documented version variable; every
    transcript record carries the `version` of the Claude Code that wrote it."""
    for line in reversed(transcript_tail(path)):
        if '"version"' not in line:
            continue
        try:
            version = json.loads(line).get("version")
        except (ValueError, AttributeError, RecursionError):
            continue
        m = re.match(r"(\d+)\.(\d+)\.(\d+)", version) if isinstance(version, str) else None
        if m:
            return tuple(int(part) for part in m.groups())
    return None


def definition_model(tool_input, cwd):
    """The `model:` of the agent's definition, project before user; "" when it
    has none or inherits."""
    name = tool_input.get("subagent_type") or "general-purpose"
    if re.fullmatch(r"[A-Za-z0-9_.-]+", name):
        dirs = [os.environ.get("CLAUDE_PROJECT_DIR", ""), cwd]
        candidates = [os.path.join(d, ".claude", "agents", f"{name}.md") for d in dirs if d]
        candidates.append(os.path.join(CFG.HOME, "agents", f"{name}.md"))
        for path in candidates:
            model = frontmatter_model(path)
            if model is None:
                continue                        # no definition here, look further
            if model and model != "inherit":
                return model
            break
    return ""


def agent_model(tool_input, payload, guess=True):
    """The model an Agent call will run on, in Claude Code's order: the call's
    own `model`, then the definition's frontmatter (project before user), then
    CLAUDE_CODE_SUBAGENT_MODEL. Before Claude Code 2.1.251 the variable came
    first and overrode both; the version is read from the payload's transcript,
    and only when the variable and the rest disagree about Fable.

    With no readable version, rerouting guesses the current order: the old
    order would let a pinned Fable agent launch while Fable is unavailable and
    turn a Sonnet call into an Opus one, while a wrong guess of the current one
    costs nothing - an old Claude Code lets the variable override the rewritten
    `model` just as it overrode the original. Recording does not guess
    (`guess=False` answers ""): blaming Fable for an agent the variable sent
    elsewhere would close the gate on a healthy Fable."""
    env = os.environ.get("CLAUDE_CODE_SUBAGENT_MODEL", "")
    own = tool_input.get("model") or definition_model(tool_input, payload.get("cwd") or "")
    if not env or not own:
        return env or own
    if is_fable(env) != is_fable(own):
        version = claude_code_version(payload.get("transcript_path"))
        if version is None and not guess:
            return ""
        if version is not None and version < ENV_FIRST_BEFORE:
            return env
    return own


def claude_pre_tool_use(payload):
    tool_input = payload.get("tool_input")
    if payload.get("tool_name") != "Agent" or not isinstance(tool_input, dict):
        return
    if tool_input.get("subagent_type") == "fork":   # forks ignore `model`
        return
    if not is_fable(agent_model(tool_input, payload)):
        return

    rec = active()
    if rec is None:
        note_launch()
        return

    name = tool_input.get("subagent_type") or "general-purpose"
    why = f"Fable is unavailable ({rec.get('reason', 'unknown')}) until {hhmm(float(rec['until']))}"
    journal_fallback(payload, name, agent_model(tool_input, payload), CFG.FALLBACK, rec)
    respond({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "permissionDecisionReason": f"runtime-gate: {why}; {name} runs on {CFG.FALLBACK}",
            "updatedInput": {**tool_input, "model": CFG.FALLBACK},
            "additionalContext": (
                f"runtime-gate routed this {name} agent to {CFG.FALLBACK}: {why}. "
                f"Its answer is {CFG.FALLBACK}'s, not Fable's. "
                "`~/.claude/hooks/runtime-gate.py clear` re-enables Fable early."
            ),
        }
    })


def claude_post_tool_use(payload):
    tool_input = payload.get("tool_input")
    response = payload.get("tool_response")
    if payload.get("tool_name") != "Agent" or not isinstance(tool_input, dict) \
            or not isinstance(response, dict):
        return
    if not is_fable(agent_model(tool_input, payload, guess=False)):
        return
    resolved = response.get("resolvedModel") or ""
    used = [m for m in (response.get("modelsUsed") or []) if isinstance(m, str)]
    if (resolved and not is_fable(resolved)) or any(not is_fable(m) for m in used):
        mark(time.time() + CFG.OVERLOAD_TTL, "fell back from Fable", "PostToolUse")


def last_transcript_model(path):
    for line in reversed(transcript_tail(path)):
        try:
            model = (json.loads(line).get("message") or {}).get("model")
        except (ValueError, AttributeError, RecursionError):
            continue
        if isinstance(model, str) and model and not model.startswith("<"):
            return model
    return ""


def claude_stop_failure(payload):
    error = payload.get("error")
    if error not in CFG.TTL_BY_ERROR:
        return
    text = " ".join(str(payload.get(k) or "") for k in ("error_details", "last_assistant_message"))
    agent_type = payload.get("agent_type")
    fable_involved = (
        "fable" in text.lower()
        or is_fable(payload.get("model"))
        or (isinstance(agent_type, str)
            and is_fable(agent_model({"subagent_type": agent_type}, payload, guess=False)))
        or is_fable(last_transcript_model(payload.get("agent_transcript_path")
                                          or payload.get("transcript_path")))
        or time.time() - last_launch() <= CFG.LAUNCH_WINDOW
    )
    if fable_involved:
        mark(time.time() + CFG.TTL_BY_ERROR[error], error, "StopFailure")


def statusline(payload):
    limits = payload.get("rate_limits") or {}
    week = limits.get("seven_day") or {}
    five = limits.get("five_hour") or {}
    pct = week.get("used_percentage")
    record_quota(pct, five.get("used_percentage"), reset_epoch(week.get("resets_at")), "statusline")
    try:
        with open(os.path.join(CFG.HOME, "riskrails", "profile.json"), encoding="utf-8") as fh:
            modern = json.load(fh).get("routing_version") == 2
    except (OSError, ValueError, AttributeError):
        modern = False
    if modern:
        return  # The overall weekly reading is not attributable to Fable.
    if pct is None or float(pct) < CFG.WEEKLY_PCT or not profile_fable(CFG.HOME):
        return
    until = reset_epoch(week.get("resets_at"))
    if not until or until <= time.time():
        until = time.time() + CFG.LIMIT_TTL
    mark(until, f"weekly limit {float(pct):.0f}% used", "statusline")
