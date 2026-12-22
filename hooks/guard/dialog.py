"""R36: the hooks' side of the command-choice dialog — the effective switch,
the consent ledger (.ai/state/consent.jsonl) and its reader, and the one
adapter that maps both runtimes' dialog tools to one shape.

state.py keeps its own small reader of the same ledger (spec design item 2);
tests/test_dialog_contract.py feeds both the same fixtures, so they cannot
drift. Nothing here imports state.py: hooks run under `python3 -I -S`, stdlib
only.

The switch has three states (switch_state). Off is today: with
.ai/policies/dialog.json missing or not `enabled: true`, AI_UNATTENDED set or
the runtime's verified dialog tool missing, no caller writes or decides
anything (R36.1, R36.2). Closed: the project's switch is on but the call
cannot be bound to a session that can answer a dialog (a subagent, no session
id, a session id that is not the hook environment's own); the dialog and the
ledger treat it like off, the git consent rule refuses (terminal route). On:
the main session with a session id. effective_switch() is True only for on.
Readers fail open: a missing or unreadable file reads as "nothing open,
nothing picked".
"""
import contextlib
import json
import os
import re
import shlex
import time
from datetime import datetime, timedelta, timezone

from guard.unattended import ai_unattended

LABEL_MAX = 400
WINDOW = (120, 30, 600)                     # window_seconds: default, lower and upper bound
STOP_BLOCKS_MAX = 2
LOCK_STALE_S = 2.0
LINE_MAX = 4096                             # one write; O_APPEND keeps a line whole up to this

DIALOG_TOOL = {"claude": "AskUserQuestion", "codex": "request_user_input"}
# The runtime's own session variable; the same mapping as state.py's. A hook's
# environment carries it for Claude only (spike 2026-10-31: no CODEX_* variable
# reaches a Codex hook), so it is compared only when present and non-empty.
SESSION_ENV = {"claude": "CLAUDE_CODE_SESSION_ID", "codex": "CODEX_THREAD_ID"}
LEDGER_TYPES = {"offer", "pick", "use", "void", "decline", "settle"}
STOP_BLOCK = "stop_block"                   # the Stop loop breaker's count; no reader of consent reads it
LABEL_FORBIDDEN = (";", "&", "|", "\n", "\r", "`", "$(", "<", ">")
# state.py's own patterns, ASCII only: a label the hook accepts state.py accepts.
INTERPRETER_RE = re.compile(r"^python3?$")
INTERPRETER_FLAG_RE = re.compile(r"^-[IS]+$")
# decision_command's wrapping: one `cd <word>` before (a bare word or one single-quoted), a tail|head after.
WRAP_CD_RE = re.compile(r"[ \t]*cd[ \t]+('[^'\n]*'|[^\s;&|'\"`$<>()\\*?\[\]{}~!#]+)[ \t]*(?:;|&&)[ \t]*")
WRAP_PIPE_RE = re.compile(r"(?:tail|head)(?:[ \t]+(?:-n[ \t]*\d{1,6}|-\d{1,6}))?")
PUSH_REF_RE = re.compile(r"^[A-Za-z0-9._/-]+$")
NPX_PACKAGE_RE = re.compile(r"^riskrails@[0-9A-Za-z.+-]+$")
BATCH_ON = {"--by": True, "--why": False}   # `batch on` options, each at most once; True = required. rr_state/labels.py keeps the same table
NOTE_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")   # rr_state/labels.py keeps a copy
NOTE_SHA_RE = re.compile(r"[0-9a-f]{12}")
STORAGE_MODES = ("files-local", "files-shared-light", "files-shared-full", "db-local", "db-shared")   # rr_store.MODES; rr_state/labels.py keeps a copy
TS = "%Y-%m-%dT%H:%M:%SZ"

# hooks/guard/dialog.py -> the plugin root; the Stop reminder names its
# state.py. A label's state.py is checked by form only: on the plugin route the
# hooks run from the plugin cache while the skills run <home>'s state.py, and
# that state.py checks a pick's path against itself (R36.10).
PLUGIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
STATE_PY = os.path.join(PLUGIN, "skills", "ai-task", "state.py")
SESSION_BUSY_MS = 500                       # the session write waits this long, then skips (spec §4)
DB_REL = os.path.join(".ai", "local", "riskrails.sqlite3")


# -- the store: the hooks' DB branch -------------------------------------------
# guard/decision.py holds the loader (store_module, connection, hot): it is the
# module every guard call imports, so the DB branch costs a hook one import less.
# It is imported here only when a call needs the database, so a half-done install
# without it leaves this module, and the consent rule built on it, as they were.
# A hook reads the files first, as it always did; only when its file is absent and
# .ai/local/riskrails.sqlite3 exists does it ask the database, so a mode flipped by git
# pull, a garbled storage.json and a task still in flight in the old store all keep
# working (spec storage-modes §2, R19). A store that cannot be opened or read answers
# "no state", as a missing file does (F6); the SessionStart warning of context-guard.py
# tells the human.

def has_db(root):
    return os.path.isfile(os.path.join(root, DB_REL))


def store_module():
    from guard import decision              # pylint: disable=import-outside-toplevel,cyclic-import
    return decision.store_module()


def connection(root, role):
    from guard import decision              # pylint: disable=import-outside-toplevel,cyclic-import
    return decision.connection(root, role)


def hot(root, slot):
    from guard import decision              # pylint: disable=import-outside-toplevel,cyclic-import
    return decision.hot(root, slot)


def hot_json(root, slot):
    """The JSON object of a hot slot, or None."""
    row = hot(root, slot)
    try:
        data = json.loads(row[0].decode("utf-8", "replace")) if row else None
    except (ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def session_in_db(root):
    """True when the session sidecar lives in the database: no state.json says a task began as a file
    (R19), and the mode is db or the database holds the task in flight."""
    if os.path.exists(os.path.join(root, ".ai", "state", "state.json")) or not has_db(root):
        return False
    try:
        return store_module().mode(root)["store"] == "db" or hot(root, "state") is not None
    except Exception:                       # pylint: disable=broad-exception-caught
        return False


def session_doc(root):
    """The session sidecar as a dict ({} when there is none), from the store it lives in."""
    if session_in_db(root):
        return hot_json(root, "session") or {}
    try:
        with open(os.path.join(root, ".ai", "state", "session.json"), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


def session_update(root, updates):
    """Merge `updates` into the session slot of the database; False when it was skipped (busy, corrupt)."""
    con = connection(root, "hook-write")
    if con is None:
        return False
    try:
        mod = store_module()
        con.execute("PRAGMA busy_timeout=%d" % SESSION_BUSY_MS)
        with mod.write_txn(con):
            body = mod.hot_get(con, "session")
            try:
                data = json.loads(body.decode("utf-8", "replace")) if body else {}
            except (ValueError, RecursionError):
                data = {}
            data = data if isinstance(data, dict) else {}
            data.update(updates)
            mod.hot_put(con, "session", json.dumps(data, ensure_ascii=False))
        return True
    except Exception:                       # pylint: disable=broad-exception-caught
        return False


def store_problem(root):
    """Why the hooks cannot read root's database, or None when they can (or there is none). The text names no
    DSN and no path outside the project: SessionStart shows it to the human and the model (F6)."""
    if not has_db(root):
        return None
    try:
        mod = store_module()
        import sqlite3                      # pylint: disable=import-outside-toplevel,unused-import
    except ImportError:
        return "this Python has no sqlite3 under -I -S"
    except Exception:                       # pylint: disable=broad-exception-caught
        return "the plugin's rr_store.py cannot be loaded"
    con = connection(root, "hook-read")
    if con is None:
        return "the database cannot be opened (busy, not a database, or a schema this plugin does not read)"
    try:
        if mod.quick_check(con):
            return "the database failed its integrity check"
    except Exception:                       # pylint: disable=broad-exception-caught
        return "the database failed its integrity check"
    return None


def stamp(at):
    return at.strftime(TS)


def parse_ts(text):
    try:
        return datetime.strptime(text, TS).replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def canonical(obj):
    """One spelling of a JSON value, for comparing what was offered with what came back."""
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


# -- the switch ---------------------------------------------------------------
JSON_DEPTH_MAX = 64                       # one nesting cap for both switches, not the stack's


def json_loads_capped(text):
    """json.loads(text), except that a text nested deeper than JSON_DEPTH_MAX is
    malformed (ValueError). The parser's own limit moves with the stack depth, so
    the hook and state.py could disagree; this scan does not recurse."""
    depth, in_str, esc = 0, False, False
    for ch in text:
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch in "[{":
            depth += 1
            if depth > JSON_DEPTH_MAX:
                raise ValueError("JSON nested deeper than %d" % JSON_DEPTH_MAX)
        elif ch in "]}":
            depth -= 1
    return json.loads(text)


def dialog_policy(root):
    """.ai/policies/dialog.json when it says enabled: true, else None."""
    try:
        with open(os.path.join(root, ".ai", "policies", "dialog.json"), encoding="utf-8") as fh:
            data = json_loads_capped(fh.read())
    except (OSError, ValueError, TypeError, RecursionError):
        return None
    if not isinstance(data, dict) or data.get("enabled") is not True:
        return None

    def bounded(key, default, low, high):
        value = data.get(key, default)
        value = value if isinstance(value, int) and not isinstance(value, bool) else default
        return min(high, max(low, value))
    return {"window_seconds": bounded("window_seconds", *WINDOW),
            "stop_blocks_max": bounded("stop_blocks_max", STOP_BLOCKS_MAX, 0, STOP_BLOCKS_MAX),
            "background_sessions": data.get("background_sessions") is True}


def unattended(policy):
    """True when the run is declared unattended: AI_UNATTENDED always; the
    runtime's own marker (CLAUDE_CODE_SESSION_ATTENDED=0: a background job,
    `claude -p`, the SDK) unless the project opts in with background_sessions:
    true, for background jobs of the CLI a human is still chatting in. The
    opt-in never covers an SDK entrypoint (CLAUDE_CODE_ENTRYPOINT sdk-*:
    `claude -p`, an SDK host — nobody there answers the dialog; risk ffae).
    state.py's dialog_on() keeps the same rule."""
    if ai_unattended():
        return True
    background = policy.get("background_sessions") and \
        not os.environ.get("CLAUDE_CODE_ENTRYPOINT", "").startswith("sdk-")
    return os.environ.get("CLAUDE_CODE_SESSION_ATTENDED") == "0" and not background


def runtime_home(runtime):
    if runtime == "codex":
        return os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")


def dialog_tool(runtime):
    """The runtime's dialog tool when the installer verified it (profile.json
    dialog.tool, R36.19), else None: Codex stays off on an unverified version.
    Only an installer from 7b on writes dialog.tool, always under riskrails/."""
    try:
        with open(os.path.join(runtime_home(runtime), "riskrails", "profile.json"), encoding="utf-8") as fh:
            tool = (json_loads_capped(fh.read()).get("dialog") or {}).get("tool")
    except (OSError, ValueError, AttributeError, RecursionError):
        return None
    return tool if runtime in DIALOG_TOOL and tool == DIALOG_TOOL[runtime] else None


def payload_runtime(payload, hook_file):
    """Codex's envelope carries turn_id, Claude's prompt_id (docs/dialog-spike.md);
    an envelope with neither is read from where the hook is installed."""
    if isinstance(payload, dict):
        if "turn_id" in payload or payload.get("tool_name") == DIALOG_TOOL["codex"]:
            return "codex"
        if "prompt_id" in payload or payload.get("tool_name") == DIALOG_TOOL["claude"]:
            return "claude"
    return "codex" if "%s.codex%s" % (os.sep, os.sep) in os.path.abspath(hook_file) else "claude"


def switch_state(root, runtime, payload):
    """"off", "closed" or "on". Off is today's route: no root, the project's
    switch not on, AI_UNATTENDED or the runtime's unattended marker set, or no
    verified dialog tool. Closed: the switch is on but this call cannot be bound
    to a session that can answer a dialog: a payload that is not an object, a
    subagent (agent_id), no session id, or a session id other than the one the
    hook's own environment carries. On: otherwise."""
    policy = dialog_policy(root) if root else None
    if policy is None or unattended(policy):
        return "off"
    if dialog_tool(runtime) is None:
        return "off"
    if not isinstance(payload, dict) or payload.get("agent_id") or not payload.get("session_id"):
        return "closed"
    own = os.environ.get(SESSION_ENV.get(runtime, ""))
    return "closed" if own and own != payload.get("session_id") else "on"


def effective_switch(root, runtime, payload):
    """True only when switch_state() is "on"; "off" and "closed" are both no
    dialog, no decision and no ledger write for every caller."""
    return switch_state(root, runtime, payload) == "on"


# -- labels -------------------------------------------------------------------

def validate_label(label):
    """None when `label` may stand for a command (R36.4), else why not; the
    rule of state.py's validate_label, checked again when a pick is recorded."""
    if not isinstance(label, str) or not label or label != label.strip():
        return "a label is a non-empty string without surrounding blanks"
    if len(label) > LABEL_MAX or not label.isprintable():
        return "a label is at most %d printable characters" % LABEL_MAX
    if any(c in label for c in LABEL_FORBIDDEN):
        return "a label is one simple command"
    try:
        tokens = shlex.split(label)
    except ValueError:
        return "a label must split as a shell command"
    if tokens[:2] == ["git", "commit"]:
        return None
    if tokens[:2] == ["git", "push"]:
        refs_ok = len(tokens) == 4 and all(PUSH_REF_RE.match(t) and not t.startswith("-") for t in tokens[2:])
        return None if refs_ok else "a push label is exactly 'git push <remote> <branch>'"
    if tokens[:1] == ["npx"] and len(tokens) >= 3 and NPX_PACKAGE_RE.match(tokens[1]) and tokens[-1] == "--yes":
        return None
    if state_label_ok(tokens):
        return None
    return ("a label starts with git commit, git push, a human-only state.py command (approve, reject, "
            "profile set, verify/review/start --by, batch on --by, memory enable, storage migrate --to <mode> --apply, note bind|unbind <name> --sha <12 hex>) or npx riskrails@<v>")


def state_label_ok(tokens):
    """python3 [-I|-S…] <…/state.py> approve|reject|profile set|verify --by|
    review --by|start --mode … --by|batch on --by S [--why S]|memory enable [--author S] [--period month|quarter|year]
    [--index none|sqlite]: each option at most once, as two words, in any order, and no other
    memory verb; storage migrate --to <MODE> --apply, exactly; note bind|unbind <name> --sha <12 hex>, exactly. rr_state/labels.py keeps the same rule;
    tests/test_dialog_contract.py pins the two equal."""
    if not tokens or not INTERPRETER_RE.match(tokens[0]):
        return False
    i = 1
    while i < len(tokens) and INTERPRETER_FLAG_RE.match(tokens[i]):
        i += 1
    if i >= len(tokens) or os.path.basename(tokens[i]) != "state.py":
        return False
    rest = tokens[i + 1:]
    while rest[:1] in (["--root"], ["--runtime"]) and len(rest) >= 2:
        rest = rest[2:]
    if rest[:1] == ["park"]:
        return (len(rest) == 7 and rest[1::2] == ["--id", "--by", "--revision"]
                and bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", rest[2])) and ".." not in rest[2]
                and bool(rest[4].strip()) and not rest[4].startswith("-") and bool(re.fullmatch("[0-9a-f]{64}", rest[6])))
    if rest[:1] == ["note"]:
        return (len(rest) == 5 and rest[1] in ("bind", "unbind") and bool(NOTE_NAME_RE.fullmatch(rest[2]))
                and rest[3] == "--sha" and bool(NOTE_SHA_RE.fullmatch(rest[4])))
    if rest[:2] == ["storage", "migrate"]:
        return len(rest) == 5 and rest[2] == "--to" and rest[3] in STORAGE_MODES and rest[4] == "--apply"
    if rest[:2] == ["batch", "on"]:
        names, values = rest[2::2], rest[3::2]
        return (len(names) == len(values) == len(set(names)) and set(names) <= set(BATCH_ON)
                and all(n in names for n, need in BATCH_ON.items() if need)
                and all(v[:1] not in ("", "-") for v in values))
    if rest[:1] in (["approve"], ["reject"]) or rest[:2] == ["profile", "set"]:
        return True
    if rest[:1] in (["verify"], ["review"]):
        return "--by" in rest
    if rest[:2] == ["memory", "enable"]:
        # The pick is the exact command the human read: no `--opt=value`, no abbreviation argparse would
        # take, no positional, an option once, a value of its own kind (an author never starts with '-').
        names, values = rest[2::2], rest[3::2]
        kinds = {"--author": None, "--period": ("month", "quarter", "year"), "--index": ("none", "sqlite")}
        return (len(names) == len(values) == len(set(names)) and set(names) <= set(kinds)
                and all((v[:1] not in ("", "-")) if kinds[n] is None else v in kinds[n]
                        for n, v in zip(names, values)))
    return rest[:1] == ["start"] and "--mode" in rest and "--by" in rest


# -- decisions ----------------------------------------------------------------

def read_decisions(root):
    """The open decisions of .ai/state/decision.json, in file order; [] when
    there is none or it cannot be read (only state.py writes it). With no file, the database's
    `decision` slot, the same bytes."""
    try:
        with open(os.path.join(root, ".ai", "state", "decision.json"), encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        data = hot_json(root, "decision")
    except (OSError, ValueError, TypeError, RecursionError):
        return []
    opened = data.get("open") if isinstance(data, dict) else None
    return [d for d in opened if isinstance(d, dict) and d.get("id")] if isinstance(opened, list) else []


def decision_parts(decision):
    """state.py's dialog_questions: a command list is one multi-select unless a
    label holds ", " (a joined answer would be ambiguous); then one
    single-select per command, the safe choice first. [(options, multi)]."""
    options = [o for o in decision.get("options") or [] if isinstance(o, dict)]
    commands = [o for o in options if o.get("kind") == "command"]
    if decision.get("multi_select") and any(", " in str(o.get("label")) for o in commands):
        safe = [o for o in options if o.get("kind") == "choice"][:1]
        return [(safe + [o], False) for o in commands]
    return [(options, bool(decision.get("multi_select")))]


QUESTION_MAX = 1200  # state.py's


def part_question(question, i, n):
    """state.py's part_question: part i of n of a split decision is
    "<question> (i of n)", the question cut so the whole fits QUESTION_MAX."""
    if n < 2:
        return question
    suffix = " (%d of %d)" % (i, n)
    return (question or "")[:QUESTION_MAX - len(suffix)] + suffix


def offered(decisions, runtime):
    """What a dialog call for these decisions carries, question by question:
    (decision, options, the question as sent) — state.py's dialog_payload."""
    out = []
    for decision in decisions:
        parts = decision_parts(decision)
        for i, (options, multi) in enumerate(parts, 1):
            item = {"question": part_question(decision.get("question"), i, len(parts)),
                    "header": decision.get("header"),
                    "options": [{"label": o.get("label"), "description": o.get("description") or (
                        "the session runs exactly this, once" if o.get("kind") == "command" else "nothing runs")}
                                for o in options]}
            if runtime == "codex":
                item = dict({"id": "%s%s" % (str(decision["id"]).lower(), "_%d" % i if len(parts) > 1 else "")},
                            **item)
            else:
                item["multiSelect"] = multi
            out.append((decision, options, item))
    return out


def question_key(question, runtime):
    """What identifies a question across the call: its text, header, labels
    with the descriptions the human read and, on Codex, its id. multiSelect is
    the model's to echo."""
    if not isinstance(question, dict):
        return None
    labels = [[o.get("label"), o.get("description")] if isinstance(o, dict) else None
              for o in question.get("options") or []]
    key = [question.get("question"), question.get("header"), labels]
    return canonical(key + [question.get("id")] if runtime == "codex" else key)


# -- the adapter --------------------------------------------------------------

def response_questions(runtime, payload):
    """The questions the dialog showed, in order."""
    source = payload.get("tool_response") if runtime == "claude" else None
    questions = source.get("questions") if isinstance(source, dict) else None
    if not isinstance(questions, list):
        tool_input = payload.get("tool_input")
        questions = tool_input.get("questions") if isinstance(tool_input, dict) else None
    return [q if isinstance(q, dict) else {} for q in questions] if isinstance(questions, list) else []


def adapt_response(runtime, payload):
    """The human's answers, one list of items per question shown, from
    tool_response — the harness's record, never the model's text (R36.6).

    Claude: answers keyed by question text, a multi-select's labels joined
    with ", "; two questions with one text cannot be told apart, so both read
    as unanswerable (a split decision's parts are numbered "(i of n)" to differ). Codex: tool_response is a JSON string,
    answers[<id>].answers is a list; "None of the above" and "user_note: …"
    are items like any other, and match no label."""
    questions = response_questions(runtime, payload)
    if runtime == "codex":
        try:
            answers = json.loads(payload.get("tool_response") or "").get("answers")
        except (ValueError, TypeError, AttributeError, RecursionError):
            answers = None
        out = []
        for q in questions:
            entry = answers.get(q.get("id")) if isinstance(answers, dict) else None
            items = entry.get("answers") if isinstance(entry, dict) else None
            out.append([i for i in items if isinstance(i, str)] if isinstance(items, list) else [])
        return out
    response = payload.get("tool_response")
    answers = response.get("answers") if isinstance(response, dict) else None
    texts = [q.get("question") for q in questions]
    out = []
    for q in questions:
        answer = answers.get(q.get("question")) if isinstance(answers, dict) else None
        if not isinstance(answer, str) or not answer or texts.count(q.get("question")) > 1:
            out.append([""] if texts.count(q.get("question")) > 1 else [])
        else:
            out.append(answer.split(", ") if q.get("multiSelect") else [answer])
    return out


# -- the ledger ---------------------------------------------------------------

def ledger_path(root):
    return os.path.join(root, ".ai", "state", "consent.jsonl")


def ledger_in_db(root):
    """True when the consent ledger is the database's: there is one, and neither decision.json nor
    consent.jsonl says the decision began in the files (R19). A hook appends consent to the store the
    decision came from."""
    return has_db(root) and not os.path.exists(os.path.join(root, ".ai", "state", "decision.json")) \
        and not os.path.exists(ledger_path(root))


@contextlib.contextmanager
def ledger_lock(root):
    """consent.lock by O_EXCL, portable where flock is not; a lock older than
    LOCK_STALE_S belongs to a writer that died and is taken over (R36.6). In the
    database the lock is the write transaction, committed with synchronous=FULL:
    what a pick spent is read and written under it, and no file is created."""
    if ledger_in_db(root):
        con = connection(root, "hook-write")
        if con is None:
            raise OSError("the consent ledger of the database cannot be opened")
        mod = store_module()
        con.execute("PRAGMA synchronous=FULL")
        try:
            with mod.write_txn(con):
                yield
        finally:
            con.execute("PRAGMA synchronous=NORMAL")
        return
    path = os.path.join(root, ".ai", "state", "consent.lock")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    deadline = time.time() + 2 * LOCK_STALE_S
    while True:
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
            break
        except FileExistsError:
            with contextlib.suppress(OSError):
                if time.time() - os.stat(path).st_mtime > LOCK_STALE_S:
                    os.remove(path)
                    continue
            if time.time() > deadline:
                raise OSError("consent.lock is held and cannot be taken over") from None
            time.sleep(0.02)
    try:
        yield
    finally:
        with contextlib.suppress(OSError):
            os.remove(path)


def ledger_append(root, line):
    """One line, one write, O_APPEND; called under ledger_lock. A line over
    LINE_MAX bytes is refused whole (OSError) rather than torn."""
    write_line(root, encode_line(line))


def encode_line(line):
    line = dict({"v": 1}, **line)
    line.setdefault("at", stamp(datetime.now(timezone.utc)))
    data = (json.dumps(line, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    if len(data) > LINE_MAX:
        raise OSError("a consent line is over %d bytes" % LINE_MAX)
    return data


def write_line(root, data):
    if ledger_in_db(root):
        con = connection(root, "hook-write")
        if con is None:
            raise OSError("the consent ledger of the database cannot be opened")
        store_module().consent_append(con, data)
        return
    fd = os.open(ledger_path(root), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        if os.write(fd, data) != len(data):
            raise OSError("short write to consent.jsonl")
    finally:
        os.close(fd)


def read_ledger(root, path=None, types=LEDGER_TYPES):  # pylint: disable=dangerous-default-value  # read-only: `types` is only tested with `in`, never mutated
    """Every well-formed line of the given types, in order; a torn or foreign
    line is skipped, so a damaged ledger shows fewer picks, never more."""
    entries = []
    try:
        if path is None and ledger_in_db(root):
            lines = db_consent_lines(root)
            fh = None
        else:
            fh = open(path or ledger_path(root), encoding="utf-8")  # pylint: disable=consider-using-with
            lines = fh
        try:
            for raw in lines:
                try:
                    entry = json.loads(raw)
                except (ValueError, RecursionError):
                    continue
                if isinstance(entry, dict) and entry.get("v") == 1 and entry.get("type") in types:
                    entries.append(entry)
        finally:
            if fh is not None:
                fh.close()
    except OSError:
        return []
    return entries


def db_consent_lines(root):
    """The database's consent lines in order; [] when it cannot be read: fewer picks, never more."""
    con = connection(root, "hook-read")
    try:
        return store_module().consent_lines(con) if con is not None else []
    except Exception:                       # pylint: disable=broad-exception-caught
        return []


def ledger_index(ledger):
    """(used {id: at}, voided ids, settled decisions, {decision: (call, picks of
    its latest dialog call)}) — what live_picks and pending read."""
    used, voided, settled, rounds = {}, set(), set(), {}
    for entry in ledger:
        kind = entry.get("type")
        if kind == "use":
            used[entry.get("id")] = parse_ts(entry.get("at"))
        elif kind == "void":
            voided.update(entry.get("ids") or [])
        elif kind == "settle":
            settled.add(entry.get("decision"))
        elif kind == "pick" and isinstance(entry.get("order"), int) and not isinstance(entry.get("order"), bool):
            call, chain = rounds.get(entry.get("decision"), (None, []))
            if chain and call == entry.get("tool_use_id"):
                chain.append(entry)
            else:
                rounds[entry.get("decision")] = (entry.get("tool_use_id"), [entry])
    return used, voided, settled, rounds


def live_picks(ledger, session, at):
    """The picks a command may consume at `at` (R36.7): of each decision's
    latest dialog call (one tool_use_id), unused, not voided, the decision not
    settled, same session, inside the window — and only the first unused one
    in its order. A later pick's window restarts when the one before is used."""
    used, voided, settled, rounds = ledger_index(ledger)
    live = []
    for decision, (_, chain) in rounds.items():
        if decision in settled:
            continue
        previous_use = None
        for pick in sorted(chain, key=lambda p: p["order"]):
            if pick.get("id") in used:
                previous_use = used[pick.get("id")]
                continue
            picked, expires = parse_ts(pick.get("at")), parse_ts(pick.get("expires_at"))
            if pick.get("id") in voided or pick.get("session") != session or not picked or not expires:
                break
            if previous_use and previous_use > picked:
                expires = previous_use + (expires - picked)
            if at <= expires:
                live.append(pick)
            break
    return live


def bound(decisions, runtime, session):
    """The decisions of this runtime and session: the one that opened a
    decision answers it (state.py records both; a decision with neither is
    everyone's, as before 7d2)."""
    return [d for d in decisions if d.get("runtime") in (None, "", runtime) and d.get("session") in (None, "", session)]


def pending(decisions, ledger):
    """The decisions still waiting (state.py's prune_decisions): not settled,
    and not every command pick of their latest dialog call used."""
    used, _, settled, rounds = ledger_index(ledger)
    out = []
    for decision in decisions:
        commands = {o.get("n") for o in decision.get("options") or [] if isinstance(o, dict) and o.get("kind") == "command"}
        picks = [p for p in rounds.get(decision.get("id"), (None, []))[1] if p.get("option") in commands]
        if decision.get("id") in settled or (picks and all(p.get("id") in used for p in picks)):
            continue
        out.append(decision)
    return out


def unused_picks(ledger, decision_ids, session):
    """The ids of this session's picks of the latest dialog call not yet used
    or voided, for every decision named: what a mismatch voids (R36.8)."""
    used, voided, _, rounds = ledger_index(ledger)
    return [p.get("id") for d in decision_ids for p in rounds.get(d, (None, []))[1]
            if p.get("session") == session and p.get("id") not in used and p.get("id") not in voided]


def unanswered_offer(ledger, session, tool_use_id, decision_ids):
    """This session's last offer when it named an open decision and no pick or
    decline of its call followed, seen from a later tool call: the recorder
    did not run (R36.15)."""
    offers = [e for e in ledger if e.get("type") == "offer" and e.get("session") == session]
    if not offers or not offers[-1].get("tool_use_id") or offers[-1].get("tool_use_id") == tool_use_id:
        return None
    call = offers[-1]["tool_use_id"]
    if any(e.get("type") in ("pick", "decline") and e.get("tool_use_id") == call for e in ledger):
        return None
    names = [d for d in offers[-1].get("decisions") or [] if d in decision_ids]
    return dict(offers[-1], decisions=names) if names else None


# git in command position — after a separator, NAME=value words and exec-like
# prefixes, with its global options — running commit or push as its subcommand.
# `git stash push`, `git grep commit`, `echo git commit` are not that.
GIT_CONSENT_RE = re.compile(
    r"(?:^|[|;&(\n]|\$\()\s*(?:(?:[A-Za-z_][A-Za-z0-9_]*=\S*|env|command|exec|nohup|time|sudo)\s+)*"
    r"git(?:\s+(?:-[Cc]\s+\S+|--?[A-Za-z][\w-]*(?:=\S+)?))*\s+(commit|push)(?=$|[\s|;&)])([^|;&\n)]*)")
HUMAN_VERB_RE = re.compile(r"(^|\s)(approve|reject|park|unpark)(\s|$)|(^|\s)profile\s+set(\s|$)|"
                           r"(^|\s)(verify|review|start)(\s.*)?\s--by(\s|=|$)|(^|\s)note\s+(bind|unbind)(\s|$)")
DECISION_VERBS = ("show", "settle", "fallback")


def needs_consent(command):
    """A git commit or push that would change something: what the consent rule
    (R36.9) asks a pick for. Help and a push's dry run change nothing."""
    for match in GIT_CONSENT_RE.finditer(command):
        rest = match.group(2).split()
        if "--help" in rest or "-h" in rest:
            continue
        if match.group(1) == "push" and ("--dry-run" in rest or "-n" in rest):
            continue
        return True
    return False


def guarded(command):
    """git commit/push or a human-only state.py command: what a mismatch with
    the next live pick voids the picks for (R36.8)."""
    return bool(needs_consent(command)
                or (("state.py" in command or "STATE" in command) and HUMAN_VERB_RE.search(command)))


def gate_root_of(target, cwd, root):
    """True when `cd <target>` from cwd lands where the nearest .ai/ is root's: a cd
    the next call carries over must not take the gate to another project (review M1)."""
    try:
        d = os.path.realpath(os.path.join(cwd or os.getcwd(), target))
        if not os.path.isdir(d):
            return False
        while not os.path.isdir(os.path.join(d, ".ai")):
            parent = os.path.dirname(d)
            if parent == d:
                return False
            d = parent
        return d == os.path.realpath(root)
    except (OSError, ValueError):           # a NUL in the path, a vanished cwd
        return False


def decision_command(command, root, cwd):
    """`[python3 [-I…]] <…/state.py | $STATE> [--root X] decision show|settle|
    fallback …` as one simple command: the third thing the gate lets through.
    One leading `cd <dir> ;|&&` and a trailing `2>&1` and/or `| tail|head [-n] N`
    are peeled first (D62/D63: an agent wraps its commands so); nothing else may
    stand beside it. The cd only when it stays under the gate's root (gate_root_of)."""
    if "decision" not in command:
        return False
    lead = WRAP_CD_RE.match(command)
    if lead:
        if not gate_root_of(lead.group(1).strip("'"), cwd, root):
            return False
        command = command[lead.end():]
    # The trailing peel is by hand, linear: a regex searched to the end is quadratic on padding.
    head, bar, pipe = command.rstrip().rpartition("|")
    if bar and WRAP_PIPE_RE.fullmatch(pipe.strip()):
        command = head
    command = command.rstrip()
    if command.endswith("2>&1") and command[-5:-4].isspace():
        command = command[:-4]
    if any(c in command for c in LABEL_FORBIDDEN):
        return False
    try:
        tokens = shlex.split(command)
    except ValueError:
        return False
    i = 0
    if tokens and INTERPRETER_RE.match(tokens[0]):
        i = 1
        while i < len(tokens) and INTERPRETER_FLAG_RE.match(tokens[i]):
            i += 1
    if i >= len(tokens) or not (os.path.basename(tokens[i]) == "state.py" or tokens[i] in ("$STATE", "${STATE}")):
        return False
    rest = tokens[i + 1:]
    while rest and ((rest[0] in ("--root", "--runtime") and len(rest) >= 2) or rest[0].startswith("--root=")):
        rest = rest[1:] if rest[0].startswith("--root=") else rest[2:]
    return len(rest) >= 2 and rest[0] == "decision" and rest[1] in DECISION_VERBS


def is_git_label(label):
    return (label or "").split()[:1] == ["git"]


def is_npx_label(label):
    return (label or "").split()[:1] == ["npx"]


def used_note(pick):
    """What a deny after the gate spent a git pick adds (review focus 1)."""
    return ("\n\nThe pick %s was used by this call and is spent; the command did not run. To ask the human "
            "again, open a new decision: state.py decision open --kind commit --command \"<command>\"."
            % pick.get("id"))


def next_live_pick(root, session_id, now):
    """The one pick a command may match now, or None: the live pick picked
    first (R36.7, 'only the next live pick in order')."""
    live = live_picks(read_ledger(root), session_id, now) if session_id else []
    if not live:
        return None
    return min(live, key=lambda p: (p.get("at") or "", p["order"]))


# -- the recorder (PostToolUse on the dialog tool) ----------------------------

def record(root, runtime, payload, now=None):
    """Turn one dialog call's answers into ledger lines (R36.6) and return them.

    Only questions equal to an open decision's count; a free dialog consents to
    nothing. Per decision: every answer item must be an offered label, else a
    `decline` (no answer, other text, an ambiguous join, a label that fails the
    rule) whose text is not stored. Commands picked become one `pick` each, in
    offered order; a decision answered only with a choice gets one `pick` of it.
    The caller has checked effective_switch()."""
    now = (now or datetime.now(timezone.utc)).replace(microsecond=0)
    policy = dialog_policy(root)
    decisions = read_decisions(root)
    if policy is None or not decisions or payload.get("tool_name") != DIALOG_TOOL.get(runtime):
        return []
    # A runtime's payload always carries both (7.0): without the call's id the
    # round cannot be told from another, and without the transcript `consent
    # audit` cannot check it.
    if not payload.get("tool_use_id") or not payload.get("transcript_path"):
        return []
    by_key = {question_key(item, runtime): (decision, options) for decision, options, item in
              offered(decisions, runtime)}
    answered = {}                             # decision id -> [decision, [(options, items)]]
    for question, items in zip(response_questions(runtime, payload), adapt_response(runtime, payload)):
        hit = by_key.get(question_key(question, runtime))
        if hit:
            answered.setdefault(hit[0]["id"], [hit[0], []])[1].append((hit[1], items))
    if not answered:
        return []
    common = {"session": payload.get("session_id"), "tool_use_id": payload["tool_use_id"]}
    lines = [dict({"type": "offer", "decisions": sorted(answered)}, **common)]
    for decision, parts in answered.values():
        picked, why = choose(decision, parts)
        if why:
            lines.append(dict({"type": "decline", "decision": decision["id"], "why": why}, **common))
            continue
        for order, option in enumerate(picked, 1):
            lines.append(dict({"type": "pick", "decision": decision["id"], "option": option.get("n"),
                               "order": order, "label": option.get("label")}, **common,
                              transcript=payload["transcript_path"], runtime=runtime,
                              at=stamp(now), expires_at=stamp(now + timedelta(seconds=policy["window_seconds"]))))
    written = []
    with ledger_lock(root):
        next_id = 1 + max([int(e["id"][1:]) for e in read_ledger(root) if e.get("type") == "pick" and
                           isinstance(e.get("id"), str) and e["id"][1:].isdigit()] or [0])
        for line in lines:
            if line["type"] == "pick":
                line = dict({"id": "C%d" % next_id}, **line)
                next_id += 1
            written.append(dict(line, at=line.get("at") or stamp(now)))
        # The round lands whole or not at all: every line is sized before the first write.
        for data in [encode_line(line) for line in written]:
            write_line(root, data)
    return [dict({"v": 1}, **line) for line in written]


def choose(decision, parts):
    """(options picked, None) or (None, why it is a decline)."""
    commands, choices = [], []
    for options, items in parts:
        if not items or items == [""]:
            return None, "ambiguous" if items == [""] else "no answer"
        labels = {o.get("label"): o for o in options}
        if any(item not in labels for item in items) or len(set(items)) != len(items):
            return None, "other text"
        for item in items:
            (commands if labels[item].get("kind") == "command" else choices).append(labels[item])
    split = len(decision_parts(decision)) > 1
    if commands and choices and not split:
        return None, "ambiguous"
    if commands:
        if any(validate_label(o.get("label")) for o in commands):
            return None, "label"
        return sorted({id(o): o for o in commands}.values(), key=lambda o: o.get("n") or 0), None
    return choices[:1], None


# -- Stop ---------------------------------------------------------------------

def dialog_payload(decisions, runtime):
    """The JSON the agent sends to the dialog tool, as state.py prints it."""
    return {"questions": [item for _, _, item in offered(decisions, runtime)][:4]}
