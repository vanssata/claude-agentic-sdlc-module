# Questions — process-audit-2026-12
<!-- Written by state.py. Answer with `state.py answer Q1=B`, or fill the [Answer]: lines and run
     `state.py questions --sync`. Do not edit the questions themselves. -->

## Q1. Workers for process-audit-2026-12? Up to 4 parallel light-model workers (sonnet writes code, haiku reads) do the work; every decision stays with this session.
asked: 2026-12-21T13:36:54Z · stage: intent · by: choice ask
key: workers
A. Workers for the whole task
B. Current model for the whole task
C. Ask me at every stage
D. Workers for the whole task, and make it this project's default
X. Other — answer as `X: <text>`
[Answer]: B — by ikakarov via picker at 2026-12-21T13:41:56Z

## Q2. Deep research before the intent of process-audit-2026-12? Up to 4 parallel haiku readers; this session writes the conclusions.
asked: 2026-12-21T13:36:54Z · stage: intent · by: choice ask
key: research.intent
A. Run deep research for this stage
B. Skip it
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-21T13:41:56Z

## Q3. Deep research before the spec of process-audit-2026-12? Up to 4 parallel haiku readers; this session writes the conclusions.
asked: 2026-12-21T13:37:14Z · stage: intent · by: choice ask
key: research.spec
A. Run deep research for this stage
B. Skip it
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-21T13:41:56Z

## Q4. Which recommendations does this spec cover?
asked: 2026-12-21T13:37:15Z · stage: intent
A. All twelve, as one programme split into work packages (recommended)
B. Only the three with the strongest evidence: light lane, standing choices, guard fixes
C. Guard fixes only; the rest stays a backlog note
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-21T13:41:56Z

## Q5. May a guarded task with at most 3 files and a green suite close without a review?
asked: 2026-12-21T13:37:15Z · stage: intent
A. No, review stays; it only drops to the BALANCED tier (recommended)
B. Yes, skip the review for such tasks
C. Yes, but only when the project opts in
X. Other — answer as `X: <text>`
[Answer]: X: A guarded task with up to 20 files and a green suite may close by itself, without a review — by ikakarov via picker at 2026-12-21T13:41:56Z

## Q6. Which temporary paths may an agent write while a task's scope guard is on?
asked: 2026-12-21T13:37:15Z · stage: intent
A. The session scratchpad only (recommended)
B. The session scratchpad and /tmp
C. Nothing new; keep amending the scope
X. Other — answer as `X: <text>`
[Answer]: X: A and B (the session scratchpad and /tmp), and also folders inside the project that are not in git and have no effect on the current session — by ikakarov via picker at 2026-12-21T13:41:56Z

## Q7. A second session works in a repository where another session's task is open. What may it write?
asked: 2026-12-21T13:37:15Z · stage: intent
A. Its own scratchpad, and repository files only through a task of its own (recommended)
B. Anything; the guard binds only the session that owns the task
C. As today: bound by the other session's task
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-21T13:41:56Z

## Q8. How often is the human asked about commit, simplify, research and workers?
asked: 2026-12-21T13:37:15Z · stage: intent
A. Once per session, with the project's default preselected (recommended)
B. Never when the project has a default; only the first time
C. As today: per task and per stage
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-21T13:41:56Z

## Q9. Deep research before the plan of process-audit-2026-12? Up to 4 parallel gpt-6-luna readers; this session writes the conclusions.
asked: 2026-12-21T15:21:13Z · stage: intent · by: choice ask
key: research.plan
A. Run deep research for this stage
B. Skip it
X. Other — answer as `X: <text>`
[Answer]: B — by ikakarov via prose at 2026-12-21T15:23:20Z
