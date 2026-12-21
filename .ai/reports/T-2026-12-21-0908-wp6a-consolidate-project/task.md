# T-2026-12-21-0908-wp6a-consolidate-project — WP6a consolidate project templates and add opt-in legacy migration

feature · full · started 2026-12-21T09:08:50Z · codex

## Weight

```
scope          2  skills/ai-init/templates/.ai/project/overview.md referenced from 24 files
behaviour      2  keyword 'workflow' in CHANGELOG.md; hint +1
reversibility  0  git revert returns everything
domain         1  UNKNOWN — neither measured nor declared
novelty        2  new resumable four-phase migration (declared)
coverage       1  2 of 5 code files have a test
W 8 → full   hints behaviour +1 · unknown domain · light ≤2 · guarded 3–7 · full ≥8 or reversibility/domain=2
```
choices: workers on by ikakarov · research - intent=on plan=on spec=off · simplify skip · cap 4 (profile:pro-100→medium)

## Plan

files: skills/ai-init/templates/.ai/project/overview.md, skills/ai-init/templates/.ai/project/architecture.md, skills/ai-init/templates/.ai/project/modules.md, skills/ai-init/templates/.ai/project/dependencies.md, skills/ai-init/templates/.ai/project/integrations.md, skills/ai-init/templates/.ai/project/legacy.md, skills/ai-init/templates/.ai/project/glossary.md, skills/ai-init/templates/.ai/project/business-rules.md, skills/ai-init/templates/.ai/project/context.md, skills/ai-init/templates/.ai/project/rules.md, skills/ai-init/templates/.ai/project/known-risks.md, skills/ai-init/templates/.ai/project/initial-assessment.md, skills/ai-init/templates/.ai/AGENTS.md, .ai/AGENTS.md, skills/rr-setup/setup.py, skills/rr-setup/SKILL.md, skills/rr-setup/scaffold_ai.py, docs/project-update.md, docs/installation.md, CHANGELOG.md, skills/project-update/rr_update/build.py, skills/project-update/rr_update/hints.py, skills/project-update/rr_update/paths.py, skills/project-update/history/index.json, tests/fixtures/update/partition.json, tests/fixtures/regenerate/fresh/.ai/project/overview.md, tests/fixtures/regenerate/fresh/.ai/project/context.md, tests/fixtures/update/goldens/apply.txt, tests/fixtures/update/goldens/errors.txt, tests/fixtures/update/goldens/help.txt, tests/fixtures/update/goldens/plan.txt, tests/test_setup.py, tests/test_skills_surface.py, tests/test_scaffold_idempotency.py, tests/test_scaffold_differential.py, tests/test_regenerate.py, tests/test_update_characterization.py, tests/test_update_layout.py, tests/test_project_update.py, tests/test_instruction_budget.py, tests/test_memory_risks.py
tests: tests/test_setup.py, tests/test_skills_surface.py, tests/test_scaffold_idempotency.py, tests/test_scaffold_differential.py, tests/test_regenerate.py, tests/test_update_characterization.py, tests/test_update_layout.py, tests/test_project_update.py, tests/test_instruction_budget.py, tests/test_memory_risks.py
- s1 · skills/rr-setup/setup.py, tests/test_setup.py · tests/test_setup.py · done
- s2 · skills/ai-init/templates/.ai/project/overview.md, skills/ai-init/templates/.ai/project/architecture.md, skills/ai-init/templates/.ai/project/modules.md, skills/ai-init/templates/.ai/project/dependencies.md, skills/ai-init/templates/.ai/project/integrations.md, skills/ai-init/templates/.ai/project/legacy.md, skills/ai-init/templates/.ai/project/glossary.md, skills/ai-init/templates/.ai/project/business-rules.md, skills/ai-init/templates/.ai/project/context.md, skills/ai-init/templates/.ai/project/rules.md, skills/ai-init/templates/.ai/project/known-risks.md, skills/ai-init/templates/.ai/project/initial-assessment.md, skills/ai-init/templates/.ai/AGENTS.md, .ai/AGENTS.md, skills/rr-setup/SKILL.md, skills/rr-setup/scaffold_ai.py, docs/project-update.md, docs/installation.md, CHANGELOG.md, tests/test_skills_surface.py, tests/test_scaffold_idempotency.py, tests/test_scaffold_differential.py · tests/test_skills_surface.py, tests/test_scaffold_idempotency.py, tests/test_scaffold_differential.py · done
- s3 · skills/project-update/rr_update/build.py, skills/project-update/rr_update/hints.py, skills/project-update/rr_update/paths.py, tests/fixtures/update/partition.json, tests/test_update_layout.py · tests/test_update_layout.py · done
- s4 · skills/project-update/history/index.json, tests/fixtures/regenerate/fresh/.ai/project/overview.md, tests/fixtures/regenerate/fresh/.ai/project/context.md, tests/fixtures/update/goldens/apply.txt, tests/fixtures/update/goldens/errors.txt, tests/fixtures/update/goldens/help.txt, tests/fixtures/update/goldens/plan.txt, tests/test_regenerate.py, tests/test_update_characterization.py, tests/test_project_update.py, tests/test_instruction_budget.py, tests/test_memory_risks.py, skills/project-update/history/blobs/78d4da80dbca737c00cf5ca8f8839ae4c35efb23ddbb66b670eacc69d19652b8, skills/project-update/history/blobs/cf7c22b3b0e0c0a37d97b913d26b3ae13fac7d64cc3f34f6e72bd89927084592, skills/project-update/history/blobs/fbfa7bc47539a865997fa448f2964e49377c64f7179fcda4ea3914e7fc490048, .ai/AGENTS.md, skills/ai-init/templates/.ai/AGENTS.md, skills/project-update/history/blobs/c0d81d489014036b9b7951067df02ec682b4dde15edf25ac296f064b4df9fa09 · tests/test_regenerate.py, tests/test_update_characterization.py, tests/test_project_update.py, tests/test_instruction_budget.py, tests/test_memory_risks.py · done · after s1, s2, s3
amended 2026-12-21T09:10:30Z step s4: +files skills/project-update/history/blobs/78d4da80dbca737c00cf5ca8f8839ae4c35efb23ddbb66b670eacc69d19652b8, skills/project-update/history/blobs/cf7c22b3b0e0c0a37d97b913d26b3ae13fac7d64cc3f34f6e72bd89927084592, skills/project-update/history/blobs/fbfa7bc47539a865997fa448f2964e49377c64f7179fcda4ea3914e7fc490048 — Content-addressed template history for context, rules and AGENTS, verified by scratch regeneration
amended 2026-12-21T09:15:39Z step s4: +files .ai/AGENTS.md, skills/ai-init/templates/.ai/AGENTS.md — Integration test_instruction_budget measured 4148 bytes over the 4096 byte router ceiling. Fit the new dual-layout routing text before regenerating history.
amended 2026-12-21T09:15:51Z step s4: +files skills/project-update/history/blobs/c0d81d489014036b9b7951067df02ec682b4dde15edf25ac296f064b4df9fa09 — Regenerate history for 4045-byte router satisfying the existing ceiling

## Questions

<!-- Written by state.py. Answer with `state.py answer Q1=B`, or fill the [Answer]: lines here and run
     `state.py questions --sync`; the rest of task.md is rewritten from the state, this section is kept. -->

## Q1. Simplify the change before close? Edits stay inside the task's files and its own lines; the suite runs again.
asked: 2026-12-21T10:00:14Z · stage: implementation · by: choice ask
key: simplify
A. Simplify
B. Skip
X. Other — answer as `X: <text>`
[Answer]: B — by ikakarov via prose at 2026-12-21T10:04:04Z

## G1. Approve T-2026-12-21-0908-wp6a-consolidate-project for implementation? (gate: human_approval)
asked: 2026-12-21T10:04:04Z · stage: human_approval
A. Approve
B. Reject — answer as `B: <reason>`
X. Other — answer as `X: <text>`
[Answer]: A — by ikakarov via terminal at 2026-12-21T10:04:48Z

## Verify

| n | scope | exit | tree | log | expected_fail |
|---|---|---|---|---|---|
| 1 | suite | 1 | 74dd512b5 | .ai/state/logs/T-2026-12-21-0908-wp6a-consolidate-project/suite-1.log | no |
| 2 | suite | 1 | - | .ai/state/logs/T-2026-12-21-0908-wp6a-consolidate-project/suite-2.log | no |
| 3 | e2e | 0 | 21afbdb57 | .ai/state/logs/T-2026-12-21-0908-wp6a-consolidate-project/e2e-3.log | no |
| 4 | suite | 1 | 21afbdb57 | .ai/state/logs/T-2026-12-21-0908-wp6a-consolidate-project/suite-4.log | no |
| 5 | suite | 0 | 21afbdb57 | .ai/state/logs/T-2026-12-21-0908-wp6a-consolidate-project/suite-5.log | no |
| 6 | e2e | 0 | 21afbdb57 | .ai/state/logs/T-2026-12-21-0908-wp6a-consolidate-project/e2e-6.log | no |
| 7 | suite | 0 | 1f37c587e | .ai/state/logs/T-2026-12-21-0908-wp6a-consolidate-project/suite-7.log | no |
| 8 | e2e | 0 | 1f37c587e | .ai/state/logs/T-2026-12-21-0908-wp6a-consolidate-project/e2e-8.log | no |

suite passing · e2e passing · suite runs 5

## Review

### Pass 1 — STRONG, pass_with_findings

```
## FINDINGS

- [HIGH] H1 A concurrent save can be overwritten without a backup or confirmation (`skills/rr-setup/setup.py:896-901`)  in_scope: yes  
  confidence: 96  
  why it matters: The code checks the target, then writes and fsyncs a temporary file before `os.replace` at line 766. If an editor saves a new or changed target during that interval, the replacement destroys bytes absent from the backup. The subsequent verification sees the expected output and reports success, contrary to P9.  
  suggested direction: Protect publication against a newly created target and revalidate the existing target immediately before replacement, with a deterministic test simulating a save during temporary-file preparation.

- [HIGH] H2 Overlapping applies can leave an unrecoverable pending backup (`skills/rr-setup/setup.py:928-940`)  in_scope: yes  
  confidence: 96  
  why it matters: Two applies can both see no pending backup and plan the same sources. If the second pauses before publication until the first finishes, it then publishes `backing_up` and fails to copy the now-unlinked sources. `--resume` repeatedly fails on those same missing files and ordinary runs refuse `PARTIAL_CONSOLIDATION`.  
  suggested direction: Serialize migration writers across validation, pending-backup discovery, publication and completion, and test that a second writer observes the completed layout.

- [MEDIUM] M1 A dry run creates SQLite sidecars in an idle db-local project (`skills/rr-setup/setup.py:734`)  in_scope: yes  
  confidence: 100  
  why it matters: The parent session reproduced new `-wal` and `-shm` files after previewing a cleanly closed store. `hook-read` opens SQLite in read-only mode but still allows sidecar creation outside the migration directories, violating R20.  
  suggested direction: Use a read path that preserves the on-disk snapshot and still sees any committed WAL state, and test preview against an existing cleanly closed db-local store.

- [MEDIUM] M2 Resume reports success on an untouched legacy layout (`skills/rr-setup/setup.py:933-934`)  in_scope: yes  
  confidence: 100  
  why it matters: If interrupted during `.starting-*` creation before `staging.rename`, no manifest is published. `--resume` then prints `already consolidated; nothing to do` even though both targets are missing and legacy sources remain. The same false success occurs after legacy files are restored without a pending manifest.  
  suggested direction: Reserve the completed message for layouts without legacy sources and direct users with legacy files and no pending manifest to preview or apply.

## VERDICT

verdict: pass_with_findings  
scope_assessment: The changes stayed within the amended task paths. The scaffold adjustment preserves the legacy layout before update runs. The first suite log shows scratch Git repository failures and installer terminal timeouts. The reported Node `spawnSync` failure on HEAD cannot be verified from the diff or that log alone.
```

closed by a green run: H1, H2

## Changes

| File | Change | New/Edit/Delete |
|---|---|---|
| .ai/AGENTS.md | +3 −4 | Edit |
| CHANGELOG.md | +2 −0 | Edit |
| docs/installation.md | +8 −0 | Edit |
| docs/project-update.md | +29 −0 | Edit |
| skills/ai-init/templates/.ai/AGENTS.md | +3 −4 | Edit |
| skills/ai-init/templates/.ai/project/architecture.md | +0 −40 | Delete |
| skills/ai-init/templates/.ai/project/business-rules.md | +0 −21 | Delete |
| skills/ai-init/templates/.ai/project/context.md | +35 −0 | New |
| skills/ai-init/templates/.ai/project/dependencies.md | +0 −27 | Delete |
| skills/ai-init/templates/.ai/project/glossary.md | +0 −8 | Delete |
| skills/ai-init/templates/.ai/project/integrations.md | +0 −20 | Delete |
| skills/ai-init/templates/.ai/project/legacy.md | +0 −28 | Delete |
| skills/ai-init/templates/.ai/project/modules.md | +0 −18 | Delete |
| skills/ai-init/templates/.ai/project/overview.md | +0 −27 | Delete |
| skills/ai-init/templates/.ai/project/rules.md | +15 −0 | New |
| skills/project-update/history/blobs/78d4da80dbca737c00cf5ca8f8839ae4c35efb23ddbb66b670eacc69d19652b8 | +15 −0 | New |
| skills/project-update/history/blobs/c0d81d489014036b9b7951067df02ec682b4dde15edf25ac296f064b4df9fa09 | +66 −0 | New |
| skills/project-update/history/blobs/fbfa7bc47539a865997fa448f2964e49377c64f7179fcda4ea3914e7fc490048 | +35 −0 | New |
| skills/project-update/history/index.json | +8 −1 | Edit |
| skills/project-update/rr_update/build.py | +2 −1 | Edit |
| skills/project-update/rr_update/hints.py | +9 −1 | Edit |
| skills/project-update/rr_update/paths.py | +4 −1 | Edit |
| skills/rr-setup/SKILL.md | +22 −22 | Edit |
| skills/rr-setup/scaffold_ai.py | +5 −0 | Edit |
| skills/rr-setup/setup.py | +346 −18 | Edit |
| tests/fixtures/regenerate/fresh/.ai/project/context.md | +2 −0 | New |
| tests/fixtures/regenerate/fresh/.ai/project/overview.md | +0 −2 | Delete |
| tests/fixtures/update/goldens/apply.txt | +13 −13 | Edit |
| tests/fixtures/update/goldens/errors.txt | +6 −18 | Edit |
| tests/fixtures/update/goldens/plan.txt | +4 −1 | Edit |
| tests/fixtures/update/partition.json | +30 −2 | Edit |
| tests/test_regenerate.py | +20 −0 | Edit |
| tests/test_scaffold_differential.py | +1 −1 | Edit |
| tests/test_scaffold_idempotency.py | +21 −3 | Edit |
| tests/test_setup.py | +282 −6 | Edit |
| tests/test_skills_surface.py | +9 −6 | Edit |

+995 −293 lines, 36 files

## Verdict

close: closed
facts: (a) green — suite green on 1f37c587e (run 7) · (b) green — 36 changed files, all in the task's files
gate: requested G1 at 2026-12-21T10:04:04Z; approved by ikakarov at 2026-12-21T10:04:48Z via terminal
confirm: none
handoffs: 10 · suite runs: 5 · review passes: 1
