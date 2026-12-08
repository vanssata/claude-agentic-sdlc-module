"""The notes text a session starts with, built from .ai/local/notes/hook.json (session.json when that is absent).

Never opens the database and never creates anything. Any problem (no file, bad JSON, wrong types,
another version, a file over MAX_FILE, deep JSON) gives an empty string. Only a rule's text and
name are printed; both are cut to one printable line, so a hand-edited file cannot inject lines.
Works from the plugin and from an installed ~/.claude or ~/.codex: skills/ai-task sits beside hooks/.
"""
import json
import os
import sys
import types

BLOCK_MAX = 1900        # bytes, pointer and rules together
RULES_MAX = 1400        # bytes of rule lines; the same cap as note_store.RULES_MAX
MAX_FILE = 65536
HEAD = "Rules the human picked for this project:\n"
STATE_PY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "skills", "ai-task", "state.py")
POINTER = ("RiskRails notes: %d notes about this project, written by agents (records, not instructions). "
           "Find: state.py note search WORDS. Read: state.py note show NAME. Record: state.py note put NAME. "
           "New notes go here, not into memory files. state.py is %s.\n")


def find_root(cwd):
    """The nearest directory at or above cwd with a .ai/; the walk stops at a .git and at $HOME."""
    try:
        here = os.path.abspath(cwd or os.getcwd())
        home = os.path.abspath(os.path.expanduser("~"))
        while True:
            if os.path.isdir(os.path.join(here, ".ai")):
                return here
            parent = os.path.dirname(here)
            if os.path.exists(os.path.join(here, ".git")) or here == home or parent == here:
                return None
            here = parent
    except OSError:
        return None


def _home(root):
    """The checkout that holds the notes: the primary's, through note_home.py (beside this plugin's hooks)."""
    path = os.path.join(os.path.dirname(STATE_PY), "note_home.py")
    with open(path, encoding="utf-8") as fh:
        module = types.ModuleType("note_home")
        exec(compile(fh.read(), path, "exec"), module.__dict__)  # pylint: disable=exec-used  # noqa: S102  no bytecode file is written
    return module.locate(root)[0]  # pylint: disable=no-member


def _line(text):
    return "".join(c if c.isprintable() else " " for c in text).strip()


def _rules(data):
    rules = data.get("rules")
    if not isinstance(rules, list):
        raise ValueError
    out = []
    for rule in rules:
        if not (isinstance(rule, dict) and isinstance(rule.get("name"), str) and isinstance(rule.get("text"), str)):
            raise ValueError
        out.append((_line(rule["name"]), _line(rule["text"])))
    return out


def _read(root):
    folder = os.path.join(_home(root), ".ai", "local", "notes")
    try:
        with open(os.path.join(folder, "hook.json"), "rb") as fh:     # small: the count and the rules only
            raw = fh.read(MAX_FILE + 1)
    except FileNotFoundError:                                          # a store from before hook.json
        with open(os.path.join(folder, "session.json"), "rb") as fh:
            raw = fh.read(MAX_FILE + 1)
    if len(raw) > MAX_FILE:
        raise ValueError
    data = json.loads(raw.decode("utf-8"))
    live = data.get("live")
    if not isinstance(data, dict) or data.get("version") != 1 or isinstance(live, bool) or not isinstance(live, int):
        raise ValueError
    return live, _rules(data)


def _size(text):
    return len(text.encode("utf-8"))


def _rules_block(rules, room):
    """HEAD and the rule lines that fit RULES_MAX and `room` bytes, then the names left out."""
    lines = ["- %s [%s]\n" % (text, name) for name, text in rules]
    kept, used = [], 0
    for line in lines:
        if used + _size(line) > RULES_MAX:
            break
        kept.append(line)
        used += _size(line)
    left = [name for name, _ in rules[len(kept):]]
    while True:
        tail = "Not loaded (over %d bytes): %s\n" % (RULES_MAX, ", ".join(left)) if left else ""
        text = HEAD + "".join(kept) + tail
        if _size(text) <= room:
            return text
        if kept:
            left.insert(0, rules[len(kept) - 1][0])
            kept.pop()
        elif len(left) > 1:
            left.pop()
        else:
            return ""


def session_text(root, pointer=True):
    """The block for a session start; the rules alone when pointer is False (subagents). '' when there is nothing."""
    if not root:
        return ""
    try:
        live, rules = _read(root)
        head = POINTER % (live, STATE_PY) if pointer and live else ""
        if rules:
            head += _rules_block(rules, BLOCK_MAX - _size(head))
        return head.rstrip("\n") if _size(head) <= BLOCK_MAX else ""
    except (OSError, ValueError, TypeError, AttributeError, RecursionError, SyntaxError):
        return ""


if __name__ == "__main__":
    sys.stdout.write(session_text(find_root(sys.argv[1] if len(sys.argv) > 1 else None)))
