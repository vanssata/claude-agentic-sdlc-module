# Google adapter requirements

[Intent](../intent/google-adapter.md)

## Requirements
- R1 (outcome 1). Package a versioned plugin and two pre-tool checks. Preserve the existing Claude and Codex fixtures.
- R2 (outcome 2). Resolve Google installations in all eight skills and detect agent sessions for state and update checks.
- R3 (outcome 3). Document installation, runtime boundaries and verification on all three surfaces.

## Design
Normalize the native event at the hook boundary. Reuse existing checks so policy changes stay consistent. A separate policy engine would duplicate decisions. An npm target would duplicate the native installer.

## Interfaces
Read hookEventName and toolCall with name and args. Emit decision and reason for denials. Use antigravity as the state runtime for Google markers.

## Policy conformance
C1–C3 preserve existing behavior and use characterization tests. C4 scopes three steps. C5 reserves publication for a human. C6 requires full review of this installation change.

## Flagged concerns
Mixed homes need explicit tests. GEMINI_CLI identifies the session but does not register standalone Gemini CLI hooks. No unresolved design decision remains.
