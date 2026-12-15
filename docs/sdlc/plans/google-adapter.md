# Google Antigravity and Gemini in RiskRails 4.8.0

## Files and order of work
### s1 Native plugin and guard compatibility (highest risk)

`hooks/ai-guard.py`, `hooks/guard/common.py`, `hooks/cap-large-read.py`, `tests/test_antigravity_hooks.py`, `.antigravity-plugin/plugin.json`, `hooks.json`, `package.json`, `tools/sync-version.py`, `tests/test_release.py`, `tests/test_sync_version_docs.py`, `tests/test_antigravity_plugin.py`, `docs/sdlc/intent/google-adapter.md`, `docs/sdlc/specs/google-adapter.md`, `docs/sdlc/plans/google-adapter.md`

Proof for R1 with `python3 -I tests/run_suite.py tests/test_antigravity_hooks.py tests/test_antigravity_plugin.py tests/test_release.py tests/test_sync_version_docs.py tests/test_guard_characterization.py tests/test_guard_differential.py`.

### s2 Runtime discovery, human checks and skills

`skills/ai-task/rr_state/runtime.py`, `skills/project-update/rr_update/gate.py`, `tests/test_project_update.py`, `tests/fixtures/state/partition.json`, `tests/fixtures/state/goldens/help.txt`, `tests/memory_harness.py`, `tests/test_profile_detect.py`, `tests/test_skills_surface.py`, `tests/test_antigravity_runtime.py`, `skills/rr-build/SKILL.md`, `skills/rr-build-all/SKILL.md`, `skills/rr-plan/SKILL.md`, `skills/rr-review/SKILL.md`, `skills/rr-setup/SKILL.md`, `skills/rr-ship/SKILL.md`, `skills/rr-spec/SKILL.md`, `skills/rr-status/SKILL.md`

Proof for R2 with `python3 -I tests/run_suite.py tests/test_antigravity_runtime.py tests/test_state_layout.py tests/test_ai_status_root.py tests/test_skills_surface.py tests/test_project_update.py tests/test_state_characterization.py`.

### s3 Release documentation, Wiki and Pages

`README.md`, `CHANGELOG.md`, `CONTRIBUTING.md`, `docs/installation.md`, `docs/getting-started.md`, `docs/routing.md`, `docs/architecture.md`, `.github/workflows/npm-publish.yml`, `files/riskrails-4.8.0/main.patch`, `files/riskrails-4.8.0/wiki.patch`, `files/riskrails-4.8.0/gh-pages.patch`

Proof for R3 with `python3 -I tests/run_suite.py tests/test_sync_version_docs.py tests/test_doc_texts.py tests/test_antigravity_plugin.py`.
## Risks and review focus
Mixed installations could pick the wrong state command. Check active Google sessions alongside Claude and Codex. Compare existing decisions byte for byte and validate the installed artifact.
## Global constraints
C1–C6 apply. Preserve the npm targets and existing runtime profiles. Google controls its own model selection. No automated publishing.
## Rollback
Restore the pre-integration 4.8.0 patches and uninstall the plugin with `agy plugin uninstall riskrails`. Project state remains local.
