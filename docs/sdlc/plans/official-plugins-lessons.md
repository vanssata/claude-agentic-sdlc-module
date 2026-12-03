# Plan: Lessons from the official plugins

Source: the programme plan artifact `https://claude.ai/artifact/UpQE1Day8kL9xdyCimUJXZ`
(researched 2026-12-02; `anthropics/claude-plugins-official`, `obra/superpowers` 7.0.2,
`mattpocock/skills`). · Record: `docs/sdlc/specs/official-plugins-lessons.lessons.md`

Status: written 2026-12-02 from the artifact's sections Decisions, Requirements, WP-F and Batch
steps s1–s10. Runs through `/rr-build-all` as one task on `feat/official-plugins-lessons`, cut
from `main` at `f1f6f7f`. Mode: guarded (W 6 measured by `state.py weight`).

**Out of this batch:** R16 / A1 (behaviour 2, install and uninstall on two runtimes: its own
full-mode task later), B3 (the confidence threshold stays reviewer text for one release;
`review.py` does not refuse on it) and E3 (its files come from s9's findings).

## Decisions, 2026-12-02

- **B3 dropped.** The confidence threshold is reviewer text only (s1); `review.py` does not
  refuse on it.
- **C1 in light mode is a printed warning**, red in guarded and full.
- **D3: batched questions by default** in `/rr-spec`, each with a recommended answer. The
  approval path of `questions --sync` is left alone.
- **A1 is split out**; R16 is not in this batch.
- **E3 is out.**
- **D2:** the `superpowers:` references in `rr-plan` and `rr-spec` go (F4).
- **Codex, measured (CLI 0.166).** It loads the skills and MCP servers of an installed Claude
  plugin, not its agents, and runs no Claude slash command. Only skills and command-line tools
  are companions on both runtimes.
- **claude-security, measured.** The headless CLI with `--changes` / `--base` writes SARIF 2.1.0
  plus `.md`, `.jsonl` and a `REVISION` json; it writes nothing to the scanned tree and prints no
  token usage. At `low` effort it read 0 of 1,033 files and still reported "verified, no
  findings": a low scan is not evidence.
- **Not companions:** code-review and feature-dev (parallel reviewers, own approval flow),
  code-simplifier (a refactor mixed into a feature, against C3), code-modernization (separate
  checkout), agent-sdk-dev (reference text only).

## Requirements

| R | Requirement | Source |
|---|---|---|
| R1 | A verify run that executed zero tests, or only skipped ones, is not green. | `proof_pack.py:10-13`; ours `rr_state/verify.py:220-221` |
| R2 | A test file deleted or heavily edited inside the task's scope is a recorded fact the reviewer must address. | `uplift_checks.py:3-16` (more than 25% changed) |
| R3 | `close` says what a green result does not prove. | `proof_pack.py:764` |
| R4 | `/rr-build-all` stops fanning out when over a third of a batch's steps fail, and shows the agent count first. | `modernize-uplift.md:215-220`; CHANGELOG:8 |
| R5 | Findings carry `confidence: 0-100`; a BLOCKER or HIGH needs 80 or more; a weaker suspicion is MEDIUM or INFO and never moves the verdict. Text only (B3 out). | `feature-dev/agents/code-reviewer.md:23-33` |
| R6 | Reviewer dimension `silent-failure`. | `silent-failure-hunter.md:78-86` |
| R7 | Reviewer dimension `test-coverage`: behaviour, not lines; never a BLOCKER alone. | `pr-test-analyzer.md:21-28,51-56,70` |
| R8 | A pre-existing defect is `[INFO] in_scope: no`; the implementer's rationale never lowers a severity; "cannot verify from the diff" is stated in every mode. | `code-review.md:80-87`; superpowers `task-reviewer-prompt.md` |
| R9 | Every reader agent treats file content as untrusted data and reports instruction-shaped text as a finding. | `legacy-analyst.md:60` |
| R10 | The implementer's RESULT has `status: DONE \| DONE_WITH_CONCERNS \| BLOCKED \| NEEDS_CONTEXT`. | superpowers `implementer-prompt.md:128-153` |
| R11 | A fixer may answer `DISPUTED: <evidence>`; the finding goes to the human, not into an automatic fix. A disputed in-scope BLOCKER always reaches the human. | superpowers `receiving-code-review/SKILL.md:113-120` |
| R12 | Debugging in `/rr-build`: a red-capable command first, 3 to 5 ranked falsifiable hypotheses, tagged debug logs; after three failed fixes the design is questioned, not patched a fourth time. | superpowers `systematic-debugging`; mattpocock `diagnosing-bugs` |
| R13 | Plans carry a Review focus list (likely uncovered inputs, each with a test) and a verbatim Global constraints block. | superpowers `writing-plans/SKILL.md:70,80` |
| R14 | `/rr-spec` asks the open questions in one batch, each with a recommended answer; facts are looked up, not asked. | mattpocock `grilling` |
| R15 | `usage-report` shows cache breaks (a call with over 100k uncached input tokens) and top prompts with their subagents' tokens. | `session-report` `analyze-sessions.mjs:49,386-389` |
| R17 | `docs/companions.md` lists plugins that work beside riskrails and those that conflict; `/rr-setup` prints the short list. | research of 2026-12-02 |
| R18 | A hook crash never emits the blocked signal by accident. This batch: the audit only (s9). | security-guidance `sg-python.sh:100-108` |

## WP-F · companions

- **F1.** `/rr-setup survey` detects companions on both runtimes. It prints them and writes
  nothing; a missing or broken file is "unknown", never a crash.
  - Claude: `enabledPlugins` in the settings files and `plugins/installed_plugins.json`.
  - Codex: `[plugins."<name>@<marketplace>"]` in `$CODEX_HOME/config.toml`.
  - Project signals: UI files (Twig templates, `assets/`, react/vue/next in `package.json`)
    recommend frontend-design; `claude-agent-sdk` / `@anthropic-ai/claude-agent-sdk` recommends
    agent-sdk-dev's checklist.
  - The superpowers-only line becomes one row of this list.
- **F2.** The implementer brief: when a step's files include UI files and the
  `frontend-design` skill is available, load it. The project's existing design system outranks
  the skill's aesthetic direction.
- **F3.** `/rr-review --focus security` may run claude-security when the CLI is found and the
  human picked it. The scan runs as `--base <task base> --effort medium` or higher, its cost is
  shown first. `skills/rr-review/security_scan.py` parses the SARIF and the report into facts
  for the reviewer. 0 files read, or low effort, means "not measured", never "no findings".
  Companions recommends `CLAUDE_SECURITY_SCAN_TIP=off`.
- **F4.** `/rr-plan` and `/rr-spec` stop delegating to `superpowers:writing-plans` /
  `superpowers:brainstorming`; superpowers is listed as conflicting.
- **F5.** `architect.md.tmpl`, full mode: three approaches (minimal, clean, pragmatic) with a
  recommendation.

Companions content (s6, `docs/companions.md`):

| Plugin | Verdict | Why | Codex |
|---|---|---|---|
| `semgrep` or `sonarqube` | use | static security on edit | MCP |
| `php-lsp`, `serena` | use | symbol navigation for Symfony and Sylius | serena over MCP |
| `mattpocock-skills` | use | `diagnosing-bugs` | unverified |
| `skill-creator`, `plugin-dev` | use | developing riskrails itself; no runtime hooks | built-in skill-creator |
| `session-report` | use | Claude-only HTML view beside `/rr-status --cost` | no |
| `code-modernization` | separate checkout | own state, gates and hooks | unverified |
| `security-guidance` | with settings | only with `ENABLE_STOP_REVIEW=0` and `ENABLE_COMMIT_REVIEW=0` | no |
| `commit-commands` | conflict | commits, pushes and opens the PR itself | |
| `ralph-loop` | conflict | its Stop hook fights `dialog-gate` | |
| `superpowers` (whole) | conflict | forced skill invocation, plans in `docs/superpowers/`, merge in `finishing-a-development-branch` | has `.codex-plugin` |
| `hookify` | conflict | blocking rules: a second, weaker rule path beside `.ai/policies` | |

## Order of work

*Files* are what a step may edit; *New tests* are files it creates and owns; *Consumes* are the
steps it waits for. `start` orders steps that share a file.

| Step | Does | Files | New tests | Consumes |
|---|---|---|---|---|
| s1 | R5 (text), R6, R7, R8, R9, F5. No second finding-shaped label or second `in_scope:` in the reviewer text (`FINDING_RE`, `review.py:19`, is unanchored). The `confidence:` line goes on its own indented line under the finding. | `agents/{ai-reviewer,ai-discovery,Explore,log-reader,architect}.md.tmpl`, `ai/agents/{reviewer,discovery,context,security,risk}.md` | `tests/test_official_agent_texts.py` | – |
| s2 | R10, R11, R4, F2 | `ai/agents/implementer.md`, `skills/rr-build-all/SKILL.md`, `skills/rr-review/SKILL.md`, `ai/policies/review-economy.md` | `tests/test_official_build_texts.py` | – |
| s3 | R1: red in guarded and full, a warning in light. Optional `ran_pattern` in `testing.md`; an unknown runner or absent pattern means "not measured", never red. A `timed` case for the regex. Runs `tools/state-partition.py --write`. | `skills/ai-task/sensors.py`, `skills/ai-task/rr_state/verify.py`, `skills/ai-init/templates/.ai/policies/testing.md`, `tests/fixtures/state/partition.json` | `tests/test_zero_tests_ran.py` | – |
| s4 | R2 (sensor `tests_weakened`, shown by `close`, listed in the reviewer's input; a fact, not a refusal), R3 (the not-proven lines in `close`). Runs `tools/state-partition.py --write`. | `skills/ai-task/sensors.py`, `skills/ai-task/rr_state/close.py`, `skills/rr-status/status.py`, `agents/ai-reviewer.md.tmpl`, `skills/rr-ship/SKILL.md`, `tests/fixtures/state/partition.json` | `tests/test_tests_weakened.py` | s1, s3 |
| s5 | R12, R13, R14 (batched by default), F4 | `skills/rr-build/SKILL.md`, `ai/workflows.md`, `skills/rr-plan/SKILL.md`, `skills/project-init/templates/plan.md`, `ai/agents/planner.md`, `skills/rr-spec/SKILL.md` | `tests/test_official_skill_texts.py` | – |
| s6 | F1, R17, F4 (setup half). `superpowers_line` becomes one row; `tests/test_setup.py:247-263` is adapted. | `skills/rr-setup/setup.py`, `skills/rr-setup/SKILL.md`, `docs/companions.md`, `README.md`, `tests/test_setup.py` | `tests/test_companions.py` | – |
| s7 | F3. Fixtures from a real report: a scan with 0 files read, and one with a finding. | `skills/rr-review/security_scan.py`, `skills/rr-review/SKILL.md`, `tests/fixtures/security_scan/**` | `tests/test_security_scan.py` | s2 |
| s8 | R15 | `skills/usage-report/usage-report.py`, `skills/rr-status/status.py` | `tests/test_usage_cache_breaks.py` | s4 |
| s9 | R18 audit (E2): every hook's crash path and exit code, and what Claude Code and Codex do with it. Report only. | `docs/sdlc/specs/official-plugins-lessons.hook-audit.md` | – | – |
| s10 | Runs `tools/build-template-history.py`; re-records the update goldens from the working tree. | `skills/project-update/history/**`, `tests/fixtures/update/goldens/{plan,apply,errors,help}.txt` | – | s1, s2, s3, s5 |

Waves: s1, s2, s3, s5, s6, s9 → s4, s7, s10 → s8 (at most `batch.parallel` at once).

Tests per step (shared suites are run, not owned):
- **s1:** its own, `test_codex_agent_render`, `test_shared_prompts_model_free`, `test_shared_tree`,
  `test_tight_code_texts`, `test_skills_surface`, `test_instruction_budget`, `test_profiles`.
- **s2:** its own, `test_skills_surface`, `test_lessons_skill_texts`, `test_lessons_template_texts`,
  `test_tight_code_texts`, `test_shared_tree`, `test_instruction_budget`,
  `test_shared_prompts_model_free`, `test_weight`.
- **s3:** its own, `test_ai_task_sensors`, `test_ai_task_state`, `test_state_characterization`,
  `test_state_layout`, `test_memory_layout`, `test_lessons_template_texts`, `test_instruction_budget`.
- **s4:** its own, `test_ai_task_sensors`, `test_ai_task_state`, `test_state_characterization`,
  `test_state_layout`, `test_ai_status_root`, `test_statusline_task`, `test_codex_agent_render`,
  `test_skills_surface`, `test_tight_code_texts`, `test_memory_characterization`,
  `test_official_agent_texts`.
- **s5:** its own, `test_skills_surface`, `test_lessons_skill_texts`, `test_lessons_template_texts`,
  `test_picker_first_texts`, `test_instruction_budget`, `test_shared_tree`,
  `test_shared_prompts_model_free`, `test_context_guard`.
- **s6:** its own, `test_setup`, `test_skills_surface`, `test_instruction_budget`, `test_no_fallbacks`,
  `test_sync_version_docs`, `test_shared_prompts_model_free`.
- **s7:** its own, `test_skills_surface`, `test_instruction_budget`, `test_no_fallbacks`,
  `test_official_build_texts`.
- **s8:** its own, `test_usage_report`, `test_codex_usage_report`, `test_ai_status_root`,
  `test_memory_characterization`, `test_statusline_task`.
- **s10:** `test_project_update`, `test_regenerate`, `test_update_characterization`.

## Global constraints (verbatim in every implementer brief)

- Edit with the Edit tool, one file per call. Never a heredoc, `sed -i` or a batched script: the
  Bash guard refuses a command over 4096 characters that names a guarded path or a `state.py`
  verb.
- A subagent never calls `state.py`.
- A red assertion in a file the step does not own is reported, never edited. A test is never
  weakened to pass.
- Every new import in `rr_state/` goes downward. A name that is added or changed runs
  `tools/state-partition.py --write` in the same step.
- A new pattern over command or log text gets its own `timed` case at the measured size.
- Scratch files go under the step's own scratch directory.
- The RESULT keeps `observations:`.

## Review focus

- s3: the `ran_pattern` regex on a long log (timed); an unknown runner is "not measured", never
  red; light mode prints a warning and stays green.
- s4: `tests_weakened` on a renamed test file, a deleted one, and a legitimate rewrite; `close`
  never refuses on it.
- s1: the reviewer text adds no second finding-shaped label or second `in_scope:` that
  `FINDING_RE` would parse.
- s6: a broken `config.toml` or `installed_plugins.json` prints "unknown" and writes nothing.
- s7: a 0-files-read or low-effort SARIF is "not measured".
- s5: `/rr-spec` batched questions leave `questions --sync` and the approval path unchanged.

## Risks

| Risk | Mitigation |
|---|---|
| C1 gives a false red on a runner whose summary the pattern does not match | absent pattern or unknown runner prints "not measured" |
| C2 is noisy on a legitimate test rewrite | it informs the reviewer and does not block `close` |
| Template rows move the update goldens | s10 runs `build-template-history.py` after every template step |
| Reviewer prompt growth on the STRONG tier | measure the template before and after; `test_instruction_budget` |
| `sensors.py` and `partition.json` re-recorded by two steps | s4 waits for s3 |

## Proof

| R | Proof |
|---|---|
| R1 | `tests/test_zero_tests_ran.py`: exit 0 with "0 passed", and all skipped, is red; a normal run stays green; light warns |
| R2 | `tests/test_tests_weakened.py`: a diff that deletes a test file lists it under `tests_weakened` in `close` |
| R3 | `tests/test_tests_weakened.py`: the close output contains the not-proven lines |
| R5–R9, F5 | `tests/test_official_agent_texts.py`; `test_codex_agent_render` green |
| R4, R10, R11, F2 | `tests/test_official_build_texts.py` |
| R12–R14, F4 | `tests/test_official_skill_texts.py`; no `superpowers:` left in `skills/` |
| R15 | `tests/test_usage_cache_breaks.py`: one 120k-uncached call reports one cache break |
| R17, F1 | `tests/test_companions.py`: Claude only, Codex only, both, neither, a broken config |
| F3 | `tests/test_security_scan.py`: 0-files-read prints "not measured"; a finding prints with `file:line` |
| R18 | `docs/sdlc/specs/official-plugins-lessons.hook-audit.md` |
| all | `state.py verify --scope all` once, then e2e once |

## Rollback

Before the merge: drop the branch. After: `git revert` the merge commit. C1 adds a red and C2 a
fact; reverting removes them with no data migration, since older code ignores `ran_pattern`
and `confidence:`.
