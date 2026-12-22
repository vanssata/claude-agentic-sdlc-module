#!/usr/bin/env python3
"""/rr-setup's deterministic half: a project's own toolbox, its verify command,
and which companion plugins are on (spec R9, R28, SQ5, SQ12 variant B).

  setup.py survey [--root DIR]              the toolbox, the proposed verify_command, the companion list
  setup.py consolidate [--root DIR] [--apply [--confirm-replace NAME] | --resume]
                                            preview, migrate or finish the legacy project survey
  setup.py check  [--root DIR]              exit 1 VERIFY_COMMAND_MISSING unless verification.md names one
  setup.py verify [--root DIR] --set CMD    write verify_command into verification.md (after the human confirmed)
  setup.py options [--root DIR] [--all] [--skip KEY]… --json
                                            what each of the four setup options is now, as one JSON object
  setup.py options [--root DIR] [--all] [--skip KEY]… --open
                                            the unset ones as one dialog. First line: OPTIONS_DIALOG D<n> …
                                            (then state.py's two lines), OPTIONS_FALLBACK <why> (the questions
                                            as prose) or OPTIONS_NONE
  setup.py options [--root DIR] --open --storage
  setup.py options [--root DIR] --open --share
                                            round S (where the task record is kept: keep, a local mode, or `share`) and,
                                            after `SETUP_PICK storage=share`, round S2 (the sharing modes). One decision
                                            each, outside the four; every switch is `storage migrate --to <mode> --apply`

  setup.py options [--root DIR] [--all] [--skip KEY]… --open --workers
                                            round W: the workers defaults (workers, research, simplify, workers_level),
                                            at most four decisions. A page that is not the last prints, after its
                                            dialog, `OPTIONS_NEXT <the command for the next page>`; a plan without
                                            workers (Codex free) prints one `OPTIONS_NOTE` line saying why
  setup.py workers [--root DIR]             the workers defaults and where each value comes from
  setup.py workers [--root DIR] --set KEY=VALUE [KEY=VALUE…] [--set …]
                                            write .ai/policies/workers.json: workers|research|simplify|architect = ask|on|off,
                                            workers_level = low|medium|xhigh|max|null; keys not named are kept. Exit 3
                                            TASK_IN_FLIGHT while a task runs, exit 2 on a bad key or value (nothing written)
  setup.py options [--root DIR] --open --notes
                                            round N: turn Claude Code's auto-memory off? Only with notes or a memory
                                            directory, auto-memory on and the import verified (else OPTIONS_NONE)
  setup.py notes [--root DIR] --auto-memory off|on [--archive FILE] [--from DIR]
                                            off sets autoMemoryEnabled false in the primary checkout's
                                            .claude/settings.local.json after `note import --check` verifies the import
                                            itself, in the directory Claude Code uses (--from DIR names it when it cannot
                                            be resolved); on removes the key. Nothing else changes. Exit 3: not verified,
                                            directory unknown or unreadable, a file that is a symlink, not valid JSON
                                            or not an object (left as it is), or TASK_IN_FLIGHT while a task runs in this
                                            checkout or the main one (nothing written; round N asks nothing then)

--skip KEY (memory|runtime|survey|verify|workers, repeatable) leaves that option out of what is asked, for both outputs
and with --all; its entry in the --json facts stays. survey, check and options --json write nothing; options --open
writes only the decisions state.py opens, none in the fallback. The toolbox is production behaviour (C1): it is
inventoried in place, never copied or moved; what to inventory is the constants
FOREIGN_ROOTS and OWN_* below.
The enabledPlugins line is printed, never written: .claude/settings.json is the
human's.

Exit codes: 0 done; 1 VERIFY_COMMAND_MISSING; 2 usage;
3 refused (the line is already set; TASK_IN_FLIGHT); 6 state.py refused to open the dialog (its message is passed through).
"""
import argparse
import contextlib
import hashlib
import importlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
VERIFICATION = os.path.join(".ai", "policies", "verification.md")
SKIP_DIRS = {".git", ".ai", "vendor", "node_modules", "__pycache__", ".venv"}
PURPOSE_MAX = 120
UNKNOWN = "UNKNOWN — no description and no leading comment"
VERIFY_RE = re.compile(r"(?m)^verify_command:[ \t]*(.*)$")
MAKE_TARGET_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_. \t-]*?)\s*:(?![=:])(.*)$")
BLOCK_SCALAR_RE = re.compile(r"^[|>][-+]?$")
PENDING_RE = re.compile(r"DIALOG_PENDING ((?:D\d+ )*D\d+) — ")   # state.py's first line: the decisions it opened
# `options`: the sibling skills, the state.py of this install (the one the dialog's commands name), the files the
# survey signal compares, and the signals that scaffold_ai.runtimes() reads for `--runtime auto` as (instruction
# file, runtime directory).
SKILLS = os.path.dirname(HERE)
AI_TASK = os.path.join(SKILLS, "ai-task")
STATE_PY = os.path.join(AI_TASK, "state.py")
OPTION_KEYS = ("memory", "runtime", "survey", "verify")      # the four options, in the order they are asked
SKIP_KEYS = OPTION_KEYS + ("workers",)                       # what --skip takes: the four, and the workers round
WORKERS_FILE = os.path.join(".ai", "policies", "workers.json")
WORKERS_ASKED = ("workers", "research", "simplify", "workers_level")      # the order the round W asks them
WORKERS_SHOWN = WORKERS_ASKED + ("architect",)                              # what `workers` lists: round W never asks architect
PROJECT_TEMPLATES = Path(SKILLS, "ai-init", "templates", ".ai", "project")
HISTORY_INDEX = os.path.join(SKILLS, "project-update", "history", "index.json")
PROJECT_GROUPS = {
    "context.md": ("overview.md", "architecture.md", "modules.md", "dependencies.md",
                   "integrations.md", "legacy.md", "glossary.md"),
    "rules.md": ("business-rules.md",),
}
DESTINATIONS = {name: target for target, sources in PROJECT_GROUPS.items() for name in (*sources, target)}
RUNTIME_SIGNALS = {"claude": ("CLAUDE.md", ".claude"), "codex": ("AGENTS.md", ".codex"),
                   "gemini": ("GEMINI.md", ".gemini"), "junie": (None, ".junie")}
# Paths a foreign AI tool owns (Spec Kit, Kiro, AI-DLC, Cursor, Copilot): no part of the project's own toolbox.
FOREIGN_ROOTS = [
    ".specify/",
    "specs/",
    ".claude/commands/speckit*",
    ".claude/skills/speckit-*",
    ".github/prompts/speckit*",
    ".github/skills/speckit-*",
    ".github/agents/speckit*",
    ".codex/prompts/speckit*",
    ".agents/skills/speckit-*",
    ".gemini/commands/speckit*",
    ".cursor/commands/speckit*",
    ".cursor/skills/speckit-*",
    ".kiro/",
    "aidlc-docs/",
    ".amazonq/rules/aws-aidlc-rules/",
    ".amazonq/aws-aidlc-rule-details/",
    ".cursorrules",
    ".cursor/",
    ".github/copilot-instructions.md",
    ".github/instructions/",
]
# What `survey` inventories in place (SQ5): globs by kind, the guards' name words, the verify-command sources.
OWN_INVENTORY = [
    {"glob": ".claude/skills/*/SKILL.md", "kind": "skill", "router": "skill"},
    {"glob": ".claude/commands/**/*.md", "kind": "command", "router": "command"},
    {"glob": ".claude/rules/**/*.md", "kind": "rule"},
    {"glob": ".claude/agents/*.md", "kind": "agent"},
    {"glob": ".claude/hooks/*", "kind": "hook"},
    {"glob": ".agents/skills/*/SKILL.md", "kind": "skill", "router": "skill"},
    {"glob": ".codex/skills/*/SKILL.md", "kind": "skill", "router": "skill"},
    {"glob": ".codex/prompts/*.md", "kind": "command", "router": "command"},
    {"glob": ".codex/agents/*", "kind": "agent"},
    {"glob": ".codex/hooks/*", "kind": "hook"},
    {"glob": "bin/*.sh", "kind": "script"},
    {"glob": "Makefile", "kind": "make"},
]
OWN_GUARDS = {
    "ai-git-guard": [
        "git",
        "commit",
        "push",
        "merge"
    ],
    "ai-path-guard": [
        "path",
        "protect",
        "protected",
        "secret",
        "secrets",
        "dotenv"
    ],
    "ai-scope-guard": [
        "scope"
    ]
}
OWN_VERIFY = [
    {"file": "Makefile", "make_target": ["test", "tests", "check", "qa"], "command": "make {name}"},
    {"file": "composer.json", "script": ["test", "tests", "qa", "check"], "command": "composer {name}"},
    {"file": "package.json", "script": ["test"], "command": "npm test"},
    {"file": "bin/*.sh", "stem": ["test", "tests", "run-tests", "check"], "command": "bin/{name}.sh"},
    {"file": "phpunit.xml.dist", "command": "vendor/bin/phpunit"},
    {"file": "phpunit.xml", "command": "vendor/bin/phpunit"},
    {"file": "pytest.ini", "command": "python3 -m pytest"},
]


def die(message, code=2):
    print("setup.py: %s" % message, file=sys.stderr)
    sys.exit(code)


def read_text(path):
    """The text with `\n` line ends; `write` puts a CRLF file's `\r\n` back."""
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except (OSError, UnicodeDecodeError):
        return None


def read_bytes(path):
    try:
        with open(path, "rb") as fh:
            return fh.read()
    except OSError:
        return None


def is_crlf(path):
    try:
        with open(path, "rb") as fh:
            return b"\r\n" in fh.read()
    except OSError:
        return False


def glob_re(pattern):
    """The glob dialect: `*` stops at `/`, `**` crosses it, `**/` may match nothing."""
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def under_root(path, root):
    if root.endswith("/"):
        return path.startswith(root)
    return bool(glob_re(root).match(path)) or any(
        glob_re(root).match("/".join(path.split("/")[:n])) for n in range(1, path.count("/") + 1))


def walk(root):
    """Every file, following a symlinked directory (a skill linked from a
    shared tree is still the project's) but entering each real directory once."""
    seen = set()
    for base, dirs, files in os.walk(root, followlinks=True):
        real = os.path.realpath(base)
        if real in seen:
            dirs[:] = []
            continue
        seen.add(real)
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS
                         and not os.path.exists(os.path.join(base, d, ".git")))
        for name in sorted(files):
            yield os.path.relpath(os.path.join(base, name), root).replace(os.sep, "/")


# ------------------------------------------------------------------ purpose

def clip(text):
    text = " ".join(text.split())
    return text if len(text) <= PURPOSE_MAX else text[:PURPOSE_MAX - 1].rstrip() + "…"


def frontmatter_description(lines):
    """(line number, description) from a `---` frontmatter block, or None."""
    if not lines or lines[0].strip() != "---":
        return None
    for n, line in enumerate(lines[1:], 2):
        if line.strip() == "---":
            return None
        match = re.match(r"description:\s*(.*)$", line)
        if not match or not match.group(1).strip():
            continue
        value = match.group(1).strip()
        if BLOCK_SCALAR_RE.match(value):
            # `description: >-` / `|`: the text is the indented lines below it.
            body = []
            for more in lines[n:]:
                if more.strip() == "---" or (more.strip() and not more[:1].isspace()):
                    break
                body.append(more.strip())
            text = " ".join(b for b in body if b)
            return (n + 1, text) if text else None
        return n, value.strip("\"'")
    return None


def markdown_purpose(lines):
    found = frontmatter_description(lines)
    if found:
        return found
    body, start = lines, 1
    if lines and lines[0].strip() == "---":
        ends = [n for n, line in enumerate(lines[1:], 1) if line.strip() == "---"]
        if ends:
            body, start = lines[ends[0] + 1:], ends[0] + 2
    for n, line in enumerate(body, start):
        text = line.strip().lstrip("#").strip()
        if text:
            return n, text
    return None


def comment_purpose(lines):
    """The first comment after the shebang and blank lines: `# …`, `// …`, a docstring."""
    for n, line in enumerate(lines, 1):
        text = line.strip()
        if not text or (n == 1 and text.startswith("#!")):
            continue
        for lead in ("#", "//", '"""', "'''"):
            if text.startswith(lead):
                text = text[len(lead):].strip().rstrip('"\'').strip()
                return (n, text) if text else None
        return None
    return None


def purpose_of(root, rel):
    full = os.path.join(root, rel)
    real, base = os.path.realpath(full), os.path.realpath(root)
    if os.path.commonpath([real, base]) != base:
        return None  # a link out of the project: listed UNKNOWN, never read into toolbox.md
    text = read_text(full)
    if text is None:
        return None
    lines = text.splitlines()
    if rel.endswith(".md"):
        return markdown_purpose(lines)
    return comment_purpose(lines)


def make_targets(root, rel="Makefile"):
    """[(line, target, purpose or None)]: `t: ## purpose`, else the comment just above."""
    text = read_text(os.path.join(root, rel))
    if text is None:
        return []
    out, above = [], None
    for n, line in enumerate(text.splitlines(), 1):
        if line.startswith("#"):
            above = line.lstrip("#").strip() or None
            continue
        match = MAKE_TARGET_RE.match(line)
        if match and not match.group(1).startswith("."):
            rest = match.group(2)
            purpose = rest.split("##", 1)[1].strip() if "##" in rest else above
            for target in match.group(1).split():
                out.append((n, target, purpose or None))
        if not line.startswith("\t"):
            above = None
    return out


# ---------------------------------------------------------------- inventory

def inventory(root):
    """[{path, kind, line, purpose, name, router}] in table order, then path order."""
    paths = [p for p in walk(root) if not any(under_root(p, r) for r in FOREIGN_ROOTS)]
    items, seen = [], set()
    for row in OWN_INVENTORY:
        pattern = glob_re(row["glob"])
        for rel in paths:
            if rel in seen or not pattern.match(rel):
                continue
            if "/hooks/" in rel and os.path.basename(rel).startswith("."):
                continue
            seen.add(rel)
            if row["kind"] == "make":
                for n, target, purpose in make_targets(root, rel):
                    items.append({"path": rel, "kind": "make", "line": n, "name": target,
                                  "purpose": purpose, "router": None})
                continue
            found = purpose_of(root, rel)
            items.append({"path": rel, "kind": row["kind"], "line": found[0] if found else None,
                          "purpose": found[1] if found else None, "name": command_name(rel, row),
                          "router": row.get("router")})
    return items


def command_name(rel, row):
    """`/name` a skill or command is invoked by: the skill's directory, or the
    command's path under its directory with `/` as `:`."""
    if row.get("router") == "skill":
        return rel.split("/")[-2]
    if row.get("router") == "command":
        base = row["glob"].split("*", 1)[0]
        return rel[len(base):-len(".md")].replace("/", ":")
    return os.path.basename(rel)


def guard_overlap(items):
    """{guard: [hook paths doing its job]} by the hook file name's words."""
    found = {g: [] for g in OWN_GUARDS}
    for item in items:
        if item["kind"] != "hook":
            continue
        words = set(re.split(r"[^a-z0-9]+", os.path.basename(item["path"]).lower()))
        for guard, keys in OWN_GUARDS.items():
            if words & set(keys):
                found[guard].append(item["path"])
    return found


# ------------------------------------------------------------------- verify

def verify_candidates(root):
    """[(command, source)] in table order; the first is the proposal. Nothing is run."""
    out = []
    for row in OWN_VERIFY:
        pattern = row["file"]
        if "*" in pattern:
            regex = glob_re(pattern)
            files = [p for p in walk(root) if regex.match(p)]
        else:
            files = [pattern] if os.path.isfile(os.path.join(root, pattern)) else []
        for rel in files:
            if "make_target" in row:
                targets = {t for _n, t, _p in make_targets(root, rel)}
                names = [t for t in row["make_target"] if t in targets]
            elif "script" in row:
                try:
                    scripts = (json.loads(read_text(os.path.join(root, rel)) or "{}") or {}).get("scripts") or {}
                except ValueError:
                    scripts = {}
                names = [s for s in row["script"] if s in scripts
                         and "no test specified" not in str(scripts[s])]
            elif "stem" in row:
                stem = os.path.basename(rel)[:-len(".sh")]
                names = [stem] if stem in row["stem"] else []
            else:
                names = [""]
            for name in names[:1]:
                command = row["command"].format(name=name)
                if command not in [c for c, _s in out]:
                    out.append((command, "%s%s" % (rel, " %s" % name if name else "")))
    return out


def verify_value(root):
    """None when verification.md is missing or has no verify_command line; else the
    value, '' for the template's comment-only line (sensors.read_commands' rule)."""
    text = read_text(os.path.join(root, VERIFICATION))
    if text is None:
        return None
    match = VERIFY_RE.search(text)
    if not match:
        return None
    value = match.group(1).strip()
    return "" if value.startswith("#") else value


# -------------------------------------------------------------- companions

def claude_home():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")


def codex_home():
    return os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")


def settings_files(root):
    return [os.path.join(claude_home(), "settings.json"),
            os.path.join(root, ".claude", "settings.json"),
            os.path.join(root, ".claude", "settings.local.json")]


# plugin name -> (verdict, why); docs/companions.md carries the same table with the Codex column.
COMPANIONS = {
    "superpowers": ("conflict", "forced skill invocation, plans in docs/superpowers/, merge in "
                                "finishing-a-development-branch"),
    "commit-commands": ("conflict", "commits, pushes and opens the PR itself"),
    "ralph-loop": ("conflict", "its Stop hook fights dialog-gate"),
    "hookify": ("conflict", "blocking rules: a second, weaker rule path beside .ai/policies"),
    "security-guidance": ("with settings", "only with ENABLE_STOP_REVIEW=0 and ENABLE_COMMIT_REVIEW=0"),
    "code-modernization": ("separate checkout", "own state, gates and hooks"),
    "semgrep": ("use", "static security on edit"),
    "sonarqube": ("use", "static security on edit"),
    "php-lsp": ("use", "symbol navigation for Symfony and Sylius"),
    "serena": ("use", "symbol navigation for Symfony and Sylius"),
    "mattpocock-skills": ("use", "diagnosing-bugs"),
    "skill-creator": ("use", "developing riskrails itself; no runtime hooks"),
    "plugin-dev": ("use", "developing riskrails itself; no runtime hooks"),
    "session-report": ("use", "Claude-only HTML view beside /rr-status --cost"),
    "frontend-design": ("use", "UI steps load it; the project's own design system outranks it"),
    "claude-security": ("use", "scan with CLAUDE_SECURITY_SCAN_TIP=off; a low-effort scan is not evidence"),
}
VERDICT_ORDER = ("conflict", "with settings", "separate checkout", "use")
UI_DEPS = ("react", "vue", "next")
AGENT_SDK_DEPS = ("claude-agent-sdk", "@anthropic-ai/claude-agent-sdk")


def read_json(path):
    """(data, None), or (None, reason): a missing or broken file is unknown, never a crash."""
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh), None
    except OSError:
        return None, "%s not readable" % path
    except ValueError:
        return None, "%s is not valid JSON" % path


def claude_companions(root):
    """({name: (state, where)}, [unknown reasons]); state is enabled, installed or off (later files override)."""
    found, unknown, readable = {}, [], 0
    for path in settings_files(root):
        data, why = read_json(path)
        plugins = data.get("enabledPlugins") if isinstance(data, dict) else None
        if why or not isinstance(data, dict):
            if why and os.path.exists(path):
                unknown.append(why)
            continue
        readable += 1
        for key, value in plugins.items() if isinstance(plugins, dict) else ():
            found[key.split("@", 1)[0]] = ("enabled" if value else "off", "%s (%s)" % (path, key))
    path = os.path.join(claude_home(), "plugins", "installed_plugins.json")
    data, why = read_json(path)
    if why:
        if os.path.exists(path):
            unknown.append(why)
    elif isinstance(data, dict):
        readable += 1
        plugins = data.get("plugins")
        for key in plugins if isinstance(plugins, dict) else ():
            name = key.split("@", 1)[0]
            if name not in found:
                found[name] = ("installed", "%s (%s)" % (path, key))
    if not readable and not unknown:
        unknown.append("no readable settings or installed_plugins.json")
    return found, unknown


def codex_companions():
    path = os.path.join(codex_home(), "config.toml")
    try:
        import tomllib
    except ImportError:
        return {}, ["tomllib is not available (Python 3.11+)"]
    try:
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
    except OSError:
        return {}, ["%s not readable" % path]
    except (ValueError, UnicodeDecodeError):
        return {}, ["%s is not valid TOML" % path]
    plugins = data.get("plugins")
    found = {}
    for key, table in plugins.items() if isinstance(plugins, dict) else ():
        enabled = table.get("enabled", True) if isinstance(table, dict) else True
        found[key.split("@", 1)[0]] = ("enabled" if enabled else "off", "%s (%s)" % (path, key))
    return found, []


def project_signals(root):
    """(ui, agent_sdk): read-only, bounded walk of the project."""
    ui = os.path.isdir(os.path.join(root, "assets"))
    sdk = False
    data, why = read_json(os.path.join(root, "package.json"))
    if not why and isinstance(data, dict):
        deps = {}
        for field in ("dependencies", "devDependencies"):
            if isinstance(data.get(field), dict):
                deps.update(data[field])
        ui = ui or any(name in deps for name in UI_DEPS)
        sdk = any(name in deps for name in AGENT_SDK_DEPS)
    if not sdk:
        for name in ("requirements.txt", "pyproject.toml"):
            try:
                with open(os.path.join(root, name), encoding="utf-8") as fh:
                    sdk = sdk or "claude-agent-sdk" in fh.read()
            except (OSError, UnicodeDecodeError):
                pass
    seen = 0
    for base, dirs, files in os.walk(root):
        if ui or seen > 20000:
            break
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        seen += len(files)
        ui = any(f.endswith(".twig") for f in files)
    return ui, sdk


def companion_lines(root):
    """The companion list: conflicts first, a source that cannot be read is unknown."""
    rows, lines = [], []
    for runtime, (found, unknown) in (("claude", claude_companions(root)), ("codex", codex_companions())):
        for reason in unknown:
            lines.append("  %-17s %s — unknown (%s)" % ("unknown", runtime, reason))
        for name, (state, where) in found.items():
            if state == "off" or name not in COMPANIONS:
                continue
            verdict, why = COMPANIONS[name]
            rows.append((VERDICT_ORDER.index(verdict), name, "  %-17s %s — %s %s in %s: %s"
                         % (verdict, name, runtime, state, where, why)))
    ui, sdk = project_signals(root)
    if ui and not any(r[1] == "frontend-design" for r in rows):
        rows.append((len(VERDICT_ORDER), "frontend-design", "  %-17s frontend-design — UI files found: "
                     "load it on UI steps; the project's design system outranks it" % "recommend"))
    if sdk:
        rows.append((len(VERDICT_ORDER), "agent-sdk-dev", "  %-17s agent-sdk-dev — the Agent SDK is a dependency: "
                     "use its checklist" % "recommend"))
    return ["companions: printed, never written — docs/companions.md"] + [r[2] for r in sorted(rows)] + lines


def write(path, text):
    """In place through a symlink, keeping the file's mode and a CRLF file's
    line ends; a failed write leaves no temporary file behind."""
    path = os.path.realpath(path)
    if is_crlf(path):
        text = text.replace("\r\n", "\n").replace("\n", "\r\n")
    tmp = path + ".setup-tmp"
    try:
        with open(tmp, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        if os.path.exists(path):
            shutil.copymode(path, tmp)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


# ------------------------------------------------------------------ options

def sibling(directory, name):
    """A module of this skill or of another, imported once its directory leads sys.path: `python3 -I` puts none
    there, and the module's own imports are by name (memory_export reaches memory_compact that way). Skills are
    installed independently, so a missing module is an ImportError for the caller to answer."""
    if directory not in sys.path:
        sys.path.insert(0, directory)
    sys.dont_write_bytecode = True  # a read-only verb leaves no __pycache__ in the install
    return importlib.import_module(name)


def digest(data):
    """sha256 with LF line ends, as update.py's History.shipped reads a file a CRLF checkout changed."""
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def in_git_tree(root):
    try:
        done = subprocess.run(["git", "-C", root, "rev-parse", "--is-inside-work-tree"],
                              capture_output=True, text=True, check=False)
    except OSError:  # no git binary
        return False
    return done.returncode == 0 and done.stdout.strip() == "true"


def dialog_on(root):
    """state.py's own answer (`consent --json`): the project's dialog.json on, the runtime's dialog tool verified and
    a session id in this environment. False without dialog.json and when state.py cannot answer."""
    if not os.path.isfile(os.path.join(root, ".ai", "policies", "dialog.json")):
        return False
    try:
        done = subprocess.run([sys.executable, "-I", "-B", os.path.join(AI_TASK, "state.py"), "--root", root,
                               "consent", "--json"], capture_output=True, text=True, check=False)
        data = json.loads(done.stdout) if done.returncode == 0 else None
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and data.get("dialog") is True


def author_source(cfg):
    """Where `cfg.author` comes from, in the order memory_config.MemoryConfig.author tries them."""
    if cfg.local.get("author"):
        return "local config"
    return next(("$" + name for name in ("USER", "USERNAME") if os.environ.get(name)), "default")


def fts5():
    """FTS5 in this Python's sqlite3, by memory_store's own probe (AI_MEMORY_NO_FTS=1 turns it off);
    False without the sqlite3 module."""
    try:
        return sibling(AI_TASK, "memory_store").fts5_available()
    except ImportError:
        return False


def storage_mode(root):
    """rr_store.mode(root), or None when rr_store is not installed beside state.py (skills are installed independently)."""
    try:
        return sibling(AI_TASK, "rr_store").mode(root)
    except ImportError:
        return None


def memory_option(root, git):
    """Packages-mode project memory: set once memory.json exists, its mode being `current`. `author` is what
    `memory enable` writes without --author (the local config, else $USER): memory_config's own answer, never git's."""
    def unavailable(why):
        return {"key": "memory", "state": "unavailable", "why": why}
    if not git:
        return unavailable("not a git work tree")
    found = storage_mode(root)
    if found and found["store"] == "db":
        return unavailable("storage mode %s: the compact record lives in the database and close writes it" % found["mode"])
    try:
        memory_config = sibling(AI_TASK, "memory_config")
        memory_io = sibling(AI_TASK, "memory_io")
    except ImportError as exc:
        return unavailable("the memory modules are not installed beside state.py (%s)" % exc)
    try:
        cfg = memory_config.load_config(root)
    except memory_io.MemoryError_ as exc:
        return unavailable(str(exc))
    return {"key": "memory", "state": "set" if cfg.present else "unset", "current": cfg.mode if cfg.present else None,
            "author": cfg.author, "author_from": author_source(cfg),
            "period": None if cfg.present else memory_config.DEFAULTS["period"], "fts5": fts5()}


def runtime_option(root):
    """`declared`: the runtimes the repository already names, by the signals scaffold_ai.runtimes() reads.
    `auto`: what `--runtime auto` would scaffold now, as that function resolves it, in the spelling --runtime takes."""
    declared = [name for name, (instruction, directory) in RUNTIME_SIGNALS.items()
                if (instruction and os.path.exists(os.path.join(root, instruction)))
                or os.path.isdir(os.path.join(root, directory))]
    scaffold = sibling(HERE, "scaffold_ai")
    chosen = scaffold.runtimes("auto", root)
    return {"key": "runtime", "state": "set" if declared else "unset", "declared": declared,
            "auto": ",".join(name for name in scaffold.RUNTIMES if name in chosen)}


def project_shipped(name, data):
    """The same LF-normalized comparison as update. Missing history never discards user text."""
    template = read_bytes(PROJECT_TEMPLATES / name)
    if template is not None and digest(data) == digest(template):
        return True
    try:
        versions = json.loads(read_text(HISTORY_INDEX) or "{}")["ai-init/.ai/project/" + name]
        return isinstance(versions, list) and digest(data) in versions
    except (ValueError, KeyError, TypeError):
        return False


def surveyed(root):
    """Prefer the current sentinel even when a legacy file remains after migration."""
    for name in ("context.md", "overview.md"):
        mine = read_bytes(Path(root, ".ai", "project", name))
        if mine is not None:
            return not project_shipped(name, mine)
    return False


def store_stamp(paths):
    """Detect writes, checkpoints and WAL rotation while copying a live database."""
    stamp = {}
    for path in paths:
        no_links(path)
        try:
            info = path.stat()
        except FileNotFoundError:
            continue
        stamp[path] = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    return stamp


def migration_state(store, root):
    """Even a read-only WAL connection can write sidecars. Open a private snapshot with its committed WAL."""
    source = Path(store.db_path(root))
    paths = (source, Path(str(source) + "-wal"))
    before = store_stamp(paths)
    with tempfile.TemporaryDirectory() as scratch:
        folder = Path(store.db_path(scratch)).parent
        folder.mkdir(parents=True)
        for path in before:
            shutil.copyfile(path, folder / path.name)
        if source not in before or store_stamp(paths) != before:
            raise ValueError("the project database changed during inspection; retry when it is idle")
        with store.exit_on_failure(), contextlib.closing(store.connect(scratch, "hook-read")) as con:
            return json.loads(store.hot_get(con, "state") or b"{}")


def check_idle(root):
    """Read the same slots as task.in_flight without creating a database during preview."""
    store = sibling(AI_TASK, "rr_store")
    path = Path(root, store.STATE_REL)
    if path.exists():
        state = json.loads(path.read_bytes())
    elif store.has_db(root):
        state = migration_state(store, root)
    else:
        return
    if not isinstance(state, dict):
        raise ValueError("invalid task state; inspect the project record before retrying")
    if state.get("task_id") and state.get("current_stage") != "done":
        die("TASK_IN_FLIGHT: finish or abandon task %s before consolidating" % state["task_id"], 3)


def no_links(*paths):
    for path in paths:
        if path.is_symlink():
            raise ValueError("symlink at %s; replace it with a real file or directory first" % path)


def migration_read(path):
    no_links(path)
    if not path.is_file():
        raise ValueError("expected a regular file at %s; restore it before retrying" % path)
    return path.read_bytes()


def hold_target(path, held, expected):
    """Keep the inode that was actually displaced, including an editor save racing the rename."""
    no_links(held)
    if path.exists():
        if held.exists() or migration_read(path) != expected:
            raise ValueError("TARGET_EXISTS: inspect %s and move any saved %s aside before --resume" % (path, held))
        os.replace(path, held)
        sync_directory(held.parent)
        sync_directory(path.parent)
    # A crash after the rename leaves the original here and the target name free.
    if migration_read(held) != expected:
        try:
            os.link(held, path)
        except FileExistsError:
            pass  # Another save took the name. Both versions must survive.
        raise ValueError("TARGET_EXISTS: edit saved at %s; move it aside and restore %s before --resume" % (held, path))


def migration_write(path, data, *, held=None, expected=None):
    """No newline conversion. Persist bytes before publishing each file and then its directory entry."""
    no_links(path)
    tmp = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with tmp:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        if path.name == "manifest.json":
            os.replace(tmp.name, path)
        else:
            if expected is not None:
                hold_target(path, held, expected)
            # link publishes complete bytes and fails atomically if another writer created this name.
            try:
                os.link(tmp.name, path)
            except FileExistsError as exc:
                raise ValueError("TARGET_EXISTS: %s appeared during publication; inspect it before --resume" % path) from exc
    finally:
        Path(tmp.name).unlink(missing_ok=True)
    sync_directory(path.parent)


def sync_directory(path):
    if os.name == "posix":
        directory = os.open(path, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)


def save_phase(backup, manifest, phase):
    manifest["phase"] = phase
    migration_write(backup / "manifest.json", (json.dumps(manifest, indent=2) + "\n").encode())


def publish_backup(backups, manifest):
    """Only expose project-<ts> when it has a valid recovery record. No source copy starts before then."""
    backups.mkdir(parents=True, exist_ok=True)
    backup = backups / ("project-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ"))
    if os.path.lexists(backup):
        raise ValueError("backup already exists at %s; retry with a fresh timestamp" % backup)
    staging = Path(tempfile.mkdtemp(prefix=".starting-", dir=backups))
    save_phase(staging, manifest, "backing_up")
    staging.rename(backup)
    sync_directory(backups)
    return backup


def pending_backup(backups):
    if not backups.exists():
        return None
    pending = []
    for folder in backups.glob("project-*"):
        record = folder / "manifest.json"
        no_links(folder, record)
        if not record.exists():  # interrupted before the first atomic publish, no copy started
            continue
        manifest = json.loads(migration_read(record))
        if not isinstance(manifest, dict) or manifest.get("schema") != 1:
            raise ValueError("unknown manifest %s; inspect its schema" % record)
        if manifest.get("phase") != "done":
            pending.append((folder, manifest))
    if len(pending) > 1:
        raise ValueError("multiple unfinished project backups in %s; inspect them before retrying" % backups)
    return pending[0] if pending else None


def plan_consolidation(project, confirmed):
    files = {}
    for name, target in DESTINATIONS.items():
        path = project / name
        if path.exists():
            body = migration_read(path)
            edited = not project_shipped(name, body)
            files[name] = {"sha256": hashlib.sha256(body).hexdigest(), "edited": edited, "target": target}
            if name != target:
                print("%s -> %s" % (name, target) if edited else "omit shipped copy: %s" % name)
            elif edited:
                print("replace? %s (back up first)" % name)
    # Freeze empty templates too: a newer install between apply and resume must not change the result.
    empty = {name: (PROJECT_TEMPLATES / name).read_bytes().decode() for name, sources in PROJECT_GROUPS.items()
             if not any(n in files and files[n]["edited"] for n in sources)}
    return {"schema": 1, "created_at": datetime.now(timezone.utc).isoformat(),
            "phase": "backing_up", "files": files, "confirmation": confirmed, "empty": empty}


def verify_manifest(manifest):
    files = manifest.get("files")
    if (manifest.get("phase") not in ("backing_up", "backed_up", "written")
            or not isinstance(files, dict) or not (files.keys() - PROJECT_GROUPS.keys())):
        raise ValueError("incomplete migration record; inspect manifest.json before retrying")
    for name, info in files.items():
        if (name not in DESTINATIONS or not isinstance(info, dict) or info.get("target") != DESTINATIONS[name]
                or not isinstance(info.get("edited"), bool)
                or not re.fullmatch("[0-9a-f]{64}", str(info.get("sha256")))):
            raise ValueError("invalid entry %r; check manifest.json before retrying" % name)
        if name in PROJECT_GROUPS and info["edited"] and not manifest.get("confirmation"):
            raise ValueError("TARGET_EXISTS: %s needs --apply --confirm-replace NAME from a human terminal" % name)


def verified_copies(project, backup, manifest):
    copies = {}
    for name, info in manifest["files"].items():
        path = backup / name
        no_links(path)
        if not path.exists() and manifest["phase"] == "backing_up":
            data = migration_read(project / name)
            if hashlib.sha256(data).hexdigest() != info["sha256"]:
                raise ValueError("changed before backup: %s; restore the original before --resume" % name)
            migration_write(path, data)
        copies[name] = migration_read(path)
        if hashlib.sha256(copies[name]).hexdigest() != info["sha256"]:
            raise ValueError("backup checksum mismatch at %s; restore the copy before --resume" % path)
        if name in PROJECT_GROUPS and info["edited"]:
            print("merge your previous text by hand from %s" % path)
    return copies


def compose_project(target, manifest, copies):
    files = manifest["files"]
    sections = []
    for name in PROJECT_GROUPS[target]:
        if name in files and files[name]["edited"]:
            title = name[:-3].replace("-", " ").title()
            sections.append(b"## " + title.encode() + b"\n\n" + copies[name] + b"\n")
    if not sections:
        empty = manifest.get("empty", {})
        if not isinstance(empty, dict) or not isinstance(empty.get(target, ""), str):
            raise ValueError("invalid template record for %s; check manifest.json" % target)
        if target in empty:
            return empty[target].encode()
        return (PROJECT_TEMPLATES / target).read_bytes()
    return b"# Project " + target[:-3].encode() + b"\n\n" + b"\n".join(sections)


def finish_consolidation(project, backup, manifest):
    verify_manifest(manifest)
    copies = verified_copies(project, backup, manifest)
    if manifest["phase"] == "backing_up":
        save_phase(backup, manifest, "backed_up")
    files = manifest["files"]
    outputs = {name: compose_project(name, manifest, copies) for name in PROJECT_GROUPS}
    for name, body in outputs.items():
        path = project / name
        no_links(path)
        current = migration_read(path) if path.exists() else None
        if current == body:  # already installed before an interruption
            continue
        held = backup / ("held-" + name)
        expected = copies.get(name)
        interrupted = current is None and expected is not None and held.exists()
        if manifest["phase"] == "written" or (current != expected and not interrupted):
            raise ValueError("TARGET_EXISTS: %s changed; restore the expected target before --resume" % path)
        migration_write(path, body, held=held, expected=expected)
    if manifest["phase"] != "written":
        save_phase(backup, manifest, "written")
    for name, body in outputs.items():
        if migration_read(project / name) != body:
            raise ValueError("%s changed after writing; restore the expected target before --resume" % name)
    for name in files.keys() - PROJECT_GROUPS.keys():
        path = project / name
        no_links(path)
        if not path.exists():
            continue
        if migration_read(backup / name) != copies[name] or migration_read(path) != copies[name]:
            print("kept changed file %s; compare with %s" % (path, backup / name))
            continue
        path.unlink()
    sync_directory(project)
    save_phase(backup, manifest, "done")
    print("consolidated; backups in %s" % backup)


def cmd_consolidate(root, args, confirmed):
    project = Path(root, ".ai", "project")
    backups = project.parent / "local" / "backup"
    no_links(project.parent, project, backups.parent, backups)
    check_idle(root)
    if project.exists():
        no_links(*project.rglob("*"))
    pending = pending_backup(backups)
    if pending:
        if not args.resume:
            die("PARTIAL_CONSOLIDATION: %s is incomplete; run consolidate --resume" % pending[0], 3)
        finish_consolidation(project, *pending)
    elif not any((project / n).exists() for n in DESTINATIONS if n not in PROJECT_GROUPS):
        print("already consolidated; nothing to do")
    elif args.resume:
        die("no pending backup to resume; legacy files remain. Preview with consolidate, then use --apply", 3)
    else:
        manifest = plan_consolidation(project, confirmed)
        if args.apply:
            verify_manifest(manifest)
            backup = publish_backup(backups, manifest)
            finish_consolidation(project, backup, manifest)
        else:
            print("preview only; run consolidate --apply to write both targets after backup")
    return 0


@contextlib.contextmanager
def migration_lock(root):
    """Serialize writers from layout discovery through the final phase without creating lock files."""
    import fcntl  # pylint: disable=import-outside-toplevel  # only this verb needs directory locking
    directory = os.open(root, os.O_RDONLY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX)
        yield
    finally:
        os.close(directory)


def consolidate_args(root, args, parser):
    confirmed = None
    try:
        if args.confirm_replace is not None:
            gate = sibling(os.path.join(SKILLS, "project-update"), "rr_update.gate")
            if not args.apply or args.resume or not args.confirm_replace.strip() or gate.placeholder_name(args.confirm_replace):
                parser.error("--confirm-replace requires --apply and the confirming human's name")
            passed, via, why = gate.human_gate()
            if not passed:
                return gate.refuse("--confirm-replace is typed by a human, and %s" % why,
                                   "run the command in a terminal outside the agent")
            confirmed = {"name": args.confirm_replace, "via": via}
        with migration_lock(root) if args.apply or args.resume else contextlib.nullcontext():
            return cmd_consolidate(root, args, confirmed)
    except (OSError, ValueError, ImportError) as exc:
        return die("cannot consolidate: %s; inspect the project and any pending backup before retrying" % exc, 3)


def verify_option(root):
    """Set by check's own rule (a value that is not `none`); else the proposal `survey` makes, and the others."""
    current = verify_value(root)
    if current and current.lower() != "none":
        return {"key": "verify", "state": "set", "current": current}
    found = [{"command": command, "from": source} for command, source in verify_candidates(root)]
    return {"key": "verify", "state": "unset", "proposal": found[0] if found else None, "also": found[1:]}


def tree_files(path):
    """(files, bytes) under `path`; (0, 0) when it is not there."""
    count = size = 0
    for base, _dirs, names in os.walk(path):
        for name in names:
            try:
                size += os.path.getsize(os.path.join(base, name))
                count += 1
            except OSError:
                pass
    return count, size


def storage_move(root):
    """What a switch would carry, counted from the files in place: {tasks, logs, bytes} of .ai/reports/ and
    .ai/state/logs/ (zero in a database mode, whose record is not files)."""
    try:
        tasks = sum(1 for name in os.listdir(os.path.join(root, ".ai", "reports"))
                    if os.path.isdir(os.path.join(root, ".ai", "reports", name)))
    except OSError:
        tasks = 0
    logs, log_bytes = tree_files(os.path.join(root, ".ai", "state", "logs"))
    _files, report_bytes = tree_files(os.path.join(root, ".ai", "reports"))
    return {"tasks": tasks, "logs": logs, "bytes": log_bytes + report_bytes}


def sqlite_in_hooks():
    """True when `python3 -I -S -c 'import sqlite3'` works: the hooks run that way, and the database modes need it."""
    try:
        return subprocess.run([sys.executable, "-I", "-S", "-c", "import sqlite3"], capture_output=True, check=False,
                              timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def wal_usable(root):
    """False on a file system SQLite's WAL journal is unsafe on (network mounts, a Windows drive): the list and the
    test of rr_state/storage_cmd.py wal_problem, read from /proc/mounts."""
    real, best, kind = os.path.realpath(root), "", None
    try:
        with open("/proc/mounts", encoding="utf-8", errors="replace") as fh:
            for line in fh.read().splitlines():
                parts = line.split()
                mount = parts[1].replace("\\040", " ") if len(parts) >= 3 else None
                if mount and (real == mount or real.startswith(mount.rstrip("/") + "/")) and len(mount) >= len(best):
                    best, kind = mount, parts[2]
    except OSError:
        pass
    return not (kind in ("nfs", "nfs4", "cifs", "smb3", "smbfs", "9p", "drvfs", "vboxsf")
                or re.match(r"^/mnt/[a-z](/|$)", real))


def storage_option(root):
    """Where the project's task record is kept (docs/sdlc/specs/storage-modes.md, Setup option): `state` is `set` once
    .ai/policies/storage.json names a mode, `current` that mode (`default` before: today's behaviour). Never in
    `ask`: it has its own rounds (`options --open --storage`, then `--share`), because a setup dialog holds four
    decisions. `remote_configured` says where a DSN would come from, never what it is: the file is only stat'ed."""
    found = storage_mode(root)
    if found is None:
        return {"key": "storage", "state": "unavailable", "why": "rr_store is not installed beside state.py"}
    remote = bool(os.environ.get("RISKRAILS_DB_URL", "").strip()) or \
        os.path.isfile(os.path.join(root, ".ai", "local", "storage.json"))
    return {"key": "storage", "state": "set" if found["explicit"] else "unset", "current": found["mode"],
            "explicit": found["explicit"], "move": storage_move(root), "sqlite_hooks": sqlite_in_hooks(),
            "wal": wal_usable(root), "remote_configured": remote}


def policy_module():
    """rr_state.policy of this install (the workers.json reader), or ImportError: skills are installed independently."""
    return sibling(AI_TASK, "rr_state.policy")


def plan_workers_level():
    """(level, plan) from this runtime's <home>/riskrails/profile.json as the installer wrote it: its `workers.level`
    (low|medium|xhigh|max|off) and its `plan`; None for what is not there."""
    runtime = os.environ.get("AI_RUNTIME")
    runtime = runtime if runtime in ("claude", "codex") else ("codex" if "/.codex/" in HERE else "claude")
    data, _why = read_json(os.path.join(codex_home() if runtime == "codex" else claude_home(), "riskrails", "profile.json"))
    data = data if isinstance(data, dict) else {}
    workers = data.get("workers") if isinstance(data.get("workers"), dict) else {}
    return (workers.get("level") if isinstance(workers.get("level"), str) else None,
            data.get("plan") if isinstance(data.get("plan"), str) else None)


def workers_option(root):
    """The project's workers defaults (PLW-R1, R2). `keys` holds each of workers, research, simplify and workers_level
    as {state, current}: `set` when .ai/policies/workers.json holds a valid value for it (a null workers_level is
    unset), `unavailable` where the plan has no workers (level `off`, Codex free): only simplify is then asked.
    `plan_level` is the profile's level, the recommendation for workers_level while none is set."""
    try:
        settings, warnings = policy_module().read_workers(root)
    except ImportError as exc:
        return {"key": "workers", "state": "unavailable", "why": "rr_state is not installed beside state.py (%s)" % exc}
    raw, _why = read_json(os.path.join(root, WORKERS_FILE))
    raw = raw if isinstance(raw, dict) else {}
    level, plan = plan_workers_level()
    keys = {}
    for key in WORKERS_ASKED:
        if level == "off" and key != "simplify":
            state = "unavailable"
        else:
            state = "set" if raw.get(key) is not None and raw[key] == settings[key] else "unset"
        keys[key] = {"state": state, "current": settings[key]}
    return {"key": "workers", "state": "unset" if any(k["state"] == "unset" for k in keys.values()) else "set",
            "keys": keys, "plan_level": level, "plan": plan, "warnings": warnings}


def workers_asked(option, show_all, skip):
    """The workers keys round W asks, in order: the unset ones, or every available one with --all."""
    if "workers" in skip or option["state"] == "unavailable":
        return []
    return [key for key in WORKERS_ASKED if option["keys"][key]["state"] == "unset"
            or (show_all and option["keys"][key]["state"] == "set")]


def option_facts(root, show_all=False, skip=()):
    """What each of the four setup options is now, read-only (spec interactive-setup-options R9, R16). `ask` lists
    the unset ones in the order memory, runtime, survey, verify; `show_all` lists every one not unavailable; `skip`
    leaves keys out of it that the caller has answered another way (/rr-setup --survey). The facts of a skipped
    option stay as computed: they are still true, and only what is asked changes. The storage and workers options
    are never in `ask`: they are rounds of their own (`workers_ask` lists the keys round W asks)."""
    git = in_git_tree(root)
    options = [memory_option(root, git), runtime_option(root),
               {"key": "survey", "state": "set" if surveyed(root) else "unset"}, verify_option(root)]
    ask = [o["key"] for o in options if o["key"] not in skip
           and (o["state"] == "unset" or (show_all and o["state"] == "set"))]
    workers = workers_option(root)
    return {"schema": 1, "root": root, "git": git, "dialog": dialog_on(root), "ask": ask,
            "workers_ask": workers_asked(workers, show_all, skip), "options": options + [storage_option(root), workers]}


# ------------------------------------------------------------ options --open

def state_label(root, *words):
    """The command that runs this install's state.py with `words` on this project, absolute and quoted as
    rr_state.labels.state_label writes it: a pick and the call the agent makes are then one string. A copy, not an
    import: rr_state.fs.ENTRY is only set by state.py's own entry."""
    return "python3 %s %s" % (shlex.quote(STATE_PY), shlex.join(["--root", root, *words]))


def choice_option(label, value):
    return {"kind": "choice", "label": label, "value": value}


def command_option(label, description):
    return {"kind": "command", "label": label, "description": description}


def shown(text):
    """`text` inside backticks, as a label shows a command, or None when the opener would refuse it: a backtick of its
    own ends the span early, and a choice value is at most 200 printable characters (dialog_cmd.SETUP_VALUE_MAX), so
    that "Use `…`" stays inside the labels' 400."""
    return "`%s`" % text if text and "`" not in text and len(text) <= 200 and text.isprintable() else None


def decision(key, question, options):
    return {"key": key, "header": key.capitalize(), "question": question, "options": options}


def memory_decision(option, root, name):
    """Memory is asked first, so that its pick is the earliest the gate passes (spec B3). Its commands are `memory
    enable` of this install's state.py: --period only while memory.json is absent (`period` is then set), never
    --author, because enable writes the author the question names (D1): the local config's, else $USER's."""
    period = ["--period", option["period"]] if option["period"] else []
    who = "Author %s (from %s)" % (option["author"], option["author_from"])
    if option["state"] == "set":
        first = choice_option("Keep — %s mode" % option["current"], "keep")
        question = ("Project memory for %s is in %s mode: off keeps closed tasks only in .ai/reports/. packages also writes "
                    "one compact file per developer per period under .ai/memory/; both stay local (git-ignored) unless you "
                    "run 'state.py memory enable --share git' in your own terminal. %s. Keep it, or run memory enable?" % (name, option["current"], who))
    else:
        first = choice_option("Off — keep files mode", "off")
        question = ("Project memory for %s: off keeps closed tasks only in .ai/reports/. packages also writes one compact "
                    "file per developer per %s under .ai/memory/; both stay local (git-ignored) unless you run "
                    "'state.py memory enable --share git' in your own terminal. %s, period %s. Turn it on?" % (name, option["period"], who, option["period"]))
    return decision("memory", question, [
        first,
        command_option(state_label(root, "memory", "enable", *period),
                       "packages; local, git-ignored record under .ai/memory/"),
        command_option(state_label(root, "memory", "enable", *period, "--index", "sqlite"),
                       "plus a local, git-ignored SQLite index; FTS5 %s — without it search scans: same results, slower"
                       % ("yes" if option["fts5"] else "no"))])


def runtime_decision(option, name):
    """No "Not now": the four runtimes use all the options a question has. `auto` names what it resolves to: the
    runtime this copy is installed for while the repository declares none, else what it declares."""
    auto = "Auto — what the repository declares"
    auto += " (%s)" % option["auto"] if option["declared"] else ", else %s" % option["auto"]
    return decision("runtime", "Which agent runtimes work on %s? The scaffold adds their instruction files and directories "
                               "and never removes one." % name,
                    [choice_option(auto, "auto"), choice_option("Claude Code only", "claude"),
                     choice_option("Codex only", "codex"), choice_option("Claude Code and Codex", "both")])


def survey_decision(option, name):
    options = [choice_option("Light — your 10-minute brain dump + 2 discovery agents", "light"),
               choice_option("Full — inventory + 6 discovery agents", "full")]
    if option["state"] == "set":
        options.append(choice_option("Keep the current survey", "keep"))
    return decision("survey", "How deep should the first survey of %s go?" % name, options)


def verify_decision(option):
    """Unset: not now, the proposal, at most one other candidate, or typed in chat (a free-text answer is a decline,
    so a command of the human's own is typed after the dialog: spec A3). A command the opener would refuse is not
    offered. Set (--all): keep it, or edit it by hand — verify_command is the human's once written."""
    intro = "verify_command — the fast suite every task runs, e2e excluded."
    if option["state"] == "set":
        current = shown(option["current"])
        return decision("verify", "%s Current: %s." % (intro, current or "set in .ai/policies/verification.md"),
                        [choice_option("Keep %s" % current if current else "Keep the current command", "keep"),
                         choice_option("Change — I edit it myself", "edit")])
    proposal = [option["proposal"]] if option["proposal"] and shown(option["proposal"]["command"]) else []
    also = [c for c in option["also"] if shown(c["command"])][:1]
    found = proposal + also
    options = [choice_option("Not now — ask me in chat", "")]
    options += [choice_option("Use %s" % shown(c["command"]), c["command"]) for c in found]
    options.append(choice_option("Another — I type it in chat", "other"))
    proposed = ("Proposed: %s (from %s)." % (shown(found[0]["command"]), found[0]["from"]) if found
                else "No proposal: nothing found in the project's files.")
    return decision("verify", "%s %s" % (intro, proposed), options)


MODE_NAMES = {"default": "Files, local (today's default)", "files-local": "Files, local",
              "files-shared-light": "Knowledge through git (1.2)", "files-shared-full": "Everything through git (1.3)",
              "db-local": "Database, local", "db-shared": "Everything through a shared PostgreSQL (3)"}
# What each mode does, in the words the dialog's description shows; read by the human who picks and by the model.
MODE_WHY = {
    "files-local": "files; the record, the task reports and the questions stay local, git-ignored",
    "db-local": "one local SQLite file under .ai/local/, git-ignored; the originals move into .ai/local/backup/",
    "files-shared-light": "files; closed tasks' knowledge and the topic questions go through git",
    "files-shared-full": "files; the whole record, .ai/memory/ and .ai/reports/, goes through git",
    "db-shared": "a shared PostgreSQL: set RISKRAILS_DB_URL or .ai/local/storage.json in your own shell first, "
                 "this dialog never asks for it",
}


def storage_command(root, target):
    return command_option(state_label(root, "storage", "migrate", "--to", target, "--apply"), MODE_WHY[target])


def storage_decision(option, root, name):
    """Round S, asked before the options call: it keeps the current mode, or switches to a local one, or goes on to
    round S2 (`share`). Each switch is `storage migrate --to <mode> --apply`, which backs up the originals and never
    deletes one. The current mode's own entry is left out. Unset (the default) and files-local read alike."""
    current = option["current"]
    keep = "Files, local — today's default (keep)" if current == "default" else \
        "Files, local — current (keep)" if current == "files-local" else "Keep — %s" % MODE_NAMES[current]
    options = [choice_option(keep, "keep")]
    options += [storage_command(root, target) for target in ("files-local", "db-local") if target != current
                and not (target == "files-local" and current == "default")]
    options.append(choice_option("Shared with the team ▸", "share"))
    question = ("Where should %s keep its task record, and what of it does git see? Now: %s. Switch where the record is kept: "
                "a switch moves the originals into .ai/local/backup/ and deletes nothing. Keep it, or switch?"
                % (name, MODE_NAMES[current]))
    return decision("storage", question, options)


def share_decision(option, root, name):
    """Round S2, opened only after `SETUP_PICK storage=share`: every sharing mode sits behind this second, deliberate pick."""
    current = option["current"]
    options = [storage_command(root, target) for target in ("files-shared-light", "files-shared-full", "db-shared")
               if target != current]
    options.append(choice_option("Back — keep %s" % MODE_NAMES[current], "keep"))
    question = ("Share %s's task record with the team? This is a deliberate switch: the picked mode puts what it names "
                "where git, or a shared PostgreSQL, carries it to everyone with access. Now: %s."
                % (name, MODE_NAMES[current]))
    return {"key": "share", "header": "Share", "question": question, "options": options}


WORKERS_NAME = {"ask": "Ask at each task", "on": "On", "off": "Off"}
WORKERS_PLAIN = {"ask": "ask at each task", "on": "on", "off": "off"}
WORKERS_LEVEL_LABEL = {"low": "Low — 2 at once", "medium": "Medium — 4 at once", "xhigh": "Xhigh — 6 at once",
                       "max": "Max — the runtime's own limit"}


def workers_level_choice(level, recommended):
    return choice_option(WORKERS_LEVEL_LABEL[level] + (" (recommended)" if level == recommended else ""), level)


def workers_decision(key, option, name):
    """One decision of round W. workers: single session / workers / ask (stored off / on / ask); research and simplify:
    ask / on / off; each with `keep` while a value is set. workers_level is exactly four options, never a keep: the
    current value, else the plan profile's level, else medium, is the one marked recommended (D22). No option is a
    command: the picks are applied by the skill with `setup.py workers --set` (R2, D9, D14)."""
    item = option["keys"][key]
    now = item["current"]
    if key == "workers_level":
        levels = policy_module().WORKERS_LEVELS
        recommended = now if item["state"] == "set" else option["plan_level"] if option["plan_level"] in levels else "medium"
        why = ("your current value" if item["state"] == "set" else "the plan's level" if recommended == option["plan_level"]
               else "the default")
        asked = decision(key, "How many workers may %s run at once? Low 2, medium 4, xhigh 6, max the runtime's own "
                              "limit; the runtime's limit applies to every level. Recommended: %s (%s)."
                         % (name, recommended, why), [workers_level_choice(level, recommended) for level in levels])
        asked["header"] = "Level"
        return asked
    if key == "workers":
        options = [choice_option("Ask at each task", "ask"), choice_option("Workers — on for every task", "workers"),
                   choice_option("Single session — no workers", "session")]
        now_word = {"off": "single session", "on": "workers", "ask": "ask at each task"}[now]
        keep = "Keep — %s" % now_word
        question = ("Parallel workers for %s: run every task in a single session, with workers, or ask at each task's "
                    "first stage? Now: %s." % (name, now_word))
    else:
        options = [choice_option(WORKERS_NAME[word], word) for word in ("ask", "on", "off")]
        keep = "Keep — %s" % WORKERS_PLAIN[now]
        question = ("%s with workers for %s: on, off, or ask at each task? Now: %s."
                    % (key.capitalize(), name, WORKERS_PLAIN[now]))
    if item["state"] == "set":
        options.append(choice_option(keep, "keep"))
    return decision(key, question, options)


def decision_for(option, root, name):
    if option["key"] == "memory":
        return memory_decision(option, root, name)
    if option["key"] == "runtime":
        return runtime_decision(option, name)
    if option["key"] == "survey":
        return survey_decision(option, name)
    return verify_decision(option)


def ai_unattended():
    """AI_UNATTENDED is set when it is non-empty and not 0, false or no (case
    and blanks ignored): one rule in every reader (risk 0587). A copy, because
    this skill installs apart from the others; tests/test_unattended_parity.py
    keeps the copies equal."""
    return os.environ.get("AI_UNATTENDED", "").strip().lower() not in ("", "0", "false", "no")


def dialog_off_why(root):
    """Why state.py's switch is off here, as the first cause found in the order it tests them: the project's
    dialog.json, an unattended run or session, then the two it cannot be told apart by from here (the runtime's dialog
    tool the installer verified, a session id)."""
    try:
        with open(os.path.join(root, ".ai", "policies", "dialog.json"), encoding="utf-8") as fh:
            enabled = (json.load(fh) or {}).get("enabled") is True
    except (OSError, ValueError, AttributeError):
        enabled = False
    if not enabled:
        return "no enabled .ai/policies/dialog.json"
    if ai_unattended():
        return "AI_UNATTENDED is set (an unattended run)"
    if os.environ.get("CLAUDE_CODE_SESSION_ATTENDED") == "0":
        return "CLAUDE_CODE_SESSION_ATTENDED=0 (an unattended session)"
    return "the runtime's dialog tool is not verified (riskrails/profile.json dialog.tool) or this session has no id"


def open_dialog(root, decisions):
    """The decisions piped to this install's state.py, which opens all of them or none. Returns (exit code, None) once
    it answered: 0 with OPTIONS_DIALOG and its two lines unchanged, 6 with its refusal passed through (the skill
    settles what is open first, or falls back); (None, why) when it found the dialog off after all, for the fallback."""
    spec = json.dumps({"schema": 1, "decisions": decisions})           # ASCII only: no locale decides how it is read
    try:
        done = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", STATE_PY, "--root", root, "decision", "open",
                               "--kind", "setup", "--spec", "-"],
                              input=spec, capture_output=True, encoding="utf-8", errors="replace", check=False)
    except OSError as exc:
        sys.stderr.write("setup.py: cannot run %s (%s)\n" % (STATE_PY, exc))
        return 6, None
    if done.returncode == 1:              # its die() default: the dialog off after all, or a decision.json it cannot read
        last = ([line for line in done.stderr.splitlines() if line.strip()] or ["no message"])[-1]
        text = " ".join(last.replace(root + os.sep, "").replace("state.py: ", "", 1).split())
        return None, "state.py could not open the dialog: %s" % (text if len(text) <= 200 else text[:199] + "…")
    if done.returncode != 0:
        sys.stderr.write(done.stderr or "setup.py: state.py exited %d without a message\n" % done.returncode)
        return 6, None
    ids = PENDING_RE.match(done.stdout.split("\n", 1)[0])
    if not ids:
        sys.stderr.write("setup.py: state.py answered with no DIALOG_PENDING line; 'state.py decision show' lists "
                         "what it opened\n")
        return 6, None
    sys.stderr.write(done.stderr)
    print("OPTIONS_DIALOG %s" % ids.group(1))
    sys.stdout.write(done.stdout)
    return 0, None


def fallback_lines(root, why, decisions):
    """The questions as numbered prose, in the dialog's words (a command is its arguments after the project's root, and
    its description), then, when memory is asked, the command the human runs: nothing is enabled from here, and
    nothing is written."""
    prefix = state_label(root) + " "
    lines = ["OPTIONS_FALLBACK %s" % why]
    for number, item in enumerate(decisions, 1):
        lines.append("%d. %s: %s" % (number, item["header"], item["question"]))
        lines += ["   %s) %s" % (letter, o["label"] if o["kind"] == "choice"
                                  else "%s — %s" % (o["label"][len(prefix):], o["description"]))
                  for letter, o in zip("abcd", item["options"])]
    memory = next((d for d in decisions if d["key"] == "memory"), None)
    if memory:
        enable = next(o["label"] for o in memory["options"] if o["kind"] == "command")
        lines.append("memory is the human's, in their own terminal: %s [--index sqlite]" % enable)
    for item in decisions:
        if item["key"] in ("storage", "share"):       # no dialog: the human runs the switch they chose, nothing runs from here
            lines += ["storage is switched from the human's own terminal when there is no dialog: %s" % o["label"]
                      for o in item["options"] if o["kind"] == "command"]
    return lines


# ----------------------------------------------------------------- commands

def cmd_survey(root):
    items = inventory(root)
    print("toolbox: %d item(s)" % len(items))
    for item in items:
        where = "%s:%d" % (item["path"], item["line"]) if item["line"] else item["path"]
        name = " %s" % item["name"] if item["kind"] == "make" else ""
        print("  %-8s %s%s — %s" % (item["kind"], where, name, clip(item["purpose"]) if item["purpose"] else UNKNOWN))
    for guard, paths in guard_overlap(items).items():
        print("  guard    %s: %s" % (guard, ", ".join(paths) + " (same job, kept)" if paths else "no project hook"))
    current = verify_value(root)
    candidates = verify_candidates(root)
    if current:
        print("verify_command: %s (verification.md)" % current)
    elif candidates:
        print("verify_command: proposed `%s` (from %s) — write it with `setup.py verify --set` once the human "
              "confirms" % candidates[0])
    else:
        print("verify_command: none found in Makefile, composer.json, package.json or bin/ — ask the human")
    for command, source in candidates[1:]:
        print("  also     `%s` (from %s)" % (command, source))
    print("\n".join(companion_lines(root)))
    return 0


def cmd_check(root):
    value = verify_value(root)
    if not value or value.lower() == "none":
        print("VERIFY_COMMAND_MISSING: %s names no verify_command — propose one with `setup.py survey`, "
              "write it with `setup.py verify --set \"<command>\"` after the human confirms" % VERIFICATION)
        return 1
    print("verify_command: %s" % value)
    return 0


def cmd_verify(root, command):
    command = (command or "").strip()
    if not command or "\n" in command or command.startswith("#"):
        die("--set needs one command on one line")
    path = os.path.join(root, VERIFICATION)
    text = read_text(path)
    if text is None or not VERIFY_RE.search(text):
        die("%s has no verify_command line — run /rr-setup --update first" % VERIFICATION)
    current = verify_value(root)
    if current and current.lower() != "none":
        print("refused: verify_command is already `%s` — the human edits %s" % (current, VERIFICATION))
        return 3
    match = VERIFY_RE.search(text)
    write(path, text[:match.start()] + "verify_command:      " + command + text[match.end():])
    print("verify_command: %s (written to %s)" % (command, VERIFICATION))
    return 0


def cmd_options(root, show_all, skip):
    print(json.dumps(option_facts(root, show_all, skip), ensure_ascii=False))
    return 0


def workers_note(option, skip):
    """The one line that says why round W leaves workers, research and workers_level out: the plan has no workers."""
    if "workers" in skip or option["state"] == "unavailable" or option["keys"]["workers"]["state"] != "unavailable":
        return []
    return ["OPTIONS_NOTE workers, research and workers_level are not asked: the %s plan has no workers "
            "(profile workers.level off)" % (option["plan"] or "installed")]


def cmd_options_open(root, show_all, skip, round_=None):
    """R10, R17: nothing to ask → OPTIONS_NONE; the dialog on → the questions opened through state.py; else the
    questions as prose. Memory is only ever in `ask` inside a git work tree (R16). `round_` is "storage" (round S),
    "share" (round S2) or "workers" (round W): that one round alone, whatever `ask` holds; OPTIONS_NONE where
    storage is unavailable. Without a round the four options are the first page; what round W asks is the next
    page (`OPTIONS_NEXT <command>` after the first page's lines), or the only page when the four are all answered:
    one dialog call carries four decisions."""
    facts = option_facts(root, show_all, skip)
    name = os.path.basename(root) or root
    by_key = {o["key"]: o for o in facts["options"]}
    later = [workers_decision(key, by_key["workers"], name) for key in facts["workers_ask"]]
    after = workers_note(by_key["workers"], skip) if round_ in (None, "workers") else []
    if round_ == "notes":
        decisions, after = notes_round(root, name)
        later = []
    elif round_ in ("storage", "share"):
        decisions = [] if by_key["storage"]["state"] == "unavailable" else \
            [(storage_decision if round_ == "storage" else share_decision)(by_key["storage"], root, name)]
        later = []
    elif round_ == "workers":
        decisions, later = later, []
    else:
        decisions = [decision_for(by_key[key], root, name) for key in facts["ask"]]
        if not decisions:
            decisions, later = later, []
    if not decisions:
        print("\n".join(["OPTIONS_NONE"] + after))
        return 0
    if later:
        after.append("OPTIONS_NEXT " + shlex.join(["python3", os.path.join(HERE, "setup.py"), "options", "--open",
                                                   "--root", root] + (["--all"] if show_all else []) + ["--workers"]))
    if facts["dialog"]:
        code, why = open_dialog(root, decisions)
        if code is not None:
            if code == 0 and after:
                print("\n".join(after))
            return code
    else:
        why = dialog_off_why(root)
    print("\n".join(fallback_lines(root, why, decisions) + after))
    return 0


def workers_values(pairs):
    """{key: value} from the KEY=VALUE words of every --set, or die (exit 2) naming the first bad one: nothing is
    written then. A later word for the same key wins. workers_level null is JSON null."""
    policy = policy_module()
    allowed = {key: policy.WORKERS_CHOICES for key in ("workers", "research", "simplify", "architect")}
    allowed["workers_level"] = tuple(policy.WORKERS_LEVELS) + ("null",)
    allowed["adaptive"] = ("on", "off")
    allowed.update(policy.SESSION_SETTINGS)
    allowed.update({"preselect." + key: opts for key, opts in policy.SESSION_OPTIONS.items()})
    values = {}
    for pair in pairs:
        key, equals, value = pair.partition("=")
        if key not in allowed:
            die("workers --set takes %s, not %r" % (", ".join(allowed), key))
        if not equals or value not in allowed[key]:
            die("workers --set %s=… takes %s, not %r" % (key, " | ".join(allowed[key]), value if equals else pair))
        values[key] = None if value == "null" else value
    return values


def cmd_workers(root, pairs):
    """No --set: the current values and where each comes from. --set: write them into workers.json, keeping every
    key that is not named; TASK_IN_FLIGHT (exit 3) while a task runs here, because a running task has resolved its
    own picks already (R21)."""
    policy = policy_module()
    path = os.path.join(root, WORKERS_FILE)
    raw, why = read_json(path) if os.path.exists(path) else ({}, None)
    if pairs:
        if not os.path.isdir(os.path.join(root, ".ai")):
            die("%s has no .ai/ directory: pass --root <project> or run /rr-setup there first; nothing was written"
                % os.path.abspath(root))
        values = workers_values(pairs)
        if not isinstance(raw, dict):
            die("%s is not a JSON object (%s): fix or remove it first" % (WORKERS_FILE, why or "found another type"))
        running = sibling(AI_TASK, "rr_state.task").in_flight(root)
        if running:
            print("TASK_IN_FLIGHT: task %s is running; its workers choices are resolved — finish or abandon it, then "
                  "run setup.py workers --set again" % running["task_id"])
            return 3
        data = dict(raw)
        for key, value in dict(policy.WORKERS_DEFAULTS, **values).items():
            if key.startswith("preselect."):
                if not isinstance(data.get("preselect", {}), dict):
                    die("workers.json: fix preselect before setting individual preferences")
                data.setdefault("preselect", {})[key.split(".", 1)[1]] = value
                continue
            if key in values or (key not in data and key != "architect"):    # architect is written only when set
                data[key] = value
        os.makedirs(os.path.dirname(path), exist_ok=True)
        write(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
        raw = data
        print("workers.json written: %s" % WORKERS_FILE)
    settings, warnings = policy.read_workers(root)
    raw = raw if isinstance(raw, dict) else {}
    level, _plan = plan_workers_level()
    for key in WORKERS_SHOWN + tuple(k for k in ("ask_scope", "commit", "preselect") if k in settings):
        source = WORKERS_FILE if key in raw and settings[key] == raw[key] else "default"
        if key == "workers_level" and settings[key] is None:
            source = "default: the plan's level applies, %s" % (level or "medium, no plan profile")
        print("%s: %s (%s)" % (key, "null" if settings[key] is None else settings[key], source))
    for warning in warnings:
        print("warning: %s" % warning)
    return 0


AUTO_MEMORY_KEY = "autoMemoryEnabled"
SETTINGS_LOCAL = os.path.join(".claude", "settings.local.json")


def main_top(root):
    """(top, why): the git top of the main checkout, which Claude Code takes as the project: for a worktree the main
    checkout's top (with or without `.ai/`), outside git the root itself. The settings file and the memory directory
    both follow it. top is None, and why says it, where the documentation leaves it open: a bare repository with
    worktrees, a submodule or a separate git directory, a `.git` that cannot be read."""
    # pylint: disable=protected-access
    note_home = sibling(AI_TASK, "note_home")
    real = os.path.realpath(root)
    try:
        top = note_home._top(real)
        if top is None:
            return real, None
        dot_git = os.path.join(top, ".git")
        if os.path.isdir(dot_git):
            return top, None
        line = note_home._read(dot_git)
        gitdir = note_home._resolve(top, line[7:].strip()) if line.startswith("gitdir:") else ""
        common_file = os.path.join(gitdir, "commondir")
        if not (gitdir and os.path.isdir(gitdir)):
            return None, "the .git of %s cannot be read" % top
        if not os.path.isfile(common_file):
            return None, "%s is a submodule or has a separate git directory" % top
        common = note_home._resolve(gitdir, note_home._read(common_file))
    except (OSError, ValueError):
        return None, "the .git of %s cannot be read" % root
    if os.path.basename(common) != ".git" or not os.path.isdir(common):
        return None, "%s belongs to a repository with no main checkout (a bare repository)" % top
    return os.path.dirname(common), None


def top_unknown(why):
    return ("%s, so the memory directory and the settings.local.json Claude Code reads are not known. Check the notes "
            "with `state.py note import --check --from DIR` and set %s yourself" % (why, AUTO_MEMORY_KEY))


def notes_settings(root):
    """(path, data, text, top): the .claude/settings.local.json at the git top of the main checkout, where Claude Code
    reads it, from a worktree or a subdirectory too. data is {} and text None for a missing file. A top that is not
    known, a symlink, a file that is not valid JSON or not an object is refused (exit 3) and left as it is."""
    top, why = main_top(root)
    if why:
        die(top_unknown(why), 3)
    path = os.path.join(top, SETTINGS_LOCAL)
    if os.path.islink(path):
        die("%s is a symlink; it is not replaced. Set %s in its target yourself" % (path, AUTO_MEMORY_KEY), 3)
    if not os.path.exists(path):
        return path, {}, None, top
    text = read_text(path)
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        data = None
    if not isinstance(data, dict):
        die("%s is not a JSON object; left unchanged" % path, 3)
    return path, data, text, top


class MemoryUnknown(Exception):
    """The memory directory cannot be determined or read; the text says why and ends with the way out."""


def claude_memory_dir(root):
    """Claude Code's memory directory (https://code.claude.com/docs/en/memory.md#storage-location). autoMemoryDirectory
    is read from the local, project and user settings, in that order (managed and --settings are not visible here);
    else projects/<name>/memory under CLAUDE_CONFIG_DIR, <name> being CLAUDE_CODE_PROJECT_DIR_NAME (with a config
    dir set, 1-64 letters, digits, - or _) or the main checkout's git top (main_top) with every other character as '-'
    (a name over 200 characters is shortened with a hash: refused). All else raises MemoryUnknown."""
    top, why = main_top(root)
    if why:
        raise MemoryUnknown(top_unknown(why))
    where = list(dict.fromkeys((top, os.path.realpath(root))))
    paths = [os.path.join(d, ".claude", n) for n in ("settings.local.json", "settings.json") for d in where]
    custom = None
    for path in paths + [os.path.join(claude_home(), "settings.json")]:
        if not os.path.exists(path):
            continue
        try:
            data = json.loads(read_text(path))
        except (TypeError, ValueError):
            data = None
        if not isinstance(data, dict):
            raise MemoryUnknown("%s is not a JSON object, so the memory directory is unknown. Name it with --from DIR" % path)
        if "autoMemoryDirectory" in data and custom is None:
            custom = (path, data["autoMemoryDirectory"])
    if custom:
        value = custom[1]
        if not isinstance(value, str) or not (os.path.isabs(value) or value.startswith("~/")):
            raise MemoryUnknown("autoMemoryDirectory in %s is not an absolute path or ~/..., so the memory directory is "
                                "unknown. Name it with --from DIR" % custom[0])
        return os.path.expanduser(value)
    name = os.environ.get("CLAUDE_CODE_PROJECT_DIR_NAME", "")
    if not (os.environ.get("CLAUDE_CONFIG_DIR") and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name)):
        name = re.sub(r"[^A-Za-z0-9]", "-", top)
        if len(name) > 200:
            raise MemoryUnknown("the path %s is long enough for Claude Code to shorten its directory name, so the memory "
                                "directory is unknown. Name it with --from DIR" % top)
    return os.path.join(claude_home(), "projects", name, "memory")


def memory_files(memory):
    """(note files, has archive.sqlite3, MEMORY.md names) of a memory directory, or None when it is not there."""
    if not os.path.lexists(memory):
        return None
    try:
        names = os.listdir(memory)
    except OSError as exc:
        raise MemoryUnknown("cannot read the directory %s (%s). Name another with --from DIR" % (memory, exc.strerror)) from exc
    md = [n for n in names if n.lower().endswith(".md")]
    index = [n for n in md if n[:-3].casefold() == "memory"]
    deeper = [os.path.relpath(os.path.join(base, n), memory).replace(os.sep, "/") for base, _dirs, files in os.walk(memory)
              if base != memory for n in files if n.lower().endswith(".md")]
    archive = "archive.sqlite3" in names and not archive_is_empty(os.path.join(memory, "archive.sqlite3"))
    return [n for n in md if n not in index], archive, index, sorted(deeper)


def archive_is_empty(path):
    """True only for a plain SQLite file with no -wal or -journal beside it, exactly one table with a `body` column
    (the shape note_store reads) and no row in it. Opened read-only and immutable: nothing is created beside it.
    Anything else, damaged or unknown included, is not empty."""
    if not os.path.isfile(path) or any(os.path.exists(path + s) for s in ("-wal", "-journal")):
        return False
    uri = "file:%s?mode=ro&immutable=1" % path.replace("%", "%25").replace("?", "%3f").replace("#", "%23")
    try:
        import sqlite3  # pylint: disable=import-outside-toplevel    # setup.py runs without it too
    except ImportError:
        return False
    try:
        with contextlib.closing(sqlite3.connect(uri, uri=True)) as con:
            master = con.execute("SELECT name, sql FROM sqlite_master WHERE type = 'table'").fetchall()
            virtual = [n for n, sql in master if re.match(r"\s*CREATE\s+VIRTUAL\s", sql or "", re.IGNORECASE)]
            tables = [n for n, _ in master if n not in virtual and not any(n.startswith(v + "_") for v in virtual)]
            with_body = [n for n in tables
                         if "body" in [c[1].lower() for c in con.execute('PRAGMA table_info("%s")' % n.replace('"', '""'))]]
            return len(with_body) == 1 and con.execute(
                'SELECT 1 FROM "%s" LIMIT 1' % with_body[0].replace('"', '""')).fetchone() is None
    except sqlite3.Error:
        return False


def notes_unverified(root, memory, archive):
    """None when `note import --check` says every source note is imported and identical, else why not. It runs
    state.py itself: a caller's word that the import was checked is not taken. A directory with no note files and no
    archive.sqlite3 is nothing to import."""
    found = memory_files(memory)
    sources = (["--from", memory] if found and (found[0] or found[1]) else []) + (["--archive", archive] if archive else [])
    if not sources:
        return None                        # nothing to import
    argv = [sys.executable, "-I", "-B", "-X", "utf8", STATE_PY, "--root", root, "note", "import"] + sources + ["--check"]
    try:
        done = subprocess.run(argv, capture_output=True, encoding="utf-8", errors="replace", check=False)
    except OSError as exc:
        return "cannot run state.py (%s)" % exc
    last = (done.stdout.strip().splitlines() or [""])[-1]
    if done.returncode == 0 and last.startswith("note import --check: VERIFIED"):
        return None
    return "`note import --check` exited %d: %s" % (done.returncode, last or (done.stderr.strip() or "no output")[-200:])


def legacy_line(root, top):
    """A settings.local.json below the git top (where older versions wrote it) that also sets the key: reported,
    never edited."""
    path = os.path.join(os.path.realpath(root), SETTINGS_LOCAL)
    if os.path.realpath(root) == top or not os.path.isfile(path) or os.path.islink(path):
        return None
    try:
        data = json.loads(read_text(path))
    except (TypeError, ValueError):
        return None
    if isinstance(data, dict) and AUTO_MEMORY_KEY in data:
        return "%s also sets %s; Claude Code reads the file at the git top, so it is not edited" % (path, AUTO_MEMORY_KEY)
    return None


def cmd_notes(root, state, archive, source=None):
    """`notes --auto-memory off|on`: off writes autoMemoryEnabled false, on removes the key, in the one file
    notes_settings names and nowhere else. off checks the import itself first, in the directory Claude Code uses or
    the one `source` (--from) names (exit 3 when it is not verified or not known); a file already in the wanted state
    is not written, so a second run changes nothing."""
    code = notes_apply(root, state, archive, source)
    line = legacy_line(root, main_top(root)[0])
    if line:
        print(line)
    return code


def notes_running(root, top):
    """The state of a task in flight in this checkout or in the main checkout (top), whose settings file is written."""
    task = sibling(AI_TASK, "rr_state.task")
    return next((s for s in (task.in_flight(w) for w in dict.fromkeys((root, top))) if s), None)


def notes_apply(root, state, archive, source):
    path, data, text, top = notes_settings(root)
    left = None
    if state == "off":
        if data.get(AUTO_MEMORY_KEY) is False:
            print("auto-memory is already off: %s unchanged" % path)
            return 0
        try:
            memory = source or claude_memory_dir(root)
            if source and not os.path.isdir(source):
                raise MemoryUnknown("--from %s is not a directory" % source)
            why = notes_unverified(root, memory, archive)
            found = memory_files(memory)
        except MemoryUnknown as exc:
            die("auto-memory stays on: %s" % exc, 3)
        if why:
            die("auto-memory stays on: the import is not verified. %s" % why, 3)
        left = (found[2] + found[3]) if found else None
        data[AUTO_MEMORY_KEY] = False
    elif AUTO_MEMORY_KEY not in data:
        print("auto-memory is already on: %s unchanged" % path)
        return 0
    else:
        del data[AUTO_MEMORY_KEY]
    running = notes_running(root, top)
    if running:
        print("TASK_IN_FLIGHT: task %s is running; the settings are not changed while it does — finish or abandon it, "
              "then run setup.py notes --auto-memory %s again" % (running["task_id"], state))
        return 3
    indent = re.search(r"\n([ \t]+)\"", text or "")
    body = json.dumps(data, indent=indent.group(1) if indent else 2, ensure_ascii=False)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    write(path, body + ("\n" if text is None or text.endswith("\n") else ""))
    print("auto-memory is %s: %s %s" % (state, AUTO_MEMORY_KEY, "set to false in" if state == "off" else "removed from"),
          path)
    if left:
        print("not imported: %s in %s (an index or a file in a subdirectory, not a note); the file stays"
              % (", ".join(left), memory))
    return 0


def notes_round(root, name):
    """Round N: (decisions, lines). The question is asked only in a project that has notes or a Claude memory
    directory, with auto-memory still on, and only once `note import --check` verifies the import; else the lines say why."""
    why = main_top(root)[1]
    if why:
        return [], ["OPTIONS_NOTE auto-memory stays on: the import is not verified. %s" % top_unknown(why)]
    _path, data, _text, top = notes_settings(root)
    if data.get(AUTO_MEMORY_KEY) is False:
        return [], []
    home = sibling(AI_TASK, "note_home").locate(root)[0]
    try:
        memory = claude_memory_dir(root)
        if not (os.path.isdir(memory) or os.path.exists(os.path.join(home, ".ai", "local", "notes.sqlite3"))):
            return [], []
        why = notes_unverified(root, memory, None)
        found = memory_files(memory)
    except MemoryUnknown as exc:
        why = str(exc)
    if why:
        return [], ["OPTIONS_NOTE auto-memory stays on: the import is not verified. %s" % why]
    running = notes_running(root, top)
    if running:
        return [], ["OPTIONS_NOTE auto-memory is not asked: task %s is running and the setting is not changed while it "
                    "does; finish or abandon it, then run `setup.py options --open --notes` again" % running["task_id"]]
    unread = (found[2] + found[3]) if found else []
    unread_text = ""
    if unread:
        unread_text = (" The import does not read %s%s (an index, or files in subdirectories): they are not imported "
                       "and they stay." % (", ".join(unread[:3]), " and %d more" % (len(unread) - 3) if len(unread) > 3 else ""))
    question = ("Turn off Claude Code's auto-memory for %s? Its notes are imported and identical, and new notes go to "
                "`state.py note`.%s Off sets autoMemoryEnabled false in .claude/settings.local.json; the memory files stay; "
                "`setup.py notes --auto-memory on` undoes it." % (name, unread_text))
    return [decision("notes", question, [choice_option("Turn auto-memory off", "off"),
                                         choice_option("Keep auto-memory on", "keep")])], []


def main(argv=None):
    parser = argparse.ArgumentParser(prog="setup.py", description=__doc__.split("\n\n", 1)[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    for name in ("survey", "check", "verify", "options", "workers", "notes", "consolidate"):
        p = sub.add_parser(name)
        p.add_argument("--root", default=".")
        if name == "consolidate":
            mode = p.add_mutually_exclusive_group()
            mode.add_argument("--apply", action="store_true")
            mode.add_argument("--resume", action="store_true")
            p.add_argument("--confirm-replace", metavar="NAME")
        if name == "notes":
            p.add_argument("--auto-memory", dest="state", choices=("off", "on"), required=True)
            p.add_argument("--archive", help="a claude-memory-archive file the check reads as well")
            p.add_argument("--from", dest="source", metavar="DIR", help="the memory directory, when it cannot be resolved")
        if name == "workers":
            p.add_argument("--set", dest="pairs", nargs="+", action="extend", default=[], metavar="KEY=VALUE")
        if name == "verify":
            p.add_argument("--set", dest="command", required=True)
        if name == "options":
            p.add_argument("--all", action="store_true")
            p.add_argument("--skip", action="append", default=[], choices=SKIP_KEYS)
            output = p.add_mutually_exclusive_group(required=True)
            output.add_argument("--json", action="store_true")
            output.add_argument("--open", action="store_true")
            rounds = p.add_mutually_exclusive_group()
            rounds.add_argument("--storage", action="store_true", help="with --open: round S alone")
            rounds.add_argument("--share", action="store_true", help="with --open: round S2 alone")
            rounds.add_argument("--workers", action="store_true", help="with --open: round W alone")
            rounds.add_argument("--notes", action="store_true", help="with --open: round N alone")
    args = parser.parse_args(argv)
    if args.cmd == "options" and (args.storage or args.share or args.workers or args.notes) and not args.open:
        parser.error("--storage, --share, --workers and --notes go with --open")
    root = os.path.abspath(args.root)
    if not os.path.isdir(root):
        die("%s is not a directory" % root)
    if args.cmd == "survey":
        return cmd_survey(root)
    if args.cmd == "consolidate":
        return consolidate_args(root, args, parser)
    if args.cmd == "check":
        return cmd_check(root)
    if args.cmd == "options":
        if args.json:
            return cmd_options(root, args.all, args.skip)
        return cmd_options_open(root, args.all, args.skip, "storage" if args.storage else "share" if args.share
                                else "workers" if args.workers else "notes" if args.notes else None)
    if args.cmd == "workers":
        return cmd_workers(root, args.pairs)
    if args.cmd == "notes":
        return cmd_notes(root, args.state, args.archive, args.source)
    return cmd_verify(root, args.command)


if __name__ == "__main__":
    sys.exit(main())
