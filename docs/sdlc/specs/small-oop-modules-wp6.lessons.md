# Lessons of the task `small-oop-modules-wp6`

Where problems appeared and where none did, one row per step, written as the
work goes — so the base workflow can be improved afterwards. "none" is a finding.
No secrets, tokens or personal data in error text.

Task: `T-2026-12-04-1507-wp6-hooks-runtime-gate` · mode: guarded · branch: `refactor/wp6-runtime-gate` · started: 2026-12-04

| step | files | agent / model | first try green | problems (error text, at most two lines) | what fixed it | review findings | tokens | what the base behaviour should change |
|---|---|---|---|---|---|---|---|---|
| s0 | golden test + fixture | general-purpose / BALANCED | yes | none | - | - | 115k | none |
| s1 | 8 `runtime_*` modules | general-purpose / BALANCED | yes | none | - | - | 68k | none |
| s2 | entry, 8 suites | general-purpose / BALANCED | no | two bugs in its own new layout test; a commit in a scratch clone refused (CONSENT_REQUIRED) | fixed the test; the session compared against a `git write-tree` tree instead | - | 87k | a brief never asks for a commit, scratch clones included |
| s3 | docs | general-purpose / BALANCED | yes | none | - | - | 42k | none |
| suite | - | session | no | installer golden listed the old files; two timing cases over 25 ms while another session ran its suite | golden re-recorded (eight new `installed:` lines and the hooks line, per runtime); rerun green | - | - | a step that adds files under `hooks/` names `tests/fixtures/install/non-tty.golden` in its files |
| review | whole diff | ai-reviewer / BALANCED | pass | none | - | 2 MEDIUM, 4 LOW; M1, M2, L4 fixed or recorded in documents; L1, L2 (test text) left | 120k | a brief that cites `file:line` asks for the line of the statement, not of the function |

Totals, ranked by cost (subagent tokens): review 120k, s0 115k, s2 87k, s1 68k, s3 42k. Sum 432k.

## Evidence (R8, D6)

- Move: every def and constant of `git show HEAD:hooks/runtime-gate.py` is `ast`-equal to its new home after settings map to `CFG.<NAME>` and `__file__` to `CFG.ENTRY`. No differences; the reviewer repeated it.
- Speed, median of 20 runs: statusline `--context --line` 47.2 ms before, 28.3 ms after; PreToolUse Agent 43.7 ms before, 26.5 ms after.
