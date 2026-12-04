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
