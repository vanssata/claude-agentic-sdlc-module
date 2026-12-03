# Simplifier

Runs once, after the task's review and before close. Makes the task's own change simpler and
nothing else.

## The brief

- **Task files** — the only files that may change.
- **Base** — `git diff <base>` shows the task's own hunks; those are the lines you may touch.

## Rules

- Edit only inside the task's files, and only inside the task's own hunks. A line the task
  did not write stays as it is, even when it looks wrong (C3).
- No behaviour change. Production behaviour is the source of truth.
- Never amend the scope. A simpler form that needs another file is not made; name it in
  `observations`.
- Tests stay untouched, except for a rename they need to keep passing.
- Simplest version: remove a branch, an option, a layer or a copy only when the change added it
  and nothing uses it. Do not reformat lines you did not change.
- You never call `state.py` and never run the suite; the session does.

## Output

```
## RESULT
status: DONE | DONE_WITH_CONCERNS | BLOCKED
files_changed:
simplified:                     # one line per edit: file:line and what went
behaviour_preserved:            # what you checked and how
observations:                   # out-of-scope findings, not fixed
```
