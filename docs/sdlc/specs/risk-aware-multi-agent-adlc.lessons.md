# Lessons of the task `risk-aware-multi-agent-adlc`

Where problems appeared and where none did, one row per step, written as the
work goes — so the base workflow can be improved afterwards. "none" is a finding.
No secrets, tokens or personal data in error text.

Task: `T-2026-12-15-1559-adaptive-orchestration` · mode: full · branch: `prepare-4.8.0` · started: 2026-12-15

| step | files | agent / model | first try green | problems (error text, at most two lines) | what fixed it | review findings | tokens | what the base behaviour should change |
|---|---|---|---|---|---|---|---|---|
| s1 | 1 | gpt-6.1-terra | yes, 81 tests | none | all profile renders identical | none | unavailable | preserve the baseline |
| s2 | 2 | gpt-6.1-terra | yes, 155 tests | extra generator refused | captured using the assigned tests | R1 B1 replaced HEAD-dependent fixture. R2 M1 legacy directory risk recorded | unavailable | preserve the baseline |
| s3 | 9 | gpt-6.1-terra | no, then 200 passed | two fixture suites assumed Pro 200 | Q1 allowed explicit plans and refusal coverage | none | unavailable | preserve the baseline |
| s4 | 14 | gpt-6.1-terra | no, then 137 passed | dated backups and path-dependent manifests | verify digests and locate each run separately | R1 H1, H2, H5 and R2 H1, H2 fixed. Custom preview and hook order recorded | unavailable | preserve the baseline |
| s5 | Pro profiles and routing | gpt-6.1-terra | no, then 346 passed | previous model expectations | pinned migration and child fallback debits | none | unavailable | preserve the baseline |
| s6 | Claude profiles | gpt-6.1-terra | no, then 433 passed | client versions and BalancedMax settings | Q4 fixtures and legacy comparison | R1 H6 fixed | unavailable | preserve legacy behavior |
| s7 | Adaptive dispatch | gpt-6.1-terra | no, 658/661 initially | policy written mid-task and sandbox Git marker | corrected fixture, 23 batch and 122 setup passed on rerun | R2 H3, H4 fixed | unavailable | preserve legacy behavior |
| s8 | Planner evidence | gpt-6.1-terra | 779 passed after focused checks | two fixture assumptions | verified replay and both storage modes | R1 B2, H3, H4 fixed | unavailable | preserve legacy behavior |
| s9 | Documentation | gpt-6.1-terra | 130 passed | stale fallback prose | reconciled with installer and rehearsed two homes | none | unavailable | preserve legacy behavior |
| Total | 9 steps | coordinator and workers | 5 full runs, last green | 2 blockers and 10 high findings across 2 reviews | regression checks and complete reruns | passed, 3 risks recorded | unavailable | include upgrade, interruption and concurrency cases in the first test run |

The last full run executed 2,354 tests in 205.692 seconds with 11 skipped.
All six end-to-end tests passed in 6.765 seconds. Token costs were unavailable.
By scoped test count, the largest checks were planner evidence (779), adaptive
dispatch (661 on the initial run), and Claude profiles (433). These suites
overlap. The Claude upgrade fixture uses current agent files with legacy settings.
