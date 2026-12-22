# Weight — how heavy a change is, measured

A task's mode (light, guarded, full) comes from its **weight**: six axes, 0 to 2
each, summed. The table is the plugin's `weight.json`
(`skills/ai-init/templates/.ai/policies/weight.json`) with the project's own
changes, `.ai/policies/weight.project.json`, laid over it: objects merge, other
values replace. Beside them sits `weight.md`, a generated mirror carrying the
`sha256:` of the merged table. Never edit the mirror; edit `weight.project.json`
and run `state.py weight --mirror`. This page is the prose: why each rule is what it is.

After more than four idle hours, `start` offers to park the task, resume it or
stop. Set `tasks.stale_hours` in the project weight table to change the delay.
Run `state.py park --by <name>` in your terminal and retry the new start.
Dirty files remain in place. Restore with `state.py unpark --id <id>` when
the active slot is empty. Both storage modes use `.ai/state/parked/<id>.json`.

New specs default to 250 lines. Override `docs.spec_max_lines` in the project
weight table. Run `state.py doc check --kind spec <path>` with `--research`
when research ran. Keep evidence in `<slug>.facts.md` and list exclusions
under “Not in version 1”. Existing specs need no migration.

## When guarded work can skip review

Fresh projects set `modes.guarded.review` to `by_files` in
`.ai/policies/weight.project.json`. Existing projects keep `one` until
they opt in. Set `review_free_max_files` under the same key's parent to
choose a smaller limit than 20. A missing limit defaults to 20. Values
outside 1–20 require review.

RiskRails counts distinct changed paths since the task began. A rename counts
both paths. The current tree needs a passing full suite, settled end-to-end
verification and both facts green. Batch work, an unknown score, any axis at 2,
weakened tests, unresolved findings or missing evidence keep the review.
`status --json` reports eligibility in `next_action`. Close measures again
and records `review_waived` with the count and limit on a successful waiver.
Full and irreversible tasks keep their review and approval requirements.

```
state.py weight --files "a,b" [--goal "…"] [--declare axis=n:"evidence"]… [--json|--long]
```

Seven lines, one per axis plus the verdict. `--long` adds the evidence lists
(per-file reference counts, hints, replaced declarations), ≤ 20 lines. `--json`
gives the machine form. It needs no task and writes nothing; `start` records
the same measurement into the task, and `verify` and `close` re-score it.

```
scope          2  hooks/guard/paths.py matches hot_paths hooks/**
behaviour      1  changes an existing path, limited (declared)
reversibility  0  git revert returns everything
domain         0  no money, identity or personal data (declared)
novelty        0  the pattern family exists (declared)
coverage       0  1 of 1 code files have a test
W 3 → guarded   hints none · unknown none · light ≤2 · guarded 3–7 · full ≥8 or reversibility/domain=2
```

## The axes

| Axis | 0 | 1 | 2 | Measured by |
|---|---|---|---|---|
| scope | no references, leaf template | referenced from 1–5 files | > 5 files, or a `hot_paths` match | reference count of each declared file |
| behaviour | adds or presents | changes the output of an existing path, limited | changes a process: state machine, async, ordering, transaction | the session; keyword and new-file floors |
| reversibility | `git revert` returns everything | a step is needed (cache, config, deploy, sync) | data, schema, infra or an external write | `needs_step` / `irreversible` globs |
| domain | none | customer-visible, no money | money, tax, fiscal, identity/auth, personal data | `modules` / `customer_visible` globs, else the session |
| novelty | the pattern exists in the repo | adaptation | new mechanism, dependency or framework feature | the session; a manifest among the files → ≥ 1 |
| coverage | tests cover and bite | partial | none → characterization first (C2) | a test file named after each declared code file |

`W = Σ axes`. The modes, with the numbers read from `weight.json.modes`:
light ≤ 2, guarded 3–7, full ≥ 8, or reversibility = 2, or domain = 2. When
both reversibility and domain are 2, the mode is full_irreversible: three
human stops, and the confirmation names the operation. Light has no stop of its
own (no plan to accept, no approval); the questions that exist in every mode are
the project's `workers` and `simplify` settings under `ask`, which put one
question each to the human (`off` removes it, `on` answers it), and research
per stage.

**Why light ≤ 2 and not ≤ 3.** At ≤ 3, a regex fix in a hot guard script (scope 2 +
behaviour 1) and an ArgoCD `env/dev` manifest (reversibility 1 + scope 1 +
behaviour 1) would be light, and both analyses want them planned. At ≤ 2, every
case in the spec's SQ1 table lands where it should, and no other case moves.
`tests/test_weight.py::TestSQ1` scores all thirteen rows.

## What is measured, and what is declared

- **A measurement is a floor.** The session may raise any axis with
  `--declare axis=n:"evidence"`. A declaration below a measurement is replaced
  by the measurement, and `--long` says so. Scope is never declared alone. It
  is the only deterministic pre-diff proxy for blast radius, and an optimistic
  model is the risk this table exists to remove.
- **UNKNOWN scores 1** (`rules.unknown_scores`) and is listed on the verdict
  line. Behaviour, novelty and (outside the module globs) domain are the
  session's to declare. Left undeclared, each costs one point, so declaring is
  cheaper than not declaring.
- **Floors the session cannot go under.** A `behaviour.keywords` word in the goal,
  or in a declared file that exists, makes behaviour ≥ 1. A dependency manifest
  among the files makes novelty ≥ 1.
- **Zeros nobody needs to declare.** If every declared file is new, behaviour
  is 0: nothing existing changes. If every declared file matches
  `coverage.test_globs`, behaviour, domain and novelty are 0: a test-only
  change presents nothing to users.
- **Documents only.** With a `documents` table in weight.json, a change whose
  files are all documents or tests (and at least one a document) scores
  behaviour, domain and novelty 0 with the evidence "documents only"; file text
  no longer counts toward behaviour, the goal's keyword still does, and a hint
  or `--declare` still raises. `start --amend` adding a code file restores the
  zeroed axes at the next `verify` or `close`. Without the `documents` key
  nothing changes.
- **Hints raise by one, once per axis** (`rules.hint_raises_by`,
  `hint_raises_once_per_axis`). A hint raises the measurement, and a declaration
  below it is replaced. So an auth-shaped path cannot be declared down to 0.

## Scope: references, not lines

At `/plan` there is no diff, so "changed symbols" do not exist yet. For each
declared file, `weight.py` counts the files that contain its identifier. The
identifier is the basename without extension, as a whole word, through `git grep
-lwI` (or a walk when there is no git). A template or config file (`.twig`,
`.yaml`, `.json`, …) is loaded by its path, so its repo-relative path is the
needle. The file itself and the test files are not counted. The bands are
`[0, 5]`: 0 refs → 0, 1–5 → 1, more → 2. A `hot_paths` match is 2 whatever the
count.

The limits are deliberate (FC-D1):

- **The grep budget.** Scope is measured on the first ten declared files, within
  five seconds for all of them. A file past either limit is UNKNOWN (1), never
  2.
- **A common word is not a reference.** If an identifier appears in more than a
  quarter of a tree of twenty files or more (`index`, `utils`, `state`), the
  count measures the word, not the file's callers. The file scores UNKNOWN (1).
- **A file called only through configuration under-counts.** Declare scope
  upward when you know its callers.
- **Scope is not re-scored after the work.** A raise there would only move light
  to guarded once the work is done. Re-scoring is upward only, and only on
  reversibility and domain, the two hard axes (`rules.rescore_axes`), from the
  real diff at `verify`/`close`.

## Scope pins

`weight` previews the files that `start` can add to scope. A file under
`axes.coverage.test_globs` or `golden_globs` qualifies when it contains a
declared file's relative path or basename as literal text. Only concrete
paths trigger a search. Matching steps may edit these files. The list of
required tests stays unchanged.

The search covers tracked and non-ignored untracked files. If it takes
two seconds, fails or finds more than 40 additions, it adds none and
prints the reason. Otherwise the command prints the pins and `start`
records them in `scope_pins`. Scoring and re-scoring exclude automatic pins.

Use `start --amend --files "+a" --human` for files requested in a recorded
human turn during this task. The amendment cites the turn number. Other
amendments still need `--why`.

## Reversibility and domain

Both are measured from paths at `start`. Re-scoring adds content: a diff hunk in
a `needs_step` file that matches `irreversible_content` raises reversibility to 2.
The shipped `irreversible_content` list is SQL-shaped (FC-D3). A repository
whose irreversible operations are file deletions in user trees adds its own
pattern (this one would add `delete(`). Otherwise such a migration is full,
not full_irreversible.

**Known edge.** Hints add to a measurement, so a template under `templates/**`
(customer-visible, domain 1) whose name is auth-shaped (`login*`, hint +1)
reaches domain 2, and therefore full. The spec's font-in-login case is light
because its template sits in a theme directory that `customer_visible` does
not list. A project whose login templates live under `templates/` and that
wants font changes there to be light narrows its `customer_visible` or its
hint paths.

## Modes and the old tiers (FC-B1)

Two statements, both true, for different purposes:

1. **Rules map by effect.** A change that the old table put at T4 *because of
   what it does* (it allows what was denied, or changes approval or install)
   scores behaviour 2, and lands in full by its weight, not by a label.
2. **The compat `tier_set` label is cost-equivalent**, for report continuity
   only: light → T2, guarded → T4, full → T5, full_irreversible → T6. It is
   journaled for a release beside the mode, so token reports across the
   change still compare. It never decides a gate.

## Suite budget

By default, each task has 600 seconds of suite time and a ceiling of 20 runs.
Set `tests.suite_seconds_max` and `tests.suite_runs_ceiling` in
`.ai/policies/weight.project.json` to change those limits. A suite that starts
at 599 seconds can finish. Once either limit is reached, the next launch needs
human authorization. Failed, timed-out and narrowed suites count. Step checks
and e2e runs use neither allowance.

Before launching the suite, `verify --scope all` runs the declared tests of
each unfinished plan step. A red check stops verification without charging
the suite. Completed runs stay on record if the next phase is interrupted.

For the previous count limit, set `tests.budget` to `"count"` and set
`tests.max_suite_runs` (default 2). With only the old limit set, verification
prints a notice once per task and uses `"time"`. Batch mode also caps launches
at `batch.max_suite_runs` in both modes.

## Batch — one task for a whole plan (sdlc-lite)

Worker dispatch uses the effective mode, including manual raises and hard-axis
escalation, before applying W's guarded concurrency split. A W 2 task raised
to guarded gets its guarded limit; a full high-W plan with one ready step has
one executor. The configured cap is only one bound: free slots and disjoint
ready steps also limit a wave. See [workflows](workflows.md#who-implements).

`/rr-build-all` runs a programme plan as one task (`docs/sdlc/specs/batch-build.md`). The
mode stays the weight's — a whole-plan task usually lands in full by its scope — and the
table supplies separate review and run limits for the loop.

```json
"batch": {"default": false, "review_rounds_max": 3, "max_suite_runs": 8, "parallel": 3, "tier": "BALANCED"}
```

- **`review_rounds_max` 3, not 2.** The standard two passes are one full review and one scoped
  re-review of one row's change. A batch task's fix batch spans many files and several
  subagents, so every pass is a full one, and the developer's rule — "after three failed
  reviews, a human" — is the fourth pass refused: `REVIEW_BUDGET`, exactly as today.
  There the human may also lift the limit for the task (`review --unlimited`).
- **`max_suite_runs` 8.** One run after the last step, one after its fix batch, and up to two
  per review round for three rounds. Past it, `SUITE_BUDGET` is the human's run.
- **`parallel` 3, `tier` BALANCED.** Three or more agents at once never run above BALANCED
  (`model-routing.md`, "Fan-out"); the reviewer keeps the mode's tier.
- **`default` false.** A project turns the loop on for every task with it; `start --batch
  --by` turns it on for one task, `--no-batch` off. A table without the section runs with these
  numbers (`BATCH_DEFAULTS` in `skills/ai-task/rr_state/policy.py`); `/rr-setup --update` adds it.

What the loop does not change: the scope guard, the two facts, the e2e rule, the gate in full
mode, and "the mode only rises". `state.py batch off --by … --why …` returns a task to the
standard budgets, counting what it already spent; `batch on` during a task lowers the rigor
and is the human's, from their own terminal.

## Changing the table

Edit `.ai/policies/weight.project.json`, then run `state.py weight --mirror` and
commit both. `tests/test_weight.py::test_mirror_fresh` fails while the shipped mirror is
stale. Lowering a measured axis, or a mode, for one task is a human's act:
`--mode … --by <name>` on `start`, journaled; raising a mode the same way is
anyone's.
