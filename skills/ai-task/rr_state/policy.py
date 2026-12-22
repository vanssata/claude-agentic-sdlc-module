"""policy: the weight table's reads, the modes and the budgets they set, the documents rule and the weighing, the suite facts, and the next action each state asks for.

core: suite_seconds, MODES, MODE_TIER, VERDICT_STATUS, mode_for, higher_mode, mode_setting, BATCH_DEFAULTS, BATCH_TIERS, batch_on, WORKERS_DEFAULTS, WORKERS_CHOICES, WORKERS_LEVELS, CLAUDE_AGENT_LIMIT, effective_tier, one_line_text, next_action_for, full_suite, suite_green, NEVER_DOCUMENTS, is_document, DOCUMENTS_ZEROED, weigh, review_next_action
shell: weight_policy, batch_policy, read_workers, overlay_parallel, codex_threads, runtime_limit, workers_cap, budget, suite_usage, legacy_suite_limit, lifted_note, stage_picks, choices_note, added_lines, rescore_weight, rescore_v7, documents_cover
"""
import copy
import json
import os
import posixpath
import re
from datetime import datetime, timedelta, timezone

from rr_state import fs, journal
from rr_state import runtime as rr_runtime

# weight.py and sensors.py sit beside state.py; the entry puts that directory on sys.path.
try:
    import sensors                        # measurement only; it never writes this file
except ImportError:                       # an old install that shipped state.py alone
    sensors = None
try:
    import weight                         # pure computation; it writes nothing
except ImportError:
    weight = None

MODES = ["light", "guarded", "full", "full_irreversible"]
# tier_set compat (R18): the old budget tables price a task by its T-label.
MODE_TIER = {"light": "T2", "guarded": "T4", "full": "T5", "full_irreversible": "T6"}

VERDICT_STATUS = {"pass": "passed", "pass_with_findings": "passed_with_findings",
                  "blockers_open": "blockers_open"}


def weight_policy(root):
    if weight is None:
        fs.die("weight.py is missing beside state.py: reinstall the plugin")
    try:
        return weight.load_policy(root)[0]
    except (OSError, ValueError, RecursionError) as exc:
        fs.die("cannot read the weight table: %s" % exc)
    return None                           # unreachable: die() exits


def mode_for(axes, policy, irreversible=False):
    """The mode six axis values earn under `policy`'s thresholds — weight.compute's
    rule, applied to re-scored axes; an irreversible_content hit is
    full_irreversible whatever the sum."""
    modes = policy.get("modes") or {}
    full = modes.get("full") or {}
    hard = full.get("hard_axes") or ["reversibility", "domain"]
    light_max = int((modes.get("light") or {}).get("max_w", 2))
    guarded_max = int((modes.get("guarded") or {}).get("max_w", 7))
    w = sum(int(axes.get(a) or 0) for a in weight.AXES)
    if irreversible or all(int(axes.get(a) or 0) >= 2 for a in hard):
        return "full_irreversible"
    if w >= int(full.get("min_w", guarded_max + 1)) or any(int(axes.get(a) or 0) >= 2 for a in hard):
        return "full"
    return "light" if w <= light_max else "guarded"


def higher_mode(a, b):
    return max(a, b, key=lambda m: MODES.index(m) if m in MODES else -1)


def mode_setting(policy, mode, key, default=None):
    """modes.<mode>.<key>; full_irreversible inherits what it does not say from full."""
    modes = policy.get("modes") or {}
    for name in ([mode, "full"] if mode == "full_irreversible" else [mode]):
        if key in (modes.get(name) or {}):
            return modes[name][key]
    return default


# The batch loop of /rr-build-all: one task for a whole plan, its own budgets.
BATCH_DEFAULTS = {"default": False, "review_rounds_max": 3, "max_suite_runs": 8, "parallel": 3, "tier": "BALANCED"}


BATCH_TIERS = ["FAST", "BALANCED", "STRONG", "EXPERT"]


def batch_policy(policy, strict=False):
    """weight.json's batch section with every key filled in and checked. A table
    from before the section runs with the shipped numbers (R13). A bad value is
    refused where the task starts or the loop is switched (strict); a reader —
    status, the handoff — falls back to the shipped value and never crashes."""
    section = policy.get("batch") if isinstance(policy.get("batch"), dict) else {}
    out, problems = dict(BATCH_DEFAULTS), []
    for key, value in section.items():
        if key not in BATCH_DEFAULTS:
            continue
        if key == "default":
            if isinstance(value, bool):
                out[key] = value
            else:
                problems.append("batch.default must be true or false, not %r" % (value,))
        elif key == "tier":
            if isinstance(value, str) and value.upper() in BATCH_TIERS:
                out[key] = value.upper()
            else:
                problems.append("batch.tier must be one of %s, not %r" % ("/".join(BATCH_TIERS), value))
        elif isinstance(value, bool) or not isinstance(value, int) or value < 1:
            problems.append("batch.%s must be a whole number of at least 1, not %r" % (key, value))
        else:
            out[key] = value
    if out["parallel"] >= 3 and out["tier"] not in ("FAST", "BALANCED"):
        problems.append("batch.tier %s with batch.parallel %d: three or more parallel agents run at FAST or "
                        "BALANCED (model-routing.md, Fan-out)" % (out["tier"], out["parallel"]))
    if problems and strict:
        fs.die("weight.json: " + "; ".join(problems))
    return out


def batch_on(state):
    return bool((state.get("batch") or {}).get("on"))


# The workers' defaults and cap (PLW-R1, R10, R11). batch_policy above never reads any of this.
WORKERS_DEFAULTS = {"version": 1, "workers": "ask", "research": "ask", "simplify": "ask", "architect": "ask",
                    "workers_level": None}
WORKERS_CHOICES = ("ask", "on", "off")
PREFERENCE_ENV = rr_runtime.SESSION_ID_ENV
SESSION_OPTIONS = {"workers": ("off", "on"), "research": ("off", "on"),
                   "simplify": ("skip", "run"), "commit": ("offer", "never")}
SESSION_SETTINGS = {"ask_scope": ("session", "task"), "commit": ("ask", "offer", "never")}
WORKERS_LEVELS = {"low": 2, "medium": 4, "xhigh": 6, "max": None}      # max: the runtime's own limit
CLAUDE_AGENT_LIMIT = 20                                                # docs/plan-mode-spike.md section 3


def session_identity(root, runtime, settings):
    if settings.get("ask_scope") == "task" or fs.ai_unattended() or runtime not in PREFERENCE_ENV:
        return None, {}
    sid = os.environ.get(PREFERENCE_ENV[runtime], "")
    path = fs.preference_path(root, runtime, sid)
    if not path:
        return None, {}
    return path, {"project": os.path.realpath(root), "runtime": runtime, "key": os.path.basename(path),
                  "source": "session:" + sid[:8]}


def preference_transfer(root, data, closed_at, now):
    """WP12 passes the original close time. A read cannot renew the four-hour window."""
    project = os.path.realpath(root)
    closed_at = data.get("closed_at", closed_at)
    if data.get("project") != project or not isinstance(closed_at, str):
        return {}
    try:
        age = now - datetime.fromisoformat(closed_at.replace("Z", "+00:00"))
    except (ValueError, TypeError, OverflowError):
        return {}
    values = data.get("values")
    if (not timedelta() <= age < timedelta(hours=4) or not isinstance(values, dict)
            or set(values) != set(SESSION_OPTIONS)
            or any(v not in SESSION_OPTIONS[k] for k, v in values.items())):
        return {}
    return {"project": project, "closed_at": closed_at, "values": dict(values)}


def stored_session(path, identity):
    data = fs.read_preferences(path)
    if (not identity or any(data.get(k) != v for k, v in identity.items())
            or ("closed_at" in data and not preference_transfer(identity["project"], data, None, datetime.now(timezone.utc)))
            or set(data) - {"closed_at"} != set(identity) | {"nonce", "first", "values", "by", "at", "deferred"}
            or not isinstance(data.get("deferred"), bool)):
        return {}
    options = SESSION_OPTIONS
    values, first = data.get("values"), data.get("first")
    if (not isinstance(values, dict) or not isinstance(first, dict) or set(first) != set(options)
            or any(v not in options.get(k, ()) for k, v in list(values.items()) + list(first.items()))
            or not isinstance(data.get("nonce"), str) or not re.fullmatch("[0-9a-f]{16}", data["nonce"])
            or not isinstance(data.get("by"), str) or not isinstance(data.get("at"), str)):
        return {}
    return data


def read_workers(root):
    """(settings, warnings): .ai/policies/workers.json with every key filled in. A missing file is the
    shipped default; unreadable JSON or a bad value falls back to the default for that key and adds a
    warning text. A reader never crashes."""
    out, warnings = dict(WORKERS_DEFAULTS), []
    path = os.path.join(root, ".ai", "policies", "workers.json")
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        return out, warnings
    except (OSError, ValueError, RecursionError) as exc:
        return out, ["workers.json: cannot be read (%s); the defaults apply" % one_line_text(exc)]
    if not isinstance(data, dict):
        return out, ["workers.json: must hold one JSON object; the defaults apply"]
    if data.get("adaptive") == "on":
        out["adaptive"] = "on"
    for key, allowed in SESSION_SETTINGS.items():
        if key in data:
            if data[key] in allowed:
                out[key] = data[key]
            else:
                warnings.append("workers.json: invalid %s, using %s" % (key, allowed[0]))
    preselect = data.get("preselect", {})
    if isinstance(preselect, dict):
        for key, value in preselect.items():
            if value in SESSION_OPTIONS.get(key, ()):
                out.setdefault("preselect", {})[key] = value
            else:
                warnings.append("workers.json: invalid preselect.%s" % key)
    else:
        warnings.append("workers.json: preselect must be an object")
    for key in ("workers", "research", "simplify", "architect"):
        if key in data:
            if data[key] in WORKERS_CHOICES:
                out[key] = data[key]
            else:
                warnings.append("workers.json: %s must be ask, on or off, not %r; %s applies"
                                % (key, data[key], WORKERS_DEFAULTS[key]))
    if data.get("workers_level") is not None:
        if isinstance(data["workers_level"], str) and data["workers_level"] in WORKERS_LEVELS:
            out["workers_level"] = data["workers_level"]
        else:
            warnings.append("workers.json: workers_level must be low, medium, xhigh, max or null, not %r; "
                            "the plan's level applies" % (data["workers_level"],))
    return out, warnings


def one_line_text(value):
    return " ".join(str(value).split())[:120]


def overlay_parallel(root):
    """The project overlay's own batch.parallel, or None: the shipped default 3 is not an overlay."""
    try:
        with open(os.path.join(root, ".ai", "policies", "weight.project.json"), encoding="utf-8") as fh:
            value = ((json.load(fh).get("batch") or {}).get("parallel"))
    except (OSError, ValueError, RecursionError, AttributeError):
        return None
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 1 else None


def codex_threads(codex_home):
    """agents.max_concurrent_threads_per_session (legacy agents.max_threads) from <codex_home>/config.toml as
    (n, path), or None. tomllib is 3.11+, so the one key is read line by line inside [agents]."""
    path = os.path.join(codex_home, "config.toml")
    try:
        with open(path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except (OSError, UnicodeDecodeError):
        return None
    section, found = "", {}
    for line in lines:
        line = line.split("#", 1)[0].strip()
        head = re.match(r"^\[\s*([^\]]+?)\s*\]$", line)
        if head:
            section = head.group(1)
            continue
        pair = re.match(r"^([A-Za-z0-9_.]+)\s*=\s*(\d+)$", line)
        if pair:
            key = pair.group(1) if section == "" else "%s.%s" % (section, pair.group(1))
            found[key] = int(pair.group(2))
    for key in ("agents.max_concurrent_threads_per_session", "agents.max_threads"):
        if found.get(key, 0) >= 1:
            return found[key], path
    return None


def runtime_limit(runtime, profile, codex_home=None):
    """(n, why) the runtime allows at once, or (None, None) when nothing says. Codex: its config.toml, else the
    installed profile's agents value; Claude: CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS, default 20."""
    if runtime == "codex":
        read = codex_threads(codex_home or rr_runtime.runtime_home("codex"))
        if read:
            return read[0], "agents.max_concurrent_threads_per_session %d (%s)" % read
        agents = (profile or {}).get("agents")
        value = agents.get("max_concurrent_threads_per_session") if isinstance(agents, dict) else None
        if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
            return value, "agents.max_concurrent_threads_per_session %d (installed profile)" % value
        return None, None
    raw = os.environ.get("CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS", "")
    if raw.isdigit() and int(raw) >= 1:
        return int(raw), "CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS %s" % raw
    return CLAUDE_AGENT_LIMIT, "Claude Code's parallel-agent limit %d" % CLAUDE_AGENT_LIMIT


def effective_tier(step_tier, batch_tier, cap_n):
    """The tier a step's worker runs on: the step's own, else the batch's; STRONG and
    EXPERT drop to BALANCED once three or more workers run at once; FAST stays FAST."""
    tier = step_tier or batch_tier
    return "BALANCED" if cap_n >= 3 and tier in ("STRONG", "EXPERT") else tier


def workers_cap(root, batch=False, profile=None, runtime="claude", codex_home=None):
    """{"n", "from", "clamped_by", "warnings"}: how many workers run at once (R10). Order: workers.json
    workers_level -> (a batch task only) the project overlay's batch.parallel -> the installed profile's
    workers.level -> medium. `profile` is <home>/riskrails/profile.json as the installer wrote it (the
    riskrails tables sit at its top level); the caller passes it because profile is a higher layer. Every
    value is clamped to the runtime's limit; `clamped_by` says why when that lowered it."""
    settings, warnings = read_workers(root)
    limit, limit_why = runtime_limit(runtime, profile, codex_home)
    profile = profile if isinstance(profile, dict) else {}
    level = (profile.get("workers") or {}).get("level") if isinstance(profile.get("workers"), dict) else None
    plan = profile.get("plan") if isinstance(profile.get("plan"), str) else "plan"
    parallel = overlay_parallel(root) if batch else None
    if settings["workers_level"]:
        n, source = WORKERS_LEVELS[settings["workers_level"]], "project:" + settings["workers_level"]
    elif parallel:
        n, source = parallel, "project:batch.parallel"
    elif level == "off":
        n, source = 1, "profile:%s→off (no workers on this plan)" % plan
    elif isinstance(level, str) and level in WORKERS_LEVELS:
        n, source = WORKERS_LEVELS[level], "profile:%s→%s" % (plan, level)
    else:
        n, source = WORKERS_LEVELS["medium"], "default:medium"
    if n is None:             # max: the runtime's own limit; an unreadable Codex limit counts as the top level, 6
        n, source = limit or WORKERS_LEVELS["xhigh"], source + "→runtime"
    clamped = None
    if limit is not None and n > limit:
        n, clamped = limit, limit_why
    return {"n": n, "from": source, "clamped_by": clamped, "warnings": warnings}


def budget(policy, state, key):
    """Return the effective limit and the key to name when refusing a launch."""
    tests = policy.get("tests") or {}
    if key == "suite_seconds_max":
        if tests.get("budget", "time") == "count":
            return None, None
        return int(tests.get(key, 600)), "tests." + key
    if key == "max_suite_runs" and tests.get("budget", "time") != "count":
        ceiling = int(tests.get("suite_runs_ceiling", 20))
        if not batch_on(state) or ceiling < int(batch_policy(policy)[key]):
            return ceiling, "tests.suite_runs_ceiling"
    if batch_on(state):
        return int(batch_policy(policy)[key]), "batch.%s" % key
    if key == "max_suite_runs":
        return int(tests.get(key, 2)), "tests.max_suite_runs"
    return int(policy.get(key, 2)), key


def suite_usage(policy, state):
    """Use completed runs as the ledger, including red, timed-out and narrowed suites."""
    verify = state.get("verify") or {}
    runs = verify.get("suite_runs", 0)
    ceiling = budget(policy, state, "max_suite_runs")[0]
    limit = budget(policy, state, "suite_seconds_max")[0]
    if limit is None:
        return "suite runs used: %d of %d" % (runs, ceiling)
    return "suite time used: %ds of %ds · runs %d of %d" % (suite_seconds(state), limit, runs, ceiling)


def suite_seconds(state):
    return sum(r.get("duration_s") or 0 for r in (state.get("verify") or {}).get("runs", [])
               if r.get("scope") == "suite")


def legacy_suite_limit(root):
    """Only the project overlay can distinguish an old limit from the shipped count fallback."""
    try:
        with open(os.path.join(root, ".ai", "policies", "weight.project.json"), encoding="utf-8") as fh:
            tests = json.load(fh).get("tests") or {}
    except (OSError, ValueError, RecursionError, AttributeError):
        return False
    return isinstance(tests, dict) and "max_suite_runs" in tests and "budget" not in tests


def lifted_note(state):
    """What the displays add once the human lifted the task's review limit, else ""."""
    lifted = (state.get("review") or {}).get("unlimited")
    return " · limit lifted by %s at pass %s" % (fs.one_line(lifted.get("by"), 40), lifted.get("at_pass")) if lifted else ""


def stage_picks(entry):
    """` spec=on plan=off`: the per-stage values of a workers or research pick."""
    return "".join(" %s=%s" % pair for pair in sorted((entry.get("stages") or {}).items()))


def choices_note(state):
    """The workers, research, simplify and architect picks of a task in one line, else "": a task with no pick shows
    nothing (PLW-R20). The cap is the snapshot `choice ask` recorded."""
    box = state.get("choices")
    box = box if isinstance(box, dict) else {}
    parts, workers, research, simplify = [], box.get("workers") or {}, box.get("research") or {}, box.get("simplify") or {}
    if workers.get("value") or workers.get("stages"):
        parts.append("workers %s%s" % (workers.get("value") or "-", stage_picks(workers))
                     + (" by %s" % fs.one_line(workers.get("by"), 40) if workers.get("by") else ""))
    if research.get("value") or research.get("stages"):
        parts.append("research %s%s" % (research.get("value") or "-", stage_picks(research)))
    if simplify.get("value"):
        parts.append("simplify %s%s" % (simplify["value"], " (%d files)" % len(simplify.get("files_changed") or [])
                                        if simplify["value"] == "done" else ""))
    cap = box.get("cap") or {}
    if parts and cap.get("n"):
        parts.append("cap %s (%s)" % (cap["n"], fs.one_line(cap.get("from"), 60)))
    if (box.get("architect") or {}).get("value"):
        parts.append("architect %s" % box["architect"]["value"])
    return " · ".join(parts)


def added_lines(root, base_tree, rel):
    """The lines `rel` gained since `base_tree` — all of them for a new file — so
    content that was already there never raises a re-score."""
    before = ""
    if base_tree and sensors is not None:
        code, text = sensors.git(root, ["cat-file", "-p", "%s:%s" % (base_tree, rel)])
        before = text if code == 0 and "\0" not in text[:8192] else ""
    seen = {}
    for line in before.splitlines():
        seen[line] = seen.get(line, 0) + 1
    out = []
    for line in fs.read_text(root, rel).splitlines():
        if seen.get(line):
            seen[line] -= 1
        else:
            out.append(line)
    return out


def rescore_weight(root, base_tree, files, current, policy):
    """Reversibility and domain from the diff's `files`, only upward (R26).

    It lives here, not in weight.py, because weight.py is at the spec's 300-line
    cap; the rules it applies are weight.json's, through weight.match. Returns
    {"axes", "raised": [{axis, from, to, evidence}], "operations", "irreversible"}.
    A pattern of `irreversible_content` in the lines a `needs_step` file gained is
    reversibility 2 and full_irreversible. The patterns are case-sensitive, as
    the SQL keywords they name are written: `rename()` in Python is not RENAME."""
    spec = policy.get("axes") or {}
    rules = policy.get("rules") or {}
    rev, dom = spec.get("reversibility") or {}, spec.get("domain") or {}
    axes = dict(current or {})
    found, operations = {}, []
    files = [f for f in dict.fromkeys(files or []) if f]
    for rel in files:
        hit = weight.match(rel, rev.get("irreversible"))
        if hit:
            found["reversibility"] = (2, "%s matches irreversible %s" % (rel, hit))
        elif weight.match(rel, rev.get("needs_step")):
            gained = added_lines(root, base_tree, rel)
            for pattern in rev.get("irreversible_content") or []:
                try:
                    rx = re.compile(pattern)
                except re.error:
                    continue
                line = next((ln for ln in gained if rx.search(ln)), None)
                if line is not None:
                    # The operation's keyword (DROP, ALTER …), not the pattern's
                    # source: it is what a human names in approve --confirm.
                    # The first word of the match; a match of only blanks or punctuation
                    # is named IRREVERSIBLE, never an IndexError.
                    word = re.search(r"[A-Za-z]+", rx.search(line).group(0))
                    operations.append(word.group(0).upper() if word else "IRREVERSIBLE")
                    if found.get("reversibility", (0,))[0] < 2:
                        found["reversibility"] = (2, "%s adds %r (irreversible_content %r)"
                                                  % (rel, line.strip()[:60], pattern))
            found.setdefault("reversibility", (1, "%s matches needs_step %s"
                                               % (rel, weight.match(rel, rev.get("needs_step")))))
        for value, key, said in ((2, "modules", "matches modules"), (1, "customer_visible", "is customer-visible:")):
            hit = weight.match(rel, dom.get(key))
            if hit and value > found.get("domain", (0,))[0]:
                found["domain"] = (value, "%s %s %s" % (rel, said, hit))
                break
    for hint in policy.get("hints") or []:
        hit = next((f for f in files if weight.match(f, hint.get("paths"))), None)
        if hit and hint.get("axis") == "domain":
            value, why = found.get("domain", (0, ""))
            found["domain"] = (min(2, value + int(rules.get("hint_raises_by", 1))),
                               "%shint %s (%s)" % (why + "; " if why else "", hint.get("note", ""), hit))
            break
    raised = []
    for axis in rules.get("rescore_axes") or ["reversibility", "domain"]:
        if axis not in found:
            continue
        value, why = found[axis]
        if value > int(axes.get(axis) or 0):
            raised.append({"axis": axis, "from": int(axes.get(axis) or 0), "to": value, "evidence": why})
            axes[axis] = value
    return {"axes": axes, "raised": raised, "operations": sorted(set(operations)),
            "irreversible": bool(operations)}


def next_action_for(state):
    if batch_on(state):
        return ("batch loop: 'steps --ready' → implementers, step-done each; 'verify --scope all', red fixed "
                "as one batch; review, findings fixed as one batch; again until it passes; the pass past the "
                "batch budget is the human's")
    return {
        "light": "edit, then 'state.py verify --scope all', then 'state.py close'",
        "guarded": "edit, 'state.py verify --scope all', one review ('state.py review'), then 'state.py close'",
        "full": "edit, 'state.py verify --scope all', one STRONG review, then 'state.py close' "
                "requests the human's approval",
        "full_irreversible": "edit, 'state.py verify --scope all', one STRONG review, then 'state.py close'; "
                             "the human approves with --confirm \"<operation>\"",
    }.get(state.get("mode"), "edit, verify, close")


def rescore_v7(root, state, policy, at, rt=rr_runtime.Runtime()):
    """R26 at verify and close: raises are applied, journaled and printed; the
    task never restarts and the other four axes are not recomputed."""
    if sensors is None:
        return
    diff = fs.safe_sensor(sensors.diff_files, root, state["diff"].get("base_tree"), fs.current_tree(root))
    pins = set(state.get("scope_pins", []))
    diff = [d for d in diff or [] if d["path"] not in pins]
    if not diff:
        return
    current = state["weight"].get("axes") or {}
    got = rescore_weight(root, state["diff"].get("base_tree"), [d["path"] for d in diff], current, policy)
    # The documents rule (faster-task-cycle (c)): the axes it zeroed come back, upward, once the
    # diff holds a path that is neither a document nor a test — `start --amend` does not re-weigh.
    zeroed = (state["weight"].get("documents_only") or {}).get("zeroed") or {}
    tests = ((policy.get("axes") or {}).get("coverage") or {}).get("test_globs")
    outside = next((d["path"] for d in diff if not is_document(d["path"], policy)
                    and not weight.match(d["path"], tests)), None)
    if outside:
        for axis, value in zeroed.items():
            if int(got["axes"].get(axis) or 0) < int(value):
                got["raised"].append({"axis": axis, "from": int(got["axes"].get(axis) or 0), "to": int(value),
                                      "evidence": "a non-document changed (%s)" % outside})
                got["axes"][axis] = int(value)
    before = state["mode"]
    ops = sorted(set(state["weight"].get("operations") or []) | set(got["operations"]))
    # Only what the diff moved can move the mode: an unchanged measurement must
    # not undo a mode a human lowered (R27).
    was = mode_for(current, policy, bool(state["weight"].get("operations")))
    now_measured = mode_for(got["axes"], policy, bool(ops))
    mode = higher_mode(before, now_measured) if now_measured != was else before
    if not got["raised"] and mode == before and ops == (state["weight"].get("operations") or []):
        return
    state["weight"].update(axes=got["axes"], w=sum(got["axes"].values()), operations=ops)
    state["mode"] = mode
    for r in got["raised"]:
        journal.emit(root, state, "weight_raised", "%s %d -> %d at %s: %s" % (r["axis"], r["from"], r["to"], at,
                                                                     fs.one_line(r["evidence"], 200)),
             dict(r, mode_from=before, mode_to=mode), rt=rt)
        state["weight"]["rescores"].append("%s at %s: %s %d → %d — %s"
                                           % (fs.now(), at, r["axis"], r["from"], r["to"], r["evidence"]))
        print("re-score: %s %d → %d — %s" % (r["axis"], r["from"], r["to"], fs.one_line(r["evidence"], 120)))
    if mode != before:
        state["weight"]["rescores"].append("%s at %s: mode %s → %s%s" % (
            fs.now(), at, before, mode, " (irreversible: %s)" % ", ".join(ops) if got["irreversible"] else ""))
        journal.emit(root, state, "tier_set", "%s (mode %s, compat)" % (MODE_TIER[mode], mode),
             {"tier": MODE_TIER[mode], "mode": mode, "w": state["weight"]["w"]}, rt=rt)
        state["next_action"] = next_action_for(state)
        print("mode: %s → %s — %s" % (before, mode, state["next_action"]))


def full_suite(run):
    """A run of the whole suite: one narrowed with --files proves only those files."""
    return run.get("scope") == "suite" and not run.get("expected_fail") and not run.get("files")


def suite_green(state):
    return any(full_suite(r) and r.get("exit") == 0 for r in state["verify"]["runs"])


# Never a document, whatever weight.json's `documents` says: the policies and the per-directory rules bind the agents.
NEVER_DOCUMENTS = (".ai/policies/**", ".ai/rules/**")


def is_document(path, policy):
    """The one definition of a document (faster-task-cycle D4): `documents.globs`, minus
    `documents.except`, NEVER_DOCUMENTS, code and tests; no `documents` key, no document."""
    docs = policy.get("documents") or {}
    cov = (policy.get("axes") or {}).get("coverage") or {}
    return bool(weight.match(path, docs.get("globs"))
                and not any(weight.match(path, pats) for pats in (
                    docs.get("except"), NEVER_DOCUMENTS, cov.get("code_globs"), cov.get("test_globs"))))


DOCUMENTS_ZEROED = ("behaviour", "domain", "novelty")


def weigh(root, files, declared, goal, policy, globs=(), pins=()):
    """weight.compute, plus the documents rule (faster-task-cycle (c), in state.py because
    weight.py is at its line cap). Predicate P: at least one concrete file, every file a
    document (is_document) or a test, at least one a document. When P holds, file text no
    longer scores behaviour (the goal's keyword still does, exactly as in compute), and
    behaviour, domain and novelty still UNKNOWN become 0 with the evidence "documents only"; hints and
    declarations were applied inside compute. `documents_only` is {"zeroed": {axis: what it
    would have scored}}, None when P does not hold or the policy has no `documents` key.
    `globs` are the task's glob entries, which score nothing themselves: P fails when one is
    not itself a document or test glob."""
    concrete = [posixpath.normpath(f.strip().replace(os.sep, "/")) for f in files if f.strip()]
    tests = ((policy.get("axes") or {}).get("coverage") or {}).get("test_globs")
    inside = all(not f.startswith(("/", "../")) and f != ".." for f in concrete)
    if not (inside and all(is_document(g, policy) or weight.match(g, tests) for g in globs)
            and any(is_document(f, policy) for f in concrete)
            and all(is_document(f, policy) or weight.match(f, tests) for f in concrete)):
        result = weight.compute(root, files, declared, goal, policy=policy, pins=pins)
        result.documents_only = None
        return result
    scored = copy.deepcopy(policy)
    keywords = list(((policy.get("axes") or {}).get("behaviour") or {}).get("keywords") or [])
    if not (goal and any(re.search(r"\b%s\b" % re.escape(k), goal, re.I) for k in keywords)):
        # No goal keyword: file text must not score. With one, compute reads the goal first
        # (value 1 whatever the files hold), so keeping the list scores exactly as plain compute does.
        scored["axes"]["behaviour"] = dict(scored["axes"].get("behaviour") or {}, keywords=[])
    result = weight.compute(root, files, declared, goal, policy=scored, pins=pins)
    zeroed = {}
    for axis in DOCUMENTS_ZEROED:
        if axis not in result.unknown:
            continue
        if result.axes[axis] != 0:
            zeroed[axis] = result.axes[axis]
        result.axes[axis], result.evidence[axis] = 0, "documents only"
        result.unknown.remove(axis)
    result.w = sum(result.axes.values())
    result.mode = mode_for(result.axes, policy)
    result.documents_only = {"zeroed": zeroed}
    return result


def documents_cover(root, state, policy, tree):
    """Fact (a) through the documents rule (faster-task-cycle D1-D5): (ok, why, facts).
    why is "" when the rule is off or does not apply: today's refusal text stands."""
    off = (False, "", None)
    tests = (fs.safe_sensor(sensors.read_commands, root) or {}).get("doc_tests", "").split()
    if not (policy.get("documents") or {}).get("globs") or not tests or tests == ["none"]:
        return off                                                              # D1
    runs = [r for r in state["verify"]["runs"] if full_suite(r) and r.get("exit") is not None and r.get("tree")]
    g = runs[-1] if runs else None
    if not g or g["exit"] != 0 or any(r["tree"] == g["tree"] and r["exit"] != 0 for r in runs):
        return off                                                              # D2
    # A full-suite run after G that is not green stops the rule, whatever its tree (it may be None).
    if any(full_suite(r) and r["n"] > g["n"] and r.get("exit") != 0 for r in state["verify"]["runs"]):
        return off
    diff = fs.safe_sensor(sensors.diff_files, root, g["tree"], tree)
    if not diff or not all(is_document(d["path"], policy) for d in diff):
        return off                                                              # D3, D4
    paths = [d["path"] for d in diff]
    steps = [r for r in state["verify"]["runs"] if r.get("scope") == "step" and not r.get("expected_fail")
             and r.get("tree") == tree]
    s = steps[-1] if steps else None                                            # D5
    if not (s and s["n"] > g["n"] and s.get("exit") == 0 and all(t in (s.get("files") or []) for t in tests)):
        return (False, "only documents changed since run %d (%d files): 'verify --scope step --files \"%s\"'"
                % (g["n"], len(paths), ",".join(tests)), None)
    return (True, "documents only since run %d (%d files: %s); doc_tests green in run %d on %s"
            % (g["n"], len(paths), ", ".join(paths[:5]) + (", …" if len(paths) > 5 else ""), s["n"], tree[:9]),
            {"since_run": g["n"], "since_tree": g["tree"], "run": s["n"], "paths": paths[:20], "tests": tests})


def review_waiver(state, facts, tree, policy, weakened):
    """Return the measured waiver payload, or None when review remains due."""
    if state.get("mode") != "guarded" or mode_setting(policy, "guarded", "review") != "by_files":
        return None
    limit = mode_setting(policy, "guarded", "review_free_max_files", 20)
    if type(limit) is not int or not 1 <= limit <= 20 or not tree or weakened != []:
        return None
    review, ver, score = state["review"], state["verify"], state["weight"]
    if (review.get("status") != "not_started" or review.get("passes") != 0 or review.get("findings")
            or state.get("planner_request") or batch_on(state) or score.get("unknown") != []):
        return None
    axes = score.get("axes") or {}
    if any(type(axes.get(k)) is not int or axes[k] not in (0, 1) for k in weight.AXES):
        return None
    if (not facts["a"][0] or not facts["b"][0] or ver.get("status") != "passing"
            or ver.get("e2e") not in ("passing", "not_applicable") or ver.get("e2e_tree") != tree
            or not any(full_suite(r) and r.get("exit") == 0 and r.get("tree") == tree for r in ver["runs"])):
        return None
    diff = facts.get("diff")
    if not isinstance(diff, list) or any(not isinstance(d.get("path"), str) or not d["path"] for d in diff):
        return None
    count = len({d["path"] for d in diff})
    return {"files": count, "limit": limit, "tree": tree} if count <= limit else None


def review_next_action(state, waiver=None):
    """What follows the last verdict — also after `batch off`, which changes what
    a blockers_open verdict asks for: a full pass in batch, a scoped re-review outside."""
    if waiver is not None:
        return "/rr-ship (review waived, changed files %d, limit %d)" % (waiver["files"], waiver["limit"])
    status = state["review"].get("status")
    if status == "blockers_open":
        if batch_on(state):
            return ("fix every BLOCKER and HIGH as one parallel batch, 'state.py verify --scope all "
                    "--after-fix \"…\"', then a full review pass again")
        return "fix the blockers, 'state.py verify --scope all --after-fix \"…\"', one scoped re-review"
    if status in VERDICT_STATUS.values():
        return "/rr-ship (the Simplify question, then close)"
    return next_action_for(state)
