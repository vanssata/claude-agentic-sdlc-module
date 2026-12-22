"""questions_cmd: the question file's commands -- ask, answer, the sync of hand edits, and the gate closed from its own answer line.

shell: append_asked, cmd_ask, default_command, announce_pick, refresh_task_md, topic_pick, apply_answers, cmd_answer, sync_answers, cmd_questions, close_gate_from_file, choice_context, choice_line, cmd_choice, choice_show, choice_ask, offer_choice_dialog, choice_set, answer_pending, settle_decisions, set_topic_pick
"""
import contextlib
import json
import os
import secrets
import shlex
import sys

from rr_state import choices, dialog, fs, gate, handoff, journal, locks, report, task
from rr_state import ledger as rr_ledger
from rr_state import policy as rr_policy
from rr_state import profile
from rr_state import questions as rr_questions
from rr_state import runtime as rr_runtime


def append_asked(root, state, path, asked, stage, by, gate_name, topic, rt=rr_runtime.Runtime()):
    """Write `asked` (dicts of question, options, recommend, context, key) to the questions file and, for a task,
    journal them and refresh its pending cache and handoff. Returns (the new ids, every question of the file)."""
    new_ids = []
    with locks.question_lock(path):
        lines, existing = rr_questions.parse_questions(path)
        while lines and not lines[-1].strip():
            lines.pop()
        lines = rr_questions.with_preamble(path, lines, topic or state["task_id"])
        kind = "G" if gate_name else "Q"
        number = max([q["number"] for q in existing if q["kind"] == kind] or [0])
        for item in asked:
            number += 1
            item["id"] = "%s%d" % (kind, number)
            if gate_name:
                item["question"] = "%s (gate: %s)" % (item["question"], gate_name)
            new_ids.append(item["id"])
            lines.extend(rr_questions.question_block(item, stage, by))
        rr_questions.write_questions(path, lines)
        lines, questions = rr_questions.parse_questions(path)
    if state is not None:
        premise = asked[0].get("premise_step") if len(asked) == 1 else None
        if premise:
            request = state.get("planner_request") or {"step_id": premise,
                "revision": task.step_revision(state, premise), "reason": "premise_disproved",
                "assumption": asked[0]["question"], "evidence": asked[0]["context"]}
            request.update(question_id=new_ids[0], assumption=asked[0]["question"], evidence=asked[0]["context"])
            state["planner_request"] = request
            handoff.set_resume_point(state, rt=rt)
        for item in asked:
            journal.emit(root, state, "question_asked", "%s: %s" % (item["id"], item["question"]),
                 {"id": item["id"], "options": [letter for letter, _ in item["options"]],
                  "recommended": item["recommend"], "gate": gate_name}, rt=rt)
        rr_questions.set_pending(root, state, questions, path)
        handoff.write_handoff(root, state, "stage", rt=rt)
        task.save(root, state)
    return new_ids, questions


def cmd_ask(args, root, rt=rr_runtime.Runtime()):
    if args.gate:
        # A gate the agent can author is a gate the agent can have signed: the
        # human would approve whichever G was pending last.
        fs.die("a gate is requested by 'state.py close' in full mode, not by ask")
    state = None if args.topic else task.load(root, rt=rt)
    premise = getattr(args, "premise_step", None)
    if premise is not None:
        if args.topic or args.batch or not premise or not (args.question or "").strip() or not (args.context or "").strip():
            fs.die("--premise-step needs a question and --context evidence, without --batch or --topic")
        if rr_policy.read_workers(root)[0].get("adaptive") != "on":
            fs.die("--premise-step requires adaptive workers")
        step = next((s for s in state.get("steps") or [] if s["id"] == premise), None)
        if not task.step_revision(state, premise) or (step and step.get("status") == "done"):
            fs.die("--premise-step requires an unfinished step")
        request = state.get("planner_request") or {}
        if request and (request.get("step_id") != premise or request.get("question_id")):
            fs.die("a planner request is already pending")
    path = fs.questions_path(root, state, args.topic)
    stage = "intent" if args.topic else state["current_stage"]
    asked = []
    if args.batch:
        try:
            with open(args.batch, encoding="utf-8") as fh:
                batch = json.load(fh)
        except (OSError, ValueError, RecursionError) as exc:
            fs.die("cannot read batch file %s (%s)" % (args.batch, exc))
        if not isinstance(batch, list) or not batch:
            fs.die("the batch file must contain a non-empty JSON array")
        for item in batch:
            if not isinstance(item, dict):
                fs.die("every batch item must be an object with question and options")
            options = item.get("options") or []
            if not all(isinstance(o, dict) and "key" in o and "text" in o for o in options):
                fs.die("every option needs a key and a text (%r)" % item.get("question"))
            asked.append({"question": item.get("question"),
                          "options": [(o["key"], o["text"]) for o in options],
                          "recommend": item.get("recommend"), "context": item.get("context")})
    else:
        if not args.question:
            fs.die("ask takes a question, or --batch FILE.json")
        options, letters = [], "ABCDEFGHIJKLMNOPQRSTUVW"
        for option in args.option:
            # Collapsed first: a key is only recognisable once the value is one
            # line, and one line is what the file will hold either way.
            option = fs.one_line(option)
            if len(options) >= len(letters):
                fs.die("a question takes at most %d options" % len(letters))
            head = rr_questions.OPTION_INPUT_RE.match(option)
            if head:
                options.append((head.group(1), head.group(2).strip()))
                continue
            labelled = rr_questions.OPTION_HEAD_RE.match(option)
            if labelled:
                # "1: one" or "aa: one" is a key the I2 grammar cannot parse, not
                # an option whose text happens to start that way.
                fs.die("an option key is one letter A–W, not %r" % labelled.group(1))
            options.append((letters[len(options)], option))
        asked.append({"question": args.question, "options": options,
                      "recommend": args.recommend, "context": args.context})
        if premise:
            asked[-1]["premise_step"] = premise
    for item in asked:
        if not item["question"]:
            fs.die("every question needs a question line")
        if len(item["options"]) < 2:
            fs.die("a question needs at least two options (%r has %d)"
                % (item["question"], len(item["options"])))
        keys = [key for key, _ in item["options"]]
        # An option the I2 grammar cannot parse would round-trip as no option at
        # all, and the answer to it would be recorded as free text (R1).
        for key in keys:
            if not rr_questions.OPTION_KEY_RE.match(key):
                fs.die("an option key is one letter A–W, not %r" % key)
        if len(set(keys)) != len(keys):
            fs.die("option keys must be distinct (%s)" % ", ".join(keys))
        for _, text in item["options"]:
            if text.endswith(" (recommended)"):
                fs.die("an option text cannot end with ' (recommended)' — use --recommend")
        if item["recommend"] and item["recommend"] not in keys:
            fs.die("--recommend %s is not one of the options (%s)"
                % (item["recommend"], ", ".join(keys)))

    new_ids, questions = append_asked(root, state, path, asked, stage, args.by, args.gate, args.topic, rt=rt)
    relative = os.path.relpath(path, root)
    print("%s asked → %s" % (" ".join(new_ids), relative))
    pending = [q for q in questions if rr_questions.is_pending(q)]
    for line in rr_questions.render_prose([q for q in pending if q["id"] in new_ids]):
        print(line)
    if len(pending) > len(new_ids):
        print("%d pending: %s" % (len(pending), ", ".join(q["id"] for q in pending)))
    for item in asked if state is not None else []:
        # A question with at most three options fits the dialog beside "Not now";
        # a longer one stays on the file route (R36.3).
        if len(item["options"]) <= 3:
            dialog.offer_decision(root, state, "question", item["id"],
                           "%s%s" % (item["question"], "\ncontext: %s" % item["context"] if item.get("context") else ""),
                           [{"kind": "choice", "effect": "defer", "label": "Not now — leave it pending"}] +
                           [{"kind": "choice", "effect": "answer", "answer": key,
                             "label": "%s — %s" % (key, fs.one_line(text, 100)),
                             "description": "%s%s" % (fs.one_line(text, 300),
                                                      " (recommended)" if key == item.get("recommend") else "")}
                            for key, text in item["options"]], "ask", rt=rt, question_id=item["id"])
    if fs.ai_unattended():
        # The literal line an unattended launcher greps for (R5).
        print("WAITING_FOR_ANSWERS %s %s" % (relative, " ".join(new_ids)))


def default_command(root, kind, value):
    """The human's command that writes the project default (rr-setup's setup.py, beside this skill), for this project."""
    setup = os.path.join(os.path.dirname(os.path.dirname(fs.ENTRY)), "rr-setup", "setup.py")
    return "python3 %s workers --set %s=%s --root %s" % (shlex.quote(setup), kind, value, shlex.quote(root))


def refresh_task_md(root, state):
    """task.md shows the picks; it is rewritten only for a task that has any."""
    if state.get("choices"):
        report.write_task_md(root, state)


def announce_pick(root, pick, in_flight):
    """Option D of workers, option C of architect (a project default): state.py never writes workers.json; it
    prints the command to run."""
    if pick and pick[3]:
        print("DEFAULT_REQUESTED %s=%s — %s: %s" % (pick[0], pick[2], "run it after the task closes" if in_flight else "run it now",
                                                    default_command(root, pick[0], pick[2])))


def topic_pick(question):
    """The pick a topic's keyed question means (what announce_pick reads), None for an unkeyed or unanswered one."""
    return choices.pick_of(question["key"], question["choice"]) if question["key"] and question["choice"] else None


def apply_answers(lines, by_id, assignments, args, relative):
    for qid, choice, text in assignments:
        question = by_id.get(qid)
        if question is None:
            fs.die("no question %s in %s (have: %s)" % (qid, relative, ", ".join(by_id) or "none"))
        if question["kind"] == "G":
            fs.die("%s is a gate: run 'state.py approve' in your terminal or fill its [Answer]: line" % qid)
        letters = [letter for letter, _ in question["options"]]
        if question["other"]:
            letters.append("X")
        if choice is None:
            choice = "X" if question["other"] else None
        if choice not in letters:
            fs.die("%s: invalid choice %r (options: %s)" % (qid, choice, ", ".join(letters)))
        lines[question["answer_at"]] = rr_questions.answer_line(choice, text, args.by, args.via)


def cmd_answer(args, root, rt=rr_runtime.Runtime()):
    if getattr(args, "session", False):
        if args.via != "picker" or args.by is not None or args.topic or args.prose or not args.assignment:
            fs.die("session answers require answer --session --via picker <id>=A ...")
        return choice_session(args, root, rt)
    if args.via == "self" and not args.topic:
        fs.die("--via self records the model's own pick on a topic question (--topic SLUG); "
               "a task's question is the human's: relay their pick with --via picker or --via prose")
    if args.by is None:
        args.by = rt.name if args.via == "self" else (os.environ.get("USER") or "unknown")
    state = None if args.topic else task.load(root, rt=rt)
    path = fs.questions_path(root, state, args.topic)
    with locks.question_lock(path):
        lines, questions = rr_questions.parse_questions(path)
        if not questions:
            fs.die("no questions in %s" % os.path.relpath(path, root))
        by_id = {q["id"]: q for q in questions}
        assignments = []
        if args.prose:
            assignments = rr_questions.parse_prose(args.prose, by_id)
        for token in args.assignment:
            assignments.append(rr_questions.parse_assignment(token))
        if not assignments:
            fs.die("answer takes Q1=B …, or --prose \"1B 2A 3: text\"")
        keyed = [qid for qid, _, _ in assignments if (by_id.get(qid) or {}).get("key")]
        if args.via == "self" and keyed:
            fs.die("%s: a workers, research or architect pick is the human's, not the model's own: relay it with "
                   "--via picker or --via prose" % ", ".join(keyed))
        apply_answers(lines, by_id, assignments, args, os.path.relpath(path, root))
        rr_questions.write_questions(path, lines)
        lines, questions = rr_questions.parse_questions(path)
        by_id = {q["id"]: q for q in questions}
    if state is not None:
        for qid, _, _ in assignments:
            question = by_id[qid]
            # actor is derived from the route, never asserted by the caller:
            # `human` is reserved for the file route and the gate (I3).
            journal.emit(root, state, "question_answered", "%s = %s" % (qid, question["choice"]),
                 {"id": qid, "choice": question["choice"], "text": question["text"],
                  "via": args.via, "by": args.by}, actor="agent", rt=rt)
            announce_pick(root, choices.record_answer(root, state, question, args.by, args.via, rt), True)
        rr_questions.set_pending(root, state, questions, path)
        if (state.get("planner_request") or {}).get("question_id") in [qid for qid, _, _ in assignments]:
            task.resolve_planner_request(state)
            handoff.set_resume_point(state, rt=rt)
        handoff.write_handoff(root, state, "stage", rt=rt)
        task.save(root, state)
        refresh_task_md(root, state)
    else:
        for qid, _, _ in assignments:        # a topic's file is the record; only the default's command is owed
            announce_pick(root, topic_pick(by_id[qid]), False)
    pending = [q["id"] for q in questions if rr_questions.is_pending(q)]
    print("%s answered; %s" % (", ".join(qid for qid, _, _ in assignments),
                               ("still pending: " + ", ".join(pending)) if pending else "none pending"))


def sync_answers(root, state, path, lines, questions, args, rt=rr_runtime.Runtime()):
    """Pick up hand edits: a filled line with no trailer is a fresh answer, a
    line this command already wrote has one, so syncing twice changes nothing."""
    changed, gates = [], []
    for question in questions:
        if question["invalid"]:
            print("state.py: %s: invalid choice %r — it stays pending"
                  % (question["id"], question["invalid"]), file=sys.stderr)
            continue
        if question["kind"] == "G":
            # A gate is not answered, it is granted or rejected: a filled answer
            # on the open gate goes through the file route, and any other G block
            # is left exactly as it is rather than consumed.
            if (state is not None and question["id"] == task.open_gate(state)
                    and question["choice"] and not question["answered_by"] and not gates):
                if question["choice"] not in ("A", "B"):
                    # A gate has two answers. Free text — the likeliest thing a
                    # human writes into a question file — must not be read as a
                    # rejection with their own approving sentence as the reason.
                    print("state.py: %s is the approval gate: answer it A or B, not %r"
                          % (question["id"], question["text"] or question["choice"]),
                          file=sys.stderr)
                    continue
                gates.append(question)
            continue
        if question["choice"] is not None and not question["answered_by"]:
            lines[question["answer_at"]] = rr_questions.answer_line(
                question["choice"], question["text"], args.by, "file")
            changed.append(question)
    if not changed:
        return gates
    if state is not None:
        # Recording answers changes the task, so it takes ownership as ask does.
        task.claim_runtime(root, state, rt=rt)
    rr_questions.write_questions(path, lines)
    if state is not None:
        by_id = {q["id"]: q for q in rr_questions.parse_questions(path)[1]}
        for question in changed:
            if question["kind"] == "G":
                continue                          # the gate's file route is step 6's
            current = by_id[question["id"]]
            journal.emit(root, state, "question_answered", "%s = %s" % (current["id"], current["choice"]),
                 {"id": current["id"], "choice": current["choice"], "text": current["text"],
                  "via": "file", "by": args.by}, actor="human", rt=rt)
            announce_pick(root, choices.record_answer(root, state, current, args.by, "file", rt), True)
        if (state.get("planner_request") or {}).get("question_id") in [q["id"] for q in changed]:
            task.resolve_planner_request(state)
            handoff.set_resume_point(state, rt=rt)
            handoff.write_handoff(root, state, "stage", rt=rt)
    else:
        for question in changed:                  # a topic's file is the record; only the default's command is owed
            announce_pick(root, topic_pick(question), False)
    return changed + gates


def cmd_questions(args, root, rt=rr_runtime.Runtime()):
    state = None if args.topic else task.load(root, rt=rt)
    path = fs.questions_path(root, state, args.topic)
    if args.sync and fs.doc_target(path) is not None:
        fs.die("there is no task.md file to fill in a db storage mode: answer with `state.py answer`, "
               "or in the dialog; --sync reads hand edits of a file", 2)
    granted, touched = None, []
    with locks.question_lock(path) if args.sync else contextlib.nullcontext():
        lines, questions = rr_questions.parse_questions(path)
        if args.sync:
            touched = sync_answers(root, state, path, lines, questions, args, rt=rt)
        if state is not None and touched:
            # Persisted before the gate is evaluated, because a refusal there
            # exits 5 and never returns: the answers this sync already wrote
            # into the file must be in the state and the history too.
            # Only a sync that changed something writes at all — questions.pending
            # is a cache, and guard_pending re-parses the file anyway, so a read
            # (which /rr-status and the session-start hook both perform) never
            # races a command that is mid-write.
            _, questions = rr_questions.parse_questions(path)
            rr_questions.set_pending(root, state, questions, path)
            task.save(root, state)
        for question in [q for q in touched if q["kind"] == "G"]:
            granted = close_gate_from_file(root, state, question, args.by, rt=rt)
        if touched:
            _, questions = rr_questions.parse_questions(path)
            if state is not None:
                rr_questions.set_pending(root, state, questions, path)
                task.save(root, state)
                refresh_task_md(root, state)
    if granted is not None:
        print("gate %s by %s via the file" % ("approved" if granted else "rejected", args.by))
    shown = [q for q in questions if rr_questions.is_pending(q)] if args.pending else questions
    for line in rr_questions.render_questions(shown, args.format):
        print(line)


def close_gate_from_file(root, state, question, by, rt=rr_runtime.Runtime()):
    """R13: an [Answer]: filled into the gate's own question grants or rejects,
    but only behind a human turn in the session the plan was presented in — or
    AI_UNATTENDED, which says there is nobody to take one.

    The whole decision happens inside the questions lock and on a state re-read,
    because the human may be typing `reject` in their terminal in exactly these
    seconds: deciding before the lock and applying after it would overwrite them.
    """
    gate_id = question["id"]
    unattended = fs.ai_unattended()
    with locks.question_lock(fs.questions_path(root, state, None)):
        fresh = task.load(root, claim=False, rt=rt)
        if task.open_gate(fresh) != gate_id:
            # Somebody closed it between the parse and here: their outcome wins.
            return None
        state.clear()
        state.update(fresh)
        seen, why = (True, "") if unattended else dialog.human_turn(root, state)
        if not seen:
            cmd = "python3 %s --root %s approve --by %s" % (shlex.quote(fs.ENTRY), shlex.quote(root), shlex.quote(by))
            asked = dialog.human_refusal("'state.py approve'", cmd, why, dialog.open_approval_id(root, rt=rt))
            fs.die(asked + " Or fill the [Answer]: line, tell the session, and sync again." if asked else
                   "APPROVAL_REFUSED — %s. Fill the answer, tell the session, and sync again, or run "
                   "in your own terminal:\n  %s" % (why, cmd), 5)
        approved = question["choice"] == "A"
        session = fs.read_session(root)
        task.claim_runtime(root, state, rt=rt)
        state["human_approval"].update({
            "required": True, "granted": approved,
            "granted_by": by if approved else None,
            "granted_at": fs.now() if approved else None,
            "requested_at": None, "gate_id": None, "requested_session": None,
            "via": "file" if approved else None, "unattended": approved and unattended,
        })
        if approved:
            state["human_approval"]["rejected_at"] = None
        if approved:
            journal.record(state, "human_approval", "granted by %s via file" % by)
        else:
            state["next_action"] = "address the rejection: %s" % fs.one_line(question["text"])
            state["human_approval"]["rejected_at"] = fs.now()
            journal.record(state, "gate_rejected", "%s: %s" % (by, question["text"] or "no reason given"))
        handoff.write_handoff(root, state, "stage", rt=rt)
        task.save(root, state)                 # durable first: the answer line is derived
        # The evidence, recorded beside the outcome: this is the weakest of the
        # three routes, and an audit has to be able to see what it rested on.
        evidence = {"session": session.get("last_prompt_session"),
                    "at": session.get("last_prompt_at"), "unattended": unattended}
        journal.append_journal(root, state["task_id"], journal.journal_line(
            state["task_id"], "gate_approved" if approved else "gate_rejected",
            "human" if not unattended else "agent",
            state.get("current_stage"), "%s by %s via file" % (gate_id, by),
            {"by": by, "gate_id": gate_id, "via": "file", "unattended": unattended,
             "tty": False, "evidence": evidence}
            if approved else {"by": by, "gate_id": gate_id, "why": question["text"],
                              "via": "file", "evidence": evidence}, runtime=rt.name))
        gate.close_gate(root, state, gate_id, question["choice"], question["text"], by, "file")
        task.save(root, state)
    return approved


def session_first(settings):
    first = {}
    for kind, options in rr_policy.SESSION_OPTIONS.items():
        default = settings.get(kind)
        if kind == "simplify":
            default = {"on": "run", "off": "skip"}.get(default)
        first[kind] = settings.get("preselect", {}).get(kind, default if default in options else options[0])
    return first


def choice_session(args, root, rt):
    settings = rr_policy.read_workers(root)[0]
    path, identity = rr_policy.session_identity(root, rt.name, settings)
    answering = getattr(args, "session", False)
    if not path:
        if answering:
            fs.die("no active preference session")
        print("SESSION_CHOICES_TASK")
        return
    if rr_ledger.read_decisions(root)["open"]:
        fs.die("finish the pending dialog before session choices", 4)
    with locks.question_lock(path):
        if getattr(args, "reset", False):
            with contextlib.suppress(FileNotFoundError):
                os.unlink(path)
            print("SESSION_CHOICES_RESET")
            return
        data = rr_policy.stored_session(path, identity)
        if not data:
            if answering:
                fs.die("session questions expired")
            data = dict(identity, nonce=secrets.token_hex(8), first=session_first(settings),
                        values={}, by="", at="", deferred=False)
            fs.write_preferences(path, data)
        if data["deferred"] or getattr(args, "defer", False):
            if answering:
                fs.die("session questions deferred")
            if not data["deferred"]:
                data["deferred"] = True
                fs.write_preferences(path, data)
            print("SESSION_CHOICES_TASK")
            return
        questions = session_questions(data, rt.name)
        if answering:
            pending = {q["id"]: q["header"].lower() for q in questions}
            for assignment in args.assignment:
                qid, _, letter = assignment.partition("=")
                kind = pending.pop(qid, None)
                if not kind or letter not in ("A", "B"):
                    fs.die("expected a pending session question id and A or B")
                first = data["first"][kind]
                other = next(v for v in rr_policy.SESSION_OPTIONS[kind] if v != first)
                data["values"][kind] = first if letter == "A" else other
            data.update(by=os.environ.get("USER") or "unknown", at=fs.now())
            fs.write_preferences(path, data)
            questions = session_questions(data, rt.name)
    if questions:
        print("SESSION_CHOICES_ASK " + json.dumps({"questions": questions}, ensure_ascii=False))
    else:
        picks = " ".join("%s=%s" % (k, data["values"][k]) for k in rr_policy.SESSION_OPTIONS)
        print("SESSION_CHOICES %s by=%s at=%s" % (picks, data["by"], data["at"]))


def session_questions(data, runtime):
    prompts = {"workers": "Use parallel workers for implementation?", "research": "Run deep research?",
               "simplify": "Run a simplify pass before closing?",
               "commit": "Offer a separate commit decision after close? This never approves a commit."}
    questions = []
    for kind, values in rr_policy.SESSION_OPTIONS.items():
        if kind in data["values"]:
            continue
        first = data["first"][kind]
        other = next(v for v in values if v != first)
        questions.append({"id": "pref_%s_%s" % (data["nonce"], kind), "header": kind.title(),
                          "question": prompts[kind], "options": [
                              {"label": first + " (Recommended)", "description": "A. Use %s for this session." % first},
                              {"label": other, "description": "B. Use %s for this session." % other}]})
    return questions[:3 if runtime == "codex" else dialog.DECISIONS_MAX]


def choice_context(args, root, rt):
    """What every `choice` action reads: the task (None with --topic or none), its questions file, the project
    defaults, the cap with its source, and the tier names the dialog texts use."""
    topic = getattr(args, "topic", None)
    state = None if topic else task.load(root, required=False, claim=False, rt=rt)
    path = fs.questions_path(root, state, topic) if topic or state else None
    questions = rr_questions.parse_questions(path)[1] if path else []
    prof = profile.read_profile(rt=rt)
    cap = rr_policy.workers_cap(root, batch=bool(state and rr_policy.batch_on(state)), profile=prof,
                                runtime=rr_runtime.own_runtime(runtime=rt.name))
    for warning in cap.pop("warnings"):
        print(warning, file=sys.stderr)
    box = choices.picks_of_questions(questions) if topic else choices.box_of(state)
    settings = rr_policy.read_workers(root)[0]
    session = rr_policy.stored_session(*rr_policy.session_identity(root, rt.name, settings))
    for key in (*rr_policy.SESSION_SETTINGS, "preselect"):
        settings.pop(key, None)
    return {"topic": topic, "state": state, "path": path, "questions": questions, "cap": cap, "box": box,
            "settings": settings, "session": session, "models": choices.tier_names(prof), "architect": choices.architect_models(prof),
            "free": cap["from"].startswith("profile:") and "→off" in cap["from"],
            "slug": topic or (state or {}).get("task_id") or "this work"}


def choice_line(root, ctx, kind, res, stage=None):
    """The lines of a resolved pick: `CHOICE k=v source=… by=…` and what changes it. The change command carries
    `--stage` when the pick it changes is a stage's or the kind is per stage (research)."""
    out = ["CHOICE %s=%s source=%s by=%s" % (kind, res["value"] or "unresolved", res["source"], res["by"])]
    if res["source"] == "plan:same":
        out.append("this plan's strongest model is the STRONG one (%s), so there is nothing to choose" % ctx["architect"]["off"])
        return out
    if res["source"] == "plan:free":
        out.append("no workers or research on this plan (%s)" % ctx["cap"]["from"])
        return out
    if res["source"] == "upgrade":
        return out                                    # a task started before 4.6: its steps have no order to change
    scoped = stage if kind == "research" or res["source"] == "pick:%s" % stage else None
    values = "|".join(v for v in choices.SET_VALUES[kind] if not (scoped and v == "every"))
    out.append("change: python3 %s --root %s choice set %s=%s%s%s --by <name> --why <text>" % (
        shlex.quote(fs.ENTRY), shlex.quote(root), kind, values, " --stage %s" % scoped if scoped else "",
        " --topic %s" % ctx["topic"] if ctx["topic"] else ""))
    return out


def cmd_choice(args, root, rt=rr_runtime.Runtime()):
    {"show": choice_show, "ask": choice_ask, "set": choice_set, "session": choice_session, "complete": choice_complete}[args.choice_action](args, root, rt)


def choice_show(args, root, rt):
    ctx = choice_context(args, root, rt)
    stage = ctx["state"].get("current_stage") if ctx["state"] else "intent"
    stage = stage if stage in choices.STAGES else "build"
    shown = {kind: choices.resolve(kind, stage, ctx["settings"], ctx["box"], ctx["free"], ctx["architect"], ctx["session"])
             for kind in choices.KINDS}
    if args.json:
        print(json.dumps(dict(shown, cap=ctx["cap"], defaults=ctx["settings"], picks=ctx["box"],
                              legacy=bool(ctx["box"].get("upgrade"))), indent=2, ensure_ascii=False))
        return
    for kind, res in shown.items():
        print("%s: %s · source %s%s" % (kind, res["value"] or "ask", res["source"],
                                        " by %s" % res["by"] if res["by"] not in ("-", "") else ""))
    print("cap: %d (%s)%s" % (ctx["cap"]["n"], ctx["cap"]["from"],
                              " · clamped by %s" % ctx["cap"]["clamped_by"] if ctx["cap"]["clamped_by"] else ""))
    if ctx["box"].get("upgrade"):
        print("this task started before the picks existed: workers, research, simplify and architect are off and never asked")


def choice_ask(args, root, rt):
    kinds = args.kind.split(",")
    if not all(k in choices.KINDS for k in kinds) or (len(kinds) > 1 and any(k in choices.NO_STAGE for k in kinds)):
        fs.die("--kind takes workers, research, workers,research, simplify or architect (each of the last two alone), "
               "not %r" % args.kind, 2)
    ctx = choice_context(args, root, rt)
    state, stage = ctx["state"], args.stage
    digest = None
    if kinds == ["architect"]:
        hold, digest = architect_dispatch(root, args, ctx, rt)
        if hold:
            res = choices.resolve("architect", stage, ctx["settings"], ctx["box"], ctx["free"], ctx["architect"], ctx["session"])
            if not res["ask"]:
                print(choice_line(root, ctx, "architect", res, stage)[0])
            print("ARCHITECT_MODEL on=%s off=%s" % (ctx["architect"]["on"], ctx["architect"]["off"]))
            print("ARCHITECT_RUN no — " + hold)
            return
    if state is not None and isinstance(state.get("choices"), dict):
        task.claim_runtime(root, state, rt=rt)       # every ask below writes: a task handed to the other runtime is refused
    pending, free = choices.open_keys(ctx["questions"])
    results, items = [], []
    for kind in kinds:
        res = choices.resolve(kind, stage, ctx["settings"], ctx["box"], ctx["free"], ctx["architect"], ctx["session"])
        if state is not None and not ctx["box"].get("upgrade"):
            if res["source"].startswith("session:"):
                applied = ctx["box"].get("session", {})
                if applied.get("key") != ctx["session"]["key"]:
                    applied = {"key": ctx["session"]["key"], "source": res["source"], "by": res["by"], "values": {}}
                applied["values"][kind] = res["value"]
                ctx["box"]["session"] = applied
            elif not ctx["session"]:
                ctx["box"].pop("session", None)
        if res["source"] == "ask" and fs.ai_unattended():
            res = dict(res, value="skip" if kind == "simplify" else "off", source="unattended", by="-", ask=None)
        key = res["ask"]
        if key is None:
            lines = choice_line(root, ctx, kind, res, stage)
            entry = (ctx["box"].get(kind) or {}) if kind == "simplify" else {}
            if res["source"] == "unattended":
                lines.insert(1, "unattended run: the project has no default for %s, so it is %s" % (kind, res["value"]))
            elif kind == "simplify" and res["value"] == "run" and state is not None and not entry:
                choices.record_pick(root, state, kind, "run", res["by"], "default", res["source"], rt)
            elif kind == "simplify" and entry.get("value") == "run" and not entry.get("tree_after"):
                if entry.get("tree_before") and entry["tree_before"] == fs.current_tree(root):
                    lines.insert(1, "the simplify pass has not started: no file changed since the pick, so run it now")
                else:
                    lines.insert(1, "the simplify pass was already started: what remains is `verify --scope all` and "
                                    "`choice set simplify=done`; do not simplify again unless no edit was made")
            results.append((lines, None))
        elif key in pending:
            results.append((["CHOICE_ASK %s %s" % (pending[key], kind)], None))
        elif key in free:
            results.append((choice_line(root, ctx, kind, dict(res, source="unresolved", by="-"), stage) +
                            ["%s was answered in free text: record the pick with choice set" % free[key]], None))
        elif ctx["path"] is None:
            results.append((["CHOICE_UNRECORDED %s" % kind], None))
        else:
            item = {"question": choices.question_text(key, ctx["slug"], ctx["cap"]["n"], ctx["models"], ctx["architect"]),
                    "options": choices.options_for(key), "recommend": None, "context": None, "key": key}
            items.append(item)
            results.append((None, item))
    new, questions = [], []
    if items:
        new, questions = append_asked(root, state, ctx["path"], items, "intent" if ctx["topic"] else state["current_stage"],
                                      "choice ask", None, ctx["topic"], rt=rt)
    if state is not None and isinstance(state.get("choices"), dict):
        choices.record_cap(state, ctx["cap"])
        task.save(root, state)
        refresh_task_md(root, state)
    for lines, item in results:
        lines = lines or ["CHOICE_ASK %s %s" % (item["id"], item["key"].split(".")[0])]
        if kinds == ["architect"]:
            lines.insert(1, "ARCHITECT_MODEL on=%s off=%s" % (ctx["architect"]["on"], ctx["architect"]["off"]))
        for line in lines:
            print(line)
    if kinds == ["architect"]:
        waiting = new[0] if new else pending.get("architect")
        if waiting:
            print("ARCHITECT_RUN no — pending questions: " + waiting)
        elif "architect" in free:
            print("ARCHITECT_RUN no — unresolved model")
        else:
            print("ARCHITECT_RUN yes")
            if digest:
                print("ARCHITECT_INPUT " + digest)
    for line in rr_questions.render_prose([q for q in questions if q["id"] in new]):
        print(line)
    if state is not None and items:
        offer_choice_dialog(root, state, items, rt)
    if items and fs.ai_unattended():
        print("WAITING_FOR_ANSWERS %s %s" % (os.path.relpath(ctx["path"], root), " ".join(new)))


def offer_choice_dialog(root, state, items, rt):
    """One dialog call for every question this ask created (R6): a decision each, sent together."""
    if not dialog.dialog_on(root, runtime=rt.name):
        return
    decisions = []
    for item in items:
        options = [{"kind": "choice", "effect": "answer", "answer": key, "label": "%s — %s" % (key, fs.one_line(text, 100)),
                    "description": fs.one_line(text, 300)} for key, text in item["options"]]
        if len(options) < 4:
            options.insert(0, {"kind": "choice", "effect": "defer", "label": "Not now — leave it pending"})
        decision, why = dialog.open_decision(root, state, "question", item["id"], item["question"], options, "ask",
                                             rt=rt, question_id=item["id"])
        if decision is None:
            print("state.py: no dialog — %s" % why, file=sys.stderr)
            continue
        decisions.append(decision)
    if decisions:
        dialog.print_dialog(decisions, rt=rt)


def choice_set(args, root, rt):
    kind, value = choices.parse_pick(args.assignment)
    stage = args.stage
    if stage is not None and (kind in choices.NO_STAGE or value == "every" or stage not in choices.STAGES):
        fs.die("--stage takes one of %s, for workers=on|off or research=on|off (simplify and architect take none)"
               % ", ".join(choices.STAGES), 2)
    if not args.by.strip() or not args.why.strip():
        fs.die("choice set needs --by <name> and --why <text>: the pick is journaled with both", 2)
    if args.topic:
        set_topic_pick(args, root, rt, kind, value)
        return
    state = task.load(root, required=False, rt=rt)
    if state is None:
        fs.die("no task in flight: record the pick on a topic with --topic SLUG, or start the task with "
               "--choice %s=%s" % (kind, value))
    choices.record_pick(root, state, kind, value, args.by, "terminal", "choice set", rt, scope=stage, why=args.why)
    answered, questions = answer_pending(root, state, kind, value, stage, args.by, rt)
    if answered:
        rr_questions.set_pending(root, state, questions, fs.questions_path(root, state, None))
    handoff.write_handoff(root, state, "stage", rt=rt)
    task.save(root, state)
    refresh_task_md(root, state)
    settle_decisions(root, answered)
    print("CHOICE %s%s=%s source=choice set by=%s" % (kind, "." + stage if stage else "", value, args.by))


def answer_pending(root, state, kind, value, stage, by, rt):
    """The pending keyed questions a `choice set` pick answers, with the letter that means its value: a pick without
    --stage answers every one of its kind, a pick with --stage only the question keyed `<kind>.<stage>`. The answer
    line is the human's pick relayed (via prose); the pick itself was recorded once by the caller. Returns
    (the answered ids, every question of the file)."""
    path = fs.questions_path(root, state, None)
    answered = []
    with locks.question_lock(path):
        lines, questions = rr_questions.parse_questions(path)
        for question in questions:
            parsed = choices.parse_key(question["key"])
            if not parsed or parsed[0] != kind or not rr_questions.is_pending(question):
                continue
            if stage is not None and question["key"] != choices.key_for(kind, stage, per_stage=True):
                continue
            letter = choices.letter_for(question["key"], value, stage is None)
            if letter:
                lines[question["answer_at"]] = rr_questions.answer_line(letter, None, by, "prose")
                answered.append(question["id"])
        if answered:
            rr_questions.write_questions(path, lines)
            lines, questions = rr_questions.parse_questions(path)
    by_id = {q["id"]: q for q in questions}
    for qid in answered:
        journal.emit(root, state, "question_answered", "%s = %s" % (qid, by_id[qid]["choice"]),
                     {"id": qid, "choice": by_id[qid]["choice"], "text": by_id[qid]["text"], "via": "prose", "by": by},
                     actor="agent", rt=rt)
    return answered, questions


def settle_decisions(root, question_ids):
    """The open dialog decisions of the questions a `choice set` answered are settled: a later pick of one cannot
    overwrite the answer."""
    if not question_ids:
        return
    for decision in rr_ledger.read_decisions(root)["open"]:
        if decision.get("question_id") in question_ids:
            dialog.settle_decision(root, decision["id"], "answered")


def set_topic_pick(args, root, rt, kind, value):
    """choice set on a topic: the keyed question of that key takes the letter; a topic that never asked it gets
    the question, answered."""
    if kind == "simplify" or (kind == "research" and not args.stage):
        fs.die("a topic's pick is workers=on|off|every, workers=on|off --stage S, research=on|off --stage S "
               "or architect=on|off", 2)
    key = choices.key_for(kind, args.stage, per_stage=True)
    letter = {"on": "A", "off": "B", "every": "C"}[value]
    ctx = choice_context(args, root, rt)
    same = [q for q in ctx["questions"] if q["key"] and q["key"].split(".")[0] == kind]
    if not same or same[-1]["key"] != key:                       # the newest keyed question of the kind carries the pick
        asked = {"question": choices.question_text(key, ctx["slug"], ctx["cap"]["n"], ctx["models"], ctx["architect"]),
                 "options": choices.options_for(key), "recommend": None, "context": None, "key": key}
        append_asked(root, None, ctx["path"], [asked], "intent", "choice set", None, args.topic, rt=rt)
    with locks.question_lock(ctx["path"]):
        lines, questions = rr_questions.parse_questions(ctx["path"])
        target = [q for q in questions if q["key"] == key][-1]       # the one just asked, or the newest of the kind
        lines[target["answer_at"]] = rr_questions.answer_line(letter, None, args.by, "prose")
        rr_questions.write_questions(ctx["path"], lines)
    print("CHOICE %s=%s source=choice set by=%s" % (key, value, args.by))


def design_input(root, args, questions):
    base = os.path.join(root, "docs", "sdlc")
    intent = os.path.join(base, "intent", args.topic)
    spec = os.path.join(base, "specs", args.topic)
    text = fs.design_text(root, intent + ".md")
    if text is None:
        draft = fs.design_text(root, spec + ".md") or ""
        _, heading, body = ("\n" + draft).partition("\n## Intent\n")
        text = body.partition("\n## ")[0].partition("\n### Decisions taken")[0].strip() if heading else None
    facts = fs.design_text(root, spec + ".facts.md")
    return intent + ".architect.json", choices.design_digest(args.stage, args.work, text, questions, facts)


def choice_complete(args, root, _rt):
    path = fs.questions_path(root, None, args.topic)
    with locks.question_lock(path):
        questions = rr_questions.parse_questions(path)[1]
        record, digest = design_input(root, args, questions)
        if args.input != digest or any(rr_questions.is_pending(q) for q in questions):
            fs.die("architect inputs changed or questions pending: ask again")
        fs.save_design(record, digest)
    print("ARCHITECT_RECORDED " + digest)


def architect_dispatch(root, args, ctx, rt):
    state = ctx["state"]
    mode = state.get("mode") if state else args.mode
    novelty = state.get("weight", {}).get("axes", {}).get("novelty") if state else args.novelty
    hold = choices.architect_hold(rt.name, mode, novelty, ctx["questions"] if ctx["topic"] else [],
                                  args.project_requires_architect)
    if hold or not ctx["topic"]:
        return hold, None
    record, digest = design_input(root, args, ctx["questions"])
    try:
        last = json.loads(fs.design_text(root, record) or "{}")
    except ValueError:
        last = {}
    if isinstance(last, dict) and last.get("input") == digest and last.get("at"):
        return "input unchanged since " + str(last["at"]), None
    return None, digest
