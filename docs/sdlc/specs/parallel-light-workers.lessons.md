# Lessons of the task `parallel-light-workers`

Where problems appeared and where none did, one row per step, written as the
work goes — so the base workflow can be improved afterwards. "none" is a finding.
No secrets, tokens or personal data in error text.

Task: `T-2026-12-03-1452-wp0-spike-findings-and` · mode: guarded · branch: `refactor/plw-wp0-wp1` · started: 2026-12-03

| step | files | agent / model | first try green | problems (error text, at most two lines) | what fixed it | review findings | tokens | what the base behaviour should change |
|---|---|---|---|---|---|---|---|---|
| wp0 | docs/plan-mode-spike.md, spec, plan, questions | session | yes | none | none | – | – | none |
| wp1 | ai/workers.md, rr-build-all, shared-set pins | session | no | `paths: SHARED_SET has another value than update.py's` | new value_hash in partition.json | – | – | the plan row did not list the tests that pin the moved text, nor the history blob the builder drops |

**Totals, ranked by cost:** review ~49k subagent tokens; both steps ran in the session, no implementers. Suite runs 1 of 12 (green), e2e green, review passes 1 of 5.

Task: `T-2026-12-03-1744-plw-wp3-wp6` · mode: full, batch · started: 2026-12-03

| step | files | agent / model | first try green | problems (error text, at most two lines) | what fixed it | review findings | tokens | what the base behaviour should change |
|---|---|---|---|---|---|---|---|---|
| s1 cap | policy.py, steps.py | implementer / BALANCED | yes | none | none | – | – | the shared partition.json serializes every rr_state step of a wave |
| s2 choices | choices.py, questions*.py, start.py | implementer / BALANCED | yes | none | none | – | – | `state-partition.py --write` does not add a new module's entry; it was set by hand |
| s3 plan-doc | start.py, task.py, cli.py | implementer / BALANCED | yes | none | none | – | – | none |
| s4 setup | setup.py, dialog_cmd.py | implementer / BALANCED | yes | none | none | – | – | none |
| s5 build, ship texts | workers.md, simplifier.md, rr-build*, rr-ship | implementer / BALANCED | yes | none | none | – | – | none |
| s6 spec, plan texts | rr-spec, rr-plan, using-riskrails | implementer / BALANCED | yes | none | none | – | – | none |
| s7 routing, setup, docs | routing.md, stub.md, rr-setup, docs | implementer / BALANCED | no | `rr-setup/SKILL.md 317 lines against a limit of 300` | the text was compressed | – | – | a brief names the line cap of every file it extends |
| s8 history, changelog | history, paths.py, goldens | session | no | `paths: SHARED_SET has another value than update.py's` | the hash is of the ast value, not the runtime set | – | – | a new file in ai/ needs a checklist: SHARED_SET, its hash, the install golden, the count in test_shared_tree |
| fixes 1 | start.py, task.py, choices.py, questions_cmd.py | 2 fixers / BALANCED | no | a timed guard test: `median 25.8 ms … budget 25 ms` under load 16 | one more run | B1, H1-H3 and M3 fixed; 9 MEDIUM and LOW recorded as risks | – | a plan for side-by-side steps names what `after` means outside batch |

**Totals, ranked by cost (subagent tokens):** choices 265k · review 195k · setup 162k · cap 103k · fixers 175k · texts 226k · plan-doc 77k. Plus the second review, 160k. Suite runs 4 of 12, review passes 2 of 5 (blockers_open, pass).

Task: `T-2026-12-03-1938-plw-wp8` · mode: guarded · started: 2026-12-03

| step | files | agent / model | first try green | problems (error text, at most two lines) | what fixed it | review findings | tokens | what the base behaviour should change |
|---|---|---|---|---|---|---|---|---|
| wp8 | codex profiles, codex-models.json | session | yes | none | none | – | – | none |
