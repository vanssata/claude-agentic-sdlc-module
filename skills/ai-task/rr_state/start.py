"""start: the `weight` and `start` commands -- the six axes and a mode from weight.json, and the task started under them with the scope guard armed.

shell: cmd_weight, parse_declares, cmd_start, topic_picks, record_start_picks, read_plan_doc, store_plan_doc, start_amend, amend_one_step, gained_items
core: WORKFLOWS, arm_scope
"""
# pylint: disable=protected-access  # cmd_weight, cmd_start and start_amend call fs._split_files, which partition.json assigns to fs
# pylint: disable=unused-argument  # cmd_weight takes the same arguments as every command, rt included (uniform cli dispatch)
import contextlib
import hashlib
import json
import os
import re
import shlex
import sys

from rr_state import fs, journal, task, locks, dialog, labels, report, profile, handoff, choices, park
from rr_state import ledger as rr_ledger
from rr_state import questions as rr_questions
from rr_state import policy as rr_policy
from rr_state import runtime as rr_runtime

# sensors.py and weight.py sit beside state.py; the entry puts that directory on sys.path.
try:
    import sensors                        # measurement only; it never writes this file
except ImportError:                       # an old install that shipped state.py alone
    sensors = None
try:
    import weight                         # pure computation; it writes nothing
except ImportError:
    weight = None

WORKFLOWS = ["feature", "bugfix", "refactoring", "hotfix", "investigation"]


def discover_pins(root, files, policy, steps=None, tests=()):
    coverage = (policy.get("axes") or {}).get("coverage") or {}
    if sensors is None:
        return {}, "scope: pins skipped — sensor unavailable"
    pins, reason = sensors.scope_pins(root, files, steps or [], coverage, tests)
    if reason:
        return {}, "scope: pins skipped — " + reason
    return pins, "scope: +%d pinned (%s)" % (len(pins), ", ".join(pins)) if pins else ""


def cmd_weight(args, root, rt=rr_runtime.Runtime()):
    """Six axes and a mode from weight.json. Read-only, and it needs no task:
    the weight is what decides how a task is run, so it comes before one."""
    if weight is None:
        fs.die("weight.py is missing beside state.py: reinstall the plugin")
    try:
        policy, path = weight.load_policy(root)
    except (OSError, ValueError, RecursionError) as exc:
        fs.die("cannot read the weight table: %s" % exc)
    if args.mirror:
        policies = os.path.join(root, ".ai", "policies")
        if not os.path.isdir(policies):
            fs.die("%s has no .ai/policies/: the mirror is written beside the project's own table"
                % root)
        target = os.path.join(policies, "weight.md")
        tmp = "%s.%d.tmp" % (target, os.getpid())
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(weight.mirror(policy))
            os.replace(tmp, target)
        except OSError as exc:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            fs.die("cannot write %s: %s" % (target, exc))
        print(target)
        return
    files = fs._split_files(args.files)
    if not files:
        fs.die("weight needs --files: the declared files are what it measures")
    declared = {}
    for item in args.declare:
        m = re.match(r"^(\w+)=(\d{1,3}):(.*\S.*)$", item, re.S)
        if not m:
            fs.die("--declare %r: write axis=n:\"evidence\" — a declaration without its evidence is not one"
                % item)
        declared[m.group(1)] = (int(m.group(2)), m.group(3).strip())
    try:
        pins, notice = discover_pins(root, files, policy)
        result = rr_policy.weigh(root, files, declared, args.goal, policy, pins=pins)
    except ValueError as exc:
        fs.die(str(exc))
    except (TypeError, AttributeError) as exc:     # a table whose values have the wrong shape
        fs.die("%s is malformed: %s" % (path[-1] if os.path.isfile(path[-1]) else path[0], exc))
    if args.json:
        out = dict(result.as_dict(), policy=path[0])
        if notice:
            out.update(scope_pins=list(pins), scope_notice=notice)
        if result.documents_only is not None:
            out["documents_only"] = result.documents_only
        print(json.dumps(out, indent=2, ensure_ascii=False))
    else:
        print(weight.render(result, long=args.long))
        if notice:
            print(notice)


def arm_scope(state):
    """The legacy view the scope guard (hooks/guard/scope.py) reads (D2): stage implementation and one
    step holding every file of the task, for as long as the task is open."""
    state["current_stage"] = "implementation"
    state["approved_plan"] = {"ref": "inline", "current_step_id": "task", "steps": [{
        "step_id": "task", "description": state.get("goal"), "allowed_files": task.task_files(state),
        "forbidden_files": [path + "/*" for path in state.get("scope_pins", [])],
        "forbidden_reason": "not part of this task",
        "required_tests": list(state.get("tests") or []), "status": "in_progress"}]}


def parse_declares(items):
    declared = {}
    for item in items or []:
        m = re.match(r"^(\w+)=(\d{1,3}):(.*\S.*)$", item, re.S)
        if not m:
            fs.die("--declare %r: write axis=n:\"evidence\" — a declaration without its evidence is not one"
                % item)
        declared[m.group(1)] = (int(m.group(2)), m.group(3).strip())
    return declared


def cmd_start(args, root, rt=rr_runtime.Runtime()):
    """The task, its weight and its mode in one call; the scope guard is armed."""
    if args.check_stale:
        existing = task.in_flight(root, rt=rt)
        if existing:
            park.offer_stale(root, existing, rr_policy.weight_policy(root), rt)
        return
    if args.human and (not args.amend or not args.files or args.tests or args.after or args.why):
        fs.die("--human needs --amend --files +a without --why, --tests or --after")
    if (args.step or args.after) and not args.amend:
        fs.die("--step and --after belong to 'start --amend --step <id>': they widen one step of the task in flight")
    if args.amend:
        if args.plan_doc:
            fs.die("--plan-doc belongs to the start of a task: --amend only widens the task in flight")
        for flag, given in (("--choice", args.choice), ("--from-topic", args.from_topic)):
            if given:
                fs.die("%s belongs to the start of a task: --amend only widens the task in flight; set a choice "
                       "with 'state.py choice set <kind>=<value> --by <name> --why <text>'" % flag)
        start_amend(args, root, rt=rt)
        return
    missing = [flag for flag, value in (("--goal", args.goal), ("--workflow", args.workflow),
                                        ("--files", args.files)) if not value]
    if missing:
        fs.die("start needs %s (or --amend to widen the task in flight)" % ", ".join(missing))
    if args.workflow not in WORKFLOWS:
        fs.die("workflow must be one of: %s" % ", ".join(WORKFLOWS))
    try:
        with locks.slot_lock(root):
            start_new(args, root, rt)
    except (OSError, ValueError, RecursionError) as exc:
        fs.die("cannot start a task: %s" % exc)


def start_new(args, root, rt):
    existing = task.load(root, required=False, claim=False, rt=rt)
    if existing and existing.get("current_stage") != "done":
        park.offer_stale(root, existing, rr_policy.weight_policy(root), rt)
        fs.die("task %s is in flight: resume it with /rr-build or start a separate task in another checkout "
               "or git worktree. Finish it with 'state.py close', widen it with 'state.py start --amend' "
               "or park it from your terminal with 'state.py park --by <name>'." % existing.get("task_id"))
    dialog.sync_dialog(root, rt=rt)
    files, tests = fs._split_files(args.files), fs._split_files(args.tests)
    if not files:
        # An empty list would arm a scope guard that allows everything.
        fs.die("--files must name at least one file or glob the task may touch")
    if fs.current_tree(root) is None:
        fs.die("start needs a git repository: the two facts close decides by are measured on its tree")
    plan_bytes = read_plan_doc(args.plan_doc) if args.plan_doc else None
    carried = topic_picks(root, args.from_topic) if args.from_topic else {}
    flags = [choices.parse_choice_flag(item) for item in args.choice]
    policy = rr_policy.weight_policy(root)
    table = rr_policy.batch_policy(policy, strict=True)      # a malformed section is refused here, not at status
    if args.batch and args.no_batch:
        fs.die("--batch and --no-batch exclude each other")
    if args.batch and not args.by:
        fs.die("--batch needs --by \"<who asked for the batch loop>\": it is journaled with its author")
    batch = {"on": False, "by": None, "why": None, "since": None}
    if args.batch:
        batch = {"on": True, "by": args.by, "why": args.why or None, "since": fs.now()}
    elif not args.no_batch and table["default"]:
        batch = {"on": True, "by": "weight.json batch.default", "why": None, "since": fs.now()}
    # Steps may run side by side (workers, or the batch loop), so shared files order them in every
    # task; without the batch loop a step that omits `after` waits for the step before it.
    steps = task.parse_steps(args.steps, args.plan_file, chain=not batch["on"])
    pins, notice = discover_pins(root, files, policy, steps, tests)
    for step in steps:
        step["files"].extend(path for path, owners in pins.items() if step["id"] in owners)
    implied = task.order_shared_files(steps, not batch["on"])
    task.check_steps(steps, implied, not batch["on"])
    concrete = [f for f in files if not any(c in f for c in "*?[")]
    try:
        result = rr_policy.weigh(root, concrete, parse_declares(args.declare), args.goal, policy,
                       [f for f in files if f not in concrete], pins=pins)
    except ValueError as exc:
        fs.die(str(exc))
    except (TypeError, AttributeError) as exc:
        fs.die("the weight table is malformed: %s" % exc)
    mode, override = result.mode, None
    if args.mode:
        if args.mode not in rr_policy.MODES:
            fs.die("--mode takes one of: %s" % ", ".join(rr_policy.MODES))
        if not args.by:
            fs.die("--mode needs --by \"<who>\": an override is journaled with its author")
        if args.mode == mode:
            args.mode = None              # the weight already says so: nothing to override
    via = None
    if args.mode:
        if rr_policy.MODES.index(args.mode) < rr_policy.MODES.index(mode):
            via, why = dialog.human_route(root, allow_dialog=True, rt=rt)
            if via is None:
                decision = dialog.offer_decision(
                    root, None, "human_set", "Mode",
                    "%s\nThe task's weight says mode %s. Lower it to %s (by %s)? A lower mode means lighter checks "
                    "and a lighter review." % (fs.one_line(args.goal, 300), mode, args.mode, args.by),
                    [{"kind": "choice", "effect": "keep", "label": "Keep mode %s" % mode},
                     {"kind": "command", "label": labels.state_label(root, sys.argv[1:])}], "start --mode", rt=rt)
                cmd = "python3 %s --root %s start … --mode %s --by %s" % (
                    shlex.quote(fs.ENTRY), shlex.quote(root), args.mode, shlex.quote(args.by))
                what = "lowering the mode from %s to %s" % (mode, args.mode)
                fs.die(dialog.human_refusal(what, cmd, why, decision and decision["id"])
                       or "APPROVAL_REFUSED — %s is a human's decision. Run it in your own terminal:\n  %s\n"
                       "Refused because %s." % (what, cmd, why), 5)
        override = {"from": mode, "to": args.mode, "by": args.by, "why": args.why, "ts": fs.now()}
        mode = args.mode
    if args.slug is not None:
        import memory_format              # pylint: disable=import-outside-toplevel
        if args.task_id:
            fs.die("--slug and --task-id both name the id: pass one", 2)
        if not memory_format.SLUG_RE.match(args.slug):
            fs.die("--slug takes 3-24 characters of [a-z0-9] words joined by '-', not %r" % args.slug, 2)
    task_id = task.valid_task_id(args.task_id) if args.task_id else task.next_task_id(root, args.goal, args.slug)
    park.show_parked(root, task_id)
    base_tree = fs.current_tree(root)
    state = {
        "schema": task.SCHEMA, "task_id": task_id, "goal": args.goal, "workflow": args.workflow,
        "mode": mode, "weight": dict(result.as_dict(), lines=weight.render(result).split("\n"),
                                     tree=base_tree, computed_at=fs.now(), rescores=[], operations=[]),
        "mode_override": override, "stage": "build", "files": files, "tests": tests,
        "steps": steps, "amendments": [], "findings": [], "batch": batch,
        "diff": {"base_tree": base_tree, "base_commit": fs.safe_sensor(sensors.head_commit, root)},
        "gate": None, "owner_runtime": rt.name if rt.name in rr_runtime.RUNTIMES else None,
        "owner_session": task.session_owner(rt.name),
        "created": fs.now(), "created_at": fs.now(), "history": [], "choices": {},
    }
    baseline_turn = fs.read_session(root).get("prompt_count")
    if type(baseline_turn) is int and baseline_turn > 0:
        state["initial_prompt_count"] = baseline_turn
    if result.documents_only is not None:
        state["weight"]["documents_only"] = result.documents_only
    if rr_ledger.ledger_exists(root):
        # The ledger is per project: a task mirrors only the lines after its start.
        state["dialog"] = {"ledger_pos": rr_ledger.ledger_size(root)}
    state["plan_doc"] = store_plan_doc(root, task_id, args.plan_doc, plan_bytes) if plan_bytes else None
    task.apply_defaults_v7(state)
    if pins:
        state["scope_pins"] = list(pins)
        state["files"] = files + list(pins)
        state["amendments"].append(dict(ts=fs.now(), kind="pin", added=list(pins),
                                        why="matching tests and goldens", steps=pins))
    if steps:
        # The first step whose dependencies are done — steps[0] in a plan without `after`.
        next(iter(task.ready_steps(state)), steps[0]).update(status="in_progress", tree_before=base_tree)
    arm_scope(state)
    state["next_action"] = rr_policy.next_action_for(state)
    journal.emit(root, state, "task_started", fs.one_line(args.goal, 200),
         dict({"goal": args.goal, "workflow": args.workflow, "mode": mode, "schema": task.SCHEMA},
              **({"plan_doc": state["plan_doc"]} if state["plan_doc"] else {})), rt=rt)
    journal.emit(root, state, "weight_set", "W %d → %s" % (result.w, result.mode),
         {"w": result.w, "mode": result.mode, "axes": result.axes, "hints": result.hints,
          "unknown": result.unknown}, rt=rt)
    if override:
        journal.emit(root, state, "mode_set", "%s -> %s by %s" % (override["from"], mode, args.by),
             dict({"from": override["from"], "to": mode, "by": args.by, "why": args.why},
                  **(dict(via=via, **dialog.pick_data(dialog.DIALOG_PICK[0])) if via else {})),
             actor="human" if rr_policy.MODES.index(mode) < rr_policy.MODES.index(override["from"]) else "agent", rt=rt)
    journal.emit(root, state, "tier_set", "%s (mode %s, compat)" % (rr_policy.MODE_TIER[mode], mode),
         {"tier": rr_policy.MODE_TIER[mode], "mode": mode, "w": result.w}, rt=rt)
    if batch["on"]:
        journal.emit(root, state, "batch_set", "on by %s" % batch["by"],
             {"on": True, "by": batch["by"], "why": batch["why"], "via": None, "review_passes": 0, "suite_runs": 0}, rt=rt)
    if notice:
        # Split long lists before the journal's 4 KiB limit drops the payload.
        group = []
        for path in pins:
            if group and len(json.dumps(group + [path]).encode()) > 3000:
                journal.emit(root, state, "scope_pins", "pinned files", dict(kind="pin", added=group), rt=rt)
                group = []
            group.append(path)
        journal.emit(root, state, "scope_pins", "pinned files" if pins else notice,
                     dict(kind="pin", added=group), rt=rt)
    record_start_picks(root, state, args, carried, flags, rt)
    handoff.set_resume_point(state, rt=rt)
    handoff.write_handoff(root, state, "start", rt=rt)
    task.save(root, state, starting=True)
    report.write_task_md(root, state)
    print(weight.render(result))
    if notice:
        print(notice)
    if override:
        print("mode: %s (override of %s by %s)" % (mode, override["from"], args.by))
    for later, earlier, shared in implied:
        print("ordered: %s after %s (shares %s)" % (later, earlier, shared))
    if batch["on"]:
        print("batch: on by %s · review %s passes · suite %s runs · %s at once on %s"
              % (batch["by"], table["review_rounds_max"], table["max_suite_runs"], table["parallel"], table["tier"]))
    advice = int((policy.get("rules") or {}).get("steps_advice_over", 8))
    if len(steps) > advice:
        print("advice: %d steps, over %d — fewer, larger steps cost fewer handoffs (not a gate)"
              % (len(steps), advice))
    print("%s started: %s · %d files in scope · %s"
          % (task_id, mode, len(task.task_files(state)), os.path.relpath(fs.task_md_path(root, state), root)))
    if state["plan_doc"]:
        print("plan: %s (from %s, sha256 %s)" % (state["plan_doc"]["path"], state["plan_doc"]["from"],
                                                 state["plan_doc"]["sha256"][:12]))
    print("next: %s" % state["next_action"])
    profile.advise(state, rt=rt)


def read_plan_doc(source):
    """The bytes of the written plan: a file anywhere (Claude Code keeps its plan under ~/.claude/plans/) or
    stdin for '-'. Missing, unreadable, empty or non-UTF-8 is refused here, before any state is written."""
    name = "stdin" if source == "-" else source
    try:
        if source == "-":
            data = sys.stdin.buffer.read()
        else:
            with open(source, "rb") as fh:
                data = fh.read()
    except OSError as exc:
        fs.die("--plan-doc %s: cannot be read (%s)" % (name, exc.strerror or exc))
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        fs.die("--plan-doc %s: not UTF-8 text" % name)
    if not text.strip():
        fs.die("--plan-doc %s: the plan is empty" % name)
    return data


def store_plan_doc(root, task_id, source, data):
    """Copy the plan to .ai/reports/<task-id>/plan.md (never moving the source) and return the state entry.
    Only task.md lives in the database; every other report, plan.md too, is a file in both storage modes."""
    dest = os.path.join(root, ".ai", "reports", task_id, "plan.md")
    same = source != "-" and os.path.exists(dest) and os.path.samefile(source, dest)
    if not same:
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        tmp = "%s.%d.tmp" % (dest, os.getpid())
        try:
            with open(tmp, "wb") as fh:
                fh.write(data)
            os.replace(tmp, dest)
        except OSError as exc:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            fs.die("--plan-doc: cannot write %s (%s)" % (os.path.relpath(dest, root), exc.strerror or exc))
    return {"path": os.path.relpath(dest, root), "sha256": hashlib.sha256(data).hexdigest(),
            "from": "stdin" if source == "-" else source}


def topic_picks(root, slug):
    """The choices dict of a topic's keyed answers; a topic with no questions file is refused."""
    path = fs.questions_path(root, None, slug)
    if not os.path.isfile(path):
        fs.die("--from-topic %s: there is no %s" % (slug, os.path.relpath(path, root)), 2)
    return choices.picks_of_questions(rr_questions.parse_questions(path)[1])


def record_start_picks(root, state, args, carried, flags, rt):
    """The picks a task starts with: a topic's keyed answers (D13), then --choice flags, which win."""
    by = args.by or os.environ.get("USER") or "unknown"
    for kind in choices.START_KINDS:
        entry = carried.get(kind) or {}
        if entry.get("value"):
            choices.record_pick(root, state, kind, entry["value"], entry.get("by") or by, "topic", "topic:%s" % args.from_topic,
                           rt, default_requested=entry.get("default_requested", False), why="start --from-topic")
        for scope, value in sorted((entry.get("stages") or {}).items()):
            choices.record_pick(root, state, kind, value, entry.get("by") or by, "topic", "topic:%s" % args.from_topic, rt,
                           scope=scope, why="start --from-topic")
    for kind, value in flags:
        choices.record_pick(root, state, kind, value, by, "start", "start --choice", rt, why="start --choice")


def resolve_amended_request(root, state, request):
    """Retire only the premise for the changed revision, keeping its numbered audit trail."""
    qid = request.get("question_id")
    if qid:
        path = fs.questions_path(root, state, None)
        with locks.question_lock(path):
            lines, questions = rr_questions.parse_questions(path)
            for item in questions:
                if item["id"] == qid and rr_questions.is_pending(item) and item["answer_at"] is not None:
                    lines[item["answer_at"]] = rr_questions.answer_line(
                        "X", "Superseded by amendment of " + request["step_id"], "planner", "self")
                    rr_questions.write_questions(path, lines)
                    _, questions = rr_questions.parse_questions(path)
                    break
            rr_questions.set_pending(root, state, questions, path)
        for decision in rr_ledger.read_decisions(root)["open"]:
            if decision.get("question_id") == qid:
                dialog.settle_decision(root, decision["id"], "superseded")
    task.resolve_planner_request(state)


def start_amend(args, root, rt=rr_runtime.Runtime()):
    """R25: the task's files grow in place, journaled, never back to a plan."""
    if args.human:
        session = fs.read_session(root)
        count = session.get("prompt_count")
        turn = session.get("last_prompt_at")
        sid = session.get("last_prompt_session")
        expected = os.environ.get(rr_policy.PREFERENCE_ENV.get(rt.name, ""))
        current = task.load(root, claim=False, rt=rt)
        created = current.get("created_at")
        if (type(count) is not int or count <= current.get("initial_prompt_count", 0)
                or not isinstance(turn, str) or not created
                or not created <= turn <= fs.now() or session.get("runtime") != rt.name
                or not expected or sid == "unknown" or sid != expected):
            fs.die("--human needs a recorded human turn in this task and session")
        args.why = "human request, turn %d" % count
    if args.after and not args.step:
        fs.die("--after needs --step <id>: an after edge belongs to one step")
    if args.step:
        amend_one_step(args, root, rt=rt)
        return
    state = task.load_v7(root, rt=rt)
    added = [f.lstrip("+").strip() for f in fs._split_files(args.files)]
    added = [f for f in added if f]
    if not added or not (args.why or "").strip():
        fs.die("--amend needs --files \"+a,+b\" and --why \"<why the task needs them>\"")
    new = [f for f in added if f not in state["files"]]
    if not new:
        print("scope unchanged: %s already in the task" % ", ".join(added))
        return
    state["files"] += new
    request = state.get("planner_request") or {}
    if request and task.step_revision(state, request.get("step_id")) != request.get("revision"):
        resolve_amended_request(root, state, request)
        handoff.set_resume_point(state, rt=rt)
        handoff.write_handoff(root, state, "amend", rt=rt)
    change = dict(added=new, why=args.why, kind="human" if args.human else "other")
    state["amendments"].append(dict(change, ts=fs.now()))
    arm_scope(state)
    journal.emit(root, state, "scope_change", "+%s — %s" % (", ".join(new), fs.one_line(args.why, 200)),
         change, rt=rt)
    task.save(root, state)
    report.write_task_md(root, state)
    print("scope amended: +%s (%d files in scope)" % (", ".join(new), len(task.task_files(state))))


def amend_one_step(args, root, rt=rr_runtime.Runtime()):
    """R11: one step not yet done gains files, tests and `after` edges; the task's scope follows.
    Every refusal comes before task.save, so a refused amend writes nothing."""
    state = task.load_v7(root, rt=rt)
    if not state["steps"]:
        fs.die("task %s has no steps: widen it with 'state.py start --amend --files \"+a\" --why \"…\"'"
               % state.get("task_id"))
    files, tests, after = (fs._split_files(v) for v in (args.files, args.tests, args.after))
    if not (files or tests or after) or not (args.why or "").strip():
        fs.die("--amend --step %s needs --files, --tests or --after (\"+a,+b\"), and --why "
               "\"<why the step needs them>\"" % args.step)
    before = task.task_files(state)
    gained, implied = task.amend_step(state["steps"], args.step, files, tests, after, rr_policy.batch_on(state))
    if not any(gained.values()):
        items = gained_items(dict(files=files, tests=tests, after=after), plain=True)
        print("step %s unchanged: %s already there" % (args.step, ", ".join(items)))
        return
    request = state.get("planner_request") or {}
    if request and task.step_revision(state, request.get("step_id")) != request.get("revision"):
        resolve_amended_request(root, state, request)
        handoff.set_resume_point(state, rt=rt)
        handoff.write_handoff(root, state, "amend", rt=rt)
    added = [p for p in task.task_files(state) if p not in before]
    text = " · ".join(gained_items(gained))
    why = fs.one_line(args.why, 200)
    state["amendments"].append({"ts": fs.now(), "added": added, "why": args.why, "step": args.step,
                                "kind": "human" if args.human else "other",
                                "files": gained["files"], "tests": gained["tests"], "after": gained["after"],
                                "implied": [list(edge) for edge in implied]})
    arm_scope(state)
    journal.emit(root, state, "scope_change", "%s: %s — %s" % (args.step, text, why),
         {k: v for k, v in state["amendments"][-1].items() if k != "ts"}, rt=rt)
    task.save(root, state)
    report.write_task_md(root, state)
    print("step %s amended: %s (%d files in scope)" % (args.step, text, len(task.task_files(state))))
    for later, earlier, shared in implied:
        print("ordered: %s after %s (shares %s)" % (later, earlier, shared))
    waits = [(args.step, dep) for dep in gained["after"]] + [(l, e) for l, e, _ in implied]
    for later, dep in waits:
        waiting = next(s for s in state["steps"] if s["id"] == later)
        if waiting["status"] == "in_progress" and any(
                s["id"] == dep and s["status"] != "done" for s in state["steps"]):
            print("note: %s is in progress and now waits for %s, which is not done: 'steps --ready' leaves it "
                  "out until %s is done" % (later, dep, dep))


def gained_items(gained, plain=False):
    """The words of a step amend: '+files a, b', '+tests t', '+after s9' — or, plain, 'a', 'after s9'."""
    out = []
    for key in ("files", "tests", "after"):
        if gained.get(key):
            names = ", ".join(e.lstrip("+") for e in gained[key])
            out.append(("after %s" % names if key == "after" else names) if plain else "+%s %s" % (key, names))
    return out
