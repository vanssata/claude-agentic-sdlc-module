"""The hints of a run: budget offenders and hints, the .gitignore rows, the constitution and verification hints.

shell: budget_offenders, gitignore_update, storage_block, budget_hints, constitution_hint, verification_hints, deferred_project_files
"""

import contextlib
import io
import os
import re

import render_instructions  # next to the entry, whose directory the entry puts on sys.path

from rr_update import files as files_mod
from rr_update import paths
from rr_update import siblings


def deferred_project_files(plan):
    """Only an explicit consolidation may switch a legacy project's survey layout."""
    if plan.exists(paths.PROJECT_OVERVIEW) and not plan.exists(paths.PROJECT_CONTEXT):
        plan.hints.append("Kept the legacy .ai/project/ layout. Run /rr-setup --consolidate to preview the migration.")
        return (paths.PROJECT_CONTEXT, paths.PROJECT_RULES)
    return ()


def budget_offenders(root, files, caps, block_of):
    """R21: one line per root instruction file over budget — its managed block
    over `caps["project"]`, or the whole file over `caps["skeleton"]`. Files that
    do not exist are skipped; a file under both budgets prints nothing."""
    out = []
    for name in files:
        path = os.path.join(root, name)
        if not os.path.isfile(path):
            continue
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        block = block_of(text)
        size = len(text.encode("utf-8"))
        if block is not None and caps.get("project") and len(block.encode("utf-8")) > caps["project"]:
            out.append("%s block %d B over the project budget of %d B"
                       % (name, len(block.encode("utf-8")), caps["project"]))
        if caps.get("skeleton") and size > caps["skeleton"]:
            out.append("%s file %d B over the skeleton budget of %d B" % (name, size, caps["skeleton"]))
    return out


RECORD_HINT = (".ai/memory/ and .ai/reports/ are local now. Files git already tracks stay tracked: "
               "'git rm -r --cached --ignore-unmatch .ai/memory .ai/reports' untracks them (yours to run); "
               "'state.py memory enable --share git' keeps sharing them.")


GITIGNORE_NOTE = "entries appended: "
STORAGE_FILE = ".ai/policies/storage.json"
BLOCK_HEAD = "# riskrails storage "


def gitignore_update(plan, snippet_path):
    snippet = files_mod.read(snippet_path).decode().splitlines()
    current = plan.read(".gitignore") or b""
    have = set(current.decode().splitlines())
    missing = [l for l in snippet if l.strip() and not l.startswith("#") and l not in have
               and "!" + l not in have]
    if not missing:
        storage_block(plan, False)
        return
    header = [l for l in snippet if l.startswith("#") and l not in have]
    add = "\n".join(header + missing) + "\n"
    sep = b"\n" if current and not current.endswith(b"\n") else b""
    new = current + sep + add.encode()
    # Replace an earlier .gitignore item from this run instead of stacking two.
    earlier = [i["note"][len(GITIGNORE_NOTE):] for i in plan.items
               if i["target"] == ".gitignore" and i["note"].startswith(GITIGNORE_NOTE)]
    plan.items = [i for i in plan.items if i["target"] != ".gitignore"]
    plan.add("regenerate", ".gitignore", GITIGNORE_NOTE + ", ".join(earlier + missing), content=new)
    if {".ai/memory/", ".ai/reports/"} & set(missing) and RECORD_HINT not in plan.hints:
        plan.hints.append(RECORD_HINT)
    storage_block(plan, True)


def storage_block(plan, appended):
    """Storage modes R2/R15: a project with .ai/policies/storage.json gets the managed storage block of its
    mode in .gitignore, after every riskrails line; one without it is left as it is. The mode file is never
    written. The block is read and written as plan.read/plan.add see it, so it follows the snippet lines of
    this run. `appended` is True when this run just added lines at the end: a block above them moves below.
    A hand-edited block or a symlinked .gitignore is refused with a hint that names the expected block."""
    if not os.path.isfile(os.path.join(plan.root, STORAGE_FILE)):
        return
    store = siblings.sibling("rr_store", "ai-task", "rr_store.py")
    info = store.mode(plan.root)
    if info["problem"]:
        plan.hints.append("%s: %s — the .gitignore storage block was not touched" % (STORAGE_FILE, info["problem"]))
        return
    expected = store.gitignore_block(info["mode"])
    if not expected:
        return
    if os.path.islink(os.path.join(plan.root, ".gitignore")):
        plan.hints.append(".gitignore is a symlink: the storage block for %s was not written; replace it with a "
                          "regular file. The block is:\n%s" % (info["mode"], "\n".join(expected)))
        return
    current = plan.read(".gitignore") or b""
    eol = "\r\n" if b"\r\n" in current else "\n"
    lines = current.decode("utf-8", "surrogateescape").split("\n")
    if lines[-1] == "":
        lines.pop()
    lines = [line[:-1] if line.endswith("\r") else line for line in lines]
    starts = [i for i, line in enumerate(lines) if line.startswith(BLOCK_HEAD)]
    ends = [i for i, line in enumerate(lines) if line == store.BLOCK_END]
    moved = False
    if starts or ends:
        head = lines[starts[0]][len(BLOCK_HEAD):].split(" ", 1)[0] if starts else None
        if (len(starts) != 1 or len(ends) != 1 or ends[0] < starts[0] or head not in store.MODES
                or lines[starts[0]:ends[0] + 1] != store.gitignore_block(head)):
            plan.hints.append(".gitignore: the storage block was edited by hand, so it was not rewritten. The "
                              "block for %s is:\n%s\nRestore it, or remove it and run again" % (info["mode"], "\n".join(expected)))
            return
        moved = appended and ends[0] != len(lines) - 1
        if lines[starts[0]:ends[0] + 1] == expected and not moved:
            return
        if not moved:
            lines[starts[0]:ends[0] + 1] = expected
        else:
            del lines[starts[0]:ends[0] + 1]
    if not starts or moved:
        lines += ([""] if lines and lines[-1] != "" else []) + expected
    new = (eol.join(lines) + eol).encode("utf-8", "surrogateescape")
    if new == current:
        return
    earlier = [i["note"] for i in plan.items if i["target"] == ".gitignore" and i["note"]]
    plan.items = [i for i in plan.items if i["target"] != ".gitignore"]
    plan.add("regenerate" if plan.exists(".gitignore") else "create", ".gitignore",
             "; ".join(earlier + ["storage block %s" % info["mode"]]), content=new)


def budget_hints(plan, runtimes):
    """What the always-loaded block costs this project after this run.

    Downstream the budget is advisory (R4): the plugin measures its own block
    and says what it costs, but a project's own file is never refused. A block
    that is over budget and still the one the plugin installed is the plugin's
    to trim; an edited one is the project's."""
    try:
        cap = render_instructions.budgets(render_instructions.DEFAULT_SOURCE).get("project")
    except render_instructions.RenderError:
        return
    if not cap:
        return
    for rt in runtimes:
        name, block_tpl, _ = paths.INSTRUCTION_FILE[rt]
        text = plan.read(name)
        if text is None:
            continue
        block = render_instructions.block_of(text.decode("utf-8", "replace"))
        if block is None:
            continue
        size = len(block.encode("utf-8"))
        if size <= cap:
            continue
        shipped = files_mod.read(os.path.join(paths.TEMPLATES["ai-init"], block_tpl)).rstrip(b"\n")
        whose = ("the plugin ships it that size — report it"
                 if block.encode("utf-8").rstrip() == shipped
                 else "it was edited here, so the plugin will not rewrite it: trimming it is yours")
        plan.hints.append("%s: the managed block is %d B, budget %d B — %s"
                          % (name, size, cap, whose))


def constitution_hint(plan):
    """R10: the cap is hard for the shipped template and advisory for a project.
    The rule lives in render_instructions; this only relays what it says."""
    rel = "docs/sdlc/constitution.md"
    path = os.path.join(plan.root, rel)
    if not os.path.isfile(path):
        return
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        render_instructions.constitution(path, out=io.StringIO())
    for line in err.getvalue().splitlines():
        plan.hints.append(line.replace(path, rel))


def verification_hints(plan):
    """R10: update's empty-field hints read verification.md."""
    text = plan.read(paths.VERIFICATION_MD)
    if text is None:
        return
    for field, why in (
        ("verify_command", "the feedback loop needs it"),
        ("step_test_command", "a step runs only its own tests"),
        ("e2e_command", "e2e runs once at the end of a task; write 'none' if there is no suite"),
        ("lint_command", "a sensor reads it; read the project's config files for it, and write 'none' if there is none"),
        ("typecheck_command", "a sensor reads it; read the project's config files for it, and write 'none' if there is none"),
    ):
        if re.search(rb"(?m)^" + field.encode() + rb":[ \t]*(#.*)?$", text):
            plan.hints.append("%s: %s is empty — %s" % (paths.VERIFICATION_MD, field, why))
        elif not re.search(rb"(?m)^" + field.encode() + rb":", text):
            plan.hints.append("%s: %s is missing — %s" % (paths.VERIFICATION_MD, field, why))
