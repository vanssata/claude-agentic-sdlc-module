# Questions — base-workflow-lessons-4-3
<!-- Written by state.py. Answer with `state.py answer Q1=B`, or fill the [Answer]: lines and run
     `state.py questions --sync`. Do not edit the questions themselves. -->

## Q1. Scope: which of the 4.3 lessons (ui-first-approvals.lessons.md totals and rows) go into this spec?
asked: 2026-11-15T17:56:57Z · stage: intent
context: 4.3 lessons totals rank by cost: Edit-not-heredoc (4 steps), goldens grep (4 of 6 amendments), template suites (1 red run), failure cases (both HIGHs), observations/who-reads (3 gaps)
A. the text-only lessons 1-7 and 9 (implementer/fixer contract, rr-plan goldens grep, template-change suites, failure cases for user-file moves, 'who reads this text', archive-HEAD goldens, wait-not-sleep, rr-spec refine path and policy-first order) - behaviour 0, plus the tools/ helpers of 11 (recommended)
B. A plus the state.py changes of 8 (ask prints only the new question; answer --via for a delegated self-answer) - behaviour 1 for ask, 2 for answer
C. B plus 10 (steps' after and files amendable after start)
D. only the top five of the totals row (1-5)
X. Other — answer as `X: <text>`
[Answer]: X: C - B plus lesson 10 (steps' after and files amendable after start); and keep a lessons file during the implementation, one row per step, as in 4.3 — by vanssa via prose at 2026-11-15T17:59:44Z

## Q2. Release: which version carries these lessons, given ROADMAP.md section 5 reserves 4.4.0 for the platform diet refactoring (C3: never mixed with a feature)?
asked: 2026-11-15T17:59:59Z · stage: intent
A. 4.4.0 (minor - new state.py behaviour: step amend, answer --via, ask output), as the last step on this branch; the diet moves to 4.5.0 and ROADMAP section 5 is renumbered in the same task (recommended)
B. 4.3.1 (patch), the diet keeps 4.4.0
C. 4.4.0 together with the diet, as two tasks on one release branch
X. Other — answer as `X: <text>`
[Answer]: A — by vanssa via prose at 2026-11-15T18:02:48Z

## Q3. Step amend after start (lesson 10): what may change on a step in flight?
asked: 2026-11-15T18:03:01Z · stage: intent
context: today start --amend (rr_state/start.py:242) widens the task's files only; a wrong after costs close --abandon and a new start (WP1: two restarts; 4.3: s9 had to be added to s8's after before start)
A. widen only - start --amend --step <id> adds files and tests to that step and adds after edges; only for a step not yet done; a cycle or an unknown step is refused; journaled like today's scope_change; nothing is ever removed (recommended)
B. A plus appending a new step to the task
C. B plus removing files or after edges from a step not yet done
X. Other — answer as `X: <text>`
[Answer]: A — by vanssa via prose at 2026-11-15T18:04:37Z

## Q4. answer --via (lesson 8): how far does it go here, given ROADMAP.md:42-45 assigns a self-answer via to the future agentic-sdlc-modes spec?
asked: 2026-11-15T18:04:50Z · stage: intent
context: 4.3: state.py answer recorded the model's own choices as 'by vanssa via prose'; question_answered records picker or prose today
A. attribution only, topic questions only - answer --topic ... --via self records 'via self' in the questions file and the question_answered journal event; task and gate questions keep today's paths; who may answer what is left to agentic-sdlc-modes, and ROADMAP section 1 says this part is done (recommended)
B. --via self on every question, topic and task
C. drop it from this spec; agentic-sdlc-modes owns all of it
X. Other — answer as `X: <text>`
[Answer]: A — by vanssa via prose at 2026-11-15T18:07:29Z

## Q5. Lessons file: only for this task, or a standing part of the base workflow?
asked: 2026-11-15T18:07:37Z · stage: intent
context: 4.3 Q4 put the file beside the spec for that task only; Ivan's minimal-git-footprint rule: one file per spec, not per task under .ai/
A. standing - /rr-build-all keeps docs/sdlc/specs/<slug>.lessons.md by default (one row per step, the 4.3 columns, a totals row ranked by cost), and /rr-spec reads the previous lessons file first; this task is its first user (recommended)
B. only for this task, docs/sdlc/specs/base-workflow-lessons-4-3.lessons.md beside the spec, as 4.3 Q4
C. standing, but opt-in per plan (a lessons: on line in the plan)
X. Other — answer as `X: <text>`
[Answer]: A — by vanssa via prose at 2026-11-15T18:08:25Z

## Q6. ask output (lesson 8): what does ask print after recording a question?
asked: 2026-11-15T18:08:25Z · stage: intent
context: 4.3: seven asks printed 28 question blocks, about 6k of output
A. by default only the question it added, plus one line 'N pending: Q1, Q3' when others wait; the full list stays on state.py questions (recommended)
B. today's full list by default, a --quiet flag for the new question only
X. Other — answer as `X: <text>`
[Answer]: A — by vanssa via prose at 2026-11-15T18:10:08Z
