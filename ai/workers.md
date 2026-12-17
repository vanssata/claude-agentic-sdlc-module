# Workers: waves, fixers and research

Two callers use this file: `/rr-build` when the workers choice is on, and `/rr-build-all`
(which always fans out). A § number below is a section of `/rr-build-all`, and it names the
same step for both callers. Workers change who implements; batch changes rigor. `/rr-build`
keeps the standard budgets (`tests.max_suite_runs`, the review budget); only a batch task
(`/rr-build-all`) takes the batch ones (`batch.max_suite_runs`, `batch.review_rounds_max`).

Rules for every worker: only file-disjoint steps run together; only the session calls
`state.py`; a light task gets one implementer. The session reads `git diff --stat` and the
`RESULT` blocks, never a worker's diff; the reviewer reads the diff. Three or more parallel
agents never run above BALANCED.

## Waves

When adaptive dispatch is enabled, obtain the runtime's current free worker slots
and pass the count and comma-separated active step IDs only for this invocation:
`RR_FREE_WORKER_SLOTS=<count> RR_ACTIVE_WORKER_STEPS=<ids> $STATE steps --json`.
For a single scope use `task` as its active ID. Use `dispatch.steps` in order and its BALANCED tier and limit.
Recheck free slots and the decision before each launch, after every `step-done`
and after a failure. `pause` waits for its reason; `session` keeps implementation
in the coordinator; `replan` returns to planning with the recorded reason, evidence
and remaining budget. Confirm a worker's failure with `verify --scope step --step
<id> --files <declared-tests>` and attach a stable check-and-cause key using
`steps --diagnose <id> --run <n> --cause <key>`; two distinct matching measured
failures request a planner. Record a disproved premise with `ask --premise-step
<id>`, the assumption as the question and its evidence in `--context`. Resolve
through the existing answer or amendment path, then recheck scope, approvals,
budget, unfinished edits and readiness before launch. Use `task` for a single
scope. Check dirty files on
resume before assigning work. Give each worker its files, dependencies and tests.
If the object is absent, use the existing wave instructions below.

```bash
$STATE steps --json                # "ready", "in_progress", "available_slots", "cap", each step's "effective_tier", "started_at"
$STATE steps --ready               # the ready ids, one per line (a started step is not listed)
$STATE step-start <id>             # a ready step, before its worker is spawned
$STATE profile --tier <that tier>  # the tier's model in this runtime (BALANCED as shipped)
```

The window slides. `steps --json` → `step-start <id>` for a ready step → spawn its worker;
whenever any worker finishes, `step-done <id>` and fill up again to `available_slots`. Never wait for
the slowest worker of a wave. `step-start <id>` comes before the spawn; it refuses an unknown, done
or started step and an unfinished `after` (exit 1), and exits 4 on a pending question.
A step that `start` or `step-done` opened by itself has no `started_at`: it stays ready, takes no slot.

Sending a started step again always goes through `step-start <id> --reset`: a lost worker,
the retry on the higher tier, a step sent again after `SCOPE_CHANGE_REQUIRED`. It keeps the first
`tree_before`, so `step-done` still sees the partial edits.

**Resuming mid-wave** (after a compaction or a stop): read `in_progress` and `started_at`, not
`git status`. A started step whose worker is lost: `step-done` it if its tests pass, else reset it
and brief a new implementer with the partial diff to finish.

Before dispatching, show the number of agents the batch will start: implementers per wave,
the fixers, one reviewer.

`ready` is a safe set: `start` puts a step that omits `after` behind the step before it
(without the batch loop) and orders steps that share a file, so only independent, file-disjoint
steps are ready together.

Dispatch one subagent per ready step, at most `available_slots` of `steps --json` at once (`cap` there is the
total, where it comes from and what clamped it; it already holds the project's `batch.parallel`) — under
Claude Code a `general-purpose` agent with `model:` set to the model of that step's `effective_tier`; under Codex a
spawn with no agent named, on that model. Use FAST for mechanical steps (a plan step marked `"tier": "FAST"`). The session sends only the step id and the
row's goal, nothing else; the brief is not written by hand:

- Claude Code: the first line of the prompt is `RR-STEP: <id>`, the goal follows.
- Codex: `task_name` is `rr_step_<id>` (the id lower-cased, every other character `_`); the message is the goal.
- The hook binds the worker to the step and adds the brief (`state.py worker-brief`) to its context: the
  contract `agents/implementer.md` and the step's block. `step-start <id>` comes first.
- A refused spawn ("spawn it again") is repeated. A worker whose brief could not be built, or that could not be bound to its step, returns `BLOCKED`;
  repeat the spawn after the reason is fixed, with `step-start <id> --reset`.
- With no step dispatched, a spawn that names a step passes unbound and gets no brief: never skip `step-start`.
- Antigravity has no such hook: the session runs `$STATE worker-brief --step <id>` and pastes its output into
  the prompt.
- Required behaviour, behaviour that must not change, the tests and goldens that pin the change and who reads
  each text are not in the brief: they come from the goal lines, which name them, or from the contract.
- A worker runs its own tests directly and never calls `state.py`: one state file, one writer, this session.
  It returns `## RESULT`, or `## SCOPE_CHANGE_REQUIRED`, or `## QUESTIONS_NEEDED`.

A fixer has no step, so its brief is still written by hand (§5).

As each worker returns, in this session:

- `RESULT` → `$STATE step-done <id>` for each step, then one row in the lessons file. Exit 6
  names a file outside the task: `$STATE start --amend --files "+<path>" --why "…"`, then
  `step-done` again. To widen one step not yet done:
  `start --amend --step <id> [--files "+a"] [--tests "+t"] [--after "+s9"] --why "…"`. A step in
  progress that gains an unfinished `after` gets a `note:`, not a stop — the session decides.
- Sort every `observations` entry into a follow-up, a `memory risk add` or none.
- `SCOPE_CHANGE_REQUIRED` → amend as above, reset and send the same step again. A file that belongs
  to another change goes into `.ai/project/known-risks.md`, not into the task.
- `QUESTIONS_NEEDED` → `$STATE ask --batch /path/questions.json`, show the questions, **stop**:
  running workers finish, nothing new is dispatched; the human answers, and
  `/rr-build-all --resume` goes on from the handoff.

A FAST step that fails with `BLOCKED`, `NEEDS_CONTEXT` or red tests is sent again once on
BALANCED, and only a failure of that retry counts toward the third. A BALANCED failure is never
retried lower.

When more than a third of the steps finished so far come back failed (`BLOCKED`, `SCOPE_CHANGE_REQUIRED`
or red tests), stop fanning out: the fault is the brief, not the headcount. The session decides
before the next dispatch, with a better brief, not more agents.

Then `steps --json` again. Nothing ready, nothing in progress: §4. Keep this session small:
read `## RESULT` blocks, never a subagent's diff; `git status --short` is the only view of the
tree you need while the window runs.

## Fixers

After the last wave, `$STATE step-done <id> && $STATE verify --scope all`:

```bash
$STATE verify --scope all
$STATE verify --scope all --e2e not-applicable "<why the change reaches no e2e flow>"
```

Green: §5. **Red:** a FAST `log-reader` reads the log by path (in a database storage mode, with `storage export --task <task> --log <name>`) and returns every failure
classified — new regression, existing failure, environment, unknown (`testing.md`, "Reading a
failure") — each with `file:line`. Then:

- an existing failure → one entry in `.ai/project/known-risks.md`; an environment failure →
  one more run, no code change;
- the new regressions, grouped by the file they point at → one fixer subagent per group, in
  parallel, at most `cap.n`, on the tier `profile` gives (the batch tier in a batch task), briefed with the failures' excerpts
  and the files it may touch (that group's files, inside the task's). Fix the code, never the
  test; report `files_changed` and what stayed unfixed. The fixer brief of §5 applies;
- one run: `$STATE verify --scope all --after-fix "<n> regressions: <one line each>"`.

Red again → the same once more. Exit 6 `SUITE_BUDGET` — past the budget of the task
(`tests.max_suite_runs`, or `batch.max_suite_runs` in a batch task) — is the human's run: the pick in the dialog, or the command it prints, in their
own terminal. **Stop.**

## Research

When `$STATE choice ask --kind research --stage <stage>` answers on, start up to `cap.n`
read-only FAST readers at once (`Explore`, `ai-discovery`, a web reader), one question each.
Each returns labelled facts with `file:line` or a URL, never a conclusion and never a patch.
The session writes every conclusion. Off: the session reads for itself.
