"""The task in flight and its journal: the project's state.py, the dialog switch and the journal events
the gate writes (`model_fallback`, `missed_reroute`).

Moved from hooks/runtime-gate.py in WP6 (small-oop-modules), unchanged.
"""
import json
import os
import subprocess
import sys
from guard.runtime_conf import CFG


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
        hook_dir = os.path.dirname(os.path.abspath(CFG.ENTRY))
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
    for path in (os.path.join(CFG.HOME, "skills", "ai-task", "state.py"),
                 os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(CFG.ENTRY))),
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
    journal_event(payload, "model_fallback", {"agent": agent, "from": from_model or CFG.EXPERT,
                                              "to": to_model, "reason": fallback_reason(rec)})
