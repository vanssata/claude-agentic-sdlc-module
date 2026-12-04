# Contributing to RiskRails

Thanks for helping. This plugin decides what agents may do on other people's
machines and in their repositories, so a change is judged first by whether it
keeps that promise: **it should be harder for an agent to damage a project than
to make a small, well-defined change safely.**

## Before you start

- For anything bigger than a typo, open an issue first and say what you want to
  change and why. A guard rule, a weight axis or a model route that changes
  behaviour is easier to agree on before the code exists.
- Security problems do not go in a public issue. See [SECURITY.md](SECURITY.md).

## Setup

You need `git`, Node 18 or newer and Python 3.11 or newer (the scripts import
`tomllib`; CI runs 3.11 to 3.13). The guards emulate the part of `jq` they
once called and need no external tool; CI still checks that `bash`, `jq`,
`patch` and `diff` exist, because the update suites and one fixture use them.

```bash
git clone https://github.com/vanssata/claude-agentic-sdlc-module.git
cd claude-agentic-sdlc-module
node bin/riskrails.js --dry-run     # shows what an install would write, writes nothing
```

Install into your own runtime only when you want to try a change by hand
(`node bin/riskrails.js`), and restart the runtime afterwards.

This repository runs its own pipeline: read `.ai/AGENTS.md`, and run a change
through `/rr-build <request>` — it weighs the change, arms the scope guard and
runs the verification. `CLAUDE.md` holds the lessons earlier reviews taught.

## Tests

Locally, run the parallel runner: one process per test file, the same test ids
as `unittest discover`, the same `Ran N tests` / `OK` tail, exit 1 on anything
red, the wall-clock tests named by `--serial` run alone after the rest. CI runs
the same runner, plus the end-to-end suite, on every release (`npm-publish.yml`); a
pull request runs a smoke subset (`tests.yml`), the full suite runs nightly and
on demand:

```bash
python3 -I tests/run_suite.py --serial test_guard_characterization.TestTimed --serial test_dialog_gate.TestGateFastPath --serial test_statusline_task.TestStatuslineTask.test_cost_with_100_decisions --serial test_rr_store.TestTimed --serial test_ai_path_guard.TestAiPathGuard.test_11_a_padded_line_cannot_outrun_the_hook_timeout --serial test_ai_path_guard.TestAiPathGuard.test_22c_the_store_patterns_are_timed
python3 -I -m unittest discover -s tests -p 'test_*.py'
AI_E2E=1 python3 -I -m unittest discover -s tests -p test_end_to_end.py
pylint $(git ls-files '*.py')
```

The first line is `verify_command` in `.ai/policies/verification.md`, which
`state.py verify --scope all` runs. pylint comes from the distribution package
(`python3-pylint` on Debian and Ubuntu); `pylint` on `PATH` is what
`lint_command` calls.

Renaming or moving a test named by `--serial` means changing every copy of
that command: `.ai/policies/verification.md`, both workflows, `README.md` and
this file. An id that matches no test stops `run_suite.py` with exit 2
(`matches no test`), and `tests/test_release.py` pins the workflow copies.

**In a cloud session** (Claude Code on the web, a CI runner, any slow or shared
machine) two things differ from the development machine:

- The timing budgets in `TestTimed`, `TestGateFastPath` and
  `test_cost_with_100_decisions` are measured there,
  so a slower container fails them with no regression in the code. Scale them
  the way CI does:

  ```bash
  AI_TIMED_FACTOR=3 python3 -I tests/run_suite.py --serial test_guard_characterization.TestTimed --serial test_dialog_gate.TestGateFastPath --serial test_statusline_task.TestStatuslineTask.test_cost_with_100_decisions --serial test_rr_store.TestTimed --serial test_ai_path_guard.TestAiPathGuard.test_11_a_padded_line_cannot_outrun_the_hook_timeout --serial test_ai_path_guard.TestAiPathGuard.test_22c_the_store_patterns_are_timed
  ```

- A cloud session clones shallow, and `test_project_update.py` runs
  `git archive` on an old commit. Fetch the history once before the suite:
  `git fetch --unshallow origin`.

Run the suite to the end and fix every failure before you push.

- **The project updater** is the package `skills/project-update/rr_update/`
  (layers 0 to 6) behind the entry `skills/project-update/update.py`; the map is
  in [docs/architecture.md](docs/architecture.md). A change goes in the module
  that owns the function. `tests/test_update_layout.py` checks the layout and
  `tests/test_update_characterization.py` the output, against the goldens in
  `tests/fixtures/update/goldens/` (re-recorded only with `UPDATE_GOLDENS=1`).
- **The packages-mode memory** is the ten modules `skills/ai-task/memory_*.py`
  (io, config, packages, verify, hook, risks, cleanup, migrate, export,
  status; layers 0 to 5, imports only downward) behind the validator entry
  `skills/ai-task/memory_sync.py`, which the pre-push shim runs by path and so
  stays where it is; the map is in [docs/architecture.md](docs/architecture.md).
  A change goes in the module that owns the function.
  `tests/fixtures/memory/partition.json` is the authority;
  `tests/test_memory_layout.py` checks it and the import graph, and
  `tests/test_memory_sync_characterization.py` the output against the golden in
  `tests/fixtures/memory/goldens/sync/`. Run them with `python3 -I
  tests/run_suite.py tests/test_memory_*.py`; after a change meant to move the
  behaviour, `UPDATE_GOLDENS=1` re-records the golden.
- **The runtime gate** is the entry `hooks/runtime-gate.py` and eight modules
  `hooks/guard/runtime_*.py` (layers 0 to 4); the map is in
  [docs/architecture.md](docs/architecture.md). A change goes in the module that
  owns the function. `tests/test_runtime_gate_layout.py` checks the layers and
  `tests/test_runtime_gate_characterization.py` pins the output.
- **The path guard** is the entry `hooks/guard/paths.py` (`PathGuard` and
  `check`) and eight sibling modules `hooks/guard/paths_*.py` (layers 0 to 2);
  the map is in [docs/architecture.md](docs/architecture.md). A change goes in
  the module that owns the function. `tests/fixtures/guard/partition.json` is
  the authority and `tests/test_guard_layout.py` checks it. A move between the
  modules is proved by the golden plus that suite, with `partition.json` changed
  to the new home. `python3 -I tests/test_guard_layout.py --moved-from <rev>`
  compares the modules with the single-file `paths.py` of `<rev>`: it proved the
  WP5 split and works only against a revision from before it.
- **The state machine** is the package `skills/ai-task/rr_state/` (layers 0 to 9,
  imports only downward) behind the entry `skills/ai-task/state.py`, a shim; the
  map is in [docs/architecture.md](docs/architecture.md). A change goes in the
  module that owns the function, not in the entry. One suite runs alone, for
  example `python3 -I tests/run_suite.py tests/test_state_layout.py` (module
  size, classes, import direction, hook isolation).
  `tests/test_state_characterization.py` compares what the entry prints,
  returns and leaves on disk with the goldens in `tests/fixtures/state/goldens/`;
  a refactoring leaves them untouched, and only a change meant to move a
  recorded field re-records them with `UPDATE_GOLDENS=1 python3 -I
  tests/run_suite.py tests/test_state_characterization.py`.
  `python3 tools/state-partition.py` checks
  `tests/fixtures/state/partition.json` (every name in one module, no cycle, no
  upward edge, core functions free of I/O); after you move a name, `--write`
  recomputes its derived fields.
- A new suite is a `tests/test_*.py` file; discovery picks it up. A suite that
  reads repository documents is added to `doc_tests` in `testing.md`.
- No test may read or write the real `~/.claude` or `~/.codex`. Build a scratch
  directory and point the code at it, the way the existing suites do
  (`tests/install_harness.py`, `tests/guard_harness.py`).
- **A guard change is proved by the golden.** `tests/test_guard_characterization.py`
  compares the guard against 1 341 recorded decisions byte for byte. A change
  that moves no decision leaves the golden untouched; a deliberate rule change
  re-records it with `tools/golden-diff.py --record` and the diff is read
  record by record in the pull request. New rules come with fixtures under
  `tests/fixtures/*-guard/` that show the rule catching what it should and
  letting ordinary work through. `hooks/CLAUDE.md` says how the change is
  weighed.
- A bugfix shows its test failing first (`state.py verify --scope step --files
  <test> --expect fail`), then passing.
- Never loosen an existing assertion to make a change pass. If the old
  behaviour was wrong, say so in the pull request.

## Making a change

- Keep one pull request to one concern. A refactoring and a behaviour change go
  in separate pull requests.
- Both runtimes share one `.ai/` tree. A change to the pipeline, the state file
  or a hook must keep working under Claude Code **and** Codex; the end-to-end
  suite drives one task through both.
- If you accept a risk instead of fixing it, record it with `state.py memory
  risk add` and, when it concerns a user, add it to
  [docs/known-risks.md](docs/known-risks.md) in the same shape as the other
  entries (risk, why it stays, limits, what to do, source).
- A shared policy, agent contract, workflow or template lives once, in `ai/`;
  the installer puts it at `<home>/riskrails/ai/` and projects read it from
  there. A project-owned one lives in `skills/ai-init/templates/.ai/`. Moving a
  file from one side to the other is a migration under
  `skills/project-update/migrations/`, never a plain move. After changing a
  project-owned template, run `tools/build-template-history.py` and commit the
  result; shared files keep only their hashes there. After editing a
  `weight.json` template, run `state.py --root skills/ai-init/templates weight
  --mirror`.
- The instruction block has one source, `instructions/stub.md`; the rendered
  templates are build artefacts and `render_instructions.py build --check`
  fails on drift. Shared prompts name tiers, never models.
- Update the documentation in `docs/` that describes what you changed.

## Commits and pull requests

- Commit subjects follow the style in `git log`: the task id and what it did,
  or `feat:`, `fix:`, `docs:`, `test:`, `chore:` with an optional scope.
- Describe what changed, why, and how you verified it: the commands you ran
  and their result.
- Every change lands on `main` through a reviewed pull request. No agent
  commits, pushes or merges; the pipeline ends at `/rr-ship`.

## Releases

A release is one pull request to `main`:

- `python3 tools/sync-version.py X.Y.Z` sets the five version keys in
  `package.json`, `.claude-plugin/plugin.json`,
  `.claude-plugin/marketplace.json` and `.codex-plugin/plugin.json`, and (for
  a version with no prerelease part) the `npx riskrails@`, `badge/version-` and
  `releases/tag/v` forms of the old version in `README.md`,
  `docs/installation.md` and `docs/getting-started.md`; `--check` compares them;
- a `## [X.Y.Z] — <date>` section in `CHANGELOG.md`, and its compare link;
- the badge, the version line and the `npx riskrails@X.Y.Z` lines in the
  README, `docs/installation.md` and `docs/getting-started.md`, and the version
  named in `docs/known-risks.md`.

Merging it releases: `.github/workflows/npm-publish.yml` runs on a
`package.json` change on `main`, runs the gates (`sync-version.py --check
--tag`, the CHANGELOG section through `tools/changelog-section.py`, the full
suite), then tags `vX.Y.Z`, publishes to npm with provenance and creates the
GitHub Release with that section as its notes. A missing or empty section stops
it. Pushing a tag `vX.Y.Z` by hand still works; after a red verify, merge the
fix and tag the fix commit by hand (the workflow's header says how). `npm
publish` from a developer machine is refused by the git guard on purpose, and
no agent merges the release PR.

## License

By contributing you agree that your contribution is licensed under the
[MIT License](LICENSE).
