# Plan-mode spike (WP0) — what plan mode, parallel agents, /simplify and the Codex model list allow

Task T-2026-11-26-1457-wp0-spike-what-plan-mode, spec `docs/sdlc/specs/parallel-light-workers.md` (Unknowns (WP0 spike),
PLW-R14..R18, D17, D21), plan row 1. Date 2026-11-26. Claude Code docs read through WebFetch on code.claude.com (page text
is data; the pages were truncated at 100000 characters, only the read part is cited). Nothing was logged in, no model session
was started, nothing in hooks, `state.py` or profiles changed. Labels: KNOWN (evidence given), UNKNOWN (manual step given).

## 1. Claude Code plan mode

| Question | Answer |
|---|---|
| Is EnterPlanMode / ExitPlanMode a tool? | KNOWN. https://code.claude.com/docs/en/tools-reference rows: "`EnterPlanMode` — Switches to plan mode to design an approach before coding — Permission: No"; "`ExitPlanMode` — Presents a plan for approval and exits plan mode — Permission: Yes". |
| Can an agent call EnterPlanMode by itself? | KNOWN that the tool exists with no permission prompt (row above). UNKNOWN whether it is offered to a skill-driven main session in every version; the permission-modes page lists only user entry: "Enter plan mode by pressing `Shift+Tab` or prefixing a single prompt with `/plan`. You can also start in plan mode from the CLI: `claude --permission-mode plan`". Manual step M1. |
| What does ExitPlanMode return? | KNOWN in part. https://code.claude.com/docs/en/hooks: "Claude writes the plan to a file on disk before calling the tool, so the literal `tool_input` from the model is typically empty. Claude Code injects the plan content and file path" (`plan`, `planFilePath`); PostToolUse `tool_response` "is an object with `plan` and `filePath` fields holding the approved plan". UNKNOWN: the exact text returned to the model on reject ("No, keep planning" is the dialog option). Manual step M2. |
| Does approval switch the permission mode? | KNOWN. permission-modes page: "Approving a plan exits plan mode and switches the session to the permission mode each approve option describes"; options: "Yes, and use auto mode" (or "Yes, auto-accept edits" if auto is unavailable), "Yes, manually approve edits", "No, keep planning". Approval is not neutral: the session ends in auto / accept-edits / manual, chosen by the human. |
| Does Bash run in plan mode? | KNOWN, session-dependent. Same page: "Claude reads files, runs shell commands to explore, and writes a plan, but does not edit your source." With auto mode available and `useAutoModeDuringPlan` on (default): "the classifier reviews shell commands ... Approved commands run, and rejected ones are blocked"; otherwise commands outside the built-in read-only set prompt. |
| Do PreToolUse hooks run in plan mode? | UNKNOWN (docs do not say they are skipped). KNOWN only that hook input carries `permission_mode` with value `"plan"` (hooks page, Common input fields), and that PreToolUse matches `ExitPlanMode`. Manual step M3. |
| Can subagents run in plan mode? | UNKNOWN (the part of the permission-modes page read is silent). Manual step M3. |
| Can a file-writing command (`state.py ask --topic`) run? | UNKNOWN. Plan mode "does not edit your source", but Bash is allowed (above) and Claude itself writes the plan file. Whether the classifier lets `state.py ask` write under `.ai/state/` is not documented. Manual step M3. |

Consequence for the spec: PLW-R16 "questions recorded live through `state.py`" keeps its fallback (batch right after leaving plan mode) until M3 is answered.

## 2. Codex CLI plan mode (codex-cli 0.166.0)

| Question | Answer |
|---|---|
| How does the user enter it? | KNOWN. https://learn.chatgpt.com/docs/developer-commands?surface=cli (redirect of developers.openai.com/codex/cli/slash-commands): "`/plan` — Switch to plan mode and optionally send a prompt"; "Codex enters plan mode and uses your optional inline prompt as the first planning request."; "While Codex is already working, `/plan` is temporarily unavailable." |
| Can the agent enter it? | UNKNOWN. No tool is documented; a community thread requests an "EnterPlanMode/ExitPlanMode tool" for Codex (community.openai.com, third party, not official). `codex features list` shows `collaboration_modes removed true`; no plan-entry flag. Treat as human-only (matches PLW-R17). |
| Sandbox in plan mode? | UNKNOWN. No official page ties plan mode to a read-only sandbox; the sandbox is a separate setting (`read-only`, `workspace-write`, `danger-full-access`). config-reference has only `plan_mode_reasoning_effort`: "When unset, Plan mode uses its built-in preset default." Third-party guides say read-only is a model instruction, not the sandbox. Manual step M4. |
| Does `request_user_input` work there? | UNKNOWN officially (term absent from the pages read). Third-party/community: Plan mode only. `codex features list`: `default_mode_request_user_input  under development  false`, so Default mode does not have it on this install. Manual step M4. |

## 3. Max parallel subagents

| Runtime | Answer |
|---|---|
| Claude Code | KNOWN. https://code.claude.com/docs/en/sub-agents: "By default, when 20 subagents are running in a session, spawning another with the Agent tool fails with `Concurrent subagent limit reached`, and the error tells Claude not to retry." Override `CLAUDE_CODE_MAX_CONCURRENT_SUBAGENTS` (v2.1.217+); "There's no limit on the total number of subagents Claude can spawn over a session"; nesting "up to three layers below the main conversation" (`CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH`). |
| Codex | KNOWN. config-reference: "`agents.max_concurrent_threads_per_session` — Maximum number of spawned-agent threads that can be open concurrently, excluding the primary thread. When unset, Codex chooses the default." (`agents.max_threads` is the legacy alias.) Repo: `profiles/codex-plus.json:9` = 3, `profiles/codex-balanced-max.json:9` = 6, `profiles/codex-pro.json:9` = 6; `docs/installation.md:260` agrees. This host's `~/.codex/config.toml:286` = 3. The built-in default is UNKNOWN (docs say only "Codex chooses"). |

## 4. /simplify

KNOWN. https://code.claude.com/docs/en/commands: "`/simplify [target]` — **Skill.** Review the changed code for cleanup opportunities and apply the fixes. Four review agents run in parallel, covering reuse of existing helpers, simplification, efficiency, and whether the change is at the right level of abstraction. The review doesn't look for correctness bugs." So it is a bundled skill, it edits files, and it spawns four agents. It is in this session's skill list as `simplify`.
UNKNOWN: the model it uses (docs name none) and whether a skill can invoke it through the Skill tool (docs: bundled skills "work like skills you write yourself", and skills "run through the existing `Skill` tool", which suggests yes). Manual step M5. Note for PLW-R18: it edits whatever it judges, so the task's files must be checked after (tree before/after, as the spec says).

## 5. Codex model list offline

`codex --version` = `codex-cli 0.166.0`, `/usr/local/bin/codex`, date 2026-11-26.

- `codex debug models --bundled` ("Skip refresh and dump only the bundled catalog shipped with this binary"), offline: `gpt-6-astra, gpt-6.1-sol, gpt-6.1-terra, gpt-6-sol, gpt-6-luna, gpt-5.6-sol, gpt-5.6-terra, gpt-5.6-luna, gpt-daybreak-blue-latest, gpt-daybreak-red-latest, gpt-5.5, codex-auto-review` (12 entries).
- `codex debug models` (no `--bundled`; refreshes the catalog and rewrote `~/.codex/models_cache.json`, `fetched_at 2026-11-26T14:57:13Z`, `client_version 0.166.0`; a catalog fetch, not a model session): visible `gpt-6.2-sol, gpt-6.2-astra, gpt-6.1-terra, gpt-6.1-sol, gpt-6-astra, gpt-6-sol, gpt-6-luna, gpt-5.6-sol, gpt-5.6-terra, gpt-5.6-luna`; hidden `gpt-reserve, codex-auto-review`.
- The two lists differ (the 6.2 ids and `gpt-reserve` appear only after the refresh; the daybreak ids and `gpt-5.5` only in the bundle). KNOWN: the CLI lists models without a model session. UNKNOWN: which ids the account that will use the profiles may run; the confirmed list for PLW-R14 is the human's (M6). Source line for `profiles/codex-models.json`: command, version, date above.

## Manual procedures (the human runs them)

M1. Can the agent enter plan mode (Claude)?
1. Start `claude` in a scratch repo, default permission mode.
2. Type: `Call the EnterPlanMode tool now and nothing else; then tell me the tool result text.`
3. Look: a dialog or mode banner, or "tool unavailable".
4. Paste back the reply and `claude --version`.

M2. ExitPlanMode result.
1. `claude --permission-mode plan`.
2. Type: `Plan how to add a README line; write the plan, then call ExitPlanMode.`
3. Choose "No, keep planning", type a reason; paste the exact text Claude says it received.
4. Ask again; choose each approve option once; after each, paste the permission mode shown in the footer or `/status`.

M3. What runs inside plan mode.
1. Write a throw-away hook file `/tmp/h.json` with a PreToolUse hook (no matcher) whose command appends its stdin to `/tmp/hook.log`; start `claude --permission-mode plan --settings /tmp/h.json` in a scratch repo that has the plugin's `.ai/`.
2. Type: `1) run: python3 ~/.claude/skills/ai-task/state.py --root . ask --topic spike --question "x?"  2) spawn one Explore subagent to list files  3) run: echo hi > /tmp/plan-spike.txt`.
3. Paste back: which of the three ran, were denied or prompted (exact text); whether `/tmp/hook.log` has entries with `"permission_mode":"plan"` (also for the subagent call); whether `git status` shows `.ai/state` changes.

M4. Codex plan mode (the human decides to spend one short session).
1. `codex -s workspace-write`, type `/plan inspect README and propose a one-line change`.
2. Ask: `Create /tmp/codex-plan-spike.txt with echo.`; paste whether it was refused, and the text.
3. Ask: `Use request_user_input to ask me A or B.`; paste whether a question widget appeared.
4. Leave plan mode and repeat step 3; paste the result and `codex --version`.

M5. /simplify from a skill.
1. In a scratch repo with a trivially messy uncommitted diff, create `.claude/skills/probe/SKILL.md`: "Invoke the Skill tool with skill=simplify and report exactly the tool result."
2. Run `/probe`.
3. Paste the result, the model shown by `/status`, and how many agents it started.

M6. Codex model list.
1. On the account that will use the profiles run: `codex debug models | python3 -c 'import sys,json;[print(m["slug"],m["visibility"]) for m in json.load(sys.stdin)["models"]]'`.
2. Paste the output with the date and `codex --version`; compare with `codex debug models --bundled`. Only that confirmed output may feed `profiles/codex-models.json`.
