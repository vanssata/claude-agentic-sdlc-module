# Hook crash audit (R18, step s9)

Report only: no hook, registration or test is changed here. Fixes are for a later task (E3).
Source of the lesson: the official security-guidance plugin's launcher exited 2 when its launcher failed (python missing). Claude Code reads exit 2 as "blocked", so the agent retried forever. Our requirement: a hook crash never emits the blocked signal by accident.

Labels: KNOWN FACT = read in this repository's code or run here with fake input (scratch dir under `/tmp/claude-1000/.../scratchpad/s9/`, never the real home). INFERENCE = said from what. UNKNOWN = what would answer it.

## 1. What the runtimes do with an exit code

| Exit | Claude Code | Codex |
|---|---|---|
| 0, no output | allow | allow |
| 0, deny JSON on stdout | the tool is refused with the reason (our designed deny) | same shape for PreToolUse |
| 2 | blocking: PreToolUse refuses the call, Stop refuses the stop, UserPromptSubmit drops the prompt; stderr goes to the agent | blocking for PreToolUse and Stop |
| anything else (1, 126, 127, a kill on timeout) | non-blocking error: the hook is reported, the run goes on | non-blocking, hook reported as failed |

INFERENCE for the whole table: from the public hooks documentation of both runtimes as recalled by the auditor; nothing in this repository states it. UNKNOWN, to confirm before E3: the current Claude Code and Codex hooks reference pages, and in particular (a) whether Setup and SessionStart treat exit 2 as blocking, (b) whether Codex expands `${CLAUDE_PLUGIN_ROOT}` in a plugin's hooks file (`hooks/codex-hooks.json` uses it, as does `hooks/hooks.json`). The repository's own comment agrees with the table for exit 0 and deny JSON: `hooks/ai-guard.py:3-4` ("exits 0 silently (allow) or prints the deny object and exits 0, the contract of every guard").

## 2. Inventory

Registrations (KNOWN FACT): Claude plugin route `hooks/hooks.json` (referenced by `.claude-plugin/plugin.json:20`); Codex plugin route `hooks/codex-hooks.json` (`.codex-plugin/plugin.json:20`); Codex installer merge `codex/hooks.json` (`$HOME/.codex/hooks/...`); Claude installer route `settings.common.json` and `settings.gate.json` (`$HOME/.claude/hooks/...`; `settings.common.json:33,106` and `settings.gate.json:10`). `hooks/memory-pre-push.py` is a git hook, not a runtime hook (`hooks/memory-pre-push.py:11-12`).

| Hook | Events (Claude / Codex) | Launcher line | Interpreter reached by |
|---|---|---|---|
| `ai-guard.py` | PreToolUse `*` (hooks.json:21, 15 s) / PreToolUse `.*` (codex-hooks.json:10) | `python3 -I -S "<root>/hooks/ai-guard.py"` | `python3` on PATH, script path as an argument |
| `dialog-gate.py` | Stop (hooks.json:149) and PostToolUse AskUserQuestion (hooks.json:105) / Stop and PostToolUse `request_user_input` (codex-hooks.json:45,118) | `python3 -I -S "<root>/hooks/dialog-gate.py"` | same |
| `cap-large-read.py` | PreToolUse Read (hooks.json:10, 5 s) / not registered for Codex (`hooks/cap-large-read.py:14-18`) | `"<root>/hooks/cap-large-read.py"` | shebang `#!/usr/bin/env python3` (line 1), exec bit 100755 |
| `runtime-gate.py` | PreToolUse and PostToolUse Agent, SubagentStart, SubagentStop (hooks.json:32,116,127,138); StopFailure by `npx` on a Fable install (hooks.json:2) / same events (codex-hooks.json:21,34,57,69) | direct exec | shebang |
| `context-guard.py` | UserPromptSubmit, PreCompact, SessionStart, Notification (hooks.json:57,68,81,93) / three of those (codex-hooks.json:81,93,106) | direct exec | shebang |
| `project-scaffold.sh` -> `project-scaffold.py` | Setup `init` (hooks.json:45) / none | direct exec of a bash shim, which `exec python3 -I` (`hooks/project-scaffold.sh:14`) | bash, then `python3` |
| `update_notice.py` | not a hook; imported by `context-guard.py:758` | - | - |

Verification: `git ls-files -s hooks/` shows 100755 for every launcher that is run directly and 100644 for `project-scaffold.py` and `update_notice.py`, which are only run through `python3` or imported (KNOWN FACT, run here).

## 3. Per hook: the four crash cases

Case letters: (a) interpreter missing, (b) uncaught exception, (c) unreadable or corrupt state or config, (d) timeout.

### 3.1 Launchers of the form `python3 -I -S "<path>"` (ai-guard, dialog-gate)

- (a) `python3` not on PATH: the shell prints "not found" and exits 127. Non-blocking on both runtimes. INFERENCE from the table in section 1; the shell behaviour is standard. The direct-exec twin was run here: `env PATH=/nonexistent /usr/bin/env python3 x` exits 127.
- **(a2) the script file missing or the root variable empty: `python3` exits 2 ("can't open file ... [Errno 2]"). KNOWN FACT, run here:** `python3 -I -S /nonexistent/hooks/ai-guard.py` printed that message and exit code 2; `CLAUDE_PLUGIN_ROOT= sh -c 'python3 -I -S "${CLAUDE_PLUGIN_ROOT}/hooks/ai-guard.py"'` tried `/hooks/ai-guard.py` and exited 2. This is the security-guidance bug in our own registrations: on `ai-guard.py` (PreToolUse `*`, hooks.json:21) it blocks every tool call, including the ones the agent would use to repair it; on `dialog-gate.py` (Stop, hooks.json:149) it refuses every stop, which loops. The runtime feeds stderr ("can't open file") to the agent, so it retries. Triggers (INFERENCE): a plugin update that replaces the versioned cache directory under a running session; an uninstall that leaves a settings entry (`bin/uninstall.js` removes files, the entries in a project or user settings file are separate); a Codex run where `${CLAUDE_PLUGIN_ROOT}` is not set (UNKNOWN, see section 1); a half install in which `$HOME/.codex/hooks/ai-guard.py` was moved to `backups/` (`bin/riskrails.js:1100-1105` retires files into backups).
- (b) uncaught exception: `ai-guard.py` wraps everything in `except Exception` and returns 0 (`hooks/ai-guard.py:79-89`; docstring `:16-21`, "Fail-open"). `dialog-gate.py` does the same (`hooks/dialog-gate.py:88-103`). Exit 0, no output = allow. A `BaseException` (KeyboardInterrupt, SystemExit from a library) is not caught; no `sys.exit` exists under `hooks/guard/` (grep, KNOWN FACT), so only a signal reaches it. A syntax error from a too-old `python3` is a traceback, exit 1, non-blocking (INFERENCE: Python exits 1 on a SyntaxError in the main script).
- (c) corrupt state or config: for `ai-guard.py` the readers fail open (`hooks/guard/dialog.py:18-19`, `dialog_policy` `:103-111`, `read_decisions` `:262-271`, `read_ledger` `:433-448`). Designed fail-closed exceptions, intended and carrying reason text: the git consent rule denies when the switch state is "closed" or no live pick matches (`hooks/guard/git.py:271-288`, reasons start "CONSENT_REQUIRED"), and an exception while reading the ledger inside that rule ends in the same deny (`git.py:286-288`). These emit exit 0 plus deny JSON with a reason; they are not accidental. For `dialog-gate.py`: corrupt `session.json` gives `prompt_count` None (`dialog-gate.py:34-40`); a corrupt `decision.json` reads as "nothing open" (`dialog.py:262-271`); an unwritable ledger raises inside `on_stop` and is caught (`dialog-gate.py:101-103`), so no block. Not run here against a corrupt `.ai/policies/dialog.json`: the project's own guard refuses writes there from an agent session, and the scratch scope did not allow the file. UNKNOWN, answered by a fixture in E3.
- (d) timeout (15 s for ai-guard, 5 s for dialog-gate): the runtime kills the process. The deny JSON is written only at the end (`ai-guard.py:84-87`), so a kill means no output, which reads as allow, non-blocking. So a hang is fail-open even for a check that would have denied. Bounded work: the consent lock waits at most `2 * LOCK_STALE_S` = 4 s (`dialog.py:32,389,399`), inside both limits. A command over `LONG_CMD` is refused before any pattern runs (`paths_bash.py:33,49`) for the reason of bounding time.

Stop loop analysis for `dialog-gate.py` (the one hook that can return the block signal on purpose): it blocks at most `stop_blocks_max` times per decision per turn, with `STOP_BLOCKS_MAX = 2` (`dialog.py:31`, `dialog.py:117-118`), then returns a `systemMessage` (`dialog-gate.py:63-70`). The count comes from the ledger (`dialog-gate.py:61-62`); when `session.json` has no `prompt_count`, `stop_hook_active` is the breaker (`:59-60`). KNOWN FACT: by design the intentional block is bounded. INFERENCE (low): if the ledger line is written but read back as zero (a torn line is skipped, `dialog.py:433-436` says so) the count stays 0 and the bound is lost; the write path refuses a torn line whole (`dialog.py:409-421`), which makes this unlikely.

### 3.2 `cap-large-read.py` (PreToolUse Read, direct exec)

- (a) 127 from `env` ("'python3': No such file or directory"), run here: non-blocking.
- (b) KNOWN FACT, run here: a payload that is a JSON list (`echo '[]'`) raises `AttributeError` at `:63` (traceback, exit 1); `"file_path": 5` raises `TypeError` in `os.path.splitext` (`:88`), exit 1. Exit 1 is non-blocking, so a crash lets the Read through and prints a traceback to the user. Not blocking, but noisy and not the documented "fail open" (`:51-52` catches only the JSON parse). Also `limit` not an int is allowed (`:68-72`). Run here: `"limit":"x"` exits 0.
- (c) unreadable file: `OSError` is caught and allowed (`:92-95`); run on `/dev/zero`: see (d).
- (d) KNOWN FACT, run here: `file_path` `/dev/zero` (no limit) makes the line count at `:92-93` read forever; the run was cut by `timeout 3` (exit 124). The runtime's 5 s timeout kills it: non-blocking, the Read goes ahead, so the cap does not hold on a device or a FIFO. Low risk (a real Read of a device is rare).

### 3.3 `runtime-gate.py` (direct exec; Agent PreToolUse/PostToolUse, SubagentStart/Stop)

- (a) 127, non-blocking (shebang, same as 3.2).
- (b) `main` wraps payload read, handlers and output in `except Exception: pass` and returns 0 (`runtime-gate.py:1345-1356`); each PreToolUse step is also wrapped (`:1021-1027`). Exit 0. Output is `RESPONSE` printed at the end (`:1352-1353`), so a step that raised after it put something into `RESPONSE` still prints a partial response (INFERENCE from `:819`, `:1021-1027`; UNKNOWN: whether any step can leave one half-built; E3 would add a fixture). The only unguarded code is `configure(detect_runtime())` at `:1338` and `:1359`; it only reads environment variables and a profile file through readers that catch `OSError`/`ValueError` (`:131-137`) and `number_setting` (`:106-111`). Run here: `AI_RUNTIME_GATE_TTL=abc` exits 0. A traceback there would be exit 1.
- (c) corrupt or missing `runtime-gate.json`: `load()` returns `{}` (`:189-197`), run here with `AI_RUNTIME_GATE_STATE=/proc/x/y` exit 0. Never produces deny JSON; the strongest output is `permissionDecision: "ask"` (`:972-977`), a prompt, not a block. On Codex, which cannot ask, the launch goes ahead with context (`:978-981`).
- (d) 5 s: killed, no output, non-blocking, the reroute does not happen and the Agent runs on its own model (INFERENCE from `:1352`).
- The CLI mode returns 2 for a usage error (`runtime-gate.py:1081`); it is only reached with arguments, never by a registration (hooks.json passes none). Not a hook path.

### 3.4 `context-guard.py` (direct exec; UserPromptSubmit, PreCompact, SessionStart, Notification)

- (a) 127, non-blocking.
- (b) `main` catches `Exception` and then always `sys.exit(0)` (`context-guard.py:826-835`). `prompt_warning` can emit `{"decision":"block"}` on UserPromptSubmit (`:632-650` reads `doc.get("decision") != "block"`; KNOWN FACT that a block document exists, UNKNOWN what raises it: the threshold in `prompt_warning` `:652-700` was not traced). That is an intended, reasoned block with JSON, exit 0. A partly written stdout before an exception: `on_precompact` prints `COMPACT_INSTRUCTIONS` first (`:706`) and then may raise on an unwritable state dir; run here with `CLAUDE_CONFIG_DIR=/proc/nope` exit 0 with the instruction text printed, snapshot lost silently.
- (c) corrupt `session.json`, `settings`: every reader catches `OSError`/`ValueError`/`RecursionError` (`:124-130,151-161,386-397,427-433`); `state_py` runs with a 3 s timeout and returns "" on any error (`:330-335`, `:437-451`). Exit 0.
- (d) 5 s on UserPromptSubmit, 15 s elsewhere; `state_py` is capped at 3 s each (`:333`), but several calls can add up. INFERENCE: on SessionStart a handoff render plus a drift check plus the update notice could approach 15 s on a slow disk; a kill leaves the snapshot file for the next attempt by design (`:802-808` comment). Non-blocking.
- `update_notice.py` (imported): any exception returns `("", "")` (`context-guard.py:765-767`). Its `--refresh` child writes `checked_at` first so a hung fetch costs one spawn a day (`update_notice.py:121-122`) and the child exits 0 (`:156`). Not a registered hook.

### 3.5 `project-scaffold.sh` and `project-scaffold.py` (Setup `init`)

- (a) `python3` missing: the shim's `exec python3` fails with 127 (`project-scaffold.sh:14`); `bash` missing: 127/126. Non-blocking. A failed `cd` of the hook directory exits 1 (`:13`).
- (b) uncaught non-`OSError` exception: traceback, exit 1. `Exit` and `OSError` are caught and exit with their own code (`project-scaffold.py:282-289`).
- **(c) exit 2 on a bad argument:** `Exit(2, ...)` at `project-scaffold.py:92` and `:161`. KNOWN FACT, run here: `--runtime bogus` exits 2 with a usage message. The registration passes no arguments (hooks.json:45), so a Setup run cannot reach it; a user who runs the shim by hand with a wrong flag gets 2, which is the shell convention. A missing template directory exits 1 (`:236`). `stdin_cwd` swallows any parse error (`:60-67`).
- (d) 10 s: killed, non-blocking; the scaffold never overwrites, so a partial run is repeatable (docstring `:1-2`).
- UNKNOWN: whether Claude Code treats exit 2 from a Setup hook as blocking the init. Not reachable today.

## 4. Findings

Risk scale: HIGH = a blocking signal with no way out for the agent; MED = a visible error or a lost guard decision; LOW = noise or a rare path.

| Id | Hook | Case | Observed | Risk | Suggested fix (for E3) |
|---|---|---|---|---|---|
| E2-1 | `ai-guard.py` (hooks.json:21, codex-hooks.json:10, settings.common.json:33, codex/hooks.json) | (a2) script path missing or root variable empty | `python3 -I -S <missing>` exits 2 (run here); PreToolUse `*` blocks every tool call with stderr "can't open file", and the agent retries | HIGH | Register a launcher that cannot return 2 for a launch failure: a one-line shell wrapper (`[ -f "$f" ] \|\| exit 0; exec python3 -I -S "$f"`), or `python3 -I -S -c` with a try/except around `runpy` that exits 0 or 1. A test that runs the registered command against a missing path and asserts the exit code is not 2 |
| E2-2 | `dialog-gate.py` as a Stop hook (hooks.json:149, codex-hooks.json:118) | (a2) same | exit 2 on Stop = the agent may not stop; with no reason it cannot clear the cause and the turn does not end | HIGH | Same wrapper as E2-1; the Stop registration is the more dangerous one because nothing the agent does changes the outcome |
| E2-3 | `dialog-gate.py` as PostToolUse (hooks.json:105, codex-hooks.json:45) | (a2) same | exit 2 after the dialog tool: stderr to the agent, the recorded pick is lost | MED | Same wrapper |
| E2-4 | all `python3 -I -S ...` registrations | no test pins the exit code of a failed launch | the asymmetry is invisible: direct-exec hooks give 127 (non-blocking), the `python3 -I -S` ones give 2 | MED | One test in E3: for every command in `hooks/hooks.json`, `hooks/codex-hooks.json`, `settings.common.json`, `codex/hooks.json`, run it with the root variable unset and with `PATH` without python, assert the exit code is 0 or 1 or 127, never 2 |
| E2-5 | `ai-guard.py` | (d) timeout, or an unexpected exception in a check | allow with no output; the deny that would have followed is lost and nothing records that the guard did not finish (`ai-guard.py:79-89`) | MED | Count the outcome (section 5) so a fail-open is visible; do not change the fail-open policy (`ai-guard.py:16-21`) |
| E2-6 | `cap-large-read.py` | (b) payload not an object, or `file_path` not a string | traceback, exit 1 (run here); non-blocking, the Read goes through | LOW | Wrap the body in the same `except Exception: allow()` used for the JSON parse (`:51-52`) |
| E2-7 | `cap-large-read.py` | (d) a device or FIFO as `file_path` | the line count never ends, the 5 s kill allows the Read (run here: `/dev/zero`) | LOW | `os.path.isfile` before counting, or read at most `MAX_BYTES + 1` bytes |
| E2-8 | `runtime-gate.py` | (b) a step raises after writing `RESPONSE` | a partial response may still be printed (`:819`, `:1021-1027`, `:1352`) | LOW, UNKNOWN | A fixture that makes the second step raise and checks stdout; clear `RESPONSE` in the except if it fails |
| E2-9 | `context-guard.py` PreCompact | (c) state dir unwritable | the instruction text is printed, the snapshot is lost silently, exit 0 (run here) | LOW | Acceptable as fail-open; journal the miss if E2-5's counter exists |
| E2-10 | `project-scaffold.sh` | argument error | exit 2 on a bad `--runtime` (run here); not reachable from the Setup registration | LOW | None needed; keep out of any future registration that passes arguments |
| E2-11 | `ai-guard.py` | the "unread, too long" refusal (`paths_bash.py:33,49`) | a deny with reason, exit 0, correct; but no count, and it fired in no run here outside a project with `.ai/` (a 5000-character command naming `update.py` in a scratch dir with no `.ai/` was allowed, exit 0; UNKNOWN whether the check needs an `.ai/` root, the code path before `check_bash` was not traced) | INFO | Section 5 |
| E2-12 | all | Codex plugin route and `${CLAUDE_PLUGIN_ROOT}` | UNKNOWN: if Codex does not expand it, every `python3 -I -S` command becomes E2-1 on Codex | HIGH if true | Answered by the Codex hooks reference or one run on a Codex install; do before E3 |

No path was found that returns exit 2 from an uncaught exception: every Python traceback exits 1 (non-blocking), and every deliberate block exits 0 with JSON and a reason. The only exit 2 sources are the launcher (E2-1 to E2-3) and the scaffold's argument errors (E2-10).

## 5. Counter proposal for "unread, too long"

What exists (KNOWN FACT): `ai-guard.py` writes nothing; it has no journal call. `runtime-gate.py` writes journal lines through `state.py event <name> --data <json>` with a 3 s limit and swallows any failure (`runtime-gate.py:915-928`), for `model_fallback` and `missed_reroute` (`:931-947`). `tools/journal-summary.py` reads `.ai/reports/T-*` journals and prints event counts per task (`tools/journal-summary.py:1-9`, usage line 4).

Proposal, two places:

1. Where to count. In `hooks/guard/paths_bash.py:49`, just before `raise Deny(...)`, call a small helper that appends one `guard_unread` event with `{"reason": "long_cmd", "length": <n>, "tool": "Bash"}`, using the same route as `journal_event` (the task in flight, the `state.py event` call, failure swallowed). It must not run a pattern over the command text and must not store the command, only its length. The same helper, called from `ai-guard.py:84-89`'s `except` branch with `{"reason": "guard_crash", "check": name}`, counts the fail-open outcomes of E2-5 (the exception class name only, no message). With no task in flight there is no journal and no count, as for `journal_event` (`:917`); an optional daily counter file is the alternative, to be decided in E3. A new `state.py event` name is a `skills/ai-task/rr_state/` change (partition fixture) and a `skills/` behaviour 1 change per `CLAUDE.md`; the hook side is behaviour 0 for guard decisions (no decision moves).
2. Where to read it. `tools/journal-summary.py` already counts events per task. Add the `guard_unread` count to that per-task line, split by `reason`, and a total at the end. That gives the number to judge whether `LONG_CMD = 4096` refuses too often (many `long_cmd` per task = raise the limit or fix the pattern) and whether guard crashes happen at all (any `guard_crash` is a bug to fix).

Test for E3: a Bash payload of 4097 characters naming `state.py` in a project with `.ai/` produces one deny and one `guard_unread` line; a 4096-character one produces neither; a check that raises produces one `guard_crash` line and exit 0.

## 6. What this audit did not do

- No hook was run against the real home; every run used fake input and a scratch directory.
- Not run: `ai-guard.py` against a corrupt `.ai/policies/dialog.json` or `decision.json` (the project's guard refused the write of such a file from this session); the code was read instead (section 3.1 (c)) and a fixture is proposed.
- Not read: `statusline_main` in `runtime-gate.py:1295` (a statusline command, not a hook registration), `hooks/guard/paths_*.py` beyond `paths_bash.py:28-60`, `skills/ai-task/state.py`.
