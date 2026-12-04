"""Budgets of the runtime gate: the tier table, the launch tier of an agent and the EXPERT budget that
asks (or, unattended, explains) in PreToolUse:Agent.

Moved from hooks/runtime-gate.py in WP6 (small-oop-modules), unchanged.
"""
import os
from guard.runtime_conf import CFG
from guard.runtime_store import RESPONSE, load, locked, profile, respond, save
from guard.runtime_task import project_task
from guard.runtime_claude import agent_model
from guard.runtime_codex import agent_name, is_agent_event, launch_model


TIERS = ("EXPERT", "STRONG", "BALANCED", "FAST")


def model_tier(model, tiers):
    """The tier a model belongs to on this runtime, or None."""
    if not isinstance(model, str) or not model:
        return None
    if CFG.RUNTIME == "claude":
        low = model.lower()
        for word, tier in (("fable", "EXPERT"), ("opus", "STRONG"), ("sonnet", "BALANCED"), ("haiku", "FAST")):
            if word in low:
                return tier
        return None
    for tier in TIERS:
        if (tiers.get(tier) or {}).get("model") == model:
            return tier
    return None


def launch_tier(tool_input, payload, tiers):
    """Claude Code: an explicit model on the call wins; then the agent's name in
    the tier lists; then the model its definition pins. Codex: the model the
    launch resolves to (a role's pin beats the call's `model`), named by the
    tier list when that tier pins the same model — FAST and BALANCED can share
    one — so a project file that re-pins a listed role is rated by its pin."""
    if CFG.RUNTIME == "codex":
        name = agent_name(tool_input)
        model = launch_model(tool_input, payload.get("cwd"))
        for tier in TIERS:
            listed = (tiers.get(tier) or {})
            if name and name in (listed.get("agents") or []) and (not model or listed.get("model") == model):
                return tier
        return model_tier(model, tiers)
    own = tool_input.get("model")
    if own:
        return model_tier(own, tiers)
    name = tool_input.get("subagent_type") or ""
    for tier in TIERS:
        if name in ((tiers.get(tier) or {}).get("agents") or []):
            return tier
    return model_tier(agent_model(tool_input, payload), tiers)


def ai_unattended():
    """AI_UNATTENDED is set when it is non-empty and not 0, false or no (case
    and blanks ignored): one rule in every reader (risk 0587)."""
    return os.environ.get("AI_UNATTENDED", "").strip().lower() not in ("", "0", "false", "no")


def unattended():
    """Nobody can answer an ask: AI_UNATTENDED set (ai_unattended), or Claude
    Code's own CLAUDE_CODE_SESSION_ATTENDED=0 (set by `claude -p` and the SDK).
    Unset — an older Claude Code — still asks. dialog.json background_sessions
    is the dialog's opt-in only: this gate still treats ATTENDED=0 as unattended."""
    return ai_unattended() or os.environ.get("CLAUDE_CODE_SESSION_ATTENDED") == "0"


def will_ask():
    return CFG.RUNTIME == "claude" and not unattended()


def ask_or_explain(reason):
    """Ask on Claude Code; Codex cannot ask and an unattended run has nobody
    to answer, so there the launch goes through with the reason in context."""
    if will_ask():
        respond({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                                        "permissionDecisionReason": f"runtime-gate: {reason}"}})
    else:
        respond({"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext":
                 f"runtime-gate: {reason}. It runs anyway ({'unattended' if CFG.RUNTIME == 'claude' else 'Codex cannot ask'}); "
                 "say so when you report it."}})


def budget_pre_tool_use(payload):
    tool_input = payload.get("tool_input")
    agent_call = payload.get("tool_name") == "Agent" if CFG.RUNTIME == "claude" else is_agent_event(payload)
    if not agent_call or not isinstance(tool_input, dict) or tool_input.get("subagent_type") == "fork":
        return
    if CFG.RUNTIME == "codex":                      # rate the launch Codex will make: the reroute's, if any
        tool_input = (RESPONSE.get("hookSpecificOutput") or {}).get("updatedInput") or tool_input
    prof = profile()
    budgets = prof.get("budgets")
    if not isinstance(budgets, dict):
        return                                  # no plan tables: no budget
    tier = launch_tier(tool_input, payload, prof.get("tiers") or {})
    plan = prof.get("label") or prof.get("plan") or "this plan"
    reasons = []

    if tier != "EXPERT":
        return
    task = project_task(payload.get("cwd"))[1]
    used = 0
    if task:
        with locked():                          # one read and one write: parallel launches see each other
            data = load()
            counts = data.get("expert_launches") if isinstance(data.get("expert_launches"), dict) else {}
            used = int(counts.get(task, 0))
            counts[task] = used + 1
            data["expert_launches"] = counts
            save(data)
    expert = budgets.get("expert") or {}
    limit = int(expert.get("max_per_task") or 0)
    if not expert.get("without_asking"):
        reasons.append(f"EXPERT agents run only when asked on {plan}")
    elif task and limit and used >= limit:
        reasons.append(f"task {task} already launched {used} EXPERT agent(s), the {plan} budget is {limit}")
    if reasons:
        ask_or_explain("; ".join(reasons))
