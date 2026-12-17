# Roadmap

What RiskRails 3.0 ships is in [README.md](README.md). This file holds what is
decided but not built, what is open from the programmes that shipped, and what
is deliberately not planned. Dates are absolute; the record behind each row is
named so it can be checked.

Status: 2026-10-30, after the redesign (`docs/sdlc/plans/claude-agentic-redesign.md`,
every row closed on 2026-10-29), the dialog gate, batch build, compact project
memory and the faster task cycle.

## 1. Agentic SDLC modes — the unfulfilled intent

**The idea.** The SDLC skills (`/rr-spec`, `/rr-plan`, `/rr-build`,
`/rr-build-all`, `/rr-review`, `/rr-ship`) run in one of three operating modes,
chosen per specification. The weight-based risk gates — the mode light / guarded
/ full, the scope guard, the two facts at close, the approval gate — stay
mandatory in every one of them; what changes is **who answers the questions a
task raises**:

| Operating mode | Who decides |
|---|---|
| **AI** | the agent chooses and records every decision inside the allowed scope |
| **Hybrid** | the agent accepts and records its own justified proposals (the `--recommend` option of a question); it asks the human only when it has no proposal to accept |
| **Manual** | the process as it is today: a human answers every question and gives every confirmation |

**What is on record.** One question, asked on 2026-10-29 at the intent stage
and answered by the developer the same evening:
`docs/sdlc/intent/agentic-sdlc-modes.questions.md` — Q1 "which mode for this
specification", answer **B, Hybrid**. Nothing else exists: no
`docs/sdlc/intent/agentic-sdlc-modes.md`, no spec, no plan. A root file
`NextIntent.md` that pointed `/rr-build-all` at
`docs/sdlc/specs/agentic-sdlc-modes.md` was committed in `0142ec7` and removed
in `d80246c` the same day; the spec it named was never written.

**What it has to settle** (the spec's open questions, from the three nevers in
`ai/using-riskrails.md` and constitution C5):

- Where the operating mode lives: a key in `.ai/policies/` (per project), a
  `start` flag (per task), or both — and whether the dialog switch
  (`.ai/policies/dialog.json`) is the same switch or a second one.
- Which questions a Hybrid run may answer itself. A question carries
  `--recommend`; a self-answer needs its own `via` so a human can tell
  afterwards what was decided without them. The attribution part is done in
  4.4.0: `answer --topic … --via self` on a topic question. Which questions a
  run may answer itself is still open.
- What stays human in every mode: approval of a full-mode tree, lowering a
  mode, running past `SUITE_BUDGET` or `REVIEW_BUDGET`, `--confirm-delete`,
  `memory pack`, `memory cleanup`. The AI mode cannot be a way around any of
  them.
- What `/rr-build-all` does with a pending question in AI and Hybrid mode: the
  loop today stops the task until a human answers.
- Weight: a change that moves who answers a question is behaviour 2 for a user
  project (C6), so the task runs in full mode with a STRONG review.

**How to pick it up.**

```bash
/rr-spec agentic-sdlc-modes            # intent + spec; the Q1 answer is already recorded
/rr-plan docs/sdlc/specs/agentic-sdlc-modes.md
/rr-build-all docs/sdlc/plans/agentic-sdlc-modes.md   # or /rr-build, row by row
```

## 2. Open rows from shipped programmes

Rows a human owns, or small tasks a review left behind. Each names its record.

| Row | Owner | What | Record |
|---|---|---|---|
| Memory G4 | human | after ten real closes in packages mode: `state.py memory verify --all` and `--fresh-clone` both exit 0, then `cleanup: true` in `.ai/policies/memory.json` and `memory cleanup --all --confirm-delete <author>` | `docs/sdlc/plans/compact-project-memory.md`, G4 |
| Memory M1, M9 | task (bugfix) | `memory_compact.py` loses or mis-attributes a journal line over 4 KB (`{"truncated": true}`); `export` skips the repair of a sealed key with a missing entry | `.ai/reports/T-2026-10-28-011/task.md`, review pass 2 |
| Dialog OQs | spec | an API-key account: its own `profiles/api.json` or `unsupported`; plan drift is per user while the dialog switch is per project; `window_seconds` 120 against pre-commit hooks that run before the push | `docs/sdlc/specs/command-choice-dialog.md`, §Open questions |
| Shared policy texts | task (docs) | `ai/policies/model-routing.md` and `ai/policies/review-economy.md` still describe tiers T0–T6, `pipeline_profile` and `risk-tiers.json`; the project files were rewritten by the redesign, the shared ones were not | this file, 2026-10-30 |
| Three hooks under the path guard | task | `context-guard.py`, `dialog-gate.py` and `cap-large-read.py` are not protected by name the way the three guards' configuration is | README, Known risks; WP5 OQ3 |
| MCP tools under the guards | task | MCP tools pass the git, path and scope checks — only the decision check reads them | `docs/known-risks.md`, "MCP tools pass the git, path and scope checks" |

## 3. Open risks in the record

Sixty-three risks are open in the project record on 2026-10-30; `state.py
memory risks` lists them, `state.py recall --files <paths>` shows the ones that
touch the files of a task. The ones that shape the next work:

- The hooks' dialog switch and `state.py`'s can disagree on Codex and across
  sessions; with the dialog off there is no route to "Keep".
- A task glob beside documents weighs light at `start`; the documents rule
  ignores a red full-suite run after the green one when the tree is unknown.
- The Claude EXPERT tier collapses to STRONG without Fable (`--fable no`).
- `test_gate_fast_path` is red under the parallel runner's default job count;
  `verify_command` runs it serially for that reason.
- The suite is red on Python 3.10, so CI starts at 3.11.

## 4. Not planned

- **A LOCAL model tier.** Neither runtime has a local-model backend; the work
  it would do is done by deterministic tools and `Explore` on the FAST tier.
  Nothing depends on one existing.
- **A sandbox.** The guards are regex hooks over tool calls — a tripwire for
  the honest mistake, not a security boundary. The backstops stay server-side
  branch protection, secrets off the developer machine and human review.
- **An agent that approves.** Approval, a lower mode, a run past a budget and
  a confirmed deletion are a human's, from their own terminal or as the command
  they picked in the dialog. No operating mode in §1 changes that.
- **The old command names.** The 3.x aliases (`/ai-task`, `/ai-status`,
  `/sdlc-*` and the rest), the `<home>/claude-agentic` symlink and the
  `current.json` fallback were removed in 4.0; they do not come back.

## 5. Next, for 4.7.0: the platform's own diet

A refactoring of its own (constitution C3), never mixed with a feature change.
Two things to settle in its spec: which design limits `.pylintrc` should turn
back on (today it disables `too-many-locals`, `-branches`, `-statements`,
`-arguments`, `-positional-arguments`, `-instance-attributes`, `-return-statements`,
`-nested-blocks`, `-boolean-expressions` and `too-few-public-methods`), and which
modules to split. Measured with `wc -l` on 2026-11-15, the non-test `.py` and
`.js` files over 600 lines:

| File | Lines |
|---|---|
| `bin/riskrails.js` | 1792 |
| `skills/ai-task/memory_compact.py` | 993 |
| `skills/usage-report/usage-report.py` | 927 |
| `skills/rr-setup/setup.py` | 846 |
| `hooks/context-guard.py` | 839 |
| `skills/ai-task/memory_format.py` | 779 |
| `hooks/guard/dialog.py` | 700 |
| `hooks/guard/common.py` | 640 |
| `hooks/guard/ere.py` | 611 |

These are facts to start from, not limits. `hooks/runtime-gate.py` (1362 lines
then) is no longer on the list: it was split on 2026-12-04
(`docs/sdlc/plans/small-oop-modules-wp6.md`). Record: `docs/sdlc/specs/ui-first-approvals.md`, R28 and
"Open questions".
