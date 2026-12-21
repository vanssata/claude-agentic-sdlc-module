# Facts: process audit 2026-11-21 … 2026-12-21

Evidence behind `process-audit-2026-12.md`. Gathered 2026-12-21. Labels: KNOWN FACT (measured or
read at the place named), INFERENCE (says from what), UNKNOWN.

## How it was measured

- Source: the session transcripts on one developer machine, both runtimes. Claude Code:
  `~/.claude/projects/*/*.jsonl` and their `subagents/`; Codex: `~/.codex/sessions/2026/1[12]/` and
  `archived_sessions/`. Files changed on or after 2026-11-21; events before that date dropped.
- Active time: the sum of gaps under five minutes between two transcript events, excluding the time a
  question dialog was open. Phases are attributed by markers in the transcript (`weight`, the
  `started:` line, `rr-review`, `close`). INFERENCE: good for Claude Code, not usable for a per-phase
  split under Codex.
- The task archive of RiskRails itself was not read: a guard refused the script that read
  `.ai/state` (see "Observed on 2026-12-21"). Every number below comes from the transcripts.
- The 29.5 hours of dialog wait include time the human was away from the machine.

## Volume

| | Claude Code | Codex |
|---|---|---|
| Sessions | 401 | 508 files, 367 with a human prompt, almost all since 2026-12-14 |
| Active hours | ~114 | ~41 |
| Tasks started / closed | 175 / 151 (86%) | 318 / 209 (66%) |
| Tasks by mode | light 33, guarded 124, full 18 | light 108, guarded 195, full 15 |
| Output tokens | main 13.5M (85% on the strongest tier), subagents 14.3M | 2.65M |
| Subagent runs | 914: workers 375, reviewers 186, readers 232, discovery 66, architect 17 | 1499 spawns: log-reader 481, Explore 280, reviewers 378, architect 177 |

## Claude Code, per phase and per task

- KNOWN FACT: active hours by phase — before a task starts 41.2, build 27.8, between tasks 13.7,
  `rr-plan`/`rr-spec` 11.6, review 10.6, close 4.5.
- KNOWN FACT: 66 tasks had at most 3 files in scope; their build phase has a median of 2.5 minutes
  (quartiles 1.1 / 2.5 / 4.6).
- KNOWN FACT: 45 approved plans were linked to the session that implemented them. Where the
  implementation edited at most 2 files (30 sessions) the plan has a median of 57 lines and the
  implementing session a median of 22 active minutes (quartiles 11 / 22 / 34).
- KNOWN FACT: guarded tasks — files in scope median 7, build median 7.2 minutes, review median 1.0.
- KNOWN FACT: amended tasks — guarded 47 of 124 (38%), full 16 of 18 (89%); 165 amendments in 67
  sessions. Codex: 149 amendments for 276 starts.
- KNOWN FACT (sample of 26 amendment reasons): tests or goldens that pin the changed file; files the
  human added mid-task; scratch files and report files outside the repository.

## Questions to the human

- KNOWN FACT: 698 questions in 507 dialog calls; 29.5 hours of open-dialog time. Codex: 382 questions.
- KNOWN FACT: of 658 classified by header and text, 310 are about the process and 348 about the
  product. Headers: `Commit` 158, `Budget` 24, `Approve` 16, `Research` 27, `Simplify` 8, `Workers` 7.
- KNOWN FACT: `choice ask` by kind — simplify 112, research 64, workers 57, architect 19. `decision
  open --kind commit` appears 250 times.

## Guards

- KNOWN FACT: 420 refusals in 142 of 401 Claude sessions. `DECISION_PENDING` 116,
  `SCOPE_CHANGE_REQUIRED` on Write/Edit 98, long command 78, `CONSENT_REQUIRED` 61 and
  `CONSENT_MISMATCH` 14, sensitive path 28.
- KNOWN FACT: the 98 scope refusals by target — scratchpad or `/tmp` 72, documents 19, `.claude` 4,
  tests 2, code 1.
- KNOWN FACT: Codex tool outputs mention `SCOPE_CHANGE_REQUIRED` about 700 times in one week.
  INFERENCE: mentions, not distinct refusals.

## Verify and review

- KNOWN FACT: 339 suite runs, 74 red (22%); 309 step runs, 99 red (expected-fail runs included).
- KNOWN FACT: the line `suite runs used: N of M` showed N ≥ M in 84 of 363 reports.
- KNOWN FACT: suite run time — median 4 s, p90 230 s, maximum 569 s, 7.1 hours in total.
- KNOWN FACT: 187 review verdicts — pass 94, pass_with_findings 86, blockers_open 7 (4%).
- KNOWN FACT: reviewer subagents — 186 runs, ~3.0M output tokens; 33 of them on the strongest tier,
  1.27M.

## Architect, threads

- KNOWN FACT: Claude Code — 17 architect runs, median 17 minutes and ~99k output tokens.
- KNOWN FACT: 2026-12-21, spec `features-mcp` in another project — the architect designed for 21
  minutes, three owner decisions arrived afterwards and it ran twice more; 70+ minutes, 143k output
  tokens, a spec of 558 lines and ~11 000 words.
- KNOWN FACT: this spec, same day, decisions first — eight questions answered, four readers under a
  minute each, one architect pass of about 7 minutes and 145k tokens.
- KNOWN FACT: the ten heaviest Codex threads read 43–64M input tokens each (almost all cached).
- KNOWN FACT: 2026-12-21, twice — a forgotten open task stopped the start of the next one.

## Observed on 2026-12-21, in the session that took these measurements

A read-only session, in a repository where a session of the other runtime had a task open:

1. Write of a helper script to the session's own scratchpad: `SCOPE_CHANGE_REQUIRED`.
2. A 10 541-character and a 4 103-character read-only analysis command that named `state.py` verbs:
   "Refusing a N-character shell command … write it to a file and run that, or split it" — the file
   it advises is the write refused in 1.
3. `python3 -c` that only read `.ai/state/…/state.json`, in a shell line that also held `$(ls …)`:
   "Refusing an interpreter one-liner that writes the task's own control files".
4. The write of this file and of the spec was refused while two successive tasks of another session
   were open in this repository; both documents were written after the second one closed.

## Where today's behaviour lives

The `file:line` references are in the spec's Design table; each was opened by the designer on
2026-12-21. Four readers gathered the leads: the scope guard, the Bash guards and the decision gate,
the choices, and modes with review, verify budget and architect.
