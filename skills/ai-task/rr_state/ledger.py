"""ledger: the consent ledger and the decision file, read and written as plain data.

core: LEDGER_LINE_MAX, LEDGER_TYPES, parse_ts, latest_rounds, next_decision_id
shell: ledger_append, read_ledger, live_picks, read_decisions, write_decisions, load_decision_doc, decisions_exist, ledger_exists, ledger_size, read_ledger_from
"""
import contextlib
import json
import os
import re
from datetime import datetime, timezone

from rr_state import fs

LEDGER_LINE_MAX = 4096
LEDGER_TYPES = {"offer", "pick", "use", "void", "decline", "settle"}


def ledger_append(root, entry):
    """One line, one write, O_APPEND; called under ledger_lock."""
    line = dict({"v": 1}, **entry)
    line["at"] = fs.now()
    payload = (json.dumps(line, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    if len(payload) > LEDGER_LINE_MAX:
        raise OSError("a consent line is over %d bytes" % LEDGER_LINE_MAX)
    if fs.db_for(root) is not None:
        fs.dbx(root, "consent_append", payload)
        return
    fd = os.open(fs.ledger_path(root), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
    try:
        if os.write(fd, payload) != len(payload):
            raise OSError("short write to consent.jsonl")
    finally:
        os.close(fd)


def read_ledger(root, path=None):
    """Every well-formed line, in order. A torn or foreign line is skipped, so a
    damaged ledger can only show fewer picks than were written (fails closed).
    The hooks keep their own reader (hooks/guard/dialog.py, 7d1); the contract
    test feeds both the same fixtures."""
    entries = []
    try:
        if path is None and fs.db_for(root) is not None:
            lines = [raw.decode("utf-8", "replace") for raw in fs.dbx(root, "consent_lines")]
            fh = None
        else:
            fh = open(path or fs.ledger_path(root), encoding="utf-8")  # pylint: disable=consider-using-with
            lines = fh
        try:
            for raw in lines:
                try:
                    entry = json.loads(raw)
                except (ValueError, RecursionError):
                    continue
                if isinstance(entry, dict) and entry.get("v") == 1 and entry.get("type") in LEDGER_TYPES:
                    entries.append(entry)
        finally:
            if fh is not None:
                fh.close()
    except OSError:
        return []
    return entries


def parse_ts(text):
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def latest_rounds(ledger):
    """decision -> the picks of its latest dialog call (one tool_use_id). A
    re-offer's picks replace the earlier round's whatever became of them, so an
    expired, voided or other-session pick never blocks the new one (R36.8)."""
    rounds = {}
    for entry in ledger:
        if entry["type"] == "pick" and isinstance(entry.get("order"), int):
            call, picks = rounds.get(entry.get("decision"), (None, []))
            if not picks or call != entry.get("tool_use_id"):
                rounds[entry.get("decision")] = (entry.get("tool_use_id"), [entry])
            else:
                picks.append(entry)
    return {decision: picks for decision, (_, picks) in rounds.items()}


def live_picks(ledger, session, at=None):
    """The picks a command may consume now (R36.7): of each decision's latest
    round, unused, not voided, the decision not settled, same session, inside
    the window — and only the first unused one in its order. A later pick's
    window restarts when the one before it is used."""
    at = at or datetime.now(timezone.utc)
    used, voided, settled = {}, set(), set()
    for entry in ledger:
        kind = entry["type"]
        if kind == "use":
            used[entry.get("id")] = parse_ts(entry.get("at"))
        elif kind == "void":
            voided.update(entry.get("ids") or [])
        elif kind == "settle":
            settled.add(entry.get("decision"))
    live = []
    for decision, chain in latest_rounds(ledger).items():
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


def load_decision_doc(root):
    """decision.json as parsed, unchecked: the one read of the file. Raises what
    open() and json.load() raise; each caller keeps its own handling. In the
    database an empty slot is a FileNotFoundError, as the missing file is."""
    if fs.db_for(root) is not None:
        body = fs.dbx(root, "hot_get", "decision")
        if body is None:
            raise FileNotFoundError(fs.decision_path(root))
        return json.loads(body.decode("utf-8"))
    with open(fs.decision_path(root), encoding="utf-8") as fh:
        return json.load(fh)


def decisions_exist(root):
    if fs.db_for(root) is not None:
        return fs.dbx(root, "hot_get", "decision") is not None
    return os.path.exists(fs.decision_path(root))


def db_ledger(root):
    """The consent ledger as the bytes consent.jsonl would hold: every stored line, newline-ended."""
    return b"".join(line if line.endswith(b"\n") else line + b"\n" for line in fs.dbx(root, "consent_lines"))


def ledger_exists(root):
    if fs.db_for(root) is not None:
        return bool(fs.dbx(root, "consent_lines"))
    return os.path.exists(fs.ledger_path(root))


def ledger_size(root):
    """consent.jsonl's length in bytes: the cursor a new task starts from. Raises OSError."""
    if fs.db_for(root) is not None:
        return len(db_ledger(root))
    return os.path.getsize(fs.ledger_path(root))


def read_ledger_from(root, position):
    """consent.jsonl's bytes from the byte cursor on: the one raw read. Raises OSError."""
    if fs.db_for(root) is not None:
        return db_ledger(root)[position:]
    with open(fs.ledger_path(root), "rb") as fh:
        fh.seek(position)
        return fh.read()


def read_decisions(root):
    """decision.json, or an empty document when there is none."""
    try:
        data = load_decision_doc(root)
    except FileNotFoundError:
        return {"version": 1, "open": []}
    except (OSError, ValueError, RecursionError) as exc:
        fs.die("%s is unreadable (%s); only state.py writes it. Remove it to drop every open decision."
            % (fs.decision_path(root), exc))
    if not isinstance(data, dict) or not isinstance(data.get("open"), list):
        fs.die("%s is not a decision document; remove it to drop every open decision." % fs.decision_path(root))
    return data


def write_decisions(root, data):
    """Atomic; the file is deleted when nothing is open (R36.14)."""
    path = fs.decision_path(root)
    if fs.db_for(root) is not None:
        with fs.txn(root):
            if not data["open"]:
                fs.dbx(root, "hot_del", "decision")
            else:
                fs.dbx(root, "hot_put", "decision", json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                       open_decisions=len(data["open"]))
            fs.dbx(root, "hot_note_decisions", len(data["open"]))
        return
    if not data["open"]:
        with contextlib.suppress(FileNotFoundError):
            os.remove(path)
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, path)


def next_decision_id(data, ledger):
    """One more than any id the file or the ledger has seen: ids are never reused."""
    seen = [d.get("id") for d in data["open"]] + [e.get("decision") for e in ledger] + \
        [d for e in ledger for d in (e.get("decisions") or [])]
    numbers = [int(x[1:]) for x in seen if isinstance(x, str) and re.match(r"^D\d+$", x)]
    return "D%d" % (max(numbers or [0]) + 1)
