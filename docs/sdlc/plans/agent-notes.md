# Plan: Agent notes — durable notes kept through `state.py`

Intent: the `## Intent` section of the spec; answers in `docs/sdlc/intent/agent-notes.questions.md` · Spec: `docs/sdlc/specs/agent-notes.md`

**The spec's flagged concerns, settled on 2026-12-04:**

| Concern | Outcome |
|---|---|
| 1 own database | Decided by Q1. |
| 2 schema version, 4 rules in a worktree, 6 measuring context | Accepted as written (Q7). |
| 3 sandboxed worktree | Tested in WP0, before WP2 (Q7; moved behind WP1 on 2026-12-04, because only WP2 depends on it). |
| 5 long notes during a task | They wait until the task is closed. No guard changes (Q8). |
| 7 `storage export --all` | Traced: it collects the handoff, the consent ledger and task records only (`storage_cmd.py:393`). A test in WP2 pins it. |
| 8–11 | Listed in the spec as accepted risks. |

The rule cap is 1,400 bytes (Q9). The plan also changes `safety.md`, `security.md` and `memory/README.md` (Q10).

Each row below is one task (`/rr-plan` → `/rr-build`), started with `--from-topic agent-notes`. A row's files are its starting scope; an addition is a `start --amend` (C4). `A/` = `skills/ai-task/`, `S/` = `skills/ai-task/rr_state/`.

## Files that change

| Row | Path | Change |
|---|---|---|
| WP0 | this file | The result of the sandbox test, under "WP0 result" |
| WP1 | `A/note_home.py`, `A/note_text.py`, `A/note_store.py` | **new**: locate, parse and check, store |
| WP1 | `tests/test_note_home.py`, `tests/test_note_store.py` | **new** |
| WP2 | `S/note_cmd.py` | **new**: `put`, `show`, `search`, `retract`, `status`, `verify`, `rebuild`, `erase` |
| WP2 | `S/cli.py`, `tests/fixtures/state/goldens/help.txt`, `tests/fixtures/state/partition.json` | The `note` group |
| WP2 | `hooks/ai-path-guard-defaults.json`, `hooks/guard/paths_interp.py` (`STORE_TEXT_RE`) | Deny edits to the notes database and copies |
| WP2 | `tests/test_note_cmd.py` (**new**), `tests/test_ai_path_guard.py`, `tests/test_guard_characterization.py`, `tests/fixtures/guard-characterization/golden.txt`, `tests/fixtures/guard/partition.json` | The timed case goes into `test_22c_the_store_patterns_are_timed`, which already runs serially |
| WP2 | `docs/notes.md` (**new**), `docs/glossary.md`, `docs/hooks.md` | The commands, and how a note differs from the journal's `note` entry |
| WP3 | `S/note_cmd.py`, `S/cli.py`, `S/labels.py` (`state_label_ok`, `DESCRIPTIONS`, the refusal text in `validate_label`) | `bind`, `unbind` |
| WP3 | `hooks/guard/dialog.py` (`state_label_ok`, `validate_label`, `HUMAN_VERB_RE`) | The hook's copy of the same rule |
| WP3 | `tests/test_note_cmd.py`, `tests/test_dialog_contract.py`, `tests/test_dialog_human_verbs.py`, `tests/test_dialog_gate.py`, `help.txt`, both `partition.json`, the guard golden, `docs/notes.md`, `docs/architecture.md` | — |
| WP4 | `hooks/notes_context.py` | **new**: the session text |
| WP4 | `hooks/context-guard.py` (`on_session_start`, the handoff limit), `hooks/runtime-gate.py` (`HANDLERS`, both runtimes) | Print it |
| WP4 | `bin/riskrails.js` (`codexHookFiles`, line 1596) | **Not in the spec:** Codex gets only the hook files listed here |
| WP4 | `tests/test_context_guard.py`, `tests/test_runtime_gate.py`, `tests/test_instruction_budget.py`, `tests/test_codex_install.py`, `tests/fixtures/install/non-tty.golden`, `docs/hooks.md`, `docs/hook-performance.md` | — |
| WP5 | `S/memory_cmd.py` (`cmd_recall`), `S/cli.py`, `help.txt`, `tests/fixtures/state/partition.json` | `recall --goal` and matching notes |
| WP5 | `skills/rr-build/SKILL.md`, `skills/rr-plan/SKILL.md`, `docs/local-memory.md`, `tests/test_memory_recall.py`, `tests/test_skills_surface.py` | Pass the goal to `recall` |
| WP6 | `A/note_text.py`, `A/note_store.py`, `S/note_cmd.py`, `S/cli.py`, `help.txt`, `tests/fixtures/state/partition.json` | `import`, `export` |
| WP6 | `tests/test_note_import.py` (**new**), `tests/fixtures/notes/` (**new**, invented notes only), `docs/notes.md` | — |
| WP7 | `skills/rr-setup/setup.py`, `skills/rr-setup/SKILL.md`, `S/dialog_cmd.py` (`SETUP_VALUES`), `tests/fixtures/state/partition.json` | `setup.py notes --auto-memory off\|on` and its setup question |
| WP7 | `ai/using-riskrails.md`, `skills/ai-init/templates/.ai/policies/safety.md`, `skills/ai-init/templates/.ai/policies/security.md`, `skills/project-init/templates/memory-README.md` | The note commands; `memory/README.md` sends new notes to `state.py note` where a project uses them |
| WP7 | `tests/test_setup.py`, `tests/test_dialog_gate.py`, `tests/test_skills_surface.py`, `tests/test_regenerate.py`, `tests/test_update_characterization.py`, `tests/test_project_update.py`, `tests/fixtures/update/goldens/*.txt`, `skills/project-update/history/` | Template history through `tools/build-template-history.py` |
| WP8 | the version files (`tools/sync-version.py`), `CHANGELOG.md`, `README.md` | Release |

## Order of work

| # | Row | Consumes | Weight hint | Proof that closes it |
|---|---|---|---|---|
| 0 | **WP0** Sandbox test. The human starts a sandboxed session in a worktree, in Claude Code and in Codex, and asks it to create and remove a file in the primary checkout's `.ai/local/`. | — | no code | The result written below |
| 1 | **WP1** Store | — | behaviour 0: nothing calls it | `test_note_home.py`, `test_note_store.py` |
| 2 | **WP2** Commands and guards | WP0, WP1 | behaviour 1: adds a deny | `test_note_cmd.py`, `test_ai_path_guard.py`, the guard golden with old records unchanged |
| 3 | **WP3** Rules — **riskiest row** | WP2 | `--declare behaviour=2:"the dialog accepts note bind and unbind"`, `--mode full` | The dialog suites, `test_note_cmd.py` |
| 4 | **WP4** Session text | WP3 | behaviour 0 | `test_context_guard.py`, `test_runtime_gate.py`, `test_codex_install.py` |
| 4 ∥ | **WP5** Recall | WP3 | behaviour 0 | `test_memory_recall.py` |
| 5 | **WP6** Import and export | WP5 | behaviour 1: adds checks | `test_note_import.py` |
| 6 | **WP7** Setup and texts | WP4, WP6 | `--declare behaviour=2:"setup can turn off auto-memory"`, `--mode full` | `test_setup.py`, the update suites |
| 7 | **WP8** Release | all | chore | `verify_command`, then `e2e_command` |

∥ The two rows share no file and can run in parallel. WP6 waits for WP5 because both edit `S/cli.py`.

**Why WP3 is the riskiest.** It widens what a dialog pick may run, in two copies of one rule. It needs WP2's commands, so it cannot move earlier; it is already separate from the code that loads the rules (WP4).

**Steps for the human, outside a task** (`.ai/policies/` is frozen while a task is in flight):

- Done on 2026-12-04: `verify_command` in `.ai/policies/verification.md` runs `test_note_store.TestTimed` serially.
- After WP8 is installed: run `/rr-setup --update`, which brings the new `safety.md` and `security.md` into this project.

### WP0 result

Not run yet. If the write fails, WP2 still goes ahead: `note put` exits 3 and names the path and the `sandbox.filesystem.allowWrite` setting.

## Risks

| Risk | How we would notice | Handling |
|---|---|---|
| A project without notes sees a change (R1) | Existing session and `recall` tests go red | WP4 and WP5 keep the current expectations unedited |
| An agent binds a rule without the human | `test_note_cmd.py`: no pick, a stale hash, `AI_UNATTENDED` | `human_route` returns "unattended" before it looks for a pick (`dialog.py:32`), so `bind` must refuse that value itself |
| The two copies of the dialog rule differ | `test_dialog_contract.py` | Both change in WP3 |
| Notes are lost on a crash or in a corrupt database | Crash-point cases in `test_note_store.py` | One transaction per note; copies; an empty database never replaces copies |
| Rules hide the Codex "model unavailable" message for subagents | `test_runtime_gate.py`: both texts present | Send both through `respond()`, which joins them |
| The session hook gets slower | The hook timing tests | It reads one JSON file and never opens the database |
| `rr-setup/SKILL.md` is already at its 300-line limit | `test_skills_surface.py` | WP7 shortens existing text to make room |
| `build-template-history.py` picks up templates from other branches, as it did twice in storage-modes | `test_history_covers_every_template` | Check the history diff before closing WP7; the human deletes a stray blob |

## Proof (tests)

| Requirement | Test |
|---|---|
| R1 no notes, no change | `test_context_guard.py`, `test_runtime_gate.py`, `test_memory_recall.py` |
| R2 commands and history | `test_note_cmd.py`, `test_note_store.py` |
| R3 one database for all worktrees | `test_note_home.py` |
| R4 stale update refused | `test_note_store.py` |
| R5, R6 rules are the human's, text as picked | `test_note_cmd.py`, `test_dialog_contract.py`, `test_dialog_human_verbs.py` |
| R7 rule cap | `test_note_cmd.py` (refusal), `test_context_guard.py` (loading) |
| R8 pointer size | `test_instruction_budget.py`; by hand, `/context` in two fresh sessions |
| R9 recall | `test_memory_recall.py` |
| R10 import | `test_note_import.py` |
| R11 auto-memory setting | `test_setup.py` |
| R12 secrets, R13 copies, R14 corruption, R15 erase, R16 rebuild, R20 newer schema | `test_note_store.py`; R14 also in `test_context_guard.py` and `test_memory_recall.py` |
| R17 guards | `test_ai_path_guard.py`, with its timed case |
| R18 both runtimes and subagents | `test_context_guard.py`, `test_runtime_gate.py`, `test_codex_install.py` |
| R19 notes are never shared | `test_note_cmd.py`: absent from storage exports, archives and `git status` |

## Global constraints

- Standard library only. An import from the same or a higher `rr_state` layer is a `SCOPE_CHANGE_REQUIRED`.
- A new name under `rr_state/` runs `tools/state-partition.py --write` in the same step.
- Without notes, every existing output stays byte-identical. Do not edit an existing expectation to make a test pass.
- `bind` and `unbind` accept a terminal or the human's pick, never `AI_UNATTENDED`. `rebuild` and `erase` accept a terminal only.
- Hooks read `session.json` only. On any error they print nothing about notes and exit 0.
- No message, journal line or log contains the value of a secret.
- Fixtures contain invented notes, never real ones.
- Before changing a text, run `grep -rl '<fixed phrase>' tests/ tests/fixtures/` and add the hits to the row's files.

## Review focus

| Input | Test |
|---|---|
| A body that contains `---` lines or looks like frontmatter | `test_note_import.py`: round trip |
| Two names that differ only in case | `test_note_store.py` |
| Cyrillic rule text at the byte cap | `test_note_cmd.py` |
| Two worktrees writing at once | `test_note_store.py` |
| A note edited after it was bound | `test_note_cmd.py`: the approved text still loads |
| A hand-edited copy | `test_note_store.py`: moved to `notes/edited/` and named |
| `.ai/local/` not ignored by git | `test_note_cmd.py`: the first write refuses |
| A long handoff together with a full rule block | `test_context_guard.py`: rules whole, total inside the limit |
| `settings.local.json` missing, or not valid JSON | `test_setup.py`: created, or refused and left unchanged |

## Rollback

Each row is one commit or PR; `git revert <sha>` undoes it, newest first. If a project has already turned auto-memory off, run `setup.py notes --auto-memory on` **before** reverting WP7, then copy `.ai/local/notes/*.md` back to the memory directory. An older plugin ignores the notes files.
