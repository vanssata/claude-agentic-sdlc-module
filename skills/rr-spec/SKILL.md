---
name: rr-spec
description: Turn a rough idea into one file, docs/sdlc/specs/<slug>.md — an `## Intent` section (problem, outcome, affected users and systems, constraints, decisions taken) from a short one-question-at-a-time brainstorm recorded through state.py, then requirements and design following the architect dispatch decision, checked against the project's constitution, instruction files, skills and ADRs, ending with explicitly flagged concerns (especially contradicting policies). Accepts an existing docs/sdlc/intent/<slug>.md instead of the brainstorm. Use when starting a feature, "write the spec", "let's define what we want", "design this", before any plan or code.
argument-hint: <topic or one-line idea> | <path to docs/sdlc/intent/<slug>.md>
---

# /rr-spec $ARGUMENTS

Output: `docs/sdlc/specs/<slug>.md`, one file that says **what** and **why**
(`## Intent`) and then **how** (requirements, design, interfaces, concerns).
Nothing here edits code. Resolve the install root once:

```bash
for AI_HOME in "${ANTIGRAVITY_PLUGIN_ROOT:-}" "${CLAUDE_CONFIG_DIR:-$HOME/.claude}" "${CODEX_HOME:-$HOME/.codex}" "${GEMINI_HOME:-$HOME/.gemini}/config/plugins/riskrails" "${ANTIGRAVITY_HOME:-$HOME/.gemini/antigravity-cli}/plugins/riskrails" "$PWD/.agents/plugins/riskrails"; do
  [ -n "$AI_HOME" ] || continue
  case "$AI_HOME" in "${CLAUDE_CONFIG_DIR:-$HOME/.claude}"|"${CODEX_HOME:-$HOME/.codex}") [ -z "${ANTIGRAVITY_CLI:-}${ANTIGRAVITY_CONVERSATION_ID:-}${GEMINI_CLI:-}" ] || continue ;; esac
  [ -d "$AI_HOME/skills/rr-spec" ] && break
done
STATE="python3 $AI_HOME/skills/ai-task/state.py"
```

**Google Antigravity.** For the roles below, use native subagents with the
bundled contracts under `$AI_HOME`. Antigravity selects models. Use `ai/agents/discovery.md` for discovery and `ai/agents/planner.md` for the architect. Keep design separate from implementation.

## 1. Prerequisites

`docs/sdlc/constitution.md` exists, else run `/rr-setup` first. The template is
`docs/sdlc/specs/TEMPLATE.md` when the project overrides it, else
`$AI_HOME/skills/project-init/templates/spec.md`. Derive
`<slug>` from the topic (kebab-case, at most five words). If
`docs/sdlc/specs/<slug>.md` exists, offer to refine it instead of starting over.
Before the first question, read the binding policies — `.ai/policies/`, the
constitution, the ADRs — then the last lessons file, totals row first:
`git log -1 --name-only --format= -- 'docs/sdlc/specs/*.lessons.md'`.

The refine path of an existing spec:

- new questions go through `ask --topic`;
- earlier answers are never edited, and a reversed decision is a new question;
- only the touched sections are redesigned;
- a `Revised <date>: Q<n>` line goes under the title.

When `$ARGUMENTS` is a path to an intent file, read it fully — it is small by
design — and skip to step 3 with it as the intent.

## 2. Brainstorm, on the record

The brainstorm and research run inside the runtime's native plan mode,
read-only: under Claude Code call `EnterPlanMode` (if the tool is not
available, ask the human for Shift+Tab or `/plan`); under Codex one line asks
the human to enter `/plan`, and never claim a plan mode you did not observe.
Leave plan mode before saving design inputs (§4). Questions are recorded
live through `state.py` when plan mode lets the command run (the spike leaves
this open: `docs/plan-mode-spike.md`, M3); otherwise in one batch right after
leaving it.

At intent, in an initialized project run `$STATE choice session` and handle
the picker as in `/rr-build`. Resolve the two picks below. Reuse session
answers for research at the spec stage. Keep explicit topic picks.

```bash
$STATE choice ask --kind workers,research --stage intent --topic <slug>
```

`CHOICE_ASK Q<n>` means a question was created: send its dialog, let the human
answer, then go on. Research on means the readers of `ai/workers.md` §Research.

Every question to the human goes through `state.py`, so the brainstorm survives
a compaction, a `/clear` and a change of runtime. Topic questions live in
`docs/sdlc/intent/<slug>.questions.md` — with or without `.ai/` — and block
nothing:

```bash
$STATE ask --topic <slug> "<one line>" --option "A: <text>" --option "B: <text>" --recommend A
$STATE answer --topic <slug> Q1=B              # or --prose "1B", or Q1=X:"free text"
```

If `ask` printed `DIALOG_PENDING`, send that dialog. With no decision pending (a
free question-tool call is denied while one is), put the question through the
question tool and relay the pick with `$STATE answer --topic <slug> Q1=B --via
picker`; the questions file stays the record, and the human may still answer in
the chat or fill `[Answer]:`.

Ask the open questions in one batch by default (`$STATE ask --batch FILE.json
--topic <slug>`), each with a recommended answer; a single follow-up question
only when an answer opens a new one:

- multiple choice where possible (two to six options,
  A first; never write "(recommended)" into an option — that is `--recommend`);
- cover, in order: the problem and its evidence → the observable outcome → who and what
  is affected → constraints and non-goals → what is still unknown;
- facts the code answers are looked up (`grep -n`, bounded reads), not asked;
- stop when each part of the intent can be filled with something concrete —
  five to eight questions is typical.

`--via self` is attribution only: which questions a run may answer itself is
not settled (`ROADMAP.md`). Where a pick is the model's own, it is recorded as
such: `$STATE answer --topic <slug> Q1=B --via self` (`--by` optional). `--via self` is refused for
the workers, research and architect picks (keyed questions): those are the human's, relayed with
`--via picker` or `--via prose`.

Never hand-edit the questions file; a human may fill an `[Answer]:` line
themselves, and the file is the record.

## 3. Policies the spec must honour

0. `.ai/policies/`: binding, read before the first question (§1).
1. `docs/sdlc/constitution.md`, this project's principles `C1`…`C<n>`: cite the
   ones a decision rests on. If it is absent, say so in one line and go on.
2. The repo-root instruction files (`CLAUDE.md`, `AGENTS.md` — when both exist,
   note any disagreement as a concern) and the global one of this runtime.
3. Project skills and agents: only their `description:` lines
   (`grep -n '^description:'`), opening one only when it applies.
4. `docs/sdlc/adr/*.md`: accepted decisions are binding; note their numbers.
5. Plugin skills whose description matches the stack.

## 4. Design

Still in plan mode. At the spec stage ask once more:
`$STATE choice ask --kind research --stage spec --topic <slug>`; on, the
readers of `ai/workers.md` §Research gather the facts first.

Leave read-only mode. Flush any deferred questions and answers. Save research in `docs/sdlc/specs/<slug>.facts.md`. For a brainstorm save the draft
`## Intent` section in the spec before asking. Keep it stable through completion.
Resolve all questions first. Append `--mode <mode> --novelty <score>` when weighed.
Before delegation check dispatch and model:
`$STATE choice ask --kind architect --stage spec --topic <slug>`. Read `ARCHITECT_RUN` first.
On no, wait for pending answers and ask again, reuse an unchanged design, or design
in session for Codex outside full mode and novelty 2. Surface any conflicting
project requirement before dispatch. Only if the project explicitly mandates an
architect for this task, repeat the Codex mode refusal with
`--project-requires-architect` and follow that result. Never dispatch with pending questions.
After resolving a model question ask again for a fresh dispatch decision.
When resolving a model it prints
`CHOICE architect=on|off …` (or `CHOICE_ASK Q<n> architect`, or
`CHOICE_UNRECORDED architect`) and then `ARCHITECT_MODEL on=<model>
off=<model>`. On `CHOICE_ASK` send its dialog and wait, as in §2. With the
plan's strongest model equal to STRONG nothing is asked, and unattended under
`ask` the pick is off.

On yes with a resolved model, delegate to `architect`. On `off`: the STRONG tier
(`model: $($STATE profile --tier STRONG)` under Claude Code; under Codex the
agent file's model is the tier). Under Claude Code pass the selected `off=` or
`on=` model explicitly with effort `high`. On `on` under Codex the agent file pins its model, so
spawn with no agent named, on the `on=` model, with the architect role's
instructions in the brief and effort `high`. The named Codex `architect` pins
STRONG; use it for `off` at `high`. Give it the intent, the policy list, and ask for
Requirements (numbered, testable, each naming the outcome it satisfies), Design
(components, data flow, at least two alternatives rejected), Interfaces (exact
shapes) and Risks. Ask it also: which tests and goldens pin each change; the failure
cases of any requirement that moves user files (a requirement that moves, overwrites or
deletes a user's files names them: it stops halfway, it runs twice, and what it never
touches); who reads each text. It writes no code. Only the human's pick (`on`)
or an EXPERT trigger from `<home>/riskrails/routing.md` — an irreversible
data-model or API decision — moves this to the top tier. An EXPERT launch may
still ask the human for a permission confirmation, also with `on`.

Only after saving a completed architect design record its ARCHITECT_INPUT with
`$STATE choice complete --topic <slug> --stage spec --input <hash>` (plan uses
`--stage plan` and the same `--work` if supplied). Skip this without a token,
after interruption or for session design.

## 5. Write

Preserve the draft intent and reuse existing sections when refining. For a new spec apply the template (§1) to `docs/sdlc/specs/<slug>.md`, creating the folder, replace
`{{TITLE}}` and `{{SLUG}}`. Replace the template's `Intent:` line with:

```markdown
## Intent

Problem · Outcome (testable: "a user can …", "p95 < …") · Affected users and
systems · Constraints and non-goals · Open questions ((blocking) where they block
the plan)

### Decisions taken
```

— or, when an intent file was given, keep the line pointing at it. Fill
`### Decisions taken` from `docs/sdlc/intent/<slug>.questions.md`: each answered
question with the option chosen, in the order asked. It stops the plan from
reopening a settled question. Every `file:line` written into the spec is grepped when written. Then fill every template
section from the design and your policy pass, listing each policy in **Policy
conformance** with one line on how the design honours it.

Include a `## Not in version 1` list of explicit exclusions. Keep new specs to 250 lines
by default. Leave older specs alone. **Flagged concerns** is mandatory and last: policy against policy, policy
against intent, requirements that cannot be met, assumptions the intent left
open, security and data-protection questions. Write `none` only when the list is
genuinely empty, and say why. Contradictions are never resolved silently.

## 6. Confirm and hand off

Show **Flagged concerns** first, then the rest; take one round of corrections.
For a new spec run `$STATE doc check --kind spec docs/sdlc/specs/<slug>.md`
with `--research` if research ran. Fix all findings before handoff.
Suggest `git add docs/sdlc/specs/<slug>.md docs/sdlc/intent/<slug>.questions.md`
and a commit `spec: <title>` — the questions file is the evidence behind the
decisions. Next: `/rr-plan docs/sdlc/specs/<slug>.md`.
