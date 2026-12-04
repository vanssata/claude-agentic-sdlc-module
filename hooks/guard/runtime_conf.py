"""Settings of the runtime gate: CFG (the values configure() binds for one runtime, and ENTRY, the path
of hooks/runtime-gate.py), the AI_RUNTIME_GATE_* readers, the model-name tests and the profile.json tier reads.

Moved from hooks/runtime-gate.py in WP6 (small-oop-modules), unchanged.
"""
import json
import os
import re
import types


CFG = types.SimpleNamespace(
    # the path of hooks/runtime-gate.py; the entry sets it before it calls configure()
    ENTRY=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "runtime-gate.py"),
    # Set by configure(); read as CFG.<NAME> so the suites can read CFG.STATE and call mark() exactly as before.
    RUNTIME="claude",
    HOME="", STATE="", QUOTA_STATE="",
    LIMIT_TTL=0, NOT_FOUND_TTL=0, OVERLOAD_TTL=0, LAUNCH_WINDOW=0,
    WEEKLY_PCT=0.0,
    EXPERT="", FALLBACK="", FALLBACK_EFFORT="", MODE="",
    TTL_BY_ERROR={},
)


def setting(name, default, runtime=None, fits=None):
    """AI_RUNTIME_GATE_<RUNTIME>_<name>, AI_RUNTIME_GATE_<name>, then the
    default. The shared name is read by both
    runtimes, so `fits` drops a value that belongs to the other one (a Codex
    model exported for Codex must not become a Claude Agent model)."""
    runtime = runtime or CFG.RUNTIME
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
    CFG.RUNTIME = runtime
    if runtime == "codex":
        CFG.HOME = os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")
    else:
        CFG.HOME = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    CFG.STATE = setting("STATE", "") or os.path.join(CFG.HOME, "state", "runtime-gate.json")
    CFG.QUOTA_STATE = CFG.STATE
    CFG.LIMIT_TTL = number_setting("TTL", 3600)
    CFG.NOT_FOUND_TTL = number_setting("NOT_FOUND_TTL", 21600)
    CFG.OVERLOAD_TTL = number_setting("OVERLOAD_TTL", 900)
    CFG.LAUNCH_WINDOW = number_setting("LAUNCH_WINDOW", 300)
    CFG.WEEKLY_PCT = number_setting("WEEKLY_PCT", 90, float)
    CFG.MODE = setting("MODE", "rewrite")
    if runtime == "codex":
        CFG.EXPERT = setting("EXPERT", profile_tier(CFG.HOME, "EXPERT", "model", "gpt-6.2-astra"), fits=codex_model)
        CFG.FALLBACK = setting("FALLBACK", profile_tier(CFG.HOME, "STRONG", "model", "gpt-6.2-sol"), fits=codex_model)
        CFG.FALLBACK_EFFORT = setting("FALLBACK_EFFORT", profile_tier(CFG.HOME, "STRONG", "effort", "high"))
    else:
        CFG.EXPERT = setting("EXPERT", "fable", fits=claude_model)
        CFG.FALLBACK = setting("FALLBACK", "opus", fits=claude_model)
        CFG.FALLBACK_EFFORT = setting("FALLBACK_EFFORT", "")
    # StopFailure categories that mean "Fable cannot serve this account right now".
    # Authentication, billing and account errors are account-wide: Opus would fail too.
    CFG.TTL_BY_ERROR = {"rate_limit": CFG.LIMIT_TTL, "model_not_found": CFG.NOT_FOUND_TTL}


def detect_runtime():
    here = os.path.realpath(os.path.abspath(CFG.ENTRY))
    codex_home = os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")
    if here.startswith(os.path.realpath(codex_home) + os.sep) or f"{os.sep}.codex{os.sep}" in here:
        return "codex"
    return "claude"


def disabled():
    value = os.environ.get("AI_RUNTIME_GATE")
    if value:
        return value.lower() in ("off", "0", "false", "no")
    return False
