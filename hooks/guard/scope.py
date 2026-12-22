"""Port of hooks/ai-scope-guard.sh: the task-scope guard, on Edit, Write,
MultiEdit, NotebookEdit and Codex's apply_patch.

During the implementation stage the approved plan names the files a step may
touch; an edit outside them is refused with SCOPE_CHANGE_REQUIRED. Inert unless
.ai/state/state.json exists and
its stage is "implementation"; with no such file, the same bytes in the `state` slot
of .ai/local/riskrails.sqlite3 (guard/decision.py `hot`: the files win, R19).

Bash semantics kept: a plan glob is matched as `[[ $rel == $pattern ]]` — "*"
crosses "/", extglob is on inside [[ ]] — and the deny lists the allowed globs
with an unquoted `printf '  - %s\\n' $ALLOWED`, so each is split on blanks and
expanded against the process's working directory, a word that matches nothing
staying as written.
"""
import os
import re
import shlex
import stat
import time

from guard.common import (Deny, JqError, abs_path, b_bytes, bytes_b, chomp_all, env_b, find_ai_root,
                          herestring_lines, is_file, is_jq_string, jq_iter, jq_raw, jq_tostring,
                          load_json_file, parse_stream, read_lines, text_to_b)

_SPACES = set(" \t\n\x0b\x0c\r        "
              "      　")
_CLASSES = {
    "alpha": str.isalpha, "digit": lambda c: "0" <= c <= "9", "alnum": str.isalnum,
    "upper": str.isupper, "lower": str.islower, "space": lambda c: c in _SPACES,
    "blank": lambda c: c in " \t" or (c in _SPACES and c not in "\n\x0b\x0c\r  "),
    "punct": lambda c: c.isascii() and c.isprintable() and not c.isalnum() and c != " ",
    "print": str.isprintable, "graph": lambda c: c.isprintable() and c != " " and c not in _SPACES,
    "cntrl": lambda c: ord(c) < 0x20 or ord(c) == 0x7F, "xdigit": lambda c: c in "0123456789abcdefABCDEF",
    "word": lambda c: c.isalnum() or c == "_",
}


# ------------------------------------------------------------------ bash patterns

def _bracket(p, i):
    """Parse a bracket at p[i] == "[": (predicate, next index) or None when it
    does not close (the "[" is then an ordinary character)."""
    j = i + 1
    negate = j < len(p) and p[j] in "!^"
    if negate:
        j += 1
    items = []
    first = True
    while j < len(p):
        c = p[j]
        if c == "]" and not first:
            return _predicate(items, negate), j + 1
        first = False
        if c == "[" and j + 1 < len(p) and p[j + 1] == ":":
            end = p.find(":]", j + 2)
            if end >= 0:
                f = _CLASSES.get(p[j + 2:end])
                items.append(f if f else (lambda ch: False))
                j = end + 2
                continue
        if c == "\\" and j + 1 < len(p):
            j += 1
            c = p[j]
        lo = c
        j += 1
        if j + 1 < len(p) and p[j] == "-" and p[j + 1] != "]":
            hi = p[j + 1]
            if hi == "\\" and j + 2 < len(p):
                hi = p[j + 2]
                j += 1
            j += 2
            items.append(lambda ch, lo=lo, hi=hi: lo <= ch <= hi)
        else:
            items.append(lambda ch, lo=lo: ch == lo)
    return None


def _predicate(items, negate):
    return lambda ch: any(f(ch) for f in items) != negate


def _parse(p, extglob, i=0, stop=""):
    """Tokens of a pattern up to an unescaped character of `stop` at depth 0:
    ("lit", c), ("any",), ("star",), ("set", pred), ("ext", op, [alt tokens])."""
    toks = []
    while i < len(p):
        c = p[i]
        if c in stop:
            return toks, i
        if extglob and c in "?*+@!" and i + 1 < len(p) and p[i + 1] == "(":
            alts, j, ok = [], i + 2, False
            while j <= len(p):
                sub, j = _parse(p, extglob, j, "|)")
                alts.append(sub)
                if j < len(p) and p[j] == "|":
                    j += 1
                    continue
                ok = j < len(p) and p[j] == ")"
                break
            if ok:
                toks.append(("ext", c, alts))
                i = j + 1
                continue
        if c == "*":
            toks.append(("star",))
        elif c == "?":
            toks.append(("any",))
        elif c == "[":
            b = _bracket(p, i)
            if b:
                toks.append(("set", b[0]))
                i = b[1]
                continue
            toks.append(("lit", "["))
        elif c == "\\" and i + 1 < len(p):
            i += 1
            toks.append(("lit", p[i]))
        else:
            toks.append(("lit", c))
        i += 1
    return toks, i


def _matcher(toks, s, dotfile=False):
    """Whether tokens match all of s. With dotfile, a leading "." must be matched
    by a literal (pathname expansion's rule)."""
    memo = {}

    def m(ti, si):
        key = (ti, si)
        if key in memo:
            return memo[key]
        memo[key] = r = _m(ti, si)
        return r

    def whole(alt, sub):
        return _matcher(alt, sub)

    def _m(ti, si):
        if ti == len(toks):
            return si == len(s)
        t = toks[ti]
        kind = t[0]
        if dotfile and si == 0 and s.startswith(".") and kind != "lit":
            return False
        if kind == "lit":
            return si < len(s) and s[si] == t[1] and m(ti + 1, si + 1)
        if kind == "any":
            return si < len(s) and m(ti + 1, si + 1)
        if kind == "set":
            return si < len(s) and t[1](s[si]) and m(ti + 1, si + 1)
        if kind == "star":
            return any(m(ti + 1, k) for k in range(si, len(s) + 1))
        op, alts = t[1], t[2]
        for j in range(si, len(s) + 1):
            sub = s[si:j]
            if op == "!":
                ok = not any(whole(a, sub) for a in alts)
            elif op == "?":
                ok = sub == "" or any(whole(a, sub) for a in alts)
            elif op == "@":
                ok = any(whole(a, sub) for a in alts)
            else:
                ok = (op == "*" and sub == "") or _repeats(alts, sub)
            if ok and m(ti + 1, j):
                return True
        return False

    return m(0, 0)


def _repeats(alts, sub):
    """sub is one or more matches of the alternatives, end to end."""
    if sub == "":
        return False
    for k in range(1, len(sub) + 1):
        if any(_matcher(a, sub[:k]) for a in alts) and (k == len(sub) or _repeats(alts, sub[k:])):
            return True
    return False


class Glob:
    """Bash pattern matching and pathname expansion in the process locale."""

    def __init__(self, loc):
        self.loc = loc

    def _text(self, s):
        return b_bytes(s).decode("utf-8", "surrogateescape") if self.loc.utf8 else s

    def _bstr(self, u):
        return u.encode("utf-8", "surrogateescape").decode("latin-1") if self.loc.utf8 else u

    def match(self, subject, pattern):
        """[[ $subject == $pattern ]]."""
        toks, _ = _parse(self._text(pattern), True)
        return _matcher(toks, self._text(subject))

    def _os(self, t):
        return t.encode("utf-8", "surrogateescape") if self.loc.utf8 else b_bytes(t)

    def _from_os(self, raw):
        return raw.decode("utf-8", "surrogateescape") if self.loc.utf8 else bytes_b(raw)

    def expand(self, word):
        """Pathname expansion of one unquoted word: the sorted matches, or the
        word itself when it holds no pattern or matches nothing."""
        if not any(c in word for c in "*?["):
            return [word]
        parts = self._text(word).split("/")
        absolute = parts[0] == ""
        first = 1 if absolute else 0
        toks_of = [_parse(part, False)[0] for part in parts]
        if all(t[0] == "lit" for toks in toks_of for t in toks):
            return [word]

        def join(base, name, n):
            """The path so far plus one component, every slash kept as written."""
            if n == first:
                return ("/" if absolute else "") + name
            return base + "/" + name

        found = [""]
        for n in range(first, len(parts)):
            last = n == len(parts) - 1
            nxt = []
            for base in found:
                if parts[n] == "":          # a doubled or trailing slash
                    nxt.append(join(base, "", n))
                    continue
                toks = toks_of[n]
                if all(t[0] == "lit" for t in toks):
                    cand = join(base, "".join(t[1] for t in toks), n)
                    exists_as = os.path.lexists if last else os.path.isdir
                    if exists_as(self._os(cand)):
                        nxt.append(cand)
                    continue
                try:
                    names = os.listdir(self._os(join(base, "", n) or "."))
                except OSError:
                    continue
                for raw in names:
                    name = self._from_os(raw)
                    cand = join(base, name, n)
                    if _matcher(toks, name, dotfile=True) and (last or os.path.isdir(self._os(cand))):
                        nxt.append(cand)
            found = nxt
            if not found:
                return [word]
        return sorted((self._bstr(f) for f in found), key=self.loc.sort_key)


# ------------------------------------------------------------------ the state file

def _step_lines(doc):
    """The lines one document of the state file prints through the guard's jq
    filter (unicode text, each without its newline)."""
    stage = jq_index_safe(doc, "current_stage")
    if stage is None or stage is False:
        stage = ""
    if not (is_jq_string(stage) and stage == "implementation"):
        return []
    plan = jq_index_safe(doc, "approved_plan")
    sid = jq_index_safe(plan, "current_step_id")
    if sid is None or sid is False:
        sid = ""
    sid = jq_tostring(sid)
    if sid == "":
        return []
    steps_v = jq_index_safe(plan, "steps")
    steps = []
    for step in jq_iter(steps_v):
        step_id = jq_index_safe(step, "step_id")
        if is_jq_string(step_id) and step_id == sid:
            steps.append(step)
    if not steps:
        return []
    task = jq_index_safe(doc, "task_id")
    out = ["i\t" + sid, "t\t" + jq_tostring("?" if task is None or task is False else task)]
    for tag, key in (("a", "allowed_files"), ("f", "forbidden_files")):
        for step in steps:
            lst = jq_index_safe(step, key)
            if lst is None or lst is False:
                lst = []
            for item in jq_iter(lst):
                if is_jq_string(item) and item != "":
                    out.extend("%s\t%s" % (tag, piece) for piece in item.split("\n"))
    out.append("r")
    for step in steps:
        reason = jq_index_safe(step, "forbidden_reason")
        out.append(jq_raw("not part of this step" if reason is None or reason is False else reason))
    return out


def jq_index_safe(value, key):
    if isinstance(value, dict):
        return value.get(key)
    if value is None:
        return None
    raise JqError(key)


def read_state(path, body=None):
    """Scope and its source document from the same snapshot at `path`, or
    from `body`, the bytes of the database's `state` slot."""
    loaded = load_json_file(path) if body is None else parse_stream(body.decode("utf-8", "replace"))
    text = []
    if loaded is not None:
        for doc in loaded[0]:
            try:
                text.extend(_step_lines(doc))
            except JqError:
                continue
    step_id = task_id = allowed = forbidden = reason = ""
    in_reason = False
    for line in read_lines("".join(text_to_b(t) + "\n" for t in text)):
        if in_reason:
            reason += line + "\n"
        elif line.startswith("i\t"):
            step_id = line[2:]
        elif line.startswith("t\t"):
            task_id = line[2:]
        elif line.startswith("a\t"):
            allowed += line[2:] + "\n"
        elif line.startswith("f\t"):
            forbidden += line[2:] + "\n"
        elif line == "r":
            in_reason = True
    doc = next((d for d in (loaded[0] if loaded else ()) if isinstance(d, dict)), {})
    return step_id, task_id, chomp_all(allowed), chomp_all(forbidden), chomp_all(reason), doc


# ------------------------------------------------------------------ per-step scope (WP2)

_AGENT_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")      # the same shape guard/step_bind.py binds under
_SCR = text_to_b("SCOPE_CHANGE_REQUIRED — ")


def _to_b(value):
    """A JSON value with every string as bstr, like the legacy reader."""
    if isinstance(value, str):
        return text_to_b(value)
    if isinstance(value, list):
        return [_to_b(v) for v in value]
    if isinstance(value, dict):
        return {k: _to_b(v) for k, v in value.items()}
    return value


def _state_doc(doc):
    """(task id, open steps) as bstr."""
    steps = doc.get("steps")
    steps = [_to_b(s) for s in steps if isinstance(s, dict) and isinstance(s.get("id"), str)
             and s.get("status") != "done"] if isinstance(steps, list) else []
    return _to_b(doc.get("task_id")), steps


def _step_files(step):
    return [x for key in ("files", "tests") if isinstance(step.get(key), list)
            for x in step[key] if isinstance(x, str) and x.strip()]


def _bound_step(root, agent_id, task, steps, dispatched):
    """The open step the agent is bound to by .ai/state/agent-<id>.json, or a Deny (R6: closed)."""
    rel = ".ai/state/agent-%s.json" % agent_id
    bound = None
    if _AGENT_ID.fullmatch(agent_id):
        loaded = load_json_file(root + "/" + rel)
        if loaded is not None and loaded[1] and len(loaded[0]) == 1 and isinstance(loaded[0][0], dict):
            bound = _to_b(loaded[0][0])
    if bound is not None and bound.get("task_id") == task:
        for step in steps:
            if step["id"] == bound.get("step_id"):
                return step
    raise Deny(_SCR + "this agent is not bound to a step of task %s: %s is "
               "missing, unreadable, names another task, or names a step that is unknown or done (dispatched: %s).\n\n"
               "Start the agent for one step: first prompt line `RR-STEP: <id>` in Claude Code, `task_name` "
               "`rr_step_<id>` in Codex. Do not edit until the agent is bound to a step."
               % (task, rel, ", ".join(s["id"] for s in dispatched)))


def _amend_hint(payload, rel, primary, step=None):
    # --files splits on commas, strips leading pluses and treats entries as globs.
    # A shell quote alone cannot make such a path a literal scope entry.
    if (not rel or rel.startswith(("/", "+")) or rel != rel.strip() or ".." in rel.split("/")
            or any(c in rel for c in ",*?[]()\\\r\n\t")):
        return ""
    # target_paths splits embedded newlines. Never suggest adding a fragment.
    keys = ("file_path", "notebook_path", "path", "Path", "TargetFile", "AbsolutePath")
    for event in payload.values:
        if not isinstance(event, dict):
            continue
        args = event["toolCall"].get("args") if payload.is_antigravity else event.get("tool_input")
        if not isinstance(args, dict):
            continue
        edits = args.get("edits")
        for item in [args] + (edits if isinstance(edits, list) else []):
            if isinstance(item, dict) and any(isinstance(item.get(k), str) and "\n" in item[k] for k in keys):
                return ""
    # Antigravity can find the task via AI_PROJECT_ROOT from another worktree.
    project = " --root " + shlex.quote(primary) if payload.is_antigravity else ""
    target = " --step " + shlex.quote(step) if step else ""
    return '\nTo add it: state.py%s start --amend%s --files %s --why "<why>"' % (project, target, shlex.quote("+" + rel))


def _check_bound(ctx, root, doc, targets, primary):
    """Per-step scope for a subagent: True when handled (allowed), False to fall through to the
    task-wide check (no dispatched step); raises Deny otherwise."""
    p = ctx.payload
    task, steps = _state_doc(doc)
    dispatched = [s for s in steps if s.get("started_at")]     # as guard/step_bind.py dispatched()
    if not dispatched:
        return False
    step = _bound_step(root, p.agent_id, task, steps, dispatched)
    allowed = _step_files(step)
    glob = Glob(ctx.loc)

    def hit(rel, patterns):
        return any(glob.match(rel, x) or glob.match(rel, x.rstrip("/") + "/*") for x in patterns)

    for rel in targets:
        if hit(rel, allowed):
            continue
        owners = [s["id"] for s in steps if s is not step and hit(rel, _step_files(s))]
        if owners:
            raise Deny(_SCR + "%s is owned by another step (%s) of task %s, "
                       "not by step %s that this agent is bound to.\n\nStop, report SCOPE_CHANGE_REQUIRED and let the "
                       "planner move the file; do not edit another step's files."
                       % (rel, ", ".join(owners), task, step["id"]))
        listed = "".join("  - %s\n" % x for x in allowed) or "  (this step names no files)\n"
        raise Deny(_SCR + "%s is outside step %s of task %s.\n\n"
                   "Allowed for this step:\n%s\nStop implementing, report SCOPE_CHANGE_REQUIRED with the reason this "
                   "file is needed, and let the planner amend the step. See .ai/policies/safety.md."
                   % (rel, step["id"], task, listed) + _amend_hint(p, rel, primary, step["id"]))
    return True


# ------------------------------------------------------------------ the check

_PROJECT_SCRATCH = ".ai/local/scratch/"
_LIVE = {".git", ".ai", ".claude", ".codex", ".agents", "vendor", "node_modules"}


def scratch_policy(root):
    """Missing policy uses the shipped defaults. Unreadable policies grant nothing."""
    path = root + "/.ai/policies/scope.json"
    try:
        policy = os.lstat(b_bytes(path))
    except FileNotFoundError:
        return True, [_PROJECT_SCRATCH], True
    except OSError:
        return False, [], True
    if not stat.S_ISREG(policy.st_mode):
        return False, [], True
    loaded = load_json_file(path)
    if loaded and loaded[1] and len(loaded[0]) == 1 and isinstance(loaded[0][0], dict):
        binding = loaded[0][0].get("session_binding") != "off"
        config = loaded[0][0].get("scratch", {})
        if isinstance(config, dict):
            dirs = config.get("project_dirs", [_PROJECT_SCRATCH])
            if isinstance(dirs, list) and all(isinstance(d, str) for d in dirs):
                return config.get("temp", True) is True, [text_to_b(d) for d in dirs], binding
        return False, [], binding
    return False, [], True


def _real(path):
    return bytes_b(os.path.realpath(b_bytes(path), strict=getattr(os.path, "ALLOW_MISSING", False)))


def _under(path, directory):
    """A descendant at a component boundary, including the filesystem root."""
    return path != directory and path.startswith(directory.rstrip("/") + "/")


def scratch_hint(root):
    """Prefer a private subdirectory of a standard temp root outside the checkout."""
    if scratch_policy(root)[0]:
        try:
            project = _real(root)
            for base in ("/tmp", "/var/tmp"):
                directory = _real(base)
                if directory not in ("/", project) and not _under(directory, project) and not _under(base, root):
                    return base + "/"
        except (OSError, RuntimeError, ValueError):
            pass
    return None


def _project_scratch(root, rel, dirs, deadline):
    # Git checks the spelling supplied to it. Never let an ignored symlink
    # stand in for its destination, or a declaration cover a live subtree.
    parts = rel.split("/")
    if rel.startswith(_PROJECT_SCRATCH):
        parts = parts[3:]
    if _LIVE.intersection(parts):
        return False
    for directory in dirs:
        prefix = directory.rstrip("/")
        if {"", ".", ".."}.intersection(prefix.split("/")) or not rel.startswith(prefix + "/"):
            continue
        from guard.git import git_out  # pylint: disable=import-outside-toplevel
        remaining = deadline - time.monotonic()
        return remaining > 0 and git_out(root, "check-ignore", "-q", "--", b_bytes(rel), timeout=remaining)[1]
    return False


def _scratch(root, primary, target, policy, check_forbidden):
    temp, dirs, deadline = policy
    try:
        logical = os.path.normpath(target)
        inside = _under(logical, root)
        if not inside and (not temp or _under(target, root)):
            return False
        project = _real(root)
        resolved = _real(target)
        if inside:
            rel = logical[len(root.rstrip("/")) + 1:]
            # Only a single, canonical project name may receive Git's answer.
            if resolved != os.path.join(project, rel) or ".." in target.split("/"):
                return False
            if logical != target or root == "/":
                check_forbidden(rel)
            return _project_scratch(root, rel, dirs, deadline)
        if resolved == project or _under(resolved, project):
            return False
        if primary != root:
            # A linked checkout and its task's primary tree may both be under /tmp.
            origin = _real(primary)
            if _under(logical, primary) or resolved == origin or _under(resolved, origin):
                return False
        for base in ("/tmp", "/var/tmp", env_b("TMPDIR")):
            if not base.startswith("/"):
                continue
            directory = _real(base)
            if directory != "/" and _under(resolved, directory):
                check_forbidden(resolved)
                return True
    except (OSError, RuntimeError, ValueError):
        return False
    return False


def linked_root(cwd, primary):
    """Use a linked checkout only when Git confirms the primary repository."""
    from guard.git import git_out  # pylint: disable=import-outside-toplevel
    paths, ok = git_out(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir", "--show-toplevel")
    parts = paths.splitlines()
    if ok and len(parts) == 2 and os.path.realpath(b_bytes(parts[0])) == os.path.realpath(b_bytes(primary + "/.git")):
        return parts[1]
    return primary


def foreign_session(ctx, doc):
    owner = doc.get("owner_session")
    if not isinstance(owner, dict) or owner.get("runtime") not in ("claude", "codex"):
        return False
    if doc.get("owner_runtime") and doc["owner_runtime"] != owner["runtime"]:
        return False  # Explicit runtime handoff, receiver has yet to claim a session.
    p = ctx.payload
    if p.is_antigravity or len(p.values) != 1 or not isinstance(p.values[0], dict):
        return False
    raw = p.values[0]
    for sid in (owner.get("id"), raw.get("session_id")):
        if not is_jq_string(sid) or sid.strip() in ("", "unknown"):
            return False
    from guard import dialog  # pylint: disable=import-outside-toplevel
    runtime = dialog.payload_runtime(raw, os.fsdecode(b_bytes(ctx.hook_dir)))
    return (runtime, raw["session_id"]) != (owner["runtime"], owner["id"])


def check(ctx):
    p = ctx.payload
    if p.tool not in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        return
    root = find_ai_root(p.cwd, ctx.pwd)
    if root is None:
        return
    state = root + "/.ai/state/state.json"
    body = None
    if not is_file(state):
        # The file first (R19). Without it, a database holds the task, or nothing does.
        if not is_file(root + "/.ai/local/riskrails.sqlite3"):
            return
        from guard import decision      # pylint: disable=import-outside-toplevel
        row = decision.hot(os.fsdecode(b_bytes(root)), "state")
        if row is None:
            return
        body = row[0]
    step_id, task_id, allowed, forbidden, reason, doc = read_state(state, body)
    if not step_id:
        return
    primary = root
    if p.is_antigravity and os.environ.get("AI_PROJECT_ROOT"):
        root = linked_root(p.cwd, root)
    glob = Glob(ctx.loc)

    def match_glob(subject, patterns):
        for pattern in herestring_lines(patterns):
            if not glob_strip_spaces(pattern, ctx.loc):
                continue
            if glob.match(subject, pattern) or glob.match(subject, pattern.rstrip("/") + "/*"):
                return pattern
        return None

    def check_forbidden(rel):
        if forbidden:
            hit = match_glob(rel, forbidden)
            if hit is not None:
                raise Deny("%s is explicitly forbidden for step %s of task %s (matched: %s).\n"
                           "Reason recorded in the plan: %s\n\n"
                           "Do not edit it. If the step genuinely cannot be completed without this file, stop\n"
                           "and report SCOPE_CHANGE_REQUIRED so the plan is amended and re-approved."
                           % (rel, step_id, task_id, hit, reason))

    temp, dirs, binding = scratch_policy(primary)

    def scoped_targets():
        # A patch can name many files. Give all Git lookups one two-second budget.
        policy = (temp, dirs, time.monotonic() + 2)
        for f in p.target_paths():
            if not f:
                continue
            a = abs_path(f, p.cwd)
            rel = a[len(root) + 1:] if a.startswith(root + "/") else a
            check_forbidden(rel)
            if not _scratch(root, primary, a, policy, check_forbidden):
                yield rel

    targets = scoped_targets()
    if binding and foreign_session(ctx, doc):
        # Exhaust the patch so explicit prohibitions keep priority on every target.
        ordinary = list(targets)
        if ordinary:
            raise Deny(_SCR + "%s: task %s belongs to another session (%s). Only scratch writes are allowed. "
                       "Resume the task with /rr-build or use a separate git worktree."
                       % (ordinary[0], task_id, doc["owner_session"]["runtime"]))
        return
    if p.agent_id and _check_bound(ctx, root, doc, targets, primary):
        return
    for rel in targets:
        if allowed and match_glob(rel, allowed) is None:
            words = [w for w in allowed.replace("\t", " ").replace("\n", " ").split(" ") if w]
            listed = []
            for w in words:
                listed.extend(glob.expand(w))
            lines = chomp_all("".join("  - %s\n" % w for w in (listed or [""])))
            raise Deny(text_to_b("SCOPE_CHANGE_REQUIRED \u2014 ") + "%s is outside the approved scope of step %s (task %s).\n\n"
                       "Allowed for this step:\n%s\n\n"
                       "Stop implementing, report SCOPE_CHANGE_REQUIRED with the reason this file is\n"
                       "needed, and let the planner amend the step. Widening scope silently is what this\n"
                       "guard exists to prevent. See .ai/policies/safety.md."
                       % (rel, step_id, task_id, lines) + _amend_hint(p, rel, primary))


def glob_strip_spaces(pattern, loc):
    """${pattern//[[:space:]]/}: the pattern without its blanks."""
    if loc.utf8:
        u = b_bytes(pattern).decode("utf-8", "surrogateescape")
        return "".join(c for c in u if c not in _SPACES)
    return "".join(c for c in pattern if c not in " \t\n\x0b\x0c\r")

