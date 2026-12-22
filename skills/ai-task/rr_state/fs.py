"""The store: where the state, the session, the journal and the logs live, and the clock, the root search and the one subprocess runner.

shell: ENTRY, read_task_doc, write_task_doc, read_inside, now, now_ms, find_root, find_root_quiet, die, state_path, remove_state, read_session, safe_sensor, find_docs_root, questions_path, read_lines, run_text, read_text, current_tree, ensure_logs, log_path, store_handoff, remove_handoff, db_for, dbx, txn, doc_target, task_in_db, put_doc, state_exists, read_state, write_state
core: session_path, journal_path, _split_files, SLUG_RE, one_line, handoff_path, decision_path, ledger_path, logs_dir, task_md_path
"""

import contextlib
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timezone

try:
    import sensors                        # measurement only; it never writes this file
except ImportError:                       # an old install that shipped state.py alone
    sensors = None

# rr_store.py sits beside state.py; the entry puts that directory on sys.path.
try:
    import rr_store
except ImportError:                       # an old install that shipped state.py alone
    rr_store = None

ENTRY = ""      # the entry's path: the entry sets it (fs.ENTRY = os.path.abspath(__file__)), code here reads it at call time


def now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def now_ms():
    """Millisecond precision, because two journal lines can share a second."""
    stamp = datetime.now(timezone.utc)
    return stamp.strftime("%Y-%m-%dT%H:%M:%S.") + "%03dZ" % (stamp.microsecond // 1000)


def find_root(start):
    d = os.path.abspath(start)
    while True:
        if os.path.isdir(os.path.join(d, ".ai")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            die("no .ai/ directory found above %s — run /rr-setup first" % start)
        d = parent


def find_root_quiet(start):
    """find_root without the refusal: profile runs where there is no .ai/."""
    d = os.path.abspath(start or ".")
    while not os.path.isdir(os.path.join(d, ".ai")):
        if os.path.dirname(d) == d:
            return None
        d = os.path.dirname(d)
    return d


def die(message, code=1):
    """1 validation · 2 argparse · 4 QUESTIONS_PENDING · 5 APPROVAL_REFUSED ·
    6 SCOPE_CHANGE_REQUIRED / run budget / REVIEW_BUDGET (I1, WP4 I4) ·
    7 RUNTIME_HANDOFF_PENDING · 8 DIRECT_MODE_CAP (WP5 I4; one meaning per code)."""
    print("state.py: %s" % message, file=sys.stderr)
    sys.exit(code)


def db_for(root):
    """The database connection when this project's record lives there (storage.json says db), else None.
    A task that began as a file finishes as one: while state.json exists the files serve it (R19). A
    store that cannot be opened ends the command with exit 3 and one line, never a traceback."""
    if rr_store is None:
        return None
    try:
        with rr_store.exit_on_failure():
            return rr_store.task_db(root)
    except ImportError:
        die("python has no sqlite3, and the storage mode of this project is db", 3)
    return None


def dbx(root, name, *args, **kwargs):
    """rr_store.<name>(connection, *args) on the project's database; exit 3 when the store fails."""
    con = db_for(root)
    with rr_store.exit_on_failure():
        return getattr(rr_store, name)(con, *args, **kwargs)


@contextlib.contextmanager
def txn(root):
    """Several writes as ONE transaction in the database (re-entrant); in the files, no more than a block.
    Never hold it across a subprocess."""
    con = db_for(root)
    if con is None:
        yield
        return
    with rr_store.exit_on_failure(), rr_store.write_txn(con):
        yield


def doc_target(path):
    """(connection, task id) when `path` is a task.md the database holds, else None."""
    if rr_store is None or os.path.basename(path) != "task.md":
        return None
    try:
        with rr_store.exit_on_failure():
            return rr_store.task_doc_db(path)
    except ImportError:
        die("python has no sqlite3, and the storage mode of this project is db", 3)
    return None


def task_in_db(root, task_id):
    """A task id the database already holds a record of (a new task never reuses one)."""
    return db_for(root) is not None and dbx(root, "task_known", task_id)


def archived_task(root, task_id):
    con = db_for(root)
    if con is None:
        return os.path.exists(os.path.join(logs_dir(root, task_id), "state.json"))
    with rr_store.exit_on_failure():
        return con.execute("SELECT 1 FROM tasks WHERE task_id=? AND archived_state IS NOT NULL",
                           (task_id,)).fetchone() is not None


def put_doc(path, text):
    """Store task.md in the database when it lives there; False when `path` is a file."""
    target = doc_target(path)
    if target is None:
        return False
    with rr_store.exit_on_failure():
        rr_store.doc_put(target[0], target[1], "task.md", text)
    return True


def state_path(root):
    """The task's state file: state.json, the only name read."""
    return os.path.join(root, ".ai", "state", "state.json")


def state_exists(root):
    if db_for(root) is not None:
        return dbx(root, "hot_get", "state") is not None
    return os.path.exists(state_path(root))


def read_state(root):
    """state.json's text. Raises what open() raises; in the database an absent slot is FileNotFoundError."""
    if db_for(root) is not None:
        body = dbx(root, "hot_get", "state")
        if body is None:
            raise FileNotFoundError(state_path(root))
        return body.decode("utf-8")
    with open(state_path(root), encoding="utf-8") as fh:
        return fh.read()


def write_state(root, state):
    """The one write of the task's state: atomic as a file; one row, with the step and the open decisions a
    hook reads, in the database. Raises OSError on a file that cannot be written."""
    con = db_for(root)
    if con is not None:
        text = json.dumps(state, indent=2, ensure_ascii=False) + "\n"
        step = (state.get("approved_plan") or {}).get("current_step_id")
        with rr_store.exit_on_failure():
            rr_store.hot_put(con, "state", text, task_id=state.get("task_id"),
                             step_id=step if isinstance(step, str) else None,
                             open_decisions=rr_store.hot_count(con, "decision"))
        return
    path = state_path(root)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, path)


def remove_state(root):
    if db_for(root) is not None:
        dbx(root, "hot_del", "state")
        return
    with contextlib.suppress(FileNotFoundError):
        os.remove(os.path.join(root, ".ai", "state", "state.json"))


def preference_path(root, runtime, sid):
    """Keep host IDs out of paths. Never follow a redirected sessions directory."""
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,127}", sid):
        return None
    directory = os.path.join(root, ".ai", "state", "sessions")
    if os.path.realpath(directory) != os.path.join(os.path.realpath(root), ".ai", "state", "sessions"):
        return None
    key = hashlib.sha256((runtime + ":" + sid).encode()).hexdigest()
    return os.path.join(directory, key + ".json")


def closing_path(root):
    # SQLite checkouts keep .ai/state free of task files.
    parent = "local" if rr_store and rr_store.mode(root)["store"] == "db" else "state"
    directory = os.path.join(root, ".ai", parent, "sessions")
    if os.path.realpath(directory) != os.path.join(os.path.realpath(root), ".ai", parent, "sessions"):
        return None
    return os.path.join(directory, "closing.json")


def read_preferences(path):
    if not path or os.path.islink(path):
        return {}
    try:
        info = os.stat(path, follow_symlinks=False)
        if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o600 or info.st_size > 8192:
            return {}
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def write_preferences(path, data):
    """Under question_lock, publish a private sidecar only after Git ignores it."""
    directory = os.path.dirname(path)
    ignore = os.path.join(directory, ".gitignore")
    if not os.path.lexists(ignore):
        with open(ignore, "x", encoding="utf-8") as fh:
            fh.write("*\n")
    if os.path.islink(ignore) or read_text(directory, ".gitignore").strip() != "*":
        die("sessions/.gitignore must exclude every session record")
    fd, tmp = tempfile.mkstemp(dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
        os.replace(tmp, path)
    finally:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(tmp)


def session_path(root):
    return os.path.join(root, ".ai", "state", "session.json")


def ai_unattended():
    """AI_UNATTENDED is set when it is non-empty and not 0, false or no (case
    and blanks ignored): one rule in every reader (risk 0587)."""
    return os.environ.get("AI_UNATTENDED", "").strip().lower() not in ("", "0", "false", "no")


def read_session(root):
    """The hook's sidecar (I5). Absent, half-written or unreadable is normal."""
    try:
        if db_for(root) is not None:
            body = dbx(root, "hot_get", "session")
            data = json.loads(body.decode("utf-8")) if body is not None else {}
        else:
            with open(session_path(root), encoding="utf-8") as fh:
                data = json.load(fh)
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def journal_path(root, task_id):
    return os.path.join(root, ".ai", "reports", task_id, "events.jsonl")


def safe_sensor(call, *args, **kwargs):
    """A bug in a sensor must never be able to stop a task. Anything unexpected
    reads as 'unavailable', which keeps every review the tier asked for."""
    if sensors is None:
        return None
    try:
        return call(*args, **kwargs)
    except Exception:                     # pylint: disable=broad-except
        return None


def _split_files(text):
    return [f.strip() for f in (text or "").split(",") if f.strip()]


def find_docs_root(start):
    """--topic resolves its root from docs/sdlc/, never from .ai/: an intent's
    questions belong to the document they serve, and the sdlc-* skills must work
    in a repository that has no .ai/ at all (I11)."""
    d = os.path.abspath(start)
    while True:
        if os.path.isdir(os.path.join(d, "docs", "sdlc")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            die("no docs/sdlc/ directory found above %s — run /rr-spec first" % start)
        d = parent


SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


def questions_path(root, state, topic):
    if topic:
        # Topic mode is the one writer that runs without .ai/ and therefore
        # without the path guard, so the slug is validated here rather than
        # trusted: it names a file, it never steers one.
        if not SLUG_RE.match(topic):
            die("--topic takes a slug of lowercase letters, digits and hyphens, not %r" % topic)
        return os.path.join(root, "docs", "sdlc", "intent", "%s.questions.md" % topic)
    return task_md_path(root, state)


def read_lines(path):
    target = doc_target(path)
    if target is not None:
        with rr_store.exit_on_failure():
            body = rr_store.doc_get(target[0], target[1], "task.md")
        return None if body is None else body.decode("utf-8").split("\n")
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read().split("\n")
    except OSError:
        return None


def one_line(text, limit=None):
    """Everything a caller writes into a file is collapsed to one line: a newline
    in an answer would otherwise produce a second [Answer]: line, and the file a
    human reads would disagree with the record every command acts on.

    Total on purpose. session.json is written by a hook and the journal takes
    typed data from one, so a value that is not a string is normal input here,
    never a reason to fail the command that was reading it."""
    if text is None:
        return ""
    if not isinstance(text, str):
        text = str(text)
    text = " ".join(text.split())
    return text[:limit] if limit else text


def handoff_path(root):
    return os.path.join(root, ".ai", "state", "handoff.md")


def store_handoff(root, text):
    """The one write of handoff.md: atomic, 0600; one hot row in the database. Raises on failure."""
    if db_for(root) is not None:
        dbx(root, "hot_put", "handoff", text)
        return
    path = handoff_path(root)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    # It carries the user's verbatim instruction, so it is theirs to read.
    # events.jsonl is committed with the task and stays 0644; this one is
    # git-ignored and describes a session.
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def remove_handoff(root):
    if db_for(root) is not None:
        dbx(root, "hot_del", "handoff")
        return
    with contextlib.suppress(OSError):
        os.remove(handoff_path(root))


def decision_path(root):
    return os.path.join(root, ".ai", "state", "decision.json")


def ledger_path(root):
    return os.path.join(root, ".ai", "state", "consent.jsonl")


def read_task_doc(root, task_id, name):
    """Text of a task document, or None. The database first when it holds the task, then the file
    .ai/reports/<task_id>/<name> (plan.md is a file in both storage modes); a file that resolves
    outside the project is not read."""
    if db_for(root) is not None:
        data = dbx(root, "doc_get", task_id, name)
        if data is not None:
            return data.decode("utf-8", "replace")
    return read_inside(root, os.path.join(".ai", "reports", task_id, name))[0]


def write_task_doc(root, task_id, name, text):
    """Store a task document: the database's docs table when the project is in a db mode, else the file
    .ai/reports/<task_id>/<name>; a path that resolves outside the project is refused (read_inside's rule)."""
    data = text.encode("utf-8")
    if db_for(root) is not None:
        dbx(root, "doc_put", task_id, name, data)
        return
    path = os.path.join(root, ".ai", "reports", task_id, name)
    if not os.path.realpath(path).startswith(os.path.realpath(root) + os.sep):
        die("%s resolves outside the project: not written" % os.path.join(".ai", "reports", task_id, name))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)


def read_inside(root, rel):
    """(text, skipped): the file's text, or None when it is absent; skipped is True for a file that
    resolves outside the project, which is never read."""
    path = os.path.join(root, rel)
    if not os.path.lexists(path):
        return None, False
    if not os.path.realpath(path).startswith(os.path.realpath(root) + os.sep):
        return None, True
    try:
        with open(path, "rb") as fh:
            return fh.read(1 << 20).decode("utf-8", "replace"), False
    except OSError:
        return None, False


def run_text(root, argv):
    try:
        return subprocess.run(argv, cwd=root, capture_output=True, text=True, check=False,
                              timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def read_text(root, rel):
    try:
        with open(os.path.join(root, rel), "rb") as fh:
            data = fh.read(1 << 20)
    except OSError:
        return ""
    return "" if b"\0" in data[:8192] else data.decode("utf-8", "replace")


def current_tree(root):
    return safe_sensor(sensors.snapshot_tree, root)


def logs_dir(root, task_id):
    return os.path.join(root, ".ai", "state", "logs", task_id)


def ensure_logs(root, task_id):
    """.ai/state/logs/<task>/, ignored by its own .gitignore (D4), so the shipped
    gitignore snippet stays as it is."""
    base = os.path.join(root, ".ai", "state", "logs")
    os.makedirs(os.path.join(base, task_id), exist_ok=True)
    ignore = os.path.join(base, ".gitignore")
    if not os.path.exists(ignore):
        with open(ignore, "w", encoding="utf-8") as fh:
            fh.write("*\n")


def log_path(root, task_id, name):
    """The one place a command's log goes: .ai/state/logs/<task>/<name>, the
    directory made first."""
    ensure_logs(root, task_id)
    return os.path.join(logs_dir(root, task_id), name)


def task_md_path(root, state):
    return os.path.join(root, ".ai", "reports", state["task_id"], "task.md")


def design_text(root, path):
    """Read the whole input, never a truncated prefix that could hide a change."""
    if not os.path.realpath(path).startswith(os.path.realpath(root) + os.sep):
        die("design input outside project: %s" % path)
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError) as exc:
        die("cannot read design input: %s" % exc)


def save_design(path, digest):
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=os.path.dirname(path), delete=False) as handle:
            tmp = handle.name
            json.dump({"input": digest, "at": now()}, handle)
            handle.write("\n")
        os.replace(tmp, path)
    except OSError as exc:
        if tmp:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
        die("cannot record completed design: %s" % exc)
