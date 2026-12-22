"""The runtime: which runtime (claude, codex, or antigravity) this process acts as, where each one is installed, and the agent markers in the environment.

shell: Runtime, installed_runtime, detect_runtime, runtime_home, own_runtime, other_runtime, installed, agent_markers
core: RUNTIMES, AGENT_MARKERS
"""

import dataclasses
import os

from rr_state import fs

RUNTIMES = ["claude", "codex", "antigravity"]
# Only these shell IDs have been matched to hook payloads (docs/dialog-spike.md).
SESSION_ID_ENV = {"claude": "CLAUDE_CODE_SESSION_ID", "codex": "CODEX_THREAD_ID"}


@dataclasses.dataclass(frozen=True)
class Runtime:
    """The runtime this process acts as and whether the command mutates state; built once by cli.main from the three resolutions, never changed (R4)."""
    name: str = "unknown"
    mutating: bool = False


def installed_runtime():
    """The runtime whose home this copy is installed in, or None for a checkout.
    Both skills call state.py from their own home ($AI_HOME), so this answers
    for every call a runtime makes."""
    here = fs.ENTRY
    for runtime in ("codex", "claude", "antigravity"):
        home = os.path.abspath(runtime_home(runtime)).rstrip(os.sep) + os.sep
        if here.startswith(home):
            return runtime
    gemini_home = os.environ.get("GEMINI_HOME") or os.path.join(os.path.expanduser("~"), ".gemini")
    for extra in (os.environ.get("ANTIGRAVITY_PLUGIN_ROOT"),
                  os.path.join(gemini_home, "config", "plugins", "riskrails")):
        if extra:
            prefix = os.path.abspath(extra).rstrip(os.sep) + os.sep
            if here.startswith(prefix):
                return "antigravity"
    return None


def detect_runtime(explicit, root):
    """--runtime > AI_RUNTIME > install location > env markers > session.json >
    unknown (I10). session.json names whichever runtime was prompted last, so it
    comes after everything the process itself can tell: read first, it let one
    runtime's change pass as the other's while both were working. The install
    location outranks env markers because an environment variable is inherited:
    codex started from a Claude Code shell carries CLAUDECODE=1 (seen live)."""
    env_runtime = (
        "claude" if os.environ.get("CLAUDECODE") else
        "antigravity" if any(os.environ.get(m) for m in ("ANTIGRAVITY_CLI", "ANTIGRAVITY_CONVERSATION_ID", "GEMINI_CLI"))
        else None
    )
    for candidate in (explicit, os.environ.get("AI_RUNTIME"), installed_runtime(),
                      env_runtime,
                      fs.read_session(root).get("runtime")):
        if candidate in RUNTIMES:
            return candidate
    return "unknown"


def runtime_home(runtime):
    if runtime == "codex":
        return os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")
    if runtime == "antigravity":
        return os.environ.get("ANTIGRAVITY_HOME") or os.path.join(os.path.expanduser("~"), ".gemini", "antigravity-cli")
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")


def own_runtime(runtime="unknown"):
    """This process's runtime; an undetected one is read from where this file
    is installed, so a plain shell under ~/.codex still reads the Codex plan."""
    if runtime in RUNTIMES:
        return runtime
    if "%s.codex%s" % (os.sep, os.sep) in fs.ENTRY:
        return "codex"
    if "%s.gemini%s" % (os.sep, os.sep) in fs.ENTRY or "%santigravity-cli%s" % (os.sep, os.sep) in fs.ENTRY:
        return "antigravity"
    return "claude"


def other_runtime(runtime=None, rt=Runtime()):
    return "codex" if (runtime or own_runtime(runtime=rt.name)) == "claude" else "claude"


def installed(runtime):
    homes = [runtime_home(runtime)]
    if runtime == "antigravity":
        gemini_home = os.environ.get("GEMINI_HOME") or os.path.join(os.path.expanduser("~"), ".gemini")
        homes.extend([
            os.path.join(runtime_home("antigravity"), "plugins", "riskrails"),
            os.path.join(gemini_home, "config", "plugins", "riskrails"),
        ])
        if os.environ.get("ANTIGRAVITY_PLUGIN_ROOT"):
            homes.append(os.environ["ANTIGRAVITY_PLUGIN_ROOT"])
    return any(os.path.isfile(os.path.join(home, "skills", "ai-task", "state.py")) for home in homes)


# Set by the runtimes in every process they start, the `!` prefix's shell
# included. Duplicated on purpose from the removed adopt script
# (AGENT_MARKERS): the two skills are installed independently and neither
# imports the other.
AGENT_MARKERS = ("CLAUDECODE", "CODEX_THREAD_ID", "CODEX_SESSION_ID", "CODEX_CI",
                 "CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED", "CODEX_VERSION",
                 "ANTIGRAVITY_CLI", "ANTIGRAVITY_CONVERSATION_ID", "GEMINI_CLI")


def agent_markers():
    return [name for name in AGENT_MARKERS if name in os.environ]
