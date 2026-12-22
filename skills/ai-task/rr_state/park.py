"""Human-directed task transfers between a private file and the active file or SQLite row."""
import copy
import hashlib
import json
import os
import secrets
from datetime import datetime

try:
    import sensors
except ImportError:  # standalone state reader on an older install
    sensors = None
from rr_state import dialog, fs, labels, ledger, locks, task
from rr_state import runtime as rr_runtime


def stale_age(updated, now, hours):
    try:
        age = (datetime.fromisoformat(now.replace("Z", "+00:00"))
               - datetime.fromisoformat(updated.replace("Z", "+00:00"))).total_seconds()
    except (AttributeError, TypeError, ValueError, OverflowError):
        return None
    return int(age) if age > hours * 3600 else None


def revision(state):
    return hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest()


def offer_stale(root, state, policy, rt):
    settings = policy.get("tasks")
    hours = settings.get("stale_hours", 4) if isinstance(settings, dict) else 4
    if type(hours) not in (int, float) or not 0 <= hours < float("inf"):
        fs.die("tasks.stale_hours must be a non-negative number of hours")
    age = stale_age(state.get("updated_at"), fs.now(), hours)
    if age is None or not task.is_v7(state):
        return
    tid = task.valid_task_id(state.get("task_id"))
    prompt = "TASK_STALE %s idle %dh%02dm (tasks.stale_hours %s)" % (tid, age // 3600, age // 60 % 60, hours)
    command = labels.state_label(root, ["park", "--id", tid, "--by", labels.human_name(root),
                                        "--revision", revision(state)])
    dialog.offer_decision(root, None, "stale", "Stale task", prompt + ". What should happen?",
                          [dict(kind="command", label=command, description="Park it and start the requested task. "
                                "Uncommitted edits stay in this checkout."),
                           dict(kind="choice", label="Resume it", description="Continue with /rr-build --resume."),
                           dict(kind="choice", label="Keep and stop", description="Leave the task in flight and stop.")],
                          "start", rt=rt)
    fs.die(prompt + "\nStale task: Park it and start (run 'state.py park --by <name>' in your terminal, "
           "then retry start) / Resume it (/rr-build --resume) / Keep and stop.")


def parked_path(root, tid):
    directory = os.path.join(root, ".ai", "state", "parked")
    path = os.path.join(directory, task.valid_task_id(tid, "--id") + ".json")
    if os.path.islink(directory) or os.path.islink(path):
        fs.die("refusing a symlink in the parked task path")
    return path


def read_parked(path, tid):
    with open(path, encoding="utf-8") as handle:
        record = json.load(handle)
    state = record.get("state") if isinstance(record, dict) else None
    if not (task.is_v7(state) and state.get("task_id") == tid
            and record.get("phase") in ("parked", "restoring")
            and record.get("digest") == revision(state)
            and isinstance(record.get("dirty_paths"), list) and record.get("tree_at_park")):
        fs.die("invalid parked task at %s; inspect it before retrying" % path)
    return record


def write_parked(path, record, tmp):
    directory = os.path.dirname(path)
    fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(record, handle)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
        if os.name == "posix":
            directory_fd = os.open(directory, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        if read_parked(path, record["state"]["task_id"]) != record:
            fs.die("could not verify the parked copy; leaving the active slot untouched")
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def show_parked(root, new_id):
    directory = os.path.dirname(parked_path(root, new_id))
    if not os.path.isdir(directory):
        return
    for name in sorted(os.listdir(directory)):
        if not name.endswith(".json"):
            continue
        tid = name[:-5]
        if new_id == tid:
            fs.die("task %s is parked; unpark it or use a different id" % tid)
        record = read_parked(parked_path(root, tid), tid)
        print("Parked %s had dirty paths at park time. Check the new baseline: %s"
              % (tid, json.dumps(record["dirty_paths"], ensure_ascii=False)), flush=True)


def private_directory(root, path):
    # Older installs ignore .ai/state/*.json only. Ignore the private directory's
    # contents (including its ignore file) before publishing any sensitive bytes.
    directory = os.path.dirname(path)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    ignore = os.path.join(directory, ".gitignore")
    if not os.path.lexists(ignore):
        with open(ignore, "x", encoding="utf-8") as handle:
            handle.write("*\n")
    # Check before entering the SQLite transaction. O_EXCL below reserves this
    # exact name without following any file created between the check and open.
    tmp = os.path.join(directory, secrets.token_hex(16) + ".tmp")
    for candidate in (path, tmp):
        if sensors.git(root, ["check-ignore", "-q", "--", os.path.relpath(candidate, root)])[0]:
            fs.die("git must ignore the entire .ai/state/parked/ directory before a transfer")
    return tmp


def ledger_end(root):
    return ledger.ledger_size(root) if ledger.ledger_exists(root) else 0


def capture_park(root, state, by):
    tree = fs.current_tree(root)
    if not tree:
        fs.die("cannot capture the worktree; the active task stays in place")
    code, status = sensors.git(root, ["status", "--porcelain=v1", "--no-renames", "-z", "-uall", "--", ".",
                                     ":(exclude).ai/state", ":(exclude).ai/reports", ":(exclude).ai/memory"])
    if code:
        fs.die("cannot capture the worktree; the active task stays in place")
    db = fs.db_for(root) is not None
    if db:
        body = fs.dbx(root, "hot_get", "handoff")
        handoff = body.decode("utf-8") if body is not None else None
    else:
        handoff = fs.read_text(root, ".ai/state/handoff.md")
    return dict(state=state, phase="parked", digest=revision(state), tree_at_park=tree, by=by,
                dirty_paths=[item[3:] for item in status.split("\0") if item], db=db, handoff=handoff)


def park_active(root, args, via):
    if not fs.state_exists(root):
        print("nothing to park")
        return
    state = json.loads(fs.read_state(root))
    if not task.is_v7(state):
        fs.die("park requires a schema-7 task")
    tid = task.valid_task_id(state.get("task_id"))
    path = parked_path(root, tid)
    if (args.id and args.id != tid) or (via == "dialog" and not args.revision) or (
            args.revision and revision(task.apply_defaults(copy.deepcopy(state))) != args.revision):
        fs.die("the task changed since the offer; retry start", 5)
    tmp = private_directory(root, path)
    record = read_parked(path, tid) if os.path.exists(path) else capture_park(root, state, args.by)
    with locks.question_lock(fs.task_md_path(root, state)):
        if (record["phase"] != "parked" or record["state"] != state or record["db"] != (fs.db_for(root) is not None)
                or not fs.state_exists(root) or json.loads(fs.read_state(root)) != state):
            fs.die("task changed during parking; both copies have been preserved")
        if not os.path.exists(path):
            record["ledger_start"] = ledger_end(root)
            write_parked(path, record, tmp)
        if read_parked(path, tid) != record or json.loads(fs.read_state(root)) != state:
            fs.die("task changed while verifying the copy; keeping both slots")
        fs.remove_handoff(root)
        fs.remove_state(root)
    print("parked %s → %s; the tree is untouched" % (tid, os.path.relpath(path, root)))


def resume_ledger(state, record):
    start, end = record["ledger_start"], record["ledger_end"]
    if end > start:
        state.setdefault("dialog", {}).setdefault("parked_intervals", []).append([start, end])


def restore_parked(root, tid):
    path = parked_path(root, tid)
    if not os.path.isfile(path):
        fs.die("no parked task %s" % tid)
    record = read_parked(path, tid)
    tmp = private_directory(root, path)
    state = copy.deepcopy(record["state"])
    tree = fs.current_tree(root)
    with locks.question_lock(fs.task_md_path(root, state)):
        if fs.archived_task(root, tid):
            fs.die("refusing to restore archived task %s" % tid)
        occupied = fs.state_exists(root)
        if occupied:
            if record["phase"] == "restoring":
                resume_ledger(state, record)
            if record["phase"] != "restoring" or json.loads(fs.read_state(root)) != state:
                fs.die("a task is in flight; finish or park it before restoring %s" % tid)
        if record["db"] != (fs.db_for(root) is not None):
            fs.die("storage changed; restore the original storage mode before unparking %s" % tid)
        if not occupied:
            record["phase"] = "restoring"
            record["ledger_end"] = ledger_end(root)
            resume_ledger(state, record)
            write_parked(path, record, tmp)
            fs.write_state(root, state)
        if json.loads(fs.read_state(root)) != state:
            fs.die("restored state differs; keeping the parked copy")
        if record["handoff"] is not None:
            fs.store_handoff(root, record["handoff"])
    # SQLite must have committed before the recovery copy goes away.
    os.unlink(path)
    if tree != record["tree_at_park"]:
        print("WARNING: the tree moved since %s was parked; inspect the changes before resuming" % tid)
    print("unparked %s" % tid)


def cmd_transfer(args, root, rt=rr_runtime.Runtime()):
    parking = args.command == "park"
    via, why = dialog.human_route(root, allow_dialog=parking, rt=rt)
    if via not in ("terminal", "dialog"):
        fs.die("APPROVAL_REFUSED — run %s in your own terminal. %s" % (args.command, why), 5)
    if parking and not args.by.strip():
        fs.die("park needs a name in --by")
    if args.id is not None:
        task.valid_task_id(args.id, "--id")
    try:
        with locks.slot_lock(root):
            if parking:
                park_active(root, args, via)
            else:
                restore_parked(root, args.id)
    except (OSError, ValueError, KeyError, RecursionError) as exc:
        fs.die("cannot %s: %s; check both slots before retrying" % (args.command, exc))
