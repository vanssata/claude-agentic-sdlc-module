"""prereview: the `pre-review` command -- the checks that cost no model tokens and run before any reviewer: lint, typecheck, scope, weakened tests, the skill length cap.

core: TIMEOUT, TITLE, LEDGER_NAME, PASS, HEADER, SKILL_CAP, SKILL_GLOB, RISKS_REL, LISTED, _PLACEHOLDER, _PATH, normalize_output, cell, check, ledger_row, merge_ledger, MAX_BYTES, FINDING_HEAD, _FILE_WORD, cut_utf8, finding_areas, in_areas
shell: finding_paths, _review_diff_plan, cmd_review_diff, expand_lint, names_in, _read_diff, _run_tool, _record_existing, _write_ledger, cmd_pre_review
"""
import contextlib
import fnmatch
import io
import json
import os
import re
import shlex
import sys
import types

from rr_state import fs, journal, memory_cmd, task
from rr_state import runtime as rr_runtime

# sensors.py sits beside state.py; the entry puts that directory on sys.path.
try:
    import sensors                        # measurement only; it never writes this file
except ImportError:                       # an old install that shipped state.py alone
    sensors = None

TIMEOUT = 600           # seconds, one command
TITLE = "Existing lint and typecheck failures outside the task's diff"
LEDGER_NAME = "review-ledger.md"
PASS = "pre-review"
HEADER = "| claim | verified by | outcome | pass |\n|---|---|---|---|"
SKILL_CAP = 300         # lines of a skills/rr-*/SKILL.md
SKILL_GLOB = "skills/rr-*/SKILL.md"
RISKS_REL = ".ai/project/known-risks.md"
LISTED = 10             # files named in the known-risks entry and in a ledger row
_PLACEHOLDER = re.compile(r"\{files(?::([^{}]*))?\}")
_PATH = re.compile(r"(?<![\w./-])\w[\w./-]*\.[A-Za-z0-9]{1,6}(?![\w-])")


def expand_lint(command, changed):
    """The command with `{files}` / `{files:<glob>}` replaced by the changed, quoted paths (the glob keeps the
    matching ones, by the scope guard's own matcher). None when a placeholder has no file left: the command
    is not applicable. A command without a placeholder is returned as written."""
    def pick(match):
        glob = match.group(1)
        return " ".join(shlex.quote(p) for p in changed if glob is None or sensors.scope_match(p, glob))
    out = _PLACEHOLDER.sub(lambda m: pick(m) or "\0", command)
    return None if "\0" in out else out


MAX_BYTES = 65536       # review-diff: the diff text, in bytes
# review.py's FINDING_RE, kept apart: review is the same layer and may not be imported.
FINDING_HEAD = re.compile(r"\[(?:BLOCKER|HIGH|MEDIUM|LOW|INFO)\]\s+([A-Z][0-9]+)\b")
_FILE_WORD = re.compile(r"(?<![\w./-])(?:[\w.-]+/)*[\w-]+\.[A-Za-z0-9]{1,6}(?![\w-])")


def cut_utf8(text, limit):
    """(text cut to `limit` bytes on a character boundary, whether it was cut)."""
    raw = text.encode("utf-8")
    if len(raw) <= limit:
        return text, False
    return raw[:limit].decode("utf-8", "ignore"), True


def finding_areas(path):
    """The area of one finding's file: (the file, its directory, the lower-case stem its tests carry)."""
    return path, os.path.dirname(path), os.path.splitext(os.path.basename(path))[0].lower()


def in_areas(changed, areas):
    """True when a changed path is a finding's file, a file directly in its directory, or a test (`test` in
    the path) whose file name contains the finding file's stem (tests/test_<stem>.py, <stem>_test.go)."""
    base = os.path.basename(changed).lower()
    is_test = "test" in base or any(part in ("test", "tests") for part in os.path.dirname(changed).lower().split("/"))
    for path, directory, stem in areas:
        if changed == path or (directory and os.path.dirname(changed) == directory):
            return True
        if len(stem) >= 3 and stem in base and is_test:
            return True
    return False


def normalize_output(text, root):
    """A tool's output with the project's absolute prefix and a leading `./` taken off every path."""
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    text = (text or "").replace(root.rstrip(os.sep) + os.sep, "")
    return re.sub(r"(?<![\w.-])\./", "", text)


def names_in(output, root, diff_paths):
    """(inside, outside): the paths of the task's diff the output names, and the other project files it
    names, both sorted. A word is a file only when it exists under the project."""
    text = normalize_output(output, root)
    inside = sorted(p for p in diff_paths
                    if re.search(r"(?<![\w./-])%s(?![\w-])" % re.escape(p), text))
    outside = set()
    for word in _PATH.findall(text):
        word = os.path.normpath(word)
        if word not in diff_paths and not word.startswith(("..", os.sep)) \
                and os.path.isfile(os.path.join(root, word)):
            outside.add(word)
    return inside, sorted(outside - set(inside))


def cell(text, limit=200):
    """One table cell: a single line without a pipe."""
    return fs.one_line(text or "").replace("|", "/")[:limit]


def check(name, outcome, detail, claim, by):
    """One check's record: what the output and the JSON show (`check`, `outcome`, `detail`) and the ledger row."""
    return {"check": name, "outcome": outcome, "detail": detail, "claim": claim, "by": by}


def ledger_row(item, tree9):
    return "| %s on %s | %s | %s | %s |" % (cell(item["claim"]), tree9, cell("%s (%s)" % (PASS, item["by"])),
                                           item["outcome"], PASS)


def merge_ledger(text, items, tree9):
    """The ledger with this tree's earlier pre-review rows replaced by `items`; every other line stays."""
    keep = []
    for line in (text or "").split("\n"):
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        mine = line.startswith("|") and cells[-1:] == [PASS] and cells[0].endswith(" on %s" % tree9)
        if not mine:
            keep.append(line)
    body = "\n".join(keep).rstrip("\n")
    if "| claim |" not in body:
        body = (body + "\n\n" if body else "") + HEADER
    return body + "\n" + "\n".join(ledger_row(i, tree9) for i in items) + "\n"


def _read_diff(root, base, tree):
    """[{path, status}] from the task's base tree to `tree`; None when it cannot be measured."""
    return fs.safe_sensor(sensors.diff_files, root, base, tree)


def _run_tool(root, name, command, changed, diff_paths):
    """(check, outside files, warnings) of one lint or typecheck command."""
    cmd = command
    if name == "lint" and command and command.strip() != "none":
        cmd = expand_lint(command, changed)
        if cmd is None:
            return check(name, "NOT_APPLICABLE", "no changed file matches the placeholder", "%s: no matching file" % name,
                         command), [], []
    result = sensors.run_command(root, cmd, None, timeout=TIMEOUT, capture=True)
    by = cmd or name
    status = result["status"]
    if status == sensors.NOT_APPLICABLE:
        return check(name, "NOT_APPLICABLE", "written as none", "%s: none" % name, by), [], []
    if status == sensors.GREEN:
        return check(name, "CONFIRMED", "exit 0", "%s clean" % name, by), [], []
    if status == sensors.UNAVAILABLE and not (result.get("detail") or "").startswith("timed out"):
        return check(name, "UNAVAILABLE", "no command in verification.md", "%s: no command" % name, by), [], []
    if result.get("exit") is None:
        return check(name, "RED", result["detail"], "%s: %s" % (name, result["detail"]), by), [], []
    inside, outside = names_in(result.get("output") or "", root, diff_paths)
    if inside:
        shown = ", ".join(inside[:LISTED])
        return check(name, "RED", "exit %s, names %s" % (result["exit"], shown), "%s names %s" % (name, shown), by), [], []
    if outside:
        return check(name, "EXISTING", "exit %s, only files outside the diff: %d" % (result["exit"], len(outside)),
                     "%s fails outside the diff (%d files)" % (name, len(outside)), by), outside, []
    warn = "%s failed (exit %s) and named no file: the reviewer should read its output" % (name, result["exit"])
    return check(name, "WARNING", warn, "%s failed, no file named" % name, by), [], [warn]


def _record_existing(root, state, outside, rt):
    """Record the failures outside the diff as ONE known-risks entry, updated on every run. A warning
    string when it cannot be written, else None. The task must name known-risks.md (C4) in files mode."""
    mem, store = memory_cmd.memory_modules()
    cfg = memory_cmd.memory_config(mem, root)
    where = outside[:LISTED]
    what = "%d file%s outside the task's diff still fail lint or typecheck: %s%s" % (
        len(outside), "" if len(outside) == 1 else "s", ", ".join(where), " ..." if len(outside) > LISTED else "")
    likely = "Not caused by the task; found by state.py pre-review."
    fix = "Fix them in a task of their own."
    if cfg.packages or store.db_store(root):
        events, _ = journal.read_journal(root, state["task_id"])
        sig = "|".join(outside)
        last = [e for e in events if e.get("event") == "pre_review"]
        if last and ((last[-1].get("data") or {}).get("existing_sig") == sig):
            return None
        args = types.SimpleNamespace(risk_action="add", title=TITLE, where=",".join(where), label="KNOWN FACT",
                                     what=what, likely=likely, fix=fix, status="open")
        with contextlib.redirect_stdout(io.StringIO()):
            memory_cmd.memory_risk(args, root, mem, store, rt=rt)
        return None
    if not sensors.scope_any(RISKS_REL, task.task_files(state)):
        return "failures outside the diff not recorded: the task does not name %s (state.py start --amend)" % RISKS_REL
    import memory_compact as mc  # pylint: disable=import-outside-toplevel  # beside state.py, as memory_risks does
    path = os.path.join(root, RISKS_REL)
    text = (mem.io.read_bytes(path) or b"").decode("utf-8")
    risks, leftovers = mc.parse_known_risks(text)
    hit = [r for r in risks if r["rkey"] == mc.rkey_of(TITLE)]
    found = "%s, by %s" % (fs.now()[:10], state["task_id"])
    if not hit:
        mem.risks.risk_add_files(root, TITLE, where, "KNOWN FACT", what, likely, fix, "open", found)
    elif hit[0]["status"] == "open":
        hit[0]["text"] = "\n".join(mc.risk_section(TITLE, where, "KNOWN FACT", what, likely, fix, "open", found))
        mem.io.atomic_write(path, mc.render_known_risks(risks, leftovers))
    return None


def _write_ledger(root, state, items, tree9):
    fs.write_task_doc(root, state["task_id"], LEDGER_NAME,
                      merge_ledger(fs.read_task_doc(root, state["task_id"], LEDGER_NAME), items, tree9))


def cmd_pre_review(args, root, rt=rr_runtime.Runtime()):
    """The checks before a reviewer; exit 0 with no RED, 2 with any RED. Writes this tree's rows of
    review-ledger.md and one `pre_review` journal event."""
    state = task.load_v7(root, rt=rt)
    base = (state.get("diff") or {}).get("base_tree")
    before = fs.current_tree(root)
    diff = _read_diff(root, base, before) if sensors is not None else None
    if before is None or diff is None:
        fs.die("pre-review needs git and the task's base tree: the diff cannot be measured")
    live = [d["path"] for d in diff if d["status"] != "D"]
    commands = fs.safe_sensor(sensors.read_commands, root) or {}
    items, outside, warnings = [], [], []
    for name, field in (("lint", "lint_command"), ("typecheck", "typecheck_command")):
        item, other, warn = _run_tool(root, name, (commands.get(field) or "").strip(), live, set(live))
        items.append(item)
        outside += other
        warnings += warn
    tree = fs.current_tree(root) or before
    if tree != before:
        items.append(check("tree", "RED", "the commands rewrote files", "the lint or typecheck command rewrote files",
                           "tree before and after"))
        diff = _read_diff(root, base, tree) or diff
    allowed = task.task_files(state)
    for entry in diff:
        if not sensors.scope_any(entry["path"], allowed, state.get("scope_pins", ())):
            items.append(check("scope", "RED", "%s is outside the task's files" % entry["path"],
                               "%s outside the task's files" % entry["path"], "diff vs the task's files"))
    for entry in fs.safe_sensor(sensors.tests_weakened, root, base, tree) or []:
        items.append(check("tests_weakened", "RED", "%s: %s" % (entry["path"], entry["reason"]),
                           "test %s weakened: %s" % (entry["path"], entry["reason"]), "tests_weakened"))
    for entry in diff:
        if entry["status"] != "D" and fnmatch.fnmatchcase(entry["path"], SKILL_GLOB):
            lines = len(fs.read_text(root, entry["path"]).splitlines())
            if lines > SKILL_CAP:
                items.append(check("skill_cap", "RED", "%s has %d lines (cap %d)" % (entry["path"], lines, SKILL_CAP),
                                   "%s has %d lines, cap %d" % (entry["path"], lines, SKILL_CAP), "line count"))
    for name, claim in (("scope", "every changed file is inside the task's files"),
                        ("tests_weakened", "no test file deleted or weakened"),
                        ("skill_cap", "every changed skill within %d lines" % SKILL_CAP)):
        if not any(i["check"] == name for i in items):
            items.append(check(name, "CONFIRMED", "ok", claim, name))
    outside = sorted(set(outside))
    if outside:
        note = _record_existing(root, state, outside, rt)
        if note:
            warnings.append(note)
    state = task.load_v7(root, rt=rt)
    red = [i for i in items if i["outcome"] == "RED"]
    existing = [i for i in items if i["outcome"] == "EXISTING"]
    _write_ledger(root, state, [i for i in items if i["outcome"] != "WARNING"], tree[:9])
    journal.emit(root, state, "pre_review", "%d red, %d existing" % (len(red), len(existing)),
                 {"tree": tree, "red": len(red), "existing": len(existing), "existing_sig": "|".join(outside)}, rt=rt)
    task.save(root, state)
    if args.json:
        print(json.dumps({"tree": tree, "checks": [{k: i[k] for k in ("check", "outcome", "detail")} for i in items],
                          "red": len(red), "existing": len(existing), "warnings": warnings}, indent=2,
                         ensure_ascii=False))
    else:
        for i in items:
            print("%s: %s -- %s" % (i["check"], i["outcome"], i["detail"]))
        for warn in warnings:
            print("warning: %s" % warn)
    if red:
        sys.exit(2)


def finding_paths(log, label, root, changed=()):
    """The file paths a finding names: the words that look like a file in its block (from its `[SEV] label`
    heading to the next heading) of the latest log entry that holds it, kept only when the word is a file
    under the project or a changed path, so prose such as "e.g." or "v2.0" is never an area.
    [] when none can be recovered."""
    for entry in reversed(log or []):
        text = entry.get("text") or ""
        heads = list(FINDING_HEAD.finditer(text))
        for i, head in enumerate(heads):
            if head.group(1) == label:
                end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
                words = {os.path.normpath(w) for w in _FILE_WORD.findall(text[head.start():end])}
                return sorted(w for w in words if w in changed or (
                    not w.startswith(("..", os.sep)) and os.path.isfile(os.path.join(root, w))))
    return []


def _review_diff_plan(state, changed, root):
    """(mode, reason, outside) from the review record and the changed paths."""
    review = state.get("review") or {}
    labels = list(review.get("findings") or [])
    if not labels:
        return "full", "no open findings to scope the fix to", list(changed)
    areas, lost = [], []
    for label in labels:
        paths = finding_paths(review.get("log"), label, root, changed)
        areas += [finding_areas(p) for p in paths]
        if not paths:
            lost.append(label)
    if lost:
        return "full", "no file path can be recovered for finding %s" % ", ".join(lost), []
    outside = [p for p in changed if not in_areas(p, areas)]
    if outside:
        return "full", "the fix touched files outside the open findings' areas", outside
    return "incremental", "every changed file is in an open finding's area", []


def cmd_review_diff(args, root, rt=rr_runtime.Runtime()):
    """Read-only: the diff from the last reviewed tree to now, `incremental` when the fix stays inside the
    open findings' files, directories and tests, else `full` with the reason. Writes nothing."""
    state = task.load_v7(root, rt=rt)
    raw = MAX_BYTES if args.max_bytes is None else args.max_bytes
    if not str(raw).isdigit() or int(raw) < 1:
        fs.die("--max-bytes takes a positive integer, not %r" % (raw,))
    review = state.get("review") or {}
    log = review.get("log") or []
    from_tree = review.get("tree") or (log[-1].get("tree") if log else None)
    to_tree = fs.current_tree(root)
    files, outside, diff, labels = [], [], "", list(review.get("findings") or [])
    mode, reason = "full", "no earlier review pass"
    if from_tree:
        names = _read_diff(root, from_tree, to_tree)
        if names is None:
            reason = "the diff cannot be measured"
        elif from_tree == to_tree or not names:
            reason = "the tree is unchanged since the last review"
        else:
            files = [d["path"] for d in names]
            mode, reason, outside = _review_diff_plan(state, files, root)
            code, text = sensors.git(root, ["diff", "--relative", from_tree, to_tree])
            if code != 0:
                mode, reason = "full", "git diff failed"
            else:
                diff = text
    diff, cut = cut_utf8(diff, int(raw))
    report = {"mode": mode, "from_tree": from_tree, "to_tree": to_tree, "files": files, "open_findings": labels,
              "outside_finding_areas": outside, "reason": reason, "truncated": cut, "diff": diff}
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return
    print("mode: %s\nreason: %s\nfiles: %s\nopen findings: %s\noutside finding areas: %s\ntruncated: %s"
          % (mode, reason, ", ".join(files) or "none", ", ".join(labels) or "none", ", ".join(outside) or "none",
             "yes" if cut else "no"))
    print(diff, end="" if diff.endswith("\n") or not diff else "\n")
