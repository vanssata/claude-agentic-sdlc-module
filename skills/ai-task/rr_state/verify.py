"""verify: the `verify` command -- run one scope's command to the end, record it, re-score; the e2e declarations and the moved-tree detail.

shell: moved_detail, run_v7, e2e_na_refusal, e2e_na, e2e_none, cmd_verify
core: E2E_NONE
"""
# pylint: disable=protected-access  # run_v7 calls fs._split_files, which partition.json assigns to fs
# pylint: disable=unused-argument  # uniform cli dispatch: cmd_verify takes rt like every command
import copy
import os
import re
import shlex
import sys

from rr_state import dialog, fs, handoff, journal, labels, report, task
from rr_state import policy as rr_policy
from rr_state import runtime as rr_runtime

# sensors.py sits beside state.py; the entry puts that directory on sys.path.
try:
    import sensors                        # measurement only; it never writes this file
except ImportError:                       # an old install that shipped state.py alone
    sensors = None


def moved_detail(root, before, after, limit=5):
    """Lines naming what changed between the two snapshots of a run that moved the tree,
    and saying so when the new paths are untracked (a suite that writes a cache or a
    coverage file moves the tree on every run). [] when the paths cannot be measured."""
    diff = fs.safe_sensor(sensors.diff_files, root, before, after)
    if not diff:
        return []
    paths = [d["path"] for d in diff]
    tracked = set()
    code, out = fs.safe_sensor(sensors.git, root, ["ls-files", "-z", "--"] + paths) or (1, "")
    if code == 0:
        tracked = set(f for f in out.split("\0") if f)
    new = [d["path"] for d in diff if d["status"] == "A" and d["path"] not in tracked]
    def esc(path):
        # A name from `git diff -z` is data: a newline or ESC in it would forge a verify line.
        return "".join(c if c.isprintable() else repr(c)[1:-1] for c in path)
    shown = ", ".join("%s (%s)" % (esc(d["path"]), "untracked" if d["path"] in new else
                                   {"A": "added", "D": "deleted", "T": "type changed"}.get(d["status"], "changed"))
                      for d in diff[:limit])
    more = " and %d more" % (len(diff) - limit) if len(diff) > limit else ""
    lines = ["changed during the run: %s%s" % (shown, more)]
    if new:
        lines.append("untracked files written by the suite move the tree on every run: add them to "
                     ".gitignore or stop the suite writing them")
    return lines


def verification_tail(result, log):
    """Use the same bounded evidence for database and file runs."""
    if "output" in result:                # a database task has no log file: the captured output is the log
        return result["output"][-4 * sensors.RAN_TAIL_BYTES:].decode("utf-8", "replace")
    else:
        try:
            with open(log, encoding="utf-8", errors="replace") as fh:
                fh.seek(0, 2)
                fh.seek(max(0, fh.tell() - 4 * sensors.RAN_TAIL_BYTES))
                return fh.read()
        except OSError:
            return ""


def failed_checks(result, log):
    """Only explicit failures count. Runner errors alone cannot trigger replanning."""
    text = verification_tail(result, log)
    if re.search(r"(?m)^Ran [1-9][0-9]* tests? in ", text):
        match = re.search(r"(?m)^FAILED \(failures=([1-9][0-9]*)\b", text)
        if match:
            return int(match.group(1))
    for line in reversed(text.splitlines()):
        if " in " in line and line.rstrip("= ").endswith("s"):
            match = re.search(r"(?:^|[ ,])([1-9][0-9]*) failed(?:,| in )", line)
            if match:
                return int(match.group(1))
    return 0


def zero_run(root, state, scope, args, result, log):
    """R1: a green suite run that executed no test, or only skipped ones, is not green.
    Measured only when verification.md sets `ran_pattern`; guarded and full record it red
    and return the reason, light prints a warning and stays green. "" when not measured."""
    if scope != "suite" or result.get("exit") != 0 or args.expect == "fail":
        return ""
    pattern = (fs.safe_sensor(sensors.read_commands, root) or {}).get("ran_pattern", "")
    if not pattern:
        return ""
    text = verification_tail(result, log)
    kind = (fs.safe_sensor(sensors.tests_ran, text, pattern) or ("not_measured", None))[0]
    why = {"zero": "zero tests ran", "all_skipped": "all tests skipped"}.get(kind, "")
    if why and state["mode"] == "light":
        print("warning: %s (exit 0) — light mode keeps the run green" % why)
        return ""
    if why:
        print("red: %s — exit 0 but ran_pattern shows no executed test" % why)
    return why


def run_v7(root, state, scope, args, tcfg, rt=rr_runtime.Runtime()):
    """One scope's command, to the end, logged under .ai/state/logs/; returns the run."""
    command = fs.safe_sensor(sensors.command_for, root, scope) or ""
    if not command:
        fs.die("no command for scope '%s' in .ai/policies/verification.md — write it down first" % scope)
    files = fs._split_files(args.files)
    step_id = getattr(args, "step", None) if scope == "step" else None
    revision = task.step_revision(state, step_id) if step_id else None
    if files:
        command = fs.safe_sensor(sensors.expand_files, command, files) or command
    runs = state["verify"]["runs"]
    n = len(runs) + 1
    name = "%s-%d.log" % (scope, n)
    # In the database the log is a row, never a file: the recorded path is the name it would have had.
    in_db = fs.db_for(root) is not None
    log = os.path.join(fs.logs_dir(root, state["task_id"]), name) if in_db else fs.log_path(root, state["task_id"], name)
    before = fs.current_tree(root)
    result = fs.safe_sensor(sensors.run_command, root, command, log, tcfg.get("timeout_seconds", 1800),
                         tcfg.get("log_max_bytes", 2097152), **({"capture": True} if in_db else {}))
    if result is None:
        fs.die("sensors.py is not installed beside state.py — run the project's command yourself")
    if in_db and "output" in result:      # no write transaction was open while the command ran
        fs.dbx(root, "log_put", state["task_id"], name, result["output"], result["truncated"])
    after = fs.current_tree(root)
    empty = zero_run(root, state, scope, args, result, log)
    if empty:
        result = dict(result, exit=1)
    # A tree that moved during the run was not the tree the run tested: the run
    # is kept in the record, but stands for no tree at all.
    run = {"n": n, "scope": scope, "exit": result["exit"], "tree": after if after == before else None,
           "tree_moved": after != before,
           "log": os.path.relpath(log, root), "ts": fs.now(), "expected_fail": args.expect == "fail",
           "runtime": rt.name, "command": command, "duration_s": result["duration_s"],
           "after_fix": args.after_fix or None, "files": files}
    if step_id:
        run["step_id"] = step_id
        run["revision"] = revision
        if run["exit"] == 1:
            run["failed_checks"] = failed_checks(result, log)
    if empty:
        run["reason"] = empty
    runs.append(run)
    if scope == "suite":
        state["verify"]["suite_runs"] += 1
        state["verify"]["status"] = ("passing" if run["exit"] == 0 else
                                     "env_failure" if run["exit"] is None else "failing")
    elif scope == "e2e":
        state["verify"]["e2e"] = "passing" if run["exit"] == 0 else "failing"
        state["verify"]["e2e_tree"] = run["tree"]
    if run["tree_moved"]:
        print("tree moved during the run: run %d stands for no tree — run it again on a still tree" % n)
        for line in moved_detail(root, before, after):
            print(line)
    journal.emit(root, state, "verify_run", "%s run %d: exit %s" % (scope, n, run["exit"]),
         {k: run[k] for k in ("n", "scope", "exit", "tree", "log", "expected_fail")}, rt=rt)
    if rr_policy.full_suite(run) and run["exit"] is not None and run["tree"]:
        other = [r for r in runs[:-1] if rr_policy.full_suite(r) and r.get("tree") == run["tree"]
                 and r.get("runtime") != rt.name and (r.get("exit") == 0) != (run["exit"] == 0)
                 and r.get("exit") is not None]
        red, green = (run, other[-1]) if other and run["exit"] != 0 else \
            (other[-1], run) if other else (None, None)
        if red:
            # R19: the same tree green under one runtime and red under the other, in
            # either order, goes into task.md. A red under Codex is best effort and
            # never a gate; a red under any other runtime is the change's, and the
            # green elsewhere does not answer it (two_facts).
            state["findings"].append("%s: suite red under %s (run %d) and green under %s (run %d) on %s"
                                     % (fs.now(), red.get("runtime"), red["n"], green.get("runtime"),
                                        green["n"], run["tree"][:9]))
            if red.get("runtime") == "codex":
                print("finding: red under %s on a tree green under %s — recorded in task.md, close is not "
                      "blocked" % (red.get("runtime"), green.get("runtime")))
            else:
                print("red under %s on a tree green under %s — recorded in task.md; the red is the change's "
                      "and close is blocked until it is green under %s"
                      % (red.get("runtime"), green.get("runtime"), red.get("runtime")))
    print("%s run %d: exit %s in %ds" % (scope, n, run["exit"], run["duration_s"]))
    print("command: %s" % command)
    if in_db:
        print("log: in the database — python3 %s --root %s storage export --task %s --log %s [--tail N | --grep RE]"
              % (shlex.quote(fs.ENTRY), shlex.quote(root), state["task_id"], name))
    else:
        print("log: %s" % run["log"])
    if result.get("detail"):
        print(result["detail"])
    return run


def e2e_na_refusal(root, state):
    """Why e2e cannot be declared not applicable now, or None. The last e2e run
    decides, on whatever tree it ran: a red flow is fixed and run again, never
    declared away by an edit and a declaration; a run that could not finish
    (exit None) is run again."""
    runs = [r for r in state["verify"]["runs"] if r.get("scope") == "e2e"]
    if not runs or runs[-1].get("exit") == 0:
        return None
    last, tree = runs[-1], fs.current_tree(root)
    if last.get("exit") is None:
        return ("e2e run %d did not finish: run it again with 'verify --scope e2e' — an environment "
                "failure is not a reason to declare e2e not applicable" % last["n"])
    where = "on this tree" if tree and last.get("tree") == tree else \
        "on %s, and no e2e run since has passed" % (last.get("tree") or "a moving tree")[:9]
    return ("e2e run %d is red %s: a failing flow is fixed and 'verify --scope e2e' run again, not "
            "declared not applicable" % (last["n"], where))


def e2e_na(root, state, why, rt=rr_runtime.Runtime()):
    refusal = e2e_na_refusal(root, state)
    if refusal:
        fs.die(refusal)
    tree = fs.current_tree(root)
    state["verify"]["e2e_tree"] = tree
    state["verify"]["e2e"] = "not_applicable"
    state["verify"]["e2e_why"] = why
    journal.emit(root, state, "verify_run", "e2e not applicable: %s" % fs.one_line(why, 200),
         {"scope": "e2e", "exit": None, "not_applicable": True, "why": why}, rt=rt)
    print("e2e: not applicable — %s" % fs.one_line(why, 200))


E2E_NONE = "e2e_command: none in .ai/policies/verification.md"


def e2e_none(root):
    return (fs.safe_sensor(sensors.command_for, root, "e2e") or "").strip() == "none"


def cmd_verify(args, root, rt=rr_runtime.Runtime()):
    """Run, record, re-score up; exit 0 green, 1 red, 6 SUITE_BUDGET (R20)."""
    state = task.load_v7(root, rt=rt)
    policy = rr_policy.weight_policy(root)
    tcfg = policy.get("tests") or {}
    scope = args.scope
    step_id = getattr(args, "step", None)
    if step_id is not None:
        if not step_id:
            fs.die("--step requires a nonempty step id")
        if scope != "step":
            fs.die("--step requires --scope step")
        steps = state.get("steps") or []
        step = next((s for s in steps if s["id"] == step_id), None) if steps else (
            {"id": "task", "tests": state.get("tests") or []} if step_id == "task" else None)
        if step is None or not task.step_revision(state, step_id):
            fs.die("unknown step %s" % step_id)
        if step.get("status") == "done":
            fs.die("step %s is already done" % step_id)
        declared = set(step.get("tests") or [])
        if not declared or set(fs._split_files(args.files)) != declared:
            fs.die("--files must name exactly the step's declared nonempty tests")
    if args.expect and (scope != "step" or not args.files):
        fs.die("--expect fail is for one test shown failing before the fix: --scope step --files <test>")
    if args.e2e and (scope not in ("all", "e2e") or args.e2e[0] != "not-applicable"
                     or not args.e2e[1].strip()):
        fs.die('--e2e takes: not-applicable "<why the change cannot reach an e2e flow>", with --scope all or e2e')
    if scope == "all" and args.files:
        fs.die("--files narrows one scope; --scope all runs the whole suite and e2e")
    if args.e2e and e2e_na_refusal(root, state):
        fs.die(e2e_na_refusal(root, state))         # before the suite runs, not after (N3)
    if scope in ("all", "suite") and not state["verify"].get("legacy_limit_noted") and rr_policy.legacy_suite_limit(root):
        print('notice: tests.max_suite_runs only applies with tests.budget="count". Using the time budget.',
              file=sys.stderr)
        state["verify"]["legacy_limit_noted"] = True
        task.save(root, state)
    if scope == "all":
        steps = state.get("steps") or [{"id": "task", "tests": state.get("tests")}]
        for step in steps:
            if step.get("status") == "done" or not step.get("tests"):
                continue
            check = copy.copy(args)
            check.step, check.files = step["id"], ",".join(step["tests"])
            result = run_v7(root, state, "step", check, tcfg, rt=rt)
            task.save(root, state)
            if result["exit"] != 0:
                report.write_task_md(root, state)
                print("step check: red — suite not run, nothing charged")
                print(rr_policy.suite_usage(policy, state))
                sys.exit(1)
    max_runs, budget_name = rr_policy.budget(policy, state, "max_suite_runs")
    seconds, time_key = rr_policy.budget(policy, state, "suite_seconds_max")
    runs = state["verify"]["suite_runs"]
    spent = rr_policy.suite_seconds(state)
    timed_out = seconds is not None and spent >= seconds
    if scope in ("suite", "all") and (timed_out or runs >= max_runs):
        if not args.by:
            if timed_out:
                detail = "%ds of suite time in %d runs; weight.json allows %ds (%s)." % (
                    spent, runs, seconds, time_key)
                prompt = "The test suite has used %ds of the allowed %ds in %d runs." % (spent, seconds, runs)
                reason = "the budget is spent: %ds, %ds allowed" % (spent, seconds)
            else:
                prompt = ("The test suite has run %d times; this task allows %d%s."
                          % (runs, max_runs, " (%s)" % budget_name if rr_policy.batch_on(state) else ""))
                reason = "the budget is spent: %d runs, %d allowed" % (runs, max_runs)
                detail = "%d suite runs; weight.json allows %d (%s)." % (runs, max_runs, budget_name)
            decision = dialog.offer_decision(
                root, state, "human_set", "Budget",
                "%s\n%s Run it once more?" % (dialog.task_facts(root, state), prompt),
                [{"kind": "choice", "effect": "keep", "label": "Keep the budget — stop here"},
                 {"kind": "command",
                  "label": labels.state_label(root, sys.argv[1:] + ["--by", labels.human_name(root)])}], "verify", rt=rt)
            cmd = "python3 %s --root %s verify --scope %s --by \"<name>\"" % (
                shlex.quote(fs.ENTRY), shlex.quote(root), scope)
            asked = dialog.human_refusal("a run past the suite budget", cmd, reason, decision and decision["id"])
            fs.die("SUITE_BUDGET — " + detail + ("\n" + asked if asked else
                   " Running it again is not the next move: the human decides. In their own terminal:\n  " + cmd), 6)
        via, why = dialog.human_route(root, allow_dialog=True, rt=rt)
        if via is None:
            fs.die("APPROVAL_REFUSED — a run past the suite budget is the human's, from their own terminal."
                "\nRefused because %s." % why, 5)
        journal.emit(root, state, "human_set", "suite run %d past the budget by %s via %s"
             % (state["verify"]["suite_runs"] + 1, args.by, via),
             dict({"field": "suite_runs", "value": state["verify"]["suite_runs"] + 1, "by": args.by,
                   "via": via, "unattended": via == "unattended"}, **dialog.pick_data(dialog.DIALOG_PICK[0])),
             actor="human" if via == "terminal" else "agent", rt=rt)
    green_before = rr_policy.suite_green(state)
    state["stage"] = "verify"
    code = 0
    if scope == "e2e" and args.e2e:
        e2e_na(root, state, args.e2e[1], rt=rt)
    elif scope == "e2e" and e2e_none(root):
        e2e_na(root, state, E2E_NONE, rt=rt)            # `none` is a declaration, not a command (N1)
    else:
        run = run_v7(root, state, "suite" if scope == "all" else scope, args, tcfg, rt=rt)
        code = run["exit"]
        if args.expect == "fail":
            # exit 1 is a failing test; the runner's own usage error (2) is not, unless
            # testing.md's bite_codes names it (pytest 1,2 — 2 is a collection error)
            run["bites"] = code in (fs.safe_sensor(sensors.bite_codes, root) or (1,))
            print("expected fail: %s" % ("the test fails without the fix — it bites" if run["bites"]
                                         else "the test passes without the fix — it does not bite yet"))
            code = 0 if run["bites"] else 1
        elif scope == "all" and code == 0:
            # An interrupted e2e must leave the completed suite charged exactly once.
            task.save(root, state)
            if args.e2e:
                e2e_na(root, state, args.e2e[1], rt=rt)
            elif not rr_policy.mode_setting(policy, state["mode"], "e2e", False):
                state["verify"]["e2e"] = "not_required"
                print("e2e: not required in %s mode" % state["mode"])
            elif e2e_none(root):
                e2e_na(root, state, E2E_NONE, rt=rt)
            else:
                code = run_v7(root, state, "e2e", args, tcfg, rt=rt)["exit"]
        elif scope == "all":
            print("e2e: not run — the suite is red")
    rr_policy.rescore_v7(root, state, policy, "verify", rt=rt)
    if scope in ("all", "suite") or (not green_before and rr_policy.suite_green(state)):
        handoff.write_handoff(root, state, "verify", rt=rt)
    task.save(root, state)
    report.write_task_md(root, state)
    if scope in ("suite", "all"):
        print(rr_policy.suite_usage(policy, state))
    sys.exit(0 if code == 0 else 1)
