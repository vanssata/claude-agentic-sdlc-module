"""The statusline text of the runtime gate: context line, reset text, branch, the waiting tasks and
the second line.

Moved from hooks/runtime-gate.py in WP6 (small-oop-modules), unchanged.
"""
import datetime as dt
import json
import math
import os
import re
import subprocess
import sys
from guard.runtime_task import store_dialog, store_json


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
