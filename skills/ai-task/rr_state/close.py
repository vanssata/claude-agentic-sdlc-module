"""close: the `close` command -- what the mode table still owes, the gate, and the archive of a closed task.

core: close_owed, COVERAGE_LINE_RE, NOT_PROVEN_MAX, coverage_findings, not_proven_lines
shell: print_close_facts, cmd_close_v7, offer_after_close, archive_v7, remove_agent_files, is_shared, sync_after_close, memory_after_close, memory_in_close_txn
"""
import contextlib
import glob
import os
import re

from rr_state import dialog, fs, gate, handoff, journal, labels, locks, report, task
from rr_state import policy as rr_policy   # close_owed and cmd_close_v7 bind a local `policy`
from rr_state import runtime as rr_runtime

# sensors.py sits beside state.py; the entry puts that directory on sys.path.
try:
    import sensors                        # measurement only; it never writes this file
except ImportError:                       # an old install that shipped state.py alone
    sensors = None


def close_owed(state, facts, tree, policy, waiver=None):
    """What the mode table still asks for, in order (D7), as (kind, text) with
    kind "review" or "verify"; empty means close."""
    review, mode = state["review"], state["mode"]
    reviewed = review["passes"] > 0 and review["status"] != "blockers_open"
    on_tree = bool(reviewed and tree and review.get("tree") == tree)
    red = [why for ok, why in (facts["a"], facts["b"]) if not ok]
    owed = []
    if mode == "light":
        if red and not on_tree:
            owed.append(("review", "a review, because %s — or make the facts green ('verify --scope all'; "
                                   "'start --amend' for a file the task needs)" % "; ".join(red)))
        return owed
    if review["status"] == "blockers_open":
        owed.append(("review", "the blockers fixed, 'verify --scope all --after-fix \"…\"', %s"
                               % ("a full review pass again" if rr_policy.batch_on(state) else "one scoped re-review")))
    elif not reviewed and (mode != "guarded" or waiver is None):
        owed.append(("review", "one review verdict (%s mode: %s)"
                               % (mode, rr_policy.mode_setting(policy, mode, "reviewer", "BALANCED"))))
    elif red and not on_tree:
        owed.append(("review", "a fresh 'verify --scope all' or a review of this tree, because %s"
                               % "; ".join(red)))
    e2e = state["verify"].get("e2e")
    if e2e not in ("passing", "not_applicable"):
        owed.append(("verify", "e2e green, or 'verify --scope all --e2e not-applicable \"<why>\"' (e2e is %s)"
                               % e2e))
    elif not tree or state["verify"].get("e2e_tree") != tree:
        owed.append(("verify", "e2e on this tree: 'verify --scope e2e'%s (it was %s on %s)"
                               % (" or 'verify --scope e2e --e2e not-applicable \"<why>\"'"
                                  if e2e == "not_applicable" else "",
                                  e2e, (state["verify"].get("e2e_tree") or "?")[:9])))
    return owed


COVERAGE_LINE_RE = re.compile(r"\[(?:BLOCKER|HIGH|MEDIUM|LOW|INFO)\][ \t]+[A-Z][0-9]+\b[^\n]*\(test-coverage\)[^\n]*")
NOT_PROVEN_MAX = 5         # untested-path findings listed; the rest are counted


def coverage_findings(state):
    """The one-line `(test-coverage)` findings of the latest recorded review; [] when there is none."""
    try:
        text = (state["review"]["log"][-1]).get("text") or ""
        return [" ".join(m.group(0).split())[:160] for m in COVERAGE_LINE_RE.finditer(text)]
    except (KeyError, IndexError, TypeError, AttributeError):
        return []


def not_proven_lines(state, weakened):
    """What a green result does not prove, as printable lines; empty when there is nothing to say."""
    lines = []
    if (state.get("verify") or {}).get("e2e") == "not_applicable":     # not_required (light) is no claim to qualify
        lines.append("not proven: e2e was not run (%s)" % fs.one_line((state.get("verify") or {}).get("e2e_why")
                                                                     or "declared not applicable", 120))
    if weakened:
        lines.append("not proven: %d test file(s) weakened — the green suite runs what is left" % len(weakened))
    found = coverage_findings(state)
    if found:
        lines.append("not proven: untested paths the reviewer named — %s%s"
                     % ("; ".join(found[:NOT_PROVEN_MAX]),
                        " (+%d more)" % (len(found) - NOT_PROVEN_MAX) if len(found) > NOT_PROVEN_MAX else ""))
    return lines


def print_close_facts(state, weakened):
    """Print the tests_weakened fact and the not-proven lines; nothing when there is nothing to say."""
    if weakened:
        print("tests_weakened: %s" % "; ".join("%s (%s)" % (w["path"], w["reason"]) for w in weakened))
    for line in not_proven_lines(state, weakened):
        print(line)


def cmd_close_v7(args, root, rt=rr_runtime.Runtime()):
    """Two facts, the mode table, the gate, the archive; exits 2 naming what is owed."""
    state = task.load_v7(root, rt=rt)
    if args.abandon:
        if not archive_v7(root, state, fs.current_tree(root), "abandoned", rt=rt):
            memory_after_close(root, state["task_id"])
        return
    command = vars(args).get("commit_command")
    if command is not None:
        why = labels.validate_label(command)
        if why or command.split()[:2] != ["git", "commit"]:
            fs.die("CONSENT_LABEL_INVALID — %s" % (why or "--commit-command takes one git commit"), 6)
    if state.get("planner_request"):
        fs.die("planner request unresolved — resolve it before closing, or use 'state.py close --abandon'.")
    policy = rr_policy.weight_policy(root)
    tree = fs.current_tree(root)
    if state["human_approval"].get("rejected_at"):
        # A rejection is answered by changing the work, not by asking again: on the
        # tree the human rejected, close refuses; on a changed one it asks anew.
        if (state.get("gate") or {}).get("tree") == tree:
            fs.die("APPROVAL_REFUSED — rejected at %s and nothing changed since. Address the rejection, "
                "'verify --scope all', then close again; or 'state.py close --abandon'."
                % state["human_approval"]["rejected_at"], 5)
        state["human_approval"]["rejected_at"] = None
    for step in state["steps"]:
        if step.get("status") == "in_progress":
            step.update(status="done", tree_after=tree)
            journal.emit(root, state, "step_done", "%s (finished by close)" % step["id"],
                 {"step_id": step["id"], "by": "close"}, legacy="step_completed", rt=rt)
    rr_policy.rescore_v7(root, state, policy, "close", rt=rt)
    facts = report.two_facts(root, state, tree)
    state["facts"] = {"a": list(facts["a"]), "b": list(facts["b"]), "tree": tree, "at": fs.now()}
    if facts["documents"]:
        state["facts"]["documents"] = facts["documents"]
    weakened, waiver = report.review_evidence(root, state, tree, facts, policy)
    if weakened:
        state["facts"]["tests_weakened"] = weakened
    owed = close_owed(state, facts, tree, policy, waiver)
    if owed:
        state["next_action"] = owed[0][1]
        handoff.set_resume_point(state, rt=rt)
        handoff.write_handoff(root, state, "close", rt=rt)
        task.save(root, state)
        report.write_task_md(root, state)
        fs.die("%s required (%s mode) — %s. To drop the task instead: 'state.py close --abandon'."
            % ("review" if any(k == "review" for k, _ in owed) else "verify", state["mode"],
               " · ".join(text for _, text in owed)), 2)
    if state["mode"] in ("full", "full_irreversible") and not gate.gate_approved_for(state, tree):
        if state["human_approval"].get("granted") and (state.get("gate") or {}).get("tree") == tree:
            print("the approval on record does not cover this task: full_irreversible needs approve "
                  "--confirm naming %s — asking again" % " and ".join(state["weight"].get("operations") or
                                                                      ["the operation"]))
        gate.request_gate(root, state, "human_approval", rt=rt)
        state["gate"] = {"requested_at": state["human_approval"]["requested_at"],
                         "gate_id": state["human_approval"]["gate_id"], "tree": tree,
                         "approved_by": None, "approved_at": None, "approved_tree": None, "via": None,
                         "confirm": None, "operations": list(state["weight"].get("operations") or [])}
        state["stage"] = "ship"
        state["next_action"] = "the human approves in their own terminal, then 'state.py close' again"
        handoff.set_resume_point(state, rt=rt)
        handoff.write_handoff(root, state, "close", rt=rt)
        task.save(root, state)
        report.write_task_md(root, state)
        print("%s %s ready for approval: %s" % (state["task_id"], state["mode"], state.get("goal")))
        print("facts: (a) %s · (b) %s" % (facts["a"][1], facts["b"][1]))
        print_close_facts(state, weakened)
        decision = dialog.offer_approval(root, state, facts, rt=rt) if state["mode"] == "full" else None
        if decision:
            state["next_action"] = "the human picks in the dialog (%s), then 'state.py close' again" % decision["id"]
            handoff.set_resume_point(state, rt=rt)
            handoff.write_handoff(root, state, "close", rt=rt)
            task.save(root, state)
            return
        print("approve in your own terminal, then run close again:\n  %s" % dialog.approve_command(root, state))
        return
    if state.get("gate") and not state["gate"].get("approved_by"):
        # The questions-file route grants through human_approval alone.
        approval = state["human_approval"]
        state["gate"].update(approved_by=approval.get("granted_by"), approved_at=approval.get("granted_at"),
                             via=approval.get("via"), approved_tree=state["gate"].get("tree"))
    print_close_facts(state, weakened)
    if not archive_v7(root, state, tree, "closed", facts, rt=rt, waiver=waiver):
        memory_after_close(root, state["task_id"])
    print("NEXT: a new thread for the next task — /clear (Claude Code), a new thread (Codex)")
    if command:
        offer_after_close(root, command, tree, rt)


def offer_after_close(root, command, tree, rt):
    """A pending commit pick would block close itself. Open only after archive."""
    settings = rr_policy.read_workers(root)[0]
    session = rr_policy.stored_session(*rr_policy.session_identity(root, rt.name, settings))
    preference = session.get("values", {}).get("commit", settings.get("commit", "ask"))
    if preference in ("offer", "ask") and dialog.dialog_on(root, runtime=rt.name):
        if tree and fs.current_tree(root) == tree:
            decision, why = dialog.open_commit(root, None, [command], "close", rt=rt)
            if decision:
                dialog.print_dialog([decision], rt=rt)
                return
            print("No commit dialog — %s" % why)
        else:
            print("No commit dialog — check the changed or unavailable tree.")
    print("Suggested commit: %s" % command)


def archive_v7(root, state, tree, result, facts=None, rt=rr_runtime.Runtime(), *, waiver=None):
    """§Changes and §Verdict into task.md, the state into .ai/state/logs/<task>/,
    and nothing else under reports/ (D4, R8). In the database, one transaction; returns True then, so
    the caller leaves the memory export of the files to memory_in_close_txn."""
    base = state["diff"].get("base_tree")
    stats = {f["path"]: f for f in (fs.safe_sensor(sensors.numstat, root, base, tree) or [])} if base and tree else {}
    names = (facts or {}).get("diff") or fs.safe_sensor(sensors.diff_files, root, base, tree) or []
    state["changes"] = [{"path": d["path"], "status": d["status"],
                         "added": (stats.get(d["path"]) or {}).get("added", 0),
                         "deleted": (stats.get(d["path"]) or {}).get("deleted", 0),
                         "binary": (stats.get(d["path"]) or {}).get("binary", False)} for d in names]
    state["stage"] = "done"
    state["current_stage"] = "done"
    state["result"] = result
    state["closed_at"] = fs.now()
    state["next_action"] = "none — task %s" % result
    # In the database everything below is ONE transaction: the close line, task.md, the archived state,
    # the deletion of the hot rows, the memory entries and the outbox row land together or not at all.
    # The git measurements above are done: no subprocess runs while it is open.
    in_db = fs.db_for(root) is not None   # asked while the state exists: after remove_state a files task would look like a db one
    # Files have no rollback. Keep the two lines in order until the archive succeeds.
    pending = [] if (waiver is not None or "_session_claim" in state) and not in_db else None
    closing = handoff.prepare_closing(root, state, rt) if result == "closed" else None
    with locks.slot_lock(root):
        with task.owner_write(root, state):
            task.commit_session(root, state, pending)
            if waiver is not None:
                journal.emit(root, state, "review_waived", "guarded review waived, changed files %d" % waiver["files"],
                             waiver, rt=rt, pending=pending)
            journal.emit(root, state, "task_closed", "abandoned" if result == "abandoned" else "",
                 {"abandoned": result == "abandoned", "mode": state["mode"], "w": state["weight"].get("w")},
                 rt=rt, pending=pending)
            report.write_task_md(root, state)
            target = task.archive_state(root, state)
            fs.remove_handoff(root)
            fs.remove_state(root)
            for line in pending or ():
                journal.append_journal(root, state["task_id"], line, files_only=True)
            if in_db:
                memory_in_close_txn(root, state)
                fs.dbx(root, "outbox_add", "export", state["task_id"])
                if is_shared(root):
                    fs.dbx(root, "outbox_add", "push", state["task_id"])
        if closing:
            handoff.publish_closing(root, closing)
    remove_agent_files(root)
    print("%s %s (%s): %s" % (state["task_id"], result, state["mode"],
                              os.path.relpath(fs.task_md_path(root, state), root)))
    print("state: %s" % os.path.relpath(target, root))
    if in_db and is_shared(root):
        sync_after_close(root)
    return in_db


def remove_agent_files(root):
    """The per-agent files in .ai/state/ belong to the task that closed; a missing directory or an OS error is no failure."""
    for path in glob.glob(os.path.join(glob.escape(root), ".ai", "state", "agent-*.json")):
        with contextlib.suppress(OSError):
            os.remove(path)


def is_shared(root):
    """True in the db-shared mode, the one whose record goes to a remote."""
    return fs.rr_store is not None and fs.rr_store.mode(root)["mode"] == "db-shared"


def sync_after_close(root):
    """db-shared: one push attempt after close's local commit (spec Design 8). Whatever fails prints the pending
    line and close still exits 0; RISKRAILS_DB_SYNC=0 makes no attempt. Read by the human and the model."""
    try:
        import memory_remote              # pylint: disable=import-outside-toplevel
    except ImportError:
        return
    con = fs.db_for(root)
    if con is not None:
        for line in memory_remote.attempt_at_close(root, con):
            print(line)


def memory_in_close_txn(root, state):
    """The memory in the database (WP6): inside close's one transaction, export_to_db writes the task's
    entries and its seal on the same connection. A db project's close does not call memory_after_close,
    so it keeps no .ai/memory/ file."""
    try:
        import memory_export              # pylint: disable=import-outside-toplevel
    except ImportError:
        return
    con = fs.db_for(root)
    if con is not None:
        for line in memory_export.export_to_db(con, root, state):
            print(line)


def memory_after_close(root, task_id):
    """§D5: packages mode exports the closed task. Files mode (no memory.json)
    imports nothing and prints nothing (R15). A project that keeps its record in the database
    exports nothing here: cmd_close_v7 does not call it, memory_in_close_txn is its place."""
    if not os.path.exists(os.path.join(root, ".ai", "policies", "memory.json")):
        return
    try:
        import memory_export              # pylint: disable=import-outside-toplevel
    except ImportError:
        return
    memory_export.after_close(root, task_id)
