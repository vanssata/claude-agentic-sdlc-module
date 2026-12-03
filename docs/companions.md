# Companion plugins

Plugins that work beside riskrails, and those that do not. `/rr-setup` (its `survey`) prints the
list found on this machine for Claude Code and Codex, conflicts first. It writes nothing; a
settings file or `config.toml` that is missing or broken is reported as unknown.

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

Project signals: UI files (Twig templates, `assets/`, react, vue or next in `package.json`)
recommend `frontend-design`; `claude-agent-sdk` or `@anthropic-ai/claude-agent-sdk` in the
dependencies recommends the agent-sdk-dev checklist.

## claude-security

Set `CLAUDE_SECURITY_SCAN_TIP=off` so its tip does not interrupt a task. A low-effort scan is not
evidence: 0 files read or low effort means "not measured", never "no findings".

## Codex

Codex loads the skills and MCP servers of a Claude plugin, not its agents or slash commands. Add
one with `codex plugin add <name>@claude-plugins-official`. Detection reads the
`[plugins."<name>@<marketplace>"]` tables in `$CODEX_HOME/config.toml` (default `~/.codex`).

## Not companions

- `code-review` and `feature-dev`: parallel reviewers with their own approval flow.
- `code-simplifier`: a refactor mixed into a feature, against constitution C3.
- `code-modernization`: a separate checkout, see the table.
- `agent-sdk-dev`: reference text only; its checklist is recommended when the Agent SDK is a
  dependency.
