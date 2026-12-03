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
