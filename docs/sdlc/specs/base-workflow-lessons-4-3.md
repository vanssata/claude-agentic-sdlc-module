# Spec: The 4.3 lessons in the base workflow (4.4.0)

## Intent

**Problem.** The 4.3.0 build (`T-2026-11-15-1312-ui-first-approvals`, full, 17 steps)
kept a lessons file, `docs/sdlc/specs/ui-first-approvals.lessons.md`. Of 15
implementers, 3 were green on the first try. The other twelve lost rounds to causes
the base workflow can prevent:
- the Bash guard refusing a long shell edit (4 steps);
- goldens no plan row named (4 of 6 amendments);
- a template change that skipped the two update suites (the one red suite run);
- a requirement with no failure case (both review HIGHs);
- texts whose readers nobody named (3 gaps).

The record also has defects in `state.py` and the skills:
- `ask` reprinted every earlier question: 28 blocks for seven asks.
- `answer` wrote the model's own picks as "by vanssa via prose".
- `start --amend` cannot change a step's `after` or files. A wrong `after` costs
  `close --abandon` and a new `start`: two restarts in WP1.
- `/rr-spec` has no refine path.

**Outcome.**
- An implementer brief, a fixer brief, a plan row and an architect brief each carry
  the 4.3 rule that would have saved the round. A text test pins each rule.
- `state.py start --amend --step <id>` widens one step not yet done and refuses
  everything else. The refusal writes nothing.
- `state.py ask` prints only the question it added, plus a pending line.
- `state.py answer --topic … --via self` records the model's pick as its own, and
  `questions --sync` keeps it.
- Every `/rr-build-all` run keeps a lessons file beside its spec, and the next
  `/rr-spec` reads it first.
- Released as 4.4.0. The platform diet moves to 4.5.0.

**Affected users and systems.**
- Every user project, through:
  - the shipped `ai/agents/*.md`;
  - the spec, lessons and `testing.md` templates;
  - the skills `/rr-plan`, `/rr-build-all`, `/rr-spec` and `/rr-build`;
  - `state.py`'s `start`, `ask` and `answer`.
- This repository: `tools/state-partition.py`, `tools/sync-version.py`, `CLAUDE.md`,
  `AGENTS.md`, `ROADMAP.md`.

**Constraints and non-goals.**
- Nothing on a step is ever removed (Q3).
- `--via self` is only attribution, and only on topic questions. Who may answer
  what for themselves stays with `agentic-sdlc-modes` (Q4, `ROADMAP.md:42-45`).
- No refactoring rides along (C3). Splitting modules, the `.pylintrc` limits and
  private scratch directories for parallel implementers are out of scope.

**Open questions.** OQ1 below; not blocking.

### Decisions taken

From `docs/sdlc/intent/base-workflow-lessons-4-3.questions.md`:

- **Q1, scope: C (free text).** The text lessons 1–7 and 9, the tools of 11, the
  `state.py` changes of 8, and step amend (10). A lessons file is kept during the
  implementation, one row per step, as in 4.3.
- **Q2, release: A.** 4.4.0, as the last step of the branch. The diet moves to
  4.5.0, and `ROADMAP.md` §5 is renumbered in the same task.
- **Q3, step amend: A.** Widen only: files, tests and `after` edges, on a step not
  yet done. A cycle, an unknown step or a done step is refused. Journaled like
  `scope_change`.
- **Q4, `answer --via`: A.** Attribution only, on topic questions only. Task and
  gate questions keep today's routes.
- **Q5, lessons file: A.** Standing. `/rr-build-all` keeps
  `docs/sdlc/specs/<slug>.lessons.md` by default, and `/rr-spec` reads the
  previous one first. This task is its first user.
- **Q6, `ask` output: A.** Only the question added, plus `N pending: …`. The full
  list stays on `state.py questions`.

## Requirements

`[n]` is the behaviour axis (CLAUDE.md, "Changes under skills/"). `(Ln)` is the
lesson number, which is the row of the cost table in the Intent.

- **R1 [0] (L1)** `ai/agents/implementer.md`, "While implementing", gains one rule:
  - edit with the runtime's file tool, Edit under Claude Code and apply_patch under
    Codex, one file per call;
  - never a heredoc, `sed -i` or a batched script, because the Bash guard refuses a
    command over 4096 characters that names a guarded path or a `state.py` verb.

  Proof: `tests/test_lessons_template_texts.py` asserts the rule, and asserts that
  its number equals `LONG_CMD` (`hooks/guard/paths_bash.py:33`).
- **R2 [0] (L5)** The implementer's RESULT keeps `observations:` and gains
  `interfaces_for_<step>:`. The `/rr-build-all` §3 brief names who reads each text
  and the `file:line` it describes. After each wave, the session sorts every
  `observations` entry into a follow-up, a `memory risk add` or none. Proof: the
  template text test, and `tests/test_lessons_skill_texts.py`.
- **R3 [0] (L6)** In `/rr-build-all` §5, a fixer brief makes "test first" a
  numbered step. A RESULT without a `failing_before:` line goes back (C2). Proof:
  the skill text test.
- **R4 [0] (L2)** `/rr-plan` and `ai/agents/planner.md` add three rules:
  - for every command, refusal or text a row changes, run
    `grep -rl '<fixed phrase>' tests/ tests/fixtures/`;
  - put every hit into that row's files;
  - name the function and the place the text is printed, not only the file.

  Proof: both text tests.
- **R5 [0] (L3)** The template bullet in `CLAUDE.md` and `AGENTS.md`, "Changes
  under skills/", adds:
  - `tests/test_regenerate.py` and `tests/test_update_characterization.py` to the
    step's tests;
  - `tests/fixtures/update/goldens/*.txt` to its files, when the template is one
    that gets installed.

  Proof: `tests/test_repo_instructions_texts.py`. This does not go through
  `doc_tests` (concern 1).
- **R6 [0] (L4)** The Requirements comment in `skills/project-init/templates/spec.md`
  and the `/rr-spec` §4 brief gain one rule. A requirement that moves, overwrites or
  deletes a user's files names its failure cases: it stops halfway, it runs twice,
  and what it never touches. Proof: the template text test.
- **R7 [0] (L7a)** `/rr-build-all` §3: a characterization golden recorded while
  another step of the same wave edits the code it runs comes from `git archive HEAD`,
  unpacked into the implementer's own scratch directory. Proof: the skill text test.
- **R8 [0] (L7b)** The "Three scopes" bullets of
  `skills/ai-init/templates/.ai/policies/testing.md` gain one rule: a pty or
  interactive test waits for the output it expects, with a timeout, and never
  sleeps. The rule stays outside "## Verification", which has a line budget
  (`test_instruction_budget.py:67-75`). Proof:
  - the template text test;
  - `test_update_characterization` re-recorded;
  - `test_regenerate` green.
- **R9 [0] (L9)** `/rr-spec`:
  - §1 reads the binding policies before the first question: `.ai/policies/`, the
    constitution, the ADRs, and the last lessons file, totals row first.
  - §1 gains a refine path for an existing spec:
    - new questions go through `ask --topic`;
    - earlier answers are never edited, and a reversed decision is a new question;
    - only the touched sections are redesigned;
    - a `Revised <date>: Q<n>` line goes under the title.
  - §3 lists `.ai/policies/`.
  - §2 keeps its numbers and phrases (`test_picker_first_texts.py:19-25`).

  `/rr-plan` revises an existing plan instead of copying the template over it.
  Proof: the skill text test checks the order inside §1, and the picker test stays
  green.
- **R10 [0] (Q5)** The lessons file becomes standing:
  - A new template, `skills/project-init/templates/lessons.md`. Its header line
    equals line 8 of `ui-first-approvals.lessons.md`, and it adds "no secrets,
    tokens or personal data in error text".
  - `/rr-build-all` §2 copies it to `docs/sdlc/specs/<slug>.lessons.md`, in the
    task's own `--files`.
  - §3 adds one row after each `step-done`.
  - §6 adds the totals row, ranked by cost, before `/rr-ship`.

  Proof: the template text test compares the two header lines, and checks that
  every `docs/sdlc/specs/*.lessons.md` carries that header.
- **R11 [1] (L10)** `start --amend --step <id>` widens one step not yet done.
  Proof: `tests/test_step_amend.py`.
  - **Success:**
    - files, tests and `after` are appended;
    - the guard's `allowed_files` includes the new files;
    - one `scope_change` event is written, with the Interfaces data;
    - the task.md line is written;
    - `steps --ready` follows the new edge;
    - in batch, an implied edge is printed as an `ordered:` line.
  - **Failure cases.** Each exits 1, and `state.json`, `events.jsonl` and
    `task.md` are byte-identical before and after:
    - the step is unknown, or done;
    - the edge makes a cycle, directly (`s8 → s9 → s8`) or through an implied edge;
    - the step names itself in `after`, or an unknown step;
    - an entry starts with `-`;
    - `--why` is missing, or there is nothing to add;
    - the task has no steps;
    - `--after` comes without `--step`, or `--step` without `--amend`.
  - **No-ops.**
    - A re-run with the same values prints `unchanged` and writes nothing.
    - An in-progress step that gains an unfinished dependency keeps its status and
      gets a note.
    - A crash before `task.save` leaves the state unchanged: one atomic save
      (`task.py:111-122`).
  - **Today's file-only form does not move:** `test_ai_task_state.py:541-556`, and
    its payload stays exactly `{"added","why"}`.
- **R12 [0] (L8a)** `ask` prints the `asked →` line, then only the questions it
  added. When others are pending, it adds `N pending: Q1, Q3`. Proof:
  `tests/test_questions_self_and_ask.py`:
  - a second ask prints Q2 only, then `2 pending: Q1, Q2`;
  - a topic ask behaves the same;
  - `--batch` prints every new question;
  - `light.txt:212-221` stays byte-identical;
  - `WAITING_FOR_ANSWERS` stays the last line (`test_ai_task_state.py:1538-1543`).
- **R13 [2] (L8b)** `answer --topic S … --via self` writes
  `[Answer]: B — by <runtime> via self at <TS>`. Proof (same file):
  - it is refused without `--topic`, and nothing is written;
  - after a self-answer, `questions --sync --topic` leaves the line byte-identical
    and does not credit the file route; this fails on today's tree, because
    `TRAILER_RE` (`questions.py:35-36`) does not know `self`;
  - `questions --format md` renders "via self";
  - a free-text answer that ends in a fake trailer has its em dash replaced;
  - a later human answer overwrites the line;
  - `memory_compact.py:27` and `questions.py:34` accept the same values;
  - no journal file is created (OQ1).
- **R14 [0] (L11a)** In its second phase, `tools/state-partition.py --write` fills
  `kind`, `signature` and `value_hash` from `rr_state/*.py`, and appends names it has
  no record for. It prints `added:` and `PROBLEM:` lines and never deletes. Proof:
  `tests/test_state_partition_write.py` on a synthetic package; the existing case
  (`test_state_layout.py:648-650`) stays green.
- **R15 [0] (L11b)** `tools/sync-version.py` sets and checks three forms of the
  version in `README.md`, `docs/installation.md` and `docs/getting-started.md`:
  `npx riskrails@X`, the README badge and the release-tag link. Older versions in
  history lines are left alone (`README.md:66`, `docs/installation.md:271`). Proof:
  `tests/test_sync_version_docs.py`; `test_release.py` stays green.
- **R16 [0] (rows)** `CLAUDE.md` and `AGENTS.md` gain "### Changes under
  skills/ai-task/rr_state/":
  - an import from the same layer or a higher one is a `SCOPE_CHANGE_REQUIRED`;
  - a new or changed name runs `tools/state-partition.py --write` in the same step,
    with `partition.json` in that step's files.

  `AGENTS.md` "Things Codex gets wrong" gets CLAUDE.md's two lessons. Proof: the
  repo-instructions test.
- **R17 [0] (rows)**
  - The `/rr-build-all` §3 brief lists the tests and goldens that pin what the step
    changes, with "adapt them before the first run".
  - `/rr-spec` §5: every `file:line` in a spec is grepped when written.
  - The architect brief asks:
    - which tests and goldens pin each change;
    - the failure cases of any requirement that moves user files;
    - who reads each text.

  Proof: the skill text test.
- **R18 [0] (Q2)** The release:
  - `sync-version.py 4.4.0`, and a `CHANGELOG.md` section `[4.4.0]`;
  - `ROADMAP.md:105` reads "for 4.5.0";
  - the bullet at `ROADMAP.md:42-45` says the attribution part is done;
  - the README test count is measured.

  Proof: `sync-version.py --check` exits 0, and `test_release.py` is green.
- **R19 [0] (Q5)** `docs/sdlc/specs/base-workflow-lessons-4-3.lessons.md` has one row
  per step and a totals row. Proof: R10's header test, and the session's check at
  close.

## Design

### Step amend (R11)

**Command layer.** `start_amend` (`rr_state/start.py:242-260`) branches on
`args.step`. `cmd_start` refuses `--step` or `--after` without `--amend`.

**Core function.** A new `task.amend_step(steps, step_id, files, tests, after, batch)`
returns `(gained, implied)`. It lives in `task.py`, layer 3, so the import from
`start` (layer 7) goes downward. It works in four steps:
1. Validate the input:
   - the step exists, with the text of `steps.py:30`;
   - the step is not done;
   - no entry starts with `-`.
2. Append the new files, tests and `after` edges: deduplicated, in the given order.
3. In batch, compute implied edges, only for pairs that include the amended step
   and where both steps are not done. Plan order decides the direction, as in
   `order_shared_files` (`task.py:296-308`).
4. Run `check_steps(steps, implied)` (`task.py:311-340`). This reuses its texts for
   an unknown step, a self edge and a cycle, and its hint for implied edges.

`fs.die` exits before `task.save`, so a refusal writes nothing.

**State shape.**
- `state["steps"][i]` keeps its fields: `id`, `files`, `tests`, `after`, `status`,
  `tree_before`, `tree_after`.
  - `files`, `tests` and `after` only grow.
  - `status` and `tree_before` are untouched.
- `state["amendments"]` gets
  `{"ts","added","why","step","files","tests","after","implied"}`.
  - `added` holds the paths new to `task_files`.
  - `added` keeps the old key, so the memory reader (`memory_compact.py:458-459`)
    still fills its fields.

**Scope guard.**
- `arm_scope(state)` (`start.py:83-90`) rebuilds `allowed_files` from
  `task.task_files`, which already unions every step's files and tests
  (`task.py:247-252`).
- The widening is the same as today's `--amend --files`, so no hook changes.

**Ordering.**
- `ready_steps` (`task.py:343-348`) reads `after` live, so `steps --ready` and
  `step-done`'s next step (`steps.py:55-57`) follow at once.
- `step-done` splits files into the step's own and the others' (`steps.py:45-47`).
  The added files count as the step's own.

**Display.**
- `report.py:256-257` keeps the file-form line and adds a step form.
- The step form deliberately does not match `AMENDED_RE`
  (`memory_compact.py:37`). Memory reads the journal's data and falls back to the
  text line only when a line exceeds 4 KB.

**Rejected alternatives:**
- `close --abandon` plus a new `start`: loses the verify runs, the review passes and
  the journal's continuity.
- Replacing the steps with `--plan-file`: allows removal, against Q3.
- A verb `steps amend` in `steps.py`: it would import `start.arm_scope` from the
  same layer, and moving that function is a refactoring inside a feature (C3).
- A new event `step_amended`: it has no reader of its own (`journal.py:17-18`), and
  it would move `light.txt:210`.
- Implied edges over all steps: adds `after` to done steps, and to unrelated pairs
  when batch was turned on mid-task.

### `--via self` (R13)

**Where it changes.**
- `cli.py:98`: the choices gain `self`.
- `cli.py:95`: the `--by` default becomes `None`. `cmd_answer` resolves it, in this
  order:
  1. `args.by`, if given;
  2. the runtime's name, for `self`;
  3. `$USER`.
- `cmd_answer` (`questions_cmd.py:148`) checks the refusal first.
- The line itself is written by `rr_questions.answer_line` (`questions.py:191-204`),
  called from `apply_answers` (`questions_cmd.py:145`).

**The sync bite.** `VIA_VALUES` (`questions.py:34`, today
`picker|prose|file|terminal|unattended|dialog`) gains `self`. Without this,
`parse_answer_body` misses the trailer, and `questions --sync` re-records a
self-answer as the human's file answer. Its twin in `memory_compact.py:27` gets
the same change.

**The journal.**
- `question_answered` is emitted only when a task is in flight
  (`questions_cmd.py:167-174`).
- A task's question cannot carry `self`, so no event payload changes.

**Rejected alternatives:**
- Free text in `--by`: not machine-readable.
- `self` on task questions: that is Q4=B.
- Journaling a topic answer into the task in flight: it mixes two records, and
  `/rr-spec` usually runs with no task in flight.

### `ask` (R12)

Only `questions_cmd.py:111-113` changes: `render_prose(new)`, then the pending line.

Rejected:
- `--quiet`: Q6=B.
- Printing the ids only: a runtime without the dialog needs the question text.

### Lessons template (R10)

One template, copied by `/rr-build-all` §2.

Rejected:
- `.ai/reports/<task>/`: the minimal-git-footprint rule wants one file per spec.
- The header inline in `SKILL.md`: no single source for the test.

### `state-partition` phase 2 (R14)

With `--write`, in phase 2 (`state-partition.py:568-570`), the tool parses each
`<package>/<mod>.py` with `statement_names` (`:212-227`):

- **An existing record:**
  - its kind is refreshed;
  - its signature changes only when the parameter tokens differ, after dropping
    `params_added`, so the records stay byte-stable;
  - its `value_hash` is recomputed with `hash_of` (`:247-250`) when the hash it holds
    is not null.
- **A new name** is appended with `inferred:"shell", label:"shell"` and printed as
  `added:`.
- **A name that is missing, or owned by another module,** is printed as `PROBLEM:`
  and never deleted.

The file is written with `dump_partition` (`:433`), and only when at least one
module was read.

Rejected:
- The 4.3 scratch-script recipe: it would be repeated in every step.
- Re-deriving in phase 1: that needs the old monolithic `state.py`.

### `sync-version` docs (R15)

Three anchored forms of the old version:
- `npx riskrails@<old>`
- `badge/version-<old>-`
- `releases/tag/v<old>`

The setter rewrites them only for a version with no prerelease part. `--check`
compares them with `package.json` and skips a doc that is missing. The release
test's temporary copies hold only the four manifests (`test_release.py:30-34`), so
the existing cases are unaffected.

Rejected:
- Replacing every version string: it rewrites history lines.
- Marker comments: they do not fit the badge line.

## Interfaces

### Commands

```
state.py start --amend --step ID [--files "+a,+b"] [--tests "+t"] [--after "+s9"] --why TEXT
state.py answer --topic SLUG Q1=B --via self [--by NAME]       # --via {picker,prose,self}
python3 tools/state-partition.py --write [--package DIR] [--partition FILE]
python3 tools/sync-version.py X.Y.Z | --check [--tag vX.Y.Z]   # now also the three docs
```

### Refusals

Each exits 1 and is prefixed `state.py: `. The cycle, self-edge and unknown-step
texts stay those of `check_steps`.

```
--step and --after belong to 'start --amend --step <id>': they widen one step of the task in flight
--after needs --step <id>: an after edge belongs to one step
--amend --step s8 needs --files, --tests or --after ("+a,+b"), and --why "<why the step needs them>"
start --amend only adds: "-x" would remove — nothing on a step is ever removed
task T-… has no steps: widen it with 'state.py start --amend --files "+a" --why "…"'
no step s99 (have: s1, s2)
step s3 is done: a done step is not amended. Amend a step not yet done, or widen the task with 'state.py start --amend --files "+a" --why "…"'
--via self records the model's own pick on a topic question (--topic SLUG); a task's question is the human's: relay their pick with --via picker or --via prose
```

### Printed lines

```
step s8 amended: +files a, b · +tests t · +after s9 (42 files in scope)
ordered: s12 after s8 (shares a)
note: s8 is in progress and now waits for s9, which is not done: 'steps --ready' leaves it out until s9 is done
step s8 unchanged: a, after s9 already there
3 pending: Q1, Q3, Q4
```

### task.md line

```
amended <TS> step s8: +files a · +tests t · +after s9 — <why>
```

### Journal

The event is `scope_change`, with actor `agent`.

- **Detail:** `s8: +files a · +tests t · +after s9 — <why≤200>`
- **Data:**

```json
{"added":[],"why":"","step":"s8","files":[],"tests":[],"after":["s9"],"implied":[["s12","s8","a"]]}
```

### Lessons header

```
| step | files | agent / model | first try green | problems (error text, at most two lines) | what fixed it | review findings | tokens | what the base behaviour should change |
```

### Brief texts

**Implementer, "While implementing":**
- "Edit with the runtime's file tool — Edit under Claude Code, apply_patch under
  Codex — one file per call; never a shell heredoc, `sed -i` or a batched edit
  script: the Bash guard refuses a command over 4096 characters naming a guarded
  path or a `state.py` verb."
- "An existing test or golden the brief names as pinning this change is adapted
  before the first run."
- "A text a human or a model reads says what its code does: read the `file:line`
  the brief cites first."
- The output gains:
  `interfaces_for_<step>:  # only when a later step wires what this adds: exact names, signatures, texts`

**Fixer, `/rr-build-all` §5:**
"(1) write the test that pins the finding; (2) run it, put its failing line in
RESULT as `failing_before:`; (3) fix the code; (4) run it green. A RESULT without
`failing_before:` goes back (C2)."

**Planner and `/rr-plan`:** R4.

**Architect, `/rr-spec` §4:** R17.

**`/rr-spec` §1:**
- Before the first question, read the binding policies, then the last lessons file,
  totals row first:
  `git log -1 --name-only --format= -- 'docs/sdlc/specs/*.lessons.md'`
- The refine path, as R9 states it.

## Tests and goldens that pin each change

Grepped by the architect, lesson 2. The plan re-runs the grep when it is written.

| Change | Pinned by | Moves? |
|---|---|---|
| `ask` output | `tests/fixtures/state/goldens/light.txt:212-221`; `test_ai_task_state.py:1538-1543` | no |
| `--via` choices, `answer --help` | `goldens/help.txt:56,65`; `test_ai_task_state.py:1440` | yes |
| `[Answer]: … via prose` | `light.txt:480`, `full.txt:292` | no |
| `VIA_VALUES` | `tests/fixtures/state/partition.json:98` (`value_hash`) | yes |
| `start --help` | `help.txt:178-204`; `test_skills_surface.py:233-238` | help.txt yes |
| file-form amend | `guarded.txt:88-91,199`; `test_ai_task_state.py:541-556`; `test_memory_compact.py` | no, must stay identical |
| `check_steps` texts | `test_ai_task_state.py:2959-2978` | no |
| new `amend_step` | `partition.json` (`task`); `test_state_layout.py:239-243` | yes |
| `implementer.md` | `test_tight_code_texts.py:28-32`; `test_skills_surface.py:227`; `test_shared_tree.py:31`; `test_project_update.py:255` | history only |
| `planner.md`, `spec.md`, `lessons.md` | `test_project_update.py:255` | history only |
| `testing.md` template | `tests/fixtures/update/goldens/apply.txt`, `errors.txt` (sha256); `test_instruction_budget.py:67-75`; `test_regenerate.py:220-228` | apply and errors yes |
| `/rr-spec` | `test_picker_first_texts.py:19-25`; `test_instruction_budget.py:276-279` | no, if §2 is kept |
| `/rr-build-all` | `test_skills_surface.py:225-231,243-251,289-291` | no |
| `/rr-build` | `test_instruction_budget.py:67-75` | no |
| `sync-version` | `test_release.py:55-95,163-170` | no |
| `CLAUDE.md`, `AGENTS.md`, `ROADMAP.md` | nothing | n/a |

## Proposed steps

The plan owns these rows; `/rr-plan` re-greps them.

| id | files (goldens included) | tests | after |
|---|---|---|---|
| s1 partition tool | `tools/state-partition.py`, `tests/test_state_partition_write.py` | that test, `test_state_layout` | — |
| s2 version tool | `tools/sync-version.py`, `tests/test_sync_version_docs.py`, `CONTRIBUTING.md` | that test, `test_release` | — |
| s5 templates | `ai/agents/{implementer,planner}.md`, `skills/project-init/templates/{spec,lessons}.md`, `skills/ai-init/templates/.ai/policies/testing.md`, `skills/project-update/history/**`, `tests/fixtures/update/goldens/{plan,apply,errors}.txt`, `tests/test_lessons_template_texts.py` | that test, `test_tight_code_texts`, `test_project_update`, `test_regenerate`, `test_update_characterization`, `test_shared_prompts_model_free`, `test_shared_tree`, `test_instruction_budget` | — |
| s7 repo instructions | `CLAUDE.md`, `AGENTS.md`, `tests/test_repo_instructions_texts.py` | that test | — |
| s3 step amend | `rr_state/{task,start,cli,report}.py`, `skills/ai-task/state.py`, `tests/fixtures/state/partition.json`, `tests/fixtures/state/goldens/help.txt`, `tests/test_step_amend.py` | that test, `test_ai_task_state`, `test_state_characterization`, `test_state_layout`, `test_skills_surface`, `test_memory_compact` | s1 |
| s4 ask, via self | `rr_state/{questions,questions_cmd,cli}.py`, `skills/ai-task/state.py`, `skills/ai-task/memory_compact.py`, `partition.json`, `help.txt`, `tests/test_ai_task_state.py`, `tests/test_questions_self_and_ask.py` | that test, `test_ai_task_state`, `test_state_characterization`, `test_state_layout`, `test_memory_compact` | s3 (they share `cli.py`, `state.py`, `partition.json` and `help.txt`) |
| s6 skills | `skills/{rr-plan,rr-build-all,rr-spec,rr-build}/SKILL.md`, `docs/faq.md`, `tests/test_lessons_skill_texts.py` | that test, `test_skills_surface`, `test_picker_first_texts`, `test_instruction_budget`, `test_shared_prompts_model_free` | s3, s4, s5 |
| s8 release (session) | the four version files, `README.md`, `docs/{installation,getting-started}.md`, `CHANGELOG.md`, `ROADMAP.md` | `test_release`, `test_sync_version_docs` | all |

**Waves.** {s1, s2, s5, s7}, then s3, s4, s6 and s8 one after another.

**Layers.** `questions` 1, `task` 3, `start` and `questions_cmd` 7, `cli` 9. Every
new import goes downward.

**Task files.** The lessons file is in the task's own `--files`, and every step adds
its row.

**Start command.**

```
start --mode full --by vanssa --declare behaviour=2:"answer --via self changes what questions --sync treats as answered (VIA_VALUES)"
```

**Briefs.**
- s3 and s4 re-record `help.txt` alone in their wave and check `git diff --stat`.
- s3 and s4 run `state-partition --write`.
- s5 records the update goldens from the working tree, since no other step in its
  wave touches `skills/`.

## Policy conformance

| Policy | How the design honours it |
|---|---|
| C1 production is the truth | Two defects found outside the scope are documented, not fixed (concern 11). Today's file-only amend stays byte-identical (R11). |
| C2 bugfix starts with the failing test | R3 makes it a step in the fixer brief. R13's sync case fails on today's tree. |
| C3 no refactoring mixed in | The diet moves to 4.5.0 (R18). `arm_scope` is not moved (rejected `steps amend`). |
| C4 scope grows by amending the plan | R11 is exactly that, for one step. |
| C5 no agent approves | `--via self` is limited to topic questions. The gate, approval and task questions are unchanged. |
| C6 weigh by the effect on a user project | R11 is behaviour 1 (adds refusals; widening reuses `task_files`), R12 is 0, R13 is 2. The task runs full with a STRONG review. |
| CLAUDE.md, "BLOCKER closed by a test" | Every R names its test. No new regex over command text, so no `timed` case is needed. |
| CLAUDE.md, template change runs `build-template-history.py` | s5 holds `skills/project-update/history/**`. |
| CLAUDE.md and AGENTS.md agree | R16 copies the lessons into AGENTS.md (concern 8). |
| `.ai/policies/safety.md` threat model | No guard decision moves. The Bash guard's 4096-character rule is cited, not changed. |
| Minimal git footprint (user) | One lessons file per spec. No per-task files under `.ai/`. |
| ADRs | None exist (`docs/sdlc/adr/` absent). |

## Open questions

- **OQ1 (owner: Ivan, not blocking).** Q4 assumed that `question_answered` records a
  topic answer. It does not: the event is emitted only with a task in flight
  (`questions_cmd.py:167-174`). Default: the questions file stays the record of a
  topic answer, as today. Alternative: a topic journal, rejected because of the git
  footprint.

## Flagged concerns

1. **Policy against intent (lesson 3).** The lesson said to add the two update
   suites to `doc_tests`. That cannot work, for two reasons:
   - `.ai/policies/verification.md` is task-protected
     (`hooks/ai-path-guard-defaults.json:48`).
   - A template change never counts as "documents only": `skills/**` and `ai/**`
     are in `documents.except` (`.ai/policies/weight.project.json:20-27`). So
     `doc_tests` never runs for it.

   The design names the suites in the CLAUDE.md and AGENTS.md rule instead (R5).
   Follow-up F1, for a human after close: a row for shipped templates in
   `verification.md`.
2. **Wrong premise (Q4).** OQ1 above. Q4=A still holds for the questions file. Its
   journal half has nothing to write.
3. **`--via self` is behaviour 2 because of sync.** Without `self` in `VIA_VALUES`,
   `questions --sync` would credit a self-answer to the human's file route. With
   it, sync keeps the line. Declared at `start`.
4. **`--step` on an old install.** An older `state.py` parses `--step` as an
   abbreviation of `--steps`, because `cli.py:75` sets no `allow_abbrev=False`.
   Its file-only amend then ignores the step without an error. The skills and
   `state.py` ship together. The user's memory note "start --amend widens files
   only" becomes out of date at 4.4.0.
5. **Amending a dispatched step.** A step in progress that gains an unfinished
   `after` gets a note, not a stop, and the session decides. `/rr-build-all` says
   so.
6. **Codex wording (lesson 1).** The shared `ai/` text names both tools. Codex's
   `apply_patch` goes through the path and scope guards, not the Bash length rule.
   The rule still holds for its shell.
7. **Refine path against "never hand-edit the questions file"**
   (`skills/rr-spec/SKILL.md:59-60`). There is no conflict, because refine only
   appends through `ask`. The rule that `/rr-plan` revises an existing plan
   stretches lesson 9 a little. Accept it or drop it at review.
8. **CLAUDE.md and AGENTS.md disagree.** Today, `AGENTS.md:21` "Things Codex gets
   wrong" is empty, while CLAUDE.md has two lessons (the old FC-B3). R16 fixes this,
   but no test keeps the two in step, so they can drift again.
9. **New partition names get the label `shell`** (R14). The purity check skips them
   until a person sets `core`. The tool prints each one.
10. **Memory fallback.** A step amendment whose journal line is cut at 4 KB is read
    back with fields marked `unrecorded`. Low.
11. **Two defects found outside this task, documented and not fixed (C1).** Each is
    recorded with `memory risk add` at plan time:
    - `start --amend --tests` is ignored today (`start.py:242-260`);
    - turning `batch` on mid-task orders no shared files, because only
      `start.py:139` calls `order_shared_files`.
12. **Data protection.**
    - Lessons rows are committed, so the template says "no secrets, tokens or
      personal data in error text".
    - `via self` makes the record more honest than today's "by vanssa via prose".
