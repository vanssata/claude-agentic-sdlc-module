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

A record expires on its own. The gate never denies, always exits 0, and any
error inside it fails open: the call goes through unchanged.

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
"""
import contextlib
import datetime as dt
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time

try:
    import fcntl
except ImportError:                             # not POSIX: no lock, as before
    fcntl = None

# Set by configure(); module-level so the suites
# can read STATE and call mark() exactly as before.
RUNTIME = "claude"
HOME = STATE = QUOTA_STATE = ""
LIMIT_TTL = NOT_FOUND_TTL = OVERLOAD_TTL = LAUNCH_WINDOW = 0
WEEKLY_PCT = 0.0
EXPERT = FALLBACK = FALLBACK_EFFORT = MODE = ""
RESPONSE = {}
TTL_BY_ERROR = {}


def setting(name, default, runtime=None, fits=None):
    """AI_RUNTIME_GATE_<RUNTIME>_<name>, AI_RUNTIME_GATE_<name>, then the
    default. The shared name is read by both
    runtimes, so `fits` drops a value that belongs to the other one (a Codex
    model exported for Codex must not become a Claude Agent model)."""
    runtime = runtime or RUNTIME
    for key in (f"AI_RUNTIME_GATE_{runtime.upper()}_{name}", f"AI_RUNTIME_GATE_{name}"):
        value = os.environ.get(key)
        if value in (None, ""):
            continue
        if fits and key == f"AI_RUNTIME_GATE_{name}" and not fits(value):
            continue
        return value
    return default


def number_setting(name, default, kind=int):
    """A numeric setting; a value that does not parse keeps the default, so a
    typo such as TTL=30m cannot crash the gate (or the statusline it wraps)."""
    try:
        return kind(setting(name, str(default)))
    except ValueError:
        return kind(default)


CLAUDE_MODEL = re.compile(r"^(fable|opus|sonnet|haiku|claude-)", re.I)


def claude_model(value):
    return bool(CLAUDE_MODEL.match(value))


def codex_model(value):
    return not claude_model(value)


def profile_file(home):
    """<home>/riskrails/profile.json."""
    return os.path.join(home, "riskrails", "profile.json")


def profile_tier(home, tier, field, default):
    """A field of the installed plan's tier table, else the default."""
    try:
        with open(profile_file(home), encoding="utf-8") as fh:
            value = json.load(fh)["tiers"][tier][field]
        return value if isinstance(value, str) and value else default
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return default


def profile_fable(home):
    """profile.json's `fable`; True when there is no profile (an install from
    before WP5 wrapped the statusline only on a Fable install)."""
    try:
        with open(profile_file(home), encoding="utf-8") as fh:
            return bool(json.load(fh).get("fable", True))
    except (OSError, ValueError, AttributeError, RecursionError):
        return True


def configure(runtime):
    """Bind every setting for one runtime."""
    # pylint: disable=global-statement
    global RUNTIME, HOME, STATE, QUOTA_STATE, LIMIT_TTL, NOT_FOUND_TTL, OVERLOAD_TTL
    global LAUNCH_WINDOW, WEEKLY_PCT, EXPERT, FALLBACK, FALLBACK_EFFORT, MODE, TTL_BY_ERROR
    RUNTIME = runtime
    if runtime == "codex":
        HOME = os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")
    else:
        HOME = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    STATE = setting("STATE", "") or os.path.join(HOME, "state", "runtime-gate.json")
    QUOTA_STATE = STATE
    LIMIT_TTL = number_setting("TTL", 3600)
    NOT_FOUND_TTL = number_setting("NOT_FOUND_TTL", 21600)
    OVERLOAD_TTL = number_setting("OVERLOAD_TTL", 900)
    LAUNCH_WINDOW = number_setting("LAUNCH_WINDOW", 300)
    WEEKLY_PCT = number_setting("WEEKLY_PCT", 90, float)
    MODE = setting("MODE", "rewrite")
    if runtime == "codex":
        EXPERT = setting("EXPERT", profile_tier(HOME, "EXPERT", "model", "gpt-6.2-astra"), fits=codex_model)
        FALLBACK = setting("FALLBACK", profile_tier(HOME, "STRONG", "model", "gpt-6.2-sol"), fits=codex_model)
        FALLBACK_EFFORT = setting("FALLBACK_EFFORT", profile_tier(HOME, "STRONG", "effort", "high"))
    else:
        EXPERT = setting("EXPERT", "fable", fits=claude_model)
        FALLBACK = setting("FALLBACK", "opus", fits=claude_model)
        FALLBACK_EFFORT = setting("FALLBACK_EFFORT", "")
    # StopFailure categories that mean "Fable cannot serve this account right now".
    # Authentication, billing and account errors are account-wide: Opus would fail too.
    TTL_BY_ERROR = {"rate_limit": LIMIT_TTL, "model_not_found": NOT_FOUND_TTL}


def detect_runtime():
    here = os.path.realpath(os.path.abspath(__file__))
    codex_home = os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")
    if here.startswith(os.path.realpath(codex_home) + os.sep) or f"{os.sep}.codex{os.sep}" in here:
        return "codex"
    return "claude"


# ------------------------------------------------------------------ state
def load(path=None):
    try:
        with open(path or STATE, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except OSError:
        return {}
    except (ValueError, RecursionError):
        return {}


def save(data, path=None):
    path = path or STATE
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh)
    os.replace(tmp, path)


@contextlib.contextmanager
def locked(path=None):
    """Hold an exclusive lock on <state>.lock for one load -> change -> save.
    save() alone is atomic, but parallel hooks (several EXPERT launches in one
    message next to a StopFailure) each loaded the old file and the last save
    won, dropping the others' writes. Not re-entrant: never nest it.
    Fails open: without a lock file the write goes ahead unlocked."""
    path = path or STATE
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fh = open(f"{path}.lock", "a", encoding="utf-8")  # pylint: disable=consider-using-with
    except OSError:
        yield
        return
    try:
        if fcntl:
            fcntl.flock(fh, fcntl.LOCK_EX)
        yield
    finally:
        fh.close()                              # closing releases the lock


def active(now=None):
    """The live unavailability record, or None."""
    rec = load().get("unavailable")
    now = time.time() if now is None else now
    if isinstance(rec, dict) and float(rec.get("until", 0)) > now:
        return rec
    return None


def mark(until, reason, source):
    until = math.ceil(until)                     # round up: truncating would end the record up to a second early
    with locked():
        data = load()
        rec = data.get("unavailable")
        if isinstance(rec, dict) and float(rec.get("until", 0)) >= until:
            return                              # a longer record already stands
        data["unavailable"] = {"until": until, "reason": reason, "source": source,
                               "set_at": int(time.time())}
        save(data)


def note_launch():
    with locked():
        data = load()                           # remembered for failure attribution
        data["last_expert_launch"] = int(time.time())
        save(data)


def last_launch():
    data = load()
    return max(float(data.get("last_expert_launch") or 0), float(data.get("last_fable_launch") or 0))


def hhmm(epoch):
    return dt.datetime.fromtimestamp(epoch).strftime("%Y-%m-%d %H:%M")


def transcript_tail(path):
    """The last megabyte of a transcript as lines, newest last; [] when unreadable."""
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - 1_000_000))
            return fh.read().decode("utf-8", "replace").splitlines()
    except (OSError, TypeError):
        return []


# ================================================================== Claude Code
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
        candidates.append(os.path.join(HOME, "agents", f"{name}.md"))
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
    journal_fallback(payload, name, agent_model(tool_input, payload), FALLBACK, rec)
    respond({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "permissionDecisionReason": f"runtime-gate: {why}; {name} runs on {FALLBACK}",
            "updatedInput": {**tool_input, "model": FALLBACK},
            "additionalContext": (
                f"runtime-gate routed this {name} agent to {FALLBACK}: {why}. "
                f"Its answer is {FALLBACK}'s, not Fable's. "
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
        mark(time.time() + OVERLOAD_TTL, "fell back from Fable", "PostToolUse")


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
    if error not in TTL_BY_ERROR:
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
        or time.time() - last_launch() <= LAUNCH_WINDOW
    )
    if fable_involved:
        mark(time.time() + TTL_BY_ERROR[error], error, "StopFailure")


def reset_epoch(value):
    if isinstance(value, (int, float)) or (isinstance(value, str) and value.strip().isdigit()):
        epoch = float(value)
        return epoch / 1000 if epoch > 1e12 else epoch
    if isinstance(value, str) and value:
        try:
            return dt.datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return None
    return None


def statusline(payload):
    limits = payload.get("rate_limits") or {}
    week = limits.get("seven_day") or {}
    five = limits.get("five_hour") or {}
    pct = week.get("used_percentage")
    record_quota(pct, five.get("used_percentage"), reset_epoch(week.get("resets_at")), "statusline")
    if pct is None or float(pct) < WEEKLY_PCT or not profile_fable(HOME):
        return
    until = reset_epoch(week.get("resets_at"))
    if not until or until <= time.time():
        until = time.time() + LIMIT_TTL
    mark(until, f"weekly limit {float(pct):.0f}% used", "statusline")


# ================================================================== quota
QUOTA_STALE = 24 * 3600
ROLLOUT_EVERY = 60
ROLLOUT_TAIL = 64 * 1024


def number(value):
    try:
        x = None if value is None else float(value)
    except (TypeError, ValueError):
        return None
    return x if x is None or math.isfinite(x) else None   # NaN/Infinity is no reading


def record_quota(weekly, five_hour, resets_at, source, seen_at=None):
    """Store what the runtime last said about the account's limits. A write
    happens only when a number moved or the record is a minute old, so a
    statusline that redraws every second does not rewrite the file each time."""
    weekly, five_hour = number(weekly), number(five_hour)
    if weekly is None and five_hour is None:
        return
    now = time.time()
    new = {"weekly_pct": weekly, "five_hour_pct": five_hour, "resets_at": int(resets_at or 0),
           "seen_at": int(seen_at or now), "source": source}
    old = load(QUOTA_STATE).get("quota")
    old = old if isinstance(old, dict) else {}
    same = all(old.get(k) == new[k] for k in ("weekly_pct", "five_hour_pct", "resets_at", "source"))
    if same and now - float(old.get("seen_at") or 0) < ROLLOUT_EVERY:
        return                                  # checked unlocked: a redraw that changes nothing takes no lock
    with locked(QUOTA_STATE):
        data = load(QUOTA_STATE)
        data["quota"] = new
        save(data, QUOTA_STATE)


def newest_rollout():
    """The newest rollout-*.jsonl in the three newest day directories."""
    root = os.path.join(HOME, "sessions")
    days = []
    for year in sorted(os.listdir(root), reverse=True) if os.path.isdir(root) else []:
        for month in sorted(os.listdir(os.path.join(root, year)), reverse=True):
            for day in sorted(os.listdir(os.path.join(root, year, month)), reverse=True):
                days.append(os.path.join(root, year, month, day))
                if len(days) == 3:
                    break
            if len(days) == 3:
                break
        if len(days) == 3:
            break
    files = [os.path.join(d, f) for d in days if os.path.isdir(d)
             for f in os.listdir(d) if f.startswith("rollout-") and f.endswith(".jsonl")]
    return max(files, key=os.path.getmtime) if files else None


def rollout_limits(path):
    """(weekly_pct, five_hour_pct, weekly resets_at, seen_at) from the last
    token_count event in the last 64 KB of a rollout, or None."""
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            fh.seek(max(0, fh.tell() - ROLLOUT_TAIL))
            lines = fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        if '"token_count"' not in line or '"rate_limits"' not in line:
            continue
        try:
            event = json.loads(line)
        except (ValueError, RecursionError):
            continue
        limits = (event.get("payload") or {}).get("rate_limits") or {}
        weekly = five = None
        resets = 0
        for window in (limits.get("primary"), limits.get("secondary")):
            if not isinstance(window, dict):
                continue
            minutes = number(window.get("window_minutes")) or 0
            if minutes >= 7 * 24 * 60:
                weekly, resets = window.get("used_percent"), window.get("resets_at") or 0
            elif minutes:
                five = window.get("used_percent")
        if weekly is None and five is None:
            continue
        seen = reset_epoch(event.get("timestamp")) or os.path.getmtime(path)
        return weekly, five, reset_epoch(resets) or 0, seen
    return None


def refresh_codex_quota():
    """Read the newest rollout, at most once a minute."""
    with locked(QUOTA_STATE):
        data = load(QUOTA_STATE)
        if time.time() - float(data.get("quota_checked_at") or 0) < ROLLOUT_EVERY:
            return
        data["quota_checked_at"] = int(time.time())
        save(data, QUOTA_STATE)
    path = newest_rollout()
    found = rollout_limits(path) if path else None
    if found:
        record_quota(found[0], found[1], found[2], "rollout", seen_at=found[3])


def quota():
    if RUNTIME == "codex":
        refresh_codex_quota()
    q = load(QUOTA_STATE).get("quota")
    q = q if isinstance(q, dict) else {}
    now = time.time()
    seen = float(q.get("seen_at") or 0)
    resets = float(q.get("resets_at") or 0)
    return {
        "runtime": RUNTIME,
        "weekly_pct": q.get("weekly_pct"),
        "five_hour_pct": q.get("five_hour_pct"),
        "resets_at": int(resets),
        "seen_at": int(seen),
        "source": q.get("source"),
        "stale": not seen or now - seen > QUOTA_STALE or (resets and now > resets),
    }


# ================================================================== Codex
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
    return isinstance(model, str) and EXPERT.lower() in model.lower()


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
    roots.append(os.path.join(HOME, "agents"))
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
        with open(os.path.join(HOME, "config.toml"), encoding="utf-8") as fh:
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
            return reason, (NOT_FOUND_TTL if ttl == "NOT_FOUND_TTL" else LIMIT_TTL)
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
    why = f"{EXPERT} is unavailable ({rec.get('reason', 'unknown')}) until {hhmm(float(rec['until']))}"
    rest = {k: v for k, v in tool_input.items() if k != "model_reasoning_effort"}
    twin = strong_twin(name, cwd) if pinned else None
    updated = to = via = not_why = None
    if MODE != "rewrite":
        not_why = f"AI_RUNTIME_GATE_MODE={MODE}"
    elif pinned and twin:
        updated, to, via = {**rest, key: twin[0]}, twin[1], f" as {twin[0]}"
    elif pinned:
        not_why = (f"{name} pins {pinned} in its agent file, which Codex applies over the call's model, "
                   f"and there is no usable {name}-strong twin: one whose file declares that name and pins a model below {EXPERT}")
    else:
        updated, to, via = {**rest, "model": FALLBACK}, FALLBACK, ""
        updated.pop("reasoning_effort", None)
        if FALLBACK_EFFORT in EFFORTS:
            updated["reasoning_effort"] = FALLBACK_EFFORT

    out = {"hookSpecificOutput": {"hookEventName": "PreToolUse"}}
    if updated is not None:
        journal_fallback(payload, label, model, to, rec)
        out["hookSpecificOutput"]["permissionDecision"] = "allow"
        out["hookSpecificOutput"]["updatedInput"] = updated
        context = (f"runtime-gate: {why}. {label} runs on {to}{via} instead, so its answer is "
                   f"{to}'s, not {EXPERT}'s. Say so when you report it. ")
    else:
        context = (f"runtime-gate: {why}. {label} is not rerouted ({not_why}): it runs on {EXPERT} "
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
        EXPERT.lower() in text.lower()
        or is_expert(payload.get("model"))
        or is_expert(agent_file_model(agent_type, payload.get("cwd")) or "")
        or time.time() - last_launch() <= LAUNCH_WINDOW
    )
    if involved:
        mark(time.time() + hit[1], hit[0], "SubagentStop")


# ================================================================== budgets
TIERS = ("EXPERT", "STRONG", "BALANCED", "FAST")


def respond(out):
    """Merge one handler's hookSpecificOutput into the single answer main()
    prints: `ask` outranks `allow`, reasons and context accumulate."""
    new = out.get("hookSpecificOutput") or {}
    cur = RESPONSE.setdefault("hookSpecificOutput", {"hookEventName": new.get("hookEventName", "PreToolUse")})
    decision = new.get("permissionDecision")
    if decision and (cur.get("permissionDecision") != "ask"):
        cur["permissionDecision"] = decision
    for key, sep in (("permissionDecisionReason", "; "), ("additionalContext", " ")):
        if new.get(key):
            cur[key] = f"{cur[key]}{sep}{new[key]}" if cur.get(key) else new[key]
    if "updatedInput" in new:
        cur["updatedInput"] = new["updatedInput"]


def profile():
    try:
        with open(profile_file(HOME), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def model_tier(model, tiers):
    """The tier a model belongs to on this runtime, or None."""
    if not isinstance(model, str) or not model:
        return None
    if RUNTIME == "claude":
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
    if RUNTIME == "codex":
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


def project_task(cwd):
    """(project root, task id) of the task in flight at or above cwd, or (None, None)."""
    here = os.path.abspath(cwd) if isinstance(cwd, str) and cwd else None
    while here:
        path = os.path.join(here, ".ai", "state", "state.json")
        if os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as fh:
                    task = json.load(fh).get("task_id")
            except (OSError, ValueError, AttributeError, RecursionError):
                return None, None
            return (here, task) if task else (None, None)
        held = store_json(here, "state")        # no file: the task may be in the database (R19)
        if held is not None:
            task = held.get("task_id")
            return (here, task) if task else (None, None)
        parent = os.path.dirname(here)
        here = None if parent == here else parent
    return None, None


def store_dialog(root):
    """hooks/guard/dialog.py, which holds the hooks' DB branch, when `root` has a database; else None."""
    if not os.path.isfile(os.path.join(root, ".ai", "local", "riskrails.sqlite3")):
        return None
    try:
        hook_dir = os.path.dirname(os.path.abspath(__file__))
        if hook_dir not in sys.path:
            sys.path.insert(0, hook_dir)
        from guard import dialog  # pylint: disable=import-outside-toplevel
        return dialog
    except Exception:  # pylint: disable=broad-except
        return None


def store_json(root, slot):
    """The JSON object of a hot slot of root's database, or None: no database, no slot, unreadable."""
    dlg = store_dialog(root)
    return dlg.hot_json(root, slot) if dlg is not None else None


def state_script():
    for path in (os.path.join(HOME, "skills", "ai-task", "state.py"),
                 os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "skills", "ai-task", "state.py")):
        if os.path.isfile(path):
            return path
    return None


FALLBACK_REASONS = (("weekly", "weekly_limit"), ("fell back", "overloaded"), ("overload", "overloaded"),
                    ("not_found", "model_not_found"), ("unavailable", "model_not_found"),
                    ("rate", "rate_limit"))


def fallback_reason(rec):
    raw = str(rec.get("reason") or "")
    return next((r for key, r in FALLBACK_REASONS if key in raw.lower()), raw or "rate_limit")


def journal_event(payload, event, data):
    """One `event` line in the journal of the task in flight at the payload's
    cwd (WP2 vocabulary, actor hook). No task, no line; any failure is swallowed."""
    try:
        root, _task = project_task(payload.get("cwd"))
        script = state_script()
        if not root or not script:
            return
        subprocess.run([sys.executable, script, "--root", root, "event", event,
                        "--data", json.dumps(data)],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=3, check=False)
    except (OSError, subprocess.SubprocessError, ValueError):
        pass


def journal_fallback(payload, agent, from_model, to_model, rec):
    """One model_fallback line: `to` is the model the child actually gets."""
    journal_event(payload, "model_fallback", {"agent": agent, "from": from_model or EXPERT,
                                              "to": to_model, "reason": fallback_reason(rec)})


def codex_missed_reroute(payload):
    """Backstop: a child that resolved to EXPERT while EXPERT is out was not
    rerouted (an untrusted hook entry, a missing twin, a shape the gate does not
    know). SubagentStart cannot stop it; it can only tell the child, and the
    journal keeps the miss."""
    model = payload.get("model")
    rec = active() if is_expert(model) and MODE == "rewrite" else None   # context mode chose not to reroute
    if rec is None:
        return
    name = payload.get("agent_type") or "this agent"
    journal_event(payload, "missed_reroute", {"agent": name, "model": model, "reason": fallback_reason(rec)})
    respond({"hookSpecificOutput": {"hookEventName": "SubagentStart", "additionalContext": (
        f"runtime-gate: you run on {model}, which is unavailable ({rec.get('reason', 'unknown')}) until "
        f"{hhmm(float(rec['until']))}; this launch was not rerouted to {FALLBACK}. If you hit a rate limit "
        "or an unavailable model, stop and say so instead of retrying.")}})


def subagent_start(payload, *first):
    """SubagentStart: the handlers in `first` (they may add their own text), then the rules the
    human picked, without the pointer (hooks/notes_context.py); respond() joins the texts."""
    for handler in first:
        handler(payload)
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import notes_context  # pylint: disable=import-outside-toplevel
        text = notes_context.session_text(notes_context.find_root(payload.get("cwd")), pointer=False)
    except Exception:  # pylint: disable=broad-exception-caught
        text = ""
    if text:
        respond({"hookSpecificOutput": {"hookEventName": "SubagentStart", "additionalContext": text}})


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
    return RUNTIME == "claude" and not unattended()


def ask_or_explain(reason):
    """Ask on Claude Code; Codex cannot ask and an unattended run has nobody
    to answer, so there the launch goes through with the reason in context."""
    if will_ask():
        respond({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                                        "permissionDecisionReason": f"runtime-gate: {reason}"}})
    else:
        respond({"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext":
                 f"runtime-gate: {reason}. It runs anyway ({'unattended' if RUNTIME == 'claude' else 'Codex cannot ask'}); "
                 "say so when you report it."}})


def budget_pre_tool_use(payload):
    tool_input = payload.get("tool_input")
    agent_call = payload.get("tool_name") == "Agent" if RUNTIME == "claude" else is_agent_event(payload)
    if not agent_call or not isinstance(tool_input, dict) or tool_input.get("subagent_type") == "fork":
        return
    if RUNTIME == "codex":                      # rate the launch Codex will make: the reroute's, if any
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


def pre_tool_use(payload):
    """The reroute first, then the budgets; each fails open on its own."""
    for step in (claude_pre_tool_use if RUNTIME == "claude" else codex_pre_tool_use, budget_pre_tool_use):
        try:
            step(payload)
        except Exception:  # pylint: disable=broad-exception-caught
            pass


# ------------------------------------------------------------------ entry points
HANDLERS = {
    "claude": {"PreToolUse": pre_tool_use, "PostToolUse": claude_post_tool_use,
               "StopFailure": claude_stop_failure, "SubagentStart": subagent_start},
    "codex": {"PreToolUse": pre_tool_use, "PostToolUse": codex_post_tool_use,
              "SubagentStart": lambda payload: subagent_start(payload, codex_missed_reroute),
              "SubagentStop": codex_subagent_stop},
}


def cli(argv):
    cmd = argv[0]
    if cmd == "status":
        rec = active()
        label = "Fable" if RUNTIME == "claude" else EXPERT
        if rec:
            print(f"active: {label} -> {FALLBACK} until {hhmm(float(rec['until']))} "
                  f"({rec.get('reason')}, from {rec.get('source')})")
        elif RUNTIME == "claude":
            print("inactive: model: fable agents run on Fable")
        else:
            print(f"inactive: EXPERT agents run on {EXPERT}")
        return 0
    if cmd == "quota":
        q = quota()
        if "--json" in argv[1:]:
            print(json.dumps(q))
        elif q["seen_at"]:
            def pct(v):
                return "?" if v is None else f"{v:.0f}%"
            print(f"quota ({RUNTIME}, from {q['source']}): weekly {pct(q['weekly_pct'])}, "
                  f"5-hour {pct(q['five_hour_pct'])}, seen {hhmm(q['seen_at'])}"
                  + (f", resets {hhmm(q['resets_at'])}" if q["resets_at"] else "")
                  + (" — stale" if q["stale"] else ""))
        else:
            print(f"quota ({RUNTIME}): unknown — no statusline or rollout seen yet")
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


def disabled():
    value = os.environ.get("AI_RUNTIME_GATE")
    if value:
        return value.lower() in ("off", "0", "false", "no")
    return False


def context_line(payload):
    """`Opus 5.5 [1m] high · 123k/1000k (12%)` (the effort right after the model,
    when the payload names one) from a Claude Code statusline payload, or ""
    when it names neither the model nor the context. The context_window fields differ
    between Claude Code versions: the tokens come from current_usage (input plus cache
    reads and writes, what the next turn re-reads), else from used_percentage."""
    model = payload.get("model")
    name = str(model.get("display_name") or model.get("id") or "") if isinstance(model, dict) else ""
    effort = payload.get("effort")
    effort = effort.get("level") if isinstance(effort, dict) else None
    if name and isinstance(effort, str) and effort.strip():
        name = "%s %s" % (name, effort.strip())
    window = payload.get("context_window")
    window = window if isinstance(window, dict) else {}

    def finite_number(value):
        # finite only: Infinity makes round() raise and the whole line would be lost
        return (value if isinstance(value, (int, float)) and not isinstance(value, bool)
                and math.isfinite(value) and value >= 0 else None)

    size = finite_number(window.get("context_window_size"))
    pct = finite_number(window.get("used_percentage"))
    usage = window.get("current_usage")
    used = None
    if isinstance(usage, dict):
        parts = [finite_number(usage.get(k)) for k in
                 ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")]
        if any(p is not None for p in parts):
            used = sum(p or 0 for p in parts)
    if used is None and pct is not None and size:
        used = size * pct / 100
    if pct is None and used is not None and size:
        pct = used * 100 / size
    context = ""
    if used is not None and size:
        context = f"{round(used / 1000)}k/{round(size / 1000)}k ({round(pct)}%)"
    return " · ".join(part for part in (name, context) if part)


SL_RESET, SL_SEP = "\033[00m", " \033[02m|\033[00m "


def reset_text(value, fmt):
    """A rate-limit window's resets_at (epoch seconds or an ISO timestamp) as
    local time in `fmt`, or ""."""
    try:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            when = dt.datetime.fromtimestamp(value)
        elif isinstance(value, str) and value.strip():
            text = value.strip()
            when = (dt.datetime.fromtimestamp(float(text)) if re.fullmatch(r"\d+(\.\d+)?", text)
                    else dt.datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone())
        else:
            return ""
        return when.strftime(fmt)
    except (ValueError, OverflowError, OSError):
        return ""


def git_branch(cwd):
    """The branch checked out in cwd, else the short commit, else ""."""
    for args in (["symbolic-ref", "--short", "-q", "HEAD"], ["rev-parse", "--short", "HEAD"]):
        try:
            done = subprocess.run(["git", "--no-optional-locks", "-C", cwd] + args, capture_output=True,
                                  text=True, timeout=2, check=False)
        except (OSError, subprocess.SubprocessError):
            return ""
        if done.returncode == 0 and done.stdout.strip():
            return done.stdout.strip()
    return ""


def read_json_file(path):
    """The parsed JSON file, or None when it is missing, unreadable or not JSON."""
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError, RecursionError):
        return None


def still_waiting(decisions, path, lines=None):
    """The decisions guard/dialog.py `pending` keeps, from the consent ledger at path (or from `lines`,
    the database's consent lines): not settled, and not every command pick of the latest dialog call
    used. A missing or torn ledger leaves them all."""
    used, settled, rounds = set(), set(), {}
    try:
        if lines is None:
            with open(path, encoding="utf-8") as fh:
                lines = list(fh)
        for raw in lines:
            try:
                entry = json.loads(raw)
            except (ValueError, RecursionError):
                continue
            kind = entry.get("type") if isinstance(entry, dict) and entry.get("v") == 1 else None
            if kind == "use":
                used.add(entry.get("id"))
            elif kind == "settle":
                settled.add(entry.get("decision"))
            elif kind == "pick" and isinstance(entry.get("order"), int) and not isinstance(entry["order"], bool):
                call, chain = rounds.get(entry.get("decision"), (None, []))
                if chain and call == entry.get("tool_use_id"):
                    chain.append(entry)
                else:
                    rounds[entry.get("decision")] = (entry.get("tool_use_id"), [entry])
    except OSError:
        return decisions
    out = []
    for decision in decisions:
        options = decision.get("options")
        commands = {o.get("n") for o in options if isinstance(o, dict) and o.get("kind") == "command"} \
            if isinstance(options, list) else set()
        picks = [p for p in rounds.get(decision.get("id"), (None, []))[1] if p.get("option") in commands]
        if decision.get("id") not in settled and not (picks and all(p.get("id") in used for p in picks)):
            out.append(decision)
    return out


def waiting_ids(decisions, state):
    """The ids that wait on the human, `D3 D4 Q2 G1`: at most three per kind, then `+n`."""
    state = state or {}
    asked, approval = state.get("questions"), state.get("human_approval")
    questions = asked.get("pending") if isinstance(asked, dict) else None
    approval = approval if isinstance(approval, dict) else {}
    kinds = ([d.get("id") for d in decisions],
             [q for q in questions if not str(q).startswith("G")] if isinstance(questions, list) else [],
             [approval["gate_id"]] if approval.get("requested_at") and approval.get("gate_id") else [])
    out = []
    for ids in kinds:
        ids = [str(i) for i in ids if i]
        out += ids[:3] + (["+%d" % (len(ids) - 3)] if len(ids) > 3 else [])
    return " ".join(out)


def task_segment(cwd):
    """`<task> · <mode> · <stage> waiting on you: D3 Q2`, or `riskrails · waiting on you: D3`
    with no task, read from the .ai/state files at or above cwd; "" when nothing is in flight
    or waits."""
    here = os.path.abspath(cwd)
    while not os.path.isdir(os.path.join(here, ".ai", "state")):
        parent = os.path.dirname(here)
        if parent == here:
            return ""
        here = parent
    folder = os.path.join(here, ".ai", "state")
    state = read_json_file(os.path.join(folder, "state.json"))
    if state is None:
        state = store_json(here, "state")       # the files first; then the database (R19)
    state = state if isinstance(state, dict) and state.get("task_id") else None
    decisions = read_json_file(os.path.join(folder, "decision.json"))
    in_db = decisions is None and store_dialog(here) is not None
    if in_db:
        decisions = store_json(here, "decision")
    opened = decisions.get("open") if isinstance(decisions, dict) else None
    opened = [d for d in opened if isinstance(d, dict)] if isinstance(opened, list) else []
    consent = os.path.join(folder, "consent.jsonl")
    lines = store_dialog(here).db_consent_lines(here) if in_db and opened and not os.path.exists(consent) else None
    waiting = waiting_ids(still_waiting(opened, consent, lines) if opened else [], state)
    if not state:
        return "riskrails · waiting on you: " + waiting if waiting else ""
    return " · ".join(str(state.get(k)) for k in ("task_id", "mode", "stage")) \
        + (" waiting on you: " + waiting if waiting else "")


def second_line(payload):
    """`user@host:cwd | branch | 5h:12% (↻14:00) 7d:41% (↻Fri 03:04) | $1.23`, the
    colours of a Debian colour PS1; each part after the prompt is skipped when its
    data is missing."""
    workspace = payload.get("workspace")
    cwd = workspace.get("current_dir") if isinstance(workspace, dict) else None
    cwd = cwd if isinstance(cwd, str) and cwd else os.getcwd()
    user = os.environ.get("USER") or os.environ.get("LOGNAME") or ""
    if not user:
        try:
            import getpass  # pylint: disable=import-outside-toplevel
            user = getpass.getuser()
        except (ImportError, KeyError, OSError):
            user = "?"
    import socket  # pylint: disable=import-outside-toplevel
    host = socket.gethostname().split(".")[0]
    out = "\033[01;32m%s@%s%s:\033[01;34m%s%s" % (user, host, SL_RESET, cwd, SL_RESET)
    branch = git_branch(cwd) if os.path.isdir(cwd) else ""
    if branch:
        out += "%s\033[35m%s%s" % (SL_SEP, branch, SL_RESET)
    segment = task_segment(cwd)
    if segment:
        out += "%s\033[36m%s%s" % (SL_SEP, segment, SL_RESET)
    limits = payload.get("rate_limits")
    limits = limits if isinstance(limits, dict) else {}
    parts = []
    for key, label, fmt in (("five_hour", "5h", "%H:%M"), ("seven_day", "7d", "%a %H:%M")):
        window = limits.get(key)
        pct = window.get("used_percentage") if isinstance(window, dict) else None
        if isinstance(pct, (int, float)) and not isinstance(pct, bool) and math.isfinite(pct):
            reset = reset_text(window.get("resets_at"), fmt)
            parts.append("%s:%d%%%s" % (label, round(pct), " (↻%s)" % reset if reset else ""))
    if parts:
        out += "%s\033[33m%s%s" % (SL_SEP, " ".join(parts), SL_RESET)
    cost = payload.get("cost")
    cost = cost.get("total_cost_usd") if isinstance(cost, dict) else None
    if isinstance(cost, (int, float)) and not isinstance(cost, bool) and math.isfinite(cost):
        out += "%s\033[32m$%.2f%s" % (SL_SEP, cost, SL_RESET)
    return out


def emit(text):
    """One statusline line as UTF-8 whatever the locale (`·` and `↻` are not ASCII)."""
    sys.stdout.flush()
    sys.stdout.buffer.write((text + "\n").encode("utf-8", "replace"))
    sys.stdout.buffer.flush()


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
    if isinstance(payload, dict) and not disabled() and RUNTIME == "claude":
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
        handler = HANDLERS[RUNTIME].get(payload.get("hook_event_name"))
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
