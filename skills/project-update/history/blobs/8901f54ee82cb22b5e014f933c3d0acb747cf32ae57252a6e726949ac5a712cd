# Workers: waves and fixers

Shared by `/rr-build-all` and, later, `/rr-build`; each caller's own budgets and flags stay in its skill.

## Waves

```bash
$STATE steps --ready               # the next wave: the steps whose dependencies are done, one id per line
$STATE steps --json                # batch_policy.tier and .parallel: the implementers' tier, how many at once
$STATE profile --tier <that tier>  # the tier's model in this runtime (BALANCED as shipped)
```

**Resuming mid-wave** (after a compaction or a stop): before dispatching, compare
`git status --short` with each ready step's files. A ready step whose files already changed
was dispatched before and never recorded — do not send it again blind: brief its implementer
with that partial diff to finish, or `step-done` it if its tests pass.

Dispatch one subagent per ready step, at most `batch.parallel` (shipped 3) at once — under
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
- It returns `## RESULT`, or `## SCOPE_CHANGE_REQUIRED`, or `## QUESTIONS_NEEDED`.

After the wave, in this session:

- `RESULT` → `$STATE step-done <id>` for each step. Exit 6 names a file outside the task:
  `$STATE start --amend --files "+<path>" --why "…"`, then `step-done` again.
- `SCOPE_CHANGE_REQUIRED` → amend as above and send the same step again. A file that belongs
  to another change goes into `.ai/project/known-risks.md`, not into the task.
- `QUESTIONS_NEEDED` → `$STATE ask --batch /path/questions.json`, show the questions, **stop**;
  the human answers, and `/rr-build-all --resume` goes on from the handoff.

Then `steps --ready` again. Nothing ready and nothing pending: §4. Keep this session small:
read `## RESULT` blocks, never a subagent's diff; `git status --short` is the only view of the
tree you need between waves.

## Fixers

After the last wave, `$STATE step-done <id> && $STATE verify --scope all`:

```bash
$STATE verify --scope all
$STATE verify --scope all --e2e not-applicable "<why the change reaches no e2e flow>"
```

Green: §5. **Red:** a FAST `log-reader` reads the log by path and returns every failure
classified — new regression, existing failure, environment, unknown (`testing.md`, "Reading a
failure") — each with `file:line`. Then:

- an existing failure → one entry in `.ai/project/known-risks.md`; an environment failure →
  one more run, no code change;
- the new regressions, grouped by the file they point at → one fixer subagent per group, in
  parallel, at most `batch.parallel`, on the batch tier, briefed with the failures' excerpts
  and the files it may touch (that group's files, inside the task's). Fix the code, never the
  test; report `files_changed` and what stayed unfixed;
- one run: `$STATE verify --scope all --after-fix "<n> regressions: <one line each>"`.

Red again → the same once more. Exit 6 `SUITE_BUDGET` — past `batch.max_suite_runs`
(shipped 8) — is the human's run: the pick in the dialog, or the command it prints, in their
own terminal. **Stop.**
