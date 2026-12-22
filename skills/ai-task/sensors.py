#!/usr/bin/env python3
"""Tree snapshots, tree diffs and the project's own commands, for state.py.

Why a separate module: state.py owns every write to state.json and has no
subprocess use at all; this module shells out to git and to the commands written
in .ai/policies/verification.md, imports nothing from state.py, and never opens
state.json for writing. state.py imports it, not the reverse. Since redesign
2.6 it measures nothing else: the size budget, the re-score and the static
sensors (bite, duplicates, traceability, plan sections, lint, typecheck, detect)
are gone, and two facts decide a review (R6).

Everything is stdlib plus git. Nothing here spawns a model or reads the network.

A diff is always between two trees, never `git diff HEAD`: a task that started
on a dirty worktree, a step that shares a file with another step, and an
untracked new file all give the wrong answer otherwise. The trees come from a
throwaway index, so the developer's own index and worktree are never touched.

Usage:
  sensors.py snapshot [--root DIR]
  sensors.py diff     [--root DIR] [--from TREE] [--to TREE|--now] [--format text|json]
  sensors.py run      --scope step|suite|e2e|single [--files "a,b"] [--test NAME] [--log FILE]

Exit codes: 0 green or not applicable · 1 usage or internal error ·
            2 red · 3 unavailable.
"""

import argparse
import contextlib
import fnmatch
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone

GREEN, RED, UNAVAILABLE, NOT_APPLICABLE = "green", "red", "unavailable", "not_applicable"

OK, ERROR, REDCODE, UNKNOWNCODE = 0, 1, 2, 3


def find_root(start):
    """.ai/ if there is one, else the git top level, else where we were told.

    A missing .ai/ is not an error here the way it is in state.py: a tree
    snapshot or a command run needs no task.
    """
    d = os.path.abspath(start)
    while True:
        if os.path.isdir(os.path.join(d, ".ai")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    code, out = git(os.path.abspath(start), ["rev-parse", "--show-toplevel"])
    if code == 0 and out.strip():
        return out.strip()
    return os.path.abspath(start)


# --------------------------------------------------------------------------- git

def git(root, args, env=None, timeout=120):
    """Fixed argv, never a shell. Returns (exit code, stdout); stderr is dropped
    because every caller turns a failure into `unavailable` with its own words."""
    command = ["git", "--no-pager", "-c", "core.quotepath=off"] + args
    merged = dict(os.environ)
    merged["GIT_OPTIONAL_LOCKS"] = "0"
    if env:
        merged.update(env)
    try:
        # check=False on purpose: a non-zero git exit is an answer here
        # ("unavailable"), never an exception to climb out of.
        done = subprocess.run(command, cwd=root, env=merged, timeout=timeout, check=False,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except (OSError, subprocess.SubprocessError):
        return 127, ""
    return done.returncode, done.stdout.decode("utf-8", "replace")


def is_repo(root):
    code, out = git(root, ["rev-parse", "--is-inside-work-tree"])
    return code == 0 and out.strip() == "true"


def head_commit(root):
    code, out = git(root, ["rev-parse", "HEAD"])
    return out.strip() if code == 0 else None


def snapshot_tree(root):
    """The current worktree as a tree object, without touching the real index.

    A copy of the index is made in a temp file, everything is added to *that*
    index, the task's own bookkeeping is dropped from it, and the tree is
    written. The objects are unreachable and a normal `git gc` prunes them.
    Returns None when this is not a usable git repository.
    """
    if not is_repo(root):
        return None
    code, git_dir = git(root, ["rev-parse", "--absolute-git-dir"])
    if code != 0 or not git_dir.strip():
        return None
    real_index = os.path.join(git_dir.strip(), "index")
    handle, temp_index = tempfile.mkstemp(prefix="ai-sensors-index-")
    os.close(handle)
    try:
        if os.path.exists(real_index):
            # copy2, not copyfile: the copy keeps the index's mtime, which is what
            # git's racy-entry check compares against. A fresh mtime made a
            # same-size edit from the index's own second read as unchanged.
            shutil.copy2(real_index, temp_index)
        else:
            os.remove(temp_index)
        env = {"GIT_INDEX_FILE": temp_index}
        if git(root, ["add", "-A", "--", "."], env=env)[0] != 0:
            return None
        git(root, ["rm", "-r", "--cached", "--quiet", "--ignore-unmatch", "--",
                   ".ai/state", ".ai/reports", ".ai/memory"], env=env)
        code, out = git(root, ["write-tree"], env=env)
        return out.strip() if code == 0 and out.strip() else None
    finally:
        for leftover in (temp_index, temp_index + ".lock"):
            try:
                os.remove(leftover)
            except OSError:
                pass


def numstat(root, from_tree, to_tree):
    """[{path, added, deleted, binary}] between two trees, NUL-separated so a
    path with a space, a quote or a newline survives. Renames are off: a rename
    is an add plus a delete, as diff_files reports it. --relative (git runs in
    root): paths are relative to the project root, as task files and policy globs
    are, and a change outside root, below the git top level, is left out."""
    code, out = git(root, ["diff", "--relative", "--numstat", "--no-renames", "-z",
                           from_tree, to_tree])
    if code != 0:
        return None
    fields = out.split("\0")
    files, i = [], 0
    while i < len(fields):
        head = fields[i]
        if not head.strip():
            i += 1
            continue
        parts = head.split("\t")
        if len(parts) < 3:
            i += 1
            continue
        added, deleted, path = parts[0], parts[1], parts[2]
        if path == "":                    # a rename/copy pair: <a>\0<b>\0
            i += 2
            path = fields[i] if i < len(fields) else ""
        binary = added == "-" or deleted == "-"
        files.append({"path": path,
                      "added": 0 if binary else int(added or 0),
                      "deleted": 0 if binary else int(deleted or 0),
                      "binary": binary})
        i += 1
    return files


def diff_files(root, from_tree, to_tree):
    """[{path, status}] between two trees, status A, M, D or T (name-status,
    renames off, so a rename is a D plus an A and a deletion is never lost).
    None when either tree is missing: an unmeasured diff is not an empty one."""
    if not from_tree or not to_tree:
        return None
    code, out = git(root, ["diff", "--relative", "--name-status", "--no-renames", "-z",
                           from_tree, to_tree])
    if code != 0:
        return None
    fields = [f for f in out.split("\0") if f != ""]
    return [{"path": path, "status": status[:1]}
            for status, path in zip(fields[0::2], fields[1::2])]


# ------------------------------------------------------------------- matching


def scope_pins(root, files, steps, coverage, tests=()):
    """Keep even stalled filesystem reads outside the caller's two-second budget."""
    deadline = time.monotonic() + 2
    try:
        payload = json.dumps([os.path.abspath(root), files, steps, coverage, tests]).encode()
        scan = subprocess.run([sys.executable, "-I", "-S", os.path.abspath(__file__), "--scan-pins"],
                              cwd=root, input=payload, capture_output=True, check=True, timeout=deadline - time.monotonic())
        pins, reason = json.loads(scan.stdout)
        return (pins, reason) if time.monotonic() < deadline else ({}, "timeout (2 s)")
    except subprocess.TimeoutExpired:
        return {}, "timeout (2 s)"
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}, "search failed"


def scan_pins(root, files, steps, coverage, tests):
    """Return {literal path: matching step ids} or discard the whole scan on failure."""
    import weight  # pylint: disable=import-outside-toplevel
    deadline = time.monotonic() + 2

    def relative(path):
        return os.path.relpath(os.path.join(root, path), root)

    declared = [relative(f) for f in tests]
    scopes = {}
    for step in steps:
        scopes[step["id"]] = [relative(f) for f in step["files"]]
        declared.extend(relative(f) for f in step.get("tests", []))
    sources = {relative(f) for f in files}
    sources.update(path for patterns in scopes.values() for path in patterns)
    declared.extend(sources)

    needles = {}
    for path in sources:
        if path.startswith("../") or any(c in path for c in "*?[") or os.path.isdir(os.path.join(root, path)):
            continue
        owners = {key for key, patterns in scopes.items() if scope_any(path, patterns)}
        for name in (path, os.path.basename(path)):
            needles.setdefault(name.encode(), set()).update(owners or {None})
    if not needles:
        return {}, ""
    pins = {}
    overlap = max(map(len, needles)) - 1
    try:
        globs = coverage.get("test_globs", []) + coverage.get("golden_globs", [])
        if not isinstance(globs, list) or not all(isinstance(g, str) and g for g in globs):
            return {}, "invalid coverage globs"
        paths = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                               cwd=root, capture_output=True, check=True, timeout=deadline - time.monotonic())
        for rel in sorted(set(paths.stdout.decode().split("\0"))):
            if time.monotonic() >= deadline:
                return {}, "timeout (2 s)"
            if (not rel or rel != rel.strip() or rel.startswith("+") or any(c in rel for c in ",*?[]()\\")
                    or not rel.isprintable() or not weight.match(rel, globs) or scope_any(rel, declared)):
                continue
            path = os.path.join(root, rel)
            if not os.path.isfile(path) or os.path.realpath(path) != os.path.join(os.path.realpath(root), rel):
                continue
            hits = set()
            tail = b""
            with open(path, "rb") as source:
                while chunk := source.read(65536):
                    block = tail + chunk
                    for needle, owners in needles.items():
                        if time.monotonic() >= deadline:
                            return {}, "timeout (2 s)"
                        if needle in block:
                            hits.update(owners)
                    if hits and scopes.keys() <= hits:
                        break
                    tail = block[-overlap:] if overlap else b""
            if hits:
                if len(json.dumps([rel]).encode()) > 3000:
                    return {}, "path too long for journal"
                pins[rel] = sorted(h for h in hits if h is not None)
                if len(pins) > 40:
                    return {}, "over 40 matches"
    except subprocess.TimeoutExpired:
        return {}, "timeout (2 s)"
    except (OSError, subprocess.SubprocessError, ValueError, TypeError, re.error):
        return {}, "search failed"
    return (pins, "") if time.monotonic() < deadline else ({}, "timeout (2 s)")


def scope_match(path, pattern):
    """The scope guard's semantics, exactly: bash `[[ $path == $pattern ]]`,
    where `*` crosses `/`, plus the directory-prefix rule. A file the guard
    allows must never be refused here, so this reads the plan the same way
    hooks/guard/scope.py does — a second reading would be a second policy."""
    if fnmatch.fnmatchcase(path, pattern):
        return True
    directory = pattern.rstrip("/")
    return bool(directory) and path.startswith(directory + "/")


def scope_any(path, patterns, pins=()):
    for pattern in patterns or []:
        if pattern.strip() and (path == pattern if pattern in pins else scope_match(path, pattern)):
            return pattern
    return None


# ------------------------------------------------------------------- running

TESTING_FIELDS = ("verify_command", "step_test_command", "e2e_command",
                  "lint_command", "typecheck_command", "single_test", "doc_tests",
                  "bite_codes", "ran_pattern")

SCOPE_FIELD = {"suite": "verify_command", "step": "step_test_command",
               "e2e": "e2e_command", "single": "single_test"}


def testing_path(root):
    return os.path.join(root, ".ai", "policies", "verification.md")


def read_commands(root):
    """The project's own commands, as a human wrote them into verification.md.

    A line's value is everything after the colon, minus a trailing comment; the
    template ships the fields with an explanatory comment and no value, and that
    reads as "not written down yet", which is not the same as `none`.
    """
    commands = {}
    try:
        with open(testing_path(root), encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return commands
    for field in TESTING_FIELDS:
        match = re.search(r"(?m)^%s:[ \t]*(.*)$" % re.escape(field), text)
        if not match:
            continue
        value = match.group(1).strip()
        if value.startswith("#"):
            value = ""
        # A trailing `  # comment` is not part of `none` or of the code list; a
        # command value is left exactly as written (a `#` can be part of it).
        bare = re.sub(r"\s+#.*$", "", value)
        if field in ("bite_codes", "ran_pattern") or bare.lower() == "none":
            value = bare
        commands[field] = value
    return commands


def _escaped(text):
    """A value from a file, made safe to print: a control character or an ESC
    sequence is shown as its escape, never sent to the terminal."""
    return "".join(c if c.isprintable() else repr(c)[1:-1] for c in text)


def bite_codes(root):
    """The exit codes that count as "the test fails" under --expect fail: the
    verification.md `bite_codes` list of integers 1-255, 1 when absent or not a clean list
    (an empty part, a non-integer, 0, a negative or a value over 255 all fall back)."""
    raw = read_commands(root).get("bite_codes", "")
    try:
        codes = tuple(int(part) for part in raw.split(","))
        usable = all(1 <= code <= 255 for code in codes)
    except ValueError:
        usable = False
    if usable:
        return codes
    if raw:                      # present but unusable: say so (stderr keeps stdout's contract)
        print('sensors: bite_codes "%s" is not a list of 1-255 exit codes - using 1' % _escaped(raw),
              file=sys.stderr)
    return (1,)


RAN_TAIL_BYTES = 65536     # a runner prints its totals last: only the log's tail is measured
RAN_LINE_MAX = 2000        # a line past this is cut before the pattern sees it
_SKIPPED_EQ = re.compile(r"\bskipped=(\d+)")      # unittest: Ran N counts the skipped ones
_SKIPPED_N = re.compile(r"\b(\d+) skipped\b")       # pytest: "N passed, M skipped" counts them apart
_PASSED_ANY = re.compile(r"\b\d+ passed\b")


def tests_ran(text, pattern):
    """How many tests a verify log shows executed: ("ran", n), ("zero", 0),
    ("all_skipped", n) or ("not_measured", None).

    `pattern` is the project's `ran_pattern`, a regex whose first group is the
    executed count (unittest `Ran (\\d+) tests?`, pytest `(\\d+) passed`). No pattern, a
    pattern that does not compile, or a log it does not match is "not_measured"
    and never red. Only the last RAN_TAIL_BYTES characters are read, line by
    line, each line cut at RAN_LINE_MAX, so the work is bounded by the log's tail.
    """
    if not pattern or not isinstance(text, str):
        return ("not_measured", None)
    try:
        rx = re.compile(pattern)
    except re.error:
        return ("not_measured", None)
    lines = [line[:RAN_LINE_MAX] for line in text[-RAN_TAIL_BYTES:].splitlines()]
    count = None
    for line in reversed(lines):
        match = rx.search(line)
        if match:
            try:
                count = int(match.group(1) if match.re.groups else match.group(0))
            except (ValueError, IndexError):
                return ("not_measured", None)
            break
    if count is None:
        skipped = [int(m.group(1)) for line in lines for m in _SKIPPED_N.finditer(line)]
        # pytest prints `3 skipped in 0.1s` with no "passed" when nothing ran
        if skipped and not any(_PASSED_ANY.search(line) for line in lines):
            return ("all_skipped", max(skipped))
        return ("not_measured", None)
    if count == 0:
        return ("zero", 0)
    skipped = [int(m.group(1)) for line in lines for m in _SKIPPED_EQ.finditer(line)]
    if skipped and max(skipped) >= count:
        return ("all_skipped", count)
    return ("ran", count)


def command_for(root, scope):
    return (read_commands(root).get(SCOPE_FIELD.get(scope, ""), "") or "").strip()


def cap_log(path, limit):
    """A log is for a human and for grep, not for a context window. Past the
    limit the middle goes, because a failure shows itself at both ends."""
    try:
        size = os.path.getsize(path)
    except OSError:
        return
    if limit and size > limit:
        half = limit // 2
        with open(path, "rb") as fh:
            head = fh.read(half)
            fh.seek(size - half)
            tail = fh.read(half)
        with open(path, "wb") as fh:
            fh.write(head)
            fh.write(b"\n\n... %d bytes cut from the middle of this log ...\n\n" % (size - limit))
            fh.write(tail)


def capped_output(fh, limit):
    """(bytes, truncated) of an open binary file: the whole of it, or head and tail around the same marker
    cap_log writes when it is over `limit`. Only head and tail are ever held in memory."""
    fh.seek(0, os.SEEK_END)
    size = fh.tell()
    if not (limit and size > limit):
        fh.seek(0)
        return fh.read(), False
    half = limit // 2
    fh.seek(0)
    head = fh.read(half)
    fh.seek(size - half)
    tail = fh.read(half)
    return head + b"\n\n... %d bytes cut from the middle of this log ...\n\n" % (size - limit) + tail, True


def run_command(root, command, log_path, timeout=1800, log_max_bytes=2097152, capture=False):
    """One command, to the end, with its output in a file.

    capture=True keeps no file in the project: the output goes to an anonymous temporary file, and the
    result carries it, capped at log_max_bytes as `output` with the `truncated` flag (the database
    stores it, WP4). log_path is then ignored.

    No fail-fast flag is added and none is removed: the policy says the command
    itself must not stop at the first failure, because the caller fixes every
    failure as one batch. The session sees the exit code and a few lines; the
    log is what an agent reads, and only when the run was red.
    """
    if not command:
        return {"status": UNAVAILABLE, "detail": "no command", "exit": None,
                "duration_s": 0, "log": None, "command": ""}
    if command.strip() == "none":
        return {"status": NOT_APPLICABLE, "detail": "written as none", "exit": None,
                "duration_s": 0, "log": None, "command": command}
    if capture:
        log_path = None
    if log_path:
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
    started = datetime.now(timezone.utc)
    output = None
    with contextlib.ExitStack() as stack:
        if capture:
            sink = stack.enter_context(tempfile.TemporaryFile())
        else:
            sink = stack.enter_context(open(log_path, "wb")) if log_path else subprocess.DEVNULL
        try:
            # check=False: the exit code is the verdict the caller records.
            # stdin is /dev/null: a human's 'verify --by' runs from their own
            # terminal, and a suite must not prompt on it or detect it.
            done = subprocess.run(command, cwd=root, shell=True, timeout=timeout, check=False,
                                  stdin=subprocess.DEVNULL, stdout=sink,
                                  stderr=subprocess.STDOUT if (log_path or capture) else subprocess.DEVNULL)
            code = done.returncode
            detail = ""
        except subprocess.TimeoutExpired:
            code, detail = None, "timed out after %ds" % timeout
        except OSError as exc:
            code, detail = None, "could not run: %s" % exc
        if capture:
            output = capped_output(sink, log_max_bytes)
    if log_path:
        cap_log(log_path, log_max_bytes)
    duration = int((datetime.now(timezone.utc) - started).total_seconds())
    result = {"status": GREEN if code == 0 else (RED if code is not None else UNAVAILABLE),
              "detail": detail, "exit": code, "duration_s": duration,
              "log": log_path, "command": command}
    if capture:
        result["output"], result["truncated"] = output
    return result


def expand_files(command, files):
    """`{files}` where the runner takes paths; appended where it does not say."""
    paths = " ".join(shlex.quote(f) for f in files or [])
    if not paths:
        return command
    if "{files}" in command:
        return command.replace("{files}", paths)
    return "%s %s" % (command, paths)


# ---------------------------------------------------------------------- CLI


def read_state_text(root):
    """state.json's text; with no such file, the state slot of the database when the project keeps its
    record there (read only: the hook-read role never creates the file). Raises OSError or ValueError."""
    state = os.path.join(root, ".ai", "state", "state.json")
    if os.path.exists(state):
        with open(state, encoding="utf-8") as fh:
            return fh.read()
    try:
        import rr_store  # pylint: disable=import-outside-toplevel  # sits beside this file; only a db project needs it
    except ImportError:
        rr_store = None
    if rr_store is None or not rr_store.has_db(root):
        raise FileNotFoundError(state)
    try:
        con = rr_store.connect(root, "hook-read")
    except (rr_store.StoreError, ImportError) as exc:
        raise OSError("the store database cannot be read") from exc
    try:
        body = rr_store.hot_get(con, "state")
    except Exception as exc:  # pylint: disable=broad-exception-caught  # sqlite3 errors: the caller treats any as "no state"
        raise OSError("the store database cannot be read") from exc
    finally:
        con.close()
    if body is None:
        raise FileNotFoundError(state)
    return body.decode("utf-8")


def resolve_trees(root, args):
    from_tree = args.from_tree
    if not from_tree:
        try:
            from_tree = ((json.loads(read_state_text(root)) or {}).get("diff") or {}).get("base_tree")
        except (OSError, ValueError):
            from_tree = None
    to_tree = None if args.now else args.to_tree
    if not to_tree:
        to_tree = snapshot_tree(root)
    return from_tree, to_tree


def cmd_snapshot(_args, root):
    tree = snapshot_tree(root)
    if not tree:
        print("unavailable: not a git repository, or git could not write a tree")
        return UNKNOWNCODE
    print(tree)
    return OK


def cmd_diff(args, root):
    from_tree, to_tree = resolve_trees(root, args)
    files = diff_files(root, from_tree, to_tree)
    if files is None:
        print("unavailable: %s" % ("no base tree recorded" if not from_tree else
                                   "git could not compare the trees"))
        return UNKNOWNCODE
    if args.format == "json":
        print(json.dumps({"from": from_tree, "to": to_tree, "files": files}, indent=2, sort_keys=True))
        return OK
    for item in files:
        print("%s\t%s" % (item["status"], item["path"]))
    return OK


def blob_id(root, tree, path):
    """The object id of `path` in `tree`, None when it cannot be read; two paths with one id hold one content."""
    code, out = git(root, ["rev-parse", "--verify", "-q", "%s:./%s" % (tree, path)])
    return out.strip() if code == 0 and out.strip() else None


WEAKENED_RATIO = 0.25     # a test file that lost more than this share of its lines is "heavily edited"
WEAKENED_MAX_FILES = 50    # the list is a fact for a human: past this many files the rest are only counted
WEAKENED_FILE_BYTES = 4194304   # an original larger than this is not read: it is listed by its numstat only


def _raw_blob_ids(root, from_tree, to_tree):
    """({deleted path: its blob id in from_tree}, {blob ids of the added files in to_tree}) from one
    `git diff --raw`; ({}, set()) when git cannot say."""
    code, out = git(root, ["diff", "--relative", "--raw", "--no-abbrev", "--no-renames", "-z", from_tree, to_tree])
    if code != 0:
        return {}, set()
    fields = [f for f in out.split("\0") if f != ""]
    old_ids, added = {}, set()
    for head, path in zip(fields[0::2], fields[1::2]):
        parts = head.lstrip(":").split()
        if len(parts) < 5:
            continue
        if parts[4][:1] == "D":
            old_ids[path] = parts[2]
        elif parts[4][:1] == "A":
            added.add(parts[3])
    return old_ids, added


def tests_weakened(root, from_tree, to_tree, test_globs=None, *, strict=False, diff=None):
    """[{path, reason}] for the test files the task deleted, or changed by more than
    WEAKENED_RATIO of their original lines (deleted lines over the original line count;
    git counts an edited line as one deleted and one added). A fact, never a refusal.

    `test_globs` default to the weight table's `axes.coverage.test_globs`. Any broken
    input gives [] by default. A strict waiver check returns None for missing evidence.
    """
    try:
        if not from_tree or not to_tree:
            return None if strict else []
        if from_tree == to_tree:
            return []
        import weight  # pylint: disable=import-outside-toplevel  # beside this file, as in tests_config
        if test_globs is None:
            test_globs = ((weight.load_policy(root)[0].get("axes") or {}).get("coverage") or {}).get("test_globs")
        names = diff_files(root, from_tree, to_tree) if diff is None else diff
        if strict and (names is None or not isinstance(test_globs, list) or not test_globs):
            return None
        tests = [d for d in names or [] if weight.match(d["path"], test_globs or [])]
        counts = numstat(root, from_tree, to_tree)
        if strict and (counts is None or len(tests) > WEAKENED_MAX_FILES):
            return None
        stats = {f["path"]: f for f in counts or []}
    except Exception:  # pylint: disable=broad-except
        return None if strict else []
    shown = tests[:WEAKENED_MAX_FILES]
    old_ids, added = {}, set()
    if any(item["status"] == "D" for item in shown):
        old_ids, added = _raw_blob_ids(root, from_tree, to_tree)   # one git call, only when a test was deleted
    out = []
    for item in shown:
        path, status = item["path"], item["status"]
        if status == "D":
            if old_ids.get(path) not in added:    # a rename is a D plus an A with one blob id
                out.append({"path": path, "reason": "deleted"})
            continue
        stat = stats.get(path)
        if strict and (status not in ("A", "M") or not stat or stat.get("binary")):
            return None
        if status != "M" or not stat or stat.get("binary") or not stat.get("deleted"):
            continue
        code, original = git(root, ["show", "%s:./%s" % (from_tree, path)])
        lines = len(original.splitlines()) if code == 0 and len(original) <= WEAKENED_FILE_BYTES else 0
        if strict and not lines:
            return None
        if lines and stat["deleted"] / lines > WEAKENED_RATIO:
            out.append({"path": path, "reason": "%d of %d lines removed or rewritten (%d%%)"
                                                % (stat["deleted"], lines, round(100 * stat["deleted"] / lines))})
    return out


def tests_config(root):
    """The runner's caps from the weight table's `tests` (the plugin's, the project's
    weight.project.json over it), {} when the table cannot be read."""
    try:
        import weight  # pylint: disable=import-outside-toplevel  # sits beside this file; only cmd_run needs it
        config = weight.load_policy(root)[0].get("tests") or {}
    except (ImportError, OSError, ValueError, AttributeError):
        config = {}
    return config if isinstance(config, dict) else {}


def cmd_run(args, root):
    config = tests_config(root)
    command = command_for(root, args.scope)
    if not command:
        print("%-13s UNAVAIL  %s is not written down in .ai/policies/verification.md"
              % (args.scope, SCOPE_FIELD.get(args.scope, args.scope)))
        return UNKNOWNCODE
    files = [f.strip() for f in (args.files or "").split(",") if f.strip()]
    if args.test:
        command = command.replace("{test}", args.test)
        if "{test}" not in command_for(root, args.scope):
            command = "%s %s" % (command, shlex.quote(args.test))
    command = expand_files(command, files)
    log = args.log or os.path.join(root, ".ai", "reports", "tests-%s.log" % args.scope)
    result = run_command(root, command, log,
                         timeout=config.get("timeout_seconds", 1800),
                         log_max_bytes=config.get("log_max_bytes", 2097152))
    label = {GREEN: "green", RED: "RED", NOT_APPLICABLE: "n/a"}.get(result["status"], "UNAVAIL")
    print("%-13s %-8s exit %s in %ds" % (args.scope, label, result["exit"], result["duration_s"]))
    if result["detail"]:
        print("              %s" % result["detail"])
    if result["log"]:
        print("              log: %s" % os.path.relpath(result["log"], root))
    return {GREEN: OK, NOT_APPLICABLE: OK, RED: REDCODE}.get(result["status"], UNKNOWNCODE)


def build_parser():
    parser = argparse.ArgumentParser(prog="sensors.py", description=__doc__.split("\n")[0])
    parser.add_argument("--root", default=".")
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("snapshot"); p.set_defaults(func=cmd_snapshot)

    p = sub.add_parser("diff")
    p.add_argument("--from", dest="from_tree"); p.add_argument("--to", dest="to_tree")
    p.add_argument("--now", action="store_true")
    p.add_argument("--format", default="text", choices=["text", "json"])
    p.set_defaults(func=cmd_diff)

    p = sub.add_parser("run")
    p.add_argument("--scope", required=True, choices=["step", "suite", "e2e", "single"])
    p.add_argument("--files", default=""); p.add_argument("--test", default="")
    p.add_argument("--log", default="")
    p.set_defaults(func=cmd_run)
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return ERROR
    root = find_root(args.root)
    return args.func(args, root)


if __name__ == "__main__":
    if sys.argv[1:] == ["--scan-pins"]:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        print(json.dumps(scan_pins(*json.load(sys.stdin))))
        sys.exit(0)
    sys.exit(main())
