"""choices: the workers, research, simplify and architect picks of a work item -- their keys, the questions that ask them, how a project default, a pick and a stage resolve, and the one writer of state.choices.

shell: tier_names, architect_models, changed_files, record_pick, record_answer, record_cap, parse_pick, parse_choice_flag
core: KINDS, NO_STAGE, STAGES, SET_VALUES, START_KINDS, FIRST, HERE, RESEARCH, SIMPLIFY, ARCHITECT, ASSIGN_RE, parse_key, key_for, options_for, question_text, pick_of, letter_for, put, picks_of_questions, open_keys, box_of, resolve
"""
import hashlib
import json
import re

from rr_state import fs, journal
from rr_state import questions as rr_questions

KINDS = ("workers", "research", "simplify", "architect")
NO_STAGE = ("simplify", "architect")             # asked once per task, no stage values
STAGES = ("intent", "spec", "plan", "build", "close")
SET_VALUES = {"workers": ("on", "off", "every"), "research": ("on", "off"), "simplify": ("run", "skip", "done"),
              "architect": ("on", "off")}
START_KINDS = ("workers", "research", "architect")        # what `start --choice` takes
FIRST = {"A": ("on", False), "B": ("off", False), "C": ("every", False), "D": ("on", True)}   # key `workers`
HERE = {"A": ("on", None), "B": ("off", None), "C": ("on", "rest")}                          # key `workers.<stage>`
RESEARCH = {"A": "on", "B": "off"}
SIMPLIFY = {"A": "run", "B": "skip"}
ARCHITECT = {"A": ("on", False), "B": ("off", False), "C": ("on", True)}                   # key `architect`


def parse_key(key):
    """(kind, stage) of a question key, or None for a key this module does not know."""
    kind, _, stage = (key or "").partition(".")
    if kind in NO_STAGE and not stage:
        return kind, None
    if kind == "workers" and (not stage or stage in STAGES):
        return kind, stage or None
    if kind == "research" and stage in STAGES:
        return kind, stage
    return None


def key_for(kind, stage, per_stage=False):
    """workers -> `workers`, or `workers.<stage>` when it is the per-stage re-ask; research -> `research.<stage>`;
    simplify and architect have no stage variant."""
    return "%s.%s" % (kind, stage) if kind == "research" or (kind == "workers" and per_stage and stage) else kind


def options_for(key):
    """The (letter, text) options of a keyed question (spec section Keyed questions, Dialog texts)."""
    kind, stage = parse_key(key)
    if kind == "workers" and stage is None:
        return [("A", "Workers for the whole task"), ("B", "Current model for the whole task"),
                ("C", "Ask me at every stage"),
                ("D", "Workers for the whole task, and make it this project's default")]
    if kind == "workers":
        return [("A", "Workers for this stage"), ("B", "Current model for this stage"),
                ("C", "Workers for the rest of the task")]
    if kind == "research":
        return [("A", "Run deep research for this stage"), ("B", "Skip it")]
    if kind == "architect":
        return [("A", "The strongest model for this task"), ("B", "The STRONG model for this task"),
                ("C", "The strongest model for this task, and make it this project's default")]
    return [("A", "Simplify"), ("B", "Skip")]


def tier_names(profile):
    """(BALANCED, FAST) model names from the installed profile's tiers; the tier word when the profile has none."""
    tiers = (profile or {}).get("tiers") if isinstance((profile or {}).get("tiers"), dict) else {}
    return tuple(fs.one_line(((tiers.get(t) or {}).get("model")) or t, 60) for t in ("BALANCED", "FAST"))


def _model_name(model):
    """A model without the `[1m]` context suffix, one line; None when there is none."""
    return fs.one_line(re.sub(r"\[1m\]$", "", model), 60) if isinstance(model, str) and model.strip() else None


def architect_models(profile):
    """Return the STRONG and strongest launch models. Version 2 preserves the architect's context suffix;
    legacy profiles keep their original display. Unknown models collapse to STRONG. Never raises."""
    tiers = (profile or {}).get("tiers") if isinstance((profile or {}).get("tiers"), dict) else {}
    strong, expert = (tiers.get(t) if isinstance(tiers.get(t), dict) else {} for t in ("STRONG", "EXPERT"))
    off = _model_name(strong.get("model"))
    on = _model_name(expert.get("architect_model_with_fable")) or _model_name(expert.get("model"))
    if (profile or {}).get("routing_version") == 2 and expert.get("architect_model_with_fable"):
        on = fs.one_line(expert["architect_model_with_fable"], 60)
    return {"off": off, "on": on} if off and on else {"off": "STRONG", "on": "STRONG"}


def question_text(key, slug, cap, models, architect):
    """The dialog text of a keyed question; `models` is tier_names(), `architect` is architect_models()."""
    kind, stage = parse_key(key)
    if kind == "architect":
        return ("Which model designs %s? The architect agent runs on %s (the plan's strongest) or on %s (STRONG)."
                % (slug, architect["on"], architect["off"]))
    if kind == "workers":
        return ("Workers for %s%s? Up to %d parallel light-model workers (%s writes code, %s reads) do the work; "
                "every decision stays with this session." % ("the %s of " % stage if stage else "", slug, cap, *models))
    if kind == "research":
        return ("Deep research before the %s of %s? Up to %d parallel %s readers; this session writes the "
                "conclusions." % (stage, slug, cap, models[1]))
    return ("Simplify the change before close? Edits stay inside the task's files and its own lines; the suite "
            "runs again.")


def pick_of(key, letter):
    """(kind, scope, value, default_requested) a letter of a keyed question means, None for a letter that means
    nothing (X, a letter past the options, an unknown key). scope is the stage a per-stage value applies to."""
    parsed = parse_key(key)
    if parsed is None:
        return None
    kind, stage = parsed
    if kind == "workers" and stage is None:
        return (kind, None, FIRST[letter][0], FIRST[letter][1]) if letter in FIRST else None
    if kind == "workers":
        if letter not in HERE:
            return None
        value, rest = HERE[letter]
        return (kind, None if rest else stage, value, False)
    if kind == "research":
        return (kind, stage, RESEARCH[letter], False) if letter in RESEARCH else None
    if kind == "architect":
        return (kind, None, ARCHITECT[letter][0], ARCHITECT[letter][1]) if letter in ARCHITECT else None
    return (kind, None, SIMPLIFY[letter], False) if letter in SIMPLIFY else None


def letter_for(key, value, whole):
    """The letter of a keyed question that means `value` for a `choice set`: `whole` for a pick without --stage.
    A letter that asks for the project default is never chosen. None when no letter means it (`every` on a stage
    question, `done` of simplify)."""
    letters = [letter for letter in "ABCD" if (pick_of(key, letter) or ())[2:] == (value, False)]
    if not letters:
        return None
    return letters[-1 if whole else 0]         # only a workers stage question has two: this stage, the rest of the task


def put(box, kind, value, scope=None, meta=None, default_requested=False, tree=None):
    """The one mutation of a choices dict, shared by the state and by a topic's questions file."""
    entry = box.setdefault(kind, {})
    meta = meta or {}
    if kind == "simplify":
        entry.update(value=value, **meta)
        if value == "run":
            entry.update(tree_before=tree, tree_after=None, files_changed=[])
        return
    if scope:
        entry.setdefault("stages", {})[scope] = value
        entry["by"] = meta.get("by") or entry.get("by")           # the last name to pick, for the displays
        return
    entry["stages"] = {}                                           # a whole-task value supersedes the stage values
    entry.update(value=value, **meta)
    if kind in ("workers", "architect"):
        entry["default_requested"] = bool(default_requested)


def picks_of_questions(questions):
    """A choices dict from the keyed questions of a file that were answered with a letter, in file order."""
    box = {}
    for question in questions:
        if question.get("key") and question["choice"] and question["choice"] != "X":
            pick = pick_of(question["key"], question["choice"])
            if pick:
                put(box, pick[0], pick[2], pick[1], {"by": question["answered_by"], "via": question["via"]}, pick[3])
    return box


def open_keys(questions):
    """({key: question id} pending, {key: question id} answered with X): a key in either is not asked again."""
    pending, free = {}, {}
    for question in questions:
        if not question.get("key"):
            continue
        if rr_questions.is_pending(question):
            pending[question["key"]] = question["id"]
        elif question["choice"] == "X":
            free[question["key"]] = question["id"]
    return pending, free


def box_of(state):
    """The choices dict a state resolves from: {} with no task, {"upgrade": True} for a task started before the
    picks existed (no `choices` key), else the state's own."""
    if state is None:
        return {}
    return state["choices"] if isinstance(state.get("choices"), dict) else {"upgrade": True}


def resolve(kind, stage, settings, box, plan_free=False, architect=None, session=None):
    """{value, source, by, ask}: what applies to `kind` at `stage`. `ask` is the question key to ask, else None.
    Order: a pick (the stage's, then the task's) -> a task started before the picks (off) -> the plan (free: off)
    -> session -> the project default (on/off) -> ask. Workers `every` asks a per-stage question; research asks at
    every stage under ask; simplify and architect ask once. Architect: equal models (off, `plan:same`, no
    question; even over a pick, since there is nothing to choose) -> a pick -> upgrade (off) -> the project
    setting -> ask; a task started before the picks without a pick keeps `upgrade`; `plan_free` does not apply
    to it."""
    entry = box.get(kind) or {}
    by = entry.get("by") or "-"
    if kind == "architect" and architect and architect["on"] == architect["off"] and not (box.get("upgrade") and not entry):
        return {"value": "off", "source": "plan:same", "by": "profile", "ask": None}
    stage_value = (entry.get("stages") or {}).get(stage) if kind not in NO_STAGE else None
    if stage_value:
        return {"value": stage_value, "source": "pick:%s" % stage, "by": by, "ask": None}
    value = entry.get("value")
    if value and value != "every":
        return {"value": value, "source": "pick", "by": by, "ask": None}
    if value == "every":
        return {"value": None, "source": "pick:every", "by": by, "ask": key_for(kind, stage, True)}
    if box.get("upgrade"):
        return {"value": "skip" if kind == "simplify" else "off", "source": "upgrade", "by": "-", "ask": None}
    if plan_free and kind not in NO_STAGE:
        return {"value": "off", "source": "plan:free", "by": "profile", "ask": None}
    preference = (session or {}).get("values", {}).get(kind)
    if preference and kind != "architect" and settings.get("ask_scope") != "task":
        return {"value": preference, "source": session["source"], "by": session["by"], "ask": None}
    setting = settings.get(kind)
    if setting in ("on", "off"):
        on = {"simplify": "run"}.get(kind, "on")
        return {"value": on if setting == "on" else ("skip" if kind == "simplify" else "off"),
                "source": "project:%s" % setting, "by": "workers.json", "ask": None}
    return {"value": None, "source": "ask", "by": "-", "ask": key_for(kind, stage)}


def changed_files(root, before, after):
    """The files that differ between two trees, [] when either is unknown."""
    if not before or not after:
        return []
    return [line for line in fs.run_text(root, ["git", "diff", "--name-only", before, after]).split("\n") if line]


def record_pick(root, state, kind, value, by, via, source, rt, scope=None, default_requested=False, tree=None, why=""):
    """The sole writer of state.choices. Mutates `state` and journals `choice_set`; the caller saves."""
    box = state.setdefault("choices", {"upgrade": True})
    meta = {"stage": state.get("current_stage"), "by": by, "via": via, "at": fs.now(), "source": source}
    if kind == "simplify":
        meta = {k: meta[k] for k in ("by", "via", "at")}
        tree = tree or (fs.current_tree(root) if value in ("run", "done") else None)
        if value == "done":
            entry = box.get("simplify") or {}
            if entry.get("value") != "run":
                fs.die("simplify=done follows simplify=run: nothing was run to finish")
            meta.update(tree_after=tree, files_changed=changed_files(root, entry.get("tree_before"), tree))
    put(box, kind, value, scope, meta, default_requested, tree)
    journal.emit(root, state, "choice_set", "%s%s=%s by %s%s" % (kind, "." + scope if scope else "", value, by,
                                                                 " — " + fs.one_line(why, 120) if why else ""),
                 {"kind": kind, "value": value, "stage": state.get("current_stage"), "scope": scope, "source": source,
                  "by": by, "via": via}, actor="human" if via == "file" else "agent", rt=rt)


def record_answer(root, state, question, by, via, rt):
    """A keyed question's answer, from the picker, prose, the file or the terminal: the pick it means. An X: free
    answer, a letter that means nothing, or an unkeyed question records nothing. Returns the pick, else None."""
    if not question.get("key") or not question.get("choice"):
        return None
    pick = pick_of(question["key"], question["choice"])
    if pick is None:
        return None
    kind, scope, value, default = pick
    record_pick(root, state, kind, value, by, via, "pick:%s" % question["id"], rt, scope=scope, default_requested=default,
           why=question["question"])
    return pick


def record_cap(state, cap):
    """The cap `choice ask` printed, kept for the displays that cannot read the profile."""
    if isinstance(state.get("choices"), dict):
        state["choices"]["cap"] = {"n": cap["n"], "from": cap["from"]}


ASSIGN_RE = re.compile(r"^([a-z]+)=([a-z]+)$")


def parse_pick(text):
    """`workers=on` -> (kind, value); a refusal text for anything else."""
    found = ASSIGN_RE.match(text or "")
    if not found or found.group(1) not in SET_VALUES:
        fs.die("choice set takes <kind>=<value> with a kind of %s, not %r" % (", ".join(KINDS), text), 2)
    if found.group(2) not in SET_VALUES[found.group(1)]:
        fs.die("%s takes %s, not %r" % (found.group(1), ", ".join(SET_VALUES[found.group(1)]), found.group(2)), 2)
    return found.group(1), found.group(2)


def parse_choice_flag(text):
    """One `start --choice workers=on|off|every`, `research=on|off` or `architect=on|off`; the refusal names what is accepted."""
    found = ASSIGN_RE.match(text or "")
    if not found or found.group(1) not in START_KINDS or found.group(2) not in SET_VALUES[found.group(1)]:
        fs.die("--choice takes workers=on|off|every, research=on|off or architect=on|off, not %r" % text, 2)
    return found.group(1), found.group(2)


def design_digest(stage, work, intent, questions, facts):
    answers = [(q["id"], q["question"], q["choice"], q["text"], dict(q["options"]).get(q["choice"]))
               for q in questions]
    data = json.dumps([stage, work, intent, answers, facts], ensure_ascii=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def architect_hold(runtime, mode, novelty, questions, required):
    pending = [q["id"] for q in questions if rr_questions.is_pending(q)]
    if pending:
        return "pending questions: " + ",".join(pending)
    if runtime == "codex" and not required and mode not in ("full", "full_irreversible") and novelty != 2:
        return "codex: %s, novelty %s" % (mode or "unweighed", novelty if novelty is not None else "unknown")
    return None
