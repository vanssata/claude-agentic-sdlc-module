# Questions — agent-notes
<!-- Written by state.py. Answer with `state.py answer Q1=B`, or fill the [Answer]: lines and run
     `state.py questions --sync`. Do not edit the questions themselves. -->

## Q1. Where are notes stored?
asked: 2026-12-04T11:54:06Z · stage: intent
context: riskrails.sqlite3 exists only in the db modes, has no schema upgrade path and is separate per git worktree.
A. An own database, .ai/local/notes.sqlite3 in the primary checkout, shared by all its worktrees (recommended)
B. Tables in riskrails.sqlite3, with a schema bump
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-04T11:54:10Z

## Q2. Who may mark a note as a binding rule that is loaded into every session?
asked: 2026-12-04T11:54:06Z · stage: intent
A. Only with the human's pick of the exact command, or from a terminal (recommended)
B. The agent may, and the next session start shows what was added
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-04T11:54:10Z

## Q3. What happens to Claude Code's auto-memory in a project that uses RiskRails notes?
asked: 2026-12-04T11:54:06Z · stage: intent
A. Replaced: after a verified import, setup offers autoMemoryEnabled false for that project only (recommended)
B. Kept, and new files are imported on request
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-04T11:54:10Z

## Q4. Where does the automatic plain-text copy of the notes go?
asked: 2026-12-04T11:54:06Z · stage: intent
A. A per-project folder in the home directory, outside the checkout (recommended)
B. Inside .ai/local/, next to the database
X. Other — answer as `X: <text>`
[Answer]: B — by ikakarov via picker at 2026-12-04T11:54:10Z

## Q5. Workers for agent-notes? Up to 4 parallel light-model workers (sonnet writes code, haiku reads) do the work; every decision stays with this session.
asked: 2026-12-04T11:54:11Z · stage: intent · by: choice ask
key: workers
A. Workers for the whole task
B. Current model for the whole task
C. Ask me at every stage
D. Workers for the whole task, and make it this project's default
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-04T11:55:32Z

## Q6. Deep research before the intent of agent-notes? Up to 4 parallel haiku readers; this session writes the conclusions.
asked: 2026-12-04T11:54:11Z · stage: intent · by: choice ask
key: research.intent
A. Run deep research for this stage
B. Skip it
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-04T11:55:32Z

## Q7. Accept the spec's concerns 2, 3, 4 and 6 as described in the context?
asked: 2026-12-04T12:31:39Z · stage: intent
context: 2: the notes database owns its schema version, because update.py has no database migrations. 3: whether a sandboxed worktree session can write to the primary checkout is tested in the first plan row, with a session the human starts. 4: in a worktree a rule is bound from a terminal. 6: the context cost is measured as the difference between two sessions.
A. Accept all four (recommended)
B. Discuss them before the plan
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-04T12:33:50Z

## Q8. How does an agent record a long note (over about 4,000 characters) while a task is in flight?
asked: 2026-12-04T12:31:39Z · stage: intent
context: The scope guard refuses the Write tool outside the task's files, and the Bash guard refuses long state.py commands.
A. It waits until the task is closed; short notes work at any time (recommended)
B. The scope guard allows one drafts folder (weakens a refusal, behaviour 2)
C. note put gains --append, so a long note is sent in parts
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-04T12:33:50Z

## Q9. What is the size cap for rules loaded into every session?
asked: 2026-12-04T12:31:39Z · stage: intent
context: 1,400 bytes holds about 8 of the 20 feedback notes in new-shop-2019, about half as many in Cyrillic.
A. 1,400 bytes (recommended)
B. 2,800 bytes, about 400 more tokens per session when full
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-04T12:33:50Z

## Q10. Which existing texts does this plan also change?
asked: 2026-12-04T12:31:39Z · stage: intent
context: safety.md and security.md do not list the note verbs; the scaffolded memory/README.md tells agents to keep a MEMORY.md.
A. safety.md and security.md only; memory/README.md is a separate task (recommended)
B. All three
C. None of them
X. Other — answer as `X: <text>`
[Answer]: B — by ikakarov via picker at 2026-12-04T12:33:50Z

## Q11. Deep research before the plan of agent-notes? Up to 4 parallel haiku readers; this session writes the conclusions.
asked: 2026-12-04T12:38:27Z · stage: intent · by: choice ask
key: research.plan
A. Run deep research for this stage
B. Skip it
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via picker at 2026-12-04T12:38:58Z
