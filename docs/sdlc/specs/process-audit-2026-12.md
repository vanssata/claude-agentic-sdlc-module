# Spec: Process audit 2026-12 — less ceremony, fewer process questions, guards that stop mistakes

Topic: `process-audit-2026-12` · written 2026-12-21 · questions and answers:
`docs/sdlc/intent/process-audit-2026-12.questions.md` · evidence: `process-audit-2026-12.facts.md`

Legend: `[b0|b1|b2]` = the behaviour value expected under C6 (b2 = allows a deny, changes approval or
install). F = the audit finding answered. Paths are relative to the repository root; every `file:line`
was opened by the designer on 2026-12-21.

## Intent

**Problem.** One month of transcripts (Claude Code 401 sessions and 175 tasks, Codex 508 session files
and 318 tasks) shows that the cost is not in planning but around it. A change of at most two files
takes a median of 22 active minutes of session for 2.5 minutes of editing. 310 of 658 questions to the
human are about the process ("Commit" alone 158 times; 29.5 hours of open dialogs). Guards refused 420
calls in 35% of the Claude sessions, and 72 of the 98 scope refusals were writes to a scratchpad or
`/tmp`; the long-command refusal advises a file whose write the scope guard then refuses. 38% of guarded
and 89% of full tasks had their scope amended. Reviews end with blockers in 4% of the verdicts and cost
about 3.0M output tokens. 22% of whole-suite runs are red and the count budget treats a 4-second run like
a 230-second one. An architect ran three times on one spec because the decisions came after the design.
Codex closed 66% of the tasks it started, and a forgotten open task blocks the next start.

**Outcome.** Less ceremony for small changes, fewer process questions and guards that stop mistakes and
not scratch work, without lowering what protects a user project. Testable through the measurements
named in the last paragraph of this spec.

**Affected.** Every project that installs RiskRails, under Claude Code, Codex and Antigravity; the
humans who answer its dialogs.

**Constraints and non-goals.** C1–C6 hold. Every default that changes a user project's behaviour keeps
a key that restores today's. Older specs are not rewritten. No guard is removed.

### Decisions taken

| Q | Question | Answer |
|---|---|---|
| Q1 | Workers for this topic | B: the current model for the whole task |
| Q2 | Deep research before the intent | A: run it |
| Q3 | Deep research before the spec | A: run it |
| Q4 | Which recommendations does the spec cover | A: all twelve, as one programme split into work packages (D1) |
| Q5 | May a small guarded task close without a review | X: "A guarded task with up to 20 files and a green suite may close by itself, without a review" (D2) |
| Q6 | Which temporary paths may an agent write under an armed scope guard | X: the session scratchpad and `/tmp`, "and also folders inside the project that are not in git and have no effect on the current session" (D3) |
| Q7 | What may a second session write where another session's task is open | A: its own scratchpad, and repository files only through a task of its own (D4) |
| Q8 | How often is the human asked about commit, simplify, research and workers | A: once per session, with the project's default preselected (D5) |

The architect pick came from the project setting (`architect=on`, `.ai/policies/workers.json`).

## Requirements

### WP0 Characterization first (C2)
- **R1 [b0]** Before any guard or state change, tests pin today's decisions for: a Write outside the root during a task (`hooks/guard/scope.py:468,477`), the long-command refusal, an interpreter read of `.ai/state` with `$(`, `close_owed` per mode, the count budget, `choices.resolve` order. F: all. D1.

### WP1 Scratch paths (rec 3, 4; D3)
- **R2 [b2]** While a step is armed, Edit/Write/MultiEdit/NotebookEdit passes the scope check when the target's real path (parent resolved, symlinks followed) is under a temp root (`/tmp`, `/var/tmp`, `$TMPDIR`) and not inside the project root. F: 72 of 98 scope refusals. D3.
- **R3 [b2]** A target inside the project passes only when all hold: under a directory declared in `scope.json scratch.project_dirs`; not on the live list (§Design); its real path stays under that directory; `git check-ignore -q` exits 0. F: same. D3.
- **R4 [b0]** A forbidden glob still wins over scratch; the path guard and sensitive-path rules run unchanged; a call with one non-scratch target is judged as today. D3.
- **R5 [b0]** Fail closed: git missing, error, or no answer in 2 s means "not scratch" and today's refusal. D3.
- **R6 [b1]** The long-command refusal names the scratch place; a test proves "refused long command → Write to that place → run the file" passes both guards. F: 78 long-command refusals, the two-guard contradiction.

### WP2 Session owner (rec 3; D4)
- **R7 [b1]** `state.json` records `owner_session {runtime, id, since}` at `start` and whenever a mutating verb comes from another session (journal `session_handoff`). D4.
- **R8 [b2]** Hook: payload session differs from the owner → scratch passes, every repository target is refused with the owner text, including files inside the other task's scope. Equal ids, or either id unknown → today's check. F: the 2026-12-21 audit session. D4.
- **R9 [b0]** A subagent whose payload carries the owner's session id is the owner; without an id it is "unknown" (today's check).
- **R10 [b0]** "A task of its own" (D4) means a task in an own checkout or worktree. `start` in the same checkout stays refused (`skills/ai-task/rr_state/start.py:126-129`); its text names resume, worktree, park. Flagged.

### WP3 Guard exits, texts only (rec 4, 5)
- **R11 [b1]** The interpreter refusal names the read route (Read tool, `state.py status --json`) and says that `$(` or a backtick counts as a write. F: the 2026-12-21 refusal.
- **R12 [b1]** The owner's scope refusal ends with the exact `start --amend` command for the refused path. F: 165 amendments.

### WP4 Reads are not writes (rec 4)
- **R13 [b2]** In an interpreter one-liner that names a control file, a `$(…)` or backtick whose inner segments are all read tools is not a write word. Nesting, an unknown program, a redirect or a pipe to a shell sink stay refused.

### WP5 Standing choices (rec 2; D5)
- **R14 [b1]** workers, research, simplify and commit are asked at most once per session, in one dialog call of four questions. Each question's first option is the project's preselected value, marked "(Recommended)". F: 310 process questions, 29.5 h wait. D5.
- **R15 [b1]** Resolve order: stage pick, task pick, upgrade, plan-free, **session pick**, project on/off, ask-once-per-session. The applied value is mirrored into the task with source `session:<id8>`.
- **R16 [b0]** `workers.json "ask_scope": "task"` restores today's per-task asking, byte for byte.

### WP6 Commit with the final dialog (rec 2; D5, C5)
- **R17 [b1]** Session value `commit=never`: no commit question; `close` prints the suggested command. `commit=offer`: one commit dialog after close, no separate question before it. F: "Commit" header 158 times.
- **R18 [b2]** Full mode: approval and the prepared commit command travel in one dialog call as two decisions. Each pick is used verbatim, once, in order (`docs/sdlc/specs/command-choice-dialog.md:102` R36.7).
- **R19 [b0]** No session choice ever produces a pick or consent. Negative test: `commit=offer` plus `git commit` without a pick is refused as today.

### WP7 Scope at start (rec 5)
- **R20 [b2]** `start` and `weight` add pins: files matching `coverage.test_globs` or new `coverage.golden_globs` that contain the relative path or basename of a concrete scope file. F: 38% / 89% tasks amended.
- **R21 [b0]** Pins are bounded: only those globs, at most 40, found in 2 s, printed, journaled `scope_pins`, not weighed. Over a bound: none added, one line says so.
- **R22 [b0]** `start --amend --files "+a" --human` records a human-requested addition without `--why` (why = "human request, turn N"). Every amendment carries `kind: pin|human|other`.

### WP8 Light lane and review by risk (rec 1, 9; D2)
- **R23 [b0]** `/rr-build` runs `state.py weight` first. Light: three calls, no plan document, no workers or research question, no architect. F: 22 active minutes for ≤2 files.
- **R24 [b2]** Guarded closes without a review when at most 20 files differ between `base_tree` and the current tree, the suite is green on that tree, facts a and b are green, and e2e is settled as today. Journal `review_waived` with the numbers. D2. F: 4% blockers, 3.0M reviewer tokens.
- **R25 [b0]** Otherwise the review is owed as today. Full and full_irreversible are unchanged.
- **R26 [b0, proposed bound]** The waiver does not apply when `tests_weakened` is set, the batch loop is on, or an axis scores 2. Flagged: not in D2's wording.
- **R27 [b0]** A reviewer never runs above its mode's tier (guarded BALANCED, full STRONG, `.ai/policies/weight.md:18-20`); the skill passes the model explicitly. F: 33 strongest-model runs = 1.27M.

### WP9 Verify budget (rec 8)
- **R28 [b2]** The suite budget is time: refused when the summed `duration_s` of suite runs reaches `tests.suite_seconds_max`. F: limit reached in 84 of 363 reports.
- **R29 [b0]** A run ceiling stays as a loop breaker (`tests.suite_runs_ceiling`).
- **R30 [b1]** `verify --scope all` runs the open steps' required tests first; red → the suite is not run and nothing is charged. F: 22% red suite runs.
- **R31 [b0]** `tests.budget: "count"` keeps today's behaviour; a project file with `max_suite_runs` and no `budget` key gets a one-line notice, not an error.

### WP10 Decisions before design, spec size (rec 6, 7)
- **R32 [b1]** `choice ask --kind architect` prints `ARCHITECT_RUN no` while the topic has a pending question. F: 70+ minutes, three runs.
- **R33 [b1]** No re-run when the input hash (intent, answers, facts file) equals the one recorded at the last architect run.
- **R34 [b1]** Under Codex the architect runs only in full mode or with novelty = 2; otherwise the session designs. F: 177 spawns for 318 tasks.
- **R35 [b0]** A spec is at most 250 lines; research facts live in `<slug>.facts.md`; the spec has a "Not in version 1" list. `doc check` reports. Older specs are not rewritten.

### WP11 Stale tasks (rec 10)
- **R36 [b1]** `start` against a task idle longer than `tasks.stale_hours` offers: park and start, resume, keep. F: 34% / 14% never closed.
- **R37 [b2]** `park` and `unpark` are human-route only. Failure cases: *stops halfway* — the parked copy is written atomically before `state.json` is removed, so a re-run finds the same task id in both places and finishes the removal; never both missing. *Runs twice* — "nothing to park", exit 0. *Never touches* the working tree, the index, stashes, `.ai/reports/<id>/`, the journal. `unpark` refuses while a task is in flight and warns when the tree moved.

### WP12 New thread, bookkeeping (rec 11, 12)
- **R38 [b0]** `close` writes a closing handoff of at most 30 lines and prints the new-thread line; SessionStart injects it once when no task is in flight. F: 43–64M-token threads.
- **R39 [b0]** `state.py commit-message` prints the commit body from `task.md` deterministically. Routing text: bookkeeping is deterministic or FAST work. F: 85% of session output on the strongest tier.
- **R40 (outcome)** The audit's measurements are re-taken 30 days after the last WP (last paragraph).

## Design

Three approaches. **Minimal**: texts, the temp-root pass and project defaults flipped away from `ask`; it leaves D2, D4 and D5 unmet. **Clean**: one state slot per session, a shell parser for reads, a risk model for review; it rewrites every reader of `state.json` and the guard goldens. **Pragmatic (chosen)**: one state slot plus `owner_session`, per-session sidecar files, declared scratch directories, a diff-count review waiver, a time budget.

| WP | Today | Change | Rejected |
|---|---|---|---|
| 1 | Root is the nearest `.ai/` above the session cwd (`hooks/guard/common.py:582-603`). A path outside it keeps its absolute form and cannot match an allow glob (`hooks/guard/scope.py:468,477-488`). No scratch rule exists (grep of `hooks/guard`: no `check-ignore`, `/tmp`, `scratchpad`). | `scratch(target)` in `scope.py`, called per target after the forbidden check and before the allow check; the same call in `_check_bound` (`hooks/guard/scope.py:396-413`). | (a) Any git-ignored path: `var/cache`, `.env.local` and built assets are ignored yet drive the session and the suite. (b) Reading `.gitignore` in the hook: nested and global excludes make it wrong. (c) Adding `/tmp/**` to every task's files: pollutes the scope and fact b. |
| 2 | Only `owner_runtime` is recorded (`skills/ai-task/rr_state/task.py:105-111`). `session.json` is one slot, overwritten at each SessionStart (`hooks/context-guard.py:860-862`). | `owner_session` in state, written beside `claim_runtime` (`skills/ai-task/rr_state/task.py:88`); the hook compares it with the payload id (`hooks/guard/decision.py:116` reads it the same way). | (a) Several tasks in one checkout: close facts are measured on the one tree (`skills/ai-task/rr_state/start.py:134-135`). (b) Binding through `session.json`: last writer wins. |
| 3, 4 | Text at `hooks/guard/paths_bash.py:54-56`. `WRITE_WORD_RE` holds `` ` `` and `\$\(` (`hooks/guard/paths_interp.py:127-128`), applied at `:173-179`. | WP3 changes texts only. WP4 adds a read-tool carve-out built on `shell_segments` and `_TEXT_TOOLS` (`hooks/guard/paths_interp.py:25`). | (a) Raising `LONG_CMD`: the limit bounds pattern cost (`hooks/guard/paths_bash.py:36-38`). (b) Dropping `$(` from the write words: it hides any writer. |
| 5 | Picks live per task or per topic (`skills/ai-task/rr_state/choices.py:220-236`); project values are `ask` (`.ai/policies/workers.json:3-5`); six skill call sites (`skills/rr-build/SKILL.md:66`, `skills/rr-plan/SKILL.md:75,80`, `skills/rr-review/SKILL.md:92`, `skills/rr-ship/SKILL.md:31`, `skills/rr-spec/SKILL.md:61,119,123`). | Session record `.ai/state/sessions/<id>.json` (0600), written by `state.py` only; `resolve()` gains the session step (`skills/ai-task/rr_state/choices.py:181-210`). | (a) Flipping project defaults to on/off: no pick by the human, not D5. (b) Storing in `session.json`: one slot. |
| 6 | Commit is a decision opened after the task (`skills/rr-ship/SKILL.md:90`, `skills/ai-task/rr_state/dialog_cmd.py:86-110`). | `close --commit-command` adds a second decision to the approval call; `commit` becomes a session kind. | (a) Standing commit consent for the session: breaks C5 "verbatim and once". (b) Agent commits after close without a pick: same. |
| 7 | `--files` and `--tests` are taken as given (`skills/ai-task/rr_state/start.py:120-133`); an amend needs `--why` (`:357-358`). | Pins computed by one bounded `git grep -l -F`, stored in `state.pins`, armed with the scope. | (a) Whole test directories in scope: defeats C4. (b) Pins from the coverage map only: goldens are not in it (`.ai/policies/weight.md:14`). |
| 8 | `close_owed` asks one review in guarded (`skills/ai-task/rr_state/close.py:35-43`); modes by W (`skills/ai-task/weight.py:239-247`, `skills/ai-task/rr_state/policy.py:43-57`); no file-count term. | A branch in `close_owed` on `modes.guarded.review == "by_files"`, counting `sensors.diff_files` (`skills/ai-task/sensors.py:169`). | (a) Raising `light.max_w`: also drops e2e and the plan. (b) Counting declared files: globs, and D2 is about what changed. |
| 9 | The count is checked at `skills/ai-task/rr_state/verify.py:257-258`, incremented at `:142-143`; `duration_s` is already recorded (`:132`); the limit comes from `skills/ai-task/rr_state/policy.py:252-260`. | `policy.budget` returns the time limit; the refusal and the printed line (`skills/ai-task/rr_state/verify.py:273,321`) change. | (a) A higher count: cheap and slow runs stay equal. (b) Per-mode counts: same flaw. |
| 10 | rr-spec always delegates (`skills/rr-spec/SKILL.md:130-136`); the `architect` choice picks a model, not whether to run (`skills/ai-task/rr_state/choices.py:54-56`). | `choice ask --kind architect` prints `ARCHITECT_RUN`; the input hash lives beside the topic's questions file. | (a) Skill text only: Codex already ignored it 177 times. (b) A hook on agent spawn: a new deny on every runtime for a cost problem. |
| 11 | `start` dies on an open task with no age check (`skills/ai-task/rr_state/start.py:126-129`); `updated_at` is set on every save (`skills/ai-task/rr_state/task.py:115`). | `park`/`unpark` verbs; state moves to `.ai/state/parked/<id>.json`. | (a) Auto-abandon after N hours: loses work silently. (b) Auto-park without a human: disarms a guard with nobody deciding (C6). |
| 12 | The commit body is written by the session (`skills/rr-ship/SKILL.md:92-104`). | A deterministic verb; one sentence in `ai/policies/model-routing.md`. | (a) A bookkeeping subagent: spawn overhead exceeds the text. (b) Switching the session model mid-task: not available on every runtime. |

**D3, decided in the hook.** In order, cheapest first:
1. No armed step → return, as today (`hooks/guard/scope.py:448-449`).
2. Forbidden glob → deny, as today.
3. `r = realpath(dirname(target)) + "/" + basename`. `r` under the real path of a temp root and not under the real root → scratch.
4. The relative path starts with a declared `project_dirs` entry, is not on the live list, `r` is still under that entry, and `git -C <root> check-ignore -q -- <rel>` exits 0 within 2 s → scratch.
5. Anything else → today's allow check.

- **"Not in git"** = step 4's git answer; `check-ignore` without `--no-index` answers "not ignored" for a tracked file.
- **"No effect on the current session"** = declared by the project and off the fixed live list in code: `.git/`, `.ai/` except `.ai/local/scratch/`, `.claude/`, `.codex/`, `.agents/`, `vendor/`, `node_modules/`.
- **Cost**: string compares and one `realpath` for every write; one fork only for a candidate under a declared directory.
- **Timeout**: the hook budget is 15 s (`hooks/hooks.json:17-22`, `hooks/codex-hooks.json:6-11`). `git_out` has no timeout today (`hooks/guard/git.py:101-109`) and gains one.

**Session identity (D4, D5).**

| Runtime | Hook side | `state.py` side |
|---|---|---|
| Claude Code | payload `session_id`; env `CLAUDE_CODE_SESSION_ID` when present (`hooks/guard/dialog.py:41,297-300`) | env `CLAUDE_CODE_SESSION_ID` (`skills/ai-task/rr_state/dialog.py:119`) |
| Codex | payload `session_id`; no `CODEX_*` variable reaches a hook (`hooks/guard/dialog.py:38-40`) | env `CODEX_THREAD_ID`, stated equal to the payload id (`skills/ai-task/rr_state/dialog.py:116-119`) |
| Antigravity | payload `conversationId` (`hooks/guard/common.py:417`) | unknown → `owner_session.id = null` → today's repository binding; D5 falls back to per-task asking |

## Interfaces

**Policy keys** (absent file or key = the default):

| File | Key | Default | Meaning |
|---|---|---|---|
| `.ai/policies/scope.json` (new, human-owned) | `scratch.temp` | `true` | R2 |
| | `scratch.project_dirs` | `[".ai/local/scratch/"]` | R3 |
| | `session_binding` | `"on"` | `"off"` = today's repository binding |
| `workers.json` | `commit` | `"ask"` | `ask`, `offer`, `never` |
| | `preselect` | `{"workers":"off","research":"off","simplify":"skip","commit":"offer"}` | first option of each question |
| | `ask_scope` | `"session"` | `"task"` = today |
| weight table | `modes.guarded.review` | `"by_files"` (was `"one"`) | R24 |
| | `modes.guarded.review_free_max_files` | `20` | D2 |
| | `tests.budget` | `"time"` | `"count"` = today |
| | `tests.suite_seconds_max` | `600` | R28 |
| | `tests.suite_runs_ceiling` | `20` | R29 |
| | `coverage.golden_globs` | `["tests/fixtures/**","**/__snapshots__/**","**/*.golden*"]` | R20 |
| | `tasks.stale_hours` | `4` | R36 |
| | `docs.spec_max_lines` | `250` | R35 |

**Verbs and output lines.**
- `choice session` → `SESSION_CHOICES workers=off research=off simplify=skip commit=offer by=<name> at=<ts>`, or `SESSION_CHOICES_ASK` plus one question-tool JSON with four keyed questions. Answers arrive by today's keyed-question route (`answer --via picker`), never by a bare `--by` from the agent (`hooks/guard/paths_bash.py:67-69`). `choice session --reset` clears the record.
- `choice ask --kind <k>`: existing lines, with source `session:<id8>`. For architect one more line: `ARCHITECT_RUN yes|no — <pending questions: Q3,Q5 | input unchanged since <ts> | codex: guarded, novelty 1>`.
- `start`: `scope: +3 pinned (tests/test_x.py, tests/fixtures/x.json, …)` or `scope: pins skipped — over 40 matches`. `start --amend --files "+a" --human`.
- `start`, stale task: `TASK_STALE T-… idle 6h12m (tasks.stale_hours 4)` plus a decision with header "Stale task" and options Park it and start / Resume it / Keep and stop.
- `park --by <name>` → `parked T-… → .ai/state/parked/T-….json; the tree is untouched`. `unpark --id T-…`.
- `verify`: `suite time used: 212s of 600s · runs 3 of 20`; `step check: red — suite not run, nothing charged`.
- `close`: `closed without review: guarded, 7 files changed (limit 20), suite green on <tree9>`. Refused: `review required: 23 files changed; guarded closes itself up to 20 (modes.guarded.review_free_max_files)`. Then `NEXT: a new thread for the next task — /clear (Claude Code), a new thread (Codex)`.
- `close --commit-command "git commit -m '…' -- <files>"` (full mode): one dialog call, two decisions.
- `doc check --kind spec <path>` → `SPEC_SIZE ok 212/250`, or exit 3 with `SPEC_SIZE over 312/250 — move research facts to <slug>.facts.md and cut to version 1`.
- `commit-message` → the body on stdout. `status --json` → read-only state (R11).

**Refusal texts.**
- Scope, other session: `SCOPE_CHANGE_REQUIRED — task %s belongs to another session (%s, last active %s). This session may write scratch files only (%s). To change repository files, resume the task here with /rr-build (it takes the task over), or work in a checkout of your own.`
- Scope, owner: today's text plus `To add it: state.py start --amend --files "+%s" --why "<why>"`.
- Long command: `Refusing a %d-character shell command that names a guarded path or a state.py or update.py verb: write it with the Write tool to a file under %s (scratch, outside the task's scope) and run that file, or split it.`
- Interpreter: today's first sentence plus `To read them use the Read tool or 'state.py status --json'; a $( or a backtick in the line counts as a write.`
- Budget: `SUITE_BUDGET — 640s of suite time in 4 runs; weight.json allows 600s (tests.suite_seconds_max).`

**Skill steps.**
- `rr-build`: step 0 `weight`, step 1 `choice session`; `:66` drops its own workers question.
- `rr-spec`: `:61` and `:119` read the session value; before `:123` "all questions answered, then `choice ask --kind architect`; on `ARCHITECT_RUN no` the session designs or waits"; last step `doc check`.
- `rr-plan`: `:75`, `:80` the same.
- `rr-review`: `:92`, and `rr-ship` `:31`, read the session simplify value.
- `rr-ship`: §2 uses `close --commit-command`; §3 calls `commit-message`.

## Tests

| Change | Pinned today by | New cases |
|---|---|---|
| WP0, WP1 | `tests/test_ai_scope_guard.py` (14 tests), `tests/test_antigravity_hooks.py`, `tests/test_guard_characterization.py`, `tests/test_guard_differential.py`; fixtures `tests/fixtures/scope-guard/*.json`, `tests/fixtures/codex-hooks/20-24-scope-*.json` (leads, not opened) | `test_scratch_tmp_passes`, `test_scratch_symlink_into_repo_refused`, `test_scratch_project_dir_needs_ignore`, `test_scratch_live_list_refused`, `test_scratch_forbidden_wins`, `test_scratch_git_timeout_fails_closed`, `test_long_command_exit_end_to_end`, `test_bound_step_scratch` |
| WP2 | same, plus `tests/test_ai_task_state.py` | `test_other_session_repo_write_refused`, `test_other_session_scratch_passes`, `test_unknown_session_is_todays_check`, `test_mutating_verb_takes_over_and_journals`, `test_subagent_of_owner` |
| WP3, WP4 | `tests/test_ai_path_guard.py`, `tests/test_doc_texts.py`, `tests/test_ere_unit.py`; `docs/hooks.md:136-145` text | `test_interp_read_with_ls_substitution_passes`, `test_interp_substitution_unknown_program_refused`, `test_interp_nested_substitution_refused`; guard golden re-recorded |
| WP5, WP6 | `tests/test_choices.py`, `tests/test_dialog_consent.py`, `tests/test_dialog_gate.py`, `tests/test_skills_surface.py`, `tests/test_instruction_budget.py` | `test_session_pick_asked_once`, `test_resolve_order_with_session`, `test_ask_scope_task_is_unchanged`, `test_commit_never_opens_no_decision`, `test_commit_offer_gives_no_consent`, `test_approval_and_commit_one_call_two_picks` |
| WP7 | `tests/test_ai_task_state.py`, `tests/test_weight.py` | `test_start_pins_tests_and_goldens`, `test_pins_over_cap_adds_none`, `test_pins_not_weighed`, `test_amend_human_kind` |
| WP8 | `tests/test_ai_task_state.py`, `tests/test_weight.py` (mirror sha, `.ai/policies/weight.md:3`) | `test_guarded_20_files_green_closes`, `test_guarded_21_files_owes_review`, `test_waiver_needs_facts_green`, `test_waiver_off_when_tests_weakened`, `test_review_one_keeps_today` |
| WP9 | `tests/test_ai_task_state.py` | `test_time_budget_refuses_at_limit`, `test_cheap_runs_not_refused`, `test_ceiling_breaks_loop`, `test_step_red_skips_suite_uncharged`, `test_budget_count_is_today` |
| WP10–12 | `tests/test_choices.py`, `tests/test_skills_surface.py`, `tests/test_doc_texts.py`, `tests/test_state_layout.py` | `test_architect_hold_on_pending`, `test_architect_skip_unchanged_input`, `test_architect_codex_guarded_no`, `test_doc_check_cap`, `test_park_halfway_resumes`, `test_park_twice_noop`, `test_park_leaves_tree`, `test_close_writes_closing_handoff`, `test_commit_message_deterministic` |

## Work packages

Order of delivery = row order. The expected mode is an estimate; `state.py weight` decides. Every b2 package declares behaviour=2 and takes a review whatever R24 says.

| WP | Reqs | Files | Depends | Expected weight |
|---|---|---|---|---|
| 0 | R1 | `tests/` only | – | light: tests only |
| 1 | R2–R6 | `hooks/guard/scope.py`, `hooks/guard/git.py`, `hooks/guard/paths_bash.py`, template `scope.json`, `docs/hooks.md`, tests, goldens | 0 | full: allows a deny, hot path |
| 3 | R11–R12 | `hooks/guard/paths_interp.py`, `scope.py`, `rr_state` status, `docs/hooks.md`, goldens | 0 | guarded: deny text changes |
| 5 | R14–R16 | `rr_state/choices.py`, `cli.py`, `fs.py`, six `SKILL.md`, `workers.json` template | 0 | guarded: who is asked, no consent path |
| 8 | R23–R27 | `rr_state/close.py`, `policy.py`, weight table, `rr-build`, `rr-review`, `ai/agents/reviewer.md` | 0 | full: removes a gate (D2) |
| 9 | R28–R31 | `rr_state/verify.py`, `policy.py`, `handoff.py`, `report.py`, weight table | 0 | guarded/full: weakens a refusal |
| 7 | R20–R22 | `rr_state/start.py`, `skills/ai-task/sensors.py`, weight table | 0 | guarded: widens scope within test globs |
| 2 | R7–R10 | `rr_state/task.py`, `start.py`, `hooks/guard/scope.py`, goldens | 1 | full: guard decision changes both ways |
| 10 | R32–R35 | `rr_state/choices.py`, new `doc` verb, `rr-spec`, `rr-plan`, `ai/policies/model-routing.md` | 5 | guarded |
| 11 | R36–R37 | `rr_state/start.py`, new `park.py`, `cli.py`, `hooks/guard/paths_human.py`, labels | 2 | full: disarms a guard |
| 6 | R17–R19 | `rr_state/close.py`, `dialog_cmd.py`, `gate.py`, `rr-ship` | 5 | full: approval path |
| 12 | R38–R39 | `rr_state/close.py`, `handoff.py`, `hooks/context-guard.py`, `rr-ship`, routing text | – | guarded |
| 4 | R13 | `hooks/guard/paths_interp.py`, goldens | 3 | full: allows a deny |

## Risks

| Risk | Mitigation |
|---|---|
| A scratch file is later run or copied into the tree | Bash is outside the scope guard today as well (`hooks/guard/scope.py:431`); close fact b still reads the tree (`skills/rr-ship/SKILL.md:50-51`) |
| A symlink or `..` escapes a scratch directory | Real path of the parent, checked against the real root and the declared directory (R2, R3) |
| Existing projects hold `max_suite_runs: 5` (`.ai/policies/weight.project.json:5`), so a time budget would be silently overridden | Separate keys and `tests.budget` (R31) |
| A plugin update changes the guarded default for every project (R24) | Update notice, CHANGELOG, regenerated `weight.md`; one key restores `one`; open question 1 |
| The second pick expires between approve and commit (window default 120 s, `hooks/guard/dialog.py:32`) | Measure in WP6; else the commit decision opens right after close (R17 route) |
| A resumed session has a new id and is refused | Any mutating verb takes the task over and journals it (R7) |
| `git grep` for pins is slow on a large repo | 2 s and 40-file bounds, skipped with one line (R21) |
| A parked task's uncommitted edits sit in the next task's base tree | `park` records `tree_at_park` and the dirty files; `start` prints them. How `fs.current_tree` snapshots the tree was not verified |

## Policy conformance

- **C1** Defaults that change user-project behaviour are named (R24, R28, R14); each has a key that restores today's.
- **C2** WP0 pins today's decisions before any change; guard goldens are re-recorded per WP, never in bulk.
- **C3** Characterization and text packages (0, 3) are separate from behaviour packages.
- **C4** Scratch is outside the repository tree or git-ignored; pins and amendments are named, printed and journaled. Tension in Flagged 2 and 3.
- **C5** No standing consent (R19); the merged dialog keeps one pick per command, verbatim, once, in order (R18).
- **C6** Every package that allows a deny or changes approval is marked b2 and keeps its review.
- **safety.md / security.md** Forbidden globs, the path guard and sensitive-path rules run before or beside every new pass (R4); git failure closes (R5).
- **testing.md / verification.md** The suite still runs to the end; the budget changes unit, not the rule "red is fixed as one batch".
- **weight.md** New keys go into the plugin table plus the project overlay; the mirror is regenerated (`.ai/policies/weight.md:3`).
- **coding.md** No new dependency; hooks keep their import rule (`tests/test_state_layout.py`).
- **Earlier specs** `direct-mode-diet.md` §3 "One review per task" (`:541`) is superseded for guarded tasks of at most 20 files. Its §4 (`:627`) and §5 (`:715`) are extended, not contradicted. `faster-task-cycle.md` R9's documents rule (`:96`) is unchanged; R16's run count (`:118`) is kept and suite time added. `command-choice-dialog.md` R36.7 and `ui-first-approvals.md` R7 hold.

## Flagged concerns

1. **D2 lowers a gate (C6).** A guarded task in a user project closes with no second reader. D2 itself bounds it with 20 files and a green suite. R24 adds facts a and b and e2e, which today's light mode already asks (`skills/ai-task/rr_state/close.py:30-34,44-52`). R26's bounds (tests weakened, an axis at 2, batch) are the designer's, not the owner's: confirm or strike. The 86 `pass_with_findings` verdicts show what will no longer be found.
2. **D3 against C4.** Files are written that no step names. Bounds: outside the tree, or declared by a human, git-ignored and off the live list. "No effect on the current session" cannot be decided by a hook, so it is narrowed to "a directory the project declared". This is narrower than the owner's sentence, which reads as any ignored folder. Open question 2.
3. **R20 against C4.** The machine names files, not the plan. Bounded to test and golden globs, printed and journaled.
4. **D4 is met through checkouts, not through two tasks in one tree.** In one checkout the second session gets scratch only. R8 also adds a refusal that does not exist today: a second session can currently edit inside the first task's scope.
5. **The binding is advisory against a determined agent.** A mutating verb takes the task over, and `state.py` reads the session id from an environment variable an agent can set. It is never weaker than today's repository binding. It stops accidents, not abuse.
6. **Scratch abuse.** A helper script in `/tmp` can do what a long one-liner would; the guard's own text already advises this (`hooks/guard/paths_bash.py:55-56`). Project data copied to `/tmp` may be readable by other local users: a data-protection question for projects with customer data. A project that declares a loaded directory such as `var/cache/` as scratch defeats "no effect"; `scope.json` is human-owned (`docs/hooks.md:130`).
7. **D5 against rec 11.** A new thread per task is a new session, so "once per session" becomes once per task under Codex. Not resolved here: open question 3.
8. **Partly met.** Rec 4 "reading is not a write" is a text in WP3 and a narrow carve-out in WP4, not a general rule. Rec 12 moves only the commit body off the session model. DECISION_PENDING (116) falls only as far as fewer decisions are opened. Antigravity gets neither D4 nor D5 until its session id on the `state.py` side is known.
9. **Not verified by the designer.** That `.ai/local/scratch/` is free of the path guard; that subagent payloads carry the parent's session id; the dialog caps (four questions, four options) that R14 relies on; who may run `close --abandon` today.
10. **This spec is over its own cap.** It is longer than the 250 lines R35 sets, although the research facts are already in the facts file. Twelve recommendations in one programme (D1) do not fit; R35's "Not in version 1" list would have cut it. Left as is, by D1.

## Open questions

| # | Question | Owner |
|---|---|---|
| 1 | Does `review: by_files` reach existing projects on update, or only new installs with opt-in for the rest? | ikakarov |
| 2 | In-project scratch: declared directories only (recommended), or every git-ignored path off the live list? | ikakarov |
| 3 | After a new thread, are session choices carried from the closing handoff for some hours, or asked again? | ikakarov |
| 4 | Keep, change or strike the three bounds of R26? | ikakarov |
| 5 | Which variable gives `state.py` the Antigravity conversation id? | builder, WP2 spike |
| 6 | Do Claude Code and Codex subagent hook payloads carry the parent session id? | builder, WP2 spike |
| 7 | Defaults: 600 s, ceiling 20, stale after 4 h, 40 pins — accept or set? | ikakarov |
| 8 | Is the 120 s pick window enough for approve → close → commit in one call? | builder, WP6 measurement |

**Who reads each new text.** The refusals (scope, long command, interpreter, budget) are read first by the agent, which acts on the last sentence, so each ends with the one command or place to use. The human reads them second, in the transcript, usually when something has stalled, so each starts with the reason in plain words. The dialogs ("Stale task", the four session choices, approval with commit) are read by the human only, often on a phone or between other work: one question each, the recommended option first, no state-machine terms. The status and close lines (`suite time used`, `closed without review`, `scope: +N pinned`, `NEXT: a new thread`) are read by both and by the next audit's log reader, so they keep a fixed shape with numbers.

**What to re-measure.** Take the same transcript measures over 30 days after the last package, per runtime: process questions as a share of all questions (310 of 658) and hours of dialog wait (29.5); "Commit" headers (158); guard refusals by kind, above all scope refusals on scratch paths (72, target zero) and long-command refusals followed by a second refusal; share of tasks amended (38% and 89%) with the new `kind` split; median active minutes for tasks of at most two files (22); reviewer runs and tokens (186, 3.0M) beside `review_waived` counts and any defect later traced to a waived task; budget-reached reports (84 of 363); architect runs per task and re-runs on unchanged input; tasks closed over started (66% and 86%); input tokens of the ten heaviest threads.
