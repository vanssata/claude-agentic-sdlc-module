"""cli: the argument parser and the dispatch -- the one place that resolves the runtime and builds the Runtime every command receives.

shell: BLOCKING_COMMANDS, MUTATING_COMMANDS, DIALOG_SYNC_COMMANDS, memory_parsers, note_parsers, storage_parsers, main
"""
import argparse
import os

from rr_state import brief, close, dialog, dialog_cmd, doc, fs, gate, gate_cmd, memory_cmd, note_cmd, policy, questions_cmd
from rr_state import ledger, park, prereview, report_cmd, review, start, steps, storage_cmd, task, verify
from rr_state import runtime as rr_runtime

# A pending question stops a stage from moving; it never stops a command that
# records, reads or answers (R3). close --abandon is exempt: abandoning a task is
# how an unanswerable question is closed.
BLOCKING_COMMANDS = {"step-start", "step-done", "approve", "close", "verify"}

# The commands that change the task. Only these take ownership of it: reading a
# task from the other runtime, or writing a note about it, is not a handoff.
MUTATING_COMMANDS = {"step-start", "step-done", "ask", "answer", "close", "start", "verify", "review", "batch", "choice",
                     "pre-review"}
# What prunes decision.json and mirrors consent.jsonl first (R36.14, R36.24):
# every command that changes something; status and consent stay read-only.
DIALOG_SYNC_COMMANDS = MUTATING_COMMANDS | {"approve", "reject", "decision"}


def memory_parsers(sub):
    p = sub.add_parser("recall", help="what the record holds about these files, within a token budget")
    p.add_argument("--files", default=""); p.add_argument("--budget", type=int)
    p.add_argument("--kinds", default=""); p.add_argument("--all-risks", dest="all_risks", action="store_true")
    p.add_argument("--offset", type=int, default=0); p.add_argument("--json", action="store_true")
    p.add_argument("--goal", default="")
    p.set_defaults(func=memory_cmd.cmd_recall)
    p = sub.add_parser("memory", help="the compact project record (docs/local-memory.md)")
    p.set_defaults(func=memory_cmd.cmd_memory)
    msub = p.add_subparsers(dest="memory_action", required=True)
    m = msub.add_parser("status"); m.add_argument("--json", action="store_true")
    m = msub.add_parser("enable"); m.add_argument("--author"); m.add_argument("--period", choices=["month", "quarter", "year"])
    m.add_argument("--index", choices=["none", "sqlite"])
    m.add_argument("--share", choices=["git", "local"])
    msub.add_parser("disable")
    m = msub.add_parser("export"); m.add_argument("ids", nargs="*"); m.add_argument("--pending", action="store_true")
    m = msub.add_parser("verify"); m.add_argument("ids", nargs="*"); m.add_argument("--all", action="store_true")
    m.add_argument("--range"); m.add_argument("--fresh-clone", dest="fresh_clone", action="store_true")
    m.add_argument("--json", action="store_true")
    m = msub.add_parser("show"); m.add_argument("id"); m.add_argument("--md", action="store_true")
    m.add_argument("--json", action="store_true"); m.add_argument("--entry")
    m = msub.add_parser("search"); m.add_argument("query", nargs="?", default="")
    for flag in ("--kind", "--by", "--file", "--task", "--since", "--until"):
        m.add_argument(flag)
    m.add_argument("--limit", type=int, default=20); m.add_argument("--offset", type=int, default=0)
    m.add_argument("--json", action="store_true")
    m = msub.add_parser("risk"); rsub = m.add_subparsers(dest="risk_action", required=True)
    r = rsub.add_parser("add"); r.add_argument("--title", required=True); r.add_argument("--where", default="")
    r.add_argument("--label", required=True); r.add_argument("--what", required=True)
    r.add_argument("--likely"); r.add_argument("--fix"); r.add_argument("--status", default="open")
    r = rsub.add_parser("close"); r.add_argument("rkey"); r.add_argument("--status", required=True)
    r.add_argument("--why", required=True)
    m = msub.add_parser("risks"); m.add_argument("--status", choices=["open", "ticketed", "accepted", "fixed", "all"],
                                                 default="open")
    m.add_argument("--md", action="store_true"); m.add_argument("--json", action="store_true")
    m = msub.add_parser("migrate"); g = m.add_mutually_exclusive_group(required=True)
    g.add_argument("--report", action="store_true"); g.add_argument("--apply", action="store_true")
    g.add_argument("--move-logs", dest="move_logs", action="store_true")
    m.add_argument("--risks", action="store_true"); m.add_argument("--confirm-delete", dest="confirm_delete")
    msub.add_parser("rebuild")
    m = msub.add_parser("cleanup"); m.add_argument("ids", nargs="*"); m.add_argument("--all", action="store_true")
    m.add_argument("--confirm-delete", dest="confirm_delete")
    m = msub.add_parser("restore"); m.add_argument("ids", nargs="*"); m.add_argument("--all", action="store_true")
    m = msub.add_parser("pack"); m.add_argument("--period", required=True)
    m.add_argument("--confirm-delete", dest="confirm_delete")
    m = msub.add_parser("redact"); m.add_argument("rid"); m.add_argument("--field", required=True)
    m.add_argument("--why", required=True)


def note_parsers(sub):
    p = sub.add_parser("note", help="durable notes of the project, kept outside git (docs/notes.md)")
    p.set_defaults(func=note_cmd.cmd_note)
    nsub = p.add_subparsers(dest="note_action", required=True)
    n = nsub.add_parser("put", help="add a note, or a new revision of one (--rev, the revision you read)")
    n.add_argument("name"); n.add_argument("--file", help="a file in the memory format, or - for stdin")
    n.add_argument("--type", choices=note_cmd.TYPES); n.add_argument("--description"); n.add_argument("--body")
    n.add_argument("--files", help="the files the note is about, \"a,b\""); n.add_argument("--rev")
    n = nsub.add_parser("show", help="one note, with its revision; --history lists every revision")
    n.add_argument("name"); n.add_argument("--rev"); n.add_argument("--history", action="store_true")
    n.add_argument("--json", action="store_true")
    n = nsub.add_parser("search", help="notes that hold every word; no words lists them")
    n.add_argument("words", nargs="*"); n.add_argument("--type", choices=note_cmd.TYPES)
    n.add_argument("--all", action="store_true", help="retracted notes too")
    n.add_argument("--limit", type=int, default=20); n.add_argument("--offset", type=int, default=0)
    n.add_argument("--json", action="store_true")
    n = nsub.add_parser("retract", help="withdraw a note and keep its history")
    n.add_argument("name"); n.add_argument("--why", required=True)
    n = nsub.add_parser("status", help="the database, the copies and the counts")
    n.add_argument("--json", action="store_true")
    for verb, what in (("bind", "make a feedback note's description a rule"), ("unbind", "remove a rule")):
        n = nsub.add_parser(verb, help="the human's, from a terminal or as the command they picked: %s" % what)
        n.add_argument("name"); n.add_argument("--sha", help="the first 12 hex characters of the rule text's sha256")
    n = nsub.add_parser("import", help="read Claude memory files (--from DIR, --archive FILE) into notes; --check writes nothing")
    n.add_argument("--from", dest="source", help="a Claude memory directory of Markdown files")
    n.add_argument("--archive", help="the sqlite file of claude-memory-archive")
    n.add_argument("--check", action="store_true", help="write nothing; exit 0 only when every source note is imported and identical")
    n = nsub.add_parser("export", help="write one memory-format file per live note into a directory outside the project")
    n.add_argument("--out", required=True, help="the directory; outside every checkout, or ignored by git")
    nsub.add_parser("verify", help="check the database, the hashes and the copies; read-only")
    nsub.add_parser("rebuild", help="the human's, from a terminal: restore the database from the copies")
    n = nsub.add_parser("erase", help="the human's, from a terminal: remove a note for good")
    n.add_argument("name"); n.add_argument("--confirm-delete", dest="confirm_delete")
    n.add_argument("--backups", action="store_true", help="also remove the old databases kept by rebuild")


def storage_parsers(sub):
    p = sub.add_parser("storage", help="where the task record is kept (docs/storage.md)")
    p.set_defaults(func=storage_cmd.cmd_storage)
    ssub = p.add_subparsers(dest="storage_action", required=True)
    s = ssub.add_parser("show", help="the mode, the store, the database, the backups, the remote")
    s.add_argument("--json", action="store_true")
    s.add_argument("--check", action="store_true", help="PRAGMA quick_check on the database; a problem exits 3")
    s = ssub.add_parser("export", help="read the record out of the active store, byte for byte")
    what = s.add_mutually_exclusive_group(required=True)
    what.add_argument("--task", help="one task's record")
    what.add_argument("--handoff", action="store_true"); what.add_argument("--consent", action="store_true")
    what.add_argument("--all", action="store_true")
    s.add_argument("--what", help="with --task: task.md, journal, state, docs or all (default all)")
    s.add_argument("--log", help="with --task: one log of the task, instead of --what")
    s.add_argument("--grep", help="with --log: keep the lines that match this regular expression")
    s.add_argument("--tail", type=int, help="with --log: keep the last N lines")
    s.add_argument("--out", default="-", help="a directory, or - for stdout (default); inside the project only "
                                              "for a git-ignored path")
    s = ssub.add_parser("doc", help="a file an agent authors under .ai/reports/<id>/: put it in, or show it")
    dsub = s.add_subparsers(dest="doc_action", required=True)
    d = dsub.add_parser("put", help="store a document of the task (task.md is refused)")
    d.add_argument("--task", required=True); d.add_argument("--name", required=True)
    d.add_argument("--from", dest="source", required=True, help="a file, or - for stdin")
    d = dsub.add_parser("show", help="print a document of the task")
    d.add_argument("--task", required=True); d.add_argument("--name", required=True)
    s = ssub.add_parser("set", help="the human's: change the mode when no data moves, else exit 9 naming migrate")
    s.add_argument("mode", help="files-local, files-shared-light, files-shared-full, db-local or db-shared")
    s = ssub.add_parser("migrate", help="move the record between stores: a dry run, or --apply (the human's)")
    s.add_argument("--to", help="the target mode")
    s.add_argument("--apply", action="store_true", help="run it: backup, copy, verify, flip, move")
    s.add_argument("--resume", action="store_true", help="finish an unfinished migration")
    s.add_argument("--abort", action="store_true", help="drop an unfinished migration that has not flipped yet")
    s = ssub.add_parser("sync", help="db-shared: push the record to the Postgres remote and pull the other clones'")
    only = s.add_mutually_exclusive_group()
    only.add_argument("--push-only", dest="push_only", action="store_true", help="push, do not pull")
    only.add_argument("--pull-only", dest="pull_only", action="store_true", help="pull, do not push")
    only.add_argument("--status", action="store_true", help="what is pending and the last batch; no network")
    s.add_argument("--timeout", type=float, help="seconds for the connection and each statement (default 5, or "
                                                  "sync.timeout_s of .ai/local/storage.json)")


def main():
    # description: the first line of state.py's docstring, which argparse printed as __doc__ before the split
    parser = argparse.ArgumentParser(
        description="Task state for /rr-build — the small, machine-readable record of one task.")
    parser.add_argument("--root", default=".", help="project directory (default: search upwards for .ai/)")
    parser.add_argument("--runtime", choices=rr_runtime.RUNTIMES,
                        help="overrides AI_RUNTIME and detection for this call")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("doc", help="check a new specification")
    p.add_argument("action", choices=["check"])
    p.add_argument("--kind", required=True, choices=["spec"])
    p.add_argument("path")
    p.add_argument("--research", action="store_true")
    p.set_defaults(func=doc.cmd_doc)

    p = sub.add_parser("step-start", help="mark a step as handed to a worker: it leaves 'steps --ready'")
    p.add_argument("step_id")
    p.add_argument("--reset", action="store_true",
                   help="start a step already dispatched again (its worker fell); the first tree_before is kept")
    p.set_defaults(func=steps.cmd_step_start)

    p = sub.add_parser("step-done"); p.add_argument("step_id")
    p.add_argument("--force", action="store_true",
                   help="accepted for older callers; it forces nothing")
    p.set_defaults(func=steps.cmd_step_done_v7)

    who = os.environ.get("USER") or "unknown"
    p = sub.add_parser("ask"); p.add_argument("question", nargs="?")
    p.add_argument("--option", action="append", default=[]); p.add_argument("--recommend")
    p.add_argument("--context", default=""); p.add_argument("--gate")
    p.add_argument("--batch"); p.add_argument("--topic"); p.add_argument("--by", default="")
    p.add_argument("--premise-step")
    p.set_defaults(func=questions_cmd.cmd_ask)

    p = sub.add_parser("answer"); p.add_argument("assignment", nargs="*")
    p.add_argument("--session", action="store_true", help="relay keyed session preferences from the picker")
    p.add_argument("--prose"); p.add_argument("--by", default=None)
    # `file` is not offered: it is what --sync writes, and it is the one route
    # that is recorded as a human's. `self` is the model's own pick on a topic
    # question; cmd_answer names it by the runtime when --by is not given.
    p.add_argument("--via", choices=["picker", "prose", "self"], default="prose")
    p.add_argument("--topic"); p.set_defaults(func=questions_cmd.cmd_answer)

    p = sub.add_parser("choice", help="the workers, research, simplify and architect picks (docs/sdlc/specs/parallel-light-workers.md)")
    p.set_defaults(func=questions_cmd.cmd_choice)
    csub = p.add_subparsers(dest="choice_action", required=True)
    c = csub.add_parser("session", help="ask once for this session's preferences")
    session_action = c.add_mutually_exclusive_group()
    session_action.add_argument("--reset", action="store_true", help="forget this session's preferences")
    session_action.add_argument("--defer", action="store_true", help="use task questions for unanswered preferences")
    c = csub.add_parser("show", help="what applies now: each pick with its source, and the cap")
    c.add_argument("--json", action="store_true"); c.add_argument("--topic")
    c = csub.add_parser("ask", help="resolve a pick at a stage: one line, or a keyed question (CHOICE_ASK Qn)")
    c.add_argument("--kind", required=True, help="workers[,research], research, simplify or architect")
    c.add_argument("--stage", required=True, choices=["intent", "spec", "plan", "build", "close"])
    c.add_argument("--topic")
    c.add_argument("--mode", choices=policy.MODES)
    c.add_argument("--project-requires-architect", action="store_true",
                   help="the project explicitly requires an architect even for this Codex mode")
    c.add_argument("--novelty", type=int, choices=range(3))
    c.add_argument("--work", default="")
    c = csub.add_parser("complete", help="record a completed architect design")
    c.add_argument("--topic", required=True)
    c.add_argument("--stage", choices=["intent", "spec", "plan", "build", "close"], default="plan")
    c.add_argument("--work", default="")
    c.add_argument("--input", required=True)
    c = csub.add_parser("set", help="record a pick: <kind>=<value> (workers on|off|every, research on|off, simplify run|skip|done, architect on|off)")
    c.add_argument("assignment"); c.add_argument("--stage", choices=["intent", "spec", "plan", "build", "close"])
    c.add_argument("--topic"); c.add_argument("--by", required=True); c.add_argument("--why", required=True)

    p = sub.add_parser("questions"); p.add_argument("--pending", action="store_true")
    p.add_argument("--sync", action="store_true"); p.add_argument("--topic")
    p.add_argument("--by", default=who)
    p.add_argument("--format", choices=["md", "prose", "json"], default="prose")
    p.set_defaults(func=questions_cmd.cmd_questions)

    p = sub.add_parser("commit-message", help="print the commit body from task.md")
    p.add_argument("--task-id")
    p.set_defaults(func=report_cmd.cmd_commit_message)

    p = sub.add_parser("handoff")
    p.add_argument("--print", dest="print_it", action="store_true")
    p.add_argument("--reason", choices=["stage", "precompact", "manual", "session-start"],
                   default="manual")
    p.add_argument("--to", choices=("claude", "codex"))
    p.add_argument("--for", dest="for_", choices=["continue", "review"], default="continue")
    p.add_argument("--why", default="")
    p.set_defaults(func=report_cmd.cmd_handoff)

    p = sub.add_parser("profile"); p.add_argument("action", nargs="?", choices=["detect", "set", "ack"])
    p.add_argument("plan", nargs="?")
    p.add_argument("--field")
    p.add_argument("--runtime", dest="detect_runtime", choices=("claude", "codex"))
    p.add_argument("--open", action="store_true")
    p.add_argument("--tier", choices=["FAST", "BALANCED", "STRONG", "EXPERT"])
    p.add_argument("--other", action="store_true"); p.add_argument("--json", action="store_true")
    p.set_defaults(func=report_cmd.cmd_profile)

    p = sub.add_parser("weight"); p.add_argument("--files", default="")
    p.add_argument("--goal", default=""); p.add_argument("--declare", action="append", default=[])
    out = p.add_mutually_exclusive_group()
    out.add_argument("--json", action="store_true"); out.add_argument("--long", action="store_true")
    out.add_argument("--mirror", action="store_true"); p.set_defaults(func=start.cmd_weight)

    p = sub.add_parser("event"); p.add_argument("type"); p.add_argument("--detail", default="")
    p.add_argument("--data"); p.set_defaults(func=report_cmd.cmd_event)

    p = sub.add_parser("approve"); p.add_argument("--by", required=True)
    p.add_argument("--note", default="")
    p.add_argument("--confirm", default="", help="the operation a full_irreversible task performs")
    p.set_defaults(func=gate_cmd.cmd_approve_v7)

    p = sub.add_parser("reject"); p.add_argument("--by", required=True)
    p.add_argument("--why", required=True); p.set_defaults(func=gate_cmd.cmd_reject)

    p = sub.add_parser("park", help="park the active task without changing the worktree")
    p.add_argument("--by", required=True)
    p.add_argument("--id")
    p.add_argument("--revision")
    p.set_defaults(func=park.cmd_transfer)

    p = sub.add_parser("unpark", help="restore a parked task into an empty slot")
    p.add_argument("--id", required=True)
    p.set_defaults(func=park.cmd_transfer)

    p = sub.add_parser("close")
    p.add_argument("--abandon", action="store_true", help="archive without the checks")
    p.add_argument("--commit-command", help="exact git commit command to suggest or offer after successful close")
    p.set_defaults(func=close.cmd_close_v7)

    p = sub.add_parser("start"); p.add_argument("--goal", default="")
    p.add_argument("--workflow", default=""); p.add_argument("--files", default="")
    p.add_argument("--tests", default=""); p.add_argument("--declare", action="append", default=[])
    p.add_argument("--mode"); p.add_argument("--by", default=""); p.add_argument("--why", default="")
    p.add_argument("--steps", default=""); p.add_argument("--plan-file", dest="plan_file")
    p.add_argument("--task-id", help="an id of your own; a legacy T-YYYY-MM-DD-NNN id is still accepted")
    p.add_argument("--slug", help="3-24 characters of [a-z0-9] words joined by '-': the id becomes "
                                  "T-YYYY-MM-DD-HHMM-<slug> (UTC). Default: derived from --goal")
    p.add_argument("--check-stale", action="store_true", help="offer stale choices without starting a task")
    p.add_argument("--amend", action="store_true")
    p.add_argument("--human", action="store_true", help="attribute added files to the recorded human turn")
    p.add_argument("--step", help="with --amend: the one step to widen (--files, --tests, --after)")
    p.add_argument("--after", default="", help="with --amend --step: the steps it now waits for (\"+s9\")")
    p.add_argument("--batch", action="store_true", help="the batch loop of /rr-build-all (needs --by)")
    p.add_argument("--no-batch", dest="no_batch", action="store_true", help="opt out of weight.json batch.default")
    p.add_argument("--from-topic", dest="from_topic", metavar="SLUG",
                   help="copy the workers, research and architect picks answered in docs/sdlc/intent/SLUG.questions.md")
    p.add_argument("--choice", action="append", default=[], metavar="KIND=VALUE",
                   help="workers=on|off|every, research=on|off or architect=on|off; repeatable")
    p.add_argument("--plan-doc", dest="plan_doc", metavar="PATH|-",
                   help="copy the written plan to .ai/reports/<task-id>/plan.md ('-' reads stdin); not with --amend")
    p.set_defaults(func=start.cmd_start)

    p = sub.add_parser("steps"); p.add_argument("--ready", action="store_true")
    p.add_argument("--diagnose"); p.add_argument("--run", type=int); p.add_argument("--cause")
    p.add_argument("--json", action="store_true"); p.set_defaults(func=steps.cmd_steps)

    p = sub.add_parser("worker-brief", help="a worker's brief: the prefix every step shares, then this step's suffix")
    p.add_argument("--step", required=True, dest="step_id"); p.add_argument("--json", action="store_true")
    p.set_defaults(func=brief.cmd_worker_brief)

    p = sub.add_parser("pre-review", help="0-token checks before a reviewer: lint, typecheck, scope, weakened tests, skill cap")
    p.add_argument("--json", action="store_true"); p.set_defaults(func=prereview.cmd_pre_review)

    p = sub.add_parser("review-diff", help="read-only: the diff since the last review pass, incremental or full")
    p.add_argument("--json", action="store_true"); p.add_argument("--max-bytes", dest="max_bytes")
    p.set_defaults(func=prereview.cmd_review_diff)

    p = sub.add_parser("batch"); p.add_argument("action", choices=["on", "off"])
    p.add_argument("--by", default=""); p.add_argument("--why", default="")
    p.set_defaults(func=steps.cmd_batch)

    p = sub.add_parser("verify")
    p.add_argument("--scope", required=True, choices=["step", "suite", "e2e", "all"])
    p.add_argument("--step")
    p.add_argument("--files", default=""); p.add_argument("--expect", choices=["fail"])
    p.add_argument("--e2e", nargs=2, metavar=("not-applicable", "WHY"))
    p.add_argument("--after-fix", dest="after_fix", default="")
    p.add_argument("--by", default=""); p.set_defaults(func=verify.cmd_verify)

    p = sub.add_parser("review"); p.add_argument("--verdict", choices=sorted(policy.VERDICT_STATUS))
    p.add_argument("--tier", choices=review.REVIEW_TIERS); p.add_argument("--focus", choices=["security"])
    p.add_argument("--report", default=""); p.add_argument("--closes", default="")
    p.add_argument("--unlimited", action="store_true")
    p.add_argument("--by", default=""); p.set_defaults(func=review.cmd_review)

    p = sub.add_parser("status"); p.add_argument("--json", action="store_true")
    p.set_defaults(func=report_cmd.cmd_status)

    p = sub.add_parser("decision"); p.add_argument("action", choices=["show", "open", "settle", "fallback"])
    p.add_argument("--id"); p.add_argument("--kind"); p.add_argument("--command", dest="commands", action="append", default=[])
    p.add_argument("--spec"); p.add_argument("--pick", type=int); p.add_argument("--why", default="")
    p.add_argument("--json", action="store_true"); p.set_defaults(func=dialog_cmd.cmd_decision)

    p = sub.add_parser("consent"); p.add_argument("action", nargs="?", choices=["audit"])
    p.add_argument("--json", action="store_true"); p.set_defaults(func=dialog_cmd.cmd_consent)

    memory_parsers(sub)
    note_parsers(sub)
    storage_parsers(sub)

    args = parser.parse_args()
    if args.command == "doc":
        args.func(args, fs.find_root_quiet(args.root) or os.path.abspath(args.root))
        return
    if getattr(args, "topic", None):
        # Topic mode never touches .ai/: it must work where there is none (I11). The one exception is `choice`,
        # which reads .ai/policies/workers.json and the installed profile, read-only; without them it uses defaults.
        # The runtime is named, never claimed: `answer --via self` writes it.
        docs_root = fs.find_docs_root(args.root)
        args.func(args, docs_root, rt=rr_runtime.Runtime(name=rr_runtime.detect_runtime(args.runtime, docs_root)))
        return
    if args.command == "profile":
        # Read-only and task-free: it answers where there is no .ai/ at all.
        name = args.runtime or os.environ.get("AI_RUNTIME") or \
            ("claude" if os.environ.get("CLAUDECODE") else "unknown")
        if name == "unknown" and (rr_runtime.installed_runtime() == "antigravity" or
                                  any(os.environ.get(k) for k in ("ANTIGRAVITY_CLI", "ANTIGRAVITY_CONVERSATION_ID", "GEMINI_CLI"))):
            name = "antigravity"
        if name == "antigravity" and not args.detect_runtime:
            parser.error("Antigravity manages its own models. RiskRails profiles cover Claude Code and Codex.")
        args.func(args, None, rt=rr_runtime.Runtime(name=name))
        return
    root = fs.find_root(args.root)
    diagnosing = args.command == "steps" and args.diagnose is not None
    rt = rr_runtime.Runtime(name=rr_runtime.detect_runtime(args.runtime, root),
                            mutating=args.command in MUTATING_COMMANDS or diagnosing)
    task.route_surface(root, args, rt=rt)
    if (args.command in BLOCKING_COMMANDS or diagnosing) and not getattr(args, "abandon", False):
        gate.guard_pending(root, args.command, rt=rt)
    # After the guard: an exit-4 refusal leaves every file as it was.
    if (args.command in DIALOG_SYNC_COMMANDS or diagnosing) and (args.command != "start" or args.amend):
        if (args.command == "decision" and args.action == "show"
                and any(d.get("kind") == "stale" for d in ledger.read_decisions(root)["open"])):
            dialog.prune_decisions(root)
        else:
            dialog.sync_dialog(root, rt=rt)
    args.func(args, root, rt=rt)
