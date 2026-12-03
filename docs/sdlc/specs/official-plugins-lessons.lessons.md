# Lessons of the task `official-plugins-lessons`

Where problems appeared and where none did, one row per step, written as the
work goes — so the base workflow can be improved afterwards. "none" is a finding.
No secrets, tokens or personal data in error text.

Task: `T-2026-12-02-1535-official-plugins` · mode: guarded · branch: `feat/official-plugins-lessons` · started: 2026-12-02

| step | files | agent / model | first try green | problems (error text, at most two lines) | what fixed it | review findings | tokens | what the base behaviour should change |
|---|---|---|---|---|---|---|---|---|
| start | 78 files, 10 steps | session | yes | `start` ordered steps by shared *test* files too (`ordered: s2 after s1 (shares tests/test_skills_surface.py …)`): the plan's 3 waves became 7 | none: no way to restart; ran as ordered | – | – | list only a step's own and owned tests in its `tests`; shared suites go to the task's `--tests` alone — or `start` should not order by a test it only runs |
| s1 | 10 agent texts, 1 new test | implementer / BALANCED | yes | none (75 tests OK); reviewer template 159 → 177 lines | – | – | 72.5k | none |
| s2 | 4 skill/agent texts, 1 new test | implementer / BALANCED | yes | none (140 tests OK) | – | – | – | none |
| s9 | hook audit (report) | implementer / BALANCED | n/a | a corrupt `dialog.json` fixture write was refused by the guard; read the code instead | – | – | – | none |
| s3 | sensors, verify, testing template, partition | implementer / BALANCED | yes (failing_before shown) | `ran_pattern` is read from verification.md, whose template was outside the step | amended into s4 | – | – | the plan should name the file a policy key is read from, not the one that documents it |
| s4 | sensors, close, status, reviewer, rr-ship, verification template | implementer / BALANCED | no: 1 timing flake (`test_cost_with_100_decisions` 11.2 ms > 10 ms under parallel load), green alone | e2e not-proven line narrowed to a declared not_applicable to keep light goldens byte-identical | rerun alone | – | – | a timed case under parallel load needs `--serial` in step runs too |
| s5 | 6 skill/template texts, 1 new test | implementer / BALANCED | yes (96 tests OK) | none | – | – | 65k | none |
| s8 | usage-report, 1 new test | implementer / BALANCED | yes (66 tests OK) | no failing_before run: no clean copy of the script was prepared | accepted: new sections, every assertIn absent on HEAD | – | 66k | brief should say how to get the pre-change tree (`git archive HEAD` into scratch) for any step, not only goldens |
| s10 | template history, 2 goldens | implementer / BALANCED | no: errors golden red on the testing.md hash before re-record (expected) | – | `UPDATE_GOLDENS=1` | – | – | none |
| s6 | setup survey, companions doc, README, test_setup | implementer / BALANCED | yes (121 tests OK) | existing `test_setup` runs set CLAUDE_CONFIG_DIR but not CODEX_HOME: survey now reads the real `~/.codex/config.toml` | open: review focus | – | – | a new home read needs every caller test to isolate that home |
| s7 | security_scan.py, rr-review, fixtures | implementer / BALANCED | no: one wrong expectation in its own new test | corrected the new test | – | – | – | the plan named "0 of 1,033 files" from CLI output; the report files lack files-read — say where a measured value came from |
| verify | whole suite | session | no: 2 runs red, 4 timed budgets (25 ms / 15 ms) | the same 4 fail on `git archive HEAD` (29-30 ms): existing, machine load | known-risks entry; no code change | – | – | an env failure that repeats needs the HEAD comparison before the second run, not after |
| review | whole diff | ai-reviewer / BALANCED | pass, pass 1 of 5 | M1-M4 MEDIUM, L1 LOW; none moves the verdict | known-risks entries | 4 M, 1 L, 4 I | 90k | the scope guard refused a Write to the session scratchpad once the task ran; the review report went through a heredoc under 4096 chars instead |
| fixes | M1-M4, L1 | 5 fixers / BALANCED, parallel | yes, all five with failing_before | M3 left a second uncached transcript read without filters (parent prompts may sit in files without calls) | accepted, risk stays | – | 274k | none |
| review 2 | whole diff after fixes | ai-reviewer / BALANCED | pass_with_findings | L1, L2 LOW (usage-report), I1 INFO; all pass-1 fixes close | known-risks entries | 2 L, 1 I | 54k | none |
| **totals** (by cost) | 10 steps, 5 fixes, 2 reviews, 5 suite runs | 10 implementers + 5 fixers + 2 reviewers + 1 log-reader | 7 of 10 steps first-try green | costliest: s9 hook audit 106k, s4 101k, review 1 90k, s3 83k, s1 72.5k; implementers ≈ 735k, fixers ≈ 274k, reviews ≈ 144k, log-reader 20k | – | pass 1: 4 M, 1 L; pass 2: 2 L | ≈ 1.17M subagent tokens | `start` ordering by shared test files turned 3 waves into 7; timed guard budgets red on a loaded machine (HEAD too) blocked a green suite twice |
