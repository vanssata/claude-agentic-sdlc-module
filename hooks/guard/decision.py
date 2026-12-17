"""R36.12: the gate while a dialog decision is open — the first check of
hooks/ai-guard.py, on every tool (the Claude matcher is `*`).

With no .ai/state/decision.json the check costs one stat per ancestor
directory and, with no .ai/local/riskrails.sqlite3 either, one more, and allows;
with that database it asks its `decision` slot, which holds the same bytes
(the files win, R19). This module also holds the loader the other guards share
for that branch: has_db, store_module, connection and hot, so that the one
import every call makes is the only one a DB-mode read adds beyond sqlite3. With the dialog on and a decision of this session
pending, every tool is denied (DECISION_PENDING and the JSON to send) except:

  1. the dialog tool, when its questions equal what state.py prepared (R36.5);
     the call is appended as an `offer`;
  2. a Bash command equal to the next live pick (R36.7); a git or npx pick's `use` is
     appended here and handed to the git check on ctx.consent, a state.py pick
     is spent by state.py itself after its argv check (R36.10);
  3. `state.py decision show|settle|fallback`.

A guarded command (git commit/push, a human-only state.py command) that is not
the next live pick voids the decision's picks: CONSENT_MISMATCH (R36.8). An
offer neither picked nor declined by the next tool call means the recorder did
not run; the decision falls back to the terminal (R36.15).

It fails open: it is not the security boundary (R36.9 and R36.10 are).
"""
import json
import os
import subprocess
from datetime import datetime, timezone

from guard.common import Allow, Deny, b_bytes, exists, find_ai_root, text_to_b

# hooks/guard/decision.py -> the plugin root, where skills/ai-task/rr_store.py sits (the same walk as dialog.PLUGIN).
RR_STORE = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                        "skills", "ai-task", "rr_store.py")
DB_REL = os.path.join(".ai", "local", "riskrails.sqlite3")
_STORE = {}                                 # per process: the loaded rr_store and the connections by (root, role)


def check(ctx):
    # Its own failure is an Allow, never an exception: ai-guard.py ends the
    # run on one, and the git, paths and scope checks after this must still run.
    try:
        if ctx.payload.is_antigravity:  # no native RiskRails dialog recorder
            raise Allow()
        root = find_ai_root(ctx.payload.cwd, ctx.pwd)
        if root is None:
            raise Allow()
        # The file first, as ever. Only without it, and with a database, is the
        # `decision` slot asked: the slot is deleted when nothing is open (R19).
        if not exists(root + "/.ai/state/decision.json") and not db_decision(root):
            raise Allow()
        gate(ctx, os.fsdecode(b_bytes(root)))
    except (Allow, Deny):
        raise
    except Exception:                       # pylint: disable=broad-exception-caught
        raise Allow() from None
    raise Allow()


def has_db(root):
    """True when root (a str) has .ai/local/riskrails.sqlite3: the one stat of the DB branch."""
    return os.path.isfile(os.path.join(root, DB_REL))


def store_module():
    """rr_store, loaded by path once per process (the hooks never import rr_state, R8)."""
    mod = _STORE.get("module")
    if mod is None:
        import importlib.util               # pylint: disable=import-outside-toplevel
        spec = importlib.util.spec_from_file_location("rr_store", RR_STORE)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        _STORE["module"] = mod
    return mod


def connection(root, role):
    """The process's connection of `role` (hook-read, hook-write) to root's database, or None when it
    cannot be had: no database, no sqlite3 under -I -S, a corrupt or busy file, a foreign schema. A
    failure is remembered, so one guard process pays the busy wait once."""
    key = (root, role)
    if key not in _STORE:
        try:
            _STORE[key] = store_module().connect(root, role) if has_db(root) else None
        except Exception:                   # pylint: disable=broad-exception-caught
            _STORE[key] = None
    return _STORE[key]


def hot(root, slot):
    """(body, rev, task_id, step_id, open_decisions) of one hot slot, or None: no such slot, no database
    or one that cannot be read. One read-only query on the connection the process shares."""
    con = connection(root, "hook-read")
    if con is None:
        return None
    try:
        return store_module().hot_row(con, slot)
    except Exception:                       # pylint: disable=broad-exception-caught
        return None


def db_decision(root):
    """True when the database holds an open decision. One stat in a project with no database."""
    return has_db(os.fsdecode(b_bytes(root))) and hot(os.fsdecode(b_bytes(root)), "decision") is not None


def gate(ctx, root):                        # pylint: disable=too-many-locals
    from guard import dialog                # pylint: disable=import-outside-toplevel,cyclic-import  # at call time only: dialog imports this module's loader at its top
    values = ctx.payload.values
    raw = values[0] if len(values) == 1 and isinstance(values[0], dict) else None
    hook_file = os.path.join(os.fsdecode(b_bytes(ctx.hook_dir)), "ai-guard.py")
    runtime = dialog.payload_runtime(raw, hook_file)
    if raw is None or not dialog.effective_switch(root, runtime, raw):
        raise Allow()
    session, call = raw.get("session_id"), raw.get("tool_use_id") or ""
    ledger = dialog.read_ledger(root)
    decisions = dialog.pending(dialog.bound(dialog.read_decisions(root), runtime, session), ledger)
    if not decisions:
        raise Allow()
    ids = [d["id"] for d in decisions]
    command = (b_bytes(ctx.payload.bash_command()).decode("utf-8", "replace").strip()
               if ctx.payload.tool == "Bash" else "")
    # The way out stays open even when the automatic fallback cannot run.
    if command and dialog.decision_command(command, root, raw.get("cwd")):
        raise Allow()
    offer = dialog.unanswered_offer(ledger, session, call, ids)
    if offer:
        fall_back(dialog, root, offer["decisions"])
    expected = dialog.dialog_payload(decisions, runtime)
    tool = dialog.DIALOG_TOOL[runtime]
    pending_text = ("DECISION_PENDING %s — a decision is open: call %s with exactly this JSON, then run the "
                    "picked command verbatim; or run 'state.py decision settle --id %s' for a recorded answer, or "
                    "'state.py decision fallback --id %s --why \"<why>\"': %s"
                    % (" ".join(ids), tool, ids[0], ids[0], json.dumps(expected, ensure_ascii=False)))
    if raw.get("tool_name") == tool:
        sent = raw.get("tool_input") if isinstance(raw.get("tool_input"), dict) else {}
        # Only what state.py prepared: no title, no pre-filled answers beside it.
        if dialog.canonical(sent.get("questions")) != dialog.canonical(expected["questions"]) \
                or set(sent) - {"questions", "metadata"} or sent.get("metadata"):
            raise Deny(text_to_b(pending_text))
        with dialog.ledger_lock(root):
            dialog.ledger_append(root, {"type": "offer", "decisions": ids, "session": session, "tool_use_id": call})
        raise Allow()
    if ctx.payload.tool == "Bash":
        pick = dialog.next_live_pick(root, session, datetime.now(timezone.utc))
        if pick and pick.get("decision") in ids and pick.get("label") == command:
            if dialog.is_git_label(command) or dialog.is_npx_label(command):
                with dialog.ledger_lock(root):
                    # Read again under the lock: two calls must not spend one pick.
                    again = dialog.next_live_pick(root, session, datetime.now(timezone.utc))
                    if not again or again.get("id") != pick["id"]:
                        raise Deny(text_to_b(pending_text))
                    dialog.ledger_append(root, {"type": "use", "id": pick["id"],
                                                "by": command.split()[0]})
                ctx.consent = pick
            raise Allow()
        if dialog.guarded(command):
            voided = dialog.unused_picks(ledger, ids, session)
            if voided:
                labels = [e.get("label") for e in ledger if e.get("type") == "pick" and e.get("id") in voided]
                with dialog.ledger_lock(root):
                    dialog.ledger_append(root, {"type": "void", "ids": voided, "session": session,
                                                "why": "mismatch"})
                raise Deny(text_to_b(
                    "CONSENT_MISMATCH — this is not the next command the human picked; the picks are void and %s "
                    "is open again. Picked, in order: %s. Send the dialog again ('state.py decision show') or "
                    "run 'state.py decision fallback --id %s --why \"<why>\"'."
                    % (" ".join(ids), "; ".join(labels), ids[0])))
    raise Deny(text_to_b(pending_text))


def fall_back(dialog, root, ids):
    """R36.15: state.py moves the decisions to the terminal route; the call is
    denied once with the commands the human runs."""
    printed = []
    for decision_id in ids:
        # A fallback that cannot run is the gate's own error: it fails open.
        done = subprocess.run(["python3", dialog.STATE_PY, "--root", root, "decision", "fallback", "--id",
                               decision_id, "--why", "the dialog's answer was not recorded (the recorder hook "
                               "did not run)"], capture_output=True, text=True, check=False, timeout=5,
                              stdin=subprocess.DEVNULL)
        if done.returncode != 0:
            raise Allow()
        printed.append(done.stdout.strip())
    raise Deny(text_to_b("DECISION_FALLBACK %s — the dialog was sent but its answer was not recorded (R36.15); "
                         "the decision is back on the terminal route.\n%s" % (" ".join(ids), "\n".join(printed))))
