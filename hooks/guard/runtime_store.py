"""State file of the runtime gate: load, save, the lock, the outage record (mark, active), the launch
record, the hook response and the profile.json budgets.

Moved from hooks/runtime-gate.py in WP6 (small-oop-modules), unchanged.
"""
import contextlib
import datetime as dt
import json
import math
import os
import sys
import time

try:
    import fcntl
except ImportError:                             # not POSIX: no lock, as before
    fcntl = None
from guard.runtime_conf import CFG, profile_file


RESPONSE = {}


def load(path=None):
    try:
        with open(path or CFG.STATE, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except OSError:
        return {}
    except (ValueError, RecursionError):
        return {}


def save(data, path=None):
    path = path or CFG.STATE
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
    path = path or CFG.STATE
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
        with open(profile_file(CFG.HOME), encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, RecursionError):
        return {}


def subagent_start(payload, *first):
    """SubagentStart: the handlers in `first` (they may add their own text), then the rules the
    human picked, without the pointer (hooks/notes_context.py); respond() joins the texts."""
    for handler in first:
        handler(payload)
    try:
        hooks = os.path.dirname(CFG.ENTRY)
        if hooks not in sys.path:
            sys.path.insert(0, hooks)
        import notes_context  # pylint: disable=import-outside-toplevel
        text = notes_context.session_text(notes_context.find_root(payload.get("cwd")), pointer=False)
    except Exception:  # pylint: disable=broad-exception-caught
        text = ""
    if text:
        respond({"hookSpecificOutput": {"hookEventName": "SubagentStart", "additionalContext": text}})
