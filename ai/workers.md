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
$STATE steps --ready               # the next wave: the steps whose dependencies are done, one id per line
$STATE steps --json                # "cap": how many at once; batch_policy.tier: the implementers' tier
$STATE profile --tier <that tier>  # the tier's model in this runtime (BALANCED as shipped)
```

**Resuming mid-wave** (after a compaction or a stop): before dispatching, compare
`git status --short` with each ready step's files. A ready step whose files already changed
was dispatched before and never recorded — do not send it again blind: brief its implementer
with that partial diff to finish, or `step-done` it if its tests pass.

Before dispatching, show the number of agents the batch will start: implementers per wave,
the fixers, one reviewer.

`steps --ready` is a safe wave: `start` puts a step that omits `after` behind the step before it
(without the batch loop) and orders steps that share a file, so only independent, file-disjoint
steps are ready together.

Dispatch one subagent per ready step, at most `cap.n` of `steps --json` at once (that output prints where the number comes from and
what clamped it; it already holds the project's `batch.parallel`) — under
Claude Code a `general-purpose` agent with `model:` set to that tier's model; under Codex a
spawn with no agent named, on that model. Its brief is the implementer contract,
`agents/implementer.md` in the shared tree, filled in:

- **Goal** — the row's text from the plan. **Allowed files** — the step's files, nothing else.
  **Forbidden files** — every other step's files, "another implementer holds them".
  **Required behaviour / behaviour that must not change** — from the row and the spec.
  **Required tests** — the step's tests.
- Its own tests, run directly: `step_test_command` from `.ai/policies/testing.md` with the
  step's tests in place of `{files}`. **A subagent never calls `state.py`** — one state file,
  one writer, this session.
- It names who reads each text the step writes and the `file:line` that text describes.
- It lists the tests and goldens that pin what the step changes: "adapt them before the
  first run".
- A characterization golden recorded while another step of the same wave edits the code it
  runs comes from `git archive HEAD`, unpacked into the implementer's own scratch directory.
- It returns `## RESULT`, or `## SCOPE_CHANGE_REQUIRED`, or `## QUESTIONS_NEEDED`.

After the wave, in this session:

- `RESULT` → `$STATE step-done <id>` for each step, then one row in the lessons file. Exit 6
  names a file outside the task: `$STATE start --amend --files "+<path>" --why "…"`, then
  `step-done` again. To widen one step not yet done:
  `start --amend --step <id> [--files "+a"] [--tests "+t"] [--after "+s9"] --why "…"`. A step in
  progress that gains an unfinished `after` gets a `note:`, not a stop — the session decides.
- Sort every `observations` entry of the wave into a follow-up, a `memory risk add` or none.
- `SCOPE_CHANGE_REQUIRED` → amend as above and send the same step again. A file that belongs
  to another change goes into `.ai/project/known-risks.md`, not into the task.
- `QUESTIONS_NEEDED` → `$STATE ask --batch /path/questions.json`, show the questions, **stop**;
  the human answers, and `/rr-build-all --resume` goes on from the handoff.

When more than a third of a wave's steps come back failed (`BLOCKED`, `SCOPE_CHANGE_REQUIRED`
or red tests), stop fanning out: the fault is the brief, not the headcount. The session decides
before the next wave, with a better brief, not more agents.

Then `steps --ready` again. Nothing ready and nothing pending: §4. Keep this session small:
read `## RESULT` blocks, never a subagent's diff; `git status --short` is the only view of the
tree you need between waves.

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
