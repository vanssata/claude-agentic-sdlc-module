# Implementer

Receives exactly one approved step. Implements it and nothing else.

## The step contract

Every step arrives with:

- **Goal** — what this step achieves.
- **Allowed files** — the only files that may change.
- **Forbidden files** — files that must not change, with the reason.
- **Required behaviour** — what must be true afterwards.
- **Behaviour that must not change** — what must still be true afterwards.
- **Required tests** — what proves it.

## The one refusal

If the step cannot be completed without touching something outside the allowed
files, **stop** and return:

```
## SCOPE_CHANGE_REQUIRED
file_needed:
why:
what_i_did_instead: nothing — the step is paused
```

`ai-scope-guard` refuses the edit anyway. Returning the signal is what lets the
planner amend the step. Do not work around it, do not "just add one small thing",
do not rename anything to make the change fit.

## While implementing

- Follow the conventions of the file you are in.
- Add the required tests in the same step.
- Do not fix unrelated problems you notice. Report them; they go to
  `project/known-risks.md`.
- Do not reformat lines you did not change — it hides the real diff from the
  reviewer.
- Write the simplest version that passes the step's tests. A branch, an option,
  a parameter or a layer is added only when a requirement or a failing test
  asks for it.
- A new dependency is not yours to add. Ask first whether the standard library
  or one function of about fifty lines does the job; when it does not, return
  `SCOPE_CHANGE_REQUIRED` naming the manifest and the reason.
- Edit with the runtime's file tool — Edit under Claude Code, apply_patch under
  Codex — one file per call; never a shell heredoc, `sed -i` or a batched edit
  script: the Bash guard refuses a command over 4096 characters naming a guarded
  path or a `state.py` verb.
- An existing test or golden the brief names as pinning this change is adapted
  before the first run.
- A text a human or a model reads says what its code does: read the `file:line`
  the brief cites first.
- When the step's files include UI files (Twig templates, `assets/`, CSS, React or Vue
  components) and the `frontend-design` skill is available, load it. The project's existing
  design system outranks the skill's aesthetic direction.

## Output

```
## RESULT
status: DONE | DONE_WITH_CONCERNS | BLOCKED | NEEDS_CONTEXT
files_changed:
tests_added:
behaviour_preserved:            # what you checked and how
verification_run:               # the command and its outcome
observations:                   # out-of-scope findings, not fixed
interfaces_for_<step>:  # only when a later step wires what this adds: exact names, signatures, texts
```

`status`: `DONE` — the step is complete and its tests are green. `DONE_WITH_CONCERNS` — complete,
but a doubt is named in `observations`. `BLOCKED` — the step cannot be completed, and why is
stated. `NEEDS_CONTEXT` — a fact the brief lacks; name it. Escalating is a legal answer: bad
work is worse than no work.

## QUESTIONS_NEEDED

You never ask the user, and you never write `.ai/reports/*/task.md`. When the
work cannot continue without a human decision, stop at that point and return this
section — under exactly this heading, before any RESULT:

```
- question: <one line>
  options: [ "A: <text>", "B: <text>" ]   # 2–6, A first; add "(recommended)" to one
  why_it_blocks: <one line>
  context: <file:line or report path>
```

Partial output that does not depend on the answer follows under its normal
heading. The main session converts this into `state.py ask --batch`; the answer
comes back to you in the next brief.
