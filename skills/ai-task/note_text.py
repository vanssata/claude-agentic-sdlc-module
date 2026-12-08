#!/usr/bin/env python3
"""exec" python3 -I "$0" "$@"
note_text, the text of one note and nothing else (docs/sdlc/specs/agent-notes.md, R6, R9, R12): parse
the Claude memory format, render a file a person can read, hash, check for secrets, match to a task.
Pure functions: no I/O and no clock.

A note is a dict with exactly name, type, description, body (strings), files (list of strings) and
extra (a dict of every other frontmatter key, JSON values).

File layout (`render` writes it, `parse` reads it):

    ---
    name: some-name
    description: "the description, as a JSON string"
    metadata:
      type: feedback
      files: ["path/a.py", "docs/"]      # the note's own file list; absent when empty
      other_key: <value>                  # extra["metadata"], every other key under metadata:
    some_key: <value>                     # extra, every other top-level key
    ---

    body

The body is everything after the closing --- line and one blank separator line, less one trailing
newline. Values are JSON (a string is always quoted); `parse` also reads the YAML forms real files
use, apart from anchors, tags, a mapping inside a list and a flow list over several lines, which
raise NoteError with the line number.
"""
import hashlib
import json
import math
import re

import memory_format as mf

TYPES = ("user", "feedback", "project", "reference")
NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
RULE_MAX = 300
MAX_DEPTH = 16          # nesting `make` and `parse` accept
FIELDS = ("name", "type", "description", "body", "files", "extra")
# One name per mf.REDACTIONS entry, in the same order; a test fails when the lists differ in length.
SECRET_NAMES = ("private-key", "aws-access-key", "github-token", "github-pat", "slack-token",
                "api-key", "npm-token", "jwt", "bearer-token", "secret-assignment",
                "url-credentials")


class NoteError(ValueError):
    """What is wrong with the note and the way out; never the text of a secret."""


# ------------------------------------------------------------------ make
def _lf(text):
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _text(value, what):
    if not isinstance(value, str):
        raise NoteError("%s must be text, got %s" % (what, type(value).__name__))
    value = _lf(value)
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise NoteError("%s holds a character that is not valid UTF-8 text (a lone surrogate); "
                        "remove it" % what) from None
    return value


def _json(value, what, depth=0):
    if depth > MAX_DEPTH and isinstance(value, (list, tuple, dict)):
        raise NoteError("%s is nested more than %d levels deep; flatten it" % (what, MAX_DEPTH))
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        try:
            str(value)
        except ValueError:
            raise NoteError("%s holds an integer with too many digits; store it as text" % what) from None
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise NoteError("%s holds a number that is not finite; store it as text" % what)
        return value
    if isinstance(value, str):
        return _text(value, what)
    if isinstance(value, (list, tuple)):
        return [_json(v, what, depth + 1) for v in value]
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise NoteError("%s has a key that is not text; use text keys" % what)
            key = _text(key, what)
            if key in out:
                raise NoteError("%s has the key twice once line endings are normalised; rename one" % what)
            out[key] = _json(item, what, depth + 1)
        return out
    raise NoteError("%s holds a %s; only JSON values (text, numbers, true/false/null, lists, "
                    "mappings) are allowed" % (what, type(value).__name__))


def make(name, type, description, body, files=(), extra=None):  # pylint: disable=redefined-builtin
    """Validate and normalise; the note `render` and `parse` round-trip."""
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise NoteError("name must be 1-64 characters of letters, digits, '.', '_' and '-', starting "
                        "with a letter or digit")
    if type not in TYPES:
        raise NoteError("type must be one of %s" % ", ".join(TYPES))
    description = _text(description, "description")
    if not description.strip():
        raise NoteError("description is blank; write one line saying what the note is for")
    body = _text(body, "body")
    if not isinstance(files, (list, tuple)):
        raise NoteError("files must be a list of paths")
    kept = []
    for path in files:
        path = _text(path, "files")
        if not path.strip():
            raise NoteError("files has a blank entry; remove it")
        kept.append(path)
    extra = _json({} if extra is None else extra, "extra")
    if not isinstance(extra, dict):
        raise NoteError("extra must be a mapping")
    for key in ("name", "description"):
        if key in extra:
            raise NoteError("extra may not use the key %r; it is a note field" % key)
    if "metadata" in extra:
        meta = extra["metadata"]
        if not isinstance(meta, dict) or "type" in meta or "files" in meta:
            raise NoteError("extra['metadata'] must be a mapping without the keys 'type' and 'files'; "
                            "they are note fields")
        if not meta:
            del extra["metadata"]
    return {"name": name, "type": type, "description": description, "body": body, "files": kept,
            "extra": extra}


# ------------------------------------------------------------------ parse
_NUMBER = re.compile(r"-?(?:0|[1-9][0-9]*)(\.[0-9]+)?([eE][+-]?[0-9]+)?")
_DQ = re.compile(r'[^"\\]*(?:\\.[^"\\]*)*', re.S)
_SQ = re.compile(r"[^']*(?:''[^']*)*")
_ESCAPE = re.compile(r"\\(x[0-9a-fA-F]{2}|u[0-9a-fA-F]{4}|U[0-9a-fA-F]{8}|.)", re.S)
_SIMPLE = {"0": "\0", "a": "\a", "b": "\b", "t": "\t", "\t": "\t", "n": "\n", "v": "\v", "f": "\f",
           "r": "\r", "e": "\x1b", " ": " ", '"': '"', "/": "/", "\\": "\\", "N": "\x85",
           "_": "\xa0", "L": " ", "P": " "}
_BLOCK = re.compile(r"([|>])(?:([1-9])([+-]?)|([+-]?)([1-9]?))[ \t]*(?:#.*)?")
_FLOW_PLAIN = re.compile(r"[^,\[\]{}]*")
_FLOW_KEY = re.compile(r"[^:,\[\]{}]*")
_LONE = re.compile("[\ud800-\udfff]")


def _resolve(text):
    if text in ("null", "~"):
        return None
    if text in ("true", "false"):
        return text == "true"
    m = _NUMBER.fullmatch(text)
    if m:
        try:
            value = float(text) if m.group(1) or m.group(2) else int(text)
        except ValueError:
            return text
        return value if not isinstance(value, float) or math.isfinite(value) else text
    return text


class _Frontmatter:  # pylint: disable=too-many-public-methods  # one parser state, many small steps
    """One pass over the lines between the --- lines; `where` maps (id(mapping), key) to a line index."""

    def __init__(self, lines):
        self.lines = lines
        self.where = {}
        self.cur = 0

    def fail(self, index, why):
        raise NoteError("frontmatter line %d: %s" % (index + 2, why))

    def sig(self, i):
        while i < len(self.lines) and (not self.lines[i].strip() or self.lines[i].lstrip().startswith("#")):
            i += 1
        return i

    def indent(self, i):
        line = self.lines[i]
        body = line.lstrip(" ")
        if body.startswith("\t"):
            self.fail(i, "a tab in the indentation; indent with spaces")
        return len(line) - len(body)

    @staticmethod
    def is_item(text):
        return text == "-" or text.startswith("- ")

    # -- blocks
    def block(self, i, n, depth):
        if depth > MAX_DEPTH:
            self.fail(i, "nested more than %d levels deep; flatten it" % MAX_DEPTH)
        if self.is_item(self.lines[i][n:]):
            return self.seq(i, n, depth)
        return self.mapping(i, n, depth)

    def mapping(self, i, n, depth, top=False):
        out = {}
        while True:
            i = self.sig(i)
            if i >= len(self.lines):
                return out, i
            m = self.indent(i)
            if m < n:
                return out, i
            if m > n:
                self.fail(i, "unexpected indentation")
            text = self.lines[i][m:]
            if self.is_item(text):
                self.fail(i, "a list item where a 'key: value' line was expected")
            key, rest = self.split_key(i, text)
            if key in out:
                self.fail(i, "the key %r appears twice" % key)
            self.where[(id(out), key)] = i
            out[key], i = self.value(i, rest, n, top and key in ("name", "description"), depth, True)

    def seq(self, i, n, depth):
        out = []
        while True:
            i = self.sig(i)
            if i >= len(self.lines):
                return out, i
            m = self.indent(i)
            text = self.lines[i][m:]
            if m < n or (m == n and not self.is_item(text)):
                return out, i
            if m > n:
                self.fail(i, "unexpected indentation")
            rest = text[1:].strip(" ")
            if rest.startswith("- ") or rest == "-":
                self.fail(i, "a list inside a list is not supported; use a [flow] list")
            item, i = self.value(i, rest, n, False, depth, False)
            out.append(item)

    def split_key(self, i, text):
        self.cur = i
        if text[0] in "\"'":
            key, end = self.inline(text, 0)
            rest = text[end:].lstrip(" ")
            if not rest.startswith(":") or (len(rest) > 1 and rest[1] != " "):
                self.fail(i, "expected ':' after the quoted key")
            return key, rest[1:]
        j = 0
        while True:
            j = text.find(":", j)
            if j < 0:
                self.fail(i, "expected 'key: value'")
            if j + 1 == len(text) or text[j + 1] == " ":
                break
            j += 1
        key = text[:j].rstrip()
        if not key or key[0] in "&*!%@`|>[{?":
            self.fail(i, "this kind of key is not supported")
        return key, text[j + 1:]

    # -- values
    def value(self, i, rest, n, textual, depth, in_map):
        """The value whose first text is `rest`, on line i, under a parent at indent n."""
        self.cur = i
        rest = rest.strip(" ")
        if not rest or rest.startswith("#"):
            j = self.sig(i + 1)
            if j < len(self.lines):
                m = self.indent(j)
                if m > n or (in_map and m == n and self.is_item(self.lines[j][m:])):
                    return self.block(j, m, depth + 1)
            return ("" if textual else None), i + 1
        c = rest[0]
        if c in "|>":
            return self.block_scalar(i, rest, n)
        if c in "\"'":
            return self.quoted(i, rest)
        if c in "[{":
            value, end = self.flow(rest, 0, depth + 1)
            self.tail(i, rest[end:])
            return value, i + 1
        if c in "&*!%@`":
            self.fail(i, "anchors, aliases and tags are not supported; write the value as text")
        return self.plain(i, rest, n, textual, in_map)

    def tail(self, i, text):
        text = text.strip(" ")
        if text and not text.startswith("#"):
            self.fail(i, "text after the end of the value")

    @staticmethod
    def uncomment(text):
        cut = text.find(" #")
        return (text, False) if cut < 0 else (text[:cut], True)

    @staticmethod
    def fold(parts):
        """Join the lines of a multi-line scalar: a line break is a space, k blank lines are k breaks.
        `parts` are (text, cont) with cont set when the line ends in an escaped line break."""
        out = []
        blank = 0
        prev_cont = False
        last = len(parts) - 1
        for k, (raw, cont) in enumerate(parts):
            if k:
                raw = raw.lstrip(" \t")
            if k < last and not cont:
                raw = raw.rstrip(" \t")
            if k and k < last and not raw and not cont:
                blank += 1
                continue
            if k:
                out.append("" if prev_cont and not blank else ("\n" * blank if blank else " "))
            out.append(raw)
            blank = 0
            prev_cont = cont
        return "".join(out)

    def plain(self, i, rest, n, textual, in_map):
        first, commented = self.uncomment(rest)
        parts = [(first, False)]
        end = j = i + 1
        blanks = []
        while not commented and j < len(self.lines):
            line = self.lines[j]
            if not line.strip():
                blanks.append(("", False))
                j += 1
                continue
            if self.indent(j) <= n or line.lstrip().startswith("#"):
                break
            text, commented = self.uncomment(line)
            parts += blanks + [(text, False)]
            blanks = []
            j += 1
            end = j
        text = self.fold(parts).strip(" \t")
        if not in_map and (text.endswith(":") or ": " in text):
            self.fail(i, "a mapping inside a list is not supported; write one line per item")
        return (text if textual else _resolve(text)), end

    def decode(self, raw):
        def one(m):
            code = m.group(1)
            if code[0] in "xuU" and len(code) > 1:
                return chr(int(code[1:], 16))
            if code in _SIMPLE:
                return _SIMPLE[code]
            self.fail(self.cur, "unknown escape \\%s in a quoted value" % code)
            return ""
        try:
            text = _ESCAPE.sub(one, raw)
            if _LONE.search(text):
                text = text.encode("utf-16", "surrogatepass").decode("utf-16")
        except (ValueError, OverflowError):
            self.fail(self.cur, "an escape in a quoted value is not a character")
        return text

    def inline(self, s, p):
        """A quoted string at s[p] that must close on this line: (value, index after it)."""
        if s[p] == '"':
            end = _DQ.match(s, p + 1).end()
            if end >= len(s) or s[end] != '"':
                self.fail(self.cur, "a quoted value is not closed on this line")
            return self.decode(s[p + 1:end]), end + 1
        end = _SQ.match(s, p + 1).end()
        if end >= len(s):
            self.fail(self.cur, "a quoted value is not closed on this line")
        return s[p + 1:end].replace("''", "'"), end + 1

    def quoted(self, i, rest):
        q = rest[0]
        parts = []
        k = i
        text = rest
        pos = 1
        while True:
            end = (_DQ if q == '"' else _SQ).match(text, pos).end()
            if end < len(text) and text[end] == q:
                parts.append((text[pos:end], False))
                tail = text[end + 1:]
                break
            cont = q == '"' and end == len(text) - 1 and text[end] == "\\"
            parts.append((text[pos:end], cont))
            k += 1
            if k >= len(self.lines):
                self.fail(i, "a quoted value is never closed")
            text, pos = self.lines[k], 0
        raw = self.fold(parts)
        self.cur = i
        self.tail(k, tail)
        return (self.decode(raw) if q == '"' else raw.replace("''", "'")), k + 1

    def block_scalar(self, i, rest, n):
        m = _BLOCK.fullmatch(rest)
        if not m:
            self.fail(i, "a | or > block must have nothing but - + or a digit after it")
        style = m.group(1)
        digit = m.group(2) or m.group(5)
        chomp = m.group(3) or m.group(4)
        width = n + int(digit) if digit else None
        j = i + 1
        taken = []
        while j < len(self.lines):
            line = self.lines[j]
            if line.strip(" "):
                col = len(line) - len(line.lstrip(" "))
                if width is None:
                    if col <= n:
                        break
                    width = col
                if col < width:
                    break
            taken.append(line)
            j += 1
        lines = [ln[width:] if width is not None else "" for ln in taken]
        trail = 0
        while trail < len(lines) and not lines[len(lines) - 1 - trail].strip(" "):
            trail += 1
        core = lines[:len(lines) - trail]
        text = "\n".join(core) if style == "|" else self.fold_block(core)
        if chomp == "-":
            return text, j
        if chomp == "+":
            return text + "\n" * ((1 if core else 0) + trail), j
        return text + ("\n" if core else ""), j

    @staticmethod
    def fold_block(lines):
        out = []
        prev = None
        blanks = 0
        for ln in lines:
            if not ln:
                blanks += 1
                continue
            more = ln[0] in " \t"
            if prev is None:
                sep = "\n" * blanks
            elif not prev and not more:
                sep = " " if not blanks else "\n" * blanks
            else:
                sep = "\n" * (blanks + 1)
            out.append(sep + ln)
            blanks = 0
            prev = more
        return "".join(out)

    # -- flow collections, on one line
    def skip(self, s, p):
        while p < len(s) and s[p] in " \t":
            p += 1
        return p

    def flow(self, s, p, depth):
        if depth > MAX_DEPTH:
            self.fail(self.cur, "nested more than %d levels deep; flatten it" % MAX_DEPTH)
        close = "]" if s[p] == "[" else "}"
        out = [] if close == "]" else {}
        p = self.skip(s, p + 1)
        while True:
            if p >= len(s):
                self.fail(self.cur, "a [ or { list is not closed on this line; keep it on one line")
            if s[p] == close:
                return out, p + 1
            if close == "]":
                item, p = self.flow_item(s, p, depth, close)
                out.append(item)
            else:
                if s[p] in "\"'":
                    key, p = self.inline(s, p)
                else:
                    m = _FLOW_KEY.match(s, p)
                    key, p = m.group().strip(), m.end()
                p = self.skip(s, p)
                if p >= len(s) or s[p] != ":":
                    self.fail(self.cur, "expected ':' after a key in { }")
                p = self.skip(s, p + 1)
                if key in out:
                    self.fail(self.cur, "the key %r appears twice" % key)
                out[key], p = self.flow_item(s, p, depth, close)
            p = self.skip(s, p)
            if p < len(s) and s[p] == ",":
                p = self.skip(s, p + 1)
            elif p >= len(s) or s[p] != close:
                self.fail(self.cur, "expected ',' or '%s'" % close)

    def flow_item(self, s, p, depth, close):
        if p >= len(s):
            self.fail(self.cur, "a [ or { list is not closed on this line; keep it on one line")
        if s[p] in "[{":
            return self.flow(s, p, depth + 1)
        if s[p] in "\"'":
            return self.inline(s, p)
        m = _FLOW_PLAIN.match(s, p)
        text = m.group().strip()
        if not text or text[0] in "&*!":
            self.fail(self.cur, "an empty or unsupported item in a [ ] or { } list; quote it")
        if ": " in text and close == "]":
            self.fail(self.cur, "a mapping inside a [ ] list is not supported")
        return _resolve(text), m.end()


def parse(text):
    """The Claude memory format -> note. name, type and description are None when absent."""
    if not isinstance(text, str):
        raise NoteError("a note's text must be a string")
    text = _lf(text)
    if text.startswith("﻿"):
        text = text[1:]
    note = {"name": None, "type": None, "description": None, "body": text, "files": [], "extra": {}}
    lines = text.split("\n")
    if lines[0].rstrip(" \t") != "---":
        return note
    end = next((k for k in range(1, len(lines)) if lines[k].rstrip(" \t") == "---"), None)
    if end is None:
        raise NoteError("frontmatter line 1: it opens with --- and is never closed; add the closing "
                        "--- line, or remove the first line if the text has no frontmatter")
    body = "\n".join(lines[end + 1:])
    note["body"] = body.removeprefix("\n").removesuffix("\n")
    fm = _Frontmatter(lines[1:end])
    start = fm.sig(0)
    top = {}
    if start < len(fm.lines):
        if fm.indent(start):
            fm.fail(start, "the keys must start in the first column")
        top, _ = fm.mapping(start, 0, 0, top=True)
    _unpack(fm, top, note)
    return note


def from_source(text, stem):
    """A Claude memory file -> (note, guesses): the import mapping of docs/notes.md. The name is the name
    line when it is valid, else `stem`; the description is the first line of the text when there is none;
    the type is `project` when there is none or it is not one of TYPES. `guesses` says what was guessed."""
    got = parse(text)
    guessed = []
    name = got["name"]
    if name is None or not NAME_RE.fullmatch(name):
        if name is not None:
            guessed.append("name: the name line is not a valid name, so the file name is used")
        name = stem
    description = got["description"]
    if description is None or not description.strip():
        description = next((ln.strip() for ln in got["body"].split("\n") if ln.strip()), "")
        guessed.append("description: taken from the first line of the text")
    kind = got["type"]
    if kind not in TYPES:
        guessed.append("type: %s, so project is used" % (
            "none is given" if kind is None else "it is not one of %s" % ", ".join(TYPES)))
        kind = "project"
    return make(name, kind, description, got["body"], got["files"], got["extra"]), guessed


def _unpack(fm, top, note):
    def bad(box, key, why):
        fm.fail(fm.where.get((id(box), key), 0), why)

    for key in ("name", "description"):
        value = top.pop(key, None)
        if value is not None and not isinstance(value, str):
            bad(top, key, "%s must be text" % key)
        note[key] = value
    meta = top.get("metadata")
    kind = files = None
    if "metadata" in top:
        if meta is None:
            del top["metadata"]
        elif not isinstance(meta, dict):
            bad(top, "metadata", "metadata must hold 'key: value' lines")
        else:
            kind, files = meta.pop("type", None), meta.pop("files", None)
            if not meta:
                del top["metadata"]
    if kind is None:
        kind = top.pop("type", None)
    if kind is not None and not isinstance(kind, str):
        bad(meta if isinstance(meta, dict) else top, "type", "type must be text")
    if files is not None and (not isinstance(files, list) or not all(
            isinstance(f, str) and f.strip() for f in files)):
        bad(meta, "files", "metadata.files must be a list of paths")
    note["type"] = kind
    note["files"] = files or []
    note["extra"] = top


# ------------------------------------------------------------------ render
_ESC = {c: "\\u%04x" % c for c in (*range(0x7f, 0xa0), 0x2028, 0x2029, 0xfeff, 0xfffe, 0xffff)}
_KEY = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]*")


def _dump(value):
    """JSON on one line, with the characters a YAML reader would take for a line break escaped."""
    return json.dumps(value, ensure_ascii=False, allow_nan=False).translate(_ESC)


def _key(key):
    return key if _KEY.fullmatch(key) else _dump(key)


def render(note):
    """A file a person can read and Claude Code can read as a memory file."""
    note = make(note["name"], note["type"], note["description"], note["body"], note["files"],
                note["extra"])
    extra = dict(note["extra"])
    meta = extra.pop("metadata", {})
    name = note["name"] if isinstance(_resolve(note["name"]), str) else _dump(note["name"])
    out = ["---", "name: " + name, "description: " + _dump(note["description"]), "metadata:",
           "  type: " + note["type"]]
    if note["files"]:
        out.append("  files: " + _dump(note["files"]))
    out += ["  %s: %s" % (_key(k), _dump(v)) for k, v in meta.items()]
    out += ["%s: %s" % (_key(k), _dump(v)) for k, v in extra.items()]
    out += ["---", "", note["body"] + "\n"]
    return "\n".join(out)


# ------------------------------------------------------------------ hash, secrets, match, rule
def rev_of(note):
    """n1- and 24 hex of the SHA-256 of the canonical JSON of the six fields."""
    return "n1-" + hashlib.sha256(mf.canonical({k: note[k] for k in FIELDS})).hexdigest()[:24]


def _leaves(key, value):
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _leaves(k, v)
    elif isinstance(value, list):
        for v in value:
            yield from _leaves(key, v)
    else:
        yield "%s: %s" % (key, value if isinstance(value, str) else _dump(value))


def secrets(note):
    """[(field, line, pattern_name)]: where a recognisable secret is, never what it is."""
    found = []
    for field in FIELDS:
        value = note.get(field)
        if field == "files" and isinstance(value, list):
            text = "\n".join(str(v) for v in value)
        elif field == "extra" and isinstance(value, dict):
            text = "\n".join(line for k, v in value.items() for line in _leaves(k, v))
        else:
            text = value if isinstance(value, str) else ""
        seen = set()
        for k, pattern in enumerate(mf.REDACTIONS):
            label = SECRET_NAMES[k] if k < len(SECRET_NAMES) else "pattern-%d" % k
            line, last = 1, 0
            for m in pattern.finditer(text):
                line += text.count("\n", last, m.start())
                last = m.start()
                if (line, label) not in seen:
                    seen.add((line, label))
                    found.append((field, line, label))
    return found


_TOKEN = re.compile(r"[^\s\"'`()<>,;|&=]+")
_WORD = re.compile(r"[^\W\d_]+")


def _body_paths(body):
    found = set()
    for token in _TOKEN.findall(body):
        if len(token) > 300 or "/" not in token:
            continue
        token = token.rstrip(".:!?").strip("*_~").rstrip(".:!?")
        if "://" in token or token.startswith("//") or not token.strip("/") or any(
                c in token for c in "*?[]{}"):
            continue
        found.add(token)
    return found


def matches(note, files, goal):
    """The note touches one of the task's files, or shares two goal words with its name and description."""
    mine = [f for f in files if isinstance(f, str) and f.strip() not in ("", ".", "/")]
    if mine:
        paths = list(note.get("files") or []) + sorted(_body_paths(note.get("body") or ""))
        if any(mf.path_matches(p, f) for p in paths for f in mine):
            return True
    want = {w for w in _WORD.findall((goal or "").casefold()) if len(w) >= 4}
    have = set(_WORD.findall(("%s %s" % (note.get("name") or "", note.get("description") or "")).casefold()))
    return len(want & have) >= 2


def rule_text(note):
    """The description as one line, as the rule the human is asked to bind."""
    line = " ".join(note["description"].split())
    if not line:
        raise NoteError("the description is blank; write one line saying what the rule is")
    if len(line) > RULE_MAX:
        raise NoteError("the description is %d characters; a rule is at most %d, shorten it"
                        % (len(line), RULE_MAX))
    if not line.isprintable():
        raise NoteError("the description holds a character that cannot be shown; remove it")
    return line

