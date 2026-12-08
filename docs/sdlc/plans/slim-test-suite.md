# Plan: Slim test suite — fewer, simpler, faster tests

## Context

The fast suite is 2 154 tests in 109 files and 225 s wall-clock on 20 jobs (2 768 s CPU-sum);
`tests/test_ai_task_state.py` alone is 211 s and sets the wall-clock, because the runner
parallelises by file. A read-only audit (2026-12-04, fourteen readers, by test name and grep) found
about 370–450 tests that are duplicates, pins of a finished refactoring's module layout, pins of
wording, or scale and benchmark cases, and found that the time is in per-test setup: `git init`
plus commit per project, a scaffold or a full `install.sh` per test, a new interpreter per call.

The human asked for all four points of the audit and for the benchmark tests to go.

Kind: **test-only change**. No file under `hooks/`, `skills/`, `bin/`, `scripts/`, `tools/`,
`install.sh` or `.ai/policies/` is edited. Deleting a test is declared `behaviour=1`
(`.ai/policies/weight.project.json`, the light examples).

## Decisions

- **D1 A file that production code, CI, `.ai/policies/verification.md` or `CLAUDE.md` names is trimmed,
  never deleted or renamed**: `test_state_layout.py`, `test_state_characterization.py`,
  `test_guard_characterization.py`, `test_guard_differential.py`, `test_scaffold_differential.py`,
  `test_update_characterization.py`, `test_regenerate.py`, `test_project_update.py`, `test_imports.py`,
  `test_rename.py`, `test_no_size_tokens.py`, `test_memory_risks.py`, `test_dialog_contract.py`,
  `test_end_to_end.py`, and every `--serial` id of `verify_command`.
- **D2 What stays, whatever the audit said**: a test whose comment or name carries `BLOCKER`, a task
  id `T-…`, a review finding id or a bug; a test that pins a deny, a refusal or the approval gate and
  has no twin; every `timed` case and `TestTimed` class; `test_history_covers_every_template`; the
  goldens under `tests/fixtures/update/goldens/`; the `rr_state` import-direction tests of
  `test_state_layout.py`. A duplicate goes only after its twin was read and asserts the same thing.
- **D3 The audit is a list of candidates, not a verdict.** Each implementer reads the body before a
  test goes; "unsure" in the audit means keep unless the body proves the duplicate.
- **D4 Shared fixtures keep isolation.** A project, scaffold or install is built once per process or
  class as a template and each test gets its own copy (`shutil.copytree`), or is shared only by a
  class whose tests do not write to it. No test may depend on another test's order.
- **D5 Helper modules keep their public names** (`test_ai_task_state.Project`, `DialogProject`,
  `Base`, `ZERO`, …; `guard_harness`, `memory_harness`, `install_harness`; `test_profile_detect.Home`,
  `write`, `cases`, `SCRUB`, `jwt`; `test_dialog_gate` and `test_dialog_consent` as imported by their
  siblings; `test_storage_db_mode.Case`, `DB_LOCAL`, `ZERO`): other steps import them.
- **D6 Scale and benchmark cases leave the suite**: `tests/test_benchmark_memory.py` is deleted; the
  200-seed case of `test_memory_store.py`, the ten-thousand-task case of `test_memory_recall.py` and the
  59-task timing case of `test_memory_pre_push.py` are deleted. `tools/benchmark-memory.py` stays (a tool,
  outside this task).
- **D7 `e2e` stays as it is** (6 tests, 6 s). The lint suites named in `doc_tests` stay as files.
- **D8 Sleeps**: a stub that sleeps 30 s to prove a timeout keeps proving the timeout; the test may
  shorten the wait only through a setting the hook already reads.

## Order of work (one task, `/rr-build-all`)

| Step | Files | Tests | After |
|---|---|---|---|
| s1 state split | `tests/test_ai_task_state.py` → helpers into new `tests/state_harness.py` (re-exported from `test_ai_task_state` under the same names), a template-copy `Project`; classes split into new `tests/test_state_review.py`, `tests/test_state_gate.py`, `tests/test_state_dialog_route.py`, `tests/test_state_batch.py`; the audit's duplicates in the file removed | the five files | — |
| s2 guards | `tests/test_guard_layout.py` (delete), `test_ai_path_guard.py`, `test_guard_characterization.py`, `test_guard_differential.py`, `test_ai_scope_guard.py`, `test_ai_git_guard.py`, `test_context_guard.py`, `test_ere_unit.py`, `test_security_scan.py`; `tests/fixtures/guard-port/**` | the surviving files | — |
| s3 runtime gate | `tests/test_runtime_gate.py`, `_fable`, `_codex`, `_characterization`, `_layout`, `test_shared_prompts_model_free.py`, `test_codex_agent_render.py`, `test_companions.py` | the same | — |
| s4 install | the eleven `tests/test_install_*.py`, `test_codex_install.py`, `test_dual_runtime_install.py`, `tests/install_harness.py` | the same | — |
| s5 memory | `tests/test_memory_*.py` (thirteen; `_layout`, `_characterization`, `_sync_characterization` deleted), `tests/test_benchmark_memory.py` (delete), `tests/memory_harness.py`, `tests/fixtures/memory/**` | the surviving files, `tests/test_task_id.py` | — |
| s6 storage | `tests/test_storage_*.py` (seven), `tests/test_rr_store.py` | the same, `tests/test_memory_cleanup.py` | — |
| s7 update | `tests/test_project_update.py`, `test_update_layout.py`, `test_update_characterization.py`, `test_regenerate.py`, `test_update_notice.py` | the same | — |
| s8 texts | the eight `tests/test_*_texts.py` (official build, skill, agent; repo instructions; tight code; lessons template, skill; picker first) → one new `tests/test_doc_texts.py` | `tests/test_doc_texts.py` | — |
| s9 state consumers | `tests/test_choices.py`, `test_review_unlimited.py`, `test_step_amend.py`, `test_plan_doc.py`, `test_task_id.py`, `test_zero_tests_ran.py`, `test_tests_weakened.py`, `test_questions_self_and_ask.py`, `test_ai_task_sensors.py`, `test_ai_status_root.py`, `test_statusline_task.py`, `test_weight.py`, `test_workers_cap.py`, `test_state_characterization.py`, `test_state_layout.py`, `test_state_partition_write.py` | the same | s1, s5 |
| s10 dialog | `tests/test_dialog_gate.py`, `_contract`, `_consent`, `_human_verbs`, `_batch`, `_first_hooks`, `_first_state` | the same | s1 |
| s11 setup | `tests/test_setup.py`, `test_profile_detect.py`, `test_profiles.py`, `test_scaffold_idempotency.py`, `test_scaffold_differential.py`, `test_shared_tree.py`, `test_plan_characterization.py` | the same, `tests/test_install_menu.py`, `tests/test_install_wizard_pty.py` | s1, s4 |
| s12 wrap-up | `tests/test_no_fallbacks.py` (its table of test files), `tests/test_suite_parity.py`, `tests/test_release.py`, `README.md` (the measured test count), the live documents that name a deleted file, `docs/sdlc/specs/slim-test-suite.lessons.md` | `tests/test_no_fallbacks.py`, `tests/test_suite_parity.py`, `tests/test_release.py`, the `doc_tests` | s1–s11 |

## Risks

- **A deleted test was the only pin of a decision.** D2 and D3; the reviewer reads the deleted tests
  against the ones that stay.
- **A shared fixture leaks state between tests.** D4; the suite runs each file in one process, so a
  leak shows as an order-dependent failure — each implementer runs its files twice.
- **A helper's name changes under another step.** D5; s9–s11 wait for s1.
- **`timed` cases flake while other implementers load the machine.** A red `timed` case in a step
  run is re-run once alone before it is called a failure.

## Proof

- `verify_command` green, then `e2e_command` green; `pylint` at 10.00/10.
- The "Ran N tests" line and the per-file seconds of the suite log, before and after, in the lessons
  file and in `README.md`.

## Rollback

`git checkout -- tests README.md` and remove the new files; nothing outside tests and documents moves.
